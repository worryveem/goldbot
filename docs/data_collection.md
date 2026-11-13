# Thu thập dữ liệu XAUUSD H1 từ MetaTrader 5

Tài liệu cho **bước 01** của pipeline: tải nến lịch sử từ MetaTrader 5 (MT5), kiểm tra chất lượng và lưu vào `data/raw/`. Bước này **chỉ đọc dữ liệu**: không tạo feature, không tạo target, không gửi lệnh giao dịch (`order_send` không bao giờ được gọi).

## 1. Luồng chạy

```text
python scripts/01_collect_data.py [--symbol] [--start] [--end] [--full-refresh | --check-only]
  │
  ├─ load .env + configs/base.yaml        → CollectionSettings (data/collect.py)
  ├─ MT5Client.connect()                  → MetaTrader5.initialize()   (data/mt5_client.py)
  │     (try/finally: luôn gọi shutdown())
  ├─ resolve_symbol()                     → symbol_info / symbol_select / gợi ý symbol tương tự
  ├─ verify_broker_clock()                → so giờ server (tick mới nhất) với cấu hình
  ├─ đọc file cũ + metadata (nếu có)      → kiểm tra cùng nguồn (data/storage.py)
  ├─ fetch_rates() theo chunk             → copy_rates_range, giờ server → UTC
  ├─ drop_unclosed_candles()              → bỏ nến chưa đóng (data/quality.py)
  ├─ merge_candles()                      → gộp với dữ liệu cũ, không trùng
  ├─ validate_ohlcv()                     → QualityReport: lỗi nghiêm trọng / cảnh báo
  │     lỗi nghiêm trọng → dừng, KHÔNG ghi file
  └─ save_dataset()                       → .parquet, .csv, .meta.json (ghi atomic)
```

| File | Vai trò |
|---|---|
| `src/gold_forecast/data/mt5_client.py` | Kết nối MT5, kiểm tra symbol, quy đổi giờ server ↔ UTC (`BrokerClock`), tải nến theo chunk |
| `src/gold_forecast/data/quality.py` | Chuẩn hóa cột/index UTC, lọc nến chưa đóng, phát hiện & phân loại gap, báo cáo chất lượng |
| `src/gold_forecast/data/storage.py` | Đọc/ghi CSV & Parquet, metadata JSON, gộp incremental, backup |
| `src/gold_forecast/data/collect.py` | Điều phối toàn bộ luồng, chế độ `--check-only` |
| `scripts/01_collect_data.py` | Entry point CLI: đọc tham số, in tóm tắt, mã thoát (0 = OK, 1 = lỗi) |

## 2. Chuẩn bị MetaTrader 5

### 2.1. Cài MT5 Desktop

1. Tải MetaTrader 5 từ trang của broker bạn dùng (hoặc từ metatrader5.com). Bản của broker thường đã có sẵn server.
2. Cài đặt bình thường. Đường dẫn mặc định: `C:\Program Files\MetaTrader 5\terminal64.exe` (bản của broker có thể nằm ở thư mục khác).
3. Python và MT5 phải cùng là **64-bit**. Gói `MetaTrader5` chỉ có cho Windows.

### 2.2. Đăng nhập tài khoản demo

1. Mở MT5 → **File → Open an Account**.
2. Tìm tên broker → chọn server **Demo** → **Open a demo account**, điền thông tin, chọn loại tài khoản.
3. Lưu lại số tài khoản, mật khẩu và tên server. Tick **Save password** để lần sau terminal tự đăng nhập.
4. Góc dưới bên phải terminal phải hiển thị tốc độ kết nối (ví dụ `1234/5 kb`), **không** phải `No connection` hay `Invalid account`.

Mặc định script **dùng luôn tài khoản đang đăng nhập** trong terminal, không cần nhập mật khẩu. `.env` chỉ cần khi muốn tự đăng nhập hoặc có nhiều terminal:

```powershell
Copy-Item .env.example .env
# Tùy chọn: MT5_TERMINAL_PATH, MT5_LOGIN, MT5_PASSWORD (nên dùng investor password), MT5_SERVER
```

### 2.3. Tìm đúng tên symbol vàng của broker

Mỗi broker đặt tên khác nhau: `XAUUSD`, `XAUUSDm`, `XAUUSD.a`, `XAUUSD+`, `GOLD`...

