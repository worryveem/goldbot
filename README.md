# Gold Price Prediction

Project nghiên cứu dự đoán giá vàng **XAUUSD** trên khung **H1** bằng Machine Learning và Deep Learning.

> **Trạng thái:** Giai đoạn 1 – mới khởi tạo cấu trúc project. Các module xử lý dữ liệu, feature và mô hình hiện là skeleton (`NotImplementedError`).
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
| Trực quan hóa | Matplotlib, Plotly |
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
| core | pandas, numpy, pyarrow, scikit-learn, xgboost, matplotlib, plotly, pyyaml, python-dotenv | `pip install -e .` |
| `dev` | pytest, ruff | `pip install -e ".[dev]"` |
| `mt5` | MetaTrader5 (chỉ Windows) | `pip install -e ".[mt5]"` |
| `dashboard` | streamlit | `pip install -e ".[dashboard]"` |
| `dl` | torch (bản CPU từ PyPI) | `pip install -e ".[dl]"` |
| `all` | tất cả các nhóm trên | `pip install -e ".[all]"` |

Khuyến nghị cho giai đoạn đầu:

```powershell
pip install -e ".[dev,mt5]"
```

PyTorch có GPU: cài bản CUDA theo hướng dẫn tại <https://pytorch.org/get-started/locally/> **trước**, sau đó mới cài `.[dl]`.

Cấu hình MT5:

```powershell
Copy-Item .env.example .env
# Mở .env và điền MT5_LOGIN, MT5_PASSWORD, MT5_SERVER (không commit file này)
```

Kiểm tra:

```powershell
pytest
ruff check .
```

## 7. Cấu trúc thư mục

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
├── src/
│   └── gold_forecast/
│       ├── __init__.py
│       ├── config.py
│       ├── data/
│       │   ├── mt5_client.py
│       │   ├── quality.py
│       │   └── targets.py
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
│   ├── 02_build_dataset.py
│   ├── 03_train.py
│   └── 04_evaluate.py
├── tests/
│   ├── test_project_structure.py
│   └── test_targets.py
├── artifacts/
│   ├── models/
│   ├── metrics/
│   └── figures/
├── app/
│   └── streamlit_app.py
└── docs/
    └── architecture.md
```

## 8. Chức năng từng folder và module

### Folder

| Folder | Chức năng |
|---|---|
| `configs/` | Cấu hình YAML: dữ liệu, target, split, đường dẫn (`base.yaml`); hyper-parameter (`models.yaml`) |
| `data/raw/` | Dữ liệu gốc tải từ MT5 (không commit) |
| `data/interim/` | Dữ liệu đã làm sạch, chuẩn hóa UTC (không commit) |
| `data/processed/` | Dataset có feature + target, đã chia train/validation/test (không commit) |
| `notebooks/` | Notebook khám phá dữ liệu, thử nghiệm |
| `src/gold_forecast/` | Package Python chính, cài bằng `pip install -e .` |
| `scripts/` | Các bước pipeline, chạy theo thứ tự 01 → 04 |
| `tests/` | Pytest |
| `artifacts/` | Model đã train, metrics, biểu đồ (không commit) |
| `app/` | Streamlit Dashboard |
| `docs/` | Tài liệu kiến trúc |

### Module

| Module | Chức năng | Trạng thái |
|---|---|---|
| `config.py` | Đọc YAML, xác định thư mục gốc, resolve đường dẫn, khoảng thời gian UTC, nạp `.env` | Đã triển khai |
| `utils/logger.py` | Logger thống nhất, timestamp UTC | Đã triển khai |
| `data/mt5_client.py` | Kết nối MT5, tải nến H1, chuyển giờ server → UTC | Placeholder (`MT5Credentials.from_env` đã có) |
| `data/quality.py` | Kiểm tra schema, index UTC, nến chưa đóng, phát hiện gap | Placeholder |
| `data/targets.py` | Tạo target T+1H/T+4H theo thời gian, chia dữ liệu theo thời gian có purge gap | Placeholder (`target_column_name` đã có) |
| `features/build_features.py` | Feature engineering chỉ dùng dữ liệu quá khứ | Placeholder |
| `models/baseline.py` | Persistence baseline | Placeholder |
| `models/xgboost_model.py` | XGBoost regressor | Placeholder |
| `models/lstm_model.py` | LSTM và GRU (PyTorch) | Placeholder |
| `evaluation/metrics.py` | MAE, RMSE, MAPE, directional accuracy | Placeholder |

Chi tiết luồng dữ liệu: xem [docs/architecture.md](docs/architecture.md).

## 9. Roadmap

- [x] **Giai đoạn 1** – Khởi tạo cấu trúc project, cấu hình, tài liệu.
- [ ] **Giai đoạn 2** – Thu thập dữ liệu XAUUSD H1 từ MT5, xác minh múi giờ broker, kiểm tra chất lượng dữ liệu.
- [ ] **Giai đoạn 3** – EDA, Feature Engineering, tạo target, chia train/validation/test chống leakage.
- [ ] **Giai đoạn 4** – Baseline + XGBoost, module metrics.
- [ ] **Giai đoạn 5** – LSTM và GRU bằng PyTorch.
- [ ] **Giai đoạn 6** – Đánh giá, so sánh mô hình, Streamlit Dashboard.
- [ ] **Tương lai** – Nghiên cứu phân tích Dow Theory / Trendline (chưa bao gồm giao dịch tự động).
