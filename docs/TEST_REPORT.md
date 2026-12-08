# TEST REPORT

Nhật ký kiểm thử theo context. Mỗi lần chạy ghi: ngày, context/prompt, môi trường, lệnh, kết quả
PASS/FAIL, và **những gì chưa được kiểm chứng**. Mục mới thêm lên đầu. Không xóa mục cũ.

---

## 2026-12-08 – Triển khai Bot Production `Sweep_Liquidity_v1` (DEC-STRAT-009, `SLV1-001…SLV1-010`)

Môi trường: Windows 11, `.venv`. Không chạy bot live gửi tin thật (`telegram.enabled: false` giữ mặc định), không thay đổi bất kỳ rule `LOCKED` nào của `H1/H4 V1.1`, `M15 TL2` hay `M30 TLV1`.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Unit test `Sweep_Liquidity_v1` + `ENG-13` + cấu trúc dự án + nhân quả | `pytest tests/test_sweep_liquidity_v1.py tests/test_notify_safety.py tests/test_project_structure.py tests/test_sweep_v4_causality.py tests/test_liquidity_sweep_lab.py tests/test_liquidity_sweep_h4_h1.py` | 0 | **PASS**: 236 passed |
| Lint & Format | `ruff check` & `ruff format --check` trên `strategy/sweep_v1`, `runtime/sweep_v1_live.py`, `scripts/bot_sweep_liquidity_v1.py`, `tests/test_sweep_liquidity_v1.py` | 0 | **PASS** (0 lỗi) |
| Kiểm tra offline bot & mẫu tin Telegram | `python scripts/bot_sweep_liquidity_v1.py --check-only` | 0 | **PASS** (`SLV1-1.0`, hash `c25e001819527b1d`, 10 mã Top Coin, mẫu icon `#BTCUSDT \| H4`) |
| Backtest parity bằng engine production (5 năm `2022-01 → 2026-12`, 10 Top Coin, làm tròn tick `RISK-016`, phí taker `0,05%/chiều` + `1 tick`) | `python scripts/bot_sweep_liquidity_v1.py --backtest` | 0 | **985 lệnh**, WR `24,3%`, PF **`1,28`**, Net **`+210,4R`**, Lãi TB `+0,214R (t=+3,12)` / `+0,97% (t=+3,35)`, DD `49,0R`, `3,84` lệnh/tuần, **`10/10` mã dương** |

Chưa kiểm chứng: chạy live thực tế `--once` / `--send` với Binance + Telegram thật; 2 test cũ của `tests/test_m15_strategy.py` đang lệch với thay đổi mẫu tin icon `formatter.py` có sẵn từ phiên trước (chưa động vào). Không kết luận lợi nhuận tương lai (`GEN-05`).

---

## 2026-12-08 (Vòng 4) – Hệ thống Liquidity Sweep V4 (Quét 10 ngày `H4` + Cụm Reclaim + SL trần `5%` + `Vol MA20` + Time/Step Exit) & Kiểm chứng mù `Blind-10`

Môi trường: Windows 11, `.venv`. Dữ liệu tĩnh `1h` từ `data.binance.vision` (`09/2021–11/2026`, 0 gọi REST API Binance), phí taker `0,05%/chiều` + `1 tick`, không sửa code/rule `LOCKED`. Chi tiết: [LIQUIDITY_SWEEP_RESEARCH.md](LIQUIDITY_SWEEP_RESEARCH.md) §8.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Unit test chống look-ahead V4 | `pytest tests/test_sweep_v4_causality.py` | 0 | **PASS**: 1 passed |
| Lint & Format | `ruff check scripts/32_sweep_v4_blind_verify.py tests/test_sweep_v4_causality.py` / `ruff format --check` | 0 | **PASS** |
| Kiểm chứng 5 năm `Dev-10` (mở khóa `2026 H2`) + `Blind-10` + Replay `M1` | `python scripts/32_sweep_v4_blind_verify.py` | 0 | Báo cáo: `artifacts/reports/backtest/liquidity_sweep_v4_blind10_2022_2026.json` |

Kết quả 5 năm (`2022–2026`):
- **`Dev-10` (Top-10 thanh khoản lớn, gồm holdout `2026 H2`):**
  - `SWEEP_H4_N60_TIME30`: `1 142` lệnh, WR `37,5%`, R:R `1:2,21`, PF **`1,32`**, Net **`+216,4R`**, Lãi TB **`+0,78%` (`t = +3,65`)** / **`+0,189R` (`t = +3,36`)**, DD `41,1R`, **`9/10` mã dương**, Holdout `2026 H2`: **`+28,8R`**.
  - `SWEEP_H4_N60_V12_STEP48`: `990` lệnh, WR `42,9%`, R:R `1:1,67`, PF **`1,25`**, Net **`+138,5R`**, Lãi TB **`+0,51%` (`t = +2,39`)**, DD `41,5R`, **`8/10` mã dương**, **dương cả `6/6` giai đoạn** (Holdout `2026 H2`: `+1,8R`).
- **Replay `M1` (`Core-5`, 2025–2026):** Trùng khớp **100%** với mô phỏng `H4` ở cả 2 hệ thống (`TIME30: +26,2R`, `STEP48: +35,1R`).
- **`Blind-10` (10 Altcoin cũ/vốn hóa thấp chưa từng chạy: `DYDX, EGLD, FLOW, GALA, ICP, KAVA, RUNE, SNX, SUSHI, THETA`):**
  - `SWEEP_H4_N60_TIME30`: `1 343` lệnh, PF `1,01`, Net `+5,0R` (`t = +0,08`), DD `119,6R`, `4/10` mã dương — trong đó **chiều `SHORT` (lọc `< EMA200`) lãi `+24,8R` (WR `35,0%`)**, còn **chiều `LONG` (không lọc xu hướng) lỗ `-19,8R`** trên các đồng giảm mạnh về đáy mới trong 2024–2026.
  - `SWEEP_H4_N60_V12_STEP48`: `1 024` lệnh, PF `0,98`, Net `-10,0R` (`t = -0,21`), DD `76,2R`, `5/10` mã dương.

Chưa kiểm chứng: lọc chiều `LONG` theo sức khỏe xu hướng / vốn hóa cho nhóm Altcoin vốn hóa nhỏ. Không kết luận lợi nhuận thương mại (`GEN-05`, `BT-008`).

---

## 2026-12-08 (Vòng 3) – Kiểm chứng 4 năm (`2023–2026`) trên 10 mã chưa từng chạy (`Unseen-10`) cho 2 ứng viên đề xuất

Môi trường: Windows 11, `.venv`. Dữ liệu tĩnh `1h` từ `data.binance.vision` (`09/2022–11/2026`, 0 gọi REST API Binance), phí taker `0.05%/chiều` + `1 tick`, giữ nguyên 100% tham số, không sửa code/rule `LOCKED`. 10 mã mới: `ADA, AVAX, DOGE, LINK, LTC, ATOM, FIL, NEAR, XLM, GRT`.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Backtest 4 năm 10 mã mới | `python scripts/28_liquidity_sweep_4y_unseen10.py` | 0 | Báo cáo: `artifacts/reports/backtest/liquidity_sweep_4y_unseen10_2023_2026.json` |
| Lint & Format | `ruff check scripts/28_liquidity_sweep_4y_unseen10.py`, `ruff format --check` | 0 | **PASS** |

- **`H4H1_B1_MKT_4R_leg25_vol` (LOẠI):** `749` lệnh, WR `18.6%`, R:R `1:4.00`, PF `0.91`, Net `-54.0R`, Lãi TB `-0.20%` (`t = -0.53`) / `-0.072R` (`t = -1.01`), TB `3.67` lệnh/tuần, Max DD `87.0R`, `3/10` mã dương (âm cả 5/5 giai đoạn `2023..2026 H2`).
- **`H4_B3_CLS_4R_leg25` (Dương nhẹ, chưa đạt ngưỡng thống kê mạnh):** `988` lệnh, WR `21.5%`, R:R `1:4.00`, PF `1.09`, Net `+72.0R`, Lãi TB `+0.38%` (`t = +0.90`) / `+0.073R` (`t = +1.12`), TB `4.84` lệnh/tuần, Max DD `77.0R`, `6/10` mã dương (dương 4/5 giai đoạn: `2023 +19R`, `2024 +4R`, `2025 +33R`, `2026 H1 -29R`, `2026 H2 +45R`).

Chưa kiểm chứng: replay M1 trên 10 mã mới; `t-stat` của cả hai ứng viên trên mẫu 4 năm chưa đạt ngưỡng ý nghĩa thống kê `t >= 2.0` (`GEN-05`, `BT-008`).

---

## 2026-12-08 (Vòng 2) – Kiểm định chuyên sâu Liquidity Sweep 2 khung `H4` & `H4 -> H1` trên 18 mã (36 mã-năm) + Replay `M1`

Môi trường: Windows 11, `.venv`. Offline 100% trên kho `data.binance.vision` (0 gọi API Binance, không chạy bot, không đổi code/rule `LOCKED`). Chi tiết: [LIQUIDITY_SWEEP_RESEARCH.md](LIQUIDITY_SWEEP_RESEARCH.md) §6.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Unit test nhân quả & M1 replay | `pytest tests/test_liquidity_sweep_lab.py tests/test_liquidity_sweep_h4_h1.py` | 0 | **PASS**: 5 passed |
| Lint & Format | `ruff check scripts/27_liquidity_sweep_h4_h1_deep.py tests/test_liquidity_sweep_h4_h1.py` / `ruff format --check` | 0 | **PASS** |
| Backtest 18 mã (`Core-5` + `Holdout-7` + `Unseen-6`) + Replay `M1` (`Core-5`) | `python scripts/27_liquidity_sweep_h4_h1_deep.py` | 0 | Báo cáo: `artifacts/reports/backtest/liquidity_sweep_h4_h1_deep_18syms.json` |

Kết quả chính (phí taker `0.05%/chiều` + `1 tick`, `01/2025 → 12/2026`, `Unseen-6` = `ALGO, COMP, CRV, SAND, UNI, VET`):
- **Replay `M1` trên `Core-5` khớp 100%** với mô phỏng nến `H4`/`H1` ở mọi biến thể thắng (không có lợi nhuận ảo intrabar).
- **Biến thể bền nhất (dương trên CẢ 3 tập độc lập `Core-5`, `Holdout-7`, `Unseen-6`):** `H4H1_B1_MKT_4R_leg25_vol` (`Core-5`: 165 lệnh, PF `1.08`, `+10R`, DD `26R`; `Holdout-7`: 221 lệnh, PF `1.14`, `+24R`, DD `27R`; `Unseen-6`: 182 lệnh, PF `1.06`, `+8R`, DD `38R` → **Tổng 18 mã: 568 lệnh, `+42.0R`, `11/18` mã dương**).
- **Biến thể mạnh nhất trên nhóm coin thanh khoản cao (`Core-5` + `Holdout-7`):** `H4_B3_CLS_4R_leg25` (`Core-5`: PF `1.24`, `+44R`, `4/5`+; `Holdout-7`: PF `1.10`, `+29R`, `5/7`+; `Unseen-6`: `-11R` → **Tổng 18 mã: 903 lệnh, `+62.0R`, `12/18` mã dương**) và `H4_B2_OB_4R_leg25` (`Core-5` M1 replay: PF `1.27`, `+37R`, Max DD `18R`, dương cả 2025 `+14R` & 2026 `+23R`; `Holdout-7`: `+19R`, DD `26R`; `Unseen-6`: `-28R`).
- **Loại bỏ:** Treo Limit thẳng tại POI không đợi xác nhận (`H4_B4_POI_4R_base`: `-174R` trên 18 mã); TP động `Fibo -0.27` (kém hơn cố định `net 4R`); lọc Dow H4 cứng (`dow_align=True`: giảm mạnh tần suất và âm trên `Holdout-7` / `Unseen-6`).

Chưa kiểm chứng: dữ liệu trước 2025, chạy paper-run live qua WebSocket trên nhiều mã. Không kết luận lợi nhuận thương mại (`GEN-05`, `BT-008`).

---

## 2026-12-08 – Nghiên cứu hướng mới: Liquidity Sweep (So sánh song song Hướng A vs Hướng B trên M15, H1, H4)

Môi trường: Windows 11, `.venv`. Nghiên cứu offline trên kho lưu trữ cục bộ `data.binance.vision` (0 gọi API Binance, không chạy bot, không gửi Telegram, không đổi bất kỳ rule `LOCKED` hay code production nào). Chi tiết phương pháp và hồ sơ 13 ảnh gốc: [LIQUIDITY_SWEEP_RESEARCH.md](LIQUIDITY_SWEEP_RESEARCH.md).

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Unit test nhân quả (không look-ahead) & R:R net | `pytest tests/test_liquidity_sweep_lab.py` | 0 | **PASS**: 3 passed |
| Lint & Format | `ruff check scripts/26_liquidity_sweep_lab.py tests/test_liquidity_sweep_lab.py` / `ruff format --check` | 0 | **PASS** |
| Backtest 5 mã chính (`Core-5`, 2025–2026) | `python scripts/26_liquidity_sweep_lab.py` | 0 | Báo cáo: `artifacts/reports/backtest/liquidity_sweep_m15_h1_h4_2025_2026.json` |
| Kiểm chứng ngoài mẫu 7 mã mới (`Holdout-7`, 2025–2026, giữ nguyên tham số) | `python scripts/26_liquidity_sweep_lab.py --symbols AAVEUSDT,CHZUSDT,DOTUSDT,ETCUSDT,INJUSDT,MANAUSDT,TRXUSDT --out artifacts/reports/backtest/liquidity_sweep_holdout7_2025_2026.json` | 0 | Báo cáo: `artifacts/reports/backtest/liquidity_sweep_holdout7_2025_2026.json` |

Tóm tắt thực nghiệm 24 mã-năm (`Core-5`: BTC, ETH, SOL, XRP, BNB + `Holdout-7`: AAVE, CHZ, DOT, ETC, INJ, MANA, TRX; phí taker `0.05%/chiều` + `1 tick` trượt giá):
- **Xác nhận giả thuyết Cụm nến vs 1 nến (Ảnh 11):** Biến thể 1 nến rút chân (`A1`) âm trên mọi khung ở cả 2 tập (`H4 RR4`: `-21R` trên `Core-5`, `-34R` trên `Holdout-7`). Đổi sang Cụm nến Reclaim (`A2`) cải thiện đồng loạt, trên `H4 RR4` đạt tổng `+41R` (`7/12` mã dương).
- **Khung `M15` (đơn khung `M15`, `H1->M15`, `H4->M15`) và `H1` đơn khung:** Âm sau phí trên tập 12 mã ở mọi biến thể.
- **Khung `H4` và đa khung `H4 -> H1` (Hướng B: Quét Inducement vào vùng OB/Fibo `0.50–0.85` + xác nhận, `RR 1:3 – 1:4`) dương trên CẢ `Core-5` lẫn `Holdout-7`:**
  - `B1_mkt_H4->H1_RR4` (POI H4 + CHoCH H1 vào Market): `Core-5` `+7.0R` (PF `1.02`, 453 lệnh) + `Holdout-7` `+59.0R` (PF `1.12`, 646 lệnh, dương cả 2025 `+51R` và 2026 `+8R`) → **Tổng 12 mã: `1 099` lệnh, `+66.0R`**.
  - `B3_cls_H4_RR4` (POI H4 + Cụm Reclaim H4 vào Market): `Core-5` `+38.0R` (PF `1.20`, `4/5` mã+) + `Holdout-7` `+13.0R` (PF `1.05`, `4/7` mã+) → **Tổng 12 mã: `604` lệnh, `+51.0R`, `8/12` mã dương**.
  - `B2_ob_H4_RR4` (POI H4 + Limit OB bóp SL trên H4): `Core-5` `+27.0R` (PF `1.19`, Max DD `17R`, `4/5` mã+, dương cả 2025 và 2026) + `Holdout-7` `+20.0R` (PF `1.09`, Max DD `29R`, `4/7` mã+) → **Tổng 12 mã: `458` lệnh, `+47.0R`, `8/12` mã dương**.

Chưa kiểm chứng: replay khớp lệnh mức M1 cho biến thể Limit `B2_ob_H4`, phí maker cho lệnh Limit, mục tiêu TP động theo vùng thanh khoản đối diện / `Fibo -0.27` thay vì R:R cố định, và các giai đoạn thị trường trước năm 2025. Không kết luận lợi nhuận thương mại (`GEN-05`, `BT-008`).

---

## 2026-12-07 – Khóa cấm IP dùng chung, chạy thử 10 mã M30, bật Telegram – Prompt 41

Môi trường: Windows 11, `.venv`, mạng 4G. REST Binance không bị cấm (`/fapi/v1/time` HTTP 200, weight cả IP 2).

| Lệnh | Kết quả |
|---|---|
| `pytest` (toàn bộ, sau khóa IP) | **PASS**: 2 773 passed, 6 skipped (MT5) |
| `pytest` Risk / TLV1 / TL2 / Signal / cấu trúc (sau sửa TP âm) | PASS: 321 |
| `ruff check .`, `ruff format --check .` | PASS |
| `25_binance_stream_probe.py --measure 120/60`, 10 mã | 3 560 tin bookTicker/s, 22 tin kline/s, live sau 1,3 s, 10/10 có giá, 0 tin lỗi; 1 lần rớt 4G, tự nối lại sau 5 s |
| `12_paper_run.py --provision-m30 2026-11-01T00:00Z --symbols-file data/runtime/m30/top10.txt` | 10/10 manifest (1 732 nến, không gap), **141 weight** |
| `12_paper_run.py --timeframe M30 --symbols-file top10.txt --max-cycles 30` (không gửi) | 300/300 chu kỳ OK, qua mốc đóng nến 02:30Z; REST 133 weight lúc khởi động rồi 0 (nến đóng đến từ stream, không vá REST); 0 lần 429/418; 0 rớt stream; 1 chạm NEARUSDT → REJECTED `dow_not_aligned`, `volatility_below_median` |
| `24_trendline_v1_backtest.py` 2025-01-05 → 2026-12-05 | DOGEUSDT 306 lệnh, WR 20,3 %, PF 1,02, +4,1R, DD 52R; ZECUSDT 391 lệnh, WR 21,5 %, PF 1,10, +29,1R, DD 78R (sau sửa TP âm) |

Lỗi phát hiện và đã sửa: backtest ZECUSDT tạo plan VALID với **TP âm (−14,4)** (SELL, stop 2,5 ATR khi ATR lớn so với giá → net 4R dưới 0). Nay Risk Trendline V1 loại `tp_not_positive` (regression `tests/test_trendline_v1.py`, test fail khi bỏ bản sửa).

Chưa kiểm chứng: backtest HYPEUSDT (kho thiếu tháng đầu, 404), 1000PEPEUSDT, NEARUSDT (bị dừng giữa chừng); khóa IP trên Binance thật (chưa gặp 429/418); nối lại sau 24 h.

---

## 2026-12-07 – DEC-OPS-004: WebSocket cho chế độ M30, thử tải 200 mã

Môi trường: Windows 11, `.venv`, mạng 4G. REST Binance của IP đang bị 418 (tới khoảng 19:51 / 20:01Z), WebSocket vẫn kết nối được.

| Lệnh | Kết quả |
|---|---|
| `pytest` (toàn bộ) | **PASS**: 2 766 passed, 6 skipped |
| `pytest tests/test_binance_stream.py` | PASS: 33 test (parse, hub với WebSocket giả, cache / vá REST, điều tiết weight, exchangeInfo TTL, file mã) |
| `ruff check .`, `ruff format --check .` | PASS |
| `25_binance_stream_probe.py --top 200` | 200 mã USDT perpetual, nhỏ nhất 4,8 M USDT/24h |
| `25_binance_stream_probe.py --measure 180` (trước tối ưu) | 4 809 tin bookTicker/s, 100 tin kline/s, CPU 35 %, 1 lần rớt mạng, tự nối lại sau 10 s |
| `--measure 90` (sau tối ưu, lưu tin thô) | 5 302 / 102 tin/s, **CPU 13,8 %**, 200/200 có giá, 0 tin lỗi, 0 rớt kết nối |
| `!bookTicker` (stream gộp, 30 s) | 114 tin/s, 777 mã, mỗi mã cập nhật khoảng 5 s một lần (p90 8 s, max 23 s), vượt giới hạn tuổi giá 15 s nên không dùng |
| `analyze_tlv1` BTCUSDT | 0,14 s / lần với 1 728 nến (36 ngày), 0,54 s với 4 320 nến (90 ngày) |

Chưa kiểm chứng: chạy bot M30 thật bằng stream (cần REST để tải lịch sử, IP đang bị 418); nối lại sau 24 h; tải CPU lúc 200 mã cùng phân tích khi nến đóng; Trendline V1 trên các mã ngoài 5 mã đã backtest.

---

## 2026-12-06 – DEC-STRAT-008: Trendline V1 vào bot (chế độ M30, chưa chạy)

Môi trường: Windows 11, `.venv`. Không chạy bot, không provision, không gửi Telegram, không gọi API Binance.

- **Test:**
  - `pytest` toàn bộ PASS, chạy 2 lượt (`-x` dừng ở một test dashboard cũ liệt kê `["H1", "M15"]`; đã sửa thành có M30, rồi chạy lại từ đó): 1 064 + 1 671 passed, 6 skipped (MT5).
  - Mới: `tests/test_trendline_v1.py` 32 test. Gồm: cấu hình đóng băng, H1 từ M30 đã đóng, lọc H1 / biến động, SL 2,5 ATR, TP net 4R, không luật cản, phí null, spread > 0,15 ATR, Signal M30, chu kỳ paper, fetcher chỉ đọc M30, dashboard M30.
  - `ruff check`, `ruff format --check` PASS.
- **Backtest bằng code production** (`scripts/24_trendline_v1_backtest.py`):
  - data.binance.vision 30m, khởi động từ 2024-12-02, giao dịch 2025-01-05 → 2026-12-05;
  - phí 0,05 %/chiều + 1 tick; mô hình nến đóng;
  - Risk `TlV1RiskEngine` → Signal → BT-001…008.

| Mã | 2025: lệnh / WR / PF / net | 2026: lệnh / WR / PF / net | Cả kỳ |
|---|---|---|---|
| BTCUSDT | 155 / 25,8 % / 1,39 / +45R | 157 / 31,8 % / 1,87 / +93R | 312 lệnh, WR 28,9 %, PF 1,62, +138R, DD 50R |
| ETHUSDT | 175 / 25,1 % / 1,34 / +45R | 156 / 23,7 % / 1,24 / +29R | 331 lệnh, WR 24,5 %, PF 1,30, +74R, DD 41R |

Trùng hoàn toàn với lab (DEC-STRAT-007 §2), tức code của bot tái tạo đúng Trendline V1. Báo cáo: `artifacts/reports/backtest/trendline_v1_production_20250105_20261205.json`.

- `12_paper_run.py --timeframe M30 --check-only` (offline): đọc được ledger 2 mã; báo thiếu manifest M30 (chưa provision) và `telegram.enabled false`. Chế độ M15 `--check-only` không đổi.

## 2026-12-06 – Backtest TL2 M15 production (DEC-STRAT-006), 1 năm, 5 mã

Môi trường: Windows 11, `.venv`. Không chạy bot, không gửi Telegram, không gọi API Binance.
- Dữ liệu: archive M15 của data.binance.vision, 05/12/2025 → 05/12/2026.
- Pipeline production `run_tl_backtest` (giống `scripts/15_backtest.py`), qua `scripts/23_m15_tl2_multi_backtest.py --symbol <mã>`, chạy song song 5 tiến trình, khoảng 5 phút/mã.
- Spec: BTCUSDT dùng manifest của paper run. Các mã khác dùng tick / lot size công khai của hợp đồng Binance, chỉ giữ trong bộ nhớ, ghi `spec_source: assumed`; không ghi gì vào `data/paper`.

| Mã | Lần chạm | Lệnh | WR | PF | Exp | Net R | Max DD |
|---|---|---|---|---|---|---|---|
| BTCUSDT | 1 071 | 127 | 29,1 % | 0,90 | −0,07 | −8,9 | 21,3 |
| ETHUSDT | 1 106 | 79 | 26,6 % | 0,81 | −0,14 | −11,1 | 25,5 |
| SOLUSDT | 1 153 | 100 | 40,0 % | 1,40 | +0,24 | +23,8 | 15,0 |
| XRPUSDT | 1 168 | 124 | 25,0 % | 0,70 | −0,23 | −28,1 | 34,2 |
| BNBUSDT | 1 092 | 112 | 25,9 % | 0,71 | −0,21 | −24,1 | 28,1 |
| **Tổng** | 5 590 | **542** | **29,2 %** | | | **−48,4** | |

BTCUSDT trùng kết quả đã ghi ở DEC-STRAT-006 (127 lệnh, WR 29,1 %, −8,9R), tức pipeline không đổi. WR hòa vốn ở R:R net 2 là khoảng 33 %; chỉ SOL dương. Báo cáo: `artifacts/reports/backtest/<mã>_m15_tl2_multi_20251205_20261205.json`.

---

## 2026-12-06 – Nghiên cứu: Trendline V1 – M1 Execution Replay (V1 không đổi)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gửi Telegram, không gọi REST API.
- Dữ liệu: archive data.binance.vision M15 (gộp thành M30) và M1 của 5 mã, 05/01/2025 → 05/12/2026, chạy liên tục như lab.
- Kiểm tra M1 cả 5 mã: 1 006 560 / 1 006 560 nến; 0 thiếu, 0 trùng, 0 OHLC lỗi, 0 lệch lưới, 0 sai thứ tự. High/low của M15 lệch với M1 gộp ở 0–3 nến, của M30 ở 0–2 nến.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test replay | `pytest tests/test_trendline_v1_m1_replay.py` | 0 | 13 passed |
| Replay | `python scripts/22_trendline_v1_m1_replay.py` | 0 | khoảng 10 s/mã. Báo cáo: `artifacts/reports/backtest/trendline_v1_m1_replay_20250105_20261205.json` |
| V1 gốc không đổi | mô hình (a) so với báo cáo lab | — | trùng từng con số (BTC 155 / 25,8 % / +45R và 157 / 31,8 % / +93R …). Script kiểm tra mỗi plan khớp SL/TP với lab, và số đường của engine M1 bằng engine M30 |
| Lint | `ruff check`, `ruff format --check` | 0 | PASS |

Ba mô hình chạy trên cùng dữ liệu:
- (a) V1 gốc: chạm M30, thoát M30;
- (b) chạm M30, thoát M1;
- (c) chạm M1 (đường nội suy theo phút, lần chạm M1 tiêu thụ lượt arming của M30), thoát M1.

