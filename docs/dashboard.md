# Streamlit Dashboard

Dashboard dùng các model đã huấn luyện ở Prompt #5 và #6 (Naive, XGBoost Return, LSTM, GRU; XGBoost Direct chỉ hiển thị để so sánh) để dự báo giá đóng cửa XAUUSD H1 tại T+1H và T+4H, đồng thời hiển thị dữ liệu, kết quả đánh giá và lịch sử dự báo.

> Chỉ phục vụ nghiên cứu: **không** có tín hiệu BUY/SELL, **không** đặt lệnh (`order_send()` không bao giờ được gọi), **không** train lại model.

## 1. Kiến trúc

```text
app/                                   <- giao diện (Streamlit), không chứa business logic
├── streamlit_app.py                   st.set_page_config + st.navigation + sidebar
├── views/                             5 trang
│   ├── overview.py                    1. Overview
│   ├── prediction.py                  2. AI Price Prediction
│   ├── comparison.py                  3. Model Comparison
│   ├── historical.py                  4. Historical Analysis
│   └── history.py                     5. Prediction History
└── components/
    ├── state.py                       cache (st.cache_data / st.cache_resource), AppState
    ├── charts.py                      biểu đồ Plotly (hàm thuần: dữ liệu -> Figure)
    ├── widgets.py                     bảng key/value, badge trạng thái, cảnh báo Stale
    ├── sidebar.py                     sidebar + nút Refresh XAUUSD Data
    └── formatting.py                  định dạng giá, %, thời gian UTC/local

src/gold_forecast/dashboard/           <- business logic, KHÔNG import streamlit (test được)
├── settings.py                        DashboardSettings = base + models + deep_learning + dashboard.yaml
├── data_service.py                    chọn nguồn dữ liệu (live/research), load, độ mới (freshness)
├── model_service.py                   danh mục model, trạng thái, version, model tốt nhất trên Validation
├── prediction_service.py              điều phối inference, ForecastResult chuẩn hóa
├── history_service.py                 log dự báo forward, cập nhật actual, tính sai số
├── comparison_service.py              so sánh trên common samples từ file dự đoán đã lưu
└── refresh_service.py                 Refresh: MT5 -> raw -> cleaned -> features (data/live)

configs/dashboard.yaml                 tùy chọn hiển thị / runtime
.streamlit/config.toml                 theme tối (navy + gold), ẩn traceback với người dùng
```

**Vì sao business logic nằm trong `src/` thay vì `app/services/`?** Prompt đề xuất `app/services/`, nhưng `app/` không phải package được cài đặt, nên test sẽ phải chỉnh `sys.path` (CLAUDE.md cấm việc này). Đặt service trong `gold_forecast.dashboard` giúp chúng import được ở mọi nơi, test được bằng pytest và vẫn import được khi không có `streamlit`/`torch` (có test kiểm tra). `app/` chỉ còn phần trình bày và cache.

**Vì sao `views/` thay vì `pages/`?** Ứng dụng dùng `st.navigation` (Streamlit ≥ 1.36). Thư mục tên `pages/` sẽ kích hoạt cơ chế multipage cũ, nên mình đặt tên khác để tránh hai cơ chế chồng lên nhau.

Tái sử dụng code (không viết lại):

| Việc | Hàm của pipeline được gọi |
|---|---|
| Inference Naive / XGBoost | `models.inference.predict_latest(..., models={name}, loader=...)` |
| Inference LSTM / GRU | `models.deep_learning.inference.predict_latest_dl(..., models={name}, checkpoint_loader=...)` |
| Load model | `models.registry.load_forecaster`, `models.deep_learning.checkpoints.load_checkpoint` |
| So sánh công bằng | `evaluation.compare_dl.compare_on_common_samples` |
| Metrics | `evaluation.metrics` (MAE, RMSE, directional accuracy) |
| Thu thập dữ liệu | `data.collect.collect` (incremental, bước 01) |
| Làm sạch | `data.cleaning.clean_candles` (bước 02a, không chạy EDA) |
| Feature | `data.dataset.build_dataset` (bước 02b) |
| Gap / lịch thị trường | `data.quality.GapRules`, `detect_gaps` |

Thay đổi duy nhất ở code cũ: `predict_latest` / `predict_latest_dl` nhận thêm hai tham số tùy chọn, `models` (chỉ dự báo những model được chọn) và loader (cho phép dùng model đã cache). Khi không truyền, hành vi giữ nguyên như trước.

