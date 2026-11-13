# Báo cáo làm sạch dữ liệu & EDA – XAUUSD H1

Tài liệu cho **bước 02a** của pipeline: làm sạch nến H1 thô từ MetaTrader 5, phân tích khám phá (EDA) và trực quan hóa. Bước này **không** tạo feature, target hay mô hình; đó là việc của `scripts/02_build_dataset.py` và các bước sau.

> Số liệu ở mục 8–9 lấy từ lần chạy ngày **2026-11-13** trên dữ liệu **MetaQuotes-Demo** (tài khoản demo), từ `2020-01-02 04:00` đến `2026-11-13 05:00` UTC. Khi dữ liệu được cập nhật, chạy lại `python scripts/02_eda.py` và đọc số mới trong `artifacts/reports/eda/statistics.json`. Notebook luôn tính lại số liệu khi chạy.

## 1. Mục tiêu

- Có một bộ dữ liệu **đáng tin cậy** (`data/interim/xauusd_h1_cleaned.parquet`) làm đầu vào cho feature engineering.
- Hiểu đặc điểm thống kê của giá, lợi suất và độ biến động để chọn feature, target và cách đánh giá phù hợp cho dự đoán Close tại T+1H và T+4H.
- Ghi lại các vấn đề còn tồn tại của dữ liệu MT5 trước khi huấn luyện.

## 2. Cách chạy

```powershell
pip install -e ".[dev]"                 # + ".[notebook]" nếu dùng Jupyter
python scripts/02_eda.py                # chạy đầy đủ
python scripts/02_eda.py --check-only   # chỉ in báo cáo chất lượng, không ghi file nào
python scripts/02_eda.py --skip-plots   # không vẽ biểu đồ
python scripts/02_eda.py --input data/raw/xauusd_h1.csv --output-dir artifacts
jupyter lab notebooks/01_xauusd_eda.ipynb
```

| Tham số | Ý nghĩa |
|---|---|
| `--config` | File YAML cấu hình (mặc định `configs/base.yaml`) |
| `--input` | File raw `.parquet`/`.csv` cụ thể (mặc định `data/raw/xauusd_h1.parquet`, không có thì đọc `.csv`) |
| `--symbol` | Symbol mong đợi trong metadata (mặc định `data.symbol`) |
| `--output-dir` | Thư mục gốc cho `reports/eda` và `figures/eda` (mặc định `artifacts/`) |
| `--skip-plots` | Không sinh biểu đồ |
| `--check-only` | Chỉ kiểm tra và in báo cáo, **không ghi** dataset hay artifacts |

Mã thoát: `0` = thành công, `1` = lỗi (thiếu dữ liệu, lỗi chất lượng nghiêm trọng, lỗi ghi file).

### Output

| File | Nội dung |
|---|---|
| `data/interim/xauusd_h1_cleaned.parquet` | Nến đã làm sạch, cùng schema với raw (index `time` UTC) |
| `data/interim/xauusd_h1_cleaned.meta.json` | Nguồn gốc (file raw, broker), số dòng, các hành động làm sạch |
| `artifacts/reports/eda/data_quality.json` | Báo cáo làm sạch đầy đủ (ghi cả khi có lỗi nghiêm trọng) |
| `artifacts/reports/eda/gaps.csv` | Danh sách mọi gap thời gian và phân loại |
| `artifacts/reports/eda/outlier_candidates.csv` | Các return bị gắn cờ outlier và điểm số từng phương pháp |
| `artifacts/reports/eda/statistics.json` | Toàn bộ thống kê EDA |
| `artifacts/reports/eda/tables/*.csv` | Các bảng EDA (theo năm, tháng, giờ, thứ, tương quan, ACF, volatility...) |
| `artifacts/figures/eda/*.png`, `02_candlestick_recent.html` | 14 biểu đồ PNG + 1 biểu đồ nến tương tác |

`data/raw/` **không bao giờ bị sửa** (đã kiểm chứng bằng hash trước/sau khi chạy và bằng unit test).

## 3. Luồng xử lý