| Mã | Năm | M30: chạm / lệnh / WR / PF / net | M1: chạm / lệnh / WR / PF / net |
|---|---|---|---|
| BTCUSDT | 2025 | 458 / 155 / 25,8 % / 1,39 / +45R | 475 / 159 / 25,8 % / 1,39 / +46R |
| BTCUSDT | 2026 | 501 / 157 / 31,8 % / 1,87 / +93R | 531 / 172 / 33,7 % / 2,04 / +118R |
| ETHUSDT | 2025 | 480 / 175 / 25,1 % / 1,34 / +45R | 504 / 186 / 26,3 % / 1,43 / +59R |
| ETHUSDT | 2026 | 559 / 156 / 23,7 % / 1,24 / +29R | 582 / 159 / 23,9 % / 1,26 / +31R |
| SOLUSDT | 2025 | 512 / 142 / 16,2 % / 0,77 / −27R | 534 / 150 / 16,0 % / 0,76 / −30R |
| SOLUSDT | 2026 | 589 / 138 / 31,9 % / 1,87 / +82R | 606 / 140 / 32,9 % / 1,96 / +90R |
| XRPUSDT | 2025 | 525 / 170 / 19,4 % / 0,96 / −5R | 551 / 178 / 19,1 % / 0,94 / −8R |
| XRPUSDT | 2026 | 584 / 174 / 32,8 % / 1,95 / +111R | 611 / 183 / 31,7 % / 1,86 / +107R |
| BNBUSDT | 2025 | 544 / 176 / 27,8 % / 1,54 / +69R | 569 / 181 / 27,6 % / 1,53 / +69R |
| BNBUSDT | 2026 | 521 / 163 / 19,6 % / 0,98 / −3R | 545 / 172 / 19,2 % / 0,95 / −7R |
| **Tổng 10 mã-năm** | | **5 273 / 1 606 / 25,5 % / +439R (+0,273R/lệnh)** | **5 508 / 1 680 / 25,7 % / +475R (+0,283R/lệnh)** |

Mô hình (b) cho kết quả trùng (a) ở cả 1 606 lệnh: 0 lệnh đổi kết quả.
- Lý do: giá luôn tới dải từ phía arming, nên SL không thể xảy ra trước lần chạm.
- SL và TP cùng nằm trong một nến M30 sẽ cần biên độ khoảng 12,5 ATR.

So (c) với (b):
- (c) có thêm 74 lệnh (+4,6 %), cộng thêm +36R; các lệnh có ở cả hai bản gần như cùng kết quả (9 lệnh đổi thắng/thua).
- Lần chạm M1 sớm hơn một nến M30 ở khoảng 13 % số setup chung.
- Giá vào xấu hơn trung vị 0,003–0,005R.
- Lý do có thêm lần chạm: đường bull dốc lên. Mô hình M30 dùng giá đường ở đầu nến, còn M1 dùng giá của từng phút, cao hơn về cuối nến.

Tiêu chí chốt trước: tổng PF > 1, expectancy > 0, BTC dương cả hai năm. M1 đạt cả ba (PF khoảng 1,38, +0,283R/lệnh, BTC +46R / +118R).

Giới hạn:
- M1 là OHLC giao dịch, không phải quote Ask/Bid; không có spread.
- Một râu vài giây vẫn được tính là chạm, trong khi bot hỏi quote mỗi 30 s.
- Khớp ở mép dải (bất lợi). Phí vẫn theo công thức của lab.

---

## 2026-12-06 – Nghiên cứu: chạm EMA 34 / EMA 55 theo Dow trên M15 (ý tưởng của chủ dự án, không đổi production)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gửi Telegram. Dữ liệu là archive data.binance.vision của 5 mã, 05/12/2024 → 05/12/2026.

Luật đã test:
- EMA đóng vai trò đường trendline của TL2, còn lại là mô hình lab 18.
- Dow TL2: chỉ BUY khi Dow UP, chỉ SELL khi Dow DOWN.
- Arming/reset như TL2: thân nến nằm hẳn ngoài dải max(0,10 × ATR, 2 tick) quanh EMA của nến trước; lần chạm dải tiếp theo là một lệnh.
- Fill ở giá xấu nhất của dải. SL = swing gần nhất + buffer (tối đa 4 ATR), hoặc SL 2,5 ATR. TP theo net RR.
- Phí taker 0,05 %/chiều + 1 tick.

Lệnh: `python scripts/21_m15_ema_dow_backtest.py` (exit 0).

Tổng 5 mã × 2 năm:

| Biến thể | Lệnh | WR | Net R | R/lệnh |
|---|---|---|---|---|
| EMA 34, SL swing, RR 1:2 | 24 964 | 26,9 % | −4 822 | −0,19 |
| EMA 34, SL swing, RR 1:4 | 24 964 | 16,4 % | −4 454 | −0,18 |
| EMA 34, SL 2,5 ATR, RR 1:2 | 27 566 | 29,9 % | −2 843 | −0,10 |
| EMA 34, SL 2,5 ATR, RR 1:4 | 27 566 | 17,9 % | −2 836 | −0,10 |
| EMA 55, SL swing, RR 1:2 | 19 307 | 26,0 % | −4 229 | −0,22 |
| EMA 55, SL swing, RR 1:4 | 19 307 | 16,2 % | −3 682 | −0,19 |
| EMA 55, SL 2,5 ATR, RR 1:2 | 21 164 | 29,0 % | −2 750 | −0,13 |
| EMA 55, SL 2,5 ATR, RR 1:4 | 21 164 | 17,8 % | −2 309 | −0,11 |

BTCUSDT, SL swing (năm 12/24–12/25 → năm 12/25–12/26):

| Biến thể | Năm 1: lệnh / WR / PF / net | Năm 2: lệnh / WR / PF / net |
|---|---|---|
| EMA 34, RR 1:2 | 2 419 / 23,6 % / 0,62 / −703R | 2 466 / 26,6 % / 0,72 / −498R |
| EMA 55, RR 1:2 | 1 928 / 23,3 % / 0,61 / −581R | 1 903 / 26,2 % / 0,71 / −406R |
| EMA 34, RR 1:4 | 2 419 / 15,3 % / 0,72 / −569R | 2 466 / 15,7 % / 0,74 / −531R |
| EMA 55, RR 1:4 | 1 928 / 14,3 % / 0,67 / −548R | 1 903 / 16,0 % / 0,76 / −378R |

Khoảng 150–210 lệnh/tháng mỗi mã; chuỗi thua dài 33–117 lệnh. Mọi mã, mọi năm, mọi biến thể đều âm.

Kết luận: không có edge. Báo cáo: `artifacts/reports/backtest/m15_ema_dow_20241205_20261205.json`.

---

## 2026-12-06 – Nghiên cứu: RANGE_RETEST với RR 1:4 (chủ dự án yêu cầu, 1 năm)

Luật RANGE_RETEST giữ nguyên, chỉ đổi TP thành entry ± 4 × rủi ro. Cùng mô hình M1, cùng phí; dữ liệu là archive data.binance.vision.

Lệnh: `python scripts/20_range_retest_backtest.py --rr 4 --start 2025-12-05 --end 2026-12-05` (exit 0). Test: 29 passed.

| Mã | Lệnh | Lệnh/tháng | WR | PF | Exp | Net R | Trước phí | Max DD | Chuỗi thua dài nhất |
|---|---|---|---|---|---|---|---|---|---|
| BTCUSDT | 526 | 40,5 | 20,0 % | 0,77 | −0,22 | −117,9 | −1 | 137 | 23 |
| ETHUSDT | 610 | 46,9 | 19,7 % | 0,80 | −0,19 | −112,7 | −10 | 156 | 26 |
| SOLUSDT | 606 | 46,6 | 19,1 % | 0,78 | −0,21 | −127,6 | −26 | 138 | 19 |
| XRPUSDT | 581 | 44,7 | 19,6 % | 0,79 | −0,19 | −112,9 | −11 | 126 | 21 |
| BNBUSDT | 494 | 38,0 | 20,2 % | 0,79 | −0,21 | −102,7 | +6 | 103 | 32 |

Tổng: 2 817 lệnh, WR 19,7 %, −574R (−0,20R/lệnh). Trước phí −42R, tức đúng mức hòa vốn (WR hòa vốn ở 1:4 là 20 %).

BUY âm ở cả 5 mã, WR 16,6–19,7 %. SELL WR 18,5–22,6 %, nhưng sau phí vẫn âm. Các biến thể range chồng / hết hạn 4 giờ / hết hạn 24 giờ cho WR 19,4–19,8 %, đều âm.

Kết luận: không có edge; đổi RR từ 1:2 sang 1:4 không thay đổi kết quả. Báo cáo: `artifacts/reports/backtest/range_retest_20251205_20261205_rr4.json`.

---

## 2026-12-06 – Nghiên cứu: backtest chiến lược RANGE_RETEST (spec của chủ dự án, chưa tích hợp bot)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gửi Telegram, không gọi API Binance.
- Dữ liệu từ data.binance.vision: archive M15 và M1 của 5 mã, 05/12/2024 → 05/12/2026. M1 tải thêm 28 file mỗi mã.
- Kiểm tra dữ liệu: không thiếu nến M1. High/low của M15 lệch với M1 gộp ở 0–3 nến trên mỗi mã.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test luật | `pytest tests/test_range_retest_backtest.py` | 0 | 29 passed |
| Backtest | `python scripts/20_range_retest_backtest.py` | 0 | 5 mã × 2 năm, khoảng 20 s/mã. Báo cáo: `artifacts/reports/backtest/range_retest_20241205_20261205.json` |
| Lint | `ruff check`, `ruff format --check` | 0 | PASS |

Các test kiểm tra:
- biên lấy theo thân nến, không theo râu; lọc range ≤ 2 ATR; 16 nến phải liên tiếp;
- nến breakout không thuộc range; đóng cửa đúng bằng biên không phải breakout;
- không look-ahead và không repaint (kết quả trên mọi tiền tố dữ liệu không đổi); id setup không trùng;
- BUY và SELL riêng;
- chạm biên realtime trên M1: chạm đúng biên, gap xuyên biên, bỏ qua lần chạm nằm trong nến breakout;
- mỗi breakout chỉ một tín hiệu;
- thoát lệnh: SL và TP cùng nến M1 thì tính SL; không TP trên nến kích hoạt; nến mở vượt SL hoặc TP; công thức phí.

Mô hình khớp:
- entry = biên, hoặc giá mở của nến M1 nếu nến mở đã vượt biên;
- SL = râu thấp nhất (BUY) / cao nhất (SELL) của 16 nến range; TP = entry ± 2 × rủi ro;
- phí theo `configs/strategy.yaml` `risk`: 0,05 %/chiều + 1 tick/chiều;
- R net tính sau phí; không mô phỏng spread và chu kỳ quote 30 s của bot.

Kết quả bản chính (5 mã × 2 năm):

| Mã | Năm | Lệnh | Lệnh/tháng | WR | PF | Exp | Net R | Max DD | Chuỗi thua dài nhất |
|---|---|---|---|---|---|---|---|---|---|
| BTCUSDT | 12/24–12/25 | 467 | 35,9 | 29,6 % | 0,63 | −0,31 | −146,6 | 161 | 19 |
| BTCUSDT | 12/25–12/26 | 526 | 40,5 | 33,1 % | 0,72 | −0,23 | −120,9 | 139 | 14 |
| ETHUSDT | 12/24–12/25 | 611 | 47,0 | 33,6 % | 0,84 | −0,12 | −71,1 | 75 | 10 |
| ETHUSDT | 12/25–12/26 | 611 | 47,0 | 30,4 % | 0,69 | −0,26 | −155,8 | 174 | 17 |
| SOLUSDT | 12/24–12/25 | 528 | 40,6 | 33,1 % | 0,85 | −0,11 | −58,6 | 70 | 13 |
| SOLUSDT | 12/25–12/26 | 607 | 46,7 | 32,5 % | 0,75 | −0,19 | −117,6 | 118 | 19 |
| XRPUSDT | 12/24–12/25 | 555 | 42,7 | 29,7 % | 0,72 | −0,22 | −122,9 | 123 | 15 |
| XRPUSDT | 12/25–12/26 | 582 | 44,8 | 31,6 % | 0,72 | −0,23 | −132,1 | 133 | 11 |
| BNBUSDT | 12/24–12/25 | 477 | 36,7 | 30,6 % | 0,69 | −0,25 | −119,3 | 126 | 13 |
| BNBUSDT | 12/25–12/26 | 498 | 38,3 | 32,1 % | 0,69 | −0,26 | −127,6 | 128 | 17 |

Tổng: 5 462 lệnh, WR 31,7 %, −1 173R (−0,21R/lệnh). Trước phí −272R, tức khoảng hòa vốn (WR hòa vốn ở 1:2 là 33,3 %). Phí trung bình 0,14–0,21R mỗi lệnh, vì SL trung vị chỉ 0,54–0,93 % giá.

BUY và SELL đều âm ở mọi mã. Các biến thể khác cũng âm:

| Biến thể | Lệnh | WR | Net R |
|---|---|---|---|
| Cho phép range chồng lên nến breakout | 10 094 | 32,6 % | −1 841 |
| Retest hết hạn sau 4 giờ | 4 767 | 31,8 % | −1 005 |
| Retest hết hạn sau 24 giờ | 5 195 | 32,0 % | −1 070 |

Kết luận: không có edge trước phí, âm sau phí. Không tích hợp vào bot.

---

## 2026-12-06 – Nghiên cứu: entry Fibo 0,5 của sóng đẩy A-B trên M15 (ý tưởng của chủ dự án, không đổi production)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gửi Telegram. Dữ liệu là archive data.binance.vision, không gọi API.

Luật đã test:
- A → B là đáy swing rồi đỉnh swing kế tiếp trong dãy TL2 (SELL thì ngược lại).
- Khi B được xác nhận, đặt lệnh limit ở mức 0,5 của khoảng râu A → B.
- SL cách râu nến A 2 tick; TP net 4R.
- Hủy lệnh khi C hình thành, khi giá vượt B, hoặc khi Dow đổi chiều. B cao hơn (vẫn A cũ) thì đặt lại lệnh.
- Phí taker 0,05 %/chiều + 1 tick trượt giá.

Lệnh: `python scripts/19_m15_fib50_backtest.py` (exit 0, khoảng 14 s), và thêm `--end 2025-12-05` cho năm trước.

BTCUSDT, 05/12/2025 → 05/12/2026:

| Biến thể | Lệnh | Lệnh/tháng | WR | PF | Net | DD | Chuỗi thua dài nhất |
|---|---|---|---|---|---|---|---|
| Lọc Dow, RR 1:4 | 748 | 57,5 | 12,0 % | 0,55 | −298R | 318R | 35 |
| Không lọc Dow, RR 1:4 | 2 593 | 199,5 | 12,8 % | 0,59 | −933R | 943R | 54 |
| Lọc Dow, RR 1:4, entry phí maker | 748 | 57,5 | 13,4 % | 0,62 | −248R | 273R | 35 |
| Lọc Dow, RR 1:4, không phí | 748 | 57,5 | 18,0 % | 0,88 | −73R | 106R | 27 |
| Lọc Dow, RR 1:3 | 748 | 57,5 | 14,6 % | 0,51 | −312R | 330R | 31 |
| Lọc Dow, RR 1:2 | 748 | 57,5 | 21,3 % | 0,54 | −271R | 286R | 25 |

SL trung vị là 0,28 % giá, nên phí chiếm khoảng 0,36R mỗi lệnh.

Năm 12/2024 → 12/2025, lọc Dow, RR 1:4: 828 lệnh, WR 11,0 %, PF 0,49, −373R.

Kết luận:
- Âm ở mọi biến thể và cả hai năm.
- Ngay cả khi không tính phí, WR 18 % vẫn dưới mức hòa vốn 20 %, tức phương pháp này không có edge trên M15 ở dạng đơn giản.

Báo cáo: `artifacts/reports/backtest/btcusdt_m15_fib50_*.json`.

---

## 2026-12-06 – DEC-STRAT-007: lưu Trendline V1 (đổi tên, không đổi production)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gửi Telegram. Dữ liệu là archive data.binance.vision đã tải, không gọi API.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Tái lập Trendline V1 | `python scripts/18_m15_lab.py` | 0 | 5 coin × 2 năm, khoảng 15 s/mã. Số liệu trùng báo cáo trước khi đổi tên (ví dụ BTC 2025: 155 lệnh, WR 25,8 %, +45R; BTC 2026: 157 lệnh, WR 31,8 %, +93R). Báo cáo: `artifacts/reports/backtest/m15_lab_trendline_v1_20250105_20261205.json` |
| Lint | `ruff check scripts/18_m15_lab.py`, `ruff format --check` | 0 | PASS |

Chưa kiểm chứng: entry realtime, phí maker, giới hạn số lệnh mở cùng lúc, dữ liệu trước 2025 (DEC-STRAT-007 §4).

---

## 2026-12-06 – Nghiên cứu ủy quyền: mục tiêu WR ≥ 34 % ở R:R 1:4 (khung lab, không đổi production)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gửi Telegram, không gọi API Binance. Dữ liệu chỉ từ data.binance.vision: BTCUSDT có sẵn; ETH, SOL, XRP, BNB tải thêm archive 15m từ 12/2024. Chi tiết: [TEST_REPORT_M15_LAB.md](TEST_REPORT_M15_LAB.md).

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Lab khớp production | `python scripts/18_m15_lab.py --check` | 0 | 634 / 677 đường, 1 071 lần chạm, tỷ lệ Dow 23,9 / 36,6 / 39,6 %: trùng khớp `15_backtest.py` |
| Bảng ứng viên | `python scripts/18_m15_lab.py` | 0 | 5 coin × 2 năm, khoảng 10 s/mã. Báo cáo: `artifacts/reports/backtest/m15_lab_candidate_20250105_20261205.json` (từ DEC-STRAT-007: `m15_lab_trendline_v1_20250105_20261205.json`) |
| Lint | `ruff check scripts/18_m15_lab.py`, `ruff format` | 0 | PASS |

**6 vòng, khoảng 4 000 cấu hình.** Chọn trên năm 2025-12 → 2026-12, kiểm tra holdout trên năm 2025, rồi kiểm tra chéo trên 4 coin khác.

| | Lệnh | WR | Net R | Ghi chú |
|---|---|---|---|---|
| TL2 M15 gốc ở RR 1:4 (10 mã-năm) | 10 648 | 15,8 % | −2 258R | WR hòa vốn 20 % |
| Ứng viên tốt nhất ở RR 1:4 (10 mã-năm) | 1 606 | 25,5 % | +439R | khoảng 13 lệnh/tháng/mã, 7/10 mã-năm dương |
| Ứng viên, BTCUSDT 2025 | 155 | 25,8 % | +45R | PF 1,39, DD 32R |
| Ứng viên, BTCUSDT 2026 | 157 | 31,8 % | +93R | PF 1,87, DD 50R, chuỗi thua dài nhất 29 |

Ứng viên: TL2 trên nến 30m, Dow H1 cùng chiều, ATR14 ≥ trung vị 30 ngày, SL 2,5 ATR, TP net 4R.

**Mục tiêu WR ≥ 34 % không đạt** ở bất kỳ mã-năm nào; cao nhất 32,8 %. Lọc thêm chỉ đẩy WR bằng cách cắt số lệnh xuống 2–7/tháng, và không giữ được ở holdout. Biến thể đứng đầu tụt từ 39 % xuống 21 %; tương quan thứ hạng giữa 2 năm là 0,18. Vì vậy agent dừng tối ưu.

Chưa kiểm chứng: entry realtime, phí maker, giới hạn số lệnh mở cùng lúc, dữ liệu trước 2025. Production không đổi (DEC-STRAT-006). Không có kết luận về lợi nhuận (BT-008).

---

## 2026-12-06 – DEC-STRAT-006: nguyên bản TL2 (R:R 1:2), backtest 1 năm M15 BTCUSDT

Môi trường: Windows 11, `.venv`. Code y hệt `885399b`. Không chạy bot, không gửi Telegram, không gọi API Binance.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test TL / Risk / backtest / cấu trúc | `pytest tests/test_tl_live.py tests/test_tl_strategy.py tests/test_backtest_m15.py tests/test_risk_engine.py tests/test_risk_review.py tests/test_project_structure.py` | 0 | 272 passed |
| Backtest 1 năm | `python scripts/15_backtest.py --start 2025-12-05 --end 2026-12-05 --symbols BTCUSDT` | 0 | Bảng dưới. Pipeline 170 s. Báo cáo: `artifacts/reports/backtest/btcusdt_m15_tl2_20251205_20261205.json` |

Dữ liệu: BTCUSDT M15, 35 040 nến, chỉ archive data.binance.vision, phí 0,05 %/chiều, mô hình nến OHLC (không phải entry realtime).

| | Cả năm | IS (70 %) | OOS (30 %) |
|---|---|---|---|
| Lệnh | **127** (57 BUY / 70 SELL, 2,4/tuần) | 92 | 35 |
| WR | **29,1 %** (37 / 90) | 27,2 % | 34,3 % |
| PF | **0,90** | 0,85 | 1,04 |
| Kỳ vọng | −0,07R/lệnh | −0,11R | +0,03R |
| Net | −8,9R (−44,6 USDT) | −9,9R | +1,0R |
| Max DD | 21,3R (106 USDT) | 21,3R | 11,0R |

- Đường: 1 311 (634 tăng / 677 giảm). Chạm: 1 071. Risk loại 944: cản trước 2R 931, SL/TP chạm trước entry 60, SL > 4 ATR 30.
- Dow: NEUTRAL 23,9 %, UP 36,6 %, DOWN 39,6 %. Tín hiệu đều qua các tháng (3–16/tháng).
- So với 3 tháng cũ (25 lệnh, WR 32 %, PF 0,94): trên 1 năm WR 29 %, PF 0,90, gần hòa vốn nhưng vẫn âm sau phí.

Chưa kiểm chứng: entry realtime, coin khác. Không có kết luận về lợi nhuận (BT-008).

---

## 2026-12-06 – DEC-STRAT-005: cấu trúc TL2 bản đầu + luật RR mới, backtest 1 năm M15 BTCUSDT

Môi trường: Windows 11, `.venv`. Không chạy bot, không gửi Telegram, không gọi API Binance.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ test | `pytest` | 0 | **PASS – 2664 passed / 6 skipped** (MT5). Test cấu trúc khôi phục từ `885399b`; bỏ các test riêng của DEC-STRAT-003 (pullback 0,382, turn); giữ test luật TP (TL2-025…028) |
| Lint | `ruff check .` / `ruff format --check .` / `git diff --check` | 0 | PASS |
| Backtest 1 năm | `python scripts/17_m15_entry_compare.py --end 2026-12-05 --days 365` | 0 | Xem bảng dưới. 712 s (Risk dựng lại toàn bộ dãy swing ở mỗi lần đánh giá, O(n²)) |

Dữ liệu: BTCUSDT M15, 2025-12-05 → 2026-12-05 (35 040 nến), chỉ archive data.binance.vision, phí 0,05 %/chiều, mô hình nến OHLC. Hai phương pháp chỉ khác entry:
- **Trendline:** chạm đường A-C.
- **Dow 0,382:** mức = thân HH − 0,382 × (thân HH − thân Protected HL); DOWN đối xứng. Diễn giải của agent, chỉ để nghiên cứu: mỗi cặp (Protected, HH) arm một lần, khi thân nến nằm hẳn ngoài dải.

| | Trendline | Dow 0,382 |
|---|---|---|
| Đường / setup | 1 311 đường | 2 092 setup |
| Chạm | 1 072 | 1 257 |
| Risk loại | 694 (R:R < 3: 661, SL/TP chạm trước entry: 175, SL > 4 ATR: 30) | 848 (R:R < 3: 787, SL/TP trước entry: 93, SL > 4 ATR: 80) |
| **Lệnh** | **378** (188 BUY / 190 SELL, 7,3/tuần) | **409** (205 / 204, 7,8/tuần) |
| **WR** | **16,4 %** (62 / 316) | **15,6 %** (64 / 345) |
| **PF** | **0,78** | **0,74** |
| Kỳ vọng | −0,19R/lệnh | −0,22R/lệnh |
| Net | −70,2R (−351 USDT) | −90,9R (−455 USDT) |
| Max DD | 99,9R | 103,9R |
| IS (70 %) | 264 lệnh, WR 13,6 %, PF 0,62, −85,9R | 291 lệnh, WR 15,1 %, PF 0,70, −72,9R |
| OOS (30 %) | 114 lệnh, WR 22,8 %, PF 1,18, +15,7R | 118 lệnh, WR 16,9 %, PF 0,82, −18,0R |
| TP | 4R không vùng 304, 4R giới hạn 45, vùng 29 | 347 / 32 / 30 |
| Thoát | 316 SL / 62 TP | 345 SL / 64 TP |

Đọc kết quả:
- R:R net trung bình khoảng 3,96, nên WR hòa vốn khoảng 20 %. Cả hai đều dưới mức đó.
- Phần lớn lệnh (80–85 %) có TP 4R vì không có đỉnh/đáy cũ vượt đỉnh sóng trong 300 nến.
- Trendline nhỉnh hơn Dow 0,382 một chút, nhưng chênh lệch nhỏ so với độ dao động. Riêng 30 % cuối, trendline dương (PF 1,18) trong khi 70 % đầu âm nặng, nên chưa thể coi là ổn định.
- So với bản TL2 đầu với luật 2R (3 tháng: WR 32 %, PF 0,94): R:R cao hơn thì WR giảm tương ứng, kết quả tổng vẫn âm.

Chưa kiểm chứng: realtime entry, coin khác, khớp lệnh trên M1. Không có kết luận về lợi nhuận (BT-008).

---

## 2026-12-06 – Backtest 1 năm M15 BTCUSDT: entry trendline vs entry Dow 0,382 (luật DEC-STRAT-003/004)

Môi trường: Windows 11, `.venv`. Dữ liệu: chỉ archive data.binance.vision (không gọi API Binance), BTCUSDT M15, 2025-12-05 → 2026-12-05 (35 040 nến, warm-up ATR 7 ngày). Phí 0,05 %/chiều (`risk.fees`). Không chạy bot, không gửi Telegram, không ghi ledger.

Lệnh: `python scripts/17_m15_entry_compare.py --end 2026-12-05 --days 365` → `artifacts/reports/backtest/btcusdt_m15_entry_compare_20251205_20261205.json`.

