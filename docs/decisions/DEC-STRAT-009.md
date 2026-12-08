# DEC-STRAT-009 – Chiến lược Sweep_Liquidity_v1 cho khung H4 (Top-10 Coin, Set-and-Forget Net 4R)

- **Ngày:** 2026-12-08
- **Loại:** S (Strategy)
- **Trạng thái:** **LOCKED (chủ dự án phê duyệt trực tiếp: "N60_v0_RR4.0 chốt luôn đổi tên thành Sweep_Liquidity_v1 . triển khai bot luôn nhé")**
- **Phạm vi:** Chế độ bot **H4 độc lập (`Sweep_Liquidity_v1`)**, signal-only gửi Telegram (`ARCH-001…008`). **Không** thay đổi bất kỳ quy tắc `LOCKED` nào của `H1/H4 V1.1`, `M15 TL2` (§8.5), hay `M30 Trendline V1` (§8.6).

## 1. Quy tắc đã khóa (SLV1-001…SLV1-010)

1. **`SLV1-001` (Khung thời gian & dữ liệu):** Nến `4h` (UTC `00/04/08/12/16/20`) từ Binance USDⓈ-M Perpetual công khai (read-only, có `BinanceIpGuard`, không API key). Chỉ dùng nến đã đóng; mọi timestamp UTC (`ENG-20`).
2. **`SLV1-002` (Vùng thanh khoản 10 ngày):** Tại mỗi nến đóng `i`, mức thanh khoản cao là `max(high[i-60..i-1])` và mức thanh khoản thấp là `min(low[i-60..i-1])` (60 nến H4 liền trước, tuyệt đối không tính nến `i`). Warm-up tối thiểu 205 nến đóng H4 để ổn định `EMA200` và `ATR14`.
3. **`SLV1-003` (Quét râu & Cụm nến Reclaim 2–3 nến):**
   - **BUY:** Khi `low[i] < prev_lo[i]`, mở trạng thái theo dõi cú quét đáy (`sweep_level = prev_lo[i]`, `extreme_wick = low[i]`, `extreme_body_edge = max(open[i], close[i])`). Trong cửa sổ tối đa `cluster_window = 3` nến H4 tiếp theo, nếu có nến tạo đáy sâu hơn thì cập nhật `extreme_wick` và `extreme_body_edge`; tín hiệu xác nhận khi một nến đóng cửa **strict** trên cả `sweep_level` và `extreme_body_edge` với thân tăng (`close > open`).
   - **SELL:** Đối xứng (`high[i] > prev_hi[i]`, cập nhật đỉnh cao hơn và `min(open, close)`, xác nhận khi đóng cửa **strict** dưới cả `sweep_level` và `extreme_body_edge` với thân giảm `close < open`).
4. **`SLV1-004` (Lọc bất đối xứng):** Lệnh `BUY` cho phép trong mọi trạng thái; lệnh `SELL` chỉ cho phép khi `close[i] < EMA200[i]` (cấu trúc lớn đã gãy).
5. **`SLV1-005` (Đặt SL):** SL thô = `extreme_wick ∓ max(0,15 × ATR14[i], 2 × tick_size)` (ATR14 = SMA 14 True Range theo `SWING-016`). Khoảng cách SL từ giá vào bị kẹp trong `[0,5 × ATR14[i], 5,0% × entry]`, sau đó làm tròn ra xa giá vào theo `tick_size` (`RISK-016`).
6. **`SLV1-006` (Đặt TP cố định Net 4R — Set-and-Forget):** TP tính theo đúng công thức chi phí `CostModel` (`risk.fees` + `risk.slippage_ticks_per_side` trong `configs/strategy.yaml`) sao cho đạt `R:R net >= 4,0`, làm tròn ra xa giá vào theo `tick_size` (`RISK-016`). Thiếu phí hoặc `tp <= 0` → từ chối fail-closed (`RISK-014`).
7. **`SLV1-007` (Không chồng lệnh trên cùng mã):** Mỗi mã chỉ duy trì tối đa 1 vòng đời tín hiệu đang mở tại một thời điểm (trong backtest/replay: chờ chạm SL hoặc TP mới mở tín hiệu mới; trong live: quản lý trạng thái bền qua `data/signals/sweep_v1/ledger.json`).
8. **`SLV1-008` (Signal-only & Telegram):** Không bao giờ đặt lệnh tới broker (`ARCH-001…008`). Tin nhắn Telegram dùng mẫu icon rút gọn chuẩn (`#SYMBOL`, `🟢 BUY ▲` / `🔴 SELL ▼`, `📊 Entry`, `❌ SL`, `🎯TP`, `⚖️R:R: 1:4`, `⚡Đòn bẩy`), đòn bẩy tính theo `LEV-002` trên giá vào + SL đã làm tròn. Chỉ gửi khi có `--send` **và** `telegram.enabled: true` (`configs/notify.yaml` giữ mặc định `false`).
9. **`SLV1-009` (Chống trùng & không gửi tín hiệu cũ):** Định danh tất định `sig_` từ `(symbol, "H4", confirm_close_time, side)`. Lưu nguyên tử vào `data/signals/sweep_v1/ledger.json` và nhật ký `deliveries.jsonl`. Live chỉ gửi tín hiệu của cây nến H4 vừa đóng trong hạn `max_signal_age_seconds` (mặc định `900 s`); tín hiệu lịch sử tuyệt đối không gửi (`SIGNAL-004`).
10. **`SLV1-010` (Danh sách 10 Top Coin mặc định):** `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `XRPUSDT`, `BNBUSDT`, `ADAUSDT`, `AVAXUSDT`, `DOGEUSDT`, `LINKUSDT`, `LTCUSDT` (`configs/strategy.yaml` → `sweep_liquidity_v1.symbols`).

## 2. Kết quả nền tảng trước khi khóa (5 năm, 2022–2026)

- Trên 10 mã Top Coin (`Dev-10`, `01/2022 – 11/2026`, phí taker `0,05%/chiều` + `1 tick`, bao gồm holdout `2026 H2`): `987` lệnh, WR `24,6%`, PF `1,31`, Net `+228,0R`, Lãi TB `+0,231R (t = +3,37)` / `+1,03% (t = +3,56)`, Max DD `49,0R`, Holdout `2026 H2: +10,0R`, **`10/10` mã dương**.
- Không áp dụng cho nhóm Altcoin vốn hóa thấp/kém thanh khoản (đã kiểm chứng trên `Blind-10` ở `LIQUIDITY_SWEEP_RESEARCH.md` §8). Không kết luận lợi nhuận tương lai (`GEN-05`).

## 3. Ảnh hưởng mã nguồn & cấu hình

- Mới: `src/gold_forecast/strategy/sweep_v1/` (`settings.py`, `models.py`, `engine.py`, `__init__.py`), `src/gold_forecast/runtime/sweep_v1_live.py`, `scripts/bot_sweep_liquidity_v1.py`, `configs/sweep_liquidity_v1.yaml`, `tests/test_sweep_liquidity_v1.py`.
- Sửa: `configs/strategy.yaml` (thêm khối `sweep_liquidity_v1`), `docs/STRATEGY_RULES.md` (thêm §8.7), `docs/DECISIONS.md`, `docs/TEST_REPORT.md`, `docs/AGENT_HANDOFF.md`.
