# DEC-STRAT-008 — Đưa Trendline V1 vào bot: chế độ M30 riêng

- **Ngày:** 2026-12-06
- **Người quyết định:** chủ dự án. Câu gốc: *"triển khai trendline V1 vào bot nhưng chưa chạy bot"*, rồi *"thôi tiếp tục triển khai M30 vào bot theo recommend hết nhé"*. Câu thứ hai chấp nhận cả 4 khuyến nghị agent đã đưa ra ở bước hỏi ý kiến.
- **Trạng thái:**
  - **LOCKED (chủ dự án)** cho 4 quyết định ở §1 và cho các luật TLV1-001…010 (§2), vì đây là đặc tả Trendline V1 đã đóng băng ở DEC-STRAT-007.
  - Các diễn giải của agent ở §4 là **PROPOSED** (Q-120).
- **Đóng:** Q-118. Trendline V1 được triển khai thành chế độ M30, **chưa chạy**.
- **Không đổi:**
  - TL2 M15 (DEC-STRAT-006), H1/H4 V1.1;
  - RISK, SIGNAL, TG, BT của các khung khác;
  - đặc tả Trendline V1 (DEC-STRAT-007).

## 1. Bốn quyết định của chủ dự án

| # | Câu hỏi | Quyết định |
|---|---|---|
| 1 | Đưa V1 vào bot theo cách nào | **Thêm chế độ M30 riêng** (`--timeframe M30`), có store / ledger riêng. TL2 M15 giữ nguyên. Cùng lúc vẫn tối đa 1 bot (`management.bot.max_running_bots: 1`). |
| 2 | Theo dõi mã nào | **BTCUSDT + ETHUSDT** (sửa ngày 2026-12-06 thành BTCUSDT + SOLUSDT, §6): hai mã có lãi cả hai năm backtest. Cả hai chạy trong **một** tiến trình để giữ một luồng request tới Binance. |
| 3 | Giới hạn số lệnh mở | **Không giới hạn**, đúng như backtest: mỗi lần chạm đầu là một tín hiệu độc lập. |
| 4 | Luật Risk | **Đúng V1 + giữ kiểm tra an toàn.** SL = 2,5 ATR, TP net 4R. Bỏ luật cản trước 2R, TP_2R / mở rộng và luật "SL/TP đã chạm trước lúc vào". Giữ các kiểm tra: quote cũ, dữ liệu lỗi, spread > 0,15 ATR, phí chưa nhập. |

## 2. Luật TLV1 (LOCKED: đặc tả DEC-STRAT-007 cộng quyết định §1)

| ID | Luật |
|---|---|
| TLV1-001 | Khung thực thi **M30**: nến 30m của Binance USDⓈ-M, chỉ dùng nến đã đóng. |
| TLV1-002 | Cấu trúc = **TL2-001…019** nguyên bản (mục `trendline_strategy`): swing thân 3 nến, dãy xen kẽ, Dow UP/DOWN/NEUTRAL, Protected, break 0,1 %, đường A-B-C-D, trạng thái đường, arming / reset, dải chạm max(0,10 × ATR14, 2 × spread, 2 × tick), chạm realtime theo Ask (BUY) / Bid (SELL). |
| TLV1-003 | Lọc xu hướng: **Dow H1** (cùng thuật toán TL2) phải cùng chiều lệnh. Nến H1 được dựng từ hai nến M30 đã đóng của cùng giờ. Dow H1 được đọc tại giờ đóng của nến M30 trạng thái (nến H1 đóng gần nhất tại hoặc trước thời điểm đó). |
| TLV1-004 | Lọc biến động: ATR14 của nến trạng thái ≥ **trung vị ATR14 của 30 ngày** (1 440 nến M30) kết thúc ở nến đó. Có dưới 10 ngày ATR14 thì không vào lệnh. |
| TLV1-005 | **SL = giá vào xấu nhất ∓ 2,5 × ATR14 lúc arming** (giá vào xấu nhất: BUY = cạnh trên dải, SELL = cạnh dưới, RISK-003). Làm tròn ra xa giá vào (RISK-016). Không có pivot, không có buffer. Giữ giới hạn 4 ATR (RISK-008). |
| TLV1-006 | **TP = giá cho đúng net 4R** theo mô hình phí (phí `risk.fees` + trượt giá `slippage_ticks_per_side`, RISK-007/014). Làm tròn ra xa giá vào, nên R:R net ≥ 4,0. Thiếu phí thì loại (`cost_model_incomplete`). |
| TLV1-007 | Không giới hạn số lệnh mở. Mỗi lần chạm đầu của một arming là một tín hiệu độc lập (SIGNAL-001…003). |
| TLV1-008 | Với M30, các luật sau **không áp dụng**: RISK-001/015 (pivot SL), RISK-005/006/009/011/012 (cản, TP_2R, mở rộng, 300 nến), RISK-004 (2,0), RISK-017 (SL/TP chạm trước lúc vào). Vẫn giữ: RISK-003, 007, 008 (ATR / spread ≤ 0,15 ATR / tick / trùng / dải, SL ≤ 4 ATR), 010, 013 (ATR lúc arming), 014, 016. Cũng giữ SIGNAL-001…006, TG, LEV, BT-001…008. |
| TLV1-009 | Lần chạm bị lọc (Dow H1, biến động) vẫn được quyết định (REJECTED) và **tiêu thụ** lần arming (SIGNAL-002), giống mô hình nghiên cứu. |
| TLV1-010 | Mã của chế độ M30: `trendline_v1.symbols` = **[BTCUSDT, ETHUSDT]**, chạy trong một tiến trình. Đổi danh sách mã không đổi định danh luật. |