Hai phương pháp chỉ khác **entry**. Phần còn lại là code production: cấu trúc TL2-021…024, dải h, `TlRiskEngine` (SL dưới râu HL/LH đã xác nhận + buffer, giới hạn 4 ATR, TP vùng cũ tối đa 4R, R:R net ≥ 3), Signal Engine, mô phỏng thoát BT-001…008, mô hình nến OHLC.
- Trendline = chạm đường A-C (`replay_tl_bar_touches`).
- Dow 0,382 (diễn giải của agent, chỉ để nghiên cứu): Dow UP, mức = thân E − 0,382 × (thân E − thân Z), với Z = HL đã xác nhận (Protected) và E = cực trị sóng sau Z. Setup được arm khi thân nến nằm hẳn trên dải, mỗi cặp (Z, E) một tín hiệu. DOWN đối xứng.

| | Trendline | Dow 0,382 |
|---|---|---|
| Setup / đường | 5 đường (2 tăng, 3 giảm) | 18 setup được arm |
| Chạm | 9 | 5 |
| Bị Risk loại | 6 (`sl_exceeds_max_atr`) | 5 (`sl_exceeds_max_atr`) |
| Lệnh | 3 (SELL, đều trong 12/2025) | 0 |
| WR / PF / exp | 0 % / 0 / −1R | – |
| Net | −3R / −15 USDT, DD 3R | 0 |
| IS / OOS | 3 lệnh / 0 lệnh | 0 / 0 |
| TP | 3 × `TP_4R_NO_ZONE` | – |

Chẩn đoán (script chẩn đoán tạm trong scratchpad, không vào repo):
- Cả năm cấu trúc chỉ xác nhận **18 pivot**. Dow NEUTRAL 66,2 %, DOWN 31,9 %, UP 1,9 %; chỉ có 4 lần vào trend (DOWN 12/2025 hai lần, UP 01/2026, DOWN 06–09/2026).
- Nguyên nhân là chính luật TL2-023: một pivot chỉ được xác nhận khi giá đóng cửa vượt thân cực trị E, hoặc vượt Z (turn). Ví dụ: sau cú giảm về 60 199 (06/02/2026), giá đi ngang 68–82k suốt 4 tháng. Không có đáy mới, cũng không vượt 97 516, nên Z và E đứng yên cho tới 06/2026. Code chạy đúng như luật.
- Vì sóng cấu trúc rất lớn, SL đặt dưới Z thường cách entry 6–73 ATR, vượt giới hạn 4 ATR. Đây là lý do của 11/14 lần chạm bị loại. Với entry 0,382, SL cách khoảng 0,618 sóng nên gần như luôn bị loại (chỉ một lần 4,0 ATR, vẫn bị loại).

Kết luận: với luật hiện tại, M15 gần như không có tín hiệu (3 lệnh/năm với trendline, 0 với Dow 0,382), nên phép so sánh **không có ý nghĩa thống kê**. Bản TL2 cũ (`885399b`, 3 tháng 25 lệnh) cho nhiều lệnh hơn vì Dow dùng dãy swing 3 nến xen kẽ. Hướng tiếp theo do chủ dự án quyết định; agent không đổi rule.

Chưa kiểm chứng: realtime entry (mô hình nến), các coin khác, mô hình khớp lệnh trên M1.

---

## 2026-12-06 – TL2-028: TP M15 tối đa 4R, không có vùng → 4R

Môi trường: Windows 11, `.venv`. Không chạy bot, không gọi API Binance, không gửi Telegram, không backtest.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test tích hợp + Risk + backtest M15 | `pytest tests/test_tl_live.py tests/test_tl_strategy.py tests/test_risk_engine.py tests/test_risk_review.py tests/test_backtest_m15.py` | 0 | 103 passed. Mới: `plan_zone_target` BUY/SELL (vùng gần nhất < 4R → TP vùng; vùng xa hơn 4R → `TP_4R_CAP`; không có vùng → `TP_4R_NO_ZONE`, R:R net 3,95–4,0); kịch bản không có đỉnh cũ → VALID với TP 4R (R:R 3,99); `targets.max_net_rr` / `no_zone` LOCKED |
| Toàn bộ test | `pytest` | 0 | **PASS – 2673 passed / 6 skipped** (MT5) |
| Lint | `ruff check .` / `ruff format --check .` / `git diff --check` | 0 | PASS |

Chưa kiểm chứng: hiệu quả trên dữ liệu thật (chưa backtest).

---

## 2026-12-06 – DEC-STRAT-004: luật lệnh M15 (TL2-025…027)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gọi API Binance, không gửi Telegram, không backtest.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test tích hợp | `pytest tests/test_tl_live.py` | 0 | 10 passed. Kịch bản mới có đỉnh cũ 1400: SL dưới râu C, TP = 1400,1 − 0,1 ATR (1388,8), R:R 3,41, đỉnh sóng/B không là cản; đỉnh cũ 1300 → R:R 2,96 → `net_rr_below_min`; không có đỉnh cũ → `no_target_zone`; SELL đối xứng (mirror); đảo chiều trong NEUTRAL không tạo DOWN; paper run READY một lần + khởi động lại; backtest mô hình nến thoát TP (> 2,9R) |
| Test chiến lược | `pytest tests/test_tl_strategy.py` | 0 | 30 passed (thêm kiểm tra `targets` LOCKED) |
| Toàn bộ test | `pytest` | 0 | **PASS – 2671 passed / 6 skipped** (MT5) |
| Lint | `ruff check .` / `ruff format --check .` / `git diff --check` | 0 | PASS |

Chưa kiểm chứng: hiệu quả trên dữ liệu thật (chưa backtest); số lệnh `no_target_zone` do cửa sổ 300 nến M15 (Q-117).

---

## 2026-12-06 – DEC-STRAT-003: cấu trúc Dow đã xác nhận cho M15 (TL2-021…024)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gọi API Binance, không gửi Telegram, không backtest.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test chiến lược | `pytest tests/test_tl_strategy.py` | 0 | 29 passed. Mới: HL chỉ được xác nhận ở nến đóng cửa vượt thân B (nến 26–28 NEUTRAL, nến 29 UP, Protected = C); đáy đầu trend xác nhận khi phá đỉnh trước; pullback nông không tính, HL vẫn ở A; đúng 0,382 thì tính, kém 1 tick thì không; râu hoặc close bằng thân B không xác nhận; hồi về dưới A không phải HL; `pullback_min_ratio` LOCKED; cắt lịch sử = chạy đủ (không repaint) cho 4 kịch bản |
| Toàn bộ test | `pytest` | 0 | **PASS – 2667 passed / 6 skipped** (MT5) |
| Lint | `ruff check .` / `ruff format --check .` / `git diff --check` | 0 | PASS |

Chưa kiểm chứng: hiệu quả của rule mới (chưa backtest); tác động lên Risk (SL theo HL đã xác nhận, đỉnh chưa xác nhận không còn là cản RISK-011).

---

## 2026-12-05 – Vòng nghiên cứu M15 do chủ dự án ủy quyền (7 vòng, chỉ scratchpad)

Script thí nghiệm nằm ngoài repo; code, config và bot không đổi. Dữ liệu chỉ lấy từ data.binance.vision, không gọi API Binance. Năm phát triển: 12/2025 → 12/2026. Ngưỡng chốt trước: PF ≥ 1,2 ở cả năm phát triển và năm kiểm định, mỗi năm ≥ 40 lệnh, DD ≤ 15R. Mô hình nến OHLC.

| Vòng | Biến thể | Kết quả |
|---|---|---|
| 0 | Rule hiện tại, BTC | 12/2025 → 12/2026: 127 lệnh, PF 0,90. 12/2024 → 12/2025: 98 lệnh, PF 0,55 |
| 1–2 | Swing 3 / 5 / 7 / 9 / 11 / 13 nến, BTC | PF 0,90 / 1,08 / 1,17 / 0,74 / 0,57 / 0,67: không đơn điệu, là nhiễu. Khung H1 quá ít lệnh. Lọc Dow H1 không giúp |
| 3 | Swing 3 / 5 / 7, gộp BTC, ETH, SOL, BNB, XRP | PF gộp 0,87 / 0,92 / 0,93 (363–542 lệnh) |
| 4 | Lọc xu hướng ngày (SMA20 / SMA50) | PF gộp 1,05 / 1,08, nửa đầu vẫn < 1 |
| 5 | Khung H1, gộp 5 coin | PF 0,84 / 0,78 |
| 6 | TP 1,5R / 3R (M15, swing 5, gộp) | PF 0,92 / 0,90: PF không đổi theo TP, tức điểm vào lệnh không có lợi thế |
| 8 | Đề xuất của chủ dự án: TP dưới kháng cự gần nhất (thân hoặc râu nến), chỉ báo khi RR net ≥ 1:2, kéo SL về hòa vốn ở +0,2R / +1R (M15, 5 coin, swing 3 / 5) | Mô phỏng TP cố định 2R khớp với engine (542 lệnh, PF 0,85 so với 0,87). Hòa vốn ở +0,2R: 65 % lệnh về hòa vốn, PF 0,55–0,65, tệ hơn. Hòa vốn ở +1R cũng tệ hơn. TP dưới kháng cự: chỉ còn 57–120 lệnh, RR trung bình khoảng 4,5, PF 0,53–1,11, không ổn định giữa swing 3 và 5 |
| 9 | Bộ mô phỏng nhanh (TlMachine của repo + điểm vào trong scratchpad, 5 coin): chạm trendline / chạm rồi bật lại / xác nhận HL theo Dow / hồi về EMA20, có hoặc không rule cản, SL tối thiểu 0 / 1 / 1,5 ATR (24 biến thể) | Phí 0,05 %/chiều: cả 24 biến thể âm (tốt nhất −0,08R, 0,2–23 lệnh/ngày trên 5 coin). Không phí: tốt nhất +0,03 đến +0,11R, IS khoảng 0, chỉ 3/5 coin dương, tức gần ngẫu nhiên. Phí maker 0,02 %/chiều: khoảng hòa vốn. Kết luận: điểm vào không có lợi thế trước phí, và phí taker khoảng 0,2R/lệnh quyết định kết quả trên M15 |
| 10 | Khung H4, 2 năm 12/2024 → 12/2026, 5 coin, phí 0,05 %/chiều. Engine TL2 thật (chỉ trong scratchpad: bỏ qua kiểm tra "H4 không phải khung thực thi") và bộ mô phỏng nhanh (24 biến thể) | Engine TL2 thật: 64 lệnh, WR 31 %, PF 0,91, −4R, DD 17R (năm 1 PF 0,95, năm 2 PF 0,88). Bộ mô phỏng nhanh: các biến thể có rule cản dương (tốt nhất: xác nhận HL theo Dow + rule cản + SL tối thiểu 1,5 ATR, 83 lệnh, PF 1,39, +19R, dương cả hai năm, 4/5 coin). Biến thể đó được khai báo trước rồi kiểm tra một lần trên holdout 12/2023 → 12/2024 (tiêu chí: PF ≥ 1,2, exp > 0, ít nhất 30 lệnh): 28 lệnh, PF 1,11, +2R, **không đạt**. Kết luận: H4 tốt hơn M15 (quanh hòa vốn thay vì âm rõ) nhưng chưa chứng minh được lợi thế, và chỉ có khoảng 0,5–1 lệnh/tuần trên 5 coin. Holdout đã dùng một lần |
| 11 | Dow Pullback theo yêu cầu của chủ dự án: chỉ Dow M15 (bỏ trendline), lệnh LIMIT ở mức hồi 1/3 / 1/2 / 2/3 của sóng Protected → HH/LL, SL tại Protected, TP production, khớp lệnh mô phỏng trên M1, phí maker 0,02 % / taker 0,05 %. BTCUSDT, 12/2025 → 12/2026 (`scripts/16_dow_pullback_backtest.py`, chi tiết trong `docs/TEST_REPORT_DOW_RETRACEMENT_BTCUSDT_M15.md`) | A / B / C: 382 / 538 / 632 lệnh, WR 26,7 / 22,9 / 20,4 %, PF 0,85 / 0,74 / 0,70, −0,10 / −0,18 / −0,21R/lệnh. Trước phí khoảng 0 (PF 0,98–1,05). Phí 0,11–0,24R/lệnh. Không phiên bản nào có lợi thế |
| 7 | Vào ngay ở nến D (phá B), SL dưới râu C | Win rate 33–35 % ở 2R (đúng mức ngẫu nhiên). Sau phí: PF 0,68 / 0,79 |

Kết luận: không biến thể nào đạt ngưỡng ở năm phát triển, nên chưa chạy năm kiểm định hay năm khóa (12/2023 → 12/2024 vẫn chưa ai xem). Trên M15, giá tại các điểm cấu trúc Dow/trendline hành xử gần như ngẫu nhiên. Chưa có căn cứ để bật tín hiệu giao dịch.

---

## 2026-12-05 – Trendline Strategy V2 cho M15 (Prompt 21 + Prompt 22, DEC-STRAT-002)

Môi trường: Windows 11, `.venv`. Không có bot nào chạy (bot M15 đã dừng lúc 14:04Z). Không gửi request API Binance hay Telegram. Backtest đọc kho `data.binance.vision` đã có sẵn trong cache.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test chiến lược | `pytest tests/test_tl_strategy.py` | 0 | 21 passed. Swing thân 3 nến (bỏ râu, thân bằng nhau, nến cuối chưa xác nhận); dãy xen kẽ; Dow UP/DOWN/NEUTRAL; các trường hợp bắt buộc 1–8 và 10 của Prompt 22 (râu xuyên đường không đổi gì, thân vượt đường → WEAKENED mà Dow không đổi, phá Protected → INVALIDATED + NEUTRAL, cùng nến → INVALIDATED trước WEAKENED, không nhảy thẳng sang chiều ngược, ngưỡng 0,1 % theo close, DOWN đối xứng, Entry chỉ khi ACTIVE + cùng chiều); ngưỡng cấu hình được; A-B-C-D; đường mới thay đường cũ; dựng lại C → HL mới; chạm realtime; reset; settings LOCKED |
| Test tích hợp | `pytest tests/test_tl_live.py` | 0 | 7 passed. Risk giữ nguyên (SL dưới râu HL gần nhất + buffer cũ, `obstacle_before_2r`); paper run READY một lần, không trùng sau khi khởi động lại (trường hợp bắt buộc 9); lượt đã tiêu thụ giữ nguyên sau khi khởi động lại; `trendlines.json` bị sửa → ANALYSIS_BLOCKED; đường INVALIDATED không sống lại; mô hình nến của backtest (trạng thái lúc đóng nến trước, không nhìn trước) |
| Toàn bộ test | `pytest` | 0 | **PASS – 2659 passed / 6 skipped** (MT5) |
| Lint | `ruff check .` / `ruff format --check .` / `git diff --check` | 0 | PASS |
| Backtest 3 tháng | `15_backtest.py --start 2026-09-05 --end 2026-12-05` | 0 | Xem bảng dưới. Dữ liệu 0.3 s, pipeline 23.7 s. Báo cáo `artifacts/reports/backtest/btcusdt_m15_tl2_20260905_20261205.json` (báo cáo engine cũ vẫn giữ) |

| Chỉ số (BTCUSDT, M15, mô hình nến OHLC) | Giá trị |
|---|---|
| Nến | 8736. Dow: UP 32.6 %, DOWN 43.1 %, NEUTRAL 24.3 % |
| Đường | 342 (BULLISH 152, BEARISH 190): 189 SUPERSEDED, 152 INVALIDATED, 1 ACTIVE |
| Chạm | 262 (BUY 119, SELL 143) |
| Quyết định | 237 REJECTED. 25 có plan VALID: Signal ghi BLOCKED theo cổng live, cổng này không áp dụng khi mô phỏng |
| Lý do Risk | `obstacle_before_2r` 233, `sl_tp_reached_before_entry` 13, `sl_exceeds_max_atr` 8 |
| Tín hiệu / lệnh | 25 (BUY 11, SELL 14), 1.92 / tuần. Theo tháng: 09: 6, 10: 8, 11: 8, 12 (5 ngày): 3 |
| Kết quả | 8 TP / 17 SL, win rate 32 %, PF 0.94, expectancy −0.04R, net −1R (−5 USDT), max DD 9R (45 USDT) |
| IS / OOS (70/30) | IS 16 lệnh, win rate 18.8 %, PF 0.46. OOS 9 lệnh, win rate 55.6 %, PF 2.50 |
| Engine cũ, cùng giai đoạn | 51 chạm, 1 lệnh (SL) |

Chưa kiểm chứng:
- Entry realtime trên thị trường thật (bot chưa chạy với chiến lược mới).
- Mẫu nhỏ (25 lệnh) và IS/OOS chênh lệch lớn, nên không kết luận được gì (GEN-05, BT-008).
- Chỉ có spec của BTCUSDT.
- Mô hình nến khác chạm realtime (DEC-STRAT-002 §8).

`15_backtest.py` nay chạy engine V2. Báo cáo engine cũ (`btcusdt_m15_20260905_20261205.json`) chỉ còn để so sánh.

---

## 2026-12-05 – Backtest M15 BTCUSDT 3 tháng (DEC-M15-001 M15-005)

Môi trường: Windows 11, `.venv`. Bot M15 đang chạy (PID 19932) giữ nguyên. Backtest không gửi
request API Binance nào: chỉ tải file từ `data.binance.vision`, và mọi request đều được trả lời
cục bộ.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test backtest | `pytest tests/test_backtest_*.py` | 0 | 41 passed. Mới (`test_backtest_m15.py`, 7): M15 quyết định giống H1 trên cùng hình nến; lệnh M15 mô phỏng giống H1 và giờ thoát tính theo nến 15 phút; pipeline từ chối settings H1 hoặc hai chuỗi khác nhau; danh sách file archive; đọc zip (header, micro giây, trùng); cache tải một lần; archive cục bộ đi qua đúng đường market data của bot |
| Toàn bộ test | `pytest` | 1 | 1349 passed + 1 failed rồi dừng (`-x`) tại `test_tg_11_repository_config_sends_nothing`. Lỗi này do `notify.yaml` đang tạm `enabled: true` cho lần chạy live, đã biết |
| Lint | `ruff check .` / `ruff format --check .` | 0 | PASS |
| Backtest 3 tháng | `15_backtest.py --start 2026-09-05 --end 2026-12-05` | 0 | Xem bảng dưới. Dữ liệu 2.6 s, pipeline 10.7 s |

| Chỉ số | Giá trị |
|---|---|
| Nến M15 | 8736 |
| Chạm vùng (mô hình nến) | 51 |
| Quyết định | 50 REJECTED. 1 có plan VALID: Signal ghi BLOCKED theo cổng live, cổng này không áp dụng khi mô phỏng |
| Lý do Risk (một chạm có thể có nhiều lý do) | `obstacle_before_2r` 50, `sl_exceeds_max_atr` 21 |
| Lệnh mô phỏng | 1: BUY 2026-10-05, TRENDLINE_INTERACTION, R:R kế hoạch 2.0, thoát **SL** |
| Win rate | 0/1 = 0 %, net −1R (−5 USDT); OOS 0 lệnh |

Chưa kiểm chứng: mẫu quá nhỏ (1 lệnh) để kết luận gì (GEN-05). Chưa chạy 2 năm.

---

## 2026-12-05 – Dashboard chỉ M15, chọn mã có tìm kiếm, giờ Việt Nam (DEC-OPS-003 §5)

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test dashboard + Binance | `pytest tests/test_management_*.py tests/test_market_data_binance.py` | 0 | 157 passed. Mới: chỉ hiện bot M15, bot ẩn bị từ chối (404), bot ẩn đang chạy vẫn chặn bật bot thứ hai, danh sách mã có cache và báo lỗi 502, lọc `exchangeInfo` (TRADING + PERPETUAL + USDT) |
| Lint | `ruff check` / `ruff format`; `node --check app.js` | 0 | PASS; mọi id dùng trong JS đều có trong HTML |
| Dữ liệu thật (chỉ đọc) | `14_management_dashboard.py --check-only` | 0 | `bots` chỉ có M15 RUNNING (PID 19932); BTCUSDT RUNNING, manifest M15 có |
| Danh sách mã live (1 lần, weight 2) | `list_symbols` | 0 | 522 mã USDT perpetual đang giao dịch |

Chưa kiểm chứng: giao diện trên trình duyệt.

---

## 2026-12-05 – Bật/tắt bot từ dashboard + Docker `bot_trade` (DEC-OPS-003)

Môi trường: Windows 11, `.venv`, Docker Desktop 29.8. Toàn bộ test chạy offline. Không khởi động bot
thật nào: bot M15 đang chạy (PID 19932) giữ nguyên.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ test | `pytest` | 1 | **2612 passed / 8 failed / 6 skipped**. Cả 8 lỗi là test "repo config không gửi Telegram" (`test_notify_*`, `test_paper_run`), do `configs/notify.yaml` đang tạm `enabled: true` cho lần chạy live M15 (chưa commit). Chạy lại 8 test với `notify.yaml` của HEAD (`GOLD_FORECAST_ROOT` trỏ tới bản sao configs): **8 passed** |
| Test điều khiển | `pytest tests/test_management_control.py` | 0 | 24 passed: yêu cầu dừng; `wait_or_stop`; heartbeat có `control`/`timeframe`; bật đúng lệnh `--timeframe M15 --send`; từ chối khi bot đang chạy, vượt `max_running_bots`, thiếu manifest, Telegram tắt; báo bot thoát ngay; heartbeat còn mới nhưng không thấy PID; tắt mềm; bot bản cũ chỉ buộc dừng; API + CSRF; host `0.0.0.0` chỉ trong container; `GOLDBOT_AUTOSTART`; tiến trình con thật (`python -c sleep`) bị dừng |
| Tích hợp bot | `pytest tests/test_management_bot_integration.py` | 0 | 6 passed (+2): bot một mã và bot supervisor dừng theo yêu cầu của dashboard (`stop_reason: stopped by dashboard`), yêu cầu cũ bị xóa khi khởi động |
| Lint | `ruff check .` / `ruff format --check .` | 0 | PASS. JS: `node --check app.js` OK |
| Dashboard mới, dữ liệu thật (chỉ đọc) | `14_management_dashboard.py --check-only` | 0 | H1 STOPPED (bị chặn bật: "đã có bot M15 đang chạy"); M15 RUNNING, PID 19932, chỉ cho buộc dừng (bản cũ) |
| Docker | `docker compose build` | 0 | image `bot_trade:latest` (729 MB nội dung) |
| Container thử (cổng 8799, bản sao dữ liệu, không bật bot) | `docker run … --port 8799` | 0 | `/` và `/static/app.js` trả 200. M15: `heartbeat_elsewhere`, chặn bật. `docker stop` mất 0,9 giây |

Chưa kiểm chứng:
- bấm Bật/Tắt bot thật (theo yêu cầu không chạy thêm bot);
- healthcheck trên cổng 8765;
- `docker compose up` với `data/` thật;
- giao diện trên trình duyệt (chỉ kiểm qua API và cú pháp JS).

---

## 2026-12-05 – Khung M15 độc lập (DEC-M15-001)

Môi trường: Windows 11, `.venv`. Test offline (fake Telegram, `no_network`).

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ test | `pytest` | 0 | **PASS – 2594 passed / 6 skipped** (MT5) |
| Test M15 | `pytest tests/test_m15_strategy.py` | 0 | 16 passed: cặp khung hợp lệ, hash H1 không đổi, M15 = H1 trên cùng kịch bản (cùng ứng viên), M15 không đọc H4, Risk → Signal READY, tin `XAUUSD \| M15 \| BUY`, H1 + M15 cùng chạm = 2 tín hiệu, paper cycle M15, fetcher chỉ đọc M15 |
| Lint | `ruff check .` / `ruff format --check .` | 0 | PASS |
| Manifest M15 | `12_paper_run.py --provision-m15 2026-11-21T00:00Z` | 0 | 1367 nến M15, không issue |
| Chu kỳ live ghi nhận | `12_paper_run.py --once --timeframe M15` | 0 | OK, 0 chạm |

Đơn vị thời gian đã kiểm: hết hạn Entry / Risk / warm-up / ATR đếm nến (12 nến M15 = 3 giờ); ngưỡng gap đếm khe giờ: live thiếu 1 nến M15 = 1 giờ > 0,5 → bỏ chu kỳ / STALE; phát lại lịch sử thiếu 1 nến M15 = 0,5 giờ (gap ngắn). Chưa kiểm chứng: backtest M15 (M15-005).

---

## 2026-12-05 – Dashboard quản lý bot (DEC-OPS-002)

Môi trường: Windows 11, `.venv`. Không chạy bot, không gọi Binance/Telegram (test dùng fake + `no_network`; server test chỉ loopback).

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ test | `pytest` | 0 | **PASS – 2562 passed / 6 skipped** (MT5) |
| Test mới | `pytest tests/test_management_*.py` | 0 | PASS (registry, status, supervisor, API, server, tích hợp `12_paper_run.py` trên fake Binance) |
| Lint | `ruff check .` / `ruff format --check .` | 0 | PASS |
| JS | `node --check .../static/app.js` | 0 | PASS |
| Build | `pip wheel . --no-deps --no-build-isolation` | 0 | PASS, wheel chứa `management/static/*` |
| Trạng thái thật | `14_management_dashboard.py --check-only` (04:47Z) | 0 | RUNNING / legacy / lock held, 45 chu kỳ đọc từ log; bot không bị ảnh hưởng |

Chưa kiểm chứng: validate/provision trên Binance thật (IP bị cấm), bot bản mới ghi heartbeat ngoài test, chế độ `apply_registry: true` live.

---

## 2026-12-05 – Binance cấm IP (418) + sửa xử lý rate limit

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Paper run live lần 2 | `12_paper_run.py --send` (04:24–04:52Z) | dừng tay | 53 chu kỳ, 50 OK, 0 `quote_after_observed_bars`, 0 chạm; 04:50:43Z HTTP 429 → retry + ping sau 2 s → HTTP 418 `retry-after: 1375` |
| Test liên quan | `pytest tests/test_market_data_binance.py tests/test_paper_run.py tests/test_market_data_config.py tests/test_project_structure.py` | 0 | 266 passed |
| Toàn bộ test (HEAD + bản sửa rate limit) | `pytest` | 0 | **PASS – 2476 passed / 6 skipped** (MT5) |
| Lint | `ruff check` / `ruff format` (file đã sửa) | 0 | PASS |

**Chưa kiểm chứng:** cool-down trên Binance thật (chỉ fake HTTP); nguyên nhân 429 (client khác cùng IP – chưa xác nhận).

---

## 2026-12-05 – Prompt #26 bước 5 – Mức C (`--send`) + sửa lệch đồng hồ paper run