```text
data/raw/xauusd_h1.parquet (CSV fallback) + xauusd_h1.meta.json
  │  load_raw_input()          đọc nguyên trạng: không sắp xếp, không loại trùng
  ▼
clean_candles()                                   src/gold_forecast/data/cleaning.py
  1. metadata    symbol / timeframe / timezone / schema khớp cấu hình
  2. schema      đủ cột, time là UTC, cột giá trị là số
  3. missing     đếm NaN / Inf theo từng cột (trước mọi thay đổi)
  4. sort        sắp xếp ổn định theo thời gian
  5. duplicate   giống hệt → giữ 1 dòng; conflict → dừng (hoặc bỏ hết nếu policy = drop)
  6. row rules   giá NaN/Inf/≤0, high/low sai, volume thiếu/âm/không nguyên, lệch lưới 1h
  7. gaps        quality.detect_gaps(): weekend / daily_break / unclassified (không lấp)
  8. final check quality.validate_ohlcv() phải PASS
  9. outliers    IQR, robust z, rolling robust z trên return 1h hợp lệ (chỉ gắn cờ)
  │
  ├─ lỗi nghiêm trọng → ghi data_quality.json, KHÔNG xuất dataset, dừng (exit 1)
  ▼
save_cleaned_dataset() → data/interim/
run_eda()              → statistics.json + tables/   src/gold_forecast/analysis/eda.py
generate_eda_figures() → figures/eda/                src/gold_forecast/analysis/visualization.py
```

| Module | Vai trò |
|---|---|
| `data/storage.py` | Thêm `read_parquet_table` / `read_csv_table`: đọc file đúng như lưu trữ (để phát hiện trùng lặp) |
| `data/cleaning.py` | Load raw + metadata, các bước kiểm tra, chính sách xử lý, `CleaningReport`, xuất `data/interim/` |
| `analysis/statistics.py` | Hàm thống kê thuần: return theo gap, robust z-score, ACF theo giờ đồng hồ, rolling volatility |
| `analysis/eda.py` | Bảng EDA, tổng hợp `statistics.json` |
| `analysis/visualization.py` | Biểu đồ Matplotlib/Seaborn (PNG) và Plotly (HTML) |
| `scripts/02_eda.py` | CLI |
| `notebooks/01_xauusd_eda.ipynb` | Notebook trình bày, gọi lại các hàm trên |

## 4. Các bước làm sạch và chính sách

Cấu hình trong mục `cleaning` của `configs/base.yaml`.

| Vấn đề | Cách phát hiện | Chính sách |
|---|---|---|
| Metadata khác cấu hình | So `symbol`, `timeframe`, `timezone`, `schema_version` | Lỗi nghiêm trọng (không trộn dữ liệu khác nguồn) |
| Thiếu metadata | Không có `*.meta.json` | Cảnh báo (không xác minh được broker) |
| Giá OHLC thiếu / vô cực / ≤ 0 | Theo từng dòng | Bỏ dòng, báo cáo; **không** forward/backward fill, không nội suy |
| Tick volume / spread thiếu, âm, không nguyên | Theo từng dòng | Bỏ dòng, báo cáo |
| `real_volume = 0` | Đếm | Chỉ ghi chú: bình thường với XAUUSD CFD (không có volume sàn) |
| `spread = 0` | Đếm | Chỉ ghi chú: MT5 lưu spread nhỏ nhất của nến, demo/ECN có thể bằng 0 |
| Nến phẳng (`high = low`) | Đếm | Giữ lại (OHLC hợp lệ) |
| Timestamp trùng, OHLC giống hệt | So `time + OHLC` | Giữ dòng đầu, ghi số dòng đã bỏ (khác volume thì cảnh báo thêm) |
| Timestamp trùng, OHLC khác | So `time + OHLC` | **Conflict**: mặc định dừng (`duplicate_conflict_policy: error`); `drop` = bỏ mọi phiên bản, timestamp đó thành gap |
| Timestamp lệch lưới 1 giờ | `time != floor(time, 1h)` | Luôn là lỗi nghiêm trọng (thường do sai múi giờ broker) |
| Quá nhiều dòng lỗi | `> max_invalid_row_ratio` (0.1%) | Lỗi nghiêm trọng: lỗi có tính hệ thống, không âm thầm bỏ |
| Gap thời gian | Chênh lệch giữa hai nến > 1 giờ | Chỉ báo cáo, phân loại; không tạo nến giả |
| Outlier thống kê | 3 phương pháp, xem mục 5.3 | Chỉ gắn cờ, không xóa |

