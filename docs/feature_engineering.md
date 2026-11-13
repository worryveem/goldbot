# Feature Engineering, Target & chia dữ liệu – XAUUSD H1

Tài liệu cho **bước 02b** (`scripts/02_build_dataset.py`): từ nến đã làm sạch tạo feature, target T+1H / T+4H, các dataset và tập train / validation / test chống data leakage. Bước này **không** train, scale hay tuning mô hình nào.

> Số liệu thực tế ở mục 11 lấy từ lần chạy ngày **2026-11-13** trên `data/interim/xauusd_h1_cleaned.parquet` (MetaQuotes-Demo, 40,438 nến, 2020-01-02 → 2026-11-13 UTC). Chạy lại pipeline thì đọc số mới trong `artifacts/reports/features/`.

## 1. Mục tiêu

- Biến chuỗi nến H1 thành ma trận feature mà **mỗi dòng chỉ chứa thông tin có sẵn tại thời điểm dự đoán**.
- Tạo nhãn đúng với thời gian thực trên trục UTC, không gán nhãn qua cuối tuần hay giờ nghỉ.
- Chia dữ liệu theo thời gian sao cho nhãn của tập trước không rơi vào khoảng thời gian của tập sau.
- Ghi lại schema có version để XGBoost (Prompt #5) và LSTM/GRU dùng đúng cột, đúng thứ tự.

## 2. Prediction origin

Trong MT5, `time` là thời điểm **mở** nến. Một nến chỉ dùng được khi đã đóng.

| Cột | Định nghĩa | Ví dụ: nến 09:00–10:00 UTC |
|---|---|---|
| `time` (= candle open time, index) | thời điểm mở nến | 09:00 |
| `prediction_origin` | `time + 1h`: nến đã đóng, được phép dùng dữ liệu của nó | 10:00 |
| nến mục tiêu 1H | nến mở lúc `time + 1h` | 10:00–11:00 |
| `target_time_1h` | `prediction_origin + 1h` (lúc nến mục tiêu đóng) | 11:00 |
| nến mục tiêu 4H | nến mở lúc `time + 4h` | 13:00–14:00 |
| `target_time_4h` | `prediction_origin + 4h` | 14:00 |

Feature của dòng `time = T` chỉ dùng các nến có thời điểm mở ≤ T, tức dữ liệu đã có tại `prediction_origin`. Feature thời gian (giờ, thứ) được tính tại `prediction_origin`.

## 3. Các nhóm feature (130 feature)

Mỗi feature có metadata trong schema: **nhóm**, **thang đo** (`price_level` = đơn vị USD, đi theo mức giá; `relative` = tỷ lệ / return / oscillator; `activity` = tick volume, spread; `calendar` = thời gian, gap), **warm-up** và **nullable** (có được phép NaN sau warm-up hay không, kèm lý do).

**Quy ước quan trọng:** mọi period / window / lag được tính theo **số nến quan sát được**, giống cách MT5 tính chỉ báo. 24 nến có thể dài hơn 24 giờ nếu có giờ nghỉ hoặc cuối tuần. Tên cột vì thế dùng số nến (`_24`), không dùng `_24h`; khoảng cách thời gian thật nằm trong `elapsed_hours_lag_n`.

### 3.1. Raw (3) – `features/build_features.py`

`close`, `tick_volume`, `spread` của nến hiện tại. `real_volume` bị loại vì luôn bằng 0.

### 3.2. Price action (12) – `features/price_action.py`

| Feature | Công thức | Ý nghĩa |
|---|---|---|
| `candle_body` | close − open | biến động ròng trong giờ (dấu = hướng) |
| `candle_body_abs` | \|close − open\| | độ lớn biến động ròng |
| `candle_range` | high − low | toàn bộ biên độ trong giờ |
| `upper_wick` | high − max(open, close) | giá lên cao nhưng bị đẩy xuống (áp lực bán) |
| `lower_wick` | min(open, close) − low | giá xuống thấp nhưng được mua lại |
| `body_to_range` | body_abs / range | ≈1: nến có xu hướng rõ; ≈0: lưỡng lự |
| `upper_wick_ratio`, `lower_wick_ratio` | wick / range | vị trí lực từ chối |
| `close_position` | (close − low) / range | 1 = đóng ở đỉnh nến, 0 = ở đáy |
| `candle_direction` | +1 / −1 / 0 | tăng / giảm / đứng yên |
| `candle_body_pct`, `candle_range_pct` | body / open, range / open | như trên nhưng so sánh được giữa các năm |

Nến phẳng (`high = low`, 2 nến trong dữ liệu thật) làm 4 tỷ lệ thành 0/0 → để **NaN** (`undefined_division`), không thay bằng số tùy ý.

### 3.3. Trend (11) – `features/indicators.py`

- `sma_20`, `sma_50`: trung bình cộng n close gần nhất, NaN cho n−1 nến đầu.
- `ema_20`, `ema_50`, `ema_200`: **EMA** với α = 2/(n+1). Khởi tạo (seed) bằng SMA của n giá trị đầu tại nến n−1, sau đó `EMA_t = α·close_t + (1−α)·EMA_(t−1)`. Warm-up n−1 nến. Đệ quy chỉ đi từ quá khứ đến hiện tại nên không phụ thuộc dữ liệu tương lai.
- Khoảng cách tương đối: `close_sma20_distance`, `close_sma50_distance`, `close_ema20_distance`, `close_ema50_distance`, `close_ema200_distance` = `(close − MA) / MA`; `ema20_ema50_distance = (EMA20 − EMA50) / EMA50`.

Ý nghĩa: EMA phản ánh xu hướng, phản ứng nhanh hơn SMA; khoảng cách tới EMA cho biết giá đang "kéo giãn" bao xa khỏi xu hướng. Không dùng centered moving average.

### 3.4. Momentum (11)

- **RSI 14 (Wilder)**: `gain = max(Δclose, 0)`, `loss = max(−Δclose, 0)`; trung bình làm mượt Wilder (α = 1/14, seed bằng trung bình 14 giá trị đầu); `RSI = 100 − 100 / (1 + avg_gain / avg_loss)`. Không có loss → 100; không có gain lẫn loss → 50. Giá trị đầu tiên ở nến thứ 15. RSI đo tỷ lệ lực tăng so với lực giảm gần đây (thang 0–100).
- **MACD (12, 26, 9)**: `macd_line = EMA12 − EMA26`, `macd_signal = EMA9(macd_line)`, `macd_hist = line − signal` (USD); `*_norm` chia cho close (không phụ thuộc mức giá). MACD đo động lượng xu hướng, histogram cho biết động lượng đang mạnh lên hay yếu đi.
- **ROC** `roc_1, roc_4, roc_12, roc_24` = `close_T / close_(T − n nến) − 1`.

### 3.5. Volatility (3)

- **True Range có xét gap**: `TR = max(high − low, |high − prev_close|, |low − prev_close|)` **chỉ khi** nến trước mở đúng 1 giờ trước. Nến đầu tiên, nến sau cuối tuần / giờ nghỉ / thiếu dữ liệu: `TR = high − low`. Lý do: cú nhảy giá qua khoảng đóng cửa không phải biến động trong một giờ; nó được mô tả riêng bằng `bar_return` và `is_after_gap`.
- `atr_14`: Wilder smoothing của TR (USD), warm-up 13 nến; `atr_14_pct = ATR / close`. ATR đo biên độ dao động trung bình mỗi nến.
- Độ lệch chuẩn return và biên độ trung bình theo cửa sổ nằm ở nhóm rolling (một chỗ duy nhất, tránh trùng).

### 3.6. Lag (37) – `features/lag_features.py`

Với `n ∈ {1, 2, 3, 4, 6, 12, 24}` nến:

- `close_lag_n`, `range_lag_n`, `tick_volume_lag_n`: giá trị của nến **n nến trước** (chỉ `shift(+n)`, không bao giờ shift âm).
- `return_lag_n`: `return_1h` của nến n nến trước.
- `elapsed_hours_lag_n`: số giờ thật giữa nến hiện tại và nến n nến trước.
- `return_1h`: `close_T / close_(T−1) − 1` **chỉ khi** nến trước cách đúng 1 giờ, ngược lại NaN (`time_gap`).
- `bar_return`: thay đổi so với nến trước bất kể khoảng cách (đọc kèm `elapsed_hours_lag_1`).

Trên dữ liệu thật, tỷ lệ dòng mà "n nến trước = đúng n giờ trước" là: n=1: 95.6%, n=4: 82.4%, n=12: 47.3%, n=24: **0%** (24 nến liên tiếp luôn chứa ít nhất một giờ nghỉ hằng ngày, nên luôn dài hơn 24 giờ). Vì vậy không có cột nào được đặt tên kiểu `lag_4h`.

### 3.7. Rolling (44) – `features/rolling_features.py`

Với cửa sổ `w ∈ {6, 12, 24, 48}` nến (căn phải: nến hiện tại và w−1 nến trước):

| Feature | min_periods |
|---|---|
| `close_mean_w`, `close_std_w`, `close_min_w`, `close_max_w` | w |
| `close_zscore_w = (close − mean) / std`, `close_range_position_w = (close − min) / (max − min)` | w (NaN khi mẫu số = 0) |
| `return_mean_w`, `return_std_w`: chỉ trên **return 1h hợp lệ** (return qua gap bị bỏ qua) | max(2, w // 2) return hợp lệ |
| `tick_volume_mean_w`, `range_mean_w`, `range_pct_mean_w` | w |

### 3.8. Time (9) – `features/time_features.py`

Tại `prediction_origin` (UTC): `hour_utc`, `day_of_week` (0 = thứ Hai), `month`, `hour_sin/cos = sin/cos(2π·hour/24)`, `day_sin/cos = sin/cos(2π·dow/7)`, `is_weekend` (origin rơi vào thứ Bảy/Chủ nhật, thực tế chỉ có các nến đầu tiên sau khi mở cửa tuần tối Chủ nhật), `is_after_gap` (nến trước cách hơn 1 giờ). Mã hóa sin/cos giúp mô hình hiểu 23h và 0h gần nhau.

### 3.9. Feature set

Schema lưu hai tập feature, chọn **chỉ dựa trên định nghĩa**, không dựa trên kết quả target:

- `all`: 130 feature.
- `scale_free`: 80 feature, bỏ các feature `price_level` (USD). Lý do từ EDA: khoảng giá của tập test nằm hoàn toàn trên khoảng giá của tập train, nên mô hình cây không thể học các feature theo mức giá tuyệt đối.

## 4. Tạo target – `data/targets.py`

| Cột | Công thức |
|---|---|
| `target_close_1h` | Close của nến mở lúc `T + 1h` |
| `target_close_4h` | Close của nến mở lúc `T + 4h` |
| `target_return_1h` | `target_close_1h / close_T − 1` |
| `target_return_4h` | `target_close_4h / close_T − 1` |
| `target_time_1h`, `target_time_4h` | `prediction_origin + h` |
| `target_available_1h`, `target_available_4h` | nhãn hợp lệ hay không |

Cách tính: với mỗi dòng, tra nến có thời điểm mở **đúng bằng** `T + h` trên trục UTC (`index + h giờ`), không dịch theo số dòng. Target 4H yêu cầu **đủ cả bốn nến** `T+1h, T+2h, T+3h, T+4h` (`target.require_contiguous_hours: true`). Thêm điều kiện nến mục tiêu đã đóng trước `as_of` (mặc định: lúc đóng của nến cuối cùng trong dữ liệu). Nếu không thỏa: `target_available = False`, giá trị NaN; không forward fill, không nội suy.

**Vì sao không dùng `shift(-4)`:** trên dữ liệu thật, `shift(-1)` gán nhãn sai cho 1,780 dòng và `shift(-4)` cho **7,116 dòng** (ví dụ nến tối thứ Sáu nhận giá của tối Chủ nhật làm "giá sau 4 giờ").

Lý do không có nhãn được phân loại theo lịch thị trường (`quality.GapRules`): `end_of_data`, `weekend`, `daily_break`, `unclassified_gap` (ngày lễ, thay đổi phiên của broker, thiếu dữ liệu).

## 5. Cuối tuần và time gap

| Tình huống | Cách xử lý |
|---|---|
| Return qua gap | `return_1h` = NaN; `bar_return` + `elapsed_hours_lag_1` + `is_after_gap` mô tả riêng |
| True Range sau gap | không dùng close trước; TR = high − low |
| Lag qua gap | vẫn là "n nến trước", kèm `elapsed_hours_lag_n` |
| Rolling return | chỉ dùng return 1h hợp lệ |
| Target qua gap | không hợp lệ (NaN) |
| Nến bị thiếu | không tạo nến giả, không fill |

## 6. NaN và warm-up

Nguyên nhân NaN được tách riêng và thống kê trong `feature_summary.json`:

| Nguyên nhân | Ví dụ | Xử lý |
|---|---|---|
| `warmup` | 199 nến đầu chưa có EMA 200 | Dòng chưa đủ feature bắt buộc bị loại khỏi supervised / inference |
| `time_gap` | `return_1h` sau cuối tuần | Feature *nullable*: giữ NaN |
| `undefined_division` | tỷ lệ của nến phẳng | Feature *nullable*: giữ NaN |
| `unexplained` | lỗi dữ liệu | Phải bằng 0, nếu khác 0 sẽ có cảnh báo |

Một dòng là `feature_complete` khi mọi feature **bắt buộc** (110 feature không nullable) đều có giá trị. 20 feature nullable (`return_1h`, `return_lag_n`, 4 tỷ lệ price action, `close_zscore_w`, `close_range_position_w`) giữ NaN: XGBoost xử lý NaN trực tiếp; LSTM/GRU cần một bước impute tường minh (fit trên train) ở bước Deep Learning. Không fill bằng 0, không backward fill.

## 7. Chia Train / Validation / Test – `data/splits.py`

1. Chỉ các mẫu **có nhãn** (đủ feature và có ít nhất một target) tham gia, sắp theo `prediction_origin`.
2. Hai ranh giới đặt theo tỷ lệ mục tiêu 70 / 15 / 15 số mẫu có nhãn: `B1` (bắt đầu validation), `B2` (bắt đầu test).
3. **Purge:** mẫu train có `prediction_origin` trong vòng `purge_gap_hours = 4` giờ trước `B1` (và mẫu validation trong vòng 4 giờ trước `B2`) bị loại khỏi mọi tập, vì horizon của nó chạm sang tập sau. Vì `purge_gap_hours ≥ horizon lớn nhất`, mọi nhãn được giữ thỏa `target_time < ranh giới tiếp theo`.
4. Mỗi mẫu thuộc tối đa một tập. Mỗi dòng có cờ `use_1h` / `use_4h`: mô hình 1H dùng các dòng `use_1h`, mô hình 4H dùng các dòng `use_4h`. Nhờ vậy mẫu 1H hợp lệ không bị bỏ chỉ vì thiếu target 4H. Dùng một bộ file chung thay vì hai bộ riêng để hai horizon có cùng ranh giới thời gian.
5. Feature của validation/test được phép dùng lịch sử giá thuộc giai đoạn train (dữ liệu đó đã tồn tại tại thời điểm dự đoán). Feature được tính trên toàn bộ timeline trước khi chia, và tính nhân quả đã được kiểm chứng (mục 8).

`TrainOnlyScaler` (`data/preprocessing.py`) dành cho các mô hình cần chuẩn hóa: **từ chối fit** nếu có dòng nào không thuộc train, transform validation/test bằng thống kê của train, lưu được trạng thái để dùng khi inference. Dataset chuẩn trong `data/processed/` **không** bị scale.

## 8. Data leakage

Data leakage là khi mô hình, lúc huấn luyện hoặc đánh giá, nhìn thấy thông tin mà trong thực tế chưa có tại thời điểm dự đoán. Kết quả đánh giá khi đó sẽ tốt giả tạo.

| Nguy cơ | Biện pháp | Kiểm chứng (thực sự chạy) |
|---|---|---|
| Feature dùng dữ liệu tương lai | shift dương, cửa sổ căn phải, đệ quy tiến | Test: thêm dữ liệu sau T hoặc đổi giá sau T, feature đến T không đổi. Pipeline: **tính lại feature trên dữ liệu bị cắt tại B1 và B2**, so với feature đầy đủ: 0 giá trị thay đổi |
| Target sai thời điểm | tra theo timestamp, cần đủ nến liên tục | `target_alignment`: 2,000 dòng ngẫu nhiên tính lại bằng tra cứu trực tiếp, 0 sai lệch |
| Target / metadata bị dùng làm feature | danh sách `feature_columns` cố định trong schema | `schema_*`: không có cột target trong feature, kiểu float64, không Inf, không NaN ở feature bắt buộc |
| Nhãn train rơi vào giai đoạn validation | purge 4 giờ trước ranh giới | `train_targets_before_validation`, `validation_targets_before_test` |
| Xáo trộn thời gian / trùng mẫu | không shuffle; một mẫu một tập | `chronological_order`, `no_shared_rows` |
| Scaler fit trên toàn bộ dữ liệu | dataset không scale; `TrainOnlyScaler` | Unit test: fit trên validation/test bị từ chối |
| Chọn feature theo test | feature set chỉ dựa trên định nghĩa | – (chưa có bước chọn feature) |

Nếu một kiểm tra thất bại, `save_dataset` từ chối ghi file. Phạm vi các kiểm tra này: đảm bảo **cách tạo dữ liệu** không rò rỉ. Việc dùng tập test đúng một lần do quy trình huấn luyện ở các bước sau đảm bảo.

## 9. Schema và file output

| File | Nội dung |
|---|---|
| `data/processed/xauusd_h1_features.parquet` | Mọi nến: `time`, `prediction_origin`, OHLCV gốc, 130 feature, `feature_complete`. **Không có target** |
| `data/processed/xauusd_h1_supervised.parquet` | Các dòng đủ feature: feature + `target_*` + `target_time_*` + `target_available_*`. Dòng huấn luyện được cho horizon h là dòng có `target_available_<h>h = True` |
| `data/processed/xauusd_h1_inference_ready.parquet` | Các dòng đủ feature, không cần target, **gồm cả các nến mới nhất** |
| `data/processed/splits/{train,validation,test}.parquet` | Mẫu có nhãn của từng tập, thêm `split`, `use_1h`, `use_4h` |
| `data/processed/xauusd_h1_feature_schema.json` | Schema (bản đi kèm dữ liệu) |
| `artifacts/reports/features/feature_schema.json` | Bản sao schema |
| `artifacts/reports/features/feature_summary.json` | Feature, nhóm, NaN theo nguyên nhân, warm-up, thống kê, số mẫu qua từng bước |
| `artifacts/reports/features/target_summary.json` | Số target hợp lệ, lý do không có nhãn, thống kê return |
| `artifacts/reports/features/split_summary.json` | Ranh giới, khoảng thời gian, số mẫu, purge, toàn bộ kết quả kiểm tra |
| `artifacts/figures/features/*.png` | Close + EMA, RSI, MACD, ATR, phân phối target, tương quan (chỉ train), timeline split, NaN theo nguyên nhân |

Schema (`schema_version`, `fingerprint` = hash của version + danh sách feature theo thứ tự) liệt kê: `feature_columns`, `required_features`, `nullable_features`, `feature_sets`, metadata từng feature, `target_columns`, `target_metadata_columns` và `never_use_as_features`. Mô hình phải chọn cột theo schema, **không** lấy "mọi cột số".

## 10. Cách chạy

```powershell
python scripts/02_eda.py                         # nếu chưa có data/interim/xauusd_h1_cleaned.parquet
python scripts/02_build_dataset.py --check-only  # kiểm tra input + cấu hình, không ghi gì
python scripts/02_build_dataset.py               # build + kiểm tra + ghi output
python scripts/02_build_dataset.py --skip-plots
jupyter lab notebooks/02_feature_engineering.ipynb
```

Cấu hình: tham số feature ở `configs/features.yaml`; horizon, `require_contiguous_hours` ở `target` và tỷ lệ chia, `purge_gap_hours` ở `split` của `configs/base.yaml`. Mỗi giá trị chỉ có một nơi khai báo.

## 11. Kết quả thực tế (chạy ngày 2026-11-13)

| Bước | Số mẫu |
|---|---|
| Nến đã làm sạch | 40,438 |
| Đủ feature (`feature_complete`) | 40,239 (warm-up 199 dòng, do EMA 200; 0 dòng thiếu feature sau warm-up) |
| Target 1H hợp lệ (trong số dòng đủ feature) | 38,466 |
| Target 4H hợp lệ | 33,152 |
| Mẫu có nhãn | 38,466 |
| Purged | 8 (4 trước mỗi ranh giới) |

Lý do không có nhãn (trên các dòng đủ feature):

| Horizon | weekend | daily_break | unclassified_gap | end_of_data |
|---|---|---|---|---|
| 1H | 307 | 1,245 | 220 | 1 |
| 4H | 1,227 | 4,977 | 879 | 4 |

4H mất nhiều mẫu hơn vì mỗi giờ nghỉ hằng ngày làm mất nhãn 4H của 4 nến trước đó.

| Tập | Số mẫu | Tỷ lệ | Nến đầu → nến cuối (open time, UTC) | Dùng cho 1H | Dùng cho 4H |
|---|---|---|---|---|---|
| Train | 26,922 | 70.0% | 2020-01-14 19:00 → 2024-10-17 10:00 | 26,922 | 23,225 |
| Validation | 5,766 | 15.0% | 2024-10-17 15:00 → 2025-10-27 13:00 | 5,766 | 4,965 |
| Test | 5,770 | 15.0% | 2025-10-27 18:00 → 2026-11-13 04:00 | 5,770 | 4,955 |

Ranh giới (theo `prediction_origin`): validation từ 2024-10-17 16:00, test từ 2025-10-27 19:00. `target_time` muộn nhất được dùng trong train là 2024-10-17 15:00 (trước ranh giới 1 giờ), trong validation là 2025-10-27 18:00.

Tất cả 16 kiểm tra PASS. Cảnh báo:

- Close của tập test (3,870–5,563) nằm hoàn toàn trên mức cao nhất của tập train (2,687) → nên dự đoán `target_return_*` và ưu tiên feature set `scale_free` cho mô hình cây.
- Độ biến động return 1h của test gấp **1.77 lần** train → có thay đổi chế độ biến động giữa các tập.

## 12. Hướng sử dụng cho mô hình

**Baseline & XGBoost (Prompt #5):**

- Đọc `splits/*.parquet` và schema; X = `frame[schema.feature_sets["scale_free"]]` (hoặc `"all"` để so sánh), y = `target_return_<h>h`, lọc dòng `use_<h>h`. Một mô hình cho mỗi horizon.
- Quy đổi dự đoán về giá: `close_pred = close_T · (1 + return_pred)`; báo cáo cả MAE theo USD lẫn theo return.
- Baseline persistence: `close(T+h) = close_T` (tức return = 0).
- Early stopping và chọn hyper-parameter trên validation; test chỉ dùng một lần.

**LSTM / GRU:**

- Tạo chuỗi từ các dòng liên tiếp của `xauusd_h1_features.parquet` (dùng được lịch sử trước ranh giới); nhãn và thời điểm của chuỗi lấy theo dòng cuối và cờ `use_<h>h`.
- Chuẩn hóa bằng `TrainOnlyScaler` fit trên train, lưu kèm model; impute NaN của feature nullable bằng một quy tắc fit trên train, kèm cờ mask.
- Cân nhắc dùng `elapsed_hours_lag_1` / `is_after_gap` để mô hình biết khi chuỗi đi qua khoảng nghỉ.
