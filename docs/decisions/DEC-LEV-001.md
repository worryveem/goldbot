# DEC-LEV-001 — Binance Futures leverage (XAUUSDT): tính và hiển thị đòn bẩy lý thuyết

- **Ngày:** 2026-11-17
- **Người quyết định:** Chủ dự án ("Prompt bổ sung – Ghi nhận Binance Futures leverage", gửi sau khi Context 03 – Prompt #06 hoàn thành).
- **Trạng thái:** APPROVED (yêu cầu trực tiếp của chủ dự án). Các chi tiết chưa nêu → câu hỏi mở Q-099, Q-100 (không tự chọn).
- **Phạm vi:** chỉ tính toán và hiển thị. **Không** giao dịch, không kết nối API Binance, không đặt lệnh trên Binance hay MT5 (DEC-ARCH-002 giữ nguyên).
- **Triển khai:** Context 07 (hàm tính), Context 08 (Signal Engine), Context 09 (Telegram). Ở thời điểm ghi nhận: **chỉ tài liệu, chưa có code**.

## 1. Yêu cầu nguyên văn của chủ dự án

> Hãy bổ sung yêu cầu tính toán và hiển thị đòn bẩy Binance Futures XAUUSDT vào tài liệu dự án.
>
> **Yêu cầu:**
> - Sàn: Binance Futures, hợp đồng XAUUSDT.
> - Margin mặc định: 5 USDT.
> - Mức lỗ mục tiêu tại SL: 5 USDT.
> - Entry và SL lấy từ tín hiệu chiến lược đã có.
> - Tính leverage theo công thức:
>
> `leverage = target_loss_usdt / (margin_usdt × abs(entry - SL) / entry)`
>
> - Hỗ trợ LONG và SHORT.
> - Hiển thị leverage trong thông báo Telegram cùng Entry, SL, TP và R:R.
> - Leverage chỉ là kết quả lý thuyết, chưa bao gồm phí, funding và trượt giá; không bảo đảm mức lỗ thực tế đúng mục tiêu.
> - Không yêu cầu tính liquidation hoặc xây dựng Risk Management Futures phức tạp.
> - Không tự động giao dịch trên Binance hoặc MT5.
>
> **Phân chia triển khai:**
> - Context 07: Viết hàm tính leverage.
> - Context 08: Tích hợp vào Signal Engine.
> - Context 09: Hiển thị trên Telegram.
>
> **Quan trọng:** Chỉ cập nhật tài liệu, chưa viết code. Không sửa Swing Engine đã nghiệm thu, không thay đổi các quy tắc LOCKED khác.

## 2. Ghi chú đối chiếu của Agent (không thêm điều kiện)

1. **Ý nghĩa công thức.** Với khoảng cách tương đối `d = |entry − SL| / entry`, vị thế danh nghĩa `margin × leverage` lỗ `margin × leverage × d` khi giá chạm SL. Đặt mức lỗ này bằng `target_loss` cho ra đúng công thức trên. Với mặc định margin = target_loss = 5 USDT, công thức rút gọn thành `leverage = entry / |entry − SL| = 1/d`. Công thức không phụ thuộc chiều lệnh, nên LONG và SHORT dùng chung công thức; chỉ phía giá của entry/SL khác nhau (Q-099).
2. **Xung đột với mẫu tin Telegram đã khóa.** DEC-PACK §4 và STRATEGY_RULES §8 khóa mẫu tin gồm 6 trường; DATA_CONTRACTS §9.1 ghi "Không có trường nào khác". Yêu cầu này **thêm** hai dòng, Leverage và R:R. Cách xử lý: ghi thành rule mới **TG-10** (quyết định mới hơn của chủ dự án). Văn bản TG-02/TG-03 giữ nguyên: 6 trường bắt buộc vẫn bắt buộc; lý do, trạng thái chờ và timeframe vẫn bị cấm. Leverage và R:R không thuộc nhóm bị cấm của TG-03.
3. **Signal-only.** Binance chỉ là **tên hợp đồng tham chiếu** để hiển thị đòn bẩy. Không đọc dữ liệu Binance, không cần API key, không có kênh chuyển lệnh (ARCH-001…008, ENG-50…57). Giá Entry/SL vẫn là giá của tín hiệu tính trên dữ liệu MT5 (broker XAUUSD). Giá XAUUSDT trên Binance có thể chênh với giá này (Q-099).
4. **Leverage lý thuyết.** Chưa gồm phí, funding và trượt giá; không bảo đảm lỗ thực tế bằng mục tiêu. Không tính liquidation, không xây dựng Risk Management Futures. Leverage **không** là điều kiện lọc tín hiệu: không có rule nào cho phép loại tín hiệu theo leverage.
5. **Tham số.** `margin_usdt = 5`, `target_loss_usdt = 5` là giá trị mặc định do chủ dự án chốt; chúng nằm trong config có ghi xuất xứ (ENG-14). Tên hợp đồng `XAUUSDT` cũng nằm trong config, không hardcode trong logic (GEN-02).
6. **Chi tiết chưa nêu** (không tự chọn, ENG-15):
   - **Q-099:** vùng Entry có hai đầu, vậy `entry` lấy giá nào; giá theo phía nào (Ask/Bid) và theo giá đã làm tròn hay chưa.
   - **Q-100:** cách làm tròn và hiển thị leverage (Binance chỉ cho đòn bẩy nguyên, có giới hạn tối đa theo hợp đồng/bậc danh nghĩa); xử lý leverage < 1 hoặc vượt mức tối đa của sàn; định dạng R:R trong tin.
