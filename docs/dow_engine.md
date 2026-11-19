# Dow Structure Engine V1.1 (Context 04)

Hướng dẫn kỹ thuật cho `src/gold_forecast/strategy/dow/`. Luật nằm ở [STRATEGY_RULES.md](STRATEGY_RULES.md) §3 (DOW-01…06, DOW-11…22); file này chỉ mô tả cách hiện thực. Thiết kế kỹ thuật: [D-014](DECISIONS.md) – **LOCKED** (chủ dự án chấp nhận mặc định [Q-101](OPEN_QUESTIONS.md) ngày 2026-11-17).

## 1. Vị trí trong pipeline

```text
CandleSeries (nến đóng, UTC)  ─►  SwingEngine  ─►  SwingRunResult (STRUCTURAL + MINOR)
        │                                                   │
        └──────────────────────────►  DowEngine.update(series, swing_result)  ─►  DowRunResult
                                                                                   └─ MarketStructure (tại as_of)
```

- Chạy **riêng** cho từng (symbol, timeframe): H1 và H4 là hai lần chạy, hai trạng thái, không chia sẻ gì (TECHNICAL_SPEC §6.1). Kết hợp H4/H1 thành bộ lọc hướng là việc của Context 06 (ENTRY-006), **không** làm ở đây.
- Chỉ đọc pivot **STRUCTURAL đã xác nhận** (`result.structural.confirmed(as_of)`), từ `confirmed_time` trở đi (SWING-012, SWING-013). MINOR và ứng viên `pending()` không bao giờ được đọc.
- Không gọi MT5, không tính lại swing, không trendline/Entry/Risk/leverage/Telegram (ENG-13, DOW-22). Ghi file chỉ qua `save_dow_snapshot`.

## 2. API

```python
from gold_forecast.strategy.dow import DowEngine, analyze_dow, load_dow_settings
from gold_forecast.strategy.swing import SwingEngine, load_swing_settings, InputMode

swing_settings = load_swing_settings()
dow_settings = load_dow_settings()  # configs/strategy.yaml, mục `dow`

# Batch (lịch sử):
swing = SwingEngine(
    manifest=..., settings=swing_settings, spec=..., gap_policy=..., mode=InputMode.HISTORICAL
)
swing_result = swing.update(series)
dow_result = analyze_dow(series, swing_result, settings=dow_settings, swing_settings=swing_settings)

# Incremental / live: giữ engine (hoặc snapshot) giữa các nến
dow = DowEngine(settings=dow_settings, swing_settings=swing_settings, snapshot=None)
dow_result = dow.update(series, swing.update(series))  # mỗi khi có nến đóng mới
```

