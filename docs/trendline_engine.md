# Trendline Engine V1.1 (Context 05)

Hướng dẫn kỹ thuật cho `src/gold_forecast/strategy/trendline/`. Luật nằm ở [STRATEGY_RULES.md](STRATEGY_RULES.md) §4, §4.1 (TL-01…06, TREND-001…011). File này chỉ mô tả cách hiện thực.

- Quyết định của chủ dự án: [DEC-TREND-001](decisions/DEC-TREND-001.md) (TREND-008…011).
- Thiết kế kỹ thuật: [D-015](DECISIONS.md) – **LOCKED** (chủ dự án chấp nhận mặc định [Q-102](OPEN_QUESTIONS.md), Prompt #10).

## 1. Vị trí trong pipeline

```text
CandleSeries ─► SwingEngine ─► SwingRunResult ─► DowEngine ─► DowRunResult
     │                │                                         │
     └────────────────┴──► TrendlineEngine.update(series, swing_result, dow_result) ─► TrendlineRunResult
                                                                                         └─ TrendlineState (tại T)
```

- Mỗi (symbol, timeframe) chạy **riêng**. Bộ lọc TREND-005 chỉ dùng kết quả **H1**. Kết quả H4 vẫn tính được nhưng không dùng cho bộ lọc.
- Engine chỉ **đọc** Dow: nhãn HH/HL/LH/LL/EH/EL và trạng thái UP/DOWN/TRANSITION/UNDETERMINED sau mỗi nến. Engine không tính lại Dow (TL-02) và không bao giờ đổi trạng thái Dow (DOW-22, TL-03, TL-05).
- Engine không gọi MT5, không có Telegram, không có lệnh giao dịch (ARCH-001…008). Engine chỉ ghi file qua `save_trendline_snapshot`.

## 2. API

```python
from gold_forecast.strategy.trendline import (
    TrendlineEngine,
    analyze_trendlines,
    load_trendline_settings,
    trend_filter,
    assess_touch,
    timeframe_context,
    Side,
)

tl_settings = load_trendline_settings()  # configs/strategy.yaml, mục `trendline`

# Batch
tl = analyze_trendlines(series, swing_result, dow_result, settings=tl_settings)

# Incremental / live: giữ engine (hoặc snapshot) giữa các nến
engine = TrendlineEngine(settings=tl_settings, snapshot=None)
tl = engine.update(series, swing_engine.update(series), dow_engine.update(series, swing_result))

state = tl.state_at(T)  # đúng như lúc T (không look-ahead)
state.active_bull, state.active_bear  # đường ACTIVE mỗi chiều, hoặc None (= unavailable)
state.candidate_bull  # ứng viên đang chờ Close phá (không phải đường)
line.value_at(bar_index)  # giá trị theo trục nến thực (TREND-003)
tl.bar_index_at(timestamp)  # chỉ số nến thực chứa timestamp; None nếu rơi vào gap
tl.next_bar_index  # nến đang hình thành (chiếu "tới nến hiện tại" – ENTRY-003)

f = trend_filter(state, Side.BUY, tick_size)  # TREND-005 (H1): f.passed, f.reasons, f.position
t = assess_touch(
    line, bar_index, probe_price, last_close, h, tick_size
)  # TREND-011: h do Context 06 tính
ctx = timeframe_context(h1_trendline_result, h4_dow_result, T)  # H4 chỉ từ nến H4 đã đóng
ctx.alignment(Side.BUY)  # ALIGNED / MISALIGNED / UNAVAILABLE (báo cáo, không quyết định)
```

## 3. Dựng đường (TREND-001, TREND-007, TREND-008)

- **Bộ neo** gồm 3 pivot Structural đã xác nhận **liên tiếp**:
  - BULL: L1 (LOW) → H1 (HIGH) → L2 (LOW).
  - BEAR: H1 → L1 → H2.
- L2 phải có nhãn Dow **HL**; H2 phải có nhãn **LH** (TREND-008). Các nhãn EL/EH/LL/HH/FIRST → sự kiện `ANCHOR_REJECTED`, kèm lý do, ví dụ `anchor_2_label_EL_not_HL`.
- **Ứng viên** mở tại nến xác nhận anchor_2 (`opened_at` = `confirmed_time` của anchor_2).
- **Close phá:** là Close đầu tiên **strict** > H1 (BULL) hoặc < L1 (BEAR), so theo độ chính xác tick (TREND-007). Râu nến không tính. Close bằng H1/L1 không tính.
  - Nến phá phải nằm **sau** nến pivot anchor_2.
  - Nến phá không được muộn hơn nến xác nhận pivot Structural **kế tiếp**. Nếu pivot kế tiếp xác nhận trước, ứng viên bị `EXPIRED` (D-015).
- **Đường hình thành:**
  - `available_at = max(xác nhận anchor_2, close_time nến phá)`. Đường không tồn tại trước thời điểm này (TREND-006, TL-06).
  - Đường đi qua anchor_1 và anchor_2: `slope_per_bar = (p2 − p1) / (i2 − i1)`, với i là **chỉ số nến thực** (TREND-003).
  - Cuối tuần, giờ nghỉ và nến thiếu không thêm chỉ số. Engine không tạo nến giả.

## 4. Trạng thái đường (TREND-002, TREND-004, TREND-009, TREND-010)

| Trạng thái | Khi nào |
|---|---|
| `ACTIVE` | Đường sinh ra khi Dow cùng khung **đang** cùng chiều (BULL↔UP, BEAR↔DOWN). Mỗi chiều tối đa 1 đường. |
| `BROKEN` | Close nến đã đóng nằm strict phía bên kia đường, theo độ chính xác tick (TREND-010). Râu không tính. Đường không hồi phục khi giá quay lại. |
| `INACTIVE_DOW` | Dow rời chiều tương ứng khi đường đang ACTIVE, **hoặc** đường sinh ra lúc Dow không cùng chiều (`born_active = False`). Không bao giờ bật lại (TREND-009). |
| `SUPERSEDED` | Một đường mới cùng chiều trở thành ACTIVE (D-015: đường hợp lệ mới nhất luôn thay đường cũ). |

Thứ tự xử lý trong một nến (D-015):

1. Kiểm tra Close phá của ứng viên đang chờ.
2. Xử lý pivot xác nhận (hết hạn ứng viên cũ, mở ứng viên mới, quét ngược tìm Close phá).
3. Kiểm tra đường ACTIVE có bị phá không.
4. Kiểm tra Dow có rời chiều không.
5. Đường mới sinh: thay đường cũ, rồi kiểm tra phá ngay trên nến sinh.

Close **trước** `available_at` không được so với đường.

**Hệ quả của TREND-009 (đã biết):** khi Dow vừa chuyển sang UP nhờ chính cặp HH/HL mới, đường dựng từ bộ ba ngay trước đó thường hình thành trước khi Dow xác nhận, nên bị ghi `INACTIVE_DOW`. Đường dùng được đầu tiên là đường của bộ ba kế tiếp.

Phiên bản (`version`) đếm 1..n theo từng chiều, kể cả đường sinh ra INACTIVE. Bản ghi giữ phiên bản mới nhất. `Trendline.at(T)` trả phiên bản đúng tại `T`, nên lịch sử không bị sửa. Mọi thay đổi có sự kiện và mã lý do (`status_reason`, `TrendlineEvent.reason_codes`).

## 5. Bộ lọc và chạm (TREND-005, TREND-011, TL-04)

- `trend_filter` (chỉ H1) cho BUY khi thỏa đồng thời:
  - dữ liệu READY;
  - Dow H1 UP;
  - có đường BULL ACTIVE;
  - Close nến H1 đã đóng gần nhất **strict** trên đường.
- SELL đối xứng. Không có đường → không tín hiệu.
- Bộ lọc **không** yêu cầu giá chạm đường (ENT-02, ENT-03). Đây là bộ lọc setup, không phải nguồn Entry (TREND-007).
- `assess_touch` cần `h` của ENTRY-003 làm tham số bắt buộc (> 0, không có mặc định). Chạm khi thỏa cả hai:
  - giá thăm dò (râu hoặc quote) đi vào dải `[line − h, line + h]` từ phía đúng, hoặc xuyên qua dải;
  - Close nến đã đóng gần nhất strict đúng phía.
- Chạm ≠ phá (TL-04). Engine **không** ghi sự kiện TOUCH vì `h` cần spread live.

## 6. H1/H4

`timeframe_context(h1, h4_dow, T)` lấy trạng thái Dow H4 qua `structure_at(T)`, tức chỉ dùng nến H4 **đã đóng** tại `T`. H4 được tải trực tiếp từ broker, không ghép từ H1.

H4 bị coi là `UNAVAILABLE` (fail closed, không đoán) khi:
- dữ liệu H4 chưa tới `T` (trễ): `h4_data_not_observed_until_as_of`;
- Dow H4 bị BLOCKED;
- Dow H4 chưa READY.

Căn chỉnh H1/H4 chỉ được báo cáo. Việc áp ENTRY-006 thuộc Context 06.

## 7. Dữ liệu bất thường, restart (fail closed)

Các trường hợp sau → `BLOCKED`, không có đường nào:
- Swing hoặc Dow BLOCKED;
- khác symbol/timeframe/mốc/tick;
- Swing hoặc Dow xử lý số nến khác chuỗi (dữ liệu trễ hoặc dài hơn);
- nhãn Dow không khớp pivot Structural của Swing;
- hash chain của Dow ≠ chuỗi nến.

`TrendlineSnapshot` lưu danh tính, hash chain, nội dung swing và id sự kiện Dow đã dùng, cùng mọi đường, ứng viên và sự kiện. Khi resume:

| Tình huống | Kết quả |
|---|---|
| Nến cũ đổi | `history_changed_since_snapshot` |
| Pivot/nhãn hoặc sự kiện Dow đổi | `dow_structure_changed_since_snapshot` |
| Snapshot tự mâu thuẫn | `snapshot_inconsistent` |
| File hỏng | `TrendlineSnapshotError` |

`save_trendline_snapshot` không ghi đè snapshot của run khác, và không quay lùi về snapshot cũ hơn.

## 8. Cấu hình (`configs/strategy.yaml`, mục `trendline`)

Mọi khóa đều LOCKED và được kiểm tra khi load. Giá trị khác hoặc thiếu khóa → `TrendlineConfigError`. Không có tham số tối ưu được (TP-06).

| Khóa | Giá trị | Rule |
|---|---|---|
| `anchor_level` | `STRUCTURAL` | TREND-001 |
| `anchor_relation` | `dow_label` | TREND-008 |
| `break_prerequisite` | `strict_close` | TREND-007 |
| `axis` | `real_bar_index` | TREND-003 |
| `line_break` | `strict_close_normalized_tick` | TREND-010 |
| `dow_gating` | `matching_at_birth` | TREND-009 |
| `touch_band` | `entry_half_width` | TREND-011 |
| `max_active_per_direction` | `1` | TREND-004 |

## 9. Test

| File | Nội dung |
|---|---|
| `tests/test_trendline_engine.py` | Dựng đường A/B, Dow C, phiên bản D; BULL và BEAR (gương giá) |
| `tests/test_trendline_geometry.py` | Hình học, phá/chạm, settings |
| `tests/test_trendline_temporal.py` | Cắt dữ liệu, không repaint, cuối tuần/nến thiếu, đầu vào trễ/lệch, replay/restart/snapshot, H1/H4 |
| `tests/test_trendline_review.py` | Prompt #10: hồi quy R1–R3 (giá không hữu hạn, snapshot bị sửa neo/Close, NaN trong JSON), phá trên nến xác nhận pivot kế tiếp, sinh và bị phá cùng nến, tick/symbol khác, snapshot ở mọi nến, dữ liệu đến theo khối, biên `bar_index_at`, tuần DST Mỹ/EU (H1 + H4), nến trùng/sai thứ tự, prefix pipeline |
| `tests/test_trendline_pipeline.py` | ReplayMarketDataSource → Swing → Dow → Trendline (H1/H4), replay từng nến = batch, nến đang hình thành, không import MT5 |

Fixture: `tests/trendline_fixtures.py`, gồm kịch bản T (Dow chuyển TRANSITION) và S (thay đường), có bảng tính tay trong comment.
