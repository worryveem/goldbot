# Signal Engine V1.1 (Context 08)

Hướng dẫn kỹ thuật cho `src/gold_forecast/signals/`. Luật nằm ở [STRATEGY_RULES.md](STRATEGY_RULES.md) §8, §8.1 (TG-05, TG-08, TG-09, SIGNAL-001…006), cùng TREND-006 và LEV-001…004. File này chỉ mô tả cách hiện thực.

- Quyết định của chủ dự án trước khi code: [DEC-SIGNAL-001](decisions/DEC-SIGNAL-001.md) (SIGNAL-001…006; Q-074 giữ `null`). Ngày 2026-12-03: Q-074 = 15 s, D-019 LOCKED, Q-109 (k) = `touch_state_stale` không tiêu thụ vùng ([DEC-OPS-001](DECISIONS.md)).
- Thiết kế kỹ thuật: [D-019](DECISIONS.md) – **PROPOSED** (Q-109).
- Trạng thái: Prompt #15 triển khai; Prompt #16 review (6 lỗi sửa R1…R6, `tests/test_signal_review.py`) – **OFFLINE VERIFIED, LIVE BLOCKED**. **Không** gửi Telegram (Context 09); không lệnh.

## 1. Vị trí trong pipeline

```text
Entry: detect_touches(state, observation, ledger) ─► TouchEvent ─┐
Risk:  RiskEngine(entry_run, dow_run, h1_series, spec, settings) ─┼─► SignalEngine.process(touch, processed_at)
Entry run (trend H1/H4 tại state_as_of, ATR parity) ──────────────┘        │
                                                                           ▼
                                   SignalDecision (READY / BLOCKED / REJECTED / SUPPRESSED_DUPLICATE)
                                           │  READY → TradeSignal → Context 09 (Telegram)
                                           ▼
                           SignalLedger ─► SignalStore (signal_ledger.json + signal_decisions.jsonl)
```

- Signal **không** tính lại swing, Dow, trendline, vùng, SL, TP hay R:R; chỉ đọc `RiskPlan`, `TouchEvent`, trạng thái Entry (ARC-07, ENG-13).
- Không import MT5, Telegram, mạng, sàn giao dịch; chỉ `store.py` ghi file (test: `tests/test_signal_safety.py`).
- Không phụ thuộc symbol cụ thể (GEN-02, D-018): symbol, tick, cơ sở giá đến từ các contract đã có.

## 2. API

```python
from gold_forecast.signals import SignalEngine, SignalStore, load_signal_settings
from gold_forecast.strategy.risk import load_leverage_settings

settings = load_signal_settings()  # mục `signal` + quote.max_age_seconds (market_data.yaml)
store = SignalStore(signals_dir)  # paths.signals_dir của configs/base.yaml
engine = SignalEngine(
    risk_engine=risk_engine,
    entry_run=entry_run,
    settings=settings,
    leverage_settings=load_leverage_settings(),
    ledger=store.load(entry_run.symbol, settings.ledger_hash),
)
# persist chạy TRƯỚC khi engine nhận sổ mới: lỗi ghi -> ngoại lệ, chưa quyết định gì (R3)
processing = engine.process(touch, processed_at=now_utc, persist=store.record)
if processing.is_new and processing.decision.deliverable:  # READY mới quyết định
    signal = processing.decision.signal  # TradeSignal cho Context 09
# is_new=False: quyết định đã có từ trước (polling/retry/restart) – không giao lại;
# việc gửi lại / chống gửi trùng khi gửi thuộc Context 09 (khóa signal_id, Q-077, Q-110)

touch_ledger = engine.ledger.touch_ledger()  # khôi phục TouchLedger của Entry sau restart
engine.process_many(touches)  # replay: processed_at = observed_at của từng lần chạm
```

`decide(touch, plan, entry_state=, atr_parity_status=, settings=, leverage_settings=, processed_at=)` là hàm thuần; `live_gate_reasons(...)` tách riêng các cổng an toàn.

## 3. Quyết định cho một lần chạm

