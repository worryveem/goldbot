# Telegram Notification Engine V1.1 (Context 09)

Tầng cuối của chuỗi `Market Data → Swing → Dow → Trendline → Entry → Risk → Signal → Telegram`.
Nhận quyết định `READY` của Signal Engine, định dạng tin, gửi qua Telegram Bot API, theo dõi giao nhận
(chống gửi trùng, retry, hạn gửi). **Chỉ gửi tin đi**: không nhận lệnh, không đặt/sửa/hủy lệnh, không
kết nối tài khoản broker hay sàn (TG-01, TG-06, ARCH-001…008, ENG-56).

- Rule: TG-01…06, TG-08…10, **TG-11…TG-17** ([DEC-TG-001](decisions/DEC-TG-001.md), chủ dự án 2026-11-21), SIGNAL-003/004, LEV-001…004.
- Thiết kế kỹ thuật: [D-020](DECISIONS.md) (PROPOSED – Q-112). Hợp đồng dữ liệu: [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §9.1, §9.2.
- Code: `src/gold_forecast/notify/`. Config: `configs/notify.yaml`. Bí mật: `.env` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_IDS`).
- Trạng thái: **OFFLINE FUNCTIONAL – LIVE BLOCKED** (xem mục 8).

## 1. Luồng xử lý

```text
SignalDecision (READY, từ SignalEngine.process / SignalLedger.ready())
   │  eligibility.assess_eligibility   – thuần: READY? định danh khớp? symbol có spec? quote live?
   │                                     enabled? hạn gửi đã chốt và chưa quá?
   ▼
formatter.format_signal_message        – thuần: văn bản theo TG-02/03/10/13…16, không tính lại gì
   ▼
service.NotificationService.handle     – mỗi đích: bản ghi cuối? chờ retry? hết lượt?
   │      claim SENDING (ghi file) → transport.send_message → ghi kết quả
   ▼
transport.BotApiTransport              – POST https://api.telegram.org/bot<token>/sendMessage
store.DeliveryStore                    – telegram_deliveries.json (+ .jsonl) trong paths.signals_dir
```

Telegram **không** tái tính Dow, Entry, SL/TP, R:R, leverage, tuổi quote hay parity ATR: các cổng này đã
nằm trong kết luận `READY` của Signal Engine (SIGNAL-004, SWING-017). Tầng này chỉ từ chối thứ không phải
`READY`, thứ mâu thuẫn với contract, và thứ quá hạn gửi.

## 2. API

```python
from gold_forecast.config import get_path, load_config, load_env
from gold_forecast.notify import DeliveryStore, build_notification_service, load_telegram_settings

load_env()  # .env -> os.environ (ENG-40)
settings = load_telegram_settings()  # configs/notify.yaml, giá trị LOCKED kiểm tra khi load
store = DeliveryStore(get_path(load_config(), "signals_dir"))
service = build_notification_service(settings=settings, spec=symbol_spec, store=store)
# enabled=false -> service không bao giờ gửi, không đọc bí mật
# enabled=true  -> đọc token + chat ids; thiếu/sai -> TelegramConfigError (chỉ nêu tên biến)

processing = signal_engine.process(touch, processed_at=now_utc, persist=signal_store.record)
if processing.is_new and processing.decision.deliverable:
    service.handle(processing.decision)  # NotificationOutcome
service.handle_many(signal_engine.ledger.ready())  # sau restart / mỗi nhịp poll: không gửi lại
```

- `NotificationService(settings=, spec=, transport=, destinations=, store=, state=, clock=, secrets=)` – dùng trực tiếp trong test với `FakeTelegramTransport` và đồng hồ giả.
- `NotificationOutcome`: `signal_id`, `eligibility` (`reasons`, `deadline_at`), `results` (mỗi đích một `DestinationResult`: `destination_ref`, `action`, `record`, `send_result`), `format_error`, `sent`, `transport_calls`.
- `DispatchAction`: `SENT`, `RETRY_SCHEDULED`, `FAILED`, `EXPIRED`, `ALREADY_FINAL`, `WAITING`.
- `IneligibleReason`: `notifications_disabled`, `invalid_event`, `not_ready`, `signal_missing`, `identity_mismatch`, `symbol_not_configured`, `not_live_quote`, `delivery_deadline_unresolved`, `clock_before_processing`, `delivery_deadline_passed`.
- `spec` = `SymbolSpecification` tin cậy của symbol tín hiệu (chỉ dùng `symbol`, `trade_tick_size`).

## 3. Nội dung tin (TG-02, TG-03, TG-10, TG-13…TG-16)

Ví dụ từ fixture offline (scenario E, **không** phải giá live):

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

| Dòng | Nguồn | Quy tắc |
|---|---|---|
| `XAUUSD \| H1 \| BUY` | `signal.symbol`, `signal.timeframe` (H1 / M15), `signal.side` | TG-02, TG-03 sửa bởi M15-003 (DEC-M15-001) |
| `Xu hướng` | `signal.trend_label` (UPTREND / DOWNTREND, phải khớp chiều) | TG-02 |
| `Entry` | `entry_low` làm tròn **xuống**, `entry_high` làm tròn **lên** theo `trade_tick_size` | TG-14 (Q-111) |
| `SL`, `TP` | `sl_price`, `tp_price` – đã trên lưới tick (RISK-016); lệch lưới → lỗi, không gửi | TG-14 |
| `R:R` | `signal.rr` (= `rr_net`), 2 chữ số, làm tròn xuống | TG-15 |
| `Leverage` | `⌊leverage_theoretical⌋`x; < 1 / không hữu hạn → `N/A`; không trần sàn | TG-15, LEV-004 |
| `ID` | `signal_id` (= khóa idempotent; nhận diện tin trùng) | TG-13, TG-11 |
| `Time` | `touched_at` (lúc quote chạm), UTC, `YYYY-MM-DD HH:MM` | TG-13 |
| cảnh báo | cố định + `price_source_label` (config) | TG-13, TG-16 |

Timeframe chỉ ở dòng đầu (M15-003, DEC-M15-001). **Không** có phương pháp Entry (nguồn), khung lọc H4, trạng thái, lý do, id nội bộ (TG-03; prompt #17 đề
nghị hiển thị phương pháp và H4/H1 – xung đột với TG-03 LOCKED, giữ TG-03, DEC-TG-001 §3).

Văn bản thuần, không `parse_mode` (D-020): Telegram không phân tích Markdown/HTML, nên `<b>`, `*`, `_`,
`[`, `&`, emoji, tiếng Việt được gửi nguyên văn, không cần escape. Ký tự điều khiển hoặc nhãn > 32 ký tự
→ `MessageFormatError`. Thứ tự SL/Entry/TP sau làm tròn sai, tin > 4096 ký tự → lỗi, không gửi tin thiếu.

Nhãn `price_source_label` (`MT5`) và `leverage_exchange_label` (`Binance`) nằm trong `configs/notify.yaml`;
hợp đồng (`XAUUSDT`) từ `signal.leverage.contract` (`futures_leverage.contract`). Không hardcode symbol, sàn
hay nguồn – Prompt #23 chỉ đổi config.

## 4. Giao nhận (TG-05, TG-11, TG-17)

Định danh tách biệt:

| Định danh | Ai tạo | Ý nghĩa |
|---|---|---|
| `signal_id` | Signal Engine (SIGNAL-001) | Một tín hiệu / setup; không đổi ở đây |
| `delivery_id` | `dlv_` + sha256(signal_id \| `trade_signal` \| `telegram` \| `destination_ref`) | Một lần giao tới một đích – xác định, giống nhau sau restart/replay |
| `destination_ref` | `dst_` + sha256(`telegram` \| chat_id) | Bút danh của đích (chat id không vào file/log) |
| `message_id` | Telegram | Bằng chứng gửi thành công |

Trạng thái (`DeliveryStatus`): `SENDING` → `DELIVERED` | `RETRY_WAIT` | `FAILED` | `EXPIRED`. Ba trạng thái
cuối không bao giờ bị ghi đè; bản ghi cuối = không gửi lại (polling, retry, restart, replay).

Một lần thử: (1) ghi claim `SENDING` (attempts + 1) – ghi lỗi → **không gửi**; (2) gọi API; (3) ghi kết quả:

| Kết quả (`SendOutcome`) | Khi nào | Trạng thái mới |
|---|---|---|
| `DELIVERED` | 2xx + `ok: true` + `message_id` nguyên dương (HTTP 200 một mình **không** đủ) | `DELIVERED` |
| `PERMANENT` | 400 / 401 / 403 / 404, 4xx khác, 3xx (không theo redirect) | `FAILED` (không retry) |
| `RATE_LIMITED` | 429 (`parameters.retry_after`) | `RETRY_WAIT` sau `max(backoff, retry_after)` |
| `TRANSIENT` | 5xx, `ok: false` không mã, kết nối bị từ chối, DNS – chắc chắn chưa tới Telegram | `RETRY_WAIT` sau backoff |
| `UNKNOWN` | timeout, reset, phản hồi thành công hỏng, transport ném lỗi – **có thể đã gửi** | `RETRY_WAIT` (+1 `unknown_outcomes`) |

Backoff TG-17: 5 s sau lần 1, 10 s sau lần 2; lần 3 thất bại → `FAILED attempts_exhausted`. Lần kế tiếp rơi
sau hạn gửi → `EXPIRED`. Mỗi lần gọi `handle` thử tối đa **một** lần mỗi đích, không ngủ, không vòng lặp; chưa
tới `next_attempt_at` → `WAITING` (runtime Context 11 gọi lại theo nhịp poll).

Hạn gửi TG-11: `now − processed_at ≤ telegram.delivery.max_delay_seconds` (gồm bằng). `null` (repo) → không gửi
gì. Quá hạn trước lần thử đầu → bản ghi `EXPIRED` (attempts 0), không gửi.

### Bảo đảm và cửa sổ trùng (trung thực)

- **At-least-once trong hạn gửi, không exactly-once.** Telegram Bot API không có khóa idempotent; không có giao
  dịch chung giữa "gửi" và "ghi file".
- Crash / lỗi ghi **sau** khi Telegram nhận, **trước** khi `DELIVERED` được ghi: trong cùng tiến trình, trạng
  thái trong bộ nhớ đã là `DELIVERED` → không gửi lại; sau restart, file còn `SENDING` → tính là kết quả không rõ
  và **gửi lại** nếu còn lượt và còn hạn → tin trùng mang cùng dòng `ID: sig_…` để người nhận nhận diện.
- Timeout cũng là kết quả không rõ → retry có thể tạo trùng. Số lần không rõ lưu ở `unknown_outcomes`.
- Crash **trước** khi gọi API (claim chưa ghi được): không gửi gì; lần sau gửi bình thường.
- Crash **sau** khi ghi `DELIVERED`: không bao giờ gửi lại.
- Một instance service có khóa (nhiều luồng cùng gọi → một lần gửi). **Một tiến trình ghi** cho mỗi thư mục
  store (không khóa file) – chạy hai tiến trình cùng store có thể gửi trùng.
- Bản ghi giao nhận nằm ở file riêng; `signal_ledger.json` không bao giờ bị sửa (SIGNAL-003).

## 5. Cấu hình (`configs/notify.yaml`, mục `telegram`)

| Khóa | Giá trị repo | Loại |
|---|---|---|
| `enabled` | `false` | công tắc kỹ thuật – `false` → không gửi, không đọc bí mật |
| `delivery.max_delay_seconds` | `null` | TG-11 – chưa chốt → không gửi (chốt cùng Q-074) |
| `delivery.semantics` / `max_attempts` / `backoff_base_seconds` / `backoff_factor` / `honor_retry_after` | `at_least_once_with_deadline` / 3 / 5.0 / 2.0 / true | LOCKED (TG-11, TG-17) |
| `transport`, `channel`, `api_base_url` | `bot_api_https_stdlib`, `telegram`, `https://api.telegram.org` | TG-12 (URL: chỉ `https://host`) |
| `parse_mode` | `plain_text` | D-020 |
| `request_timeout_seconds` | 10 | kỹ thuật (D-020) |
| `secrets.token_env` / `chat_ids_env` | `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_IDS` | tên biến, không phải giá trị |
| `format.*` | xem file | LOCKED TG-13…TG-16; `price_source_label`, `leverage_exchange_label` là nhãn |

Giá trị LOCKED khác → `TelegramConfigError` (ENG-52); thiếu khóa → lỗi (ENG-15).

## 6. Bảo mật (ENG-40, ENG-41)

- Token và chat id chỉ trong `.env` (mẫu rỗng trong `.env.example`); không bao giờ trong config, Git, log, file store, `repr`, thông báo lỗi.
- Token nằm trong đường dẫn URL nên: không theo redirect; lỗi chỉ gồm mã + `description` của Telegram đã che token/chat id; không chép chuỗi ngoại lệ; `BotApiTransport` / `TelegramCredentials` che giá trị trong `repr`.
- Kiểm tra định dạng: token `<số>:<30–64 ký tự>`, chat id số nguyên có dấu hoặc `@tên_kênh`, không trùng; so khớp toàn chuỗi (ký tự xuống dòng thừa bị từ chối).
- Đích chỉ từ `.env`, không bao giờ từ tín hiệu/dữ liệu thị trường; không tự theo `migrate_to_chat_id`.

## 7. Kiểm thử và lệnh

```powershell
pytest tests/test_notify_formatter.py tests/test_notify_eligibility.py tests/test_notify_transport.py tests/test_notify_service.py tests/test_notify_pipeline.py tests/test_notify_safety.py
python scripts/11_telegram.py            # kiểm tra cấu hình + bí mật (offline, không in giá trị)
python scripts/11_telegram.py --preview  # xem trước tin của các READY trong sổ Signal (không gửi)
```

Test dùng `FakeTelegramTransport` / opener giả và fixture `no_network` (chặn socket + `urlopen`); không test nào
gửi tin thật (ENG-63). Fixture: `tests/notify_fixtures.py` (`LIVE_SIM` = `enabled: true` + hạn gửi 60 s – **chỉ
mô phỏng**).

## 8. Trạng thái live

**LIVE BLOCKED.** Không tin nào được gửi với cấu hình repo:

1. `telegram.enabled: false` (mặc định). Hạn gửi TG-11 `delivery.max_delay_seconds: 120` (chủ dự án 2026-12-03, DEC-OPS-001).
2. `READY` cần: phí 0,05 %/chiều (Q-108), `quote.max_age_seconds: 15` (Q-074), parity ATR `PASSED` trong manifest (SWING-017).
3. Chưa có token/chat thật; **chưa chạy smoke test Telegram live** (cần chủ dự án cho phép).
4. Runtime: paper run poll mỗi 30 s (`quote.poll_interval_seconds`, Q-074).

## 9. Smoke test Telegram (bước riêng của chủ dự án)

`python scripts/13_telegram_smoke_test.py --confirm` (logic: `notify/smoke.py`) gửi **đúng một** tin cố định ("... smoke test. This is NOT a trading signal ...") tới mỗi chat trong `TELEGRAM_CHAT_IDS`, bằng `TELEGRAM_BOT_TOKEN` và cùng `BotApiTransport` của runtime. Một lần thử mỗi đích, **không retry**; không tạo tín hiệu, không ghi sổ Signal / store giao nhận / trạng thái chiến lược. Từ chối (exit 2, không request) khi config sai, thiếu/sai token hoặc chat id, `telegram.enabled: false` hoặc thiếu `--confirm`. Exit 0 = mọi đích `DELIVERED`, 1 = có đích không xác nhận. Token và chat id không bao giờ được in (đích hiện dạng `dst_…`, lỗi đã che). Test: `tests/test_notify_smoke.py` (không mạng).