## 2. Cài đặt và chạy

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dashboard,dl]"        # streamlit + torch (LSTM/GRU)
python -m pip install -e ".[mt5]"                 # tùy chọn: để dùng nút Refresh (Windows)
python -m streamlit run app/streamlit_app.py      # chạy từ thư mục gốc project
```

Trình duyệt mở `http://localhost:8501`. Phải chạy lệnh **từ thư mục gốc** để Streamlit đọc được `.streamlit/config.toml`. Package `gold_forecast` được import nhờ `pip install -e .`; còn `components` được import vì Streamlit tự thêm thư mục `app/` vào `sys.path`.

Lần mở đầu tiên mất khoảng 15–25 giây: Streamlit import PyTorch, rồi load và kiểm tra cả 10 model. Các lần sau dùng cache nên nhanh.

Nếu không cài `torch`, LSTM/GRU hiển thị *Unable To Load (PyTorch is not installed)*, còn Naive và XGBoost vẫn dùng được.

## 3. Các trang

| Trang | Nội dung |
|---|---|
| **Overview** | Thông tin hệ thống (broker/server, nến cuối, phạm vi dữ liệu, số nến, chất lượng dữ liệu); market snapshot của **nến đã đóng** cuối cùng (không gọi là "live price"); bảng trạng thái 10 model; biểu đồ nến 24h / 7d / 30d / 90d / Custom |
| **Price Prediction** | Chọn model và horizon, nút *Generate Prediction*, kết quả, biểu đồ forecast, JSON |
| **Model Comparison** | Validation / Test, 1H / 4H: bảng MAE, RMSE, DA, cải thiện so với Naive, số sample, version, thời gian train; 6 tab biểu đồ (MAE/RMSE, DA, actual vs predicted, phân phối sai số, residuals, loss curves) |
| **Historical Analysis** | Biểu đồ nến + EMA20/50/200, SMA20, RSI14, MACD, ATR14 (đọc từ file feature của bước 02b), volume; phân phối return, rolling volatility, volatility theo giờ / theo thứ; chất lượng dữ liệu (gap theo loại, missing, cảnh báo, metadata nguồn) |
| **Prediction History** | Dự báo forward đã log, nút *Update actual prices*, MAE / RMSE / DA, sai số theo model và theo horizon |

Sidebar hiển thị: tên project, nguồn dữ liệu, broker server, nến cuối, lần tải dữ liệu cuối, badge độ mới, số model khả dụng, model đang chọn, trạng thái MT5 (hoặc *Read-only mode*) và nút Refresh. Có thể bật thêm hiển thị giờ `Asia/Ho_Chi_Minh`; dữ liệu lưu trữ luôn là UTC.

## 4. Load model và trạng thái model

`model_service.check_model` gán đúng một trạng thái cho mỗi model. Một model chỉ được coi là *Available* sau khi đã load thật sự:

| Trạng thái | Điều kiện |
|---|---|
| Not Trained | Không có trong registry (`model_registry.json` / `deep_learning_registry.json`) |
| Missing Artifact | Có trong registry nhưng thiếu file `.json` / `.pt` / `.meta.json` |
| Invalid Schema | Schema fingerprint lúc train khác schema hiện tại, hoặc có feature không thuộc schema |
| Unable To Load | File hỏng, SHA-256 không khớp metadata, registry không đọc được, thiếu PyTorch |
| Available | Load thành công và đã kiểm tra (hash, schema, kiến trúc, `load_state_dict(strict=True)`) |

Model chỉ được lấy từ đường dẫn ghi trong registry. Giao diện không có ô nhập đường dẫn và không cho upload file (có test kiểm tra). Checkpoint PyTorch được load bằng `weights_only=True`.

**Version** là 12 ký tự đầu của SHA-256 nội dung artifact (XGBoost: file `.json`; LSTM/GRU: `weights_sha256`). Nhờ vậy, khi một model được train lại, version đổi và lịch sử dự báo vẫn truy vết được.

**Cache**: model nằm trong `st.cache_resource`, với key là `(tên model, signature file artifact, signature registry, schema fingerprint)`. Signature gồm `(path, mtime_ns, size)`. Đổi widget không làm load lại model. Ngược lại, khi checkpoint thay đổi trên đĩa thì key đổi, nên không bao giờ dùng nhầm model cũ trong cache.

## 5. Chọn model

