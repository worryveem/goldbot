# Entry Zone Engine V1.1 (Context 06)

Hướng dẫn kỹ thuật cho `src/gold_forecast/strategy/entry/`. Luật nằm ở [STRATEGY_RULES.md](STRATEGY_RULES.md) §5, §5.1 (ENT-01…08, ENTRY-001…012). File này chỉ mô tả cách hiện thực.

- Quyết định của chủ dự án: [DEC-ENTRY-001](decisions/DEC-ENTRY-001.md) (ENTRY-009…012).
- Thiết kế kỹ thuật: [D-016](DECISIONS.md) – **LOCKED** (chủ dự án chấp nhận Q-103, [DEC-ENTRY-002](decisions/DEC-ENTRY-002.md)); Q-104 → ENTRY-013 (khóa trendline/retest gồm leg).
- Trạng thái: Prompt #11 triển khai, Prompt #12 review + sửa R1–R4, G1 → **COMPLETED (offline)**. **Không** cảnh báo/Telegram: ATR parity UNVERIFIED (SWING-017), Risk (Context 07) chưa có.

## 1. Vị trí trong pipeline

```text
H1 CandleSeries ─► Swing ─► Dow ─► Trendline ─┐
H4 CandleSeries ─► Swing ─► Dow (H4) ─────────┼─► analyze_entries(...) ─► EntryRunResult
SymbolSpecification ──────────────────────────┘                             ├─ EntryState (tại T) ─► alertable_zones
                                                                             └─ candidates / events / bar_records
MarketQuote (read-only) hoặc nến đã đóng ─► TouchObservation ─► detect_touches(state, obs, ledger) ─► TouchEvent
```

- Engine chỉ **đọc** kết quả đã công bố của các engine trước: `timeframe_context` (trạng thái trendline H1 + Dow H4 chỉ từ nến H4 đã đóng), `DowRunResult.structure_at(T)`, `trend_filter` (TREND-005). Không tính lại Swing/Dow/Trendline (TL-02, DOW-22).
- Không gọi MT5, không Telegram, không sàn giao dịch, không ghi file, không SL/TP, không leverage (ARCH-001…008, ENG-12/13). Có test quét tĩnh (`tests/test_entry_safety.py`).
- H4 là chuỗi H4 của broker (không gộp từ H1).

## 2. API

```python
from gold_forecast.strategy.entry import (
    EntryEngine,
    EntrySnapshot,
    analyze_entries,
    load_entry_settings,
    TouchObservation,
    TouchLedger,
    detect_touches,
    alertable_zones,
    replay_bar_touches,
)

res = analyze_entries(
    h1_series, h1_swing, h1_dow, h1_trendlines, h4_dow, spec, settings=load_entry_settings()
)
state = res.state_at(t)  # t = close của một nến H1 đã đóng; t tương lai -> ValueError
state.active  # ứng viên đang hiệu lực (thứ tự nguồn rồi id)
state.eligible, state.reasons  # nến này có đủ điều kiện tạo không, vì sao
zones = alertable_zones(state)  # vùng chạm được ở nến đang hình thành (đã gộp hợp lưu)

obs = TouchObservation.from_quote(quote)  # quote MT5 chỉ đọc; chỉ VALID mới dùng
det = detect_touches(state, obs, ledger)  # -> det.events (TouchEvent), det.ledger
replay = replay_bar_touches(res, h1_series, spec)  # mô hình chạm theo nến (chỉ replay/backtest)

engine = EntryEngine(settings=load_entry_settings())  # live / incremental: chỉ nến mới
res = engine.update(h1_series, h1_swing, h1_dow, h1_trendlines, h4_dow, spec)
text = engine.snapshot.to_json()  # runtime lưu; restart:
engine = EntryEngine(settings=load_entry_settings(), snapshot=EntrySnapshot.from_json(text))
```

`EntryMachine.step(view)` là đường code duy nhất cho batch và live (ENG-33); `analyze_entries` dựng `EntryBarView` cho từng nến H1 từ mốc phân tích rồi gọi `step`.

## 3. Điều kiện tạo ứng viên (ENTRY-006, ENTRY-007, TREND-005, SWING-022)

Tại close `T` của nến H1 `i`, chỉ khi **tất cả** đúng:

1. Dữ liệu H1 `READY` (qua warm-up, ATR swing dùng được).
2. Dow H1 `UP` → BUY, `DOWN` → SELL. `UNDETERMINED`/`TRANSITION` → không (`h1_trend:...`).
3. Dow H4 `READY` và cùng chiều, chỉ từ nến H4 đã đóng tại `T` (`ALIGNED`). H4 trễ/BLOCKED/warm-up → `h4_unavailable:...`; ngược chiều → `h4_<state>_not_<UP|DOWN>`.
4. TREND-005: Close H1 đã đóng gần nhất **strict** đúng phía đường ACTIVE cùng chiều (`trend_filter:...`). Không có đường → không ứng viên nào.
5. Có leg = `latest_impulse` của Dow cùng chiều (ENTRY-012).
6. ATR14 (SWING-016, H1, nến `i` – RISK-013) dùng được; spread nến `i` (point × `point` – ENTRY-009) hợp lệ.