Khi có lỗi nghiêm trọng, pipeline vẫn tính đầy đủ báo cáo trên tập dữ liệu tạm (đã loại dòng lỗi) để người dùng thấy toàn bộ vấn đề, nhưng **không** ghi `data/interim/` và không chạy EDA.

## 5. Phương pháp phân tích và định nghĩa

### 5.1. Lợi suất

- **Return 1 giờ hợp lệ:** `return_t = close_t / close_(t-1) - 1`, **chỉ** khi nến `t-1` mở đúng 1 giờ trước nến `t`.
- **Gap return:** cùng công thức nhưng khi nến trước cách hơn 1 giờ (cuối tuần, giờ nghỉ, ngày lễ, thiếu dữ liệu). Được phân tích riêng, không trộn với return 1 giờ.
- Lý do: thay đổi giá qua một cuối tuần (khoảng 50 giờ) không phải lợi suất 1 giờ; trộn vào sẽ làm sai phân phối và volatility.

### 5.2. Thống kê mô tả

| Chỉ số | Định nghĩa |
|---|---|
| Mean / Median | Trung bình / trung vị |
| Std | Độ lệch chuẩn mẫu (`ddof = 1`) |
| Quantile | Phân vị (0.1%, 1%, 5%, 25%, 50%, 75%, 95%, 99%, 99.9%) |
| Skewness | Độ lệch phân phối (ước lượng hiệu chỉnh bias); < 0 = đuôi trái dài hơn |
| Excess kurtosis | Độ nhọn trừ 3; = 0 với phân phối chuẩn, > 0 = đuôi dày |
| Jarque–Bera | Kiểm định H0: skewness = 0 và excess kurtosis = 0 (giống phân phối chuẩn) |
| ACF theo giờ đồng hồ | Tương quan Pearson giữa `x_t` và `x_(t-k giờ)`, chỉ dùng cặp cách nhau **đúng k giờ**; dải 95% ≈ `±1.96/√n` |
| Volatility | Std của return 1 giờ hợp lệ, đơn vị **% mỗi giờ**, **không** annualize |
| Rolling volatility | Std của 24 / 168 return hợp lệ gần nhất; kèm `span_hours` (số giờ đồng hồ mà cửa sổ trải qua) và `crosses_closure` (cửa sổ chứa khoảng nghỉ > 3 giờ) |
| Range, body, wick | `range = high - low`; `body = close - open`; `upper wick = high - max(open, close)`; `lower wick = min(open, close) - low`; dạng `*_pct` chia cho `open` |

Mọi phân nhóm theo giờ / thứ dùng **UTC** của thời điểm mở nến, không dùng múi giờ máy tính.

### 5.3. Phát hiện outlier

Tính trên return 1 giờ hợp lệ:

1. **IQR:** ngoài `[Q1 − 3·IQR, Q3 + 3·IQR]` (toàn mẫu).
2. **Robust z-score:** `0.6745 · (r − median) / MAD`, |z| > 5 (toàn mẫu). MAD ít bị ảnh hưởng bởi chính các outlier.
3. **Rolling robust z-score:** như trên nhưng median/MAD lấy từ **168 return quá khứ** (không gồm return hiện tại), |z| > 5: bất thường so với chế độ biến động gần đây.

*Ứng viên outlier* = bị **cả 3** phương pháp gắn cờ (`min_methods: 3`). Lý do: IQR và robust z đều là ngưỡng toàn mẫu, nên "2 trên 3" chủ yếu chọn ra toàn bộ giai đoạn biến động cao (trên dữ liệu hiện tại: 687 ứng viên, riêng 2026 có 228). Yêu cầu cả ngưỡng cục bộ cho 322 ứng viên, phân bố đều hơn (35–60 mỗi năm).

Outlier **không** đồng nghĩa với dữ liệu sai. Lỗi OHLC rõ ràng (high < low, giá ≤ 0...) đã được xử lý ở bước kiểm tra dòng; các ứng viên outlier đều là nến OHLC hợp lệ.

## 6. Các biểu đồ