- **XGBoost** trên trang Prediction chỉ có *Return model* (dự báo return, `close = current_close × (1 + return)`). *Direct close model* không được đưa ra để dự báo: nó thất bại trên Validation vì phải ngoại suy ra ngoài vùng giá đã thấy lúc train (MAE ≈ 500 USD). Model này vẫn hiện trong bảng Model Status và trang Model Comparison để minh bạch, và `dashboard.default_model: xgb_direct` sẽ bị từ chối khi load cấu hình.
- **LSTM**, **GRU**, **Naive Baseline**.
- **Best Validation Model**: lấy từ kết quả chọn model trên **Validation** đã được ghi lại, cho từng horizon riêng. Nguồn ưu tiên là `deep_learning_registry.json` (so sánh Naive + XGBoost + LSTM + GRU trên giao các sample của Validation); nếu chưa có thì dùng `model_registry.json` của XGBoost. Test không bao giờ được dùng ở bước này (có test kiểm tra). Kết quả hiện tại là GRU cho cả 1H và 4H.
- **Both**: mỗi horizon dùng model riêng của horizon đó (`gru_1h`, `gru_4h`), không giả định một checkpoint dùng được cho cả hai.

Model không khả dụng thì không được chạy: dashboard hiển thị trạng thái và lý do, và nút Generate bị vô hiệu nếu không còn model nào chạy được.

## 6. Generate Prediction: luồng inference

```text
Generate Prediction
 1. load inference-ready dataset của nguồn đang dùng (data/live nếu hợp lệ, ngược lại data/processed)
 2. nến H1 mới nhất đã đóng, có đủ feature: T;  prediction_origin = T + 1h
 3. kiểm tra độ mới (freshness) theo lịch thị trường
 4. kiểm tra trạng thái model (chỉ Available mới được chạy)
 5-9. predict_latest / predict_latest_dl:
      - kiểm tra schema fingerprint lúc train == schema hiện tại; validate toàn bộ frame theo schema
      - XGBoost: vector feature của nến T, đúng thứ tự cột đã lưu trong registry
      - LSTM/GRU: cửa sổ L nến kết thúc ở T (L lấy từ checkpoint: 24 cho 1H, 48 cho 4H),
        cùng quy tắc hợp lệ như lúc train (chỉ được đi qua lần nghỉ đã biết; đủ feature),
        scaler fit trên Train được lưu sẵn trong checkpoint
      - kiểm tra cửa sổ dự báo (origin, origin + h] có rơi vào lần đóng cửa đã biết không
10. inference (model đã cache)
11. return -> close: predicted_close = current_close × (1 + predicted_return)
12. kiểm tra: origin == T + 1h, target_time == origin + h giờ (theo giờ đồng hồ, KHÔNG phải "h nến tiếp theo");
    predicted_close phải hữu hạn và > 0, nếu không thì status = error (không bao giờ thay bằng 0)
13. ghi log nếu là dự báo live hợp lệ
```

Kết quả của mọi model đều có cùng schema `ForecastResult`: symbol, timeframe, broker_server, model, model_name, model_version, horizon_hours, last_candle_open, prediction_origin, target_time, current_close, predicted_close, predicted_return, predicted_change, predicted_change_percent, status, note, data_source, dataset_version, schema_fingerprint, generated_at.

| Status | Ý nghĩa | Có hiển thị số? | Có log? |
|---|---|---|---|
| `ok` | Target time vẫn ở tương lai: dự báo live | có | có |
| `target_time_passed` | Dữ liệu cũ, target đã qua: dự báo lịch sử | có, gắn nhãn xám *Historical* | **không** |
| `market_closed_in_horizon` | Có nến trong horizon rơi vào lần nghỉ giữa phiên / cuối tuần | không | không |
| `invalid_sequence` | Cửa sổ LSTM/GRU không hợp lệ (thiếu lịch sử, gap chưa phân loại) | không | không |
| `model_unavailable` / `error` | Model không khả dụng / lỗi schema, giá trị NaN/Inf... | không | không |

**Tối ưu cho LSTM/GRU**: thay vì đưa cả ~40k dòng vào `predict_latest_dl`, dashboard chỉ truyền đoạn cuối gồm `max(10 × L, 500)` dòng. Tính hợp lệ của cửa sổ cuối và phép scale chỉ phụ thuộc vào L dòng của chính cửa sổ đó, nên kết quả **giống hệt** khi dùng full frame (có test so sánh). Thời gian giảm từ khoảng 2,6 giây xuống khoảng 0,05 giây cho mỗi model.

