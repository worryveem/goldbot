# Dashboard quản lý bot (DEC-OPS-002, DEC-OPS-003)

Giao diện web chạy **tiến trình riêng** cạnh bot (`scripts/12_paper_run.py`). Dashboard làm các
việc sau:

- **Đọc trạng thái thật của từng bot** H1 và M15 (DEC-M15-001). Mỗi bot có khóa OS, heartbeat và
  thư mục riêng:

  | Bot | Khóa | Heartbeat |
  |---|---|---|
  | H1 | `data/signals/paper_run.lock` | `data/runtime/bot_status.json` |
  | M15 | `data/signals/m15/paper_run.lock` | `data/runtime/m15/bot_status.json` |

  Dashboard kiểm tra thêm PID, đọc vài dòng log cuối, và với bot H1 bản cũ thì đọc log
  `logs/paper_run_*.log`.
- **Bật / tắt bot** (DEC-OPS-003), xem mục bên dưới.
- **Sửa danh sách mã** `data/runtime/symbols.json`: thêm, sửa ghi chú hoặc mốc, tạm dừng / tiếp
  tục, xóa.
- **Kiểm tra mã** trên Binance USDⓈ-M `exchangeInfo` và tạo manifest H1/H4 từ nến công khai.

Dashboard **không bao giờ** đặt, sửa, hủy hay đóng lệnh, tự nó không gửi Telegram và không đọc
`.env` (bot do nó khởi động tự đọc `.env`). Dashboard chỉ lắng nghe trên loopback và không có đăng
nhập. Để chạy bằng Docker (container `bot_trade`), xem [docker.md](docker.md).

## Chạy

```powershell
python scripts/14_management_dashboard.py            # http://127.0.0.1:8765
python scripts/14_management_dashboard.py --check-only   # in trạng thái một lần, không mở server
```

Cấu hình: `configs/management.yaml` (cổng, số mã tối đa, ngưỡng heartbeat, glob log, số bot chạy
cùng lúc `max_running_bots`, `stop_timeout_seconds`, `start_check_seconds`).
Không cần thư viện mới, không có bước build front-end (HTML/JS/CSS thuần trong
`src/gold_forecast/management/static/`).

## Trạng thái bot

| Trạng thái | Điều kiện |
|---|---|
| Running | có tiến trình giữ khóa và có chu kỳ trong `heartbeat_stale_seconds` |
| Error | giữ khóa nhưng không có chu kỳ (treo), mọi mã đang chạy lỗi dữ liệu ≥ `error_after_failed_cycles` lần liên tiếp, hoặc lần chạy trước kết thúc bằng lỗi |
| Stopped | không tiến trình nào giữ khóa |

Uptime, heartbeat và lần đọc dữ liệu thị trường thành công gần nhất lấy từ heartbeat. Với bot
khởi động trước khi có heartbeat ("legacy"), các giá trị này lấy từ log `Paper run …` / `Cycle {…}`.

## Bật / tắt bot (DEC-OPS-003)

Mỗi thẻ **Bot H1** / **Bot M15** có các nút sau.

**Bật bot.** Dashboard chạy `scripts/12_paper_run.py --timeframe <TF>`, thêm `--send` nếu chọn
"Gửi tín hiệu Telegram". Bot là tiến trình nền riêng, vẫn chạy tiếp khi đóng dashboard trên
Windows. Log được ghi vào `logs/paper_run_<tf>_<YYYYMMDD>.log`. Dashboard từ chối bật khi:

- bot đó đang chạy, kể cả trường hợp heartbeat còn mới nhưng PID không nhìn thấy được (bot ở máy
  hoặc container khác);
- đã có `management.bot.max_running_bots` bot đang chạy. Mặc định là **1**, vì mọi bot dùng chung
  một IP với Binance;
- thiếu manifest. Dashboard không tạo manifest cho bot (DOW-20); hãy dùng `--provision-*`;
- chọn gửi Telegram nhưng `telegram.enabled` đang là `false`.

Nếu bot thoát ngay sau khi bật (trong `start_check_seconds`), dashboard báo mã thoát và dòng log
cuối.

**Tắt bot.** Dashboard ghi `stop_request.json` vào thư mục heartbeat của bot. Bot chạy xong chu
kỳ hiện tại rồi dừng sạch, heartbeat ghi `stop_reason: "stopped by dashboard"`. Bot xóa yêu cầu cũ
mỗi khi khởi động.

**Buộc dừng.** Nút này hiện ra trong hai trường hợp:

- bot được khởi động bằng phiên bản cũ, không có `control` trong heartbeat, nên không đọc yêu cầu
  dừng;
- yêu cầu tắt chưa được thực hiện sau `stop_timeout_seconds`.

Buộc dừng kết thúc ngay tiến trình có PID trong heartbeat:

- Windows: dùng TerminateProcess;
- Linux / container: gửi SIGTERM; bot coi tín hiệu này như Ctrl+C và dừng sạch. Nếu bot vẫn còn
  sống sau 10 giây, gửi SIGKILL.

Bảng mã hiển thị trạng thái theo bot đang chạy (ví dụ "RUNNING · bot M15"). Phần "Log" của mỗi thẻ
hiển thị 15 dòng log cuối, với token và chat ID đã được che.

## Áp dụng mã khi bot đang chạy

- `management.bot.apply_registry: false` (mặc định): bot giữ đúng hành vi một mã như trước;
  dashboard chỉ lưu danh sách, kiểm tra mã và tạo manifest. Mã mới hiện `NOT_LOADED`.
- `true` + **khởi động lại bot một lần**: mỗi chu kỳ bot đọc lại registry và, không cần restart,
  thêm mã mới (khi đã có manifest), bỏ qua mã tạm dừng, đóng mã bị xóa. Lỗi một mã không ảnh hưởng
  mã khác (thử lại sau `worker_retry_seconds`). Registry hỏng → giữ bản đã áp dụng.
- Một tiến trình bot duy nhất (`RunnerLock`), một worker mỗi mã. Mã chính (config) dùng
  `data/signals/`, mã khác dùng `data/signals/<SYMBOL>/`. Xóa mã không xóa manifest hay sổ tín
  hiệu: thêm lại thì tiếp tục đúng sổ cũ, không phát lại tín hiệu.

## Thêm mã

1. Nhập mã (vd. `SOLUSDT`) → **Kiểm tra trên Binance**: phải là PERPETUAL, TRADING, quote USDT.
2. Nhập mốc H1/H4 (UTC, giờ mở của một nến, đủ nến warm-up sau mốc) → dashboard tạo manifest
   (DOW-20: ghi một lần, không bao giờ ghi đè; mốc đã có manifest bị khóa trên giao diện).
3. Mỗi mã có kiểm định ATR riêng trong manifest trước khi được phát tín hiệu.

Khi Binance cấm IP (HTTP 418/429), nút kiểm tra/tạo manifest báo "Binance refused / rate
limited" và không ghi gì; đợi hết lệnh cấm rồi thử lại.

## An toàn request

Mọi thay đổi cần header `X-Goldbot-Request: 1`, JSON, `Origin` cùng nguồn và `expected_revision`
(người sửa cũ nhận 409). `Host` phải là địa chỉ loopback (chống DNS rebinding). Giao diện chỉ dùng
`textContent`, CSP chặn script/style inline.