Mọi giá trị nằm trong mục `trendline_v1` của `configs/strategy.yaml` và được **kiểm tra, không phải lựa chọn**. Giá trị khác sẽ bị từ chối (`TlV1ConfigError`), vì đó là một biến thể khác. Riêng `symbols` cấu hình được.

## 3. Triển khai (Prompt 37)

- **Khung M30:**
  - `market_data/models.py` thêm `Timeframe.M30` và `EXECUTION_TIMEFRAMES[M30] = H1`.
  - `run_manifests(M30) = (M30,)`: không cần manifest H1, vì H1 được dựng từ M30.
  - Kline `30m` của Binance.
- **Chiến lược** `strategy/tlv1/`:
  - `settings.py`: `TlV1Settings`, `load_tlv1_settings`.
  - `engine.py`:
    - `analyze_tlv1` chạy máy TL2 trên M30, và máy TL2 thứ hai trên H1 do `h1_from_m30` dựng;
    - `TlV1RunResult` gồm `state_at`, `direction_at`, `volatility_at`; `TlV1EntryState.h4_trend` = Dow H1 mà Signal đọc;
    - `replay_tlv1_bar_touches` dùng cho backtest.
  - `risk.py`: `TlV1RiskEngine`.
- **Thay đổi ở Risk:**
  - lý do mới `volatility_below_median` / `volatility_unavailable`;
  - `TargetRule.TP_NET_FIXED`;
  - `ATR_STOP_ALGORITHM`: plan VALID không cần `stop` khi SL theo ATR. Các plan khác vẫn bắt buộc có pivot;
  - hook `_Assessment._algorithm`.
- **Live:**
  - `runtime/tlv1_live.py`: `TlV1LiveAnalyzer`, `TlV1Layers`, `trendlines.json` có khối `trendline_v1`;
  - `runtime/paper.py`: M30 chỉ đọc một chuỗi nến;
  - `scripts/12_paper_run.py`: `--timeframe M30`, `--provision-m30`. Lock `data/signals/m30`; store `data/signals/m30/<mã>`; snapshot `data/runtime/m30/<mã>`; heartbeat `data/runtime/m30` (mode `multi`).
- **Dashboard:**
  - thêm mục tiêu M30, kiểm tra manifest của từng mã V1;
  - `management.ui.bots` chấp nhận `M30`, `GOLDBOT_AUTOSTART=M30[:send]`;
  - log M30 không bị tính là log H1.
- **Backtest:** `backtest/trendline_v1.py` (`run_tlv1_backtest`), `scripts/24_trendline_v1_backtest.py`.
- **Test:** `tests/test_trendline_v1.py` (32).

## 4. Diễn giải của agent (PROPOSED, Q-120)

1. **Nến H1 thiếu nửa giờ thì bỏ cả giờ.** Lab giữ nến H1 dựng từ một nến M30 (`dropna`). Trên Binance (24/7) trường hợp này gần như không xảy ra. Bỏ cả giờ là cách an toàn, không tự điền dữ liệu.
2. **Máy Dow H1 bắt đầu từ mốc manifest, làm tròn lên giờ**, cùng mốc với cấu trúc M30. Lab bắt đầu từ đầu dữ liệu tải về; bản backtest production dùng cùng mốc 34 ngày như lab.
3. **Biến động đo ở nến trạng thái**, tức nến M30 đã đóng ngay trước lúc chạm, và trung vị gồm cả nến đó. Đây đúng là cách của lab (`atr[k-1]`, `atr_med[k-1]`).
4. **TP làm tròn ra xa giá vào** để R:R net không dưới 4,0, theo quy tắc làm tròn TP_2R của RISK-016.
5. **Chạm realtime thay cho mô hình nến đóng** của backtest (TL2-019). Bản replay M1 (Prompt 35) cho kết quả gần như nhau (+4,6 % lệnh, edge giữ). Entry realtime trên bot thật **chưa kiểm chứng**.
6. **Giữ kiểm tra spread > 0,15 ATR** dù backtest không có spread. Spread BTC/ETH trên Binance thường 1 tick, rất nhỏ so với 0,15 ATR của M30.
7. **Mốc manifest nên cách hiện tại ≥ 30 ngày** (tối thiểu 10 ngày) để trung vị ATR đã đủ. Mỗi chu kỳ bot đọc lại toàn bộ nến từ mốc này, giống M15. Weight ước tính khoảng 36/30 s cho 2 mã với mốc 1 tháng (giới hạn 2 400/phút). Weight tăng dần theo độ dài lịch sử.
8. **Hai mã chạy tuần tự trong một chu kỳ** của một tiến trình: mỗi mã có kết nối, ledger, Telegram store và snapshot riêng. Lỗi của một mã chỉ làm chu kỳ của mã đó `DATA_UNAVAILABLE`.

