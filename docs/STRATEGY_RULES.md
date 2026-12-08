# STRATEGY RULES – Gold Trading Signal Bot

> **Nguồn sự thật duy nhất (Single Source of Truth) cho quy tắc chiến lược.**
> Code, test, tài liệu khác và Agent phải tuân theo file này. Nếu có mâu thuẫn, file này thắng;
> ghi xung đột vào [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) thay vì tự chọn.

- Phiên bản bộ luật: **V1** (khởi tạo ngày 2026-11-17, Prompt #00, quyết định [D-001](DECISIONS.md)); **Risk bổ sung** RISK-014…018 ngày 2026-11-19 ([DEC-RISK-001](decisions/DEC-RISK-001.md)); **Signal** SIGNAL-001…006 ngày 2026-11-20 ([DEC-SIGNAL-001](decisions/DEC-SIGNAL-001.md)); **Telegram** TG-11…TG-17 ngày 2026-11-21 ([DEC-TG-001](decisions/DEC-TG-001.md)); **Entry bổ sung** ENTRY-009…012 ngày 2026-11-18 ([DEC-ENTRY-001](decisions/DEC-ENTRY-001.md)); **LEV** (đòn bẩy Binance Futures hiển thị, mục 7.2, TG-10 – [DEC-LEV-001](decisions/DEC-LEV-001.md)); **Swing V1.0** bổ sung cùng ngày ([DEC-SWING-001](decisions/DEC-SWING-001.md), mục 2.1); **V1.1** (Dow, Trendline, Entry, Risk) cùng ngày ([DEC-PACK](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md), mục 3.1, 4.1, 5.1, 7.1).
- Chủ sở hữu: chủ dự án. Chỉ chủ dự án mới chuyển một quy tắc sang `LOCKED`.

## 0. Trạng thái và cách đọc

| Trạng thái | Ý nghĩa | Agent được làm gì |
|---|---|---|
| `LOCKED` | Đã được chủ dự án xác nhận. | Triển khai đúng như văn bản. **Không** sửa, xóa, diễn giải lại hay nới lỏng. |
| `PROPOSED` | Phương án đang thảo luận, chưa phê duyệt. | Không được coi là luật. Chỉ được hiện thực sau công tắc cấu hình **tắt mặc định** nếu prompt yêu cầu rõ, và phải ghi chú là PROPOSED. |
| `UNRESOLVED` | Chưa có quyết định / chưa có đặc tả. | Không tự chọn giá trị. Dừng lại, ghi vào [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md), hỏi chủ dự án. |

- Mỗi quy tắc có ID cố định (`DOW-02`, `ENT-07`...). ID không được tái sử dụng; quy tắc bị bỏ giữ ID với trạng thái `SUPERSEDED`.
- Ghi chú *"Diễn giải"* dưới một quy tắc chỉ giải thích từ ngữ, **không** bổ sung điều kiện.
- Quy trình thay đổi quy tắc: mục 9.

## 1. Phạm vi chung (GEN)

| ID | Trạng thái | Quy tắc |
|---|---|---|
| GEN-01 | LOCKED | Hệ thống phân tích giá theo **Dow Theory** và **Trendline**, tạo tín hiệu giao dịch, rồi **thông báo qua Telegram**. |
| GEN-02 | LOCKED (bổ sung M15: DEC-M15-001) | Phạm vi ban đầu: **XAUUSD**, dữ liệu **H1/H4**. Thiết kế phải cho phép mở rộng sang mã khác (không hardcode symbol trong logic). |
| GEN-03 | LOCKED | Mô hình Machine Learning **không** là điều kiện bắt buộc để tạo tín hiệu. Hướng dự báo return bằng XGBoost/GRU không được mở rộng trong MVP (bằng chứng: [D-002](DECISIONS.md)). |
| GEN-04 | LOCKED | Hệ thống **không bao giờ** gửi lệnh giao dịch thực tế tới broker trong phiên bản này. |
| GEN-05 | LOCKED | Không kết luận chiến lược có lợi nhuận trước khi có backtest và đánh giá ngoài mẫu. |
| GEN-06 | SUPERSEDED by ENTRY-006, TG-08 (DEC-PACK, 2026-11-17) | *(Văn bản cũ, UNRESOLVED)* Vai trò của từng timeframe (tín hiệu trên H1 hay H4, có đa khung hay không). → Q-002 |

### 1.1. Signal-only architecture (ARCH) — LOCKED

Nguồn: [DEC-ARCH-002](decisions/DEC-ARCH-002.md), chủ dự án phê duyệt ngày 2026-11-17. Củng cố GEN-04, TG-01, TG-06 (không thay thế). Kỹ thuật tương ứng: ENG-50…ENG-57.

| ID | Trạng thái | Quy tắc |
|---|---|---|
| ARCH-001 | LOCKED | Dự án chỉ được phép phân tích dữ liệu thị trường và gửi thông báo tín hiệu qua Telegram. MetaTrader 5 chỉ đóng vai trò nguồn dữ liệu thị trường (read-only). |
| ARCH-002 | LOCKED | Toàn bộ thuật toán Swing, Dow, Trendline, Entry Zone và SL/TP được triển khai bằng Python bên ngoài MT5. |
| ARCH-003 | LOCKED | Không viết EA hoặc script thực hiện giao dịch trong MT5. |
| ARCH-004 | LOCKED | Không sử dụng `order_send()` hay bất kỳ chức năng đặt, sửa, hủy hoặc đóng lệnh nào. |
| ARCH-005 | LOCKED | Không tự động gửi giao dịch đến broker. |
| ARCH-006 | LOCKED | Telegram là kênh xuất tín hiệu chính thức. |
| ARCH-007 | LOCKED | Backtest chỉ mô phỏng kết quả trong môi trường nghiên cứu, không thực hiện lệnh thật. |
| ARCH-008 | LOCKED | Mọi chức năng giao dịch tự động phát sinh trong tương lai đều nằm ngoài phạm vi dự án hiện tại và phải được phê duyệt riêng. |

Diễn giải (không thêm điều kiện): "khớp lệnh", "fill", "vào lệnh" trong tài liệu backtest chỉ là **mô phỏng** trên dữ liệu lịch sử (ARCH-007). Một yêu cầu kỹ thuật hay prompt triển khai **không** được coi là "phê duyệt riêng" theo ARCH-008.

## 2. Swing Engine (SWG)

| ID | Trạng thái | Quy tắc |
|---|---|---|
| SWG-01 | LOCKED | Swing phải được xác nhận theo **một thuật toán nhất quán** (cùng thuật toán cho backtest, paper run và live). |
| SWG-02 | LOCKED | Không dùng dữ liệu tương lai khi backtest hoặc phát tín hiệu tại một thời điểm lịch sử. |
| SWG-03 | LOCKED | Swing **tạm thời** (chưa xác nhận) không được coi là swing đã xác nhận. |
| SWG-04 | LOCKED | Swing đã xác nhận không được tự ý sửa lại về sau (không repaint lịch sử). |
| SWG-05 | SUPERSEDED by SWING-001…SWING-014 (DEC-SWING-001, 2026-11-17) | *(Văn bản cũ, UNRESOLVED)* Thuật toán và tham số: độ nhạy, xử lý equal highs/lows, ngưỡng ATR / biên độ tối thiểu, ngoại lệ, thời điểm xác nhận. Repository **không có** đặc tả hay code V1 nào cho swing (đã khảo sát ngày 2026-11-17). → Q-010…Q-016. *Nguyên tắc nay được chốt ở mục 2.1; chi tiết còn mở: SWING-OPEN-01…05.* |

### 2.1. Swing V1.0 (SWING) — LOCKED

Nguồn: [DEC-SWING-001](decisions/DEC-SWING-001.md), chủ dự án phê duyệt ngày 2026-11-17 (trạng thái quyết định: *APPROVED — LOCKED PRINCIPLES*; sẵn sàng triển khai: *PARTIAL*). SWG-01…SWG-04 vẫn có hiệu lực.

| ID | Trạng thái | Quy tắc |
|---|---|---|
| SWING-001 | LOCKED | Thuật toán swing là ZigZag theo ATR(14), không dùng Fractal N-nến làm thuật toán chính. |
| SWING-002 | LOCKED | ATR phải tương thích với chỉ báo `iATR(symbol, timeframe, 14)` tích hợp của MetaTrader 5. Python phải đối chiếu với kết quả MT5 trước khi được coi là tương đương. Không mặc nhiên thay bằng Wilder RMA/SMMA. |
| SWING-003 | LOCKED | Có hai cấp ZigZag chạy **độc lập** trên cùng OHLC đóng nến: MINOR với `k=1.5`; STRUCTURAL với `k=3.0`. |
| SWING-004 | LOCKED | Cực trị ứng viên sử dụng High/Low thực tế, bao gồm râu nến; không lấy Close làm giá pivot. |
| SWING-005 | LOCKED | Swing High được xác nhận khi Close đảo chiều giảm đủ `k * ATR_at_pivot`; Swing Low được xác nhận khi Close đảo chiều tăng đủ `k * ATR_at_pivot`, với các trường hợp nến mơ hồ xử lý theo SWING-010. |
| SWING-006 | LOCKED | Trong từng cấp, các pivot đã xác nhận phải xen kẽ HIGH và LOW; không phát sinh hai pivot HIGH liên tiếp hay hai LOW liên tiếp. |
| SWING-007 | LOCKED | ATR dùng cho ngưỡng xác nhận được đóng băng tại nến tạo cực trị ứng viên. Nếu cực trị ứng viên được cập nhật trước khi xác nhận, cập nhật cả ATR tham chiếu tương ứng. |
| SWING-008 | LOCKED | Pivot chưa xác nhận được phép cập nhật cực trị; pivot đã xác nhận bất biến (giá, loại, mốc pivot, mốc xác nhận), không repaint. Không sửa pivot lịch sử để phù hợp biến động tương lai. |
| SWING-009 | LOCKED | Equal High/Low: lưu giá cực trị thực tế; chỉ dùng dung sai `epsilon = max(2 * tick_size, 0.02 * ATR)` cho **phân loại tương quan swing**, không làm tròn/gộp giá pivot hoặc thay quy tắc cập nhật cực trị. Hai swing nằm trong epsilon không tự động trở thành HH hay LL. |
| SWING-010 | LOCKED | Outside bar: không suy đoán trình tự High/Low từ OHLC. Với mỗi cấp chỉ tối đa một xác nhận/chuyển trạng thái trên một nến; khi trình tự cần thiết không thể suy ra an toàn thì hoãn xác nhận để chờ nến sau. |
| SWING-011 | LOCKED | Không tạo nến giả để lấp khoảng trống cuối tuần/giờ nghỉ; chỉ xử lý các nến thực sự có dữ liệu, theo thứ tự thời gian. |
| SWING-012 | LOCKED | Lưu `pivot_time` và `confirmed_time` (tốt nhất là thời điểm đóng nến xác nhận). Pivot chỉ được phép xuất hiện trong đầu vào Dow/Entry tại hoặc sau `confirmed_time`, không được dùng sớm hơn trong lịch sử. |
| SWING-013 | LOCKED | STRUCTURAL Swing cung cấp pivot cho phân tích cấu trúc Dow chính, HH/HL/LH/LL và Protected Swing. MINOR chỉ phục vụ dao động phụ, nhịp hồi và vùng Entry; không trực tiếp đảo trạng thái Dow chính. |
| SWING-014 | LOCKED | Dùng cùng quy tắc causal trong historical batch, incremental replay và live: không sử dụng nến tương lai để xác nhận hoặc sửa pivot trong quá khứ. |

Công thức xác nhận (thuộc DEC-SWING-001 §1.1): với `candidate_high = H`, `candidate_low = L`, `ATR_at_pivot = A` và `k` theo cấp – High: `Close_t <= H - k*A`; Low: `Close_t >= L + k*A`. Điều kiện giá **chưa đủ** để tự động xác nhận nếu nến có sự kiện mơ hồ theo SWING-010.

Quy tắc dữ liệu và phân quyền (DEC-SWING-001 §1.2): trạng thái riêng cho `(symbol, timeframe, level)`; mỗi pivot xác nhận lưu tối thiểu `swing_id, symbol, timeframe, level, type, price, pivot_time, confirmed_time, atr_at_pivot, status`; không đồng nhất mốc hình thành pivot với mốc xác nhận; chỉ nến đã đóng được dùng để xác nhận.

*(Đoạn gốc, giữ để lưu vết)* Chưa chốt – **không phải luật, không được tự chọn** (→ [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) mục B): SWING-OPEN-01 (khởi tạo lịch sử, warm-up, pivot đầu tiên, khôi phục khi khởi động lại), SWING-OPEN-02 (parity `iATR` – cổng triển khai), SWING-OPEN-03 (state machine khi cùng nến vừa tạo cực trị mới vừa vượt ngưỡng / outside bar), SWING-OPEN-04 (ATR dùng cho epsilon, cực trị bằng nhau trên nhiều nến), SWING-OPEN-05 (ATR = 0, dữ liệu lỗi, fail closed). Swing Engine **chưa** được coi là sẵn sàng chạy live khi các mục này còn mở.

*Cập nhật 2026-11-17:* SWING-OPEN-01…05 đã được chủ dự án quyết định ở [DEC-SWING-002](decisions/DEC-SWING-002.md) → mục 2.2 (SWING-015…SWING-020). Chi tiết còn mở mới phát sinh: SWING-OPEN-06, SWING-OPEN-07 ([OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) mục B.1). Cổng parity ATR vẫn **chưa qua** (ATR PARITY UNVERIFIED) cho tới khi kiểm thử SWING-017 được thực hiện.

Diễn giải (không thêm điều kiện, theo DEC-SWING-001 §5): ngưỡng đảo chiều 1.5/3.0 ATR của ZigZag **không** có nghĩa secondary reaction của Dow phải hồi tối thiểu 1.5/3.0 ATR hay 1/3 sóng (giữ nguyên DOW-04).

Ghi chú của Agent (đối chiếu, chờ chủ dự án xác nhận ở Vòng 2): ngưỡng ATR nằm trong Swing Engine và đã được phê duyệt, nên không mâu thuẫn văn bản DOW-06 ("không tự thêm ngưỡng ATR … nếu chưa được phê duyệt"). Dow Engine vẫn không được thêm ngưỡng ATR riêng.


### 2.2. Swing V1.0 – bổ sung triển khai (SWING) — LOCKED

Nguồn: [DEC-SWING-002](decisions/DEC-SWING-002.md), chủ dự án quyết định ngày 2026-11-17; giải quyết SWING-OPEN-01…05. Văn bản rule giữ **nguyên văn** quyết định. Không thay đổi SWING-001…014.

| ID | Trạng thái | Quy tắc (nguyên văn) | Giải quyết |
|---|---|---|---|
| SWING-015 | LOCKED | **Initialization:** Warm-up mặc định: 250 nến thực, có thể cấu hình. Mỗi symbol/timeframe/level duy trì trạng thái riêng. Xác định pivot đầu tiên qua bootstrap từ dữ liệu thực, không mặc định HIGH hoặc LOW. Mốc khởi tạo được ghi vào manifest và giữ cố định. Restart phải phục hồi snapshot hợp lệ hoặc replay từ mốc lịch sử đã lưu. Không được tự thay mốc bằng 250 nến gần nhất sau mỗi lần restart. Nếu không có đủ dữ liệu hoặc trạng thái khởi tạo không đáng tin cậy, không phát tín hiệu. | SWING-OPEN-01 |
| SWING-016 | LOCKED | **ATR:** ATR period = 14. True Range = max(H-L, abs(H-prevClose), abs(L-prevClose)). Phương pháp tham chiếu: SMA của 14 True Range gần nhất, tương thích ATR tích hợp MT5. Không dùng Wilder RMA. Không dùng nến chưa đóng. Giữ độ chính xác số thực nội bộ, chỉ làm tròn theo tick_size ở các đầu ra cần thiết. | SWING-OPEN-02 |
| SWING-017 | LOCKED | **ATR parity:** Kiểm tra ít nhất 500 giá trị ATR hợp lệ trên dữ liệu thực cùng symbol/timeframe/broker. Ngưỡng sai lệch số học đề xuất: max(1e-8, 1e-6 × median ATR). Nếu không thể đối chiếu thực tế, đánh dấu ATR PARITY UNVERIFIED, không được tuyên bố đã khớp MT5. Không được bật live alert khi nguồn ATR chưa đạt kiểm thử tương thích. | SWING-OPEN-02 |
| SWING-018 | LOCKED | **State machine:** BOOTSTRAP → SEEK_HIGH / SEEK_LOW → CONFIRM → SWITCH. Theo dõi cực trị ứng viên bằng High/Low. ATR đóng băng tại cực trị ứng viên. Nếu có cực trị tốt hơn, cập nhật giá, thời điểm và ATR. Không xác nhận pivot ngay trên nến vừa cập nhật cực trị. Nếu outside bar gây mơ hồ, hoãn xác nhận. Không suy đoán trình tự High/Low. Tối đa một pivot xác nhận trong một nến cho mỗi cấp. Pivot xác nhận là immutable. Chỉ bắt đầu ứng viên đối diện từ nến tiếp theo. Phải lưu pivot_time và confirmed_time. Historical batch và incremental replay phải cho cùng kết quả khi cùng dữ liệu và mốc khởi tạo. | SWING-OPEN-03 |
| SWING-019 | LOCKED | **Equal High/Low:** Giữ giá cực trị thực tế. Dung sai chỉ để phân loại swing. epsilon = max(2*tick_size, 0.02*ATR). Dùng ATR đóng băng tại pivot mới hơn khi so sánh. Nếu cực trị bằng nhau tuyệt đối, giữ thời điểm xuất hiện đầu tiên. Không biến Equal High thành HH hoặc Equal Low thành LL. | SWING-OPEN-04 |
| SWING-020 | LOCKED | **Invalid data:** ATR không hợp lệ hoặc bằng 0: tạm dừng cập nhật. OHLC không hợp lệ: từ chối dữ liệu. Timestamp trùng với OHLC mâu thuẫn: báo lỗi. Không tạo nến giả. Phân biệt khoảng nghỉ thị trường hợp lệ với mất dữ liệu trong phiên. Nếu không thể xác minh dữ liệu, fail closed và không phát tín hiệu. Phục hồi bằng replay từ checkpoint hợp lệ hoặc mốc khởi tạo đã lưu. | SWING-OPEN-05 |

Ghi chú đối chiếu (không thêm điều kiện): SWING-016 chọn SMA của TR làm tham chiếu "ATR tích hợp MT5" – nhất quán với SWING-002 ("không mặc nhiên thay bằng Wilder RMA/SMMA"); tương thích thực tế vẫn phải được chứng minh theo SWING-017. SWING-018 cụ thể hóa SWING-005/SWING-010 (xác nhận không xảy ra trên nến vừa cập nhật cực trị). SWING-015 nhất quán DOW-20 (mốc cố định, không reseed). SWING-019 nhất quán DOW-11 (EH/EL). Ngưỡng của SWING-017 được chủ dự án ghi là "đề xuất" – được ghi nhận là giá trị mặc định của quyết định này.

### 2.3. Swing – quyết định theo ủy quyền (SWING) — LOCKED by delegation

Nguồn: [DEC-AGENT-001](decisions/DEC-AGENT-001.md) (chủ dự án ủy quyền ngày 2026-11-17). Giải quyết SWING-OPEN-06, SWING-OPEN-07. Lý do chi tiết nằm trong bản ghi.

| ID | Trạng thái | Quy tắc | Giải quyết |
|---|---|---|---|
| SWING-021 | LOCKED (delegation) | **Bootstrap:** từ nến đầu tiên có ATR hợp lệ (đủ 14 TR), mỗi cấp theo dõi đồng thời `run_high` (High cao nhất + thời điểm + ATR tại nến đó) và `run_low` (Low thấp nhất + thời điểm + ATR), cập nhật theo SWING-018; cực trị bằng tuyệt đối giữ lần đầu (SWING-019). Pivot đầu tiên được xác nhận trên một nến **không** cập nhật phía tương ứng: HIGH nếu `Close <= run_high − k*ATR(run_high)`, LOW nếu `Close >= run_low + k*ATR(run_low)`; cả hai cùng thỏa trên một nến → hoãn (SWING-010). Sau đó SWITCH như SWING-018. Không mặc định HIGH hay LOW. | SWING-OPEN-06 (a) |
| SWING-022 | LOCKED (delegation) | **Warm-up:** 250 nến warm-up (SWING-015) là 250 nến thực **đầu tiên tính từ mốc khởi tạo** trong manifest. Engine xử lý đầy đủ (ATR, swing, Dow) và giữ cấu trúc hình thành trong warm-up, nhưng **không** tạo ứng viên và **không** phát tín hiệu từ nến nào trong warm-up. Áp dụng riêng cho từng (symbol, timeframe); H1 chỉ được phát tín hiệu khi cả H1 và H4 đã qua warm-up. | SWING-OPEN-06 (b) |
| SWING-023 | LOCKED (delegation) | **Gap unclassified:** không tạo nến giả; gap không reset trạng thái swing/Dow; TR dùng `prevClose` của nến thực liền trước. Lịch sử/replay: gap `unclassified` trong dữ liệu đã qua kiểm tra chất lượng được chấp nhận là "broker không có bar" và ghi vào quality report; ứng viên Entry có vòng đời cắt qua gap `unclassified` dài hơn `quality.max_unexpected_gap_hours` bị hủy (`data_gap`). Live: thị trường đang mở theo lịch broker mà không có nến đóng mới quá `quality.max_unexpected_gap_hours`, hoặc thu thập mới nhất báo gap `unclassified` chạm tới hiện tại → fail closed (tắt Touch Monitor, không tín hiệu mới), thu thập lại, chỉ mở lại khi có nến đóng mới hợp lệ và đã replay từ checkpoint/mốc. | SWING-OPEN-07 |

## 3. Dow Theory V1 (DOW)

| ID | Trạng thái | Quy tắc |
|---|---|---|
| DOW-01 | LOCKED | Dùng cấu trúc swing **HH, HL, LH, LL** để xác định xu hướng. |
| DOW-02 | LOCKED | Xu hướng tăng: theo dõi các đỉnh và đáy cấu trúc. **Protected HL** là mốc bảo vệ xu hướng tăng. **Chỉ nến đóng cửa dưới Protected HL** mới xác nhận vi phạm cấu trúc tăng. Râu nến xuyên qua nhưng đóng cửa phía trên **không** tự động xác nhận vi phạm. |
| DOW-03 | LOCKED | Xác nhận đảo chiều tăng: **Protected LH** là đỉnh swing **đã xác nhận** và **dẫn đến một LL mới**. Một nến **đóng cửa phá lên trên** Protected LH *có thể* xác nhận chuyển sang xu hướng tăng theo V1. Râu nến xuyên qua không đủ xác nhận. Không tùy tiện dùng mọi LH nhỏ làm Protected LH. |
| DOW-04 | LOCKED | Secondary reaction: tham khảo khoảng hồi **1/3–2/3** của Dow; **không bắt buộc** hồi tối thiểu 1/3. Fibonacci có thể là công cụ tham khảo bổ sung. Trong xu hướng tăng, nhịp hồi **không được đóng cửa phá xuống Protected HL** nếu muốn giữ cấu trúc tăng hợp lệ. |
| DOW-05 | LOCKED | Vi phạm Protected HL **không** đồng nghĩa tự động kết luận xu hướng DOWN khi điều kiện xác nhận DOWN chưa được đặc tả đầy đủ. |
| DOW-06 | LOCKED | Không tự thêm ngưỡng ATR, số nến xác nhận hay điều kiện đảo chiều khác nếu chưa được phê duyệt. |
| DOW-07 | SUPERSEDED by DOW-12, DOW-13 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* Cách chọn / cập nhật Protected HL; tiêu chí "LH không nhỏ" cho Protected LH. → Q-020, Q-021 |
| DOW-08 | SUPERSEDED by DOW-15, DOW-21 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* Điều kiện xác nhận xu hướng DOWN và trạng thái sau khi Protected HL bị vi phạm. Quy tắc đối xứng **không** được tự suy ra. → Q-022 |
| DOW-09 | SUPERSEDED by DOW-14, DOW-16, DOW-17 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* Trạng thái khởi đầu khi chưa đủ swing; nến đóng cửa **bằng đúng** mốc Protected; nến đóng cửa trên Protected LH có **đủ một mình** để xác nhận UP hay không ("có thể"). → Q-023, Q-024, Q-025 |
| DOW-10 | SUPERSEDED by DOW-19, ENTRY-001 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* Vai trò định lượng của khoảng 1/3–2/3 và Fibonacci (chỉ tham khảo hay tham gia tính vùng Entry). → Q-026 |

Diễn giải (không thêm điều kiện):
- "Đóng cửa" = giá `close` của nến **đã đóng** trên timeframe đang xét. Nguồn giá (bid/ask) của nến MT5: Q-027.
- DOW-02 và DOW-03 là hai quy tắc khác nhau: DOW-02 nói về **vi phạm** cấu trúc tăng, DOW-03 về **xác nhận chuyển sang** tăng. Không gộp chúng thành một quy tắc đối xứng.

### 3.1. Dow V1.1 — LOCKED

Nguồn: [DEC-PACK](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md) (`DEC-PACK-DOW-TREND-RISK-2026-11-17`), trạng thái quyết định: *APPROVED BY DELEGATION for V1.1 (subject to code/backtest validation; no profitability claim)* – chủ dự án gửi ngày 2026-11-17. Văn bản rule giữ **nguyên tiếng Anh** theo gói quyết định để tránh sai lệch khi dịch. DOW-01…DOW-06 vẫn có hiệu lực. Chỉ swing **STRUCTURAL** đã xác nhận được thay đổi Dow (SWING-013).

| ID | Trạng thái | Quy tắc (nguyên văn) | Câu hỏi |
|---|---|---|---|
| DOW-11 | SUPERSEDED by DOW-23 (D-021) | Structural HH/HL/LH/LL compare with previous confirmed same-type Structural pivot; equal pivots are EH/EL, not HH/HL/LH/LL. Use the agreed equal-tolerance rule. | Q-017 |
| DOW-12 | SUPERSEDED by DOW-23 (D-021) | Protected HL is a **confirmed Structural HL directly preceding and leading to the latest confirmed Structural HH**. Promote/update only after HH confirmation; never simply use the newest random low. | Q-020 |
| DOW-13 | SUPERSEDED by DOW-23 (D-021) | Protected LH is a **confirmed Structural LH directly preceding and leading to the latest confirmed Structural LL**. Update only after LL confirmation. | Q-021 |
| DOW-14 | LOCKED | Strict Close > Protected LH causes DOWN → TRANSITION (upward structural break). Confirm UP only after the requisite confirmed HH and HL structure has formed subsequently. A crossing wick alone is not sufficient. | Q-025 |
| DOW-15 | LOCKED | Strict Close < Protected HL causes UP → TRANSITION. Confirm DOWN only after a subsequent confirmed LL and LH structure. Do not equate a mere HL break with a confirmed downtrend. | Q-022 |
| DOW-16 | LOCKED | Initial state UNDETERMINED until an unambiguous confirmed HH+HL (UP) or LL+LH (DOWN) pair is present and a corresponding protected pivot can be established. Until then, no trade signal. | Q-023 |
| DOW-17 | LOCKED | Equality at the protected level is NOT a break. Compare closes strictly using normalized price precision; no extra ATR break buffer. | Q-024 |
| DOW-18 | LOCKED | Structure uses OHLC close (the broker's candle basis). Executable BUY quotes use Ask, SELL quotes use Bid; SL/TP simulation uses the corresponding exit side of quote. | Q-027 |
| DOW-19 | LOCKED | The Dow 1/3–2/3 retracement is a **reference**, never a mandatory minimum for continuation or for the validity of an existing trend. | Q-028 |
| DOW-20 | LOCKED | On initial provisioning, choose and persist `analysis_start_utc` from available historical data, along with broker/symbol/timeframe/source metadata and warm-up policy. Never silently reseed from a sliding window at reboot. Backtest and live replay should use the same anchor/data snapshot; if absent, output UNDETERMINED and no signals. | Q-029 |
| DOW-21 | LOCKED | **Dow finite state machine:** `UNDETERMINED`, `UP`, `DOWN`, `TRANSITION`. Process events in increasing availability/confirmation timestamp, never pivot timestamp alone. A break of active protection enters TRANSITION. For transitions, require new post-break confirmed structural sequence (UP: HH and HL; DOWN: LL and LH) and an identifiable protected pivot before promoting the trend; otherwise remain TRANSITION. Transitional recovery without the needed confirmed pair does not automatically restore the prior trend. No countertrend alerts in UNDETERMINED/TRANSITION. For the transition from DOWN to UP, PLH break must be an independently logged trigger. Symmetric for UP to DOWN. Important: this conservative multi-swing transition condition is a new delegated V1.1 choice, not a retrospective claim about classic Dow. | – |
| DOW-22 | LOCKED | **Dow vs trendline:** only Dow determines direction; break/contact of a trendline cannot change Dow state. Downside `Close < Protected HL` violates UP; upside `Close > Protected LH` violates DOWN. | – |
| DOW-23 | LOCKED (D-021; chủ dự án duyệt 2026-12-07) | Áp dụng đối xứng cho cấu trúc UP và DOWN, kể cả khi chuyển xu hướng; áp dụng cho Dow V1.1 H1/H4 (M15 tiếp tục theo TL2 riêng). Sau mỗi Structural HH đã xác nhận trong UP, Structural LOW đầu tiên tiếp theo là **ứng viên HL**; các LOW sau không thay thế ứng viên, kể cả đáy sau một nhịp tăng không đóng cửa vượt HH cũ. Chỉ khi Close strict trên HH cũ và HH mới được xác nhận thì ứng viên HL được nâng thành Protected HL. Đối xứng, sau mỗi Structural LL đã xác nhận trong DOWN, Structural HIGH đầu tiên tiếp theo là **ứng viên LH**; các HIGH sau không thay ứng viên, và chỉ khi Close strict dưới LL cũ cùng LL mới được xác nhận thì ứng viên LH được nâng thành Protected LH. Các Structural HIGH/LOW trung gian giữa ứng viên và lần phá HH/LL không nhận nhãn Dow HH/HL/LH/LL và không tạo mốc Protected mới; swing engine vẫn giữ dữ liệu pivot thô. Nếu Close strict phá mốc Protected hiện tại trước khi mốc mới được xác nhận, vào TRANSITION theo DOW-14/15; ứng viên chưa xác nhận không dời mốc bảo vệ. | – |

Ghi chú đối chiếu (không thêm điều kiện): DOW-14 cụ thể hóa chữ "có thể" của DOW-03 (đóng cửa trên Protected LH **không** đủ một mình để xác nhận UP); DOW-15/DOW-21 nhất quán với DOW-05; DOW-17 nhất quán với chữ "dưới" của DOW-02.

## 4. Trendline Engine (TL)

| ID | Trạng thái | Quy tắc |
|---|---|---|
| TL-01 | LOCKED | Trendline được xây dựng từ các **swing hợp lệ** (đã xác nhận). |
| TL-02 | LOCKED | **Dow quyết định cấu trúc xu hướng**; trendline là công cụ hỗ trợ phân tích. |
| TL-03 | LOCKED | Trendline không tự thay thế tín hiệu xác nhận đảo chiều của Dow. |
| TL-04 | LOCKED | Phải phân biệt **giá chạm trendline** và **giá phá trendline** (hai sự kiện khác nhau). |
| TL-05 | LOCKED | Xác nhận phá cấu trúc Dow vẫn dựa trên **giá đóng cửa** và Protected HL/LH, không dựa trên phá trendline. |
| TL-06 | LOCKED | Không dùng swing hình thành trong tương lai để vẽ lại trendline lịch sử. |
| TL-07 | SUPERSEDED by TREND-001…TREND-004 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* Chọn điểm neo, cập nhật, vô hiệu hóa đường; định nghĩa định lượng "chạm" và "phá"; trục thời gian theo số nến hay đồng hồ. Không tìm thấy bản chốt trước đây trong repository. → Q-030…Q-032 |

### 4.1. Trendline V1.1 (TREND) — LOCKED

Nguồn: [DEC-PACK](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md) (`DEC-PACK-DOW-TREND-RISK-2026-11-17`), trạng thái quyết định: *APPROVED BY DELEGATION for V1.1 (subject to code/backtest validation; no profitability claim)* – chủ dự án gửi ngày 2026-11-17. Văn bản rule giữ **nguyên tiếng Anh** theo gói quyết định để tránh sai lệch khi dịch. TL-01…TL-06 vẫn có hiệu lực.

| ID | Trạng thái | Quy tắc (nguyên văn) | Câu hỏi |
|---|---|---|---|
| TREND-001 | LOCKED | Preserve previously approved V1 construction: bull L1→H1→L2 with L2 > L1 and a **closed candle breaking above H1** before an active bullish line can be used; line through L1–L2. Bear symmetric H1→L1→H2, H2 < H1 and closed candle below L1; line through H1–H2. Anchors must be confirmed Structural swings. | Q-030 |
| TREND-002 | LOCKED | Touch is wick/current quote entering a tolerance band, while last **closed** H1 candle must remain on the correct side. Break of trendline uses closed candle beyond line by price-comparison epsilon; a wick-only breach is not a break. TL break invalidates that active line as a setup filter; it does not reverse Dow. | Q-031 |
| TREND-003 | LOCKED | Trendline slope/interpolation uses **real observed bar indices**, with no fabricated weekend bars, rather than wall-clock elapsed time. | Q-032 |
| TREND-004 | LOCKED | Maintain one active trendline per symbol/timeframe/direction; version and archive prior lines. A changed confirmed anchor pair may replace the line. On Dow leaving the matching direction, deactivate the line until a new eligible line emerges. | Q-033 |
| TREND-005 | LOCKED | **V1 filter preserved:** BUY requires Dow UP and most recent completed H1 Close above the **active bullish trendline**; SELL requires Dow DOWN and completed H1 Close below the active bearish trendline. This does **not** require price to touch trendline—correction and HL/LH retest can be farther away from the line. Without an active valid trendline, no signal in V1.1. | – |
| TREND-007 | LOCKED (delegation) | *(Làm rõ TREND-001, [DEC-AGENT-001](decisions/DEC-AGENT-001.md))* "Closed candle breaking above H1" = **Close của nến đã đóng > giá H1**, so sánh strict theo độ chính xác giá chuẩn hóa; râu vượt không tính. Bear: **Close < giá L1**. TREND-001 và TREND-005 là quyết định mới của V1.1; TREND-005 là **bộ lọc setup**, không phải nguồn Entry, nên không mâu thuẫn ENT-05/TL-02. | Q-093 |
| TREND-006 | LOCKED | **No repaint:** a new line becomes available only once anchors and break prerequisite are confirmed; project from the historical pivot bar indices but never retroactively issue past signals. | – |
| TREND-008 | LOCKED (chủ dự án) | *(Làm rõ TREND-001, [DEC-TREND-001](decisions/DEC-TREND-001.md))* "L2 > L1" = L2 được Dow gắn nhãn **HL**; "H2 < H1" = H2 được gắn nhãn **LH** (DOW-23). Pivot không có nhãn Dow không làm anchor_2. | – |
| TREND-009 | LOCKED (chủ dự án) | *(Làm rõ TREND-004, DEC-TREND-001)* Một đường chỉ ACTIVE nếu Dow cùng khung **đang ở chiều tương ứng tại thời điểm đường hình thành** (`available_at`); hình thành khi Dow không cùng chiều → ghi nhận, **không bao giờ** ACTIVE. Đường đã vô hiệu do Dow không tự bật lại. | – |
| TREND-010 | LOCKED (chủ dự án) | *(Làm rõ TREND-002, DEC-TREND-001)* "Price-comparison epsilon" = so **strict theo độ chính xác giá chuẩn hóa theo tick** (như DOW-17): Close sau chuẩn hóa nằm hẳn phía bên kia đường là phá; bằng nhau không phá; không buffer ATR/tick. | – |
| TREND-011 | LOCKED (chủ dự án) | *(Làm rõ TREND-002, DEC-TREND-001)* Dải dung sai chạm trendline = nửa độ rộng `h` của ENTRY-003 (`max(0.10*ATR14, 2*current_spread, 2*tick_size)`), đóng băng lúc tạo setup. | – |
| TREND-012 | LOCKED (chủ dự án xác nhận nguyên tắc 2026-12-07) | Với Trendline V1.1, bullish anchors follow consecutive confirmed Dow Protected HLs: L1 is the previous Protected HL, H1 is the confirmed HH between them, and L2 is the newly confirmed Protected HL. Ignore Structural pivots without Dow labels when selecting anchors. Bearish is symmetric: consecutive Protected LHs with the intervening LL. Draw through L1–L2 (bear: H1–H2); once the required strict Close break confirms the new structure and line, activate it and supersede/archive the prior active line under TREND-004. M15 TL2 and M30 Trendline V1 retain their separate rules. | Q-123 |

*(Đã giải quyết 2026-11-17 – Q-093, [DEC-AGENT-001](decisions/DEC-AGENT-001.md), xem TREND-007.)* Ghi chú gốc: TREND-001 và TREND-005 ghi "previously approved V1" / "V1 filter preserved" nhưng repository không có bằng chứng phê duyệt trước đó.

## 5. Entry Engine (ENT)

| ID | Trạng thái | Quy tắc |
|---|---|---|
| ENT-01 | LOCKED | Entry luôn là một **VÙNG GIÁ** (cận dưới – cận trên), không phải một mức giá cố định. |
| ENT-02 | LOCKED | Chạm trendline chỉ là **một** trong các cách tìm vùng Entry. |
| ENT-03 | LOCKED | Giá có thể hồi về một vùng điều chỉnh hợp lệ và tạo Entry **dù chưa chạm trendline**. |
| ENT-04 | LOCKED (danh sách nguồn) | Nguồn tạo vùng Entry ứng viên: (a) tương tác trendline; (b) vùng điều chỉnh (correction zone) trong một sóng xu hướng; (c) vùng hỗ trợ/kháng cự hoặc HL hợp lệ – **ứng viên bổ sung, cần đặc tả chi tiết**. Cách dựng từng loại vùng: UNRESOLVED → Q-040…Q-043 |
| ENT-05 | LOCKED | Không bắt buộc mọi điều kiện Entry phải đồng thời xuất hiện. |
| ENT-06 | LOCKED | Entry phải nhất quán với trạng thái xu hướng Dow và điều kiện hợp lệ của setup. |
| ENT-07 | SUPERSEDED by ENTRY-007 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* Nến xác nhận tại Entry: **chưa chốt**, không được đặt thành luật bắt buộc. → Q-044. *ENTRY-007: không có nến xác nhận bắt buộc.* |
| ENT-08 | LOCKED | Không phát tín hiệu chỉ vì giá nằm gần một đường hoặc một vùng khi tính hợp lệ của setup chưa xác định được. |
| ENT-09 | SUPERSEDED by ENTRY-005, ENTRY-006 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* Tiêu chí "setup hợp lệ", thời hạn / vô hiệu hóa setup, giao dịch ngược xu hướng hoặc khi xu hướng chưa xác định. → Q-045, Q-046 |

### 5.1. Entry V1.1 (ENTRY) — LOCKED

Nguồn: [DEC-PACK](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md) (`DEC-PACK-DOW-TREND-RISK-2026-11-17`), trạng thái quyết định: *APPROVED BY DELEGATION for V1.1 (subject to code/backtest validation; no profitability claim)* – chủ dự án gửi ngày 2026-11-17. Văn bản rule giữ **nguyên tiếng Anh** theo gói quyết định để tránh sai lệch khi dịch. ENT-01…ENT-06, ENT-08 vẫn có hiệu lực.

| ID | Trạng thái | Quy tắc (nguyên văn) | Câu hỏi |
|---|---|---|---|
| ENTRY-001 | LOCKED | For the most recent fully confirmed Structural impulse (UP: Low→High, DOWN: High→Low), construct the Dow correction corridor of **1/3 to 2/3** retracement and 3 narrow candidate zones centered on fractions **1/3, 1/2, 2/3** of impulse. A correction shallower than 1/3 is still compatible with Dow, but only triggers another valid entry type if applicable. | Q-040 |
| ENTRY-002 | LOCKED | MVP third entry source: retest of a **confirmed Structural HL** (UP) or **confirmed Structural LH** (DOWN). Do not invent a generic S/R-zone detector yet. | Q-041 |
| ENTRY-003 | LOCKED | At setup creation, freeze zone half-width `h=max(0.10*ATR14, 2*current_spread, 2*tick_size)`. For correction subzones clip to the 1/3–2/3 corridor; trendline zone follows line projected to *current bar* until the alert is triggered, then snapshot and freeze the reported entry range. Convert levels to executable BUY Ask / SELL Bid entry quotes using contemporaneous spread; no fixed-dollar band. | Q-042 |
| ENTRY-004 | LOCKED | On overlapping valid zones for same symbol, H1 timeframe, direction and structural leg, use intersection for a confluence zone (never their union, which could spuriously widen risk). Maintain deterministic ordering of source IDs, one signal for same interaction. Non-overlapping zones remain separate candidates. | Q-043 |
| ENTRY-005 | LOCKED | Cancel candidate if H1/H4 Dow alignment fails, protected structure breaks, active mandatory trendline filter becomes invalid, structural leg is replaced, theoretical SL/TP is reached before entry (as inferable without future knowledge), or after **12 closed H1 bars** from setup creation. No Telegram cancellation/status message in V1.1. | Q-045 |
| ENTRY-006 | LOCKED (áp dụng cho khung H1; M15 độc lập, không lọc khung lớn: M15-001) | **H4 = primary direction filter, H1 = execution-analysis timeframe.** BUY only H4 UP and H1 UP; SELL only H4 DOWN and H1 DOWN. No alerts in any UNDETERMINED/TRANSITION or countertrend conditions. | Q-046, Q-002 |
| ENTRY-007 | LOCKED | Alert at **first live quote touch** of eligible entry zone; do not alert when candidate is far away, and no mandatory entry-confirmation candle. The setup and directional filter must be computed using information available at the latest completed H1/H4 bar. For historical bar-only backtests model the touch conservatively and document intrabar ambiguity. | Q-047, Q-044 |
| ENTRY-008 | LOCKED | **Entry zones:** `TRENDLINE_INTERACTION`, `CORRECTION_ZONE`, `HL_LH_RETEST`; always `entry_low <= entry_high`. For BUY, the advertised band is an executable Ask band; for SELL, a Bid band. Higher-timeframe Dow uses only completed H4 bars. Historical ticks if available are preferable for touch tests; bar OHLC cannot establish exact intrabar order. Snapshot structural anchor IDs, ATR/spread, line version, candidate origin, creation and expiry times. | – |
| ENTRY-009 | LOCKED (chủ dự án) | *(Làm rõ ENTRY-003, [DEC-ENTRY-001](decisions/DEC-ENTRY-001.md))* `current_spread` trong `h` = spread (point × `point`) của **nến H1 đã đóng gần nhất lúc tạo setup**; cùng nguồn cho live và replay. Spread live lúc chạm do Risk kiểm tra (RISK-007/008/013). | – |
| ENTRY-010 | LOCKED (chủ dự án) | *(Làm rõ ENTRY-007, DEC-ENTRY-001)* Chạm = quote phía thực thi (BUY Ask, SELL Bid) **nằm trong** `[entry_low, entry_high]`, gồm biên, so theo tick; vùng thực thi = vùng phân tích quy đổi bằng spread đồng thời (ENTRY-003). Nhảy vượt qua vùng không tính; quote đầu tiên sau khi tạo đã nằm trong vùng = lần chạm đầu. `TRENDLINE_INTERACTION` thêm Close H1 đã đóng gần nhất đúng phía đường (TREND-002). | – |
| ENTRY-011 | SUPERSEDED by ENTRY-013 ([DEC-ENTRY-002](decisions/DEC-ENTRY-002.md), 2026-11-19) | *(Văn bản cũ – làm rõ ENTRY-005, TG-09, DEC-ENTRY-001)* Một ứng viên cho mỗi (chiều, nguồn, tham chiếu cấu trúc: impulse + phân số / pivot HL-LH / trendline id + version), tạo ở nến H1 đóng đầu tiên thỏa mọi điều kiện; đã CANCELLED / EXPIRED / đã chạm thì **không bao giờ** tạo lại cho cùng tham chiếu. | – |
| ENTRY-012 | LOCKED (chủ dự án) | *(Làm rõ ENTRY-002, ENTRY-004, ENTRY-005, DEC-ENTRY-001)* Retest dùng pivot Structural đã xác nhận **gần nhất** nhãn HL (UP) / LH (DOWN) (có thể không phải Protected), vùng = giá pivot ± `h`. Structural leg = `latest_impulse` của Dow lúc tạo; leg bị thay khi có impulse mới; retest bị thay khi có HL/LH mới hơn. Chỉ giao vùng giữa các nguồn khác nhau trong cùng leg. | – |
| ENTRY-013 | LOCKED (chủ dự án) | *(Thay ENTRY-011, [DEC-ENTRY-002](decisions/DEC-ENTRY-002.md))* Một ứng viên cho mỗi (chiều, nguồn, tham chiếu cấu trúc): `CORRECTION_ZONE` = impulse + phân số; `HL_LH_RETEST` = pivot HL/LH + **leg**; `TRENDLINE_INTERACTION` = trendline id + version + **leg**. Tạo ở nến H1 đóng đầu tiên thỏa mọi điều kiện; đã CANCELLED / EXPIRED / đã chạm thì **không bao giờ** tạo lại cho cùng khóa. | Q-104 |

Ghi chú đối chiếu: ENTRY-001 đặt vùng điều chỉnh trong dải 1/3–2/3 nhưng **không** làm mất hiệu lực xu hướng khi hồi < 1/3 → nhất quán DOW-04/DOW-19. ENTRY-007 nhất quán ENT-02/ENT-03 (không bắt buộc chạm trendline) và TG-03 (tin không chứa trạng thái chờ). TREND-005 biến trendline thành **bộ lọc bắt buộc** (không phải điều kiện chạm) – đã xác nhận không mâu thuẫn ENT-05/TL-02 (TREND-007, Q-093). Tên nguồn `HL_LH_RETEST` (gói quyết định, mới hơn) thay tên `HL_SUPPORT_RETEST` dùng ở Prompt #01.

## 6. Stop Loss (SL)

| ID | Trạng thái | Quy tắc |
|---|---|---|
| SL-01 | SUPERSEDED by RISK-001 (DEC-PACK) | *(Văn bản cũ, PROPOSED)* (Phương án ưu tiên đang thảo luận) BUY: đặt SL **phía dưới HL gần nhất đã xác nhận**. |
| SL-02 | SUPERSEDED by RISK-001, RISK-002 (DEC-PACK) | *(Văn bản cũ, PROPOSED)* SELL: nguyên tắc đối xứng với SL-01 (phía trên LH gần nhất đã xác nhận). |
| SL-03 | SUPERSEDED by RISK-001 (DEC-PACK) | *(Văn bản cũ, PROPOSED)* Có thể cần buffer để tránh nhiễu. Công thức buffer: UNRESOLVED → Q-050 |
| SL-04 | LOCKED | Protected HL và HL dùng làm SL **có thể khác nhau**: mô hình dữ liệu không được đồng nhất hai khái niệm này. |
| SL-05 | SUPERSEDED by RISK-001, RISK-002, RISK-008 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* Cách chọn HL/LH dùng cho SL, công thức buffer, ngoại lệ (SL quá rộng/hẹp). → Q-050, Q-051 |

## 7. Take Profit và Risk/Reward (TP)

| ID | Trạng thái | Quy tắc |
|---|---|---|
| TP-01 | LOCKED | R:R mặc định **1:2**. |
| TP-02 | LOCKED | Có thể dùng TP xa hơn khi cấu trúc giá và các vùng cản lịch sử cho phép. Tiêu chí: UNRESOLVED → Q-062 |
| TP-03 | LOCKED | Phải xét các vùng hỗ trợ/kháng cự trong quá khứ khi đặt TP. Định nghĩa vùng: UNRESOLVED → Q-065 |
| TP-04 | LOCKED | Entry là khoảng giá, nên Risk Engine phải đánh giá cả **mức giá bất lợi nhất** trong Entry Zone. |
| TP-05 | SUPERSEDED by RISK-003…RISK-008, RISK-010 (DEC-PACK) | *(Văn bản cũ, UNRESOLVED)* R tính từ giá nào trong Entry Zone; kháng cự gần hơn 2R; buffer; spread; slippage; quy tắc bỏ lệnh. Phải đặc tả **trước khi triển khai**. → Q-060, Q-061, Q-063, Q-064 |
| TP-06 | LOCKED | Không tự tối ưu TP/SL để làm kết quả backtest đẹp hơn. |

### 7.1. SL / TP / Risk V1.1 (RISK) — LOCKED

Nguồn: [DEC-PACK](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md) (`DEC-PACK-DOW-TREND-RISK-2026-11-17`), trạng thái quyết định: *APPROVED BY DELEGATION for V1.1 (subject to code/backtest validation; no profitability claim)* – chủ dự án gửi ngày 2026-11-17. Văn bản rule giữ **nguyên tiếng Anh** theo gói quyết định để tránh sai lệch khi dịch. SL-04, TP-01…TP-04, TP-06 vẫn có hiệu lực. RISK-004 cụ thể hóa TP-01: 2.0 là **ngưỡng tối thiểu net**, không chỉ là mặc định.

| ID | Trạng thái | Quy tắc (nguyên văn) | Câu hỏi |
|---|---|---|---|
| RISK-001 | SUPERSEDED by RISK-019 (D-022) | BUY SL: under the nearest **confirmed Structural HL below `entry_low`**, with buffer. If missing, use valid Protected HL below zone; if none, reject. SELL analogous above zone with Structural LH/Protected LH. `buffer=max(0.25*ATR14, current_spread, 2*tick_size)`. The protected pivot and stop pivot need not be identical. | Q-050 |
| RISK-002 | LOCKED | SELL rules strictly symmetric, with side-of-quote differences. | Q-051 |
| RISK-003 | LOCKED | Use **worst-case executable entry**: BUY `entry_high`, SELL `entry_low`; add configured simulated slippage and broker fees to risk/reward estimate, never estimate R from zone midpoint. | Q-060 |
| RISK-004 | LOCKED | Net R:R **must be at least 2.0**. If unavailable, reject setup; 2R is not merely decorative. | Q-066 |
| RISK-005 | LOCKED | If a meaningful confirmed historical resistance (BUY) / support (SELL) lies before a net 2R target, reject rather than truncate target below 2R or ignore obstacle. | Q-061 |
| RISK-006 | LOCKED | Default TP at net 2R; optionally extend up to 4R only when a known first opposing historical level allows at least 2.5R of net reward with a safety offset of `0.10*ATR`. Otherwise use 2R. Never target beyond a nearer obstacle. | Q-062 |
| RISK-007 | LOCKED | Use live Bid/Ask and actual current spread; default modeled slippage **1 tick per side** (configurable). Do not silently assume zero spread, fee, or slippage; where fee data is absent, mark cost model incomplete rather than claim validated net R:R. | Q-063 |
| RISK-008 | LOCKED | Reject signals when structural reference, ATR, precision, spread or quote is invalid/stale, stop lies inside/incorrect side of entry band, stop exceeds **4 ATR** distance from worst-case entry, spread exceeds **0.15 ATR**, there is a confirmed obstacle before 2R, candidate expired, or signal duplicates an already alerted setup. | Q-064 |
| RISK-009 | LOCKED | Historical resistance/support derived from **confirmed Structural swing highs/lows** in last **300 completed H1 bars** as of setup creation; require level on the opposing side of entry and not beyond evidence available then. No future pivots. | Q-065 |
| RISK-010 | LOCKED | R:R calculation must identify explicit model for entry and exit quotation side, slippage and fees. Backtest touches on bid-based OHLC must adjust BUY entry to Ask and SELL stops/targets to the correct quote basis. TP, SL and price limits must be rounded conservatively to valid `trade_tick_size`; `point` is not always `tick_size`. No execution code. | – |
| RISK-011 | LOCKED (delegation) | *(Làm rõ RISK-005, [DEC-AGENT-001](decisions/DEC-AGENT-001.md))* Cản "meaningful" = **mọi** pivot STRUCTURAL đã xác nhận trong tập RISK-009 với BUY: pivot HIGH `worst_entry < level <= TP_2R`; SELL: pivot LOW `TP_2R <= level < worst_entry`. Không thêm tiêu chí độ mạnh; pivot MINOR không tính; mức đúng tại TP_2R tính là cản. | Q-094 |
| RISK-012 | LOCKED (delegation) | *(Làm rõ RISK-006, [DEC-AGENT-001](decisions/DEC-AGENT-001.md))* `L` = mức đối diện đầu tiên vượt quá `TP_2R` trong tập RISK-009 (BUY: pivot HIGH thấp nhất `> TP_2R`; SELL đối xứng). Không có `L` → `TP = TP_2R`. `TP_ext = L − 0.10*ATR14` (BUY) / `L + 0.10*ATR14` (SELL). Net reward tại `TP_ext` ≥ 2.5R → `TP = TP_ext` nhưng không vượt `TP_4R`; ngược lại `TP = TP_2R`. Làm tròn thận trọng theo `trade_tick_size` (RISK-010). | Q-094 |
| RISK-013 | LOCKED (delegation) | *([DEC-AGENT-001](decisions/DEC-AGENT-001.md))* ATR14 trong ENTRY-003, RISK-001, RISK-006, RISK-008, RISK-012 = ATR theo **SWING-016** (SMA của 14 TR) trên **H1**, giá trị của nến H1 đã đóng gần nhất **lúc tạo setup**, đóng băng trong snapshot (ENTRY-008). Spread trong RISK-001 và RISK-008 là spread **live lúc chạm** (RISK-007). | Q-094 |
| RISK-014 | LOCKED (chủ dự án) | *(Làm rõ RISK-003/004/007, [DEC-RISK-001](decisions/DEC-RISK-001.md))* Thiếu dữ liệu phí (`fees: null`) → cost model incomplete → **loại** setup (`cost_model_incomplete`); R:R chỉ gồm spread + slippage được lưu để kiểm toán, không bao giờ là net R:R đã kiểm chứng. Khi có phí: phí = **tỷ lệ của giá mỗi phía** (vào: `entry_rate × giá vào`, ra: `exit_rate × giá thoát`), giá trị do chủ dự án nhập vào config. | – |
| RISK-015 | LOCKED (chủ dự án) | *(Làm rõ RISK-001, DEC-RISK-001)* "Nearest" = pivot Structural đã xác nhận nhãn **HL** (BUY) / **LH** (SELL) được xác nhận **muộn nhất** tới lúc đánh giá, có giá strict dưới `entry_low` (BUY) / trên `entry_high` (SELL); không giới hạn cửa sổ. Không có → Protected HL/LH còn ACTIVE nằm ngoài vùng; không có → loại. | Q-107 |
| RISK-016 | LOCKED (chủ dự án) | *(Làm rõ RISK-010, DEC-RISK-001)* Làm tròn theo `trade_tick_size` **giữ ràng buộc**: SL ra xa Entry (BUY xuống, SELL lên); `TP_2R` ra xa Entry (giữ net ≥ 2.0); `TP_ext` và trần `TP_4R` về phía Entry (không vượt cản / 4R). Kiểm tra cản và R:R trên giá **đã** làm tròn. | – |
| RISK-017 | LOCKED (chủ dự án) | *(Làm rõ ENTRY-005 "theoretical SL/TP is reached before entry", DEC-RISK-001)* Kiểm tra ở Risk khi đánh giá lần chạm, với SL/TP của plan: có nến H1 **đã đóng** sau nến tạo setup và tới nến đóng gần nhất trước lần chạm chạm SL hoặc TP theo phía thoát (BUY Bid: `low ≤ SL`, `high ≥ TP`; SELL Ask = Bid + spread nến: `high + spread ≥ SL`, `low + spread ≤ TP`; gồm bằng) → loại (`sl_tp_reached_before_entry`). Entry Engine không đổi. | – |
| RISK-018 | LOCKED (chủ dự án) | *(Làm rõ RISK-009, RISK-013 cho hợp lưu ENTRY-004, DEC-RISK-001)* "Lúc tạo setup" của vùng hợp lưu = lúc tạo **thành viên muộn nhất** (hòa → thứ tự nguồn ENTRY-004, rồi id); ATR14, cửa sổ 300 nến và cửa sổ RISK-017 lấy theo thành viên đó. | – |
| RISK-019 | LOCKED (D-022; chủ dự án xác nhận 2026-12-07) | BUY SL must be below the wick (pivot low) of the active confirmed Protected HL, using the existing buffer `max(0.25*ATR14, current_spread, 2*tick_size)`. Do not use an intervening swing/pivot for the SL. SELL is symmetric: SL must be above the wick (pivot high) of the active confirmed Protected LH, using the same buffer. If no active confirmed Protected HL/LH is available, the setup is ineligible under DOW-16. | – |


*(Đã giải quyết 2026-11-17 – Q-094, xem RISK-011…RISK-013.)* *(2026-11-19 – chủ dự án quyết định trước Prompt #13: RISK-014…RISK-018, [DEC-RISK-001](decisions/DEC-RISK-001.md).)*

**Giá trị mặc định V1.1:** các tham số số trong ENTRY-003, ENTRY-005, RISK-001, RISK-006…RISK-009, RISK-012 (0.10/0.25 ATR, 4 ATR, 0.15 ATR, 300 nến, 12 nến, 1 tick, 2R/2.5R/4R) là **giá trị mặc định V1.1** được khóa trong luật và phải đọc từ config có ghi xuất xứ (ENG-14). Chúng **chưa được chứng minh tối ưu**, không được tối ưu theo backtest (TP-06), và không được dùng để tuyên bố lợi nhuận (GEN-05).

### 7.2. Binance Futures leverage – hiển thị (LEV) — LOCKED

Nguồn: [DEC-LEV-001](decisions/DEC-LEV-001.md), yêu cầu trực tiếp của chủ dự án ngày 2026-11-17 (sau Context 03 – Prompt #06). Chỉ tính và hiển thị; **không** giao dịch (ARCH-001…008 giữ nguyên). Không thay đổi RISK-001…013 hay bất kỳ rule LOCKED nào khác.

| ID | Trạng thái | Quy tắc | Câu hỏi |
|---|---|---|---|
| LEV-001 | LOCKED | Tính và hiển thị **đòn bẩy lý thuyết** cho hợp đồng **Binance Futures XAUUSDT** kèm mỗi tín hiệu. Không tự động giao dịch trên Binance hoặc MT5, không kết nối/gửi lệnh tới Binance. | – |
| LEV-002 | LOCKED | `leverage = target_loss_usdt / (margin_usdt × abs(entry − SL) / entry)`. Mặc định `margin_usdt = 5` USDT, `target_loss_usdt = 5` USDT (đọc từ config có ghi xuất xứ – ENG-14). | Q-100 (làm tròn/giới hạn hiển thị) |
| LEV-003 | LOCKED | Entry và SL lấy từ tín hiệu chiến lược đã có (không tính lại swing/SL). Hỗ trợ LONG (BUY) và SHORT (SELL) bằng cùng công thức. | Q-099 (giá nào trong vùng Entry, phía Ask/Bid) |
| LEV-004 | LOCKED | Leverage chỉ là kết quả lý thuyết, chưa bao gồm phí, funding và trượt giá; không bảo đảm mức lỗ thực tế đúng mục tiêu. Không yêu cầu tính liquidation hoặc xây dựng Risk Management Futures phức tạp. | – |

Phân chia triển khai (DEC-LEV-001): Context 07 viết hàm tính leverage; Context 08 tích hợp vào Signal Engine; Context 09 hiển thị trên Telegram (TG-10).

Ghi chú đối chiếu (không thêm điều kiện): với mặc định margin = target_loss, công thức rút gọn thành `entry / |entry − SL|`. Leverage **không** là điều kiện lọc tín hiệu: không rule nào cho phép loại tín hiệu theo leverage. Tên hợp đồng `XAUUSDT` nằm trong config, không hardcode (GEN-02).

## 8. Telegram Signal Bot (TG)

| ID | Trạng thái | Quy tắc |
|---|---|---|
| TG-01 | LOCKED | Mục tiêu là **thông báo** cơ hội giao dịch, **không** tự động đặt lệnh. |
| TG-02 | LOCKED | Thông báo phải có: mã giao dịch, chiều (BUY/SELL), xu hướng, Entry dạng khoảng giá, Stop Loss, Take Profit. |
| TG-03 | LOCKED (sửa bởi M15-003, DEC-M15-001: tin **có** timeframe ở dòng đầu) | Thông báo **không** chứa: lý do tạo tín hiệu, trạng thái chờ giá vào vùng Entry, timeframe. |
| TG-04 | LOCKED | Dữ liệu bổ sung (lý do, timeframe, trạng thái...) được phép tồn tại trong storage, logs hoặc giao diện quản trị nội bộ. |
| TG-05 | LOCKED | Bot phải có cơ chế **chống gửi trùng** và **quản lý vòng đời tín hiệu**. Chi tiết: UNRESOLVED → Q-070, Q-071 |
| TG-06 | LOCKED | Không bao giờ gửi lệnh giao dịch thực tế tới broker (trùng GEN-04, nhắc lại vì đây là ràng buộc của bot). |
| TG-07 | SUPERSEDED by SIGNAL-003, TG-14, TG-15 ([DEC-TG-001](decisions/DEC-TG-001.md), 2026-11-21) | *(Văn bản cũ, UNRESOLVED thu hẹp 2026-11-17)* Cập nhật sau khi đã phát tín hiệu; định dạng số / làm tròn giá; nhãn xu hướng cho SELL. → Q-070, Q-072. *Đã chốt theo DEC-PACK: không gửi tin hủy/trạng thái trong V1.1 (ENTRY-005, TG-09); nhãn `UPTREND/DOWNTREND`; SL/TP/giới hạn giá làm tròn thận trọng theo `trade_tick_size` (RISK-010). Còn mở: định dạng hiển thị số trong tin.* |
| TG-08 | LOCKED (bổ sung M15-001: M15 cũng phát cảnh báo, độc lập) | H1 alone emits a candidate alert; H4 is a direction filter. This avoids H1/H4 duplicate Telegram alerts. *(DEC-PACK §4)* |
| TG-09 | LOCKED | One alert per stable setup identity; internal state/storage may include status, source, and timeframe even though message does not. *(DEC-PACK §4)* |
| TG-10 | LOCKED | Thông báo hiển thị thêm **leverage** (LEV-001…004) và **R:R** cùng Entry, SL, TP. TG-02 (các trường bắt buộc) và TG-03 (cấm lý do, trạng thái chờ, timeframe) giữ nguyên. Định dạng số / làm tròn: Q-072, Q-100. *([DEC-LEV-001](decisions/DEC-LEV-001.md))* |

### 8.1. Signal V1.1 (SIGNAL) — LOCKED (chủ dự án)

Nguồn: [DEC-SIGNAL-001](decisions/DEC-SIGNAL-001.md), chủ dự án quyết định ngày 2026-11-20 trước khi code Prompt #15. Không đổi TG-01…10, TREND-006, ENTRY-004…010.

| ID | Trạng thái | Quy tắc | Câu hỏi |
|---|---|---|---|
| SIGNAL-001 | LOCKED (chủ dự án) | *(Làm rõ TG-09)* Setup identity = `zone_id` của lần chạm đầu (một ứng viên, hoặc vùng hợp lưu theo ENTRY-004). Một quyết định / một tín hiệu cho mỗi setup identity; `signal_id` xác định từ (symbol, timeframe, `zone_id`), không phụ thuộc quote, đồng hồ máy hay tiến trình. | Q-071 |
| SIGNAL-002 | LOCKED (chủ dự án) | *(Làm rõ ENTRY-007, ENTRY-010)* Lần chạm đầu **tiêu thụ** vùng và mọi ứng viên của nó, bất kể Risk chấp nhận hay loại; không xét lại ở lần chạm sau. *(Làm rõ Q-109 (k), chủ dự án 2026-12-03: lần chạm bị Risk loại `touch_state_stale` – trạng thái đọc cũ hơn nến H1 đóng gần nhất – là trạng thái kỹ thuật, **không** tiêu thụ vùng: `BLOCKED touch_state_stale` tạm thời, không lưu.)* | Q-109 |
| SIGNAL-003 | LOCKED (chủ dự án) | *(Làm rõ TG-05, Q-070)* Mỗi tín hiệu là một sự kiện bất biến; không có tin cập nhật / hủy (nhất quán ENTRY-005, TG-09). | Q-070 |
| SIGNAL-004 | LOCKED (chủ dự án) | *(Làm rõ TREND-006, ENTRY-007, Q-075)* Không bao giờ gửi tín hiệu muộn hay hồi tố: chỉ lần chạm từ **quote live**, được xử lý trong giới hạn tuổi quote (`quote.max_age_seconds`), mới có thể gửi; chạm phát hiện khi replay nến đã đóng hoặc sau restart chỉ được ghi nhận. Giới hạn tuổi chưa chốt (`null`) → không gì gửi được (fail closed). | Q-075, Q-074 |
| SIGNAL-005 | LOCKED (chủ dự án) | *(Q-004)* Trạng thái chống trùng lưu bằng file JSON snapshot (ghi nguyên tử) + nhật ký JSONL append-only; không database. | Q-004 |
| SIGNAL-006 | LOCKED (chủ dự án) | *(Q-099, LEV-003)* Leverage của tín hiệu tính trên `worst_entry` của RiskPlan (BUY `entry_high` Ask, SELL `entry_low` Bid) và `sl_price` đã làm tròn. | Q-099 |

Mẫu thông báo (LOCKED về nội dung trường; định dạng số chưa chốt). *Từ DEC-LEV-001 (TG-10): thêm hai dòng Leverage và R:R – xem mẫu bổ sung dưới mẫu gốc; mẫu gốc giữ để lưu vết.*

```text
XAUUSD — BUY
Xu hướng: UPTREND
Entry: 3000 - 3002
SL: 2996
TP: 3014
```

Mẫu bổ sung theo TG-10 (nhãn, thứ tự dòng và định dạng số là minh họa – chưa chốt, Q-072/Q-100; giá trị trong ví dụ chưa tính chi phí; *mẫu hiện hành: §8.2*):

```text
XAUUSD — BUY
Xu hướng: UPTREND
Entry: 3000 - 3002
SL: 2996
TP: 3014
R:R: {rr}
Leverage (Binance XAUUSDT): {leverage}x
```

### 8.2. Telegram V1.1 – giao nhận và hiển thị (TG) — LOCKED (chủ dự án)

Nguồn: [DEC-TG-001](decisions/DEC-TG-001.md), chủ dự án quyết định ngày 2026-11-21 trước khi code tầng gửi (Context 09 – Prompt #17). Không đổi TG-01…06, TG-08…10, SIGNAL-001…006. TG-03 giữ nguyên: tin **không** có phương pháp Entry, nguồn, timeframe, trạng thái.

| ID | Trạng thái | Quy tắc | Câu hỏi |
|---|---|---|---|
| TG-11 | LOCKED (chủ dự án) | *(Làm rõ TG-05)* Giao nhận **at-least-once trong hạn gửi**: một quyết định `READY` chỉ được gửi khi `now − processed_at ≤ telegram.delivery.max_delay_seconds` (gồm bằng); quá hạn → trạng thái `EXPIRED`, chỉ lưu, không gửi. Hạn gửi chưa chốt (`null`) → không gửi gì (fail closed). Đã có bản ghi giao nhận thành công (Telegram trả `message_id`) cho (tín hiệu, loại tin, đích) → không gửi lại. Crash giữa lúc Telegram nhận và lúc ghi trạng thái có thể gây gửi trùng – chấp nhận; không tuyên bố exactly-once. | Q-077, Q-110 |
| TG-12 | LOCKED (chủ dự án) | Gửi bằng Bot API `sendMessage` qua HTTPS với thư viện chuẩn Python. Token trong `.env` (`TELEGRAM_BOT_TOKEN`), danh sách đích trong `.env` (`TELEGRAM_CHAT_IDS`, phân tách bằng dấu phẩy); mỗi đích theo dõi giao nhận độc lập. Đích chỉ từ cấu hình tin cậy, không bao giờ từ tín hiệu/dữ liệu thị trường. Chỉ gửi đi (không nhận lệnh). | Q-073 |
| TG-13 | LOCKED (chủ dự án) | *(Làm rõ TG-03)* Ngoài các trường TG-02/TG-10, tin có đúng ba dòng phụ: `ID: <signal_id>`, `Time: <giờ chạm, YYYY-MM-DD HH:MM> UTC`, câu cảnh báo "Tín hiệu tham khảo — không tự đặt lệnh." | – |
| TG-14 | LOCKED (chủ dự án) | Giá hiển thị với số chữ số thập phân của `trade_tick_size`. SL/TP (đã làm tròn theo RISK-016) hiển thị nguyên giá trị; dải Entry làm tròn **khi hiển thị** theo hướng mở rộng ra ngoài (`entry_low` xuống, `entry_high` lên). Logic chạm/R:R/leverage không đổi. | Q-072, Q-111 |
| TG-15 | LOCKED (chủ dự án) | Leverage hiển thị = `leverage_theoretical` làm tròn **xuống** số nguyên (`52x`); < 1 → `N/A`; không áp mức tối đa của sàn. R:R hiển thị = `rr_net` của RiskPlan, 2 chữ số thập phân, làm tròn xuống. | Q-100 |
| TG-16 | LOCKED (chủ dự án) | Giá trong tin là giá của nguồn dữ liệu tín hiệu, **không quy đổi**; dòng leverage ghi hợp đồng tham chiếu ("Leverage (<sàn> <hợp đồng>, tham khảo)"); câu cảnh báo thêm "Giá theo nguồn dữ liệu <nguồn>, có thể lệch giá sàn giao dịch."; tên nguồn/sàn lấy từ config (GEN-02). | Q-105 |
| TG-17 | LOCKED (chủ dự án) | Retry: tối đa **3** lần thử mỗi đích (kể cả lần có kết quả không rõ); sau lần thứ n chờ `5 s × 2^(n−1)`, hoặc `retry_after` của Telegram nếu lớn hơn; luôn trong hạn gửi TG-11; lỗi cấu hình/quyền/nội dung (400/401/403/404 và 4xx khác) không retry. | – |

Mẫu thông báo hiện hành (TG-02, TG-03, TG-10, TG-13…TG-16; văn bản thuần, không Markdown/HTML – D-020; giá trị lấy từ fixture offline, **không** phải giá live; dòng đầu theo M15-003):

```text
XAUUSD | H1 | BUY
Xu hướng: UPTREND
Entry: 97.57 - 98.40
SL: 96.52
TP: 104.60
R:R: 3.25
Leverage (Binance XAUUSDT, tham khảo): 52x
ID: sig_964577aec85f070fb3187b64
Time: 2026-01-14 07:05 UTC
Tín hiệu tham khảo — không tự đặt lệnh. Giá theo nguồn dữ liệu MT5, có thể lệch giá sàn giao dịch.
```

### 8.4. Khung M15 độc lập (M15) — LOCKED (chủ dự án)

Nguồn: [DEC-M15-001](decisions/DEC-M15-001.md), chủ dự án quyết định ngày 2026-12-05 (đóng Q-113). Luồng H1/H4 không đổi. M15 dùng nguyên các rule V1.1 (Swing, Dow, Trendline, Entry, Risk, Signal, Telegram) trên nến M15 đã đóng.

| ID | Trạng thái | Quy tắc | Câu hỏi |
|---|---|---|---|
| M15-001 | LOCKED (chủ dự án) | M15 là khung thực thi thứ hai, **độc lập**, không có bộ lọc khung lớn. Trạng thái H1/H4 không duyệt và không loại tín hiệu M15. Swing/Dow/Protected HL-LH/Trendline/Entry/SL-TP/vòng đời/chống trùng của M15 là riêng. Bộ lọc hướng của M15 là chính Dow M15, nên ENTRY-006 với M15 chỉ còn TREND-005. | Q-113 (a) |
| M15-002 | LOCKED (chủ dự án) | Tham số đếm nến giữ nguyên **số nến** trên M15: hết hạn Entry 12 nến, Risk 300 nến, warm-up 250 nến, ATR14. `max_unexpected_gap_hours` giữ đơn vị giờ, không quy đổi. | Q-113 (b) |
| M15-003 | LOCKED (chủ dự án) | Sửa TG-03: dòng đầu tin là `SYMBOL \| TF \| SIDE` (vd. `BTCUSDT \| M15 \| BUY`) cho mọi khung. Tin vẫn không có lý do, phương pháp, trạng thái chờ. | Q-113 (c) |
| M15-004 | LOCKED (chủ dự án) | Chống trùng theo symbol + timeframe + định danh setup: setup M15 và setup H1 cùng chạm là hai tín hiệu. | Q-113 (d) |
| M15-005 | LOCKED (chủ dự án) | Chưa yêu cầu backtest M15 trước khi bật báo; GEN-05 vẫn áp dụng (không kết luận lợi nhuận). | Q-113 (e) |

### 8.5. Trendline Strategy V2 cho M15 (TL2) — LOCKED (chủ dự án), diễn giải PROPOSED

Nguồn: [DEC-STRAT-002](decisions/DEC-STRAT-002.md) (Prompt 21, Prompt 22, trả lời của chủ dự án ngày 2026-12-05, đóng Q-114). **Chỉ áp dụng cho khung M15.**

Với M15, các rule sau được thay bằng TL2: SWING-001…023, DOW-11…22, TREND-001…011, ENTRY-001…013. Với H1/H4, những rule đó vẫn LOCKED và văn bản không đổi.

RISK, LEV, SIGNAL, TG, M15-001…004 giữ nguyên (cách ánh xạ: TL2-020). Các diễn giải của agent nằm trong DEC-STRAT-002 §9, trạng thái PROPOSED (Q-115). Từ [DEC-STRAT-006](decisions/DEC-STRAT-006.md) (2026-12-06) M15 dùng lại nguyên bản TL2-001…020 với RISK-004…006/011/012 (R:R 1:2). TL2-021…024 ([DEC-STRAT-003](decisions/DEC-STRAT-003.md)) và TL2-025…028 ([DEC-STRAT-004](decisions/DEC-STRAT-004.md)) đã bị rút lại. Hướng dẫn: [trendline_strategy.md](trendline_strategy.md).

| ID | Quy tắc |
|---|---|
| TL2-001 | Body High = max(O, C), Body Low = min(O, C). Không dùng ATR, không dùng râu để tìm swing. |
| TL2-002 | Swing 3 nến: thân nến giữa cao (thấp) hơn **hẳn** hai nến bên cạnh, so strict ở độ chính xác tick. Thân bằng nhau → không có swing. |
| TL2-003 | Swing được xác nhận khi nến bên phải đóng. Nến cuối không bao giờ là swing. Swing lưu cả giá thân và giá râu. |
| TL2-004 | Dãy swing xen kẽ đỉnh/đáy. Hai swing cùng loại liên tiếp: giữ swing cực trị hơn, bằng nhau thì giữ swing sau. **→ SUPERSEDED bởi TL2-021…023 (DEC-STRAT-003, 2026-12-06), hiệu lực lại từ DEC-STRAT-005 (2026-12-06).** |
| TL2-005 | Nhãn HH/HL/LH/LL so với swing cùng loại liền trước. UP = HH + HL, DOWN = LH + LL, còn lại NEUTRAL. Không có TRANSITION. **→ Sửa bởi TL2-024 (DEC-STRAT-003), văn bản gốc hiệu lực lại từ DEC-STRAT-005.** |
| TL2-006 | Protected HL = đáy dẫn tới HH mới nhất. Protected LH = đỉnh dẫn tới LL mới nhất. **→ Sửa bởi TL2-024 (DEC-STRAT-003), văn bản gốc hiệu lực lại từ DEC-STRAT-005.** |
| TL2-007 | Dow bị phá chỉ theo giá đóng cửa: UP khi Close < Protected_HL × (1 − p), DOWN khi Close > Protected_LH × (1 + p). p = `trendline_strategy.dow_break_pct` = 0,001, cấu hình được. |
| TL2-008 | Dow bị phá → NEUTRAL, không bao giờ nhảy thẳng sang chiều ngược. Trend mới cần cấu trúc xác nhận sau nến phá. |
| TL2-009 | A-B-C-D: bull A (đáy) < C (đáy), B là đỉnh ở giữa. D = nến đầu tiên đóng cửa trên thân B → đường A-C. Bear đối xứng. **→ Sửa bởi TL2-023 (DEC-STRAT-003), văn bản gốc hiệu lực lại từ DEC-STRAT-005.** |
| TL2-010 | Đường đi qua thân A và thân C, trên trục chỉ số nến thực, kéo dài về phía trước. Realtime dùng x lẻ trong nến đang hình thành. |
| TL2-011 | Đường mới cùng chiều thay đường cũ (SUPERSEDED). Mỗi cặp (A, C) chỉ tạo đường một lần. |
| TL2-012 | Trạng thái đường: ACTIVE / WEAKENED / INVALIDATED / SUPERSEDED. INVALIDATED và SUPERSEDED là trạng thái cuối. Mỗi đường lưu id, chiều, A/B/C/D, phương trình, thời điểm tạo, trạng thái, lịch sử, thời điểm và lý do vô hiệu. |
| TL2-013 | WEAKENED: một nến đã đóng có toàn bộ thân nằm bên kia đường. Râu xuyên qua không tính. Dừng Entry, Dow không đổi. |
| TL2-014 | INVALIDATED: Dow bị phá (TL2-007), xử lý trước WEAKENED trên cùng nến. Đường cũng INVALIDATED khi Dow chuyển hẳn sang chiều ngược. |
| TL2-015 | Dựng lại sau WEAKENED: đường từ C tới HL (LH) mới, khi giá phá đỉnh (đáy). Dựng lại sau INVALIDATED: cần A-B-C-D đầy đủ. |
| TL2-016 | Entry chỉ khi Dow cùng chiều đường **và** đường ACTIVE. Không sinh đường ngược chiều Dow. |
| TL2-017 | Thứ tự mỗi nến: phá Dow → swing / Dow / Protected → đường hiện có → đường mới → arming. |
| TL2-018 | Không repaint, không nhìn trước. Trạng thái lưu ở `trendlines.json`. Lịch sử bị đổi → phân tích bị chặn. |
| TL2-019 | Dải h = max(0,10 × ATR14, 2 × spread, 2 × tick), cố định lúc arming. BUY chạm khi Ask realtime ≤ L + h (xuyên qua vẫn tính); SELL chạm khi Bid ≥ L − h. Một tín hiệu mỗi lần arming. Reset = nến đã đóng, mở cửa từ lúc chạm trở đi, có toàn bộ thân ngoài dải về phía giao dịch. |
| TL2-020 | Risk giữ nguyên code. Pivot Structural = swing của dãy, dùng giá râu. Protected dự phòng = TL2-006. Setup creation = lúc arming. |
| TL2-021 | **WITHDRAWN (DEC-STRAT-005, 2026-12-06).** *(DEC-STRAT-003)* Cấu trúc chỉ gồm pivot **đã xác nhận**. Từ pivot xác nhận gần nhất Z: E = swing thân ngược loại cực trị nhất sau Z; R = swing thân cùng loại Z cực trị nhất sau E. Swing 3 nến chỉ là ứng viên. |
| TL2-022 | **WITHDRAWN (DEC-STRAT-005, 2026-12-06).** *(DEC-STRAT-003)* Pullback chỉ tính khi \|E − R\| ≥ **0,382** × \|E − Z\| (giá thân, `trendline_strategy.pullback_min_ratio`, LOCKED). Nông hơn → không tính là hồi, E gộp vào sóng đẩy, Z giữ nguyên ("HL cũ vẫn ở A"). |
| TL2-023 | **WITHDRAWN (DEC-STRAT-005, 2026-12-06).** *(DEC-STRAT-003)* Nến **đóng cửa vượt thân** E (strict theo tick) xác nhận E (HH) + R (HL) khi R ở trên Z, pullback đạt TL2-022 và E vượt đỉnh đã xác nhận trước. Nến đó là D: đường A-C với A = Z, B = E, C = R (bear đối xứng). |
| TL2-024 | **WITHDRAWN (DEC-STRAT-005, 2026-12-06).** *(DEC-STRAT-003)* Nhãn, trạng thái Dow và Protected chỉ dùng pivot đã xác nhận: UP = đỉnh xác nhận cuối HH + đáy xác nhận cuối HL; Protected HL = HL xác nhận gần nhất. Đáy đầu tiên của trend được xác nhận khi Close vượt đỉnh xác nhận ngay trước nó. |
| TL2-025 | **WITHDRAWN (DEC-STRAT-006, 2026-12-06).** *(DEC-STRAT-004)* M15: plan VALID chỉ khi R:R net tại TP ≥ **3,0** (thay ngưỡng 2,0 của RISK-004 cho M15). |
| TL2-026 | **WITHDRAWN (DEC-STRAT-006, 2026-12-06).** *(DEC-STRAT-004)* M15: vùng TP (BUY) = đỉnh đã xác nhận gần nhất có **thân cao hơn hẳn** thân cao nhất từ pivot SL tới lúc chạm (không TP ở HH cũ), trong tập RISK-009 lúc arming; không có → TL2-028. SELL đối xứng. RISK-005/011 không áp dụng cho M15. |
| TL2-027 | **WITHDRAWN (DEC-STRAT-006, 2026-12-06).** *(DEC-STRAT-004)* M15: TP = thân vùng − 0,10 × ATR14 (BUY) / + 0,10 × ATR14 (SELL), làm tròn về phía entry (thay RISK-006/012 cho M15). |
| TL2-028 | **WITHDRAWN (DEC-STRAT-006, 2026-12-06).** *(DEC-STRAT-004, chủ dự án chọn cách 1)* M15: TP tối đa **net 4R**. TP vùng xa hơn 4R → TP = net 4R; không có vùng → TP = net 4R. |

### 8.6. Trendline V1 cho khung M30 (TLV1) — LOCKED (chủ dự án), diễn giải PROPOSED

Quyết định: [DEC-STRAT-008](decisions/DEC-STRAT-008.md) (2026-12-06). Chủ dự án chấp nhận 4 khuyến nghị: chế độ M30 riêng, BTCUSDT + ETHUSDT, không giới hạn lệnh mở, Risk đúng V1 kèm kiểm tra an toàn. Đặc tả là bản Trendline V1 đã đóng băng ở [DEC-STRAT-007](decisions/DEC-STRAT-007.md). Chỉ áp dụng cho khung M30; TL2 M15 (§8.5) và H1/H4 V1.1 giữ nguyên. Diễn giải của agent: DEC-STRAT-008 §4, trạng thái PROPOSED (Q-120). Hướng dẫn: [trendline_v1.md](trendline_v1.md).

| ID | Luật |
|---|---|
| TLV1-001 | Khung thực thi M30: nến 30m Binance USDⓈ-M, chỉ dùng nến đã đóng. |
| TLV1-002 | Cấu trúc = TL2-001…019 nguyên bản trên nến M30, kể cả dải chạm và chạm realtime. |
| TLV1-003 | Dow H1 (thuật toán TL2, nến H1 dựng từ hai nến M30 đã đóng) đọc tại giờ đóng của nến M30 trạng thái, phải cùng chiều lệnh. |
| TLV1-004 | ATR14 của nến trạng thái ≥ trung vị ATR14 của 30 ngày kết thúc ở nến đó. Có dưới 10 ngày ATR14 thì không vào lệnh. |
| TLV1-005 | SL = giá vào xấu nhất ∓ 2,5 × ATR14 lúc arming, làm tròn ra xa giá vào. Không dùng pivot. Giới hạn 4 ATR giữ nguyên. |
| TLV1-006 | TP = giá cho đúng net 4R theo phí + trượt giá của `risk`, làm tròn ra xa giá vào (R:R net ≥ 4,0). Thiếu phí thì loại. |
| TLV1-007 | Không giới hạn số lệnh mở; mỗi lần chạm đầu của một arming là một tín hiệu. |
| TLV1-008 | Với M30 không áp dụng RISK-001/004/005/006/009/011/012/015/017. Giữ RISK-003/007/008/010/013/014/016, SIGNAL, TG, LEV, BT. |
| TLV1-009 | Lần chạm bị lọc (Dow H1, biến động) vẫn được quyết định REJECTED và tiêu thụ lần arming. |
| TLV1-010 | Mã của chế độ M30 = `trendline_v1.symbols`, chạy trong một tiến trình. Ban đầu BTCUSDT, ETHUSDT; từ 2026-12-06 (chủ dự án): BTCUSDT, SOLUSDT; từ 2026-12-07 (chủ dự án): **BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT**. |

### 8.7. Sweep_Liquidity_v1 cho khung H4 (SLV1) — LOCKED (chủ dự án)

Quyết định: [DEC-STRAT-009](decisions/DEC-STRAT-009.md) (2026-12-08). Chủ dự án chốt trực tiếp phiên bản `N60_v0_RR4.0` với tên gọi **`Sweep_Liquidity_v1`** và yêu cầu triển khai bot signal-only chuyên nhóm Top Coin khung `H4`. Không thay đổi bất kỳ luật nào của H1/H4 V1.1, M15 TL2 (§8.5) hay M30 Trendline V1 (§8.6). Tài liệu nghiên cứu: [LIQUIDITY_SWEEP_RESEARCH.md](LIQUIDITY_SWEEP_RESEARCH.md).

| ID | Luật |
|---|---|
| SLV1-001 | Khung thực thi H4: nến `4h` Binance USDⓈ-M (UTC `00/04/08/12/16/20`), chỉ dùng nến đã đóng, nguồn public read-only có `BinanceIpGuard`. |
| SLV1-002 | Thanh khoản 10 ngày: mức đỉnh/đáy thanh khoản tại nến `i` là `max(high[i-60..i-1])` và `min(low[i-60..i-1])`. Warm-up tối thiểu 205 nến đóng H4 (`EMA200` + `ATR14`). |
| SLV1-003 | Quét râu & Cụm Reclaim (`cluster_window = 3` nến H4): BUY khi giá đâm dưới `prev_lo`, cập nhật đáy sâu hơn trong cửa sổ, xác nhận khi có nến đóng strict trên cả `sweep_level` và `extreme_body_edge` với thân tăng (`close > open`). SELL đối xứng. |
| SLV1-004 | Lọc bất đối xứng: BUY cho phép mọi trạng thái; SELL chỉ cho phép khi `close < EMA200` tại nến đóng xác nhận. |
| SLV1-005 | SL thô = `extreme_wick ∓ max(0,15 × ATR14, 2 × tick)`. Khoảng cách SL từ giá vào kẹp trong `[0,5 × ATR14, 5,0% × entry]`, làm tròn ra xa giá vào theo `tick_size` (`RISK-016`). |
| SLV1-006 | TP cố định (Set-and-Forget): giá cho đúng `net 4,0R` theo phí + trượt giá của `risk`, làm tròn ra xa giá vào (`RISK-016`). Thiếu phí hoặc `tp <= 0` → loại fail-closed (`RISK-014`). |
| SLV1-007 | Không chồng lệnh trên cùng mã: mỗi mã tối đa 1 tín hiệu đang mở cho tới khi tín hiệu trước kết thúc (chạm SL/TP trong backtest hoặc quản lý trạng thái bền trên store ở live). |
| SLV1-008 | Signal-only (`ARCH-001…008`): không đặt lệnh broker; xuất tin Telegram theo mẫu icon gọn (`#SYMBOL`, chiều, Entry, SL, TP, R:R, Đòn bẩy `LEV-002`); chỉ gửi khi có `--send` **và** `telegram.enabled: true`. |
| SLV1-009 | Định danh tất định `sig_` theo `(symbol, H4, confirm_close_time, side)`, lưu bền nguyên tử tại `data/signals/sweep_v1/`; live chỉ gửi nến H4 vừa đóng trong `max_signal_age_seconds` (mặc định `900 s`), không gửi hồi tố (`SIGNAL-004`). |
| SLV1-010 | Danh sách 10 Top Coin mặc định (`sweep_liquidity_v1.symbols`): `BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT, ADAUSDT, AVAXUSDT, DOGEUSDT, LINKUSDT, LTCUSDT`. |

### 8.3. Backtest V1.1 (BT) — LOCKED (chủ dự án)

Nguồn: [DEC-BT-001](decisions/DEC-BT-001.md), chủ dự án quyết định ngày 2026-11-25 trước khi code Prompt #19 (đóng phần còn mở của Q-080). Chỉ mô phỏng (ARCH-007); không tối ưu theo kết quả (TP-06); không kết luận lợi nhuận (GEN-05).

| ID | Trạng thái | Nội dung |
|---|---|---|
| BT-001 | LOCKED (chủ dự án) | Giá khớp mô phỏng = `RiskPlan.worst_entry` (BUY `entry_high` Ask, SELL `entry_low` Bid) + trượt giá và phí theo `CostModel` của plan. |
| BT-002 | LOCKED (chủ dự án) | Nến chạm cả SL và TP → SL. Nến vào lệnh: SL tính nếu chạm, TP không tính. So sánh gồm bằng theo tick; BUY thoát theo Bid, SELL theo Ask = Bid + spread nến (như RISK-017); cờ `intrabar_ambiguous`. |
| BT-003 | LOCKED (chủ dự án) | Nến mở vượt SL → thoát tại giá mở (phía giá thoát); mở vượt TP → thoát tại TP. |
| BT-004 | LOCKED (chủ dự án) | Mỗi lần chạm đầu có plan VALID là một lệnh mô phỏng độc lập (cho phép chồng nhau); báo cáo số lệnh mở đồng thời tối đa. |
| BT-005 | LOCKED (chủ dự án) | Lệnh còn mở khi hết dữ liệu: `OPEN`, loại khỏi chỉ số. |
| BT-006 | LOCKED (chủ dự án) | IS/OOS theo thời gian: 70 % nến H1 phân tích đầu là IS, 30 % cuối là OOS; lệnh thuộc đoạn của nến vào lệnh; OOS không dùng để đổi tham số (ENG-34). |
| BT-007 | LOCKED (chủ dự án) | Chỉ số theo R net, USDT = R × `futures_leverage.target_loss_usdt`, và giá/đơn vị: Win Rate, Net PnL, Profit Factor, Expectancy, Max Drawdown (theo thời điểm thoát), R:R thực tế. |
| BT-008 | LOCKED (chủ dự án) | Không ngưỡng chấp nhận: chỉ báo cáo, không PASS/FAIL. |

## 9. Quy trình thay đổi quy tắc

1. Xác định rule ID bị ảnh hưởng (hoặc đề xuất ID mới).
2. Ghi đề xuất vào [DECISIONS.md](DECISIONS.md) với trạng thái `PROPOSED`: nội dung cũ, nội dung mới, lý do, tác động lên code/test/backtest.
3. Nếu là quy tắc mới, thêm vào file này với trạng thái `PROPOSED`. **Không** sửa văn bản của quy tắc `LOCKED` khi chưa được duyệt.
4. Chờ chủ dự án phê duyệt rõ ràng (một yêu cầu kỹ thuật **không** phải là phê duyệt thay đổi chiến lược).
5. Sau khi duyệt: cập nhật quy tắc, đổi trạng thái, ghi ngày + decision ID; quy tắc cũ (nếu bị thay) chuyển `SUPERSEDED` kèm ID thay thế.
6. Cập nhật [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) (đóng câu hỏi liên quan) và [AGENT_HANDOFF.md](AGENT_HANDOFF.md).
7. Mọi thay đổi đi qua Git để có diff và lịch sử.

## 10. Lịch sử phiên bản

| Ngày | Phiên bản | Thay đổi | Decision |
|---|---|---|---|
| 2026-11-17 | V1 | Khởi tạo bộ luật từ Prompt #00 của chủ dự án. | D-001…D-005 |
| 2026-11-17 | V1 + Swing V1.0 | Thêm mục 2.1 (SWING-001…SWING-014 LOCKED); SWG-05 → SUPERSEDED. Không đổi rule Dow/Trendline/Entry/SL/TP/Telegram. | DEC-SWING-001 |
| 2026-11-17 | V1 + Swing V1.0 + ARCH | Thêm mục 1.1 (ARCH-001…ARCH-008 LOCKED, signal-only). Không đổi rule khác. | DEC-ARCH-002 |
| 2026-11-17 | **V1.1** | Thêm 3.1 (DOW-11…22), 4.1 (TREND-001…006), 5.1 (ENTRY-001…008), 7.1 (RISK-001…010), TG-08, TG-09 – LOCKED (approved by delegation). SUPERSEDED: GEN-06, DOW-07…10, TL-07, ENT-07, ENT-09, SL-01…03, SL-05, TP-05; TG-07 thu hẹp. Rule LOCKED cũ giữ nguyên văn. | DEC-PACK-DOW-TREND-RISK-2026-11-17 |
| 2026-12-05 | V1.1 + M15 | Thêm §8.4 M15-001…005 – LOCKED, quyết định trực tiếp của chủ dự án (Q-113): M15 độc lập không lọc khung lớn, giữ số nến, TG-03 sửa để hiện timeframe, chống trùng theo symbol + timeframe. ENTRY-006/TG-08/GEN-02 giữ văn bản, ghi chú phạm vi. | DEC-M15-001 |
| 2026-12-05 | V1.1 + M15 TL2 | Thêm §8.5 TL2-001…020 cho M15 – LOCKED (chủ dự án, Prompt 21/22, Q-114); diễn giải agent PROPOSED (Q-115). Với M15, SWING/DOW-11…22/TREND/ENTRY V1.1 được thay; với H1/H4 giữ nguyên văn. RISK/LEV/SIGNAL/TG không đổi. | DEC-STRAT-002 |
| 2026-12-06 | V1.1 + M15 TL2.1 | Thêm TL2-021…024 – LOCKED (chủ dự án): cấu trúc đã xác nhận, pullback ≥ 0,382, HL chỉ có khi đóng cửa vượt thân đỉnh, Dow/Protected theo pivot đã xác nhận. TL2-004 SUPERSEDED; TL2-005/006/009 được sửa phạm vi (văn bản cũ giữ nguyên). Diễn giải agent PROPOSED (Q-116). | DEC-STRAT-003 |
| 2026-12-06 | V1.1 + M15 TL2 (1.0) | TL2-025…028 WITHDRAWN (chủ dự án: "quay lại bản trendline RR 1:2"). M15 về nguyên bản DEC-STRAT-002 (`885399b`), RISK-004…006/011/012 áp dụng lại. Q-117 đóng. | DEC-STRAT-006 |
| 2026-12-06 | V1.1 + M15 TL2.3 | TL2-021…024 WITHDRAWN (chủ dự án: "quay lại bản winrate 32 % và theo luật RR mới"). TL2-004 và văn bản gốc của TL2-005/006/009 hiệu lực lại; TL2-025…028 giữ nguyên. Q-116 đóng. | DEC-STRAT-005 |
| 2026-12-06 | V1.1 + M15 TL2.2 | Thêm TL2-025…028 – LOCKED (chủ dự án): M15 R:R net ≥ 3, TP tại đỉnh/đáy cũ đã xác nhận gần nhất vượt đỉnh sóng (thân − 0,10 ATR), tối đa 4R, không có vùng → 4R; RISK-004 (2,0), RISK-005/006/011/012 không áp dụng cho M15. Diễn giải agent PROPOSED (Q-117). | DEC-STRAT-004 |
| 2026-12-06 | V1.1 + M30 Trendline V1 | Thêm §8.6 TLV1-001…010 – LOCKED (chủ dự án chấp nhận 4 khuyến nghị triển khai; đặc tả = Trendline V1 đóng băng DEC-STRAT-007). Chỉ áp dụng cho khung M30 mới; M15 TL2 và H1/H4 không đổi. Diễn giải agent PROPOSED (Q-120). Q-118 đóng. | DEC-STRAT-008 |
| 2026-11-17 | V1.1 + Swing bổ sung | Thêm mục 2.2 (SWING-015…SWING-020 LOCKED), giải quyết SWING-OPEN-01…05. Không đổi rule khác. | DEC-SWING-002 |
| 2026-11-17 | V1.1 + delegation | Thêm SWING-021…023 (2.3), TREND-007, RISK-011…013 – LOCKED by delegation; ghi chú giá trị mặc định V1.1. | DEC-AGENT-001 |
| 2026-11-17 | V1.1 + LEV | Thêm 7.2 (LEV-001…004) và TG-10 – LOCKED (yêu cầu chủ dự án): đòn bẩy lý thuyết Binance Futures XAUUSDT, hiển thị cùng R:R trong tin. Không đổi rule LOCKED khác; TG-02/TG-03 giữ nguyên văn. | DEC-LEV-001 |
| 2026-11-17 | V1.1 + Trendline | Thêm TREND-008…TREND-011 (4.1) – LOCKED, quyết định trực tiếp của chủ dự án trước Prompt #09: anchor_2 theo nhãn HL/LH, đường chỉ ACTIVE nếu Dow cùng chiều lúc hình thành, phá strict theo tick, dải chạm = `h` ENTRY-003. Không đổi rule khác. | DEC-TREND-001 |
| 2026-11-20 | V1.1 + Signal (Prompt #15) | Thêm §8.1 SIGNAL-001…006 – LOCKED, quyết định trực tiếp của chủ dự án trước khi code Prompt #15: định danh = `zone_id`, lần chạm đầu tiêu thụ vùng, một sự kiện bất biến, không gửi muộn/hồi tố (chỉ quote live trong giới hạn tuổi), JSON + JSONL, leverage trên giá vào bất lợi nhất. Q-074 (ngưỡng tuổi) giữ `null`. Không đổi rule khác. | DEC-SIGNAL-001 |
| 2026-11-21 | V1.1 + Telegram (Prompt #17) | Thêm §8.2 TG-11…TG-17 – LOCKED, quyết định trực tiếp của chủ dự án trước khi code tầng gửi: at-least-once trong hạn gửi (`null` → không gửi), Bot API stdlib + danh sách chat trong `.env`, ba dòng phụ ID/giờ/cảnh báo, giá theo tick + dải Entry mở rộng khi hiển thị, leverage nguyên làm tròn xuống, R:R net 2 chữ số xuống, giá nguồn không quy đổi, retry 3 lần 5 s × 2^n. TG-07 → SUPERSEDED. Không đổi rule khác. | DEC-TG-001 |
| 2026-11-25 | V1.1 + Backtest (Prompt #19) | Thêm §8.3 BT-001…BT-008 – LOCKED, quyết định trực tiếp của chủ dự án trước khi code Backtest (Q-080): khớp tại worst_entry, SL trước khi cùng nến, TP không tính trên nến vào, gap thoát tại giá mở (SL) / TP, mọi tín hiệu là lệnh độc lập, lệnh mở loại khỏi chỉ số, IS/OOS 70/30, R + USDT, không ngưỡng. Không đổi rule khác. | DEC-BT-001 |
| 2026-11-19 | V1.1 + Risk (Prompt #13) | Thêm RISK-014…RISK-018 (7.1) – LOCKED, quyết định trực tiếp của chủ dự án trước khi code Prompt #13: phí null → loại (phí theo tỷ lệ giá mỗi phía), pivot SL = HL/LH xác nhận muộn nhất ngoài vùng, làm tròn giữ ràng buộc, ENTRY-005 SL/TP chạm trước kiểm tra ở Risk, mốc hợp lưu = thành viên tạo muộn nhất. Không đổi rule khác. | DEC-RISK-001 |
| 2026-11-19 | V1.1 + Entry (Prompt #12) | ENTRY-011 → SUPERSEDED; thêm ENTRY-013 (khóa trendline/retest gồm leg) – LOCKED, quyết định của chủ dự án (Q-104). Không đổi rule khác. | DEC-ENTRY-002 |
| 2026-11-18 | V1.1 + Entry | Thêm ENTRY-009…ENTRY-012 (5.1) – LOCKED, quyết định trực tiếp của chủ dự án trước Prompt #11: spread của `h` = spread nến H1 đã đóng, chạm = quote nằm trong vùng (gồm biên), một ứng viên mỗi tham chiếu (không tạo lại), retest = HL/LH gần nhất và leg = `latest_impulse`. Không đổi rule khác. | DEC-ENTRY-001 |
| 2026-12-07 | V1.1 + Dow protected pivots / SL | DOW-11/12/13 → SUPERSEDED; DOW-23 – LOCKED: chỉ ứng viên LOW/HIGH đầu tiên sau HH/LL được theo dõi, các pivot Structural trung gian không nhận nhãn Dow. DOW-23 đối xứng trong UP, DOWN và đảo chiều. RISK-001 → SUPERSEDED; RISK-019 – LOCKED: SL dưới râu Protected HL / trên râu Protected LH, không dùng pivot giữa sóng. Đóng Q-121/Q-122. | D-021, D-022 |
| 2026-12-07 | V1.1 + Dow-aligned Trendline anchors | Thêm TREND-012 – LOCKED: nối các Protected HL/LH Dow liên tiếp qua HH/LL xác nhận; bỏ qua pivot Structural không có nhãn Dow; đường ACTIVE mới thay và lưu trữ đường cũ. Đóng Q-123. | D-023 |
| 2026-12-08 | V1.1 + Sweep_Liquidity_v1 (H4) | Thêm §8.7 SLV1-001…SLV1-010 – LOCKED (chủ dự án chốt `N60_v0_RR4.0` → `Sweep_Liquidity_v1` cho 10 Top Coin khung H4, Set-and-Forget net 4R). Không đổi các rule H1/H4 V1.1, M15 TL2, M30 TLV1. | DEC-STRAT-009 |
