# Dashboard quản lý bot (DEC-OPS-002)

Giao diện web chạy **tiến trình riêng** cạnh bot (`scripts/12_paper_run.py`). Nó chỉ:

- đọc trạng thái **thật** của bot: khóa OS `data/signals/paper_run.lock`, heartbeat
  `data/runtime/bot_status.json` (+ kiểm tra PID), và log của bot bản cũ (`logs/paper_run_*.log`);
- sửa danh sách mã `data/runtime/symbols.json` (thêm, sửa ghi chú/mốc, tạm dừng/tiếp tục, xóa);
- kiểm tra mã trên Binance USDⓈ-M `exchangeInfo` và tạo manifest H1/H4 từ nến công khai.

Nó **không bao giờ** khởi động/dừng bot, không đặt/sửa/hủy/đóng lệnh, không gửi Telegram, không
đọc `.env`, và chỉ lắng nghe trên loopback (không có đăng nhập).

## Chạy

```powershell
python scripts/14_management_dashboard.py            # http://127.0.0.1:8765
python scripts/14_management_dashboard.py --check-only   # in trạng thái một lần, không mở server
```

Cấu hình: `configs/management.yaml` (cổng, số mã tối đa, ngưỡng heartbeat, glob log).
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
