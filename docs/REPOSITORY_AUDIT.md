# REPOSITORY AUDIT – Gold Trading Signal Bot

- Ngày khảo sát: **2026-11-17** · Context 01, Prompt #01 · Bộ luật đối chiếu: [STRATEGY_RULES.md](STRATEGY_RULES.md) V1.
- Commit gốc: `bc2df97` (nhánh `main`) + thay đổi chưa commit (mục 1.3).
- Phương pháp: đọc mã nguồn, cấu hình, test và tài liệu; tìm kiếm toàn repository (`*.py`, `*.yaml`, `*.toml`, `*.ipynb`); chạy kiểm tra **chỉ đọc** (pytest, ruff, một phép tính trong bộ nhớ về lưới nến H4). Không sửa source code, config hay test.

## 0. Quy ước trạng thái

Ba câu hỏi được trả lời **riêng biệt** cho mỗi thành phần – không suy ra câu sau từ câu trước:

| Cột | Giá trị |
|---|---|
| **Trạng thái code** | `IMPLEMENTED` (đã có code đầy đủ cho chức năng nêu) · `PARTIAL` (có nhưng thiếu so với nhu cầu của bot) · `MISSING` (chưa có) · `UNKNOWN` (chưa đủ bằng chứng) |
| **Kiểm thử** | `TESTED` (có test tự động chạy và pass ngày 2026-11-17) · `UNTESTED` · `N/A` |
| **Tuân thủ luật V1** | `COMPLIANT` (đã đối chiếu từng rule ID với code + test) · `NOT VERIFIED` · `NOT COMPLIANT` · `N/A` (thành phần không hiện thực rule chiến lược nào) |

Không thành phần nào được đánh dấu `COMPLIANT` chỉ vì tìm thấy tên class/hàm.

## 1. Tổng quan repository

### 1.1. Ngôn ngữ, framework, môi trường

| Mục | Hiện trạng | Bằng chứng |
|---|---|---|
| Ngôn ngữ | Python, src layout, package `gold_forecast` | `pyproject.toml` (`[tool.setuptools.packages.find] where = ["src"]`) |
| Runtime mục tiêu | 3.11 (`requires-python >= 3.11`, ruff `target-version = "py311"`) | `pyproject.toml` |
| Runtime thực tế của `.venv` | **Python 3.13.7** – lệch mục tiêu (ENG-01) | `.venv/Scripts/python.exe --version` |
| Dependency lõi | numpy, pandas, pyarrow, scikit-learn, xgboost, scipy, matplotlib, seaborn, plotly, pyyaml, python-dotenv | `pyproject.toml` |
| Extras | `mt5` (MetaTrader5, chỉ Windows), `dl` (torch, tqdm), `dashboard` (streamlit), `notebook`, `dev` (pytest, ruff) | `pyproject.toml` |
| Thư viện Telegram | **Không có** | tìm `telegram` → 0 kết quả trong code |
| Tên project | `gold-price-prediction`, mô tả "Research project: forecasting..." – chưa phản ánh D-001 | `pyproject.toml`, Q-008 |
| Hạ tầng | Không Docker / DB / server – phù hợp ENG-05 | cây thư mục |

### 1.2. Cấu trúc thư mục

```text
src/gold_forecast/
  config.py, utils/logger.py            hạ tầng chung
  data/        mt5_client, collect, quality, storage, cleaning   (Market Data – tái sử dụng được)
               targets, splits, dataset, preprocessing           (ML – không dùng cho tín hiệu)
  features/    indicators, price_action, rolling, lag, time      (ML; chỉ indicators có thể tái dùng)
  analysis/    eda, statistics, visualization                    (EDA mô tả)
  models/, evaluation/, walk_forward/                            (ML – đóng băng, D-002)
  dashboard/                                                     (logic Streamlit, không import streamlit)
app/ (Streamlit UI) · scripts/01…08 · configs/*.yaml · tests/ (38 file test + conftest, fakes, wf_fixtures) · notebooks/ · docs/
data/raw/xauusd_h1.{parquet,csv,meta.json} · data/interim/xauusd_h1_cleaned.parquet (gitignored)
```

