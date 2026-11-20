# AGENT HANDOFF

Trạng thái bàn giao giữa các context. Mỗi context **thêm** một mục mới lên đầu mục "Nhật ký" và
cập nhật mục "Trạng thái hiện tại". Không xóa nhật ký cũ.

## Trạng thái hiện tại

- **Current Context:** 07 – SL / TP / Risk Engine · **Completed Prompt:** #13 (triển khai – 2026-11-19). Trạng thái ROADMAP: **IMPLEMENTED – READY FOR REVIEW**. Trước khi code, chủ dự án quyết định 7 điểm → [DEC-RISK-001](decisions/DEC-RISK-001.md) (RISK-014…018 LOCKED + viết hàm leverage). **Live alert / Telegram vẫn DISABLED.**
- **Next Prompt:** #14 (Context 07 B – Review, kiểm thử sâu, bàn giao). Bàn giao chi tiết: mục "Bàn giao Context 07 – Prompt #14" bên dưới. **Không** làm Signal Engine (Context 08) trước khi #14 xong.
- Code:
  - `src/gold_forecast/market_data/` (02), `strategy/swing/` (03), `strategy/dow/` (04), `strategy/trendline/` (05), `strategy/entry/` (06), **`strategy/risk/` (07)**.
  - Config `configs/strategy.yaml`: `swing`, `dow`, `trendline`, `entry`, **`risk`** (LOCKED kiểm tra khi load; `slippage_ticks_per_side: 1`, **`fees: null`** → mọi plan REJECTED), **`futures_leverage`** (5/5 USDT, nhãn `binance_futures` / `XAUUSDT`).
  - Hướng dẫn: [swing_engine.md](swing_engine.md), [dow_engine.md](dow_engine.md), [trendline_engine.md](trendline_engine.md), [entry_engine.md](entry_engine.md), **[risk_engine.md](risk_engine.md)**.
  - Chưa có Signal/Telegram/Store.
