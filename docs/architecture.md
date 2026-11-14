# Kiến trúc hệ thống – Gold Price Prediction

Tài liệu mô tả luồng dữ liệu từ MetaTrader 5 đến Dashboard. Bước 01 (thu thập + kiểm tra chất lượng dữ liệu gốc, xem [data_collection.md](data_collection.md)) bước 02a (làm sạch + EDA, xem [eda_report.md](eda_report.md)) bước 02b (feature + target + split, xem [feature_engineering.md](feature_engineering.md)), bước 03–04 (Naive + XGBoost, xem [xgboost_training.md](xgboost_training.md)) bước 05–06 (LSTM/GRU, xem [deep_learning.md](deep_learning.md)) và Streamlit Dashboard (xem [dashboard.md](dashboard.md)) đã được triển khai.

## 1. Tổng quan luồng dữ liệu

```text
┌──────────────────┐   01_collect_data.py   ┌──────────────┐
│ MetaTrader 5     │ ─────────────────────► │ data/raw/    │  Nến H1 gốc (UTC), Parquet
│ Desktop + API    │   data/mt5_client.py   └──────┬───────┘
└──────────────────┘                               │
                                                   │ 02_eda.py
                                                   ▼
                                   ┌──────────────────────────────┐
                                   │ Cleaning + EDA               │  data/cleaning.py, data/quality.py
                                   │ - duplicate/conflict, OHLC   │  analysis/{statistics,eda,
                                   │ - phân loại gap, cờ outlier  │            visualization}.py
                                   │ - thống kê, biểu đồ          │  → artifacts/reports/eda/,
                                   └──────────────┬───────────────┘    artifacts/figures/eda/
                                                  ▼  data/interim/<stem>_cleaned.parquet
                                                  │ 02_build_dataset.py
                                   ┌──────────────────────────────┐
                                   │ Feature Engineering + Target │  features/build_features.py
                                   │ - feature chỉ dùng quá khứ   │  data/targets.py
                                   │ - target Close T+1H, T+4H    │
                                   │ - split theo thời gian       │
                                   └──────────────┬───────────────┘
                                                  ▼  data/processed/{train,validation,test}
                                   ┌──────────────────────────────┐
                                   │ Model Training               │  03_train.py
                                   │ Baseline | XGBoost | LSTM|GRU│  models/*
                                   └──────────────┬───────────────┘
                                                  ▼  artifacts/models/
                                   ┌──────────────────────────────┐
                                   │ Evaluation                   │  04_evaluate.py
                                   │ MAE, RMSE, MAPE, DA, skill   │  evaluation/metrics.py
                                   └──────────────┬───────────────┘
                                                  ▼  artifacts/metrics/, artifacts/figures/
                                   ┌──────────────────────────────┐
                                   │ Streamlit Dashboard          │  app/streamlit_app.py
                                   └──────────────────────────────┘
```

Mỗi bước đọc đầu vào từ thư mục của bước trước và ghi kết quả ra file, nên có thể chạy lại từng bước độc lập mà không cần tải lại dữ liệu từ MT5.

## 2. Chi tiết từng tầng

### 2.1. Thu thập dữ liệu (`data/mt5_client.py`, `data/collect.py`, `data/storage.py`) – đã triển khai

- Kết nối MT5, mặc định dùng tài khoản đang đăng nhập trong terminal; `.env` là tùy chọn và không bao giờ commit.
- Tải nến H1 của `XAUUSD` từ `start_date` đến `end_date` (`null` = thời điểm hiện tại, UTC) bằng `copy_rates_range` theo từng chunk.
- Các cột: `time, open, high, low, close, tick_volume, spread, real_volume`.
- **Múi giờ:** MT5 trả về thời gian theo *giờ server của broker* (thường UTC+2/UTC+3 tùy DST), không phải UTC thật. `data.broker_timezone` + `data.broker_time_offset_hours` phải được xác minh (`--check-only`); script đối chiếu với tick mới nhất và dừng nếu lệch.
- **Nến chưa đóng:** giữ nến khi `open_time + 1h <= now (UTC)`.
- Kiểm tra chất lượng ngay ở bước này; lỗi nghiêm trọng thì không ghi file. Lưu Parquet + CSV + metadata JSON vào `data/raw/`, ghi atomic, cập nhật incremental có overlap, không gộp dữ liệu khác nguồn.

### 2.2. Làm sạch & EDA (`data/cleaning.py`, `analysis/`) – đã triển khai

- Đọc raw **nguyên trạng** (`storage.read_parquet_table` / `read_csv_table`) để phát hiện timestamp trùng; kiểm tra metadata cùng nguồn.
- Duplicate giống hệt → giữ 1 dòng; duplicate mâu thuẫn → dừng (mặc định). Dòng sai OHLC/volume → bỏ và báo cáo, không sửa giá; quá ngưỡng → dừng.
- Gap được phân loại bằng `quality.detect_gaps`, không lấp. Outlier (IQR, robust z, rolling robust z) chỉ gắn cờ.
- Lỗi nghiêm trọng → không ghi `data/interim/`. Kết quả: `data/interim/<stem>_cleaned.parquet`, báo cáo JSON/CSV, 14 biểu đồ.
- Thống kê EDA dùng toàn mẫu, chỉ để mô tả. Chi tiết: [eda_report.md](eda_report.md).