### 1.3. Git

- Nhánh `main`, commit cuối `bc2df97` (Prompt 7 của giai đoạn nghiên cứu).
- **Chưa commit** (trước Prompt #00): toàn bộ Stage 7 walk-forward (`src/gold_forecast/walk_forward/`, `scripts/07_*`, `scripts/08_*`, `configs/walk_forward.yaml`, `tests/test_wf_*`, `tests/test_diebold_mariano.py`, `tests/wf_fixtures.py`, `notebooks/05_*`, `docs/walk_forward_validation.md`, `artifacts/walk_forward/`) và sửa đổi ở `.gitignore`, `README.md`, `app/views/prediction.py`, `configs/dashboard.yaml`, `docs/dashboard.md`, `src/gold_forecast/config.py`, `src/gold_forecast/dashboard/settings.py`, `tests/test_dashboard_app.py`, `tests/test_project_structure.py`.
- **Chưa commit** (Prompt #00): `AGENTS.md`, `docs/{STRATEGY_RULES,ENGINEERING_RULES,DECISIONS,OPEN_QUESTIONS,ROADMAP,AGENT_HANDOFF,TEST_REPORT}.md`, sửa `CLAUDE.md`, `docs/architecture.md`.
- `core.ignorecase = true` → `docs/ARCHITECTURE.md` và `docs/architecture.md` là **cùng một file** (D-008).
- Q-007 (commit riêng Stage 7) vẫn chưa được trả lời.

### 1.4. Bàn giao từ Prompt #00 – xác nhận

| Kết quả Prompt #00 | Có trong repo | Ghi chú |
|---|---|---|
| `AGENTS.md` | Có | Entry point, đọc đầy đủ. |
| `STRATEGY_RULES.md` V1 (55 rule: 40 LOCKED, 3 PROPOSED, 12 UNRESOLVED) | Có | Đếm lại khớp. |
| `ENGINEERING_RULES.md`, `DECISIONS.md` (D-000…D-008), `OPEN_QUESTIONS.md` (48 câu), `ROADMAP.md`, `AGENT_HANDOFF.md`, `TEST_REPORT.md` | Có | |
| `docs/ARCHITECTURE.md` | Là `docs/architecture.md` | D-008 / Q-006. |
| `docs/TECHNICAL_SPEC.md`, `DATA_CONTRACTS.md`, `RULE_TRACEABILITY.md`, `REPOSITORY_AUDIT.md` | Không (chưa từng tồn tại) | Tạo mới trong Prompt #01 – không phải tài liệu bị mất. |
| Câu trả lời của chủ dự án cho Q-001, Q-003, Q-007 | **Chưa có** | Không có mục "Đã đóng" trong OPEN_QUESTIONS. Audit vẫn tiến hành vì không phụ thuộc; kết luận phạm vi ghi rõ phụ thuộc. |

## 2. Bảng thành phần (14 hạng mục của Prompt #01)

### 2.1. Market Data

| # | Thành phần | File | Chức năng | Code | Test | Luật V1 | Vấn đề | Khuyến nghị |
|---|---|---|---|---|---|---|---|---|
| 1 | Kết nối MT5, symbol | `data/mt5_client.py` (`MT5Client`, `resolve_symbol`, `find_similar_symbols`) | Kết nối/thoát terminal, chọn symbol, không tự chọn tên gần đúng | IMPLEMENTED | TESTED (`test_mt5_client.py`, FakeMT5); `mt5_live` 2 test không chạy | N/A (GEN-04: docstring cam kết không `order_send`; không tìm thấy hàm giao dịch nào) | Không lấy `digits` / `point` / `trade_tick_size` của symbol | **Giữ**. Bổ sung đọc `digits`/`point` khi cần cho Risk/Telegram (Q-063, Q-072). |
| 2 | Chuyển giờ server → UTC | `data/mt5_client.py::BrokerClock` | `server_to_utc` từ chối giờ DST mơ hồ | IMPLEMENTED | TESTED | N/A (ENG-20) | Broker hiện tại `Europe/Athens`, offset 0 (xác minh 2026-11-13, MetaQuotes-Demo) | **Giữ**. |
| 3 | Lấy OHLC | `MT5Client.fetch_rates` (`copy_rates_range`, chunk) | Nến `[start, end)`, UTC, de-dup | IMPLEMENTED | TESTED | N/A | Nguồn giá của nến (bid/ask/last) **không được ghi** trong metadata → UNKNOWN (Q-027) | **Giữ**; ghi nguồn giá vào metadata khi Q-027 được trả lời. |
| 4 | Timeframe hỗ trợ | `quality.TIMEFRAME_MINUTES` (M1…D1, gồm **H4**), `bar_duration` | | IMPLEMENTED (khai báo) | TESTED cho H1 | N/A | Chỉ có dữ liệu H1 trên đĩa; chưa từng thu thập H4 | Xem dòng 7. |
| 5 | Bỏ nến chưa đóng | `quality.drop_unclosed_candles(df, now, bar)` | `open_time + bar <= now` | IMPLEMENTED | TESTED (H1) | N/A (ENG-22) | Với H4 dùng độ dài danh nghĩa 4h; nến H4 cuối tuần đóng sớm hơn danh nghĩa (Friday close) → chỉ trễ, không look-ahead | **Giữ**. |
| 6 | Kiểm tra chất lượng, gap | `quality.validate_ohlcv`, `detect_gaps`, `GapRules` | OHLC, trùng, sắp xếp, nến chưa đóng, gap weekend/daily_break/unclassified | IMPLEMENTED | TESTED (H1) | N/A (ENG-23, ENG-24) | `validate_ohlcv` **chủ động bỏ qua** kiểm tra lưới khi `bar > 1h`; `GapRules` phân loại theo giờ mở của nến bị thiếu – chưa kiểm thử cho H4 | **Giữ**; thêm test H4 ở Context 02. |
| 7 | Làm sạch | `data/cleaning.py` (`clean_candles`, `row_violations`) | Trùng/mâu thuẫn, OHLC sai, outlier gắn cờ | PARTIAL (chỉ H1) | TESTED (H1) | N/A | **Không dùng được cho H4 trực tiếp từ MT5**: `row_violations` so `time` với `time.dt.floor(bar)` trên lưới UTC. Nến H4 của broker mở 00/04/08… giờ server = 22:00Z/02:00Z… (mùa đông) hoặc 21:00Z/01:00Z… (mùa hè) → **mọi** nến H4 bị gắn `misaligned_timestamp` (đã kiểm chứng bằng tính toán trong bộ nhớ, mục 5) → bị loại → vượt `max_invalid_row_ratio` → dừng | **Sửa** ở Context 02 sau khi chốt nguồn H4 (Q-009, ENG-25): lưới H4 phải tính theo giờ server của broker. |
| 8 | Lưu trữ nến | `data/storage.py` | Parquet/CSV/metadata atomic, merge incremental, chặn khác nguồn | IMPLEMENTED | TESTED | N/A | Metadata không có `digits`, `point`, nguồn giá | **Giữ**. |
| 9 | Thu thập incremental | `data/collect.py`, `scripts/01_collect_data.py` | Overlap 24h, xác minh đồng hồ broker, `--check-only` | IMPLEMENTED (theo `data.timeframe`, một timeframe mỗi lần chạy) | TESTED | N/A | Chạy H1 và H4 cần hai cấu hình/hai lần chạy; chưa có vòng lặp live | **Giữ**; vòng live là việc của Context 02/08. |
| 10 | Refresh live | `dashboard/refresh_service.py` | MT5 → `data/raw` + `data/live` | IMPLEMENTED (cho dashboard ML) | TESTED | N/A | Gắn với schema feature ML (`trained_schema_fingerprint`) → không dùng trực tiếp cho bot | **Tham khảo**, không tái sử dụng nguyên trạng. |

### 2.2. Thành phần chiến lược

| # | Thành phần | File | Code | Test | Luật V1 | Ghi chú |
|---|---|---|---|---|---|---|
| 11 | Swing detection | – | **MISSING** | N/A | NOT VERIFIED (không có gì để đối chiếu) | Tìm `swing|fractal|zigzag|pivot` → không có. `features/rolling_features.py` chỉ có thống kê lăn cho ML, không phải swing. |
| 12 | Dow Theory (HH/HL/LH/LL, Protected, trạng thái xu hướng) | – | **MISSING** | N/A | NOT VERIFIED | Kết quả tìm `dow` chỉ khớp `window`/`Windows`/`DOWN_COLOR` (màu biểu đồ). |
| 13 | Trendline | – | **MISSING** | N/A | NOT VERIFIED | Không có code hay đặc tả V1 trước đây. |
| 14 | Hỗ trợ / kháng cự | – | **MISSING** | N/A | NOT VERIFIED | `support` chỉ xuất hiện trong chuỗi thông báo lỗi/comment. |
| 15 | Entry zone | – | **MISSING** | N/A | NOT VERIFIED | |
| 16 | SL / TP / R:R | – | **MISSING** | N/A | NOT VERIFIED | |
| 17 | Signal engine (vòng đời, chống trùng) | – | **MISSING** | N/A | NOT VERIFIED | |
| 18 | Telegram | – | **MISSING** | N/A | NOT VERIFIED | Không có dependency, biến `.env`, hay code. |
| 19 | Backtest chiến lược | – | **MISSING** | N/A | NOT VERIFIED | `walk_forward/` là kiểm định **mô hình dự báo**, không phải backtest tín hiệu. |
| 20 | Chỉ báo kỹ thuật | `features/indicators.py` (`atr`, `true_range` gap-aware, `ema`, `sma`, `rsi`, `macd`) | IMPLEMENTED | TESTED (`test_indicators.py`) | N/A – DOW-06 cấm tự thêm ngưỡng ATR; chỉ dùng khi luật được duyệt | `true_range`/`atr` mặc định `bar = 1h`. |
| 21 | Hình nến | `features/price_action.py` | IMPLEMENTED (feature ML) | TESTED | N/A | Chỉ mô tả hình dạng một nến; không phải nến xác nhận Entry (ENT-07 UNRESOLVED). |

### 2.3. Hạ tầng chung, cấu hình, logging, test

| # | Thành phần | File | Code | Test | Vấn đề | Khuyến nghị |
|---|---|---|---|---|---|---|
| 22 | Cấu hình | `config.py` (`load_yaml`, `load_*_config`, `get_path`, `resolve_path`, `resolve_date_range`, `load_env`) | PARTIAL cho bot | TESTED | Loader trả dict **không kiểm tra schema**; ENG-14/ENG-15 yêu cầu kiểm tra khi load và báo lỗi khi tham số UNRESOLVED thiếu | **Giữ** `load_yaml`/`get_path`; thêm loader + validator riêng cho config chiến lược. |
| 23 | Logging | `utils/logger.py` (`get_logger`, `log_duration`) | PARTIAL cho bot | Gián tiếp | Chỉ ghi stderr, không có file log; không có che bí mật (ENG-41) | **Giữ**; bổ sung file handler + lọc bí mật ở Context 08/09. |
| 24 | Bí mật | `.env.example`, `load_env` | IMPLEMENTED (MT5) | TESTED (`test_env_example_contains_no_values_for_secrets`) | Chưa có biến Telegram | Thêm biến rỗng ở Context 09. |
| 25 | Chặn hàm giao dịch | `tests/test_dashboard_app.py::test_dashboard_code_has_no_trading_functions` | PARTIAL | TESTED | Chỉ quét `app/` và `dashboard/`, **không** quét toàn repository như ENG-50 yêu cầu. Test này còn cấm từ `BUY`/`SELL` trong dashboard → xung đột nếu dashboard được dùng làm giao diện quản trị tín hiệu (TG-04, Q-003) | Thêm test quét toàn repo ở Context 02 (đã có trong ROADMAP). |
| 26 | Kiểm tra cấu trúc | `tests/test_project_structure.py` | IMPLEMENTED | TESTED | Danh sách module lõi phải import được không có dependency nặng (ENG-04) | **Giữ**; thêm module mới vào danh sách khi tạo. |
| 27 | Mock MT5 | `tests/fakes.py::FakeMT5` | IMPLEMENTED | TESTED | | **Giữ** (ENG-63). |
| 28 | Kiểm định ngoài mẫu | `walk_forward/` (fold, purge, DM test, manifest khóa hash) | IMPLEMENTED (cho ML) | TESTED (`test_wf_*`) | Thiết kế cho mô hình dự báo | **Tham khảo phương pháp** cho Context 10, không tái sử dụng trực tiếp. |
| 29 | ML (models, evaluation, features, targets, splits, dashboard) | nhiều file | IMPLEMENTED | TESTED | Không dùng cho tín hiệu (GEN-03) | **Đóng băng** (D-002); số phận: Q-003. |

## 3. Đối chiếu Dow Theory V1

Vì **không có code** swing/Dow, mọi dòng dưới đây có trạng thái code `MISSING`, test `N/A`, tuân thủ `NOT VERIFIED`. Cột "Đặc tả hiện có" cho biết luật V1 đã đủ để code hay chưa.

### 3.A. Swing

> *Cập nhật 2026-11-17 (sau audit):* nguyên tắc Swing V1.0 đã được chủ dự án chốt – [DEC-SWING-001](decisions/DEC-SWING-001.md), SWING-001…014. Bảng dưới là ảnh chụp lúc audit; trạng thái hiện hành của các câu hỏi xem [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) mục B. Phát hiện bổ sung: `features/indicators.atr` dùng Wilder RMA trên True Range "gap-aware" → không được dùng làm ATR của Swing khi chưa có parity với MT5 `iATR` (SWING-002, SWING-OPEN-02); `tick_size` cần cho SWING-009 chưa được thu thập.

| Câu hỏi | Đặc tả hiện có | Đủ để code? | Câu hỏi mở |
|---|---|---|---|
| Swing high/low phát hiện thế nào? | Không có. SWG-05 UNRESOLVED. | **Không** | Q-010 |
| Khi nào swing được xác nhận? | SWG-03 (tạm thời ≠ xác nhận), ENG-30 (`confirmed_at`). Thời điểm cụ thể: không có. | **Không** | Q-013 |
| Có dùng dữ liệu tương lai không? | SWG-02, ENG-31 cấm; bắt buộc test cắt dữ liệu. | Có (ràng buộc) | – |
| Equal highs/lows? | Không có. | **Không** | Q-011 |
| Phân loại HH/HL/LH/LL? | DOW-01 bắt buộc dùng; **không** quy định so với swing nào (liền trước cùng loại? swing cấu trúc?). | **Không** | Q-017 (mới) |
| Phân biệt swing tạm thời / đã xác nhận? | SWG-03, ENG-32. | Có (ràng buộc) | – |
| Repaint sau xác nhận? | SWG-04, ENG-32 cấm. | Có (ràng buộc) | – |
| Giá dùng (râu / đóng cửa), outside bar, qua khoảng nghỉ, biên độ tối thiểu, cấp swing | Không có. | **Không** | Q-012, Q-014, Q-015, Q-016, Q-018 (mới) |

### 3.B. Market structure

| Nội dung | Luật | Trạng thái luật | Đủ để code? | Câu hỏi mở |
|---|---|---|---|---|
| Xác nhận UP | DOW-03: đóng cửa trên **Protected LH** (đỉnh đã xác nhận, dẫn tới LL mới) *có thể* xác nhận UP; râu không đủ. | LOCKED (nhưng "có thể") | **Không** – chưa biết đóng cửa có đủ một mình; chưa biết UP được xác nhận thế nào khi khởi đầu (không có downtrend trước đó) | Q-025, Q-023 |
| Xác nhận DOWN | Không có quy tắc. DOW-08 UNRESOLVED; cấm tự suy đối xứng. | UNRESOLVED | **Không** → **mọi tín hiệu SELL bị chặn** | Q-022 |
| Protected HL | DOW-02: là mốc bảo vệ xu hướng tăng; chỉ **đóng cửa dưới** mới vi phạm. Cách chọn/cập nhật: DOW-07 UNRESOLVED. | LOCKED (vai trò) / UNRESOLVED (chọn) | **Không** | Q-020 |
| Protected LH | DOW-03: đỉnh đã xác nhận dẫn tới LL mới; "không dùng mọi LH nhỏ". Tiêu chí "không nhỏ": UNRESOLVED. | LOCKED (định nghĩa) / UNRESOLVED (tiêu chí) | **Không** | Q-021, Q-018 |
| Swing dẫn tới LL mới | DOW-03 dùng khái niệm này; cách xác định "dẫn tới" (LH cuối cùng trước khi LL hình thành?) không có. | UNRESOLVED (ngầm) | **Không** | Q-021 |
| Phá cấu trúc bằng giá đóng cửa | DOW-02, DOW-03, TL-05: dùng `close` của nến đã đóng. | LOCKED | Có | Q-024 (đóng cửa **bằng** mốc), Q-027 (bid/ask) |
| Wick-only breakout | DOW-02, DOW-03: không xác nhận. | LOCKED | Có | – |
| Chuyển trạng thái xu hướng | DOW-05: vi phạm Protected HL **không** tự động = DOWN. Trạng thái sau vi phạm: UNRESOLVED. | LOCKED / UNRESOLVED | Một phần | Q-022 |
| Trạng thái chưa xác nhận xu hướng | DOW-09 UNRESOLVED. | UNRESOLVED | **Không** | Q-023 |

Điểm phải giữ nguyên khi code: *chỉ đóng cửa dưới Protected HL mới vi phạm cấu trúc tăng* (DOW-02), và *vi phạm cấu trúc tăng không đồng nghĩa xu hướng DOWN* (DOW-05). Kiến trúc trạng thái ở [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md) mục 5.3 có trạng thái riêng cho "cấu trúc tăng đã bị vi phạm, DOWN chưa xác nhận".

### 3.C. Secondary reaction

| Nội dung | Luật | Đủ để code? | Câu hỏi mở |
|---|---|---|---|
| Khoảng hồi 1/3–2/3 | DOW-04 LOCKED: **tham khảo**. Vai trò định lượng: DOW-10 UNRESOLVED. | Không (chỉ biết là tham khảo) | Q-026 |
| Không bắt buộc hồi tối thiểu | DOW-04 LOCKED. | Có – code **không** được lọc nhịp hồi < 1/3 | – |
| Fibonacci | DOW-04: "có thể là công cụ tham khảo bổ sung"; mức nào: UNRESOLVED. | Không | Q-026 |
| Không đóng cửa phá Protected HL khi cấu trúc tăng còn hợp lệ | DOW-04 + DOW-02 LOCKED. | Có (phụ thuộc Q-020) | – |
| Phân biệt secondary reaction và dao động nhỏ | Không có. | **Không** | Q-028 (mới), Q-018 |

## 4. Đối chiếu Trendline V1

Code: `MISSING`; test: `N/A`; tuân thủ: `NOT VERIFIED`. Không tìm thấy thuật toán Trendline V1 trong code, tài liệu, notebook hay lịch sử Git.

| Câu hỏi | Luật | Đủ để code? | Câu hỏi mở |
|---|---|---|---|
| Dựng từ swing nào? | TL-01: swing hợp lệ đã xác nhận. Loại swing (HL-HL / LH-LH / mọi swing low): không có. | Không | Q-030 |
| Chọn điểm neo | TL-07 UNRESOLVED. | Không | Q-030 |
| Khi nào trendline hợp lệ | Không có (số điểm chạm tối thiểu? độ dốc?). | Không | Q-030 |
| Giá trị theo thời gian | Không có; trục số nến hay thời gian thực, tuyến tính hay log. | Không | Q-032 |
| Cập nhật | TL-07 UNRESOLVED. | Không | Q-030, Q-033 (mới) |
| Xác nhận bị phá | TL-04 LOCKED: chạm ≠ phá. Định lượng: UNRESOLVED. | Không | Q-031 |
| Đường mất hiệu lực | UNRESOLVED. | Không | Q-030, Q-033 |
| Dữ liệu tương lai | TL-06 LOCKED: không dùng swing tương lai vẽ lại đường lịch sử. | Có (ràng buộc) | – |
| Tương tác với Dow | TL-02, TL-03, TL-05 LOCKED: Dow quyết định xu hướng; phá trendline **không** xác nhận phá cấu trúc / đảo chiều. | Có (ràng buộc hướng phụ thuộc) | – |

Bất biến kiến trúc: Trendline Engine **không có đường ghi** vào trạng thái Dow (chỉ đọc swing/structure). Xem [architecture.md](architecture.md) mục 6.

## 5. Kiểm chứng kỹ thuật đã chạy (chỉ đọc)

| Kiểm tra | Kết quả |
|---|---|
| Tìm `swing|fractal|zigzag|trendline|support|resistance|telegram|stop_loss|take_profit` (`*.py,*.yaml,*.toml,*.ipynb`) | Không có module chiến lược nào. |
| Tìm `order_send|order_check|positions_get|orders_get` | Chỉ trong docstring cam kết của `mt5_client.py` và regex của test cấm. Không có lời gọi. |
| Lưới H4: `BrokerClock("Europe/Athens", 0).server_to_utc` cho nến server 00:00/04:00 (tháng 1) và 00:00/20:00 (tháng 7), so với `floor("4h")` UTC | 22:00Z, 02:00Z, 21:00Z, 17:00Z → **tất cả lệch lưới UTC** → `cleaning.row_violations` sẽ gắn `misaligned_timestamp`. |
| `pytest`, `ruff check .`, `ruff format --check .` | Xem [TEST_REPORT.md](TEST_REPORT.md) mục Prompt #01. |

## 6. Kết luận và khuyến nghị

1. **Tái sử dụng** (đề xuất xác nhận D-007): `config`, `utils/logger`, `data/mt5_client`, `data/quality`, `data/storage`, `data/collect`, `tests/fakes.py`. `data/cleaning` tái sử dụng **sau khi sửa** lưới H4 (Q-009).
2. **Không có gì để giữ/sửa** ở tầng chiến lược: toàn bộ Swing → Telegram phải viết mới theo [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md); không có code cũ nào được coi là luật.
3. **Đóng băng**: ML (`models/`, `evaluation/`, `walk_forward/`, `features/` trừ `indicators`, `data/targets|splits|dataset|preprocessing`) và dashboard – chờ Q-003.
4. **Rủi ro kỹ thuật đã thấy**: H4 chưa thu thập và `cleaning` loại bỏ nến H4 của broker (Q-009); thiếu `digits`/`point` của symbol (Q-063, Q-072); test cấm hàm giao dịch chưa phủ toàn repo (ENG-50); `.venv` 3.13 ≠ 3.11 (Q-090); loader config không kiểm tra schema (ENG-14/15).
5. **Chặn chiến lược**: không module chiến lược nào code được đúng luật khi các câu hỏi `CRITICAL` trong [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) chưa được trả lời. Context 02 (Market Data) là context duy nhất có thể bắt đầu, sau khi Q-008 và Q-009 được chốt.
