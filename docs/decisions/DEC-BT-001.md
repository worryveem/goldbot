# DEC-BT-001 — Backtest: giá khớp mô phỏng, SL/TP cùng nến, gap, lệnh chồng, IS/OOS, đơn vị, ngưỡng

- **Ngày:** 2026-11-25
- **Người quyết định:** chủ dự án, trong phiên Context 10 – Prompt #19, **trước khi code**. Agent trình 8 câu hỏi (phần còn mở của Q-080, CRITICAL) kèm phương án và đề xuất; chủ dự án chọn phương án đề xuất cho cả 8.
- **Trạng thái:** **LOCKED** (quyết định trực tiếp của chủ dự án). Sửa đổi theo STRATEGY_RULES §9.
- **Giới hạn:** backtest chỉ mô phỏng (ARCH-007, ENG-57); không tối ưu tham số theo kết quả (TP-06, ENG-34); không tuyên bố lợi nhuận (GEN-05). "Khớp lệnh" = khớp **mô phỏng**.

| Rule | Câu hỏi | Quyết định |
|---|---|---|
| BT-001 | Giá khớp khi nến chạm vùng Entry | `RiskPlan.worst_entry` (BUY `entry_high` Ask, SELL `entry_low` Bid) + trượt giá và phí theo `CostModel` của plan – đúng giá dùng cho R:R net (TP-04, RISK-003). |
| BT-002 | Nến chạm cả SL và TP | Tính **SL**. Trên nến vào lệnh: SL được tính nếu chạm, TP **không** tính (cần nến sau). Gắn cờ `intrabar_ambiguous`. So sánh gồm bằng theo tick, phía giá thoát như RISK-017 (BUY Bid, SELL Ask = Bid + spread nến). |
| BT-003 | Nến mở vượt SL/TP (gap) | Mở vượt SL → thoát tại giá mở (phía giá thoát); mở vượt TP → thoát tại TP (không hưởng phần gap). |
| BT-004 | Nhiều lệnh mô phỏng cùng lúc | Mỗi lần chạm đầu có plan VALID là một lệnh độc lập; báo cáo số lệnh mở đồng thời tối đa. |
| BT-005 | Lệnh còn mở khi hết dữ liệu | Ghi `OPEN`, loại khỏi chỉ số. |
| BT-006 | Chia in-sample / out-of-sample | Theo thời gian trên các nến H1 được phân tích: 70 % đầu IS, 30 % cuối OOS (theo chỉ số nến); lệnh thuộc đoạn của nến vào lệnh; OOS chỉ báo cáo, không dùng để đổi tham số. |
| BT-007 | Đơn vị PnL | R net (kết quả net / `risk_net` của plan), USDT = R × `futures_leverage.target_loss_usdt` (5 USDT/lệnh, quy ước hiển thị LEV-001), và giá trên 1 đơn vị. |
| BT-008 | Ngưỡng chấp nhận | Không có – chỉ báo cáo chỉ số, không PASS/FAIL, không kết luận lợi nhuận; ngưỡng do chủ dự án quyết định sau (Context 11). |

Phí: giữ `risk.fees: null` (RISK-014) → backtest trên dữ liệu thật cho **0 lệnh** (`cost_model_incomplete`) cho tới khi chủ dự án nhập phí. Test dùng phí viết tay.

Config: `configs/strategy.yaml` mục `backtest` (mọi giá trị LOCKED, kiểm tra khi load). Code: `src/gold_forecast/backtest/`.
