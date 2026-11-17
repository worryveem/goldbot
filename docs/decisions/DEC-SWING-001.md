# DEC-SWING-001 — Swing Detection V1.0

- **Ngày phê duyệt:** 2026-11-17
- **Dự án:** Gold Trading Signal Bot
- **Người phê duyệt:** Chủ dự án (qua hội thoại)
- **Trạng thái quyết định:** APPROVED — LOCKED PRINCIPLES
- **Trạng thái sẵn sàng triển khai:** PARTIAL — còn các chi tiết UNRESOLVED bên dưới
- **Phạm vi:** Swing Detection Engine, XAUUSD H1/H4 ban đầu; thiết kế mở rộng symbol/timeframe
- **Nguồn sự thật khi tích hợp:** `docs/STRATEGY_RULES.md` (được cập nhật theo quyết định này)

## 1. Các quy tắc LOCKED

| Rule ID | Quy tắc đã phê duyệt |
|---|---|
| SWING-001 | Thuật toán swing là ZigZag theo ATR(14), không dùng Fractal N-nến làm thuật toán chính. |
| SWING-002 | ATR phải tương thích với chỉ báo `iATR(symbol, timeframe, 14)` tích hợp của MetaTrader 5. Python phải đối chiếu với kết quả MT5 trước khi được coi là tương đương. Không mặc nhiên thay bằng Wilder RMA/SMMA. |
| SWING-003 | Có hai cấp ZigZag chạy **độc lập** trên cùng OHLC đóng nến: MINOR với `k=1.5`; STRUCTURAL với `k=3.0`. |
| SWING-004 | Cực trị ứng viên sử dụng High/Low thực tế, bao gồm râu nến; không lấy Close làm giá pivot. |
| SWING-005 | Swing High được xác nhận khi Close đảo chiều giảm đủ `k * ATR_at_pivot`; Swing Low được xác nhận khi Close đảo chiều tăng đủ `k * ATR_at_pivot`, với các trường hợp nến mơ hồ xử lý theo SWING-010. |
| SWING-006 | Trong từng cấp, các pivot đã xác nhận phải xen kẽ HIGH và LOW; không phát sinh hai pivot HIGH liên tiếp hay hai LOW liên tiếp. |
| SWING-007 | ATR dùng cho ngưỡng xác nhận được đóng băng tại nến tạo cực trị ứng viên. Nếu cực trị ứng viên được cập nhật trước khi xác nhận, cập nhật cả ATR tham chiếu tương ứng. |
| SWING-008 | Pivot chưa xác nhận được phép cập nhật cực trị; pivot đã xác nhận bất biến (giá, loại, mốc pivot, mốc xác nhận), không repaint. Không sửa pivot lịch sử để phù hợp biến động tương lai. |
| SWING-009 | Equal High/Low: lưu giá cực trị thực tế; chỉ dùng dung sai `epsilon = max(2 * tick_size, 0.02 * ATR)` cho **phân loại tương quan swing**, không làm tròn/gộp giá pivot hoặc thay quy tắc cập nhật cực trị. Hai swing nằm trong epsilon không tự động trở thành HH hay LL. |
| SWING-010 | Outside bar: không suy đoán trình tự High/Low từ OHLC. Với mỗi cấp chỉ tối đa một xác nhận/chuyển trạng thái trên một nến; khi trình tự cần thiết không thể suy ra an toàn thì hoãn xác nhận để chờ nến sau. |
| SWING-011 | Không tạo nến giả để lấp khoảng trống cuối tuần/giờ nghỉ; chỉ xử lý các nến thực sự có dữ liệu, theo thứ tự thời gian. |
| SWING-012 | Lưu `pivot_time` và `confirmed_time` (tốt nhất là thời điểm đóng nến xác nhận). Pivot chỉ được phép xuất hiện trong đầu vào Dow/Entry tại hoặc sau `confirmed_time`, không được dùng sớm hơn trong lịch sử. |
| SWING-013 | STRUCTURAL Swing cung cấp pivot cho phân tích cấu trúc Dow chính, HH/HL/LH/LL và Protected Swing. MINOR chỉ phục vụ dao động phụ, nhịp hồi và vùng Entry; không trực tiếp đảo trạng thái Dow chính. |
| SWING-014 | Dùng cùng quy tắc causal trong historical batch, incremental replay và live: không sử dụng nến tương lai để xác nhận hoặc sửa pivot trong quá khứ. |