## 5. Kiểm chứng

- **Backtest bằng code production** (`scripts/24_trendline_v1_backtest.py`):
  - data.binance.vision 30m, khởi động từ 2024-12-02 (34 ngày);
  - thời gian giao dịch 2025-01-05 → 2026-12-05;
  - phí 0,05 %/chiều, trượt giá 1 tick;
  - mô hình nến đóng.

  Kết quả **trùng hoàn toàn với lab** (DEC-STRAT-007 §2):

| Mã | 2025: lệnh / WR / PF / net | 2026: lệnh / WR / PF / net | Cả kỳ |
|---|---|---|---|
| BTCUSDT | 155 / 25,8 % / 1,39 / +45R | 157 / 31,8 % / 1,87 / +93R | 312 lệnh, WR 28,9 %, +138R, DD 50R, 13,6 lệnh/tháng |
| ETHUSDT | 175 / 25,1 % / 1,34 / +45R | 156 / 23,7 % / 1,24 / +29R | 331 lệnh, WR 24,5 %, +74R, DD 41R, 14,4 lệnh/tháng |

- `pytest`: toàn bộ PASS, gồm 32 test mới. `ruff check` / `ruff format --check` PASS.
- `12_paper_run.py --timeframe M30 --check-only` (offline) hoạt động. Báo thiếu manifest M30 của 2 mã, vì chưa provision.

## 6. Sửa đổi 2026-12-06 (chủ dự án, Prompt 38)

- Chủ dự án: *"chạy 2 mã BTCUSDT, SOLUSDT. có gửi tele. bot báo lệnh đầu tiên thì dừng lại. đừng quá quan trọng báo lệnh tele, cứ cho báo lệnh thoải mái"*.
- TLV1-010: `trendline_v1.symbols` = **[BTCUSDT, SOLUSDT]** (trước đó BTCUSDT, ETHUSDT). Định danh luật (`params_hash`) không đổi.
- Thêm `--stop-after-sent N` cho chế độ M30: bot dừng sau chu kỳ có ít nhất N tin Telegram đã gửi.
- Lần chạy đầu: 16:50Z provision bị Binance trả HTTP 418 ngay request đầu tiên. IP đã bị cấm từ trước, Retry-After 10 857 s. Không gửi thêm request. Lịch chạy lại: 20:00Z provision → `telegram.enabled: true` → `--timeframe M30 --send --stop-after-sent 1` → trả `enabled` về `false` khi bot dừng. Log: `logs/paper_run_m30_send_20261206.log`.

### 6b. Sửa đổi 2026-12-07 (chủ dự án, Prompt 39)

- Chủ dự án: *"tôi đã đổi mạng chạy bot thử xem, xem xét xem chạy 5 mã xem có ổn không. nếu ổn thì cứ chạy"*.
- TLV1-010: `trendline_v1.symbols` = **[BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT]**, 5 mã của lab. `params_hash` không đổi.
- Xem xét:
  - Backtest lab 2 năm, mỗi mã đều dương: BTC +138R, ETH +74R, SOL +55R, XRP +106R, BNB +66R. Có mã-năm âm: SOL 2025, XRP 2025, BNB 2026.
  - Weight Binance ước tính khoảng 16 mỗi mã mỗi chu kỳ (bookTicker 2, nến mới nhất 1–2, lịch sử từ mốc 1–2 request klines). 5 mã khoảng 170/phút, so với mức tự dừng 1 200 và giới hạn IP 2 400. Lịch sử tăng 48 nến mỗi ngày, nên khoảng 1 tháng sau weight lên khoảng 250/phút.
- 17:12Z provision vẫn bị **HTTP 418**, Retry-After 9 538 s. Thời điểm hết cấm trùng lần trước (≈ 19:51Z), tức Binance vẫn thấy cùng IP dù đã đổi mạng. Lịch chạy lại 20:00Z cho 5 mã, log `logs/paper_run_m30_send_20261206b.log`.

## 7. Chưa làm (cần chủ dự án cho phép)

- **Chưa chạy bot, chưa provision manifest M30** (provision có gọi Binance public). Để chạy:
  1. dừng bot khác nếu đang chạy (tối đa 1 bot);
  2. `python scripts/12_paper_run.py --provision-m30 2026-11-01T00:00Z`;
  3. `python scripts/12_paper_run.py --timeframe M30` (chỉ ghi quyết định), hoặc thêm `--send` khi `telegram.enabled: true`.
- Telegram vẫn tắt. Entry realtime, độ trễ quote, phí thật chưa kiểm chứng live.
