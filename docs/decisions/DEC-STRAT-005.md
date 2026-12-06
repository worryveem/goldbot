# DEC-STRAT-005 — M15 quay lại cấu trúc Dow của TL2 bản đầu, giữ luật lệnh DEC-STRAT-004

- **Ngày:** 2026-12-06
- **Người quyết định:** chủ dự án: *"thôi được rồi quay lại bản winrate 32% và theo luật RR mới"*.
- **Trạng thái:** **SUPERSEDED** cùng ngày bởi [DEC-STRAT-006](DEC-STRAT-006.md) (nguyên bản TL2, R:R 1:2).
- **Phạm vi:** chỉ khung **M15** (TL2). H1/H4 giữ nguyên V1.1.

## 1. Bối cảnh

Backtest 1 năm BTCUSDT M15 theo DEC-STRAT-003 + DEC-STRAT-004 (TEST_REPORT 2026-12-06):
- Cấu trúc đã xác nhận chỉ có 18 pivot trong cả năm, Dow NEUTRAL 66 % thời gian.
- Entry trendline cho 3 lệnh, entry Dow 0,382 cho 0 lệnh.

Chủ dự án quyết định quay lại cấu trúc của bản TL2 đầu tiên (commit `885399b`, backtest 3 tháng có WR 32 %), nhưng giữ luật R:R / TP mới.

## 2. Quyết định

| Rule | Trạng thái mới |
|---|---|
| TL2-004 | **Hiệu lực lại**: dãy swing thân 3 nến xen kẽ; hai swing cùng loại liên tiếp thì giữ swing cực trị hơn, bằng nhau thì giữ swing sau. |
| TL2-005, TL2-006, TL2-009 | Áp dụng theo văn bản gốc của DEC-STRAT-002: nhãn so với swing cùng loại liền trước của dãy; Protected = swing đứng ngay trước HH/LL mới nhất; A-B-C là các swing của dãy, D = nến đầu tiên đóng cửa vượt thân B. |
| TL2-021…024 | **WITHDRAWN** (DEC-STRAT-003 rút lại; ID giữ lại, không tái sử dụng). Bỏ `pullback_min_ratio`. |
| TL2-025…028 | **Giữ nguyên** (DEC-STRAT-004): R:R net ≥ 3, TP = thân đỉnh/đáy cũ gần nhất vượt đỉnh sóng ± 0,10 ATR14, tối đa net 4R, không có vùng thì đặt TP ở net 4R. Vùng TP lấy từ các swing của dãy xen kẽ, trong 300 nến tính tới lúc arming. |

Giữ nguyên: TL2-001…003, TL2-007, TL2-008, TL2-010…020, entry (TL2-019), SL (RISK-001/015, dưới râu HL/LH gần nhất của dãy + buffer), giới hạn 4 ATR, phí, Signal, Telegram.

## 3. Code

- `strategy/tl/machine.py` được khôi phục từ `885399b`. `SequenceSwing.confirmed_index` / `confirmed_at` bằng thời điểm xác nhận 3 nến của swing (như bản cũ).
- `trendline_strategy.sequence: alternating_keep_extreme_later_on_tie`, bỏ `pullback_min_ratio`; `RULE_VERSION` TL2-1.4, `ALGORITHM_ID` `tl2_body3_abcd_v1`.
- `trendline_strategy.targets` và `strategy/tl/risk.py` (TP vùng / 4R) không đổi.
- Q-116 đóng (không còn áp dụng); Q-117 vẫn mở.
