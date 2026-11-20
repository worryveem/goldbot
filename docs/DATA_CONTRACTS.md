# DATA CONTRACTS – Gold Trading Signal Bot

- Trạng thái tài liệu: **PROPOSED (D-011)** – hợp đồng làm việc cho Context 02 trở đi (chuẩn hóa ở Prompt #02, 2026-11-17; mục 1.1–1.3 thêm ở Prompt #02). Không phải implementation. Giá trị ngưỡng trong mô tả trường lấy từ rule LOCKED; tên lớp/trường vẫn PROPOSED.
- Phạm vi: đối tượng dữ liệu **logic** truyền giữa các tầng (ENG-11). Kiểu được viết theo ký hiệu Python chỉ để mô tả; tên lớp/trường có thể đổi khi triển khai nếu giữ nguyên ngữ nghĩa và được ghi vào DECISIONS.
- Không định nghĩa threshold chiến lược. Trường phụ thuộc quy tắc `UNRESOLVED` được đánh dấu **[UNRESOLVED → Q-xxx]**: trường tồn tại trong hợp đồng, cách tính giá trị chưa được chốt.

## 0. Quy ước chung

| Quy ước | Nội dung | Nguồn |
|---|---|---|
| Timestamp | `datetime` / `pd.Timestamp` **tz-aware UTC**. Timestamp naive là lỗi. | ENG-20 |
| Thời gian nến | `open_time` = giờ **mở** nến; `close_time = open_time + bar_duration(timeframe)` (danh nghĩa). | ENG-21 |
| Thời điểm sẵn có | Mọi đối tượng phái sinh có một trường thời điểm sẵn có (`confirmed_at`, `created_at`, `as_of`...) = `close_time` của nến **cuối cùng** cần để tạo ra nó. Một đối tượng chỉ được dùng tại thời điểm đánh giá `T` khi trường đó `<= T`. | ENG-30, SWG-02 |
| Thời điểm đánh giá `T` | `T` luôn là `close_time` của một nến đã đóng (không phải đồng hồ hệ thống). | ENG-12, ENG-22 |
| Bất biến | Đối tượng là giá trị bất biến (`frozen`). Thay đổi trạng thái = **phiên bản mới** của đối tượng hoặc **sự kiện** mới, không sửa đối tượng cũ đã phát hành. | ENG-11, ENG-32, SWG-04 |
| Định danh | ID **xác định** (deterministic) tính từ khóa tự nhiên (symbol, timeframe, loại, `open_time` của nến neo...), không dùng số ngẫu nhiên hay số thứ tự dòng → chạy lại trên cùng dữ liệu cho cùng ID. Công thức cụ thể chốt khi triển khai (PROPOSED). | ENG-31 |
| Giá | `float` (float64, cùng đơn vị với nến: USD/oz cho XAUUSD). **Không làm tròn** trong tầng phân tích; làm tròn chỉ ở tầng hiển thị Telegram (Q-072). | – |
| Symbol / timeframe | `symbol: str` (ví dụ `"XAUUSD"`, không hardcode trong logic – GEN-02); `timeframe: Timeframe` với `Timeframe ∈ {"H1", "H4"}` (mở rộng được). | GEN-02, GEN-06 |
| Chiều | `Side ∈ {"BUY", "SELL"}`. BUY và SELL dùng **cùng** cấu trúc dữ liệu (ARC-01); quy tắc SELL có thể chưa được chốt (DOW-08). | ARC-01 |
| Truy vết | Đối tượng phái sinh mang `rule_version` (ví dụ `"V1"`) và `config_hash` (hash cấu hình chiến lược dùng để tạo nó). | SWG-01, ENG-34 |
| Lý do | Danh sách mã lý do (`reason_codes: tuple[str, ...]`) chỉ dùng nội bộ (log/storage) – không vào tin Telegram. | TG-03, TG-04 |
| Signal-only | Không hợp đồng nào chứa trường/hành động đặt, sửa, hủy, đóng lệnh; dữ liệu chỉ phục vụ phân tích và thông báo (ARCH-001…008). | DEC-ARCH-002 |
| Live = backtest | Cùng hợp đồng cho live và backtest; chỉ nguồn `MarketQuote.source` khác nhau. | ENG-33 |

Ký hiệu cột: **Req** = Required (R) / Optional (O).

---

## 1. Candle

Một nến OHLC **đã đóng**. Trong bộ nhớ dùng định dạng chuẩn hiện có (`DataFrame` index `time` UTC, cột `quality.REQUIRED_COLUMNS`); `Candle` là hợp đồng logic của một dòng + metadata của chuỗi.

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `symbol` | `str` | R | Mã broker đã resolve. Metadata chuỗi. |
| `timeframe` | `Timeframe` | R | Metadata chuỗi. |
| `open_time` | `datetime` UTC | R | Giờ mở nến. Duy nhất, tăng dần trong chuỗi. Phải nằm trên **lưới nến của broker** (H1: lưới giờ; H4: lưới 4h theo giờ server, không phải lưới UTC – xem Q-009). |
| `close_time` | `datetime` UTC | R (tính) | `open_time + bar_duration`. Danh nghĩa; nến cuối tuần có thể kết thúc giao dịch sớm hơn (chỉ gây trễ, không gây look-ahead). |
| `open`, `high`, `low`, `close` | `float` | R | Hữu hạn, > 0; `high >= max(open, close)`; `low <= min(open, close)`. Không bao giờ sửa. |
| `tick_volume`, `real_volume` | `int` | R | >= 0. |
| `spread` | `int` | R | Đơn vị **point** của MT5, >= 0. Đổi sang giá cần `point` của symbol (chưa thu thập – Q-063). |
| `price_source` | `{"bid","ask","last","unknown"}` | R (metadata) | Nguồn giá của nến. Cấu trúc dùng Close theo cơ sở nến của broker; BUY thực thi theo Ask, SELL theo Bid (DOW-18). Ghi giá trị thực khi thu thập (Context 02). |
| `trade_tick_size`, `point`, `digits` | `float`, `float`, `int` | R (metadata symbol) | Cần cho epsilon (SWING-009), `h` (ENTRY-003), buffer (RISK-001), làm tròn (RISK-010); `point` không phải lúc nào cũng bằng `tick_size`. |
| `available_at` | `datetime` UTC | R (tính) | `= close_time`. Nến chỉ được dùng khi `available_at <= T`. |

Quy tắc chuỗi: không có nến chưa đóng (ENG-22), không forward-fill (ENG-23), gap được phân loại chứ không lấp, trùng giống hệt → giữ 1, trùng mâu thuẫn → dừng (ENG-24).

---

### 1.1. MarketQuote

Giá Bid/Ask live, dùng cho Touch Monitor (ENTRY-007) và chốt Risk (RISK-007, RISK-008). Chỉ đọc qua `symbol_info_tick` (ENG-53).

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `symbol` | `str` | R | |
| `bid`, `ask` | `float` | R | Hữu hạn, > 0, `ask >= bid`. |
| `spread` | `float` | R (tính) | `ask − bid` theo giá (không phải point). |
| `quote_time` | `datetime` UTC | R | Thời gian tick của MT5, là **giờ server** → chuyển qua `BrokerClock` (ENG-20, Q-092). |
| `received_at` | `datetime` UTC | R | Đồng hồ hệ thống lúc nhận (I/O ở rìa). Dùng để phát hiện quote cũ (RISK-008; ngưỡng: config, Q-074). |
| `source` | `{"mt5_tick","historical_tick","bar_model"}` | R | `bar_model` = mô phỏng chạm trên OHLC trong backtest (ENTRY-007, RISK-010). |
| `is_valid` | `bool` | R (tính) | `False` → không dùng; RISK-008 loại tín hiệu. |

### 1.2. SymbolSpecification

Thông tin symbol của broker, đọc chỉ đọc qua `symbol_info` và lưu kèm metadata dữ liệu.

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `symbol`, `broker_server` | `str` | R | Định danh nguồn (khớp metadata `data/raw`). |
| `digits` | `int` | R | |
| `point` | `float` | R | > 0. |
| `trade_tick_size` | `float` | R | > 0. Dùng cho epsilon (SWING-009/019), `h` (ENTRY-003), buffer (RISK-001), slippage 1 tick (RISK-007), làm tròn (RISK-010). `point` ≠ `tick_size` là hợp lệ. |
| `price_source` | `{"bid","ask","last","unknown"}` | R | Cơ sở nến của broker (DOW-18). |
| `retrieved_at` | `datetime` UTC | R | |
| `spec_hash` | `str` | R | Thay đổi spec → ghi log; dữ liệu khác spec không được trộn (giống kiểm tra metadata hiện có của `storage`). |

### 1.3. AnalysisManifest

Mốc khởi tạo cố định cho mỗi (symbol, timeframe) (DOW-20, SWING-015, SWING-022). Là trạng thái bền vững; **không** tự sinh lại khi restart.

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `symbol`, `timeframe` | | R | |
| `broker_server`, `broker_timezone`, `broker_time_offset_hours` | | R | Nguồn và đồng hồ đã xác minh (ENG-20). |
| `analysis_start_utc` | `datetime` UTC | R | Chọn một lần từ dữ liệu sẵn có, ghi cố định. |
| `warmup_bars` | `int` | R | Mặc định 250 (SWING-015); 250 nến thực đầu tiên sau mốc, không tín hiệu (SWING-022). |
| `data_snapshot_id` | `str` | R | Định danh/hàm băm dữ liệu dùng để replay (backtest và live cùng mốc – DOW-20). |
| `algorithm_versions` | `dict[str, str]` | R | Phiên bản swing/ATR/dow/... và `config_hash`. |
| `atr_parity_status` | `{"UNVERIFIED","PASSED","FAILED"}` | R | `!= PASSED` → live alert tắt (SWING-017). |
| `created_at` | `datetime` UTC | R | |
| `checkpoints` | `tuple[(as_of: datetime, state_ref: str), ...]` | O | Snapshot trạng thái hợp lệ để phục hồi (SWING-015, SWING-020). |

## 2. SwingPoint

Một đỉnh/đáy swing do Swing Engine tạo. **Không** chứa nhãn HH/HL/LH/LL (thuộc Dow Engine, mục 3.1).

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `swing_id` | `str` | R | Xác định từ (`symbol`, `timeframe`, `level`, `kind`, `pivot_time`, `algorithm_id`). |
| `symbol`, `timeframe` | | R | |
| `kind` (= `type` của DEC-SWING-001) | `{"HIGH","LOW"}` | R | Trong mỗi cấp, pivot xác nhận xen kẽ HIGH/LOW (LOCKED SWING-006). |
| `price` | `float` | R | Giá cực trị thực tế = `high` (HIGH) / `low` (LOW), gồm râu; không làm tròn/gộp (LOCKED SWING-004, SWING-009). |
| `pivot_time` | `datetime` UTC | R | `open_time` của nến cực trị. |
| `status` | `{"TENTATIVE","CONFIRMED"}` | R | `TENTATIVE` không bao giờ đi vào quyết định yêu cầu xác nhận (SWG-03, ENG-32). |
| `detected_at` | `datetime` UTC | R | `close_time` của nến đầu tiên mà swing xuất hiện (ở dạng tạm thời hoặc xác nhận). |
| `confirmed_at` (= `confirmed_time` của DEC-SWING-001) | `datetime` UTC \| `None` | R nếu `CONFIRMED` | `close_time` của nến có Close đảo chiều đủ `k * atr_at_pivot` (LOCKED SWING-005, SWING-012). Thứ tự xử lý trên cùng nến: [UNRESOLVED → SWING-OPEN-03]. Validation: `confirmed_at >= pivot_time` (DEC-SWING-001 §4.6); khi triển khai đặt tên trường thống nhất một trong hai. |
| `confirmation_bar_time` | `datetime` UTC \| `None` | O | `open_time` của nến xác nhận (tiện truy vết). |
| `level` | `{"MINOR","STRUCTURAL"}` | R | Cấp ZigZag (LOCKED SWING-003); hai cấp có chuỗi pivot độc lập. STRUCTURAL → Dow chính; MINOR → dao động phụ/nhịp hồi/Entry (LOCKED SWING-013). |
| `atr_at_pivot` | `float` | R | ATR(14) tương thích MT5 `iATR` tại nến cực trị, đóng băng làm ngưỡng xác nhận (LOCKED SWING-002, SWING-007; parity: SWING-OPEN-02). |
| `pivot_bar_id`, `confirmation_bar_id`, `atr_source` | `str` | O | Lưu khi dữ liệu cho phép để phát lại chính xác (DEC-SWING-001 §1.2). |
| `algorithm_id` | `str` | R | Tên + phiên bản thuật toán swing (SWG-01: cùng một thuật toán cho backtest/paper/live). |
| `params_hash` | `str` | R | Hash tham số swing đã dùng. |

Bất biến: khi `status = CONFIRMED`, mọi trường là cố định vĩnh viễn (SWG-04). Swing `TENTATIVE` có thể biến mất hoặc bị thay; việc đó **không** được tính là repaint vì nó chưa từng được dùng.

*Hiện thực (Prompt #05, 2026-11-17, D-013 PROPOSED):* `strategy.swing.models.SwingPivot` (chỉ CONFIRMED) và `SwingCandidate` (status `PENDING` – tương ứng `TENTATIVE` ở trên, kiểu riêng, không có `confirmed_time`). Tên trường: `kind` (alias `type`), `confirmed_time` (alias `confirmed_at`), `confirmation_bar_time`, `pivot_bar_index` / `confirmation_bar_index` (số nguyên, đếm nến thực từ `analysis_start_utc`) thay cho `pivot_bar_id` / `confirmation_bar_id`; thêm `threshold`, `confirmation_close`, `k`, `sequence`, `bootstrap`, `in_warmup`, `crosses_long_unclassified_gap`, `atr_parity_status`. `detected_at` không lưu. `swing_id` theo đúng khóa tự nhiên ở trên. Ngữ nghĩa không đổi.

---

## 3. MarketStructure

Ảnh chụp cấu trúc Dow của một (`symbol`, `timeframe`) tại thời điểm `T`, chạy riêng cho H1 và H4, chỉ từ pivot **STRUCTURAL** `CONFIRMED` có `confirmed_at <= T` (SWING-013) và nến có `close_time <= T`. Sự kiện xử lý theo thời điểm sẵn có tăng dần (DOW-21).

### 3.1. LabeledSwing (thành phần)

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `swing_id` | `str` | R | Tham chiếu `SwingPoint` STRUCTURAL đã xác nhận. |
| `label` | `{"HH","HL","LH","LL","EH","EL","FIRST"}` | R | So với pivot Structural **cùng loại liền trước** đã xác nhận; trong epsilon (SWING-009) → `EH`/`EL`, không phải HH/HL/LH/LL (DOW-11). `FIRST` = chưa có pivot cùng loại để so (PROPOSED). ATR dùng cho epsilon: [UNRESOLVED → SWING-OPEN-04]. |
| `compared_to` | `str` \| `None` | R | `swing_id` của pivot tham chiếu (None nếu `FIRST`). |
| `labeled_at` | `datetime` UTC | R | `= confirmed_at` của swing. |

### 3.2. StructureEvent (thành phần, append-only)

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `event_id` | `str` | R | Xác định. |
| `kind` | enum, xem dưới | R | |
| `event_time` | `datetime` UTC | R | Thời điểm sẵn có của sự kiện (`close_time` nến gây ra / `confirmed_at` pivot). |
| `trigger_bar_time` | `datetime` UTC | R | `open_time` của nến đó. |
| `trigger_close` | `float` \| `None` | R với sự kiện phá mốc | Close của nến kích hoạt. |
| `reference_id`, `reference_price` | | R với sự kiện phá mốc | Mốc Protected bị phá. |
| `state_before`, `state_after` | `TrendState` | R | |

`kind`:
- `PROTECTED_HL_SET`, `PROTECTED_LH_SET` – mốc được xác lập/cập nhật sau khi HH/LL xác nhận (DOW-12, DOW-13).
- `PROTECTED_HL_VIOLATED` – `close < PHL` **strict**; UP → TRANSITION (DOW-15, DOW-17). Bằng đúng mốc hoặc chỉ râu xuyên: không tạo sự kiện.
- `PROTECTED_LH_BROKEN` – `close > PLH` strict; DOWN → TRANSITION; ghi log là trigger độc lập (DOW-14, DOW-21).
- `TREND_CONFIRMED_UP`, `TREND_CONFIRMED_DOWN` – từ `UNDETERMINED` (cặp rõ ràng + Protected, DOW-16) hoặc từ `TRANSITION` (cặp mới sau điểm phá + Protected, DOW-21).
- (Tùy chọn) `WICK_PIERCE_PROTECTED`, `CLOSE_EQUAL_PROTECTED` – chỉ log/kiểm thử biên, không đổi trạng thái.

### 3.3. TrendState (enum) – LOCKED DOW-21

| Giá trị | Ý nghĩa | Rule |
|---|---|---|
| `UNDETERMINED` | Chưa có cặp HH+HL / LL+LH rõ ràng kèm Protected, hoặc thiếu `analysis_start_utc`. Không tín hiệu. | DOW-16, DOW-20 |
| `UP` | Xu hướng tăng đã xác nhận, Protected HL hoạt động. Nhãn Telegram `UPTREND`. | DOW-12, DOW-16, DOW-21 |
| `DOWN` | Xu hướng giảm đã xác nhận, Protected LH hoạt động. Nhãn Telegram `DOWNTREND`. | DOW-13, DOW-16, DOW-21 |
| `TRANSITION` | Mốc bảo vệ vừa bị phá bằng Close; chờ cặp cấu trúc mới đã xác nhận + Protected. Không tín hiệu. | DOW-14, DOW-15, DOW-21 |

Trường phụ (PROPOSED): `transition_from ∈ {"UP","DOWN"}` và `transition_trigger_event_id` để truy vết hướng phá. Bảng chuyển trạng thái: [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md) mục 6.3.

### 3.4. MarketStructure (snapshot)

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `symbol`, `timeframe` | | R | `timeframe ∈ {"H1","H4"}`; H4 chỉ dùng nến H4 đã đóng (ENTRY-008). |
| `as_of` | `datetime` UTC | R | `close_time` của nến cuối được dùng. |
| `analysis_start_utc` | `datetime` UTC \| `None` | R | Mốc đã lưu (DOW-20); `None` → `trend_state = UNDETERMINED`. |
| `trend_state` | `TrendState` | R | |
| `state_since` | `datetime` UTC \| `None` | R | |
| `labeled_swings` | `tuple[LabeledSwing, ...]` | R | Chỉ STRUCTURAL, `confirmed_at <= as_of`. |
| `protected_hl`, `protected_lh` | `ProtectedSwing` \| `None` | R | |
| `latest_impulse` | `(start_swing_id, end_swing_id)` \| `None` | R | Impulse Structural đã xác nhận đầy đủ gần nhất (UP: Low→High, DOWN: High→Low) – dùng cho ENTRY-001. |
| `events` | `tuple[StructureEvent, ...]` | R | Append-only. |
| `rule_version`, `config_hash` | `str` | R | |

Validation: snapshot tại `T` trên dữ liệu cắt tại `T` giống hệt snapshot toàn bộ lọc `<= T` (ENG-31, SWING-014).

---

## 4. ProtectedSwing

Mốc bảo vệ cấu trúc; kiểu **riêng**, không dùng chung với swing đặt SL (SL-04, RISK-001).

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `protected_id` | `str` | R | Xác định từ (`role`, `swing_id`). |
| `role` | `{"PROTECTED_HL","PROTECTED_LH"}` | R | |
| `swing_id` | `str` | R | Pivot STRUCTURAL `CONFIRMED`. |
| `price` | `float` | R | = `SwingPoint.price`; so với **Close** strict theo độ chính xác chuẩn hóa (DOW-17). |
| `pivot_time`, `swing_confirmed_at` | `datetime` UTC | R | |
| `led_to_swing_id` | `str` | R | HH (cho PROTECTED_HL) / LL (cho PROTECTED_LH) Structural xác nhận gần nhất mà pivot này đứng **ngay trước và dẫn tới** (DOW-12, DOW-13). |
| `designated_at` | `datetime` UTC | R | `= confirmed_at` của `led_to_swing_id` (chỉ cập nhật sau khi HH/LL xác nhận). |
| `status` | `{"ACTIVE","VIOLATED","SUPERSEDED"}` | R | `VIOLATED` chỉ do Close vượt strict; `SUPERSEDED` khi HH/LL mới xác nhận thay mốc. |
| `violated_at`, `violation_bar_time`, `violation_close` | | R nếu `VIOLATED` | |
| `superseded_at`, `superseded_by` | | R nếu `SUPERSEDED` | |

*Hiện thực (Prompt #07, 2026-11-17, D-014 PROPOSED):* `strategy.dow.models` – `LabeledSwing` (thêm `kind`, `price`, `pivot_time`, `pivot_bar_index`, `confirmation_bar_index`, `sequence`, `difference`, `epsilon`, `in_warmup`; `labeled_at` = `confirmed_time`), `StructureEvent` (thêm `bar_index`, `ordinal`, `reason_codes`, `evidence_swing_ids`, `trigger_event_id`; kind bổ sung `PROTECTED_*_RETAINED`, `PROMOTION_DEFERRED`), `TrendState`, `ProtectedSwing` (thêm `designation_bar_index`, `violation_bar_index`; `at(T)` trả phiên bản đúng tại `T`), `MarketStructure` (thêm `status`/`reasons` dữ liệu tách khỏi `trend_state`, `transition_from`, `transition_trigger_event_id`, `latest_high`, `latest_low`, `secondary_reaction`, `bars_processed`, `warmup_bars`, `swing_params_hash`; `latest_impulse` là đối tượng `Impulse` thay cho cặp id). `EH`/`EL` = Equal High/Low. Ngữ nghĩa các trường đã có không đổi.

---

## 5. Trendline

Đường từ pivot STRUCTURAL đã xác nhận; chỉ là bộ lọc/nguồn Entry, **không** đổi Dow (TL-02, TL-03, DOW-22).

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `trendline_id` | `str` | R | Xác định từ (`symbol`, `timeframe`, `direction`, ID 3 pivot neo). |
| `version` | `int` | R | Tăng khi cặp neo xác nhận mới thay đường (TREND-004). |
| `symbol`, `timeframe` | | R | Hiện chỉ H1 (TREND-002, TREND-005). |
| `direction` | `{"BULL","BEAR"}` | R | Một đường hoạt động mỗi (symbol, timeframe, direction) (TREND-004). |
| `anchor_1_id`, `pivot_mid_id`, `anchor_2_id` | `str` | R | BULL: L1, H1, L2 (L2 > L1); BEAR: H1, L1, H2 (H2 < H1). Đường đi qua anchor_1–anchor_2 (TREND-001). |
| `anchor_1_bar_index`, `anchor_2_bar_index` | `int` | R | Chỉ số nến thực quan sát được (không nến cuối tuần giả) (TREND-003). |
| `anchor_1_price`, `anchor_2_price` | `float` | R | |
| `break_prerequisite_time` | `datetime` UTC | R | `close_time` của nến đã đóng phá lên trên H1 (BULL) / xuống dưới L1 (BEAR) (TREND-001; nghĩa "phá": Q-093). |
| `available_at` | `datetime` UTC | R | `max(confirmed_at các neo, break_prerequisite_time)` – đường không tồn tại trước thời điểm này (TREND-006, TL-06). |
| `slope_per_bar` | `float` | R | `(anchor_2_price − anchor_1_price) / (anchor_2_bar_index − anchor_1_bar_index)`; `value_at(bar_index)` tuyến tính theo chỉ số nến. |
| `status` | `{"ACTIVE","BROKEN","INACTIVE_DOW","SUPERSEDED"}` | R | `BROKEN`: nến đóng vượt đường quá epsilon (TREND-002); `INACTIVE_DOW`: Dow rời chiều tương ứng (TREND-004); `SUPERSEDED`: phiên bản mới. |
| `status_changed_at` | `datetime` UTC \| `None` | O | |
| `events` | `tuple[TrendlineEvent, ...]` | R | Append-only. |

`TrendlineEvent`: `kind ∈ {"TOUCH","BREAK"}` (TL-04), `event_time`, `bar_index`, `line_value`, `price_used` (`TOUCH`: râu hoặc quote live trong dải dung sai và nến đã đóng gần nhất đúng phía; `BREAK`: Close nến đã đóng vượt epsilon). `BREAK` không sinh `StructureEvent` (DOW-22).

**Hiện thực (Prompt #09, D-015 LOCKED – tên lớp ở `strategy/trendline/models.py`):**
- Giữ nguyên ngữ nghĩa các trường trên. `anchor_*_bar_index`, `anchor_*_price`, `pivot_mid_*` nằm trong `AnchorTriple` (truy cập trực tiếp qua thuộc tính của `Trendline`). Thêm: `break_bar_index`, `break_bar_time`, `break_close`, `available_bar_index`, `dow_state_at_birth`, `born_active` (False → `INACTIVE_DOW` từ lúc sinh, TREND-009), `status_bar_index`, `status_reason`, `superseded_by`, `break_line_value`, `break_trigger_close`, `rule_version`, `config_hash`. `Trendline.at(T)` trả phiên bản đúng tại `T`; `value_at(bar_index)` theo trục nến thực.
- `version`: đếm 1..n mọi đường của một (symbol, timeframe, direction), kể cả đường sinh ra `INACTIVE_DOW`. `trendline_id` = hash(symbol, timeframe, direction, 3 swing id).
- `TrendlineCandidate` (kiểu riêng, không bao giờ là đường): `candidate_id` (= id đường nếu thành), `anchors`, `opened_at` (= xác nhận anchor_2), `outcome ∈ {PENDING, BORN, EXPIRED}`, `closed_at`.
- Sự kiện: log của lần chạy `TrendlineEvent` (`event_id`, `kind`, `direction`, `event_time`, `bar_index`, `ordinal`, `reference_id`, `reason_codes`, `line_value`, `price_used`, `dow_state`) với `kind ∈ {CANDIDATE_OPENED, CANDIDATE_EXPIRED, ANCHOR_REJECTED, LINE_AVAILABLE, LINE_BREAK, LINE_INACTIVE_DOW, LINE_SUPERSEDED}` (`LINE_BREAK` = `BREAK` ở trên). `TOUCH` **không** do engine ghi vì dải chạm cần spread live (TREND-011); Context 06 đánh giá bằng `assess_touch` → `TouchAssessment`.
- `TrendlineState` (view tại `T`): `active_bull`/`active_bear`, `candidate_bull`/`candidate_bear`, `lines`, `events`, `dow_trend`, `last_close`, `status` (READY/WARMING_UP/PAUSED/BLOCKED).

---

## 6. CorrectionZone

Hành lang điều chỉnh của impulse Structural gần nhất – nguồn `CORRECTION_ZONE` (ENTRY-001).

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `zone_id` | `str` | R | Xác định từ (`symbol`, `timeframe`, `impulse_start_id`, `impulse_end_id`). |
| `symbol`, `timeframe` | | R | H1. |
| `direction` | `{"UP","DOWN"}` | R | UP: impulse Low→High; DOWN: High→Low. |
| `impulse_start_id`, `impulse_end_id` | `str` | R | Pivot Structural đã xác nhận đầy đủ. |
| `impulse_start_price`, `impulse_end_price` | `float` | R | |
| `corridor_low`, `corridor_high` | `float` | R | Dải hồi 1/3–2/3 của impulse. |
| `subzones` | `tuple[(fraction: float, low: float, high: float), ...]` | R | 3 vùng con tâm tại 1/3, 1/2, 2/3; nửa rộng `h` đóng băng (ENTRY-003); cắt trong hành lang. |
| `half_width` | `float` | R | `h` lúc tạo (ENTRY-003). |
| `created_at` | `datetime` UTC | R | `>= confirmed_at` của `impulse_end_id`. |
| `status` | `{"ACTIVE","CANCELLED","EXPIRED","ALERTED"}` | R | Hủy theo ENTRY-005. |

Hồi < 1/3 không làm mất xu hướng (DOW-19) nhưng không tạo vùng con nào được chạm.

*Hiện thực (Prompt #11, D-016 PROPOSED):* không có lớp `CorrectionZone` riêng. Mỗi vùng con là một `EntryCandidate` nguồn `CORRECTION_ZONE` (`fraction` = `"1/3"`/`"1/2"`/`"2/3"`, `level_price` = tâm, `corridor_low`/`corridor_high`, `leg: LegRef` = impulse start/end id + giá + `available_at`), vì mỗi vùng con có vòng đời, khóa (ENTRY-011) và chạm riêng. Trạng thái `ALERTED` không tồn tại ở Context 06: "đã chạm" do `TouchLedger` theo dõi.

---

## 7. EntryCandidate

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `candidate_id` | `str` | R | Xác định từ (`symbol`, `side`, chân cấu trúc, các `source_ids` đã sắp xếp). |
| `setup_identity` | `str` | R | Khóa ổn định cho TG-09 (thành phần: Q-071 một phần). |
| `symbol`, `timeframe` | | R | `timeframe = "H1"` (ENTRY-006, TG-08). |
| `side` | `Side` | R | BUY chỉ khi H4 `UP` và H1 `UP`; SELL chỉ khi H4 `DOWN` và H1 `DOWN` (ENTRY-006). |
| `sources` | `tuple[EntrySource, ...]` | R | ⊆ {`TRENDLINE_INTERACTION`, `CORRECTION_ZONE`, `HL_LH_RETEST`} (ENTRY-008); nhiều phần tử khi là vùng hợp lưu (giao – ENTRY-004). |
| `source_ids` | `tuple[str, ...]` | R | Thứ tự xác định (ENTRY-004). |
| `structural_leg_id` | `str` | R | Chân cấu trúc (impulse/pivot) mà ứng viên thuộc về; bị thay → hủy (ENTRY-005). |
| `analysis_low`, `analysis_high` | `float` | R | Vùng theo giá phân tích (Bid của nến). |
| `entry_low`, `entry_high` | `float` | R | Vùng giá **thực thi**: BUY = dải Ask, SELL = dải Bid; `entry_low <= entry_high` (ENTRY-003, ENTRY-008). Vùng trendline chiếu theo nến hiện tại tới khi cảnh báo, rồi đóng băng. |
| `half_width` | `float` | R | `h` đóng băng lúc tạo (ENTRY-003). |
| `atr14_at_creation`, `spread_at_creation`, `tick_size` | `float` | R | Snapshot (ENTRY-008). |
| `trendline_id`, `trendline_version` | `str`, `int` | R | Đường hoạt động dùng cho bộ lọc TREND-005 (bắt buộc trong V1.1). |
| `h1_state`, `h4_state` | `TrendState` | R | Trạng thái lúc tạo. |
| `protected_id` | `str` | R | |
| `created_at` | `datetime` UTC | R | `close_time` nến H1 đã đóng tạo ứng viên. |
| `expires_at` | `datetime` UTC | R | `close_time` của nến H1 đã đóng thứ 12 sau khi tạo (ENTRY-005). |
| `status` | `{"ACTIVE","ALERTED","CANCELLED","EXPIRED","REJECTED"}` | R | Không gửi tin khi CANCELLED/EXPIRED (ENTRY-005). |
| `cancel_reason` | `str` \| `None` | O | Một trong các lý do ENTRY-005 (nội bộ). |

Không có trường nến xác nhận (ENTRY-007).

*Hiện thực (Prompt #11, `strategy/entry/models.py`, D-016 PROPOSED):*
- `EntryCandidate`: `candidate_id` (= hash(symbol, timeframe, side, source, `reference_key`) – ENTRY-013 (Prompt #12): `CORRECTION_ZONE` = (impulse start, end, phân số), `HL_LH_RETEST` = (pivot, leg id), `TRENDLINE_INTERACTION` = (trendline id, version, leg id)), `setup_identity` (= `candidate_id`; Q-071 vẫn mở ở tầng Signal), `side`, `source` (một nguồn; hợp lưu nằm ở tầng chạm), `reference_key`, `fraction`, `level_price`, `corridor_low/high`, `zone_low`/`zone_high` (= `analysis_low/high` – giá phân tích; vùng trendline: `zone_at(bar_index)`), `half_width`, `atr14`, `spread`, `spread_source` (`h1_bar_spread`, ENTRY-009), `tick_size`, `price_basis`, `leg: LegRef` (= `structural_leg_id` + nội dung impulse), `protected_id`/`protected_price` (bảo vệ đang hiệu lực lúc tạo), `filter_line_id`/`filter_line_version` (= `trendline_id`/`trendline_version` của TREND-005), `pivot: PivotRef` (retest: `pivot_time`, `confirmed_at`), `line: Trendline` (nguồn trendline), `h1_trend`/`h4_trend`/`h4_as_of`, `created_at`, `created_bar_index`, `expiry_bar_index` (thay `expires_at`: giờ nến tương lai không được bịa; giờ hết hạn = `ended_at` khi `EXPIRED`), `price_position` (kiểm toán), `status ∈ {ACTIVE, CANCELLED, EXPIRED}`, `ended_at`, `ended_bar_index`, `end_reasons` (thay `cancel_reason`), `rule_version`, `config_hash`; `at(T)`, `to_dict()`.
- `entry_low`/`entry_high` (vùng **thực thi**) chỉ tồn tại trong `TouchEvent` – quy đổi bằng spread đồng thời lúc chạm (ENTRY-003).
- `EntryEvent` (`CANDIDATE_CREATED/CANCELLED/EXPIRED`, `event_time`, `bar_index`, `ordinal`, `reason_codes`); `EntryState` (view tại `T`: `active`, `eligible`, `reasons`, `source_reasons`, `half_width`, `filter_line`, `next_bar_index`, `alerts_enabled=False`).

### 7.1. TouchEvent (Prompt #11 – `strategy/entry/touch.py`)

Lần chạm đầu của một vùng chạm được (`AlertableZone`: một ứng viên, hoặc hợp lưu = giao của các ứng viên khác nguồn cùng chiều + leg – ENTRY-004). Dữ liệu đầu vào của Signal/Telegram; **không** phải cảnh báo, **không** phải lệnh.

| Field | Type | Ý nghĩa |
|---|---|---|
| `touch_event_id` | `str` | hash(symbol, timeframe, `zone_id`, FIRST_TOUCH) – không phụ thuộc quote nào chạm (chống trùng khi polling/restart/replay). |
| `zone_id`, `candidate_ids`, `sources`, `source_refs`, `leg_id` | | `zone_id` = id ứng viên hoặc hash id thành viên đã sắp xếp; `sources` theo thứ tự xác định (ENTRY-004). |
| `side`, `symbol`, `timeframe` | | |
| `analysis_low`, `analysis_high` | `float` | Vùng (hoặc giao) theo giá phân tích tại nến `bar_index`. |
| `entry_low`, `entry_high` | `float` | Vùng thực thi **đóng băng** lúc chạm: BUY Ask = phân tích + `spread_used`, SELL Bid = phân tích (cơ sở nến `bid`; DOW-18). `entry_low <= entry_high`. |
| `spread_used`, `half_widths`, `line_value` | | Spread đồng thời; `h` của từng thành viên; giá trị đường (thành viên trendline). |
| `bar_index`, `observed_at`, `window_start`, `window_end`, `observation_kind`, `intrabar_order_unknown`, `state_as_of` | | Nến đang hình thành; `observed_at` = lúc **biết** chạm (giờ quote UTC qua `BrokerClock`; với nến: giờ **đóng** nến – không ghi lùi về giờ mở, Prompt #12 R2); `window_start`/`window_end` = khoảng giá quan sát (quote: chính thời điểm quote; nến: mở → đóng); `QUOTE` / `CLOSED_BAR`; cờ thứ tự trong nến (ENTRY-007); close của nến H1 dùng làm trạng thái. Ràng buộc: `state_as_of <= window_start <= window_end <= observed_at`. |
| `price_basis`, `symbol` | `str` | Giá là giá broker `symbol` (MT5 XAUUSD) trên cơ sở `price_basis` (`bid`); **không** phải giá Binance XAUUSDT – không có quy đổi (Q-105). |
| `requires_risk_validation`, `alert_eligible` | `bool` | Luôn `True` / `False` ở Context 06 (model từ chối giá trị khác). |

`TouchObservation` (`from_quote` – chỉ `QuoteStatus.VALID`; `from_closed_bar` – chỉ replay, `observed_at` = giờ đóng nến; quan sát khai báo dùng được nhưng giá không hữu hạn/≤ 0, spread âm, khoảng đảo ngược hoặc Ask < Bid bị chuyển thành không dùng được – Prompt #12 R3); `TouchLedger` (`event_ids`, `consumed`, `add`, `to_dict`/`from_dict`) – giá trị bất biến, không ghi file.


### 7.2. EntrySnapshot (Prompt #12 – `strategy/entry/snapshot.py`)

Checkpoint để `EntryEngine.update` chạy tiếp sau nến H1 cuối đã xử lý (restart / incremental). JSON (`to_json`/`from_json`, NaN bị từ chối); engine không ghi file – runtime lưu (Context 08).

| Field | Ý nghĩa |
|---|---|
| `schema` | `entry_snapshot/v1` |
| `identity` | symbol, timeframe, `analysis_start_utc`, `algorithm_id`, `params_hash` (Entry), `dow_params_hash`, `swing_params_hash`, `trendline_params_hash`, `h4_dow_params_hash`, `tick_size`, `point`, `price_basis` – khác → `snapshot_identity_mismatch` |
| `last_bar_index`, `last_bar_time`, `chain` | Nến cuối đã xử lý và hash chain của các nến đã xử lý (`chain_hash` của Swing) – khác → `history_changed_since_snapshot` |
| `candidates`, `events`, `records` | `EntryCandidate.to_dict` (không có đối tượng `Trendline`: phân giải lại theo `trendline_id`/`version` từ Trendline run), `EntryEvent.to_dict`, bản ghi từng nến (đường lọc theo id + version). Tự mâu thuẫn (id, sự kiện ↔ trạng thái, thứ tự nến, đường không có) → `snapshot_inconsistent` |

`EntryCandidate.to_dict` bổ sung (tương thích ngược, chỉ thêm khóa): `leg_direction`, `leg_start_pivot_bar_index`, `leg_end_pivot_bar_index`, `pivot_kind`, `pivot_bar_index`. Dữ liệu đến muộn (ví dụ nến H4 trễ) **không** viết lại bản ghi của nến đã xử lý.

---

## 8. RiskPlan

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `plan_id`, `candidate_id` | `str` | R | |
| `side` | `Side` | R | |
| `quote_bid`, `quote_ask`, `quote_time` | `float`, `float`, `datetime` UTC | R | Quote live dùng để chốt (RISK-007); cũ/không hợp lệ → loại (RISK-008). |
| `entry_low`, `entry_high` | `float` | R | Vùng thực thi đã đóng băng. |
| `worst_entry` | `float` | R | BUY `entry_high`, SELL `entry_low` (RISK-003). |
| `slippage_per_side`, `fee_per_unit` | `float`, `float` \| `None` | R | Slippage mặc định 1 tick/phía (RISK-007); phí thiếu → `None`. |
| `cost_model_complete` | `bool` | R | `False` khi thiếu dữ liệu phí (RISK-007). |
| `sl_swing_id` | `str` | R | HL/LH Structural gần nhất phía ngoài vùng, hoặc Protected dự phòng (RISK-001). |
| `sl_source` | `{"STRUCTURAL","PROTECTED_FALLBACK"}` | R | |
| `sl_buffer` | `float` | R | `max(0.25*ATR14, current_spread, 2*tick_size)` (RISK-001). |
| `sl_price` | `float` | R | Làm tròn thận trọng theo `trade_tick_size` (RISK-010). |
| `risk_net` | `float` | R | Rủi ro từ `worst_entry` gồm slippage + phí (RISK-003). |
| `opposing_levels` | `tuple[(price: float, swing_id: str), ...]` | R | Pivot Structural xác nhận trong 300 nến H1 đã đóng, phía đối diện (RISK-009). |
| `tp_price` | `float` | R | Mặc định 2R net; mở rộng theo RISK-006 (công thức: Q-094); làm tròn thận trọng (RISK-010). |
| `rr_net` | `float` | R | `>= 2.0` mới hợp lệ (RISK-004). |
| `status` | `{"VALID","REJECTED"}` | R | |
| `reject_reasons` | `tuple[str, ...]` | R | Mã theo RISK-008 (quote cũ, SL > 4 ATR, spread > 0.15 ATR, cản trước 2R, hết hạn, trùng...). |
| `computed_at` | `datetime` UTC | R | Thời điểm chốt (quote touch). |

*Hiện thực (Prompt #13–#14, `strategy/risk/models.py`, D-017 LOCKED, DEC-RISK-001):* `RiskPlan` giữ tên trường của bảng trên và bổ sung (chỉ thêm, không đổi nghĩa):
- Định danh/nguồn: `plan_id` (= hash(`touch_event_id`, `risk_params_hash`, `entry_config_hash`, `dow_config_hash`, hash tham số Swing) – cùng lần chạm + cùng tham số mọi tầng → cùng id; Prompt #14 R2 thêm Dow/Swing), `touch_event_id`, `zone_id`, `candidate_ids`, `reference_candidate_id` (thành viên tham chiếu – RISK-018; thay `candidate_id` đơn lẻ vì một lần chạm có thể là hợp lưu), `sources`, `symbol`, `timeframe`, `observation_kind`, `price_basis`.
- Thời điểm: `computed_at` (= `observed_at` của lần chạm), `structure_as_of` (= `state_as_of` – cấu trúc/pivot SL/Dow đọc tại đây), `setup_created_at` (lúc tạo thành viên tham chiếu – ATR14, cửa sổ RISK-009). Ràng buộc: `setup_created_at <= structure_as_of <= computed_at`.
- **Không** có `quote_bid` / `quote_ask`: `TouchEvent` (Context 06) không mang Bid/Ask, chỉ mang vùng thực thi đã đóng băng và `spread_used` → `spread` (spread live lúc chạm – RISK-013); `quote_time` = `computed_at`. Bid/Ask cụ thể (nếu cần lưu) là việc của Signal Store (Context 08).
- Chi phí: `slippage_per_side` (giá), `fee_entry_rate` / `fee_exit_rate` (tỷ lệ của giá mỗi phía – RISK-014; thay `fee_per_unit`, `None` khi thiếu), `cost_model_complete`.
- SL: `stop: StopReference` (`source` = `sl_source`, `swing_id` = `sl_swing_id`, nhãn, giá, `pivot_time`, `pivot_bar_index`, `confirmed_at`, `protected_id` chỉ với `PROTECTED_FALLBACK`), `protected_id` (bảo vệ của thành viên tham chiếu – khác pivot SL được, SL-04), `sl_buffer`, `sl_price_raw`, `sl_price`, `sl_distance` (`|E − SL|`), `sl_distance_atr`, `spread_atr`, `atr14`, `tick_size`.
- R / TP: `risk_gross`, `risk_net` / `reward_net` / `rr_net` (chỉ khi cost model đủ; `None` nếu thiếu phí), `risk_net_excl_fees` / `reward_net_excl_fees` / `rr_net_excl_fees` (chỉ spread + slippage – kiểm toán, không phải net đã kiểm chứng), `reward_gross`, `rr_gross`; `opposing_levels` / `obstacles` / `extension_level` là `OpposingLevel` (`swing_id`, `kind`, `label`, `price`, `pivot_bar_index`, `confirmed_at`); `tp_2r_price`, `tp_4r_price`, `tp_ext_price`, `tp_price`, `tp_rule ∈ {TP_2R, TP_EXTENDED, TP_4R_CAP}`.
- RISK-017: `pre_entry_hit ∈ {SL, TP}` + `pre_entry_hit_bar_time`.
- `status ∈ {VALID, REJECTED}`, `reject_reasons` (mã `RejectReason`: `inputs_inconsistent`, `candidate_unknown`, `candidate_not_active`, `dow_not_aligned`, `structure_unavailable`, `atr_invalid`, `spread_invalid`, `precision_invalid`, `duplicate_setup`, `touch_state_stale` (Prompt #14 R1: lần chạm đọc trên trạng thái cũ hơn nến H1 đóng gần nhất trước khoảng giá – ENTRY-007), `spread_exceeds_max_atr`, `no_stop_reference`, `sl_inside_or_wrong_side`, `sl_exceeds_max_atr`, `non_positive_risk`, `obstacle_before_2r`, `tp_wrong_side`, `cost_model_incomplete`, `net_rr_below_min`, `sl_tp_reached_before_entry`), `notes` (chi tiết nội bộ). `VALID` ⇔ không lý do; plan VALID bắt buộc có SL/TP/`rr_net`, cost model đủ và `SL < entry_low <= entry_high < TP` (BUY) / `TP < entry_low <= entry_high < SL` (SELL). Plan bị loại vẫn giữ giá đã tính được để kiểm toán.
- Truy vết phiên bản: `rule_version`, `algorithm_id` (`risk/v1.1`), `risk_params_hash`, `entry_config_hash`, `dow_config_hash`; `alerts_enabled` luôn `False`. `to_dict()` JSON; engine không ghi file.

### 8.1. FuturesLeverage (LEV-001…004 – DEC-LEV-001)

Đòn bẩy **lý thuyết** cho hợp đồng Binance Futures tham chiếu (mặc định `XAUUSDT`), tính từ Entry/SL của tín hiệu. Chỉ để hiển thị; **không** chứa trường hay hành động đặt/sửa/đóng lệnh (ARCH-001…008). Không phải điều kiện lọc tín hiệu. Tên lớp/trường: PROPOSED (Context 07 chốt).

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `exchange`, `contract` | `str` | R | Mặc định `"binance_futures"`, `"XAUUSDT"` – từ config, không hardcode (GEN-02). Chỉ là nhãn tham chiếu. |
| `side` | `Side` | R | BUY = LONG, SELL = SHORT; cùng công thức (LEV-003). |
| `entry_price` | `float` | R | Giá Entry dùng trong công thức – lấy từ tín hiệu; giá nào trong vùng: [UNRESOLVED → Q-099]. |
| `sl_price` | `float` | R | SL của tín hiệu (`RiskPlan.sl_price`; đã làm tròn hay chưa: Q-099). Phải khác `entry_price` (khoảng cách = 0 → không tính, không tạo số giả). |
| `margin_usdt` | `float` | R | Mặc định 5 (LEV-002, config), > 0. |
| `target_loss_usdt` | `float` | R | Mặc định 5 (LEV-002, config), > 0. |
| `distance_ratio` | `float` | R (tính) | `abs(entry_price − sl_price) / entry_price`. |
| `leverage_theoretical` | `float` | R (tính) | `target_loss_usdt / (margin_usdt × distance_ratio)` – không làm tròn (LEV-002). |
| `leverage_display` | `str` \| `int` \| `None` | O | Giá trị hiển thị; *(2026-11-21, TG-15)* không lưu trên đối tượng – formatter Telegram tính khi hiển thị: làm tròn xuống số nguyên (`52x`), < 1 hoặc không hữu hạn → `N/A`, không trần sàn. |
| `notional_usdt` | `float` | O (tính) | `margin_usdt × leverage_theoretical` (= `target_loss_usdt / distance_ratio`). Thông tin, không phải lệnh. |
| `includes_costs` | `bool` | R | Luôn `False`: chưa gồm phí, funding, trượt giá (LEV-004). |
| `computed_at` | `datetime` UTC | R | = `RiskPlan.computed_at`. |
| `formula_version` | `str` | R | Ví dụ `"LEV-002/v1"`. |

Không có trường liquidation hay margin mode (LEV-004).

*Hiện thực (Prompt #13, `strategy/risk/leverage.py`):* `FuturesLeverage` với đúng các trường trên **trừ** `leverage_display` (Q-100 – định dạng ở Context 09); `formula_version = "LEV-002/v1"`, `includes_costs` luôn `False` (model từ chối giá trị khác). `compute_futures_leverage(side, entry_price, sl_price, *, settings, computed_at)` – người gọi truyền giá (Q-099); giá không hữu hạn/≤ 0, `entry == SL` hoặc SL sai phía của `side` → `ValueError`.

---

## 9. TradeSignal

Tạo khi quote live chạm lần đầu một ứng viên đủ điều kiện và `RiskPlan.status = VALID` (ENTRY-007). Bất biến sau khi gửi (ARC-06).

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `signal_id` | `str` | R | Xác định từ `setup_identity`. |
| `setup_identity` | `str` | R | Một cảnh báo mỗi setup (TG-09; thành phần: Q-071 một phần). |
| `symbol`, `side` | | R | Hiển thị. |
| `trend_label` | `{"UPTREND","DOWNTREND"}` | R | Hiển thị; từ `UP`/`DOWN` của H1 (khớp H4). |
| `entry_low`, `entry_high`, `sl_price`, `tp_price` | `float` | R | Hiển thị; giá đã làm tròn theo `trade_tick_size` (RISK-010); định dạng hiển thị: Q-072. *(Sửa 2026-11-21, Q-111 đóng – TG-14):* chỉ `sl_price`/`tp_price` được làm tròn (RISK-016); `entry_low`/`entry_high` là dải thực thi **chưa** làm tròn (vd. 97,575 với tick 0,01) và chỉ được làm tròn **khi hiển thị** ở Telegram, mở rộng ra ngoài (`entry_low` xuống, `entry_high` lên). |
| `rr` | `float` | R | Hiển thị (TG-10). Mặc định = `RiskPlan.rr_net` (R:R net, RISK-004) – xác nhận: Q-100 (c). |
| `leverage` | `FuturesLeverage` | R | Hiển thị (TG-10, LEV-001…004); tính ở Context 07, gắn vào tín hiệu ở Context 08. |
| `timeframe` | `"H1"` | R | **Chỉ nội bộ** (TG-03, TG-08). |
| `sources`, `candidate_id`, `plan_id` | | R | Nội bộ (TG-04, TG-09). |
| `setup_created_at` | `datetime` UTC | R | = `EntryCandidate.created_at` (nến đã đóng). |
| `touched_at` | `datetime` UTC | R | Thời điểm quote chạm (live) hoặc thời điểm mô phỏng (backtest). |
| `status` | `SignalStatus` | R | PROPOSED: `CREATED`, `NOTIFYING`, `NOTIFIED`, `NOTIFY_FAILED`, `SUPPRESSED_DUPLICATE`. Không có tin hủy/trạng thái trong V1.1 (ENTRY-005); vòng đời nội bộ khác: Q-070 một phần. |
| `reason_codes`, `rule_version`, `config_hash` | | R | Nội bộ. |
| `notification` | `NotificationRecord` \| `None` | O | |

`NotificationRecord`: `channel`, `message_id`, `first_attempt_at`, `sent_at`, `attempts`, `last_error` (đã che bí mật – ENG-41).

*Hiện thực (Prompt #15, `signals/models.py`, D-019 PROPOSED, DEC-SIGNAL-001):*
- `TradeSignal` giữ các trường bảng trên: `signal_id` (= hash(symbol, timeframe, `setup_identity`) – SIGNAL-001), `setup_identity` (= `zone_id` của lần chạm đầu), `symbol`, `side`, `trend_label`, `entry_low`/`entry_high`/`sl_price`/`tp_price` (từ `RiskPlan`, đã làm tròn – RISK-016), `rr` (= `rr_net`), `leverage` (`FuturesLeverage` với `worst_entry` + `sl_price` – SIGNAL-006; chưa có `leverage_display`, Q-100), `timeframe` (`H1`, nội bộ), `sources`, `plan_id`, `setup_created_at`, `touched_at` (= `observed_at` của lần chạm), `status` (`CREATED`; trạng thái gửi thuộc Context 09), `rule_version`, `config_hash`. Bổ sung: `rr_gross`, `direction_timeframe` (`H4`), `h1_trend`, `h4_trend`, `candidate_ids` + `reference_candidate_id` (thay `candidate_id` đơn lẻ – vùng hợp lưu có nhiều ứng viên), `touch_event_id`, `structure_as_of`, `observation_kind`, `price_basis`, `tp_rule`. **Không** có `reason_codes` trên tín hiệu: lý do nằm ở `SignalDecision`.
- `SignalDecision` (mới – một bản ghi cho mỗi setup identity, bất biến): `decision_id` (= `signal_id`), `setup_identity`, `symbol`, `timeframe`, `side`, `touch_event_id`, `plan_id`, `candidate_ids`, `outcome ∈ {READY, BLOCKED, REJECTED, SUPPRESSED_DUPLICATE}`, `gate_reasons` (`quote_freshness_unresolved`, `observation_not_live_quote`, `processed_late`, `observation_after_processing`, `atr_parity_unverified`, `plan_touch_mismatch`, `trend_state_inconsistent`, `leverage_unavailable`, `inputs_unverified`), `risk_reasons` (mã `RiskPlan.reject_reasons` giữ nguyên), `observed_at`, `processed_at`, `structure_as_of`, `observation_kind`, `signal` (`TradeSignal` khi READY, có thể có khi BLOCKED, không có khi REJECTED/DUPLICATE), `rule_version`, `config_hash`. Chỉ `READY` (`deliverable`) được giao cho Telegram.
- `SignalLedger`: `symbol`, `params_hash` (= `ledger_hash`, không gồm ngưỡng tuổi quote), `decisions` (thứ tự xử lý); `consumed`, `touch_event_ids`, `touch_ledger()`, `ready()`; JSON `signal_ledger/v1`. Store: `signal_ledger.json` + `signal_decisions.jsonl` trong `paths.signals_dir` (SIGNAL-005).
- *Prompt #16 (review):* thêm mã `symbol_mismatch` (tạm, không lưu – chạm khác symbol của sổ). Bất biến kiểm tra khi dựng **và** khi nạp snapshot/log: `decision_id = signal_id(symbol, timeframe, setup_identity)`; `gate_reasons` ⊂ `GateReason`, `risk_reasons` ⊂ `RejectReason` (mã lạ → lỗi); `observation_kind ∈ {QUOTE, CLOSED_BAR}`; `READY` ⇒ `observation_kind = QUOTE` và `observed_at ≤ processed_at`; `signal` (nếu có) cùng `signal_id`/`setup_identity`/`symbol`/`side`/`timeframe`/`touch_event_id`/`plan_id`/`candidate_ids`/`touched_at = observed_at`/`structure_as_of` với quyết định; giá và `rr`, `rr_gross` hữu hạn, `rr > 0`; `leverage.entry_price = worst_entry` (BUY `entry_high`, SELL `entry_low`), `leverage.sl_price = sl_price` (SIGNAL-006); sổ: không ứng viên nào thuộc hai quyết định, không lưu `SUPPRESSED_DUPLICATE`; JSON `NaN`/`Infinity` bị từ chối. Thời gian lưu ISO-8601 UTC (`+00:00`). Plan chỉ được dùng cho đúng lần quan sát đã tạo ra nó (`plan_matches_touch`).
- Ý nghĩa thời gian: `setup_created_at` (= `EntryCandidate.created_at`, đóng nến) ≤ `structure_as_of` (nến H1 đóng cuối trước cửa sổ quan sát) ≤ `touched_at` (= `observed_at`: lúc quote được biết; nến replay: lúc nến đóng) ≤ `processed_at` (đồng hồ ở rìa do người gọi truyền) với READY. `confirmed_at` của pivot/đường không xuất hiện ở Signal (đã kiểm ở Swing/Dow/Trendline/Entry). Không có `created_at`/`event_time` riêng.
- `NotificationRecord`: hiện thực ở Context 09 dưới tên `DeliveryRecord` (§9.2), lưu riêng – `TradeSignal.status` giữ `CREATED` (tín hiệu bất biến, SIGNAL-003).

### 9.1. Thông điệp Telegram (LOCKED – TG-02, TG-03, DEC-PACK §4; bổ sung TG-10 – DEC-LEV-001)

*Mẫu gốc (giữ để lưu vết):*

```text
{symbol} — {side}
Xu hướng: {trend_label}
Entry: {entry_low} - {entry_high}
SL: {sl_price}
TP: {tp_price}
```

*(Câu gốc)* Không có trường nào khác (không lý do, trạng thái, timeframe). Định dạng hiển thị số: [UNRESOLVED → Q-072].

*Mẫu hiện hành từ DEC-LEV-001 (TG-10):* thêm R:R và leverage; vẫn **không** có lý do, trạng thái chờ, timeframe (TG-03). Nhãn, thứ tự và định dạng số chưa chốt (Q-072, Q-100).

```text
{symbol} — {side}
Xu hướng: {trend_label}
Entry: {entry_low} - {entry_high}
SL: {sl_price}
TP: {tp_price}
R:R: {rr}
Leverage ({leverage.contract}): {leverage.leverage_display}x
```


*Mẫu hiện hành từ DEC-TG-001 (TG-11…TG-17, Prompt #17 – `notify/formatter.py`):* văn bản thuần (không `parse_mode`, D-020). Thứ tự dòng cố định; giá theo số chữ số của `trade_tick_size` (TG-14), dải Entry mở rộng ra ngoài khi hiển thị; R:R = `rr` (`rr_net`) 2 chữ số làm tròn xuống, leverage làm tròn xuống số nguyên hoặc `N/A` (TG-15); nhãn sàn + hợp đồng và tên nguồn giá từ config (TG-16); ba dòng phụ (TG-13). **Không** có phương pháp Entry, nguồn, timeframe, trạng thái, lý do (TG-03).

```text
{symbol} — {side}
Xu hướng: {trend_label}
Entry: {entry_low ↓tick} - {entry_high ↑tick}
SL: {sl_price}
TP: {tp_price}
R:R: {rr ↓0.01}
Leverage ({leverage_exchange_label} {leverage.contract}, tham khảo): {⌊leverage_theoretical⌋}x | N/A
ID: {signal_id}
Time: {touched_at:%Y-%m-%d %H:%M} UTC
Tín hiệu tham khảo — không tự đặt lệnh. Giá theo nguồn dữ liệu {price_source_label}, có thể lệch giá sàn giao dịch.
```

Không hiển thị được đầy đủ và đúng (SL/TP lệch lưới tick, thứ tự SL/Entry/TP sai sau làm tròn, symbol/nhãn có ký tự điều khiển hoặc > 32 ký tự, tin > 4096 ký tự) → `MessageFormatError`, không gửi.

### 9.2. DeliveryRecord (Prompt #17 – `notify/models.py`, D-020 PROPOSED, DEC-TG-001)

Trạng thái giao nhận của **một** tín hiệu, **một** loại tin (`trade_signal` – SIGNAL-003 không có tin cập nhật/hủy), **một** đích. Lưu ở `telegram_deliveries.json` (snapshot nguyên tử) + `telegram_deliveries.jsonl` (nhật ký) trong `paths.signals_dir`; không chứa token hay chat id.

| Field | Type | Req | Ý nghĩa / Validation |
|---|---|---|---|
| `delivery_id` | `str` | R | `"dlv_" + sha256(signal_id \| notification_type \| channel \| destination_ref)[:24]` – xác định, không đồng hồ/ngẫu nhiên. |
| `signal_id`, `symbol` | `str` | R | Từ `SignalDecision` (không đổi). |
| `notification_type` | `"trade_signal"` | R | Loại tin duy nhất của V1.1. |
| `channel` | `"telegram"` | R | TG-12. |
| `destination_ref` | `str` | R | `"dst_" + sha256(channel \| chat_id)[:16]` – bút danh; chat id không được lưu. |
| `status` | `DeliveryStatus` | R | `SENDING` (claim đã ghi trước khi gọi API) · `RETRY_WAIT` · `DELIVERED` · `FAILED` · `EXPIRED`; ba trạng thái cuối là cuối cùng (không ghi đè). Tương ứng PROPOSED §9: NOTIFYING / NOTIFIED / NOTIFY_FAILED. |
| `attempts` | `int` | R | Số lần gọi API đã claim (≤ 3 – TG-17). |
| `unknown_outcomes` | `int` | R | Lần thử có kết quả không rõ (timeout, crash khi `SENDING`, thành công hỏng) – mỗi lần là một khả năng trùng (TG-11); `0 ≤ unknown_outcomes ≤ attempts`. |
| `processed_at` | `datetime` UTC | R | `SignalDecision.processed_at`. |
| `deadline_at` | `datetime` UTC | R | `processed_at + max_delay_seconds` (TG-11). |
| `first_attempt_at`, `last_attempt_at` | `datetime` UTC \| `None` | O | Có khi `attempts > 0`. |
| `next_attempt_at` | `datetime` UTC \| `None` | O | Đúng khi `RETRY_WAIT`: `max(5 s × 2^(n−1), retry_after)` sau lần thứ n (TG-17). |
| `delivered_at` | `datetime` UTC \| `None` | O | Đồng hồ ở rìa ngay sau khi Telegram xác nhận; chỉ khi `DELIVERED`. |
| `message_id` | `int` \| `None` | O | Bằng chứng của Telegram (> 0); chỉ khi `DELIVERED`. |
| `text_sha256` | `str` \| `None` | O | SHA-256 nội dung đã gửi (không lưu nội dung). |
| `last_outcome` | `SendOutcome` \| `None` | O | `DELIVERED` / `RATE_LIMITED` / `TRANSIENT` / `UNKNOWN` / `PERMANENT`. |
| `last_error` | `str` | R | Mã + `description` của Telegram, đã che token/chat id (ENG-41), ≤ 200 ký tự. |
| `updated_at` | `datetime` UTC | R | Lúc ghi bản ghi. |

Ba mốc thời gian tách biệt: `TradeSignal.touched_at` (sự kiện), `processed_at` (quyết định Signal), `delivered_at` (Telegram xác nhận).

---

## 10. Ma trận thời điểm sẵn có (chống look-ahead)

| Đối tượng | Trường sẵn có | Được dùng tại `T` khi |
|---|---|---|
| Candle | `close_time` | `close_time <= T` |
| MarketQuote | `quote_time` (UTC) | Chỉ dùng cho chạm/chốt Risk; không dùng để dựng setup (ENTRY-007) |
| SymbolSpecification | `retrieved_at` | Spec có hiệu lực tại lúc dùng |
| AnalysisManifest | `created_at` | Cố định; không thay khi restart |
| SwingPoint | `confirmed_at` | `status = CONFIRMED` và `confirmed_at <= T` |
| LabeledSwing | `labeled_at` | `labeled_at <= T` |
| ProtectedSwing | `designated_at`; trạng thái theo `violated_at` / `superseded_at` | `designated_at <= T`; trạng thái đánh giá theo các mốc `<= T` |
| StructureEvent | `event_time` | `event_time <= T` |
| Trendline | `available_at`; sự kiện theo `event_time` | `available_at <= T` (TREND-006) |
| CorrectionZone | `created_at` | `created_at <= T` |
| EntryCandidate | `created_at` | `created_at <= T` (setup chỉ dùng nến H1/H4 đã đóng – ENTRY-007) |
| TouchEvent | `observed_at` (quote / giờ mở nến) | Chỉ với trạng thái Entry có `as_of <= observed_at`; vùng của nến đang hình thành sau `as_of`; nến dùng làm quan sát phải đã đóng (replay) |
| RiskPlan | `computed_at` (quote touch) | `computed_at <= T` |
| FuturesLeverage | `computed_at` (= RiskPlan) | Cùng thời điểm với RiskPlan; không dùng để dựng setup |
| TradeSignal | `touched_at` | `touched_at <= T`; không phát tín hiệu hồi tố (TREND-006) |

Test bắt buộc cho mọi tầng (ENG-31): chạy trên dữ liệu cắt tại `T` và trên toàn bộ dữ liệu → mọi đối tượng có thời điểm sẵn có `<= T` phải giống hệt nhau (kể cả ID).
