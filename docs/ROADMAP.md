# ROADMAP – Gold Trading Signal Bot

12 context, 23 prompt (#00…#22). Context 00 có 1 prompt; Context 01–11 mỗi context có 2 prompt:
**A** = triển khai, **B** = kiểm thử, sửa lỗi, cập nhật handoff. Quyết định: [D-005](DECISIONS.md).

Trạng thái: `TODO` · `IN PROGRESS` · `BLOCKED` (chờ câu hỏi mở) · `DONE` (đã xác minh bằng test + chủ dự án nghiệm thu).

> Chuỗi "Prompt 1–8" trong lịch sử commit thuộc giai đoạn nghiên cứu dự báo (đã kết thúc) và
> khác chuỗi #00–#22 này.

| Context | Tên | Prompt | Trạng thái | Câu hỏi phải trả lời trước khi xong |
|---|---|---|---|---|
| 00 | Project Initialization & Governance | #00 | IN PROGRESS – chờ chủ dự án duyệt tài liệu | Q-001 |
| 01 | Repository Audit & Specification | #01, #02 | COMPLETED (#01, #02) – chờ chủ dự án nghiệm thu | Q-001, Q-003, Q-007 còn mở (quản trị, không chặn) |
| 02 | Market Data Engine | #03, #04 | **IN PROGRESS** – #03 triển khai, #04 kiểm thử/hardening + chạy MT5 thật xong về kỹ thuật (2026-11-17); chủ dự án chấp nhận **đủ làm nền cho Context 03** (offline), **chưa** đủ điều kiện live | Q-095 (xác nhận diễn giải D-012), Q-096 (Python 3.11 không có trên máy – ENG-01, hoặc chấp nhận 3.13); Q-097 (lịch sử chưa đồng bộ lúc terminal khởi động – chốt trước live, Context 08); ATR parity SWING-017 UNVERIFIED (không chặn Context 03 offline) |
| 03 | Swing Detection Engine | #05, #06 | **READY FOR OWNER ACCEPTANCE** – #05 triển khai, #06 review + sửa 3 lỗi + kiểm thử biên (2026-11-17). Đề xuất: **DONE về offline**, Context 04 được bắt đầu; **live alert/Telegram vẫn DISABLED** | Chủ dự án nghiệm thu + Q-098 (D-013); live blockers: SWING-017 ATR parity UNVERIFIED, Q-097 (Context 08), Q-074, Q-096 |
| 04 | Dow Structure Engine | #07, #08 | **READY FOR ACCEPTANCE (offline)** – #07 triển khai `strategy/dow/`; #08 kiểm toán + sửa R1–R3; **Q-101 đã đóng** (chủ dự án chấp nhận mặc định, D-014 LOCKED, 2026-11-17). Đề xuất **DONE về offline**; **live alert/Telegram vẫn DISABLED** | Chủ dự án nghiệm thu; live blockers: SWING-017 ATR parity UNVERIFIED, Q-097, Q-074, Q-096; Context 03 chờ nghiệm thu + Q-098 |
| 05 | Trendline Engine | #09, #10 | **COMPLETED (offline)** – #09 triển khai `strategy/trendline/` (TREND-001…011, DEC-TREND-001); #10 (2026-11-17) review + sửa R1–R3 (fail closed), 41 test review, E2E dữ liệu thật; chủ dự án chấp nhận Q-102 (D-015 LOCKED). **Live alert/Telegram vẫn DISABLED** | Không (live blockers chung: SWING-017, Q-097, Q-074, Q-096) |
| 06 | Entry Zone Engine | #11, #12 | **COMPLETED (offline)** – #11 (2026-11-18) triển khai `strategy/entry/`; #12 (2026-11-19) review độc lập + sửa R1–R4, thêm `EntryEngine` incremental + `EntrySnapshot` (G1), +47 test (review, pipeline, cấu trúc), E2E dữ liệu thật; chủ dự án chấp nhận Q-103 (D-016 LOCKED) và chốt ENTRY-013 (Q-104, DEC-ENTRY-002). **Live alert/Telegram vẫn DISABLED** | Không (live blockers chung: SWING-017, Q-074, Q-097, Q-096; ENTRY-005 "SL/TP chạm trước" chuyển Context 07; Q-105 cho 08/09) |
| 07 | SL / TP / Risk Engine | #13, #14 | **COMPLETED (offline)** – #13 (2026-11-19) triển khai `strategy/risk/` (RISK-001…018, DEC-RISK-001) + hàm leverage LEV-002; #14 (2026-11-20) review sâu + sửa R1 (lần chạm đọc trên trạng thái cũ → `touch_state_stale`), R2 (`plan_id` gồm cấu hình Dow/Swing), R3 (Entry run phải từ đúng Dow run), +28 test review, E2E dữ liệu thật; chủ dự án chấp nhận Q-106 (D-017 LOCKED), đóng Q-107. Config `fees: null` → mọi plan REJECTED cho tới khi nhập phí. **Live alert/Telegram vẫn DISABLED** | Không (live blockers chung: SWING-017, Q-074, Q-097, Q-096; phí thật chưa nhập) |
| 08 | Signal Engine | #15, #16 | **OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE; LIVE BLOCKED** – #15 (2026-11-20) triển khai `signals/` (SIGNAL-001…006, DEC-SIGNAL-001: Q-004, Q-070, Q-071, Q-075, Q-099 đóng; Q-074 giữ `null`); #16 (2026-11-20) review sâu, tái hiện + sửa 6 lỗi (R1 chạm khác symbol crash, R2 plan của quote khác cùng vùng, R3 sổ trong bộ nhớ đi trước file → `persist=`, R4 snapshot bị sửa được nạp, R5 hai luồng cùng chạm, R6 `processed_at` naive), +64 test `tests/test_signal_review.py`, E2E `data/raw` tới Signal (151 chạm, 0 READY), bàn giao contract cho Context 09. Không tín hiệu nào READY với cấu hình repo (phí `null`, tuổi quote `null`, parity ATR UNVERIFIED). **Live alert/Telegram vẫn DISABLED** | Q-109 (xác nhận D-019 + bổ sung (g)…(k)) để nghiệm thu; Q-074 (ngưỡng, nhịp chạy) trước paper run |
| 09 | Telegram Notification | #17, #18 | **OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE; LIVE BLOCKED** – #17 (2026-11-21) chủ dự án chốt Q-072/073/077/100/105/110/111 + retry trước khi code (DEC-TG-001, TG-11…TG-17); triển khai `notify/` (eligibility, formatter thuần, transport Bot API stdlib, delivery store JSON + JSONL, service claim → gửi → ghi), `configs/notify.yaml` (`enabled: false`, hạn gửi `null`), +242 test `tests/test_notify_*.py` (transport giả, không mạng); #18 (2026-11-25) review, sửa R1–R5 (store không phải object, ký tự tách dòng trong nhãn, đồng hồ lỗi sau gửi làm mất `message_id`, bản ghi bị sửa, transport ném lỗi mã hóa), +37 test `tests/test_notify_review.py`. **OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE; LIVE UNVERIFIED** | Q-112 (xác nhận D-020); smoke test Telegram live (cần chủ dự án cho phép); hạn gửi TG-11 + Q-074 trước paper run |
| 10 | Backtest & Validation | #19, #20 | **IMPLEMENTED – READY FOR REVIEW (#20)** – #19 (2026-11-25) chủ dự án chốt Q-080 trước khi code (DEC-BT-001, BT-001…BT-008); triển khai `backtest/` (Market Data → Swing → Dow → Trendline → Entry → Risk → Signal → mô phỏng thoát + chỉ số, IS/OOS 70/30), mục `backtest` trong `configs/strategy.yaml`. Phí `null` → dữ liệu thật 0 lệnh | Không (phí thật chưa nhập – RISK-014) |
| 11 | Paper Run & Deployment | #21, #22 | TODO | Q-005, Q-081 |
| 12* | Chuyển nguồn dữ liệu Binance USDⓈ-M Futures BTCUSDT (ngoài kế hoạch gốc, D-018) | #23, #24 | **OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE; LIVE BLOCKED** – #23 (2026-12-03) migration; #24 (2026-12-03) kiểm định cuối: dữ liệu Binance public thật OK, paper run thật 2 chu kỳ fail closed, 2438 test PASS | Q-108 (sửa các rule LOCKED gắn MT5 XAUUSD) |

## Mô tả từng context

### 00 – Project Initialization & Governance (#00)
Tạo AGENTS.md, bộ tài liệu `docs/` quản trị, phân loại LOCKED/PROPOSED/UNRESOLVED, quy trình thay đổi luật và bàn giao. Không viết code chiến lược.

### 01 – Repository Audit & Specification (#01, #02)
Kiểm toán chi tiết code hiện có (cái gì tái sử dụng, cái gì đóng băng), xác nhận D-007, thu thập câu trả lời cho các câu hỏi mở chặn Context 02–04 và viết đặc tả kỹ thuật (giao diện dữ liệu giữa các tầng, schema đối tượng swing/structure/signal). Không viết engine.

### 02 – Market Data Engine (#03, #04)
Nến H1/H4 đã đóng, UTC, đã kiểm tra chất lượng (trùng, sai thứ tự, thiếu, chưa đóng) cho phân tích tuần tự và live. Tái sử dụng `data/*` hiện có. Test tĩnh quét toàn repo cấm hàm lệnh MT5 và EA/script giao dịch (ENG-50, ENG-53, ENG-54).

### 03 – Swing Detection Engine (#05, #06)
Swing có `confirmed_at`, bất biến, không look-ahead (SWG-01…SWG-05). Test cắt dữ liệu (ENG-31).
*Prompt #05:* hiện thực theo SWING-001…023 – [swing_engine.md](swing_engine.md). Prompt #06: review, golden/boundary test, determinism, chuẩn bị bàn giao Context 04.

### 04 – Dow Structure Engine (#07, #08)
Gán HH/HL/LH/LL, Protected HL/LH, trạng thái xu hướng theo DOW-01…06, DOW-11…22 (DOW-07…10 đã SUPERSEDED).
*Prompt #07:* hiện thực – [dow_engine.md](dow_engine.md). Prompt #08: review, edge-case test, sửa lỗi, nghiệm thu trước Context 05.

### 05 – Trendline Engine (#09, #10)
Trendline từ swing đã xác nhận, sự kiện chạm/phá (TL-01…TL-06, TREND-001…011).
*Prompt #09:* hiện thực – [trendline_engine.md](trendline_engine.md). *Prompt #10:* review, kiểm thử biên, sửa R1–R3, nghiệm thu (2026-11-17).

### 06 – Entry Zone Engine (#11, #12)
Vùng Entry từ các nguồn ENT-04, kiểm tra nhất quán với Dow (ENT-06, ENT-08).
*Prompt #11:* hiện thực – [entry_engine.md](entry_engine.md). *Prompt #12:* review độc lập, sửa R1–R4, incremental + snapshot, nghiệm thu (D-016 LOCKED, ENTRY-013).

### 07 – SL / TP / Risk Engine (#13, #14)
SL, TP, R:R theo SL-xx / TP-xx; đánh giá theo giá bất lợi nhất trong vùng (TP-04).
*(DEC-LEV-001)* Thêm hàm thuần tính **đòn bẩy lý thuyết Binance Futures XAUUSDT** (LEV-002: `target_loss / (margin × |entry − SL| / entry)`, mặc định 5/5 USDT, LONG/SHORT) + test tính tay. Không phí/funding/trượt giá, không liquidation, không kết nối Binance.
*Prompt #13:* hiện thực – [risk_engine.md](risk_engine.md). *Prompt #14:* review sâu, sửa R1–R3, nghiệm thu (D-017 LOCKED), bàn giao Context 08.

### 08 – Signal Engine (#15, #16)
Ghép các tầng thành tín hiệu; vòng đời và chống trùng (TG-05); lưu trữ (Q-004).
*(DEC-LEV-001)* Gắn `FuturesLeverage` và R:R vào `TradeSignal` khi chốt tín hiệu, lưu vào Store; leverage không lọc tín hiệu.
*Prompt #15:* hiện thực – [signal_engine.md](signal_engine.md). *Prompt #16:* review, sửa R1–R6, kiểm thử sâu, bàn giao Context 09 (OFFLINE VERIFIED, LIVE BLOCKED).

### 09 – Telegram Notification (#17, #18)
Định dạng tin theo TG-02/TG-03, gửi qua Bot API, token trong `.env`, retry an toàn không gửi trùng.
*(DEC-LEV-001, TG-10)* Tin hiển thị thêm R:R và leverage cùng Entry, SL, TP; vẫn không có lý do/trạng thái chờ/timeframe (TG-03).
*Prompt #17:* hiện thực – [telegram_engine.md](telegram_engine.md) (DEC-TG-001, D-020). *Prompt #18:* review sâu, kiểm thử lỗi/biên, smoke test live chỉ khi chủ dự án cho phép, bàn giao Context 10.

### 10 – Backtest & Validation (#19, #20)
Backtest tuần tự bằng chính engine live (ENG-33), **chỉ mô phỏng**, không lệnh thật (ARCH-007, ENG-57), đánh giá ngoài mẫu (GEN-05); có thể tái sử dụng ý tưởng fold/kiểm định từ `walk_forward/`.

### 12* – Chuyển nguồn dữ liệu sang Binance BTCUSDT (#23, #24 – D-018)
Ghi nhận từ yêu cầu Prompt #14 của chủ dự án: sau #22, #23 thay nguồn MT5 XAUUSD bằng Binance USDⓈ-M Futures BTCUSDT, #24 kiểm thử/backtest lại. Phải chốt Q-108 (các rule LOCKED gắn MT5/XAUUSD) trước khi làm. Các prompt #14…#22 không làm migration và tránh thêm phụ thuộc MT5 mới.

### 11 – Paper Run & Deployment (#21, #22)
Chạy thật với Telegram (không đặt lệnh), giám sát, tài liệu vận hành. "Deployment" = triển khai **bot thông báo** trên máy có MT5 (đọc dữ liệu); không bao gồm bất kỳ chức năng giao dịch nào (DEC-ARCH-002, ARCH-005, ARCH-008).

## Lịch sử cập nhật

| Ngày | Prompt | Thay đổi |
|---|---|---|
| 2026-12-07 | DEC-OPS-004 (Prompt 40) | Chế độ M30 lấy dữ liệu live qua **WebSocket** Binance (`/public` bookTicker, `/market` kline_30m). REST chỉ để tải lịch sử / vá nến, điều tiết ≤ 900 weight/phút. `--symbols-file`, `--skip-missing`, `scripts/25_binance_stream_probe.py`. Đo 200 mã: 5 300 tin/s, CPU 14 %, không chạm giới hạn. Bot chưa chạy thật (REST IP bị 418). |
| 2026-12-07 | Prompt 41 | Khóa cấm IP dùng chung qua file (`BinanceIpGuard`); sửa TP âm của Risk Trendline V1 (`tp_not_positive`); chạy thử 10 mã M30 qua WebSocket (300/300 chu kỳ OK, REST 0 sau khởi động); **bot M30 10 mã chạy live, gửi Telegram** từ 02:43Z. |
| 2026-12-06 | DEC-STRAT-008 (Prompt 37) | Trendline V1 vào bot thành chế độ **M30** riêng (`--timeframe M30`, BTCUSDT + ETHUSDT trong một tiến trình, không giới hạn lệnh mở, SL 2,5 ATR / TP net 4R, kiểm tra an toàn giữ nguyên). Luật TLV1-001…010. Backtest bằng code production trùng lab (BTC +138R, ETH +74R, 2025-01 → 2026-12). **Chưa chạy**, chưa provision manifest M30. Q-118 đóng, Q-120 mở. |
| 2026-12-06 | Backtest (không đổi rule) | TL2 M15 production, 1 năm, 5 mã (`scripts/23_m15_tl2_multi_backtest.py`): 542 lệnh, WR 29,2 %, −48,4R; chỉ SOL dương. |
| 2026-12-06 | Nghiên cứu (V1 không đổi) | Trendline V1 – M1 Execution Replay (`scripts/22_trendline_v1_m1_replay.py`): 10 mã-năm, M1 có 1 680 lệnh, WR 25,7 %, +475R so với M30 có 1 606 lệnh, 25,5 %, +439R. V1 giữ được edge khi vào/ra lệnh trên M1. |
| 2026-12-06 | Nghiên cứu (không đổi rule) | Chạm EMA 34 / 55 theo Dow trên M15 (`scripts/21_m15_ema_dow_backtest.py`), 5 mã × 2 năm: âm ở mọi biến thể, WR 16–30 %, −0,10 đến −0,22R/lệnh. Không có edge. |
| 2026-12-06 | Nghiên cứu (chưa tích hợp bot) | RANGE_RETEST với RR 1:4, 1 năm, 5 mã: 2 817 lệnh, WR 19,7 %, −574R; trước phí đúng hòa vốn. Không có edge. |
| 2026-12-06 | Nghiên cứu (chưa tích hợp bot) | Backtest RANGE_RETEST (`scripts/20_range_retest_backtest.py`, M15 range + M1 retest): 5 mã × 2 năm, 5 462 lệnh, WR 31,7 %, −1 173R, trước phí khoảng hòa vốn. Không tích hợp. Q-119. |
| 2026-12-06 | Nghiên cứu (không đổi rule) | Entry Fibo 0,5 của sóng A-B trên M15 (`scripts/19_m15_fib50_backtest.py`), SL dưới râu A, TP net 4R. BTCUSDT 1 năm: 748 lệnh, WR 12 %, PF 0,55, −298R; không phí WR 18 %. Không có edge. |
| 2026-12-06 | DEC-STRAT-007 | Biến thể TL2-30m-H1-Vol được lưu với tên **Trendline V1**, đặc tả đóng băng (`TRENDLINE_V1` trong `scripts/18_m15_lab.py`, tag cục bộ `trendline-v1`). Chạy lại cho số liệu trùng báo cáo. Bot không đổi; triển khai vẫn là Q-118. |
| 2026-12-06 | Nghiên cứu ủy quyền (không đổi rule) | Mục tiêu WR ≥ 34 % ở R:R 1:4: lab `scripts/18_m15_lab.py`, 6 vòng, 5 coin × 2 năm. Tốt nhất TL2-30m-H1-Vol: WR 25,5 %, +439R / 1 606 lệnh, khoảng 13 lệnh/tháng/mã. Mục tiêu không đạt. Q-118 chờ chủ dự án quyết định. |
| 2026-12-06 | DEC-STRAT-006 | M15 về nguyên bản TL2 (R:R 1:2, `885399b`). Backtest 1 năm BTCUSDT: 127 lệnh, WR 29,1 %, PF 0,90, −8,9R. Chờ chủ dự án quyết định. |
| 2026-12-06 | DEC-STRAT-005 | M15 quay lại cấu trúc TL2 bản đầu + luật RR mới. Backtest 1 năm BTCUSDT: trendline 378 lệnh, WR 16,4 %, PF 0,78; Dow 0,382 có 409 lệnh, WR 15,6 %, PF 0,74. Chờ chủ dự án quyết định. |
| 2026-12-06 | Backtest M15 | 1 năm BTCUSDT (data.binance.vision), luật DEC-STRAT-003/004: entry trendline 3 lệnh (−3R), entry Dow 0,382 có 0 lệnh. Cấu trúc chỉ xác nhận 18 pivot/năm, SL > 4 ATR. Chờ chủ dự án quyết định. |
| 2026-12-06 | DEC-STRAT-004 TL2-028 | TP M15 tối đa net 4R; không có vùng kháng cự cũ → TP 4R (chủ dự án chọn cách 1). Chưa backtest. |
| 2026-12-06 | DEC-STRAT-004 | Luật lệnh M15 (TL2-025…027): R:R net ≥ 3 không giới hạn trên, TP tại đỉnh/đáy cũ đã xác nhận gần nhất vượt đỉnh sóng (thân − 0,10 ATR), bỏ rule cản trước 2R cho M15; sửa lỗi turn → DOWN. 2671 passed. Chưa backtest. |
| 2026-12-06 | DEC-STRAT-003 | Cấu trúc Dow M15 đã xác nhận (TL2-021…024): pullback ≥ 0,382, HL chỉ có khi đóng cửa vượt thân đỉnh, Dow/Protected theo pivot đã xác nhận. 2667 passed. Chưa backtest. Tiếp theo: chủ dự án chỉnh phương pháp TP. |
| 2026-12-06 | Nghiên cứu (không đổi rule) | M15: 24 kiểu điểm vào và Dow Pullback (1/3, 1/2, 2/3, LIMIT, khớp trên M1) đều âm sau phí, trước phí khoảng 0. H4 2 năm: TL2 PF 0,91, holdout không đạt. Chờ chủ dự án chọn hướng; không bật tín hiệu M15. Chi tiết: TEST_REPORT dòng 8–11, `TEST_REPORT_DOW_RETRACEMENT_BTCUSDT_M15.md`. |
| 2026-12-05 | DEC-STRAT-002 (Prompt 21 + 22) | Trendline Strategy V2 cho M15: swing thân 3 nến, Dow UP/DOWN/NEUTRAL + Protected ± 0,1 %, trendline A-B-C-D với vòng đời ACTIVE/WEAKENED/INVALIDATED/SUPERSEDED, chạm realtime, Risk giữ nguyên; H1/H4 không đổi. 2659 passed. Backtest 3 tháng (mô hình nến): 25 lệnh, win rate 32 %, PF 0.94. Chờ chủ dự án duyệt Q-115 trước khi bật lại bot M15. |
| 2026-12-05 | DEC-M15-001 M15-005 | Backtest M15 (`scripts/15_backtest.py`, dữ liệu `data.binance.vision`, không tốn API weight); BTCUSDT 3 tháng: 51 chạm, 50 bị Risk loại, 1 lệnh thoát SL (win rate 0 %, mẫu quá nhỏ). |
| 2026-12-05 | DEC-OPS-003 | Dashboard hiển thị bot H1/M15, nút Bật/Tắt/Buộc dừng (tối đa 1 bot), container Docker `bot_trade` (BE + FE); 2612 passed (8 lỗi do `notify.yaml` bật tạm, đạt với HEAD). |
| 2026-12-05 | DEC-M15-001 | Khung M15 độc lập (không lọc H1/H4, giữ số nến, tin có timeframe, chống trùng theo timeframe): `--timeframe M15`, store riêng; 2594 passed; chạy live M15 tới tin đầu tiên. |
| 2026-12-05 | DEC-OPS-002 | Dashboard quản lý bot (`scripts/14_management_dashboard.py`): trạng thái thật + danh sách mã, heartbeat trong `12_paper_run.py`, áp dụng nhiều mã khi chạy sau cờ `management.bot.apply_registry` (mặc định tắt). OFFLINE VERIFIED; live chưa kiểm chứng (IP Binance bị cấm). |
| 2026-12-03 | DEC-OPS-001 | Q-074 = 15 s / poll 30 s, TG-11 = 120 s, D-012 / D-019 / D-020 LOCKED, Q-109 (k) `touch_state_stale` không tiêu thụ vùng; smoke test Telegram `scripts/13_telegram_smoke_test.py` (chưa chạy live). Q-081 mở. |
| 2026-12-04 | Prompt #26 (đang làm) | Telegram cài đặt: `.env` 1 chat riêng; **smoke test live PASS** (`message_id=2`), `enabled` trả về `false`; manifest paper run H1 2026-10-01 / H4 2026-06-01; 1 chu kỳ paper run OK (0 tín hiệu). 2026-12-05: mức C – `--send` chạy tới tín hiệu READY đầu tiên (`enabled: true` tạm thời); sửa lệch đồng hồ paper run (`quote_clock_tolerance_seconds`, `quote_after_processing_clock`). |
| 2026-12-03 | #24 | Context 12* → OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE: kiểm định cuối Binance BTCUSDT, không lỗi, không đổi code/rule. Live vẫn chặn (Q-074, TG-11). |
| 2026-11-25 | #19 | Context 10 → IMPLEMENTED – READY FOR REVIEW: DEC-BT-001 (BT-001…BT-008 LOCKED, Q-080 đóng), `backtest/` + mục `backtest` config, test `tests/test_backtest_*.py`. Strategy/engine trước không đổi. Live vẫn tắt. |
| 2026-11-25 | #18 | Context 09 → OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE (LIVE UNVERIFIED): review Telegram Engine, sửa R1–R5, +37 test; Context 10 → NEXT. Rule/strategy không đổi. Live vẫn tắt. |
| 2026-11-21 | #17 | Context 09 → IMPLEMENTED – OFFLINE FUNCTIONAL, LIVE BLOCKED: DEC-TG-001 (TG-11…TG-17 LOCKED, TG-07 SUPERSEDED; Q-072/073/077/100/105/110/111 đóng), `notify/` + `configs/notify.yaml` + `scripts/11_telegram.py` (offline), D-020 (PROPOSED), Q-112; +242 test. Signal/Risk/Entry/… không đổi. Live vẫn tắt. |
| 2026-11-20 | #16 | Context 08 → OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE (LIVE BLOCKED): review sâu Signal Engine, sửa R1–R6 (chạm khác symbol, ràng buộc plan ↔ lần quan sát, ghi trước nhận sau `persist=`, bất biến khi nạp store, khóa đồng thời, `processed_at` naive), +64 test; D-019 bổ sung mục 10–14, Q-109 (g)…(k), Q-110 mới (hạn gửi READY đã lưu – Context 09); Context 09 → NEXT. Engine trước không đổi. Live vẫn tắt. |
| 2026-11-20 | #15 | Context 08 → IMPLEMENTED – READY FOR REVIEW: Signal Engine `signals/` (quyết định READY/BLOCKED/REJECTED, sổ chống trùng, store JSON + JSONL), mục `signal` trong `configs/strategy.yaml`, `paths.signals_dir`, DEC-SIGNAL-001 (SIGNAL-001…006 LOCKED), D-019 (PROPOSED), Q-109; Q-004/070/071/075/099 đóng, Q-074 giữ `null`; test mới `tests/test_signal_*.py`. Các engine trước không đổi. Live vẫn tắt. |
| 2026-11-20 | #14 | Context 07 → COMPLETED (offline): review sâu, sửa R1 (trạng thái chạm cũ), R2 (`plan_id`), R3 (Entry/Dow run lệch cấu hình); +28 test; Q-106 (D-017 LOCKED), Q-107 đóng; D-018 + Q-108 (lộ trình #23/#24 Binance BTCUSDT); Context 08 → NEXT (chặn bởi câu hỏi Signal). Live vẫn tắt. |
| 2026-11-19 | #13 | Context 07 → IMPLEMENTED – READY FOR REVIEW: Risk Engine `strategy/risk/` (SL/TP/R:R, cản, mở rộng TP, chi phí, RISK-017), hàm leverage LEV-002, mục `risk` + `futures_leverage` trong `configs/strategy.yaml`, DEC-RISK-001 (RISK-014…018 LOCKED), D-017 (PROPOSED), Q-106, Q-107; test mới `tests/test_risk_*.py`. Market Data/Swing/Dow/Trendline/Entry không đổi. Live vẫn tắt. |
| 2026-11-19 | #12 | Context 06 → COMPLETED (offline): review, sửa R1 (hash chain đầu vào), R2 (thời điểm chạm theo nến), R3 (quan sát không hợp lệ), R4 (leg sai chiều); `EntryEngine` + `EntrySnapshot` (G1); DEC-ENTRY-002 (D-016 LOCKED, ENTRY-013 thay ENTRY-011); Q-103/Q-104 đóng, Q-105 mới; Context 07 → NEXT. Live vẫn tắt. |
| 2026-11-18 | #11 | Context 06 → IMPLEMENTED – READY FOR REVIEW: Entry Zone Engine `strategy/entry/`, mục `entry` trong `configs/strategy.yaml`, DEC-ENTRY-001 (ENTRY-009…012 LOCKED), D-016 (PROPOSED), Q-103, Q-104; test mới `tests/test_entry_*.py`. Market Data/Swing/Dow/Trendline không đổi. Live vẫn tắt. |
| 2026-11-17 | #10 | Context 05 → COMPLETED (offline): review, sửa R1 (giá không hữu hạn), R2 (snapshot bị sửa neo/Close → fail closed), R3 (NaN trong JSON); +41 test; Q-102 đóng (D-015 LOCKED); Context 06 → NEXT. Live vẫn tắt. |
| 2026-11-17 | #09 | Context 05 → IMPLEMENTED – READY FOR REVIEW: Trendline Engine `strategy/trendline/`, mục `trendline` trong `configs/strategy.yaml`, 139 test mới, DEC-TREND-001 (TREND-008…011 LOCKED), D-015 (PROPOSED), Q-102; Q-101 đóng (D-014 LOCKED). Swing/Dow/Market Data không đổi logic. Live vẫn tắt. |
| 2026-11-17 | #08 | Context 04 → READY FOR ACCEPTANCE (offline): review 6 lớp, không sai logic Dow so với rule LOCKED; sửa R1 (pivot vượt dữ liệu bị lọc im lặng), R2 (snapshot tự mâu thuẫn làm crash), R3 (JSON snapshot hỏng); +44 test (`test_dow_review.py`, `test_dow_pipeline.py`); live vẫn tắt. |
| 2026-11-17 | #07 | Context 04 → IMPLEMENTED – REVIEW PENDING: Dow Engine `strategy/dow/`, mục `dow` trong `configs/strategy.yaml`, 495 test mới, D-014 (PROPOSED), Q-101. Swing/Market Data không đổi. Live vẫn tắt. |
| 2026-11-17 | #00 | Khởi tạo roadmap. |
| 2026-11-17 | DEC-LEV-001 | Ghi nhận đòn bẩy Binance Futures XAUUSDT (LEV-001…004, TG-10): Context 07 hàm tính, 08 tích hợp Signal, 09 hiển thị Telegram. Chỉ tài liệu. Q-099, Q-100 mới. Context 03 không đổi. |
| 2026-11-17 | #06 | Context 03 → READY FOR OWNER ACCEPTANCE (offline): review, sửa R1 (`mode` bắt buộc), R2 (biên equal float), R3 (manifest gắn spec), 19 test review + tăng cường; live vẫn tắt. |
| 2026-11-17 | #05 | Context 03 → IN PROGRESS: Swing Engine `strategy/swing/` (ZigZag ATR 2 cấp, bootstrap, warm-up, manifest, snapshot, fail closed), `configs/strategy.yaml`, 84 test mới. Context 02 được chủ dự án cho phép làm nền (live chưa). Chờ #06. |
| 2026-11-17 | #04 | Context 02: kiểm thử, hardening, MT5 thật. |
| 2026-11-17 | #03 | Context 02 → IN PROGRESS: `market_data/` (MT5 read-only, nến đã đóng H1/H4, kiểm tra chất lượng, ATR SWING-016, quote, replay), sửa lưới H4, test tĩnh ENG-50/53/54. Chờ #04. |
| 2026-11-17 | #02 | Context 01 COMPLETED (chờ nghiệm thu); Context 02 READY; Context 03–07 TODO (không còn câu hỏi mở chặn); 08–10 còn câu hỏi mở. |
| 2026-11-17 | DEC-SWING-002 | SWING-OPEN-01…05 đã giải quyết; Context 03 còn chặn bởi SWING-OPEN-06, 07. |
| 2026-11-17 | DEC-PACK | Rule V1.1 Dow/Trendline/Entry/Risk LOCKED; cột chặn của Context 02–08 thu hẹp. |
| 2026-11-17 | DEC-ARCH-002 | Làm rõ Context 02 (test ENG-53/54), 10 (backtest chỉ mô phỏng), 11 (Deployment = bot thông báo). |
| 2026-11-17 | #01 | Context 01 → IN PROGRESS; Context 02–09 → BLOCKED (câu hỏi CRITICAL/IMPORTANT chưa trả lời); bổ sung câu hỏi mới vào cột chặn. Đặc tả: [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md). |
