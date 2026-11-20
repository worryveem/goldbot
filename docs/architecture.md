# Kiến trúc hệ thống – Gold Price Prediction

> **Cập nhật 2026-11-17 ([D-001](DECISIONS.md)):** dự án chuyển hướng sang *Gold Trading Signal Bot*
> (Dow Theory + Trendline + Telegram, không đặt lệnh). Mục 1–3 mô tả pipeline nghiên cứu dự báo đã
> triển khai; mục 5–7 mô tả thành phần tái sử dụng và kiến trúc mục tiêu của bot. Quy tắc chiến
> lược: [STRATEGY_RULES.md](STRATEGY_RULES.md); quy tắc kỹ thuật: [ENGINEERING_RULES.md](ENGINEERING_RULES.md).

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

## 4. Phạm vi

- *Trước 2026-11-17 (D-000, đã bị thay thế):* bot phân tích giao dịch (Dow Theory, Trendline) và tín hiệu BUY/SELL nằm ngoài phạm vi giai đoạn nghiên cứu.
- *Từ 2026-11-17 (D-001):* bot phân tích Dow Theory + Trendline và tín hiệu BUY/SELL qua Telegram **thuộc phạm vi**. Xung đột với phạm vi cũ được ghi ở [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) Q-001.
- **Luôn ngoài phạm vi:** tự động đặt lệnh / gửi lệnh tới broker (GEN-04, ENG-50, ENG-51).
- **Signal-only (LOCKED, [DEC-ARCH-002](decisions/DEC-ARCH-002.md)):** MT5 chỉ là nguồn dữ liệu read-only; mọi thuật toán (Swing, Dow, Trendline, Entry Zone, SL/TP) chạy trong Python ngoài MT5; không EA/script giao dịch; không `order_send()` hay chức năng lệnh nào; Telegram là kênh xuất tín hiệu chính thức; backtest chỉ mô phỏng; tự động giao dịch trong tương lai cần phê duyệt riêng (ARCH-001…008, ENG-53…57). Ranh giới chi tiết: mục 6.7.
- Hướng dự báo ML (mục 2.4–2.8) được giữ nguyên nhưng không mở rộng trong MVP (D-002).

## 5. Thành phần tái sử dụng cho Signal Bot (khảo sát 2026-11-17)

Kết quả khảo sát: repository **không có** module Dow, swing, trendline, entry, risk hay Telegram nào. Hạ tầng dữ liệu đã có và được kiểm thử (553 test pass, 2 skip).

