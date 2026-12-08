# AGENT HANDOFF

Trạng thái bàn giao giữa các context. Mỗi context **thêm** một mục mới lên đầu mục "Nhật ký" và
cập nhật mục "Trạng thái hiện tại". Không xóa nhật ký cũ.

## Trạng thái hiện tại

- **2026-12-08 – Triển khai `Sweep_Liquidity_v1` (DEC-STRAT-009, `SLV1-001…SLV1-010`, LOCKED chủ dự án):** Chốt bản `N60_v0_RR4.0` với tên `Sweep_Liquidity_v1` (khung `H4` độc lập, 10 Top Coin: `BTC, ETH, SOL, XRP, BNB, ADA, AVAX, DOGE, LINK, LTC`; quét đỉnh/đáy 10 ngày `60` nến H4 + cụm Reclaim `<= 3` nến; `SELL` chỉ khi `close < EMA200`; SL sau râu quét kẹp `[0,5 ATR14, 5% entry]` làm tròn `RISK-016`; TP cố định Set-and-Forget `net 4,0R`; tối đa 1 lệnh mở/mã; signal-only Telegram mẫu icon gọn + đòn bẩy `LEV-002`; không gửi hồi tố quá `900 s`). Code mới: `src/gold_forecast/strategy/sweep_v1/`, `src/gold_forecast/runtime/sweep_v1_live.py`, `scripts/bot_sweep_liquidity_v1.py`, `configs/sweep_liquidity_v1.yaml`, khối `sweep_liquidity_v1` trong `configs/strategy.yaml`, `tests/test_sweep_liquidity_v1.py`, nghiên cứu lưu tại `docs/LIQUIDITY_SWEEP_RESEARCH.md` (gồm hồ sơ 13 ảnh + lưu trữ Altseason `BTC.D`/`ETHBTC` + vùng gom Spot). Backtest parity bằng engine production (5 năm `2022–2026`, 10 Top Coin): `985` lệnh, WR `24,3%`, PF `1,28`, `+210,4R`, `t = +3,35`, DD `49,0R`, **`10/10` mã dương**. `ruff` PASS, `pytest` 236 passed (gồm `ENG-13`, `test_project_structure.py`). Chưa chạy live `--send`; `configs/notify.yaml` giữ mặc định `enabled: false`. Commit & push theo yêu cầu chủ dự án: `Sweep_Liquidity_v1`.
- **Current Context:** 10 – Backtest & Validation · **Completed Prompt:** #20 (review – 2026-12-02). Trạng thái ROADMAP: **OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE**. Sửa (regression `tests/test_backtest_review.py`): R1 `_max_concurrent` – lệnh mở/đóng cùng thời điểm (SL nến vào lệnh, TP gap nến sau) tự triệt tiêu → BT-004 báo thiếu; R2 touch không theo thứ tự thời gian → `ValueError` (ENG-31); R3 plan không có R:R net hữu hạn → `ValueError`, báo cáo từ chối `NaN`. Không đổi rule LOCKED. E2E trên `data/raw` vẫn chưa chạy (kỳ vọng 0 lệnh, `fees: null`).
- **Context 11 – Prompt #21 (2026-12-03):** runtime paper run `src/gold_forecast/runtime/paper.py` (`PaperRunner.run_cycle`: quote → nến đóng H1/H4 từ manifest → Swing LIVE → Dow → Trendline → Entry → chạm → Risk → Signal lưu trước khi nhận → Telegram chỉ khi có notifier; nến H1 đóng chưa nhận → `STATE_NOT_CURRENT`, không tiêu thụ vùng; khởi động lại: ledger + chống trùng chạm từ store, READY chưa gửi được gửi lại qua `recover()`; `RunnerLock` một tiến trình/store), `scripts/12_paper_run.py` (`--check-only` offline, `--provision-h1/-h4` mốc do người vận hành chọn, mặc định một chu kỳ, lặp chỉ với `--interval` rõ ràng – Q-074; Telegram chỉ khi `--send` **và** `telegram.enabled`), `paths.paper_dir: data/paper` (manifest), test `tests/test_paper_run.py` (14). `pytest` 2404 passed / 6 skipped; ruff / format / `git diff --check` PASS. Chưa chạy trên MT5 thật; live vẫn chặn (phí, Q-074, TG-11, parity ATR).
- **Context 11 – Prompt #22 (2026-12-03):** kiểm định paper run. Không phát hiện lỗi; không đổi code engine/rule. Thêm regression `tests/test_paper_run.py`: E2E với Swing thật (LIVE, không mốc tay) qua `MarketDataService` + replay, thăm dò 2 lần/nến – chỉ nến đóng, quyết định đọc trên nến H1 đóng gần nhất trước quote, không trùng, khởi động lại mỗi 7 nến cho ledger giống hệt; kiểm tra đầu ra tín hiệu (dải Entry, SL/TP đúng phía, R:R > 0, leverage LEV-002 trên giá vào xấu nhất – SIGNAL-006). Replay ngoài test trên `data/raw` (giá quote mô phỏng = open nến + 1 phút, phí 0 và tuổi quote 30 s chỉ để mô phỏng): 300 nến × 2 lần thăm dò: 600/600 chu kỳ OK, 5 quyết định REJECTED (`obstacle_before_2r`, `sl_exceeds_max_atr` – rule LOCKED), chạy lại có khởi động giữa chừng cho kết quả giống hệt, 0 vấn đề. `pytest` 2405 passed / 6 skipped; ruff / format / `git diff --check` PASS. Cổng triển khai: pipeline + paper run ổn định offline; live vẫn chặn (phí, Q-074, TG-11, parity ATR, chưa chạy MT5/Telegram thật). **#23 (Binance BTCUSDT) cần chủ dự án chốt Q-108 trước.**
- **Prompt #23 (2026-12-03):** chuyển nguồn dữ liệu sang **Binance USDⓈ-M BTCUSDT perpetual** theo quyết định Q-108 (DEC-Q108-001). `market_data/binance.py` (`BinanceFuturesMarketDataSource`: chỉ endpoint public `ping/time/exchangeInfo/klines/ticker/bookTicker`, không API key, không redirect, lỗi mạng/429/5xx/JSON hỏng → retry có giới hạn, 4xx khác không retry, lệch đồng hồ > 5 s → từ chối), `build_market_data_source` (MT5 không còn là nguồn runtime), `MarketDataSettings` `source: binance_usdm` (UTC, `GapRules.always_open`, `max_unexpected_gap_hours: 0.5` → mọi nến thiếu là gap dài/STALE), nến LAST: spread lịch sử = 0 (`SymbolSpecification.bar_spreads`), `executable_band` LAST không dịch spread, `tickSize`/`stepSize` từ `exchangeInfo`, `validate_native_atr` đặt `atr_parity_status` khi tạo manifest, phí 0.05 %/chiều, LEV contract BTCUSDT, nhãn Telegram. Sửa lỗi paper run: lần thăm dò sau trong cùng giờ (cùng bộ nến) bị `quote_after_observed_bars` → nay so với lần fetch hiện tại, đọc state tại `min(quote, observed_until)` (không look-ahead). Test mới `tests/test_market_data_binance.py` (fake HTTP, E2E BTCUSDT có restart). Live vẫn chặn: `quote.max_age_seconds` null (Q-074), `telegram.enabled` false, TG-11 null; chưa chạy Binance thật.
- **Prompt #24 (2026-12-03):** kiểm định cuối runtime Binance BTCUSDT. Không phát hiện lỗi; không đổi code/rule/tham số. Kiểm tra tĩnh: chỉ `build_market_data_source` → `BinanceFuturesMarketDataSource` (nguồn khác → `MarketDataError`), runtime không gọi MT5, chỉ request GET tới endpoint public (không order/account/API key/chữ ký), `telegram.enabled: false`, phí 0.0005/chiều cấu hình được. Dữ liệu Binance thật (public): `10_market_data.py` 1000 nến H1 + 1000 nến H4 đóng, OK không lỗi, nến đang hình thành bị loại, lưới UTC, `tickSize` 0.1 / `stepSize` 0.001, quote → `FRESHNESS_UNKNOWN` (Q-074, fail closed). Paper run thật (root tạm, không ghi `data/paper` của repo, không `--send`): 2 chu kỳ `QUOTE_UNUSABLE`, 0 thông báo, chu kỳ 2 cùng giờ `reanalysed: false` (bản sửa #23 OK). **Đồng hồ máy lệch Binance 5.3 s > giới hạn 5 s → paper run từ chối (đúng thiết kế); cần đồng bộ đồng hồ Windows** (chu kỳ kiểm định chạy với giới hạn 30 s chỉ trong bản config tạm). `pytest` 2438 passed / 6 skipped (MT5); ruff / format / `git diff --check` PASS. Không chạy lại replay 1500 nến MT5/XAUUSD (đã lỗi thời). Live vẫn chặn: Q-074, TG-11, `telegram.enabled` false.
- **2026-12-03 – Quyết định vận hành (DEC-OPS-001):** `quote.max_age_seconds: 15`, paper run poll 30 s (`quote.poll_interval_seconds`, `12_paper_run.py` mặc định lặp, `--once` = một chu kỳ), TG-11 `max_delay_seconds: 120`; D-012 / D-019 / D-020 LOCKED; Q-109 (k): Risk `touch_state_stale` → Signal `BLOCKED touch_state_stale` tạm thời, không lưu, **không tiêu thụ vùng**. Smoke test Telegram `scripts/13_telegram_smoke_test.py --confirm` (`notify/smoke.py`): một tin cố định không phải tín hiệu mỗi chat, một lần thử, không ghi trạng thái; từ chối khi config/bí mật sai, `telegram.enabled: false` (vẫn mặc định) hoặc thiếu `--confirm`. `pytest` 2452 passed / 6 skipped; ruff / format / `git diff --check` PASS. Đồng hồ máy đã đồng bộ (lệch −0,15 s so với Binance). **Chưa commit.** Smoke test live **chưa chạy**.
- **Prompt #26 (2026-12-04, ĐANG LÀM – hướng dẫn từng bước, chờ chủ dự án):** cài đặt + kiểm chứng Telegram. Đã xong: bot tạo qua BotFather, `.env` có `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_IDS` (1 chat riêng, định dạng hợp lệ; `.env` gitignore, chưa từng commit); **smoke test live PASS** (`13_telegram_smoke_test.py --confirm` sau khi chủ dự án đồng ý: `DELIVERED http=200 message_id=2`), sau đó `telegram.enabled` trả về `false`; mẫu tin khớp TG-02/TG-03; `pytest tests/test_notify_*.py tests/test_paper_run.py` 308 passed. Mức A (chạy khô, không `--send`): `10_market_data.py` H1/H4 1000 nến OK; manifest do chủ dự án chọn **H1 `2026-10-01T00:00Z` (1552 nến), H4 `2026-06-01T00:00Z` (1120 nến)** → `data/paper/manifests/` (không ghi đè, DOW-20); `12_paper_run.py --once` status OK, 0 chạm, 0 quyết định, 0 tin. Không đổi code/rule. Phát hiện nhỏ chưa sửa: `10_market_data.py --help` crash trên console cp1252 (ký tự `Ⓢ`); CLAUDE.md còn ghi `--sync` (không còn).
- **Prompt #26 bước 5 (2026-12-05, ĐANG CHẠY):** chủ dự án chọn phương án 2 (mức C) và đồng ý chạy **tới khi có tín hiệu READY đầu tiên**. `configs/notify.yaml` `telegram.enabled: true` (tạm thời); `12_paper_run.py --send` chạy nền từ 04:12Z, log `logs/paper_run_send_20261205.log`; chu kỳ đầu OK, Telegram ON, 0 chạm. Khi tin READY đầu tiên DELIVERED (hoặc lỗi) → dừng tiến trình, **trả `enabled` về `false`**, xem `data/signals/telegram_deliveries.*` + tin trên Telegram, đối chiếu TG-02/TG-03. Nếu context kết thúc khi tiến trình còn chạy/đã chết: kiểm tra `enabled` và trả về `false`. **Sửa lệch đồng hồ (chủ dự án yêu cầu, 2026-12-05):** lần chạy đầu (04:12–04:23Z, 22 chu kỳ, 0 chạm) có 3 chu kỳ `STATE_NOT_CURRENT quote_after_observed_bars` giả: `paper.py` so `quote.observed_at` (đồng hồ Binance) với `h1.as_of` (đồng hồ máy), máy chậm vài chục ms. Sửa: `PaperRunner(quote_clock_tolerance_seconds=)` (mặc định 0; script truyền `binance.max_clock_skew_seconds` = 5 s, giới hạn đã kiểm tra lúc connect) – quote muộn hơn lần đọc nến tối đa dung sai vẫn được so; nến đóng ở giữa vẫn bị `missing_hours` bắt (dùng giờ của quote → `h1_bar_not_received`, không look-ahead). Cùng gốc: quote có giờ Binance muộn hơn `processed_at` (máy) → SIGNAL-004 ghi `BLOCKED observation_after_processing` và **tiêu thụ vùng vĩnh viễn** – nay kiểm tra trước: `STATE_NOT_CURRENT quote_after_processing_clock`, không lưu, thử lại chu kỳ sau. Không đổi rule LOCKED. Regression `tests/test_paper_run.py` (+9: dung sai, nến đóng chưa nhận, ngoài dung sai, quote sau đồng hồ xử lý, kiểm tra tham số). Bot chạy lại từ 04:24Z, log `logs/paper_run_send_20261205b.log`.
- **2026-12-05 04:52Z – DỪNG (Binance cấm IP):** lần chạy 2 (bản sửa đồng hồ): 53 chu kỳ, 50 OK, 0 chạm, 0 lần `quote_after_observed_bars`; 04:50:43Z HTTP 429 → service thử lại + reconnect `ping` sau 2 s (vẫn 429) → chu kỳ sau HTTP 418 (`retry-after: 1375` s, cấm IP tự động vì không lùi lại sau 429). Đã dừng bot, `telegram.enabled` trả về `false`. Weight của bot ≈ 34/chu kỳ (~70/phút, giới hạn 2400) → nguyên nhân 429 nhiều khả năng là client khác cùng IP (phiên đang làm DEC-OPS-002 import `management/` lúc ~04:47Z – chưa xác nhận). **Đã sửa (chủ dự án yêu cầu):** `market_data/binance.py` – HTTP 429/418 → `BinanceRateLimitError` (không retry, kể cả khi reconnect) + cool-down `Retry-After` (thiếu/hỏng: 60 s cho 429, 600 s cho 418; tối đa 3 ngày), trong cool-down mọi request bị từ chối cục bộ (không gọi mạng) → chu kỳ `DATA_UNAVAILABLE`; header IP `X-MBX-USED-WEIGHT-1M` ≥ `weight_soft_limit` (1200/2400) → nghỉ 60 s trước khi bị 429. Regression `tests/test_market_data_binance.py` (+9 hàm). `pytest` (HEAD + bản sửa, không gồm code DEC-OPS-002 của phiên khác) 2476 passed / 6 skipped. Chạy lại bot: sau khi hết cấm (~05:15Z) **và** phiên khác ngừng sửa file (chủ dự án yêu cầu chờ).
- **2026-12-05 – Dashboard quản lý bot (DEC-OPS-002):** `scripts/14_management_dashboard.py` (http://127.0.0.1:8765), trạng thái thật (khóa OS + heartbeat `data/runtime/bot_status.json` + PID, log cho bot bản cũ), quản lý mã `data/runtime/symbols.json`, kiểm tra `exchangeInfo`, tạo manifest. `12_paper_run.py` ghi heartbeat; nhánh nhiều mã (`runtime/supervisor.py`) chỉ khi `management.bot.apply_registry: true` (mặc định false). Không chạy bot / không gọi Binance khi phát triển (IP đang bị cấm). Test: `tests/test_management_*.py`. Chưa kiểm chứng live: dashboard với bot bản mới, validate/provision trên Binance thật. Hướng dẫn [management_dashboard.md](management_dashboard.md).
- **2026-12-05 – Khung M15 độc lập (DEC-M15-001, đóng Q-113):** chủ dự án chốt: M15 không lọc H1/H4, giữ số nến (12 / 300 / 250 / ATR14), `max_unexpected_gap_hours` giữ đơn vị giờ, TG-03 sửa → dòng đầu tin `SYMBOL | TF | SIDE` (cả H1), chống trùng theo symbol + timeframe + setup, chưa backtest. Code: `Timeframe.M15` + `EXECUTION_TIMEFRAMES` {H1: H4, M15: M15} (`market_data/models.py`), kline `15m`; Entry/Risk/Signal đọc khung thực thi từ settings (`EntrySettings/SignalSettings.for_timeframe`), M15 dùng chính Dow M15 làm Dow hướng (không thêm điều kiện); `runtime/paper.py` (một chuỗi M15 ở cả hai vị trí, `m15_bar_not_received`); `12_paper_run.py --timeframe M15 --provision-m15` (tiến trình riêng, store `data/signals/m15`, heartbeat `data/runtime/m15`); `notify/formatter.py`. Hash/ID luồng H1 không đổi. Sửa kèm: `management/validation.py` bắt `BinanceRateLimitError` (test dashboard 418). Test mới `tests/test_m15_strategy.py` (16). Manifest M15 BTCUSDT anchor 2026-11-21T00:00Z (1367 nến, không gap). Chạy live M15 `--send` (enabled tạm `true`) tới tin đầu tiên: xem TEST_REPORT. Git (2026-12-05, theo yêu cầu chủ dự án): 3 commit cục bộ, **không push** – sửa rate limit, dashboard DEC-OPS-002, M15; `configs/notify.yaml` không commit (đang `enabled: true` cho lần chạy live).
- **2026-12-05 – Bật/tắt bot từ dashboard + Docker `bot_trade` (DEC-OPS-003):**
  - Nguyên nhân dashboard không hiển thị gì: nó chỉ đọc khóa/heartbeat H1, trong khi bot M15 dùng `data/signals/m15` / `data/runtime/m15`. Nay mỗi bot H1/M15 có một thẻ riêng.
  - Nút Bật / Tắt / Buộc dừng. Mặc định `max_running_bots: 1`. Tắt mềm bằng `stop_request.json` (đọc giữa các chu kỳ). Buộc dừng dùng cho bot bản cũ. SIGTERM được xử lý như Ctrl+C. Heartbeat có thêm `control` và `timeframe`.
  - Code: `runtime/control.py`, `management/control.py` (`BotController`), API `POST /api/bots/<TF>/start|stop`.
  - Docker: `Dockerfile`, `docker-compose.yml` (container `bot_trade`, cổng 127.0.0.1:3001, mount data/logs/configs, `.env` qua `env_file`, `GOLDBOT_AUTOSTART`), `.dockerignore`. Image đã build và thử trên bản sao dữ liệu: thấy bot host là "chạy ở nơi khác", chặn bật trùng.
  - Không chạy thêm bot nào, không động vào bot M15 đang chạy (PID 19932, code cũ → chỉ Buộc dừng được). Dashboard đang mở của chủ dự án (PID 17020) chạy code cũ: phải khởi động lại mới thấy giao diện mới.
  - Hướng dẫn: [docker.md](docker.md), [management_dashboard.md](management_dashboard.md). Chưa commit.
- **2026-12-05 – Dashboard chỉ M15 + chọn mã (DEC-OPS-003 §5):**
  - `management.ui.bots: [M15]`: H1/H4 bị ẩn, không bật được từ dashboard (code giữ nguyên).
  - Nút **+ Thêm mã** mở danh sách mã USDT perpetual có tìm kiếm (`GET /api/symbols/catalog`, `BinanceFuturesMarketDataSource.tradable_symbols`, cache 30 phút). Bỏ ô mốc H1/H4.
  - Giờ trên giao diện là giờ Việt Nam (chỉ hiển thị). Bot M15 vẫn chỉ chạy BTCUSDT; mã thêm vào chỉ được lưu.
- **2026-12-05 – Backtest M15 (DEC-M15-001 M15-005):**
  - `run_backtest_pipeline` nhận chuỗi M15 ở cả hai vị trí; độ dài nến lấy theo timeframe.
  - `backtest/vision.py`: kho `data.binance.vision`, không tốn API weight. `LocalBinanceHttp` cho nến đi qua đường market data của bot.
  - Script: `scripts/15_backtest.py`. Test: `tests/test_backtest_m15.py` (7).
  - Kết quả 3 tháng (2026-09-05 → 2026-12-05): 8736 nến, 51 chạm. 50 bị Risk loại (`obstacle_before_2r` 50, `sl_exceeds_max_atr` 21). 1 lệnh, thoát SL → win rate 0 %, −1R.
  - Không động vào bot đang chạy. Chưa commit.
- **2026-12-05 14:04Z – Dừng bot M15 (chủ dự án yêu cầu: rule quá chặt):**
  - Đã buộc dừng PID 19932/20720. Bot chưa gửi tín hiệu nào. `telegram.enabled` đã trả về `false` (bằng HEAD).
  - Chủ dự án yêu cầu thiết kế lại Swing/Dow/Trendline/Entry (Q-114). Đã chốt một phần; phần còn lại chờ prompt của chủ dự án.
  - **Chưa triển khai, không chạy bot** cho tới khi Q-114 được chốt.
- **2026-12-05 – Trendline Strategy V2 cho M15 (Prompt 21 + Prompt 22, DEC-STRAT-002, đóng Q-114):**
  - Thay Swing/Dow/Trendline/Entry **chỉ cho M15**: swing 3 nến theo thân, Dow UP/DOWN/NEUTRAL, Protected ± 0,1 %, trendline A-B-C-D, vòng đời ACTIVE/WEAKENED/INVALIDATED/SUPERSEDED, chạm realtime. Rule TL2-001…020 ([STRATEGY_RULES §8.5](STRATEGY_RULES.md)). H1/H4 không đổi.
  - Risk / Signal / Telegram / Binance feed / dashboard giữ nguyên code. `TlRiskEngine` dùng lại `risk.engine._Assessment`.
  - Code mới: `strategy/tl/`, `runtime/tl_live.py`, `runtime/trendline_store.py` (`data/runtime/m15/trendlines.json`, phát hiện repaint → chặn), `backtest/trendline.py`.
  - Code sửa: `backtest/engine.py` (`run_touches`), `runtime/paper.py` (hook), `scripts/12_paper_run.py` (M15 → `build_tl_runner`), `scripts/15_backtest.py`, `configs/strategy.yaml` (`trendline_strategy`).
  - Test mới: `tests/test_tl_strategy.py` (21), `tests/test_tl_live.py` (7), `tests/tl_fixtures.py`. Bao phủ 10 trường hợp bắt buộc của Prompt 22.
  - Kiểm tra: `pytest` 2659 passed / 6 skipped; ruff check / format PASS; `git diff --check` PASS.
  - Backtest 3 tháng BTCUSDT M15 (mô hình nến OHLC, **không phải** realtime): 342 đường, 262 chạm, 25 lệnh (8 TP / 17 SL), win rate 32 %, PF 0,94, expectancy −0,04R, max DD 9R. Risk loại 233 lần vì `obstacle_before_2r`.
  - Diễn giải của agent: PROPOSED (Q-115). **Bot không chạy**, chưa commit.
- **2026-12-05 – Nghiên cứu M15 (7 vòng, ủy quyền):** không biến thể nào có lợi thế (PF gộp 5 coin khoảng 0,8–0,93; vào lệnh ở nến D: win rate đúng mức ngẫu nhiên). Chi tiết: TEST_REPORT. Code / rule không đổi.
- **2026-12-06 – Nghiên cứu tiếp (TEST_REPORT dòng 8–11, code / rule production không đổi):**
  - Dòng 8: TP dưới kháng cự + dời SL về hòa vốn (BE). Không giúp.
  - Dòng 9: 24 kiểu điểm vào M15 (chạm trendline, chạm rồi bật lại, xác nhận HL, hồi về EMA). Cả 24 âm sau phí taker; trước phí khoảng 0.
  - Dòng 10: H4, 2 năm, 5 coin. Engine TL2 thật PF 0,91. Biến thể tốt nhất của bộ mô phỏng nhanh không đạt khi kiểm tra trên holdout 12/2023 → 12/2024. **Holdout này đã dùng hết**: lần kiểm tra khách quan sau cần dữ liệu mới (coin khác hoặc thời gian sau).
  - Dòng 11: **Dow Pullback** theo yêu cầu của chủ dự án (chỉ Dow M15, LIMIT ở mức hồi 1/3 / 1/2 / 2/3, SL tại Protected, TP production, khớp lệnh trên M1, maker 0,02 % / taker 0,05 %). BTCUSDT 12/2025 → 12/2026: PF 0,85 / 0,74 / 0,70, trước phí khoảng 0.
    - Script: `scripts/16_dow_pullback_backtest.py`.
    - Báo cáo: [TEST_REPORT_DOW_RETRACEMENT_BTCUSDT_M15.md](TEST_REPORT_DOW_RETRACEMENT_BTCUSDT_M15.md).
  - Kết luận chung: trên M15 chưa tìm được điểm vào nào có lợi thế trước phí. Phí taker (khoảng 0,1–0,25R/lệnh) quyết định kết quả.
  - Script thử nhanh (`fastsim.py`, `exp2.py` có cờ bỏ qua kiểm tra H4) nằm trong scratchpad của phiên trước và có thể đã mất. Chỉ `16_dow_pullback_backtest.py` nằm trong repo.
- **2026-12-06 – DEC-STRAT-006 (chủ dự án): M15 quay lại nguyên bản TL2 (`885399b`, R:R 1:2).** TL2-021…028 WITHDRAWN, Q-116 / Q-117 đóng; code TL2 + Risk + config + test y hệt `885399b`.
  - Backtest 1 năm BTCUSDT M15 (`scripts/15_backtest.py`): 127 lệnh, WR 29,1 %, PF 0,90, −8,9R, DD 21R; IS PF 0,85, OOS PF 1,04.
  - Chờ chủ dự án quyết định. M15 chưa bật tín hiệu.
- **2026-12-06 – DEC-STRAT-005 (chủ dự án): M15 quay lại cấu trúc TL2 bản đầu (`885399b`, dãy swing xen kẽ TL2-004…006), giữ luật RR mới TL2-025…028.** TL2-021…024 WITHDRAWN, Q-116 đóng. `machine.py` khôi phục; `sequence: alternating_keep_extreme_later_on_tie`, bỏ `pullback_min_ratio`; `RULE_VERSION` TL2-1.4. 2664 passed.
  - Backtest 1 năm BTCUSDT M15 (`scripts/17_m15_entry_compare.py`): trendline 378 lệnh, WR 16,4 %, PF 0,78, −70R; Dow 0,382 có 409 lệnh, WR 15,6 %, PF 0,74, −91R. WR hòa vốn khoảng 20 % (R:R net ≈ 3,96). 80–85 % lệnh có TP 4R vì không có vùng cũ trong 300 nến.
  - Hướng tiếp theo do chủ dự án quyết định. M15 vẫn chưa nên bật tín hiệu.
  - Lưu ý hiệu năng: `TlRunResult.structure_at` dựng lại toàn bộ dãy swing ở mỗi lần đánh giá Risk, nên backtest 1 năm mất khoảng 12 phút.
- **2026-12-06 – Backtest 1 năm M15 BTCUSDT theo luật mới (TEST_REPORT cùng ngày):** `scripts/17_m15_entry_compare.py`. Entry trendline vs entry Dow 0,382; ngoài entry, mọi phần dùng chung code production. Kết quả: trendline 3 lệnh (0 thắng, −3R), Dow 0,382 có 0 lệnh (5 lần chạm đều bị loại `sl_exceeds_max_atr`).
  - Nguyên nhân: cấu trúc TL2-021…024 chỉ xác nhận 18 pivot/năm, Dow NEUTRAL 66 % thời gian. Sóng quá lớn nên SL dưới Z cách 6–73 ATR, vượt giới hạn 4 ATR.
  - Chờ chủ dự án quyết định hướng tiếp theo. Mặc định backtest từ nay: data.binance.vision, 1 năm, BTCUSDT.
- **2026-12-06 – DEC-STRAT-004 bổ sung TL2-028 (chủ dự án chọn cách 1):** TP vùng E tối đa net 4R; không có vùng → TP net 4R (thay "không giới hạn trên" và `no_target_zone`). Code: `plan_zone_target` (`strategy/tl/risk.py`), `TargetRule.TP_4R_NO_ZONE`, bỏ `RejectReason.NO_TARGET_ZONE`, `targets.max_net_rr: 4.0`, `targets.no_zone: max_net_rr`, `RULE_VERSION` TL2-1.3. Chưa backtest, chưa chạy bot.
- **2026-12-06 – DEC-STRAT-004, luật lệnh M15 (TL2-025…027 → nay TL2-025…028, LOCKED chủ dự án):**
  - Entry và SL giữ nguyên. R:R net tại TP ≥ 3, không giới hạn trên. TP = thân của đỉnh (đáy) cũ đã xác nhận gần nhất **vượt đỉnh sóng hiện tại** (không TP ở HH cũ), trong 300 nến lúc arming, trừ (cộng) 0,10 ATR14. Không có vùng → `no_target_zone`. Không còn rule cản trước 2R cho M15.
  - Code: hook `_Assessment._targets` / `_min_net_rr` trong `risk/engine.py` (H1/H4 không đổi hành vi); override trong `strategy/tl/risk.py`; `TargetRule.TP_RESISTANCE_ZONE`, `RejectReason.NO_TARGET_ZONE`; settings `trendline_strategy.targets` (LOCKED), `RULE_VERSION` TL2-1.2.
  - Sửa lỗi DEC-STRAT-003: lần đảo chiều không còn tạo trend (trước đây có thể ra DOWN đúng lúc giá đảo lên); chỉ cặp đỉnh/đáy xác nhận mới tạo trend.
  - Diễn giải agent: Q-117. `pytest` 2671 passed / 6 skipped; ruff PASS. **Chưa backtest, chưa chạy bot.**
- **2026-12-06 – DEC-STRAT-003, cấu trúc Dow đã xác nhận cho M15 (TL2-021…024, LOCKED chủ dự án):**
  - Pullback chỉ tính khi ≥ 0,382 sóng đẩy; nông hơn thì "HL cũ vẫn ở A". HL chỉ được xác nhận khi có nến đóng cửa vượt **thân** đỉnh B (nến D), và đường A-C sinh đúng lúc đó. A là đáy đã xác nhận; đáy đầu trend được xác nhận khi phá LH cuối. Dow và Protected chỉ dùng pivot đã xác nhận.
  - Code: `strategy/tl/machine.py` (`_track`, `_structure`, `_reanchor`, `_evaluate_trend`, `_protect`, `_new_lines`); `SequenceSwing.confirmed_index/confirmed_at`; `TlRunResult.swings`; settings `pullback_min_ratio` 0.382 LOCKED, `sequence: confirmed_by_close_beyond_extreme`, `RULE_VERSION` TL2-1.1. Risk đọc pivot đã xác nhận (`labeled_at` = lần xác nhận cấu trúc).
  - Diễn giải agent: Q-116 (PROPOSED). Mốc bản cũ (WR 32 %): commit `885399b`.
  - Test: `pytest` 2667 passed / 6 skipped; ruff PASS. **Chưa backtest, chưa chạy bot.**
  - Tiếp theo: (đã làm) luật TP → DEC-STRAT-004.
- **Next (2026-12-06, trước DEC-STRAT-003):**
  - Chủ dự án quyết định hướng tiếp theo. Agent đề xuất **không bật tín hiệu M15**.
  - Các lựa chọn đã nêu:
    - (a) khung lớn hơn (H4 / ngày) và chạy nhiều coin, kiểm tra trên các coin chưa dùng;
    - (b) để bot ở chế độ quan sát (ghi tín hiệu, không gửi Telegram);
    - (c) một nguồn lợi thế khác.
  - Q-115 (diễn giải TL2, RISK-011 với M15) vẫn chờ duyệt. Bot dừng, `telegram.enabled: false`.
  - Git: các thay đổi từ Prompt 21 + 22 (TL2), các dashboard M15 / Docker / backtest M15 và phần nghiên cứu **chưa commit** (xem `git status`). Theo yêu cầu chủ dự án: commit nhưng **không push**, không commit `.env`. Q-081 vẫn mở.
- Context 09: OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE (Q-112), LIVE UNVERIFIED; không đổi ở #19.
- Context 08: OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE (Q-109), không đổi ở Prompt #17.
- Code:
  - `src/gold_forecast/market_data/` (02), `strategy/swing/` (03), `strategy/dow/` (04), `strategy/trendline/` (05), `strategy/entry/` (06), `strategy/risk/` (07), `signals/` (08), **`notify/` (09)**.
  - Config: `configs/strategy.yaml` `swing`, `dow`, `trendline`, `entry`, `risk` (`fees: null`), `futures_leverage`, `signal` (LOCKED); `configs/market_data.yaml` `quote.max_age_seconds: null` (Q-074); `configs/base.yaml` `paths.signals_dir: data/signals`; **`configs/notify.yaml` `telegram` (LOCKED TG-11…TG-17 kiểm tra khi load; `enabled: false`, `delivery.max_delay_seconds: null`)**; `.env.example` thêm `TELEGRAM_BOT_TOKEN=`, `TELEGRAM_CHAT_IDS=` (rỗng).
  - Hướng dẫn: [swing_engine.md](swing_engine.md), [dow_engine.md](dow_engine.md), [trendline_engine.md](trendline_engine.md), [entry_engine.md](entry_engine.md), [risk_engine.md](risk_engine.md), [signal_engine.md](signal_engine.md), **[telegram_engine.md](telegram_engine.md)**.
  - Script: `scripts/11_telegram.py` (kiểm tra cấu hình/bí mật + xem trước tin, **offline, không bao giờ gửi**). Runtime paper run: `scripts/12_paper_run.py` (Context 11).
- Test (2026-12-02, Prompt #20, Python 3.13.7 – `.venv`): `pytest` **2390 passed / 6 skipped**; ruff check / format --check / `git diff --check`: PASS.
- Test (2026-11-25, Prompt #18, Python 3.13.7 – `.venv`):
  - `pytest` **2348 passed / 6 skipped** (`mt5_live`).
  - Telegram: **279** test (`tests/test_notify_*.py`, +37 `tests/test_notify_review.py`); Notify + Signal + cấu trúc `-W error`: **578 passed**.
  - `ruff check .` / `ruff format --check .` / `git diff --check`: PASS.
  - **TELEGRAM LIVE SMOKE TEST: NOT RUN (UNVERIFIED). MT5 LIVE: UNVERIFIED.** Chi tiết: [TEST_REPORT.md](TEST_REPORT.md).
- Dữ liệu: `data/raw` không bị sửa; test Telegram chỉ ghi vào `tmp_path`; không request mạng nào (fixture `no_network`).
- Git: Prompt #13 đã commit + push (`75fe096`); thay đổi Prompt #14, #15, #16 **và** #17 **chưa commit** (chờ chủ dự án cho phép; quy ước: một commit mỗi prompt – thay đổi nằm chung trong cây làm việc).
- **Lộ trình (D-018):** sau Prompt #22 – #23 chuyển nguồn sang Binance USDⓈ-M Futures BTCUSDT, #24 kiểm thử lại; Q-108 phải chốt trước #23. Telegram Engine không phụ thuộc MT5/symbol: chỉ đổi `price_source_label` / `leverage_exchange_label` / `futures_leverage.contract` trong config.

### Quy tắc đã khóa ([STRATEGY_RULES.md](STRATEGY_RULES.md))

| Nhóm | Rule | Nguồn |
|---|---|---|
| Chung / signal-only | GEN-01…05, ARCH-001…008 | D-001…D-003, DEC-ARCH-002 |
| Swing | SWG-01…04, SWING-001…020, SWING-021…023 (delegation) | DEC-SWING-001, DEC-SWING-002, DEC-AGENT-001 |
| Dow | DOW-01…06, DOW-11…22 (+ D-014 LOCKED) | Prompt #00, DEC-PACK, Q-101 |
| Trendline | TL-01…06, TREND-001…011 (+ D-015 LOCKED) | Prompt #00, DEC-PACK, DEC-AGENT-001, DEC-TREND-001, Q-102 |
| Entry | ENT-01…06, ENT-08, ENTRY-001…010, ENTRY-012, ENTRY-013 (+ D-016 LOCKED) | Prompt #00, DEC-PACK, DEC-ENTRY-001, DEC-ENTRY-002 |
| SL/TP/Risk | SL-04, TP-01…04, TP-06, RISK-001…018 (+ D-017 LOCKED) | Prompt #00, DEC-PACK, DEC-AGENT-001, DEC-RISK-001 |
| Telegram / Signal | TG-01…06, TG-08, TG-09, SIGNAL-001…006, **TG-11…TG-17** (TG-07 SUPERSEDED) | D-001, DEC-PACK, DEC-SIGNAL-001, **DEC-TG-001** |
| Leverage (hiển thị) | LEV-001…004, TG-10 | DEC-LEV-001 |
| Kỹ thuật | ENG-01…57 | ENGINEERING_RULES |

Truy vết ([RULE_TRACEABILITY.md](RULE_TRACEABILITY.md)):

| Nhóm | Mục | VERIFIED | PARTIAL |
|---|---|---|---|
| Swing | 1.2b, 4.3, 4.4 | như Prompt #08 | SWING-017 (ATR PARITY UNVERIFIED) |
| Dow | 1.3, 1.9 | như Prompt #08 | – |
| Trendline | 1.4, 1.10, 4.8, 4.9 | TL-01…06, TREND-001…011 | – |
| Entry | 1.5, 1.11, 4.10…4.12 | ENT-01…06, ENTRY-001…006, ENTRY-008…010, ENTRY-012, ENTRY-013 | ENTRY-007 (live, Q-074), ENT-08 |
| Risk | 1.6, 1.7, 1.12, 4.12, 4.13 | SL-04, TP-01…04, RISK-001…006, RISK-009, RISK-011…018, LEV-002 | RISK-007, RISK-008, RISK-010 |
| Signal | 1.8, 1.13, 1.14, 1.15, 4.14, 4.15 | SIGNAL-001…006, TG-08, TG-09, LEV-003, LEV-004 (offline) | – |
| Telegram | 1.8, 1.14, 1.16, 4.16 | TG-01 (static), TG-02…05, TG-10, TG-11…TG-17, LEV-001, ENG-40/41 phía Telegram (**offline**) | TG-06 (như GEN-04); live UNVERIFIED |

### Câu hỏi còn mở / live blockers

- **Mới (Prompt #17):** Q-112 (xác nhận D-020 – nghiệm thu 09). **Đã đóng (DEC-TG-001):** Q-072, Q-073, Q-077, Q-100, Q-105, Q-110, Q-111.
- Q-109 (xác nhận D-019 – nghiệm thu 08).
- **Q-074:** `quote.max_age_seconds` **và** hạn gửi Telegram `telegram.delivery.max_delay_seconds` đều `null` → không gì gửi được; chốt trước paper run.
- **Phí giao dịch:** `fees: null` → mọi plan REJECTED (RISK-014).
- Q-098 (D-013 Swing), Q-108 (migration – #23).
- **Live blockers (không che giấu):** SWING-017 ATR parity **UNVERIFIED**; Q-074; hạn gửi TG-11 `null`; `telegram.enabled: false`; chưa có token/chat thật, smoke test Telegram live chưa chạy; Q-097 (runtime); Q-096 (Python 3.11); Q-095 / D-012 PROPOSED; phí chưa nhập.
- Theo context: Backtest (10): Q-080. Paper run (11): Q-005, Q-081, Q-074 (ngưỡng/nhịp chạy + hạn gửi), Q-097. Migration (#23/#24): Q-108. Quản trị: Q-001, Q-003, Q-006, Q-007.
- Decision PROPOSED: D-007…D-013, D-019, **D-020**. Decision đã duyệt: D-014…D-017, DEC-LEV-001, DEC-TREND-001, DEC-ENTRY-001, DEC-ENTRY-002, DEC-RISK-001, DEC-SIGNAL-001, **DEC-TG-001**. Ghi nhận lộ trình: D-018.

### Module bị chặn

| Module | Trạng thái |
|---|---|
| Market Data (02) | IMPLEMENTED + VALIDATED (MT5 thật); chấp nhận làm nền offline; live chưa |
| Swing (03) | IMPLEMENTED + REVIEWED; chờ nghiệm thu + Q-098; live cần parity ATR |
| Dow (04) | IMPLEMENTED + REVIEWED – READY FOR ACCEPTANCE (offline) |
| Trendline (05), Entry (06), Risk (07) | COMPLETED (offline) |
| Signal (08) | OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE; LIVE BLOCKED; Q-109 |
| Telegram (09) | **OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE; LIVE BLOCKED** (Prompt #18, R1–R5 sửa); Q-112 |
| Backtest (10), Paper run (11) | Q-080; Q-005, Q-081, Q-074, Q-097 |

## Bàn giao Context 09 – Prompt #18 (Telegram Notification Engine – Deep Review, Regression Testing & Final Handoff)

**Trạng thái Context 09:** IMPLEMENTED – OFFLINE FUNCTIONAL; **LIVE BLOCKED** (Prompt #17). Xem [telegram_engine.md](telegram_engine.md), [DEC-TG-001](decisions/DEC-TG-001.md), [D-020](DECISIONS.md), [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §9.1, §9.2, [STRATEGY_RULES.md](STRATEGY_RULES.md) §8.2.

**Rule phải đọc trước Prompt #18:** TG-01…06, TG-08…TG-17, SIGNAL-001…006, LEV-001…004, ARCH-001…008, ENG-12/13, ENG-40/41, ENG-56, ENG-63; Q-112 (D-020 (a)…(i)), Q-074, Q-109.

### 1. API thật (`gold_forecast.notify`)

```python
settings = load_telegram_settings()                       # configs/notify.yaml (TelegramConfigError nếu sai LOCKED / thiếu khóa)
service = build_notification_service(settings=, spec=SymbolSpecification, store=DeliveryStore(dir), environ=None, opener=None, clock=None)
service.handle(decision) -> NotificationOutcome           # một SignalDecision; tối đa một lần thử mỗi đích
service.handle_many(signal_ledger.ready())                # poll / restart
NotificationService(settings=, spec=, transport=, destinations=, store=, state=, clock=, secrets=)   # test / tiêm phụ thuộc
assess_eligibility(decision, now=, settings=, symbol=) -> Eligibility       # thuần
format_signal_message(signal, tick_size=, settings=) -> str                 # thuần; MessageFormatError
BotApiTransport(token, api_base_url=, timeout_seconds=, opener=).send_message(chat_id, text) -> SendResult   # không bao giờ ném lỗi
classify_response(status, body, secrets=) -> SendResult                     # thuần
DeliveryStore(dir).load() / .record(state, record) / .read_log()
```

### 2. Hợp đồng
- Chỉ `SignalDecision` `READY` mới tới transport (BLOCKED / REJECTED / SUPPRESSED_DUPLICATE / object khác → `IneligibleReason`, không bản ghi). Không tính lại bất kỳ giá/cổng nào.
- `delivery_id = dlv_ + sha256(signal_id | trade_signal | telegram | destination_ref)`; `destination_ref = dst_ + sha256(telegram | chat_id)`; `message_id` = bằng chứng.
- Trạng thái: `SENDING` → `DELIVERED` / `RETRY_WAIT` / `FAILED` / `EXPIRED`; ba trạng thái cuối không ghi đè.
- Thứ tự: claim `SENDING` ghi trước → gửi → kết quả ghi sau. **At-least-once trong hạn gửi; không exactly-once**; cửa sổ trùng: crash/lỗi ghi sau khi Telegram nhận (restart → gửi lại, `unknown_outcomes` +1), timeout.
- Bí mật: chỉ `.env`; không trong file store, log, `repr`, lỗi (test).

### 3. Fixture tái sử dụng
`tests/notify_fixtures.py` (`LIVE_SIM` = enabled + hạn 60 s – **mô phỏng**, `REPO_TG`, `FakeTelegramTransport` (kịch bản `ok/transient/rate_limited/permanent/unknown`, ngoại lệ, `delay`), `FakeClock`, `ready("buy"|"sell")`, `blocked()`, `rejected()`, `suppressed()`, `with_zone`, `with_signal`, `signal_variant`, `service(...)`, `FAKE_TOKEN`, `CHAT_A/B`); fixture `no_network` trong `tests/conftest.py` (bắt buộc cho mọi test Telegram: `pytestmark = pytest.mark.usefixtures("no_network")`).

### 4. Checklist review Prompt #18
1. Rà từng nhánh `NotificationService.handle` / `_deliver_one` / `_after_send` / `_expire_all`: thứ tự ghi, trạng thái cuối, đếm `attempts` / `unknown_outcomes`, ranh giới hạn gửi (gồm bằng), retry rơi sau hạn → EXPIRED.
2. `classify_response` với các phản hồi thật của Bot API (nhóm bị nâng cấp `migrate_to_chat_id`, 400 "message is too long", 403 bot bị chặn, 429 `retry_after`); kiểm tra redirect bị từ chối; `URLError` lý do khác (SSL).
3. Định dạng: biên làm tròn theo tick (0.05, 0.25, 1, 1e-5), symbol unicode dài, BUY/SELL đối xứng; xác nhận lại không có thông tin TG-03.
4. Đồng thời: nhiều luồng; xác nhận ràng buộc **một tiến trình ghi** mỗi store (cân nhắc khóa file – cần quyết định, không tự thêm).
5. Store: snapshot/log lệch nhau sau crash, file hỏng, NaN, schema lạ.
6. Bí mật: quét log/lỗi/file với token/chat giả; `repr`; ngoại lệ có URL.
7. Tích hợp với Signal: `is_new and deliverable` → `handle`; `ledger.ready()` sau restart; signal ledger không bị sửa.
8. **Smoke test Telegram live**: chỉ khi chủ dự án cho phép rõ ràng + cung cấp token/chat test; chạy riêng (không trong pytest), tin thử nội dung trung tính, ghi kết quả thật vào TEST_REPORT. Không bật `enabled` trong repo.
9. Không nới `quote.max_age_seconds`, parity ATR, phí, hạn gửi. Live vẫn tắt cho tới khi SWING-017, Q-074, hạn gửi TG-11, phí, Q-097 được chốt/xác minh.
10. Trình chủ dự án Q-112 (D-020) và Q-109 (D-019) để nghiệm thu 08/09.

**Lệnh chạy lại:**

```powershell
.\.venv\Scripts\Activate.ps1
pytest tests/test_notify_formatter.py tests/test_notify_eligibility.py tests/test_notify_transport.py tests/test_notify_service.py tests/test_notify_pipeline.py tests/test_notify_safety.py -W error
pytest
ruff check .
ruff format --check .
git diff --check
python scripts/11_telegram.py --preview
```

**Rủi ro còn mở:** cửa sổ trùng at-least-once (TG-11, có chủ đích); một tiến trình ghi mỗi store (không khóa file); một 429 ở một đích không làm chậm đích khác (Telegram giới hạn ~1 tin/giây/chat – mỗi tín hiệu một tin nên chưa cần điều tiết); smoke test live chưa chạy; SWING-017, Q-074, Q-097, Q-096, Q-098, Q-108; phí chưa nhập; store tăng tuyến tính (không TTL – chưa có rule).

## Nhật ký

### 2026-12-07 – Khóa cấm IP dùng chung, chạy thử 10 mã, bot M30 gửi Telegram – Prompt 41

- Chủ dự án: kiểm tra cách lấy giá WebSocket đã chuẩn chưa để chạy rất nhiều mã mà không bị chặn IP; thử 10 mã song song trước; xong thì chạy bot bắn Telegram.
- Đánh giá: WebSocket không tính weight REST; REST chỉ để tải lịch sử / vá nến, có điều tiết 900/phút, 429/418 không retry. **Lỗ hổng đã sửa:** cool-down chỉ nằm trong bộ nhớ → bot khởi động lại, dashboard, provision không biết IP đang bị cấm. Nay `BinanceIpGuard` (`market_data/binance.py`) ghi lệnh cấm vào `data/runtime/binance_ip_guard.json`; mọi client tạo từ settings (`MarketDataSettings.binance_ip_guard_path`: `build_market_data_source`, `shared_rest_source`, dashboard) đọc file trước mỗi request, đang cấm → từ chối tại máy. File hỏng → chặn (fail closed), người vận hành xem rồi xóa. Test `tests/test_market_data_binance.py` (+4 hàm).
- Sửa lỗi Risk Trendline V1: TP net 4R của lệnh SELL có thể âm (backtest ZECUSDT: −14,4, plan VALID) → nay `RejectReason.TP_NOT_POSITIVE` (`tp_not_positive`). Test `tests/test_trendline_v1.py` (+2).
- 10 mã `data/runtime/m30/top10.txt`: BTC, ETH, SOL, XRP, BNB (đã backtest) + DOGE, ZEC, HYPE, 1000PEPE, NEAR (mới; DOGE PF 1,02, ZEC PF 1,10; HYPE / PEPE / NEAR chưa backtest xong). Manifest anchor 2026-11-01T00:00Z.
- Kiểm tra: xem TEST_REPORT cùng ngày (provision 141 weight, chạy thử 300/300 chu kỳ OK, REST 0 sau khởi động).
- **Bot đang chạy (chủ dự án yêu cầu chạy ngay):** từ 02:43Z, `12_paper_run.py --timeframe M30 --symbols-file data/runtime/m30/top10.txt --send`, chạy liên tục (không `--stop-after-sent`), log `logs/paper_run_m30_send10_20261207.log`. `configs/notify.yaml` `telegram.enabled: true` (không commit). **Khi dừng bot: trả `enabled` về `false`.** Nếu context kết thúc: kiểm tra tiến trình, log và `notify.yaml`.
- Cho toàn bộ market (khuyến nghị, chưa làm): chia bookTicker thành nhiều kết nối ≤ 200 stream; khởi động khoảng 12 weight/mã (≈ 8 phút cho 600 mã ở 900/phút); chỉ 7 mã đã backtest.

### 2026-12-07 – DEC-OPS-004: WebSocket cho chế độ M30, thử 200 mã – Prompt 40

- Chủ dự án: làm WebSocket, nếu khả thi thì làm cho 200 mã và xem có chạm giới hạn không.
- Code:
  - `market_data/binance_stream.py`: `BinanceStreamHub`, `BinanceStreamSource`, `parse_book_ticker`, `parse_kline`;
  - REST: `request_weight`, `weight_budget_per_minute`, `exchange_info_ttl_seconds`, `klines` xin đúng số nến;
  - `12_paper_run.py`: M30 mặc định dùng stream, `--rest-poll`, `--symbols-file`, `--skip-missing`, provision có điều tiết;
  - `scripts/25_binance_stream_probe.py`; `binance.stream` trong `configs/market_data.yaml`; `websockets` vào dependency chính.
- Đo 200 mã: 5 300 tin bookTicker/s, 100 tin kline/s, CPU 13,8 %, không lỗi. Một lần phân tích Trendline V1 mất 0,14 s/mã (36 ngày).
- REST của IP 4G vẫn bị 418 (tới khoảng 20:01Z). WebSocket không bị chặn. Danh sách: `data/runtime/m30/top200.txt` (không commit, sinh lại bằng script 25).
- Launcher nền (scratchpad): 20:10Z provision 200 mã → `telegram.enabled: true` → `--timeframe M30 --symbols-file data/runtime/m30/top200.txt --skip-missing --send --stop-after-sent 1` → trả `enabled` về `false`. Log `logs/paper_run_m30_stream_20261206.log`.
- **Nếu context kết thúc trước khi bot dừng:** kiểm tra log và `configs/notify.yaml`.
- Rủi ro: 195 mã ngoài 5 mã đã backtest chưa được kiểm chứng; CPU lúc 200 mã cùng phân tích khi nến đóng chưa đo trên bot thật; nối lại sau 24 h chưa thấy thực tế.

### 2026-12-07 – M30 chạy 5 mã, vẫn bị Binance 418 sau khi đổi mạng – Prompt 39

- Chủ dự án đã đổi mạng, yêu cầu xem xét chạy 5 mã và nếu ổn thì chạy. `trendline_v1.symbols` = [BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT] (DEC-STRAT-008 §6b). Weight ước tính khoảng 170/phút, cả 5 mã dương trên backtest 2 năm.
- Log 05/12: header `X-MBX-USED-WEIGHT-1M` (tính cho cả IP) báo 1 200–1 860, trong khi bot M15 chỉ dùng vài chục/phút. Có nguồn khác trên cùng IP (có thể CGNAT).
- Đã dừng launcher cũ. 17:12Z provision: **HTTP 418**, hết cấm ≈ 19:51Z, trùng lần trước, tức vẫn cùng IP. Không gửi thêm request.
- Launcher mới chạy nền: 20:00Z provision 5 mã, `telegram.enabled: true`, `--timeframe M30 --send --stop-after-sent 1`, khi bot dừng thì trả `enabled` về `false`. Log `logs/paper_run_m30_send_20261206b.log`.
- **Nếu context kết thúc trước khi bot dừng:** kiểm tra log và `configs/notify.yaml`.

### 2026-12-06 – Chạy bot M30 BTCUSDT + SOLUSDT có Telegram tới tín hiệu đầu tiên – Prompt 38

- Chủ dự án yêu cầu chạy M30 với 2 mã BTCUSDT, SOLUSDT, có gửi Telegram, dừng sau lệnh đầu tiên được báo. `trendline_v1.symbols` đổi sang [BTCUSDT, SOLUSDT] (DEC-STRAT-008 §6). Thêm `--stop-after-sent N`.
- Trước khi chạy: không có bot nào sống (heartbeat M15 PID 19932 cũ từ 05/12, tiến trình đã chết; Docker không chạy).
- 16:50Z: provision bị **HTTP 418** ngay request đầu (IP bị cấm từ trước, Retry-After 10 857 s ≈ 19:51Z). Không gửi thêm request.
- Đặt tiến trình nền (script tạm trong scratchpad): chờ tới 20:00Z, provision, `telegram.enabled: true`, chạy `--timeframe M30 --send --stop-after-sent 1`, khi bot dừng thì trả `enabled` về `false`. Log `logs/paper_run_m30_send_20261206.log`.
- **Nếu context kết thúc trước khi bot dừng:** kiểm tra log và `configs/notify.yaml`; khi bot đã dừng mà `enabled` vẫn `true` thì trả về `false`.

### 2026-12-06 – DEC-STRAT-008: Trendline V1 vào bot (chế độ M30, chưa chạy) – Prompt 37

- **Quyết định:** chủ dự án: "thôi tiếp tục triển khai M30 vào bot theo recommend hết nhé", tức chấp nhận 4 khuyến nghị:
  - chế độ `--timeframe M30` riêng, TL2 M15 giữ nguyên;
  - BTCUSDT + ETHUSDT trong một tiến trình;
  - không giới hạn lệnh mở;
  - SL 2,5 ATR / TP net 4R, bỏ luật cản / TP_2R / RISK-017, giữ kiểm tra quote cũ / dữ liệu lỗi / spread > 0,15 ATR / phí null.
- **Luật:** TLV1-001…010 (STRATEGY_RULES §8.6, LOCKED); diễn giải agent PROPOSED (Q-120); Q-118 đóng.
- **Code:**
  - `Timeframe.M30`, `EXECUTION_TIMEFRAMES[M30] = H1`, `run_manifests`;
  - `strategy/tlv1/` (settings / engine / risk);
  - Risk: `ATR_STOP_ALGORITHM`, `TargetRule.TP_NET_FIXED`, 2 lý do mới, hook `_algorithm`;
  - `runtime/tlv1_live.py`, `runtime/paper.py` (M30 đọc một chuỗi);
  - `12_paper_run.py` (`--timeframe M30`, `--provision-m30`, `check_only_m30`, `run_m30`);
  - dashboard (mục tiêu M30, manifest từng mã, `ui.bots` M30, autostart M30, log M30 không tính là H1);
  - `backtest/trendline_v1.py`, `scripts/24_trendline_v1_backtest.py`.
- **Kiểm chứng:**
  - backtest production trùng lab hoàn toàn: BTC 312 lệnh / 28,9 % / +138R, ETH 331 / 24,5 % / +74R;
  - `pytest` toàn bộ PASS, `tests/test_trendline_v1.py` 32 test mới;
  - ruff PASS.
- **Chưa làm (cần chủ dự án cho phép):** provision manifest M30 (`--provision-m30 2026-11-01T00:00Z`, có gọi Binance public), chạy bot M30, bật Telegram. Không chạy bot nào, Telegram tắt. Commit, không push.

### 2026-12-06 – Backtest TL2 M15 production, 1 năm, 5 mã

- Chủ dự án dừng câu hỏi chốt luật triển khai Trendline V1, và yêu cầu backtest lại TL2 M15 trên 5 mã. Việc triển khai V1 vào bot chưa bắt đầu; các điểm cần chốt vẫn mở: chế độ riêng hay thay TL2, mã nào, giới hạn số lệnh mở, ánh xạ Risk.
- Viết `scripts/23_m15_tl2_multi_backtest.py`: pipeline production, spec giả định chỉ giữ trong bộ nhớ cho mã chưa có manifest.
- Kết quả: 542 lệnh, WR 29,2 %, −48,4R; chỉ SOL dương. Chi tiết ở TEST_REPORT.
- Bot không chạy, Telegram tắt. Commit, không push.

### 2026-12-06 – Trendline V1 – M1 Execution Replay

- Chủ dự án duyệt prompt đã sửa: điểm chạm M1 đưa ngược lại vào arming của M30, chạy 3 mô hình (a/b/c), đặt tên script 22, chạy liên tục, chốt trước tiêu chí edge.
- Viết `scripts/22_trendline_v1_m1_replay.py` và 13 test trong `tests/test_trendline_v1_m1_replay.py`. V1 / lab / production không đổi; mô hình (a) tái tạo đúng V1.
- Kết quả: M1 có 1 680 lệnh, WR 25,7 %, +475R, so với M30 có 1 606 lệnh, WR 25,5 %, +439R. Khác biệt chỉ đến từ cách phát hiện chạm; cách thoát lệnh không đổi kết quả. V1 giữ được edge.
- Bot không chạy, Telegram tắt. Commit, không push.

### 2026-12-06 – Nghiên cứu: chạm EMA 34 / 55 theo Dow trên M15

- Chủ dự án yêu cầu: EMA 55 hoặc EMA 34 kết hợp Dow, coi EMA như đường trendline, backtest 2 năm M15. Agent viết `scripts/21_m15_ema_dow_backtest.py`, dùng engine và mô hình lệnh của lab 18.
- Kết quả 5 mã × 2 năm: âm ở mọi biến thể (WR 16–30 %, từ −0,10 đến −0,22R/lệnh), khoảng 150–210 lệnh/tháng mỗi mã. Chi tiết ở TEST_REPORT.
- Bot không chạy, Telegram tắt. Commit, không push.

### 2026-12-06 – RANGE_RETEST với RR 1:4

- Chủ dự án yêu cầu đổi sang RR 1:4 và backtest 1 năm. Script nhận thêm tham số `--rr`; mặc định vẫn là 2 theo spec.
- Kết quả 5 mã, 12/2025 → 12/2026: 2 817 lệnh, WR 19,7 %, −574R; trước phí đúng hòa vốn. Không có edge. Chi tiết ở TEST_REPORT.
- Bot không chạy, Telegram tắt. Commit, không push.

### 2026-12-06 – Backtest RANGE_RETEST (chưa tích hợp bot)

- Chủ dự án gửi spec RANGE_RETEST (range 16 nến M15 theo thân, ≤ 2 ATR, breakout bằng giá đóng cửa, retest realtime vào biên, SL ở râu range, TP 1:2), rồi nói: "backtest trước nhé, chưa code triển khai bot". Chưa tích hợp vào bot, không đụng Trendline / runtime / Telegram.
- Viết `scripts/20_range_retest_backtest.py`: tìm range và breakout trên M15, mô phỏng retest / entry / SL / TP trên M1. Test luật trong `tests/test_range_retest_backtest.py` (29 test).
- Kết quả 5 mã × 2 năm: 5 462 lệnh, WR 31,7 %, −1 173R; trước phí khoảng hòa vốn. Mọi mã, mọi năm, cả BUY lẫn SELL đều âm. Chi tiết ở TEST_REPORT.
- Các cách hiểu của agent ghi ở Q-119. Bot không chạy, Telegram tắt. Commit, không push.

### 2026-12-06 – Nghiên cứu: entry Fibo 0,5 của sóng A-B trên M15

- Chủ dự án yêu cầu: giá hồi về 0,5 sóng đẩy A→B thì vào lệnh, SL dưới râu nến A, TP 1:4, backtest M15 1 năm. Agent viết `scripts/19_m15_fib50_backtest.py`, dùng lại cấu trúc TL2 của lab 18. Chi tiết luật và các cách hiểu nằm trong docstring của script.
- Kết quả BTCUSDT 1 năm, lọc Dow, RR 1:4: 748 lệnh, WR 12,0 %, PF 0,55, −298R. Không tính phí, WR chỉ 18 % (dưới mức hòa vốn 20 %). Năm trước đó cũng âm.
- Không có edge, production không đổi. Bot không chạy, Telegram tắt. Commit, không push.

### 2026-12-06 – DEC-STRAT-007: lưu "Trendline V1"

- Chủ dự án: "hãy lưu lại bản trendline này commit lại và từ giờ gọi đó là bản trendline v1". "Bản này" là ứng viên TL2-30m-H1-Vol của đợt nghiên cứu ủy quyền.
- Trong `scripts/18_m15_lab.py`, hằng số `CANDIDATE` đổi thành `TRENDLINE_V1` (tag `trendline_v1`). Báo cáo đổi thành `m15_lab_trendline_v1_20250105_20261205.json`. Chạy lại 5 coin × 2 năm cho số liệu trùng báo cáo cũ.
- Đã ghi [DEC-STRAT-007](decisions/DEC-STRAT-007.md) và tạo tag cục bộ `trendline-v1`.
- Chưa triển khai vào bot: M15 vẫn chạy TL2 R:R 1:2 (DEC-STRAT-006), Q-118 vẫn mở.
- Bot không chạy, Telegram tắt. Commit, không push.
- Lưu ý tên gọi: "Trendline V1" khác Trendline Engine V1.1 của H1/H4 (Context 05) và khác TL2 (Trendline Strategy V2).

### 2026-12-06 – Nghiên cứu ủy quyền: WR ≥ 34 % ở R:R 1:4

- Chủ dự án giao toàn quyền tìm biến thể đạt WR ≥ 34 % ở R:R 1:4 với 10–20 lệnh/tháng/mã. Agent dựng `scripts/18_m15_lab.py`: tái hiện TL2, khớp production về số đường, số lần chạm và tỷ lệ Dow, chạy 0,7 s thay vì 170 s. Đã chạy 6 vòng.
- Kết quả tốt nhất: TL2 trên nến 30m + Dow H1 + lọc biến động + SL 2,5 ATR. 10 mã-năm đạt WR 25,5 %, +439R; BTC đạt 25,8 % / 31,8 %. **Mục tiêu không đạt**, nên agent dừng vì lọc thêm chỉ là khớp dữ liệu. Báo cáo: [TEST_REPORT_M15_LAB.md](TEST_REPORT_M15_LAB.md).
- Production không đổi (DEC-STRAT-006). Q-118 mở: chủ dự án quyết định có triển khai ứng viên không. Commit, không push.

### 2026-12-06 – DEC-STRAT-006: nguyên bản TL2 R:R 1:2

- Chủ dự án: "quay lại bản trendline RR 1:2 ... bản mà 32% winrate ấy, chạy backtest 1 năm". Khôi phục file từ `885399b`, chạy backtest 1 năm. Kết quả ở TEST_REPORT. Commit, không push.

### 2026-12-06 – DEC-STRAT-005: quay lại cấu trúc WR 32 % + luật RR mới

- Chủ dự án: "quay lại bản winrate 32% và theo luật RR mới". Agent khôi phục cấu trúc `885399b`, giữ TP vùng / 4R / R:R ≥ 3, sửa script 17 cho cấu trúc cũ (Z = Protected, E = HH/LL mới nhất của dãy; mỗi cặp chỉ arm một lần). Chạy backtest 1 năm. Kết quả ở TEST_REPORT. Commit, không push.

### 2026-12-06 – Backtest 1 năm: trendline vs Dow 0,382 (M15 BTCUSDT)

- Chủ dự án yêu cầu: từ nay backtest mặc định dùng archive miễn phí của Binance, 1 năm, BTCUSDT; so sánh entry trendline với entry Dow ở mức hồi 0,38, các luật khác giữ nguyên.
- Script nghiên cứu `scripts/17_m15_entry_compare.py`. Kết quả: 3 lệnh / 0 lệnh. Cấu trúc đã xác nhận quá thưa và giới hạn SL 4 ATR loại hầu hết lần chạm. Không đổi rule. Không chạy bot, không gửi Telegram. Commit, không push.

### 2026-12-06 – TL2-028: TP tối đa 4R

- Chủ dự án: "vẫn ưu tiên RR 1:4". Agent đề xuất cách 1 (TP tại vùng E, tối đa 4R, không có vùng → 4R), chủ dự án chọn. DEC-STRAT-004 bổ sung TL2-028; Q-117 cập nhật (không cần mở rộng cửa sổ 300 nến).
- Không chạy bot, không backtest, không gửi Telegram. Commit, không push.

### 2026-12-06 – DEC-STRAT-004: luật lệnh M15 (R:R ≥ 3, TP tại vùng cũ)

- Chủ dự án mô tả luật lệnh (hình A-B-C + vùng E). Agent hỏi 4 câu (entry/SL, ngưỡng R:R, chọn vùng, vị trí TP), chủ dự án trả lời. Rule TL2-025…027 ([DEC-STRAT-004](decisions/DEC-STRAT-004.md)), Q-117.
- Kèm sửa lỗi turn → DOWN trong NEUTRAL của DEC-STRAT-003 (test hồi quy `test_turn_never_starts_a_trend_only_a_confirmed_pair_does`).
- Không chạy bot, không backtest, không gửi Telegram. Commit, không push.

### 2026-12-06 – DEC-STRAT-003: cấu trúc Dow đã xác nhận (M15)

- Chủ dự án làm rõ lý thuyết Dow (hình A-B-C-D) và trả lời A–D: pullback ≥ 0,382, HL chỉ có khi đóng cửa vượt thân đỉnh, A là đáy đã xác nhận, Dow/Protected theo pivot đã xác nhận.
- Commit mốc `885399b` (toàn bộ TL2 bản cũ + dashboard + nghiên cứu) trước khi sửa. Không push.
- Rule TL2-021…024 ([DEC-STRAT-003](decisions/DEC-STRAT-003.md)), Q-116. Code và test như trong "Trạng thái hiện tại". Không chạy bot, không backtest, không gửi Telegram.

### 2026-12-06 – Nghiên cứu điểm vào M15 / H4 và Dow Pullback

- Chủ dự án ủy quyền vòng lặp nghiên cứu (giới hạn hạn mức tuần 75–80 %). Dữ liệu chỉ lấy từ data.binance.vision, không gọi API Binance, không chạy bot.
- Kết quả: TEST_REPORT dòng 8–11. Không biến thể nào có lợi thế sau phí. Holdout 12/2023 → 12/2024 đã dùng một lần (H4).
- Dow Pullback (yêu cầu có cấu trúc của chủ dự án): `scripts/16_dow_pullback_backtest.py` + [TEST_REPORT_DOW_RETRACEMENT_BTCUSDT_M15.md](TEST_REPORT_DOW_RETRACEMENT_BTCUSDT_M15.md).
  - Dữ liệu dừng ở 2026-12-05 00:00 UTC vì archive ngày 05/12 chưa công bố (404).
  - Dùng lại TlMachine, `CostModel` và `plan_targets`. RISK-011 không áp dụng được (đỉnh HH luôn là vật cản).
  - Toàn bộ 1 552 lệnh đã được dò lại trên M1: 0 lệnh sai.
- Kiểm tra: ruff check / format PASS cho script mới; `tests/test_project_structure.py` 183 passed. Chưa chạy lại toàn bộ `pytest` (code `src/` không đổi trong phiên này).
- Không đổi code `src/`, config, rule LOCKED. Không chạy bot, không gửi Telegram. Chưa commit.

### 2026-12-05 – Prompt 21 + Prompt 22 – Trendline Strategy V2 cho M15 (DEC-STRAT-002)

- Chủ dự án yêu cầu thiết kế lại chiến lược M15 (Prompt 21), vòng đời đường và phá Dow (Prompt 22), và trả lời 4 vòng câu hỏi. Rule TL2-001…020: LOCKED (chủ dự án). Diễn giải của agent: PROPOSED (Q-115).
- Code mới:
  - `src/gold_forecast/strategy/tl/` (`settings`, `models`, `machine`, `engine`, `risk`);
  - `runtime/tl_live.py`, `runtime/trendline_store.py`, `backtest/trendline.py`.
- Code sửa: `backtest/engine.py` (tách `run_touches`), `runtime/paper.py`, `scripts/12_paper_run.py`, `scripts/15_backtest.py`, `configs/strategy.yaml`.
- Test: 28 mới, `pytest` 2659 passed / 6 skipped, ruff PASS.
- Backtest 3 tháng M15 (mô hình nến): 25 lệnh, win rate 32 %, PF 0,94. So với engine cũ: 1 lệnh.
- Không chạy bot, không gửi Telegram, không xóa dữ liệu hay báo cáo cũ (`btcusdt_m15_20260905_20261205.json` vẫn giữ).


### 2026-11-25 – Context 10, Prompt #19 – Backtest Engine V1.1 (triển khai)

- Chủ dự án chốt Q-080 (8 câu, chọn đề xuất): BT-001…BT-008 LOCKED – [DEC-BT-001](decisions/DEC-BT-001.md), STRATEGY_RULES §8.3, DECISIONS, OPEN_QUESTIONS (Q-080 đóng), AGENTS.md, ROADMAP.
- Code mới `src/gold_forecast/backtest/` (`settings`, `simulator`, `metrics`, `engine`): `run_backtest_pipeline` (Market Data series → Swing HISTORICAL → Dow → Trendline → Entry → `replay_bar_touches` → Risk → Signal → `simulate_exit` → chỉ số ALL/IS/OOS) và `run_backtest` trên run có sẵn; lệnh = quyết định Signal mới có `TradeSignal`; `BacktestResult.to_dict()` JSON xác định. Config `configs/strategy.yaml` mục `backtest` (LOCKED). Hướng dẫn [backtest_engine.md](backtest_engine.md).
- Strategy / engine trước không đổi; không gửi Telegram, không lệnh, không migration Binance.
- Test mới `tests/test_backtest_{simulator,metrics,engine}.py` (+ module trong `test_project_structure.py`). `pytest` toàn bộ: 2381 passed / 6 skipped (`mt5_live`; 1 lỗi `test_trading_safety` do chuỗi cấm trong test mới đã sửa, chạy lại các file liên quan PASS); `ruff check .` / `ruff format --check .` PASS.
- Chưa làm: E2E `data/raw`, TEST_REPORT chi tiết (Minimal Token Mode) → #20. Phí `null` → dữ liệu thật 0 lệnh (RISK-014).

### 2026-11-25 – Context 09, Prompt #18 – Review & regression Telegram Engine

- Review `notify/` (eligibility, formatter, transport, store, service), payload TG-02/TG-10/TG-13…16, dedup, retry/429, hạn gửi, restart, bí mật, tích hợp Signal → Telegram. Không đổi rule/strategy/kiến trúc. Sửa: R1 snapshot JSON không phải object → `AttributeError` (nay `DeliveryStoreError`); R2 nhãn chứa U+2028/U+2029 hoặc khoảng trắng đầu/cuối thêm dòng vào tin (nay `MessageFormatError`); R3 đồng hồ lỗi/chạy lùi sau khi Telegram đã trả lời làm mất `message_id` → `SENDING` → gửi trùng sau restart (nay dùng thời điểm thử, không bao giờ sớm hơn lần thử); R4 bản ghi bị sửa (bộ đếm không nguyên, `last_error` không phải chuỗi, `text_sha256` sai dạng, status lạ) được nạp (nay từ chối); R5 `BotApiTransport.send_message` ném lỗi với văn bản không mã hóa được (nay PERMANENT, không request).
- File: `notify/models.py`, `formatter.py`, `service.py`, `transport.py`; test mới `tests/test_notify_review.py` (37; 21 đỏ khi bỏ bản sửa).
- Test: `pytest` 2348 passed / 6 skipped; ruff check/format PASS; `git diff --check` PASS. **Telegram live smoke test: NOT RUN.** MT5 LIVE UNVERIFIED.
- Tồn tại: Q-112, Q-109, Q-074 + hạn gửi TG-11 `null`, phí `null`, SWING-017, Q-097; một tiến trình (một instance) ghi mỗi store – không khóa file (cần quyết định chủ dự án nếu chạy nhiều tiến trình).

### 2026-11-21 – Context 09, Prompt #17 – Telegram Notification Engine V1.1 (triển khai)

**Đã làm**
- Khôi phục trạng thái: Prompt #16 có code + test (chưa commit, cùng #14/#15); Signal Engine OFFLINE VERIFIED, contract bàn giao đọc từ code (`SignalDecision.deliverable`, `SignalLedger.ready()`, `TradeSignal`). Đối chiếu TG-01…10, SIGNAL-001…006, LEV-001…004, Q-072/073/077/100/105/110/111 (mở), Q-004/070/071/075/099 (đóng), Q-074 (`null`).
- **Trước khi code** (memory: chốt gap cùng chủ dự án): trình 8 câu hỏi; chủ dự án chọn phương án đề xuất cho cả 8 → [DEC-TG-001](decisions/DEC-TG-001.md), TG-11…TG-17 LOCKED, TG-07 SUPERSEDED. Xung đột prompt ↔ TG-03 (prompt muốn hiển thị phương pháp Entry và H4/H1) → giữ TG-03 (rule LOCKED thắng prompt).
- Code `src/gold_forecast/notify/`: `settings.py` (LOCKED kiểm tra khi load, `TelegramCredentials` từ `.env`), `models.py`, `eligibility.py`, `formatter.py`, `transport.py` (`BotApiTransport` stdlib, không redirect, `classify_response`), `store.py`, `service.py`. `config.load_notify_config`, `configs/notify.yaml`, `.env.example`, `scripts/11_telegram.py` (offline).
- Test mới (242): `test_notify_formatter.py` (75), `test_notify_eligibility.py` (21), `test_notify_transport.py` (51), `test_notify_service.py` (42), `test_notify_pipeline.py` (10, E1…E8 của prompt), `test_notify_safety.py` (43); `tests/notify_fixtures.py`; fixture `no_network` (`tests/conftest.py`); `test_project_structure.py` (module + file mới).
- Lỗi tự phát hiện khi viết test và đã sửa: regex token/chat id dùng `match` + `$` chấp nhận ký tự xuống dòng ở cuối → `fullmatch`.
- Tài liệu: telegram_engine.md (mới), DEC-TG-001 (mới), STRATEGY_RULES §8.2 + TG-07, DECISIONS (DEC-TG-001, D-020), OPEN_QUESTIONS (7 câu đóng, Q-112), DATA_CONTRACTS §8.1/§9/§9.1/§9.2, RULE_TRACEABILITY (1.8, 1.14, 1.16, 4.16, ENG-40/41), TECHNICAL_SPEC §11, architecture.md, TEST_REPORT, ROADMAP, CLAUDE.md, AGENTS.md, file này.

**Quyết định áp dụng**: TG-01…06, TG-08…TG-17, SIGNAL-003/004, LEV-001/004, ARCH-001…008, ENG-12/13/40/41/56/63. Không sửa rule LOCKED nào ngoài việc thêm TG-11…17 theo quyết định chủ dự án.

**Khác biệt so với mô tả prompt** (repository thắng): không hiển thị phương pháp Entry / khung H4-H1 (TG-03); Signal contract không có trạng thái PENDING/EXPIRED/INVALIDATED (chỉ READY/BLOCKED/REJECTED/SUPPRESSED_DUPLICATE) – chỉ READY được gửi; không có `leverage_display` trên đối tượng (formatter tính theo TG-15); không có symbol giao dịch tách riêng – dòng leverage ghi hợp đồng tham chiếu, giá là giá nguồn (TG-16); văn bản thuần thay cho MarkdownV2/HTML (ít rủi ro nhất, không cần escape).

**Test**: `pytest` 2311 passed / 6 skipped; Notify + Signal + cấu trúc + an toàn `-W error` 545 passed; ruff PASS; `git diff --check` PASS. **Telegram live smoke test: NOT RUN.** MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-112, Q-109, Q-074 + hạn gửi TG-11 (`null`), phí chưa nhập, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-108; một tiến trình ghi mỗi store. Prompt #14…#17 chưa commit.

### 2026-11-20 – Context 08, Prompt #16 – Review, kiểm thử sâu & bàn giao Signal Engine

**Đã làm**
- Khôi phục trạng thái: Prompt #15 có code + test (chưa commit, cùng #14); đối chiếu SIGNAL-001…006, TG-01…10, TREND-006, LEV-001…004, D-019, DATA_CONTRACTS §9; Q-004/070/071/075/099 đã đóng (DEC-SIGNAL-001), Q-074 vẫn `null`.
- Baseline trước sửa: `pytest` 1996 passed / 6 skipped (khớp #15).
- Rà từng nhánh `process` / `decide` / `live_gate_reasons` / ledger / store. Tái hiện 6 lỗi bằng script tạm (ngoài repo) rồi sửa tối thiểu trong `signals/` (Entry/Risk không đổi):
  - R1 chạm khác symbol → `ValueError` thô từ sổ sau khi Risk chạy → `BLOCKED symbol_mismatch` tạm, không lưu.
  - R2 `decide` chỉ so `touch_event_id` (không phụ thuộc quote) → plan của quote 07:05 + chạm 07:20 cùng vùng ra **READY** → `plan_matches_touch` (13 trường) → `plan_touch_mismatch`.
  - R3 engine nhận sổ mới trước khi ghi → ghi lỗi, mọi lần thử lại `is_new=False`, không bao giờ lưu, restart quyết định lại vùng (trái SIGNAL-002) → `process(..., persist=)` gọi trước khi nhận sổ.
  - R4 snapshot bị sửa (NaN, READY từ nến, id lệch, mã lạ, ứng viên thuộc hai vùng, leverage sai giá) được nạp → bất biến chéo + từ chối `NaN`/`Infinity`.
  - R5 hai luồng cùng chạm → một luồng `ValueError` → `RLock` trong `process`.
  - R6 `processed_at` naive lọt qua nhánh đã quyết định → kiểm tra ở đầu mọi nhánh.
- Test mới `tests/test_signal_review.py` (64): hồi quy R1…R6, biên chạm BUY/SELL theo tick (mép, nhiễu float, 1 tick ngoài, xuyên vùng), quote MISSING/STALE/CLOCK_SKEW/FRESHNESS_UNKNOWN/khác symbol/cũ hơn trạng thái, reconnect, chặn tạm không tiêu thụ, chạm đến sai thứ tự, tuổi quote qua 4 mốc DST Mỹ/EU và ±biên, trạng thái sau run, ngoại lệ Risk, round-trip contract, giá lấy nguyên từ RiskPlan, BUY không thành SELL, batch = từng chạm có restart, store không chứa khóa bí mật.
- E2E chỉ đọc `data/raw` tới Signal (script tạm): 40 486 nến H1, 602 ứng viên, 151 chạm; repo: 151 REJECTED; mô phỏng đủ cổng: 148 REJECTED + 3 BLOCKED `observation_not_live_quote`, 0 READY; chạy lại giống hệt.
- Phát hiện xung đột tài liệu: dải Entry không làm tròn tick dù DATA_CONTRACTS §9 nói có → Q-111 (không sửa code). Câu mới cho 09: Q-110 (hạn gửi READY đã lưu).
- Tài liệu: signal_engine.md, DATA_CONTRACTS §9, DECISIONS (D-019 mục 10–14), OPEN_QUESTIONS (Q-109 (g)…(k), Q-110, Q-111), RULE_TRACEABILITY (1.15, TG-05, 4.15), TECHNICAL_SPEC §10, TEST_REPORT, ROADMAP, CLAUDE.md, file này (bàn giao Context 09).

**Quyết định áp dụng**: SIGNAL-001…006, TG-05/08/09, TREND-006, LEV-003/004, SWING-017, ARCH-001…008. Không sửa rule LOCKED; D-019 bổ sung vẫn PROPOSED (Q-109).

**Khác biệt so với mô tả prompt** (repository thắng): đầu vào Risk là `RiskPlan VALID` (không phải `RiskAssessment ACCEPTED`); không có trạng thái PENDING/EXPIRED/INVALIDATED ở Signal (vòng đời ứng viên ở Entry; Signal chỉ quyết định lần chạm đầu – READY/BLOCKED/REJECTED/SUPPRESSED_DUPLICATE); không có outbox/transaction (SIGNAL-005: JSON + JSONL) – bảo đảm thật: tối đa một quyết định mỗi setup, ghi trước khi trả về, bàn giao at-least-once qua `ledger.ready()`.

**Test**: `pytest` 2060 passed / 6 skipped; Signal + Risk `-W error` 312 passed (133 Signal + 179 Risk); ruff PASS; `git diff --check` PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-109, Q-110, Q-111, Q-074 (`null`), phí chưa nhập, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-105, Q-108. Prompt #14, #15, #16 chưa commit.

### 2026-11-20 – Context 08, Prompt #15 – Signal Engine V1.1 (triển khai)

**Đã làm**
- Khôi phục trạng thái: Prompt #14 xong (chưa commit), Context 07 COMPLETED (offline); xác minh Q-004, Q-070, Q-071, Q-074, Q-075, Q-099 còn mở.
- Trình chủ dự án 6 câu trước khi code → DEC-SIGNAL-001 (SIGNAL-001…006); Q-074 giữ `null`.
- Package `src/gold_forecast/signals/`: `settings.py`, `models.py`, `engine.py`, `store.py`, `__init__.py`. Mục `signal` trong `configs/strategy.yaml`; `paths.signals_dir` trong `configs/base.yaml`; `.gitignore` `data/signals/*` + `.gitkeep`; `docs/signal_engine.md`.
- Test mới: `tests/signal_fixtures.py` + `test_signal_engine.py` (29), `test_signal_store.py` (7), `test_signal_replay.py` (7), `test_signal_safety.py` (26); `test_project_structure.py` (+5 module, +1 thư mục).
- Tự rà và sửa trước bàn giao: S1 – khóa sổ không còn gồm ngưỡng tuổi quote (`ledger_hash`); S2 – lỗi đầu vào kỹ thuật không tiêu thụ vùng.
- Tài liệu: STRATEGY_RULES (§8.1, lịch sử), DECISIONS (DEC-SIGNAL-001, D-019), `decisions/DEC-SIGNAL-001.md`, OPEN_QUESTIONS (5 câu đóng, Q-074 ghi chú, G.4 Q-109), RULE_TRACEABILITY (TG-04/05/08/09, LEV-001/003/004, TREND-006, 1.15, 4.14), DATA_CONTRACTS (§9), TECHNICAL_SPEC (§10, §13, §15), signal_engine.md, TEST_REPORT, ROADMAP, CLAUDE.md, AGENTS.md, file này.

**Quyết định áp dụng**: SIGNAL-001…006, TG-05/08/09, TREND-006, LEV-001…004, SWING-017. Diễn giải mới: D-019 (PROPOSED, Q-109). Không sửa rule LOCKED nào; không sửa Market Data/Swing/Dow/Trendline/Entry/Risk.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt gợi ý trạng thái `PENDING/READY/REJECTED/EXPIRED/INVALIDATED`: trạng thái chờ/hết hạn/hủy của ứng viên đã có ở Entry (`ACTIVE/CANCELLED/EXPIRED`) – không tạo hệ trạng thái song song; Signal chỉ có kết quả cho lần chạm đầu (READY/BLOCKED/REJECTED/SUPPRESSED_DUPLICATE) và `TradeSignal.status = CREATED` theo DATA_CONTRACTS §9.
- Prompt gọi đầu vào Risk là `RiskAssessment ACCEPTED`: hợp đồng là `RiskPlan` `VALID`.
- Thư mục `signals/` theo ENG-10 / DEC-AGENT-001 (không phải `signal/`).
- READY chỉ có trong test với công tắc mô phỏng ghi rõ; cấu hình repository không cho phép READY (đúng fail closed).

**Test**: `pytest` 1996 passed / 6 skipped; Signal + Risk `-W error` 248 passed; ruff PASS; `git diff --check` PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-109, Q-074 (`null`), phí chưa nhập, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-105, Q-108. Prompt #14 và #15 chưa commit.


### 2026-11-20 – Context 07, Prompt #14 – Review, kiểm thử sâu & nghiệm thu Risk Engine

**Đã làm**
- Khôi phục trạng thái: working tree sạch, Prompt #13 đã commit + push (`75fe096`).
- Review sâu `strategy/risk/` theo SL-04, TP-01…04, TP-06, RISK-001…018, LEV-001…004 (10 hạng mục của prompt). **Không** sai công thức chiến lược. Tìm và sửa 3 lỗi (tái hiện trước khi sửa, test hồi quy `tests/test_risk_review.py`):
  - R1 (P1): quote đọc trên trạng thái cũ hơn nến H1 đóng gần nhất → `touch_state_stale`.
  - R2 (P3): `plan_id` thêm hash cấu hình Dow/Swing.
  - R3 (P2): Entry run phải tính từ đúng Dow run (identity snapshot) → nếu không, BLOCKED.
- T1: test cuối tuần của #13 khẳng định hành vi sai (VALID) → sửa kỳ vọng; thêm kịch bản cuối tuần thật (đệm 98 nến, nến 109 = nến thứ Sáu cuối).
- Trình chủ dự án Q-106, Q-107: chấp nhận D-017 (a)–(i) → LOCKED; giữ nguyên RISK-001/RISK-015 → Q-107 đóng.
- Ghi nhận lộ trình #23/#24 (Binance BTCUSDT) của chủ dự án → D-018, Q-108.
- Test mới: 28 (`tests/test_risk_review.py`): R1–R3, 4·ATR ± 1 tick, RISK-018 thành viên tạo khác nến, tick 0,1, spread hỏng, H4 UNAVAILABLE, metadata tick lỗi, vùng đảo ngược, bất biến chi phí/TP/làm tròn, `TP_ext = TP_4R`, Entry từng nến = batch, plan → leverage.
- E2E dữ liệu thật chạy lại: kết quả giống hệt #13.
- Tài liệu: DECISIONS (D-017 LOCKED + bổ sung 11, D-018), OPEN_QUESTIONS (Q-106/107 đóng, G.3 Q-108), RULE_TRACEABILITY (RISK-008, RISK-018, 4.13), DATA_CONTRACTS (§8: `touch_state_stale`, `plan_id`), TECHNICAL_SPEC (§9, §15), risk_engine.md (§1, §3, §8), TEST_REPORT, ROADMAP (07 COMPLETED offline, 08 NEXT – BLOCKED, #23/#24), CLAUDE.md, file này.

**Quyết định áp dụng**: D-017 LOCKED (chủ dự án, Q-106); Q-107 giữ nguyên. Không sửa rule LOCKED nào; không sửa Market Data/Swing/Dow/Trendline/Entry.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt nói "không thay đổi Futures Leverage Calculator đã có": hàm được viết ở #13 theo DEC-RISK-001 §6; #14 không đổi, chỉ kiểm tra tương thích với `RiskPlan`.
- Prompt dùng trạng thái `ACCEPTED`; hợp đồng là `RiskStatus.VALID` / `REJECTED` – giữ nguyên.
- Case "REJECTED do Net R:R": theo RISK-005/006 TP luôn ≥ `TP_2R`; setup < 2R bị loại `obstacle_before_2r`, còn net R:R không xác minh được bị loại `cost_model_incomplete` (đều có test).
- Prompt yêu cầu "BUY/SELL accepted": có trên fixture với phí **khai báo trong test**; với config repo (`fees: null`) không plan nào VALID – đúng RISK-014, không nới rule.

**Test**: `pytest` 1921 passed / 6 skipped; Risk `-W error` 179 passed; Entry `-W error` 188 passed; ruff PASS; `git diff --check` PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: phí chưa nhập, Q-074, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-105, Q-108. Chưa commit.


### 2026-11-19 – Context 07, Prompt #13 – SL / TP / Risk Engine V1.1 (triển khai)

**Đã làm**
- Khôi phục trạng thái theo AGENTS.md §1: working tree sạch, Prompt #12 đã commit (`dd35e5d`), Context 06 COMPLETED (offline – nghiệm thu ở #12).
- Phát hiện trước khi code: hàm leverage **chưa có code** (DEC-LEV-001/ROADMAP giao cho Context 07) dù prompt nói "đã bổ sung".
- Trình 7 câu đặc tả còn mơ hồ cho chủ dự án trước khi code; chủ dự án chọn cả 7 phương án đề xuất → DEC-RISK-001 (RISK-014…018 + viết hàm leverage).
- Package `src/gold_forecast/strategy/risk/`: `settings.py`, `models.py`, `pricing.py`, `levels.py`, `pre_entry.py`, `engine.py`, `leverage.py`, `__init__.py`. Mục `risk` + `futures_leverage` trong `configs/strategy.yaml`; `docs/risk_engine.md`.
- Test mới: `tests/risk_fixtures.py` + `tests/test_risk_pricing.py` (31), `test_risk_levels.py` (23), `test_risk_engine.py` (26), `test_risk_replay.py` (11), `test_risk_pipeline.py` (6), `test_risk_leverage.py` (14), `test_risk_safety.py` (40); `test_project_structure.py` (+8 module).
- Lỗi tìm thấy khi viết test và đã sửa: ứng viên bị hỏng (ATR NaN sau hợp đồng) làm `cand.at()` ném `ValueError` → engine crash; nay `inputs_inconsistent` (`test_corrupted_candidate_record_fails_closed_instead_of_crashing`). Hai TEST_BUG (kỳ vọng ≥ 3 chạm ở pipeline công thức – thực tế 2; tiêm ATR NaN qua `dataclasses.replace` bị hợp đồng Entry chặn) sửa ở test.
- E2E dữ liệu thật (chỉ đọc): xem TEST_REPORT.
- Tài liệu: STRATEGY_RULES (RISK-014…018, lịch sử), DECISIONS (DEC-RISK-001, D-017), `decisions/DEC-RISK-001.md`, OPEN_QUESTIONS (G.2: Q-106, Q-107; bảng đã đóng), RULE_TRACEABILITY (1.6, 1.7, 1.11, 1.12, 1.14, 4.12), TECHNICAL_SPEC (§9, §13, §15), DATA_CONTRACTS (§8, §8.1), risk_engine.md, TEST_REPORT, ROADMAP, CLAUDE.md, AGENTS.md, file này.

**Quyết định áp dụng**: SL-04, TP-01…04, TP-06, RISK-001…018, LEV-001…004, DOW-18, ENTRY-005. Diễn giải mới: D-017 (PROPOSED, Q-106). Không sửa rule LOCKED nào; không sửa Market Data/Swing/Dow/Trendline/Entry.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt nói Futures Leverage Calculator "đã bổ sung trước đó"; repository chỉ có tài liệu → viết hàm thuần theo LEV-002 sau khi chủ dự án đồng ý (DEC-RISK-001 §6); không đổi công thức, không liquidation.
- Prompt gọi đầu ra là "Risk Assessment"; hợp đồng đã có tên `RiskPlan` (DATA_CONTRACTS §8) → giữ `RiskPlan`, chỉ thêm trường. Không có `quote_bid/quote_ask` vì `TouchEvent` không mang Bid/Ask.
- Prompt mô tả "R:R nhỏ hơn 2 bị loại": theo RISK-005/006, TP không bao giờ dưới `TP_2R` – setup không đạt 2R là setup có cản trước 2R → bị loại `obstacle_before_2r`; kiểm tra `net_rr_below_min` vẫn có (phòng vệ).
- Prompt yêu cầu "Dữ liệu stale": độ tươi quote vẫn UNRESOLVED (Q-074) và được chặn ở tầng chạm; Risk không tự chọn ngưỡng tuổi.

**Test**: `pytest` 1893 passed / 6 skipped; Risk `-W error` 151 passed; ruff PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-106, Q-107, phí chưa nhập (mọi plan REJECTED), Q-074, SWING-017 (live tắt), Q-097, Q-096, Q-098, Q-105. Đã commit + push (2026-11-19).


### 2026-11-19 – Context 06, Prompt #12 – Review, kiểm thử & nghiệm thu Entry Zone Engine

**Đã làm**
- Audit: working tree sạch, Prompt #11 đã commit (`34c2237`).
- Trình chủ dự án Q-103 và Q-104 trước khi review. Chủ dự án chấp nhận D-016 và thêm leg vào khóa trendline/retest → DEC-ENTRY-002 (D-016 LOCKED, ENTRY-013 thay ENTRY-011).
- Review độc lập `strategy/entry/` theo ENT-01…08, ENTRY-001…013. **Không** sai logic chiến lược, look-ahead hay repaint.
- **Sửa lỗi** (test hồi quy trong `tests/test_entry_review.py`):
  - R1 (P1, contract): đầu vào chỉ so số nến → nay so hash chain với Dow/Trendline.
  - R2 (P2): chạm theo nến ghi lùi về giờ mở → `observed_at` = giờ đóng, thêm `window_start/window_end`, `price_basis`.
  - R3 (P2): quan sát không hợp lệ làm crash → `NOT_EVALUATED`.
  - R4 (P3): leg ngược chiều/độ dài 0 → từ chối, không ứng viên.
  - G1 (P1 cho live): thêm `EntryEngine` (incremental) + `EntrySnapshot` (JSON, restart).
- ENTRY-013: `sources.py` khóa gồm leg; config `recreation: once_per_reference_and_leg`.
- Test: +45 `tests/test_entry_review.py`, +1 pipeline incremental (Swing/Dow/Trendline thật, dữ liệu theo khối, restart JSON giữa chừng), +1 cấu trúc; 5 test cũ cập nhật kỳ vọng theo ENTRY-013 (tính tay); 1 TEST_BUG (tick 0.25 làm L2 thành EL) sửa ở test.
- E2E dữ liệu thật: xem TEST_REPORT.
- Tài liệu: STRATEGY_RULES, DECISIONS, `decisions/DEC-ENTRY-002.md`, OPEN_QUESTIONS (Q-103/Q-104 đóng, Q-105 mới), RULE_TRACEABILITY (4.11), DATA_CONTRACTS (§7, §7.1, §7.2), TECHNICAL_SPEC (§8.3, §13), entry_engine.md, TEST_REPORT, ROADMAP, CLAUDE.md, file này.

**Quyết định áp dụng**: DEC-ENTRY-002 (chủ dự án). Không sửa Market Data/Swing/Dow/Trendline.

**Khác biệt so với mô tả prompt** (repository thắng): tên nguồn thứ ba là `HL_LH_RETEST` (ENTRY-008), không phải `STRUCTURAL_RETEST`; không nhánh nào `BLOCKED_RULE_UNRESOLVED` vì `h` (ENTRY-003/TREND-011) và chính sách chạm (ENTRY-010) đã LOCKED; candidate không có trường `version` riêng – khóa ENTRY-013 + version đường trendline + leg đảm nhận vai trò đó.

**Test**: `pytest` 1734 passed / 6 skipped; Entry `-W error` 188 passed; ruff PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-105, Q-074, SWING-017 (live tắt), Q-097, Q-096, Q-098; ENTRY-005 SL/TP → Context 07. Đã commit + push (2026-11-19).


### 2026-11-18 – Context 06, Prompt #11 – Entry Zone Engine V1.1 (triển khai)

**Đã làm**
- Khôi phục trạng thái theo AGENTS.md §1: Prompt #09 + #10 nằm trong working tree (chưa commit), Context 05 COMPLETED (offline), test nền 1536 passed / 6 skipped.
- Trình 4 câu đặc tả còn mơ hồ cho chủ dự án trước khi code; chủ dự án chọn cả 4 phương án đề xuất → DEC-ENTRY-001 (ENTRY-009…012).
- Package `src/gold_forecast/strategy/entry/`: `models.py`, `settings.py`, `zones.py`, `eligibility.py`, `sources.py`, `machine.py`, `engine.py`, `touch.py`, `__init__.py`. Mục `entry` trong `configs/strategy.yaml`; `docs/entry_engine.md`.
- Test mới: `tests/entry_fixtures.py` + `tests/test_entry_zones.py`, `test_entry_engine.py`, `test_entry_touch.py`, `test_entry_pipeline.py`, `test_entry_safety.py`; `test_project_structure.py` (+9 module).
- E2E chỉ đọc trên `data/raw` (40 486 nến H1, 10 637 nến H4): 472 ứng viên, 125 chạm mô hình nến, chạy lặp giống hệt; prefix trên 3 000 nến cuối = `state_at` (4 điểm cắt).
- Tài liệu: STRATEGY_RULES (ENTRY-009…012, lịch sử), DECISIONS (DEC-ENTRY-001, D-016), `decisions/DEC-ENTRY-001.md`, OPEN_QUESTIONS (E.1: Q-103, Q-104; bảng đã đóng), RULE_TRACEABILITY (1.5, 1.10, 1.11, 4.10), TECHNICAL_SPEC (§8.3, §13, §15), DATA_CONTRACTS (§6, §7, §7.1, §10), TEST_REPORT, ROADMAP, CLAUDE.md, AGENTS.md, file này.

**Quyết định áp dụng**: ENT-01…08, ENTRY-001…012, TREND-005, TREND-011, RISK-013, SWING-022, SWING-023. Diễn giải mới: D-016 (PROPOSED, Q-103). Không sửa rule LOCKED nào; không sửa Market Data/Swing/Dow/Trendline.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt gọi nguồn thứ ba là `STRUCTURAL_RETEST`; ENTRY-008 (LOCKED) đặt tên `HL_LH_RETEST` → dùng `HL_LH_RETEST`.
- Prompt cho phép "giữ các candidate riêng biệt nếu chưa có rule hợp nhất"; ENTRY-004 **đã** LOCKED (giao vùng) → hiện thực giao vùng ở tầng chạm.
- Prompt nói `BLOCKED_RULE_UNRESOLVED` cho nhánh thiếu luật; sau DEC-ENTRY-001 cả ba nhánh đủ luật nên không nhánh nào bị chặn. Phần chưa làm được do phụ thuộc: ENTRY-005 "SL/TP chạm trước khi vào" (Context 07) và quote live (Q-074).
- Prompt gợi ý trạng thái `ACTIVE/ELIGIBLE`; ứng viên chỉ tồn tại khi đủ điều kiện, nên trạng thái là `ACTIVE/CANCELLED/EXPIRED`; "đã chạm" theo dõi bằng `TouchLedger`.

**Test**: `pytest` 1687 passed / 6 skipped; Entry `-W error` 142 passed; ruff PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: Q-103, Q-104, Q-074, SWING-017 (live tắt), Q-097, Q-096, Q-098; hiệu năng ~10 ms/nến trên toàn lịch sử (Context 10). Đã commit + push (2026-11-19).


### 2026-11-17 – Context 05, Prompt #10 – Review, kiểm thử, sửa lỗi & nghiệm thu Trendline Engine

**Đã làm**
- Khôi phục trạng thái: Prompt #09 nằm trong working tree, chưa commit.
- Kiểm toán toàn bộ `strategy/trendline/` theo TL-01…06, TREND-001…011, DOW-22, D-015. **Không có sai logic chiến lược, look-ahead hay repaint.**
- **Sửa 3 lỗi kỹ thuật** (tái hiện trước khi sửa, có test hồi quy):
  - R1 (P2): giá NaN/inf trong hàm hình học công khai.
  - R2 (P1): snapshot bị sửa neo/Close vẫn resume, cho lịch sử khác batch → nay `snapshot_inconsistent`.
  - R3 (P2): NaN trong snapshot JSON.
- `tests/test_trendline_review.py` (41 test) bổ sung các ca biên:
  - phá trên nến xác nhận pivot kế tiếp;
  - sinh và bị phá cùng nến;
  - BULL/BEAR không cùng ACTIVE;
  - tick/symbol khác;
  - snapshot ở mọi nến;
  - dữ liệu đến theo khối;
  - biên `bar_index_at`;
  - DST Mỹ/EU (H1 + H4);
  - nến trùng/sai thứ tự;
  - prefix pipeline.
- E2E dữ liệu thật chạy lại: số liệu giống hệt #09; replay 0 sai khác.
- Chủ dự án chấp nhận mặc định Q-102 → D-015 LOCKED.
- Tài liệu đã cập nhật: TEST_REPORT, RULE_TRACEABILITY (4.9), ROADMAP (05 COMPLETED, 06 NEXT), DECISIONS (D-015 LOCKED + #13), OPEN_QUESTIONS (Q-102 đóng), TECHNICAL_SPEC, DATA_CONTRACTS, trendline_engine.md, CLAUDE.md, file này.

**Quyết định áp dụng**: D-015 LOCKED (chủ dự án). Không sửa rule LOCKED nào. Không sửa Swing/Dow/Market Data.

**Test**: `pytest` 1536 passed, 6 skipped (exit 0); Trendline `-W error` 180 passed; ruff PASS. MT5 LIVE UNVERIFIED.

**Vấn đề tồn tại**: SWING-017 (live tắt), Q-097, Q-074, Q-096, Q-098; O(n²) backtest. Chưa commit.


### 2026-11-17 – Context 05, Prompt #09 – Trendline Engine V1.1 (triển khai)

**Đã làm**
- Đọc tài liệu theo AGENTS.md §1 và handoff #08.
- Trình bày 4 câu đặc tả còn mơ hồ cho chủ dự án trước khi code. Chủ dự án chọn toàn bộ phương án đề xuất → DEC-TREND-001 (TREND-008…011). Chủ dự án cũng chấp nhận mặc định Q-101 → D-014 LOCKED.
- Package `src/gold_forecast/strategy/trendline/`: `models.py`, `settings.py`, `geometry.py`, `machine.py`, `engine.py`, `snapshot.py`, `filters.py`, `__init__.py`. Thêm mục `trendline` trong `configs/strategy.yaml`; viết `docs/trendline_engine.md`.
- Test:
  - `tests/trendline_fixtures.py` (kịch bản T, S, có bảng tính tay);
  - 4 file `tests/test_trendline_*.py` (139 test);
  - `test_project_structure.py` (+8 module).
- E2E chỉ đọc trên toàn bộ `data/raw`: H1 393 đường, H4 105; replay từng nến = batch; chạy lặp giống hệt.
- Tài liệu đã cập nhật: STRATEGY_RULES (TREND-008…011, lịch sử), DECISIONS (D-014 duyệt, DEC-TREND-001, D-015), `decisions/DEC-TREND-001.md`, OPEN_QUESTIONS (Q-101 đóng, Q-102 mới), RULE_TRACEABILITY (1.4, 1.10, 4.8), TECHNICAL_SPEC (§7, §7.1, §13, §15), DATA_CONTRACTS §5, TEST_REPORT, ROADMAP, dow_engine.md, CLAUDE.md, AGENTS.md, file này.
- Chỉ đổi chữ (không đổi logic): docstring Dow và chú thích YAML `same_bar_order`, vì Q-101 đã duyệt.

**Quyết định áp dụng**
- TL-01…06, TREND-001…011, DOW-22.
- Diễn giải mới: D-015 (PROPOSED, Q-102).
- Không sửa rule LOCKED nào; không sửa logic Swing/Dow/Market Data.

**Khác biệt so với mô tả prompt** (repository thắng):
- Prompt gợi ý trạng thái "Candidate / Confirmed / Invalidated / Unavailable". DATA_CONTRACTS dùng `ACTIVE/BROKEN/INACTIVE_DOW/SUPERSEDED` → giữ 4 trạng thái này. Candidate là kiểu riêng; Unavailable = không có đường + lý do.
- Prompt mô tả sự kiện TOUCH trong engine. TREND-011 cần spread live → engine chỉ cung cấp `assess_touch`.

**Test**: `pytest` 1495 passed, 6 skipped; Trendline `-W error` 139 passed; ruff PASS.

**Vấn đề tồn tại**: Q-102, Q-098, SWING-017 (live tắt), Q-097, Q-096; hiệu năng replay từng nến (Context 10). Chưa commit.


### 2026-11-17 – Context 04, Prompt #08 – Review, kiểm thử, sửa lỗi & bàn giao Dow Engine

**Đã làm**
- Khôi phục context theo AGENTS.md §1; xác định trạng thái: #07 đã triển khai + 495 test, chưa commit, D-014/Q-101 chưa được trả lời, Context 03 chưa nghiệm thu chính thức.
- Kiểm toán 6 lớp toàn bộ `strategy/dow/` theo DOW-01…06, DOW-11…22, SWING-012/013/019/022, ENG-20…33. **Không có sai logic Dow** so với rule LOCKED.
- **Sửa 3 lỗi kỹ thuật fail closed** (test hồi quy fail trước, pass sau): R1 pivot Swing xác nhận sau nến cuối bị lọc im lặng → `swing_contract_violation`; R2 snapshot tự mâu thuẫn làm crash → `snapshot_inconsistent` (hàm `snapshot_problems`); R3 JSON snapshot hỏng → `DowSnapshotError`. Tối ưu P1: kiểm tra thời gian pivot bằng mảng int64 (logic không đổi, thêm test bảo vệ). D-014 bổ sung #11.
- Test mới: `tests/test_dow_review.py` (36: R1–R3, kịch bản Protected 01–07 và ca khó 1–10 với trạng thái từng nến, tick 0.1/0.25, symbol khác, prefix 100/200/300, MTF, DOW-19 AST), `tests/test_dow_pipeline.py` (8: ReplayMarketDataSource → MarketDataService → Swing → Dow H1/H4, replay từng nến = batch, cổng chất lượng dữ liệu); `tests/dow_fixtures.py` thêm `symbol`.
- E2E toàn bộ dữ liệu thật (chỉ đọc): 0 sai lệch chuyển trạng thái vs Close/swing; replay từng nến 600 nến cuối = batch (H1, H4); chạy lặp giống hệt. **Phát hiện:** trên toàn bộ H1 hai lựa chọn `same_bar_order` khác nhau (11/9 sự kiện) – sửa nhận định "giống nhau" của #07 (chỉ đúng 3 000 nến), cập nhật Q-101.
- Hiệu năng: `update` incremental 0,43 s / 40k nến (chủ yếu hash chain – bắt buộc); backtest từng nến O(n²) → ghi cho Context 10.
- Tài liệu: TEST_REPORT, RULE_TRACEABILITY (4.7 + test mới vào 1.3/1.9), ROADMAP (04 READY FOR ACCEPTANCE, ghi chú 05), DECISIONS (D-014 #11), OPEN_QUESTIONS (Q-101 bằng chứng), dow_engine.md (§7, §9, §10), CLAUDE.md, file này (trạng thái, bàn giao Context 05, lưu trữ chỉ dẫn #07/#08).

**Quyết định áp dụng**: không quyết định chiến lược mới; không rule LOCKED nào bị sửa; D-014 vẫn PROPOSED.

**Test**: `pytest` 1348 passed, 6 skipped; Dow `-W error` 539 passed; ruff PASS.

**Vấn đề tồn tại**: Q-101 (giờ có bằng chứng ảnh hưởng thật), Q-098, Q-028 một phần, SWING-017 ATR PARITY UNVERIFIED (live tắt), Q-097, Q-096; chi phí replay O(n²) cho backtest (Context 10); câu hỏi cho #09: TREND-001 "L2 > L1" so giá strict hay nhãn HL. Chưa commit.


### 2026-11-17 – Context 04, Prompt #07 – Dow Structure Engine V1.1 (triển khai)

**Đã làm**
- Đọc tài liệu theo AGENTS.md §1 (STRATEGY_RULES §3 DOW-01…22, DEC-PACK, DECISIONS, OPEN_QUESTIONS, ROADMAP, TEST_REPORT, TECHNICAL_SPEC §6, DATA_CONTRACTS §3–4/§10, RULE_TRACEABILITY) và code/test `market_data/`, `strategy/swing/`. Context 03 chưa có biên bản nghiệm thu chính thức; chủ dự án gửi Prompt #07 → coi là cho phép bắt đầu Context 04 trên dữ liệu offline.
- Package `src/gold_forecast/strategy/dow/`: `models.py`, `settings.py`, `classifier.py`, `reaction.py`, `fsm.py`, `engine.py`, `snapshot.py`, `__init__.py`; mục `dow` trong `configs/strategy.yaml`; `docs/dow_engine.md`.
- Test: `tests/dow_fixtures.py` + 6 file `tests/test_dow_*.py` (495 test) + `test_project_structure.py` (+8 module).
- **Lỗi tìm ra khi viết test và đã sửa trước bàn giao:** kiểm tra resume chỉ so `swing_id` (khóa theo `pivot_time`) nên không thấy pivot đổi nến xác nhận → nay so cả nội dung pivot (`test_changed_pivots_on_unchanged_bars_block_the_resume`).
- Kiểm chứng tạm (script ngoài repo, chỉ đọc `data/raw`): 3 000 nến thật H1 và H4 → replay từng nến 400 nến cuối = batch (0 sai khác); `updated_protection` và `prior_protection` cho cùng lịch sử chuyển trạng thái; H1: 15 sự kiện đổi trạng thái, H4: 16; RETAINED xảy ra 5 lần (H1) / 2 lần (H4).
- Tài liệu: DECISIONS (D-014 PROPOSED), OPEN_QUESTIONS (C.1 Q-101, J, J.1), RULE_TRACEABILITY (1.2b SWING-013, 1.3, 1.9, 4.6), TEST_REPORT, ROADMAP (04 IMPLEMENTED – REVIEW PENDING), TECHNICAL_SPEC §6.6, DATA_CONTRACTS §3–4, CLAUDE.md, `strategy/__init__.py`, file này.

**Quyết định áp dụng**: DOW-01…06, DOW-11…22, SWING-012/013/019/022. Không rule LOCKED nào bị sửa; giá trị LOCKED được kiểm tra khi load. Diễn giải mới: D-014 (PROPOSED) – thứ tự cùng nến (cấu hình), giữ mốc khi HH/LL không có HL/LH ngay trước, cả hai pivot của cặp sau nến phá, secondary reaction mô tả, Close vẫn kiểm tra trên nến ATR tạm dừng.

**Khác biệt so với mô tả prompt** (repository thắng): Prompt #07 §6 gọi EH/EL là "Extreme High/Low"; trong repository EH/EL = **Equal High/Low** (DOW-11, SWING-019). Cực trị cấu trúc được xuất riêng (`latest_high`, `latest_low`, `latest_impulse`). Prompt gợi ý vị trí `src/gold_forecast/dow/`; ENG-10/DEC-AGENT-001 quy định `strategy/dow/` → dùng `strategy/dow/`.

**Test**: `pytest` 1304 passed, 6 skipped; Dow `-W error` 495 passed; ruff PASS.

**Vấn đề tồn tại**: Q-101 (D-014); Q-028 một phần (nhận diện secondary reaction); ATR PARITY UNVERIFIED (SWING-017); Q-097 (runtime 08); Q-098; Python 3.11 (Q-096). Chưa commit.


### 2026-11-17 – Ghi nhận DEC-LEV-001 – Binance Futures leverage (chỉ tài liệu)

**Đã làm**
- Lưu nguyên văn yêu cầu của chủ dự án thành [docs/decisions/DEC-LEV-001.md](decisions/DEC-LEV-001.md) (kèm ghi chú đối chiếu: ý nghĩa công thức, signal-only, xung đột mẫu tin).
- STRATEGY_RULES: mục 7.2 LEV-001…LEV-004 và TG-10 (LOCKED), mẫu tin bổ sung (mẫu gốc giữ để lưu vết), lịch sử phiên bản. Không đổi rule LOCKED nào khác; TG-02/TG-03 giữ nguyên văn.
- DECISIONS (DEC-LEV-001), OPEN_QUESTIONS (G.1: Q-099, Q-100; bảng J, J.1), DATA_CONTRACTS (§8.1 `FuturesLeverage`, trường `rr`/`leverage` của `TradeSignal`, mẫu §9.1, ma trận §10), TECHNICAL_SPEC (§1, §9.1 hàm leverage + ví dụ tính tay, §10, §11, §13 config `futures_leverage`, §15), ROADMAP (Context 07/08/09), RULE_TRACEABILITY (1.14, 4.5), AGENTS.md (danh sách bản ghi quyết định), CLAUDE.md, file này.
- **Không** sửa code, config, test; Swing Engine (Context 03) không bị ảnh hưởng.

**Xung đột đã ghi**: mẫu tin Telegram LOCKED 6 trường ("không có trường nào khác") ↔ yêu cầu hiển thị thêm Leverage và R:R → xử lý theo quyết định mới hơn của chủ dự án (TG-10).

**Lưu ý cho Context 07–09**: với SL hẹp, leverage lý thuyết rất lớn (ví dụ entry 3002, SL 2996 → ≈ 500x), có thể vượt mức tối đa sàn cho phép → Q-100. Giá Entry trong vùng → Q-099.


### 2026-11-17 – Context 03, Prompt #06 – Review, kiểm thử & nghiệm thu Swing Engine

**Đã làm**
- Đầu phiên: hoàn tất phần tài liệu còn dở của Prompt #05 (TEST_REPORT, nhật ký #05), chạy lại `pytest` (782 passed, 6 skipped).
- Review toàn bộ `strategy/swing/` đối chiếu SWING-001…023, DEC-SWING-001/002, DEC-AGENT-001. Xác nhận: hai máy trạng thái độc lập (k 1.5/3.0 kiểm tra từ config LOCKED), High/Low thật + xác nhận bằng Close, ATR SMA-14 từ Market Data, không xác nhận trên nến cập nhật cực trị, ứng viên đối diện từ nến sau, PENDING tách khỏi CONFIRMED, pivot bất biến, không phụ thuộc MT5/Telegram/tầng sau.
- **Sửa 3 lỗi** (test hồi quy fail → pass): R1 `mode` mặc định `HISTORICAL` → bắt buộc (fail closed, Q-097); R2 sai số float ở biên equal (`100.2 − 100.0 > 0.2`) → so ở độ chính xác tick chuẩn hóa; R3 manifest gắn `symbol_spec` (tick size) → `manifest_symbol_spec_mismatch`.
- Test mới `tests/test_swing_review.py` (19) + tăng cường bất biến SWING-007 và cấm `binance`/`ccxt` trong Swing. Kiểm chứng lại 3 000 nến thật H1/H4: replay = batch, 0 repaint, 0 look-ahead.
- Tài liệu: TEST_REPORT, RULE_TRACEABILITY (1.2b, 4.4), ROADMAP (03 READY FOR OWNER ACCEPTANCE), DECISIONS (D-013 #12–14), OPEN_QUESTIONS (Q-098 g, h), TECHNICAL_SPEC §5.3, swing_engine.md, CLAUDE.md, file này (trạng thái, chỉ dẫn Context 04).

**Khác biệt so với mô tả prompt** (rule LOCKED thắng): Prompt #06 yêu cầu "đoạn H4 thiếu nến kể cả WARNING không được đưa vào quyết định ATR/swing". SWING-023 (LOCKED) lại chấp nhận gap `unclassified` trong lịch sử **đã qua kiểm tra chất lượng**. Cách xử lý: `LIVE` → `BLOCKED` (fail closed), `HISTORICAL` → chấp nhận + ghi `gaps` + cờ trên pivot; `mode` nay bắt buộc nên không thể vô tình dùng đường lịch sử cho dữ liệu live.

**Test**: `pytest` 801 passed, 6 skipped; Swing `-W error` 103 passed; ruff PASS.

**Vấn đề tồn tại**: SWING-017 ATR parity UNVERIFIED; Q-097 tại nguồn; Q-098; Q-095, Q-096, Q-074 không đổi.


### 2026-11-17 – Context 03, Prompt #05 – Swing Engine V1.1 (triển khai)

**Đã làm**
- Đọc tài liệu theo AGENTS.md §1 (STRATEGY_RULES SWG/SWING-001…023, DEC-SWING-001/002, DEC-AGENT-001, DECISIONS, OPEN_QUESTIONS, TECHNICAL_SPEC §5/§13, DATA_CONTRACTS §1–2, market_data.md §8) và code `market_data/`. Chủ dự án cho phép bắt đầu Context 03 trên dữ liệu offline/replay; Context 02 chưa đủ điều kiện live.
- Package `src/gold_forecast/strategy/swing/` (vị trí theo DEC-AGENT-001 Q-008): `zigzag.py` (state machine thuần một cấp: BOOTSTRAP run_high/run_low → SEEK_HIGH/SEEK_LOW, xác nhận bằng Close, không xác nhận trên nến cập nhật cực trị, ứng viên đối diện từ nến sau, tạm dừng khi ATR không dùng được), `engine.py` (`SwingEngine.update`, `detect_swings`, `provision_swing_manifest`, `GapPolicy`, chế độ `HISTORICAL`/`LIVE`), `models.py` (`SwingPivot` vs `SwingCandidate`), `settings.py` (kiểm tra giá trị LOCKED), `snapshot.py` (checkpoint JSON + hash chain), `equality.py` (SWING-009/019).
- `configs/strategy.yaml` (mục `swing`), `config.load_strategy_config`; `docs/swing_engine.md`; D-013 (PROPOSED), Q-098.
- Test: 6 file `tests/test_swing_*.py` + `tests/swing_fixtures.py` (84 test), `test_project_structure.py` (+9).
- Tài liệu: RULE_TRACEABILITY (1.2b, 4.3), TEST_REPORT, ROADMAP (Context 03 IN PROGRESS), DECISIONS (D-013), OPEN_QUESTIONS (B.2 Q-098, J, J.1), TECHNICAL_SPEC §5.3, DATA_CONTRACTS §2, CLAUDE.md, file này.

**Quyết định áp dụng**: SWG-01…04, SWING-001…023, DOW-20 (phía Swing). Không rule LOCKED nào bị sửa; giá trị LOCKED được kiểm tra khi load config. Thiết kế mới: D-013 (PROPOSED).

**Test**: `pytest` 782 passed, 6 skipped; Swing `-W error` 84 passed; ruff PASS. Replay = batch trên 3 000 nến thật H1/H4 (script tạm). Chi tiết: TEST_REPORT.

**Vấn đề tồn tại**: ATR PARITY UNVERIFIED (SWING-017); Q-097 tại nguồn (runtime 08); Q-098 chờ xác nhận; Q-095, Q-096 không đổi. Prompt #05 bị ngắt giữa chừng do giới hạn phiên; phần tài liệu cuối (TEST_REPORT, file này) được hoàn tất ở đầu phiên Prompt #06.


### 2026-11-17 – Context 02, Prompt #04 – Market Data Validation, Hardening & Handoff

**Đã làm**
- Review toàn bộ `market_data/` theo rule LOCKED (read-only, nến đóng, H4 trực tiếp, `BrokerClock`, không look-ahead, không ffill, retry có giới hạn, fail closed). Không viết lại module đúng.
- Sửa / làm chắc: (1) `service.sync_history` – lỗi mất kết nối giữa chừng nay được thử lại trong `connection.max_attempts` với kết nối lại (trước đó là đường lấy dữ liệu duy nhất không có retry); lỗi dữ liệu không thử lại; không ghi gì khi chưa xong. (2) `models.CandleSeries` – kiểm tra hợp đồng khi tạo (UTC, tăng dần, không trùng, `quality` dùng được và đúng symbol/timeframe). (3) `manifest.new_manifest` – `warmup_bars` mặc định `DEFAULT_WARMUP_BARS = 250` (SWING-015, DATA_CONTRACTS §1.3). (4) `market_data/__init__` export `is_usable_atr`, API manifest, `SymbolSpecificationMismatchError`. (5) Comment `configs/base.yaml`: lịch nghỉ mới của broker có hiệu lực từ 2026-03-30 (dữ liệu thật), không phải "April".
- MT5 thật (MetaQuotes-Demo): `scripts/10_market_data.py` (2 lần), `pytest --run-mt5 tests/integration` 6/6, `--sync` H1 + H4. Phân tích chỉ đọc trên `data/raw`: H4 broker = H1 gom theo khối 4h giờ server (10 637/10 637, 0 sai khác); tuần DST lệch; Good Friday; các thứ Sáu đóng sớm thật.
- Test mới: `test_market_data_boundaries.py` (14: DST Mỹ/EU, thứ Sáu đóng sớm, ngày lễ, đồng bộ H1/H4, ATR H1/H4 độc lập – lịch dựng tay theo dữ liệu thật), `test_market_data_sync.py` (8: mất kết nối giữa `sync_history`), + 2 test hợp đồng (CandleSeries, warm-up 250).
- Tài liệu: TEST_REPORT, RULE_TRACEABILITY (4.2 + dòng ENG-20…25, ENG-30…32, SWING-009, SWING-023, DOW-20), OPEN_QUESTIONS (Q-097; ghi chú Q-095, Q-096), ROADMAP, market_data.md (mục 8 interface Context 03), CLAUDE.md, file này. DECISIONS không đổi (không có quyết định mới được phê duyệt; D-012 vẫn PROPOSED).

**Quyết định áp dụng**: không quyết định mới. Giữ `quote.max_age_seconds = null` (Q-074) → quote `FRESHNESS_UNKNOWN`, không bao giờ `VALID`. ATR PARITY UNVERIFIED → live alert tắt. Không tạo script MQL5 (chủ dự án chưa yêu cầu).

**Vấn đề tồn tại**: Q-097 (lịch sử chưa đồng bộ lúc terminal khởi động – quan sát thật, chưa có test tái hiện); parity ATR (SWING-017); Python 3.11 (Q-096); ngày lễ broker → `STALE` khi live; không có timeout theo lệnh đọc MT5. Terminal MT5 do lần chạy đầu khởi động vẫn đang mở.


### 2026-11-17 – Context 02, Prompt #03 – Market Data Engine

**Đã làm**
- Đọc tài liệu bắt buộc theo AGENTS.md; đối chiếu Prompt #03 với rule LOCKED. Mâu thuẫn ghi nhận: Prompt #03 đề xuất ATR Wilder "nếu đặc tả chưa chọn phương pháp khác" – đặc tả đã chọn SMA của 14 TR (SWING-016 LOCKED) → dùng SMA, Wilder bị từ chối. AGENT_HANDOFF cũ xếp ATR vào Context 03, Prompt #03 yêu cầu ATR ở Market Data → đặt ở `market_data/atr.py` (D-012, Q-095).
- Package `src/gold_forecast/market_data/`: `models` (Timeframe, Candle, CandleSeries, SymbolSpecification, MarketQuote, RawTick, CandleValidationResult), `timeframes` (nến đã đóng, lưới giờ server, đồng bộ H1/H4), `validation` (mã lỗi, gap theo khoảng, dữ liệu cũ SWING-023, quote), `atr` (SWING-016), `adapters` (`MarketDataSource`, `MT5MarketDataSource`, `ReplayMarketDataSource`), `service` (`MarketDataService`, retry có giới hạn, `sync_history`), `settings`, `manifest` (DOW-20).
- Sửa `data/`: `mt5_client` (`MT5ConnectionLostError` theo mã IPC, `symbol_properties`, `latest_tick`, `fetch_latest_rates` = `copy_rates_from_pos`, `is_alive`, `BrokerClock.utc_index_to_server` / `server_epoch_to_utc`; `resolve_symbol` không báo nhầm "không có symbol" khi mất kết nối), `quality` (`misaligned_to_bar_grid`, `validate_ohlcv(grid_clock=)`), `cleaning` (lưới theo giờ server, `CleaningSettings.broker_clock`, H4 không có clock → lỗi rõ ràng), `collect` (truyền clock cho kiểm tra lưới), `config` (`load_market_data_config`).
- `configs/market_data.yaml`; `scripts/10_market_data.py`; `docs/market_data.md`.
- Test: 6 file mới + `tests/md_fixtures.py` + integration `mt5_live`; mở rộng `FakeMT5` (spec, tick, `copy_rates_from_pos`, theo timeframe, mất kết nối); test tĩnh toàn repo `tests/test_trading_safety.py`.
- Tài liệu: DECISIONS (D-012), OPEN_QUESTIONS (Q-095, Q-096), RULE_TRACEABILITY (4.1), TEST_REPORT, ROADMAP, file này, architecture.md, CLAUDE.md.

**Quyết định áp dụng**: SWING-016 (ATR), SWING-020/023 (phía dữ liệu), ENG-20…25, ENG-50/53/54, DEC-PACK §5 (H4 trực tiếp), Q-092 (tick qua BrokerClock), ENG-15 (`quote.max_age_seconds = null` → fail closed). Đề xuất mới: D-012 (PROPOSED).

**Vấn đề tồn tại**: chưa chạy với terminal thật; parity ATR chưa chạy; Python 3.11 không có (Q-096); không có timeout theo lệnh đọc MT5 (API đồng bộ); ngày lễ broker không có trong lịch → `STALE` khi live (an toàn nhưng có thể chặn tín hiệu cả ngày lễ).


### 2026-11-17 – Context 01, Prompt #02 – Finalize Strategy Specification & Context Handoff

**Đã làm**
- Đọc toàn bộ tài liệu bắt buộc; đối chiếu Prompt #02 (Swing V1.0, Dow V1.1, Trendline/Entry V1.1, Risk V1.1, signal-only) với STRATEGY_RULES. Mọi nội dung của Prompt #02 đều đã có rule LOCKED tương ứng, **không** phát hiện mâu thuẫn. Các chi tiết triển khai Swing (warm-up 250, ATR SMA, ngưỡng parity, state machine, thứ tự cùng nến, ATR pivot mới hơn, phục hồi dữ liệu) có bằng chứng phê duyệt là DEC-SWING-002, nên giữ LOCKED.
- Theo ủy quyền của chủ dự án (*"các câu hỏi còn lại bạn tự quyết định"*), ghi [DEC-AGENT-001](decisions/DEC-AGENT-001.md): Q-091, Q-092, Q-093, Q-094, SWING-OPEN-06, SWING-OPEN-07, Q-008, Q-090 → rule SWING-021…023, TREND-007, RISK-011…013 (LOCKED by delegation) và cập nhật ENG-01, ENG-10, ENG-20, ENG-25, ENG-54.
- Ghi chú giá trị mặc định V1.1 (chưa chứng minh tối ưu) vào STRATEGY_RULES 7.1.
- DATA_CONTRACTS: thêm `MarketQuote`, `SymbolSpecification`, `AnalysisManifest`; dòng signal-only, live = backtest; chuẩn hóa trạng thái. TECHNICAL_SPEC: cập nhật theo DEC-AGENT-001, phần còn chặn, config mẫu.
- OPEN_QUESTIONS: đóng 8 câu, viết lại bảng J và thêm J.1 (ảnh hưởng theo context); các câu không được ủy quyền giữ nguyên mở.
- RULE_TRACEABILITY, architecture.md (§6.2 đã chốt, §6.3, §6.8), AGENTS.md, ROADMAP (Context 01 COMPLETED, Context 02 READY), TEST_REPORT, CLAUDE.md, file này.
- Validation: xem TEST_REPORT mục Prompt #02.

### 2026-11-17 – Đồng bộ DEC-SWING-002 (SWING-OPEN-01…05) – chỉ tài liệu

**Đã làm**
- Lưu nguyên văn quyết định chủ dự án gửi thành [docs/decisions/DEC-SWING-002.md](decisions/DEC-SWING-002.md); thêm mục DEC-SWING-002 vào DECISIONS.
- STRATEGY_RULES mục 2.2: SWING-015…SWING-020 LOCKED (nguyên văn); cập nhật đoạn "Chưa chốt" của 2.1 (giữ đoạn gốc).
- OPEN_QUESTIONS: SWING-OPEN-02, 03, 04 RESOLVED; SWING-OPEN-01, 05 RESOLVED về quy tắc kèm phần dư → thêm SWING-OPEN-06, SWING-OPEN-07; Q-091 PARTIALLY RESOLVED; Q-092, Q-093, Q-094 giữ UNRESOLVED (nội dung khác quyết định); cập nhật bảng J và "Đã đóng".
- RULE_TRACEABILITY: SWING-015…020 (test dự kiến), cập nhật lý do BLOCKED của SWG/SWING/DOW-20/ENTRY-003/RISK-001/RISK-008, thống kê. TECHNICAL_SPEC: §1, §2.1, §5 (ATR SMA, parity, state machine, khởi tạo, equal, dữ liệu lỗi), §9, §13 config, §14, §15. ROADMAP, TEST_REPORT.
- Không sửa source code, config, test.

**Mâu thuẫn còn tồn tại**: Q-092 (thời gian MT5 – giữ `BrokerClock`), Q-093 (TREND-001/005), Q-094 (RISK-005/006) – không thuộc phạm vi DEC-SWING-002. Không phát hiện mâu thuẫn giữa DEC-SWING-002 và rule LOCKED. Ghi nhận: ngưỡng SWING-017 được chủ dự án viết là "đề xuất"; DEC-SWING-002 chỉ quy định ATR cho Swing – ATR14 trong ENTRY-003/RISK-001/RISK-008 dùng cùng chuẩn là diễn giải PROPOSED.

### 2026-11-17 – Đồng bộ DEC-PACK-DOW-TREND-RISK-2026-11-17 (Vòng 2–4) – chỉ tài liệu

**Đã làm**
- Lưu nguyên văn gói quyết định chủ dự án gửi thành [docs/decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md); thêm mục vào DECISIONS (kèm danh sách xung đột).
- STRATEGY_RULES: 3.1 DOW-11…22, 4.1 TREND-001…006, 5.1 ENTRY-001…008, 7.1 RISK-001…010, TG-08, TG-09 – LOCKED, văn bản giữ nguyên tiếng Anh. SUPERSEDED: GEN-06, DOW-07…10, TL-07, ENT-07, ENT-09, SL-01…03, SL-05, TP-05; TG-07 thu hẹp. Rule LOCKED cũ giữ nguyên văn.
- OPEN_QUESTIONS: đánh dấu 30 câu CLOSED, 10 câu đóng một phần (giữ nguyên văn câu gốc), SWING-OPEN-01 đóng một phần (DOW-20); thêm Q-092, Q-093, Q-094; viết lại bảng phân loại J; bảng "Đã đóng".
- RULE_TRACEABILITY: trạng thái rule cũ, bảng 1.9–1.13 (38 rule mới → module → test dự kiến), thống kê.
- TECHNICAL_SPEC: viết lại theo V1.1 (vòng chạy đa khung + Touch Monitor, FSM Dow, trendline, entry, risk, config mẫu với giá trị LOCKED, test, phần còn chặn). DATA_CONTRACTS: mục 3–9 theo V1.1 (TrendState 4 trạng thái, EH/EL, Trendline 3 neo + phiên bản, CorrectionZone 3 vùng con, EntryCandidate dải Ask/Bid + hết hạn, RiskPlan chi phí, TradeSignal tại lúc chạm). architecture.md: mục 6.8.
- ROADMAP, AGENTS.md (danh sách bản ghi quyết định), CLAUDE.md (dòng Status), TEST_REPORT.
- Không sửa source code, config, test.

**Xung đột / điểm cần xem** (chi tiết: DECISIONS mục DEC-PACK): Q-092 thời gian MT5 (không áp dụng câu "UTC", giữ ENG-20); Q-093 TREND-001/005; Q-094 RISK-005/006; tên nguồn `HL_LH_RETEST` thay `HL_SUPPORT_RETEST`; ENTRY-007 đòi hỏi theo dõi quote live (kiến trúc 6.8).

**Diễn giải của Agent (PROPOSED, ghi rõ trong TECHNICAL_SPEC)**: thứ tự xử lý pivot/Close cùng nến; dải dung sai chạm trendline = `h`; tâm vùng HL/LH retest = giá pivot; làm tròn "thận trọng"; kế hoạch Risk sơ bộ khi tạo + chốt khi chạm; giao vùng rỗng ≡ không chồng lấn.

### 2026-11-17 – Ghi nhận DEC-ARCH-002 – Signal-only architecture (chỉ tài liệu)

**Đã làm**
- Lưu nguyên văn quyết định chủ dự án gửi trong hội thoại thành [docs/decisions/DEC-ARCH-002.md](decisions/DEC-ARCH-002.md); thêm mục DEC-ARCH-002 vào DECISIONS.
- STRATEGY_RULES mục 1.1: ARCH-001…ARCH-008 LOCKED (củng cố GEN-04, TG-01, TG-06). ENGINEERING_RULES: ENG-53…ENG-57 LOCKED (nguyên tắc); chi tiết hiện thực do Agent viết (danh sách hàm cấm, đuôi file MQL, backtest không import client MT5) đánh dấu PROPOSED.
- architecture.md: §4 thêm ranh giới signal-only; mục mới §6.7 (sơ đồ một chiều MT5 → Python → Telegram, bảng được/không được phép).
- AGENTS.md mục 2: thêm chỉ thị cấm thực thi giao dịch, dừng và báo chủ dự án nếu yêu cầu đòi hỏi.
- Rà tài liệu: **không** tài liệu nào yêu cầu triển khai tự động đặt lệnh. Đã làm rõ: ROADMAP Context 02 (test ENG-53/54), 10 (backtest chỉ mô phỏng), 11 ("Deployment" = bot thông báo); Q-080 ("khớp lệnh" = mô phỏng), Q-081 ("vận hành" = bot thông báo); TECHNICAL_SPEC §1, §12.
- RULE_TRACEABILITY: mục 1.1a (ARCH-001…008), dòng ENG-53…57, thống kê.
- OPEN_QUESTIONS: thêm Q-091 (IMPORTANT).
- Không sửa source code, config, test.

**Phát hiện**
- Code hiện chỉ gọi hàm MT5 đọc (`initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`, `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range`); không có file MQL trong repo. Test quét toàn repo vẫn chưa có (Context 02).
- `README.md` (đang có thay đổi chưa commit của người dùng) vẫn ghi phạm vi nghiên cứu cũ "không tạo tín hiệu BUY/SELL" – không phải yêu cầu đặt lệnh, nhưng lỗi thời so với D-001; **không sửa** để tránh đè thay đổi của người dùng, chờ Q-001.
- Q-091: kiểm tra parity `iATR` (SWING-OPEN-02) cần giá trị từ MT5, mà gói Python không đọc được chỉ báo; script MQL5 *chỉ đọc* chưa được ARCH-003 nêu rõ → cần chủ dự án quyết định.

### 2026-11-17 – Đồng bộ quyết định Swing V1.0 (DEC-SWING-001) – chỉ tài liệu

**Đã làm**
- File quyết định `SWING_V1_DECISION.md` **không có trong workspace**; nội dung được chủ dự án đính kèm nguyên văn trong hội thoại và được lưu nguyên văn thành [docs/decisions/DEC-SWING-001.md](decisions/DEC-SWING-001.md) (không viết lại từ trí nhớ).
- STRATEGY_RULES: thêm mục 2.1 Swing V1.0 (SWING-001…014 LOCKED, công thức xác nhận, quy tắc dữ liệu); SWG-05 → SUPERSEDED; các mục SWING-OPEN chỉ được trỏ tới, không ghi là luật. Không đổi rule Dow/Trendline/Entry/SL/TP/Telegram.
- DECISIONS: thêm DEC-SWING-001; D-009 ghi chú "bị thay một phần" (nhóm ID `SWING-xxx`).
- OPEN_QUESTIONS: cột trạng thái cho Q-010…Q-018 (câu gốc giữ nguyên văn), bảng B.1 SWING-OPEN-01…05, cập nhật phân loại J, ghi chú K.1, bảng "Đã đóng".
- RULE_TRACEABILITY: mục 1.2a (14 rule → module → test dự kiến, đều chưa implemented/tested); cập nhật SWG-01…05, ánh xạ ID, thống kê.
- AGENTS.md: thêm **một** đoạn bắt buộc đọc STRATEGY_RULES / DECISIONS / OPEN_QUESTIONS / `docs/decisions/` trước khi sửa Swing, Dow, Entry.
- Đồng bộ các chỗ còn ghi swing là UNRESOLVED: TECHNICAL_SPEC (§1, §5.3, §6.2, §6.4, §13, §15), DATA_CONTRACTS (SwingPoint, LabeledSwing), ROADMAP (Context 03), REPOSITORY_AUDIT (ghi chú cập nhật §3.A).
- Không sửa source code, config, test.

**Phát hiện**
- `features/indicators.atr` = Wilder RMA trên True Range "gap-aware" → không được coi là `iATR` MT5 (SWING-002) khi chưa có parity (SWING-OPEN-02).
- SWING-009 cần `tick_size` của symbol – Market Data chưa thu thập (audit mục 2.1).
- Tên trường: DEC-SWING-001 dùng `type`, `confirmed_time`; DATA_CONTRACTS (PROPOSED) dùng `kind`, `confirmed_at` – đã ghi tương đương, thống nhất tên khi triển khai.

### 2026-11-17 – Context 01, Prompt #01 – Repository Audit & Technical Specification

**Đã làm**
- Đọc AGENTS.md và toàn bộ tài liệu bắt buộc; xác nhận các kết quả bàn giao của Prompt #00 (REPOSITORY_AUDIT §1.4). Q-001/Q-003/Q-007 chưa được trả lời – audit vẫn tiến hành vì không phụ thuộc, kết luận phạm vi ghi rõ phụ thuộc.
- Audit thực tế repository (14 hạng mục): không có module swing / Dow / trendline / S&R / Entry / Risk / Signal / Telegram / backtest chiến lược. Hạ tầng Market Data tái sử dụng được cho H1.
- **Phát hiện kỹ thuật**: (1) `data/cleaning.py::row_violations` kiểm lưới nến trên UTC → loại toàn bộ nến H4 của broker hiện tại (kiểm chứng bằng tính toán trong bộ nhớ); `quality.validate_ohlcv` thì bỏ qua kiểm tra lưới khi `bar > 1h`. (2) Không lưu `digits`/`point`/nguồn giá của symbol. (3) Test cấm hàm giao dịch chỉ quét `app/` + `dashboard/`, và cấm chữ `BUY`/`SELL` trong dashboard (ảnh hưởng Q-003). (4) Loader config không kiểm tra schema (ENG-14/15). (5) Logger chỉ ghi stderr.
- Viết đặc tả kỹ thuật, hợp đồng dữ liệu (9 đối tượng + thành phần), truy vết 55 rule + ENG + 7 yêu cầu ARC, kiến trúc module chi tiết; bổ sung 13 câu hỏi mới, phân loại 60 câu hỏi, phân tích phương án.

**File tạo mới**
- `docs/REPOSITORY_AUDIT.md`, `docs/TECHNICAL_SPEC.md`, `docs/DATA_CONTRACTS.md`, `docs/RULE_TRACEABILITY.md`

**File sửa**
- `docs/architecture.md`: viết lại mục 6 (kiến trúc module PROPOSED: sơ đồ, vị trí package, trách nhiệm/ranh giới, xử lý lỗi, trạng thái bền vững, ranh giới test); thêm 4 tài liệu mới vào bảng mục 7. Mục 1–5 giữ nguyên. (`docs/ARCHITECTURE.md` = file này trên Windows – D-008.)
- `docs/OPEN_QUESTIONS.md`: thêm Q-009, Q-017, Q-018, Q-028, Q-029, Q-033, Q-047, Q-066, Q-075, Q-076, Q-077, Q-090; mục J (phân loại), K (phân tích phương án), L (môi trường). Câu hỏi cũ giữ nguyên văn.
- `docs/DECISIONS.md`: thêm D-009, D-010, D-011 (PROPOSED).
- `docs/ROADMAP.md`, `docs/TEST_REPORT.md`, file này; `CLAUDE.md` (một dòng Status).
- **Không** sửa source code, config, test, notebook.

**Quyết định áp dụng**: không quyết định mới nào LOCKED. Đề xuất: D-009, D-010, D-011 (PROPOSED); D-007, D-008 vẫn PROPOSED.

**Vấn đề tồn tại**
- 32 câu hỏi CRITICAL chưa có câu trả lời → không engine chiến lược nào code được đúng luật. Context 02 chỉ cần Q-008, Q-009 (và nên có Q-090).
- Mọi tín hiệu SELL bị chặn bởi Q-022 (DOW-08). Đường vào UPTREND từ trạng thái khởi đầu chưa có (Q-023).
- Xung đột tiềm ẩn: dùng dải 1/3–2/3 làm điều kiện Entry sẽ mâu thuẫn DOW-04 "không bắt buộc hồi tối thiểu 1/3" (OPEN_QUESTIONS K.1, Q-040).
- `ENGINEERING_RULES.md` viết "ENG-20…ENG-29" nhưng chỉ định nghĩa tới ENG-26 (khoảng ghi danh từ Prompt #00, không ảnh hưởng nội dung).

**Test**: [TEST_REPORT.md](TEST_REPORT.md) – mục Prompt #01.

### 2026-11-17 – Context 00, Prompt #00 – Project Initialization & Governance

**Đã làm**
- Khảo sát repository: cấu trúc, `src/gold_forecast/*`, configs, scripts, tests, docs, `pyproject.toml`, `.env.example`, `.gitignore`, lịch sử Git, kết quả walk-forward. Không tìm thấy module Dow/swing/trendline/Telegram hay đặc tả V1 cho chúng.
- Tạo bộ tài liệu quản trị; phân loại luật LOCKED / PROPOSED / UNRESOLVED; ghi xung đột thay vì tự chọn.
- `/init` không được chạy vì `CLAUDE.md` đã tồn tại và chi tiết; cập nhật thủ công để tránh ghi đè nội dung.

**File tạo mới**
- `AGENTS.md`
- `docs/STRATEGY_RULES.md`, `docs/ENGINEERING_RULES.md`, `docs/DECISIONS.md`, `docs/OPEN_QUESTIONS.md`, `docs/ROADMAP.md`, `docs/AGENT_HANDOFF.md`, `docs/TEST_REPORT.md`

**File sửa**
- `CLAUDE.md`: thêm mục *Governance* trỏ tới AGENTS.md; cập nhật mục *Project* / *Scope limits* theo D-001 (giữ lệnh cấm đặt lệnh); thêm dòng trạng thái signal bot ở *Status*. Phần còn lại giữ nguyên.
- `docs/architecture.md`: thêm ghi chú đầu file; viết lại mục 4 (phạm vi cũ/mới); thêm mục 5 (thành phần tái sử dụng), 6 (kiến trúc mục tiêu – PROPOSED), 7 (bảng tài liệu quản trị). Mục 1–3 giữ nguyên.
- Không sửa source code, config, test.

**Quyết định áp dụng**: D-000 (SUPERSEDED), D-001…D-006 (LOCKED), D-007, D-008 (PROPOSED).

**Vấn đề tồn tại**
- Xung đột phạm vi cũ/mới (Q-001) – đã sửa tài liệu theo D-001 nhưng cần chủ dự án xác nhận.
- `docs/ARCHITECTURE.md` không được tạo vì trùng tên với `docs/architecture.md` trên Windows (D-008, Q-006).
- Working tree có thay đổi **chưa commit từ trước Prompt #00** (Stage 7 walk-forward: `src/gold_forecast/walk_forward/`, `scripts/07_*.py`, `scripts/08_*.py`, `configs/walk_forward.yaml`, `docs/walk_forward_validation.md`, `notebooks/05_*`, `tests/test_wf_*.py`, `tests/test_diebold_mariano.py`, `tests/wf_fixtures.py`, `artifacts/walk_forward/`; và sửa đổi ở `.gitignore`, `README.md`, `app/views/prediction.py`, `configs/dashboard.yaml`, `docs/dashboard.md`, `src/gold_forecast/config.py`, `src/gold_forecast/dashboard/settings.py`, `tests/test_dashboard_app.py`, `tests/test_project_structure.py`, một phần `CLAUDE.md`). Nên commit riêng trước (Q-007).
- `.venv` hiện chạy Python **3.13.7**, trong khi mục tiêu là 3.11 (ENG-01). Test vẫn pass; cần quyết định có tạo lại venv 3.11 không.
- README chưa được cập nhật theo định hướng mới (để dành Context 01 sau khi Q-001 được xác nhận).

**Test**: xem [TEST_REPORT.md](TEST_REPORT.md) – mục 2026-11-17.

## Lưu trữ – chỉ dẫn cũ

### Chỉ dẫn cho Context 09 – Prompt #17 (viết ở Prompt #16; đã thực hiện ở Prompt #17, 2026-11-21)

**Trạng thái Context 08:** OFFLINE VERIFIED – READY FOR OWNER ACCEPTANCE; **LIVE BLOCKED** (Prompt #16). Xem [signal_engine.md](signal_engine.md), [D-019](DECISIONS.md) (mục 1–14), [DEC-SIGNAL-001](decisions/DEC-SIGNAL-001.md), [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §9, §9.1.

**Rule phải đọc trước Prompt #17:** TG-01…10, SIGNAL-001…006, TREND-006, LEV-001…004, ARCH-001…008, ENG-40/41 (secret), Q-072, Q-073, Q-077, Q-100, Q-105, Q-110, Q-111.

**Trình chủ dự án trước khi code #17** (memory: chốt gap cùng chủ dự án trước prompt sau): Q-073 (kênh/thư viện), Q-077 (at-least-once / at-most-once), Q-110 (hạn gửi READY đã lưu), Q-072 + Q-100 + Q-111 (định dạng số, leverage, hướng làm tròn dải Entry), Q-105 (giá MT5 ↔ XAUUSDT trong tin). Không tự chọn.

#### 1. API thật (`gold_forecast.signals`)

```python
engine = SignalEngine(risk_engine=, entry_run=, settings=, leverage_settings=, ledger=store.load(symbol, settings.ledger_hash))
processing = engine.process(touch, processed_at=now_utc, persist=store.record)  # SignalProcessing(decision, is_new, ledger)
engine.process_many(touches, processed_at=None, persist=None)   # replay: processed_at = observed_at
engine.ledger.ready()            # mọi quyết định READY theo thứ tự xử lý (đầu vào "outbox" của 09)
engine.ledger.get(zone_id)       # quyết định đã lưu của một setup
store.load(symbol, ledger_hash) / store.record(processing) / store.read_log()
SignalDecision.from_dict(d) / .to_dict()   # bất biến kiểm tra khi nạp (R4)
```

Tầng 09 **đọc** `SignalDecision` / `TradeSignal`; không gọi `RiskEngine`, không đọc Entry/Dow, không tính lại gì.

#### 2. Quyết định nào được giao cho tầng thông báo

| `outcome` | Giao cho 09? | Ghi chú |
|---|---|---|
| `READY` | **Có** – chỉ khi `decision.deliverable` (= READY) | Có `signal: TradeSignal`; READY ⇒ `observation_kind = QUOTE`, `observed_at ≤ processed_at` (bất biến) |
| `BLOCKED` | **Không bao giờ** | `gate_reasons` (`quote_freshness_unresolved`, `observation_not_live_quote`, `processed_late`, `observation_after_processing`, `atr_parity_unverified`, `plan_touch_mismatch`, `trend_state_inconsistent`, `leverage_unavailable`; tạm thời không lưu: `inputs_unverified`, `symbol_mismatch`). Có thể có `TradeSignal` để kiểm toán – **không gửi** |
| `REJECTED` | Không | `risk_reasons` = mã `RejectReason` của Risk, nguyên văn |
| `SUPPRESSED_DUPLICATE` | Không | Trả lời tạm, không lưu |

Quy tắc giao: `processing.is_new and processing.decision.deliverable` → đưa vào hàng gửi. `is_new=False` (polling / retry / restart) **không** phải tín hiệu mới.

#### 3. Định danh và bảo đảm thật

- `signal_id` = `decision_id` = `sig_` + sha256(symbol | timeframe | `zone_id`)[:24] – xác định, không phụ thuộc quote, đồng hồ, tiến trình (SIGNAL-001). Cùng vùng → cùng id qua polling, retry, restart, replay (test).
- Signal Engine bảo đảm: **tối đa một quyết định cho mỗi setup** (mỗi `zone_id`; ứng viên không thuộc hai vùng đã quyết định); với `persist=store.record`, quyết định được **ghi xong trước khi được trả về** (lỗi ghi = chưa quyết định, thử lại được). Một READY đã lưu luôn còn trong `ledger.ready()` sau restart (bàn giao at-least-once cho 09).
- Signal Engine **không** bảo đảm gửi đúng một lần. Định danh tin nhắn / lần gửi (`NotificationRecord`: `channel`, `message_id`, `attempts`, `first_attempt_at`, `sent_at`, `last_error`) là của 09, tách khỏi `signal_id`. Khóa idempotent phía 09 = `signal_id`; Telegram Bot API không có khóa idempotent (Q-077).
- Đồng thời: khóa trong một engine; **một tiến trình ghi** cho mỗi thư mục store (không khóa file). 09 nên lưu trạng thái gửi ở file riêng (vd. `data/signals/notifications.jsonl` / snapshot) – **không** sửa `signal_ledger.json` (quyết định bất biến, SIGNAL-003).

#### 4. Thời gian

| Trường | Nghĩa |
|---|---|
| `signal.setup_created_at` | Lúc ứng viên (thành viên tham chiếu) được tạo = đóng nến H1 |
| `signal.structure_as_of` / `decision.structure_as_of` | Đóng nến H1 cuối trước cửa sổ quan sát (trạng thái cấu trúc được đọc) |
| `signal.touched_at` = `decision.observed_at` | Lúc quote chạm được biết (live) / lúc nến đóng (replay) |
| `decision.processed_at` | Đồng hồ ở rìa do người gọi truyền (live); = `observed_at` khi replay |
| `confirmed_at` | Không có ở Signal (đã kiểm ở Swing/Dow/Trendline/Entry). Không có `created_at`/`event_time` riêng |

Tất cả UTC, ISO-8601 `+00:00`. Gửi muộn một READY đã lưu (sau crash/restart): **chưa có rule – Q-110** (đề xuất: hạn gửi tính từ `processed_at`, quá hạn → không gửi, chỉ lưu).

#### 5. Trường hiển thị (TG-02, TG-10) – chỉ đọc, không tính lại

`signal.symbol`, `signal.side` (`BUY`/`SELL`), `signal.trend_label` (`UPTREND`/`DOWNTREND`), `signal.entry_low`, `signal.entry_high`, `signal.sl_price`, `signal.tp_price`, `signal.rr` (= `rr_net`, Q-100 (c)), `signal.leverage.leverage_theoretical` + `signal.leverage.contract` (`XAUUSDT`). Chưa có `leverage_display` (làm tròn: Q-100). **Cấm trong tin** (TG-03): lý do, `gate_reasons`/`risk_reasons`, trạng thái, `timeframe`, `sources`, id nội bộ.

Lưu ý định dạng: giá mang nhiễu float và dải Entry **chưa làm tròn tick** (vd. `entry_low = 97.575`, `entry_high = 98.39999999999999` với tick 0,01) – định dạng theo `digits`/`trade_tick_size` và hướng làm tròn: Q-072, Q-111. Giá là giá broker `symbol` trên `price_basis` (MT5 XAUUSD), không phải giá XAUUSDT (Q-105).

#### 6. Ví dụ payload (fixture offline `tests/risk_fixtures.py` kịch bản E, **không phải giá live**; READY chỉ có với công tắc mô phỏng phí 0 / tuổi 30 s / parity PASSED)

```json
{"decision_id": "sig_964577aec85f070fb3187b64", "outcome": "READY", "gate_reasons": [], "risk_reasons": [],
 "observed_at": "2026-01-14T07:05:00+00:00", "processed_at": "2026-01-14T07:05:02+00:00", "observation_kind": "QUOTE",
 "signal": {"signal_id": "sig_964577aec85f070fb3187b64", "symbol": "XAUUSD", "side": "BUY", "trend_label": "UPTREND",
  "entry_low": 97.575, "entry_high": 98.39999999999999, "sl_price": 96.52, "tp_price": 104.6, "rr": 3.252631578947355,
  "setup_created_at": "2026-01-14T07:00:00+00:00", "touched_at": "2026-01-14T07:05:00+00:00", "price_basis": "bid", "status": "CREATED",
  "leverage": {"contract": "XAUUSDT", "entry_price": 98.39999999999999, "sl_price": 96.52, "leverage_theoretical": 52.34042553191501,
   "margin_usdt": 5.0, "target_loss_usdt": 5.0, "formula_version": "LEV-002/v1", "includes_costs": false}}}
```

SELL READY (mô phỏng): `sig_d43773f7b2a9a4c5b0711524`, DOWNTREND, Entry 101,9–102,725, SL 103,98, TP 95,40, R:R 3,0857, leverage 48,99. Cùng BUY với cổng repo: `BLOCKED` `["quote_freshness_unresolved", "atr_parity_unverified"]` (giữ `signal`, không gửi). Cấu hình repo đầy đủ: `REJECTED` `["cost_model_incomplete"]`, `signal: null`. Quote chưa chạm (Ask 98,41 > 98,40): không có `TouchEvent` → không có quyết định.

#### 7. Checklist Prompt #17

1. Không gửi gì ngoài `READY` mới (`is_new`) hoặc READY trong `ledger.ready()` chưa có `NotificationRecord` – theo chính sách Q-077 / Q-110 do chủ dự án chốt.
2. Formatter thuần (không mạng) theo §9.1 + TG-10; test cấm lý do / trạng thái / timeframe (TG-03); định dạng số theo Q-072/Q-100/Q-111.
3. Sender ở rìa, token trong `.env` (ENG-40), che bí mật trong log/lỗi (ENG-41); unit test dùng fake, **không** gọi mạng thật.
4. Trạng thái gửi `NOTIFYING/NOTIFIED/NOTIFY_FAILED` (DATA_CONTRACTS §9, PROPOSED) lưu riêng, khóa `signal_id`; retry/rate limit theo rule chốt; crash giữa "gửi" và "ghi" → theo Q-077, không tuyên bố exactly-once.
5. Giữ nguyên mọi cổng: không tự nới `quote.max_age_seconds`, parity ATR, phí. Live vẫn tắt cho tới khi SWING-017, Q-074, Q-097, phí được chốt/xác minh.
6. Không import Telegram vào `signals/` hay `strategy/` (test `test_signal_safety.py`, `test_eng_13_*`).

**Fixture tái sử dụng:** `tests/signal_fixtures.py` (`signal_engine`, `SIM_SIGNAL`, `REPO_SIGNAL`, `parity_passed`, `soon`, `LEVERAGE`), `tests/risk_fixtures.py` (`buy_confluence`, `sell_confluence`, `quote_touches`, `quote`, `ZERO_FEES`, `CONFIG`), `tests/test_signal_review.py` (`_decisions`: READY/READY/BLOCKED/REJECTED).

**Lệnh chạy lại:**

```powershell
.\.venv\Scripts\Activate.ps1
pytest tests/test_signal_engine.py tests/test_signal_store.py tests/test_signal_replay.py tests/test_signal_safety.py tests/test_signal_review.py -W error
pytest
ruff check .
ruff format --check .
git diff --check
```

**Rủi ro còn mở:** SWING-017, Q-074, Q-097, Q-096, Q-098, Q-105, Q-108, Q-110, Q-111; phí chưa nhập; một tiến trình ghi store; sổ tăng tuyến tính (không TTL – chưa có rule).

(đã thực hiện)

### Chỉ dẫn cho Context 08 – Prompt #16 (viết ở Prompt #15; đã thực hiện ở Prompt #16, 2026-11-20)

**Trạng thái Context 08:** IMPLEMENTED – READY FOR REVIEW sau Prompt #15. Xem [signal_engine.md](signal_engine.md), [D-019](DECISIONS.md), [DEC-SIGNAL-001](decisions/DEC-SIGNAL-001.md).

**Rule phải đọc trước Prompt #16**: SIGNAL-001…006 (§8.1), TG-01…10, TREND-006, ENTRY-004…010, RISK-004…008, LEV-001…004, SWING-017.

**API thật** (`gold_forecast.signals`):
- `SignalEngine(risk_engine=, entry_run=, settings=, leverage_settings=, ledger=)`; `.process(touch, processed_at=)` → `SignalProcessing(decision, is_new, ledger)`; `.process_many(touches, processed_at=None)` (replay: `observed_at`); `.ledger`.
- `decide(touch, plan, entry_state=, atr_parity_status=, settings=, leverage_settings=, processed_at=)` (thuần); `live_gate_reasons(touch, processed_at=, settings=, atr_parity_status=)`.
- `SignalDecision` (`outcome`, `gate_reasons`, `risk_reasons`, `signal`, `deliverable`, `to_dict`/`from_dict`); `TradeSignal` (DATA_CONTRACTS §9); `SignalLedger` (`get`, `add`, `consumed`, `touch_ledger()`, `ready()`, JSON); `SignalStore(dir)` (`load(symbol, ledger_hash)`, `record`, `save`, `append`, `read_log`); `SignalSettings` (`params_hash`, `ledger_hash`), `load_signal_settings()`.

**Gợi ý trọng tâm review #16** (không tự sửa rule LOCKED):
1. Đối chiếu từng nhánh `decide` / `process` với SIGNAL-001…006 và bảng [signal_engine.md](signal_engine.md) §3; thứ tự ưu tiên giữa lỗi nhất quán, REJECTED và cổng an toàn.
2. Store: crash giữa snapshot và log (log thiếu dòng), file snapshot bị khóa/không ghi được trên Windows, nhiều tiến trình cùng ghi (hiện không khóa file – chỉ một tiến trình runtime), kích thước log.
3. Biên thời gian: `processed_at` naive/không UTC, quote đúng giới hạn tuổi, DST, cuối tuần (fixture `weekend` ở `tests/test_risk_review.py`).
4. Tương tác `TouchLedger` (Entry) ↔ `SignalLedger.touch_ledger()` sau restart: không chạm nào bị phát hiện lại.
5. Hợp lưu: vùng hợp lưu so với vùng đơn của cùng ứng viên ở các nến khác nhau (SIGNAL-002, SUPPRESSED_DUPLICATE).
6. Q-109 (D-019) trình chủ dự án; Q-074 (ngưỡng tuổi) vẫn `null` – không tự chọn.
7. Chuẩn bị Context 09: `TradeSignal` đủ cho TG-02/TG-10 (symbol, side, trend_label, entry_low/high, SL, TP, rr, leverage); TG-03 cấm lý do/trạng thái/timeframe trong tin.

**Fixture tái sử dụng:** `tests/signal_fixtures.py` (`signal_engine`, `SIM_SIGNAL`, `REPO_SIGNAL`, `parity_passed`, `soon`, `LEVERAGE`), `tests/risk_fixtures.py`, `tests/test_risk_review.py::weekend`.

**Lệnh chạy lại:**

```powershell
.\.venv\Scripts\Activate.ps1
pytest tests/test_signal_engine.py tests/test_signal_store.py tests/test_signal_replay.py tests/test_signal_safety.py -W error
pytest
ruff check .
ruff format --check .
git diff --check
```

**Rủi ro còn mở:** SWING-017, Q-074, Q-097, Q-096, Q-098, Q-105, Q-108; phí chưa nhập; không khóa file cho nhiều tiến trình ghi store.

### Chỉ dẫn cho Context 05 – Prompt #10 (viết ở Prompt #09; đã thực hiện ở Prompt #10, 2026-11-17)

**Trạng thái:** Prompt #09 IMPLEMENTED – READY FOR REVIEW. Xem nhật ký #09 bên dưới, [TEST_REPORT.md](TEST_REPORT.md) và [trendline_engine.md](trendline_engine.md).

**Đọc trước Prompt #10:**
- Rule: TL-01…06, TREND-001…011 ([STRATEGY_RULES.md](STRATEGY_RULES.md) §4, §4.1), DOW-22.
- Quyết định: [DEC-TREND-001](decisions/DEC-TREND-001.md), [D-015](DECISIONS.md), Q-102.
- Hợp đồng dữ liệu: DATA_CONTRACTS §5 (phần "Hiện thực"); TECHNICAL_SPEC §7, §7.1.

**Public API** (`gold_forecast.strategy.trendline`):

| Nhóm | Thành phần |
|---|---|
| Engine | `TrendlineEngine(settings, snapshot).update(series, swing_result, dow_result)`, `analyze_trendlines(...)` |
| Kết quả | `TrendlineRunResult`: `lines`, `candidates`, `events`, `state`, `state_at(T)`, `active_line`, `line`, `events_for`, `bar_index_at`, `next_bar_index`, `snapshot`, `live_alerts_allowed` |
| View tại T | `TrendlineState`: `active_bull/bear`, `candidate_bull/bear`, `lines`, `dow_trend`, `last_close`, `status`, `usable` |
| Đối tượng | `Trendline` (`value_at`, `at`, `available_at`, `version`, `status`, `status_reason`), `TrendlineCandidate`, `AnchorTriple`, `TrendlineEvent` |
| Bộ lọc / chạm | `trend_filter(state, Side, tick)`, `assess_touch(line, bar_index, probe, last_close, h, tick)`, `position(...)` |
| H1/H4 | `timeframe_context(h1_tl, h4_dow, T)` + `Alignment` |
| Snapshot / cấu hình | `save/load_trendline_snapshot`, `load_trendline_settings` |

**Prompt #10 cần làm (chỉ Trendline, không Entry/Risk/Signal/Telegram):**

1. **Review code** theo TREND-001…011. Kiểm tra thứ tự 5 bước trong `machine.py`, cửa sổ Close phá (D-015 #3), `_trend_after`, `state_at`, snapshot/resume, và kiểm tra đầu vào fail closed.
2. **Test biên bổ sung:**
   - Close phá đúng trên nến xác nhận pivot kế tiếp (bước 1 trước bước 2).
   - Đường sinh và bị phá cùng nến.
   - Đường BULL và BEAR cùng ACTIVE (hiếm nhưng không bị cấm khi Dow chỉ một chiều – kiểm tra TREND-009 có loại hết không).
   - Tick 0.1 / 0.25 và giá ngoài lưới.
   - Symbol khác XAUUSD.
   - Prefix 100/200/300 nến.
   - Snapshot ở **mọi** nến của kịch bản T/S.
   - `bar_index_at` sát biên open/close.
3. **Đối chiếu dữ liệu thật** (chỉ đọc). Script mẫu trong scratchpad Prompt #09 (`tl_e2e_real.py`, không thuộc repo, có thể đã bị xóa): mỗi đường khớp nến/pivot/Dow, replay dài hơn 60 nến.
4. **Hiệu năng:** `update` ~0,17 s/nến trên 40k nến (hash chain). Ghi nhận cho Context 10, không tối ưu nếu không cần.
5. **Hỏi chủ dự án Q-102** (D-015) và nghiệm thu Context 05. Sau đó cập nhật TEST_REPORT, RULE_TRACEABILITY, ROADMAP, file này.

**Đầu vào cho Context 06 (Entry) đã có:**
- đường ACTIVE + `value_at(next_bar_index)` (vùng `TRENDLINE_INTERACTION`, ENTRY-003);
- `trend_filter` (TREND-005);
- `assess_touch` với `h`;
- `timeframe_context` (ENTRY-006 data);
- `Trendline.version` / `trendline_id` để snapshot (ENTRY-008);
- sự kiện `LINE_BREAK` / `LINE_INACTIVE_DOW` / `LINE_SUPERSEDED` cho ENTRY-005 ("active mandatory trendline filter becomes invalid").

**Giới hạn còn tồn tại:**
- SWING-017 ATR parity UNVERIFIED (live tắt);
- Q-097, Q-096, Q-098, Q-102;
- `TOUCH` chưa có sự kiện;
- backtest từng nến O(n²) (Context 10).


### Chỉ dẫn cho Context 05 – Prompt #09 (viết ở Prompt #08; đã thực hiện ở Prompt #09, 2026-11-17)

**Trạng thái Context 04:** READY FOR ACCEPTANCE (offline) sau Prompt #08 – xem nhật ký Prompt #08 và [TEST_REPORT.md](TEST_REPORT.md). Chưa DONE: chờ chủ dự án nghiệm thu + trả lời Q-101 (D-014). Live alert vẫn DISABLED (SWING-017 ATR PARITY UNVERIFIED, Q-097).

**Rule phải đọc trước Context 05:** TL-01…TL-06, TREND-001…TREND-007 ([STRATEGY_RULES.md](STRATEGY_RULES.md) §4, §4.1), DOW-22 (trendline không đổi Dow), TL-05 (phá cấu trúc Dow chỉ theo Close + Protected), SWING-012/013 (chỉ pivot STRUCTURAL đã xác nhận, từ `confirmed_time`), TECHNICAL_SPEC §7, DATA_CONTRACTS §5, §10 (`Trendline.available_at`), DEC-AGENT-001 §3 (TREND-007). Q-030…Q-033 đã đóng; dải dung sai chạm `touch_band` vẫn PROPOSED (TECHNICAL_SPEC §13, = `h` của ENTRY-003 – cần chủ dự án xác nhận khi triển khai).

**Đầu vào Context 05 có thể dùng (đã kiểm chứng offline):**

| Cần | Nguồn | Ghi chú |
|---|---|---|
| Nến đóng H1 (và H4 nếu cần) | `CandleSeries` (Market Data) | UTC, tăng dần, không trùng, chỉ nến đóng; H4 tải trực tiếp từ broker |
| Neo trendline (L1, H1, L2 / H1, L1, H2) | `SwingRunResult.structural.confirmed(as_of)` → `SwingPivot` (`price`, `pivot_time`, `pivot_bar_index`, `confirmed_time`, `confirmation_bar_index`, `swing_id`) | Trục số nến **thực** = `pivot_bar_index` (TREND-003); chỉ dùng từ `confirmed_time` (TREND-006) |
| Nhãn cấu trúc | `MarketStructure.labeled_swings` (`LabeledSwing`: `label` HH/HL/LH/LL/EH/EL/FIRST, `labeled_at`, `difference`, `epsilon`) | **Lưu ý cho #09:** TREND-001 viết "L2 > L1" (so giá). Nhãn HL của Dow dùng dung sai equal (DOW-11) nên một L2 cao hơn L1 trong epsilon là **EL**, không phải HL. Chọn so giá strict hay dùng nhãn HL là câu hỏi cho chủ dự án – không tự quyết |
| Hướng Dow H1 / H4 tại `T` | `DowRunResult.structure_at(T)` → `trend_state`, `direction_available` (READY + UP/DOWN); H4 tại `T` của H1 chỉ dùng nến H4 đã đóng | TREND-004: Dow rời hướng tương ứng → vô hiệu đường; dùng `state_history()` (sự kiện có `event_time`) để biết thời điểm rời hướng |
| Protected HL/LH | `structure.active_protection` (chỉ ACTIVE trong UP/DOWN), `protected_hl` / `protected_lh` (bản ghi mới nhất, xem `status`) | Không dùng để dựng trendline; Entry/Risk dùng (Context 06/07) |
| TRANSITION / UNDETERMINED | `trend_state` | Không đường hoạt động, không tín hiệu (DOW-16, DOW-21, TREND-004) |
| Snapshot / restart | `DowSnapshot` + `SwingSnapshot` | Trendline cần checkpoint riêng nếu có trạng thái (phiên bản đường, TREND-004) |

**Public API Dow** (`gold_forecast.strategy.dow`): `DowEngine(settings, swing_settings, snapshot).update(series, swing_result)`, `analyze_dow(...)`, `DowRunResult` (`structure`, `structure_at`, `state_history`, `events`, `labeled_swings`, `protected_swings`, `status`, `reasons`, `snapshot`, `live_alerts_allowed`), `MarketStructure`, `TrendState`, `DowStatus`, `LabeledSwing`, `ProtectedSwing`, `StructureEvent`, `Impulse`, `SecondaryReaction`, `load_dow_settings`, `save_dow_snapshot` / `load_dow_snapshot`. Hướng dẫn: [dow_engine.md](dow_engine.md).

**Fixture tái sử dụng:** `tests/dow_fixtures.py` (`Case`, `up_case`, `rows_from_closes`, mirror DOWN, `skip` nến thiếu, `symbol`/`tick` khác) – dựng nến + pivot Structural viết tay, phù hợp test neo trendline; `tests/swing_fixtures.py` (`formula_rows`, `h1_weeks`, `h4_weeks`, `provision`, `run`); `tests/test_dow_pipeline.py::service` (ReplayMarketDataSource).

**Prompt #09 cần triển khai (chỉ Trendline):** package `src/gold_forecast/strategy/trendline/` (ENG-10); dựng đường từ pivot STRUCTURAL đã xác nhận theo TREND-001/007 (điều kiện Close strict phá H1/L1), nội suy theo `pivot_bar_index` (TREND-003), một đường hoạt động mỗi (symbol, timeframe, chiều) + phiên bản/lưu trữ (TREND-004), sự kiện chạm ≠ phá (TREND-002, TL-04; phá bằng Close nến đóng), vô hiệu khi Dow rời hướng (TREND-004), `available_at` và no-repaint (TREND-006, TL-06), không đổi Dow (DOW-22). **Không** làm Entry/Risk/Signal/Telegram; không sửa Dow/Swing.

**Giới hạn còn tồn tại (không chặn Context 05 offline):** Q-101 (D-014), Q-098 (D-013), Q-028 một phần, SWING-017 ATR parity UNVERIFIED, Q-097 (runtime 08), Q-096 (Python 3.11), chi phí xác minh hash chain toàn tiền tố mỗi lần resume (xem TEST_REPORT Prompt #08 – hiệu năng).

**Interface Market Data cho các context sau**: [market_data.md](market_data.md) mục 8.


Khôi phục ở Prompt #02 khi viết lại mục "Trạng thái hiện tại", vì file chưa có trong Git. Nội dung dưới đây đã được thực hiện hoặc thay thế; không dùng để định hướng nữa.

### Chỉ dẫn cho Context 04 – Prompt #08 (viết ở Prompt #07; đã thực hiện ở Prompt #08, 2026-11-17)

1. Đọc theo AGENTS.md §1; DOW-01…06, DOW-11…22, SWING-012/013/019/022; dow_engine.md; D-014; Q-101; TECHNICAL_SPEC §6 (6.6); DATA_CONTRACTS §3–4, §10. Nếu chủ dự án đã trả lời Q-101: ghi theo STRATEGY_RULES §9, đổi `dow.same_bar_order` / code tương ứng, cập nhật test.
2. Code review `strategy/dow/` (`fsm.py`, `engine.py`, `classifier.py`, `reaction.py`, `snapshot.py`, `settings.py`); không sửa Swing, không thêm Trendline/Entry/Risk.
3. State machine: không có đường chuyển ngoài bảng; TRANSITION chỉ thoát bằng cặp sau nến phá + mốc; mọi sự kiện đổi trạng thái có `reason_codes` + `evidence_swing_ids`; `PROTECTED_LH_BROKEN` là trigger độc lập.
4. Protected HL/LH: chỉ đề cử khi HH/LL có HL/LH ngay trước; HL mới chưa dẫn tới HH không thay mốc; phiên bản mới cho SUPERSEDED/VIOLATED; ca RETAINED (Q-101 b).
5. No-repaint / no-look-ahead (đã có: cắt dữ liệu, replay, restart, lịch sử đổi → BLOCKED); đề xuất replay từng nến trên dữ liệu thật dài hơn, trộn thứ tự H1/H4.
6. Secondary reaction: biên 1/3, 1/2, 2/3 với giá ngoài lưới tick; `fsm` không đọc reaction.
7. Realtime/replay: Swing `LIVE` + gap → Dow BLOCKED; `PAUSED` giữa chuỗi; warm-up → READY; snapshot Dow/Swing lệch nhau.
8. Edge case: EH/EL tại biên epsilon trong engine; hai đáy bằng tuyệt đối; gap cuối tuần mở vượt mốc; pivot sát gap dài; tick 0.1/0.25; symbol khác XAUUSD.
9. Sửa lỗi có test hồi quy; chạy pytest/ruff/Dow `-W error`; cập nhật tài liệu; DONE chỉ khi chủ dự án nghiệm thu.

### Chỉ dẫn cho Context 04 – Prompt #07 (viết ở Prompt #06; đã thực hiện ở Prompt #07, 2026-11-17)

1. Đọc theo AGENTS.md §1; DOW-01…06, DOW-11…22, SWING-009/012/013/019; TECHNICAL_SPEC §6; DATA_CONTRACTS §3–4, §10; swing_engine.md §4–6. Hỏi/ghi Q-098 nếu chưa trả lời (không chặn code offline).
2. Chỉ Dow, đặt ở `src/gold_forecast/strategy/dow/` (ENG-10); không sửa Swing, không Trendline/Entry/Risk/Signal/Telegram/leverage.
3. Đầu vào: `SwingRunResult` (một lần chạy mỗi symbol/timeframe, H1/H4 độc lập); chỉ dùng khi `READY`/`WARMING_UP`; `BLOCKED` → UNDETERMINED, `PAUSED` → không tín hiệu; pivot `result.structural.confirmed(as_of=T)` theo `confirmed_time`; MINOR không đổi Dow; không dùng `pending()`; nhãn qua `compare_pivots`; phá mốc bằng Close strict ở độ chính xác chuẩn hóa, không đệm ATR.
4. Restart theo mốc manifest (DOW-20); batch = replay; checkpoint Dow gắn với `SwingSnapshot`.
5. Test: FSM DOW-21 trên pivot viết tay và Swing thật; râu/Close bằng mốc không phá; phá → TRANSITION; MINOR không đổi; batch = replay; ENG-31.
6. Kết thúc: pytest, ruff, Dow `-W error`; cập nhật TEST_REPORT, RULE_TRACEABILITY, ROADMAP, AGENT_HANDOFF. Live alert vẫn tắt.

### Chỉ dẫn cho Context 03 – Prompt #05 (viết ở Prompt #04; đã thực hiện ở Prompt #05, 2026-11-17)

1. Trước khi code: chủ dự án nghiệm thu Context 02 và trả lời (hoặc chấp nhận mặc định) Q-095, Q-096; Q-097 có thể để tới Context 08 (không ảnh hưởng replay offline). Nếu chưa nghiệm thu → dừng, không mở Context 03.
2. Đọc theo [AGENTS.md](../AGENTS.md) mục 1; rule: SWING-001…023 (LOCKED), DOW-20; [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md) phần Swing; [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §1–2; [market_data.md](market_data.md) mục 8.
3. Đầu vào duy nhất từ Market Data (không đọc MT5 trực tiếp – ENG-12, ENG-55):
   - `CandleSeries` (đã đóng, UTC, tăng dần, không trùng, đã kiểm tra; tự kiểm tra khi tạo) từ `MarketDataService` hoặc `ReplayMarketDataSource` (+ `set_now`); H1 và H4 là hai pipeline độc lập.
   - ATR: `calculate_atr(series, 14)` (SMA của 14 TR, NaN trong warm-up, nến đầu không có TR) và `is_usable_atr` (NaN/≤ 0 → tạm dừng, SWING-020). Không tính lại ATR kiểu khác, không dùng `features/indicators.atr` (Wilder).
   - `tick_size`: `get_symbol_info().trade_tick_size` (MT5 thật 0.01) cho epsilon SWING-009/019; replay cần spec lưu trong `data/raw/<symbol>_<tf>.symbol.json`.
   - Mốc: `new_manifest` (warm-up mặc định 250 – SWING-015/022), `save_manifest` không ghi đè (DOW-20), `load_manifest` = None → UNDETERMINED; `live_alerts_allowed` False khi parity UNVERIFIED.
   - Dữ liệu thật cho test offline: `data/raw/xauusd_{h1,h4}.parquet` (đọc bằng `storage.load_candles`; dữ liệu sinh ra, gitignored – test không được phụ thuộc vào file này).
4. Giới hạn đã xác minh để Swing tuân theo: gap `unclassified` (ngày lễ) giữ nguyên, không nến giả, TR qua gap dùng close nến thực trước (SWING-023); nến thứ Sáu đóng sớm chỉ đóng ở giờ danh nghĩa; H4 đóng ở ranh giới giờ server.
5. **Không** làm: Dow/Trendline/Entry/Risk/Signal/Telegram; không bật live alert (ATR PARITY UNVERIFIED); không sửa rule LOCKED; không gọi hàm lệnh MT5.

**Interface cho Context 03 (Swing)**: xem bảng [market_data.md](market_data.md) mục 8 (mọi thứ export từ `gold_forecast.market_data`).

### Chỉ dẫn cho Context 02 – Prompt #04 (viết ở Prompt #03; đã thực hiện ở Prompt #04, 2026-11-17)

1. Đọc theo [AGENTS.md](../AGENTS.md) mục 1, rồi [market_data.md](market_data.md), D-012 trong [DECISIONS.md](DECISIONS.md), mục 4.1 của [RULE_TRACEABILITY.md](RULE_TRACEABILITY.md), mục Prompt #03 của [TEST_REPORT.md](TEST_REPORT.md).
2. Hỏi chủ dự án: Q-095 (diễn giải D-012), Q-096 (Python 3.11), Q-007 (đóng?), `quote.max_age_seconds` (thuộc Q-074 – không tự chọn số).
3. Nếu có terminal MT5: `python scripts/10_market_data.py` (không ghi file), `pytest --run-mt5 tests/integration`, rồi `python scripts/10_market_data.py --sync` để có `data/raw/xauusd_h4.*`; ghi kết quả thật vào TEST_REPORT (hiện UNVERIFIED). Không có terminal → giữ UNVERIFIED.
4. Rà lại code `market_data/` (review), bổ sung test biên nếu thiếu: tuần lệch DST Mỹ/EU, nến thứ Sáu đóng sớm, đổi lịch nghỉ broker tháng 4/2026 trên dữ liệu thật, khôi phục sau mất kết nối giữa chừng `sync_history`.
5. Tùy chọn nếu chủ dự án yêu cầu: script MQL5 chỉ đọc xuất `iATR` dưới `tools/mql5/` (ENG-54, Q-091) để chuẩn bị parity SWING-017 – test tĩnh đã sẵn sàng quét thư mục này.
6. **Không** làm: Swing/Dow/Trendline/Entry/Risk/Signal/Telegram; không chọn ngưỡng UNRESOLVED; không gọi hàm lệnh MT5; không coi giờ server là UTC.
7. Kết thúc: `pytest`, `ruff check .`, `ruff format --check .`; cập nhật TEST_REPORT, ROADMAP (Context 02 DONE chỉ khi đã xác minh + chủ dự án nghiệm thu), RULE_TRACEABILITY, file này.

**Interface cho Context 03 (Swing)**: nhận `CandleSeries` (nến đã đóng, UTC, đã kiểm tra) từ `MarketDataService.get_latest_closed_candles` / `get_historical_candles` hoặc `ReplayMarketDataSource`; ATR bằng `market_data.atr.calculate_atr` (SMA-14, NaN trong warm-up, `is_usable_atr` cho SWING-020); `tick_size` từ `get_symbol_info().trade_tick_size` (SWING-009/019); mốc khởi tạo qua `market_data.manifest` (`save_manifest` không ghi đè – DOW-20).

### Chỉ dẫn cho Context 02 – Market Data Engine (viết ở Prompt #02; đã thực hiện ở Prompt #03, 2026-11-17)

1. Đọc theo [AGENTS.md](../AGENTS.md) mục 1, sau đó đọc [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md) §4, [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §0–1.3, [architecture.md](architecture.md) §6.2, §6.7, §6.8, [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) §2.1.
2. Khuyến nghị chủ dự án commit riêng Stage 7 trước (Q-007). Agent không tự commit.
3. Môi trường (ENG-01): kiểm tra `py -3.11`; nếu có thì tạo lại `.venv` 3.11 và chạy lại toàn bộ test.
4. Phạm vi Context 02, đặt trong `src/gold_forecast/market_data/` (ENG-10); tái sử dụng `data/*` theo ENG-02:
   - Thu thập **H4 trực tiếp** từ broker (DEC-PACK §5, ENG-25). Sửa `cleaning.row_violations` để kiểm lưới nến theo **giờ server** của broker (hiện kiểm lưới UTC → loại toàn bộ nến H4). Thêm test H4 cho gap/quality.
   - Thời gian bar và tick qua `BrokerClock` (ENG-20, Q-092). Không dùng nến đang hình thành.
   - `SymbolSpecification` (`trade_tick_size`, `point`, `digits`, nguồn giá) đọc bằng `symbol_info` và lưu kèm metadata. `MarketQuote` đọc bằng `symbol_info_tick`.
   - `AnalysisManifest` (mốc cố định, warm-up 250, snapshot id, `atr_parity_status`) – SWING-015, SWING-022, DOW-20.
   - Phân loại gap và tín hiệu "dữ liệu không cập nhật" phục vụ SWING-020/SWING-023 (`quality.max_unexpected_gap_hours`).
   - Test tĩnh toàn repo: không hàm lệnh MT5, không EA/script giao dịch MQL (ENG-50, ENG-53, ENG-54).
   - Mock MT5 (`FakeMT5`) cho mọi test; tích hợp thật đánh dấu `mt5_live` và ghi UNVERIFIED nếu chưa chạy.
5. **Không** làm trong Context 02: Swing/Dow/Trendline/Entry/Risk/Signal/Telegram; ATR của Swing thuộc Context 03 (có thể chuẩn bị công cụ xuất dữ liệu parity nếu chủ dự án yêu cầu).
6. Kết thúc Context: `pytest`, `ruff check .`, `ruff format --check .`; cập nhật TEST_REPORT, ROADMAP, RULE_TRACEABILITY (ENG-20…25, ENG-50, ENG-53, ENG-54), file này.

**Tuyệt đối không tự giả định**: các câu hỏi Signal/Telegram/Backtest còn mở; không coi diễn giải PROPOSED là luật; không gọi hàm lệnh MT5; không coi giờ server là UTC.

### Chỉ dẫn cho Prompt #02 (viết ở Prompt #01; đã thực hiện 2026-11-17)

1. Đọc theo thứ tự [AGENTS.md](../AGENTS.md) mục 1, rồi: REPOSITORY_AUDIT, TECHNICAL_SPEC, DATA_CONTRACTS, RULE_TRACEABILITY, architecture.md mục 6.
2. Kiểm tra (không viết engine): mọi chỗ gắn `[LOCKED X]` khớp văn bản rule X; không có threshold nào bị điền ngoài rule; bảng chuyển trạng thái Dow; kiểm chứng phát hiện lưới H4; chạy lại script kiểm tra liên kết/ID.
3. Hỏi chủ dự án: Q-001, Q-003, Q-007 (quản trị); Q-008, Q-009, Q-090 (Context 02); Q-002, SWING-OPEN-01…05 (Context 03; Q-010…Q-016, Q-018 đã chốt theo DEC-SWING-001); Q-017, Q-020…Q-029 (Context 04).
4. Duyệt/sửa các decision PROPOSED: D-007…D-011.
5. Cập nhật OPEN_QUESTIONS, DECISIONS, STRATEGY_RULES (theo §9), ROADMAP, TEST_REPORT, AGENT_HANDOFF.

### Chỉ dẫn cho Prompt #01 (viết ở Prompt #00; đã thực hiện 2026-11-17)

1. Đọc theo thứ tự trong AGENTS.md mục 1.
2. Kiểm tra chủ dự án đã trả lời Q-001 (xung đột phạm vi), Q-003 (số phận code ML/dashboard), Q-007 (commit Stage 7) chưa. Nếu chưa, hỏi trước khi kết luận phạm vi audit.
3. Nhiệm vụ Context 01 (theo ROADMAP):
   - Kiểm toán chi tiết các module trong architecture.md mục 5: API công khai, giả định, giới hạn (ví dụ lịch nghỉ broker, H4 từ MT5 hay gộp từ H1 – ENG-25). Chuyển D-007 sang LOCKED hoặc sửa theo kết quả, sau khi chủ dự án đồng ý.
   - Hỏi chủ dự án các câu chặn Context 02–04: Q-002, Q-008, Q-010…Q-016, Q-020…Q-027. Hỏi xem có bản đặc tả swing/trendline V1 nào nằm ngoài repository không.
   - Viết đặc tả kỹ thuật (đề xuất, chờ duyệt): giao diện dữ liệu giữa các tầng, schema đối tượng (swing, structure state, trendline, entry zone, signal) với `confirmed_at`, vị trí module, file config chiến lược (khóa cho mọi tham số, **không** điền giá trị cho tham số UNRESOLVED).
   - **Không** viết engine swing/Dow ở Context 01.
4. Prompt #02: kiểm tra đặc tả, cập nhật OPEN_QUESTIONS / DECISIONS / ROADMAP / TEST_REPORT / file này.