`h = max(0.10*ATR14, 2*spread, 2*tick_size)` đóng băng vào ứng viên (ENTRY-003).

## 4. Ba nguồn (ENT-04/05, ENTRY-001…003, ENTRY-008, ENTRY-012)

| Nguồn | Vùng (giá phân tích = cơ sở nến broker) | Khóa tham chiếu (ENTRY-011) |
|---|---|---|
| `CORRECTION_ZONE` | Leg UP Low→High / DOWN High→Low. Mức `end − f·(end − start)` với `f` = 1/3, 1/2, 2/3 (phân số chính xác, không Fibonacci). Ba vùng `mức ± h` **cắt** trong hành lang 1/3–2/3. | (start id, end id, `"1/3"`…) |
| `HL_LH_RETEST` | Pivot Structural đã xác nhận gần nhất nhãn HL (BUY) / LH (SELL) ± `h`; có thể không phải Protected. | (swing id, leg id) |
| `TRENDLINE_INTERACTION` | Đường ACTIVE (= đường của TREND-005) chiếu tới nến đang hình thành ± `h`; `zone_at(bar_index)` di chuyển theo đường (trục nến thực). | (trendline id, version, leg id) |

- Ba nguồn độc lập: không nguồn nào cần nguồn khác; vùng điều chỉnh/retest có thể cách xa đường (ENT-02/03). TREND-005 vẫn là bộ lọc bắt buộc cho mọi nguồn.
- Hồi < 1/3 không chạm vùng điều chỉnh nào (vùng nằm trong hành lang) và không đổi Dow (DOW-19).
- Một khóa chỉ tạo **một** ứng viên, mãi mãi (ENTRY-013, thay ENTRY-011): `candidate_id` = hash(symbol, timeframe, side, source, khóa); khóa của retest và trendline gồm **leg**, nên impulse mới cho ứng viên mới trên cùng đường/pivot.

## 5. Vòng đời (ENTRY-005, ENTRY-011, SWING-023)

Thứ tự trong một nến `i`:

1. Gap `unclassified` dài (`GapRecord.is_long`) kết thúc ở giờ mở nến `i` → hủy mọi ứng viên đang mở, `data_gap`, `ended_at` = giờ mở nến `i`.
2. Ứng viên tạo ở nến trước: hủy nếu một trong các điều kiện (ghi **mọi** lý do): `h1_h4_alignment_lost` / `h1_h4_alignment_unverifiable`, `protected_structure_broken` (sự kiện Dow trên nến), `trendline_filter_invalid` (TREND-005 không qua hoặc đường lúc tạo không còn ACTIVE), `structural_leg_replaced` (impulse mới), `retest_pivot_replaced` (HL/LH mới hơn – chỉ retest). Nếu không: đủ 12 nến H1 đã đóng sau nến tạo → `EXPIRED` (đếm nến thực, cuối tuần không tính).
3. Nếu nến đủ điều kiện: tạo ứng viên mới cho các tham chiếu chưa từng dùng.

"SL/TP lý thuyết bị chạm trước khi vào" (ENTRY-005) cần Risk Engine → Context 07. Không có tin hủy/hết hạn (ENTRY-005).

Ba mốc thời gian được giữ riêng: pivot **xảy ra** (`PivotRef.pivot_time`), pivot **được xác nhận** (`PivotRef.confirmed_at`, `LegRef.available_at`), ứng viên **sẵn có** (`created_at` = close nến tạo). Model từ chối tham chiếu xác nhận sau `created_at`.

## 6. Chạm (ENTRY-004, ENTRY-007, ENTRY-010, TREND-002, TREND-011)