Môi trường: Windows 11, `.venv`, Binance public, `telegram.enabled: true` tạm thời (chủ dự án đồng ý chạy tới tín hiệu READY đầu tiên).

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Sẵn sàng offline | `12_paper_run.py --check-only`, `11_telegram.py` | 0 | chỉ còn `enabled: false` chặn; token + 1 chat |
| Paper run live lần 1 | `12_paper_run.py --send` (04:12–04:23Z) | dừng tay | 22 chu kỳ, 19 OK, **3 `quote_after_observed_bars` giả** (lệch đồng hồ máy/Binance), 0 chạm, 0 tin |
| Test paper run sau sửa | `pytest tests/test_paper_run.py` | 1 | 23 passed, 1 failed: `test_repository_configuration_records_decisions_and_never_delivers` – **dự kiến** vì `enabled: true` tạm thời; chạy lại khi `enabled` về `false` |
| Lint | `ruff check` / `ruff format --check` (file đã sửa) | 0 | PASS |
| Paper run live lần 2 | `12_paper_run.py --send` (từ 04:24Z, bản sửa) | đang chạy | Telegram ON |
| Toàn bộ test (bản commit Prompt 26, `enabled: false`) | `pytest` | 0 | **PASS – 2461 passed / 6 skipped** (MT5) |

**Chưa kiểm chứng:** tín hiệu READY thật qua Telegram; toàn bộ `pytest` trên cây làm việc khi `enabled` còn `true` (test bảo vệ cấu hình fail có chủ đích).

---

## 2026-12-04 – Prompt #26 – Cài đặt + kiểm chứng Telegram (live smoke test)

Môi trường: Windows 11, `.venv`. Bí mật chỉ trong `.env` (gitignore); không in token / chat id.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Test Telegram + paper run | `pytest tests/test_notify_*.py tests/test_paper_run.py` | 0 | **PASS – 308 passed** (trước và sau smoke test) |
| Bí mật | `11_telegram.py` | 0 | token set, 1 destination(s); LIVE BLOCKED (`enabled: false`) |
| Smoke test (không confirm) | `13_telegram_smoke_test.py` (tạm `enabled: true`) | 2 | REFUSED: pass `--confirm` … 1 destination(s) |
| **Smoke test LIVE** | `13_telegram_smoke_test.py --confirm` (chủ dự án đồng ý) | 0 | **PASS – `dst_97a19ab05ac959bf: DELIVERED http=200 message_id=2`**; sau đó `enabled: false` |
| Dữ liệu Binance (public) | `10_market_data.py` | 0 | H1 / H4: 1000 nến đóng, no issues; quote VALID |
| Manifest | `12_paper_run.py --provision-h1 2026-10-01T00:00Z --provision-h4 2026-06-01T00:00Z` | 0 | H1 1552 nến, H4 1120 nến, no issues |
| Paper run 1 chu kỳ | `12_paper_run.py --once` (không `--send`) | 0 | status OK, touches 0, decisions 0, notifications 0 |

**Chưa kiểm chứng:** tín hiệu READY thật gửi qua Telegram (`--send`), chạy dài hạn.

---

## 2026-12-03 – DEC-OPS-001 – Tham số vận hành + smoke test Telegram

Môi trường: Windows 11, `.venv`. Không gửi Telegram thật (fixture `no_network`, opener / transport giả).

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS – 2452 passed / 6 skipped** (`mt5_live`) |
| Smoke test (mới) | `pytest tests/test_notify_smoke.py` | 0 | **PASS** – một tin mỗi đích, không retry, từ chối khi config/bí mật sai / tắt / thiếu `--confirm`, không lộ token, không ghi trạng thái |
| Q-109 (k) | `tests/test_signal_engine.py::test_signal_q109k_stale_touch_state_is_transient_and_consumes_no_zone` | 0 | **PASS** |
| Lint / format / khoảng trắng | `ruff check .` / `ruff format --check .` / `git diff --check` | 0 | **PASS** |
| Script | `12_paper_run.py --check-only`, `13_telegram_smoke_test.py` | 0 / 2 | paper run: chỉ còn thiếu manifest + Telegram tắt; smoke test: REFUSED (chưa có token) |

**Chưa kiểm chứng:** smoke test Telegram live (cần token/chat + `telegram.enabled: true` + `--confirm`), tín hiệu READY thật.

---

## 2026-12-03 – Prompt #24 – Kiểm định cuối runtime Binance BTCUSDT

Môi trường: Windows 11, `.venv`. Chỉ dữ liệu public Binance USDⓈ-M; không gửi Telegram, không lệnh Binance.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS – 2438 passed / 6 skipped** (`mt5_live`, 630 s) |
| Lint / format / khoảng trắng | `ruff check .` / `ruff format --check .` / `git diff --check` | 0 | **PASS** |
| Dữ liệu Binance thật | `python scripts/10_market_data.py` | 0 | H1 1000 / H4 1000 nến đóng, OK; nến đang hình thành bị loại; `tickSize` 0.1, `stepSize` 0.001; quote `FRESHNESS_UNKNOWN` (Q-074) |
| Paper run offline | `python scripts/12_paper_run.py --check-only` | 0 | chưa sẵn sàng: manifest, Q-074, Telegram tắt, TG-11 |
| Paper run thật (root tạm) | `12_paper_run.py --provision-h1/-h4`, rồi `--max-cycles 2 --interval 1` | 0 | 2 chu kỳ `QUOTE_UNUSABLE`, 0 thông báo, chu kỳ 2 cùng giờ không phân tích lại |
| Đồng hồ | paper run với config repo | – | **từ chối: lệch 5.3 s > 5 s** (máy cần đồng bộ đồng hồ) |

Không phát hiện lỗi; không đổi code. Replay 1500 nến MT5/XAUUSD không chạy lại (runtime cũ đã thay). **Chưa kiểm chứng:** tín hiệu READY thật (chặn bởi Q-074/TG-11), Telegram live.

---

## 2026-11-25 – Context 09, Prompt #18 – Review & regression Telegram Engine

Môi trường: Windows 11, `.venv` Python 3.13.7. Không gửi Telegram thật, không request mạng (`no_network`, transport giả).

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS – 2348 passed / 6 skipped** (665 s) |
| Notify + Signal + cấu trúc, warning = lỗi | `pytest tests/test_notify_*.py tests/test_signal*.py tests/test_project_structure.py -W error` | 0 | **PASS – 578 passed** |
| Regression mới | `pytest tests/test_notify_review.py` | 0 | **PASS – 37**; khi bỏ bản sửa: 21 failed |
| Lint / format / khoảng trắng | `ruff check .` / `ruff format --check .` / `git diff --check` | 0 | **PASS** |
| Script offline | `python scripts/11_telegram.py` | 0 | `LIVE BLOCKED` |
| **Telegram API live smoke test** | – | – | **NOT RUN – UNVERIFIED** (chưa được phép) |

Lỗi phát hiện và đã sửa: R1 snapshot JSON không phải object → `AttributeError` (nay `DeliveryStoreError`); R2 nhãn chứa U+2028/U+2029 hoặc khoảng trắng đầu/cuối thêm dòng vào tin (nay `MessageFormatError`); R3 đồng hồ lỗi/chạy lùi sau khi Telegram đã trả lời làm mất `message_id` → `SENDING` → gửi trùng sau restart (nay dùng thời điểm thử, không bao giờ sớm hơn lần thử); R4 bản ghi bị sửa (bộ đếm không nguyên, `last_error` không phải chuỗi, `text_sha256` sai dạng, status lạ) được nạp (nay từ chối); R5 `BotApiTransport.send_message` ném lỗi với văn bản không mã hóa được (nay PERMANENT, không request). Kiểm tra thêm (PASS, không lỗi): phản hồi Bot API thật (nhóm nâng cấp, quá dài, 401/403/404 không retry, 429 `retry_after`), token/chat id bị che trong `description`, crash khi `SENDING` → restart gửi lại đúng một lần (`unknown_outcomes = 1`) rồi ALREADY_FINAL, tin đúng 10 dòng BUY/SELL.

---

## 2026-11-21 – Context 09, Prompt #17 – Telegram Notification Engine V1.1 (triển khai)

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5, **không gửi Telegram thật, không request mạng nào** (fixture `no_network` chặn socket / `urlopen` trong mọi test Telegram; transport là `FakeTelegramTransport` hoặc opener giả). Coverage, mypy/pyright: repository không cấu hình – không chạy.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS – 2311 passed, 0 failed, 0 error, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (test cũ, không thuộc Telegram), 514 s |
| Telegram (mới) | `pytest tests/test_notify_*.py` | 0 | **PASS – 242 passed** |
| Notify + Signal + cấu trúc + an toàn toàn repo, warning = lỗi | `pytest tests/test_notify_*.py tests/test_signal_*.py tests/test_project_structure.py tests/test_trading_safety.py -W error` | 0 | **PASS – 545 passed** |
| Lint / format | `ruff check .` / `ruff format --check .` | 0 / 0 | **PASS** / **PASS** (308 file, gồm khối code Python trong Markdown) |
| Khoảng trắng | `git diff --check` | 0 | **PASS** (chỉ cảnh báo LF→CRLF của Git, không phải lỗi) |
| Script offline | `python scripts/11_telegram.py --preview` | 0 | Cấu hình hợp lệ; `TELEGRAM_BOT_TOKEN is not set`; `LIVE BLOCKED`; sổ Signal của repo: 0 quyết định, 0 READY |
| **Telegram API live smoke test** | – | – | **NOT RUN – UNVERIFIED** (không có token/chat thật, chưa được chủ dự án cho phép) |
| MT5 integration | `pytest --run-mt5 tests/integration` | – | **NOT_RUN – MT5 LIVE: UNVERIFIED** (Telegram không gọi MT5) |

So với Prompt #16 (2060/6): +242 test Telegram, +9 test cấu trúc (8 module `notify` trong `CORE_MODULES`, `configs/notify.yaml` trong `REQUIRED_FILES`). Không test cũ nào bị xóa, skip, xfail hay đổi kỳ vọng. Code chiến lược (Market Data … Signal) **không** đổi; thay đổi ngoài `notify/`: `config.py` (`load_notify_config`), `tests/conftest.py` (fixture `no_network`), `tests/test_project_structure.py`.

**Lỗi phát hiện khi kiểm thử và đã sửa:** regex token / chat id / nhãn dùng `re.match` với `$` → chấp nhận chuỗi có ký tự xuống dòng ở cuối (`test_eng_41_credentials_are_validated_and_hidden` thất bại) → đổi sang `fullmatch`. Ngoài ra hai lỗi của chính test (reload module làm định nghĩa lại enum; kiểm tra "ghi file" bắt nhầm `opener.open`) đã sửa ở test.

**Ma trận kiểm thử** (fixture viết tay + Signal Engine thật; READY chỉ với công tắc mô phỏng phí 0 / tuổi 30 s / parity PASSED; gửi chỉ với `LIVE_SIM` = `enabled` + hạn 60 s):

| Nhóm (prompt §12) | Bằng chứng (test) |
|---|---|
| A. Eligibility | BUY/SELL READY đủ điều kiện, hạn = `processed_at` + 60 s (`test_tg_11_ready_decision_is_eligible_within_the_deadline`); BLOCKED (kể cả có `TradeSignal`, cổng `quote_freshness_unresolved` + `atr_parity_unverified`) / REJECTED / SUPPRESSED_DUPLICATE → `not_ready`; object lạ / `TradeSignal` đơn lẻ → `invalid_event`; định danh bị sửa, `CLOSED_BAR`, thiếu signal, symbol khác; cấu hình repo → `notifications_disabled` + `delivery_deadline_unresolved`; hạn gồm bằng, +1 µs → `delivery_deadline_passed`; đồng hồ trước `processed_at`; đồng hồ naive → lỗi; không sửa quyết định. PENDING/EXPIRED/INVALIDATED không tồn tại trong contract Signal (vòng đời ứng viên ở Entry) |
| B. Formatter | Văn bản BUY và SELL **chính xác từng ký tự** (tính tay từ fixture); TG-03: không H1/H4, phương pháp, nguồn, trạng thái, id nội bộ, đúng 10 dòng; số chữ số theo tick (0.01, 0.05, 0.1, 0.25, 0.5, 1, 5, 1e-5); dải Entry mở rộng (97.575→97.57, 98.39999999999999→98.40, 102.725→102.73; không bao giờ thu hẹp); SL/TP lệch lưới tick → lỗi; dải chạm SL sau làm tròn → lỗi; R:R làm tròn xuống (3.2526→3.25, nhiễu 2.9999999999996→3.00); leverage ⌊x⌋, < 1 / NaN / Inf / None → `N/A` mà vẫn giữ SL/TP/R:R; nhãn từ config (BTCUSDT + "Binance Futures": không còn XAUUSD/MT5 trong tin); ký tự đặc biệt HTML/Markdown, emoji, tiếng Việt giữ nguyên (văn bản thuần); symbol quá dài / xuống dòng / ký tự định hướng U+202E / rỗng → lỗi; giới hạn 4096; thuần + không sửa tín hiệu |
| C. Transport | 23 phản hồi Bot API viết tay (`ok` + `message_id`, `ok` không/sai `message_id`, HTML, rỗng, byte hỏng, 400 chat not found / message too long / `migrate_to_chat_id`, 401, 403, 404, 429 có/không `retry_after`, 500, 502 HTML, 302); HTTP 200 một mình không phải thành công; request POST JSON đúng URL, header, timeout, không `parse_mode`, nội dung UTF-8 nguyên văn; `HTTPError` 429/403/401/502/301, `URLError` (từ chối, DNS, timeout, SSL), `TimeoutError`, reset, `RemoteDisconnected`, `IncompleteRead`, ngoại lệ chứa URL – **không lỗi nào chứa token, host hay chat id**; độ dài sai → không request; `repr` che token; chỉ https; khởi tạo không gửi; redirect bị từ chối; opener mặc định bị chặn trong test |
| D. Delivery / dedup | Gửi một lần, bằng chứng `message_id`, `delivered_at` = đồng hồ sau gửi, log `SENDING` → `DELIVERED`; poll 5 lần không gửi lại; 2 đích độc lập (403 + thành công); 2 sự kiện cùng giá khác ID đều gửi; retry 500 sau 5 s, `WAITING` khi chưa tới hạn; 429 chờ `max(backoff, retry_after)` (30→30, 1→5, None→5); 3 lần thất bại → FAILED, 10 lần poll sau không gọi thêm; 400/401/403/404 không retry; retry sau hạn → EXPIRED; quá hạn trước lần đầu → EXPIRED không gửi; UNKNOWN đếm + retry; ngoại lệ / giá trị trả về sai của transport → UNKNOWN; restart không gửi lại; restart tiếp tục retry; **crash trước gửi** (ghi claim lỗi) → không gửi; **crash sau gửi trước ghi** → trong tiến trình không gửi lại, sau restart **gửi lại một lần** (cửa sổ trùng at-least-once, `unknown_outcomes = 1`); **crash sau ghi** → không gửi lại; claim treo + hết lượt → FAILED không gửi; quá hạn sau crash → EXPIRED; 8 luồng đồng thời → 1 lần gửi; store hỏng / schema lạ / NaN / DELIVERED không `message_id` / id giả / chat id thô → `DeliveryStoreError`; không ghi đè bản ghi cuối |
| E. Integration (E1…E8) | `test_notify_pipeline.py`: E1/E2 BUY/SELL READY → tin chính xác → fake → DELIVERED; E3 BLOCKED (cổng repo) và REJECTED (phí null) → 0 lần gọi; E4 thiếu token/đích → `TelegramConfigError` không lộ giá trị; E5 429 → 3 lần gọi trong 40 lần poll, không spin; E6 poll + restart cả `SignalStore` lẫn `DeliveryStore` → không gửi lại, `signal_ledger.json` không đổi byte; E7 leverage `worst_entry` → `52x`; E8 replay nến đã đóng → không READY, 0 lần gọi, 0 bản ghi; READY đã lưu xử lý sau 1 giờ → EXPIRED không gửi |
| F. Regression / safety | Toàn repo `pytest`; `notify` không import MT5, client sàn, thư viện Telegram/HTTP bên thứ ba, engine chiến lược, hàm leverage, Signal engine/store; chỉ `transport.py` dùng mạng, chỉ `store.py` ghi file; không tên lệnh / `getUpdates` / `setWebhook`; chỉ endpoint `sendMessage`; `signals/` và `strategy/` không import `notify`; cấu hình repo không gửi; 15 giá trị LOCKED khác bị từ chối; thiếu khóa → ENG-15; giá trị kỹ thuật sai bị từ chối; `.env.example` chỉ placeholder rỗng, không chuỗi giống token trong config; docstring mang rule ID; import không có lời gọi cấp module; quét lệnh MT5 toàn repo (`test_trading_safety.py`) vẫn PASS |

**Ví dụ tin (fixture, không phải giá live):** xem [telegram_engine.md](telegram_engine.md) §3 và STRATEGY_RULES §8.2 (BUY `sig_964577aec85f070fb3187b64`: Entry 97.57 - 98.40, SL 96.52, TP 104.60, R:R 3.25, 52x; SELL `sig_d43773f7b2a9a4c5b0711524`: Entry 101.90 - 102.73, SL 103.98, TP 95.40, R:R 3.08, 48x).

**Kết luận tách riêng:**
- **OFFLINE FUNCTIONAL / VERIFIED:** eligibility, formatter, phân loại phản hồi, transport với opener giả, trạng thái giao nhận, retry/429/hạn gửi, restart, cửa sổ crash, đồng thời trong một tiến trình, bí mật.
- **TELEGRAM API LIVE SMOKE TEST:** NOT RUN – UNVERIFIED.
- **END-TO-END LIVE READY:** KHÔNG.
- **LIVE BLOCKED:** `telegram.enabled: false`; `delivery.max_delay_seconds: null` (TG-11); phía trên không có READY: `fees: null` (RISK-014), `quote.max_age_seconds: null` (Q-074), ATR parity UNVERIFIED (SWING-017); runtime chưa có (Q-074, Q-097).

**Chưa kiểm chứng / giới hạn:**
- Hành vi thật của Bot API (định dạng lỗi, giới hạn tốc độ thực tế, độ trễ) chỉ được mô phỏng theo tài liệu công khai.
- Nhiều tiến trình cùng một thư mục store: không hỗ trợ (không khóa file) – có thể gửi trùng.
- Cửa sổ trùng at-least-once là có chủ đích (TG-11); không tuyên bố exactly-once.
- Store tăng tuyến tính, không TTL (chưa có rule).

---

