# DEC-ARCH-002 — SIGNAL-ONLY ARCHITECTURE

**Status: APPROVED / LOCKED**

Dự án Gold Trading Signal Bot chỉ được phép phân tích dữ liệu thị trường và gửi thông báo tín hiệu qua Telegram.

1. MetaTrader 5 chỉ đóng vai trò nguồn dữ liệu thị trường (read-only).
2. Toàn bộ thuật toán Swing, Dow, Trendline, Entry Zone và SL/TP được triển khai bằng Python bên ngoài MT5.
3. Không viết EA hoặc script thực hiện giao dịch trong MT5.
4. Không sử dụng `order_send()` hay bất kỳ chức năng đặt, sửa, hủy hoặc đóng lệnh nào.
5. Không tự động gửi giao dịch đến broker.
6. Telegram là kênh xuất tín hiệu chính thức.
7. Backtest chỉ mô phỏng kết quả trong môi trường nghiên cứu, không thực hiện lệnh thật.
8. Mọi chức năng giao dịch tự động phát sinh trong tương lai đều nằm ngoài phạm vi dự án hiện tại và phải được phê duyệt riêng.

**Yêu cầu Coding Agent:**
- Ghi quyết định vào `docs/DECISIONS.md`.
- Bổ sung quy tắc LOCKED vào `docs/STRATEGY_RULES.md` và `docs/ENGINEERING_RULES.md`.
- Cập nhật `docs/ARCHITECTURE.md`.
- Bổ sung chỉ thị cấm thực thi giao dịch vào `AGENTS.md`.
- Kiểm tra các tài liệu khác để loại bỏ mọi yêu cầu triển khai tự động đặt lệnh.
- Không sửa source code trong lần cập nhật tài liệu này.
