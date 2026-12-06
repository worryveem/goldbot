# OPEN QUESTIONS

Mọi quy tắc chưa hoàn thiện, xung đột tài liệu và tham số giao dịch chưa chốt.
**Agent không được tự trả lời các câu hỏi này bằng code.** Các phương án liệt kê chỉ để chủ dự án
tham khảo, không phải luật. "Đề xuất của Agent" (mục J, K) chỉ có trạng thái `PROPOSED`, không phải
phê duyệt; mọi câu hỏi vẫn `UNRESOLVED` cho tới khi chủ dự án trả lời.

Mức độ (Prompt #01): `CRITICAL` = không thể triển khai module chính xác nếu chưa quyết định ·
`IMPORTANT` = thiết kế được interface nhưng phải quyết định trước khi viết logic · `OPTIONAL` = sau MVP.
Bảng phân loại đầy đủ: mục J.

Quy ước:
- `Chặn` = context đầu tiên không thể hoàn thành nếu câu hỏi chưa được trả lời.
- Khi chủ dự án trả lời: ghi câu trả lời + ngày, tạo/cập nhật decision trong [DECISIONS.md](DECISIONS.md), cập nhật rule trong [STRATEGY_RULES.md](STRATEGY_RULES.md), rồi chuyển câu hỏi xuống mục "Đã đóng".
- Câu hỏi mới: ID tiếp theo trong nhóm, không tái sử dụng ID.

## A. Phạm vi, xung đột tài liệu, quản trị

| ID | Câu hỏi | Rule | Chặn |
|---|---|---|---|
| Q-001 | **Xung đột phạm vi.** `CLAUDE.md` cũ ghi "no trading signals, BUY/SELL logic" và `docs/architecture.md` §4 ghi bot Dow/Trendline nằm ngoài phạm vi; Prompt #00 yêu cầu bot tín hiệu. Prompt #00 đã sửa hai chỗ này để trỏ tới D-001 (vẫn cấm đặt lệnh). Chủ dự án xác nhận cách xử lý này? | GEN-01, D-001 | 01 |
| Q-002 | Vai trò H1 và H4: tín hiệu tạo trên khung nào? Có phân tích đa khung (ví dụ xu hướng khung lớn, Entry khung nhỏ) không? **→ CLOSED 2026-11-17 (ENTRY-006, TG-08; DEC-PACK)** | GEN-06 | 03 |
| Q-003 | Code nghiên cứu ML (models, walk-forward) và dashboard Streamlit: giữ nguyên đóng băng, tách ra, hay tái sử dụng dashboard làm giao diện quản trị nội bộ (TG-04)? | GEN-03 | 01 |
| Q-004 | Lưu tín hiệu / vòng đời / log ở đâu? `CLAUDE.md` cấm thêm database khi chưa được yêu cầu, nhưng TG-04 nhắc tới "database". Phương án: file (JSON/CSV/Parquet), SQLite (file, không server), khác. | TG-04, TG-05, ENG-05 **→ CLOSED 2026-11-20 (SIGNAL-005: JSON snapshot + JSONL, không database; DEC-SIGNAL-001)** | 08 |
| Q-005 | Mở rộng sang mã nào, khi nào? Mỗi mã có tham số riêng không? | GEN-02 | 11 |
| Q-113 | *(2026-12-05, yêu cầu "Add Independent M15 Strategy")* Thêm M15 độc lập (Swing/Dow/Trendline/Entry/Risk/Signal riêng, **không** dùng H1/H4 để duyệt) và ghi timeframe trong tin Telegram **xung đột với rule LOCKED**: ENTRY-006 (H4 = bộ lọc hướng, H1 = khung thực thi; BUY chỉ khi H4 UP và H1 UP), TG-08 (chỉ H1 phát cảnh báo), TG-03 (tin **không** chứa timeframe), GEN-02 (dữ liệu H1/H4). Yêu cầu đồng thời ghi "không đổi rule chiến lược" → không thể làm cả hai. Cần chủ dự án quyết định (DEC mới): (a) M15 có bộ lọc khung lớn không (không / H1 / H4)? (b) các tham số tính theo số nến H1 (hết hạn Entry 12 nến, mức 300 nến của Risk, warm-up, ATR14, `max_unexpected_gap_hours`) giữ nguyên số nến trên M15 hay quy đổi thời gian? (c) sửa TG-03 để hiện timeframe? (d) chống trùng theo symbol + timeframe: một vùng M15 và một vùng H1 cùng chạm có là 2 tín hiệu? (e) backtest M15 trước khi bật báo (GEN-05)? Kỹ thuật: `Timeframe` chỉ có H1/H4, 36 chỗ `Timeframe.H1/H4` trong 15 module (vd. `plan_matches_touch` bắt buộc H1). **→ CLOSED 2026-12-05 (DEC-M15-001)** | ENTRY-006, TG-03, TG-08, GEN-02 | M15 |
| Q-118 | *(2026-12-06, nghiên cứu ủy quyền, [TEST_REPORT_M15_LAB.md](TEST_REPORT_M15_LAB.md))* Có triển khai ứng viên "TL2-30m-H1-Vol" vào production không? Từ DEC-STRAT-007, ứng viên này mang tên **Trendline V1** (đặc tả đóng băng, chưa triển khai). Ứng viên: TL2 trên nến 30m, Dow H1 cùng chiều, ATR14 ≥ trung vị 30 ngày, SL 2,5 ATR, TP net 4R; 10 mã-năm WR 25,5 %, +0,27R/lệnh, BTC 25,8 % / 31,8 %. Ứng viên **không đạt** mục tiêu WR ≥ 34 %. Triển khai sẽ đổi khung thực thi M15 → 30m, thêm lọc H1, SL theo ATR và lọc biến động (cần DEC mới, code, test, backtest bằng engine production). Mặc định: không triển khai, M15 giữ DEC-STRAT-006. **→ CLOSED 2026-12-06 (DEC-STRAT-008):** triển khai thành chế độ M30 riêng (BTCUSDT + ETHUSDT, không giới hạn lệnh mở, SL 2,5 ATR / TP net 4R + kiểm tra an toàn); M15 giữ TL2. Bot chưa chạy. | TL2-001…020, RISK-001/004/008 | M15 |
| Q-120 | *(2026-12-06, DEC-STRAT-008 §4)* Diễn giải của agent khi đưa Trendline V1 vào bot (PROPOSED, đang áp dụng):<br>(1) nến H1 thiếu một nửa M30 thì bỏ cả giờ;<br>(2) máy Dow H1 bắt đầu từ mốc manifest, làm tròn lên giờ;<br>(3) biến động đo ở nến M30 trạng thái, trung vị gồm cả nến đó;<br>(4) TP làm tròn ra xa giá vào (net ≥ 4R);<br>(5) chạm realtime thay mô hình nến đóng (chưa kiểm chứng live);<br>(6) giữ kiểm tra spread > 0,15 ATR;<br>(7) mốc manifest nên cách hiện tại ≥ 30 ngày, bot đọc lại toàn bộ nến từ mốc mỗi chu kỳ;<br>(8) hai mã chạy tuần tự trong một tiến trình. | TLV1-003…006, TLV1-010 | M30 |
| Q-119 | *(2026-12-06, backtest RANGE_RETEST, chưa tích hợp bot)* Các cách hiểu của agent cho spec RANGE_RETEST, chỉ cần chốt nếu tích hợp: (I1) range không được chứa nến breakout trước đó, để một nhịp giá không tạo nhiều breakout liền nhau; (I2) spec không có hạn chờ retest, nên chờ đến khi chạm; (I3) nhiều breakout có thể cùng chờ, mỗi cái là một setup; ATR đọc ở nến cuối của range; chạm = giá ≤ Upper (BUY) / ≥ Lower (SELL), gap xuyên biên thì vào ở giá mở. Backtest 5 mã × 2 năm âm ở mọi cách hiểu (TEST_REPORT 2026-12-06). | RANGE_RETEST (chưa có rule ID) | M15 |
| Q-117 | **→ CLOSED 2026-12-06 (DEC-STRAT-006: DEC-STRAT-004 rút lại, không còn áp dụng).** *(2026-12-06, DEC-STRAT-004 §4)* Chủ dự án duyệt các diễn giải của agent cho luật TP M15 (PROPOSED): (1) đỉnh sóng hiện tại = thân cao nhất từ nến pivot SL tới nến trạng thái lúc chạm; mọi đỉnh giữa entry và vùng E không còn là lý do loại; (2) vùng E so bằng thân; TP có thể nằm dưới B trong ca hiếm thân E chỉ nhỉnh hơn B; (3) tập đỉnh = pivot đã xác nhận trong 300 nến M15 (cửa sổ RISK-009, ~3 ngày) – đỉnh cũ hơn không được xét, khi đó TP = 4R (TL2-028, chủ dự án chọn cách 1 – không cần mở rộng cửa sổ); (4) `tp_2r_price` để trống với M15, `tp_4r_price` = giá net 4R, `tp_rule` ∈ {TP_RESISTANCE_ZONE, TP_4R_CAP, TP_4R_NO_ZONE}. | TL2-025…028, RISK-009 | M15 |
| Q-116 | **→ CLOSED 2026-12-06 (DEC-STRAT-005: DEC-STRAT-003 rút lại, không còn áp dụng).** *(2026-12-06, DEC-STRAT-003 §4)* Chủ dự án duyệt các diễn giải của agent cho cấu trúc đã xác nhận M15 (PROPOSED): (1) đảo chiều = Close vượt Z theo công thức TL2-007 (± 0,1 %), xác nhận E một mình; trong trend chính là phá Dow; (2) R ≤ Z mà chưa phá Dow → không phải HL, Z giữ nguyên; (3) E chỉ thay khi cao hơn hẳn; R bằng nhau giữ cái sau; đúng 0,382 thì được tính; (4) swing đầu tiên của dữ liệu là mốc FIRST; (5) sau đảo chiều E/R dựng lại từ swing đã có, nến cũ không xét lại; (6) tối đa 4 sự kiện trên một nến; (7) trend mới cần xác nhận sau nến phá (TL2-008). Tác động lên Risk: SL dưới râu HL đã xác nhận; đỉnh sóng chưa xác nhận không còn là cản RISK-011 (TP sẽ làm lại ở prompt sau). | TL2-021…024, TL2-020, RISK-011, RISK-015 | M15 |
| Q-115 | *(2026-12-05, DEC-STRAT-002 §9)* Chủ dự án duyệt các diễn giải của agent khi code Trendline Strategy V2 M15 (PROPOSED): (1) Protected = swing ngược loại đứng ngay trước HH/LL mới nhất trong dãy; (2) trend mới sau phá cần swing hoàn tất xác nhận sau nến phá; (3) đường được sinh khi Dow NEUTRAL (không vào lệnh), không sinh khi Dow ngược, INVALIDATED khi Dow chuyển hẳn ngược; (4) outside bar: hai swing cùng nến xếp theo thứ tự giữ dãy xen kẽ; (5) phá B = close strict theo tick vượt **thân** B, không %; (6) mỗi chiều có đường riêng, "ưu tiên chiều ngược" = vào lệnh ngay khi Dow xác nhận; (7) nến reset phải mở sau lần chạm; (8) setup creation của Risk = lúc arming, đỉnh sau arming không là cản (RISK-017); (9) quote 30 s có thể lỡ cú chạm nhanh; (10) swing thân bằng swing trước = EH/EL, không tạo trend. **Vấn đề lớn nhất cần chủ dự án quyết:** backtest 3 tháng BTCUSDT M15 có 262 lần chạm nhưng Risk loại 233 vì `obstacle_before_2r` (RISK-011: đỉnh B gần như luôn nằm giữa entry và TP 2R). Có giữ nguyên RISK-011 cho M15 không? | TL2-*, RISK-011, RISK-017 | M15 |
| Q-114 | *(2026-12-05, yêu cầu "Thiết kế lại logic xu hướng và Entry")* Thay Swing ATR / Dow FSM / Trendline / Entry cũ bằng: swing 3 nến theo thân (Body High = max(O,C), Body Low = min(O,C)); Dow chỉ UP / DOWN / NEUTRAL (HH+HL / LH+LL); trendline A-B-C-D (bull: C > A, D > B, đường A-C; bear đối xứng) là điều kiện Entry duy nhất; chạm bằng giá realtime, không chờ nến đóng; Risk giữ nguyên. Thay đổi này **xung đột với rule LOCKED** SWING-*, DOW-11…22, TREND-001…011, ENTRY-001…013, và RISK-001/009/011/015 (các rule này tham chiếu pivot Structural / Protected). **Chủ dự án đã chốt (2026-12-05):** (1) SL đặt ngay dưới **râu** đáy swing gần nhất với Entry (BUY), tức đáy mà nếu bị phá thì Dow cũng bị phá; SELL đối xứng (trên râu đỉnh). (2) Chạm: giá thực thi (BUY Ask / SELL Bid) **xuyên qua dải** của đường cũng tính là chạm. (3) Trendline **không** bị hủy khi nến xuyên thủng nó; đường sống cho tới khi cấu trúc Dow bị phá. (4) Swing gộp thành dãy xen kẽ đỉnh/đáy (hai swing cùng loại liên tiếp thì giữ cái cực trị hơn, bằng nhau thì giữ cái sau); Dow và A-B-C-D đọc dãy này. (5) H1/H4 giữ nguyên, chưa đổi; tập trung M15 trước. **Chờ prompt của chủ dự án:** (a) quy tắc reset chống trùng trên cùng một đường; (b) định nghĩa "Dow bị phá" (nến đóng qua râu đáy HL / đỉnh LH gần nhất, hay chờ swing mới xác nhận); (c) buffer SL (buffer Risk hiện tại `max(0.25*ATR14, spread, 2*tick)` hay chỉ vài tick) và giá swing dùng cho cản trước 2R / TP mở rộng (râu hay thân). Ghi chú dữ liệu: backtest M15 3 tháng cho thấy Risk loại 50/51 lần chạm (`obstacle_before_2r`); swing 3 nến sinh nhiều pivot hơn nên có thể làm tăng số lần bị loại vì cản. **→ CLOSED 2026-12-05:** Prompt 21 + Prompt 22 và trả lời của chủ dự án trả lời (a) reset = nến đóng có thân hoàn toàn ngoài dải, mở sau lần chạm; (b) Dow bị phá = Close vượt Protected HL/LH ± 0,1 % (cấu hình), về NEUTRAL; (c) buffer SL giữ nguyên Risk, giá swing cho Risk là râu. Triển khai: [DEC-STRAT-002](decisions/DEC-STRAT-002.md), TL2-001…020 ([STRATEGY_RULES §8.5](STRATEGY_RULES.md)); diễn giải còn chờ duyệt → Q-115. | SWING-*, DOW-*, TREND-*, ENTRY-*, RISK-001/009/011/015 | M15 |
| Q-006 | Có muốn đổi `docs/architecture.md` thành `docs/ARCHITECTURE.md` (cần đổi link trong README/tài liệu và test cấu trúc)? | D-008 | – |
| Q-007 | Công việc Stage 7 walk-forward và một số sửa đổi dashboard **chưa được commit** (xem [AGENT_HANDOFF.md](AGENT_HANDOFF.md)). Commit riêng trước khi commit tài liệu Prompt #00? | – | 01 |
| Q-008 | Module mới đặt trong `src/gold_forecast/` (subpackage `market_data`, `swing`, `dow`...) hay package mới? Đổi tên project (`gold-price-prediction`) không? **→ CLOSED 2026-11-17 (ENG-10: subpackage trong `gold_forecast`; không đổi tên project; DEC-AGENT-001)** | D-007 | 02 |
| Q-009 | *(Prompt #01)* Nguồn nến H4: tải trực tiếp `TIMEFRAME_H4` từ MT5 hay gộp từ H1? Audit phát hiện `data/cleaning.py::row_violations` kiểm lưới trên UTC nên **loại toàn bộ** nến H4 của broker hiện tại (nến H4 mở 22:00Z/02:00Z… mùa đông, 21:00Z/01:00Z… mùa hè). **→ CLOSED 2026-11-17 (DEC-PACK §5 (H4 trực tiếp từ broker); DEC-PACK)** | GEN-02, ENG-25 | 02 |

## B. Swing Engine (SWG-05 → SWING-001…014)

*Ghi chú gốc (2026-11-17, Prompt #00):* Không tìm thấy đặc tả hay code swing V1 trong repository (khảo sát 2026-11-17). Nếu chủ dự án có bản chốt ở nơi khác, cần cung cấp.

*Cập nhật 2026-11-17:* chủ dự án đã chốt **nguyên tắc** Swing V1.0 – [DEC-SWING-001](decisions/DEC-SWING-001.md), [STRATEGY_RULES.md](STRATEGY_RULES.md) mục 2.1. Nội dung câu hỏi gốc giữ nguyên; cột "Trạng thái" ghi kết quả. Chi tiết còn mở nằm ở bảng SWING-OPEN bên dưới.

| ID | Câu hỏi | Chặn | Trạng thái (2026-11-17) |
|---|---|---|---|
| Q-010 | Thuật toán xác định swing (ví dụ: fractal N nến trái/phải, zigzag theo % hoặc ATR, khác) và tham số độ nhạy. | 03 | **CLOSED/LOCKED** – ZigZag ATR(14), MINOR k=1.5 / STRUCTURAL k=3.0 (SWING-001, SWING-002, SWING-003) |
| Q-011 | Xử lý equal highs / equal lows (hai đỉnh bằng nhau, hoặc chênh trong một tolerance). | 03 | **CLOSED về nguyên tắc** – lưu cực trị thực; `epsilon = max(2 * tick_size, 0.02 * ATR)` chỉ để phân loại (SWING-009). Còn mở: ATR nào dùng khi so hai pivot, cực trị bằng nhau trên nhiều nến → SWING-OPEN-04 |
| Q-012 | Có ngưỡng biên độ tối thiểu (ATR hoặc giá) cho một swing không? Có bắt buộc swing high/low xen kẽ không? | 03 | **CLOSED/LOCKED** – ngưỡng đảo chiều `k * ATR_at_pivot`; pivot xen kẽ trong từng cấp (SWING-005, SWING-006, SWING-007) |
| Q-013 | Định nghĩa chính xác thời điểm swing được xác nhận (`confirmed_at`). | 03 | **CLOSED/LOCKED** – xác nhận khi Close đảo chiều đủ ngưỡng; lưu `pivot_time` + `confirmed_time` (SWING-005, SWING-012). Thứ tự xử lý trên cùng nến → SWING-OPEN-03 |
| Q-014 | Swing high/low dùng `high`/`low` (râu) hay giá đóng cửa? | 03 | **CLOSED/LOCKED** – pivot lấy High/Low gồm râu; xác nhận bằng Close (SWING-004, SWING-005) |
| Q-015 | Nến outside bar (vừa tạo high mới vừa tạo low mới) xử lý thế nào? | 03 | **CLOSED về nguyên tắc** – tối đa một chuyển trạng thái mỗi cấp mỗi nến; hoãn nếu mơ hồ (SWING-010). Còn mở: thứ tự xử lý chính xác → SWING-OPEN-03 |
| Q-016 | Cửa sổ swing có được vượt qua khoảng nghỉ cuối tuần / giờ nghỉ hằng ngày không? | 03 | **CLOSED/LOCKED** – không tạo nến giả; chỉ xử lý nến thực có dữ liệu theo thứ tự thời gian (SWING-011) |
| Q-017 | *(Prompt #01)* HH/HL/LH/LL được so với swing nào: swing **cùng loại liền trước đã xác nhận**, hay swing cấu trúc (ví dụ đỉnh/đáy đã tạo ra mốc Protected)? (DOW-01 không quy định.) | 04 | **CLOSED 2026-11-17** – so với pivot Structural cùng loại liền trước đã xác nhận; equal → EH/EL (DOW-11, DEC-PACK) |
| Q-018 | *(Prompt #01)* Một cấp swing hay nhiều cấp (chính/phụ)? DOW-03 ("không dùng mọi LH nhỏ") và DOW-04 (phân biệt secondary reaction với dao động nhỏ) ngầm cần phân biệt swing lớn/nhỏ. Nếu nhiều cấp: tiêu chí phân cấp. | 03 | **CLOSED/LOCKED** – hai cấp độc lập; STRUCTURAL cho Dow chính, MINOR cho dao động phụ/nhịp hồi/Entry (SWING-003, SWING-013) |

### B.1. Swing V1.0 – chi tiết còn mở (DEC-SWING-001 §3)

Không được tự phê duyệt; không đưa vào STRATEGY_RULES dưới trạng thái LOCKED. Swing Engine chưa được coi là sẵn sàng chạy live khi các mục ảnh hưởng tới đầu ra còn mở.

| ID | Câu hỏi | Mức | Liên kết | Chặn |
|---|---|---|---|---|
| SWING-OPEN-01 | Mốc khởi tạo lịch sử cố định, lượng warm-up, quy tắc tạo pivot đầu tiên và cách khôi phục trạng thái khi khởi động lại. Cần bảo đảm backtest và live khởi tạo nhất quán. **→ ĐÓNG MỘT PHẦN 2026-11-17 (DOW-20: lưu `analysis_start_utc` + metadata + warm-up policy, không reseed, thiếu → UNDETERMINED); còn mở: quy tắc tạo pivot đầu tiên, nội dung cụ thể của warm-up policy.** **→ RESOLVED 2026-11-17 về quy tắc (SWING-015, SWING-018; DEC-SWING-002); điều kiện bootstrap chính xác và vị trí 250 nến warm-up → SWING-OPEN-06.** | CRITICAL | Q-029 | 03 |
| SWING-OPEN-02 | Xác minh sai lệch `iATR(14)` giữa Python và MT5: công thức làm mượt/seed, xử lý các nến đầu chưa đủ dữ liệu, tiêu chí so khớp, làm tròn theo symbol. MT5 `iATR` là tham chiếu đã chốt; parity phải được kiểm thử. *Ghi chú audit:* `features/indicators.atr` hiện dùng Wilder RMA trên True Range "gap-aware" → không được coi là tương đương khi chưa có parity. **→ RESOLVED 2026-11-17 về đặc tả (SWING-016, SWING-017; DEC-SWING-002). Cổng thực thi vẫn còn: ATR PARITY UNVERIFIED cho tới khi chạy kiểm thử ≥ 500 giá trị; nguồn giá trị tham chiếu MT5 → Q-091.** | IMPLEMENTATION GATE | SWING-002 | 03 |
| SWING-OPEN-03 | State machine chính xác khi nến đồng thời tạo cực trị mới và Close vượt ngưỡng, hoặc là outside bar: có xác nhận pivot vừa cập nhật ngay trên cùng nến hay luôn chờ nến kế tiếp; cách bắt đầu ứng viên phía đối diện; khi hoãn, dữ liệu nào được giữ. Bắt buộc bảo toàn SWING-010. **→ RESOLVED 2026-11-17 (SWING-018; DEC-SWING-002).** | CRITICAL | Q-013, Q-015 | 03 |
| SWING-OPEN-04 | Cách chọn ATR cho epsilon khi so sánh hai pivot thuộc hai thời điểm; xử lý giá cực trị bằng nhau tuyệt đối trên nhiều nến (giữ lần đầu hay cuối). Không thay đổi SWING-009. **→ RESOLVED 2026-11-17 (SWING-019; DEC-SWING-002).** | IMPORTANT | Q-011 | 03 |
| SWING-OPEN-05 | Quy tắc xử lý ATR bằng 0, giá không hợp lệ, timestamp trùng, nến thiếu và tính liên tục dữ liệu; cách tạm dừng/fail closed mà không tạo pivot giả. **→ RESOLVED 2026-11-17 về quy tắc (SWING-020; DEC-SWING-002); xử lý gap "unclassified" trong dữ liệu thực → SWING-OPEN-07.** | IMPORTANT | SWING-011, ENG-24 | 03 |
| SWING-OPEN-06 | *(DEC-SWING-002)* SWING-015/SWING-018 yêu cầu xác định pivot đầu tiên "qua bootstrap từ dữ liệu thực, không mặc định HIGH hoặc LOW" nhưng chưa nêu điều kiện cụ thể. (a) Điều kiện bootstrap: ví dụ theo dõi đồng thời High cao nhất và Low thấp nhất; pivot đầu tiên là phía có Close đảo chiều đủ `k × ATR` trước; cả hai cùng nến → hoãn (SWING-010) – đây chỉ là **đề xuất của Agent (PROPOSED)**, cần xác nhận. (b) 250 nến warm-up nằm **trước** mốc khởi tạo trong manifest hay là phần đầu của dữ liệu sau mốc (không tín hiệu trong warm-up)? **→ RESOLVED 2026-11-17 (SWING-021, SWING-022; DEC-AGENT-001)** | IMPORTANT | SWING-015, SWING-018 | 03 |
| SWING-OPEN-07 | *(DEC-SWING-002)* SWING-020 yêu cầu phân biệt khoảng nghỉ hợp lệ với mất dữ liệu trong phiên và fail closed khi không xác minh được. Dữ liệu thực XAUUSD H1 hiện có **249 gap "unclassified"** (105 gap > 3h – ngày lễ, sự cố broker hoặc thiếu lịch sử; `data/raw/xauusd_h1.meta.json`) vì `GapRules` chưa có lịch ngày lễ. Xử lý: (a) bổ sung lịch ngày lễ/lịch broker để phân loại; (b) coi mọi gap unclassified là mất dữ liệu → fail closed (dừng tín hiệu, replay khi có checkpoint hợp lệ); (c) phân loại theo ngưỡng thời lượng; (d) khác? Lựa chọn (b) có thể khiến replay lịch sử dừng rất nhiều lần. **→ RESOLVED 2026-11-17 (SWING-023; DEC-AGENT-001)** | IMPORTANT | SWING-020, ENG-23 | 02 |

### B.2. Swing Engine – triển khai (Prompt #05, 2026-11-17)

Không chặn triển khai/kiểm thử offline. Cần chủ dự án xác nhận trước khi nghiệm thu Context 03.

| ID | Câu hỏi | Mức | Liên kết | Chặn |
|---|---|---|---|---|
| Q-098 | Xác nhận các lựa chọn kỹ thuật PROPOSED của Swing Engine ([D-013](DECISIONS.md)): (a) ATR chỉ tính trên nến từ `analysis_start_utc` (bootstrap bắt đầu ở nến thứ 15 sau mốc); (b) ATR không dùng được sau khi bootstrap bắt đầu → bỏ qua trọn nến (không cập nhật ứng viên), kết quả `PAUSED`; (c) manifest `data_snapshot_id` = hash của khối warm-up, `warmup_bars` của config phải bằng manifest, sai khác → `BLOCKED`; (d) lịch sử đã xử lý bị thay đổi so với snapshot → `BLOCKED`, không tự replay lại; (e) chế độ `LIVE`: gap `unclassified` mới thiếu > `max_unexpected_gap_hours` giờ thị trường mở → `BLOCKED` (tạm thời cho Q-097; thứ Sáu đóng sớm ≤ 3 giờ không chặn); (f) equal tính cả biên (`|Δ| <= epsilon`), so ở độ chính xác tick chuẩn hóa (Prompt #06); (g) *Prompt #06:* cờ `crosses_long_unclassified_gap` đo theo `gap_hours` (tiêu chí `long_unclassified_gap` của Market Data, chữ "gap dài hơn" của SWING-023) nên một cuối tuần sau thứ Sáu đóng sớm cũng được gắn cờ, trong khi chặn `LIVE` đo theo giờ thị trường mở bị thiếu – Context 06 phải chọn thước đo khi hủy ứng viên `data_gap` (`GapRecord` có cả hai); (h) *Prompt #06:* `mode` bắt buộc, manifest gắn `symbol_spec`. Mặc định áp dụng: như mô tả (PROPOSED). Nếu (a) hoặc (b) bị đổi, pivot đầu tiên / pivot quanh nến ATR = 0 sẽ khác; các phần còn lại không đổi đầu ra trên dữ liệu hợp lệ. | IMPORTANT | SWING-015, SWING-016, SWING-019, SWING-020, SWING-023, DOW-20, Q-097 | – (không chặn offline; xác nhận trước nghiệm thu 03) |

## C. Dow Structure (DOW-07…DOW-10)

| ID | Câu hỏi | Rule | Chặn |
|---|---|---|---|
| Q-020 | HL nào trở thành **Protected HL** (ví dụ HL tạo ra HH gần nhất?) và khi nào nó được cập nhật? **→ CLOSED 2026-11-17 (DOW-12; DEC-PACK)** | DOW-02, DOW-07 | 04 |
| Q-021 | Tiêu chí định lượng để một LH là **Protected LH** ("không tùy tiện dùng mọi LH nhỏ"): swing lớn/nhỏ, theo khung nào? **→ CLOSED 2026-11-17 (DOW-13; DEC-PACK)** | DOW-03, DOW-07 | 04 |
| Q-022 | Điều kiện xác nhận **DOWN**? Sau khi đóng cửa dưới Protected HL, trạng thái là gì (ví dụ "vi phạm/không xác định") cho tới khi DOWN được xác nhận? Quy tắc đối xứng với DOW-03 có áp dụng không? **→ CLOSED 2026-11-17 (DOW-15, DOW-21; DEC-PACK)** | DOW-05, DOW-08 | 04 |
| Q-023 | Trạng thái khởi đầu khi chưa đủ swing để xác định xu hướng. **→ CLOSED 2026-11-17 (DOW-16; DEC-PACK)** | DOW-09 | 04 |
| Q-024 | Nến đóng cửa **bằng đúng** giá Protected HL/LH: tính là phá hay không? **→ CLOSED 2026-11-17 (DOW-17; DEC-PACK)** | DOW-09 | 04 |
| Q-025 | DOW-03 viết "có thể xác nhận": đóng cửa trên Protected LH có **đủ một mình** để xác nhận UP, hay cần thêm điều kiện (nếu có, là gì)? **→ CLOSED 2026-11-17 (DOW-14; DEC-PACK)** | DOW-03, DOW-09 | 04 |
| Q-026 | Khoảng hồi 1/3–2/3 và Fibonacci: chỉ để tham khảo/hiển thị, hay tham gia tính toán (ví dụ vùng Entry)? Dùng các mức Fibonacci nào? **→ ĐÓNG MỘT PHẦN 2026-11-17 (DOW-19, ENTRY-001 (dải 1/3–2/3 dùng cho vùng điều chỉnh; mức Fibonacci không có trong V1.1 – chỉ tham khảo theo DOW-04); DEC-PACK)** | DOW-04, DOW-10 | 06 |
| Q-027 | Nến MT5 dựa trên giá **bid**. Đóng cửa, chạm SL/TP/Entry cho lệnh BUY (khớp theo ask) và SELL dùng giá nào? Spread xử lý ra sao? **→ CLOSED 2026-11-17 (DOW-18; DEC-PACK)** | DOW-02, TP-05 | 04 |
| Q-028 | *(Prompt #01)* Secondary reaction được nhận diện thế nào và phân biệt với dao động nhỏ ra sao? Tỷ lệ hồi đo trên sóng nào (từ swing nào tới swing nào)? **→ ĐÓNG MỘT PHẦN 2026-11-17 (DOW-19, ENTRY-001 (sóng đo = impulse Structural gần nhất); nhận diện secondary reaction ngoài phạm vi này chưa định nghĩa; DEC-PACK)** | DOW-04 | 04 |
| Q-029 | *(Prompt #01)* Trạng thái Dow phụ thuộc đường đi: kết quả tại `T` phụ thuộc điểm bắt đầu lịch sử. Có cố định một mốc bắt đầu phân tích (`analysis_origin`) dùng chung cho backtest và live không? Live phải nạp lại từ mốc đó, hay chấp nhận warm-up N nến (N là bao nhiêu)? **→ CLOSED 2026-11-17 (DOW-20; DEC-PACK)** | SWG-01, DOW-09 | 04 |

### C.1. Dow Engine – triển khai (Prompt #07, 2026-11-17)

Không chặn triển khai/kiểm thử offline. Cần chủ dự án xác nhận trước khi nghiệm thu Context 04 (Prompt #08).

| ID | Câu hỏi | Mức | Liên kết | Chặn |
|---|---|---|---|---|
| Q-101 | Xác nhận các lựa chọn kỹ thuật PROPOSED của Dow Engine ([D-014](DECISIONS.md)): **(a)** thứ tự cùng nến khi một pivot Structural được xác nhận và Close cũng so với mốc Protected – `updated_protection` (pivot trước, so Close với mốc **sau** pivot; cấu hình hiện tại, thận trọng hơn) hay `prior_protection` (so Close với mốc lúc nến mở, mốc mới kiểm tra từ nến sau – đề xuất cũ TECHNICAL_SPEC §6.2)? Đổi bằng `dow.same_bar_order`, không cần sửa code. *Bằng chứng Prompt #08:* toàn bộ dữ liệu thật H4 (10 637 nến) cho cùng kết quả; toàn bộ H1 (40 486 nến) **khác** ở 11/9 sự kiện đổi trạng thái (`updated_protection` phá sớm hơn vài nến; ≈ 0,4 % số nến có trạng thái khác). **(b)** HH mới trong UP mà pivot ngay trước **không** phải HL (đáy LL do râu, hoặc EL) → **giữ** Protected HL hiện tại (đề xuất) hay phương án khác (ví dụ chuyển TRANSITION / bỏ mốc)? Đối xứng DOWN. Xảy ra thật (5 lần trên H1). **(c)** "post-break": **cả hai** pivot của cặp phải xác nhận sau nến phá, và pivot xác nhận trên chính nến phá không tính (đề xuất) – hay chỉ pivot đề cử (HH/LL) cần sau điểm phá? **(d)** Secondary reaction (mô tả, không đổi trạng thái): impulse = cặp Structural LOW→HIGH (UP) / HIGH→LOW (DOWN) xác nhận gần nhất; đo trên nến sau nến pivot cuối impulse; nhãn 5 dải theo 1/3–1/2–2/3. **(e)** Nến có ATR không dùng được vẫn được kiểm tra Close phá mốc. Mặc định áp dụng: như mô tả (PROPOSED). **→ CLOSED 2026-11-17: chủ dự án chấp nhận mặc định (a)–(e); D-014 LOCKED ([DEC-TREND-001](decisions/DEC-TREND-001.md)).** | IMPORTANT | DOW-12…16, DOW-19, DOW-21, TECHNICAL_SPEC §6.2, Q-028 | – |

## D. Trendline (TL-07)

| ID | Câu hỏi | Chặn |
|---|---|---|
| Q-030 | Chọn điểm neo (2 hay 3 swing, HL-HL cho xu hướng tăng / LH-LH cho giảm?), khi nào cập nhật đường mới, khi nào vô hiệu hóa. **→ CLOSED 2026-11-17 (TREND-001 (xác nhận nguồn gốc: Q-093); DEC-PACK)** | 05 |
| Q-031 | Định nghĩa định lượng "chạm" (tolerance?) và "phá" (đóng cửa vượt qua? bao xa?). **→ CLOSED 2026-11-17 (TREND-002; DEC-PACK)** | 05 |
| Q-032 | Trục thời gian của trendline tính theo số nến hay thời gian thực (ảnh hưởng lớn qua cuối tuần)? Giá tuyến tính hay log? **→ CLOSED 2026-11-17 (TREND-003; DEC-PACK)** | 05 |
| Q-093 | *(DEC-PACK)* TREND-001 / TREND-005 ghi "previously approved V1" / "V1 filter preserved" nhưng repository không có bằng chứng phê duyệt trước đó. Xác nhận: (a) đây là quyết định mới của V1.1; (b) bộ lọc trendline **bắt buộc** (không có trendline hợp lệ → không tín hiệu) không mâu thuẫn ENT-05 và TL-02; (c) "closed candle breaking above H1" nghĩa là **Close > H1** (không phải High > H1). **→ CLOSED 2026-11-17 (TREND-007: quyết định mới V1.1; bộ lọc không mâu thuẫn ENT-05/TL-02; Close > H1 strict; DEC-AGENT-001)** | 05 |
| Q-033 | *(Prompt #01)* Có nhiều trendline hoạt động cùng lúc không? Khi trạng thái Dow đổi (ví dụ Protected HL bị vi phạm), trendline tăng hiện có bị vô hiệu, giữ nguyên, hay chỉ ngừng dùng làm nguồn Entry? (Trendline không được đổi trạng thái Dow – TL-02, TL-03; câu hỏi là chiều ngược lại.) **→ CLOSED 2026-11-17 (TREND-004; DEC-PACK)** | 05 |

### D.1. Trendline Engine – triển khai (Prompt #09, 2026-11-17)

Trước khi code, chủ dự án đã chốt 4 câu (TREND-008…011, [DEC-TREND-001](decisions/DEC-TREND-001.md)): L2/H2 theo nhãn HL/LH; đường chỉ ACTIVE nếu Dow cùng chiều lúc hình thành; phá strict theo tick; dải chạm = `h` ENTRY-003. Câu "L2 > L1 so giá strict hay theo nhãn HL" của ROADMAP Context 05 đã **đóng** (TREND-008).

| ID | Câu hỏi | Mức | Rule liên quan | Chặn context |
|---|---|---|---|---|
| Q-102 | Xác nhận các lựa chọn kỹ thuật PROPOSED của Trendline Engine ([D-015](DECISIONS.md)): **(a)** bộ neo = 3 pivot Structural **liên tiếp**, không ràng buộc nhãn anchor_1/pivot giữa; **(b)** nến Close phá phải nằm sau nến pivot anchor_2 và **không muộn hơn** nến xác nhận pivot Structural kế tiếp, nếu không ứng viên hết hạn (`EXPIRED`); **(c)** đường hợp lệ mới nhất **luôn** thay đường ACTIVE cùng chiều (TREND-004 "may replace"); **(d)** Close trước `available_at` không được so với đường; đường có thể sinh và bị phá trên cùng nến; **(e)** TREND-005 và `assess_touch` yêu cầu Close nến đã đóng **strict** đúng phía (Close bằng đường: không phá nhưng cũng không qua lọc); **(f)** sự kiện ở log của lần chạy, `TOUCH` không do engine ghi; `version` đếm cả đường sinh ra INACTIVE. Mặc định áp dụng: như mô tả (PROPOSED). **→ CLOSED 2026-11-17 (Prompt #10): chủ dự án chấp nhận mặc định (a)–(f); D-015 LOCKED.** | IMPORTANT | TREND-001, TREND-002, TREND-004…006, DATA_CONTRACTS §5 | – |

## E. Entry Zone (ENT-04, ENT-07, ENT-09)

| ID | Câu hỏi | Chặn |
|---|---|---|
| Q-040 | Định nghĩa **correction zone** trong một sóng xu hướng (dựa trên 1/3–2/3? Fibonacci? swing?). **→ CLOSED 2026-11-17 (ENTRY-001; DEC-PACK)** | 06 |
| Q-041 | Đặc tả vùng hỗ trợ/kháng cự hoặc HL hợp lệ dùng làm nguồn Entry (ENT-04c). **→ CLOSED 2026-11-17 (ENTRY-002; DEC-PACK)** | 06 |
| Q-042 | Độ rộng vùng Entry được xác định thế nào (cố định, theo cấu trúc, theo ATR)? **→ CLOSED 2026-11-17 (ENTRY-003; DEC-PACK)** | 06 |
| Q-043 | Nhiều vùng ứng viên chồng lấn / cùng lúc: hợp nhất, ưu tiên hay phát nhiều tín hiệu? **→ CLOSED 2026-11-17 (ENTRY-004; DEC-PACK)** | 06 |
| Q-044 | Có bắt buộc nến xác nhận tại Entry không? (Hiện tại: **không** được đặt thành luật bắt buộc.) **→ CLOSED 2026-11-17 (ENTRY-007; DEC-PACK)** | 06 |
| Q-045 | Tiêu chí "setup hợp lệ"; thời hạn của setup; setup bị hủy khi nào (giá chạm SL/TP trước khi vào vùng, cấu trúc Dow thay đổi, hết thời gian...). **→ CLOSED 2026-11-17 (ENTRY-005; DEC-PACK)** | 06 |
| Q-046 | Có phát tín hiệu ngược xu hướng hoặc khi xu hướng chưa xác định không? **→ CLOSED 2026-11-17 (ENTRY-006; DEC-PACK)** | 06 |
| Q-047 | *(Prompt #01)* **Thời điểm phát tín hiệu**: ngay khi setup hợp lệ (vùng Entry có thể còn cách giá hiện tại), hay chỉ khi giá đi vào vùng (chạm? đóng cửa trong vùng?)? TG-03 cấm đưa "trạng thái chờ giá vào vùng" vào tin – điều này gợi ý tín hiệu có thể được gửi trước khi giá vào vùng, nhưng chưa phải quyết định. **→ CLOSED 2026-11-17 (ENTRY-007; DEC-PACK)** | 06 |

### E.1. Entry Zone Engine – triển khai (Prompt #11, 2026-11-18)

Trước khi code, chủ dự án đã chốt 4 câu (ENTRY-009…012, [DEC-ENTRY-001](decisions/DEC-ENTRY-001.md)): spread của `h` = spread nến H1 đã đóng; chạm = quote nằm trong vùng (gồm biên); một ứng viên mỗi tham chiếu, không tạo lại; retest = HL/LH gần nhất, leg = `latest_impulse`.

| ID | Câu hỏi | Mức | Rule liên quan | Chặn context |
|---|---|---|---|---|
| Q-103 | Xác nhận các lựa chọn kỹ thuật PROPOSED của Entry Engine ([D-016](DECISIONS.md)): **(a)** H4 không có dữ liệu (trễ/BLOCKED/chưa READY) hoặc H1 không READY khi ứng viên đang mở → **hủy** `h1_h4_alignment_unverifiable` (fail closed; theo ENTRY-011 không tạo lại) thay vì tạm treo; **(b)** "active mandatory trendline filter becomes invalid" = TREND-005 không qua **hoặc** đường dùng lúc tạo không còn ACTIVE (kể cả bị đường mới thay) → hủy ứng viên của **mọi** nguồn; **(c)** hủy do gap dài có hiệu lực từ giờ mở nến sau gap; **(d)** hợp lưu tính lại ở mỗi nến (vùng trendline di chuyển) theo tập tối đa các nguồn khác nhau có giao chung; giao một điểm vẫn là chồng lấn; một lần chạm tiêu thụ mọi thành viên; **(e)** mô hình chạm theo nến (replay): nến `j` so với ứng viên biết ở nến `j−1`, spread nến là spread đồng thời, cờ `intrabar_order_unknown`; **(f)** cơ sở giá nến khác `bid` → không quy đổi Ask/Bid, chạm `NOT_EVALUATED`; **(g)** hủy và hết hạn cùng nến → `CANCELLED`. Mặc định áp dụng: như mô tả (PROPOSED). **→ CLOSED 2026-11-19 (Prompt #12): chủ dự án chấp nhận mặc định (a)–(g); D-016 LOCKED ([DEC-ENTRY-002](decisions/DEC-ENTRY-002.md)).** | IMPORTANT | ENTRY-004, ENTRY-005, ENTRY-007, ENTRY-010, SWING-023, TREND-005 | 06 (nghiệm thu) |
| Q-104 | Hệ quả của ENTRY-011 + ENTRY-012 (DEC-ENTRY-001 §6): khi Dow có impulse mới, ứng viên `TRENDLINE_INTERACTION` và `HL_LH_RETEST` của leg cũ bị hủy (`structural_leg_replaced`) và, vì đường / pivot thường không đổi, **không** được tạo lại trong leg mới (khóa không chứa leg). Giữ nguyên (thận trọng, ít ứng viên) hay thêm `leg_id` vào khóa của hai nguồn này (một ứng viên mỗi (đường/pivot, leg))? Bằng chứng: kịch bản E – ứng viên trendline v2 và retest L2 tạo ở nến 51, hủy ở nến 54 và không quay lại; số liệu dữ liệu thật: [TEST_REPORT.md](TEST_REPORT.md). **→ CLOSED 2026-11-19 (Prompt #12): thêm leg vào khóa → ENTRY-013 (thay ENTRY-011), [DEC-ENTRY-002](decisions/DEC-ENTRY-002.md).** | IMPORTANT | ENTRY-005, ENTRY-011, ENTRY-012 | 06 (nghiệm thu), 08 |
| Q-105 | *(Prompt #12, audit XAUUSD ↔ XAUUSDT)* Tín hiệu được tính trên giá broker MT5 **XAUUSD** (cơ sở Bid, Ask = Bid + spread MT5); người dùng vào lệnh thủ công trên Binance Futures **XAUUSDT** – hai giá có thể lệch (basis, spread khác nhau, giờ giao dịch khác nhau). Chưa có rule nào cho: (a) vùng Entry/SL/TP trong tin Telegram là giá MT5 hay quy đổi sang XAUUSDT; (b) nếu quy đổi thì theo nguồn giá Binance nào, thời điểm nào, có kiểm tra độ lệch tối đa không; (c) có ghi chú trong tin rằng giá là giá MT5 không (TG-03 hạn chế nội dung tin). Entry Engine **không** quy đổi: `TouchEvent` mang `symbol` (MT5) + `price_basis`. Đề xuất của Agent: không đề xuất (quyết định sản phẩm). **→ CLOSED 2026-11-21 (TG-16: giá nguồn không quy đổi, nhãn hợp đồng + ghi chú nguồn giá từ config; DEC-TG-001)** | IMPORTANT | TG-02, TG-03, TG-10, LEV-003, ENTRY-008, Q-099 | 08, 09 (không chặn 06/07) |

## F. Stop Loss (SL-01…SL-05)

| ID | Câu hỏi | Chặn |
|---|---|---|
| Q-050 | Phê duyệt SL-01/SL-03? Chọn HL nào cho SL (HL gần nhất đã xác nhận hay Protected HL), công thức buffer (giá cố định, theo ATR, theo spread...), ngoại lệ khi SL quá rộng / quá hẹp. **→ CLOSED 2026-11-17 (RISK-001; DEC-PACK)** | 07 |
| Q-051 | SELL: đối xứng hoàn toàn với BUY (LH gần nhất + buffer) hay có khác biệt? **→ CLOSED 2026-11-17 (RISK-002; DEC-PACK)** | 07 |

## G. Take Profit / Risk (TP-02, TP-03, TP-05)

| ID | Câu hỏi | Chặn |
|---|---|---|
| Q-060 | R (rủi ro) đo từ giá nào trong Entry Zone: bất lợi nhất, giữa vùng, hay thuận lợi nhất? *Quan sát:* ví dụ trong STRATEGY_RULES (BUY 3000–3002, SL 2996, TP 3014) khớp với TP = giá bất lợi nhất + 2 × (giá bất lợi nhất − SL) = 3002 + 2 × 6. Đây chỉ là quan sát, **chưa** phải quy tắc. **→ CLOSED 2026-11-17 (RISK-003; DEC-PACK)** | 07 |
| Q-061 | Kháng cự/hỗ trợ gần hơn 2R: bỏ tín hiệu, rút TP về trước vùng cản, hay vẫn phát? **→ ĐÓNG MỘT PHẦN 2026-11-17 (RISK-005; "meaningful" → Q-094; DEC-PACK)** | 07 |
| Q-062 | Tiêu chí dùng TP xa hơn 2R. **→ ĐÓNG MỘT PHẦN 2026-11-17 (RISK-006; công thức mở rộng → Q-094; DEC-PACK)** | 07 |
| Q-063 | Mô hình spread và slippage trong Risk Engine và backtest. **→ CLOSED 2026-11-17 (RISK-007; DEC-PACK)** | 07 |
| Q-064 | Quy tắc bỏ lệnh: R tối thiểu/tối đa, vùng Entry quá rộng so với R... **→ CLOSED 2026-11-17 (RISK-008; DEC-PACK)** | 07 |
| Q-065 | Định nghĩa vùng hỗ trợ/kháng cự lịch sử: lookback, nguồn (swing cũ, vùng giá...), độ rộng. **→ CLOSED 2026-11-17 (RISK-009; DEC-PACK)** | 07 |
| Q-094 | *(DEC-PACK)* RISK-005: thế nào là vùng cản **"meaningful"** (mọi pivot Structural đã xác nhận trong 300 nến H1 theo RISK-009, hay có thêm tiêu chí)? RISK-006: công thức mở rộng TP – TP = mức cản đối diện đầu tiên − `0.10*ATR` (BUY), giới hạn ≤ 4R net, chỉ khi phần thưởng net sau offset ≥ 2.5R? Xác nhận cách đọc. **→ CLOSED 2026-11-17 (RISK-011, RISK-012, RISK-013; DEC-AGENT-001)** | 07 |
| Q-066 | *(Prompt #01)* R:R 1:2 (TP-01) là **mặc định để đặt TP** hay **ngưỡng tối thiểu** để chấp nhận setup? Nếu là tối thiểu: tính ở giá bất lợi nhất, giữa vùng hay giá dùng cho R (Q-060)? Prompt #01 yêu cầu không coi "tối thiểu 1:2" là luật khi chưa duyệt. **→ CLOSED 2026-11-17 (RISK-004; DEC-PACK)** | 07 |

## G.1. Binance Futures leverage (LEV-001…004, TG-10 – DEC-LEV-001)

| ID | Câu hỏi | Mức | Chặn |
|---|---|---|---|
| Q-099 | LEV-003 nói "Entry và SL lấy từ tín hiệu chiến lược đã có", nhưng Entry là **vùng** (ENT-01). `entry` trong công thức leverage là giá nào: (a) giá vào bất lợi nhất `worst_entry` của RiskPlan (BUY `entry_high` theo Ask, SELL `entry_low` theo Bid – nhất quán RISK-003, cho leverage nhỏ hơn/thận trọng hơn); (b) giữa vùng; (c) giá quote lúc chạm? SL dùng `sl_price` đã làm tròn theo `trade_tick_size` (RISK-010)? Chênh lệch giữa giá broker MT5 XAUUSD (nguồn tín hiệu) và giá Binance XAUUSDT có được bỏ qua không (công thức chỉ dùng khoảng cách tương đối nên ảnh hưởng nhỏ, nhưng giá Entry/SL hiển thị là giá MT5)? Đề xuất của Agent (PROPOSED): (a) + `sl_price` đã làm tròn + bỏ qua chênh lệch và ghi rõ là lý thuyết. | IMPORTANT **→ CLOSED 2026-11-20 (SIGNAL-006: `worst_entry` + `sl_price` đã làm tròn; DEC-SIGNAL-001)** | 07 (hàm nhận giá làm tham số – không chặn), 08 |
| Q-100 | Hiển thị leverage: Binance chỉ nhận đòn bẩy **nguyên**, có mức tối đa theo hợp đồng và bậc danh nghĩa. (a) Làm tròn thế nào: xuống (lỗ lý thuyết ≤ mục tiêu), gần nhất, hay hiển thị số thập phân? (b) leverage < 1 hoặc vượt mức tối đa của sàn: vẫn hiển thị số lý thuyết, ghi chú, hay ẩn? (Không được dùng leverage để loại tín hiệu nếu chưa có rule.) Mức tối đa lấy từ đâu (config, không gọi API)? (c) R:R trong tin là `rr_net` của RiskPlan (RISK-004) hay R:R chưa trừ chi phí; hiển thị mấy chữ số? Liên quan Q-072. **→ CLOSED 2026-11-21 (TG-15: leverage làm tròn xuống số nguyên, < 1 → N/A, không trần sàn; R:R = `rr_net` 2 chữ số làm tròn xuống; DEC-TG-001)** | IMPORTANT | 09 (định dạng), 07 nếu chọn làm tròn trong hàm |

### G.2. SL / TP / Risk Engine – triển khai (Prompt #13, 2026-11-19)

Trước khi code, chủ dự án đã quyết định 7 điểm (phí, pivot SL, làm tròn, ENTRY-005, hợp lưu, đơn vị phí, hàm leverage) → [DEC-RISK-001](decisions/DEC-RISK-001.md), RISK-014…018. Còn lại:

| ID | Câu hỏi | Mức | Rule liên quan | Chặn |
|---|---|---|---|---|
| Q-106 | Xác nhận các lựa chọn kỹ thuật PROPOSED của Risk Engine ([D-017](DECISIONS.md)): **(a)** SL/TP của BUY theo Bid, của SELL theo Ask; buffer dùng nguyên văn, spread chỉ tính một lần (trong giá vào BUY / giá thoát SELL); **(b)** cấu trúc + pivot SL + Dow đọc tại `state_as_of` của lần chạm, ATR14 + cửa sổ 300 nến tại lúc tạo thành viên tham chiếu; **(c)** so sánh theo tick chuẩn hóa: "dưới `entry_low`" strict, SL > 4 ATR / spread > 0,15 ATR strict (bằng vẫn qua), R:R ≥ ngưỡng gồm bằng; **(d)** cửa sổ RISK-009 = pivot có nến pivot trong 300 nến kết thúc ở nến tạo và xác nhận trước lúc tạo; **(e)** công thức net (TECHNICAL_SPEC §9, risk_engine.md §3); **(f)** thu thập mọi lý do loại, plan bị loại vẫn giữ SL/TP để kiểm toán; **(g)** trùng setup do người gọi truyền `alerted` (Signal Store – Context 08); **(h)** RISK-017 chỉ xét nến đã đóng sau nến tạo tới nến trạng thái, nến chạm cả SL và TP → `SL`. Mặc định áp dụng: như mô tả (PROPOSED). **→ CLOSED 2026-11-20 (Prompt #14): chủ dự án chấp nhận (a)–(h) và (i) – lần chạm đọc trên trạng thái cũ hơn nến đã đóng gần nhất → loại; D-017 LOCKED.** | IMPORTANT | RISK-001…018, DOW-18, ENTRY-005 | – |
| Q-107 | *(Phát hiện Prompt #13)* RISK-001 có nhánh dự phòng "nếu không có HL Structural dưới `entry_low` thì dùng Protected HL hợp lệ dưới vùng". Với RISK-015 (HL xác nhận muộn nhất, **không** giới hạn cửa sổ) và D-014 (Protected HL luôn là một pivot mang nhãn HL), mỗi khi Protected HL nằm dưới vùng thì nó (hoặc một HL mới hơn) đã được tìm thấy ở bước đầu – nhánh dự phòng **không bao giờ** chạy trên dữ liệu Dow nhất quán (đã code và test trên cấu trúc sửa tay). Có cần làm gì không: (A) giữ nguyên (đúng văn bản, vô hại); (B) chủ dự án muốn bước đầu có giới hạn (ví dụ cửa sổ 300 nến) để nhánh dự phòng có tác dụng – là thay đổi RISK-015. Đề xuất của Agent: (A). **→ CLOSED 2026-11-20 (Prompt #14): chủ dự án chọn (A) – giữ nguyên.** | OPTIONAL | RISK-001, RISK-015, D-014 | – |

### G.4. Signal Engine – triển khai (Prompt #15, 2026-11-20)

Trước khi code, chủ dự án đã quyết định Q-004, Q-070, Q-071, Q-075, Q-099 và giữ Q-074 = `null` → [DEC-SIGNAL-001](decisions/DEC-SIGNAL-001.md), SIGNAL-001…006. Còn lại:

| ID | Câu hỏi | Mức | Rule liên quan | Chặn |
|---|---|---|---|---|
| Q-109 | **→ ĐÓNG 2026-12-03 (DEC-OPS-001).** Xác nhận các lựa chọn kỹ thuật PROPOSED của Signal Engine ([D-019](DECISIONS.md)): **(a)** 4 kết quả READY / BLOCKED / REJECTED / SUPPRESSED_DUPLICATE, BLOCKED giữ `TradeSignal` để kiểm toán; **(b)** danh sách cổng an toàn và cổng nhất quán; tuổi đúng bằng giới hạn vẫn tươi; **(c)** `processed_at` do người gọi truyền, replay = `observed_at`; **(d)** lỗi kỹ thuật (Risk bị khóa) → BLOCKED tạm thời, không lưu, không tiêu thụ vùng; **(e)** sổ dùng `ledger_hash` không gồm ngưỡng tuổi quote; **(f)** thứ tự ghi: snapshot trước, nhật ký sau; snapshot hỏng → lỗi, không tự bắt đầu rỗng. *Bổ sung Prompt #16 (D-019 mục 10–14):* **(g)** plan phải khớp đúng lần quan sát (không chỉ `touch_event_id`); **(h)** chạm khác symbol → BLOCKED tạm, không lưu; **(i)** `persist=` chạy trước khi nhận sổ mới, lỗi ghi = chưa quyết định; **(j)** khóa trong một engine, một tiến trình ghi mỗi store; **(k)** *(diễn giải SIGNAL-002, cần xác nhận)* lần chạm Risk loại vì `inputs_inconsistent` mức lần chạm (vd. trạng thái chạm sau nến cuối của run, `touch_state_stale`) vẫn là REJECTED và **tiêu thụ** vùng như mọi kết quả Risk khác – runtime (Context 11) phải cập nhật Entry/Dow/Risk tới nến đóng mới nhất trước khi xử lý quote để không tiêu thụ vùng vì engine chậm. Mặc định áp dụng: như mô tả (PROPOSED). | IMPORTANT | SIGNAL-001…006, TG-05 | – (nghiệm thu 08, Prompt #16) |
| Q-110 | *(Prompt #16, bàn giao Context 09)* Một quyết định `READY` đã lưu nhưng **chưa gửi** (crash / Telegram lỗi / restart giữa "ghi sổ" và "gửi") có được gửi sau đó không, và trong bao lâu? SIGNAL-004 / TREND-006 cấm tín hiệu muộn ở **tầng Signal** (`processed_at − observed_at` ≤ `quote.max_age_seconds`) nhưng chưa nói gì về độ trễ giữa `processed_at` và lúc gửi. Phương án: (A) tầng gửi chỉ gửi khi `now − processed_at` ≤ một hạn gửi (cùng `quote.max_age_seconds` hoặc tham số riêng), quá hạn → đánh dấu không gửi (chỉ lưu); (B) gửi bất cứ lúc nào chưa gửi (at-least-once thuần); (C) không bao giờ gửi lại sau restart. Đề xuất của Agent: (A) – nhất quán SIGNAL-004 (không gửi muộn); giá trị hạn gửi không đề xuất (liên quan Q-074). Liên quan Q-077. **→ CLOSED 2026-11-21 (TG-11 phương án (A): hạn gửi riêng `telegram.delivery.max_delay_seconds` tính từ `processed_at`, giá trị `null` → không gửi; DEC-TG-001)** | IMPORTANT | SIGNAL-004, TREND-006, TG-05, TG-09 | 09 (trước khi code tầng gửi) |
| Q-111 | *(Prompt #16, xung đột tài liệu ↔ code)* DATA_CONTRACTS §9 ghi `entry_low`/`entry_high` của `TradeSignal` là "giá đã làm tròn theo `trade_tick_size` (RISK-010)", nhưng dải Entry thực thi (ENTRY-003/008: vùng phân tích ± `h` + spread lúc chạm) **không** được làm tròn ở Entry, Risk hay Signal – fixture BUY: `entry_low = 97.575` (lệch lưới tick 0,01), `entry_high = 98.39999999999999` (= 98,40 trong nhiễu float). RISK-010 nói "TP, SL and price limits must be rounded conservatively"; RISK-016 chỉ quy định hướng làm tròn SL/TP. Signal không được tự tính lại (ARC-07). Phương án: (A) giữ logic (chạm, R:R, leverage trên dải chưa làm tròn, so theo tick chuẩn hóa), chỉ làm tròn khi **hiển thị** ở Telegram, hướng: mở rộng ra ngoài (BUY/SELL `entry_low` xuống, `entry_high` lên); (B) hiển thị thu hẹp vào trong; (C) làm tròn ngay ở Entry khi đóng băng dải (đổi Entry + Risk, chạy lại kiểm thử). Đề xuất của Agent: không đề xuất hướng (quyết định chiến lược); ghi nhận (A)/(B) không đổi tín hiệu, (C) đổi đầu ra Entry/Risk. Liên quan Q-072 (định dạng số). **→ CLOSED 2026-11-21 (TG-14 phương án (A): làm tròn khi hiển thị, mở rộng ra ngoài; DATA_CONTRACTS §9 sửa cho khớp code; DEC-TG-001)** | IMPORTANT | RISK-010, RISK-016, ENTRY-003, ENTRY-008, TG-02, Q-072 | 09 (hiển thị dải Entry) |

### G.5. Telegram Notification Engine – triển khai (Prompt #17, 2026-11-21)

Trước khi code, chủ dự án đã quyết định Q-072, Q-073, Q-077, Q-100, Q-105, Q-110, Q-111 và chính sách retry → [DEC-TG-001](decisions/DEC-TG-001.md), TG-11…TG-17. Còn lại:

| ID | Câu hỏi | Mức | Rule liên quan | Chặn |
|---|---|---|---|---|
| Q-112 | **→ ĐÓNG 2026-12-03 (DEC-OPS-001).** Xác nhận các lựa chọn kỹ thuật PROPOSED của Telegram Engine ([D-020](DECISIONS.md)): **(a)** văn bản thuần, không `parse_mode` (không Markdown/HTML → không cần escape); **(b)** claim `SENDING` ghi **trước** khi gọi API, kết quả ghi sau; ghi kết quả lỗi → trong tiến trình không gửi lại, sau restart tính là kết quả không rõ và có thể gửi lại (cửa sổ trùng TG-11); **(c)** phân loại: chỉ 2xx + `ok: true` + `message_id` là DELIVERED; timeout / reset / thành công hỏng = UNKNOWN (đếm vào 3 lần thử); kết nối bị từ chối / DNS / 5xx / `ok: false` không mã = TRANSIENT; 429 = RATE_LIMITED; 3xx (không theo redirect) và 4xx = PERMANENT; nhóm bị nâng cấp (`migrate_to_chat_id`) **không** tự đổi đích; **(d)** lần thử kế tiếp rơi sau hạn gửi → EXPIRED ngay (không chờ); **(e)** mỗi lần gọi `handle` tối đa một lần thử mỗi đích, không ngủ/vòng lặp – runtime (Context 11) gọi lại; **(f)** đích lưu dạng bút danh `dst_` + sha256 (không phải băm bí mật); **(g)** store `telegram_deliveries.json` + `.jsonl` trong `paths.signals_dir`, một tiến trình ghi, không khóa file; **(h)** lỗi định dạng (SL/TP lệch lưới tick, thứ tự sai sau làm tròn, nhãn có ký tự điều khiển/quá 32 ký tự) → không gửi, không lưu bản ghi (thử lại mỗi lần gọi, không tác dụng phụ); **(i)** `request_timeout_seconds = 10`. Mặc định áp dụng: như mô tả (PROPOSED). | IMPORTANT | TG-11…TG-17, ENG-40/41 | – (nghiệm thu 09, Prompt #18) |

### G.3. Lộ trình chuyển nguồn dữ liệu (D-018, Prompt #14)

| ID | Câu hỏi | Mức | Rule liên quan | Chặn |
|---|---|---|---|---|
| Q-108 | Chủ dự án đã thống nhất: sau Prompt #22, Prompt #23 chuyển nguồn dữ liệu từ MT5 sang **Binance USDⓈ-M Futures BTCUSDT**, Prompt #24 kiểm thử lại (D-018). Nhiều rule LOCKED đang gắn với MT5 XAUUSD: (a) GEN-02 phạm vi XAUUSD và tên dự án *Gold* Signal Bot; (b) DOW-18, ENTRY-003, ENTRY-008, ENTRY-009, RISK-010, RISK-013: nến cơ sở **Bid**, quy đổi Ask/Bid bằng spread nến/quote – nến Binance là giá giao dịch (last), không có cột spread; Entry hiện từ chối cơ sở khác `bid` (`PriceBasisError`); (c) SWING-002/016/017: parity với `iATR` của MT5; (d) LEV-001/002: hợp đồng XAUUSDT; (e) lịch phiên/gap (`quality.daily_break_hours`, SWING-023) – crypto giao dịch 24/7; (f) phí (RISK-014) và tick size (`trade_tick_size`) lấy từ đâu; (g) BrokerClock (Binance dùng UTC). Cần chủ dự án quyết định các thay đổi rule theo STRATEGY_RULES §9 **trước** Prompt #23. Đề xuất của Agent: không đề xuất (quyết định sản phẩm). **→ CLOSED 2026-12-03 (DEC-Q108-001, Prompt #23)** | CRITICAL (cho #23) | GEN-02, DOW-18, ENTRY-003/008/009, RISK-010/013/014, SWING-002/016/017/023, LEV-001/002 | 23 (không chặn 08…22) |

## H. Signal Engine và Telegram (TG-05, TG-07)

| ID | Câu hỏi | Chặn |
|---|---|---|
| Q-070 | Vòng đời tín hiệu: các trạng thái nào; sau khi đã gửi có gửi cập nhật (hủy, giá vào vùng, chạm SL/TP) không? TG-03 cấm đưa "trạng thái chờ giá vào vùng" vào thông báo – áp dụng cho cả tin cập nhật? **→ ĐÓNG MỘT PHẦN 2026-11-17 (ENTRY-005, TG-09 (không tin hủy/trạng thái V1.1); trạng thái vòng đời nội bộ còn mở; DEC-PACK)** **→ CLOSED 2026-11-20 (SIGNAL-003: một sự kiện bất biến, không cập nhật/hủy; DEC-SIGNAL-001)** | 08 |
| Q-071 | Khóa chống trùng: tín hiệu nào được coi là "cùng một tín hiệu" (symbol + chiều + setup + ...)? **→ ĐÓNG MỘT PHẦN 2026-11-17 (TG-09 (một tin cho mỗi setup identity ổn định), ENTRY-004; thành phần khóa còn mở; DEC-PACK)** **→ CLOSED 2026-11-20 (SIGNAL-001: khóa = `zone_id` của lần chạm đầu; SIGNAL-002; DEC-SIGNAL-001)** | 08 |
| Q-072 | Định dạng số trong tin (làm tròn mấy chữ số cho XAUUSD; ví dụ dùng số nguyên). Nhãn xu hướng cho SELL ("DOWNTREND"?). **→ ĐÓNG MỘT PHẦN 2026-11-17 (nhãn UPTREND/DOWNTREND, làm tròn theo `trade_tick_size` (RISK-010); định dạng hiển thị còn mở; DEC-PACK)** **→ CLOSED 2026-11-21 (TG-14 giá theo `trade_tick_size`, dải Entry mở rộng khi hiển thị; TG-15 R:R/leverage; DEC-TG-001)** | 09 |
| Q-073 | Gửi tới chat/kênh nào, một hay nhiều người nhận; thư viện Telegram (gọi HTTP Bot API trực tiếp hay thư viện). **→ CLOSED 2026-11-21 (TG-12: Bot API `sendMessage` bằng thư viện chuẩn, danh sách chat trong `.env`; DEC-TG-001)** | 09 |
| Q-074 | **→ ĐÓNG 2026-12-03 (DEC-OPS-001).** Nhịp chạy: đánh giá khi mỗi nến H1/H4 đóng? Chạy trên máy nào (cần MT5 Windows), cơ chế lên lịch? **→ ĐÓNG MỘT PHẦN 2026-11-17 (ENTRY-007 cần theo dõi giá live giữa các nến; nhịp/máy chạy còn mở; DEC-PACK)** *(2026-11-20, DEC-SIGNAL-001: chủ dự án giữ `quote.max_age_seconds = null` – fail closed, không tín hiệu nào gửi được; ngưỡng và nhịp chạy vẫn mở, phải chốt trước paper run.)* *(2026-11-21, DEC-TG-001: hạn gửi Telegram `telegram.delivery.max_delay_seconds` cũng `null` – chốt cùng ngưỡng này trước paper run.)* | 08 |
| Q-075 | *(Prompt #01)* Khởi động lại sau thời gian dừng: tín hiệu lẽ ra phát sinh trong lúc dừng có được gửi muộn không (nếu còn hợp lệ), hay bỏ qua? Có giới hạn "tuổi" tối đa của tín hiệu khi gửi không? **→ CLOSED 2026-11-20 (SIGNAL-004: không gửi muộn/hồi tố, nhất quán TREND-006; DEC-SIGNAL-001)** | 08 |
| Q-076 | *(Prompt #01)* H1 và H4 cùng tạo tín hiệu cùng chiều cho cùng symbol: tin không ghi timeframe (TG-03) nên người nhận sẽ thấy như hai tin trùng. Gửi cả hai, gộp, hay ưu tiên một khung? (Phụ thuộc Q-002.) **→ CLOSED 2026-11-17 (TG-08; DEC-PACK)** | 08 |
| Q-077 | *(Prompt #01)* Ngữ nghĩa giao nhận Telegram khi crash giữa "gửi thành công" và "ghi trạng thái": chấp nhận **có thể gửi trùng** (at-least-once) hay **có thể mất tin** (at-most-once)? Telegram Bot API không có khóa idempotent. **→ CLOSED 2026-11-21 (TG-11: at-least-once trong hạn gửi, có thể trùng sau crash, tin mang Signal ID; DEC-TG-001)** | 09 |

## I. Backtest, paper run

| ID | Câu hỏi | Chặn |
|---|---|---|
| Q-080 | Mô hình khớp lệnh trong backtest với Entry dạng vùng (khớp khi chạm vùng? ở giá nào?), nến chạm cả SL và TP, phân chia in-sample/out-of-sample, chỉ số đánh giá và ngưỡng chấp nhận. *(Ghi chú DEC-ARCH-002: "khớp lệnh" ở đây là khớp **mô phỏng** trên dữ liệu lịch sử – ARCH-007.)* **→ ĐÓNG MỘT PHẦN 2026-11-17 (ENTRY-007, RISK-010 (chạm mô phỏng thận trọng, ưu tiên tick, đổi Ask/Bid); mô hình khớp, SL/TP cùng nến, IS/OOS, chỉ số còn mở; DEC-PACK)** **→ CLOSED 2026-11-25 (BT-001…BT-008; [DEC-BT-001](decisions/DEC-BT-001.md))** | 10 |
| Q-081 | Paper run: thời lượng, tiêu chí đạt để chuyển sang vận hành. *(Ghi chú DEC-ARCH-002: "vận hành" = vận hành bot thông báo Telegram, không phải giao dịch tự động – ARCH-005, ARCH-008.)* | 11 |

## J. Phân loại mức độ (cập nhật 2026-11-17, Prompt #02)

"Module" = tầng bị ảnh hưởng ([architecture.md](architecture.md) mục 6.3). Câu đã đóng xem mục "Đã đóng".

| Mức | Câu hỏi còn mở | Module chính | Chặn context |
|---|---|---|---|
| *Đã đóng* | Q-080 (DEC-BT-001, 2026-11-25) | Backtest | 10 |
| **IMPLEMENTATION GATE** | Chạy kiểm thử parity ATR theo SWING-017 (chưa chạy → ATR PARITY UNVERIFIED, live alert tắt) | Swing, Runtime | 03 (live alert) |
| IMPORTANT | Q-001, Q-003, Q-007 | Quản trị, phạm vi | – (không chặn kỹ thuật) |
| IMPORTANT | Q-026 *(một phần)*, Q-028 *(một phần)* | Dow, Entry (chỉ mô tả) | – |
| IMPORTANT | Q-072 *(một phần)*, Q-073, Q-074 *(ngưỡng tuổi quote, nhịp chạy)*, Q-077 | Telegram, Runtime | 09, 11 (live) |
| IMPORTANT | Q-109 (xác nhận diễn giải D-019 – Signal Engine, Prompt #15; bổ sung (g)…(k) ở Prompt #16) | Signal | – (nghiệm thu 08) |
| IMPORTANT | Q-110 (gửi muộn một READY đã lưu sau crash/restart – hạn gửi, Prompt #16) | Telegram | 09 |
| IMPORTANT | Q-111 (dải Entry chưa làm tròn tick ↔ DATA_CONTRACTS §9 nói đã làm tròn; hướng làm tròn khi hiển thị, Prompt #16) | Entry, Risk, Telegram | 09 |
| IMPORTANT | Q-081 | Vận hành | 11 |
| IMPORTANT | Q-095 (xác nhận diễn giải D-012), Q-096 (Python 3.11 không có trên máy) | Market Data, môi trường | – / 02 DONE |
| IMPORTANT | Q-098 (xác nhận diễn giải D-013 – Swing Engine, Prompt #05) | Swing | – (nghiệm thu 03) |
| IMPORTANT | Q-100 (hiển thị đòn bẩy – DEC-LEV-001; Q-099 đã đóng: SIGNAL-006) | Telegram | 09 |
| **CRITICAL (Prompt #23)** | Q-108 – **CLOSED 2026-12-03 (DEC-Q108-001)** (chuyển nguồn sang Binance BTCUSDT đụng nhiều rule LOCKED gắn MT5 XAUUSD – D-018) | Market Data, Entry, Risk, LEV, Telegram | 23 |
| **CRITICAL (live)** | Q-097 (lịch sử chưa đồng bộ ngay sau khi terminal khởi động – quan sát thật Prompt #04) | Runtime, Market Data | 08 (live) |
| OPTIONAL | Q-005, Q-006 | Mở rộng symbol, đặt tên tài liệu | – |
| *Đã đóng* | Q-002, Q-008, Q-009, Q-010, Q-012, Q-013, Q-014, Q-016, Q-017, Q-018, Q-020, Q-021, Q-022, Q-023, Q-024, Q-025, Q-027, Q-029, Q-030, Q-031, Q-032, Q-033, Q-040, Q-041, Q-042, Q-043, Q-044, Q-045, Q-046, Q-047, Q-050, Q-051, Q-060, Q-063, Q-064, Q-065, Q-066, Q-076, Q-090, Q-091, Q-092, Q-093, Q-094, Q-101, Q-102; một phần (phần còn lại nằm ở các dòng trên): Q-011, Q-015, Q-061, Q-062 | – | – |
| *Đã giải quyết (Swing)* | SWING-OPEN-01, SWING-OPEN-02, SWING-OPEN-03, SWING-OPEN-04, SWING-OPEN-05 (DEC-SWING-002), SWING-OPEN-06, SWING-OPEN-07 (DEC-AGENT-001) | – | – |

Ghi chú: Q-011, Q-015 đã được giải quyết hết phần còn lại bởi SWING-019 và SWING-018. Q-061, Q-062 đã được giải quyết hết bởi RISK-011 và RISK-012. Các câu này giữ nhãn "một phần" ở trên chỉ để lưu vết lần đóng đầu tiên.

### J.1. Ảnh hưởng theo context (Prompt #02)

| Context | Câu hỏi/điều kiện còn chặn | Ghi chú |
|---|---|---|
| **02 – Market Data** | **Không có câu hỏi mở nào chặn triển khai** (Prompt #03 triển khai, Prompt #04 kiểm thử + MT5 thật 2026-11-17). Q-095 cần chủ dự án xác nhận; Q-096 chặn việc đánh dấu DONE theo ENG-01 (trừ khi chủ dự án chấp nhận 3.13); Q-097 không chặn Market Data nhưng phải chốt trước live (08). | Q-007 (commit Stage 7) là việc của chủ dự án, nên làm trước khi code nhưng không chặn kỹ thuật. Không câu nào thuộc Swing/Dow/Entry được chặn Market Data. |
| 03 – Swing | Không câu hỏi mở chặn code; live alert cần kiểm thử parity (SWING-017). *Prompt #05:* Q-098 (xác nhận D-013) trước khi nghiệm thu; Q-097 vẫn chặn live (Context 08). | Đã code + test offline (Prompt #05). |
| 04 – Dow, 05 – Trendline, 06 – Entry, 07 – Risk | Không câu hỏi mở chặn; *07:* hàm leverage (LEV-002) nhận giá làm tham số nên không bị Q-099 chặn; *Prompt #13–#14:* Risk đã code + review + test offline (DEC-RISK-001, D-017 LOCKED); Q-106, Q-107 đã đóng | Phụ thuộc thứ tự context. Các diễn giải PROPOSED trong TECHNICAL_SPEC cần chủ dự án xác nhận khi triển khai. *Prompt #07:* Dow đã code + test offline; Q-101 đã đóng (D-014 LOCKED). *Prompt #09–#10:* Trendline đã code + review + test offline; Q-102 đã đóng (D-015 LOCKED). |
| 08 – Signal | *Prompt #15:* Q-004, Q-070, Q-071, Q-075, Q-099 đã đóng (DEC-SIGNAL-001); Q-074 giữ `null` (fail closed); Q-109 (xác nhận D-019) trước nghiệm thu. *Prompt #16:* review xong, Q-109 bổ sung (g)…(k) | OFFLINE VERIFIED; LIVE BLOCKED (Q-074, SWING-017, phí, Q-097) |
| 09 – Telegram | Q-072, Q-073, Q-077, Q-100, Q-105, **Q-110**, **Q-111** (Prompt #16) | Contract bàn giao: AGENT_HANDOFF "Bàn giao Context 09 – Prompt #17" |
| 10 – Backtest | – (Q-080 đóng, DEC-BT-001) | |
| 11 – Paper run | Q-005, Q-081 | |
| 23 – Chuyển nguồn Binance BTCUSDT (D-018) | Q-108 | Sau Prompt #22; không chặn 08…22 |

## K. Phân tích phương án

> *Cập nhật 2026-11-17:* phần lớn câu hỏi trong mục K đã được chốt bởi [DEC-SWING-001](decisions/DEC-SWING-001.md) và [DEC-PACK](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md). Phân tích phương án dưới đây giữ nguyên để lưu vết; trạng thái hiện hành xem mục J và "Đã đóng".

Định dạng: **Lý do** cần quyết định · **Module** · **Phương án** (ưu `+` / nhược `−`) · **Đề xuất Agent** (`PROPOSED`, có thể là "không đề xuất" với câu hỏi thuần chiến lược) · Trạng thái: `UNRESOLVED`.

### K.1. CRITICAL

**Q-002 – Vai trò H1/H4**
- Lý do: quyết định số pipeline chạy, nguồn tín hiệu, và chống trùng giữa khung (Q-076). Module: Signal, Market Data, Swing, Dow.
- Phương án: (A) H1 và H4 độc lập, mỗi khung tự phát tín hiệu – `+` đơn giản, đối xứng; `−` tin trùng/mâu thuẫn giữa khung, người nhận không biết khung (TG-03). (B) Xu hướng từ H4, Entry/SL từ H1 – `+` lọc nhiễu; `−` cần luật ghép đa khung chưa có. (C) Chỉ một khung tạo tín hiệu, khung kia không dùng hoặc chỉ hiển thị – `+` rõ ràng; `−` bỏ phí dữ liệu.
- Đề xuất Agent: không đề xuất (chiến lược). Kiến trúc hỗ trợ cả ba (pipeline độc lập theo (symbol, timeframe), ghép ở Signal Engine).

**Q-004 – Lưu trữ tín hiệu**
- Lý do: chống trùng phải sống qua khởi động lại (TG-05). Module: Signal Store, Telegram.
- Phương án: (A) JSONL append-only + file snapshot – `+` không thêm hạ tầng, đọc được bằng mắt; `−` tự xử lý nguyên tử, khóa file, ràng buộc duy nhất. (B) SQLite (stdlib `sqlite3`, một file, không server) – `+` giao dịch nguyên tử, `UNIQUE(dedup_key)`; `−` CLAUDE.md cấm thêm "databases" khi chưa được yêu cầu → cần phê duyệt rõ. (C) Parquet/CSV – `−` không phù hợp ghi tăng dần từng bản ghi.
- Đề xuất Agent: (B) nếu chủ dự án cho phép SQLite dạng file; nếu không, (A).

**Q-009 – Nguồn H4**
- Lý do: ENG-25; `cleaning` hiện loại nến H4. Module: Market Data.
- Phương án: (A) Tải `TIMEFRAME_H4` trực tiếp – `+` khớp nến người dùng thấy trên MT5; `−` một bộ dữ liệu nữa, phải sửa kiểm tra lưới theo giờ server. (B) Gộp từ H1 – `+` một nguồn, nhất quán với H1; `−` phải tái tạo đúng ranh giới H4 theo giờ server + DST, nến H1 thiếu làm H4 sai lệch.
- Đề xuất Agent: (A) + test đối chiếu với H1 gộp trên dữ liệu cố định; sửa `row_violations` để kiểm lưới theo giờ server của broker.

**Q-010 / Q-011 / Q-012 / Q-013 / Q-014 / Q-018 – Thuật toán swing** · *Đã chốt 2026-11-17 theo [DEC-SWING-001](decisions/DEC-SWING-001.md) (ZigZag ATR(14), 2 cấp). Phân tích phương án dưới đây giữ lại để lưu vết.*
- Lý do: mọi tầng sau dựa trên swing (SWG-05). Module: Swing (gián tiếp tất cả).
- Phương án Q-010: (A) fractal N nến trái/phải – `+` đơn giản, `confirmed_at` = sau N nến phải; `−` N cố định, trễ N nến. (B) zigzag theo % hoặc ATR – `+` thích ứng biên độ; `−` ATR bị DOW-06 hạn chế với Dow, cần duyệt; swing cuối luôn tạm thời. (C) swing xác nhận khi giá đóng cửa phá đỉnh/đáy của nến cực trị – `+` gần cách đọc cấu trúc thủ công; `−` thời điểm xác nhận biến thiên.
- Q-011: (A) bằng nhau tuyệt đối mới là equal; (B) trong tolerance; (C) không có khái niệm equal (lớn hơn chặt / không lớn hơn).
- Q-012: có/không biên độ tối thiểu; có/không bắt buộc xen kẽ high-low.
- Q-013: thường được xác định **bởi** thuật toán Q-010 – nên chốt cùng lúc.
- Q-014: (A) `high`/`low` (râu) – `+` cách vẽ phổ biến; (B) `close` – `+` ít nhiễu; `−` lệch với nhìn biểu đồ.
- Q-018: (A) một cấp – `+` đơn giản; `−` không có tiêu chí "LH không nhỏ" (DOW-03). (B) hai cấp (chính/phụ) – `−` cần thêm tiêu chí phân cấp.
- Đề xuất Agent: không đề xuất (chiến lược). Nếu chủ dự án có bản mô tả thủ công (ảnh chụp biểu đồ đã đánh dấu swing), Agent có thể chuyển thành test cố định.

**Q-017 – Mốc so sánh HH/HL/LH/LL**
- Lý do: DOW-01 không quy định; ảnh hưởng toàn bộ nhãn. Module: Dow.
- Phương án: (A) so với swing cùng loại liền trước đã xác nhận – `+` đơn giản, xác định; `−` swing nhỏ làm nhãn dao động. (B) so với swing cấu trúc (đỉnh/đáy gắn với mốc Protected) – `+` gần lý thuyết Dow; `−` phụ thuộc Q-020/Q-021.
- Đề xuất Agent: không đề xuất.

**Q-020 / Q-021 – Chọn Protected HL / Protected LH**
- Lý do: mốc duy nhất quyết định vi phạm (DOW-02) và đảo chiều (DOW-03). Module: Dow, Entry (protected_id), Risk (gián tiếp).
- Phương án Q-020: (A) HL tạo ra HH gần nhất (đáy trước nhịp phá đỉnh) – cập nhật khi HH mới xác nhận; (B) HL xác nhận gần nhất; (C) đáy thấp nhất của sóng gần nhất.
- Phương án Q-021: (A) LH cuối cùng trước khi LL mới hình thành (định nghĩa DOW-03 "dẫn tới LL mới"); (B) như (A) nhưng chỉ swing cấp chính (Q-018); (C) LH có biên độ tối thiểu.
- Đề xuất Agent: không đề xuất. Lưu ý: (A) của Q-021 bám sát văn bản DOW-03 nhất nhưng vẫn cần tiêu chí "không nhỏ".

**Q-022 – Xác nhận DOWN**
- Lý do: không có luật DOWN → **không có tín hiệu SELL nào hợp lệ**. Module: Dow, Entry, Risk, Signal.
- Phương án: (A) đối xứng DOW-03: Protected HL (đáy xác nhận dẫn tới HH mới) bị đóng cửa phá → DOWN; (B) sau vi phạm cần thêm LH + LL mới; (C) vi phạm → `UNDEFINED` tới khi cấu trúc mới đủ.
- Đề xuất Agent: không đề xuất – DOW-08 cấm tự suy đối xứng. Ghi chú: (A) khiến DOW-05 gần như vô nghĩa nếu Protected HL của DOW-02 và mốc (A) là một.

**Q-023 – Trạng thái khởi đầu**
- Lý do: DOW-03 chỉ mô tả chuyển từ cấu trúc giảm; không có đường vào UP/DOWN từ đầu. Module: Dow.
- Phương án: (A) `UNDEFINED` tới khi có chuỗi HH+HL (hoặc LH+LL) đầu tiên; (B) tới khi có Protected LH/HL đầu tiên bị phá bằng close; (C) trạng thái khởi đầu khai báo tay trong config tại `analysis_origin`.
- Đề xuất Agent: không đề xuất. Liên quan Q-029.

**Q-025 – Đóng cửa trên Protected LH có đủ xác nhận UP?**
- Lý do: DOW-03 viết "có thể". Module: Dow.
- Phương án: (A) đủ một mình; (B) cần thêm HL sau đó; (C) cần thêm HH.
- Đề xuất Agent: không đề xuất. Nếu (B)/(C): cần trạng thái trung gian `DOWN_STRUCTURE_VIOLATED` ([DATA_CONTRACTS.md](DATA_CONTRACTS.md) §3.3).

**Q-030 / Q-031 / Q-032 – Trendline**
- Lý do: TL-07. Module: Trendline, Entry (nguồn a).
- Phương án Q-030: (A) nối hai HL gần nhất (UP) / hai LH gần nhất (DOWN); (B) nối đáy bắt đầu xu hướng với HL gần nhất; (C) cần ≥ 3 điểm chạm mới hợp lệ.
- Phương án Q-031: chạm = giá (râu/close) cách đường ≤ tolerance (giá cố định / % / theo spread); phá = close vượt đường (có/không ngưỡng).
- Phương án Q-032: (A) trục số nến – `+` khớp biểu đồ MT5 (biểu đồ MT5 bỏ khoảng trống cuối tuần, nên đường người dùng vẽ thực chất theo số nến); `−` độ dốc khác nhau giữa H1/H4. (B) thời gian thực – `−` đường "trôi" qua 49 giờ cuối tuần không nến. Thang log/tuyến tính: chênh lệch nhỏ trên khung H1/H4.
- Đề xuất Agent: Q-032 → (A) trục số nến + tuyến tính, vì khớp cách người dùng vẽ trên MT5 (PROPOSED, cần xác nhận). Q-030/Q-031: không đề xuất.

**Q-040 / Q-042 – Correction zone và độ rộng vùng**
- Lý do: ENT-03, ENT-04b. Module: Entry.
- Phương án Q-040: (A) dải 1/3–2/3 của sóng gần nhất; (B) các mức Fibonacci (mức nào?); (C) theo cấu trúc (giữa đỉnh cũ bị phá và HL mới...).
- **Lưu ý xung đột tiềm ẩn**: (A) nếu dùng làm điều kiện bắt buộc thì Entry yêu cầu hồi ≥ 1/3, trong khi DOW-04 LOCKED ghi "không bắt buộc hồi tối thiểu 1/3". Cần chủ dự án làm rõ (liên quan Q-026).
- Phương án Q-042: theo hình học nguồn (biên của dải/swing), cố định theo giá, theo spread, theo ATR (cần duyệt).
- Đề xuất Agent: không đề xuất.

**Q-045 – Setup hợp lệ, thời hạn, hủy**
- Lý do: ENT-08 cấm phát tín hiệu khi tính hợp lệ chưa xác định. Module: Entry, Signal.
- Phương án (có thể kết hợp): hủy khi trạng thái Dow đổi; khi Protected bị vi phạm; khi giá chạm TP/SL dự kiến trước khi vào vùng; hết N nến; khi sóng xu hướng mới hình thành.
- Đề xuất Agent: không đề xuất.

**Q-046 – Ngược xu hướng / xu hướng chưa xác định**
- Lý do: ENT-06. Module: Entry, Signal.
- Phương án: (A) chỉ BUY trong `UPTREND`, chỉ SELL trong `DOWNTREND`; (B) cho phép thêm trong trạng thái vi phạm; (C) cho phép ngược xu hướng với điều kiện riêng.
- Đề xuất Agent: (A) là cách đọc thận trọng nhất của ENT-06 (PROPOSED, chờ duyệt).

**Q-047 – Thời điểm phát tín hiệu**
- Lý do: quyết định toàn bộ vòng đời và cách backtest khớp lệnh. Module: Entry, Signal, Telegram, Backtest.
- Phương án: (A) phát khi setup hợp lệ, vùng có thể còn xa – `+` người nhận có thời gian chuẩn bị; `−` nhiều tín hiệu không bao giờ khớp, cần hủy (Q-070). (B) phát khi một nến chạm vùng – `+` tín hiệu "đang xảy ra"; `−` có thể trễ. (C) phát khi nến đóng cửa trong vùng – `−` gần với nến xác nhận (ENT-07 chưa chốt).
- Đề xuất Agent: không đề xuất.

**Q-050 / Q-051 – SL và buffer**
- Lý do: SL-01…SL-03 chỉ PROPOSED; SL-05 UNRESOLVED. Module: Risk.
- Phương án swing SL: (A) HL xác nhận gần nhất dưới vùng Entry (SL-01); (B) Protected HL; (C) swing tạo ra vùng Entry. Buffer: không / giá cố định / theo spread / theo ATR. SELL: đối xứng hay không.
- Đề xuất Agent: không đề xuất (chiến lược).

**Q-060 / Q-061 / Q-065 / Q-066 – R, cản gần, S/R, ngưỡng R:R**
- Lý do: TP-01…TP-05. Module: Risk, S/R Levels.
- Q-060: (A) giá bất lợi nhất – khớp ví dụ trong STRATEGY_RULES; (B) giữa vùng; (C) giá thuận lợi nhất.
- Q-061: (A) bỏ setup; (B) rút TP về trước vùng cản (R:R có thể < 2); (C) vẫn phát với TP 2R.
- Q-065: (A) swing high/low xác nhận trong lookback; (B) cụm giá nhiều lần chạm; (C) swing khung lớn hơn.
- Q-066: (A) 1:2 chỉ là mặc định đặt TP; (B) 1:2 là ngưỡng tối thiểu (bỏ setup nếu không đạt).
- Đề xuất Agent: không đề xuất (chiến lược).

**Q-070 / Q-071 – Vòng đời và khóa chống trùng**
- Lý do: TG-05. Module: Signal, Telegram.
- Q-070: (A) mỗi tín hiệu một tin, không cập nhật; (B) thêm tin hủy/kết thúc; (C) tin cho mỗi sự kiện (vào vùng, chạm SL/TP) – lưu ý TG-03 cấm nội dung "chờ giá vào vùng".
- Q-071: (A) `candidate_id` (symbol + chiều + nguồn + tham chiếu); (B) symbol + chiều + `protected_id` (một tín hiệu mỗi chân cấu trúc); (C) symbol + chiều + vùng làm tròn.
- Đề xuất Agent: Q-071 → (A) làm cơ sở kỹ thuật vì ID xác định đã có sẵn; quyết định gộp giữa nguồn/khung thuộc Q-043/Q-076. Q-070: không đề xuất.

**Q-080 – Mô hình khớp lệnh backtest**
- Lý do: kết quả backtest phụ thuộc hoàn toàn vào mô hình khớp với Entry dạng vùng. Module: Backtest.
- Phương án: khớp ở giá bất lợi nhất của vùng / ở giá chạm đầu tiên / giữa vùng; nến chạm cả SL và TP: giả định SL trước (bảo thủ) hoặc dùng dữ liệu khung nhỏ hơn.
- Đề xuất Agent: chọn giả định bảo thủ cho kiểm định (bất lợi nhất + SL trước) – PROPOSED, cần duyệt.

### K.2. IMPORTANT (tóm tắt)

| ID | Phương án chính | Đề xuất Agent |
|---|---|---|
| Q-001 | Xác nhận cách Prompt #00 sửa CLAUDE.md / architecture.md theo D-001. Prompt #01 tiếp tục định hướng signal bot – nhất quán với D-001 nhưng chưa phải xác nhận rõ ràng cho Q-001. | Xác nhận. |
| Q-003 | Giữ đóng băng / tách ra / dùng dashboard làm giao diện nội bộ. Lưu ý: `test_dashboard_code_has_no_trading_functions` cấm chữ `BUY`/`SELL` trong dashboard → phương án 3 phải đổi test đó (qua DECISIONS). | Giữ đóng băng tới sau MVP. |
| Q-007 | Commit Stage 7 riêng trước tài liệu Prompt #00/#01. | Commit riêng (do chủ dự án thực hiện hoặc yêu cầu). |
| Q-008 | Subpackage trong `gold_forecast` / package mới; đổi tên project. | Subpackage trong `gold_forecast` (tái sử dụng import, test cấu trúc); đổi tên để sau. |
| Q-015 | Outside bar: swing high trước / low trước / cả hai / bỏ. | Không đề xuất. |
| Q-016 | Cửa sổ swing đếm theo số nến qua khoảng nghỉ (ENG-26) / dừng tại gap. | Không đề xuất. |
| Q-024 | Đóng cửa bằng mốc: tính phá / không tính. | Không đề xuất (văn bản DOW-02 "dưới" gợi ý *không* tính, nhưng chưa chốt). |
| Q-026 | 1/3–2/3 và Fibonacci chỉ hiển thị / tham gia vùng Entry. | Không đề xuất; xem lưu ý xung đột ở Q-040. |
| Q-027 | Nến theo bid; BUY khớp ask = bid + spread; SL/TP so với bid hay ask. | Ghi nguồn giá vào metadata; quyết định chiến lược để chủ dự án. |
| Q-028 | Secondary reaction = mọi nhịp hồi giữa hai swing cùng chiều / chỉ nhịp hồi cấp chính (Q-018). | Không đề xuất. |
| Q-029 | Mốc cố định dùng chung backtest+live / warm-up N nến. | Mốc cố định trong config (bảo đảm SWG-01 và test tái lập). |
| Q-033 | Một/nhiều đường; vô hiệu khi Dow đổi trạng thái / giữ nhưng không dùng làm nguồn Entry. | Không đề xuất. |
| Q-041 | Đặc tả nguồn ENT-04c / tạm loại khỏi MVP. Tên đối xứng cho SELL: `LH_RESISTANCE_RETEST`. | Không đề xuất. |
| Q-043 | Gộp vùng chồng lấn / ưu tiên theo nguồn / phát nhiều tín hiệu. | Không đề xuất. |
| Q-044 | Không bắt buộc (hiện trạng ENT-07) / bắt buộc với định nghĩa nến xác nhận. | Không đề xuất. |
| Q-062 | TP > 2R tới vùng cản kế tiếp / theo cấu trúc / không dùng trong MVP. | Không đề xuất. |
| Q-063 | Bỏ qua chi phí / spread cố định / spread theo nến (`spread` × `point`). | Lưu `point`/`digits` ở Market Data để mọi phương án khả thi. |
| Q-064 | Giới hạn R tối thiểu/tối đa, độ rộng vùng so với R. | Không đề xuất. |
| Q-072 | Làm tròn theo `digits` của symbol / số chữ số cố định. **Bằng chứng**: Prompt #01 ghi mẫu "Xu hướng: UPTREND/DOWNTREND" → nhãn SELL nhiều khả năng là `DOWNTREND`; cần chủ dự án xác nhận để đóng phần này. | Theo `digits`; nhãn `DOWNTREND` (chờ xác nhận). |
| Q-073 | HTTP trực tiếp (`urllib`/`requests`) / thư viện bot; một hay nhiều chat. | HTTP trực tiếp tới `sendMessage` (ít dependency, chỉ cần gửi). |
| Q-074 | Chạy khi mỗi nến đóng (+ độ trễ an toàn) trên máy Windows có MT5; Task Scheduler / vòng lặp tiến trình. | Vòng lặp tiến trình kiểm tra nến mới mỗi phút, chạy trên máy có MT5. |
| Q-075 | Gửi muộn nếu còn hợp lệ / bỏ qua. | Không đề xuất (ảnh hưởng nội dung tín hiệu). |
| Q-076 | Gửi cả hai / gộp / ưu tiên một khung. | Không đề xuất; phụ thuộc Q-002. |
| Q-077 | At-least-once / at-most-once. | At-least-once kèm kiểm tra Store trước khi gửi (trùng hiếm hơn mất tin). |
| Q-081 | Thời lượng paper run, tiêu chí. | Không đề xuất. |
| Q-090 | Tạo lại `.venv` bằng Python 3.11 / nâng mục tiêu lên 3.13. **→ CLOSED 2026-11-17 (ENG-01: giữ 3.11, tạo lại venv ở Context 02; DEC-AGENT-001)** | Tạo lại venv 3.11 trước Context 02 (khớp ENG-01, `requires-python`, ruff target). |

### K.3. OPTIONAL

| ID | Ghi chú |
|---|---|
| Q-005 | Mở rộng symbol sau MVP; kiến trúc theo (symbol, timeframe) đã hỗ trợ (ARC-03). |
| Q-006 | Đổi tên `architecture.md` → `ARCHITECTURE.md`; thuần thẩm mỹ, cần sửa link + test cấu trúc. |

## L. Môi trường kỹ thuật

| ID | Câu hỏi | Chặn |
|---|---|---|
| Q-090 | *(Prompt #01)* `.venv` đang chạy Python **3.13.7**, mục tiêu dự án là 3.11 (ENG-01, `pyproject.toml`). Tạo lại venv 3.11 hay đổi mục tiêu? | 02 |
| Q-092 | *(DEC-PACK)* Gói quyết định ghi "MT5 market timestamps are UTC". Bằng chứng trong repository: broker hiện tại (MetaQuotes-Demo) trả giờ **server** Europe/Athens (UTC+2/+3), xác minh 2026-11-13; ENG-20/D-006 (LOCKED) yêu cầu chuyển qua `BrokerClock`. Agent **giữ** ENG-20 và không áp dụng câu này. Chủ dự án xác nhận? **→ CLOSED 2026-11-17 (giữ ENG-20/`BrokerClock`, kể cả thời gian tick; câu "UTC" của DEC-PACK không áp dụng; DEC-AGENT-001)** | 02 |
| Q-091 | *(DEC-ARCH-002)* Kiểm tra parity `iATR` (SWING-002, SWING-OPEN-02) cần giá trị ATR do MT5 tính. Gói Python `MetaTrader5` không cung cấp hàm đọc chỉ báo. Có được dùng **chỉ báo/script MQL5 chỉ đọc** (không chức năng lệnh) để xuất giá trị `iATR` ra file không, hay phải thu thập thủ công (ví dụ Data Window / xuất tay)? ARCH-003 chỉ cấm EA/script **thực hiện giao dịch**; script chỉ đọc chưa được nêu rõ. **→ ĐÓNG MỘT PHẦN 2026-11-17 (DEC-PACK §5 yêu cầu tự hiện thực + kiểm chứng ATR; nguồn giá trị tham chiếu MT5 còn mở; DEC-PACK)** **→ PARTIALLY RESOLVED 2026-11-17 (DEC-SWING-002 / SWING-016, SWING-017: phương pháp SMA của 14 TR, kiểm tra ≥ 500 giá trị, ngưỡng `max(1e-8, 1e-6 × median ATR)`, không đối chiếu được → ATR PARITY UNVERIFIED và không bật live alert). Chưa trả lời: có được dùng chỉ báo/script MQL5 chỉ đọc để xuất giá trị `iATR` hay phải thu thập thủ công.** **→ CLOSED 2026-11-17 (ENG-54 cập nhật: cho phép script MQL5 chỉ đọc xuất `iATR` để kiểm thử parity, có điều kiện; DEC-AGENT-001)** | 03 |

| Q-095 | **→ ĐÓNG 2026-12-03 (DEC-OPS-001).** *(Prompt #03, D-012)* Xác nhận các diễn giải kỹ thuật của Market Data Engine: (a) SWING-023 khi live – "không có nến đóng mới quá `max_unexpected_gap_hours`" được đo bằng **số giờ thị trường mở bị phủ bởi các nến đáng lẽ đã đóng nhưng thiếu** (không tính nến đang hình thành), vì đọc theo chữ sẽ luôn báo cũ với H4 (chu kỳ 4 h > 3 h). Hệ quả: thiếu trọn một nến H4 trong giờ mở → `STALE`; ngày lễ → `STALE` (fail closed). (b) ATR (SWING-016) được đặt ở `market_data/atr.py` (Prompt #03 yêu cầu) thay vì Context 03. (c) Gap là nghỉ hợp lệ chỉ khi **mọi giờ** trong khoảng thuộc lịch nghỉ. Mặc định áp dụng: như mô tả, ghi PROPOSED. *Prompt #04 (2026-11-17):* hiện thực đã được kiểm thử thêm trên dữ liệu thật và ca biên (DST lệch Mỹ/EU, thứ Sáu đóng sớm, Good Friday) – xem TEST_REPORT; vẫn chờ chủ dự án xác nhận. Nếu (a) bị đổi: chỉ `validation.unexpected_open_hours` / mã `stale_data` và các test freshness phải sửa; ATR, lưới, nến đóng không bị ảnh hưởng. | – (không chặn; ảnh hưởng 03, 08) |
| Q-096 | *(Prompt #03)* `py -3.11` được launcher đăng ký nhưng thư mục cài đặt `Python311` **không tồn tại** trên máy → không tạo được venv 3.11 (ENG-01, Q-090). Cài lại Python 3.11, hay chấp nhận 3.13 làm runtime thực tế? Hiện mọi test chạy trên 3.13.7. *Prompt #04 (2026-11-17): kiểm tra lại – `py -0p` vẫn liệt kê 3.11 tại `...\Python311\python.exe` nhưng file không tồn tại; chưa chạy được trên 3.11.* | 02 (DONE) |
| Q-097 | *(Prompt #04, quan sát trên terminal thật 2026-11-17)* Ngay sau khi `initialize()` khởi động terminal MT5, `copy_rates_from_pos` có thể trả **lịch sử chưa đồng bộ xong**. Lần chạy đầu (terminal vừa khởi động, 10:06Z): H1 dừng ở nến 2026-11-13 06:00Z → bị chặn `STALE` đúng; H4 có 1 gap `unclassified` dài **nằm giữa chuỗi** → vẫn được phục vụ với `WARNING`, ATR(14) H4 = 35.75. Lần chạy sau 18 s (cùng nến H4 đóng cuối 06:00Z): không gap, ATR = 29.52. SWING-023 chỉ yêu cầu fail closed khi gap "chạm tới hiện tại", nên dữ liệu thủng giữa chuỗi vẫn hợp lệ theo rule hiện tại. Phương án: (a) runtime đọc lại sau khi kết nối và chỉ dùng khi hai lần đọc liên tiếp cho cùng `data_snapshot_id` của phần chồng lấn; (b) live: gap `unclassified` dài có trong lần đọc mới nhất nhưng không có trong lịch sử đã lưu và đã kiểm tra (`data/raw`) → fail closed; (c) chấp nhận như hiện tại (chỉ `WARNING`). Mặc định đề xuất: (a) + (b), triển khai ở runtime Context 08; Market Data đã cung cấp `quality.has("long_unclassified_gap")` và `data_snapshot_id`. Không ảnh hưởng replay/backtest offline. | 08 (live) |

## Đã đóng

| ID | Câu trả lời | Ngày | Quyết định | Phần còn mở |
|---|---|---|---|---|
| Q-010 | ZigZag ATR(14), không dùng Fractal N-nến; MINOR k=1.5, STRUCTURAL k=3.0; ATR tương thích MT5 `iATR` | 2026-11-17 | DEC-SWING-001 (SWING-001…003) | Parity ATR → SWING-OPEN-02 |
| Q-012 | Ngưỡng đảo chiều `k * ATR_at_pivot`; pivot xen kẽ HIGH/LOW trong từng cấp | 2026-11-17 | DEC-SWING-001 (SWING-005…007) | – |
| Q-013 | Xác nhận khi Close đảo chiều đủ ngưỡng; lưu `pivot_time` và `confirmed_time` | 2026-11-17 | DEC-SWING-001 (SWING-005, SWING-012) | Thứ tự trên cùng nến → SWING-OPEN-03 |
| Q-014 | Pivot lấy High/Low thực tế (gồm râu), không lấy Close | 2026-11-17 | DEC-SWING-001 (SWING-004) | – |
| Q-016 | Không tạo nến giả cho cuối tuần/giờ nghỉ; chỉ xử lý nến thực theo thứ tự thời gian | 2026-11-17 | DEC-SWING-001 (SWING-011) | – |
| Q-018 | Hai cấp ZigZag độc lập; STRUCTURAL cho Dow chính, MINOR cho dao động phụ/nhịp hồi/Entry | 2026-11-17 | DEC-SWING-001 (SWING-003, SWING-013) | – |
| Q-011 *(một phần)* | Lưu cực trị thực; epsilon chỉ để phân loại tương quan | 2026-11-17 | DEC-SWING-001 (SWING-009) | SWING-OPEN-04 |
| Q-015 *(một phần)* | Tối đa một chuyển trạng thái mỗi cấp mỗi nến; hoãn nếu mơ hồ | 2026-11-17 | DEC-SWING-001 (SWING-010) | SWING-OPEN-03 |

| Q-017 | So với pivot Structural cùng loại liền trước đã xác nhận; equal → EH/EL | 2026-11-17 | DEC-PACK (DOW-11) | – |
| Q-020 / Q-021 | Protected HL/LH = pivot Structural đã xác nhận ngay trước và dẫn tới HH/LL Structural xác nhận gần nhất; chỉ cập nhật sau khi HH/LL xác nhận | 2026-11-17 | DEC-PACK (DOW-12, DOW-13) | – |
| Q-022 / Q-025 | Close vượt mốc (strict) → TRANSITION; UP/DOWN chỉ xác nhận sau cặp HH+HL / LL+LH mới đã xác nhận | 2026-11-17 | DEC-PACK (DOW-14, DOW-15, DOW-21) | – |
| Q-023 | UNDETERMINED tới khi có cặp rõ ràng + mốc Protected; không tín hiệu | 2026-11-17 | DEC-PACK (DOW-16) | – |
| Q-024 | Bằng đúng mốc **không** phải phá; so sánh strict theo độ chính xác giá chuẩn hóa | 2026-11-17 | DEC-PACK (DOW-17) | – |
| Q-027 | Cấu trúc dùng Close của nến broker; BUY theo Ask, SELL theo Bid; SL/TP mô phỏng theo phía thoát lệnh | 2026-11-17 | DEC-PACK (DOW-18) | – |
| Q-029 | Lưu `analysis_start_utc` + metadata + warm-up policy; không reseed; thiếu → UNDETERMINED | 2026-11-17 | DEC-PACK (DOW-20) | SWING-OPEN-01 (pivot đầu tiên) |
| Q-030…Q-033 | Dựng L1→H1→L2 / H1→L1→H2; chạm/phá theo nến đóng; trục số nến thực; một đường mỗi chiều, có phiên bản | 2026-11-17 | DEC-PACK (TREND-001…004) | Q-093 |
| Q-040…Q-047 | Vùng điều chỉnh 1/3–2/3 + 3 vùng con; HL/LH retest; `h` đóng băng; giao vùng; hủy sau 12 nến H1; H4 lọc hướng + H1 thực thi; cảnh báo khi giá live chạm; không nến xác nhận | 2026-11-17 | DEC-PACK (ENTRY-001…007) | – |
| Q-050 / Q-051 | SL dưới HL Structural gần nhất dưới `entry_low` (dự phòng Protected HL) + buffer; SELL đối xứng | 2026-11-17 | DEC-PACK (RISK-001, RISK-002) | – |
| Q-060, Q-063…Q-066 | R từ giá bất lợi nhất + slippage/phí; chi phí thật; quy tắc loại; S/R = pivot Structural 300 nến H1; R:R net ≥ 2.0 | 2026-11-17 | DEC-PACK (RISK-003, RISK-007…009, RISK-004) | – |
| Q-002 / Q-076 | H4 = lọc hướng, H1 = khung phân tích thực thi; chỉ H1 phát cảnh báo → không trùng H1/H4 | 2026-11-17 | DEC-PACK (ENTRY-006, TG-08) | – |
| Q-009 | Nến H4 tải trực tiếp từ broker H4 | 2026-11-17 | DEC-PACK §5 | Sửa kiểm tra lưới H4 trong `cleaning.py` (Context 02) |
| Q-061 / Q-062 *(một phần)* | Có cản trước 2R net → loại; TP mặc định 2R, mở rộng tới 4R có điều kiện | 2026-11-17 | DEC-PACK (RISK-005, RISK-006) | Q-094 |
| SWING-OPEN-01…05 | Khởi tạo (warm-up 250, manifest, bootstrap), ATR SMA(14 TR) + parity, state machine, equal, dữ liệu lỗi | 2026-11-17 | DEC-SWING-002 (SWING-015…020) | SWING-OPEN-06, SWING-OPEN-07; chạy kiểm thử parity |
| Q-091 | Cho phép script/indicator MQL5 chỉ đọc xuất `iATR` để kiểm thử parity offline, có điều kiện; dự phòng xuất thủ công | 2026-11-17 | DEC-AGENT-001 (ENG-54) | – |
| Q-092 | Giữ giờ server → UTC qua `BrokerClock` cho cả bar và tick; câu "MT5 timestamps are UTC" không áp dụng | 2026-11-17 | DEC-AGENT-001 (ENG-20) | – |
| Q-093 | TREND-001/005 là quyết định mới V1.1; bộ lọc không mâu thuẫn ENT-05/TL-02; Close > H1 / Close < L1 strict | 2026-11-17 | DEC-AGENT-001 (TREND-007) | – |
| Q-094 | Cản "meaningful" = mọi pivot Structural trong tập RISK-009 nằm giữa giá vào bất lợi nhất và TP_2R; công thức mở rộng TP; ATR14 Entry/Risk = SWING-016 đóng băng lúc tạo setup | 2026-11-17 | DEC-AGENT-001 (RISK-011…013) | – |
| SWING-OPEN-06 / 07 | Bootstrap run_high/run_low; warm-up = 250 nến đầu sau mốc, không tín hiệu; gap unclassified: chấp nhận trong lịch sử, hủy ứng viên khi cắt gap > 3h, live fail closed | 2026-11-17 | DEC-AGENT-001 (SWING-021…023) | – |
| Q-008 / Q-090 | Subpackage trong `gold_forecast`; giữ Python 3.11 | 2026-11-17 | DEC-AGENT-001 (ENG-10, ENG-01) | Tạo lại venv 3.11 (Context 02) |
| Q-101 | Chấp nhận mặc định D-014 (Dow): `updated_protection`, giữ mốc khi HH/LL không có HL/LH ngay trước, cả hai pivot của cặp sau nến phá, secondary reaction mô tả, Close vẫn kiểm tra khi ATR tạm dừng | 2026-11-17 | Chủ dự án (DEC-TREND-001) | – |
| Q-102 | Chấp nhận mặc định D-015 (Trendline): bộ neo liên tiếp, cửa sổ Close phá tới nến xác nhận pivot kế tiếp, luôn thay đường, Close trước `available_at` không so, Close strict cho lọc/chạm, log sự kiện không TOUCH | 2026-11-17 | Chủ dự án (Prompt #10) | – |
| (ROADMAP 05) | "L2 > L1" theo nhãn HL/LH; Dow gating lúc hình thành; phá strict theo tick; dải chạm = `h` ENTRY-003 | 2026-11-17 | Chủ dự án (DEC-TREND-001, TREND-008…011) | Q-102 |
| Q-103 / Q-104 | Chấp nhận D-016 (a)–(g); khóa trendline/retest gồm leg (ENTRY-013 thay ENTRY-011) | 2026-11-19 | Chủ dự án (DEC-ENTRY-002) | – |
| Q-004, Q-070, Q-071, Q-075, Q-099 | JSON + JSONL; một sự kiện bất biến; khóa = `zone_id`; lần chạm đầu tiêu thụ; không gửi muộn; leverage trên `worst_entry` (Q-074 giữ `null`) | 2026-11-20 | Chủ dự án (DEC-SIGNAL-001, SIGNAL-001…006) | Q-074 (ngưỡng), Q-109 |
| Q-106 / Q-107 | Chấp nhận D-017 (a)–(i) (gồm loại lần chạm đọc trên trạng thái cũ); giữ nguyên nhánh dự phòng Protected của RISK-001 | 2026-11-20 | Chủ dự án (Prompt #14; D-017 LOCKED) | – |
| (Prompt #13, trước code) | Phí null → loại (phí = tỷ lệ của giá mỗi phía); pivot SL = HL/LH xác nhận muộn nhất ngoài vùng; làm tròn giữ ràng buộc; ENTRY-005 SL/TP chạm trước kiểm tra ở Risk; mốc hợp lưu = thành viên tạo muộn nhất; viết hàm leverage LEV-002 | 2026-11-19 | Chủ dự án (DEC-RISK-001, RISK-014…018) | Q-106, Q-107 |
| (Prompt #11, trước code) | Spread của `h` = spread nến H1 đã đóng; chạm = quote nằm trong vùng, gồm biên, gap qua không tính; một ứng viên mỗi tham chiếu, không tạo lại; retest = HL/LH gần nhất, leg = `latest_impulse` | 2026-11-18 | Chủ dự án (DEC-ENTRY-001, ENTRY-009…012) | Q-103, Q-104 |
| Q-072, Q-073, Q-077, Q-100, Q-105, Q-110, Q-111 | At-least-once trong hạn gửi (`null` → không gửi); Bot API stdlib + danh sách chat `.env`; giá theo tick, dải Entry mở rộng khi hiển thị; leverage nguyên làm tròn xuống, R:R net 2 chữ số xuống; giá nguồn không quy đổi + ghi chú; retry 3 lần 5 s × 2^n; ba dòng phụ ID/giờ/cảnh báo (TG-03 giữ nguyên) | 2026-11-21 | Chủ dự án (DEC-TG-001, TG-11…TG-17) | Q-112, Q-074 (giá trị hạn gửi) |
| Q-074, Q-095, Q-109, Q-112 | Tuổi quote 15 s, paper run poll 30 s, hạn gửi TG-11 120 s; chấp nhận D-012, D-019 (a)–(j), D-020; Q-109 (k): `touch_state_stale` **không** tiêu thụ vùng | 2026-12-03 | Chủ dự án (DEC-OPS-001) | Q-081 (thời lượng / tiêu chí paper run) vẫn mở |
| Q-113 | M15 độc lập không lọc khung lớn; giữ số nến (12 / 300 / 250 / ATR14), ngưỡng gap giữ đơn vị giờ; TG-03 sửa: dòng đầu `SYMBOL \| TF \| SIDE`; setup M15 và H1 cùng chạm là hai tín hiệu (chống trùng symbol + timeframe + setup); chưa backtest M15 | 2026-12-05 | DEC-M15-001 (M15-001…005) | Backtest M15 (M15-005) |

Các câu trên vẫn được giữ nguyên văn trong các mục A–I để lưu vết; câu đóng một phần khác (Q-026, Q-028, Q-070, Q-071, Q-072, Q-074, Q-080, Q-091) có ghi chú ngay tại dòng câu hỏi.