### 2.3. Kiểm tra chất lượng (`data/quality.py`) – đã triển khai, dùng ở bước 01 và 02a

- Index là `DatetimeIndex` có timezone UTC, đã sắp xếp, không trùng lặp.
- Kiểm tra schema: đủ cột, giá dương, `high >= max(open, close)`, `low <= min(open, close)`.
- Phát hiện khoảng trống và phân loại:
  - **Dự kiến:** cuối tuần, giờ nghỉ hằng ngày của thị trường vàng, ngày lễ.
  - **Bất thường:** thiếu nến trong giờ giao dịch → ghi vào báo cáo.
- **Không** forward-fill giá qua các khoảng thị trường đóng cửa (sẽ tạo ra nến giả).

### 2.4. Feature Engineering & Target – đã triển khai (chi tiết: [feature_engineering.md](feature_engineering.md)) (`features/`, `data/targets.py`)

- Feature tại thời điểm `t` chỉ dùng các nến có thời gian mở `<= t`. Rolling window căn phải.
- `prediction_origin = t + 1h` (nến đã đóng). Target căn theo **thời gian thực** (`alignment: clock`):
  `target_close_1h(t) = close(t + 1h)`, `target_close_4h(t) = close(t + 4h)`, kèm `target_return_*`.
  Target 4H cần đủ các nến `t+1h ... t+4h`; thiếu nến → `target_available = False`, giá trị NaN (không fill).
  Lý do: dùng `shift(-h)` theo số dòng sẽ khiến "1 giờ sau" của nến tối thứ Sáu thành nến tối Chủ nhật.

### 2.5. Phân chia dữ liệu & kiểm soát data leakage

```text
|------------ train (70%) ------------|gap|--- valid (15%) ---|gap|--- test (15%) ---|
                                       ≥4h                     ≥4h
```

- Chia theo thứ tự thời gian, **không shuffle**.
- Ranh giới đặt trên `prediction_origin`; mẫu trong `purge_gap_hours >= horizon lớn nhất` trước mỗi ranh giới bị loại để target của tập trước không rơi vào khoảng thời gian của tập sau. Cờ `use_1h` / `use_4h` cho từng horizon.
- Pipeline chạy các kiểm tra leakage (căn chỉnh target, tính lại feature trên dữ liệu bị cắt tại ranh giới, thứ tự split); thất bại thì không ghi file.
- Scaler / normalizer chỉ được `fit` trên tập train.
- Chọn hyper-parameter dựa trên validation; tập test chỉ dùng một lần để báo cáo cuối.

### 2.6. Huấn luyện mô hình (`models/`)

| Mô hình | File | Ghi chú |
|---|---|---|
| Persistence baseline | `baseline.py` | `close(t+h) = close(t)` – mốc tối thiểu phải vượt qua |
| XGBoost | `xgboost_model.py` | Feature dạng bảng, một model cho mỗi horizon |
| LSTM / GRU | `deep_learning/` (`lstm.py`, `gru.py`, `trainer.py`, ...) | Cửa sổ L nến quá khứ (24/48/72), dự đoán return, PyTorch (optional, `scripts/05_train_dl.py`, `06_evaluate_dl.py`) |

Tất cả dùng `random_seed` từ `configs/base.yaml` để tái lập kết quả. LSTM/GRU được so sánh với Naive và XGBoost trên giao các sample của mọi model (`evaluation/compare_dl.py`).

### 2.7. Đánh giá (`evaluation/metrics.py`)

- MAE, RMSE (đơn vị USD), MAPE.
- Directional accuracy (đúng hướng tăng/giảm).
- Skill score so với baseline: `1 - MAE_model / MAE_baseline`.

### 2.8. Dashboard (`app/streamlit_app.py`)

Giao diện ở `app/` (`st.navigation`, 5 trang), business logic ở `gold_forecast.dashboard` (không import Streamlit). Dashboard đọc `data/` và `artifacts/`, dự báo bằng `predict_latest` / `predict_latest_dl` cho đúng model được chọn, và chỉ ghi vào hai chỗ: log dự báo forward (`artifacts/predictions/live/`), và khi người dùng bấm Refresh thì ghi `data/raw` (incremental, bước 01) cùng `data/live` (cleaned + feature). Dashboard không bao giờ ghi `data/interim`, `data/processed` hay model; **không** train lại và **không** tạo tín hiệu giao dịch. Chi tiết: [dashboard.md](dashboard.md).

## 3. Cấu hình

| File | Nội dung |
|---|---|
| `configs/base.yaml` | Symbol, timeframe, khoảng thời gian, horizon, split, đường dẫn, seed |
| `configs/models.yaml` | Hyper-parameter Naive / XGBoost, tùy chọn đánh giá dùng chung |
| `configs/deep_learning.yaml` | LSTM / GRU: sequence, scaling, training, kiến trúc, tuning |
| `.env` | Thông tin đăng nhập MT5 (bí mật, không commit) |

Mọi đường dẫn tương đối trong config được resolve từ thư mục gốc project bằng `pathlib` (`gold_forecast.config.get_path`).

## 4. Ngoài phạm vi hiện tại

Bot phân tích giao dịch (Dow Theory, Trendline), tín hiệu BUY/SELL và tự động đặt lệnh **không** nằm trong phạm vi giai đoạn này.
