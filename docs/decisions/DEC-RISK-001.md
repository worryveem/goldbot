# DEC-RISK-001 — Risk Engine: phí, pivot đặt SL, làm tròn, SL/TP chạm trước khi vào, hợp lưu, hàm leverage

- **Ngày:** 2026-11-19
- **Người quyết định:** chủ dự án, trong phiên Context 07 – Prompt #13, **trước khi code**. Agent trình 7 câu hỏi (mỗi câu có phương án và đề xuất) về những chỗ văn bản RISK-001…013 / LEV-001…004 chưa nói rõ; chủ dự án chọn phương án đề xuất cho cả 7.
- **Trạng thái:** **LOCKED** (quyết định trực tiếp của chủ dự án). Sửa đổi theo STRATEGY_RULES §9.
- **Giới hạn:** không tuyên bố lợi nhuận (GEN-05); không tối ưu SL/TP theo backtest (TP-06). Signal-only giữ nguyên (DEC-ARCH-002): không đặt lệnh, không kết nối sàn.

## 1. Phí giao dịch khi chưa có dữ liệu → RISK-014

**Câu hỏi:** repository không có số phí nào (`fees: null`). RISK-004: "Net R:R … If unavailable, reject setup". RISK-007: "where fee data is absent, mark cost model incomplete rather than claim validated net R:R". Khi phí chưa cấu hình, xử lý thế nào?

**Phương án:** (A) null → loại mọi setup (`cost_model_incomplete`), vẫn tính R:R chỉ gồm spread + slippage để kiểm toán; (B) nhập tỷ lệ phí ngay; (C) khai báo phí = 0; (D) thêm trạng thái COST_INCOMPLETE riêng.

**Quyết định:** (A). Thêm câu hỏi đơn vị phí khi sau này nhập: **tỷ lệ % của giá mỗi phía** (phí vào = `entry_rate × giá vào`, phí ra = `exit_rate × giá thoát` – cách Binance Futures tính trên notional).

## 2. Pivot đặt SL → RISK-015

**Câu hỏi:** "nearest confirmed Structural HL below `entry_low`" – "nearest" theo thời gian hay theo giá, có giới hạn phạm vi không?

**Phương án:** (A) gần nhất theo thời gian, không cửa sổ; (B) gần nhất theo giá, mọi lịch sử; (C) gần nhất theo giá, trong 300 nến của RISK-009.

**Quyết định:** (A) — pivot Structural đã xác nhận, nhãn **HL** (BUY) / **LH** (SELL), được xác nhận **muộn nhất** tới lúc đánh giá, có giá **strict** dưới `entry_low` (BUY) / trên `entry_high` (SELL). Không có → Protected HL/LH còn ACTIVE nằm ngoài vùng (RISK-001); không có → loại.

## 3. Làm tròn theo `trade_tick_size` → RISK-016

**Câu hỏi:** RISK-010 "rounded conservatively". Làm tròn `TP_2R` về phía Entry làm net R:R gần như luôn < 2.0 (bị RISK-004 loại).

**Phương án:** (A) giữ ràng buộc: SL ra xa Entry; `TP_2R` ra xa Entry (giữ net ≥ 2.0); `TP_ext` và trần `TP_4R` về phía Entry (không vượt cản/4R); kiểm tra cản và R:R trên giá **đã** làm tròn; (B) mọi TP về phía Entry (đề xuất PROPOSED cũ của TECHNICAL_SPEC §9).

**Quyết định:** (A). Đề xuất (B) của TECHNICAL_SPEC §9 bị thay.

## 4. ENTRY-005 "theoretical SL/TP is reached before entry" → RISK-017

**Phương án:** (A) kiểm tra ở Risk lúc chạm, dùng chính SL/TP của plan; (B) hủy ứng viên trong Entry Engine; (C) hoãn sang Context 08/10.

**Quyết định:** (A) — khi đánh giá một lần chạm: nếu có nến H1 **đã đóng** nào sau nến tạo setup và tới nến đóng gần nhất trước lần chạm đã chạm SL hoặc TP (theo đúng phía giá: BUY thoát ở Bid – `low ≤ SL`, `high ≥ TP`; SELL thoát ở Ask = Bid + spread nến – `high + spread ≥ SL`, `low + spread ≤ TP`; gồm bằng) → REJECTED `sl_tp_reached_before_entry`. Entry Engine không bị sửa.

## 5. Mốc của vùng hợp lưu → RISK-018

**Câu hỏi:** vùng hợp lưu (ENTRY-004) gồm nhiều ứng viên, mỗi ứng viên có ATR14 và lúc tạo riêng; RISK-013 (ATR lúc tạo setup) và RISK-009 (300 nến tính tới lúc tạo setup) cần một mốc.

**Phương án:** (A) thành viên tạo muộn nhất; (B) thành viên tạo sớm nhất; (C) loại nếu ATR khác nhau.

**Quyết định:** (A) — vùng hợp lưu chỉ tồn tại khi thành viên cuối cùng xuất hiện, nên "lúc tạo setup" = lúc tạo thành viên muộn nhất; hòa → thứ tự nguồn ENTRY-004, rồi id. Cùng mốc dùng cho cửa sổ ENTRY-005 / RISK-017.

## 6. Hàm leverage LEV-002 (không thêm rule)

**Câu hỏi:** prompt #13 nói hàm leverage "đã bổ sung trước đó, không triển khai lại", nhưng repository chỉ có tài liệu (DEC-LEV-001 và ROADMAP giao việc viết hàm cho Context 07).

**Quyết định:** viết hàm thuần `compute_futures_leverage(side, entry, sl, *, settings, computed_at)` đúng công thức LEV-002 + test tính tay; không tự chọn giá entry (Q-099), không làm tròn/giới hạn (Q-100), không liquidation, không phí/funding (LEV-004); chưa gắn vào `RiskPlan` (gắn ở Signal Engine, Context 08).

## 7. Ảnh hưởng

- STRATEGY_RULES §7.1: thêm RISK-014…RISK-018 (LOCKED – chủ dự án).
- `configs/strategy.yaml`: mục `risk` (giá trị LOCKED kiểm tra khi load; `fees: null`; `slippage_ticks_per_side: 1`) và `futures_leverage`.
- Code: `src/gold_forecast/strategy/risk/`. Test: `tests/test_risk_*.py`.
- TECHNICAL_SPEC §9 (làm tròn), DATA_CONTRACTS §8, §8.1, RULE_TRACEABILITY.
- Hệ quả đáng lưu ý (không phải quyết định mới): với RISK-015 + D-014 (Protected HL luôn mang nhãn HL), nhánh dự phòng Protected của RISK-001 **không bao giờ** được dùng trên dữ liệu Dow nhất quán – xem Q-107.