| # | File | Nội dung | Cách đọc |
|---|---|---|---|
| 01 | `01_price_history.png` | Close của mọi nến H1 | Xu hướng dài hạn, đỉnh/đáy |
| 02 | `02_candlestick_recent.png/.html` | Nến của 120 giờ gần nhất | Bản HTML tương tác; giờ nghỉ được bỏ khỏi trục, không vẽ nến giả |
| 03 | `03_price_distribution.png` | Histogram Close | Phân phối nhiều đỉnh do giá có xu hướng, **không** phải phân phối ổn định |
| 04 | `04_return_distribution.png` | Histogram + KDE return 1h, so với phân phối chuẩn cùng mean/std | Đỉnh nhọn và đuôi dày hơn phân phối chuẩn |
| 05 | `05_returns_over_time.png` | Return 1h theo thời gian | Các cụm biến động |
| 06 | `06_rolling_volatility.png` | Rolling std (24, 168 return) | Thay đổi chế độ biến động |
| 07 | `07_monthly_volatility.png` | Std return theo tháng | So sánh các giai đoạn |
| 08 | `08_hour_weekday_heatmap.png` | Trung bình \|return\| theo thứ × giờ UTC | Ô trống = không có return 1h hợp lệ (đóng cửa hoặc nến đầu tiên sau giờ nghỉ) |
| 09 | `09_correlation_heatmap.png` | Tương quan Pearson các biến của cùng một nến | Không dùng biến tương lai |
| 10 | `10_outliers.png` | Close và return, đánh dấu ứng viên outlier | Chỉ gắn cờ |
| 11 | `11_hourly_profile.png` | Mean/median \|return\| theo giờ UTC | Giờ biến động mạnh/yếu |
| 12 | `12_weekday_profile.png` | Mean/median \|return\| theo thứ | Chủ nhật chỉ có vài giờ đầu sau khi mở cửa tuần |
| 13 | `13_autocorrelation.png` | ACF của return và \|return\| theo độ trễ giờ | Volatility clustering, tính mùa vụ trong ngày |
| 14 | `14_yearly_range.png` | Khoảng low–high mỗi năm + Close trung bình | Năm cuối là năm chưa trọn |

Biểu đồ thống kê dùng **toàn bộ** dữ liệu; chỉ biểu đồ nến hiển thị một cửa sổ gần nhất.

## 7. Hạn chế của dữ liệu MT5 và lưu ý khi nghiên cứu time series

**Dữ liệu MT5:**

- Giá là báo giá **CFD của một broker** (ở đây là server demo), không phải giá sàn; mỗi broker có feed, spread và giờ giao dịch khác nhau. Không trộn dữ liệu nhiều broker.
- `real_volume` luôn bằng 0; `tick_volume` là số lần cập nhật giá của broker, chỉ là đại diện gần đúng cho hoạt động giao dịch và phụ thuộc broker.
- `spread` là spread **nhỏ nhất** trong nến (đơn vị point), không phải spread trung bình.
- Thời gian MT5 là giờ server; dữ liệu đã được quy đổi sang UTC theo cấu hình đã xác minh ở bước 01. Nếu cấu hình múi giờ sai, timestamp sẽ lệch (bước làm sạch phát hiện được trường hợp lệch khỏi lưới giờ, nhưng **không** phát hiện được lệch tròn 1 giờ).
- Lịch sử phụ thuộc giới hạn *Max. bars in chart* và lịch sử broker lưu trữ; broker có thể chỉnh sửa lịch sử (bước 01 ghi nhận nến bị sửa khi cập nhật incremental).
- Không có lịch giao dịch chính xác của broker → ngày lễ, đóng cửa sớm và thay đổi phiên giao dịch đều hiện ra là gap `unclassified`.

**Time series:**

- Không xáo trộn (shuffle); chia train/validation/test theo thời gian, có `purge_gap_hours ≥ 4` giữa các tập.
- Mọi thống kê ở bước này dùng **toàn bộ mẫu** chỉ để mô tả. Khi tạo feature: scaler, ngưỡng outlier, thống kê chuẩn hóa phải fit trên **tập train**; rolling window phải căn phải (chỉ dùng quá khứ).
- Target căn theo giờ đồng hồ (`close` tại `t + h` giờ), không dùng `shift(-h)` theo số dòng.
- Chuỗi giá không dừng (non-stationary): giá trị trung bình và độ biến động thay đổi theo thời gian.

## 8. Kết quả thực tế (chạy ngày 2026-11-13)

