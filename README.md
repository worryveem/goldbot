# Gold Price Prediction

Project nghiên cứu dự đoán giá vàng **XAUUSD** trên khung **H1** bằng Machine Learning và Deep Learning.

> **Trạng thái:** Giai đoạn 6 – đã có thu thập dữ liệu MT5, làm sạch + EDA, feature engineering + target T+1H/T+4H + chia dữ liệu chống leakage, Naive Baseline + XGBoost ([docs/xgboost_training.md](docs/xgboost_training.md)), LSTM/GRU bằng PyTorch ([docs/deep_learning.md](docs/deep_learning.md)) và Streamlit Dashboard dùng các model đã train ([docs/dashboard.md](docs/dashboard.md)).
>
> Project chỉ phục vụ nghiên cứu. **Không** tạo tín hiệu BUY/SELL và **không** tự động đặt lệnh.

## 1. Giới thiệu

Hệ thống thu thập dữ liệu nến H1 lịch sử của XAUUSD từ MetaTrader 5, xây dựng feature, huấn luyện và so sánh nhiều mô hình dự đoán, sau đó trực quan hóa kết quả trên Streamlit Dashboard.

## 2. Mục tiêu dự đoán

| Mục | Giá trị |
|---|---|
| Symbol | XAUUSD |
| Timeframe | H1 (nến đã đóng) |
| Dữ liệu từ | 2020-01-01 đến hiện tại (UTC) |
| Target | Giá Close tại **T+1H** và **T+4H** |
| Mô hình | Persistence baseline, XGBoost, LSTM, GRU |
| Metrics | MAE, RMSE, MAPE, Directional Accuracy, Skill score so với baseline |

Mọi timestamp được xử lý thống nhất theo **UTC**.

## 3. Technology Stack

| Hạng mục | Công nghệ |
|---|---|
| Ngôn ngữ | Python 3.11 |
| Nguồn dữ liệu | MetaTrader 5 Python API |
| Xử lý dữ liệu | Pandas, NumPy |
| Lưu trữ | Parquet, CSV |
| Machine Learning | Scikit-learn, XGBoost |
| Deep Learning | PyTorch |
| Phân tích thống kê | SciPy |
| Trực quan hóa | Matplotlib, Seaborn, Plotly |
| Notebook | Jupyter (JupyterLab, nbclient) |
| Dashboard | Streamlit |
| Cấu hình | YAML, python-dotenv |
| Kiểm thử | Pytest |
| Code quality | Ruff |
| Quản lý mã nguồn | Git |

## 4. Thiết lập trên Windows

Yêu cầu:

- Windows 10/11 64-bit.
- **Python 3.11** (64-bit). Kiểm tra: `py -0p` phải có dòng `-V:3.11`.
- **MetaTrader 5 Desktop** đã cài và đăng nhập tài khoản (demo là đủ để lấy dữ liệu).
- VS Code + extension Python.
- Git.

Nếu PowerShell chặn script kích hoạt venv, chạy một lần:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

## 5. Tạo virtual environment

Chạy tại thư mục gốc project:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

Trong VS Code: `Ctrl+Shift+P` → **Python: Select Interpreter** → chọn `.venv\Scripts\python.exe`.

## 6. Cài dependencies

Dependencies được khai báo trong `pyproject.toml` và chia thành các nhóm:

| Nhóm | Nội dung | Lệnh |
|---|---|---|
| core | pandas, numpy, pyarrow, scipy, scikit-learn, xgboost, matplotlib, seaborn, plotly, pyyaml, python-dotenv | `pip install -e .` |
| `dev` | pytest, ruff | `pip install -e ".[dev]"` |
| `mt5` | MetaTrader5 (chỉ Windows) | `pip install -e ".[mt5]"` |
| `dashboard` | streamlit | `pip install -e ".[dashboard]"` |
| `notebook` | jupyterlab, ipykernel, nbformat, nbclient | `pip install -e ".[notebook]"` |
| `dl` | torch, tqdm (bản torch mặc định trên PyPI cho Windows là CPU) | `pip install -e ".[dl]"` |
| `all` | tất cả các nhóm trên | `pip install -e ".[all]"` |

Khuyến nghị cho giai đoạn đầu:

```powershell
pip install -e ".[dev,mt5]"
```