1. Trong MT5: **View → Market Watch** (`Ctrl+M`) → chuột phải → **Symbols** (`Ctrl+U`), gõ `XAU` hoặc `GOLD`.
2. Hoặc chạy `python scripts/01_collect_data.py --check-only`: nếu `XAUUSD` không tồn tại, script liệt kê các symbol tương tự.
3. Script **không tự chọn** symbol gần giống. Chỉ định rõ bằng `--symbol XAUUSDm` hoặc sửa `data.symbol` trong `configs/base.yaml`.

Nếu symbol tồn tại nhưng bị ẩn khỏi Market Watch, script tự gọi `symbol_select()` để hiện nó lên.

### 2.4. Tăng "Max. bars in chart" và tải lịch sử

`copy_rates_range` chỉ trả về số nến tối đa bằng giới hạn **Max. bars in chart** của terminal, và chỉ trong phạm vi lịch sử broker cung cấp. **Chia chunk không vượt qua được giới hạn này.**

1. **Tools → Options → Charts → Max. bars in chart** → chọn `Unlimited` (hoặc số lớn, ví dụ 500000) → OK → **khởi động lại MT5**.
   Từ 2020 đến nay, H1 khoảng 6.000 nến/năm, tức khoảng 42.000 nến.
2. Mở chart XAUUSD khung H1, nhấn `Home` (hoặc kéo chart sang trái) nhiều lần để terminal tải lịch sử cũ từ server.
3. Có thể kiểm tra tại **View → Symbols → Bars**: chọn XAUUSD, H1, khoảng thời gian → **Request**.

Nếu broker không có lịch sử từ 2020, script vẫn chạy, log `WARNING: Broker/terminal history starts at ...`, và metadata ghi lại khoảng thời gian thực tế.

## 3. Cấu hình

Phần liên quan trong `configs/base.yaml`:

```yaml
data:
  symbol: XAUUSD
  timeframe: H1
  timezone: UTC                 # mọi timestamp lưu trữ đều là UTC (bắt buộc)
  start_date: "2020-01-01"
  end_date: null                # null = thời điểm chạy
  broker_timezone: null         # PHẢI cấu hình trước khi tải (xem 3.1)
  broker_time_offset_hours: 0
  closed_candles_only: true

data_collection:
  chunk_days: 30
  incremental: true
  overlap_hours: 24
  output_format: [parquet, csv]

paths:
  raw_dir: data/raw             # thư mục output

quality:
  market_timezone: America/New_York
  daily_break_hours: [16, 17]   # trước 04/2026 chỉ có 17; broker đổi lịch từ 04/2026
  weekly_close_hour: 16         # trước 04/2026 là 17
  weekly_open_hour: 18
  max_unexpected_gap_hours: 3
```