### 8.1. Chất lượng dữ liệu

| Hạng mục | Kết quả |
|---|---|
| Nguồn | MetaQuotes-Demo (MetaQuotes Ltd., tài khoản demo), XAUUSD H1 |
| Số nến raw / sau làm sạch | 40,438 / 40,438 (không loại dòng nào) |
| Khoảng thời gian | 2020-01-02 04:00 → 2026-11-13 05:00 UTC (6.86 năm) |
| Missing values | 0 ở mọi cột |
| Timestamp trùng / conflict | 0 / 0 |
| Dòng sai OHLC / volume | 0 |
| `real_volume = 0` | 40,438 / 40,438 nến (bình thường với CFD) |
| `spread = 0` | 3,294 nến |
| Nến phẳng (`high = low`) | 2 |
| Gap | 1,780: `daily_break` 1,230, `weekend` 301, `unclassified` 249 (105 gap dài hơn 3 giờ) |
| Ứng viên outlier | 322 / 38,657 return (0.83%) |
| Kết quả | **PASS** |

Số nến mỗi năm: 2020: 5,904; 2021: 5,900; 2022: 5,917; 2023: 5,894; 2024: 5,938; 2025: 5,899; 2026 (đến 13/11): 4,986.

**Phân tích 249 gap `unclassified`** (xem `gaps.csv`):

- **Ngày lễ kéo dài cuối tuần** (gap 74–77 giờ): Giáng sinh, Năm mới, Thứ Sáu Tuần Thánh (2020–2026). Gap 26–29 giờ: Giáng sinh / Năm mới rơi vào giữa tuần (24–25/12, 31/12–01/01).
- **Đóng cửa sớm trước cuối tuần** (gap 52–54 giờ): Black Friday sau Lễ Tạ ơn (hằng năm), 03–04/07, Juneteenth 19/06/2026.
- **Đóng cửa sớm ngày lễ Mỹ giữa tuần** (gap 6 giờ từ 17:00 UTC), ví dụ 20/01/2020, 17/02/2020.
- **Tuần lệch giờ mùa hè Mỹ/châu Âu** (gap 3 giờ, 20:00 → 23:00 UTC, ví dụ tháng 3/2020) và cuối tuần chuyển giờ Mỹ (gap 50 giờ, 06–08/03/2020 và 06–08/03/2026): server nghỉ theo nửa đêm giờ server, bộ phân loại dùng giờ New York, nên một phần giờ thiếu không khớp quy tắc.
- **Khả năng thiếu dữ liệu thật** (giữa phiên, không trùng ngày lễ hay giờ nghỉ nào → nghi là sự cố feed/server), 6 gap, tổng cộng 19 nến:

  | Bắt đầu (nến cuối trước gap, UTC) | Nến kế tiếp (UTC) | Số nến thiếu |
  |---|---|---|
  | 2021-06-15 10:00 | 2021-06-15 12:00 | 1 |
  | 2021-06-18 13:00 | 2021-06-18 15:00 | 1 |
  | 2021-09-24 15:00 | 2021-09-24 18:00 | 2 |
  | 2025-01-07 02:00 | 2025-01-07 05:00 | 2 |
  | 2025-07-03 00:00 | 2025-07-03 09:00 | 8 |
  | 2025-07-04 01:00 | 2025-07-04 07:00 | 5 |

  Số lượng rất nhỏ so với 40,438 nến. Không lấp; target theo giờ đồng hồ sẽ tự bỏ các dòng có `t + h` rơi vào những gap này.
- **Thay đổi phiên giao dịch năm 2026:** 164/249 gap unclassified thuộc năm 2026, tập trung từ tháng 4/2026. Từ thời điểm đó giờ nghỉ hằng ngày kéo dài **2 giờ** (thiếu nến 20:00 và 21:00 UTC vào mùa hè, trước đây chỉ thiếu 21:00) và nến 20:00 UTC thứ Sáu cũng không còn (cuối tuần 51 giờ). Mẫu hình lặp lại đều đặn theo giờ cố định nên đây là thay đổi giờ giao dịch của server, **không** phải dữ liệu mất ngẫu nhiên và cũng không phải lệch múi giờ (nến 19:00 và 22:00 UTC vẫn có). Nên đối chiếu với thông báo giờ giao dịch của broker.