| Thành phần | File | Dùng lại cho | Ghi chú |
|---|---|---|---|
| Cấu hình, đường dẫn, `.env` | `config.py` (`load_config`, `get_path`, `resolve_path`, `resolve_date_range`, `load_env`) | Mọi tầng | Thêm loader cho config chiến lược mới. |
| Logger | `utils/logger.py` | Mọi tầng | |
| Kết nối MT5, giờ broker | `data/mt5_client.py` (`MT5Client`, `BrokerClock`, `fetch_rates`) | Market Data | Đã cam kết không gọi `order_send`. Hỗ trợ M1…D1, gồm **H4**. |
| Kiểm tra chất lượng | `data/quality.py` (`ensure_utc_index`, `drop_unclosed_candles`, `detect_gaps`, `validate_ohlcv`, `TIMEFRAME_MINUTES`) | Market Data | Lịch nghỉ broker 2026 đã cấu hình. |
| Lưu trữ nến | `data/storage.py` (Parquet/CSV/metadata atomic, `merge_candles`, kiểm tra cùng nguồn) | Market Data | |
| Thu thập incremental | `data/collect.py`, `scripts/01_collect_data.py` | Market Data | |
| Làm sạch | `data/cleaning.py` | Market Data | Duplicate/conflict, OHLC sai, không sửa giá. |
| Chỉ báo | `features/indicators.py` (`atr`, `true_range` gap-aware, `ema`...) | Chỉ khi luật được duyệt | DOW-06: không tự thêm ngưỡng ATR. |
| Refresh live | `dashboard/refresh_service.py` | Tham khảo cho vòng chạy live | Ghi `data/raw` + `data/live`. |
| Kiểm định ngoài mẫu | `walk_forward/fold_generator.py`, `statistical_tests.py`, manifest khóa hash | Backtest & Validation | Tham khảo phương pháp. |
| Mock MT5 | `tests/fakes.py::FakeMT5` | Test | |
| **Market Data Engine** (Prompt #03) | `market_data/` (`MarketDataService`, `MT5MarketDataSource`, `ReplayMarketDataSource`, `validate_candles`, `calculate_atr`, `synchronize`, `manifest`) | Mọi tầng chiến lược | Đã triển khai 2026-11-17; hướng dẫn: [market_data.md](market_data.md); thiết kế: D-012 (PROPOSED). |

Không dùng cho tín hiệu (GEN-03): `features/` (trừ chỉ báo), `data/targets.py`, `data/splits.py`, `models/`, `evaluation/`.

## 6. Kiến trúc module của Signal Bot (PROPOSED – Prompt #01, chờ duyệt ở Prompt #02)

> Kết quả audit đầy đủ: [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md). Đặc tả thuật toán:
> [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md). Đối tượng dữ liệu: [DATA_CONTRACTS.md](DATA_CONTRACTS.md).
> Truy vết rule: [RULE_TRACEABILITY.md](RULE_TRACEABILITY.md). Bổ sung so với mục 5: `data/cleaning.py`
> từng kiểm lưới nến trên UTC nên loại toàn bộ nến H4 của broker – **đã sửa ở Prompt #03** (lưới theo giờ server, D-012).

### 6.1. Sơ đồ logic

```text
           ┌──────────── pipeline phân tích thuần, một bản cho mỗi (symbol, timeframe) ────────────┐
Candles ─► │ Swing ─► Dow Structure ─┬─► Trendline ─┐                                             │
(Market    │   │            │        └─► S/R levels ┼─► Entry Zone ─► Risk ─► AnalysisSnapshot(T) │
 Data)     │   └────────────┴──────────────────────┘                                             │
           └───────────────────────────────────────────────────────────────────┬─────────────────┘
                                                                               ▼
                                       Signal Engine ◄──► Signal Store (trạng thái thật, Q-004)
                                                                               ▼
                                                         Telegram Notifier (định dạng + gửi)
Backtest Runner và Live Runner chỉ khác nguồn T (lịch sử / nến mới đóng); cùng gọi analyze + decide (ENG-33, ARC-04).
```

*Cập nhật V1.1:* đa khung H4/H1 và Touch Monitor theo giá live – xem mục 6.8.

Sơ đồ là phụ thuộc **dữ liệu**, không bắt buộc tuyến tính: Entry đọc Dow, Trendline và S/R; Risk đọc Dow (swing cho SL), S/R (TP-03) và ứng viên Entry.

### 6.2. Vị trí package (đã chốt – Q-008, DEC-AGENT-001, ENG-10)

```text
src/gold_forecast/            # subpackages below (ENG-10); project name unchanged in MVP
  market_data/   adapters quanh data/{mt5_client,quality,storage,collect,cleaning}; H4 (Q-009)
  strategy/
    contracts.py   dataclass bất biến (DATA_CONTRACTS)
    swing/  dow/  trendline/  levels/  entry/  risk/
    pipeline.py    analyze(candles, config) -> AnalysisSnapshot
  signals/       engine.py (decide), store.py (Q-004), lifecycle.py (Q-070)
  notify/        telegram.py (format + send, lazy import), formatting.py
                 *(hiện thực Prompt #17: settings, models, eligibility, formatter, transport, store, service – [telegram_engine.md](telegram_engine.md); thư viện chuẩn, không import nặng)*
  backtest/      runner.py (bar-by-bar, Context 10)
  runtime/       live_runner.py (lịch chạy Q-074)
configs/strategy.yaml, configs/telegram.yaml (khóa UNRESOLVED = null)
scripts/1x_*.py  điểm vào mỏng (collect H1/H4, analyze, backtest, run bot)
```

### 6.3. Trách nhiệm và ranh giới

| Module | Trách nhiệm | Input | Output | Phụ thuộc được phép | Không được làm |
|---|---|---|---|---|---|
| Market Data | Nến đã đóng, UTC, kiểm tra chất lượng; H1/H4 (H4 trực tiếp); quote Bid/Ask; spec symbol; manifest | MT5 (read-only) / file, `now` | `DataFrame` Candle + `QualityReport`, `MarketQuote`, `SymbolSpecification`, `AnalysisManifest` | `data/*`, `config` | Phân tích, sửa giá |
| Swing | Swing `TENTATIVE`/`CONFIRMED` với `confirmed_at` | Candles, `swing` config | `SwingSeries` | contracts | Gán HH/HL, xu hướng |
| Dow Structure | Nhãn HH/HL/LH/LL, Protected HL/LH, sự kiện phá bằng close, `TrendState` | Candles, swing xác nhận, `dow` config | `MarketStructure` | Swing, contracts | Tính trendline, Entry, SL, TP |
| Trendline | Đường từ swing xác nhận, sự kiện TOUCH/BREAK | Candles, swing, `MarketStructure` (chỉ đọc) | `Trendline[]` | Swing, Dow (đọc) | Ghi/đổi `TrendState` (TL-02, TL-03, TL-05) |
| S/R Levels | Vùng hỗ trợ/kháng cự lịch sử (Q-065, Q-041) | Candles, swing | `Level[]` | Swing | Quyết định xu hướng |
| Entry Zone | `CorrectionZone`, `EntryCandidate`, eligibility | Dow, Trendline, Levels, `entry` config | `EntryCandidate[]` | Dow, Trendline, Levels | Tính SL/TP; tự suy xu hướng |
| Risk | SL, TP, R:R, giá bất lợi nhất, vùng cản | Ứng viên `ELIGIBLE`, swing, Levels, `risk` config | `RiskPlan[]` | Swing, Levels, contracts | Quyết định xu hướng; đổi vùng Entry |
| Signal Engine | Ghép `TradeSignal`, chống trùng, vòng đời | `AnalysisSnapshot`, `SignalStoreView` | Hành động lên Store | strategy (chỉ đọc kết quả), contracts | Triển khai lại thuật toán phân tích |
| Signal Store | Lưu tín hiệu, `NotificationRecord`, lý do (TG-04) | Hành động | Trạng thái bền vững | – | Logic chiến lược |
| Telegram Notifier | Định dạng tin 6 trường, gửi, retry, log | `TradeSignal` đã tạo | `NotificationRecord` | contracts, `.env` | Nhận diện swing, tính giá, quyết định gửi trùng |
| Backtest / Live Runner | Điều phối thời gian và I/O | Lịch sử / nến mới | Báo cáo / tin | tất cả | Nhánh logic riêng cho backtest (ENG-33) |

### 6.4. Xử lý lỗi (PROPOSED)

| Loại | Hành vi |
|---|---|
| Dữ liệu vi phạm hợp đồng (timestamp naive, OHLC sai, trùng mâu thuẫn) | Dừng tầng đó, không tạo kết quả cho `T` này, log lỗi; không "sửa" dữ liệu. |
| Config thiếu / khóa UNRESOLVED là `null` | Lỗi rõ ràng khi load; engine phụ thuộc không chạy (ENG-15). |
| Không đủ dữ liệu (chưa có swing, chưa có Protected) | Không phải lỗi: trả trạng thái `UNDEFINED` / danh sách rỗng. |
| Không xác định được SL/TP / hình học sai | `RiskPlan.status = REJECTED` + mã lý do; không phát tín hiệu (ENT-08). |
| MT5 mất kết nối | Live runner bỏ qua chu kỳ, thử lại chu kỳ sau; không ghi file nửa vời. |
| Telegram lỗi | Retry có giới hạn; trạng thái `NOTIFY_FAILED`; không bao giờ tạo lại tín hiệu (Q-077). *(Đã chốt TG-11/TG-17: 3 lần thử, hạn gửi, `DeliveryRecord` FAILED/EXPIRED – [telegram_engine.md](telegram_engine.md).)* |

### 6.5. Trạng thái bền vững

| Dữ liệu | Bền vững? | Lý do |
|---|---|---|
| Nến (`data/raw`) | Có (đã có) | Nguồn đầu vào. |
| Swing / structure / trendline / ứng viên / risk plan | Không bắt buộc – tính lại được từ nến + config | Có thể lưu snapshot để kiểm toán/giao diện nội bộ (TG-04). |
| Tín hiệu, vòng đời, `NotificationRecord`, `dedup_key` | **Có, bắt buộc** | Chống trùng sau khởi động lại (TG-05). Định dạng: Q-004. |
| Log runtime | Có (file, gitignored) | TG-04, ENG-71. |

### 6.6. Ranh giới kiểm thử

- Mỗi engine phân tích được test **độc lập** bằng input viết tay ở hợp đồng ngay trước nó (ví dụ Dow nhận swing viết tay, không cần Swing Engine) – ENG-60.
- Test cắt dữ liệu cho từng engine và cho `analyze` (ENG-31).
- Signal Engine test với `AnalysisSnapshot` viết tay + Store trong bộ nhớ.
- Telegram test với HTTP mock; kiểm tra tin chỉ có 6 trường (TG-02, TG-03).
- Test kiến trúc [PROPOSED]: đồ thị import một chiều (ENG-13; Trendline không import module ghi trạng thái Dow; Notifier không import `strategy/*` ngoài contracts).

### 6.7. Ranh giới signal-only (LOCKED – DEC-ARCH-002)

```text
 MetaTrader 5 terminal ──(read-only: copy_rates_*, symbol_info*, terminal/account_info)──► Python
        ▲                                                                                  │
        │  KHÔNG có đường nào quay lại MT5/broker: không order_send, không EA/script       │
        │  giao dịch, không bridge/webhook giao dịch (ARCH-003…005, ENG-53, ENG-54, ENG-56) │
        ✗◄─────────────────────────────────────────────────────────────────────────────────┤
                                                                                           ▼
                     Swing → Dow → Trendline → Entry → Risk → Signal (Python, ARCH-002, ENG-55)
                                                                                           ▼
                                                    Telegram – kênh xuất tín hiệu chính thức (ARCH-006)
 Backtest: chạy cùng logic trên dữ liệu đã lưu, khớp lệnh chỉ là mô phỏng (ARCH-007, ENG-57)
```

| Thành phần | Được phép | Không được phép |
|---|---|---|
| Market Data (`data/mt5_client.py`) | Kết nối, đọc thông tin terminal/tài khoản/symbol, tải nến | Bất kỳ hàm lệnh/vị thế nào (ENG-53) |
| Strategy (Swing…Risk) | Tính toán thuần trong Python | Phụ thuộc chỉ báo chạy trong MT5 để ra tín hiệu (ENG-55) |
| Signal / Telegram | Gửi thông báo tín hiệu | Chuyển tiếp lệnh tới broker hay hệ thống giao dịch khác (ENG-56) |
| Backtest | Mô phỏng trên dữ liệu lịch sử | Kết nối tài khoản giao dịch, gọi hàm lệnh (ENG-57) |
| Repository | Python, tài liệu, config | EA/script MQL giao dịch (ENG-54); chỉ báo MQL chỉ đọc cần duyệt riêng (Q-091) |

Bằng chứng hiện có: code chỉ gọi các hàm MT5 read-only (`initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`, `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range`). Test quét toàn repo (ENG-50/53/54) sẽ được thêm ở Context 02.

### 6.8. Luồng đa khung và theo dõi giá live (V1.1 – DEC-PACK)

Gói quyết định V1.1 ([DEC-PACK](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md)) thay đổi hai điểm của sơ đồ 6.1:

1. **Đa khung** (ENTRY-006, TG-08): Swing + Dow chạy trên cả H4 và H1 (nến đã đóng). H4 chỉ là **bộ lọc hướng**; chỉ H1 tạo ứng viên và phát cảnh báo → không có tin trùng H1/H4.
2. **Cảnh báo khi giá live chạm vùng** (ENTRY-007): ứng viên được tạo ở lúc đóng nến H1, nhưng tín hiệu chỉ phát ở **lần chạm đầu tiên** của quote (BUY: Ask, SELL: Bid). Cần thêm thành phần **Touch Monitor** đọc quote chỉ đọc (`symbol_info_tick`, ENG-53) giữa các lần đóng nến; Risk được **chốt** tại lúc chạm với spread live (RISK-007, RISK-008).

```text
on H4 close ──► Swing(H4) ─► Dow(H4) ─────────────── direction filter ──┐
on H1 close ──► Swing(H1) ─► Dow(H1) ─► Trendline(H1) / Levels ─► EntryCandidate[] (frozen h, expiry 12 H1 bars)
                                                                         │
on quote tick ─► Touch Monitor (first touch, BUY Ask / SELL Bid) ◄──────┘
                     └─► Risk finalize (live spread, RISK-001…010) ─► Signal Engine (TG-09 dedup) ─► Telegram
```

| Thành phần mới / thay đổi | Trách nhiệm | Không được làm |
|---|---|---|
| Touch Monitor | So quote với vùng thực thi đã đóng băng của ứng viên `ACTIVE`; báo "lần chạm đầu tiên" | Tính lại cấu trúc/vùng từ quote; dùng thông tin chưa có ở nến đã đóng gần nhất để dựng setup (ENTRY-007) |
| Candidate lifecycle | Hủy theo ENTRY-005 tại mỗi lần đóng nến H1/H4; không gửi tin hủy | Gửi tin trạng thái lên Telegram (V1.1) |
| Persistent state | Thêm `analysis_start_utc` + metadata (DOW-20); ứng viên đang hoạt động và setup đã cảnh báo (TG-09) | Reseed từ cửa sổ trượt khi khởi động lại (DOW-20) |
| Backtest | Thay quote live bằng mô hình chạm thận trọng trên OHLC (ghi rõ mơ hồ trong nến) hoặc tick lịch sử; quy đổi Ask/Bid (RISK-010) | Giả định thứ tự giá trong nến có lợi |

Đã chốt (DEC-AGENT-001): thời gian bar và tick qua `BrokerClock` (Q-092); warm-up 250 nến sau mốc manifest, không tín hiệu trong warm-up (SWING-022); dữ liệu không cập nhật khi thị trường mở → Touch Monitor tắt, fail closed (SWING-023). Còn mở: nhịp đọc quote / máy chạy (Q-074), tín hiệu lỡ khi dừng (Q-075), lưu trữ (Q-004).

## 7. Tài liệu quản trị

| File | Vai trò |
|---|---|
| [../AGENTS.md](../AGENTS.md) | Entry point bắt buộc cho mọi Coding Agent |
| [STRATEGY_RULES.md](STRATEGY_RULES.md) | Nguồn chính thức của quy tắc chiến lược |
| [ENGINEERING_RULES.md](ENGINEERING_RULES.md) | Quy tắc kỹ thuật, dữ liệu thời gian, chống look-ahead |
| [DECISIONS.md](DECISIONS.md) | Nhật ký quyết định |
| [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) | Câu hỏi chưa chốt |
| [ROADMAP.md](ROADMAP.md) | Lộ trình 12 context / 23 prompt |
| [AGENT_HANDOFF.md](AGENT_HANDOFF.md) | Trạng thái bàn giao giữa các context |
| [TEST_REPORT.md](TEST_REPORT.md) | Kết quả kiểm thử |
| [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) | Hiện trạng repository và mức tái sử dụng (Prompt #01) |
| [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md) | Đặc tả kỹ thuật MVP (PROPOSED) |
| [DATA_CONTRACTS.md](DATA_CONTRACTS.md) | Hợp đồng dữ liệu giữa các tầng (PROPOSED) |
| [RULE_TRACEABILITY.md](RULE_TRACEABILITY.md) | Truy vết rule ↔ module ↔ file ↔ test |
