# DEC-TG-001 — Telegram: ngữ nghĩa giao nhận, hạn gửi, kênh gửi, dòng phụ, định dạng số, nguồn giá, retry

- **Ngày:** 2026-11-21
- **Người quyết định:** chủ dự án, trong phiên Context 09 – Prompt #17, **trước khi code** tầng gửi. Agent trình 8 câu hỏi (mỗi câu có phương án và đề xuất) cho các câu mở đang chặn Context 09 (Q-072, Q-073, Q-077, Q-100, Q-105, Q-110, Q-111, chính sách retry) và một xung đột prompt ↔ TG-03; chủ dự án chọn phương án đề xuất cho cả 8.
- **Trạng thái:** **LOCKED** (quyết định trực tiếp của chủ dự án). Sửa đổi theo STRATEGY_RULES §9.
- **Giới hạn:** không tuyên bố lợi nhuận (GEN-05). Signal-only giữ nguyên (DEC-ARCH-002): Telegram chỉ gửi tin đi, không nhận lệnh, không đặt lệnh, không kết nối tài khoản sàn/broker. Không đổi TG-01…06, TG-08…10, SIGNAL-001…006.

## 1. Q-077 + Q-110 — Ngữ nghĩa giao nhận và hạn gửi → TG-11

**Phương án:** (A) at-least-once trong một **hạn gửi** tính từ `processed_at` của quyết định Signal; quá hạn → không gửi, chỉ lưu; (B) at-least-once không hạn; (C) at-most-once (ghi "đang gửi" trước, kết quả không rõ thì không bao giờ gửi lại).

**Quyết định:** (A). Tham số riêng `telegram.delivery.max_delay_seconds`; giá trị trong repo **`null`** (chủ dự án chọn fail closed – chốt cùng Q-074 trước paper run): `null` → không gửi gì. Crash sau khi Telegram đã nhận nhưng trước khi ghi trạng thái → **có thể gửi trùng** (tin mang dòng Signal ID để nhận diện). Không tuyên bố exactly-once.

## 2. Q-073 — Kênh gửi và thư viện → TG-12

**Phương án:** (A) gọi trực tiếp Bot API `sendMessage` bằng thư viện chuẩn Python (`urllib`), danh sách chat; (B) như (A) nhưng đúng một chat; (C) thư viện `python-telegram-bot`.

**Quyết định:** (A). Token trong `.env` `TELEGRAM_BOT_TOKEN`; danh sách đích `TELEGRAM_CHAT_IDS` (phân tách bằng dấu phẩy) – mỗi đích theo dõi giao nhận độc lập. Đích chỉ lấy từ cấu hình tin cậy, không bao giờ từ tín hiệu hay dữ liệu thị trường. Không thêm dependency.

## 3. Xung đột prompt ↔ TG-03 — Dòng phụ trong tin → TG-13

Prompt #17 đề nghị hiển thị phương pháp Entry và khung H4/H1; **TG-03 (LOCKED)** cấm lý do tạo tín hiệu và timeframe → **không** hiển thị (rule LOCKED thắng prompt).

**Phương án** cho các dòng không bị TG-03 cấm rõ: (A) thêm `ID: <signal_id>`, `Time: <giờ chạm> UTC`, câu cảnh báo "Tín hiệu tham khảo — không tự đặt lệnh."; (B) chỉ mẫu LOCKED; (C) chỉ thêm ID.

**Quyết định:** (A).

## 4. Q-072 + Q-111 — Định dạng giá → TG-14

**Phương án:** (A) số chữ số thập phân suy từ `trade_tick_size`; SL/TP (đã làm tròn ở Risk) hiển thị nguyên; dải Entry làm tròn **khi hiển thị** theo hướng **mở rộng ra ngoài** (`entry_low` xuống, `entry_high` lên); logic không đổi; (B) như (A) nhưng thu hẹp vào trong; (C) làm tròn ngay ở Entry Engine (đổi Entry/Risk).

**Quyết định:** (A). Q-111 đóng theo hướng hiển thị (DATA_CONTRACTS §9 được sửa cho khớp code: dải Entry trong `TradeSignal` là dải thực thi chưa làm tròn).

## 5. Q-100 — Leverage và R:R → TG-15

**Phương án:** (A) leverage làm tròn **xuống** số nguyên (`52x`), < 1 → `N/A`, không áp trần sàn (không có dữ liệu, không gọi API); R:R = `rr_net` của RiskPlan, 2 chữ số thập phân làm tròn xuống; (B) 1 chữ số thập phân; (C) số nguyên gần nhất.

**Quyết định:** (A). Leverage vẫn không là điều kiện lọc tín hiệu (LEV ghi chú đối chiếu).

## 6. Q-105 — Giá MT5 ↔ Binance XAUUSDT → TG-16

**Phương án:** (A) hiển thị nguyên giá của nguồn dữ liệu tín hiệu, không quy đổi; dòng leverage ghi rõ hợp đồng tham chiếu ("Leverage (Binance XAUUSDT, tham khảo)"); dòng cảnh báo thêm "Giá theo nguồn dữ liệu <nguồn>, có thể lệch giá sàn giao dịch."; tên nguồn/sàn lấy từ config (không hardcode MT5); (B) không ghi chú; (C) giữ chặn.

**Quyết định:** (A). Khi chuyển nguồn (Prompt #23) chỉ đổi config nhãn.

## 7. Chính sách retry → TG-17

**Phương án:** (A) tối đa **3** lần thử mỗi đích (kể cả lần có kết quả không rõ); chờ `5 s × 2^(n−1)` sau lần thứ n, hoặc `retry_after` của Telegram nếu lớn hơn; luôn bị hạn gửi chặn; lỗi cấu hình/quyền (400/401/403/404) không retry; số nằm trong config; (B) chỉ tham số, để `null`; (C) 5 lần, 2 s × 2^n.

**Quyết định:** (A).

## 8. Ảnh hưởng

- STRATEGY_RULES: thêm §8.2 TG-11…TG-17 (LOCKED – chủ dự án); TG-07 → SUPERSEDED (phần "cập nhật sau phát" đã chốt bởi SIGNAL-003, phần định dạng số bởi TG-14/TG-15); mẫu thông báo hiện hành cập nhật.
- `configs/notify.yaml` (mới): mục `telegram` – giá trị LOCKED kiểm tra khi load; `enabled: false`, `delivery.max_delay_seconds: null`. `.env.example`: `TELEGRAM_BOT_TOKEN=`, `TELEGRAM_CHAT_IDS=` (rỗng).
- Code: `src/gold_forecast/notify/`. Test: `tests/test_notify_*.py`. Thiết kế kỹ thuật: D-020 (PROPOSED, Q-112).
- OPEN_QUESTIONS: Q-072, Q-073, Q-077, Q-100, Q-105, Q-110, Q-111 đóng.