### 8.2. Giá

| Chỉ số | Giá trị (USD/oz) |
|---|---|
| Close thấp nhất | 1,455.63 (2020-03-16 12:00 UTC) |
| Close cao nhất | 5,562.51 (2026-01-29 05:00 UTC) |
| Trung bình / Trung vị / Std | 2,474.25 / 1,954.10 / 972.38 |
| Close đầu → cuối | 1,519.39 → 3,904.34 (+157.0%) |

| Năm | Thấp | Cao | Biên độ (cao − thấp)/thấp | Thay đổi trong năm |
|---|---|---|---|---|
| 2020 | 1,451.13 | 2,074.87 | 43% | +24.6% |
| 2021 | 1,676.82 | 1,959.29 | 17% | −4.4% |
| 2022 | 1,614.81 | 2,070.30 | 28% | −0.3% |
| 2023 | 1,804.69 | 2,144.77 | 19% | +12.8% |
| 2024 | 1,984.03 | 2,790.09 | 41% | +27.2% |
| 2025 | 2,614.45 | 4,549.92 | 74% | +64.6% |
| 2026* | 3,852.42 | 5,598.03 | 45% | −10.2% |

\* năm chưa trọn, đến 2026-11-13. Thấp/cao lấy theo `low`/`high` của nến nên khác một chút so với Close thấp/cao nhất.

Giai đoạn 2020–2023 đi ngang quanh 1,700–2,100; từ 2024 tăng mạnh, đạt đỉnh tháng 1/2026 rồi điều chỉnh. Đây là mô tả quá khứ, không hàm ý xu hướng tương lai.

### 8.3. Lợi suất 1 giờ

| Chỉ số | Giá trị |
|---|---|
| Số return hợp lệ | 38,657 (1,780 thay đổi qua gap được tách riêng) |
| Mean / Median | 0.00132% / 0.00250% |
| Std | 0.2335% |
| Min / Max | −5.71% (2026-01-29 15:00 UTC) / +2.72% (2020-03-17 14:00 UTC) |
| Phân vị 1% / 99% | −0.698% / +0.643% |
| Phân vị 0.1% / 99.9% | −1.50% / +1.30% |
| Skewness | −0.87 |
| Excess kurtosis | 22.9 |
| Jarque–Bera | p ≈ 0 (bác bỏ phân phối chuẩn) |
| Tỷ lệ giờ tăng / giảm / bằng 0 | 50.69% / 49.15% / 0.16% |
| Trung bình / trung vị \|return\| | 0.148% / 0.096% |
| Gap return | n = 1,780, std 0.298%, excess kurtosis 42.0 |

**Tự tương quan (theo giờ đồng hồ, 48 lag):**

- Return: ACF lag 1 = −0.010; \|ACF\| lớn nhất 0.020 (lag 10). Một số lag vượt dải 95% nhưng độ lớn rất nhỏ (≤ 0.02), không có ý nghĩa thực tế cho dự đoán hướng.
- \|Return\|: ACF lag 1 = 0.287, giảm dần (≈ 0.13 ở lag 12) và **tăng lại ở lag 24 (0.213) và 48 (0.195)**. Cả 48/48 lag vượt dải 95% → volatility clustering rõ rệt cộng với tính mùa vụ trong ngày.

### 8.4. Độ biến động

| Năm | Std return 1h (%/giờ) |
|---|---|
| 2020 | 0.253 |
| 2021 | 0.183 |
| 2022 | 0.197 |
| 2023 | 0.169 |
| 2024 | 0.186 |
| 2025 | 0.238 |
| 2026* | 0.373 |

- Toàn mẫu: 0.2335%/giờ. Tháng biến động mạnh nhất: 2026-03 (0.532%), 2020-03 (0.499%), 2026-02 (0.494%), 2026-01 (0.492%). Tháng yên tĩnh nhất: 2023-09 (0.109%), 2023-08 (0.115%). Tháng mạnh nhất gấp **4.9 lần** tháng yếu nhất.
- Rolling 24 return: từ 0.049% đến 1.59%/giờ (đỉnh 2026-01-30 16:00 UTC); 31% số cửa sổ chứa khoảng nghỉ > 3 giờ. Rolling 168 return: từ 0.083% đến 0.96%/giờ; mọi cửa sổ 168 đều chứa ít nhất một cuối tuần.
- Theo đơn vị USD, biến động tuyệt đối tăng mạnh hơn nữa vì giá cao hơn: trung bình \|ΔClose\| mỗi giờ là 2.14–2.81 USD (2020–2023), 3.00 (2024), 5.75 (2025), 10.95 (2026).

