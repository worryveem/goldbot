# DEC-OPS-003 — Bật / tắt bot từ dashboard và đóng gói Docker `bot_trade`

- **Ngày:** 2026-12-05
- **Người quyết định:** chủ dự án, yêu cầu trực tiếp trong phiên làm việc.
- **Trạng thái:** **LOCKED** (yêu cầu trực tiếp của chủ dự án). Thay thế câu trong DEC-OPS-002
  mục (3): "dashboard không bao giờ khởi động/dừng bot".
- **Phạm vi:** vận hành. Không đổi rule chiến lược, tham số hay engine nào. Chỉ phát tín hiệu,
  không đặt lệnh (DEC-ARCH-002). Chỉ dùng dữ liệu công khai của Binance (Q-108).

Lời chủ dự án:

- *"xem lại giao diện quản lí bot hiện tại tôi chưa thấy hiển thị gì. thêm nút bật tắt bot"*
- *"có thể đóng gói tất cả vào docker cả be và fe ... lấy tên là bot_trade"*
- *"không chạy thêm bot chỉ duy nhất một mình con bot đang chạy thôi tránh chặn ip"*
- *"mọi chỉnh sửa không động vào con bot đang chạy"*

## 1. Dashboard hiển thị mọi bot

Nguyên nhân dashboard "không hiển thị gì": trước đây nó chỉ đọc khóa và heartbeat của bot H1. Bot
M15 dùng `data/signals/m15` và `data/runtime/m15` (DEC-M15-001), nên dashboard báo Stopped. Nay
dashboard đọc riêng từng bot H1 và M15, mỗi bot một thẻ.

## 2. Bật / tắt

- **Bật:** chạy `scripts/12_paper_run.py --timeframe <TF> [--send]` thành tiến trình con tách
  riêng. Log ghi vào `logs/paper_run_<tf>_<YYYYMMDD>.log`.
- **Từ chối bật** khi:
  - bot đó đang chạy, kể cả khi heartbeat còn mới mà không thấy PID;
  - đã đạt `management.bot.max_running_bots` bot (**mặc định 1**: một IP Binance);
  - thiếu manifest (không tự tạo, DOW-20);
  - chọn gửi Telegram nhưng `telegram.enabled: false`.
- **Tắt (mềm):** dashboard ghi file `<runtime dir>/stop_request.json`. Bot đọc file này giữa các
  chu kỳ và trong lúc chờ, rồi dừng sạch với `stop_reason: "stopped by dashboard"`. Bot xóa yêu
  cầu cũ mỗi khi khởi động. Heartbeat có thêm `control: "stop_request/1"` và `timeframe`.
- **Buộc dừng:** dùng cho bot bản cũ (không đọc yêu cầu dừng) hoặc khi yêu cầu tắt quá
  `stop_timeout_seconds` (60 giây). Kết thúc PID ghi trong heartbeat:
  - Windows: TerminateProcess;
  - POSIX: SIGTERM, sau 10 giây mà bot chưa dừng thì SIGKILL. `12_paper_run.py` coi SIGTERM như
    Ctrl+C.
- Telegram vẫn theo đúng điều kiện TG-12: phải có `--send` và `telegram.enabled`. Chọn "Gửi tín
  hiệu Telegram" rồi xác nhận hộp thoại chính là sự đồng ý của người vận hành.

## 3. Docker `bot_trade`

- `Dockerfile`, `docker-compose.yml` (service và container `bot_trade`), `.dockerignore`.
- Một image chứa cả backend (bot, API) và frontend (HTML/JS/CSS tĩnh do dashboard phục vụ).
  Dashboard là tiến trình chính và quản lý bot.
- Mount `./data`, `./logs` và `./configs` (chỉ đọc). `.env` chỉ được truyền qua `env_file`, không
  nằm trong image.
- Cổng `127.0.0.1:8765`. `GOLDBOT_DASHBOARD_HOST=0.0.0.0` chỉ được chấp nhận khi
  `GOLDBOT_CONTAINER=1`.
- `GOLDBOT_AUTOSTART` (rỗng, `M15`, `M15:send`, `H1`, `H1:send`) tự bật bot khi container khởi
  động. Khi `docker compose down`, dashboard dừng bot sạch trước.
- Hướng dẫn: [docker.md](../docker.md).

## 4. Ràng buộc khi triển khai

- Không chạy thêm bot nào: toàn bộ kiểm thử dùng tiến trình giả hoặc `python -c sleep`.
  Container thử chạy trên bản sao dữ liệu và không tự bật bot.
- Không động vào bot M15 đang chạy (PID 19932, code cũ đã nạp trong bộ nhớ). Bot này không đọc
  yêu cầu dừng mềm, nên dashboard chỉ cho **Buộc dừng**.
- Khóa file của Windows và của Linux trong container không nhìn thấy nhau. Vì vậy không chạy song
  song bot trên Windows và bot trong container (xem docker.md). Heartbeat còn mới chặn việc bật
  bot thứ hai.

## 5. Bổ sung 2026-12-05 (chủ dự án)

Lời chủ dự án: *"tạm thời thì tôi chỉ cần chạy M15 trước đã, H1 vs H4 vẫn giữ nguyên nhưng để
đấy không thêm giao diện và chưa chạy ... Mục thêm mã nên để thành 1 nút button sau khi ấn thì
sổ ra tất cả các mã và có thể tìm kiếm ngay trên đó. giao diện bỏ mấy cái H1 H4 đi nhé cả lúc
thêm cũng vậy"*.

- **Chỉ M15 trên giao diện:** `management.ui.bots: [M15]`. Bot H1/H4 giữ nguyên code nhưng bị
  ẩn; API từ chối bật/tắt bot bị ẩn (404). Bot ẩn mà vẫn đang chạy (khởi động từ dòng lệnh) vẫn
  được tính vào `max_running_bots`.
- **Thêm mã:** nút **+ Thêm mã** mở danh sách mọi mã USDT perpetual đang giao dịch
  (`GET /api/symbols/catalog`, cache 30 phút), có ô tìm kiếm. Không còn ô nhập mốc H1/H4, không
  còn nút "Sửa / manifest" (chỉ còn sửa ghi chú). Bảng mã chỉ hiển thị manifest M15.
- **Giờ hiển thị:** mọi giờ trên giao diện là giờ Việt Nam (Asia/Ho_Chi_Minh), không ghi múi giờ.
  API, log và file vẫn dùng UTC.