> Cập nhật (Prompt #6): từ tháng 4/2026 broker MetaQuotes-Demo đổi lịch XAUUSD, nghỉ giữa phiên 16:00–18:00 New York và đóng cửa thứ Sáu lúc 16:00 (trước đó 17:00–18:00 và 17:00). Cấu hình bao cả hai lịch; một giờ được liệt kê chỉ dùng để *phân loại* nến thực sự bị thiếu, không tạo hay xóa nến nào.

Một số trường bạn yêu cầu cho nhóm `data_collection` đã có sẵn từ Prompt #1 nên được **tái sử dụng**, không tạo trùng:

| Trường yêu cầu | Vị trí thực tế |
|---|---|
| `symbol`, `timeframe`, `start_date`, `end_date`, `timezone` | `data.*` (dùng chung với các bước sau) |
| `output_dir` | `paths.raw_dir` |
| `chunk_days`, `incremental`, `output_format` (+ `overlap_hours`) | `data_collection.*` (mới) |

`data.raw_format` cũ được thay bằng `data_collection.output_format`.

### 3.1. Xác định múi giờ server của broker (quan trọng)

MT5 trả thời gian nến theo **đồng hồ server của broker**, không phải UTC. Phần lớn broker dùng UTC+2 vào mùa đông và UTC+3 vào mùa hè, chuyển giờ theo lịch **Mỹ** (gọi là "New York close": 00:00 server = 17:00 New York). Một số broker dùng UTC+0.

Cách hiểu cấu hình: `giờ server = giờ địa phương của broker_timezone + broker_time_offset_hours`.

| Server của broker | `broker_timezone` | `broker_time_offset_hours` |
|---|---|---|
| UTC+2 (đông) / UTC+3 (hè), đổi giờ theo Mỹ, phổ biến nhất | `America/New_York` | `7` |
| UTC+2 / UTC+3, đổi giờ theo châu Âu | `Europe/Athens` | `0` |
| Luôn UTC+0 | `UTC` | `0` |
| Luôn UTC+2, không đổi giờ | `UTC` | `2` |

Các bước:

1. Mở MT5 khi **thị trường vàng đang mở cửa** (không phải cuối tuần).
2. Chạy `python scripts/01_collect_data.py --check-only`. Dòng `Server clock : estimated UTC+X` cho biết độ lệch hiện tại (tính từ tick mới nhất so với giờ UTC thật).
3. Hỏi broker hoặc xem tài liệu của họ để biết server đổi giờ theo lịch Mỹ hay châu Âu, rồi điền cấu hình theo bảng trên.
4. Chạy lại `--check-only`: không còn dòng `PROBLEM` là được.

Khi tải dữ liệu, script so sánh lại độ lệch thực tế với cấu hình. Nếu khác nhau thì **dừng** (`BrokerTimezoneError`). Nếu thị trường đang đóng (không có tick mới), script chỉ cảnh báo và dùng cấu hình. Khi `broker_timezone: null`, script từ chối tải, vì không bao giờ được coi giờ server là UTC.

Dấu hiệu cấu hình sai: báo cáo chất lượng có nhiều gap `unclassified` lặp lại hằng ngày vào cùng một giờ trong vài tuần quanh tháng 3 hoặc tháng 10/11 (giai đoạn lịch đổi giờ của Mỹ và châu Âu lệch nhau).

## 4. Chạy

```powershell
.\.venv\Scripts\Activate.ps1

# 1) Chỉ kiểm tra: kết nối, symbol, múi giờ, file cũ. Không tải, không ghi gì.
python scripts/01_collect_data.py --check-only

# 2) Lần đầu: tải toàn bộ từ start_date. Các lần sau: incremental.
python scripts/01_collect_data.py

# 3) Tùy chỉnh
python scripts/01_collect_data.py --symbol XAUUSDm
python scripts/01_collect_data.py --start 2023-01-01 --end 2024-01-01

# 4) Tải lại toàn bộ và thay file (file cũ được backup trước)
python scripts/01_collect_data.py --full-refresh
```

Tóm tắt in ra cuối cùng gồm: trạng thái kết nối (công ty/server), symbol và timeframe, khoảng thời gian yêu cầu, khoảng thời gian thực tế, tổng số nến, kết quả kiểm tra chất lượng, và đường dẫn file đã lưu. Log có timestamp UTC và thời gian thực thi. Log không bao giờ in mật khẩu, số tài khoản hay toàn bộ DataFrame.

### 4.1. Incremental update

Khi `data/raw/xauusd_h1.*` đã tồn tại:

1. Đọc metadata và so sánh với nguồn hiện tại: `symbol`, `timeframe`, `broker_server`, `broker_timezone`, `broker_time_offset_hours`, `schema_version`. Khác nhau thì dừng (`MetadataMismatchError`), **không tự gộp** dữ liệu của hai broker hay hai symbol khác nhau.
2. Đọc dữ liệu cũ, lấy timestamp mới nhất, tải lại từ `mới nhất − overlap_hours` (mặc định 24 giờ) để đối chiếu.
3. Gộp: timestamp trùng thì giữ giá trị **mới tải** (tức lịch sử hiện tại của broker). Số nến bị broker sửa được log ở mức WARNING kèm ví dụ. Mọi timestamp cũ đều được giữ lại.
4. Validate toàn bộ. Nếu không có nến mới và không có thay đổi thì không ghi lại file.

### 4.2. `--full-refresh` an toàn

- Dữ liệu mới được tải và validate xong **trước** khi đụng đến file cũ. Validate lỗi thì không ghi gì.
- File cũ được copy vào `data/raw/backups/<YYYYMMDDTHHMMSSZ>/` trước khi bị thay.
- Nếu dữ liệu mới có ít lịch sử hơn file cũ (bắt đầu muộn hơn), script log WARNING.
- Đây là cách duy nhất để chuyển sang broker hoặc symbol khác cho cùng một tên file. Thư mục `backups/` không tự xóa, bạn có thể dọn tay.

## 5. Kết quả và cách kiểm tra file

| File | Nội dung |
|---|---|
| `data/raw/xauusd_h1.parquet` | `time` kiểu `timestamp[ns, UTC]`, giá `float64`, volume/spread `int64` |
| `data/raw/xauusd_h1.csv` | `time` dạng ISO 8601 UTC (`2024-01-02T03:00:00Z`), giá đủ độ chính xác (không làm tròn) |
| `data/raw/xauusd_h1.meta.json` | symbol, timeframe, broker company/server, loại tài khoản (demo/real), múi giờ server, khoảng dữ liệu, thời điểm thu thập, số nến, schema version, tóm tắt chất lượng |

`time` là **thời điểm mở nến** theo UTC. Thứ tự cột: `time, open, high, low, close, tick_volume, spread, real_volume`. Ghi file theo kiểu atomic: ghi ra file tạm rồi `os.replace`, nên nếu lỗi giữa chừng thì file cũ vẫn nguyên vẹn. Metadata được ghi sau cùng.

Kiểm tra nhanh:

```powershell
python -c "import pandas as pd; df = pd.read_parquet('data/raw/xauusd_h1.parquet'); df.info(); print(df.head()); print(df.tail())"
Get-Content data\raw\xauusd_h1.csv -TotalCount 5
Get-Content data\raw\xauusd_h1.meta.json
```

Hoặc trong notebook:

```python
from pathlib import Path
from gold_forecast.data.storage import read_csv, read_parquet
from gold_forecast.data.quality import validate_ohlcv

df = read_parquet(Path("data/raw/xauusd_h1.parquet"))
assert df.equals(read_csv(Path("data/raw/xauusd_h1.csv")))  # hai định dạng giống hệt nhau
print("\n".join(validate_ohlcv(df).summary_lines()))
```

## 6. Báo cáo chất lượng

| Loại | Kiểm tra | Hậu quả |
|---|---|---|
| **Lỗi nghiêm trọng** | Rỗng; thiếu cột; timestamp naive/không phải UTC; trùng timestamp; chưa sắp xếp; NaN/Inf; giá ≤ 0; `high < max(open, close, low)` hoặc `low > min(open, close, high)`; volume/spread âm; nến chưa đóng; timestamp không tròn giờ (dấu hiệu sai múi giờ) | Pipeline dừng, **không ghi file** |
| **Cảnh báo** | Gap `unclassified`; nến có `tick_volume = 0` | Ghi log, vẫn lưu |
| **Ghi chú** | `real_volume = 0` toàn bộ (bình thường với vàng CFD: broker không có khối lượng giao dịch thật) | Chỉ thông báo |

Báo cáo gồm: tổng số nến, thời gian bắt đầu/kết thúc thực tế, số timestamp trùng, số NaN/Inf, số dòng vi phạm OHLC, số gap theo loại kèm ví dụ (gap chưa phân loại xếp trước), tỷ lệ dòng hợp lệ, kết luận PASS/FAIL kèm lý do.

### Phân loại gap

Gap là khi hai nến liên tiếp cách nhau hơn 1 giờ. Các giờ bị thiếu được đối chiếu với lịch nghỉ đã biết của thị trường vàng, theo **giờ New York** (tự động xử lý DST):

| Loại | Điều kiện |
|---|---|
| `weekend` | Mọi giờ thiếu nằm trong khoảng thứ Sáu 17:00 → Chủ nhật 18:00 (New York) |
| `daily_break` | Mọi giờ thiếu rơi vào giờ nghỉ hằng ngày 17:00–18:00 New York |
| `unclassified` | Còn lại: ngày lễ (Giáng sinh, Năm mới...), broker gián đoạn, hoặc thiếu lịch sử. Script **không khẳng định** đây là lỗi, chỉ cảnh báo |

Gap **không bao giờ được lấp** (không forward-fill, không tạo nến cuối tuần).

## 7. Vì sao thiết kế như vậy

### Vì sao phải dùng UTC?

- Giờ server của broker có DST và mỗi broker một kiểu. Một chuỗi thời gian theo giờ server có thể bị "nhảy" 1 giờ hai lần mỗi năm, và hai broker cho cùng một thời điểm hai nhãn giờ khác nhau.
- UTC không có DST, là mốc chung để gộp dữ liệu, căn target `t + 1h` / `t + 4h` theo thời gian thực (bước 3), và so sánh với dữ liệu khác (tin tức, chỉ số kinh tế).
- Vì vậy, quy đổi giờ server → UTC phải dựa trên cấu hình múi giờ đã xác minh, không được đoán. Các giờ mơ hồ do DST sẽ báo lỗi thay vì đoán.

### Vì sao không được dùng nến chưa đóng?

- Nến H1 mở lúc 10:00 chỉ có giá trị cuối cùng lúc 11:00. Lấy lúc 10:30 thì `close` chỉ là giá hiện tại, `high/low/volume` chưa đầy đủ.
- Nếu đưa nến này vào dữ liệu huấn luyện, nó sẽ là một nến "giả" khác với nến thật được lưu sau đó. Hơn nữa, khi dự đoán thực tế mô hình chỉ thấy nến đã đóng, nên dữ liệu train/test phải cùng điều kiện.
- Quy tắc: giữ nến khi `open_time + 1h <= thời điểm chạy (UTC)`. **Không** đơn giản xóa dòng cuối, vì khi thị trường nghỉ (cuối tuần, giờ nghỉ hằng ngày) dòng cuối đã đóng từ lâu và phải được giữ.

### Vì sao dữ liệu giữa các broker khác nhau?

- Vàng giao ngay (spot/CFD) không có sàn tập trung. Mỗi broker tổng hợp giá từ các nhà cung cấp thanh khoản riêng, cộng markup, nên OHLC lệch nhau vài cent đến vài chục cent.
- Khác múi giờ server và giờ nghỉ khiến ranh giới nến H1 và các gap khác nhau. Có broker còn tạo nến lúc 23:00 Chủ nhật, broker khác thì không.
- `tick_volume` là số lần giá thay đổi trong feed của broker đó, không phải khối lượng giao dịch thật. `spread` phụ thuộc loại tài khoản.
- Độ dài lịch sử cũng khác nhau, demo và real cũng có thể khác.

Do đó metadata ghi lại broker/server và script từ chối gộp dữ liệu từ nguồn khác.

## 8. Lỗi MT5 thường gặp

| Thông báo | Nguyên nhân | Cách khắc phục |
|---|---|---|
| `The 'MetaTrader5' package is not installed` | Chưa cài extra `mt5`, hoặc Python không phải Windows 64-bit | `pip install -e ".[mt5]"` với Python 64-bit trên Windows |
| `initialize() failed, last_error=(-10003, 'IPC initialize failed, MetaTrader 5 x64 not found')` | Chưa cài MT5, hoặc không tìm thấy terminal | Cài MT5, mở terminal một lần; đặt `MT5_TERMINAL_PATH` trỏ tới `terminal64.exe` |
| `(-10005, 'IPC timeout')` | Terminal khởi động chậm hoặc bị treo | Mở sẵn MT5 trước khi chạy, tăng `MT5_TIMEOUT_MS`, đóng các terminal thừa |
| `(-6, 'Terminal: Authorization failed')` | Sai login/password/server trong `.env` | Kiểm tra `.env`, hoặc để trống và đăng nhập thủ công trong terminal |
| `Symbol 'XAUUSD' not found. Similar symbols: ...` | Broker dùng tên khác | Chạy lại với `--symbol <tên đúng>` |
| `data.broker_timezone is not set` | Chưa xác minh múi giờ server | Làm theo mục 3.1 |
| `Configured broker clock ... implies UTC+X` | Cấu hình múi giờ sai | Sửa `broker_timezone` / `broker_time_offset_hours` |
| `copy_rates_range(...) returned None, last_error=...` | Lỗi API: mất kết nối, tham số sai, terminal bận | Kiểm tra kết nối, chạy lại; giảm `chunk_days` nếu lỗi lặp lại |
| `Broker/terminal history starts at ...` (WARNING) | Lịch sử ngắn hơn yêu cầu | Tăng Max. bars in chart, cuộn chart để tải thêm (mục 2.4); có thể broker không có dữ liệu cũ hơn |
| `Existing raw data has a different source` | File cũ từ broker/symbol/cấu hình giờ khác | Dùng `--full-refresh` (file cũ được backup) hoặc đổi `paths.raw_dir` |
| `Raw data files exist but have no metadata JSON` | File cũ không có metadata (copy tay, phiên bản cũ) | `--full-refresh` |
| `Data quality validation failed: ...` | Dữ liệu vi phạm lỗi nghiêm trọng | Đọc chi tiết trong log; không có file nào bị ghi |
| `Terminal is not connected to the broker server` (WARNING) | Terminal mất mạng / chưa đăng nhập | Kiểm tra góc dưới phải của MT5 |

## 9. Kiểm thử

```powershell
pytest                                  # unit test, dùng MT5 giả lập (tests/fakes.py), không cần terminal
pytest tests/test_collect.py -v         # luồng end-to-end với MT5 giả lập
pytest --run-mt5 -m mt5_live            # integration test với terminal thật (chủ động bật)
```

Integration test chỉ đọc 7 ngày dữ liệu gần nhất, không ghi file và không giao dịch.