**Độ không chắc chắn**: mọi model đều chỉ trả về *point estimate*. Dashboard ghi rõ *"Point Forecast — No calibrated uncertainty interval available"* và không biến MAE hay accuracy thành một "confidence %".

**Biểu đồ forecast**: giá thực tế được vẽ tại thời điểm **đóng** nến (open + 1h), nên điểm cuối trùng với prediction origin. Forecast là các marker riêng (◆ 1H, ★ 4H; xanh = live, xám = historical) đặt tại target time. Đường nét đứt chỉ nối close cuối với từng forecast để thể hiện hướng; model **không** dự báo quỹ đạo giá giữa các mốc này. Vùng sau prediction origin được tô nhạt với nhãn *no actual data yet*.

## 7. Tính hợp lệ theo thời gian và dữ liệu cũ (Stale Data)

`data_service.assess_freshness` đếm số nến H1 mà lịch thị trường đã cấu hình (`quality.*` trong `base.yaml`: nghỉ 16:00–18:00 New York, đóng cửa thứ Sáu 16:00, mở lại Chủ nhật 18:00) **dự kiến đã đóng** sau nến cuối cùng đang lưu:

| Số nến thiếu | Trạng thái |
|---|---|
| 0 | Up to date |
| 1 … `stale_threshold_hours` (mặc định 3) | Delayed |
| > ngưỡng | **Stale Data** (cảnh báo nổi bật) |

- Giờ nghỉ giữa phiên và cuối tuần không bị tính là thiếu. Lịch không biết ngày lễ, nên ngày lễ có thể bị tính là thiếu (điều này được ghi rõ trên giao diện).
- Lịch này không bao giờ được dùng để khẳng định thị trường *đang mở*; giao diện chỉ ghi "Trading hours **per configured schedule**".
- Nếu nến cuối vẫn chưa đóng theo đồng hồ máy, trạng thái là *Clock mismatch*. Khi gặp trạng thái này, cần kiểm tra lại `data.broker_timezone` và đồng hồ máy tính.
- Ví dụ thực tế lúc viết tài liệu (thứ Bảy 14/11/2026): nến cuối là thứ Sáu 05:00 UTC, thiếu 15 nến giao dịch → Stale Data. Mọi dự báo khi đó đều là `target_time_passed`: vẫn hiển thị nhưng không được log.

## 8. Cập nhật dữ liệu (Refresh XAUUSD Data)

Nút trên sidebar chỉ chạy khi người dùng bấm, và chỉ bật khi đang chạy trên Windows và đã cài package `MetaTrader5`:

1. Kiểm tra môi trường (không import MT5 nếu chưa cần).
2. `MT5Client.connect()` → `collect()` **incremental** của bước 01: resolve symbol, kiểm tra broker clock, kiểm tra metadata (cùng broker server, symbol, schema), merge, kiểm tra chất lượng, ghi atomic `data/raw`. Kiểm tra thất bại thì không ghi gì.
3. `clean_candles` (quy tắc bước 02a). Không chạy EDA và không vẽ hình.
4. `build_dataset` (bước 02b). Mọi check phải đạt, và schema fingerprint phải **bằng** schema lúc train. Nếu `features.yaml` đã đổi, refresh bị từ chối vì dashboard không bao giờ train lại.
5. Ghi `data/live/xauusd_h1_{features,inference_ready,cleaned}.parquet`, rồi ghi `refresh_record.json` **cuối cùng** (đóng vai trò commit marker).
6. Chỉ khi thành công mới xóa cache dữ liệu và rerun giao diện.

**Không bị động tới**: `data/interim`, `data/processed` (feature, **split train/validation/test**, schema) và mọi model artifact. Lý do: nếu chạy lại toàn bộ `02_build_dataset`, ranh giới split (tính theo tỉ lệ 70/15/15) sẽ dịch chuyển, làm thay đổi tập Validation/Test mà các model đã được đánh giá, và làm mất ý nghĩa của test lock.

`data_service.resolve_data_files` chỉ dùng `data/live` khi record báo success, đủ file, đúng symbol/timeframe, schema khớp, file inference khớp với record, và dữ liệu không cũ hơn research snapshot. Ngược lại, dashboard quay về `data/processed` và hiển thị lý do. Nhờ vậy, một lần refresh bị ngắt giữa chừng không bao giờ trộn lẫn dữ liệu cũ và mới.

