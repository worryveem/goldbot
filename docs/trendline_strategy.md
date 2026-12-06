# Trendline Strategy V2 (M15) — hướng dẫn

Rule chính thức nằm ở [STRATEGY_RULES §8.5](STRATEGY_RULES.md) (TL2-001…024), [DEC-STRAT-002](decisions/DEC-STRAT-002.md) và [DEC-STRAT-003](decisions/DEC-STRAT-003.md) (cấu trúc đã xác nhận, từ 2026-12-06). Tài liệu này chỉ mô tả cách code thực hiện các rule đó. Chiến lược V2 chỉ áp dụng cho khung **M15**; H1/H4 vẫn chạy engine V1.1.

## 1. Luồng xử lý

```
nến M15 đã đóng ─► TlMachine.step (mỗi nến)
                     1. phá Dow (Close vs Protected ± 0,1 %)
                     2. swing thân 3 nến (ứng viên) → sóng từ pivot xác nhận Z: đỉnh E, pullback R
                        - Close vượt thân E, R trên Z, |E−R| ≥ 0,382·|E−Z| → xác nhận HH E + HL R
                        - pullback nông / R ≤ Z → không tính, Z giữ nguyên
                        - Close vượt Z ± 0,1 % → xác nhận E (đảo chiều)
                        → nhãn → Dow UP/DOWN/NEUTRAL → Protected = HL (LH) xác nhận gần nhất
                     3. đường hiện có: Dow ngược → INVALIDATED; thân vượt đường → WEAKENED
                     4. đường mới từ cặp vừa xác nhận: A = Z cũ, B = E, C = R, D = nến này
                     5. arming: lượt vào lệnh mới cho đường ACTIVE
quote Binance (mỗi 30 s) ─► TlRunResult.detect_quote_touches → TouchEvent
                     ─► TlRiskEngine (code Risk cũ) ─► SignalEngine ─► Telegram (khi --send)
```

## 2. Code

| Thành phần | File |
|---|---|
| Tham số, kiểm tra giá trị LOCKED | `src/gold_forecast/strategy/tl/settings.py`, mục `trendline_strategy` trong `configs/strategy.yaml` |
| Swing, Dow, đường, lượt vào lệnh | `strategy/tl/machine.py` (`TlMachine`), `strategy/tl/models.py` |
| Kết quả chạy, chạm realtime, mô hình nến | `strategy/tl/engine.py` (`analyze_tl`, `TlRunResult`, `replay_tl_bar_touches`) |
| Risk giữ nguyên | `strategy/tl/risk.py` (`TlRiskEngine` kế thừa `risk.engine._Assessment`) |
| Bot live M15 | `runtime/tl_live.py` (`TlLiveAnalyzer`, `TlLayers`); `scripts/12_paper_run.py --timeframe M15` |
| Lưu trạng thái đường | `runtime/trendline_store.py` → `data/runtime/m15/trendlines.json` |
| Backtest | `backtest/trendline.py` (`run_tl_backtest`); `scripts/15_backtest.py` |

## 3. Tham số

Trong `configs/strategy.yaml`, mục `trendline_strategy`:

- `dow_break_pct: 0.001` (0,1 %) cấu hình được, trong khoảng [0, 0,05).
- Các giá trị còn lại là LOCKED, được kiểm tra khi nạp: `swing: body_3_bar`, `sequence: confirmed_by_close_beyond_extreme`, `pullback_min_ratio: 0.382`, `line_trigger`, `axis`, `touch_half_width` (0,10 / 2 / 2), `atr_period: 14`. Sửa một giá trị LOCKED gây lỗi `TlConfigError`.

`params_hash` của tham số nằm trong `config_hash` và trong `plan_id` của Risk. Vì vậy đổi `dow_break_pct` tạo ra id khác và không trùng với tín hiệu cũ.

## 4. Định danh và chống trùng

- **Swing:** `H-YYYYmmddTHHMM` / `L-…` (giờ mở nến của swing).
- **Đường:** `tl_<hash(chiều, A, C, giờ mở nến D)>`.
- **Lượt vào lệnh:** `<line_id>_a<n>`. Giá trị này cũng là `zone_id`, `candidate_id` và định danh setup của Signal.

Lần chạm đầu tiêu thụ lượt vào lệnh (SIGNAL-002). Signal ledger (`data/signals/m15/`) giữ quyết định. Khi khởi động lại, `TlLiveAnalyzer` dựng lại danh sách lượt đã tiêu thụ từ ledger. Một lượt mới chỉ được arming khi có nến reset: nến mở cửa từ lúc chạm trở đi, đóng với toàn bộ thân nằm ngoài dải về phía giao dịch.

## 5. Chống repaint khi khởi động lại

Mỗi chu kỳ, `trendlines.json` được ghi nguyên tử, gồm Dow, mốc Protected, các đường kèm phương trình, lịch sử trạng thái và các lượt vào lệnh.

Ở chu kỳ sau, `repaint_problems` so lần chạy mới với file đã lưu. Phân tích bị chặn (`ANALYSIS_BLOCKED`, lý do `trendline_repaint:*`) khi:

- một đường đã lưu bị đổi phương trình;
- lịch sử trạng thái đã lưu không còn là phần đầu của lịch sử mới, ví dụ một đường INVALIDATED lại thành ACTIVE.

Không có gì được tự sửa. Nếu bị chặn, người vận hành xem log và file, rồi quyết định.

## 6. Backtest

```powershell
python scripts/15_backtest.py --start 2026-09-05 --end 2026-12-05 [--symbols BTCUSDT]
```

- Nến lấy từ data.binance.vision và được lưu cache trong `data/raw/binance_vision`. Không gọi API Binance, nên không ảnh hưởng IP weight của bot. Không ghi ledger, không gửi Telegram.
- Báo cáo: `artifacts/reports/backtest/<symbol>_m15_tl2_<start>_<end>.json`. Gồm số đường, số lần chạm, BUY/SELL, quyết định, lý do Risk loại, tín hiệu theo tháng và theo tuần, win rate, PF, expectancy, max DD, tách IS/OOS 70/30.
- **Mô hình nến khác realtime:** một nến được tính là chạm khi biên độ của nó với tới dải, tại giá đường khó chạm nhất trong nến. Trạng thái dùng là trạng thái lúc đóng nến trước. Lần chạm chỉ được biết ở lúc đóng nến, thứ tự giá trong nến không biết. Lệnh được mô phỏng theo BT-001…008. Quyết định Signal là `BLOCKED`, vì cổng live không nhận lần chạm theo nến; đó là chủ đích.
- Chỉ BTCUSDT có spec (`data/paper/manifests/btcusdt.symbol.json`). Muốn chạy mã khác, phải cấp phát paper run cho mã đó trước.

## 7. Giới hạn đã biết

- Risk giữ nguyên code. Pivot Structural của Risk = các pivot **đã xác nhận** (TL2-024): SL dưới râu HL xác nhận gần nhất; RISK-011 chỉ tính các đỉnh (đáy) đã xác nhận làm cản, đỉnh sóng hiện tại chưa xác nhận thì không. Cách đặt TP sẽ được làm lại (prompt sau).
- `TlRunResult.swings` chứa mọi swing 3 nến (ứng viên); `BarState.sequence` chỉ chứa pivot đã xác nhận, kèm `confirmed_index` / `confirmed_at` của lần xác nhận cấu trúc.
- Live đọc giá mỗi 30 s. Một cú chạm nhanh giữa hai lần đọc có thể bị bỏ lỡ.
- Code engine M15 cũ (V1.1) vẫn còn trong repo nhưng bot M15 không dùng tới.