| Nhu cầu (Prompt #07 §7) | API |
|---|---|
| Nhận nến đóng + Structural swing | `DowEngine.update(series, swing_result)` / `analyze_dow(...)` |
| Snapshot tại một thời điểm | `DowRunResult.structure` (nến cuối), `DowRunResult.structure_at(T)` (bất kỳ `T` đã quan sát) |
| Cập nhật khi có nến mới / swing mới | gọi lại `update` với chuỗi dài hơn + kết quả Swing mới (chỉ xử lý nến chưa thấy) |
| Protected HL/LH | `structure.protected_hl`, `structure.protected_lh` (bản ghi mới nhất mỗi vai trò, xem `status`), `structure.active_protection` (mốc trạng thái hiện tại đang bảo vệ) |
| HH/HL/LH/LL/EH/EL | `structure.labeled_swings`, `structure.labels(StructureLabel.HH, ...)` |
| Trạng thái + lý do | `structure.trend_state`, `state_since`, `transition_from`, `transition_trigger_event_id`; `status` + `reasons` (dữ liệu) |
| Lịch sử chuyển trạng thái | `DowRunResult.state_history()` / `structure.state_changes()` (mỗi sự kiện có `reason_codes`, `evidence_swing_ids`, `trigger_close`, `reference_price`) |
| Replay lịch sử | `analyze_dow` trên dữ liệu từ mốc manifest (= replay từng nến, đã kiểm thử) |
| Phục hồi sau restart | `DowSnapshot` (`to_dict`/`from_dict`, `save_dow_snapshot`/`load_dow_snapshot`) + `SwingSnapshot` |

`MarketStructure.direction_available` = dữ liệu `READY` **và** trạng thái `UP`/`DOWN` – phía Dow của điều kiện tín hiệu. `DowRunResult.live_alerts_allowed` cần thêm ATR parity `PASSED` (SWING-017) – hiện luôn `False`.

## 3. Phân loại cấu trúc (DOW-01, DOW-11)

Mỗi pivot Structural mới xác nhận được so với pivot Structural **cùng loại liền trước đã xác nhận** bằng `compare_pivots` của Swing Engine: `epsilon = max(2·tick_size, 0.02·ATR_pivot_mới)`, so ở độ chính xác tick chuẩn hóa (SWING-009, SWING-019).

| Loại | `ABOVE` | `BELOW` | `EQUAL` (trong epsilon, kể cả biên) | không có pivot cũ |
|---|---|---|---|---|
| HIGH | HH | LH | **EH** | FIRST |
| LOW | HL | LL | **EL** | FIRST |

`EH`/`EL` ở repository này là **Equal High / Equal Low** (DOW-11), không phải "Extreme High/Low"; chúng không bao giờ thành HH/LL. Cực trị cấu trúc được xuất riêng: `latest_high`, `latest_low`, `latest_impulse` – không lẫn với mốc Protected.

## 4. Protected HL/LH (DOW-12, DOW-13)

- Khi một **HH** được xác nhận và pivot Structural **ngay trước nó** là **HL** → HL đó là Protected HL; `designated_at` = `confirmed_time` của HH; `led_to_swing_id` = HH. Đối xứng: **LL** có **LH** ngay trước → Protected LH.
- Một HL mới chưa dẫn tới HH mới **không** thay mốc hiện tại. Mốc cũ chuyển `SUPERSEDED` (`superseded_by`) chỉ khi HH mới xác nhận đề cử mốc mới.
- HH mới mà pivot ngay trước **không** là HL (LL do râu, EL): không có gì để đề cử → **giữ** mốc hiện tại, ghi `PROTECTED_HL_RETAINED` (diễn giải D-014 #3, Q-101 b).
- Mốc chỉ `VIOLATED` khi Close của nến **đã đóng** vượt **strict** (DOW-02, DOW-14, DOW-15, DOW-17): `close < PHL` / `close > PLH` sau khi chuẩn hóa theo tick; bằng đúng mốc **không** phá (`CLOSE_EQUAL_PROTECTED`), râu xuyên **không** phá (`WICK_PIERCE_PROTECTED`). Không đệm ATR, không số nến xác nhận (DOW-06).
- Mỗi thay đổi trạng thái của một bản ghi = phiên bản mới; `ProtectedSwing.at(T)` trả phiên bản đúng tại `T` (không thấy vi phạm/thay thế xảy ra sau `T`).

## 5. Máy trạng thái (DOW-14…16, DOW-21, DOW-22)

| Từ | Sự kiện | Đến | Rule |
|---|---|---|---|
| UNDETERMINED | HH xác nhận, pivot ngay trước là HL | UP (Protected HL = HL đó) | DOW-16 |
| UNDETERMINED | LL xác nhận, pivot ngay trước là LH | DOWN (Protected LH = LH đó) | DOW-16 |
| UP | HH + HL ngay trước | UP, cập nhật Protected HL | DOW-12 |
| UP | HH, pivot ngay trước không phải HL | UP, giữ mốc (RETAINED) | D-014 #3 |
| UP | Close strict < Protected HL | **TRANSITION** (không thẳng sang DOWN) | DOW-15, DOW-05 |
| DOWN | LL + LH ngay trước / LL không có LH | DOWN, cập nhật / giữ mốc | DOW-13 |
| DOWN | Close strict > Protected LH | **TRANSITION** (trigger ghi log độc lập `PROTECTED_LH_BROKEN`) | DOW-14, DOW-21 |
| TRANSITION | HH + HL ngay trước, **cả hai xác nhận sau nến phá** | UP | DOW-21 (DOW-14) |
| TRANSITION | LL + LH ngay trước, **cả hai xác nhận sau nến phá** | DOWN | DOW-21 (DOW-15) |
| TRANSITION | mọi trường hợp khác (kể cả giá hồi qua mốc cũ) | TRANSITION (`PROMOTION_DEFERRED` khi có HH/LL chưa đủ điều kiện) | DOW-21 |
| bất kỳ | LH/HL/EH/EL/FIRST, pivot MINOR, trendline, độ sâu hồi | không đổi | DOW-11, SWING-013, DOW-22, DOW-19 |

- "Sau nến phá" = `confirmation_bar_index > break_bar_index`: pivot xác nhận **trên chính nến phá** không phải "subsequent" (D-014 #4).
- Sự kiện xử lý theo thời điểm sẵn có (đóng nến), không theo `pivot_time` (DOW-21). Thứ tự **trong cùng một nến** là lựa chọn PROPOSED `dow.same_bar_order` (D-014 #2, Q-101 a):
  - `updated_protection` (cấu hình hiện tại): xử lý pivot trước, rồi so Close với mốc **sau** pivot. Thận trọng hơn: nến vừa xác nhận UP mà Close đã dưới mốc mới → TRANSITION ngay nến đó.
  - `prior_protection`: so Close với mốc đang có lúc nến mở, rồi mới xử lý pivot; mốc mới chỉ được kiểm tra từ nến sau (đề xuất đầu tiên trong TECHNICAL_SPEC §6.2).
  - Trên 3 000 nến thật cuối (Prompt #07) hai cách cho cùng lịch sử; trên **toàn bộ** dữ liệu thật (Prompt #08) H4 giống hệt, còn H1 (40 486 nến) khác ở 11/9 sự kiện – `updated_protection` phá sớm hơn vài nến ở các ca biên. Lựa chọn này vì vậy có ảnh hưởng thật (Q-101 a).
- TRANSITION không có mốc hoạt động; không tín hiệu trong UNDETERMINED/TRANSITION (DOW-16, DOW-21).

## 6. Secondary reaction (DOW-04, DOW-19) – chỉ mô tả

- Impulse = cặp pivot Structural đã xác nhận gần nhất theo hướng xu hướng (UP: LOW→HIGH = `latest_high` và pivot ngay trước; DOWN: HIGH→LOW). Chỉ có trong UP/DOWN.
- Mốc tham chiếu 1/3, 1/2, 2/3 tính từ đỉnh (UP) / đáy (DOWN) của impulse (`dow.reaction_reference`, LOCKED). Đo trên các nến **sau** nến pivot cuối impulse tới `as_of`: cực trị sâu nhất (High/Low có râu) và Close mới nhất.
- Nhãn: `BELOW_ONE_THIRD`, `ONE_THIRD_TO_HALF`, `HALF_TO_TWO_THIRDS` (gồm đúng 2/3), `BEYOND_TWO_THIRDS`, `BEYOND_IMPULSE_ORIGIN`; `within_corridor` = dải 1/3–2/3 (gồm hai biên).
- **Không** tham gia máy trạng thái: hồi < 1/3 vẫn hợp lệ, hồi > 2/3 không đảo chiều; chỉ Close phá mốc Protected mới vi phạm. Không Fibonacci, không dùng làm điều kiện Entry trong Context 04. Cách nhận diện secondary reaction ngoài mô tả này vẫn mở (Q-028 một phần).

## 7. Dữ liệu bất thường, restart (fail closed)

| Tình huống | Hành vi |
|---|---|
| Swing `BLOCKED` (thiếu manifest, lịch sử đổi, gap live chưa xác minh…) | Dow `BLOCKED`, trend `UNDETERMINED`, không cấu trúc, `reasons` = `swing_blocked` + lý do Swing (DOW-20) |
| Swing không xử lý **đúng** các nến của `series` (pivot cũ hoặc pivot của chuỗi dài hơn) | `BLOCKED` `swing_series_mismatch` |
| Swing của timeframe/symbol khác | `BLOCKED` `swing_series_identity_mismatch` |
| Pivot sai hợp đồng (không STRUCTURAL, không xen kẽ, 2 pivot/nến, giờ/giá không khớp nến, tham số swing khác) | `BLOCKED` `swing_contract_violation` (+ `notes`) |
| Snapshot tự mâu thuẫn (trạng thái ≠ log sự kiện, mốc ACTIVE sai, swing lạ) hoặc JSON hỏng | `BLOCKED` `snapshot_inconsistent` / `DowSnapshotError` khi đọc (Prompt #08, D-014 #11) |
| Pivot của Swing xác nhận sau nến cuối đã xử lý | `BLOCKED` `swing_contract_violation` (không lọc bỏ im lặng) |
| Snapshot khác danh tính / dữ liệu đã xử lý bị đổi / pivot đã dùng bị đổi | `BLOCKED` (`snapshot_identity_mismatch`, `history_changed_since_snapshot`, `swing_pivots_changed_since_snapshot`); snapshot giữ nguyên, không tự replay lại |
| Warm-up chưa xong | `WARMING_UP`: cấu trúc vẫn tính và giữ (SWING-022), `direction_available = False` |
| ATR không dùng được ở nến cuối | `PAUSED` (Swing tạm dừng; Dow vẫn kiểm tra Close – D-014 #6), `direction_available = False` |
| Thiếu nến / gap | Không nến giả; chỉ xử lý nến thực, chỉ số nến đếm nến thực (SWING-011) |
| Trùng / sai thứ tự timestamp, OHLC sai, dữ liệu stale | Bị chặn ở Market Data (`CandleSeries` không tạo được) |

`BLOCKED`/`PAUSED`/`WARMING_UP` (dữ liệu) tách khỏi `UNDETERMINED`/`TRANSITION` (cấu trúc): lỗi dữ liệu không bao giờ được báo là đảo chiều.

Restart: lưu `DowSnapshot` cùng `SwingSnapshot`; khi khởi động lại nạp cả hai và gọi `update` với dữ liệu từ mốc manifest. Snapshot Dow chứa hash chain trên các nến đã xử lý (cùng hàm với Swing) và nội dung các pivot đã dùng. `save_dow_snapshot` từ chối ghi đè snapshot của lần chạy khác hoặc lùi về trước.

## 8. Cấu hình (`configs/strategy.yaml`, mục `dow`)

| Khóa | Giá trị | Nguồn |
|---|---|---|
| `algorithm` | `dow_fsm` | DOW-21 |
| `pivot_level` | `STRUCTURAL` (LOCKED, kiểm tra khi load) | SWING-013 |
| `close_break` | `strict` (LOCKED) | DOW-14/15/17 |
| `break_buffer_atr` | `0` (LOCKED) | DOW-17, DOW-06 |
| `equal_classification` | `swing_equal_tolerance` (LOCKED) | DOW-11 |
| `reaction_reference` | `["1/3", "1/2", "2/3"]` (LOCKED) | DOW-04, DOW-19, ENTRY-001 |
| `same_bar_order` | `updated_protection` \| `prior_protection` – **bắt buộc**, không mặc định trong code | PROPOSED D-014, Q-101 |

`DowSettings.params_hash` = `config_hash` trên mọi `MarketStructure`.

## 9. Test

`tests/dow_fixtures.py` (ca viết tay + bộ dựng kết quả Swing), `test_dow_classifier.py` (nhãn, so sánh strict), `test_dow_fsm.py` (bảng quyết định, Protected, trạng thái, thứ tự cùng nến), `test_dow_reaction.py`, `test_dow_temporal.py` (cắt dữ liệu = `structure_at`, replay từng nến = batch, restart JSON, lịch sử đổi → BLOCKED), `test_dow_mtf.py` (H1/H4 độc lập, không dùng nến H4 chưa đóng), `test_dow_engine.py` (fail closed, trạng thái dữ liệu, cấu hình, ranh giới); *Prompt #08:* `test_dow_review.py` (hồi quy R1–R3, kịch bản Protected 01–07 và ca khó 1–10 với trạng thái từng nến, tick 0.1/0.25, symbol khác, prefix 100/200/300), `test_dow_pipeline.py` (ReplayMarketDataSource → MarketDataService → Swing → Dow cho H1/H4, replay từng nến = batch, cổng chất lượng dữ liệu). Kết quả: [TEST_REPORT.md](TEST_REPORT.md).

## 10. Hiệu năng (Prompt #08)

Batch: Dow 1,2 s trên 40 486 nến H1 thật (Swing 6,2 s). Một `update` incremental trên chuỗi đó ≈ 0,43 s, chủ yếu do xác minh hash chain toàn tiền tố (bắt buộc để chống repaint khi resume, cùng cơ chế Swing). Đủ cho live (một lần mỗi nến đóng); backtest từng nến bằng cách gọi lại `update` có độ phức tạp O(n²) – Context 10 cần cơ chế replay phù hợp (ví dụ chạy batch rồi dùng `structure_at(T)`, vốn đã được chứng minh bằng replay). `structure_at` ≈ 6 ms / lần trên H1 đầy đủ.
