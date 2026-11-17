# Market Data Engine (Context 02)

Tầng dữ liệu thị trường của Gold Trading Signal Bot: nến H1/H4 **đã đóng**, UTC, đã kiểm tra
chất lượng; giá Bid/Ask live có trạng thái rõ ràng; thông tin symbol; ATR theo SWING-016.
Package: [`src/gold_forecast/market_data/`](../src/gold_forecast/market_data/). Tầng này **không**
phân tích (không Swing/Dow/Trendline/Signal).

> **Signal-only.** MetaTrader 5 chỉ là nguồn dữ liệu read-only. Code chỉ gọi các hàm đọc
> (`initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`,
> `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range`, `copy_rates_from_pos`).
> Không có hàm đặt/sửa/đóng lệnh nào (ARCH-001…008, ENG-53). Test tĩnh
> [`tests/test_trading_safety.py`](../tests/test_trading_safety.py) quét toàn repository để bảo đảm điều này.
> Module không cần quyền giao dịch.

## 1. Cấu trúc

| File | Vai trò |
|---|---|
| `models.py` | `Timeframe`, `Candle`, `CandleSeries`, `SymbolSpecification`, `MarketQuote`, `RawTick`, `CandleValidationResult`, trạng thái `DataStatus` / `QuoteStatus` |
| `timeframes.py` | Quy tắc nến đã đóng, lưới nến theo giờ server, đồng bộ H1/H4 (`synchronize`, `latest_closed_h4_for_h1`) |
| `validation.py` | `validate_candles` (mã lỗi rõ ràng), phân loại gap, kiểm tra dữ liệu cũ, `evaluate_quote` |
| `atr.py` | `true_range`, `calculate_atr` (SMA của True Range – SWING-016) |
| `adapters.py` | Interface `MarketDataSource`; `MT5MarketDataSource` (read-only); `ReplayMarketDataSource` (phát lại dữ liệu lịch sử) |
| `service.py` | `MarketDataService` – interface duy nhất cho các engine sau |
| `settings.py` | `MarketDataSettings` (đọc và kiểm tra config) |
| `manifest.py` | `AnalysisManifest` – mốc khởi tạo cố định (DOW-20, SWING-015), chỉ mô hình + lưu/đọc; `new_manifest` mặc định warm-up `DEFAULT_WARMUP_BARS = 250` |

Tái sử dụng (ENG-02): `data/mt5_client.py` (`MT5Client`, `BrokerClock`), `data/quality.py`
(`GapRules`, `bar_duration`), `data/collect.py` + `data/storage.py` (cập nhật incremental, merge
không mất nến, ghi atomic). Không thêm dependency mới, không thêm database.

## 2. Cấu hình MT5 và symbol

1. Cài đặt: `pip install -e ".[dev,mt5]"` (MetaTrader5 chỉ có wheel Windows).
2. Mở terminal MetaTrader 5 và đăng nhập. Mặc định Python gắn vào tài khoản đang đăng nhập;
   biến `MT5_*` trong `.env` là tùy chọn (mẫu: `.env.example`). Mật khẩu không bao giờ được log.
3. Giờ server của broker (bắt buộc, ENG-20): `data.broker_timezone` /
   `data.broker_time_offset_hours` trong `configs/base.yaml`. Giá trị `null` → từ chối chạy.
   Xác minh bằng `python scripts/01_collect_data.py --check-only`. Hiện tại: `Europe/Athens`, offset 0
   (MetaQuotes-Demo, xác minh 2026-11-13; xác minh lại trên terminal thật 2026-11-17: UTC+2 trong
   tháng 11, H1 gom theo khối 4h giờ server trùng 100% với H4 của broker).
4. Symbol: `configs/market_data.yaml` → `symbol` (`null` = dùng `data.symbol` của `base.yaml`), hoặc
   tham số `--symbol`. Broker có thể dùng `XAUUSDm`, `XAUUSD.a`, `GOLD`…: nếu tên không tồn tại,
   hệ thống liệt kê tên gần giống nhưng **không bao giờ tự chọn**. Symbol ẩn được tự thêm vào Market Watch.
5. Các tham số khác (`configs/market_data.yaml`):

