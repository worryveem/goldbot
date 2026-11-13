# Gold Price Prediction

Project nghiên cứu dự đoán giá vàng **XAUUSD** trên khung **H1** bằng Machine Learning và Deep Learning.

> **Trạng thái:** Giai đoạn 3a – đã có pipeline thu thập dữ liệu XAUUSD H1 từ MetaTrader 5 và bước làm sạch dữ liệu + EDA (báo cáo chất lượng, thống kê, 14 biểu đồ, notebook). Feature, target và mô hình vẫn là skeleton (`NotImplementedError`).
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
| `dl` | torch (bản CPU từ PyPI) | `pip install -e ".[dl]"` |
| `all` | tất cả các nhóm trên | `pip install -e ".[all]"` |

Khuyến nghị cho giai đoạn đầu:

```powershell
pip install -e ".[dev,mt5]"
```

PyTorch có GPU: cài bản CUDA theo hướng dẫn tại <https://pytorch.org/get-started/locally/> **trước**, sau đó mới cài `.[dl]`.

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

## 9. Cấu trúc thư mục

```text
.
├── README.md
├── .gitignore
├── .env.example
├── pyproject.toml
├── configs/
│   ├── base.yaml
│   └── models.yaml
├── data/
│   ├── raw/
│   ├── interim/
│   └── processed/
├── notebooks/
│   └── 01_xauusd_eda.ipynb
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
│       │   └── targets.py
│       ├── analysis/
│       │   ├── statistics.py
│       │   ├── eda.py
│       │   └── visualization.py
│       ├── features/
│       │   └── build_features.py
│       ├── models/
│       │   ├── baseline.py
│       │   ├── xgboost_model.py
│       │   └── lstm_model.py
│       ├── evaluation/
│       │   └── metrics.py
│       └── utils/
│           └── logger.py
├── scripts/
│   ├── 01_collect_data.py
│   ├── 02_eda.py
│   ├── 02_build_dataset.py
│   ├── 03_train.py
│   └── 04_evaluate.py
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
│   ├── test_targets.py
│   └── integration/
│       └── test_mt5_live.py
├── artifacts/
│   ├── models/
│   ├── metrics/
│   ├── figures/
│   └── reports/
├── app/
│   └── streamlit_app.py
└── docs/
    ├── architecture.md
    ├── data_collection.md
    └── eda_report.md
```

## 10. Chức năng từng folder và module

### Folder

| Folder | Chức năng |
|---|---|
| `configs/` | Cấu hình YAML: dữ liệu, target, split, đường dẫn (`base.yaml`); hyper-parameter (`models.yaml`) |
| `data/raw/` | Dữ liệu gốc tải từ MT5 (không commit) |
| `data/interim/` | Dữ liệu đã làm sạch, chuẩn hóa UTC (không commit) |
| `data/processed/` | Dataset có feature + target, đã chia train/validation/test (không commit) |
| `notebooks/` | Notebook EDA (`01_xauusd_eda.ipynb`), thử nghiệm |
| `src/gold_forecast/` | Package Python chính, cài bằng `pip install -e .` |
| `scripts/` | Các bước pipeline, chạy theo thứ tự 01 → 02_eda → 02_build_dataset → 03 → 04 |
| `tests/` | Pytest |
| `artifacts/` | Model đã train, metrics, biểu đồ, báo cáo EDA (không commit) |
| `app/` | Streamlit Dashboard |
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
| `data/targets.py` | Tạo target T+1H/T+4H theo thời gian, chia dữ liệu theo thời gian có purge gap | Placeholder (`target_column_name` đã có) |
| `features/build_features.py` | Feature engineering chỉ dùng dữ liệu quá khứ | Placeholder |
| `models/baseline.py` | Persistence baseline | Placeholder |
| `models/xgboost_model.py` | XGBoost regressor | Placeholder |
| `models/lstm_model.py` | LSTM và GRU (PyTorch) | Placeholder |
| `evaluation/metrics.py` | MAE, RMSE, MAPE, directional accuracy | Placeholder |

Chi tiết luồng dữ liệu: xem [docs/architecture.md](docs/architecture.md).

## 11. Roadmap

- [x] **Giai đoạn 1** – Khởi tạo cấu trúc project, cấu hình, tài liệu.
- [x] **Giai đoạn 2** – Thu thập dữ liệu XAUUSD H1 từ MT5, xác minh múi giờ broker, kiểm tra chất lượng dữ liệu.
- [x] **Giai đoạn 3a** – Làm sạch dữ liệu, EDA, trực quan hóa ([docs/eda_report.md](docs/eda_report.md)).
- [ ] **Giai đoạn 3b** – Feature Engineering, tạo target, chia train/validation/test chống leakage.
- [ ] **Giai đoạn 4** – Baseline + XGBoost, module metrics.
- [ ] **Giai đoạn 5** – LSTM và GRU bằng PyTorch.
- [ ] **Giai đoạn 6** – Đánh giá, so sánh mô hình, Streamlit Dashboard.
- [ ] **Tương lai** – Nghiên cứu phân tích Dow Theory / Trendline (chưa bao gồm giao dịch tự động).