### 1.1. Công thức xác nhận

Với `candidate_high = H`, `candidate_low = L`, `ATR_at_pivot = A` và `k` theo cấp:

- High: `Close_t <= H - k*A`.
- Low:  `Close_t >= L + k*A`.

Điều kiện giá **chưa đủ** để tự động xác nhận nếu nến có sự kiện mơ hồ theo SWING-010. Quy tắc cập nhật cực trị, thứ tự xử lý và trạng thái chưa xác nhận phải bảo toàn SWING-006/008/010/012.

### 1.2. Quy tắc phân quyền và dữ liệu

- Duy trì trạng thái riêng cho `(symbol, timeframe, level)`; MINOR và STRUCTURAL không phụ thuộc chuỗi pivot của nhau.
- Mỗi pivot xác nhận tối thiểu lưu: `swing_id`, `symbol`, `timeframe`, `level`, `type`, `price`, `pivot_time`, `confirmed_time`, `atr_at_pivot`, `status`.
- Khi dữ liệu cho phép, lưu `pivot_bar_id`, `confirmation_bar_id`, phiên bản thuật toán và nguồn ATR để có thể phát lại chính xác.
- Không đồng nhất mốc hình thành pivot với mốc hệ thống biết pivot đã xác nhận.
- Chỉ các nến đã đóng được sử dụng để xác nhận dựa trên Close.

## 2. Trạng thái các câu hỏi của Vòng 1

| Câu hỏi | Quyết định | Trạng thái |
|---|---|---|
| Q-010 | ZigZag ATR(14), MINOR 1.5 / STRUCTURAL 3.0 | CLOSED/LOCKED |
| Q-013 | Xác nhận theo Close đảo chiều đủ ngưỡng | CLOSED/LOCKED |
| Q-014 | Pivot lấy High/Low | CLOSED/LOCKED |
| Q-011 | Lưu cực trị thực; epsilon chỉ để phân loại | CLOSED về nguyên tắc; cần tiêu chí chọn ATR lúc so sánh |
| Q-012 | Dùng ngưỡng đảo chiều ATR; pivot xen kẽ từng cấp | CLOSED/LOCKED |
| Q-018 | Hai cấp ZigZag độc lập; Structural dùng cho Dow chính | CLOSED/LOCKED |
| Q-015 | Outside bar: tối đa một lần chuyển trạng thái mỗi cấp mỗi nến, hoãn nếu mơ hồ | CLOSED về nguyên tắc; cần thứ tự xử lý chính xác |
| Q-016 | Không tạo nến giả cho giờ nghỉ/cuối tuần | CLOSED/LOCKED |

## 3. OPEN / UNRESOLVED — Không cho Agent tự phê duyệt

- **SWING-OPEN-01 (CRITICAL, liên kết Q-029):** Mốc khởi tạo lịch sử cố định, lượng warm-up, quy tắc tạo pivot đầu tiên và cách khôi phục trạng thái khi khởi động lại. Chưa chốt; cần bảo đảm backtest và live khởi tạo nhất quán.
- **SWING-OPEN-02 (IMPLEMENTATION GATE):** Xác minh sai lệch `iATR(14)` giữa Python và MT5, công thức làm mượt/seed, cách xử lý các nến đầu tiên chưa đủ dữ liệu, tiêu chí so khớp và phép làm tròn theo symbol. MT5 iATR là tham chiếu đã chốt; chi tiết parity phải được kiểm thử.
- **SWING-OPEN-03 (CRITICAL):** Định nghĩa state machine chính xác khi nến đồng thời tạo cực trị mới và Close vượt ngưỡng, hoặc là outside bar. Làm rõ có được xác nhận pivot vừa cập nhật ngay trên cùng nến hay luôn chờ nến kế tiếp; cách bắt đầu ứng viên phía đối diện; khi hoãn, dữ liệu nào được giữ. Bắt buộc bảo toàn SWING-010.
- **SWING-OPEN-04 (IMPORTANT):** Cách chọn ATR cho epsilon khi so sánh hai pivot thuộc hai thời điểm; xử lý giá cực trị bằng nhau tuyệt đối trên nhiều nến (giữ lần đầu hay cuối). Không thay đổi SWING-009.
- **SWING-OPEN-05 (IMPORTANT):** Quy tắc xử lý ATR bằng 0, giá không hợp lệ, timestamp trùng, nến thiếu và tính liên tục dữ liệu; cách tạm dừng/fail closed mà không tạo pivot giả.