| Khóa | Mặc định | Ghi chú |
|---|---|---|
| `timeframes` | `[H1, H4]` | H4 tải **trực tiếp** từ broker (DEC-PACK §5), không gộp từ H1 |
| `history.latest_bars` | H1: 1000, H4: 1000 | Số nến mỗi lần làm mới. Không quyết định mốc phân tích (DOW-20) |
| `connection.max_attempts` | 3 | Số lần thử tối đa (kết nối / lấy dữ liệu); không bao giờ thử vô hạn |
| `connection.retry_delay_seconds` | 2.0 | |
| `connection.verify_broker_clock` | true | So giờ server cấu hình với tick mới nhất khi kết nối |
| `quote.max_age_seconds` | **null** | UNRESOLVED (Q-074). Khi `null`, mọi quote là `FRESHNESS_UNKNOWN` = không hợp lệ (fail closed, ENG-15) |
| `atr.period`, `atr.method` | 14, `sma_true_range` | SWING-016 (LOCKED). Phương thức khác (vd. Wilder) bị từ chối khi load |

Timeout: `initialize()` dùng `MT5_TIMEOUT_MS` (mặc định 60 000 ms). Các lệnh đọc dữ liệu của gói
MetaTrader5 là đồng bộ, không có tham số timeout – không thể ngắt an toàn từ Python; khi terminal
không trả lời (lỗi IPC `-10001…-10005`) client được đánh dấu mất kết nối và service kết nối lại
trong giới hạn `max_attempts`, sau đó báo `MarketDataUnavailableError`.

## 3. Lấy nến

```python
from gold_forecast.config import load_config, load_market_data_config
from gold_forecast.data.mt5_client import MT5Client, MT5Credentials
from gold_forecast.market_data import MarketDataService, MarketDataSettings, MT5MarketDataSource

settings = MarketDataSettings.from_config(load_config(), load_market_data_config())
source = MT5MarketDataSource(MT5Client(MT5Credentials.from_env()), settings.broker_clock())
with MarketDataService(source, settings) as md:
    spec = md.get_symbol_info()  # digits, point, trade_tick_size, price_source
    h1 = md.get_latest_closed_candles("H1", 300)  # CandleSeries: chỉ nến đã đóng, đã kiểm tra
    last_h4 = md.get_latest_closed_candle("H4")  # Candle
    hist = md.get_historical_candles("H1", start, end)
    view = md.get_multi_timeframe_view()  # H1 + H4 nhìn thấy tại cùng một thời điểm
    quote = md.get_current_quote()  # MarketQuote; chỉ dùng khi quote.is_valid
```

- `get_latest_closed_candles` xin thêm 1 nến (vì MT5 trả cả nến đang hình thành ở vị trí 0), bỏ nến
  chưa đóng, rồi kiểm tra. Ít hơn số nến yêu cầu → `INSUFFICIENT` (không giả định có đủ lịch sử).
- Dữ liệu không đạt kiểm tra → `MarketDataQualityError` (mang `result` với danh sách mã lỗi).
  Dữ liệu lỗi **không bao giờ** được trả về như dữ liệu hợp lệ.