- Test (2026-11-19, Prompt #13, Python 3.13.7):
  - `pytest` **1893 passed / 6 skipped** (1734 + 151 test Risk + 8 module cấu trúc).
  - Risk `-W error`: **151 passed**.
  - `ruff check .` / `ruff format --check .`: PASS.
  - **MT5 LIVE: UNVERIFIED.** Chi tiết + E2E dữ liệu thật: [TEST_REPORT.md](TEST_REPORT.md).
- Dữ liệu: `data/raw` không bị sửa. E2E chỉ đọc qua script tạm ngoài repo.
- Git: Prompt #13 đã commit + push lên `main` theo yêu cầu của chủ dự án (2026-11-19).

### Quy tắc đã khóa ([STRATEGY_RULES.md](STRATEGY_RULES.md))

| Nhóm | Rule | Nguồn |
|---|---|---|
| Chung / signal-only | GEN-01…05, ARCH-001…008 | D-001…D-003, DEC-ARCH-002 |
| Swing | SWG-01…04, SWING-001…020, SWING-021…023 (delegation) | DEC-SWING-001, DEC-SWING-002, DEC-AGENT-001 |
| Dow | DOW-01…06, DOW-11…22 (+ D-014 LOCKED) | Prompt #00, DEC-PACK, Q-101 |
| Trendline | TL-01…06, TREND-001…011 (+ D-015 LOCKED) | Prompt #00, DEC-PACK, DEC-AGENT-001, DEC-TREND-001, Q-102 |
| Entry | ENT-01…06, ENT-08, ENTRY-001…010, ENTRY-012, ENTRY-013 (ENTRY-011 SUPERSEDED) (+ D-016 LOCKED) | Prompt #00, DEC-PACK, DEC-ENTRY-001, DEC-ENTRY-002 |
| SL/TP/Risk | SL-04, TP-01…04, TP-06, RISK-001…010, RISK-011…013 (delegation), **RISK-014…018** | Prompt #00, DEC-PACK, DEC-AGENT-001, **DEC-RISK-001** |
| Telegram | TG-01…06, TG-08, TG-09 | D-001, DEC-PACK |
| Leverage (hiển thị) | LEV-001…004, TG-10 | DEC-LEV-001 |
| Kỹ thuật | ENG-01…57 | ENGINEERING_RULES |

Truy vết ([RULE_TRACEABILITY.md](RULE_TRACEABILITY.md)):

| Nhóm | Mục | VERIFIED | PARTIAL |
|---|---|---|---|
| Swing | 1.2b, 4.3, 4.4 | như Prompt #08 | SWING-017 (ATR PARITY UNVERIFIED) |
| Dow | 1.3, 1.9 | như Prompt #08 | – |
| Trendline | 1.4, 1.10, 4.8, 4.9 | TL-01…06, TREND-001…011 | – |
| Entry | 1.5, 1.11, 4.10, 4.11, 4.12 | ENT-01…06, ENTRY-001…006, ENTRY-008…010, ENTRY-012, ENTRY-013 (ENTRY-005 nay VERIFIED qua RISK-017) | ENTRY-007 (cảnh báo 08/09, Q-074), ENT-08 |
| Risk | 1.6, 1.7, 1.12, 1.14, 4.12 | SL-04, TP-01…04, RISK-001…006, RISK-009, RISK-011…018, LEV-002 | RISK-007, RISK-008 (Q-074, Store 08), RISK-010 (backtest 10), LEV-001/003/004 (08/09, Q-099) |

### Câu hỏi còn mở / live blockers

- **Mới (Prompt #13):** Q-106 (xác nhận D-017 – nghiệm thu 07), Q-107 (OPTIONAL – nhánh dự phòng Protected của RISK-001 không chạy được với RISK-015).
- **Phí giao dịch:** `fees: null` → không plan nào VALID (đúng RISK-004/RISK-014). Chủ dự án nhập `entry_rate` / `exit_rate` thật khi muốn có tín hiệu (không phải câu hỏi mở – việc cấu hình).
- Q-098: xác nhận D-013 (Swing). Q-105 (giá MT5 ↔ Binance XAUUSDT – 08/09).
- **Live blockers (không che giấu):** SWING-017 ATR parity **UNVERIFIED**; Q-074 (độ tươi quote – mọi quote hiện `FRESHNESS_UNKNOWN`); Q-097 (runtime 08); Q-096 (Python 3.11); Q-095 / D-012 PROPOSED.
- Theo context:
  - Risk (07): Q-106 trước nghiệm thu; Q-107 tùy chọn; Q-099 (giá Entry cho leverage – Context 08).
  - Signal (08): Q-004, Q-070, Q-071, Q-074, Q-075, Q-099, Q-105.
  - Telegram (09): Q-072, Q-073, Q-077, Q-100, Q-105.
  - Backtest (10): Q-080; hiệu năng batch (~9,5 ms/nến toàn lịch sử cho Swing→Entry).
  - Paper run (11): Q-005, Q-081.
  - Quản trị: Q-001, Q-003, Q-006, Q-007.
- Decision PROPOSED: D-007…D-013, **D-017**. Decision đã duyệt: D-014, D-015, D-016, DEC-LEV-001, DEC-TREND-001, DEC-ENTRY-001, DEC-ENTRY-002, **DEC-RISK-001**.

### Module bị chặn

| Module | Trạng thái |
|---|---|
| Market Data (02) | IMPLEMENTED + VALIDATED (MT5 thật); chấp nhận làm nền offline; live chưa |
| Swing (03) | IMPLEMENTED + REVIEWED; chờ nghiệm thu + Q-098; live cần parity ATR |
| Dow (04) | IMPLEMENTED + REVIEWED – READY FOR ACCEPTANCE (offline); live cần parity ATR |
| Trendline (05) | COMPLETED (offline) |
| Entry (06) | COMPLETED (offline); live cần parity ATR + Q-074 |
| Risk (07) | **IMPLEMENTED – READY FOR REVIEW** (Prompt #13); #14 review; Q-106 |
| Signal (08), Telegram (09), Backtest (10) | BLOCKED bởi các câu hỏi ở trên |

## Bàn giao Context 07 – Prompt #14 (SL / TP / Risk Engine – Review, Deep Testing & Final Handoff)

**Trạng thái Context 07:** IMPLEMENTED – READY FOR REVIEW sau Prompt #13. Xem [risk_engine.md](risk_engine.md), [TEST_REPORT.md](TEST_REPORT.md), [D-017](DECISIONS.md), [DEC-RISK-001](decisions/DEC-RISK-001.md).

**Rule phải đọc trước Prompt #14**: SL-04, TP-01…04, TP-06, RISK-001…018 (§7.1 – gồm RISK-014…018 mới), LEV-001…004; ENTRY-003, ENTRY-005, ENTRY-008, DOW-18.

**API thật** (`gold_forecast.strategy.risk`):
- `RiskEngine(entry_run=, dow_run=, h1_series=, spec=, settings=)` – kiểm tra đầu vào một lần (`input_problems`, `is_blocked`); `.assess(touch, alerted=frozenset())` → `RiskPlan`; `.assess_many(touches)`; `assess_risk(...)` một lần.
- `RiskPlan` (`models.py`): `status`, `reject_reasons` (`RejectReason`), `notes`, giá (`worst_entry`, `sl_price`, `tp_price`, `tp_2r_price`, `tp_4r_price`, `tp_ext_price`), `stop: StopReference`, `opposing_levels`, `obstacles`, `extension_level`, R:R (`rr_net`, `rr_gross`, `rr_net_excl_fees`), `pre_entry_hit`, thời điểm (`computed_at`, `structure_as_of`, `setup_created_at`), hash phiên bản, `to_dict()`. Hợp đồng: [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §8.
- Hàm thuần: `sl_buffer`, `round_to_tick`, `rounding_direction`, `round_for`, `worst_entry`, `CostModel`, `meets_ratio`, `gross_rr`, `resolve_stop_reference`, `opposing_levels`, `find_obstacles`, `extension_level`, `plan_targets`, `tp_2r_price`, `reached_before_entry`.
- `compute_futures_leverage(side, entry, sl, *, settings=LeverageSettings, computed_at)` → `FuturesLeverage` (không gắn vào `RiskPlan`).

**Gợi ý trọng tâm review #14** (không tự sửa rule LOCKED):
1. Đối chiếu từng bước `engine._Assessment` với RISK-001…018 (bảng [risk_engine.md](risk_engine.md) §3); kiểm tra lại phía giá BUY Bid / SELL Ask và công thức chi phí với `fees` khác 0 (`tests/test_risk_pricing.py`).
2. Biên: SL đúng 4·ATR, spread đúng 0,15·ATR (đã có cho spread), level đúng `TP_2R` (đã có ở mức hàm), `TP_ext` đúng 2,5R, `TP_ext` ≥ `TP_4R` bằng nhau, tick 0,1 / 0,25 (GEN-02), vùng rộng/hẹp khác nhau, giá vào lệch lưới tick.
3. RISK-017: nến chạm SL và TP cùng lúc; SELL ở phía Ask với spread nến khác spread lần chạm; vùng hợp lưu có thành viên tạo khác nến (RISK-018 – hiện chỉ có test cùng nến tạo).
4. Quote live (`ObservationKind.QUOTE`) vs mô hình nến; khoảng cách xa giữa `state_as_of` và `observed_at` (cuối tuần – đã có 1 test).
5. Hiệu năng `assess_many` trên toàn lịch sử (151 chạm: ~5,5 s gồm `structure_at` hai lần mỗi chạm) – Context 10 có thể cần cache.
6. Q-106 (D-017) và Q-107 trình chủ dự án.

**Fixture tái sử dụng:** `tests/risk_fixtures.py` (`buy_confluence`, `sell_confluence`, `quote_touches`, `engine`, `ZERO_FEES`, `fees(rate)`, `CONFIG`); kịch bản E của `tests/entry_fixtures.py`; pipeline công thức `tests/test_risk_pipeline.py::plans_of`.

**Lệnh chạy lại:**

```powershell
.\.venv\Scripts\Activate.ps1
pytest tests/test_risk_pricing.py tests/test_risk_levels.py tests/test_risk_engine.py tests/test_risk_replay.py tests/test_risk_pipeline.py tests/test_risk_leverage.py tests/test_risk_safety.py -W error
pytest
ruff check .
ruff format --check .
```

**Rủi ro còn mở:** SWING-017, Q-074, Q-097, Q-096, Q-098, Q-105, Q-106, Q-107; phí chưa nhập; trùng setup qua restart cần Signal Store (Context 08).

## Nhật ký

### 2026-11-20 – Context 08, Prompt #16 – Review, kiểm thử sâu & bàn giao Signal Engine

**Đã làm**
- Khôi phục trạng thái: Prompt #15 có code + test (chưa commit, cùng #14); đối chiếu SIGNAL-001…006, TG-01…10, TREND-006, LEV-001…004, D-019, DATA_CONTRACTS §9; Q-004/070/071/075/099 đã đóng (DEC-SIGNAL-001), Q-074 vẫn `null`.
- Baseline trước sửa: `pytest` 1996 passed / 6 skipped (khớp #15).
- Rà từng nhánh `process` / `decide` / `live_gate_reasons` / ledger / store. Tái hiện 6 lỗi bằng script tạm (ngoài repo) rồi sửa tối thiểu trong `signals/` (Entry/Risk không đổi):
  - R1 chạm khác symbol → `ValueError` thô từ sổ sau khi Risk chạy → `BLOCKED symbol_mismatch` tạm, không lưu.
  - R2 `decide` chỉ so `touch_event_id` (không phụ thuộc quote) → plan của quote 07:05 + chạm 07:20 cùng vùng ra **READY** → `plan_matches_touch` (13 trường) → `plan_touch_mismatch`.
  - R3 engine nhận sổ mới trước khi ghi → ghi lỗi, mọi lần thử lại `is_new=False`, không bao giờ lưu, restart quyết định lại vùng (trái SIGNAL-002) → `process(..., persist=)` gọi trước khi nhận sổ.
  - R4 snapshot bị sửa (NaN, READY từ nến, id lệch, mã lạ, ứng viên thuộc hai vùng, leverage sai giá) được nạp → bất biến chéo + từ chối `NaN`/`Infinity`.
  - R5 hai luồng cùng chạm → một luồng `ValueError` → `RLock` trong `process`.
  - R6 `processed_at` naive lọt qua nhánh đã quyết định → kiểm tra ở đầu mọi nhánh.
- Test mới `tests/test_signal_review.py` (64): hồi quy R1…R6, biên chạm BUY/SELL theo tick (mép, nhiễu float, 1 tick ngoài, xuyên vùng), quote MISSING/STALE/CLOCK_SKEW/FRESHNESS_UNKNOWN/khác symbol/cũ hơn trạng thái, reconnect, chặn tạm không tiêu thụ, chạm đến sai thứ tự, tuổi quote qua 4 mốc DST Mỹ/EU và ±biên, trạng thái sau run, ngoại lệ Risk, round-trip contract, giá lấy nguyên từ RiskPlan, BUY không thành SELL, batch = từng chạm có restart, store không chứa khóa bí mật.
- E2E chỉ đọc `data/raw` tới Signal (script tạm): 40 486 nến H1, 602 ứng viên, 151 chạm; repo: 151 REJECTED; mô phỏng đủ cổng: 148 REJECTED + 3 BLOCKED `observation_not_live_quote`, 0 READY; chạy lại giống hệt.
- Phát hiện xung đột tài liệu: dải Entry không làm tròn tick dù DATA_CONTRACTS §9 nói có → Q-111 (không sửa code). Câu mới cho 09: Q-110 (hạn gửi READY đã lưu).
- Tài liệu: signal_engine.md, DATA_CONTRACTS §9, DECISIONS (D-019 mục 10–14), OPEN_QUESTIONS (Q-109 (g)…(k), Q-110, Q-111), RULE_TRACEABILITY (1.15, TG-05, 4.15), TECHNICAL_SPEC §10, TEST_REPORT, ROADMAP, CLAUDE.md, file này (bàn giao Context 09).

**Quyết định áp dụng**: SIGNAL-001…006, TG-05/08/09, TREND-006, LEV-003/004, SWING-017, ARCH-001…008. Không sửa rule LOCKED; D-019 bổ sung vẫn PROPOSED (Q-109).

**Khác biệt so với mô tả prompt** (repository thắng): đầu vào Risk là `RiskPlan VALID` (không phải `RiskAssessment ACCEPTED`); không có trạng thái PENDING/EXPIRED/INVALIDATED ở Signal (vòng đời ứng viên ở Entry; Signal chỉ quyết định lần chạm đầu – READY/BLOCKED/REJECTED/SUPPRESSED_DUPLICATE); không có outbox/transaction (SIGNAL-005: JSON + JSONL) – bảo đảm thật: tối đa một quyết định mỗi setup, ghi trước khi trả về, bàn giao at-least-once qua `ledger.ready()`.

**Test**: `pytest` 2060 passed / 6 skipped; Signal + Risk `-W error` 312 passed (133 Signal + 179 Risk); ruff PASS; `git diff --check` PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-109, Q-110, Q-111, Q-074 (`null`), phí chưa nhập, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-105, Q-108. Prompt #14, #15, #16 chưa commit.

### 2026-11-20 – Context 08, Prompt #15 – Signal Engine V1.1 (triển khai)

**Đã làm**
- Khôi phục trạng thái: Prompt #14 xong (chưa commit), Context 07 COMPLETED (offline); xác minh Q-004, Q-070, Q-071, Q-074, Q-075, Q-099 còn mở.
- Trình chủ dự án 6 câu trước khi code → DEC-SIGNAL-001 (SIGNAL-001…006); Q-074 giữ `null`.
- Package `src/gold_forecast/signals/`: `settings.py`, `models.py`, `engine.py`, `store.py`, `__init__.py`. Mục `signal` trong `configs/strategy.yaml`; `paths.signals_dir` trong `configs/base.yaml`; `.gitignore` `data/signals/*` + `.gitkeep`; `docs/signal_engine.md`.
- Test mới: `tests/signal_fixtures.py` + `test_signal_engine.py` (29), `test_signal_store.py` (7), `test_signal_replay.py` (7), `test_signal_safety.py` (26); `test_project_structure.py` (+5 module, +1 thư mục).
- Tự rà và sửa trước bàn giao: S1 – khóa sổ không còn gồm ngưỡng tuổi quote (`ledger_hash`); S2 – lỗi đầu vào kỹ thuật không tiêu thụ vùng.
- Tài liệu: STRATEGY_RULES (§8.1, lịch sử), DECISIONS (DEC-SIGNAL-001, D-019), `decisions/DEC-SIGNAL-001.md`, OPEN_QUESTIONS (5 câu đóng, Q-074 ghi chú, G.4 Q-109), RULE_TRACEABILITY (TG-04/05/08/09, LEV-001/003/004, TREND-006, 1.15, 4.14), DATA_CONTRACTS (§9), TECHNICAL_SPEC (§10, §13, §15), signal_engine.md, TEST_REPORT, ROADMAP, CLAUDE.md, AGENTS.md, file này.

**Quyết định áp dụng**: SIGNAL-001…006, TG-05/08/09, TREND-006, LEV-001…004, SWING-017. Diễn giải mới: D-019 (PROPOSED, Q-109). Không sửa rule LOCKED nào; không sửa Market Data/Swing/Dow/Trendline/Entry/Risk.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt gợi ý trạng thái `PENDING/READY/REJECTED/EXPIRED/INVALIDATED`: trạng thái chờ/hết hạn/hủy của ứng viên đã có ở Entry (`ACTIVE/CANCELLED/EXPIRED`) – không tạo hệ trạng thái song song; Signal chỉ có kết quả cho lần chạm đầu (READY/BLOCKED/REJECTED/SUPPRESSED_DUPLICATE) và `TradeSignal.status = CREATED` theo DATA_CONTRACTS §9.
- Prompt gọi đầu vào Risk là `RiskAssessment ACCEPTED`: hợp đồng là `RiskPlan` `VALID`.
- Thư mục `signals/` theo ENG-10 / DEC-AGENT-001 (không phải `signal/`).
- READY chỉ có trong test với công tắc mô phỏng ghi rõ; cấu hình repository không cho phép READY (đúng fail closed).

**Test**: `pytest` 1996 passed / 6 skipped; Signal + Risk `-W error` 248 passed; ruff PASS; `git diff --check` PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-109, Q-074 (`null`), phí chưa nhập, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-105, Q-108. Prompt #14 và #15 chưa commit.


### 2026-11-20 – Context 07, Prompt #14 – Review, kiểm thử sâu & nghiệm thu Risk Engine

**Đã làm**
- Khôi phục trạng thái: working tree sạch, Prompt #13 đã commit + push (`75fe096`).
- Review sâu `strategy/risk/` theo SL-04, TP-01…04, TP-06, RISK-001…018, LEV-001…004 (10 hạng mục của prompt). **Không** sai công thức chiến lược. Tìm và sửa 3 lỗi (tái hiện trước khi sửa, test hồi quy `tests/test_risk_review.py`):
  - R1 (P1): quote đọc trên trạng thái cũ hơn nến H1 đóng gần nhất → `touch_state_stale`.
  - R2 (P3): `plan_id` thêm hash cấu hình Dow/Swing.
  - R3 (P2): Entry run phải tính từ đúng Dow run (identity snapshot) → nếu không, BLOCKED.
- T1: test cuối tuần của #13 khẳng định hành vi sai (VALID) → sửa kỳ vọng; thêm kịch bản cuối tuần thật (đệm 98 nến, nến 109 = nến thứ Sáu cuối).
- Trình chủ dự án Q-106, Q-107: chấp nhận D-017 (a)–(i) → LOCKED; giữ nguyên RISK-001/RISK-015 → Q-107 đóng.
- Ghi nhận lộ trình #23/#24 (Binance BTCUSDT) của chủ dự án → D-018, Q-108.
- Test mới: 28 (`tests/test_risk_review.py`): R1–R3, 4·ATR ± 1 tick, RISK-018 thành viên tạo khác nến, tick 0,1, spread hỏng, H4 UNAVAILABLE, metadata tick lỗi, vùng đảo ngược, bất biến chi phí/TP/làm tròn, `TP_ext = TP_4R`, Entry từng nến = batch, plan → leverage.
- E2E dữ liệu thật chạy lại: kết quả giống hệt #13.
- Tài liệu: DECISIONS (D-017 LOCKED + bổ sung 11, D-018), OPEN_QUESTIONS (Q-106/107 đóng, G.3 Q-108), RULE_TRACEABILITY (RISK-008, RISK-018, 4.13), DATA_CONTRACTS (§8: `touch_state_stale`, `plan_id`), TECHNICAL_SPEC (§9, §15), risk_engine.md (§1, §3, §8), TEST_REPORT, ROADMAP (07 COMPLETED offline, 08 NEXT – BLOCKED, #23/#24), CLAUDE.md, file này.

**Quyết định áp dụng**: D-017 LOCKED (chủ dự án, Q-106); Q-107 giữ nguyên. Không sửa rule LOCKED nào; không sửa Market Data/Swing/Dow/Trendline/Entry.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt nói "không thay đổi Futures Leverage Calculator đã có": hàm được viết ở #13 theo DEC-RISK-001 §6; #14 không đổi, chỉ kiểm tra tương thích với `RiskPlan`.
- Prompt dùng trạng thái `ACCEPTED`; hợp đồng là `RiskStatus.VALID` / `REJECTED` – giữ nguyên.
- Case "REJECTED do Net R:R": theo RISK-005/006 TP luôn ≥ `TP_2R`; setup < 2R bị loại `obstacle_before_2r`, còn net R:R không xác minh được bị loại `cost_model_incomplete` (đều có test).
- Prompt yêu cầu "BUY/SELL accepted": có trên fixture với phí **khai báo trong test**; với config repo (`fees: null`) không plan nào VALID – đúng RISK-014, không nới rule.

**Test**: `pytest` 1921 passed / 6 skipped; Risk `-W error` 179 passed; Entry `-W error` 188 passed; ruff PASS; `git diff --check` PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: phí chưa nhập, Q-074, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-105, Q-108. Chưa commit.


### 2026-11-19 – Context 07, Prompt #13 – SL / TP / Risk Engine V1.1 (triển khai)

**Đã làm**
- Khôi phục trạng thái theo AGENTS.md §1: working tree sạch, Prompt #12 đã commit (`dd35e5d`), Context 06 COMPLETED (offline – nghiệm thu ở #12).
- Phát hiện trước khi code: hàm leverage **chưa có code** (DEC-LEV-001/ROADMAP giao cho Context 07) dù prompt nói "đã bổ sung".
- Trình 7 câu đặc tả còn mơ hồ cho chủ dự án trước khi code; chủ dự án chọn cả 7 phương án đề xuất → DEC-RISK-001 (RISK-014…018 + viết hàm leverage).
- Package `src/gold_forecast/strategy/risk/`: `settings.py`, `models.py`, `pricing.py`, `levels.py`, `pre_entry.py`, `engine.py`, `leverage.py`, `__init__.py`. Mục `risk` + `futures_leverage` trong `configs/strategy.yaml`; `docs/risk_engine.md`.
- Test mới: `tests/risk_fixtures.py` + `tests/test_risk_pricing.py` (31), `test_risk_levels.py` (23), `test_risk_engine.py` (26), `test_risk_replay.py` (11), `test_risk_pipeline.py` (6), `test_risk_leverage.py` (14), `test_risk_safety.py` (40); `test_project_structure.py` (+8 module).
- Lỗi tìm thấy khi viết test và đã sửa: ứng viên bị hỏng (ATR NaN sau hợp đồng) làm `cand.at()` ném `ValueError` → engine crash; nay `inputs_inconsistent` (`test_corrupted_candidate_record_fails_closed_instead_of_crashing`). Hai TEST_BUG (kỳ vọng ≥ 3 chạm ở pipeline công thức – thực tế 2; tiêm ATR NaN qua `dataclasses.replace` bị hợp đồng Entry chặn) sửa ở test.
- E2E dữ liệu thật (chỉ đọc): xem TEST_REPORT.
- Tài liệu: STRATEGY_RULES (RISK-014…018, lịch sử), DECISIONS (DEC-RISK-001, D-017), `decisions/DEC-RISK-001.md`, OPEN_QUESTIONS (G.2: Q-106, Q-107; bảng đã đóng), RULE_TRACEABILITY (1.6, 1.7, 1.11, 1.12, 1.14, 4.12), TECHNICAL_SPEC (§9, §13, §15), DATA_CONTRACTS (§8, §8.1), risk_engine.md, TEST_REPORT, ROADMAP, CLAUDE.md, AGENTS.md, file này.

**Quyết định áp dụng**: SL-04, TP-01…04, TP-06, RISK-001…018, LEV-001…004, DOW-18, ENTRY-005. Diễn giải mới: D-017 (PROPOSED, Q-106). Không sửa rule LOCKED nào; không sửa Market Data/Swing/Dow/Trendline/Entry.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt nói Futures Leverage Calculator "đã bổ sung trước đó"; repository chỉ có tài liệu → viết hàm thuần theo LEV-002 sau khi chủ dự án đồng ý (DEC-RISK-001 §6); không đổi công thức, không liquidation.
- Prompt gọi đầu ra là "Risk Assessment"; hợp đồng đã có tên `RiskPlan` (DATA_CONTRACTS §8) → giữ `RiskPlan`, chỉ thêm trường. Không có `quote_bid/quote_ask` vì `TouchEvent` không mang Bid/Ask.
- Prompt mô tả "R:R nhỏ hơn 2 bị loại": theo RISK-005/006, TP không bao giờ dưới `TP_2R` – setup không đạt 2R là setup có cản trước 2R → bị loại `obstacle_before_2r`; kiểm tra `net_rr_below_min` vẫn có (phòng vệ).
- Prompt yêu cầu "Dữ liệu stale": độ tươi quote vẫn UNRESOLVED (Q-074) và được chặn ở tầng chạm; Risk không tự chọn ngưỡng tuổi.

**Test**: `pytest` 1893 passed / 6 skipped; Risk `-W error` 151 passed; ruff PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-106, Q-107, phí chưa nhập (mọi plan REJECTED), Q-074, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-105. Đã commit + push (2026-11-19).


### 2026-11-19 – Context 06, Prompt #12 – Review, kiểm thử & nghiệm thu Entry Zone Engine

**Đã làm**
- Audit: working tree sạch, Prompt #11 đã commit (`34c2237`).
- Trình chủ dự án Q-103 và Q-104 trước khi review. Chủ dự án chấp nhận D-016 và thêm leg vào khóa trendline/retest → DEC-ENTRY-002 (D-016 LOCKED, ENTRY-013 thay ENTRY-011).
- Review độc lập `strategy/entry/` theo ENT-01…08, ENTRY-001…013. **Không** sai logic chiến lược, look-ahead hay repaint.
- **Sửa lỗi** (test hồi quy trong `tests/test_entry_review.py`):
  - R1 (P1, contract): đầu vào chỉ so số nến → nay so hash chain với Dow/Trendline.
  - R2 (P2): chạm theo nến ghi lùi về giờ mở → `observed_at` = giờ đóng, thêm `window_start/window_end`, `price_basis`.
  - R3 (P2): quan sát không hợp lệ làm crash → `NOT_EVALUATED`.
  - R4 (P3): leg ngược chiều/độ dài 0 → từ chối, không ứng viên.
  - G1 (P1 cho live): thêm `EntryEngine` (incremental) + `EntrySnapshot` (JSON, restart).
- ENTRY-013: `sources.py` khóa gồm leg; config `recreation: once_per_reference_and_leg`.
- Test: +45 `tests/test_entry_review.py`, +1 pipeline incremental (Swing/Dow/Trendline thật, dữ liệu theo khối, restart JSON giữa chừng), +1 cấu trúc; 5 test cũ cập nhật kỳ vọng theo ENTRY-013 (tính tay); 1 TEST_BUG (tick 0.25 làm L2 thành EL) sửa ở test.
- E2E dữ liệu thật: xem TEST_REPORT.
- Tài liệu: STRATEGY_RULES, DECISIONS, `decisions/DEC-ENTRY-002.md`, OPEN_QUESTIONS (Q-103/Q-104 đóng, Q-105 mới), RULE_TRACEABILITY (4.11), DATA_CONTRACTS (§7, §7.1, §7.2), TECHNICAL_SPEC (§8.3, §13), entry_engine.md, TEST_REPORT, ROADMAP, CLAUDE.md, file này.

**Quyết định áp dụng**: DEC-ENTRY-002 (chủ dự án). Không sửa Market Data/Swing/Dow/Trendline.

**Khác biệt so với mô tả prompt** (repository thắng): tên nguồn thứ ba là `HL_LH_RETEST` (ENTRY-008), không phải `STRUCTURAL_RETEST`; không nhánh nào `BLOCKED_RULE_UNRESOLVED` vì `h` (ENTRY-003/TREND-011) và chính sách chạm (ENTRY-010) đã LOCKED; candidate không có trường `version` riêng – khóa ENTRY-013 + version đường trendline + leg đảm nhận vai trò đó.

**Test**: `pytest` 1734 passed / 6 skipped; Entry `-W error` 188 passed; ruff PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-105, Q-074, SWING-017 (live tắt), Q-097, Q-096, Q-098; ENTRY-005 SL/TP → Context 07. Đã commit + push (2026-11-19).


### 2026-11-18 – Context 06, Prompt #11 – Entry Zone Engine V1.1 (triển khai)

**Đã làm**
- Khôi phục trạng thái theo AGENTS.md §1: Prompt #09 + #10 nằm trong working tree (chưa commit), Context 05 COMPLETED (offline), test nền 1536 passed / 6 skipped.
- Trình 4 câu đặc tả còn mơ hồ cho chủ dự án trước khi code; chủ dự án chọn cả 4 phương án đề xuất → DEC-ENTRY-001 (ENTRY-009…012).
- Package `src/gold_forecast/strategy/entry/`: `models.py`, `settings.py`, `zones.py`, `eligibility.py`, `sources.py`, `machine.py`, `engine.py`, `touch.py`, `__init__.py`. Mục `entry` trong `configs/strategy.yaml`; `docs/entry_engine.md`.
- Test mới: `tests/entry_fixtures.py` + `tests/test_entry_zones.py`, `test_entry_engine.py`, `test_entry_touch.py`, `test_entry_pipeline.py`, `test_entry_safety.py`; `test_project_structure.py` (+9 module).
- E2E chỉ đọc trên `data/raw` (40 486 nến H1, 10 637 nến H4): 472 ứng viên, 125 chạm mô hình nến, chạy lặp giống hệt; prefix trên 3 000 nến cuối = `state_at` (4 điểm cắt).
- Tài liệu: STRATEGY_RULES (ENTRY-009…012, lịch sử), DECISIONS (DEC-ENTRY-001, D-016), `decisions/DEC-ENTRY-001.md`, OPEN_QUESTIONS (E.1: Q-103, Q-104; bảng đã đóng), RULE_TRACEABILITY (1.5, 1.10, 1.11, 4.10), TECHNICAL_SPEC (§8.3, §13, §15), DATA_CONTRACTS (§6, §7, §7.1, §10), TEST_REPORT, ROADMAP, CLAUDE.md, AGENTS.md, file này.

**Quyết định áp dụng**: ENT-01…08, ENTRY-001…012, TREND-005, TREND-011, RISK-013, SWING-022, SWING-023. Diễn giải mới: D-016 (PROPOSED, Q-103). Không sửa rule LOCKED nào; không sửa Market Data/Swing/Dow/Trendline.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt gọi nguồn thứ ba là `STRUCTURAL_RETEST`; ENTRY-008 (LOCKED) đặt tên `HL_LH_RETEST` → dùng `HL_LH_RETEST`.
- Prompt cho phép "giữ các candidate riêng biệt nếu chưa có rule hợp nhất"; ENTRY-004 **đã** LOCKED (giao vùng) → hiện thực giao vùng ở tầng chạm.
- Prompt nói `BLOCKED_RULE_UNRESOLVED` cho nhánh thiếu luật; sau DEC-ENTRY-001 cả ba nhánh đủ luật nên không nhánh nào bị chặn. Phần chưa làm được do phụ thuộc: ENTRY-005 "SL/TP chạm trước khi vào" (Context 07) và quote live (Q-074).
- Prompt gợi ý trạng thái `ACTIVE/ELIGIBLE`; ứng viên chỉ tồn tại khi đủ điều kiện, nên trạng thái là `ACTIVE/CANCELLED/EXPIRED`; "đã chạm" theo dõi bằng `TouchLedger`.

**Test**: `pytest` 1687 passed / 6 skipped; Entry `-W error` 142 passed; ruff PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-103, Q-104, Q-074, SWING-017 (live tắt), Q-097, Q-096, Q-098; hiệu năng ~10 ms/nến trên toàn lịch sử (Context 10). Đã commit + push (2026-11-19).


### 2026-11-17 – Context 05, Prompt #10 – Review, kiểm thử, sửa lỗi & nghiệm thu Trendline Engine

**Đã làm**
- Khôi phục trạng thái: Prompt #09 nằm trong working tree, chưa commit.
- Kiểm toán toàn bộ `strategy/trendline/` theo TL-01…06, TREND-001…011, DOW-22, D-015. **Không có sai logic chiến lược, look-ahead hay repaint.**
- **Sửa 3 lỗi kỹ thuật** (tái hiện trước khi sửa, có test hồi quy):
  - R1 (P2): giá NaN/inf trong hàm hình học công khai.
  - R2 (P1): snapshot bị sửa neo/Close vẫn resume, cho lịch sử khác batch → nay `snapshot_inconsistent`.
  - R3 (P2): NaN trong snapshot JSON.
- `tests/test_trendline_review.py` (41 test) bổ sung các ca biên:
  - phá trên nến xác nhận pivot kế tiếp;
  - sinh và bị phá cùng nến;
  - BULL/BEAR không cùng ACTIVE;
  - tick/symbol khác;
  - snapshot ở mọi nến;
  - dữ liệu đến theo khối;
  - biên `bar_index_at`;
  - DST Mỹ/EU (H1 + H4);
  - nến trùng/sai thứ tự;
  - prefix pipeline.
- E2E dữ liệu thật chạy lại: số liệu giống hệt #09; replay 0 sai khác.
- Chủ dự án chấp nhận mặc định Q-102 → D-015 LOCKED.
- Tài liệu đã cập nhật: TEST_REPORT, RULE_TRACEABILITY (4.9), ROADMAP (05 COMPLETED, 06 NEXT), DECISIONS (D-015 LOCKED + #13), OPEN_QUESTIONS (Q-102 đóng), TECHNICAL_SPEC, DATA_CONTRACTS, trendline_engine.md, CLAUDE.md, file này.

**Quyết định áp dụng**: D-015 LOCKED (chủ dự án). Không sửa rule LOCKED nào. Không sửa Swing/Dow/Market Data.

**Test**: `pytest` 1536 passed, 6 skipped (exit 0); Trendline `-W error` 180 passed; ruff PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: SWING-017 (live tắt), Q-097, Q-074, Q-096, Q-098; O(n²) backtest. Chưa commit.


### 2026-11-17 – Context 05, Prompt #09 – Trendline Engine V1.1 (triển khai)

**Đã làm**
- Đọc tài liệu theo AGENTS.md §1 và handoff #08.
- Trình bày 4 câu đặc tả còn mơ hồ cho chủ dự án trước khi code. Chủ dự án chọn toàn bộ phương án đề xuất → DEC-TREND-001 (TREND-008…011). Chủ dự án cũng chấp nhận mặc định Q-101 → D-014 LOCKED.
- Package `src/gold_forecast/strategy/trendline/`: `models.py`, `settings.py`, `geometry.py`, `machine.py`, `engine.py`, `snapshot.py`, `filters.py`, `__init__.py`. Thêm mục `trendline` trong `configs/strategy.yaml`; viết `docs/trendline_engine.md`.
- Test:
  - `tests/trendline_fixtures.py` (kịch bản T, S, có bảng tính tay);
  - 4 file `tests/test_trendline_*.py` (139 test);
  - `test_project_structure.py` (+8 module).
- E2E chỉ đọc trên toàn bộ `data/raw`: H1 393 đường, H4 105; replay từng nến = batch; chạy lặp giống hệt.
- Tài liệu đã cập nhật: STRATEGY_RULES (TREND-008…011, lịch sử), DECISIONS (D-014 duyệt, DEC-TREND-001, D-015), `decisions/DEC-TREND-001.md`, OPEN_QUESTIONS (Q-101 đóng, Q-102 mới), RULE_TRACEABILITY (1.4, 1.10, 4.8), TECHNICAL_SPEC (§7, §7.1, §13, §15), DATA_CONTRACTS §5, TEST_REPORT, ROADMAP, dow_engine.md, CLAUDE.md, AGENTS.md, file này.
- Chỉ đổi chữ (không đổi logic): docstring Dow và chú thích YAML `same_bar_order`, vì Q-101 đã duyệt.

**Quyết định áp dụng**
- TL-01…06, TREND-001…011, DOW-22.
- Diễn giải mới: D-015 (PROPOSED, Q-102).
- Không sửa rule LOCKED nào; không sửa logic Swing/Dow/Market Data.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt gợi ý trạng thái "Candidate / Confirmed / Invalidated / Unavailable". DATA_CONTRACTS dùng `ACTIVE/BROKEN/INACTIVE_DOW/SUPERSEDED` → giữ 4 trạng thái này. Candidate là kiểu riêng; Unavailable = không có đường + lý do.
- Prompt mô tả sự kiện TOUCH trong engine. TREND-011 cần spread live → engine chỉ cung cấp `assess_touch`.

**Test**: `pytest` 1495 passed, 6 skipped; Trendline `-W error` 139 passed; ruff PASS.

**Vấn đề tồn tại**: Q-102, Q-098, SWING-017 (live tắt), Q-097, Q-096; hiệu năng replay từng nến (Context 10). Chưa commit.


### 2026-11-17 – Context 04, Prompt #08 – Review, kiểm thử, sửa lỗi & bàn giao Dow Engine

**Đã làm**
- Khôi phục context theo AGENTS.md §1; xác định trạng thái: #07 đã triển khai + 495 test, chưa commit, D-014/Q-101 chưa được trả lời, Context 03 chưa nghiệm thu chính thức.
- Kiểm toán 6 lớp toàn bộ `strategy/dow/` theo DOW-01…06, DOW-11…22, SWING-012/013/019/022, ENG-20…33. **Không có sai logic Dow** so với rule LOCKED.
- **Sửa 3 lỗi kỹ thuật fail closed** (test hồi quy fail trước, pass sau): R1 pivot Swing xác nhận sau nến cuối bị lọc im lặng → `swing_contract_violation`; R2 snapshot tự mâu thuẫn làm crash → `snapshot_inconsistent` (hàm `snapshot_problems`); R3 JSON snapshot hỏng → `DowSnapshotError`. Tối ưu P1: kiểm tra thời gian pivot bằng mảng int64 (logic không đổi, thêm test bảo vệ). D-014 bổ sung #11.
- Test mới: `tests/test_dow_review.py` (36: R1–R3, kịch bản Protected 01–07 và ca khó 1–10 với trạng thái từng nến, tick 0.1/0.25, symbol khác, prefix 100/200/300, MTF, DOW-19 AST), `tests/test_dow_pipeline.py` (8: ReplayMarketDataSource → MarketDataService → Swing → Dow H1/H4, replay từng nến = batch, cổng chất lượng dữ liệu); `tests/dow_fixtures.py` thêm `symbol`.
- E2E toàn bộ dữ liệu thật (chỉ đọc): 0 sai lệch chuyển trạng thái vs Close/swing; replay từng nến 600 nến cuối = batch (H1, H4); chạy lặp giống hệt. **Phát hiện:** trên toàn bộ H1 hai lựa chọn `same_bar_order` khác nhau (11/9 sự kiện) – sửa nhận định "giống nhau" của #07 (chỉ đúng 3 000 nến), cập nhật Q-101.
- Hiệu năng: `update` incremental 0,43 s / 40k nến (chủ yếu hash chain – bắt buộc); backtest từng nến O(n²) → ghi cho Context 10.
- Tài liệu: TEST_REPORT, RULE_TRACEABILITY (4.7 + test mới vào 1.3/1.9), ROADMAP (04 READY FOR ACCEPTANCE, ghi chú 05), DECISIONS (D-014 #11), OPEN_QUESTIONS (Q-101 bằng chứng), dow_engine.md (§7, §9, §10), CLAUDE.md, file này (trạng thái, bàn giao Context 05, lưu trữ chỉ dẫn #07/#08).

**Quyết định áp dụng**: không quyết định chiến lược mới; không rule LOCKED nào bị sửa; D-014 vẫn PROPOSED.

**Test**: `pytest` 1348 passed, 6 skipped; Dow `-W error` 539 passed; ruff PASS.

**Vấn đề tồn tại**: Q-101 (giờ có bằng chứng ảnh hưởng thật), Q-098, Q-028 một phần, SWING-017 ATR PARITY UNVERIFIED (live tắt), Q-097, Q-096; chi phí replay O(n²) cho backtest (Context 10); câu hỏi cho #09: TREND-001 "L2 > L1" so giá strict hay nhãn HL. Chưa commit.


### 2026-11-17 – Context 04, Prompt #07 – Dow Structure Engine V1.1 (triển khai)

**Đã làm**
- Đọc tài liệu theo AGENTS.md §1 (STRATEGY_RULES §3 DOW-01…22, DEC-PACK, DECISIONS, OPEN_QUESTIONS, ROADMAP, TEST_REPORT, TECHNICAL_SPEC §6, DATA_CONTRACTS §3–4/§10, RULE_TRACEABILITY) và code/test `market_data/`, `strategy/swing/`. Context 03 chưa có biên bản nghiệm thu chính thức; chủ dự án gửi Prompt #07 → coi là cho phép bắt đầu Context 04 trên dữ liệu offline.
- Package `src/gold_forecast/strategy/dow/`: `models.py`, `settings.py`, `classifier.py`, `reaction.py`, `fsm.py`, `engine.py`, `snapshot.py`, `__init__.py`; mục `dow` trong `configs/strategy.yaml`; `docs/dow_engine.md`.
- Test: `tests/dow_fixtures.py` + 6 file `tests/test_dow_*.py` (495 test) + `test_project_structure.py` (+8 module).
- **Lỗi tìm ra khi viết test và đã sửa trước bàn giao:** kiểm tra resume chỉ so `swing_id` (khóa theo `pivot_time`) nên không thấy pivot đổi nến xác nhận → nay so cả nội dung pivot (`test_changed_pivots_on_unchanged_bars_block_the_resume`).
- Kiểm chứng tạm (script ngoài repo, chỉ đọc `data/raw`): 3 000 nến thật H1 và H4 → replay từng nến 400 nến cuối = batch (0 sai khác); `updated_protection` và `prior_protection` cho cùng lịch sử chuyển trạng thái; H1: 15 sự kiện đổi trạng thái, H4: 16; RETAINED xảy ra 5 lần (H1) / 2 lần (H4).
- Tài liệu: DECISIONS (D-014 PROPOSED), OPEN_QUESTIONS (C.1 Q-101, J, J.1), RULE_TRACEABILITY (1.2b SWING-013, 1.3, 1.9, 4.6), TEST_REPORT, ROADMAP (04 IMPLEMENTED – REVIEW PENDING), TECHNICAL_SPEC §6.6, DATA_CONTRACTS §3–4, CLAUDE.md, `strategy/__init__.py`, file này.

**Quyết định áp dụng**: DOW-01…06, DOW-11…22, SWING-012/013/019/022. Không rule LOCKED nào bị sửa; giá trị LOCKED được kiểm tra khi load. Diễn giải mới: D-014 (PROPOSED) – thứ tự cùng nến (cấu hình), giữ mốc khi HH/LL không có HL/LH ngay trước, cả hai pivot của cặp sau nến phá, secondary reaction mô tả, Close vẫn kiểm tra trên nến ATR tạm dừng.

**Khác biệt so với mô tả prompt** (repository thắng): Prompt #07 §6 gọi EH/EL là "Extreme High/Low"; trong repository EH/EL = **Equal High/Low** (DOW-11, SWING-019). Cực trị cấu trúc được xuất riêng (`latest_high`, `latest_low`, `latest_impulse`). Prompt gợi ý vị trí `src/gold_forecast/dow/`; ENG-10/DEC-AGENT-001 quy định `strategy/dow/` → dùng `strategy/dow/`.

**Test**: `pytest` 1304 passed, 6 skipped; Dow `-W error` 495 passed; ruff PASS.

**Vấn đề tồn tại**: Q-101 (D-014); Q-028 một phần (nhận diện secondary reaction); ATR PARITY UNVERIFIED (SWING-017); Q-097 (runtime 08); Q-098; Python 3.11 (Q-096). Chưa commit.


### 2026-11-17 – Ghi nhận DEC-LEV-001 – Binance Futures leverage (chỉ tài liệu)

**Đã làm**
- Lưu nguyên văn yêu cầu của chủ dự án thành [docs/decisions/DEC-LEV-001.md](decisions/DEC-LEV-001.md) (kèm ghi chú đối chiếu: ý nghĩa công thức, signal-only, xung đột mẫu tin).
- STRATEGY_RULES: mục 7.2 LEV-001…LEV-004 và TG-10 (LOCKED), mẫu tin bổ sung (mẫu gốc giữ để lưu vết), lịch sử phiên bản. Không đổi rule LOCKED nào khác; TG-02/TG-03 giữ nguyên văn.
- DECISIONS (DEC-LEV-001), OPEN_QUESTIONS (G.1: Q-099, Q-100; bảng J, J.1), DATA_CONTRACTS (§8.1 `FuturesLeverage`, trường `rr`/`leverage` của `TradeSignal`, mẫu §9.1, ma trận §10), TECHNICAL_SPEC (§1, §9.1 hàm leverage + ví dụ tính tay, §10, §11, §13 config `futures_leverage`, §15), ROADMAP (Context 07/08/09), RULE_TRACEABILITY (1.14, 4.5), AGENTS.md (danh sách bản ghi quyết định), CLAUDE.md, file này.
- **Không** sửa code, config, test; Swing Engine (Context 03) không bị ảnh hưởng.

**Xung đột đã ghi**: mẫu tin Telegram LOCKED 6 trường ("không có trường nào khác") ↔ yêu cầu hiển thị thêm Leverage và R:R → xử lý theo quyết định mới hơn của chủ dự án (TG-10).

**Lưu ý cho Context 07–09**: với SL hẹp, leverage lý thuyết rất lớn (ví dụ entry 3002, SL 2996 → ≈ 500x), có thể vượt mức tối đa sàn cho phép → Q-100. Giá Entry trong vùng → Q-099.


### 2026-11-17 – Context 03, Prompt #06 – Review, kiểm thử & nghiệm thu Swing Engine

**Đã làm**
- Đầu phiên: hoàn tất phần tài liệu còn dở của Prompt #05 (TEST_REPORT, nhật ký #05), chạy lại `pytest` (782 passed, 6 skipped).
- Review toàn bộ `strategy/swing/` đối chiếu SWING-001…023, DEC-SWING-001/002, DEC-AGENT-001. Xác nhận: hai máy trạng thái độc lập (k 1.5/3.0 kiểm tra từ config LOCKED), High/Low thật + xác nhận bằng Close, ATR SMA-14 từ Market Data, không xác nhận trên nến cập nhật cực trị, ứng viên đối diện từ nến sau, PENDING tách khỏi CONFIRMED, pivot bất biến, không phụ thuộc MT5/Telegram/tầng sau.
- **Sửa 3 lỗi** (test hồi quy fail → pass): R1 `mode` mặc định `HISTORICAL` → bắt buộc (fail closed, Q-097); R2 sai số float ở biên equal (`100.2 − 100.0 > 0.2`) → so ở độ chính xác tick chuẩn hóa; R3 manifest gắn `symbol_spec` (tick size) → `manifest_symbol_spec_mismatch`.
- Test mới `tests/test_swing_review.py` (19) + tăng cường bất biến SWING-007 và cấm `binance`/`ccxt` trong Swing. Kiểm chứng lại 3 000 nến thật H1/H4: replay = batch, 0 repaint, 0 look-ahead.
- Tài liệu: TEST_REPORT, RULE_TRACEABILITY (1.2b, 4.4), ROADMAP (03 READY FOR OWNER ACCEPTANCE), DECISIONS (D-013 #12–14), OPEN_QUESTIONS (Q-098 g, h), TECHNICAL_SPEC §5.3, swing_engine.md, CLAUDE.md, file này (trạng thái, chỉ dẫn Context 04).

**Khác biệt so với mô tả prompt** (rule LOCKED thắng): Prompt #06 yêu cầu "đoạn H4 thiếu nến kể cả WARNING không được đưa vào quyết định ATR/swing". SWING-023 (LOCKED) lại chấp nhận gap `unclassified` trong lịch sử **đã qua kiểm tra chất lượng**. Cách xử lý: `LIVE` → `BLOCKED` (fail closed), `HISTORICAL` → chấp nhận + ghi `gaps` + cờ trên pivot; `mode` nay bắt buộc nên không thể vô tình dùng đường lịch sử cho dữ liệu live.

**Test**: `pytest` 801 passed, 6 skipped; Swing `-W error` 103 passed; ruff PASS.

**Vấn đề tồn tại**: SWING-017 ATR parity UNVERIFIED; Q-097 tại nguồn; Q-098; Q-095, Q-096, Q-074 không đổi.


### 2026-11-17 – Context 03, Prompt #05 – Swing Engine V1.1 (triển khai)

**Đã làm**
- Đọc tài liệu theo AGENTS.md §1 (STRATEGY_RULES SWG/SWING-001…023, DEC-SWING-001/002, DEC-AGENT-001, DECISIONS, OPEN_QUESTIONS, TECHNICAL_SPEC §5/§13, DATA_CONTRACTS §1–2, market_data.md §8) và code `market_data/`. Chủ dự án cho phép bắt đầu Context 03 trên dữ liệu offline/replay; Context 02 chưa đủ điều kiện live.
- Package `src/gold_forecast/strategy/swing/` (vị trí theo DEC-AGENT-001 Q-008): `zigzag.py` (state machine thuần một cấp: BOOTSTRAP run_high/run_low → SEEK_HIGH/SEEK_LOW, xác nhận bằng Close, không xác nhận trên nến cập nhật cực trị, ứng viên đối diện từ nến sau, tạm dừng khi ATR không dùng được), `engine.py` (`SwingEngine.update`, `detect_swings`, `provision_swing_manifest`, `GapPolicy`, chế độ `HISTORICAL`/`LIVE`), `models.py` (`SwingPivot` vs `SwingCandidate`), `settings.py` (kiểm tra giá trị LOCKED), `snapshot.py` (checkpoint JSON + hash chain), `equality.py` (SWING-009/019).
- `configs/strategy.yaml` (mục `swing`), `config.load_strategy_config`; `docs/swing_engine.md`; D-013 (PROPOSED), Q-098.
- Test: 6 file `tests/test_swing_*.py` + `tests/swing_fixtures.py` (84 test), `test_project_structure.py` (+9).
- Tài liệu: RULE_TRACEABILITY (1.2b, 4.3), TEST_REPORT, ROADMAP (Context 03 IN PROGRESS), DECISIONS (D-013), OPEN_QUESTIONS (B.2 Q-098, J, J.1), TECHNICAL_SPEC §5.3, DATA_CONTRACTS §2, CLAUDE.md, file này.

**Quyết định áp dụng**: SWG-01…04, SWING-001…023, DOW-20 (phía Swing). Không rule LOCKED nào bị sửa; giá trị LOCKED được kiểm tra khi load config. Thiết kế mới: D-013 (PROPOSED).

**Test**: `pytest` 782 passed, 6 skipped; Swing `-W error` 84 passed; ruff PASS. Replay = batch trên 3 000 nến thật H1/H4 (script tạm). Chi tiết: TEST_REPORT.

**Vấn đề tồn tại**: ATR PARITY UNVERIFIED (SWING-017); Q-097 tại nguồn (runtime 08); Q-098 chờ xác nhận; Q-095, Q-096 không đổi. Prompt #05 bị ngắt giữa chừng do giới hạn phiên; phần tài liệu cuối (TEST_REPORT, file này) được hoàn tất ở đầu phiên Prompt #06.


### 2026-11-17 – Context 02, Prompt #04 – Market Data Validation, Hardening & Handoff

**Đã làm**
- Review toàn bộ `market_data/` theo rule LOCKED (read-only, nến đóng, H4 trực tiếp, `BrokerClock`, không look-ahead, không ffill, retry có giới hạn, fail closed). Không viết lại module đúng.
- Sửa / làm chắc: (1) `service.sync_history` – lỗi mất kết nối giữa chừng nay được thử lại trong `connection.max_attempts` với kết nối lại (trước đó là đường lấy dữ liệu duy nhất không có retry); lỗi dữ liệu không thử lại; không ghi gì khi chưa xong. (2) `models.CandleSeries` – kiểm tra hợp đồng khi tạo (UTC, tăng dần, không trùng, `quality` dùng được và đúng symbol/timeframe). (3) `manifest.new_manifest` – `warmup_bars` mặc định `DEFAULT_WARMUP_BARS = 250` (SWING-015, DATA_CONTRACTS §1.3). (4) `market_data/__init__` export `is_usable_atr`, API manifest, `SymbolSpecificationMismatchError`. (5) Comment `configs/base.yaml`: lịch nghỉ mới của broker có hiệu lực từ 2026-03-30 (dữ liệu thật), không phải "April".
- MT5 thật (MetaQuotes-Demo): `scripts/10_market_data.py` (2 lần), `pytest --run-mt5 tests/integration` 6/6, `--sync` H1 + H4. Phân tích chỉ đọc trên `data/raw`: H4 broker = H1 gom theo khối 4h giờ server (10 637/10 637, 0 sai khác); tuần DST lệch; Good Friday; các thứ Sáu đóng sớm thật.
- Test mới: `test_market_data_boundaries.py` (14: DST Mỹ/EU, thứ Sáu đóng sớm, ngày lễ, đồng bộ H1/H4, ATR H1/H4 độc lập – lịch dựng tay theo dữ liệu thật), `test_market_data_sync.py` (8: mất kết nối giữa `sync_history`), + 2 test hợp đồng (CandleSeries, warm-up 250).
- Tài liệu: TEST_REPORT, RULE_TRACEABILITY (4.2 + dòng ENG-20…25, ENG-30…32, SWING-009, SWING-023, DOW-20), OPEN_QUESTIONS (Q-097; ghi chú Q-095, Q-096), ROADMAP, market_data.md (mục 8 interface Context 03), CLAUDE.md, file này. DECISIONS không đổi (không có quyết định mới được phê duyệt; D-012 vẫn PROPOSED).

**Quyết định áp dụng**: không quyết định mới. Giữ `quote.max_age_seconds = null` (Q-074) → quote `FRESHNESS_UNKNOWN`, không bao giờ `VALID`. ATR PARITY UNVERIFIED → live alert tắt. Không tạo script MQL5 (chủ dự án chưa yêu cầu).

**Vấn đề tồn tại**: Q-097 (lịch sử chưa đồng bộ lúc terminal khởi động – quan sát thật, chưa có test tái hiện); parity ATR (SWING-017); Python 3.11 (Q-096); ngày lễ broker → `STALE` khi live; không có timeout theo lệnh đọc MT5. Terminal MT5 do lần chạy đầu khởi động vẫn đang mở.


### 2026-11-17 – Context 02, Prompt #03 – Market Data Engine

**Đã làm**
- Đọc tài liệu bắt buộc theo AGENTS.md; đối chiếu Prompt #03 với rule LOCKED. Mâu thuẫn ghi nhận: Prompt #03 đề xuất ATR Wilder "nếu đặc tả chưa chọn phương pháp khác" – đặc tả đã chọn SMA của 14 TR (SWING-016 LOCKED) → dùng SMA, Wilder bị từ chối. AGENT_HANDOFF cũ xếp ATR vào Context 03, Prompt #03 yêu cầu ATR ở Market Data → đặt ở `market_data/atr.py` (D-012, Q-095).
- Package `src/gold_forecast/market_data/`: `models` (Timeframe, Candle, CandleSeries, SymbolSpecification, MarketQuote, RawTick, CandleValidationResult), `timeframes` (nến đã đóng, lưới giờ server, đồng bộ H1/H4), `validation` (mã lỗi, gap theo khoảng, dữ liệu cũ SWING-023, quote), `atr` (SWING-016), `adapters` (`MarketDataSource`, `MT5MarketDataSource`, `ReplayMarketDataSource`), `service` (`MarketDataService`, retry có giới hạn, `sync_history`), `settings`, `manifest` (DOW-20).
- Sửa `data/`: `mt5_client` (`MT5ConnectionLostError` theo mã IPC, `symbol_properties`, `latest_tick`, `fetch_latest_rates` = `copy_rates_from_pos`, `is_alive`, `BrokerClock.utc_index_to_server` / `server_epoch_to_utc`; `resolve_symbol` không báo nhầm "không có symbol" khi mất kết nối), `quality` (`misaligned_to_bar_grid`, `validate_ohlcv(grid_clock=)`), `cleaning` (lưới theo giờ server, `CleaningSettings.broker_clock`, H4 không có clock → lỗi rõ ràng), `collect` (truyền clock cho kiểm tra lưới), `config` (`load_market_data_config`).
- `configs/market_data.yaml`; `scripts/10_market_data.py`; `docs/market_data.md`.
- Test: 6 file mới + `tests/md_fixtures.py` + integration `mt5_live`; mở rộng `FakeMT5` (spec, tick, `copy_rates_from_pos`, theo timeframe, mất kết nối); test tĩnh toàn repo `tests/test_trading_safety.py`.
- Tài liệu: DECISIONS (D-012), OPEN_QUESTIONS (Q-095, Q-096), RULE_TRACEABILITY (4.1), TEST_REPORT, ROADMAP, file này, architecture.md, CLAUDE.md.

**Quyết định áp dụng**: SWING-016 (ATR), SWING-020/023 (phía dữ liệu), ENG-20…25, ENG-50/53/54, DEC-PACK §5 (H4 trực tiếp), Q-092 (tick qua BrokerClock), ENG-15 (`quote.max_age_seconds = null` → fail closed). Đề xuất mới: D-012 (PROPOSED).

**Vấn đề tồn tại**: chưa chạy với terminal thật; parity ATR chưa chạy; Python 3.11 không có (Q-096); không có timeout theo lệnh đọc MT5 (API đồng bộ); ngày lễ broker không có trong lịch → `STALE` khi live (an toàn nhưng có thể chặn tín hiệu cả ngày lễ).


### 2026-11-17 – Context 01, Prompt #02 – Finalize Strategy Specification & Context Handoff

**Đã làm**
- Đọc toàn bộ tài liệu bắt buộc; đối chiếu Prompt #02 (Swing V1.0, Dow V1.1, Trendline/Entry V1.1, Risk V1.1, signal-only) với STRATEGY_RULES. Mọi nội dung của Prompt #02 đều đã có rule LOCKED tương ứng, **không** phát hiện mâu thuẫn. Các chi tiết triển khai Swing (warm-up 250, ATR SMA, ngưỡng parity, state machine, thứ tự cùng nến, ATR pivot mới hơn, phục hồi dữ liệu) có bằng chứng phê duyệt là DEC-SWING-002, nên giữ LOCKED.
- Theo ủy quyền của chủ dự án (*"các câu hỏi còn lại bạn tự quyết định"*), ghi [DEC-AGENT-001](decisions/DEC-AGENT-001.md): Q-091, Q-092, Q-093, Q-094, SWING-OPEN-06, SWING-OPEN-07, Q-008, Q-090 → rule SWING-021…023, TREND-007, RISK-011…013 (LOCKED by delegation) và cập nhật ENG-01, ENG-10, ENG-20, ENG-25, ENG-54.
- Ghi chú giá trị mặc định V1.1 (chưa chứng minh tối ưu) vào STRATEGY_RULES 7.1.
- DATA_CONTRACTS: thêm `MarketQuote`, `SymbolSpecification`, `AnalysisManifest`; dòng signal-only, live = backtest; chuẩn hóa trạng thái. TECHNICAL_SPEC: cập nhật theo DEC-AGENT-001, phần còn chặn, config mẫu.
- OPEN_QUESTIONS: đóng 8 câu, viết lại bảng J và thêm J.1 (ảnh hưởng theo context); các câu không được ủy quyền giữ nguyên mở.
- RULE_TRACEABILITY, architecture.md (§6.2 đã chốt, §6.3, §6.8), AGENTS.md, ROADMAP (Context 01 COMPLETED, Context 02 READY), TEST_REPORT, CLAUDE.md, file này.
- Validation: xem TEST_REPORT mục Prompt #02.

### 2026-11-17 – Đồng bộ DEC-SWING-002 (SWING-OPEN-01…05) – chỉ tài liệu

**Đã làm**
- Lưu nguyên văn quyết định chủ dự án gửi thành [docs/decisions/DEC-SWING-002.md](decisions/DEC-SWING-002.md); thêm mục DEC-SWING-002 vào DECISIONS.
- STRATEGY_RULES mục 2.2: SWING-015…SWING-020 LOCKED (nguyên văn); cập nhật đoạn "Chưa chốt" của 2.1 (giữ đoạn gốc).
- OPEN_QUESTIONS: SWING-OPEN-02, 03, 04 RESOLVED; SWING-OPEN-01, 05 RESOLVED về quy tắc kèm phần dư → thêm SWING-OPEN-06, SWING-OPEN-07; Q-091 PARTIALLY RESOLVED; Q-092, Q-093, Q-094 giữ UNRESOLVED (nội dung khác quyết định); cập nhật bảng J và "Đã đóng".
- RULE_TRACEABILITY: SWING-015…020 (test dự kiến), cập nhật lý do BLOCKED của SWG/SWING/DOW-20/ENTRY-003/RISK-001/RISK-008, thống kê. TECHNICAL_SPEC: §1, §2.1, §5 (ATR SMA, parity, state machine, khởi tạo, equal, dữ liệu lỗi), §9, §13 config, §14, §15. ROADMAP, TEST_REPORT.
- Không sửa source code, config, test.

**Mâu thuẫn còn tồn tại**: Q-092 (thời gian MT5 – giữ `BrokerClock`), Q-093 (TREND-001/005), Q-094 (RISK-005/006) – không thuộc phạm vi DEC-SWING-002. Không phát hiện mâu thuẫn giữa DEC-SWING-002 và rule LOCKED. Ghi nhận: ngưỡng SWING-017 được chủ dự án viết là "đề xuất"; DEC-SWING-002 chỉ quy định ATR cho Swing – ATR14 trong ENTRY-003/RISK-001/RISK-008 dùng cùng chuẩn là diễn giải PROPOSED.

### 2026-11-17 – Đồng bộ DEC-PACK-DOW-TREND-RISK-2026-11-17 (Vòng 2–4) – chỉ tài liệu

**Đã làm**
- Lưu nguyên văn gói quyết định chủ dự án gửi thành [docs/decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md); thêm mục vào DECISIONS (kèm danh sách xung đột).
- STRATEGY_RULES: 3.1 DOW-11…22, 4.1 TREND-001…006, 5.1 ENTRY-001…008, 7.1 RISK-001…010, TG-08, TG-09 – LOCKED, văn bản giữ nguyên tiếng Anh. SUPERSEDED: GEN-06, DOW-07…10, TL-07, ENT-07, ENT-09, SL-01…03, SL-05, TP-05; TG-07 thu hẹp. Rule LOCKED cũ giữ nguyên văn.
- OPEN_QUESTIONS: đánh dấu 30 câu CLOSED, 10 câu đóng một phần (giữ nguyên văn câu gốc), SWING-OPEN-01 đóng một phần (DOW-20); thêm Q-092, Q-093, Q-094; viết lại bảng phân loại J; bảng "Đã đóng".
- RULE_TRACEABILITY: trạng thái rule cũ, bảng 1.9–1.13 (38 rule mới → module → test dự kiến), thống kê.
- TECHNICAL_SPEC: viết lại theo V1.1 (vòng chạy đa khung + Touch Monitor, FSM Dow, trendline, entry, risk, config mẫu với giá trị LOCKED, test, phần còn chặn). DATA_CONTRACTS: mục 3–9 theo V1.1 (TrendState 4 trạng thái, EH/EL, Trendline 3 neo + phiên bản, CorrectionZone 3 vùng con, EntryCandidate dải Ask/Bid + hết hạn, RiskPlan chi phí, TradeSignal tại lúc chạm). architecture.md: mục 6.8.
- ROADMAP, AGENTS.md (danh sách bản ghi quyết định), CLAUDE.md (dòng Status), TEST_REPORT.
- Không sửa source code, config, test.

**Xung đột / điểm cần xem** (chi tiết: DECISIONS mục DEC-PACK): Q-092 thời gian MT5 (không áp dụng câu "UTC", giữ ENG-20); Q-093 TREND-001/005; Q-094 RISK-005/006; tên nguồn `HL_LH_RETEST` thay `HL_SUPPORT_RETEST`; ENTRY-007 đòi hỏi theo dõi quote live (kiến trúc 6.8).

**Diễn giải của Agent (PROPOSED, ghi rõ trong TECHNICAL_SPEC)**: thứ tự xử lý pivot/Close cùng nến; dải dung sai chạm trendline = `h`; tâm vùng HL/LH retest = giá pivot; làm tròn "thận trọng"; kế hoạch Risk sơ bộ khi tạo + chốt khi chạm; giao vùng rỗng ≡ không chồng lấn.

### 2026-11-17 – Ghi nhận DEC-ARCH-002 – Signal-only architecture (chỉ tài liệu)

**Đã làm**
- Lưu nguyên văn quyết định chủ dự án gửi trong hội thoại thành [docs/decisions/DEC-ARCH-002.md](decisions/DEC-ARCH-002.md); thêm mục DEC-ARCH-002 vào DECISIONS.
- STRATEGY_RULES mục 1.1: ARCH-001…ARCH-008 LOCKED (củng cố GEN-04, TG-01, TG-06). ENGINEERING_RULES: ENG-53…ENG-57 LOCKED (nguyên tắc); chi tiết hiện thực do Agent viết (danh sách hàm cấm, đuôi file MQL, backtest không import client MT5) đánh dấu PROPOSED.
- architecture.md: §4 thêm ranh giới signal-only; mục mới §6.7 (sơ đồ một chiều MT5 → Python → Telegram, bảng được/không được phép).
- AGENTS.md mục 2: thêm chỉ thị cấm thực thi giao dịch, dừng và báo chủ dự án nếu yêu cầu đòi hỏi.
- Rà tài liệu: **không** tài liệu nào yêu cầu triển khai tự động đặt lệnh. Đã làm rõ: ROADMAP Context 02 (test ENG-53/54), 10 (backtest chỉ mô phỏng), 11 ("Deployment" = bot thông báo); Q-080 ("khớp lệnh" = mô phỏng), Q-081 ("vận hành" = bot thông báo); TECHNICAL_SPEC §1, §12.
- RULE_TRACEABILITY: mục 1.1a (ARCH-001…008), dòng ENG-53…57, thống kê.
- OPEN_QUESTIONS: thêm Q-091 (IMPORTANT).
- Không sửa source code, config, test.

**Phát hiện**
- Code hiện chỉ gọi hàm MT5 đọc (`initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`, `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range`); không có file MQL trong repo. Test quét toàn repo vẫn chưa có (Context 02).
- `README.md` (đang có thay đổi chưa commit của người dùng) vẫn ghi phạm vi nghiên cứu cũ "không tạo tín hiệu BUY/SELL" – không phải yêu cầu đặt lệnh, nhưng lỗi thời so với D-001; **không sửa** để tránh đè thay đổi của người dùng, chờ Q-001.
- Q-091: kiểm tra parity `iATR` (SWING-OPEN-02) cần giá trị từ MT5, mà gói Python không đọc được chỉ báo; script MQL5 *chỉ đọc* chưa được ARCH-003 nêu rõ → cần chủ dự án quyết định.

### 2026-11-17 – Đồng bộ quyết định Swing V1.0 (DEC-SWING-001) – chỉ tài liệu

**Đã làm**
- File quyết định `SWING_V1_DECISION.md` **không có trong workspace**; nội dung được chủ dự án đính kèm nguyên văn trong hội thoại và được lưu nguyên văn thành [docs/decisions/DEC-SWING-001.md](decisions/DEC-SWING-001.md) (không viết lại từ trí nhớ).
- STRATEGY_RULES: thêm mục 2.1 Swing V1.0 (SWING-001…014 LOCKED, công thức xác nhận, quy tắc dữ liệu); SWG-05 → SUPERSEDED; các mục SWING-OPEN chỉ được trỏ tới, không ghi là luật. Không đổi rule Dow/Trendline/Entry/SL/TP/Telegram.
- DECISIONS: thêm DEC-SWING-001; D-009 ghi chú "bị thay một phần" (nhóm ID `SWING-xxx`).
- OPEN_QUESTIONS: cột trạng thái cho Q-010…Q-018 (câu gốc giữ nguyên văn), bảng B.1 SWING-OPEN-01…05, cập nhật phân loại J, ghi chú K.1, bảng "Đã đóng".
- RULE_TRACEABILITY: mục 1.2a (14 rule → module → test dự kiến, đều chưa implemented/tested); cập nhật SWG-01…05, ánh xạ ID, thống kê.
- AGENTS.md: thêm **một** đoạn bắt buộc đọc STRATEGY_RULES / DECISIONS / OPEN_QUESTIONS / `docs/decisions/` trước khi sửa Swing, Dow, Entry.
- Đồng bộ các chỗ còn ghi swing là UNRESOLVED: TECHNICAL_SPEC (§1, §5.3, §6.2, §6.4, §13, §15), DATA_CONTRACTS (SwingPoint, LabeledSwing), ROADMAP (Context 03), REPOSITORY_AUDIT (ghi chú cập nhật §3.A).
- Không sửa source code, config, test.

**Phát hiện**
- `features/indicators.atr` = Wilder RMA trên True Range "gap-aware" → không được coi là `iATR` MT5 (SWING-002) khi chưa có parity (SWING-OPEN-02).
- SWING-009 cần `tick_size` của symbol – Market Data chưa thu thập (audit mục 2.1).
- Tên trường: DEC-SWING-001 dùng `type`, `confirmed_time`; DATA_CONTRACTS (PROPOSED) dùng `kind`, `confirmed_at` – đã ghi tương đương, thống nhất tên khi triển khai.

### 2026-11-17 – Context 01, Prompt #01 – Repository Audit & Technical Specification

**Đã làm**
- Đọc AGENTS.md và toàn bộ tài liệu bắt buộc; xác nhận các kết quả bàn giao của Prompt #00 (REPOSITORY_AUDIT §1.4). Q-001/Q-003/Q-007 chưa được trả lời – audit vẫn tiến hành vì không phụ thuộc, kết luận phạm vi ghi rõ phụ thuộc.
- Audit thực tế repository (14 hạng mục): không có module swing / Dow / trendline / S&R / Entry / Risk / Signal / Telegram / backtest chiến lược. Hạ tầng Market Data tái sử dụng được cho H1.
- **Phát hiện kỹ thuật**: (1) `data/cleaning.py::row_violations` kiểm lưới nến trên UTC → loại toàn bộ nến H4 của broker hiện tại (kiểm chứng bằng tính toán trong bộ nhớ); `quality.validate_ohlcv` thì bỏ qua kiểm tra lưới khi `bar > 1h`. (2) Không lưu `digits`/`point`/nguồn giá của symbol. (3) Test cấm hàm giao dịch chỉ quét `app/` + `dashboard/`, và cấm chữ `BUY`/`SELL` trong dashboard (ảnh hưởng Q-003). (4) Loader config không kiểm tra schema (ENG-14/15). (5) Logger chỉ ghi stderr.
- Viết đặc tả kỹ thuật, hợp đồng dữ liệu (9 đối tượng + thành phần), truy vết 55 rule + ENG + 7 yêu cầu ARC, kiến trúc module chi tiết; bổ sung 13 câu hỏi mới, phân loại 60 câu hỏi, phân tích phương án.

**File tạo mới**
- `docs/REPOSITORY_AUDIT.md`, `docs/TECHNICAL_SPEC.md`, `docs/DATA_CONTRACTS.md`, `docs/RULE_TRACEABILITY.md`

**File sửa**
- `docs/architecture.md`: viết lại mục 6 (kiến trúc module PROPOSED: sơ đồ, vị trí package, trách nhiệm/ranh giới, xử lý lỗi, trạng thái bền vững, ranh giới test); thêm 4 tài liệu mới vào bảng mục 7. Mục 1–5 giữ nguyên. (`docs/ARCHITECTURE.md` = file này trên Windows – D-008.)
- `docs/OPEN_QUESTIONS.md`: thêm Q-009, Q-017, Q-018, Q-028, Q-029, Q-033, Q-047, Q-066, Q-075, Q-076, Q-077, Q-090; mục J (phân loại), K (phân tích phương án), L (môi trường). Câu hỏi cũ giữ nguyên văn.
- `docs/DECISIONS.md`: thêm D-009, D-010, D-011 (PROPOSED).
- `docs/ROADMAP.md`, `docs/TEST_REPORT.md`, file này; `CLAUDE.md` (một dòng Status).
- **Không** sửa source code, config, test, notebook.

**Quyết định áp dụng**: không quyết định mới nào LOCKED. Đề xuất: D-009, D-010, D-011 (PROPOSED); D-007, D-008 vẫn PROPOSED.

**Vấn đề tồn tại**
- 32 câu hỏi CRITICAL chưa có câu trả lời → không engine chiến lược nào code được đúng luật. Context 02 chỉ cần Q-008, Q-009 (và nên có Q-090).
- Mọi tín hiệu SELL bị chặn bởi Q-022 (DOW-08). Đường vào UPTREND từ trạng thái khởi đầu chưa có (Q-023).
- Xung đột tiềm ẩn: dùng dải 1/3–2/3 làm điều kiện Entry sẽ mâu thuẫn DOW-04 "không bắt buộc hồi tối thiểu 1/3" (OPEN_QUESTIONS K.1, Q-040).
- `ENGINEERING_RULES.md` viết "ENG-20…ENG-29" nhưng chỉ định nghĩa tới ENG-26 (khoảng ghi danh từ Prompt #00, không ảnh hưởng nội dung).

**Test**: [TEST_REPORT.md](TEST_REPORT.md) – mục Prompt #01.

### 2026-11-17 – Context 00, Prompt #00 – Project Initialization & Governance

**Đã làm**
- Khảo sát repository: cấu trúc, `src/gold_forecast/*`, configs, scripts, tests, docs, `pyproject.toml`, `.env.example`, `.gitignore`, lịch sử Git, kết quả walk-forward. Không tìm thấy module Dow/swing/trendline/Telegram hay đặc tả V1 cho chúng.
- Tạo bộ tài liệu quản trị; phân loại luật LOCKED / PROPOSED / UNRESOLVED; ghi xung đột thay vì tự chọn.
- `/init` không được chạy vì `CLAUDE.md` đã tồn tại và chi tiết; cập nhật thủ công để tránh ghi đè nội dung.

**File tạo mới**
- `AGENTS.md`
- `docs/STRATEGY_RULES.md`, `docs/ENGINEERING_RULES.md`, `docs/DECISIONS.md`, `docs/OPEN_QUESTIONS.md`, `docs/ROADMAP.md`, `docs/AGENT_HANDOFF.md`, `docs/TEST_REPORT.md`

**File sửa**
- `CLAUDE.md`: thêm mục *Governance* trỏ tới AGENTS.md; cập nhật mục *Project* / *Scope limits* theo D-001 (giữ lệnh cấm đặt lệnh); thêm dòng trạng thái signal bot ở *Status*. Phần còn lại giữ nguyên.
- `docs/architecture.md`: thêm ghi chú đầu file; viết lại mục 4 (phạm vi cũ/mới); thêm mục 5 (thành phần tái sử dụng), 6 (kiến trúc mục tiêu – PROPOSED), 7 (bảng tài liệu quản trị). Mục 1–3 giữ nguyên.
- Không sửa source code, config, test.

**Quyết định áp dụng**: D-000 (SUPERSEDED), D-001…D-006 (LOCKED), D-007, D-008 (PROPOSED).

**Vấn đề tồn tại**
- Xung đột phạm vi cũ/mới (Q-001) – đã sửa tài liệu theo D-001 nhưng cần chủ dự án xác nhận.
- `docs/ARCHITECTURE.md` không được tạo vì trùng tên với `docs/architecture.md` trên Windows (D-008, Q-006).
- Working tree có thay đổi **chưa commit từ trước Prompt #00** (Stage 7 walk-forward: `src/gold_forecast/walk_forward/`, `scripts/07_*.py`, `scripts/08_*.py`, `configs/walk_forward.yaml`, `docs/walk_forward_validation.md`, `notebooks/05_*`, `tests/test_wf_*.py`, `tests/test_diebold_mariano.py`, `tests/wf_fixtures.py`, `artifacts/walk_forward/`; và sửa đổi ở `.gitignore`, `README.md`, `app/views/prediction.py`, `configs/dashboard.yaml`, `docs/dashboard.md`, `src/gold_forecast/config.py`, `src/gold_forecast/dashboard/settings.py`, `tests/test_dashboard_app.py`, `tests/test_project_structure.py`, một phần `CLAUDE.md`). Nên commit riêng trước (Q-007).
- `.venv` hiện chạy Python **3.13.7**, trong khi mục tiêu là 3.11 (ENG-01). Test vẫn pass; cần quyết định có tạo lại venv 3.11 không.
- README chưa được cập nhật theo định hướng mới (để dành Context 01 sau khi Q-001 được xác nhận).

**Test**: xem [TEST_REPORT.md](TEST_REPORT.md) – mục 2026-11-17.

## Lưu trữ – chỉ dẫn cũ (đã thực hiện)

### Chỉ dẫn cho Context 05 – Prompt #10 (viết ở Prompt #09; đã thực hiện ở Prompt #10, 2026-11-17)

**Trạng thái:** Prompt #09 IMPLEMENTED – READY FOR REVIEW. Xem nhật ký #09 bên dưới, [TEST_REPORT.md](TEST_REPORT.md) và [trendline_engine.md](trendline_engine.md).

**Đọc trước Prompt #10:**
- Rule: TL-01…06, TREND-001…011 ([STRATEGY_RULES.md](STRATEGY_RULES.md) §4, §4.1), DOW-22.
- Quyết định: [DEC-TREND-001](decisions/DEC-TREND-001.md), [D-015](DECISIONS.md), Q-102.
- Hợp đồng dữ liệu: DATA_CONTRACTS §5 (phần "Hiện thực"); TECHNICAL_SPEC §7, §7.1.

**Public API** (`gold_forecast.strategy.trendline`):

| Nhóm | Thành phần |
|---|---|
| Engine | `TrendlineEngine(settings, snapshot).update(series, swing_result, dow_result)`, `analyze_trendlines(...)` |
| Kết quả | `TrendlineRunResult`: `lines`, `candidates`, `events`, `state`, `state_at(T)`, `active_line`, `line`, `events_for`, `bar_index_at`, `next_bar_index`, `snapshot`, `live_alerts_allowed` |
| View tại T | `TrendlineState`: `active_bull/bear`, `candidate_bull/bear`, `lines`, `dow_trend`, `last_close`, `status`, `usable` |
| Đối tượng | `Trendline` (`value_at`, `at`, `available_at`, `version`, `status`, `status_reason`), `TrendlineCandidate`, `AnchorTriple`, `TrendlineEvent` |
| Bộ lọc / chạm | `trend_filter(state, Side, tick)`, `assess_touch(line, bar_index, probe, last_close, h, tick)`, `position(...)` |
| H1/H4 | `timeframe_context(h1_tl, h4_dow, T)` + `Alignment` |
| Snapshot / cấu hình | `save/load_trendline_snapshot`, `load_trendline_settings` |

**Prompt #10 cần làm (chỉ Trendline, không Entry/Risk/Signal/Telegram):**

1. **Review code** theo TREND-001…011. Kiểm tra thứ tự 5 bước trong `machine.py`, cửa sổ Close phá (D-015 #3), `_trend_after`, `state_at`, snapshot/resume, và kiểm tra đầu vào fail closed.
2. **Test biên bổ sung:**
   - Close phá đúng trên nến xác nhận pivot kế tiếp (bước 1 trước bước 2).
   - Đường sinh và bị phá cùng nến.
   - Đường BULL và BEAR cùng ACTIVE (hiếm nhưng không bị cấm khi Dow chỉ một chiều – kiểm tra TREND-009 có loại hết không).
   - Tick 0.1 / 0.25 và giá ngoài lưới.
   - Symbol khác XAUUSD.
   - Prefix 100/200/300 nến.
   - Snapshot ở **mọi** nến của kịch bản T/S.
   - `bar_index_at` sát biên open/close.
3. **Đối chiếu dữ liệu thật** (chỉ đọc). Script mẫu trong scratchpad Prompt #09 (`tl_e2e_real.py`, không thuộc repo, có thể đã bị xóa): mỗi đường khớp nến/pivot/Dow, replay dài hơn 60 nến.
4. **Hiệu năng:** `update` ~0,17 s/nến trên 40k nến (hash chain). Ghi nhận cho Context 10, không tối ưu nếu không cần.
5. **Hỏi chủ dự án Q-102** (D-015) và nghiệm thu Context 05. Sau đó cập nhật TEST_REPORT, RULE_TRACEABILITY, ROADMAP, file này.

**Đầu vào cho Context 06 (Entry) đã có:**
- đường ACTIVE + `value_at(next_bar_index)` (vùng `TRENDLINE_INTERACTION`, ENTRY-003);
- `trend_filter` (TREND-005);
- `assess_touch` với `h`;
- `timeframe_context` (ENTRY-006 data);
- `Trendline.version` / `trendline_id` để snapshot (ENTRY-008);
- sự kiện `LINE_BREAK` / `LINE_INACTIVE_DOW` / `LINE_SUPERSEDED` cho ENTRY-005 ("active mandatory trendline filter becomes invalid").

**Giới hạn còn tồn tại:**
- SWING-017 ATR parity UNVERIFIED (live tắt);
- Q-097, Q-096, Q-098, Q-102;
- `TOUCH` chưa có sự kiện;
- backtest từng nến O(n²) (Context 10).


### Chỉ dẫn cho Context 05 – Prompt #09 (viết ở Prompt #08; đã thực hiện ở Prompt #09, 2026-11-17)

**Trạng thái Context 04:** READY FOR ACCEPTANCE (offline) sau Prompt #08 – xem nhật ký Prompt #08 và [TEST_REPORT.md](TEST_REPORT.md). Chưa DONE: chờ chủ dự án nghiệm thu + trả lời Q-101 (D-014). Live alert vẫn DISABLED (SWING-017 ATR PARITY UNVERIFIED, Q-097).

**Rule phải đọc trước Context 05:** TL-01…TL-06, TREND-001…TREND-007 ([STRATEGY_RULES.md](STRATEGY_RULES.md) §4, §4.1), DOW-22 (trendline không đổi Dow), TL-05 (phá cấu trúc Dow chỉ theo Close + Protected), SWING-012/013 (chỉ pivot STRUCTURAL đã xác nhận, từ `confirmed_time`), TECHNICAL_SPEC §7, DATA_CONTRACTS §5, §10 (`Trendline.available_at`), DEC-AGENT-001 §3 (TREND-007). Q-030…Q-033 đã đóng; dải dung sai chạm `touch_band` vẫn PROPOSED (TECHNICAL_SPEC §13, = `h` của ENTRY-003 – cần chủ dự án xác nhận khi triển khai).

**Đầu vào Context 05 có thể dùng (đã kiểm chứng offline):**

| Cần | Nguồn | Ghi chú |
|---|---|---|
| Nến đóng H1 (và H4 nếu cần) | `CandleSeries` (Market Data) | UTC, tăng dần, không trùng, chỉ nến đóng; H4 tải trực tiếp từ broker |
| Neo trendline (L1, H1, L2 / H1, L1, H2) | `SwingRunResult.structural.confirmed(as_of)` → `SwingPivot` (`price`, `pivot_time`, `pivot_bar_index`, `confirmed_time`, `confirmation_bar_index`, `swing_id`) | Trục số nến **thực** = `pivot_bar_index` (TREND-003); chỉ dùng từ `confirmed_time` (TREND-006) |
| Nhãn cấu trúc | `MarketStructure.labeled_swings` (`LabeledSwing`: `label` HH/HL/LH/LL/EH/EL/FIRST, `labeled_at`, `difference`, `epsilon`) | **Lưu ý cho #09:** TREND-001 viết "L2 > L1" (so giá). Nhãn HL của Dow dùng dung sai equal (DOW-11) nên một L2 cao hơn L1 trong epsilon là **EL**, không phải HL. Chọn so giá strict hay dùng nhãn HL là câu hỏi cho chủ dự án – không tự quyết |
| Hướng Dow H1 / H4 tại `T` | `DowRunResult.structure_at(T)` → `trend_state`, `direction_available` (READY + UP/DOWN); H4 tại `T` của H1 chỉ dùng nến H4 đã đóng | TREND-004: Dow rời hướng tương ứng → vô hiệu đường; dùng `state_history()` (sự kiện có `event_time`) để biết thời điểm rời hướng |
| Protected HL/LH | `structure.active_protection` (chỉ ACTIVE trong UP/DOWN), `protected_hl` / `protected_lh` (bản ghi mới nhất, xem `status`) | Không dùng để dựng trendline; Entry/Risk dùng (Context 06/07) |
| TRANSITION / UNDETERMINED | `trend_state` | Không đường hoạt động, không tín hiệu (DOW-16, DOW-21, TREND-004) |
| Snapshot / restart | `DowSnapshot` + `SwingSnapshot` | Trendline cần checkpoint riêng nếu có trạng thái (phiên bản đường, TREND-004) |

**Public API Dow** (`gold_forecast.strategy.dow`): `DowEngine(settings, swing_settings, snapshot).update(series, swing_result)`, `analyze_dow(...)`, `DowRunResult` (`structure`, `structure_at`, `state_history`, `events`, `labeled_swings`, `protected_swings`, `status`, `reasons`, `snapshot`, `live_alerts_allowed`), `MarketStructure`, `TrendState`, `DowStatus`, `LabeledSwing`, `ProtectedSwing`, `StructureEvent`, `Impulse`, `SecondaryReaction`, `load_dow_settings`, `save_dow_snapshot` / `load_dow_snapshot`. Hướng dẫn: [dow_engine.md](dow_engine.md).

**Fixture tái sử dụng:** `tests/dow_fixtures.py` (`Case`, `up_case`, `rows_from_closes`, mirror DOWN, `skip` nến thiếu, `symbol`/`tick` khác) – dựng nến + pivot Structural viết tay, phù hợp test neo trendline; `tests/swing_fixtures.py` (`formula_rows`, `h1_weeks`, `h4_weeks`, `provision`, `run`); `tests/test_dow_pipeline.py::service` (ReplayMarketDataSource).

**Prompt #09 cần triển khai (chỉ Trendline):** package `src/gold_forecast/strategy/trendline/` (ENG-10); dựng đường từ pivot STRUCTURAL đã xác nhận theo TREND-001/007 (điều kiện Close strict phá H1/L1), nội suy theo `pivot_bar_index` (TREND-003), một đường hoạt động mỗi (symbol, timeframe, chiều) + phiên bản/lưu trữ (TREND-004), sự kiện chạm ≠ phá (TREND-002, TL-04; phá bằng Close nến đóng), vô hiệu khi Dow rời hướng (TREND-004), `available_at` và no-repaint (TREND-006, TL-06), không đổi Dow (DOW-22). **Không** làm Entry/Risk/Signal/Telegram; không sửa Dow/Swing.

**Giới hạn còn tồn tại (không chặn Context 05 offline):** Q-101 (D-014), Q-098 (D-013), Q-028 một phần, SWING-017 ATR parity UNVERIFIED, Q-097 (runtime 08), Q-096 (Python 3.11), chi phí xác minh hash chain toàn tiền tố mỗi lần resume (xem TEST_REPORT Prompt #08 – hiệu năng).

**Interface Market Data cho các context sau**: [market_data.md](market_data.md) mục 8.


Khôi phục ở Prompt #02 khi viết lại mục "Trạng thái hiện tại", vì file chưa có trong Git. Nội dung dưới đây đã được thực hiện hoặc thay thế; không dùng để định hướng nữa.

### Chỉ dẫn cho Context 04 – Prompt #08 (viết ở Prompt #07; đã thực hiện ở Prompt #08, 2026-11-17)

1. Đọc theo AGENTS.md §1; DOW-01…06, DOW-11…22, SWING-012/013/019/022; dow_engine.md; D-014; Q-101; TECHNICAL_SPEC §6 (6.6); DATA_CONTRACTS §3–4, §10. Nếu chủ dự án đã trả lời Q-101: ghi theo STRATEGY_RULES §9, đổi `dow.same_bar_order` / code tương ứng, cập nhật test.
2. Code review `strategy/dow/` (`fsm.py`, `engine.py`, `classifier.py`, `reaction.py`, `snapshot.py`, `settings.py`); không sửa Swing, không thêm Trendline/Entry/Risk.
3. State machine: không có đường chuyển ngoài bảng; TRANSITION chỉ thoát bằng cặp sau nến phá + mốc; mọi sự kiện đổi trạng thái có `reason_codes` + `evidence_swing_ids`; `PROTECTED_LH_BROKEN` là trigger độc lập.
4. Protected HL/LH: chỉ đề cử khi HH/LL có HL/LH ngay trước; HL mới chưa dẫn tới HH không thay mốc; phiên bản mới cho SUPERSEDED/VIOLATED; ca RETAINED (Q-101 b).
5. No-repaint / no-look-ahead (đã có: cắt dữ liệu, replay, restart, lịch sử đổi → BLOCKED); đề xuất replay từng nến trên dữ liệu thật dài hơn, trộn thứ tự H1/H4.
6. Secondary reaction: biên 1/3, 1/2, 2/3 với giá ngoài lưới tick; `fsm` không đọc reaction.
7. Realtime/replay: Swing `LIVE` + gap → Dow BLOCKED; `PAUSED` giữa chuỗi; warm-up → READY; snapshot Dow/Swing lệch nhau.
8. Edge case: EH/EL tại biên epsilon trong engine; hai đáy bằng tuyệt đối; gap cuối tuần mở vượt mốc; pivot sát gap dài; tick 0.1/0.25; symbol khác XAUUSD.
9. Sửa lỗi có test hồi quy; chạy pytest/ruff/Dow `-W error`; cập nhật tài liệu; DONE chỉ khi chủ dự án nghiệm thu.

### Chỉ dẫn cho Context 04 – Prompt #07 (viết ở Prompt #06; đã thực hiện ở Prompt #07, 2026-11-17)

1. Đọc theo AGENTS.md §1; DOW-01…06, DOW-11…22, SWING-009/012/013/019; TECHNICAL_SPEC §6; DATA_CONTRACTS §3–4, §10; swing_engine.md §4–6. Hỏi/ghi Q-098 nếu chưa trả lời (không chặn code offline).
2. Chỉ Dow, đặt ở `src/gold_forecast/strategy/dow/` (ENG-10); không sửa Swing, không Trendline/Entry/Risk/Signal/Telegram/leverage.
3. Đầu vào: `SwingRunResult` (một lần chạy mỗi symbol/timeframe, H1/H4 độc lập); chỉ dùng khi `READY`/`WARMING_UP`; `BLOCKED` → UNDETERMINED, `PAUSED` → không tín hiệu; pivot `result.structural.confirmed(as_of=T)` theo `confirmed_time`; MINOR không đổi Dow; không dùng `pending()`; nhãn qua `compare_pivots`; phá mốc bằng Close strict ở độ chính xác chuẩn hóa, không đệm ATR.
4. Restart theo mốc manifest (DOW-20); batch = replay; checkpoint Dow gắn với `SwingSnapshot`.
5. Test: FSM DOW-21 trên pivot viết tay và Swing thật; râu/Close bằng mốc không phá; phá → TRANSITION; MINOR không đổi; batch = replay; ENG-31.
6. Kết thúc: pytest, ruff, Dow `-W error`; cập nhật TEST_REPORT, RULE_TRACEABILITY, ROADMAP, AGENT_HANDOFF. Live alert vẫn tắt.

### Chỉ dẫn cho Context 03 – Prompt #05 (viết ở Prompt #04; đã thực hiện ở Prompt #05, 2026-11-17)

1. Trước khi code: chủ dự án nghiệm thu Context 02 và trả lời (hoặc chấp nhận mặc định) Q-095, Q-096; Q-097 có thể để tới Context 08 (không ảnh hưởng replay offline). Nếu chưa nghiệm thu → dừng, không mở Context 03.
2. Đọc theo [AGENTS.md](../AGENTS.md) mục 1; rule: SWING-001…023 (LOCKED), DOW-20; [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md) phần Swing; [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §1–2; [market_data.md](market_data.md) mục 8.
3. Đầu vào duy nhất từ Market Data (không đọc MT5 trực tiếp – ENG-12, ENG-55):
   - `CandleSeries` (đã đóng, UTC, tăng dần, không trùng, đã kiểm tra; tự kiểm tra khi tạo) từ `MarketDataService` hoặc `ReplayMarketDataSource` (+ `set_now`); H1 và H4 là hai pipeline độc lập.
   - ATR: `calculate_atr(series, 14)` (SMA của 14 TR, NaN trong warm-up, nến đầu không có TR) và `is_usable_atr` (NaN/≤ 0 → tạm dừng, SWING-020). Không tính lại ATR kiểu khác, không dùng `features/indicators.atr` (Wilder).
   - `tick_size`: `get_symbol_info().trade_tick_size` (MT5 thật 0.01) cho epsilon SWING-009/019; replay cần spec lưu trong `data/raw/<symbol>_<tf>.symbol.json`.
   - Mốc: `new_manifest` (warm-up mặc định 250 – SWING-015/022), `save_manifest` không ghi đè (DOW-20), `load_manifest` = None → UNDETERMINED; `live_alerts_allowed` False khi parity UNVERIFIED.
   - Dữ liệu thật cho test offline: `data/raw/xauusd_{h1,h4}.parquet` (đọc bằng `storage.load_candles`; dữ liệu sinh ra, gitignored – test không được phụ thuộc vào file này).
4. Giới hạn đã xác minh để Swing tuân theo: gap `unclassified` (ngày lễ) giữ nguyên, không nến giả, TR qua gap dùng close nến thực trước (SWING-023); nến thứ Sáu đóng sớm chỉ đóng ở giờ danh nghĩa; H4 đóng ở ranh giới giờ server.
5. **Không** làm: Dow/Trendline/Entry/Risk/Signal/Telegram; không bật live alert (ATR PARITY UNVERIFIED); không sửa rule LOCKED; không gọi hàm lệnh MT5.

**Interface cho Context 03 (Swing)**: xem bảng [market_data.md](market_data.md) mục 8 (mọi thứ export từ `gold_forecast.market_data`).

### Chỉ dẫn cho Context 02 – Prompt #04 (viết ở Prompt #03; đã thực hiện ở Prompt #04, 2026-11-17)

1. Đọc theo [AGENTS.md](../AGENTS.md) mục 1, rồi [market_data.md](market_data.md), D-012 trong [DECISIONS.md](DECISIONS.md), mục 4.1 của [RULE_TRACEABILITY.md](RULE_TRACEABILITY.md), mục Prompt #03 của [TEST_REPORT.md](TEST_REPORT.md).
2. Hỏi chủ dự án: Q-095 (diễn giải D-012), Q-096 (Python 3.11), Q-007 (đóng?), `quote.max_age_seconds` (thuộc Q-074 – không tự chọn số).
3. Nếu có terminal MT5: `python scripts/10_market_data.py` (không ghi file), `pytest --run-mt5 tests/integration`, rồi `python scripts/10_market_data.py --sync` để có `data/raw/xauusd_h4.*`; ghi kết quả thật vào TEST_REPORT (hiện UNVERIFIED). Không có terminal → giữ UNVERIFIED.
4. Rà lại code `market_data/` (review), bổ sung test biên nếu thiếu: tuần lệch DST Mỹ/EU, nến thứ Sáu đóng sớm, đổi lịch nghỉ broker tháng 4/2026 trên dữ liệu thật, khôi phục sau mất kết nối giữa chừng `sync_history`.
5. Tùy chọn nếu chủ dự án yêu cầu: script MQL5 chỉ đọc xuất `iATR` dưới `tools/mql5/` (ENG-54, Q-091) để chuẩn bị parity SWING-017 – test tĩnh đã sẵn sàng quét thư mục này.
6. **Không** làm: Swing/Dow/Trendline/Entry/Risk/Signal/Telegram; không chọn ngưỡng UNRESOLVED; không gọi hàm lệnh MT5; không coi giờ server là UTC.
7. Kết thúc: `pytest`, `ruff check .`, `ruff format --check .`; cập nhật TEST_REPORT, ROADMAP (Context 02 DONE chỉ khi đã xác minh + chủ dự án nghiệm thu), RULE_TRACEABILITY, file này.

**Interface cho Context 03 (Swing)**: nhận `CandleSeries` (nến đã đóng, UTC, đã kiểm tra) từ `MarketDataService.get_latest_closed_candles` / `get_historical_candles` hoặc `ReplayMarketDataSource`; ATR bằng `market_data.atr.calculate_atr` (SMA-14, NaN trong warm-up, `is_usable_atr` cho SWING-020); `tick_size` từ `get_symbol_info().trade_tick_size` (SWING-009/019); mốc khởi tạo qua `market_data.manifest` (`save_manifest` không ghi đè – DOW-20).

### Chỉ dẫn cho Context 02 – Market Data Engine (viết ở Prompt #02; đã thực hiện ở Prompt #03, 2026-11-17)

1. Đọc theo [AGENTS.md](../AGENTS.md) mục 1, sau đó đọc [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md) §4, [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §0–1.3, [architecture.md](architecture.md) §6.2, §6.7, §6.8, [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) §2.1.
2. Khuyến nghị chủ dự án commit riêng Stage 7 trước (Q-007). Agent không tự commit.
3. Môi trường (ENG-01): kiểm tra `py -3.11`; nếu có thì tạo lại `.venv` 3.11 và chạy lại toàn bộ test.
4. Phạm vi Context 02, đặt trong `src/gold_forecast/market_data/` (ENG-10); tái sử dụng `data/*` theo ENG-02:
   - Thu thập **H4 trực tiếp** từ broker (DEC-PACK §5, ENG-25). Sửa `cleaning.row_violations` để kiểm lưới nến theo **giờ server** của broker (hiện kiểm lưới UTC → loại toàn bộ nến H4). Thêm test H4 cho gap/quality.
   - Thời gian bar và tick qua `BrokerClock` (ENG-20, Q-092). Không dùng nến đang hình thành.
   - `SymbolSpecification` (`trade_tick_size`, `point`, `digits`, nguồn giá) đọc bằng `symbol_info` và lưu kèm metadata. `MarketQuote` đọc bằng `symbol_info_tick`.
   - `AnalysisManifest` (mốc cố định, warm-up 250, snapshot id, `atr_parity_status`) – SWING-015, SWING-022, DOW-20.
   - Phân loại gap và tín hiệu "dữ liệu không cập nhật" phục vụ SWING-020/SWING-023 (`quality.max_unexpected_gap_hours`).
   - Test tĩnh toàn repo: không hàm lệnh MT5, không EA/script giao dịch MQL (ENG-50, ENG-53, ENG-54).
   - Mock MT5 (`FakeMT5`) cho mọi test; tích hợp thật đánh dấu `mt5_live` và ghi UNVERIFIED nếu chưa chạy.
5. **Không** làm trong Context 02: Swing/Dow/Trendline/Entry/Risk/Signal/Telegram; ATR của Swing thuộc Context 03 (có thể chuẩn bị công cụ xuất dữ liệu parity nếu chủ dự án yêu cầu).
6. Kết thúc Context: `pytest`, `ruff check .`, `ruff format --check .`; cập nhật TEST_REPORT, ROADMAP, RULE_TRACEABILITY (ENG-20…25, ENG-50, ENG-53, ENG-54), file này.

**Tuyệt đối không tự giả định**: các câu hỏi Signal/Telegram/Backtest còn mở; không coi diễn giải PROPOSED là luật; không gọi hàm lệnh MT5; không coi giờ server là UTC.

### Chỉ dẫn cho Prompt #02 (viết ở Prompt #01; đã thực hiện 2026-11-17)

1. Đọc theo thứ tự [AGENTS.md](../AGENTS.md) mục 1, rồi: REPOSITORY_AUDIT, TECHNICAL_SPEC, DATA_CONTRACTS, RULE_TRACEABILITY, architecture.md mục 6.
2. Kiểm tra (không viết engine): mọi chỗ gắn `[LOCKED X]` khớp văn bản rule X; không có threshold nào bị điền ngoài rule; bảng chuyển trạng thái Dow; kiểm chứng phát hiện lưới H4; chạy lại script kiểm tra liên kết/ID.
3. Hỏi chủ dự án: Q-001, Q-003, Q-007 (quản trị); Q-008, Q-009, Q-090 (Context 02); Q-002, SWING-OPEN-01…05 (Context 03; Q-010…Q-016, Q-018 đã chốt theo DEC-SWING-001); Q-017, Q-020…Q-029 (Context 04).
4. Duyệt/sửa các decision PROPOSED: D-007…D-011.
5. Cập nhật OPEN_QUESTIONS, DECISIONS, STRATEGY_RULES (theo §9), ROADMAP, TEST_REPORT, AGENT_HANDOFF.

### Chỉ dẫn cho Prompt #01 (viết ở Prompt #00; đã thực hiện 2026-11-17)

1. Đọc theo thứ tự trong AGENTS.md mục 1.
2. Kiểm tra chủ dự án đã trả lời Q-001 (xung đột phạm vi), Q-003 (số phận code ML/dashboard), Q-007 (commit Stage 7) chưa. Nếu chưa, hỏi trước khi kết luận phạm vi audit.
3. Nhiệm vụ Context 01 (theo ROADMAP):
   - Kiểm toán chi tiết các module trong architecture.md mục 5: API công khai, giả định, giới hạn (ví dụ lịch nghỉ broker, H4 từ MT5 hay gộp từ H1 – ENG-25). Chuyển D-007 sang LOCKED hoặc sửa theo kết quả, sau khi chủ dự án đồng ý.
   - Hỏi chủ dự án các câu chặn Context 02–04: Q-002, Q-008, Q-010…Q-016, Q-020…Q-027. Hỏi xem có bản đặc tả swing/trendline V1 nào nằm ngoài repository không.
   - Viết đặc tả kỹ thuật (đề xuất, chờ duyệt): giao diện dữ liệu giữa các tầng, schema đối tượng (swing, structure state, trendline, entry zone, signal) với `confirmed_at`, vị trí module, file config chiến lược (khóa cho mọi tham số, **không** điền giá trị cho tham số UNRESOLVED).
   - **Không** viết engine swing/Dow ở Context 01.
4. Prompt #02: kiểm tra đặc tả, cập nhật OPEN_QUESTIONS / DECISIONS / ROADMAP / TEST_REPORT / file này.