PyTorch có GPU NVIDIA: cài bản CUDA **trước**, sau đó mới cài `.[dl]` (xem <https://pytorch.org/get-started/locally/>). Ví dụ đã dùng trong project (RTX 3060, driver hỗ trợ CUDA 12.8):

```powershell
pip install torch --index-url https://download.pytorch.org/whl/cu128   # ~2,7 GB
pip install -e ".[dl]"
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

Không có GPU thì chỉ cần `pip install -e ".[dl]"` (bản CPU); pipeline tự chọn CPU (`device: auto`), chậm hơn khoảng 5–6 lần.

Cấu hình MT5 (tùy chọn – mặc định dùng tài khoản đang đăng nhập trong terminal):

```powershell
Copy-Item .env.example .env
# Chỉ điền nếu cần: MT5_TERMINAL_PATH, MT5_LOGIN, MT5_PASSWORD, MT5_SERVER (không commit file này)
```

Kiểm tra:

```powershell
pytest
ruff check .
```

## 7. Thu thập dữ liệu từ MetaTrader 5

Hướng dẫn đầy đủ (kèm giải thích thiết kế và bảng lỗi): **[docs/data_collection.md](docs/data_collection.md)**.

### 7.1. Chuẩn bị MT5 (làm một lần)

1. **Cài MT5 Desktop** từ trang của broker (hoặc metatrader5.com). Python và MT5 đều phải là bản 64-bit.
2. **Mở tài khoản demo:** *File → Open an Account* → chọn broker → server *Demo* → điền thông tin. Tick *Save password*. Góc dưới phải terminal phải hiện tốc độ kết nối, không phải `No connection`.
3. **Tìm symbol vàng:** `Ctrl+U` (*Symbols*) → gõ `XAU` hoặc `GOLD`. Tên có thể là `XAUUSD`, `XAUUSDm`, `XAUUSD.a`, `GOLD`... Script không tự chọn tên gần giống; dùng `--symbol` hoặc sửa `data.symbol`.
4. **Tăng lịch sử:** *Tools → Options → Charts → Max. bars in chart* → `Unlimited` → khởi động lại MT5. Mở chart XAUUSD H1 và nhấn `Home` vài lần để tải lịch sử cũ. Chia chunk **không** vượt qua được giới hạn này.
5. **Xác minh múi giờ server** (bắt buộc, vì MT5 trả giờ server chứ không phải UTC): khi thị trường đang mở, chạy `--check-only`, xem dòng `Server clock`, rồi điền `data.broker_timezone` / `data.broker_time_offset_hours` trong `configs/base.yaml`:

| Server broker | `broker_timezone` | `broker_time_offset_hours` |
|---|---|---|
| UTC+2 đông / UTC+3 hè, đổi giờ theo Mỹ (phổ biến nhất) | `America/New_York` | `7` |
| UTC+2 / UTC+3, đổi giờ theo châu Âu | `Europe/Athens` | `0` |
| Luôn UTC+0 | `UTC` | `0` |

### 7.2. Chạy

```powershell
python scripts/01_collect_data.py --check-only    # chỉ kiểm tra kết nối/symbol/cấu hình, không ghi gì
python scripts/01_collect_data.py                 # lần đầu: tải từ 2020-01-01; sau đó: incremental
python scripts/01_collect_data.py --symbol XAUUSDm --start 2023-01-01 --end 2024-01-01
python scripts/01_collect_data.py --full-refresh  # tải lại toàn bộ, file cũ được backup trước
```

Kết quả trong `data/raw/`:

- `xauusd_h1.parquet`
- `xauusd_h1.csv`: timestamp ISO 8601 UTC, ví dụ `2024-01-02T03:00:00Z`, là thời điểm **mở** nến
- `xauusd_h1.meta.json`: broker/server, khoảng dữ liệu, thời điểm thu thập, số nến, schema version

Kiểm tra nhanh:

```powershell
python -c "import pandas as pd; df = pd.read_parquet('data/raw/xauusd_h1.parquet'); df.info(); print(df.tail())"
Get-Content data\raw\xauusd_h1.meta.json
```

### 7.3. Nguyên tắc dữ liệu

- Mọi timestamp là **UTC**. Giờ server được quy đổi theo cấu hình đã xác minh; nếu cấu hình lệch với terminal thì script dừng.
- Chỉ giữ **nến đã đóng** (`open_time + 1h <= thời điểm chạy`), không đơn giản xóa dòng cuối.
- Không tạo nến cuối tuần, không forward-fill, không tạo dữ liệu giả. Gap được phát hiện và phân loại (`weekend`, `daily_break`, `unclassified`) trong báo cáo.
- Lỗi nghiêm trọng (trùng timestamp, OHLC sai, NaN, giá ≤ 0...) thì dừng và **không ghi file**. Gap chưa phân loại chỉ là cảnh báo.
- Không gộp dữ liệu từ broker/symbol khác: metadata không khớp thì dừng.

### 7.4. Lỗi thường gặp

| Lỗi | Cách xử lý |
|---|---|
| `MetaTrader5 package is not installed` | `pip install -e ".[mt5]"` (Windows, Python 64-bit) |
| `(-10003, 'IPC initialize failed, MetaTrader 5 x64 not found')` | Cài/mở MT5; đặt `MT5_TERMINAL_PATH` trong `.env` |
| `(-10005, 'IPC timeout')` | Mở sẵn MT5, tăng `MT5_TIMEOUT_MS` |
| `(-6, 'Terminal: Authorization failed')` | Sai thông tin `.env`, hoặc để trống và đăng nhập trong terminal |
| `Symbol 'XAUUSD' not found. Similar symbols: ...` | Chạy lại với `--symbol <tên đúng>` |
| `data.broker_timezone is not set` / `Configured broker clock ...` | Xem bước 5 ở mục 7.1 |
| `Broker/terminal history starts at ...` | Tăng *Max. bars in chart*, tải thêm lịch sử (bước 4) |
| `Existing raw data has a different source` | `--full-refresh` (có backup) hoặc đổi `paths.raw_dir` |

## 8. Làm sạch dữ liệu và EDA

Hướng dẫn đầy đủ, phương pháp và kết quả thực tế: **[docs/eda_report.md](docs/eda_report.md)**.

```powershell
python scripts/02_eda.py --check-only   # chỉ in báo cáo chất lượng, không ghi file
python scripts/02_eda.py                # làm sạch + EDA + biểu đồ
python scripts/02_eda.py --skip-plots   # bỏ qua biểu đồ
jupyter lab notebooks/01_xauusd_eda.ipynb
```

Kết quả:

- `data/interim/xauusd_h1_cleaned.parquet` (+ `.meta.json`): nến đã làm sạch, cùng schema với raw.
- `artifacts/reports/eda/data_quality.json`, `gaps.csv`, `outlier_candidates.csv`: báo cáo làm sạch.
- `artifacts/reports/eda/statistics.json`, `tables/*.csv`: thống kê EDA.
- `artifacts/figures/eda/*.png` (+ `02_candlestick_recent.html`): 14 biểu đồ.

Nguyên tắc: không sửa `data/raw/`; không forward-fill, không sửa giá, không tạo nến giả; duplicate mâu thuẫn hoặc quá nhiều dòng lỗi thì dừng và không xuất dataset; outlier chỉ gắn cờ, không xóa. Thống kê ở bước này dùng toàn bộ mẫu chỉ để mô tả; khi làm feature phải fit trên tập train.

## 9. Feature engineering, target và chia dữ liệu

Hướng dẫn đầy đủ (công thức, xử lý gap, chống leakage, kết quả thực tế): **[docs/feature_engineering.md](docs/feature_engineering.md)**.

```powershell
python scripts/02_build_dataset.py --check-only   # kiểm tra input + cấu hình, không ghi
python scripts/02_build_dataset.py                # feature + target + split + báo cáo
jupyter lab notebooks/02_feature_engineering.ipynb
```

- 130 feature (price action, EMA/SMA, RSI, MACD, ATR, lag, rolling, thời gian), tham số trong `configs/features.yaml`.
- `prediction_origin = time + 1h` (lúc nến đóng); target `target_close_*`, `target_return_*` tại T+1H/T+4H theo timestamp UTC, 4H cần đủ 4 nến liên tục.
- Output: `data/processed/xauusd_h1_{features,supervised,inference_ready}.parquet`, `data/processed/splits/{train,validation,test}.parquet`, schema JSON có version; báo cáo ở `artifacts/reports/features/`.
- Chia theo thời gian, purge 4 giờ trước mỗi ranh giới; các kiểm tra leakage (căn chỉnh target, tính lại feature trên dữ liệu bị cắt, thứ tự split) chạy trong pipeline, thất bại thì không ghi file.

## 10. Baseline, XGBoost và đánh giá

Hướng dẫn đầy đủ (phương pháp, chống leakage khi tuning, kết quả thực tế, Research Findings): **[docs/xgboost_training.md](docs/xgboost_training.md)**.

```powershell
python scripts/03_train.py --check-only   # kiểm tra train/validation + schema, không train, không đọc test
python scripts/03_train.py                # baseline + 4 model XGBoost, tuning theo models.yaml
python scripts/03_train.py --no-tune      # chỉ dùng default_params (nhanh)
python scripts/03_train.py --horizon 1    # chỉ T+1H (lặp lại --horizon 4 để thêm)
python scripts/04_evaluate.py             # báo cáo Validation + 10 biểu đồ (load lại model đã lưu)
python scripts/04_evaluate.py --test      # FINAL TEST - chạy một lần, sau khi đã chọn model
python scripts/04_evaluate.py --latest    # dự báo từ nến mới nhất trong data/processed (JSON)
jupyter lab notebooks/03_xgboost_training.ipynb
```

- Mô hình: Naive persistence (`close(t+h) = close(t)`), `xgb_direct_{1,4}h` (dự đoán Close), `xgb_return_{1,4}h` (dự đoán return, đổi về giá bằng `close_t * (1 + r)`).
- Tuning: purged walk-forward CV **chỉ trong Train** (bỏ các hàng có `target_time` chạm vào khối validation của fold), top-3 cấu hình được chấm **một lần** trên Validation; chọn model theo **MAE Validation (USD)** riêng cho từng horizon. Test không tham gia.
- Sau khi chạy `--test`, file `artifacts/metrics/xgboost/test_evaluation_record.json` được ghi và `03_train.py` từ chối train lại (trừ khi truyền `--retrain-after-test`, có ghi lại lịch sử).
- Output: `artifacts/models/xgboost/*.json` + `model_registry.json`, `artifacts/predictions/{baseline,xgboost}/`, `artifacts/metrics/xgboost/`, `artifacts/figures/xgboost/{validation,test}/`.
- Không sinh tín hiệu BUY/SELL; MAE thấp không đồng nghĩa với khả năng sinh lợi nhuận.

## 11. Deep Learning: LSTM và GRU

Hướng dẫn đầy đủ (sequence dataset, chính sách gap, kiến trúc, tuning, so sánh công bằng, kết quả thực tế, Research Findings): **[docs/deep_learning.md](docs/deep_learning.md)**. Cần PyTorch (mục 6).

```powershell
python scripts/05_train_dl.py --check-only            # dữ liệu, số cửa sổ hợp lệ, GPU; không train, không đọc test
python scripts/05_train_dl.py                         # LSTM + GRU, 1H + 4H, cấu hình mặc định (4 lần train)
python scripts/05_train_dl.py --tune                  # tuning theo giai đoạn (tối đa 8 lần/model/horizon, ~1 giờ trên RTX 3060)
python scripts/05_train_dl.py --model gru --horizon 4 --sequence-length 72 --epochs 50 --batch-size 32
python scripts/06_evaluate_dl.py                      # báo cáo Validation + 12 biểu đồ (load lại checkpoint)
python scripts/06_evaluate_dl.py --test               # FINAL TEST - một lần, sau khi đã chọn model
python scripts/06_evaluate_dl.py --latest             # dự báo từ cửa sổ mới nhất (JSON)
jupyter lab notebooks/04_deep_learning.ipynb
```

- Input: cửa sổ L nến (24/48/72) × 100 cột (80 feature `scale_free` + 20 cột chỉ báo missing), chuẩn hóa bằng thống kê **Train**; target = return sau 1H/4H, quy đổi về Close (USD) để đánh giá.
- XAUUSD H1 nghỉ giữa phiên mỗi ngày (đoạn liên tục dài nhất 23 nến): cửa sổ được đi qua lần nghỉ **đã biết** (giữa phiên, cuối tuần), bị loại nếu đi qua gap chưa phân loại; không tạo nến, không forward-fill.
- Early stopping + ReduceLROnPlateau theo validation loss, gradient clipping, AdamW, seed 42; GPU CUDA nếu có, CPU nếu không.
- So sánh với Naive và XGBoost **trên giao các sample** của mọi model; chọn model theo MAE Validation. Tập Test đã được dùng để báo cáo XGBoost nên không còn là holdout hoàn toàn mới (được ghi rõ trong báo cáo).
- Output: `artifacts/models/{lstm,gru}/*_best.pt` (+ `.meta.json`), `artifacts/models/deep_learning_registry.json`, `artifacts/predictions/deep_learning/`, `artifacts/metrics/deep_learning/`, `artifacts/figures/deep_learning/{validation,test}/`.

## 12. Streamlit Dashboard

Hướng dẫn đầy đủ (kiến trúc, luồng inference, Refresh, Prediction History, xử lý lỗi, giới hạn): **[docs/dashboard.md](docs/dashboard.md)**.

```powershell
python -m pip install -e .                              # nếu chưa cài package
python -m pip install -e ".[dashboard,dl]"              # streamlit + torch (LSTM/GRU)
python -m streamlit run app/streamlit_app.py            # chạy từ thư mục gốc project
```

- 5 trang: Overview, Price Prediction, Model Comparison, Historical Analysis, Prediction History.
- Dự báo T+1H/T+4H bằng chính các model đã lưu (Naive, XGBoost Return, LSTM, GRU, hoặc *Best Validation Model* = model được chọn trên Validation; XGBoost Direct chỉ hiển thị trong trang so sánh vì ngoại suy sai); không train lại, không dùng Test để chọn model.
- Cảnh báo **Stale Data** theo lịch thị trường; dự báo từ dữ liệu cũ được ghi rõ là *historical* và không được log.
- *Refresh XAUUSD Data* (cần MT5, Windows): incremental bước 01 → làm sạch → feature, ghi vào `data/live/`; không động tới `data/processed` / split / model. Không có MT5 thì dashboard chạy ở chế độ chỉ đọc.
- Lịch sử dự báo forward: `artifacts/predictions/live/prediction_history.csv`, đối chiếu actual theo đúng timestamp và đúng broker.

## 13. Walk-forward validation và kiểm định thống kê

Hướng dẫn đầy đủ (expanding window, purge, Diebold–Mariano/HAC, quy tắc quyết định đăng ký trước, cổng optimization, final holdout, giới hạn): **[docs/walk_forward_validation.md](docs/walk_forward_validation.md)**.

```powershell
python scripts/07_walk_forward.py --check-only     # dữ liệu, 14 fold, cấu hình cố định, isolation; không ghi gì
python scripts/07_walk_forward.py --dry-run        # in toàn bộ kế hoạch (fold, nguồn hyperparameter, primary, rules)
python scripts/07_walk_forward.py --run            # khoá manifest (SHA-256) rồi train/predict từng fold
python scripts/07_walk_forward.py --resume         # tiếp tục, bỏ qua unit đã hoàn thành
python scripts/07_walk_forward.py --report-only    # tạo lại bảng, 10 biểu đồ, báo cáo
python scripts/08_optimize_models.py               # CHỈ chạy khi decision = PASS, ngược lại từ chối
jupyter lab notebooks/05_walk_forward_analysis.ipynb
```

- Expanding window từ 2020-01, 14 fold test × 2 tháng (2022-01 → 2026-06), purge 4 giờ theo thời gian UTC thực; Naive, XGBoost Return, GRU (LSTM tùy chọn, chỉ exploratory) được **train lại ở mỗi fold** với hyperparameter **cố định** đọc từ registry Prompt #5/#6 (không tuning, seed 42). GRU early stopping trên internal validation (6 tháng cuối của history), không bao giờ trên fold test.
- Metric chốt trước: MAE vs Naive trên cùng timestamp, MAE improvement, return correlation, fold win rate, Diebold–Mariano một phía (HAC Newey–West, không tính covariance qua khoảng trống giữa các fold).
- Quyết định chỉ dựa trên primary candidate 4H chọn từ Validation có sẵn (GRU 4H): PASS khi win rate ≥ 70 %, DM p < 0.05 và pooled improvement > 0; FAIL/INCONCLUSIVE thì không optimization.
- Không có untouched final holdout (test split của Prompt #4 đã được đánh giá); walk-forward là nghiên cứu out-of-sample lịch sử.
- **Kết quả `wf_v1`: FAIL** – GRU 4H thắng Naive 3/14 fold, pooled MAE improvement −0,69 %, DM p > 0,999; XGBoost Return và horizon 1H cũng không thắng Naive. Không optimization (xem docs).
- Mọi output ở `artifacts/walk_forward/`; model/registry/scaler production và lựa chọn model của Dashboard không bị thay đổi (SHA-256 kiểm tra trước/sau mỗi lần chạy).

## 14. Cấu trúc thư mục

```text
.
├── README.md
├── .gitignore
├── .env.example
├── pyproject.toml
├── configs/
│   ├── base.yaml
│   ├── features.yaml
│   ├── models.yaml
│   └── deep_learning.yaml
├── data/
│   ├── raw/
│   ├── interim/
│   └── processed/
├── notebooks/
│   ├── 01_xauusd_eda.ipynb
│   ├── 02_feature_engineering.ipynb
│   ├── 03_xgboost_training.ipynb
│   └── 04_deep_learning.ipynb
├── src/
│   └── gold_forecast/
│       ├── __init__.py
│       ├── config.py
│       ├── data/
│       │   ├── mt5_client.py
│       │   ├── quality.py
│       │   ├── storage.py
│       │   ├── collect.py
│       │   ├── cleaning.py
│       │   ├── targets.py
│       │   ├── splits.py
│       │   ├── dataset.py
│       │   └── preprocessing.py
│       ├── analysis/
│       │   ├── statistics.py
│       │   ├── eda.py
│       │   └── visualization.py
│       ├── features/
│       │   ├── base.py
│       │   ├── build_features.py
│       │   ├── price_action.py
│       │   ├── indicators.py
│       │   ├── lag_features.py
│       │   ├── rolling_features.py
│       │   └── time_features.py
│       ├── models/
│       │   ├── baseline.py
│       │   ├── inputs.py
│       │   ├── xgboost_model.py
│       │   ├── tuning.py
│       │   ├── training.py
│       │   ├── registry.py
│       │   ├── inference.py
│       │   └── deep_learning/
│       │       ├── settings.py
│       │       ├── dataset.py
│       │       ├── base.py
│       │       ├── lstm.py
│       │       ├── gru.py
│       │       ├── trainer.py
│       │       ├── tuning.py
│       │       ├── checkpoints.py
│       │       ├── pipeline.py
│       │       └── inference.py
│       ├── walk_forward/          # Prompt #8 (fold, DM test, decision gate, runner)
│       ├── evaluation/
│       │   ├── metrics.py
│       │   ├── compare.py
│       │   ├── evaluate.py
│       │   ├── compare_dl.py
│       │   └── visualization.py
│       └── utils/
│           └── logger.py
├── scripts/
│   ├── 01_collect_data.py
│   ├── 02_eda.py
│   ├── 02_build_dataset.py
│   ├── 03_train.py
│   ├── 04_evaluate.py
│   ├── 05_train_dl.py
│   ├── 06_evaluate_dl.py
│   ├── 07_walk_forward.py
│   └── 08_optimize_models.py
├── tests/
│   ├── conftest.py
│   ├── fakes.py
│   ├── test_project_structure.py
│   ├── test_quality.py
│   ├── test_mt5_client.py
│   ├── test_storage.py
│   ├── test_collect.py
│   ├── test_cleaning.py
│   ├── test_eda.py
│   ├── test_visualization.py
│   ├── test_features.py
│   ├── test_indicators.py
│   ├── test_targets.py
│   ├── test_splits.py
│   ├── test_dataset.py
│   ├── test_baseline.py
│   ├── test_training.py
│   ├── test_evaluation.py
│   ├── test_inference.py
│   ├── test_sequence_dataset.py
│   ├── test_lstm.py
│   ├── test_gru.py
│   ├── test_dl_training.py
│   ├── test_dl_inference.py
│   ├── test_dl_leakage.py
│   ├── wf_fixtures.py             # dữ liệu tổng hợp cho test walk-forward
│   ├── test_wf_folds.py, test_wf_purge.py, test_wf_models.py, test_wf_metrics.py
│   ├── test_diebold_mariano.py, test_wf_decision_rules.py, test_wf_leakage.py
│   ├── test_wf_artifact_isolation.py
│   └── integration/
│       └── test_mt5_live.py
├── artifacts/
│   ├── models/
│   ├── metrics/
│   ├── predictions/
│   ├── figures/
│   ├── reports/
│   └── walk_forward/             # Prompt #8: experiments/, figures/, reports/
├── app/
│   ├── streamlit_app.py           # entry point + st.navigation
│   ├── views/                     # 5 trang dashboard
│   └── components/                # cache, biểu đồ Plotly, widget, sidebar
├── .streamlit/config.toml         # theme tối (navy + gold)
└── docs/
    ├── architecture.md
    ├── data_collection.md
    ├── eda_report.md
    ├── feature_engineering.md
    ├── xgboost_training.md
    ├── deep_learning.md
    ├── dashboard.md
    └── walk_forward_validation.md
```

## 15. Chức năng từng folder và module

### Folder

| Folder | Chức năng |
|---|---|
| `configs/` | Cấu hình YAML: dữ liệu, target, split, đường dẫn (`base.yaml`); tham số feature (`features.yaml`); hyper-parameter XGBoost (`models.yaml`); LSTM/GRU (`deep_learning.yaml`); dashboard (`dashboard.yaml`) |
| `data/raw/` | Dữ liệu gốc tải từ MT5 (không commit) |
| `data/interim/` | Dữ liệu đã làm sạch, chuẩn hóa UTC (không commit) |
| `data/processed/` | Feature, supervised, inference-ready, splits train/validation/test, schema (không commit) |
| `data/live/` | Dữ liệu do nút Refresh của dashboard tạo ra (cleaned, feature, inference-ready; không commit) |
| `notebooks/` | EDA (`01`), feature engineering (`02`), XGBoost (`03`), LSTM/GRU (`04`) |
| `src/gold_forecast/` | Package Python chính, cài bằng `pip install -e .` |
| `scripts/` | Các bước pipeline, chạy theo thứ tự 01 → 02_eda → 02_build_dataset → 03 → 04 → 05 → 06 |
| `tests/` | Pytest |
| `artifacts/` | Model đã train, metrics, biểu đồ, báo cáo EDA (không commit) |
| `app/` | Streamlit Dashboard (chỉ phần giao diện; logic ở `gold_forecast.dashboard`) |
| `docs/` | Tài liệu kiến trúc, hướng dẫn thu thập dữ liệu |

### Module

| Module | Chức năng | Trạng thái |
|---|---|---|
| `config.py` | Đọc YAML, xác định thư mục gốc, resolve đường dẫn, khoảng thời gian UTC, nạp `.env` | Đã triển khai |
| `utils/logger.py` | Logger thống nhất, timestamp UTC, đo thời gian thực thi | Đã triển khai |
| `data/mt5_client.py` | Kết nối MT5, kiểm tra symbol, chuyển giờ server ↔ UTC, tải nến theo chunk | Đã triển khai |
| `data/quality.py` | Chuẩn hóa cột/index UTC, lọc nến chưa đóng, phát hiện & phân loại gap, báo cáo chất lượng | Đã triển khai |
| `data/storage.py` | CSV/Parquet, metadata JSON, ghi atomic, gộp incremental, backup | Đã triển khai |
| `data/collect.py` | Điều phối bước 01 (incremental, full refresh, check-only) | Đã triển khai |
| `data/cleaning.py` | Làm sạch: schema, missing, duplicate/conflict, OHLC, gap, outlier, báo cáo, xuất `data/interim/` | Đã triển khai |
| `analysis/statistics.py` | Return theo gap, robust z-score, ACF theo giờ đồng hồ, rolling volatility | Đã triển khai |
| `analysis/eda.py` | Bảng EDA và `statistics.json` | Đã triển khai |
| `analysis/visualization.py` | Biểu đồ Matplotlib/Seaborn/Plotly | Đã triển khai |
| `data/targets.py` | Target T+1H/T+4H theo timestamp UTC, yêu cầu nến liên tục, lý do không có nhãn | Đã triển khai |
| `data/splits.py` | Chia train/validation/test theo thời gian, purge, kiểm tra leakage | Đã triển khai |
| `data/dataset.py` | Điều phối bước 02b, schema có version, kiểm tra, báo cáo, ghi output | Đã triển khai |
| `data/preprocessing.py` | `TrainOnlyScaler`: scaler chỉ fit trên train (dùng ở bước model) | Đã triển khai |
| `features/*.py` | Price action, chỉ báo (SMA/EMA/RSI/MACD/ATR/ROC), lag, rolling, thời gian; chỉ dùng quá khứ | Đã triển khai |
| `models/baseline.py` | Persistence baseline (`close(t+h) = close(t)`, return = 0) | Đã triển khai |
| `models/inputs.py` | Cấu hình model, load + kiểm tra schema/split, dữ liệu theo horizon (`use_<h>h`), chặn hàng Test | Đã triển khai |
| `models/xgboost_model.py` | `XGBRegressor` cho từng (objective, horizon), thứ tự feature cố định, lưu `.json` | Đã triển khai |
| `models/tuning.py` | Purged walk-forward CV trong Train, top-k chấm trên Validation | Đã triển khai |
| `models/training.py` | Pipeline bước 03: baseline, XGBoost, chọn model theo MAE Validation, refit Train+Validation | Đã triển khai |
| `models/registry.py` | Đường dẫn artifact, `model_registry.json`, ghi/đọc dự đoán, bản ghi đánh giá Test | Đã triển khai |
| `models/inference.py` | Dự báo T+1H/T+4H từ nến mới nhất, kiểm tra lịch đóng cửa thị trường | Đã triển khai |
| `models/deep_learning/settings.py` | Cấu hình LSTM/GRU (`deep_learning.yaml`), layout artifact | Đã triển khai |
| `models/deep_learning/dataset.py` | Cửa sổ chuỗi (chính sách gap), scaler chỉ fit trên Train, `GoldSequenceDataset` | Đã triển khai |
| `models/deep_learning/{base,lstm,gru}.py` | `GoldLSTM`, `GoldGRU` (`batch_first`, hidden state cuối → Linear) | Đã triển khai |
| `models/deep_learning/trainer.py` | AdamW, MSE/Huber, early stopping, ReduceLROnPlateau, gradient clipping, chọn device, seed | Đã triển khai |
| `models/deep_learning/tuning.py` | Tìm kiếm theo giai đoạn có ngân sách (sequence length → kiến trúc → regularization) | Đã triển khai |
| `models/deep_learning/checkpoints.py` | Lưu/load `state_dict` + metadata JSON, kiểm tra tương thích | Đã triển khai |
| `models/deep_learning/pipeline.py` | Bước 05/06: train, chọn model, đánh giá Validation/Test, biểu đồ | Đã triển khai |
| `models/deep_learning/inference.py` | Dự báo từ cửa sổ mới nhất, kiểm tra tính hợp lệ cửa sổ và lịch thị trường | Đã triển khai |
| `evaluation/compare_dl.py` | So sánh Naive / XGBoost / LSTM / GRU trên giao các sample | Đã triển khai |
| `evaluation/metrics.py` | MAE, RMSE, MAPE, directional accuracy (xử lý rõ change = 0), improvement vs baseline | Đã triển khai |
| `evaluation/compare.py` | Bảng so sánh, chọn model, train vs validation, sai số theo volatility regime | Đã triển khai |
| `evaluation/evaluate.py` | Bước 04: báo cáo Validation, Final Test một lần, bản ghi chống tuning lại | Đã triển khai |
| `evaluation/visualization.py` | Biểu đồ đánh giá (Matplotlib) + HTML Plotly, learning curves, thời gian train, sequence length | Đã triển khai |
| `dashboard/settings.py` | Cấu hình dashboard ghép từ base/models/deep_learning/dashboard YAML | Đã triển khai |
| `dashboard/data_service.py` | Chọn nguồn dữ liệu (live/research), load nến/feature, độ mới theo lịch thị trường | Đã triển khai |
| `dashboard/model_service.py` | Danh mục model, trạng thái (Available/Missing/Invalid Schema/…), version, model tốt nhất trên Validation | Đã triển khai |
| `dashboard/prediction_service.py` | Điều phối inference, kiểm tra timestamp và giá trị, `ForecastResult` chung | Đã triển khai |
| `dashboard/history_service.py` | Log dự báo forward (idempotent), đối chiếu actual, MAE/RMSE/DA | Đã triển khai |
| `dashboard/comparison_service.py` | So sánh model trên common samples từ file dự đoán đã lưu | Đã triển khai |
| `dashboard/refresh_service.py` | Refresh thủ công: MT5 → raw → cleaned → feature (`data/live/`) | Đã triển khai |
| `walk_forward/config.py` | Cấu hình `walk_forward.yaml`, chặn mọi thiết lập vi phạm protocol (tuning, ghi đè model, purge < horizon) | Đã triển khai |
| `walk_forward/fold_generator.py` | Lịch fold expanding, ranh giới purge theo thời gian UTC | Đã triển khai |
| `walk_forward/data_preparation.py` | Load dữ liệu read-only, cắt vai trò train/internal validation/test theo fold, kiểm tra label leakage | Đã triển khai |
| `walk_forward/model_factory.py` | Đọc hyperparameter đã chọn (read-only), chọn primary candidate từ Validation, fit/predict mỗi fold | Đã triển khai |
| `walk_forward/metrics.py` | Align với Naive, MAE improvement, win rate (phân số chính xác), correlation, pooled | Đã triển khai |
| `walk_forward/statistical_tests.py` | Diebold–Mariano một phía, HAC Newey–West theo từng fold, Holm | Đã triển khai |
| `walk_forward/decision_rules.py` | Cổng PASS / FAIL / INCONCLUSIVE đăng ký trước | Đã triển khai |
| `walk_forward/runner.py` | Khoá manifest, snapshot SHA-256 file được bảo vệ, chạy fold có resume, guard ghi file | Đã triển khai |
| `walk_forward/report.py`, `visualization.py` | Bảng tổng hợp, quyết định, 10 biểu đồ, báo cáo markdown | Đã triển khai |
| `walk_forward/optimizer.py` | Cổng optimization (chỉ sau PASS, không dùng holdout) | Cổng đã triển khai; phần tìm kiếm chỉ xây sau PASS |

Chi tiết luồng dữ liệu: xem [docs/architecture.md](docs/architecture.md).

## 16. Roadmap

- [x] **Giai đoạn 1** – Khởi tạo cấu trúc project, cấu hình, tài liệu.
- [x] **Giai đoạn 2** – Thu thập dữ liệu XAUUSD H1 từ MT5, xác minh múi giờ broker, kiểm tra chất lượng dữ liệu.
- [x] **Giai đoạn 3a** – Làm sạch dữ liệu, EDA, trực quan hóa ([docs/eda_report.md](docs/eda_report.md)).
- [x] **Giai đoạn 3b** – Feature Engineering, tạo target, chia train/validation/test chống leakage ([docs/feature_engineering.md](docs/feature_engineering.md)).
- [x] **Giai đoạn 4** – Naive Baseline + XGBoost (direct/return), tuning chống leakage, đánh giá Validation/Test ([docs/xgboost_training.md](docs/xgboost_training.md)).
- [x] **Giai đoạn 5** – LSTM và GRU bằng PyTorch, so sánh công bằng với Naive và XGBoost ([docs/deep_learning.md](docs/deep_learning.md)).
- [x] **Giai đoạn 6** – Streamlit Dashboard: dự báo bằng model thật, so sánh, lịch sử dự báo forward, refresh dữ liệu ([docs/dashboard.md](docs/dashboard.md)).
- [x] **Giai đoạn 7** – Walk-forward validation, Diebold–Mariano, quy tắc quyết định đăng ký trước, cổng optimization ([docs/walk_forward_validation.md](docs/walk_forward_validation.md)).
- [ ] **Tương lai** – Nghiên cứu phân tích Dow Theory / Trendline (chưa bao gồm giao dịch tự động).
