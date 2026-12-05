# Chạy bot bằng Docker – container `bot_trade` (DEC-OPS-003)

Một image, một container `bot_trade`. Bên trong container có:

- **Dashboard** (`scripts/14_management_dashboard.py`): gồm backend API và giao diện HTML/JS/CSS
  tĩnh. Đây là tiến trình chính của container.
- **Bot** (`scripts/12_paper_run.py`): dashboard khởi động và dừng bot này như một tiến trình con,
  qua nút **Bật bot / Tắt bot** hoặc qua biến `GOLDBOT_AUTOSTART`.

Bot chỉ đọc dữ liệu công khai của Binance USDⓈ-M, không dùng API key và không đặt lệnh.
Telegram chỉ gửi khi người vận hành chọn "Gửi tín hiệu Telegram" **và**
`configs/notify.yaml` có `telegram.enabled: true`.

## Chạy

```powershell
docker compose up -d --build        # lần đầu, hoặc sau khi sửa code
docker compose up -d                # các lần sau
```

Sau đó mở <http://localhost:8765>. Cổng chỉ mở trên loopback của máy (`127.0.0.1`), vì dashboard
không có đăng nhập.

| Việc | Lệnh |
|---|---|
| Xem log dashboard | `docker compose logs -f bot_trade` |
| Xem log bot | file `logs/paper_run_<tf>_<YYYYMMDD>.log` trên máy, hoặc phần "Log" trong thẻ bot |
| Dừng mọi thứ | `docker compose down`: bot chạy xong chu kỳ hiện tại rồi dừng sạch, sau đó container dừng |
| Khởi động lại | `docker compose restart` |
| Cập nhật code | `docker compose up -d --build` |

## Bật bot cùng container

Mặc định container chỉ chạy dashboard; bạn bấm **Bật bot** khi muốn chạy. Để bot tự chạy mỗi lần
container khởi động, thêm vào `.env`:

```text
GOLDBOT_AUTOSTART=M15:send     # hoặc M15 (chỉ ghi lại), H1, H1:send
```

Container có `restart: unless-stopped`, nên sẽ tự chạy lại sau khi máy khởi động lại, miễn là
Docker Desktop cũng tự chạy.

## Dữ liệu và cấu hình

Các thư mục sau được **mount** từ máy vào container, không nằm trong image:

| Máy | Container | Nội dung |
|---|---|---|
| `./data` | `/app/data` | manifest (`data/paper/manifests`), sổ tín hiệu (`data/signals`, `data/signals/m15`), heartbeat (`data/runtime`), danh sách mã |
| `./logs` | `/app/logs` | log bot |
| `./configs` | `/app/configs` (chỉ đọc) | cấu hình: sửa trên máy, rồi tắt/bật lại bot |
| `.env` | biến môi trường | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_IDS`, không bao giờ được copy vào image |

Vì vậy sổ tín hiệu và chống trùng vẫn liên tục giữa bot chạy trên Windows và bot chạy trong
container: không gửi lại tín hiệu cũ, không có tín hiệu trễ (SIGNAL-004).

## Chỉ một bot cho mỗi IP

Mọi bot trên cùng máy đọc Binance qua cùng một IP. Hai bot chạy song song làm tăng gấp đôi weight
và có thể khiến IP bị cấm (sự cố HTTP 418 ngày 2026-12-05). Có ba lớp bảo vệ:

- **Giới hạn số bot**: `management.bot.max_running_bots: 1` (mặc định). Dashboard từ chối bật bot
  thứ hai.
- **Bot đang chạy ở nơi khác**: nếu heartbeat trong `data/` còn mới (dưới
  `heartbeat_stale_seconds`) nhưng container không thấy PID, ví dụ bot đang chạy trên Windows,
  dashboard báo "Chạy ở nơi khác" và không cho bật.
- **Khóa file không có tác dụng giữa Windows và container**: khóa `paper_run.lock` của Windows
  không được Linux trong container nhìn thấy. Vì vậy **tắt bot chạy ngoài container trước khi bật
  bot trong container**, và ngược lại. Sau khi tắt bot trên Windows, chờ khoảng 2 phút để
  heartbeat quá hạn, hoặc tắt bằng dashboard để heartbeat ghi trạng thái "stopped" ngay.

## Chuyển từ bot đang chạy trên Windows sang container

1. Mở dashboard (bản trên Windows hoặc bản trong container) và bấm **Tắt bot**.
   - Bot khởi động bằng phiên bản cũ chỉ có nút **Buộc dừng**: bot dừng ngay, không chờ hết chu
     kỳ. Sổ tín hiệu được ghi nguyên tử nên dừng ngay vẫn an toàn.
2. `docker compose up -d --build`.
3. Mở <http://localhost:8765>, chọn "Gửi tín hiệu Telegram" nếu cần, rồi bấm **Bật bot** ở thẻ M15
   (hoặc đặt `GOLDBOT_AUTOSTART`).

## Ghi chú kỹ thuật

- Image `python:3.11-slim`, cài gói bằng `pip install -e .`. Chạy bằng user `bot` (uid 1000).
  `GOLD_FORECAST_ROOT=/app`.
- `init: true` (tini): thu hồi tiến trình con và chuyển SIGTERM cho dashboard. Khi nhận SIGTERM,
  dashboard gửi yêu cầu dừng cho bot, chờ tối đa 20 giây rồi mới buộc dừng.
  `stop_grace_period: 40s`.
- Chỉ trong container (`GOLDBOT_CONTAINER=1`), dashboard mới được phép lắng nghe trên `0.0.0.0`
  qua `GOLDBOT_DASHBOARD_HOST`. Ngoài container, host không phải loopback bị từ chối.
- Healthcheck: `GET http://127.0.0.1:8765/api/status` trong container.
- Đồng hồ: container dùng đồng hồ của VM Docker Desktop. Bot đã có dung sai lệch đồng hồ với
  Binance (`max_clock_skew_seconds`). Nếu log báo lệch đồng hồ sau khi máy ngủ dậy, chạy
  `docker compose restart`.