- **Vùng thực thi** (ENTRY-003/008): cơ sở nến `bid` → BUY Ask = vùng phân tích + spread đồng thời; SELL Bid = vùng phân tích. Cơ sở `last`/`unknown` → `NOT_EVALUATED` (không đoán).
- **Chạm** = giá phía thực thi nằm trong `[entry_low, entry_high]`, gồm biên, so theo tick (`ranges_meet`). Gap qua vùng không tính. Quote đầu tiên đã trong vùng = chạm đầu. Thành viên trendline cần Close H1 đã đóng gần nhất strict đúng phía đường.
- **Hợp lưu** (ENTRY-004): cùng chiều + cùng leg + nguồn khác nhau + giao chung không rỗng → vùng = **giao** (không bao giờ hợp); giữ tập tối đa; thành viên không chạm riêng; một lần chạm tiêu thụ mọi thành viên.
- **Thời gian**: chạm theo nến chỉ biết lúc nến **đóng** (`observed_at` = giờ đóng; `window_start/window_end` = khoảng nến); không ghi lùi.
- **Giá**: giá broker MT5 (`symbol`, `price_basis`), không quy đổi sang Binance XAUUSDT (Q-105).
- **Quan sát**: `QUOTE` (chỉ `QuoteStatus.VALID`; Q-074 chưa chốt nên với `quote.max_age_seconds = null` mọi quote là `FRESHNESS_UNKNOWN` → không dùng) hoặc `CLOSED_BAR` (chỉ replay; `intrabar_order_unknown=True`). Quan sát cũ hơn trạng thái → `NOT_EVALUATED`.
- **Chống trùng**: `touch_event_id` = hash(symbol, timeframe, zone_id, FIRST_TOUCH), không phụ thuộc quote; `TouchLedger.to_dict/from_dict` để caller lưu. Không hứa exactly-once qua restart khi chưa có Signal Store (Q-004, Context 08).
- `TouchEvent` **không** phải cảnh báo hay lệnh: `alert_eligible=False`, `requires_risk_validation=True` (model từ chối giá trị khác).

## 7. Dữ liệu bất thường (fail closed)

- Đầu vào không khớp (symbol, timeframe, mốc phân tích, tick size, số nến đã xử lý, `observed_until`) hoặc Swing/Dow/Trendline BLOCKED → `EntryStatus.BLOCKED`, không ứng viên.
- H4 thiếu tại `T` → không tạo, và ứng viên đang mở bị hủy (`h1_h4_alignment_unverifiable`).
- ATR/spread không dùng được → không tạo (`atr14_unusable`, `bar_spread_unavailable`). Không forward-fill, không nến giả.
- Đầu vào phải là kết quả của **đúng** các nến H1 này: hash chain nến so với `snapshot.chain` của Dow và Trendline (R1).
- Restart/replay: cùng đầu vào → cùng id, cùng ứng viên, cùng sự kiện (test). `EntryEngine(settings=, snapshot=EntrySnapshot.from_json(text)).update(...)` chạy tiếp từ checkpoint sau khi kiểm tra identity + hash chain; lịch sử đổi → `BLOCKED history_changed_since_snapshot`; snapshot mâu thuẫn → `snapshot_inconsistent`. Dữ liệu đến muộn không viết lại quyết định đã đưa ra.

## 8. Cấu hình (`configs/strategy.yaml`, mục `entry`)

Mọi khóa là LOCKED và được kiểm tra khi load (giá trị khác → `EntryConfigError`): `timeframe: H1`, `direction_timeframe: H4`, `sources` (thứ tự = thứ tự source-id của ENTRY-004), `correction_fractions: ["1/3","1/2","2/3"]` (chuỗi phân số, số thực bị từ chối), `half_width {0.10, 2, 2}`, `atr_period: 14`, `spread_source: h1_bar_spread`, `expiry_h1_bars: 12`, `touch_rule: inside_zone`, `recreation: once_per_reference_and_leg`, `retest_pivot: latest_labeled`, `structural_leg: dow_latest_impulse`, `confluence: intersection`. Thiếu khóa → lỗi (ENG-15).

## 9. Hiệu năng

Mỗi nến H1 gọi `timeframe_context` (gồm `TrendlineRunResult.state_at`, O(số đường)) → ~1,5 ms/nến trên 3 000 nến thật. Chạy toàn bộ lịch sử chấp nhận được cho kiểm chứng offline; backtest từng nến dài cần tối ưu ở Context 10.

## 10. Test

- `tests/entry_fixtures.py`: kịch bản E/S/W (bảng tính tay), H4 UP/DOWN, `with_detected_gaps`.
- `tests/test_entry_zones.py`: hình học thuần, giá trị tính tay.
- `tests/test_entry_engine.py`: lọc H4/H1, 3 nguồn, vòng đời, hết hạn qua cuối tuần, warm-up, gap, prefix = `state_at`, fail closed.
- `tests/test_entry_touch.py`: biên chạm BUY/SELL, hợp lưu, quote không dùng được, chống trùng, replay theo nến.
- `tests/test_entry_pipeline.py`: Swing/Dow/Trendline thật trên chuỗi công thức đóng (không giống thị trường) + prefix.
- `tests/test_entry_safety.py`: quét tĩnh signal-only, cấu hình LOCKED, rule ID trong docstring.
- `tests/test_entry_review.py` (Prompt #12): hồi quy R1–R4, incremental/restart/snapshot (G1), ENTRY-013, DST, tick, dữ liệu đến muộn, ca đối nghịch.