**Không đưa các mục OPEN vào STRATEGY_RULES.md dưới trạng thái LOCKED.** Nếu các mục OPEN ảnh hưởng đến tính đúng/sai của đầu ra, chưa được kết luận Swing Engine sẵn sàng chạy live.

## 4. Các bất biến cần kiểm thử

1. Một nến Close chưa đạt ngưỡng không xác nhận pivot chỉ vì wick vượt qua ngưỡng.
2. Đạt ngưỡng bằng Close có thể xác nhận **khi không mâu thuẫn** quy tắc outside-bar/thứ tự xử lý.
3. Ứng viên chưa xác nhận cập nhật được giá và ATR tham chiếu khi xuất hiện cực trị mới; pivot đã xác nhận không thay đổi.
4. Hai cấp xử lý độc lập, chỉ dùng nến có sẵn tính đến thời điểm hiện tại.
5. Trong một cấp, confirmed pivots HIGH/LOW xen kẽ và không có hơn một chuyển trạng thái trên một nến.
6. `confirmed_time >= pivot_time`; Dow không dùng pivot trước thời điểm xác nhận.
7. Tái chạy dữ liệu đến nến t phải cho kết quả y hệt lúc live đã xử lý đến nến t, với cùng khởi tạo/dữ liệu.
8. Equal High/Low không tự động được gắn nhãn HH/LL.
9. Không tự tạo sự kiện khi gap do cuối tuần hoặc dữ liệu bị thiếu.
10. Xác minh parity ATR thực tế với MT5 trên cùng symbol, timeframe, broker, OHLC và mốc thời gian.

## 5. Ranh giới với Dow V1

- Chỉ Structural Swing là đầu vào của Dow Structure Engine chính.
- Những câu hỏi **chưa** được quyết định tại đây: so HH/HL/LH/LL với swing nào (Q-017); chọn Protected HL/LH (Q-020/021); xác nhận UP/DOWN (Q-025/022); trạng thái khởi tạo Dow (Q-023); điểm khởi tạo lịch sử chung (Q-029).
- Một điều kiện đảo chiều 1.5/3.0 ATR của ZigZag **không có nghĩa** secondary reaction của Dow bắt buộc hồi ít nhất 1.5/3.0 ATR hay 1/3 sóng.

## 6. Hướng dẫn đồng bộ repository

- `docs/STRATEGY_RULES.md`: thêm mục `SWING V1.0 — LOCKED` với SWING-001..014; dẫn chiếu quyết định này.
- `docs/DECISIONS.md`: thêm một entry `DEC-SWING-001 | 2026-11-17 | APPROVED | Swing ZigZag ATR(14), 2 cấp độc lập | xem docs/decisions/DEC-SWING-001.md`.
- `docs/OPEN_QUESTIONS.md`: đóng/đánh dấu partial Q-010..Q-018 tương ứng, mở SWING-OPEN-01..05; không làm mất nội dung các câu hỏi cũ.
- `docs/RULE_TRACEABILITY.md`: cập nhật rule IDs và test cần có.
- `AGENTS.md`: chỉ thêm chỉ dẫn **bắt buộc đọc** `docs/STRATEGY_RULES.md`, `docs/DECISIONS.md`, `docs/OPEN_QUESTIONS.md` và quyết định này khi sửa Swing/Dow/Entry; không copy nguyên luật sang AGENTS.md.
- `docs/AGENT_HANDOFF.md`: ghi `Swing V1.0 principles approved; unresolved initialization and state machine; next: Dow Vòng 2; do not code Swing Engine yet`.
- Không sửa source code, không tự commit/push; kiểm tra Git diff sau khi đồng bộ.

## 7. Nguồn tham chiếu kỹ thuật (không thay thế quyết định của chủ dự án)

- MQL5 `iATR`: https://www.mql5.com/en/docs/indicators/iatr
- MetaQuotes ATR code base: https://www.mql5.com/en/code/12
- Phân biệt Wilder ATR/MT5 built-in: https://www.mql5.com/en/code/42408
