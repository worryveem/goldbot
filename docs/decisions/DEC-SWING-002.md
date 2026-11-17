# DEC-SWING-002 — Resolve Swing Implementation Gaps

Đây là các quyết định bổ sung của chủ dự án cho Swing V1.

## SWING-OPEN-01 — Initialization

- Warm-up mặc định: 250 nến thực, có thể cấu hình.
- Mỗi symbol/timeframe/level duy trì trạng thái riêng.
- Xác định pivot đầu tiên qua bootstrap từ dữ liệu thực, không mặc định HIGH hoặc LOW.
- Mốc khởi tạo được ghi vào manifest và giữ cố định.
- Restart phải phục hồi snapshot hợp lệ hoặc replay từ mốc lịch sử đã lưu.
- Không được tự thay mốc bằng 250 nến gần nhất sau mỗi lần restart.
- Nếu không có đủ dữ liệu hoặc trạng thái khởi tạo không đáng tin cậy, không phát tín hiệu.

## SWING-OPEN-02 — ATR Parity

- ATR period = 14.
- True Range = max(H-L, abs(H-prevClose), abs(L-prevClose)).
- Phương pháp tham chiếu: SMA của 14 True Range gần nhất, tương thích ATR tích hợp MT5.
- Không dùng Wilder RMA.
- Không dùng nến chưa đóng.
- Giữ độ chính xác số thực nội bộ, chỉ làm tròn theo tick_size ở các đầu ra cần thiết.
- Kiểm tra ít nhất 500 giá trị ATR hợp lệ trên dữ liệu thực cùng symbol/timeframe/broker.
- Ngưỡng sai lệch số học đề xuất: max(1e-8, 1e-6 × median ATR).
- Nếu không thể đối chiếu thực tế, đánh dấu ATR PARITY UNVERIFIED, không được tuyên bố đã khớp MT5.
- Không được bật live alert khi nguồn ATR chưa đạt kiểm thử tương thích.

## SWING-OPEN-03 — State Machine

Sử dụng:

BOOTSTRAP → SEEK_HIGH / SEEK_LOW → CONFIRM → SWITCH.

- Theo dõi cực trị ứng viên bằng High/Low.
- ATR đóng băng tại cực trị ứng viên.
- Nếu có cực trị tốt hơn, cập nhật giá, thời điểm và ATR.
- Không xác nhận pivot ngay trên nến vừa cập nhật cực trị.
- Nếu outside bar gây mơ hồ, hoãn xác nhận.
- Không suy đoán trình tự High/Low.
- Tối đa một pivot xác nhận trong một nến cho mỗi cấp.
- Pivot xác nhận là immutable.
- Chỉ bắt đầu ứng viên đối diện từ nến tiếp theo.
- Phải lưu pivot_time và confirmed_time.
- Historical batch và incremental replay phải cho cùng kết quả khi cùng dữ liệu và mốc khởi tạo.

## SWING-OPEN-04 — Equal High/Low

- Giữ giá cực trị thực tế.
- Dung sai chỉ để phân loại swing.
- epsilon = max(2*tick_size, 0.02*ATR).
- Dùng ATR đóng băng tại pivot mới hơn khi so sánh.
- Nếu cực trị bằng nhau tuyệt đối, giữ thời điểm xuất hiện đầu tiên.
- Không biến Equal High thành HH hoặc Equal Low thành LL.

## SWING-OPEN-05 — Invalid Data

- ATR không hợp lệ hoặc bằng 0: tạm dừng cập nhật.
- OHLC không hợp lệ: từ chối dữ liệu.
- Timestamp trùng với OHLC mâu thuẫn: báo lỗi.
- Không tạo nến giả.
- Phân biệt khoảng nghỉ thị trường hợp lệ với mất dữ liệu trong phiên.
- Nếu không thể xác minh dữ liệu, fail closed và không phát tín hiệu.
- Phục hồi bằng replay từ checkpoint hợp lệ hoặc mốc khởi tạo đã lưu.

## XỬ LÝ Q-091 ĐẾN Q-094

Đọc nguyên văn Q-091, Q-092, Q-093, Q-094 trong docs/OPEN_QUESTIONS.md.

1. Đối chiếu các quyết định trên với từng câu.
2. Nếu nội dung đã được giải quyết chính xác, liên kết mã câu hỏi với quyết định tương ứng.
3. Nếu chỉ giải quyết một phần, đánh dấu PARTIALLY RESOLVED.
4. Nếu câu hỏi khác nội dung những quyết định trên, giữ UNRESOLVED và trích nguyên văn để báo cáo.
5. Không tự thay đổi nội dung câu hỏi hoặc đánh dấu CLOSED khi thiếu căn cứ.

## ĐỒNG BỘ

Cập nhật:
- docs/STRATEGY_RULES.md
- docs/DECISIONS.md
- docs/OPEN_QUESTIONS.md
- docs/RULE_TRACEABILITY.md
- docs/TECHNICAL_SPEC.md
- docs/AGENT_HANDOFF.md

Không sửa source code trong bước đồng bộ này.

Giữ nguyên kiến trúc SIGNAL-ONLY:
MT5 READ-ONLY → Python Analysis → Telegram Notification.

Không triển khai tự động giao dịch.

Sau khi đồng bộ, báo cáo:
- Các SWING-OPEN đã xử lý.
- Trạng thái Q-091 đến Q-094.
- Các mâu thuẫn còn tồn tại.
- Kiểm tra tài liệu và Git diff.

Không tự chuyển sang prompt tiếp theo.