## 2026-11-20 – Context 08, Prompt #16 – Review, kiểm thử sâu & bàn giao Signal Engine

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5, không gửi Telegram, không gọi mạng. Coverage, mypy/pyright: repository không cấu hình – **NOT_RUN**.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Baseline trước sửa | `pytest` | 0 | 1996 passed, 6 skipped (khớp Prompt #15) |
| Toàn bộ sau sửa | `pytest` | 0 | **PASS – 2060 passed, 0 failed, 0 error, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (test cũ), 461 s |
| Signal + Risk, warning = lỗi | `pytest tests/test_signal_*.py tests/test_risk_*.py -W error` | 0 | **PASS** – **312 passed** (133 Signal + 179 Risk) |
| Lint / format | `ruff check .` / `ruff format --check .` | 0 / 0 | **PASS** / **PASS** (290 file) |
| Khoảng trắng | `git diff --check` | 0 | **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | – | **NOT_RUN – MT5 LIVE: UNVERIFIED** (Signal không gọi MT5) |

So với Prompt #15 (1996/6): +64 test (`tests/test_signal_review.py`). Không test cũ nào bị xóa, skip, xfail hay đổi kỳ vọng. Code sửa chỉ trong `src/gold_forecast/signals/` (`engine.py`, `models.py`, `store.py`); Market Data/Swing/Dow/Trendline/Entry/Risk không đổi.

**Lỗi tìm thấy và đã sửa** (tái hiện trước khi sửa bằng script tạm ngoài repo; hồi quy trong `tests/test_signal_review.py`):

| # | Loại / mức | Vị trí | Bằng chứng trước sửa | Nguyên nhân gốc | Sửa | Test |
|---|---|---|---|---|---|---|
| R1 | CODE_BUG / P2 | `engine.SignalEngine.process` | Chạm `symbol="OTHER"` → `ValueError: ledger decisions must share its symbol` (sau khi Risk đã chạy) | Không kiểm tra symbol trước khi tạo quyết định; sổ theo symbol từ chối | `BLOCKED symbol_mismatch` tạm, không lưu, không tiêu thụ | `test_r1_*` |
| R2 | CODE_BUG / P1 | `engine.decide` | Plan của quote 07:05 + chạm 07:20 cùng vùng → **READY** (cổng tuổi đo trên chạm mới, giá/spread của plan cũ) | `touch_event_id` không phụ thuộc quote (ENTRY-010) nên không đủ để ràng buộc plan với lần quan sát | `plan_matches_touch`: id, vùng, symbol, chiều, timeframe, ứng viên, `computed_at = observed_at`, trạng thái, dải Entry, loại quan sát, cơ sở giá | `test_r2_*` (8) |
| R3 | DESIGN_BUG / P1 | `engine.process` ↔ `store.record` | Ghi snapshot lỗi → lần thử lại `is_new=False`, `deliverable=True`, đĩa 0 quyết định → sau restart vùng bị quyết định lại (trái SIGNAL-002) | Engine nhận sổ mới trong bộ nhớ trước khi ghi | `process(..., persist=)` gọi callback trước khi nhận sổ; lỗi → ngoại lệ, chưa quyết định | `test_r3_*` (3) |
| R4 | CONTRACT / P2 | `models.py`, `store.py` | 8/8 nội dung bị sửa được nạp: `rr` NaN, READY từ `CLOSED_BAR`, `decision_id` / `signal_id` lệch, loại quan sát lạ, leverage trên giá khác, ứng viên thuộc hai vùng, mã cổng lạ | Bất biến chỉ kiểm từng trường; `json.loads` nhận `NaN` | Bất biến chéo ở `TradeSignal` / `SignalDecision` / `SignalLedger`; `parse_constant` từ chối `NaN`/`Infinity` | `test_r4_*` (14) |
| R5 | CONCURRENCY / P3 | `engine.process` | Hai luồng cùng chạm → `[True, "ValueError: setup … already decided"]` | Không tuần tự hóa đọc–quyết–ghi sổ | `threading.RLock` trong `process` (một engine; một tiến trình ghi mỗi store) | `test_r5_*` |
| R6 | CODE_BUG / P3 | `engine.process` | `processed_at` naive được chấp nhận ở nhánh vùng đã quyết định | Kiểm tra UTC chỉ ở nhánh tạo quyết định | `require_utc` ở đầu `process` | `test_r6_*`, `test_processing_instant_in_another_zone_is_stored_in_utc` |

**Ma trận kiểm thử** (fixture viết tay + engine thật; READY chỉ với công tắc mô phỏng phí 0 / tuổi 30 s / parity PASSED):

| Nhóm | Bằng chứng (test) |
|---|---|
| Eligibility | BUY/SELL READY (`test_signal_ready_buy_and_sell_*`); Entry có ứng viên ≠ READY (`test_signal_untouched_candidates_*`); Risk REJECTED giữ mã (`test_signal_risk_rejection_*`); Risk VALID + cổng chưa qua = BLOCKED; H1/H4 None/DOWN/TRANSITION (`test_signal_h1_h4_*`); Dow TRANSITION trước chạm (`test_signal_dow_transition_*`); BUY không thành SELL (`test_contract_buy_never_becomes_sell`) |
| Entry methods | Ba nguồn cùng đường quyết định (`test_signal_all_three_entry_sources_*`) |
| Trigger | Mép dải BUY Ask 97,575 / 98,40, nhiễu float 1e-9, 1 tick trên (chưa chạm), 1 tick dưới (xuyên vùng, không chạm); SELL Bid 101,9 / 102,725 ± 1 tick (`test_trigger_*_band_edges_*`); quote MISSING/STALE/CLOCK_SKEW/FRESHNESS_UNKNOWN, khác symbol, cũ hơn trạng thái → không chạm; reconnect lặp → không chạm mới |
| Market data / thời gian | Trạng thái chạm cũ (`test_signal_stale_touch_state_*`), trạng thái sau run → REJECTED (`test_touch_on_a_state_after_the_entry_run_*`), quote sau lúc xử lý → BLOCKED, tuổi đo UTC qua 4 mốc DST Mỹ/EU 2026 (30 s tươi, 31 s muộn), biên −1 ms / 0 / 29,999 / 30 s, `processed_at` múi giờ khác lưu UTC |
| Freshness | `null` → `quote_freshness_unresolved` (cấu hình repo); đúng giới hạn tươi, +1 ms muộn |
| Lifecycle | Lần chạm đầu tiêu thụ kể cả REJECTED; vùng có ứng viên đã tiêu thụ → SUPPRESSED_DUPLICATE; chặn tạm (`inputs_unverified`, `symbol_mismatch`) không tiêu thụ; không có đường phục hồi quyết định (bất biến, sổ từ chối lần hai) |
| Identity | Polling 5 lần, chạm đến sai thứ tự, hai luồng, retry sau lỗi ghi, restart, replay; id không va chạm giữa symbol/timeframe/vùng/chiều; id không phụ thuộc lúc xử lý |
| Replay | Hai lần giống hệt; batch = từng chạm với restart trước mỗi chạm (+ log khớp); dữ liệu cắt tại chạm = toàn lịch sử (2 điểm cắt); không sửa đầu vào |
| Contract | Round-trip JSON READY/READY/BLOCKED/REJECTED bằng nhau tuyệt đối; thời gian `+00:00`; giá/R:R/leverage lấy nguyên từ RiskPlan; 14 kiểu nội dung bị sửa → `SignalStoreError` |
| Safety | Ngoại lệ trong Risk / `TradeSignal` không hợp lệ → không quyết định, không lưu; không import MT5/mạng/sàn/Telegram; chỉ `store.py` ghi file; store không chứa khóa bí mật |
| Regression | Toàn repo (`pytest`) |

**E2E offline với engine thật** (nến viết tay → Swing → Dow → Trendline → Entry → chạm → Risk → Signal): BUY READY và SELL READY (mô phỏng); chạm chưa xảy ra → không quyết định; Risk REJECTED có lý do; Dow TRANSITION / H4 lệch → chặn; quote stale/thiếu/tương lai → không chạm hoặc BLOCKED; poll/retry/restart → đúng một quyết định; replay có thêm nến tương lai → quyết định lịch sử không đổi. Pipeline công thức `test_signal_replay.py::test_offline_pipeline_up_to_signal`: 2 chạm, 2 REJECTED `obstacle_before_2r`.

**E2E dữ liệu thật `data/raw`** (script tạm ngoài repo, chỉ đọc, ReplayMarketDataSource → MarketDataService → Swing → Dow H1/H4 → Trendline → Entry → `replay_bar_touches` → Risk → Signal): 40 486 nến H1, 602 ứng viên, 151 chạm (giống Prompt #13/#14). Cấu hình repo: **151 REJECTED** (`cost_model_incomplete` 151, `obstacle_before_2r` 144, `sl_exceeds_max_atr` 74, `sl_tp_reached_before_entry` 11), 151 quyết định lưu, 0 READY. Mô phỏng phí 0 + tuổi 30 s + parity PASSED (chỉ kiểm thử): 148 REJECTED + **3 BLOCKED `observation_not_live_quote`** (chạm nến replay không bao giờ gửi được – SIGNAL-004), 0 READY. Chạy lại: giống hệt. Các tầng ~490 s; Signal 151 chạm ~4,3 s.

**Xung đột tài liệu ghi nhận (không sửa code):** dải Entry không làm tròn tick (vd. 97,575 với tick 0,01) trong khi DATA_CONTRACTS §9 nói "đã làm tròn (RISK-010)" → Q-111.

**Chưa kiểm chứng / giới hạn:**
- **LIVE BLOCKED**: không tín hiệu nào READY với cấu hình repository – phí `null` (RISK-014), `quote.max_age_seconds: null` (Q-074), ATR parity UNVERIFIED (SWING-017); quote live và runtime chưa có (Q-074, Q-097 – Context 11).
- Chỉ một engine được khóa; nhiều tiến trình cùng ghi một store: không hỗ trợ (không khóa file). Sổ tăng tuyến tính, không TTL (chưa có rule).
- Crash giữa snapshot và log: log có thể thiếu dòng cuối (snapshot là nguồn sự thật – test).
- Gửi Telegram, chống gửi trùng khi gửi, hạn gửi một READY đã lưu: Context 09 (Q-077, Q-110). Không tuyên bố exactly-once.

---

## 2026-11-20 – Context 08, Prompt #15 – Signal Engine V1.1 (triển khai)

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5, không gửi Telegram. Coverage, mypy/pyright: repository không cấu hình – **NOT_RUN**.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS** – **1996 passed, 0 failed, 0 error, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (test cũ) |
| Signal + Risk, warning = lỗi | `pytest tests/test_signal_*.py tests/test_risk_*.py -W error` | 0 | **PASS** – **248 passed** (69 Signal + 179 Risk) |
| Lint / format | `ruff check .` / `ruff format --check .` | 0 / 0 | **PASS** / **PASS** (289 file) |
| Khoảng trắng | `git diff --check` | 0 | **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | – | **NOT_RUN – MT5 LIVE: UNVERIFIED** (Signal không gọi MT5) |

So với Prompt #14 (1921/6): +75 test (69 trong `tests/test_signal_*.py`, +5 module và +1 thư mục `data/signals` trong `test_project_structure.py`). Không test cũ nào bị xóa, skip, xfail hay đổi kỳ vọng. Một lần chạy toàn bộ giữa chừng (trước bản sửa `ledger_hash` bên dưới): 1995 passed / 6 skipped.

| File | Test | Nội dung |
|---|---|---|
| `test_signal_engine.py` | 29 | READY BUY/SELL (giá, nhãn, leverage tính tay), cấu hình repo không gửi được, Risk VALID + cổng chưa chốt → BLOCKED, lý do Risk giữ nguyên, ba nguồn Entry cùng đường quyết định, plan của lần chạm khác, H1/H4 không cùng chiều (None/DOWN/TRANSITION), Dow TRANSITION, cổng tuổi (đúng giới hạn tươi, +1 ms muộn), `null` → fail closed, quan sát sau lúc xử lý, parity UNVERIFIED/FAILED, chạm nến đóng không live, xử lý muộn, trạng thái chạm cũ, đầu vào không xác minh → không lưu, ứng viên chưa chạm → không quyết định, lần chạm đầu tiêu thụ (kể cả REJECTED), vùng có ứng viên đã tiêu thụ → SUPPRESSED_DUPLICATE, bất biến, polling không tạo quyết định thứ hai, id không va chạm / không phụ thuộc lúc xử lý, sổ từ chối nội dung lạ, chốt Q-074 giữ sổ |
| `test_signal_store.py` | 7 | round-trip snapshot + log, ghi nguyên tử, restart không tạo quyết định thứ hai, store trống, snapshot hỏng / bị sửa / khác symbol hoặc tham số → `SignalStoreError`, log theo thứ tự, dòng log hỏng |
| `test_signal_replay.py` | 7 | replay hai lần giống hệt (kể cả dựng lại toàn bộ tầng), restart giữa replay = lịch sử đầy đủ, dữ liệu cắt tại lần chạm = toàn lịch sử (2 điểm), chạm nến đóng không bao giờ gửi được, không sửa đầu vào, pipeline công thức với engine thật tới Signal |
| `test_signal_safety.py` | 26 | không MT5/mạng/sàn/Telegram, chỉ `store.py` ghi file, tầng chiến lược không import Signal, config LOCKED (8 giá trị bị từ chối, khóa thiếu), ngưỡng tuổi phải là số dương, rule ID trong docstring |

**Lỗi tìm thấy khi tự rà và đã sửa trước bàn giao:**

| # | Loại / mức | Vị trí | Vấn đề | Sửa | Test |
|---|---|---|---|---|---|
| S1 | DESIGN_BUG / P1 | `signals/settings.py`, `models.SignalLedger` | Khóa tương thích của sổ gồm cả ngưỡng tuổi quote → khi chốt Q-074 (null → số) sổ cũ bị coi là lạ, phải bỏ, vùng đã tiêu thụ có thể được quyết định lại (trái SIGNAL-002) | `ledger_hash` = tham số quy tắc không gồm ngưỡng tuổi; mỗi quyết định vẫn ghi `config_hash` đầy đủ | `test_signal_002_resolving_the_quote_age_limit_keeps_the_ledger` |
| S2 | DESIGN / P2 | `signals/engine.py` | Risk bị khóa vì đầu vào không xác minh được sẽ tạo quyết định REJECTED và tiêu thụ vùng vì lỗi hạ tầng | Trả `BLOCKED inputs_unverified` tạm thời, không lưu, không tiêu thụ | `test_signal_engine_with_unverified_inputs_stores_nothing` |

**Ví dụ (fixture offline, không phải giá live):** BUY hợp lưu kịch bản E → cấu hình repo: REJECTED `cost_model_incomplete`; phí 0: BLOCKED `quote_freshness_unresolved` + `atr_parity_unverified`; mô phỏng đủ cổng (phí 0, giới hạn 30 s, parity PASSED): READY – UPTREND, Entry 97,575–98,4, SL 96,52, TP 104,60, R:R 3,2526, leverage 52,34 (= 98,4 / 1,88). SELL đối xứng: READY – DOWNTREND, Entry 101,9–102,725, SL 103,98, TP 95,40, R:R 3,0857, leverage 48,99 (= 101,9 / 2,08). Chạm replay nến 55/57/61: REJECTED `obstacle_before_2r`. Pipeline công thức (engine thật): 2 chạm, 2 REJECTED `obstacle_before_2r`, 0 READY.

**Chưa kiểm chứng / giới hạn:**
- Không tín hiệu nào READY với cấu hình repository: phí `null` (RISK-014), `quote.max_age_seconds: null` (Q-074), ATR parity UNVERIFIED (SWING-017). READY chỉ có với công tắc mô phỏng ghi rõ trong `tests/signal_fixtures.py`.
- Quote live chưa có (Q-074); runtime (nhịp chạy, đồng hồ ở rìa, cập nhật run tới nến đóng mới nhất) – Context 11.
- Gửi Telegram / chống gửi trùng khi gửi / trạng thái NOTIFIED – Context 09.
- E2E dữ liệu thật không chạy lại riêng cho Signal: mọi chạm của dữ liệu thật là chạm theo mô hình nến → luôn `observation_not_live_quote` hoặc REJECTED (kết quả Risk ở Prompt #14 không đổi).
- Python 3.11 (Q-096).

---

## 2026-11-20 – Context 07, Prompt #14 – Review, kiểm thử sâu & nghiệm thu Risk Engine

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5. Coverage, mypy/pyright: repository không cấu hình – **NOT_RUN**.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS** – **1921 passed, 0 failed, 0 error, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (test cũ, không từ Risk), 425 s |
| Risk, warning = lỗi | `pytest tests/test_risk_*.py -W error` | 0 | **PASS** – **179 passed** |
| Entry, warning = lỗi | `pytest tests/test_entry_*.py -W error` | 0 | **PASS** – **188 passed** (không đổi) |
| Lint / format | `ruff check .` / `ruff format --check .` | 0 / 0 | **PASS** / **PASS** (277 file) |
| Khoảng trắng | `git diff --check` | 0 | **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | – | **NOT_RUN – MT5 LIVE: UNVERIFIED** (Risk không gọi MT5) |

So với Prompt #13 (1893/6): +28 test (`tests/test_risk_review.py`). 1 test cũ đổi kỳ vọng (TEST_BUG của #13, xem T1). Không test nào bị xóa, skip hay xfail. Market Data/Swing/Dow/Trendline/Entry: không file code nào bị sửa.

**Lỗi tìm thấy và đã sửa** (tái hiện trước khi sửa; test hồi quy trong `tests/test_risk_review.py`):

| # | Loại / mức | Vị trí | Bằng chứng trước sửa | Sửa | Test |
|---|---|---|---|---|---|
| R1 | CODE_BUG / P1 | `risk/engine.py` `_Assessment.run` | Quote 50 giờ sau nến 51 (17 nến H1 đã đóng, gồm nến 61 chuyển Dow sang TRANSITION) vẫn được đánh giá trên trạng thái nến 51 → **VALID** | Nến đã xử lý đóng trong (`state_as_of`, `window_start`] → `touch_state_stale` (ENTRY-007, RISK-008; D-017 (i) được chủ dự án chấp nhận) | `test_r1_*` (5) |
| R2 | CONTRACT / P3 | `risk/models.py` `plan_id` | Cấu hình Dow khác (`prior_protection`) → cùng `plan_id`, nội dung plan khác | `plan_id` gồm hash cấu hình Dow + tham số Swing | `test_r2_another_dow_configuration_gives_another_plan_id` |
| R3 | CONTRACT / P2 | `risk/engine.py` `_input_problems` | Entry run (Dow `updated_protection`) + Dow run `prior_protection` cùng nến → engine **không** bị chặn | So identity snapshot Entry (`dow_params_hash`, `swing_params_hash`) với Dow run → `entry_dow_params_mismatch` / `entry_swing_params_mismatch` | `test_r3_dow_run_with_other_parameters_than_the_entry_run_blocks` |
| T1 | TEST_BUG | `test_risk_replay.py` (Prompt #13) | Test "chạm sau cuối tuần" khẳng định VALID; thực tế 50 giờ sau nến 51 không phải cuối tuần trong lịch fixture | Đổi thành `test_quote_long_after_the_state_close_never_uses_the_old_state` (kỳ vọng `touch_state_stale`); cuối tuần thật ở `test_r1_weekend_between_state_and_quote_is_not_stale` | – |

**Ma trận kiểm thử biên bổ sung** (kỳ vọng tính tay, fixture viết tay + engine thật):

| Nhóm | Bằng chứng |
|---|---|
| 5.1 SL / tick | BUY/SELL đối xứng (#13); HL chưa xác nhận, Protected bị phá, không có pivot (#13); buffer do ATR / spread / tick chi phối (#13); làm tròn sát biên + nhiễu float (#13); tick 0,1 (GEN-02: SL 96,5, TP_2R 102,8, TP 104,6); tick 0 / âm / NaN → `SymbolSpecification` từ chối; spec khác tick → engine BLOCKED |
| 5.2 Vùng / khoảng rủi ro | Vùng đảo ngược → `TouchEvent` từ chối; vùng không khớp `executable_band` → `inputs_inconsistent` (#13); SL **đúng 4·ATR** (ATR 2,3075, khoảng 9,23) qua, **vượt 1 tick** (ATR 2,305, giới hạn 9,22) → `sl_exceeds_max_atr`; spread đúng 0,15·ATR qua; ba nguồn Entry (#13) |
| 5.3 TP / R:R / chi phí | R:R đúng 2 với nhiễu float (#13); `TP_ext` đúng 2,5R (#13); `TP_ext = TP_4R` → TP_EXTENDED (không phải cap); bất biến: thêm phí/slippage không bao giờ tăng R:R net (lưới 4 × 4, BUY/SELL); TP xa hơn không giảm R:R gross; giá vào lệch lưới vẫn giữ `SL < E < TP_2R ≤ TP ≤ TP_4R` và ≥ 2R; phí thiếu → loại (#13) |
| 5.4 Thị trường / dữ liệu | Dow TRANSITION (#13); H4 UNAVAILABLE tại nến trạng thái → `dow_not_aligned`; spread NaN / inf / âm → `spread_invalid`; ATR 0 / NaN / âm (#13); trạng thái cũ (R1): quote đúng lúc nến kế đóng → cũ, quote trong nến đang hình thành → hợp lệ, cuối tuần thật (nến thứ Sáu cuối → quote Chủ nhật 13:00) → VALID, quote thứ Hai sau nến đầu tuần → cũ; `confirmed_at` đúng bằng thời điểm đánh giá (L3 xác nhận ở nến 57 dùng được tại 57, không tại 56 – #13) |
| 5.5 Replay / restart | Entry chạy từng nến (`EntryEngine.update` trên dữ liệu cắt dần 45 → 69 nến) = batch → cùng chạm, cùng plan; restart JSON, dữ liệu cắt = toàn lịch sử, deterministic (#13); RISK-018 với thành viên tạo ở nến 54 và 57 (ATR 4,1286 của nến 57, SL 96,46) |
| Context 08 | Plan VALID BUY/SELL đưa thẳng vào `compute_futures_leverage(side, worst_entry, sl_price)` không cần tính lại (= entry / \|entry − SL\| với 5/5 USDT) |

**E2E offline với engine thật** (bars viết tay → Swing → Dow → Trendline → Entry → Risk): BUY ACCEPTED và SELL ACCEPTED (kịch bản E và bản đối xứng, phí khai báo 0 trong test); REJECTED do cản trước 2R (5 chạm replay), cost model thiếu phí (config repo), Dow TRANSITION, trạng thái cũ, ATR/spread hỏng, ứng viên không còn hiệu lực, SL/TP chạm trước. Không có setup nào bị loại vì `net_rr_below_min`: theo RISK-005/006 TP không bao giờ dưới `TP_2R`, setup không đạt 2R là setup có cản trước 2R.

**E2E dữ liệu thật `data/raw`** (script tạm ngoài repo, chỉ đọc), chạy lại sau sửa: kết quả **giống hệt** Prompt #13 – 40 486 nến H1, 602 ứng viên, 151 chạm; config repo 151 REJECTED (`cost_model_incomplete` 151, `obstacle_before_2r` 144, `sl_exceeds_max_atr` 74, `sl_tp_reached_before_entry` 11); phí 0 (chỉ kiểm thử) 3 VALID với cùng giá; không chạm nào `touch_state_stale` (mô hình nến luôn đọc nến ngay trước); chạy hai lần giống hệt; Risk 151 chạm ~5,4–6,0 s.

**Chưa kiểm chứng / giới hạn:** MT5 LIVE, ATR parity SWING-017 (live alert tắt); độ tươi quote (Q-074); phí thật chưa nhập; trùng setup qua restart cần Signal Store (Q-004); mô phỏng khớp sau khi vào (Context 10); runtime phải cập nhật Entry/Dow tới nến đóng mới nhất trước khi đánh giá quote (R1 chỉ phát hiện trên các nến đã có trong run); Python 3.11 (Q-096).

---

## 2026-11-19 – Context 07, Prompt #13 – SL / TP / Risk Engine V1.1 (triển khai)

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5. Coverage, mypy/pyright: repository không cấu hình – **NOT_RUN**.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS** – **1893 passed, 0 failed, 0 error, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (test cũ, không từ Risk) |
| Risk, warning = lỗi | `pytest tests/test_risk_*.py -W error` | 0 | **PASS** – **151 passed** |
| Lint / format | `ruff check .` / `ruff format --check .` | 0 / 0 | **PASS** / **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | – | **NOT_RUN – MT5 LIVE: UNVERIFIED** (Risk không gọi MT5) |

So với Prompt #12 (1734/6): +159 test (151 trong `tests/test_risk_*.py`, +8 module trong `test_project_structure.py`). Không test cũ nào bị xóa, skip, xfail hay sửa kỳ vọng. Lần chạy toàn bộ giữa chừng (trước khi thêm `test_risk_pipeline.py` và test MINOR): 1886 passed / 6 skipped.

| File | Test | Nội dung |
|---|---|---|
| `test_risk_pricing.py` | 31 | buffer (RISK-001), làm tròn + hướng (RISK-010/016, lý do TP_2R ra xa Entry), giá vào bất lợi nhất (RISK-003), mô hình chi phí BUY/SELL, phí theo tỷ lệ (RISK-014), không đếm spread hai lần, ngưỡng R:R (RISK-004) |
| `test_risk_levels.py` | 23 | pivot SL muộn nhất / strict / chưa xác nhận / SL-04 / dự phòng / Protected bị phá (RISK-001/015), SELL (RISK-002), cửa sổ 300 nến + không pivot tương lai (RISK-009), cản gồm đúng TP_2R + MINOR không tính (RISK-011), L và TP mở rộng / đúng 2,5R / < 2,5R / chặn 4R / làm tròn về phía Entry (RISK-006/012/016) |
| `test_risk_engine.py` | 26 | plan BUY/SELL tính tay, phí ≠ 0, config repo → `cost_model_incomplete`, spread > 0,15 ATR, spread đẩy `entry_low` đúng bằng HL, trùng setup, SL > 4 ATR + spread đúng giới hạn, ATR hỏng, cản trước 2R (5 chạm replay), cả ba nguồn, ENTRY-005/RISK-017 (BUY + SELL phía Ask), ứng viên hủy / hết hạn, Dow TRANSITION, đầu vào chuỗi khác / thiếu nến / vùng không khớp / ứng viên lạ / trạng thái không phải nến, RISK-018 |
| `test_risk_replay.py` | 11 | dữ liệu cắt tại lần chạm = toàn lịch sử (3 điểm), mức xác nhận sau lúc tạo không vào, deterministic, restart từ `EntrySnapshot` JSON (3 điểm), không sửa tầng trước + plan bất biến, gap không nến giả, chạm sau cuối tuần |
| `test_risk_pipeline.py` | 6 | ReplayMarketDataSource → MarketDataService → Swing → Dow → Trendline → Entry → Risk (chuỗi công thức): bất biến thời gian, giới hạn RISK-008, config repo loại hết, deterministic, prefix = full |
| `test_risk_leverage.py` | 14 | LEV-002 tính tay (3002/2996 → 3002/6), SHORT, margin ≠ loss, đầu vào lỗi, settings, config, không liquidation/lệnh |
| `test_risk_safety.py` | 40 | không MT5/mạng/sàn/Telegram/tầng sau, không ghi file, tầng trước không import Risk, config LOCKED (11 giá trị bị từ chối, khóa thiếu), slippage/phí cấu hình được, rule ID trong docstring |

**Lỗi tìm thấy và đã sửa:**

| # | Loại / mức | Vị trí | Bằng chứng trước sửa | Sửa | Test |
|---|---|---|---|---|---|
| R1 | CODE_BUG / P2 | `risk/engine.py` `_members` | Ứng viên bị hỏng sau hợp đồng (ATR NaN) → `EntryCandidate.at()` dựng lại bản cũ và ném `ValueError` → `assess` crash | Bắt lỗi → `inputs_inconsistent` (`candidate_invalid`), fail closed | `test_corrupted_candidate_record_fails_closed_instead_of_crashing` |
| T1 | TEST_BUG | `test_risk_engine.py` | Tiêm ATR NaN bằng `dataclasses.replace` – bị hợp đồng Entry chặn trước khi tới Risk | Kiểm cả hai: hợp đồng chặn, và lớp phòng vệ Risk trên đối tượng hỏng (run cắt ở nến 54) | `test_risk_008_invalid_atr_cannot_enter_and_is_rejected_if_corrupted` |
| T2 | TEST_BUG | `test_risk_pipeline.py` | Kỳ vọng ≥ 3 chạm trên chuỗi công thức; thực tế 2 | Kỳ vọng giá trị thật (2 chạm, đều `obstacle_before_2r`) | `test_pipeline_assesses_every_touch` |

**Ví dụ tính tay** (fixture `tests/risk_fixtures.py`; tick 0,01, spread 0,30, slippage 1 tick, phí khai báo 0 trong test):

| | BUY (hợp lưu TL ∩ retest) | SELL (đối xứng) |
|---|---|---|
| Vùng / giá vào bất lợi nhất | Ask [97,575; 98,4] / 98,4 | Bid [101,9; 102,725] / 101,9 |
| Pivot SL / buffer / SL | HL 97,5 / 0,9786 / 96,52 | LH 103 (LH 102,5 nằm trong vùng) / 0,9786 / 103,98 |
| Risk net / TP_2R / TP_4R | 1,90 / 102,22 / 106,02 | 2,10 / 97,68 / 93,48 |
| Cản trước 2R / L | không / 105 | không / 95 |
| TP / quy tắc / R:R net | 104,60 / TP_EXTENDED / 3,2526 | 95,40 / TP_EXTENDED / 3,0857 |
| Trạng thái với config repo | REJECTED `cost_model_incomplete` | REJECTED `cost_model_incomplete` |

Từ chối có lý do: chạm replay nến 55 (vùng 2/3 leg 2): E 103,5667, SL 96,36, TP_2R 118,04, cản 105 / 109 / 113 → `obstacle_before_2r`. Chạm sau nến 52 (vùng hợp lưu nến 53): nến 52 high 113 ≥ TP 104,60 → `sl_tp_reached_before_entry` (TP).

**E2E dữ liệu thật `data/raw`** (script tạm ngoài repo, chỉ đọc; Swing/Dow/Trendline/Entry thật + Risk):
- **Toàn lịch sử** (40 486 nến H1, 10 637 nến H4): 602 ứng viên, **151 chạm** theo mô hình nến (khớp Prompt #12); các tầng trước 382 s; Risk `assess_many` 151 chạm **5,4 s**; chạy hai lần giống hệt.
  - Config repo (`fees: null`): **151 REJECTED**, 0 VALID. Lý do (một plan có thể nhiều lý do): `cost_model_incomplete` 151, `obstacle_before_2r` 144, `sl_exceeds_max_atr` 74, `sl_tp_reached_before_entry` 11.
  - Phí khai báo 0 (**chỉ để kiểm thử**, không phải giá trị cấu hình): 3 VALID / 148 REJECTED – BUY CORRECTION_ZONE (E 1729,23, SL 1724,45, TP 1738,87, TP_2R, R:R 2,00, SL 1,04 ATR); BUY TRENDLINE_INTERACTION (E 1909,41, SL 1885,16, TP 1957,98, TP_2R, R:R 2,00, SL 3,14 ATR); SELL HL_LH_RETEST (E 1934,70, SL 1938,34, TP 1920,06, TP_4R_CAP, R:R ≈ 4,0, SL 1,05 ATR).
  - Quy tắc TP: TP_2R 135, TP_EXTENDED 12, TP_4R_CAP 4. Pivot SL: 151/151 nhánh STRUCTURAL (nhánh dự phòng Protected không bao giờ dùng – Q-107). Khoảng SL / ATR: trung vị 3,97, tối đa 17,88.
- **3 000 nến H1 cuối**: 30 ứng viên, 5 chạm, 5 REJECTED (`obstacle_before_2r` 5, `sl_exceeds_max_atr` 3; config repo thêm `cost_model_incomplete`).
- Quan sát (không phải kết luận lợi nhuận – GEN-05; không được dùng để chỉnh tham số – TP-06): phần lớn chạm bị loại vì có đỉnh/đáy Structural trước 2R.

**Chưa kiểm chứng / giới hạn:**
- MT5 LIVE: UNVERIFIED. ATR parity SWING-017: UNVERIFIED → live alert tắt.
- Phí thật chưa có → không plan nào VALID với config repo (đúng RISK-004/RISK-014).
- Quote live: chặn do Q-074 ở tầng chạm; Risk không tự chọn ngưỡng tuổi quote.
- Trùng setup qua restart: Risk chỉ nhận danh sách `alerted`; lưu bền là Context 08 (Q-004).
- Mô phỏng khớp / SL / TP sau khi vào và nến chạm trong mô hình nến: Context 10.
- Hàm leverage chưa gắn vào tín hiệu (Context 08); hiển thị (Context 09, Q-100); giá Entry (Q-099).
- D-017 PROPOSED (Q-106); Python 3.11 (Q-096); coverage / type check không cấu hình.

---

## 2026-11-19 – Context 06, Prompt #12 – Review, kiểm thử & nghiệm thu Entry Zone Engine

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5. Coverage, mypy/pyright: repository không cấu hình – **NOT_RUN**.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS** – **1734 passed, 0 failed, 0 error, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (test cũ, không từ Entry), 375 s |
| Entry, warning = lỗi | `pytest tests/test_entry_*.py -W error` | 0 | **PASS** – **188 passed** |
| Lint / format | `ruff check .` / `ruff format --check .` | 0 / 0 | **PASS** / **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | – | **NOT_RUN – MT5 LIVE: UNVERIFIED** (Entry không gọi MT5) |

So với Prompt #11 (1687/6): +47 test (45 `tests/test_entry_review.py`, 1 pipeline incremental, 1 cấu trúc). 5 test cũ đổi kỳ vọng theo ENTRY-013 (chủ dự án quyết định, DEC-ENTRY-002) – giá trị mới tính tay. Không test nào bị xóa, skip hay xfail.

**Lỗi tìm thấy và đã sửa** (tái hiện trước khi sửa; test hồi quy trong `tests/test_entry_review.py`):

| # | Loại / mức | Vị trí | Bằng chứng trước sửa | Sửa | Test |
|---|---|---|---|---|---|
| R1 | CONTRACT_MISMATCH / P1 | `engine._input_problems` | Trendline run của chuỗi khác (một Close đổi 0,05) nhưng cùng số nến, symbol, mốc → được chấp nhận | So hash chain nến H1 (từ mốc) với `snapshot.chain` của Dow và Trendline → `*_series_mismatch` | `test_r1_*` |
| R2 | CODE_BUG / P2 | `touch.TouchObservation.from_closed_bar`, `TouchEvent` | Chạm theo nến ghi `observed_at` = giờ **mở** nến (ghi lùi thời điểm) | `observed_at` = giờ đóng nến; thêm `window_start`, `window_end`, `price_basis`; ràng buộc thời gian | `test_r2_*` (3) |
| R3 | CODE_BUG / P2 | `touch.evaluate_touch` | Quan sát dựng tay `usable=True` với spread âm / NaN → `ValueError` / `AssertionError` làm hỏng `detect_touches` | Kiểm tra trong `__post_init__`, chuyển `usable=False` (`observation_invalid_prices`) | `test_r3_*` (7) |
| R4 | CODE_BUG / P3 | `models.LegRef`, `eligibility.leg_from` | Leg UP có end ≤ start / độ dài 0 không bị từ chối | `LegRef` từ chối; `leg_from` → None (không ứng viên) | `test_r4_*` (2) |
| G1 | Thiếu chức năng / P1 cho live | `engine` | Không resume được: mỗi lần chạy phải replay từ mốc (~400 s toàn lịch sử); không có test restart từ trạng thái serialize | `EntryEngine.update` incremental + `EntrySnapshot` JSON; `analyze_entries` dùng chung đường code | `test_g1_*` (16), `test_pipeline_incremental_*` |
| T1 | TEST_BUG | test tick 0.25 mới viết | Kỳ vọng có ứng viên; thực tế dung sai equal 0,5 làm L2 thành EL (DOW-11) nên không có đường | Sửa test: tick 0,1 có ứng viên, tick 0,25 không | `test_gen_02_other_tick_sizes` |

**Ma trận nghiệm thu bổ sung** (kỳ vọng tính tay):

| Nhóm | Bằng chứng |
|---|---|
| A. Unit | Leg sai chiều / độ dài 0 / pivot sai thứ tự bị từ chối; quan sát NaN, inf, spread âm, Ask < Bid, giá âm, thiếu spread → `NOT_EVALUATED`; spread nến 0 → `h = max(0.10·ATR, 2·tick)`; tick 0,1 / 0,25 |
| B. Integration | Swing/Dow/Trendline **thật** (chuỗi công thức) + MarketDataService, dữ liệu theo khối 60 nến, restart JSON ở nến 360 → kết quả cuối = batch (ứng viên, sự kiện, bản ghi) |
| C. Regression | Toàn bộ test Market Data / Swing / Dow / Trendline không đổi; không file nào ngoài `strategy/entry/` bị sửa trong code |
| D. Replay / deterministic | Incremental từng nến (mỗi bước chỉ dữ liệu có tại lúc đó) = batch ở mọi nến; restart JSON ở 5 điểm cắt = batch; round-trip snapshot chính xác; lịch sử đổi → `history_changed_since_snapshot`; snapshot vượt dữ liệu / identity khác → BLOCKED; 6 kiểu sửa snapshot → `snapshot_inconsistent`; JSON hỏng / NaN → `EntrySnapshotError`; nến H4 trễ không viết lại quyết định đã có; tuần DST US/EU trong vòng đời ứng viên (hết hạn vẫn 12 nến thực, `h4_as_of <= created_at`) |
| E. Adversarial | Nến đảo thứ tự / trùng không tạo được `CandleSeries`; pivot đã thấy nhưng chưa xác nhận (H2 nến 52, xác nhận 54) không được dùng ở nến 53; râu vượt H1 với Close bằng H1 → không đường, ứng viên dời sang nến 52; phá Protected HL ngay trên nến chạm (61): chạm ghi nhận trong nến, ứng viên hủy lúc đóng nến, không gì sống sau đó; quote đi qua vùng giữa hai lần quan sát → không chạm |

**E2E dữ liệu thật `data/raw`** (script tạm ngoài repo, chỉ đọc):
- **Toàn lịch sử** (40 486 nến H1, 10 637 nến H4, READY), chạy lại sau sửa đổi:
  - **602 ứng viên** (Prompt #11: 472):
    - theo nguồn: CORRECTION_ZONE 324 (không đổi), HL_LH_RETEST 143 (từ 78), TRENDLINE_INTERACTION 135 (từ 70) – tăng do ENTRY-013 tạo lại trendline/retest theo leg mới;
    - theo chiều: BUY 464, SELL 138;
    - kết thúc: EXPIRED 404, CANCELLED 198.
  - Lý do kết thúc: `expired_12_h1_bars` 404, `trendline_filter_invalid` 135, `structural_leg_replaced` 48, `data_gap` 11, `h1_h4_alignment_lost` 10, `retest_pivot_replaced` 8, `protected_structure_broken` 5.
  - Nến đủ điều kiện: 3 583 / 40 486 (không đổi – điều kiện tạo không đổi).
  - **151 chạm** theo mô hình nến (Prompt #11: 125): CZ 108, TL 22, HL 13, **hợp lưu** TL ∩ CZ 7, TL ∩ CZ ∩ HL 1 (lần đầu thấy hợp lưu được chạm trên dữ liệu thật).
  - `h`: trung vị 0,613; 595/602 do 0,10·ATR, 7 do 2·spread.
  - Chạy hai lần: giống hệt. Thời gian batch: 344 s (~8,5 ms/nến; gồm kiểm tra hash chain + snapshot).
- **Prefix (no repaint)** trên 3 000 nến cuối, 4 điểm cắt (5 / 15 / 23 / 26 ứng viên): giống hệt `state_at(T)` (chạy ở #11; điều kiện tạo và hủy không đổi ở #12).
- **Restart từ snapshot** trên 3 000 nến cuối: checkpoint ở nến 1 000 và 1 070 (0,43–0,49 MB JSON) → tiến trình mới tiếp tục trên dữ liệu đầy đủ → ứng viên, sự kiện, bản ghi **giống hệt** batch (2,7–3,2 s cho ~2 000 nến còn lại).
- **Incremental**: thêm một nến mới (máy giữ trong bộ nhớ) mất 0,05 s.

**Chưa kiểm chứng / giới hạn:**
- MT5 LIVE: UNVERIFIED. ATR parity SWING-017: UNVERIFIED → live alert tắt.
- Quote live: chặn do Q-074 (`FRESHNESS_UNKNOWN`), đúng yêu cầu "không suy đoán ngưỡng tuổi".
- ENTRY-005 "SL/TP lý thuyết bị chạm trước khi vào": thuộc Context 07.
- Exactly-once qua restart: `TouchLedger` + `EntrySnapshot` chỉ là giá trị serialize; lưu bền là việc của runtime (Context 08, Q-004).
- Giá MT5 XAUUSD ≠ Binance XAUUSDT: không quy đổi (Q-105).
- Python 3.11 (Q-096); coverage / type check không cấu hình.

---

## 2026-11-18 – Context 06, Prompt #11 – Entry Zone Engine V1.1 (triển khai)

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5. Coverage: không đo.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS** – **1687 passed, 0 failed, 0 error, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (đều từ test cũ, không từ Entry), 153 s |
| Entry, warning = lỗi | `pytest tests/test_entry_*.py -W error` | 0 | **PASS** – **142 passed** |
| Lint / format | `ruff check .` / `ruff format --check .` | 0 / 0 | **PASS** / **PASS** (255 file, gồm khối Python trong Markdown) |
| MT5 integration | `pytest --run-mt5 tests/integration` | – | **Không chạy – MT5 LIVE: UNVERIFIED** (Entry không gọi MT5) |

So với Prompt #10 (1536/6): +151 test (142 trong `tests/test_entry_*.py`, +9 module trong `test_project_structure.py`). Không test cũ nào bị xóa, skip, xfail hay sửa kỳ vọng.

**Lỗi tìm thấy trong lúc làm và đã sửa trước bàn giao:** lần chạy toàn bộ đầu tiên có **1 FAIL**: `test_trading_safety.py::test_no_mt5_trading_function_anywhere_in_repository`. Nguyên nhân: `tests/test_entry_safety.py` liệt kê tên hàm lệnh MT5 làm chuỗi để cấm, và quét toàn repo bắt được chính các chuỗi đó. Đã bỏ các tên đó khỏi test Entry (quét toàn repo đã bao phủ `strategy/entry/`), chạy lại: PASS.

**Ma trận test (kỳ vọng tính tay, `tests/entry_fixtures.py`):**

| Nhóm | Bằng chứng |
|---|---|
| A. Lọc H4/H1 | H4 UP + H1 UP → chỉ BUY; gương DOWN → chỉ SELL; H4 ngược H1 → 0 ứng viên (`h4_DOWN_not_UP`); UNDETERMINED/TRANSITION → 0; H4 warm-up / H4 trễ → `h4_unavailable:...`; H4 vào TRANSITION lúc 14:00 → hủy đúng ở nến H1 đóng 14:00 (nến 13:00 vẫn thấy nến H4 10:00) |
| B. CORRECTION_ZONE | Nến 51: leg 97→109, vùng 1/3 [104.4, 105], 1/2 [102.4, 103.6], 2/3 [101, 101.6] (cắt theo hành lang); leg mới 97.5→113: 107.8333…, 105.25, 102.6667 (không làm tròn); SELL gương; không Fibonacci; hồi < 1/3 không chạm vùng nào và Dow vẫn UP; ứng viên hết hạn đúng nến tạo + 12 |
| B. HL_LH_RETEST | Retest L2 97.5 → [96.9, 98.1], pivot xảy ra nến 49, xác nhận close nến 50, ứng viên close nến 51; HL gần nhất (97.5) ≠ Protected (97); HL mới (L3 103) → ứng viên mới; SELL dùng LH |
| B. TRENDLINE | Vùng theo đường 97 + 0.125·(i − 45) ± 0.6 tại nến 52 và 60; không ứng viên khi chỉ có đường INACTIVE / candidate (nến 48–50); đường v3 thay v2 → hủy `trendline_filter_invalid`, ứng viên mới cho v3 |
| C. Vòng đời | Ba nguồn cùng tồn tại ở nến 51; nguồn độc lập (nến 54 chỉ CZ, nến 57 chỉ HL); không tạo lại tham chiếu (ENTRY-011); phá Protected → hủy ở chính nến phá; hết hạn 12 nến thực qua cuối tuần (> 48 h đồng hồ); không ứng viên trong warm-up; gap dài → hủy `data_gap` tại giờ mở nến sau gap, gap 3 h không hủy |
| C. Chạm | Biên trên/dưới BUY (dải Ask = vùng + 0.30) và SELL (dải Bid); gap qua không tính; quote đã trong vùng = chạm đầu; hợp lưu TL ∩ HL = [97.275, 98.1]; h = 6 → 3 tập tối đa {TL, CZ, HL}, một chạm = một sự kiện; quote `FRESHNESS_UNKNOWN`/`STALE`/`CLOCK_SKEW`/`MISSING` → không đánh giá; quan sát cũ hơn trạng thái, vùng không thuộc nến hiện tại, cơ sở giá `last` → `NOT_EVALUATED`; TREND-002 Close trên đường → không chạm; id sự kiện không phụ thuộc quote; polling/restart (`TouchLedger.from_dict`) không trùng; replay theo nến: chạm ở nến 55, 55, 57, 61 |
| D. An toàn | Prefix (dữ liệu cắt ở 11 điểm) = `state_at`; cache cấu trúc Dow = gọi trực tiếp mọi nến; symbol XAGUSD; đầu vào lệch (symbol, tick, khung H4, trendline của chuỗi khác, trendline BLOCKED) → BLOCKED; quét tĩnh: không MT5/Telegram/Binance/ccxt/mạng/tầng sau/ghi file; cấu hình LOCKED (15 giá trị sai bị từ chối, thiếu khóa, phân số dạng số thực) |
| Pipeline | Swing/Dow/Trendline **thật** trên chuỗi công thức đóng (biên độ H1 6, H4 15 – không giống thị trường): cả ba nguồn xuất hiện, điều kiện LOCKED đúng ở mọi ứng viên, chạy lặp giống hệt, prefix 200/320/450/600 nến = `state_at` |

**E2E dữ liệu thật `data/raw`** (script tạm ngoài repo, chỉ đọc; ReplayMarketDataSource → MarketDataService → Swing/Dow H1 + H4 → Trendline H1 → Entry → chạm mô hình nến):
- Toàn bộ lịch sử: **40 486** nến H1, **10 637** nến H4, trạng thái READY.
- **472 ứng viên**:
  - theo nguồn: CORRECTION_ZONE 324, HL_LH_RETEST 78, TRENDLINE_INTERACTION 70;
  - theo chiều: BUY 360, SELL 112;
  - kết thúc: EXPIRED 323, CANCELLED 149.
- Lý do kết thúc:

  | Lý do | Số |
  |---|---|
  | `expired_12_h1_bars` | 323 |
  | `trendline_filter_invalid` | 93 |
  | `structural_leg_replaced` | 48 |
  | `data_gap` | 9 |
  | `h1_h4_alignment_lost` | 8 |
  | `protected_structure_broken` | 5 |

- **24** ứng viên trendline/retest kết thúc vì `structural_leg_replaced` và theo ENTRY-011 không quay lại → bằng chứng cho Q-104.
- Nến đủ điều kiện: 3 583 / 40 486. Lý do thường gặp: `h1_trend` 19 061, `trend_filter` 14 021, H4 TRANSITION 9 181, H4 ngược chiều 2 612, `h4_unavailable` 318.
- `h`: trung vị 0,629; 467/472 do 0,10·ATR quyết định, 5 do 2·spread.
- **125 chạm** (mô hình nến): CZ 116, TL 5, HL 4. Không có hợp lưu nào được chạm trên dữ liệu thật.
- Chạy hai lần: giống hệt.
- Prefix (no repaint) trên 3 000 nến cuối: phục vụ lại dữ liệu cắt tại `T` qua MarketDataService và chạy lại cả pipeline. 4 điểm cắt chia lịch sử ứng viên (5 / 15 / 23 / 26 ứng viên) – **giống hệt** `state_at(T)`.
- Thời gian:
  - 3 000 nến: `analyze_entries` 4,6 s (~1,5 ms/nến);
  - toàn lịch sử: 409 s (~10 ms/nến), chủ yếu do `TrendlineRunResult.state_at` O(số đường) mỗi nến (Context 05) → Context 10.

**Chưa kiểm chứng / giới hạn:**
- MT5 LIVE: UNVERIFIED. ATR parity SWING-017: UNVERIFIED → live alert tắt.
- Chạm bằng quote live: chưa thể (Q-074 – mọi quote là `FRESHNESS_UNKNOWN`).
- ENTRY-005 "SL/TP lý thuyết bị chạm trước khi vào": chưa hiện thực (cần Risk – Context 07).
- Exactly-once qua restart: không hứa (Signal Store – Context 08).
- Python 3.11 (Q-096). Hiệu năng backtest dài (Context 10).

---

## 2026-11-17 – Context 05, Prompt #10 – Review, kiểm thử & nghiệm thu Trendline Engine

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5. Coverage: không đo.

| Kiểm tra | Lệnh | Exit | Kết quả |
|---|---|---|---|
| Toàn bộ | `pytest` | 0 | **PASS** – **1536 passed, 0 failed, 0 error, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (đều từ test cũ ngoài Swing/Dow/Trendline), 488 s |
| Trendline, warning = lỗi | `pytest tests/test_trendline_*.py -W error` | 0 | **PASS** – **180 passed** |
| Lint / format | `ruff check .` / `ruff format --check .` | 0 / 0 | **PASS** / **PASS** (238 file) |
| MT5 integration | `pytest --run-mt5 tests/integration` | – | **Không chạy – MT5 LIVE: UNVERIFIED** (Trendline không gọi MT5) |

So với Prompt #09 (1495/6): +41 test (`tests/test_trendline_review.py`). Không test cũ nào bị xóa, skip, xfail hay sửa kỳ vọng. Không có lỗi tồn tại từ trước Prompt #10.

**Kiểm toán:**
- Đối chiếu từng nhánh của `machine.py` (5 bước/nến), `engine.py` (kiểm tra đầu vào, resume, `state_at`, `_trend_after`), `geometry.py`, `filters.py`, `snapshot.py` với TL-01…06, TREND-001…011, DOW-22 và D-015.
- **Không phát hiện sai logic chiến lược, look-ahead hay repaint.**

**Lỗi tìm thấy và đã sửa** (tái hiện thực tế trước khi sửa; test hồi quy trong `tests/test_trendline_review.py`):

| # | Mức | File / hàm | Bằng chứng trước sửa | Sửa | Test |
|---|---|---|---|---|---|
| R1 | P2 | `geometry.side_of`, `line_value`, `assess_touch` | `side_of(inf, …)` → `OverflowError`; `side_of(nan, …)` → "cannot convert float NaN"; `line_value(nan, …)` → trả `nan` âm thầm | Kiểm tra hữu hạn, ném `ValueError` rõ ràng | `test_r1_*` (9) |
| R2 | P1 | `snapshot.snapshot_problems` (+ `engine._bar_problems`) | Snapshot có neo của v2 bị sửa (`anchor_1_price` 50) vẫn resume READY, cho v2 BROKEN thay vì SUPERSEDED như batch → lịch sử khác sau restart | Đối chiếu neo với swing đã dùng (3 pivot liên tiếp, giá, nến, nhãn, nến xác nhận, id, đường = ứng viên) và Close phá / Close gây phá / `available_at` với nến thật → `snapshot_inconsistent` | `test_r2_*` (5) |
| R3 | P2 | `models.AnchorTriple`, `Trendline` | `TrendlineSnapshot.from_dict` nạp `break_close = NaN` | Model từ chối giá không hữu hạn → `TrendlineSnapshotError` | `test_r3_nan_price_in_snapshot_json_is_refused` |

**Ma trận bổ sung** (kỳ vọng tính tay):

| Nhóm | Bằng chứng mới |
|---|---|
| Uptrend / Downtrend | Phá đúng trên nến xác nhận pivot kế tiếp → vẫn sinh đường (bước 1 trước bước 2); sinh và bị phá cùng nến (giá trị 108.5, Close 105). Cả hai chiều. |
| Dow | BULL và BEAR không bao giờ cùng ACTIVE; bộ lọc không bao giờ qua khi TRANSITION/UNDETERMINED (mọi nến, 4 kịch bản) |
| Lifecycle | Snapshot JSON ở **mọi** nến của T, S, T-gương → resume = batch; dữ liệu đến theo khối (3 cách chia) = batch |
| Temporal | Tuần DST Mỹ 2026-03-08, EU 2026-03-29 / 2026-10-25, Mỹ 2026-11-01: khoảng giờ cuối tuần 50–53 h nhưng đường không đổi; H4/H1 qua DST: `h4_as_of` = nến H4 đóng gần nhất ≤ T, không bao giờ nến sau |
| Projection | Biên `bar_index_at` (open thuộc nến, close = open nến sau, giờ đóng cửa thứ Sáu → None, trước nến đầu → None); tick 0.25: Close đúng trên đường = ON, không phá |
| Input | Nến trùng / sai thứ tự không tạo được `CandleSeries` (engine không bao giờ nhận) |
| Integration | Prefix 200/400 nến của pipeline (H1, H4) = full `state_at(T)`; không bao giờ hai đường ACTIVE |

**E2E dữ liệu thật `data/raw`** (cùng script chỉ đọc của #09, chạy lại sau sửa đổi):
- Mọi số liệu đường / ứng viên / từ chối / tuổi đường / tỷ lệ qua lọc / căn chỉnh **giống hệt** Prompt #09 (so bằng `diff`).
- Replay từng nến 60 nến cuối: **0** sai khác, kết quả cuối == batch, chạy lặp giống hệt (H1, H4).
- Thời gian lần này: batch H1 1,26 s, `update` trung vị 679 ms. Chậm hơn #09 khoảng 3 lần ở **cả** batch lẫn update, nên đây là do tải máy khi đo. Hai kiểm tra mới chỉ duyệt ≤ vài trăm đường lúc resume.

**Chưa kiểm chứng / giới hạn:**
- MT5 LIVE: UNVERIFIED.
- ATR parity SWING-017: UNVERIFIED → live alert tắt.
- Python 3.11 (Q-096).
- Backtest từng nến O(n²) do hash chain (Context 10).
- `TOUCH` chưa thành sự kiện (Context 06).

---

## 2026-11-17 – Context 05, Prompt #09 – Trendline Engine V1.1 (triển khai)

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5. Coverage: không đo.

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Toàn bộ | `pytest` | **PASS** – **1495 passed, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (đều từ test cũ ngoài Swing/Dow/Trendline) |
| Trendline, warning = lỗi | `pytest tests/test_trendline_*.py -W error` | **PASS** – **139 passed**, 0 warning |
| Hồi quy an toàn / cấu trúc | `pytest tests/test_trading_safety.py tests/test_project_structure.py tests/test_trendline_pipeline.py` | **PASS** – 147 passed |
| Lint / format | `ruff check .` / `ruff format --check .` | **PASS** / **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | **Không chạy** (UNVERIFIED trong prompt này; Trendline không gọi MT5) |

So với Prompt #08 (1348/6): +147 = 139 test Trendline (`test_trendline_engine.py` 49, `test_trendline_geometry.py` 35, `test_trendline_temporal.py` 45, `test_trendline_pipeline.py` 10) + 8 module mới trong `test_project_structure.py`. Không test cũ nào bị xóa, skip hay sửa kỳ vọng. Market Data / Swing / Dow: không đổi logic (chỉ đổi chữ docstring Dow vì Q-101 đã duyệt).

**Phủ yêu cầu Prompt #09 §11** (BULL và BEAR = gương giá của cùng kịch bản, kỳ vọng tính tay trong `tests/trendline_fixtures.py`):

| Nhóm | Test tiêu biểu |
|---|---|
| A/B Dựng đường | cấu trúc hợp lệ, chưa phá H1/L1, Close phá, râu vượt hoặc Close **bằng** H1 (không phá, ứng viên hết hạn), neo EL/LL/EH/HH bị từ chối (TREND-008, biên epsilon 0.02/0.03), pivot chưa xác nhận, MINOR bị bỏ qua |
| C Dow | UP/DOWN: đường ACTIVE; TRANSITION: đường INACTIVE_DOW dù chưa bị phá; đường sinh trước khi Dow xác nhận → không bao giờ ACTIVE (TREND-009); đường ngược chiều sinh trong TRANSITION → INACTIVE; Protected HL đổi → đường không dựng lại; WARMING_UP → không qua lọc; Swing BLOCKED → BLOCKED |
| D Phiên bản | v1/v2/v3, thay đường (SUPERSEDED + `superseded_by`), `at(T)` giữ lịch sử, ≤ 1 đường ACTIVE mỗi chiều ở **mọi** nến, không trùng id, mọi đổi trạng thái có sự kiện + lý do, id deterministic |
| E Thời gian | cắt dữ liệu tại mọi nến = full `state_at(T)` (5 kịch bản), không repaint, TREND-005 không hồi tố, timestamp naive/tương lai bị từ chối, UTC, cuối tuần giữa hai neo (độ dốc theo chỉ số nến), nến thiếu, nến đang hình thành không thấy được, H4 chỉ nến đã đóng / H4 trễ → UNAVAILABLE, Swing/Dow trễ hoặc từ chuỗi khác (hash chain) → BLOCKED |
| Restart | incremental từng nến = batch; JSON snapshot round-trip + resume = batch; lịch sử đổi / pivot đổi / snapshot tự mâu thuẫn / file hỏng / danh tính khác → BLOCKED hoặc `TrendlineSnapshotError`; không ghi đè snapshot cũ hơn / run khác |
| F Tích hợp | ReplayMarketDataSource → MarketDataService → Swing → Dow → Trendline (H1 660 nến, H4 600 nến): mọi đường khớp nến/pivot/Dow, đường ACTIVE chỉ khi Dow cùng chiều, replay 120 nến cuối từng nến = batch; package không import MT5/Telegram/HTTP; chỉ phụ thuộc tầng dưới (ENG-13); quét toàn repo cấm hàm lệnh MT5 vẫn PASS |

**Lỗi tìm thấy khi viết test:** không có lỗi logic engine. 4 kỳ vọng test viết sai đã sửa sau khi đối chiếu tính tay:
- ứng viên ở nến 9 đã thành đường từ nến 7;
- log của đường bắt đầu bằng `CANDIDATE_OPENED`, vì đường dùng chung id với ứng viên;
- thời điểm H4 chưa UP phải sớm hơn;
- `now` giữa nến -9 nghĩa là nến cuối thấy được là -10.

Test an toàn toàn repo bắt được tên hàm lệnh viết dạng chuỗi trong một test mới → bỏ phần trùng, giữ kiểm tra import.

**End-to-end trên toàn bộ dữ liệu thật `data/raw`** (script tạm ngoài repo, chỉ đọc; không phải test tự động; warm-up 250, `updated_protection`):

| | H1 | H4 |
|---|---|---|
| Nến / pivot Structural | 40 486 / 1 322 | 10 637 / 344 |
| Trạng thái | READY | READY |
| Đường | 393 | 105 |
| Sinh ACTIVE / sinh INACTIVE | 155 / 238 | 45 / 60 |
| Dow lúc sinh INACTIVE | TRANSITION 169, UNDETERMINED 1, UP 32 và DOWN 36 (đường ngược chiều) | TRANSITION 36, UNDETERMINED 1, UP 10, DOWN 13 |
| Kết cục | BROKEN 117, SUPERSEDED 37, INACTIVE_DOW 239 | BROKEN 31, SUPERSEDED 14, INACTIVE_DOW 60 |
| Ứng viên BORN / EXPIRED | 393 / 293 | 105 / 79 |
| Neo bị từ chối | HH 341, LL 290, EH 3, thiếu pivot 2 | HH 88, LL 69, EL 1, thiếu pivot 2 |
| Tuổi đường ACTIVE (nến) | trung vị 35, tối đa 372 | trung vị 31, tối đa 197 |
| Batch | 0,39 s | 0,09 s |
| Replay từng nến 60 nến cuối | **0** sai khác, kết quả cuối == batch | **0** sai khác, == batch |
| `update` incremental | trung vị 173 ms | trung vị 159 ms |
| Chạy lặp | giống hệt | giống hệt |

- Trạng thái cuối: H1 DOWN, không đường ACTIVE; H4 TRANSITION.
- TREND-005 qua lọc (mẫu 3 096 nến H1): BUY 11 %, SELL 7,5 %.
- Căn chỉnh H1/H4 (mẫu): BUY ALIGNED 306 / MISALIGNED 1 619; SELL ALIGNED 159 / MISALIGNED 1 766.

Đây là mô tả hành vi, **không** phải bằng chứng lợi nhuận (GEN-05).

**Chưa kiểm chứng / giới hạn:**
- ATR parity MT5 (SWING-017) vẫn UNVERIFIED → live alert tắt.
- Chưa chạy MT5 thật trong prompt này.
- Python 3.11 (Q-096).
- Hiệu năng: `update` incremental tốn ~0,17 s trên 40k nến, chủ yếu do kiểm tra hash chain toàn tiền tố khi resume. Cùng lớp chi phí với Dow, nên backtest từng nến có độ phức tạp O(n²) (Context 10).
- `TOUCH` chưa được ghi thành sự kiện (Context 06 tính `h`).
- Diễn giải D-015 chờ Q-102.

---

## 2026-11-17 – Context 04, Prompt #08 – Review, kiểm thử & nghiệm thu Dow Engine

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5. Coverage: không đo (repo không cấu hình `pytest-cov`).

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Toàn bộ | `pytest` | **PASS** – **1348 passed, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (đều từ test cũ ngoài Swing/Dow), 237 s |
| Dow, warning = lỗi | `pytest tests/test_dow_*.py -W error` | **PASS** – **539 passed**, 0 warning |
| Hồi quy Market Data / Swing / an toàn | `pytest tests/test_swing_*.py tests/test_market_data_*.py tests/test_trading_safety.py tests/test_project_structure.py` | **PASS** – 354 passed |
| Lint / format | `ruff check .` / `ruff format --check .` | **PASS** / **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | **Không chạy** (UNVERIFIED trong prompt này) |

So với Prompt #07 (1304/6): +44 test (`tests/test_dow_review.py` 36, `tests/test_dow_pipeline.py` 8). Không test nào bị xóa/skip thêm; không kỳ vọng nào bị sửa để test pass.

**Kiểm toán (6 lớp):** đối chiếu từng nhánh `decide_on_pivot` / `decide_on_close` với DOW-01…06, DOW-11…22 và bảng TECHNICAL_SPEC §6.3; luồng `DowEngine.update` (kiểm tra đầu vào, resume, thứ tự sự kiện), `classifier`, `reaction`, `snapshot`, `settings`. **Không phát hiện sai logic Dow** so với rule LOCKED (nhãn, Protected HL/LH, FSM, Close strict, TRANSITION). Các điểm diễn giải vẫn là D-014 / Q-101.

**Lỗi tìm thấy và đã sửa** (test hồi quy fail trước khi sửa, pass sau khi sửa – `tests/test_dow_review.py`):

| # | File / hàm | Rule | Nguyên nhân | Sửa | Test |
|---|---|---|---|---|---|
| R1 | `engine.DowEngine.update` | SWING-012, fail closed (SWING-020) | Pivot được lọc bằng `structural.confirmed(series.as_of)` nên pivot xác nhận **sau** nến cuối (kết quả Swing hỏng) bị bỏ **im lặng** | Kiểm tra hợp đồng trên **mọi** pivot Structural → `swing_contract_violation` | `test_r1_pivot_confirmed_beyond_the_processed_bars_is_a_contract_violation` |
| R2 | `engine.DowEngine.update` (+ `snapshot_problems`) | DOW-20, fail closed | Snapshot có danh tính + chain hợp lệ nhưng nội dung tự mâu thuẫn → `AssertionError` / `ValueError` (crash không kiểm soát) | Kiểm tra nhất quán snapshot trước khi resume → `BLOCKED` `snapshot_inconsistent`, giữ checkpoint | `test_r2_snapshot_whose_state_contradicts_its_events_blocks_instead_of_crashing`, `test_r2_snapshot_missing_its_protected_records_blocks_instead_of_crashing` |
| R3 | `snapshot.DowSnapshot.from_dict` | DOW-20 | JSON hỏng (nhãn sai loại, thiếu khóa, trạng thái sai) ném `ValueError`/`KeyError` thô | Bọc thành `DowSnapshotError` | `test_r3_corrupted_snapshot_json_raises_snapshot_error` |
| P1 | `engine._pivot_violations` (hiệu năng) | – | Tra index pandas từng pivot (0,13 s / lần trên 40k nến) | So thời gian bằng mảng int64 ns; logic không đổi | `test_pivot_times_not_matching_the_series_block` (2 ca, nhánh trước đây chưa có test) |

**Kịch bản mới (kỳ vọng tính tay, so trạng thái tại từng nến):** Protected 01 (HL1→HH1→HL2→HH2: mốc 97 từ nến 8, 99 từ nến 12, H2 không tồn tại trước nến xác nhận, quá khứ không đổi), 02 (râu dưới mốc), 03 (Close phá → TRANSITION, LL sau đó vẫn không DOWN), 04 (đối xứng LH/LL, mốc 103 → 101), 05 (phá Minor cả hai chiều), 06 (Close bằng mốc / ±1 tick với tick 0.01, 0.1, 0.25, giá ngoài lưới, nhiễu float, symbol XAGUSD; EH phụ thuộc tick; hai đáy bằng tuyệt đối = EL), 07 (cập nhật liên tiếp 97 → 99 → 100.5 có bằng chứng, chuỗi `superseded_by`, đáy mới nhất 105.5 không được đề cử); ca khó 1–2 (LH nhỏ trong UP / HL nhỏ trong DOWN), 4 (phá + xác nhận cùng nến), 5 (giá cắt qua mốc nhiều lần: đúng một sự kiện phá; râu lặp lại), 6+8 (TRANSITION 13 nến qua 4 lần trì hoãn rồi UP), 7 (hồi phục cần cặp), 9 (thiếu nến giữa chuỗi: thời gian đổi, quyết định không đổi), 10 (khởi động giữa xu hướng: không giả định gì); H4/H1 UP-UP, DOWN-DOWN, một khung thiếu dữ liệu; prefix 100/200/300 nến; `fsm.py` không đọc module reaction (DOW-19). Ghi chú: "nhiều xác nhận liên tiếp trên các nến kề nhau" không thể xảy ra ở một cấp Swing (SWING-018: ≥ 2 nến giữa hai xác nhận); các ca dày nhất (mỗi 2 nến) đã có.

**Pipeline offline** (`tests/test_dow_pipeline.py`, dữ liệu công thức đóng, H4 là chuỗi broker riêng, không gộp từ H1): ReplayMarketDataSource → MarketDataService (kiểm tra) → Swing → Dow cho H1 (660 nến, warm-up 100) và H4 (600 nến, warm-up 60): chuỗi chuyển trạng thái bắt đầu từ UNDETERMINED, không UP↔DOWN trực tiếp, mọi sự kiện phá khớp Close của nến và vượt strict mốc, mọi xác nhận dựa trên swing đã xác nhận đúng thời điểm; đồng hồ replay đi qua 150 nến cuối từng nến = batch. Cổng dữ liệu: Swing `LIVE` + gap chưa xác minh → Dow BLOCKED (`swing:unverified_unclassified_gap`), lịch sử chấp nhận không nến giả; manifest sai timeframe → BLOCKED; ATR = 0 (20 nến phẳng) → `PAUSED`, không đổi xu hướng; OHLC sai / thiếu H4 / dữ liệu stale giữa phiên → không tạo được `CandleSeries`.

**End-to-end trên toàn bộ dữ liệu thật `data/raw`** (script tạm ngoài repo, chỉ đọc; bổ sung, không phải test tự động; warm-up 250, `updated_protection`):

| | H1 | H4 |
|---|---|---|
| Nến | 40 486 (2020-01-02 → 2026-11-17), chất lượng WARNING (gap đã phân loại), Swing READY | 10 637, WARNING, READY |
| Thời gian batch | Swing 6,19 s; Dow 1,17 s | Swing 0,99 s; Dow 0,19 s |
| Swing Structural | 1 322 (HH 341, HL 370, LH 316, LL 290, EH 3, FIRST 2) | 344 (HH 88, HL 101, LH 83, LL 69, EL 1, FIRST 2) |
| Mốc Protected đặt / giữ (RETAINED) | 337 / 30 | 80 / 9 |
| Trì hoãn xác nhận / râu xuyên / Close bằng mốc | 201 / 152 / 1 | 44 / 35 / 0 |
| Số lần vào UP / DOWN / TRANSITION | 87 / 80 / 166 | 23 / 12 / 35 |
| Nến theo trạng thái (mẫu 2 025 / 2 128) | UNDET 5, UP 596, TRANS 953, DOWN 471 | UNDET 23, UP 722, TRANS 913, DOWN 470 |
| Trạng thái cuối | DOWN | TRANSITION |
| Đối chiếu từng chuyển trạng thái với Close / swing | 0 sai lệch | 0 sai lệch |
| Replay từng nến 600 nến cuối (Swing + Dow incremental) | 0 sai khác, cuối == batch | 0 sai khác, cuối == batch |
| Chạy lặp | giống hệt | giống hệt |
| `same_bar_order` (Q-101 a) | **Khác**: 333 vs 331 sự kiện đổi trạng thái; 11/9 sự kiện khác nhau (ở các cặp tương ứng `updated_protection` phá sớm hơn 1–19 giờ đồng hồ; một số sự kiện chỉ có ở một cách; ví dụ 2020-03-10 05:00 xác nhận UP và phá ngay trên cùng nến); 9/2 025 nến mẫu có trạng thái khác | Giống hệt (70 sự kiện) |

(Prompt #07 ghi "hai cách cho cùng lịch sử" – chỉ đúng cho 3 000 nến cuối; trên toàn bộ H1 chúng khác nhau ở các ca biên. Q-101 a vì vậy có ảnh hưởng thật.)

**Hiệu năng:** một `update` incremental trên 40 486 nến H1: 0,57 s trước, 0,43 s sau tối ưu P1 (H4 10 637 nến: 0,12 s); phần lớn là xác minh hash chain toàn tiền tố (0,26 s, bắt buộc – cùng cơ chế Swing). Live (1 lần / nến) ổn; **backtest từng nến** trên hàng chục nghìn nến bằng cách gọi lại `update` có độ phức tạp O(n²) (≈ giờ cho 40k nến H1 kể cả Swing) → ghi cho Context 10. `structure_at` ≈ 6 ms / lần trên H1 đầy đủ (O(số sự kiện)).

**Chưa kiểm chứng / giới hạn:** ATR parity SWING-017 **UNVERIFIED** → live alert tắt; MT5 live không chạy; D-014 chờ Q-101; Q-028 một phần; điều phối runtime/restart thật (Context 08); Python 3.11 (Q-096); coverage không đo.

---

## 2026-11-17 – Context 04, Prompt #07 – Dow Structure Engine V1.1 (triển khai)

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5 (Dow không cần; mọi test chạy trên dữ liệu viết tay / công thức đóng / kết quả Swing thật trên dữ liệu đó).

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Toàn bộ | `pytest` | **PASS** – **1304 passed, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (đều từ test cũ ngoài Swing/Dow), 128 s |
| Dow, warning = lỗi | `pytest tests/test_dow_*.py -W error` | **PASS** – **495 passed**, 0 warning |
| Hồi quy Market Data / Swing / an toàn | `pytest tests/test_swing_*.py tests/test_market_data_*.py tests/test_trading_safety.py tests/test_project_structure.py` | **PASS** – 354 passed (gồm +8 module Dow trong test cấu trúc) |
| Lint / format | `ruff check .` / `ruff format --check .` | **PASS** / **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | **Không chạy** (UNVERIFIED trong prompt này; kết quả 6/6 của Prompt #04 là lịch sử) |

So với Prompt #06 (801/6): +503 test (495 Dow + 8 module trong `test_project_structure.py`). Không test nào bị xóa/skip thêm.

**Test mới** (`tests/dow_fixtures.py` – ca viết tay, kỳ vọng tính tay trong từng test):

| File | Số test | Nội dung |
|---|---|---|
| `test_dow_classifier.py` | 26 | A: HH/HL/LH/LL, EH/EL (biên epsilon gồm biên, ATR pivot mới hơn, tick 0.25), sai số float ở biên, FIRST, EH/EL không xác nhận trend, MINOR không được dùng; so Close strict (±1 tick, bằng mốc, nhiễu float, không đệm), râu |
| `test_dow_fsm.py` | 315 | Bảng quyết định thuần (16 ca + 160 ca "chỉ HH/LL mới tác động" + 128 ca "trend không lật ngược trên pivot"), quyết định Close; B: HL dẫn/không dẫn tới HH, HH không có HL (RETAINED), râu/bằng/Close phá PHL và PLH (đối xứng), phá Minor không phá Protected; C: UNDETERMINED → UP/DOWN, tiếp diễn, → TRANSITION, TRANSITION → UP/DOWN, TRANSITION duy trì khi giá hồi mà thiếu cặp, LH trước điểm phá không tính; thứ tự cùng nến (cả hai cấu hình); DOW-22 không có đầu vào trendline |
| `test_dow_reaction.py` | 24 | D: mốc 1/3, 1/2, 2/3 (UP/DOWN), hồi < 1/3, đúng 1/3, 1/2, 2/3, > 2/3, quá gốc impulse, nhiễu float; hồi rất sâu không phá → vẫn UP; độ sâu không đổi trạng thái; Close phá → TRANSITION bất kể nhãn; mốc LOCKED |
| `test_dow_temporal.py` | 95 | E: fixture đi qua mọi loại chuyển trạng thái; cắt dữ liệu tại T = `structure_at(T)` (72 mốc, `updated_protection`) + 9 mốc (`prior_protection`); replay từng nến 660 nến có checkpoint = batch; restart JSON theo khối = batch; idempotent, ID xác định; JSON round-trip chính xác; không ghi đè snapshot khác/lùi; pivot không dùng trước `confirmed_time`; sự kiện theo thời điểm sẵn có; thêm dữ liệu không đổi quyết định cũ; `structure_at` từ chối tương lai; warm-up → READY; lịch sử đổi / nội dung pivot đổi → BLOCKED; trễ xác nhận 3 nến |
| `test_dow_mtf.py` | 6 | F: H4 UP/H1 DOWN, H4 DOWN/H1 UP, H4 TRANSITION, H1 TRANSITION (không chia sẻ trạng thái, thứ tự chạy không ảnh hưởng); H4 tại giờ H1 giữa nến H4 chưa đóng; Swing thật H1 + H4: H4 tại mốc giữa nến = chạy trên dữ liệu H4 cắt tại mốc (qua giai đoạn UP, DOWN, TRANSITION) |
| `test_dow_engine.py` | 29 | Fail closed: thiếu manifest → BLOCKED + UNDETERMINED; Swing không cùng nến (cũ / dài hơn); trộn timeframe; vi phạm hợp đồng pivot (giá ≠ High/Low, tham số swing, sequence, hai HIGH liên tiếp); WARMING_UP / PAUSED không phải đảo chiều; live cần parity; thiếu nến không lấp; trùng/sai thứ tự không vào được; nhiều sự kiện cùng nến; run BLOCKED giữ checkpoint; cấu hình (bắt buộc `same_bar_order`, giá trị LOCKED, hash); ranh giới (không MT5/mạng/tầng sau, không định danh lệnh/Telegram/leverage, chỉ `snapshot.py` ghi file, chạy engine không ghi gì); DOW-18 Close nến broker |

**Lỗi tìm thấy khi viết test (đã sửa trước bàn giao):** resume chỉ so `swing_id` của pivot đã dùng; `swing_id` khóa theo `pivot_time` nên một pivot đổi nến xác nhận không bị phát hiện → nay so nội dung pivot (loại, giá, nến pivot, nến xác nhận). Test: `test_changed_pivots_on_unchanged_bars_block_the_resume` (fail trước khi sửa, pass sau). Hai kỳ vọng tính tay sai trong test (dải hồi 0.6; hai lý do BLOCKED cùng lúc) được sửa ở test, không đổi code.

**Kiểm chứng trên dữ liệu thật `data/raw`** (script tạm ngoài repo, chỉ đọc; không phải test tự động): 3 000 nến cuối H1 và H4 (chất lượng WARNING do gap đã phân loại, Swing READY). H1: 99 pivot Structural, 15 sự kiện đổi trạng thái (UNDETERMINED→DOWN, DOWN↔TRANSITION ×5, UP↔TRANSITION ×2…), trạng thái cuối DOWN; H4: 91 pivot, 16 sự kiện, cuối TRANSITION. Replay **từng nến** 400 nến cuối bằng `SwingEngine` + `DowEngine` incremental = `batch.structure_at(T)` ở mọi nến (**0** sai khác), kết quả cuối == batch. `updated_protection` và `prior_protection` cho **cùng** lịch sử chuyển trạng thái trên cả H1 và H4. Batch 3 000 nến: 0.02 s (H1), 0.04 s (H4).

**Chưa kiểm chứng / giới hạn:** ATR parity SWING-017 **UNVERIFIED** → live alert tắt; MT5 live không chạy; diễn giải PROPOSED D-014 chờ Q-101; nhận diện secondary reaction ngoài mô tả (Q-028 một phần); điều phối runtime/restart thật (Context 08) chưa có; Python 3.11 (Q-096).

---

## 2026-11-17 – Context 03, Prompt #06 – Review, kiểm thử & nghiệm thu Swing Engine

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096, ENG-01 **không** VERIFIED). Không dùng terminal MT5. Kết quả dưới đây là lần chạy thật trong Prompt #06; con số 689/6 của Prompt #04 chỉ là baseline lịch sử.

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Đầu phiên (sau Prompt #05) | `pytest` | **PASS** – 782 passed, 6 skipped, 118 warnings |
| Sau Prompt #06 | `pytest` | **PASS** – **801 passed, 6 skipped** (`mt5_live`, cần `--run-mt5`), 118 warnings (đều từ test cũ ngoài Swing), 89 s |
| Swing, warning = lỗi | `pytest tests/test_swing_*.py -W error` | **PASS** – **103 passed**, 0 warning |
| Lint / format | `ruff check .` / `ruff format --check .` | **PASS** / **PASS** |
| MT5 integration | `pytest --run-mt5 tests/integration` | **Không chạy** trong Prompt #06 (không cần cho Swing; kết quả 6/6 của Prompt #04 là lịch sử) |

So với baseline lịch sử 689/6: +112 test (93 ở Prompt #05, 19 ở Prompt #06: `tests/test_swing_review.py`). Không test nào bị xóa/skip thêm.

**Lỗi tìm thấy khi review và đã sửa (test hồi quy fail trước khi sửa, pass sau khi sửa):**

| # | Lỗi | Bằng chứng trước khi sửa | Sửa | Test |
|---|---|---|---|---|
| R1 | `SwingEngine` / `detect_swings` có `mode=HISTORICAL` mặc định → runtime quên khai báo sẽ chấp nhận gap live chưa xác minh (trái fail closed, Q-097) | đọc code | `mode` bắt buộc | `test_r1_mode_is_required_no_silent_historical_default` |
| R2 | Biên equal (SWING-009/019) so sánh hiệu float thô: tick 0.1, `100.2 − 100.0 = 0.20000000000000284 > ε = 0.2` → `ABOVE` thay vì `EQUAL` | chạy thật: `100.2 ABOVE`, `99.8 BELOW` | so ở độ chính xác tick chuẩn hóa (`normalized_difference`) | `test_r2_swing_009_equal_boundary_is_exact_on_the_tick_grid` (8 ca), `test_r2_off_grid_differences_are_not_snapped` |
| R3 | Manifest không gắn spec symbol → đổi `trade_tick_size` sau khởi tạo không bị phát hiện khi chạy không snapshot | đọc code | `algorithm_versions["symbol_spec"]`, lý do `manifest_symbol_spec_mismatch` | `test_r3_changed_tick_size_after_provisioning_blocks_without_snapshot`, cập nhật `test_resume_refuses_data_shorter_than_snapshot_and_other_identity` |

**Test biên bổ sung (Prompt #06 §3):** ngưỡng Close đúng biên với ATR thật (105.0 xác nhận / 104.99 không); pivot STRUCTURAL mà MINOR không có (chứng minh không lọc từ MINOR); chưa đủ nến → BOOTSTRAP, không pivot/ứng viên; Q-097: H4 thủng làm ATR khác thật và `LIVE` không xuất pivot, ứng viên hay snapshot; không thể tạo `SwingPivot` PENDING / xác nhận trên chính nến pivot / `confirmed_time < pivot_time`; index không UTC bị từ chối; API STRUCTURAL cho Context 04 sắp theo `confirmed_time`; kiểm tra SWING-007 không rỗng; cấm import `binance`/`ccxt` trong Swing.

**Phủ yêu cầu §3:** (1) ngưỡng – Z/V; (2) bất biến pivot qua mọi tiền tố – R `test_swing_014_018_batch_equals_bar_by_bar_replay_without_repaint` (so nguyên đối tượng: loại, giá, `pivot_time`, `confirmed_time`, level, id); (3) batch = streaming = replay có restart, không nhân đôi sự kiện – R (snapshot gồm log sự kiện so bằng nhau); (4) độc lập/xen kẽ/khởi tạo thiếu – Z/V/R; (5) equal ±1 tick, tick ≠ 0.01 – C/V; (6) outside bar – Z; (7) ATR đóng băng với ATR biến thiên – Z/R/V; (8) chất lượng dữ liệu – Q/V/E; (9) giờ broker – Q; (10) consumer safety – E/V; (11) tĩnh – S + `test_trading_safety.py`.

**Kiểm chứng lại trên dữ liệu thật `data/raw`** (script tạm, chỉ đọc, sau các sửa đổi): 3 000 nến cuối H4 và H1, replay theo khối (bước 7 / 13 nến) → snapshot **==** batch, **0** repaint, **0** look-ahead, JSON round-trip ==. H4: MINOR 310 / STRUCTURAL 91 pivot; H1: 317 / 99.

**Chưa kiểm chứng / giới hạn:** ATR parity SWING-017 **UNVERIFIED**; Q-097 tại nguồn (runtime 08); Q-074 quote `FRESHNESS_UNKNOWN`; Python 3.11 (Q-096); MT5 live test không chạy lại trong prompt này.

---

## 2026-11-17 – Context 03, Prompt #05 – Swing Engine V1.1 (triển khai)

Môi trường: Windows 11, `.venv` Python **3.13.7** (Python 3.11 không có – Q-096; **không** đánh dấu ENG-01 VERIFIED). Không dùng terminal MT5 (Swing chạy offline trên fixture và trên bản đọc `data/raw`). Các con số là kết quả chạy thật trong Prompt #05.

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Baseline trước khi sửa | `pytest` | **PASS** – 689 passed, 6 skipped, 118 warnings (khớp bàn giao Prompt #04) |
| Toàn bộ sau Prompt #05 | `pytest` | **PASS** – **782 passed, 6 skipped** (`mt5_live`), 118 warnings (không đổi, từ test cũ), 100 s |
| Swing, warning = lỗi | `pytest tests/test_swing_*.py -W error` | **PASS** – 84 passed, 0 warning |
| Lint / format | `ruff check .` / `ruff format --check .` | **PASS** / **PASS** (202 files) |

Thay đổi số test: +93 = 84 test Swing mới (`test_swing_zigzag.py` 15, `test_swing_engine.py` 17, `test_swing_replay.py` 11, `test_swing_data_quality.py` 13, `test_swing_equality_config.py` 24, `test_swing_safety.py` 4) + 9 tham số mới của `test_project_structure.py` (8 module `strategy.swing.*` import được với dependency cơ bản, `configs/strategy.yaml`). Không test cũ nào bị xóa/skip. Một lần chạy giữa chừng có 1 FAIL thật: `test_trading_safety.py` bắt chuỗi `order_send` trong `test_swing_safety.py` (test mới) → đã bỏ chuỗi đó khỏi test Swing (quét toàn repo đã bao phủ), chạy lại PASS.

Fixture: `tests/swing_fixtures.py` – giờ nến theo lịch broker dựng tay (server Europe/Athens, H1 01..22, H4 00/04/…/20), giá viết tay (ca state machine, kỳ vọng tính tay) hoặc công thức đóng (hai sóng sin + drift, chỉ dùng cho bất biến). Lịch DST/thứ Sáu đóng sớm/Good Friday lấy từ lịch tay của `test_market_data_boundaries.py`.

**Kiểm chứng trên dữ liệu thật `data/raw` (script tạm trong scratchpad, chỉ đọc, ngoài repo):**

| Kiểm tra | Kết quả |
|---|---|
| Batch toàn bộ lịch sử, mốc = nến đầu, warm-up 250 | H1 40 486 nến: `READY`, MINOR 4 159 / STRUCTURAL 1 322 pivot, 96 gap `unclassified` được chấp nhận + ghi report (SWING-023), 13.6 s (trước tối ưu). H4 10 637 nến: MINOR 1 057 / STRUCTURAL 344, 32 gap, ~2 s sau tối ưu |
| Cùng dữ liệu ở chế độ `LIVE` không snapshot | `BLOCKED` (`unverified_unclassified_gap` – ngày lễ lịch sử chưa được xác minh bởi checkpoint) – đúng thiết kế fail closed |
| Replay theo khối (H4 bước 7 nến, H1 bước 13 nến) trên 3 000 nến cuối | snapshot replay **==** batch, **0** pivot bị sửa, **0** pivot có `confirmed_time` sau thời điểm đánh giá, JSON round-trip == batch |

**Chưa kiểm chứng / giới hạn**
- **ATR parity (SWING-017): UNVERIFIED** – không có dữ liệu `iATR` từ terminal; `live_alerts_allowed` luôn `False`.
- Q-097 tại nguồn (đọc lại khi terminal vừa khởi động) – thuộc runtime Context 08; Swing chỉ chặn ở chế độ `LIVE`.
- Python 3.11 (Q-096). Không chạy `--run-mt5` trong Prompt #05 (không cần cho Swing).

---

## 2026-11-17 – Context 02, Prompt #04 – Market Data Validation, Hardening & Handoff

Môi trường: Windows 11, `.venv` Python **3.13.7**, pandas/numpy của venv; gói `MetaTrader5` 5.0.6231; **terminal MT5 thật** `C:\Program Files\MetaTrader 5\terminal64.exe` (build 6320, server **MetaQuotes-Demo**, tài khoản demo đã đăng nhập sẵn, không có `.env`). Python 3.11: kiểm tra lại – `py -0p` vẫn liệt kê 3.11 nhưng `Python311\python.exe` không tồn tại → **không chạy được trên 3.11** (Q-096). Các con số dưới đây là kết quả chạy thật trong Prompt #04, không chép lại baseline.

### Test suite

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Baseline trước khi sửa | `pytest` | **PASS** – 665 passed, 6 skipped, 118 warnings (khớp bàn giao Prompt #03) |
| Toàn bộ test sau Prompt #04 | `pytest` | **PASS** – **689 passed, 6 skipped** (`mt5_live`), 118 warnings (không đổi, từ test cũ) |
| Test Market Data + an toàn, warning = lỗi | `pytest tests/test_market_data_*.py tests/test_trading_safety.py tests/test_project_structure.py -W error` | **PASS** – 234 passed, 0 warning |
| Lint | `ruff check .` | **PASS** – All checks passed |
| Format | `ruff format --check .` | **PASS** – 186 files already formatted (184 + 2 file test mới) |
| MT5 thật – integration | `pytest --run-mt5 tests/integration -v` | **PASS** – 6 passed (4 Market Data + 2 cũ), 0.25 s |

Thay đổi số test: +24 = `test_market_data_boundaries.py` (14, mới), `test_market_data_sync.py` (8, mới), `test_market_data_timeframes.py::test_series_contract_for_context_03` (1), `test_market_data_config.py::test_manifest_default_warmup_is_250_real_bars` (1). Không test nào bị xóa/skip; 6 skipped vẫn là `mt5_live` (chạy riêng bằng `--run-mt5`, PASS ở trên).

### MT5 thật (2026-11-17, ~10:06–10:08Z, thứ Ba, thị trường mở)

| # | Lệnh | Kết quả |
|---|---|---|
| 1 | `python scripts/10_market_data.py --bars 300` (terminal **vừa được `initialize()` khởi động**, mất 23 s) | **Fail closed đúng** – H1 `STALE` (nến cuối 2026-11-13 06:00Z, 47 giờ mở thiếu) → bị từ chối; kiểm tra đồng hồ: "không xác minh được (chưa có tick mới)". H4 `WARNING` (1 `unclassified_gap` dài) vẫn được phục vụ, ATR(14) H4 = **35.75**. Không ghi file. → xem Q-097 |
| 2 | Cùng lệnh, 18 s sau (terminal đã chạy) | **PASS** – đồng hồ broker xác minh: **UTC+2** (khớp `Europe/Athens`, tháng 11). H1: `OK`, 300 nến, nến đóng cuối 09:00Z (nến 10:00Z đang hình thành bị bỏ). H4: `OK`, 300 nến, nến đóng cuối **06:00Z** (= 08:00 giờ server, lưới 4h server), nến 10:00Z đang hình thành bị bỏ; ATR(14) H4 = **29.52**, H1 = 13.897. Quote: bid 3858.62 / ask 3858.75, `time` = 10:07:14.60Z (giờ server đã đổi sang UTC, lệch < 1 s so với đồng hồ máy), trạng thái **`FRESHNESS_UNKNOWN`** (đúng: `quote.max_age_seconds = null`, Q-074). `symbol_info` thật: digits 2, point 0.01, **trade_tick_size 0.01**, chart basis `bid`, contract 100, tick value 0.1, spread float |
| 3 | `pytest --run-mt5 tests/integration` | **PASS** – 6/6 |
| 4 | `python scripts/10_market_data.py --sync` (sau khi đã xác nhận server, đồng hồ, symbol; sao lưu `data/raw/xauusd_h1.*` trước vào thư mục tạm ngoài repo) | **PASS** – H1 `incremental`: tải 2026-11-12 05:00Z → hiện tại, bỏ 1 nến chưa đóng, quality PASS, **40 486** nến 2020-01-02 04:00Z → 2026-11-17 09:00Z (gap: weekend 330, daily_break 1 356, unclassified 96). H4 `full` **trực tiếp từ broker**: quality PASS, **10 637** nến 2020-01-02 02:00Z → 2026-11-17 06:00Z, 0 lỗi lưới, gap: weekend 343, unclassified 32 (ngày lễ: Good Friday, Giáng sinh, Năm mới). Ghi `data/raw/xauusd_h4.{parquet,csv,meta.json}` và `xauusd_{h1,h4}.symbol.json` |

Ghi chú: lệnh #1 cho thấy rủi ro thật – ngay sau khi terminal khởi động, lịch sử có thể chưa đồng bộ: H1 cũ bị chặn đúng, nhưng H4 thủng giữa chuỗi vẫn hợp lệ theo SWING-023 hiện hành (ATR khác 35.75 vs 29.52 với cùng nến đóng cuối). Chưa có cách tái hiện tự động (cần terminal có cache cũ). Ghi thành **Q-097** (CRITICAL cho live, Context 08). Terminal MT5 do lệnh #1 khởi động vẫn đang chạy sau Prompt #04.

### Kiểm chứng trên dữ liệu thật `data/raw` (script phân tích tạm, chỉ đọc, ngoài repo)

| Kiểm tra | Kết quả |
|---|---|
| Lưới H4 theo giờ server | **PASS** – 10 637 nến H4 chỉ mở ở giờ server {0, 4, 8, 12, 16, 20}, phút 0; theo UTC là {22, 2, …} mùa đông / {21, 1, …} mùa hè |
| H4 trực tiếp = H1 gom theo khối 4h giờ server (`BrokerClock`) | **PASS** – 10 637 / 10 637 khối trùng nhau; Open, High, Low, Close, tick_volume: **0 sai khác** (max abs diff 0) |
| Tuần lệch DST Mỹ/EU | **PASS** – tuần 2026-03-23 và 2026-10-26 (server = NY+6): H1 tại giờ server 00..22 (23 nến/ngày); tuần khác 01..22 hoặc 01..23; H4 luôn đủ 6 nến/ngày, không trùng, không lệch lưới |
| Đổi lịch nghỉ broker 2026 | Lịch mới (nghỉ 16:00–18:00 NY, đóng tuần thứ Sáu 16:00 NY) có hiệu lực **từ thứ Hai 2026-03-30** (nến 16:00 NY thứ Hai–Năm còn tới 2026-03-26, mất từ 2026-03-30) – sớm hơn chữ "April 2026" trong comment `configs/base.yaml` (đã sửa comment). `GapRules` [16, 17] / 16 phủ cả hai lịch |
| Ngày lễ broker | Good Friday **2026-04-03**: không có nến nào; gap H1 2026-04-02 19:00Z → 2026-04-05 22:00Z (75 h), H4 17:00Z → 21:00Z (76 h) – `unclassified` (không có lịch nghỉ lễ, không suy đoán) |
| Thứ Sáu đóng sớm | Nến H1 cuối thứ Sáu (2025–2026) bình thường 23:00 hoặc 22:00 giờ server; đóng sớm thật: 2025-07-04 (19:00), 2025-11-28 (21:00), 2026-06-19 (20:00), 2026-07-03 (20:00) |

### Boundary tests mới (dựng tay theo lịch thật ở trên, không suy ra từ code)

| Nhóm (Prompt #04 §8) | Test | Kết quả |
|---|---|---|
| 8.1 DST Mỹ/EU | `test_autumn_dst_weeks_h1_convert_and_validate_without_false_gaps` (335 nến, giờ UTC tính tay, không nến giả/trùng), `test_autumn_dst_weeks_h4_keep_six_bars_per_day_on_the_server_grid`, `test_spring_mismatch_week_and_schedule_change_validate`, `test_h4_closes_only_at_its_own_server_boundary_across_dst`, `test_weekend_across_dst_change_is_not_stale_but_missing_monday_bars_are` | PASS |
| 8.2 Thứ Sáu đóng sớm | `test_early_close_bar_is_not_completed_before_its_nominal_close` (H1 và H4 chỉ đóng ở giờ danh nghĩa), `test_early_close_weekend_is_not_stale_and_no_bar_is_created`, `test_much_earlier_close_fails_closed_without_a_holiday_calendar`, `test_history_across_early_close_reports_gap_and_fills_nothing` | PASS |
| 8.3 Ngày lễ | `test_good_friday_gap_matches_real_data_and_is_accepted_in_history` (gap khớp log thật), `test_good_friday_live_fails_closed_then_reopens_with_new_bars`, `test_service_refuses_stale_holiday_data` | PASS |
| 8.4 Mất kết nối khi `sync_history` | `test_connection_lost_mid_sync_recovers_without_loss_or_duplicates` (rớt ở request thứ 2, 1 lần kết nối lại, không mất/trùng nến, nến đã lưu giữ nguyên), `test_sync_that_never_recovers_writes_nothing_and_is_bounded` (3 lần `initialize`, mọi file gồm meta/spec/manifest giữ nguyên byte, không file tạm), `test_first_sync_interrupted_leaves_no_files`, `test_invalid_new_bars_are_not_retried_and_not_written`, `test_stored_data_of_another_broker_is_not_merged`, `test_changed_symbol_specification_is_refused`, `test_sync_writes_only_closed_bars_and_symbol_spec`, `test_sync_needs_the_mt5_source` | PASS |
| 8.5 Đồng bộ H1/H4 | `test_replay_across_dst_weekend_never_exposes_unclosed_h4` (mỗi giờ đóng H1 qua cuối tuần DST: H4 = ánh xạ vector, luôn đã đóng, dữ liệu không bị sửa), `test_h1_and_h4_atr_are_independent` | PASS |
| Hợp đồng Context 03 | `test_series_contract_for_context_03`, `test_manifest_default_warmup_is_250_real_bars` | PASS |

**Chưa kiểm chứng / giới hạn**
- **ATR parity (SWING-017): UNVERIFIED** – chưa có giá trị `iATR` xuất từ terminal (script MQL5 chỉ đọc chưa được chủ dự án yêu cầu). ATR hiện chỉ so với số tính tay và bản port `ATR.mq5`; live alert vẫn tắt.
- Python 3.11: không chạy được (Q-096).
- Ngày lễ broker không có trong lịch → `STALE` khi live (fail closed, không suy đoán lịch).
- Rủi ro lịch sử chưa đồng bộ lúc terminal khởi động (Q-097): quan sát một lần, chưa có test tự động tái hiện.
- Không có timeout theo từng lệnh đọc MT5 (API đồng bộ) – chỉ `initialize(timeout)` + retry có giới hạn.
- Kiểm tra trên terminal thật chỉ với một broker (MetaQuotes-Demo, server Europe/Athens).

---

## 2026-11-17 – Context 02, Prompt #03 – Market Data Engine

Môi trường: Windows 11, `.venv` Python **3.13.7**, không có terminal MT5 (mọi test MT5 dùng `tests/fakes.py::FakeMT5`). Python 3.11 **không chạy được**: `py -0p` liệt kê 3.11 nhưng thư mục cài đặt `Python311` không tồn tại → `py -3.11 -m venv` lỗi "Unable to create process" (Q-096).

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Toàn bộ test | `pytest` | **PASS** – 665 passed, 6 skipped (`mt5_live`: 2 cũ + 4 mới), 118 warnings (cùng số với trước, đến từ test cũ) |
| Test mới + test bị ảnh hưởng, warning = lỗi | `pytest tests/test_market_data_*.py tests/test_trading_safety.py tests/test_cleaning.py tests/test_quality.py tests/test_collect.py tests/test_mt5_client.py -W error` | **PASS** – 200 passed, 0 warning |
| Lint | `ruff check .` | **PASS** – All checks passed |
| Format | `ruff format --check .` | **PASS** – 184 files already formatted (gồm khối code trong `docs/market_data.md`) |
| Script | `python scripts/10_market_data.py --help` | **PASS** (chưa chạy với terminal thật) |

Test mới (112): `test_market_data_validation.py` (OHLC hợp lệ/sai, trùng y hệt/mâu thuẫn, sai thứ tự, gap H1/H4 gồm nến H4 00:00 thứ Hai, naive/non-UTC, lưới H4 giờ server đông/hè, cleaning H4, nến chưa đóng/tương lai, thiếu nến, rỗng, dữ liệu cũ, quote hợp lệ/sai/thiếu/cũ/lệch giờ/chưa cấu hình tuổi), `test_market_data_timeframes.py` (ranh giới đóng H1, H4 không đóng khi có H1 mới, lưới H4, đồng bộ H1/H4, ánh xạ vector, cắt dữ liệu ENG-31), `test_market_data_atr.py` (số tính tay, so với bản port độc lập `ATR.mq5`, thiếu dữ liệu, gap, không look-ahead, độc lập điểm bắt đầu, từ chối Wilder/dữ liệu lỗi, giữ timeframe), `test_market_data_service.py` (kết nối, symbol suffix, không tự chọn symbol, symbol ẩn, spec lỗi, initialize lỗi có giới hạn, bỏ nến đang hình thành, H4 chờ ranh giới, UTC, thiếu lịch sử, MT5 rỗng, `None` không IPC, mất kết nối có/không phục hồi, dữ liệu cũ, OHLC lỗi từ MT5, quote, live = replay, replay không trả nến tương lai, multi-timeframe + ATR), `test_market_data_config.py` (config, spec, manifest), `test_trading_safety.py` (quét AST toàn repo + notebook, allowlist ENG-53, MQL ENG-54, tự kiểm tra bộ quét). Đối chiếu 15 trường hợp tối thiểu của Prompt #03 §14: đủ.

**Chưa kiểm chứng / giới hạn**
- 6 test `mt5_live` (2 cũ + `tests/integration/test_market_data_live.py`) chưa chạy: kết nối thật, `symbol_info` thật, H4 trực tiếp từ broker, quote thật → **UNVERIFIED**.
- Parity ATR với MT5 (SWING-017): chưa chạy → **ATR PARITY UNVERIFIED**, live alert tắt. Test ATR hiện so với số tính tay và một bản port độc lập của `ATR.mq5`, không phải dữ liệu xuất từ terminal.
- Chạy trên Python 3.11: không thực hiện được (Q-096).
- Timeout theo từng lệnh đọc MT5: không có (API đồng bộ) – chỉ `initialize(timeout)` + retry có giới hạn.

---

## 2026-11-17 – Context 01, Prompt #02 – Finalize Strategy Specification & Context Handoff

Môi trường: Windows 11, `.venv` Python **3.13.7** (mục tiêu 3.11 – Context 02 tạo lại venv), không dùng terminal MT5. Prompt chỉ sửa tài liệu.

| # | Kiểm tra (Prompt #02 §XI) | Phương pháp | Kết quả |
|---|---|---|---|
| – | Test suite | `pytest` | **PASS** – 553 passed, 2 skipped (`mt5_live`), 118 warnings |
| – | Lint / format | `ruff check .`, `ruff format --check .` | **PASS** – All checks passed; 165 files already formatted |
| 1 | Rule LOCKED nhất quán | Đối chiếu tay Prompt #02 §III–VII với STRATEGY_RULES; các ghi chú đối chiếu trong STRATEGY_RULES 2.2, 3.1, 5.1, 7.1 | **PASS** – không mâu thuẫn; chi tiết Swing có căn cứ DEC-SWING-002 |
| 2 | Rule ID không trùng | Script tạm `validate_p02.py` (ngoài repo) | **PASS** – 128 rule ID duy nhất trong STRATEGY_RULES; 44 ENG; 71 ID câu hỏi (Q + SWING-OPEN) mỗi ID định nghĩa một lần |
| 3 | STRATEGY_RULES ↔ DECISIONS | Như trên | **PASS** – mọi decision được tham chiếu (D-001, D-002, D-005, DEC-SWING-001/002, DEC-ARCH-002, DEC-PACK, DEC-AGENT-001) đều có trong DECISIONS; 5 bản ghi `docs/decisions/*.md` đều được liên kết |
| 4 | PROPOSED không bị viết thành LOCKED | Như trên + rà tay | **PASS** – SL-01…03 là SUPERSEDED; không SWING-OPEN nào LOCKED; 7 rule theo ủy quyền gắn nhãn "LOCKED (delegation)" kèm căn cứ; diễn giải trong TECHNICAL_SPEC vẫn [PROPOSED]; D-007…D-011 vẫn PROPOSED |
| 5 | Câu đã giải quyết được cập nhật | Như trên | **PASS** – 42 dòng CLOSED/RESOLVED đều trích decision/rule |
| 6 | Câu chưa giải quyết giữ nguyên | Như trên | **PASS** – Q-001, Q-003…Q-007, Q-073, Q-075, Q-077, Q-081 không bị đánh dấu |
| 7 | Data Contracts đủ cho Market Data Engine | Rà tay DATA_CONTRACTS §0–1.3 | **PASS** – Candle, MarketQuote, SymbolSpecification, AnalysisManifest; UTC, thời điểm sẵn có, dùng chung live/backtest, không có trường thực thi lệnh |
| 8 | Không có yêu cầu tự động giao dịch | Quét regex docs + `src` + `app`, rà tay các kết quả | **PASS** (sau rà tay) – 2 kết quả của bộ lọc tự động là câu cấm: DEC-ARCH-002 dòng 21 ("loại bỏ mọi yêu cầu ... tự động đặt lệnh") và docstring `mt5_client.py:18` ("never calls `order_send`") |
| 9 | Handoff đúng tiến độ | Rà tay AGENT_HANDOFF, ROADMAP | **PASS** – Context 01 COMPLETED (chờ nghiệm thu), Context 02 READY, Prompt #03 kế tiếp |
| – | Liên kết + tham chiếu ID | Script tạm `check_docs.py` | **PASS** – không link hỏng; mọi ID được tham chiếu đều định nghĩa (trừ cách viết khoảng `ENG-27`/`ENG-29` có từ trước) |
| – | Không sửa code | `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | **PASS** – 6 file, 57+/17−, giống hệt trước (thay đổi có từ trước Prompt #00) |

**Chưa kiểm chứng / BLOCKED**
- Không có code chiến lược → 0 rule VERIFIED.
- Parity ATR với MT5 (SWING-017): chưa chạy → ATR PARITY UNVERIFIED, live alert tắt.
- 2 test `mt5_live`; thu thập H4 trực tiếp, quote, `symbol_info` thật: UNVERIFIED.
- Chưa chạy trên Python 3.11.

---

## 2026-11-17 – Đồng bộ DEC-SWING-002 (chỉ tài liệu)

| Kiểm tra | Kết quả |
|---|---|
| Script kiểm tra liên kết + ID | PASS – không link hỏng; 64 Q, 15 D/DEC, 20 SWING (đều LOCKED), 7 SWING-OPEN (đều có trong bảng J, không cái nào LOCKED), 69 rule GEN/SWG/DOW/TL/ENT/SL/TP/TG, 8 ARCH, 24 TREND/ENTRY/RISK. `ENG-27`/`ENG-29` chỉ là cách viết khoảng có từ trước |
| `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | 6 file, 57+/17− – giống hệt trước (thay đổi có từ trước Prompt #00); không file code nào bị sửa |
| `pytest` / `ruff` | Không chạy lại (chỉ sửa `.md`) |

**Chưa kiểm chứng**: ATR PARITY UNVERIFIED (chưa có code, chưa có giá trị tham chiếu MT5 – Q-091).

---

## 2026-11-17 – Đồng bộ DEC-PACK-DOW-TREND-RISK-2026-11-17 (chỉ tài liệu)

| Kiểm tra | Kết quả |
|---|---|
| Script kiểm tra liên kết + ID (thêm `TREND-`, `ENTRY-`, `RISK-`) | PASS – không link hỏng; 64 Q (đều có trong bảng phân loại J), 14 D/DEC, 69 rule GEN/SWG/DOW/TL/ENT/SL/TP/TG, 14 SWING, 8 ARCH, 24 TREND/ENTRY/RISK (đều LOCKED), 5 SWING-OPEN (không cái nào LOCKED). `ENG-27`/`ENG-29` chỉ là cách viết khoảng có từ trước |
| `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | 6 file, 57+/17− – giống hệt trước (thay đổi có từ trước Prompt #00); không file code nào bị sửa |
| `pytest` / `ruff` | Không chạy lại (chỉ sửa `.md`) |

**Chưa kiểm chứng**: toàn bộ rule V1.1 chưa có code/test (0 VERIFIED). Tích hợp MT5 thật (quote live, H4 trực tiếp, thời gian) chưa chạy → UNVERIFIED.

---

## 2026-11-17 – Ghi nhận DEC-ARCH-002 (chỉ tài liệu)

| Kiểm tra | Kết quả |
|---|---|
| Grep lời gọi MT5 trong `src`, `app`, `scripts`, `tests/fakes.py` | Chỉ hàm đọc: `initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`, `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range` |
| Tìm file `*.mq4`, `*.mq5`, `*.ex4`, `*.ex5` (ngoài `.venv`) | Không có |
| Grep tài liệu `*.md` tìm yêu cầu đặt lệnh / EA / auto-trading / deployment | Không có yêu cầu triển khai tự động đặt lệnh; các cách diễn đạt dễ hiểu nhầm đã được làm rõ (AGENT_HANDOFF) |
| Script kiểm tra liên kết + ID (gồm `ARCH-`) | PASS – không link hỏng; 61 Q, 14 D/DEC, 55 rule, 14 SWING, 5 SWING-OPEN, 8 ARCH (đều LOCKED), 44 ENG; mọi Q đã phân loại. `ENG-27`/`ENG-29` chỉ là cách viết khoảng có từ trước |
| `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | 6 file, 57+/17− – giống hệt trước (thay đổi có từ trước Prompt #00); không file code nào bị sửa |
| `pytest` / `ruff` | Không chạy lại (chỉ sửa `.md`) |

---

## 2026-11-17 – Đồng bộ DEC-SWING-001 (chỉ tài liệu)

| Kiểm tra | Kết quả |
|---|---|
| Script tạm ngoài repo: liên kết tương đối (gồm `docs/decisions/`), tham chiếu `Q-/D-/DEC-/rule/SWING-/SWING-OPEN-/ENG-/ARC-` | PASS – không link hỏng; 60 Q, 13 D/DEC, 55 rule, 14 SWING (đều LOCKED), 5 SWING-OPEN; mọi Q và SWING-OPEN có trong bảng phân loại; **không** SWING-OPEN nào được ghi LOCKED trong STRATEGY_RULES. `ENG-27`/`ENG-29` chỉ xuất hiện trong cách viết khoảng có từ trước |
| `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | 6 file, 57+/17− – giống hệt trước khi đồng bộ (thay đổi có từ trước Prompt #00); không file code nào bị sửa |
| `pytest` / `ruff` | Không chạy lại (chỉ sửa `.md`; lần chạy gần nhất: mục Prompt #01) |

**Chưa kiểm chứng**: parity ATR với MT5 `iATR` (SWING-OPEN-02) – chưa có code, chưa có dữ liệu xuất từ MT5.

---

## 2026-11-17 – Context 01, Prompt #01 – Repository Audit & Technical Specification

Môi trường: Windows 11, `.venv` Python **3.13.7** (mục tiêu 3.11 – Q-090), không dùng terminal MT5. Prompt chỉ đọc code + viết tài liệu; không sửa source code, config, test.

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Test suite trước khi viết tài liệu | `pytest` | PASS – 553 passed, 2 skipped (`mt5_live`), 118 warnings |
| Test suite sau khi viết tài liệu | `pytest` | PASS – 553 passed, 2 skipped, 118 warnings (không đổi) |
| Lint | `ruff check .` | PASS – All checks passed (cả hai lần) |
| Format | `ruff format --check .` | PASS – "156 files already formatted" (lần 1), "160 files" (lần 2). Số đếm thay đổi dù Prompt #01 không thêm file Python nào vào repo (`git status` không có `.py`/`.ipynb` mới; script kiểm tra nằm ngoài repo). Nguyên nhân chưa điều tra – có thể do file sinh ra trong thư mục bị gitignore. |
| Không sửa code | `git diff --stat -- src scripts app tests configs pyproject.toml` | 6 file có diff – **đều là thay đổi có từ trước Prompt #00** (đã liệt kê trong AGENT_HANDOFF Prompt #00); Prompt #01 không dùng công cụ sửa file nào trên chúng |
| Tìm module chiến lược | Grep `swing|fractal|zigzag|trendline|support|resistance|telegram|stop_loss|take_profit|order_send|positions_get` trên `*.py,*.yaml,*.toml,*.ipynb` | Không có module chiến lược; không có lời gọi hàm giao dịch MT5 |
| Lưới nến H4 | Tính trong bộ nhớ: `BrokerClock("Europe/Athens", 0).server_to_utc` cho 4 nến H4 giờ server (tháng 1, tháng 7) so với `floor("4h")` UTC | Cả 4 nến **lệch** lưới UTC (22:00Z, 02:00Z, 21:00Z, 17:00Z) → `cleaning.row_violations` sẽ gắn `misaligned_timestamp` cho nến H4 (Q-009) |
| Liên kết tương đối + tham chiếu ID trong `AGENTS.md`, `CLAUDE.md`, `docs/*.md` | Script tạm ngoài repo (kiểm tra đích tồn tại đúng hoa/thường; mọi `Q-/D-/rule/ENG-/ARC-` được tham chiếu đều đã định nghĩa; mọi Q có trong bảng phân loại mục J) | PASS – không link hỏng; 60 Q, 12 D, 55 rule, 39 ENG, 7 ARC; mọi Q đã phân loại. Một ghi chú: `ENG-29` chỉ xuất hiện trong cách viết khoảng "ENG-20…ENG-29" (có từ Prompt #00), ENG-27…29 không tồn tại |

**Chưa kiểm chứng**
- Không có code chiến lược nào để kiểm thử (đúng phạm vi Prompt #01). Không rule chiến lược nào `VERIFIED` ([RULE_TRACEABILITY.md](RULE_TRACEABILITY.md)).
- Phát hiện H4 mới được kiểm chứng bằng tính toán, **chưa** chạy `clean_candles` trên dữ liệu H4 thật (repo không có dữ liệu H4).
- Nguồn giá của nến MT5 (bid/ask/last) cho broker hiện tại: UNKNOWN (Q-027).
- 2 test `mt5_live` không chạy; chưa chạy trên Python 3.11.
- Nội dung đặc tả chưa được chủ dự án duyệt.

---

## 2026-11-17 – Context 00, Prompt #00 – Project Initialization & Governance

Môi trường: Windows 11, `.venv` Python **3.13.7** (mục tiêu dự án: 3.11 – xem AGENT_HANDOFF), terminal MT5 không dùng.

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Test suite trước khi sửa | `pytest` | PASS – 553 passed, 2 skipped (`mt5_live`, cần `--run-mt5`), 118 warnings |
| Test suite sau khi sửa tài liệu | `pytest` | PASS – 553 passed, 2 skipped, 118 warnings (giống trước) |
| Lint | `ruff check .` | PASS – All checks passed |
| Format | `ruff format --check .` | PASS – 155 files already formatted |
| Liên kết tương đối trong `AGENTS.md`, `CLAUDE.md`, `docs/*.md` | script kiểm tra tạm (không lưu trong repo) | PASS sau khi tạo file này – mọi đích tồn tại, đúng chữ hoa/thường |
| Tham chiếu ID | cùng script | PASS – mọi rule ID (GEN/SWG/DOW/TL/ENT/SL/TP/TG), Q-xxx, D-xxx được tham chiếu đều đã định nghĩa |

Thống kê bộ luật V1: 55 quy tắc – 40 LOCKED, 3 PROPOSED, 12 UNRESOLVED; 48 câu hỏi mở; 9 quyết định.

**Chưa kiểm chứng**
- Không có code chiến lược nào được viết hay kiểm thử (đúng phạm vi Prompt #00).
- 2 test `mt5_live` không chạy (cần terminal MT5 thật).
- Chưa chạy trên Python 3.11.
- Nội dung bộ luật chưa được chủ dự án duyệt.