Khi refresh thất bại: hiển thị bước bị lỗi và lý do (đường dẫn tuyệt đối được rút gọn thành `<project>`), giữ nguyên dữ liệu cũ và cache cũ. Nếu `data/raw` đã cập nhật nhưng bước cleaning hoặc feature thất bại, thông báo nói rõ điều đó.

## 9. Model Comparison

- Đọc các file dự đoán đã lưu của bước 04/06 (`artifacts/predictions/{baseline,xgboost,deep_learning}/*_{validation,test}.parquet`); không chạy model nào.
- `compare_on_common_samples`: với mỗi horizon, lấy **giao** các `prediction_origin` của mọi model, kiểm tra các model trùng khớp `target_time` / `current_close` / `actual_close`, rồi tính lại mọi metric trên đúng tập đó. Naive được tính lại trên cùng các dòng. Trang hiển thị số common samples, khoảng thời gian, và số sample mỗi model bị loại (LSTM/GRU cần cửa sổ quá khứ hợp lệ).
- **Validation** là cơ sở để chọn model. **Test** được hiển thị như kết quả nghiên cứu đã chốt (kèm ngày ghi nhận), không bao giờ dùng để chọn model. Trang có ghi chú rằng tập Test đã được dùng để báo cáo XGBoost trước khi phát triển LSTM/GRU, nên không còn là holdout hoàn toàn độc lập.
- Training loss / validation loss (tab *Training curves*) là metric huấn luyện, không so sánh được với metric Validation/Test.
- XGBoost Direct mặc định bị ẩn khỏi biểu đồ vì sai số khoảng 500 USD làm các đường khác bị ép dẹt, nhưng vẫn có trong bảng.
- Thời gian train chỉ có cho LSTM/GRU (registry XGBoost không ghi lại), nên XGBoost hiển thị N/A.

Kết quả thực tế (common samples):

| Horizon | Split | n | Naive MAE | XGB Return | LSTM | GRU |
|---|---|---|---|---|---|---|
| 1H | Validation | 5,459 | 4.9345 | 4.9482 | 4.9325 | **4.9316** |
| 4H | Validation | 4,470 | 10.4129 | 10.4297 | 10.3933 | **10.3859** |
| 1H | Test | 5,462 | **10.4802** | 10.5622 | 10.4893 | 10.4815 |
| 4H | Test | 4,449 | **21.4301** | 21.8014 | 21.4326 | 21.4316 |

Khác biệt chỉ vài phần trăm của một phần trăm và không có ý nghĩa thống kê: trên Test, không model nào tốt hơn Naive.

## 10. Prediction History và cách tính sai số

File: `artifacts/predictions/live/prediction_history.csv`. File này chỉ chứa dự báo forward do dashboard tạo ra; backtest không bao giờ được trộn vào.

**Ghi log** (`append_forecasts`):
- Chỉ ghi các dự báo `status = ok`, có giá trị hữu hạn, và `generated_at < target_time`.
- `prediction_id = sha256(symbol | broker | timeframe | model | model_version | horizon | prediction_origin)[:16]`. Streamlit rerun hay bấm nhiều lần cũng không tạo bản ghi trùng; model version mới hoặc nến mới sẽ tạo id mới.
- Mỗi lần ghi là ghi lại toàn bộ file theo kiểu atomic (file tạm + rename). Thiết kế này dành cho một người dùng.
- Dự báo đã ghi không bao giờ bị sửa; bước đánh giá chỉ điền các cột actual / error / status.

**Cập nhật actual** (nút *Update actual prices*), với mỗi dòng `Pending`:
1. Nguồn dữ liệu phải cùng symbol, timeframe và **broker server**. Nếu khác, dòng giữ trạng thái Pending (không bao giờ dùng giá của broker khác).
2. Nến mục tiêu là nến **mở lúc `target_time − 1h`**, và phải tồn tại với đúng timestamp đó (không lấy nến gần nhất). Giống như target lúc train, mọi nến mở trong `[prediction_origin, target_time − 1h]` đều phải tồn tại.
3. Dữ liệu chưa tới nến mục tiêu → `Pending`. Dữ liệu đã qua mà thiếu nến (ngày lễ, mất dữ liệu) → `Unavailable` kèm lý do. Đủ nến → `Evaluated`.
4. Bản ghi không nhất quán (`target_time ≠ origin + h`, giá trị không hữu hạn) → `Invalidated`.