### 8.5. Mẫu hình theo giờ và theo thứ (UTC)

- Biến động mạnh nhất lúc **13:00, 14:00, 12:00, 15:00 UTC** (trung bình \|return\| 0.26%, 0.25%, 0.22%, 0.21%), trùng với giờ mở cửa thị trường Mỹ và công bố số liệu kinh tế Mỹ; tick volume cũng cao nhất ở các giờ này. Giờ 01:00 UTC cũng nổi bật (0.18%).
- Yên tĩnh nhất lúc **21:00, 04:00, 23:00 UTC** (0.076%, 0.085%, 0.094%).
- Nến 22:00 UTC không có return 1h hợp lệ nào: luôn là nến đầu tiên sau giờ nghỉ hằng ngày (mùa hè) hoặc rơi vào giờ nghỉ (mùa đông).
- Theo thứ: trung bình \|return\| từ thứ Hai đến thứ Sáu chỉ chênh 0.145% → 0.153% (tăng nhẹ về cuối tuần). Mean return theo ngày đều xấp xỉ 0 so với độ lệch chuẩn; **không** có bằng chứng ngày nào "luôn tăng/giảm". Chủ nhật chỉ có 588 nến (giờ đầu sau khi mở cửa tuần).

### 8.6. Tương quan (cùng một nến)

- `return` và `body_pct` tương quan ≈ 1.00 vì `open` của nến gần như bằng `close` nến trước khi thị trường liên tục: hai biến gần như trùng thông tin.
- `abs_return` – `range_pct`: 0.84; `log_tick_volume` – `range_pct`: 0.54 (Spearman 0.67); `log_tick_volume` – `abs_return`: 0.38. Hoạt động giao dịch đi kèm biến động.
- `spread` gần như không tương quan với các biến khác (\|r\| ≤ 0.04).
- Tương quan giữa các mức giá OHLC ≈ 0.99997 trở lên: chỉ phản ánh việc chúng đi cùng nhau trong một giờ, **không** nói lên khả năng dự báo.

### 8.7. Outlier

- IQR gắn cờ 769 return, robust z 666, rolling robust z 495; **322** return bị cả 3 gắn cờ.
- Lớn nhất: −5.71% (2026-01-29 15:00), −3.26% (2020-03-16 10:00), −2.96% (2026-02-05 02:00), −2.78% (2026-02-02 05:00), +2.72% (2020-03-17 14:00). Các nến này nằm trong các giai đoạn biến động mạnh đã biết (tháng 3/2020, đầu năm 2026) và có OHLC hợp lệ → giữ nguyên.

## 9. Data Science Insights

**Dữ liệu đã đủ tin cậy để bắt đầu huấn luyện chưa?**
Về kỹ thuật thì **có**: không thiếu giá trị, không trùng lặp, không có OHLC sai, timestamp UTC đúng lưới giờ, chỉ gồm nến đã đóng, nguồn duy nhất đã xác minh. Hạn chế là dữ liệu đến từ **một server demo**; kết luận chỉ áp dụng cho feed này.

**Cần xử lý gì trước khi train?**

