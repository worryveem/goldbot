# Backtest Engine V1.1 (Context 10)

Mô phỏng tuần tự bằng đúng các engine live (ENG-33). **Chỉ mô phỏng** (ARCH-007, ENG-57): không lệnh, không kết nối broker, không gửi Telegram. Quy ước: [DEC-BT-001](decisions/DEC-BT-001.md) (BT-001…BT-008).

## Luồng

`CandleSeries` H1/H4 (Market Data) → Swing (HISTORICAL) → Dow → Trendline (H1) + Dow H4 → Entry → `replay_bar_touches` (chạm theo nến đã đóng, ENTRY-007) → `RiskEngine` → `SignalEngine` (lần chạm đầu tiêu thụ vùng, SIGNAL-001/002) → `simulate_exit` → chỉ số.

- `run_backtest_pipeline(h1, h4, spec=, h1_manifest=, h4_manifest=, h1_swing_settings=, h4_swing_settings=, gap_policy=, dow_settings=, trendline_settings=, entry_settings=, risk_settings=, signal_settings=, leverage_settings=, settings=)`.
- `run_backtest(entry_run=, dow_run=, h1_series=, spec=, risk_settings=, signal_settings=, leverage_settings=, settings=, touches=None)` – trên các run đã có.
- Lệnh mô phỏng = mỗi quyết định Signal **mới** có `TradeSignal` (plan VALID). Cổng live (quote live, tuổi quote, parity ATR) không áp dụng cho mô phỏng.

## Mô phỏng (BT-001…BT-005)

| Bước | Quy ước |
|---|---|
| Khớp | `worst_entry` của plan + trượt giá + phí (`CostModel`) |
| Nến vào | nến chứa thời điểm chạm; SL tính nếu chạm, TP không tính |
| Nến sau | mở vượt SL → thoát tại giá mở; mở vượt TP → tại TP; chạm cả hai → SL |
| Phía giá | BUY thoát theo Bid; SELL theo Ask = Bid + spread nến; so sánh gồm bằng theo tick |
| Hết dữ liệu | `OPEN`, không vào chỉ số |

## Chỉ số (BT-006…BT-008)

`ALL`, `IN_SAMPLE` (70 % nến H1 đầu), `OUT_OF_SAMPLE` (30 % cuối; lệnh theo nến vào): số lệnh, Win Rate, Net PnL (R, USDT = R × `target_loss_usdt`, giá/đơn vị), Profit Factor, Expectancy, Max Drawdown (theo thời điểm thoát), R:R thực tế, R:R kế hoạch trung bình, số lệnh mơ hồ trong nến, lệnh mở đồng thời tối đa. Không ngưỡng, không kết luận lợi nhuận.

`BacktestResult.to_dict()` là JSON xác định (`result_id` = hash nội dung). Đầu vào không xác minh được → `blocked`, không lệnh.

## Backtest M15 (DEC-M15-001 M15-005)

- `run_backtest_pipeline(m15, m15, ...)`: một chuỗi M15 ở cả hai vị trí. Settings Entry / Signal
  phải là `for_timeframe(Timeframe.M15)`, nếu không sẽ báo `ValueError`. Hai chuỗi khác nhau cũng
  báo `ValueError`.
- Độ dài nến lấy từ `h1_series.timeframe`: nến vào, giờ thoát (cuối nến M15) và `analysis_end_utc`.
  Luồng H1 không đổi.
- Lệnh:

  ```powershell
  python scripts/15_backtest.py --start 2026-09-05 --end 2026-12-05 [--symbol BTCUSDT]
  ```

  - Nến lấy từ `data.binance.vision` (monthly + daily zip), cache tại
    `data/raw/binance_vision/<SYM>/15m`. **Không** request API, không tốn IP weight.
  - `LocalBinanceHttp` trả lời `ping/time/exchangeInfo/klines` từ file, nên nến đi qua đúng
    `BinanceFuturesMarketDataSource` → `MarketDataService` như bot. Spec mã lấy từ
    `data/paper/manifests/<sym>.symbol.json`.
  - Manifest Swing được tạo trong bộ nhớ, không ghi đè manifest live. Không ghi ledger, không gửi
    Telegram.
  - Báo cáo ở `artifacts/reports/backtest/<sym>_m15_<start>_<end>.json`; tóm tắt JSON in ra
    console.
- `--start` là mốc phân tích; phần warm-up (250 nến) cũng lấy sau mốc này.

## Giới hạn

- `risk.fees: null` → mọi setup bị loại (RISK-014). Cấu hình Binance hiện tại có phí 0.05 %/chiều.
- Mô hình nến không biết thứ tự giá trong nến; chọn giả định bảo thủ (BT-002).
- Parity ATR (SWING-017) chưa kiểm chứng; giá là giá broker MT5 (Q-105).