**Sai số**: `error = predicted_close − actual_close`, `absolute_error = |error|`. Trên trang: MAE = trung bình |error|, RMSE = √(trung bình error²), directional accuracy = tỷ lệ đúng dấu của `predicted − current` so với `actual − current` (chỉ tính các dòng mà cả hai đều khác 0). Kết quả được tách theo model và theo horizon. Khi còn dưới 30 dòng đã đánh giá, trang cảnh báo rằng ước lượng chưa đáng tin.

File bị hỏng (không parse được, thiếu cột, id trùng, status lạ) → `HistoryCorruptedError`: trang báo lỗi và **không ghi đè** file.

## 11. Chạy khi không có MT5 (read-only)

- Không có package `MetaTrader5` hoặc không chạy trên Windows: sidebar hiện *Read-only mode* và nút Refresh bị vô hiệu. Mọi trang khác vẫn hoạt động với dữ liệu đã lưu.
- Có package nhưng terminal không chạy hoặc chưa đăng nhập: bấm Refresh sẽ báo lỗi kết nối, và dữ liệu cũ được giữ nguyên.
- Thông tin đăng nhập MT5 chỉ đọc từ `.env`, không bao giờ hiển thị. Sidebar chỉ hiện tên server của broker.

## 12. Debug lỗi thường gặp

| Hiện tượng | Nguyên nhân / cách xử lý |
|---|---|
| `ModuleNotFoundError: gold_forecast` | Chưa `python -m pip install -e .` trong venv đang dùng |
| `ModuleNotFoundError: components` | Không chạy bằng `streamlit run app/streamlit_app.py` (ví dụ chạy `python app/...`) |
| Theme sáng, không có màu gold | Không chạy từ thư mục gốc, nên `.streamlit/config.toml` không được đọc |
| LSTM/GRU *Unable To Load: PyTorch…* | `python -m pip install -e ".[dl]"` |
| Model *Invalid Schema* | `features.yaml` / dataset đã đổi sau khi train; cần train lại bằng script (dashboard không train) |
| Model *Unable To Load: … hash* | File checkpoint bị sửa hoặc hỏng; khôi phục bản gốc hoặc train lại |
| Mọi dự báo đều *Historical* | Dữ liệu cũ (Stale). Bấm Refresh, hoặc chạy bước 01 → 02a → 02b |
| *No forecast: known market closure* | Target rơi vào lần nghỉ giữa phiên hoặc cuối tuần; model không được train cho trường hợp này |
| *Live data ignored: …* (Overview) | `data/live` không hợp lệ (xem lý do); dashboard đang dùng research snapshot |
| Lỗi Prediction History bị hỏng | Sửa hoặc di chuyển `prediction_history.csv`; dashboard không tự ghi đè |
| Lỗi chỉ hiện tên exception | Do `showErrorDetails = "type"`; traceback đầy đủ nằm trong terminal chạy Streamlit |
| Thay đổi `configs/*.yaml` không có hiệu lực | Settings được cache; khởi động lại Streamlit |

## 13. Giới hạn của hệ thống

- Model chỉ ngang Naive. Trên Test, GRU kém Naive khoảng 0,01%, và các khác biệt đều không có ý nghĩa thống kê. Dashboard là công cụ trình bày nghiên cứu, không phải bằng chứng về khả năng dự báo.
- Chỉ có point forecast, chưa có khoảng tin cậy được hiệu chỉnh.
- Dữ liệu không phải realtime: chỉ có nến đã đóng, và chỉ cập nhật khi người dùng bấm Refresh (không có scheduler hay streaming).
- Lịch thị trường là lịch cấu hình tĩnh (đã tính lần đổi lịch tháng 4/2026), không biết ngày lễ và không xác nhận được với broker.
- Tập Test không còn là holdout hoàn toàn độc lập (xem mục 9).
- XGBoost Direct không dùng được trong thực tế vì phải ngoại suy ra ngoài vùng giá lúc train.
- Prediction log được thiết kế cho một người dùng. Hai phiên ghi đồng thời có thể làm mất một bản ghi, nhưng không làm hỏng file.
- Biểu đồ khoảng dài hiển thị nến gộp 4H/ngày/tuần từ nến thật (có ghi chú); đường scatter/line dài được thưa điểm để hiển thị (không dùng `plotly-resampler`, tránh thêm dependency).