1. **Dịch chuyển phân phối mạnh theo thời gian.** Nếu chia 70/15/15 theo thời gian như cấu hình: train ≈ 2020-01 → 2024-10 (Close 1,456–2,683), validation ≈ 2024-10 → 2025-10, test ≈ 2025-10 → 2026-11 (Close 3,859–5,563). Khoảng giá của tập test **nằm hoàn toàn ngoài** khoảng giá của tập train, và volatility của test gấp ≈ 1.8 lần train (0.357% so với 0.200%/giờ). Mô hình cây (XGBoost) dự đoán trực tiếp mức giá sẽ không ngoại suy được → nên dự đoán **return / chênh lệch giá** (`close(t+h)/close(t) − 1`) rồi quy đổi về Close. Với LSTM/GRU, nếu dùng giá thì phải chuẩn hóa tương đối (theo cửa sổ hoặc return), không MinMax trên mức giá tuyệt đối.
2. **Thay đổi phiên giao dịch năm 2026** (nghỉ 2 giờ, thiếu nến 20:00 UTC): feature theo giờ và target `T+1H` của nến 19:00 UTC sẽ bị ảnh hưởng (target NaN và bị bỏ theo quy tắc `clock`). Feature dạng "nến đầu tiên sau giờ nghỉ" nên dựa trên khoảng cách thời gian thực tế tới nến trước, không dựa trên giờ cố định.
3. **Đánh giá theo đơn vị tương đối.** Biến động tuyệt đối (USD) năm 2026 gấp ~4–5 lần 2020–2023, nên MAE/RMSE theo USD trên tập test không so sánh được với các giai đoạn khác. Báo cáo thêm MAE theo return/%, MAPE, skill score so với persistence, và có thể tách theo chế độ biến động.
4. Thống kê dùng để chuẩn hóa hoặc ngưỡng (kể cả ngưỡng outlier toàn mẫu) phải fit lại trên train. Cờ outlier IQR/robust z toàn mẫu **không** được dùng làm feature (dùng thông tin tương lai); rolling robust z thì nhân quả và có thể dùng.

**Đặc điểm thống kê của return**

- Trung bình ≈ 0 (0.0013%/giờ) so với std 0.23%; tỷ lệ giờ tăng/giảm ≈ 50/50.
- Đuôi rất dày (excess kurtosis 22.9) và lệch trái (skewness −0.87): các cú giảm mạnh hiếm nhưng lớn hơn các cú tăng. Loss MSE sẽ bị chi phối bởi vài nến cực đoan → cân nhắc MAE/Huber.
- Return gần như không tự tương quan (|ACF| ≤ 0.02) → khó dự đoán **hướng** từ return quá khứ; baseline persistence sẽ rất khó bị vượt về MAE.

**Volatility thay đổi như thế nào?**

- Có **volatility clustering** rõ (ACF của |return| lag 1 = 0.29, dương ở mọi lag đến 48 giờ) và **mùa vụ trong ngày** (đỉnh ACF ở lag 24, 48; biến động tập trung 12:00–15:00 UTC).
- Thay đổi chế độ: thấp năm 2023 (0.169%/giờ), cao vọt tháng 3/2020 và năm 2026 (0.373%/giờ); tháng mạnh nhất gấp ~4.9 lần tháng yếu nhất. Độ lớn biến động dễ dự đoán hơn hướng giá.

**Feature có thể hữu ích cho dự đoán Close sau 1H và 4H** (tất cả chỉ dùng nến có thời điểm mở ≤ t, rolling căn phải):

| Nhóm | Ví dụ |
|---|---|
| Lợi suất trễ theo giờ đồng hồ | return 1h tại t, t−1h ... t−24h (NaN khi thiếu nến), return tích lũy 4h/24h, gap return gần nhất |
| Độ biến động | rolling std 24/168 return hợp lệ, tỉ lệ vol24/vol168 (chế độ), ATR/`range_pct` trung bình, ước lượng Parkinson / Garman–Klass từ OHLC |
| Hình dạng nến | `body_pct`, `upper_wick_pct`, `lower_wick_pct`, `range_pct` |
| Vị trí giá tương đối | `close / SMA(n) − 1`, z-score của giá trong cửa sổ, khoảng cách tới max/min n giờ (không dùng mức giá tuyệt đối với XGBoost) |
| Thời gian | giờ UTC (sin/cos), thứ, cờ phiên Á/Âu/Mỹ, số giờ kể từ nến trước, cờ "nến đầu tiên sau khoảng nghỉ" |
| Hoạt động | log tick volume, tick volume so với trung vị cùng giờ trong quá khứ |
| Ưu tiên thấp | `spread` (gần như không tương quan, có nhiều giá trị 0), `real_volume` (luôn 0, loại bỏ) |

Vì hướng giá khó dự đoán, kỳ vọng thực tế là mô hình chỉ cải thiện nhẹ so với persistence ở T+1H; T+4H có thể có nhiều dư địa hơn nhờ thông tin về chế độ biến động và mùa vụ trong ngày. Điều này cần được kiểm chứng ở bước huấn luyện.