| # | Bước | Kết quả | Rule |
|---|---|---|---|
| 0 | `touch.symbol` khác symbol của sổ | `BLOCKED symbol_mismatch` tạm thời – **không lưu, không tiêu thụ** (R1, Prompt #16) | D-019 |
| 1 | `zone_id` đã có quyết định | Trả lại đúng quyết định đã lưu (`is_new=False`) | SIGNAL-001, SIGNAL-003 |
| 2 | `touch_event_id` đã biết hoặc có ứng viên đã bị tiêu thụ | `SUPPRESSED_DUPLICATE` (không lưu) | SIGNAL-002 |
| 3 | `RiskEngine` bị khóa (đầu vào không xác minh được) | `BLOCKED inputs_unverified` tạm thời – **không lưu, không tiêu thụ** | D-019 |
| 4 | Plan không phải của đúng lần quan sát này (`plan_matches_touch`: id, vùng, symbol, chiều, ứng viên, `computed_at = observed_at`, trạng thái, dải Entry, loại quan sát, cơ sở giá) | `BLOCKED plan_touch_mismatch` | D-019 (R2) |
| 4a | `RiskPlan` có `touch_state_stale` (trạng thái cũ hơn nến H1 đóng gần nhất) | `BLOCKED touch_state_stale` tạm thời – **không lưu, không tiêu thụ** | Q-109 (k), SIGNAL-002 |
| 5 | `RiskPlan` REJECTED | `REJECTED`, `risk_reasons` = mã Risk nguyên văn | RISK-004…008 |
| 6 | H1/H4 tại `state_as_of` không cùng chiều lệnh | `BLOCKED trend_state_inconsistent` | ENTRY-006, TG-08 |
| 7 | Dựng `TradeSignal` (giá từ RiskPlan, `rr = rr_net`, leverage trên `worst_entry`) | – | SIGNAL-006, LEV-002 |
| 8 | Cổng an toàn | Không lý do → `READY`; có lý do → `BLOCKED` (giữ `TradeSignal` để kiểm toán) | SIGNAL-004, SWING-017 |

Cổng an toàn (`live_gate_reasons`):

| Mã | Điều kiện |
|---|---|
| `observation_not_live_quote` | Lần chạm không phải từ quote live (mô hình nến khi replay/backtest) |
| `quote_freshness_unresolved` | `quote.max_age_seconds` = `null` (repo: 15 s từ 2026-12-03, Q-074) |
| `processed_late` | `processed_at − observed_at` > giới hạn (bằng giới hạn vẫn tươi) |
| `observation_after_processing` | Quan sát sau lúc xử lý (lỗi đồng hồ/đầu vào) |
| `atr_parity_unverified` | Parity ATR của Entry run khác `PASSED` (SWING-017) – **trạng thái hiện tại** |

Mọi bước đều ghi lần chạm đầu là đã tiêu thụ (trừ bước 0, 2, 3 và 4a).

## 4. Chống trùng, restart, replay

- `signal_id` = hash(symbol, timeframe, `zone_id`): cùng vùng → cùng id qua polling, retry, restart, replay; không dùng đồng hồ máy hay giá trị ngẫu nhiên.
- `SignalLedger` bất biến; `params_hash` của sổ = `ledger_hash` (tham số quy tắc, **không** gồm ngưỡng tuổi quote) để khi chốt Q-074 sổ cũ vẫn dùng được và vùng đã tiêu thụ không bị quyết định lại. Mỗi quyết định ghi `config_hash` đầy đủ.
- `SignalStore.record`: ghi snapshot nguyên tử trước, rồi một dòng JSONL. Crash giữa chừng chỉ mất tối đa một dòng nhật ký, không mất mục chống trùng. Snapshot hỏng hoặc thuộc symbol/tham số khác → `SignalStoreError` (không tự bắt đầu rỗng).
- *Prompt #16:* truyền `persist=store.record` vào `process` / `process_many`: engine chỉ nhận sổ mới **sau khi** ghi xong; lỗi ghi → ngoại lệ, vùng chưa bị tiêu thụ (trong bộ nhớ lẫn trên đĩa), chạm có thể thử lại. Không truyền `persist` → người gọi tự ghi và phải dựng lại engine từ store nếu ghi lỗi.
- Nạp snapshot/log kiểm tra bất biến chéo (id, mã lý do, READY chỉ từ quote live, tín hiệu khớp quyết định, leverage, ứng viên không thuộc hai vùng) và từ chối `NaN`/`Infinity` → `SignalStoreError`.
- Đồng thời: `process` có khóa (một engine). Một thư mục store chỉ được một tiến trình ghi (không khóa file). Sổ tăng tuyến tính (mỗi quyết định viết lại toàn snapshot; không có TTL/retention – chưa có rule).
- Thứ tự sự kiện: quyết định theo **thứ tự xử lý**; chạm đến muộn của cùng vùng (dù quan sát sớm hơn) nhận lại quyết định đã lưu. Entry `detect_touches` với `engine.ledger.touch_ledger()` là nguồn duy nhất của "đã chạm" cho người gọi.
- Replay: `processed_at = observed_at`; cùng lần chạm + cùng cấu hình → cùng lịch sử quyết định (có test).

## 5. Ví dụ (fixture offline, không phải giá live)

Kịch bản E (`tests/risk_fixtures.py`). Ba công tắc **mô phỏng** để thấy `READY`: phí khai báo 0 ở Risk, giới hạn tuổi 30 s, parity ATR đánh dấu PASSED (`tests/signal_fixtures.py`).

| Lần chạm | Cấu hình repo | Phí 0 (giới hạn và parity vẫn như repo) | Mô phỏng đủ cổng |
|---|---|---|---|
| BUY hợp lưu (E 98,4) | REJECTED `cost_model_incomplete` | BLOCKED `quote_freshness_unresolved`, `atr_parity_unverified` | READY: UPTREND, Entry 97,575–98,4, SL 96,52, TP 104,60, R:R 3,25, leverage 52,34 |
| SELL hợp lưu (E 101,9) | REJECTED `cost_model_incomplete` | BLOCKED (như trên) | READY: DOWNTREND, Entry 101,9–102,725, SL 103,98, TP 95,40, R:R 3,09, leverage 48,99 |
| Replay nến 55/57/61 | REJECTED `obstacle_before_2r` | như cột trái | như cột trái |

## 6. Giới hạn đã biết

- Cấu hình repository (2026-12-03): phí 0,05 %/chiều (Q-108), tuổi quote 15 s (Q-074); `READY` còn cần parity ATR `PASSED` trong manifest (SWING-017).
- Nhịp chạy, việc cập nhật run tới nến đóng mới nhất trước mỗi quote và nguồn đồng hồ ở rìa là trách nhiệm runtime (Q-074, Q-097 – Context 11).
- Gửi Telegram, trạng thái `NOTIFYING/NOTIFIED/NOTIFY_FAILED`, retry/rate limit: Context 09. Gửi muộn một READY đã lưu sau crash: Q-110. Không có bảo đảm exactly-once.
- Giá trong tín hiệu là giá MT5 (Q-105); chuyển sang Binance BTCUSDT: Q-108 (Prompt #23).