- `CandleSeries.frame` là `DataFrame` chuẩn của dự án (index `time` UTC = giờ mở nến; cột
  `open, high, low, close, tick_volume, spread, real_volume`). Hợp đồng được kiểm tra ngay khi tạo
  (Prompt #04): index UTC, tăng dần, không trùng, nến cuối đã đóng tại `as_of`, `quality` dùng được
  (`OK`/`WARNING`) và đúng symbol/timeframe – vi phạm → `ValueError`, kể cả khi engine sau tự dựng series. `Candle` là một dòng, có
  `open_time` (= `timestamp_utc`), `close_time`, `spread_points`, `is_closed`, khóa `(symbol, timeframe, open_time)`.
- Thời điểm đánh giá `now` có thể truyền vào mọi hàm (mặc định: đồng hồ UTC). Replay lịch sử dùng
  `ReplayMarketDataSource(symbol, frames, now=T)` với cùng service → cùng `T` cho cùng dữ liệu.

**Cập nhật lịch sử lưu trữ**: `md.sync_history("H4")` (hoặc `--sync` của script) cập nhật
`data/raw/<symbol>_<tf>.{parquet,csv,meta.json}` theo kiểu incremental qua `data/collect.py`
(tải lại một đoạn chồng lấn, merge không làm mất nến đã có, ghi atomic) và lưu spec symbol vào
`data/raw/<symbol>_<tf>.symbol.json`. Spec khác spec đã lưu → từ chối (không trộn dữ liệu khác lưới giá).
Mất kết nối giữa chừng → thử lại trong giới hạn `connection.max_attempts` (kết nối lại giữa các lần);
mỗi lần thử đọc lại file đã lưu và chỉ ghi khi toàn bộ phần tải mới đã qua kiểm tra, nên không mất,
không trùng nến; hết số lần thử → `MarketDataUnavailableError`, file dữ liệu, metadata, spec và manifest
giữ nguyên. Lỗi dữ liệu (OHLC sai, metadata khác broker) **không** được thử lại.

## 4. Quy tắc nến đã đóng và timestamp

- Nến mở lúc `t` đã đóng tại `T` khi và chỉ khi `t + độ dài nến <= T` (ENG-21, ENG-22). Nến cuối của
  phản hồi MT5 **không** được mặc định là đã đóng. Nến có `t > T` (sai đồng hồ) bị báo `future_timestamp`.
- Mọi timestamp là UTC tz-aware. Giờ nến **và** giờ tick của MT5 là giờ server, đổi qua
  `BrokerClock` (ENG-20, Q-092). Timestamp naive hoặc không phải UTC bị từ chối.
- Lưới nến kiểm tra theo **giờ server**: H4 mở lúc 00/04/08/12/16/20 giờ server = 22:00Z/02:00Z…
  (mùa đông, UTC+2) hoặc 21:00Z/01:00Z… (mùa hè, UTC+3). Nến H4 chỉ đóng tại ranh giới của chính nó;
  một nến H1 mới **không** chứng minh nến H4 đã đóng.
- Nến thứ Sáu kết thúc giao dịch sớm vẫn dùng giờ đóng danh nghĩa → chỉ trễ, không bao giờ nhìn trước
  (ví dụ thật 2026-07-03: nến H1 cuối 20:00 giờ server chỉ dùng được từ 18:00Z; nến H4 20:00 giờ server
  từ 21:00Z). Tuần DST Mỹ/EU lệch nhau: giờ server của nến H1 dịch 1 giờ (00..22 thay vì 01..22), H4 vẫn
  ở 00/04/…/20 giờ server – có test riêng (`tests/test_market_data_boundaries.py`).
- Đồng bộ H1/H4: tại thời điểm đánh giá `T` (thường là giờ đóng của một nến H1), chỉ nến H4 có
  `close_time <= T` được thấy (`synchronize`, `latest_closed_h4_for_h1`). Test cắt dữ liệu xác nhận:
  dữ liệu thấy tại `T` giống hệt nhau dù có hay không có nến sau `T` (ENG-31).

## 5. Kiểm tra chất lượng

`validate_candles` không bao giờ sửa giá (ENG-24, SWING-020). Mã lỗi:

| Mã | Chặn? | Ý nghĩa |
|---|---|---|
| `missing_columns`, `invalid_index`, `naive_timestamp`, `non_utc_timezone` | Có | Sai cấu trúc / timezone |
| `missing_values` | Có | NaN / Inf |
| `duplicate_timestamp` | Có | Trùng giờ mở (trùng y hệt được bỏ trước bằng `drop_identical_duplicates`; trùng mâu thuẫn → lỗi) |
| `non_increasing_timestamp` | Có | Không tăng dần |
| `non_positive_price`, `high_below_open_close`, `low_above_open_close`, `high_below_low` | Có | OHLC sai |
| `negative_volume` | Có | Volume / spread âm |
| `off_grid` | Có | Không nằm trên lưới nến giờ server (sai giờ broker?) |
| `future_timestamp`, `unclosed_candle` | Có | Nến chưa đóng tại thời điểm đánh giá |
| `empty` / `insufficient_bars` | Trạng thái `EMPTY` / `INSUFFICIENT` | Không có / không đủ nến |
| `stale_data` | Trạng thái `STALE` | Dữ liệu không cập nhật khi thị trường đang mở (SWING-023) |
| `unclassified_gap`, `long_unclassified_gap`, `zero_tick_volume` | Không (`WARNING`) | Ghi nhận, vẫn dùng được |

- **Gap**: khoảng từ giờ đóng của một nến tới giờ mở nến kế tiếp. Chỉ là "nghỉ hợp lệ" khi **mọi giờ**
  trong khoảng đó thuộc lịch nghỉ của broker (`quality.daily_break_hours`, `weekly_close_hour`,
  `weekly_open_hour`); ngược lại là `unclassified`. Kiểm tra cả khoảng (không chỉ giờ mở của nến thiếu)
  giúp H4 đúng: thiếu nến H4 00:00 thứ Hai (chứa 01:00–04:00 giao dịch) **không** bị coi là cuối tuần.
  Gap không bao giờ được lấp (ENG-23).
- **Dữ liệu cũ** (chỉ với yêu cầu "latest"): số giờ thị trường mở theo lịch broker mà các nến *đáng lẽ
  đã đóng* bị thiếu (từ giờ đóng của nến cuối tới giờ mở nến đang hình thành) lớn hơn
  `quality.max_unexpected_gap_hours` (3 h) → `STALE`, fail closed. Diễn giải này là PROPOSED (D-012).
  Ngày lễ không có trong lịch broker nên cũng cho `STALE` (an toàn; ví dụ Good Friday 2026-04-03).
  Thứ Sáu đóng sớm ≤ 3 giờ mở trước giờ đóng thường (các trường hợp thật 2025–2026) không gây `STALE`;
  sớm hơn → `STALE` tới khi thị trường mở lại.
- **Lịch sử chưa đồng bộ khi terminal vừa khởi động** (quan sát thật 2026-11-17, Q-097): lần đọc đầu có thể
  trả H1 cũ (bị `STALE` chặn) hoặc H4 thủng giữa chuỗi (chỉ `WARNING`, ATR sai). Trước khi có quyết định
  Q-097, engine sau nên coi `series.quality.has("long_unclassified_gap")` trong dữ liệu live là cần đọc lại.

## 6. ATR

- SWING-016 (LOCKED): `TR = max(H−L, |H−prevClose|, |L−prevClose|)`, `ATR = SMA của 14 TR gần nhất`.
  **Không** dùng Wilder RMA (prompt chỉ đề xuất Wilder khi đặc tả chưa chọn – SWING-016 đã chọn SMA).
  `features/indicators.atr` (Wilder, của giai đoạn ML) **không** được dùng.
- `prevClose` là close của nến **thực** liền trước, kể cả qua cuối tuần/gap (SWING-023). Nến đầu tiên
  không có TR; ATR hợp lệ đầu tiên ở nến thứ 15. Trước đó là NaN – không tạo ATR giả.
- Mỗi cửa sổ được tính độc lập → cùng dữ liệu cho kết quả giống hệt nhau từng bit, không phụ thuộc
  điểm bắt đầu dataset, và nến tương lai không làm đổi giá trị quá khứ.
- ATR H1 chỉ tính từ nến H1, ATR H4 từ nến H4 (`AtrResult.timeframe`; yêu cầu sai timeframe bị từ chối).
- ATR = 0 hoặc NaN không dùng được (`is_usable_atr`, SWING-020). Không làm tròn ATR.
- **Parity với MT5 chưa được kiểm chứng** (`parity_status = "UNVERIFIED"`, SWING-017). Test hiện có so
  với số tính tay và với một bản port độc lập của thuật toán `ATR.mq5`, **không** phải với dữ liệu xuất
  từ terminal. Live alert vẫn tắt cho tới khi kiểm thử SWING-017 (≥ 500 giá trị thực) đạt.

## 7. Spread và giá

- `Candle.spread_points`: spread MT5 lưu kèm nến lịch sử, đơn vị **point**, chỉ là giá trị tóm tắt theo
  nến – không chính xác như spread theo tick. Đổi sang giá: `spec.points_to_price(points)`.
- `MarketQuote.spread = ask − bid` (giá), `spread_points` theo `point` của symbol (không hardcode).
- Quote thiếu → `MISSING`; giá không hợp lệ hoặc `ask < bid` → `INVALID_PRICES`; quá cũ → `STALE`;
  thời gian tick vượt đồng hồ máy → `CLOCK_SKEW`; chưa cấu hình tuổi tối đa → `FRESHNESS_UNKNOWN`.
  Không bao giờ thay spread bằng 0 hoặc tự tạo giá. Chỉ `VALID` được dùng (RISK-008).
- `SymbolSpecification`: `digits`, `point`, `trade_tick_size` (> 0, `point` có thể khác `tick_size`),
  `price_source` từ `chart_mode` (bid/last – DOW-18), `spec_hash`.

## 8. Interface cho Context 03 (Swing)

Tất cả export từ `gold_forecast.market_data`:

| Cần | Dùng |
|---|---|
| Nến đã đóng, UTC, đã kiểm tra | `MarketDataService.get_latest_closed_candles` / `get_historical_candles` / `get_multi_timeframe_view` → `CandleSeries` |
| Replay không look-ahead | `ReplayMarketDataSource(symbol, frames, now=T)` + `set_now(T)`; `latest_closed_h4_for_h1` cho H4 tại mỗi giờ đóng H1 |
| ATR SWING-016 | `calculate_atr(series, 14)` → `AtrResult` (`values`, `value_at`, `first_valid_time`, `parity_status`) |
| ATR dùng được (SWING-020) | `is_usable_atr(value)` – NaN, ≤ 0 → không |
| `tick_size` (SWING-009/019) | `get_symbol_info().trade_tick_size` (MT5 thật: 0.01), `point`, `digits`, `price_source` |
| Mốc khởi tạo (DOW-20, SWING-015/022) | `new_manifest(...)` (warm-up mặc định 250), `save_manifest` (không ghi đè), `load_manifest`, `data_snapshot_id`, `AnalysisManifest.live_alerts_allowed` |

## 9. Chạy thử

```powershell
python scripts/10_market_data.py                  # spec, nến đóng mới nhất H1/H4, ATR, quote (không ghi file)
python scripts/10_market_data.py --bars 50 --symbol XAUUSDm
python scripts/10_market_data.py --sync           # cập nhật data/raw H1 + H4 incremental
pytest tests/test_market_data_*.py tests/test_trading_safety.py   # unit test, không cần MT5
pytest --run-mt5 tests/integration                # opt-in: cần terminal MT5 đang đăng nhập
```

Unit test dùng `tests/fakes.py::FakeMT5` (giờ server, tick, `copy_rates_from_pos`, mất kết nối IPC) và
`ReplayMarketDataSource`; không cần tài khoản broker hay Internet.

## 10. Giới hạn của dữ liệu MT5

- Lịch sử bị giới hạn bởi broker và "Max. bars in chart" của terminal; chia nhỏ yêu cầu không vượt qua giới hạn này.
- Bar và tick time là giờ server; phải cấu hình đúng `broker_timezone` (sai → `off_grid` / lệch giờ).
- `copy_rates_from_pos(…, 0, n)` trả cả nến đang hình thành.
- Spread của nến lịch sử là giá trị tóm tắt; không có tick lịch sử trong replay (quote `MISSING`).
- Không có lịch ngày lễ của broker: gap ngày lễ là `unclassified` (cảnh báo trong lịch sử, `STALE` khi live).
- Nến thứ Sáu đóng sớm hơn giờ danh nghĩa (chỉ gây trễ).
- Các lệnh đọc của gói MetaTrader5 là đồng bộ; không có timeout theo lệnh.
- Đã chạy với terminal thật (MetaQuotes-Demo, 2026-11-17): `pytest --run-mt5` 6/6, `--sync` H1 + H4 PASS.
  Chỉ một broker được kiểm tra; parity ATR với `iATR` vẫn UNVERIFIED (SWING-017).
- Ngay sau khi terminal khởi động, lịch sử có thể chưa đồng bộ (Q-097).
