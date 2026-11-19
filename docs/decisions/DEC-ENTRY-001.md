# DEC-ENTRY-001 — Quyết định của chủ dự án cho Entry Zone Engine (Context 06, Prompt #11)

- **Ngày:** 2026-11-18
- **Người quyết định:** chủ dự án. Agent trình bày 4 câu hỏi (mỗi câu có phương án và đề xuất) trước khi code Prompt #11; chủ dự án chọn trực tiếp trong phiên làm việc (cả 4 câu chọn phương án đề xuất).
- **Trạng thái:** **LOCKED** (quyết định trực tiếp của chủ dự án). Sửa đổi theo STRATEGY_RULES §9.
- **Phạm vi:** làm rõ ENTRY-002, ENTRY-003, ENTRY-004, ENTRY-005, ENTRY-007 (V1.1, DEC-PACK) – không thay văn bản các rule đó. Không đổi Swing/Dow/Trendline/Risk.
- **Giới hạn:** không tuyên bố lợi nhuận (GEN-05). Signal-only giữ nguyên (DEC-ARCH-002). Các con số vẫn là mặc định V1.1, không tối ưu theo backtest (TP-06).

## 1. ENTRY-009 — `current_spread` trong `h` lúc tạo setup

**Câu hỏi:** ENTRY-003 đóng băng `h = max(0.10*ATR14, 2*current_spread, 2*tick_size)` lúc tạo setup (nến H1 đóng). RISK-013 đã chốt ATR14 nhưng chưa nói spread lấy từ đâu.

**Phương án:** (A) spread của nến H1 vừa đóng; (B) spread quote live lúc tạo; (C) max của hai nguồn.

**Quyết định:** (A) – `current_spread` = `spread` (point) × `point` của **nến H1 đã đóng gần nhất lúc tạo setup** (dữ liệu nến của broker).

**Lý do:** live và replay dùng cùng một nguồn (ENG-33); setup chỉ dùng thông tin của nến đã đóng (ENTRY-007); không cần ngưỡng tuổi quote (Q-074 còn mở). Spread live lúc chạm vẫn do Risk kiểm tra (RISK-007, RISK-008, RISK-013).

## 2. ENTRY-010 — Định nghĩa "chạm" vùng Entry

**Câu hỏi:** ENTRY-007 "first live quote touch of eligible entry zone" – thế nào là chạm?

**Phương án:** (A) giá nằm trong vùng; (B) chạm hoặc vượt qua (giống `reached_band`); (C) phải đi từ ngoài vào.

**Quyết định:** (A) – chạm = quote phía thực thi (BUY Ask, SELL Bid) nằm trong `[entry_low, entry_high]`, **gồm cả biên**, so theo độ chính xác tick; vùng thực thi = vùng phân tích quy đổi bằng spread đồng thời (ENTRY-003). Giá nhảy vượt qua vùng (gap) **không** tính. Nếu quote đầu tiên sau khi tạo đã nằm trong vùng thì đó là lần chạm đầu. `TRENDLINE_INTERACTION` thêm điều kiện Close H1 đã đóng gần nhất ở đúng phía đường (TREND-002).

## 3. ENTRY-011 — Vòng đời và tạo lại ứng viên

**Câu hỏi:** ENTRY-005 hủy sau 12 nến H1, TG-09 một tin mỗi setup – ứng viên tạo khi nào, có tạo lại không?

**Phương án:** (A) một lần mỗi tham chiếu; (B) tạo lại sau hết hạn; (C) tạo lại khi hướng được căn chỉnh lại.

**Quyết định:** (A) – khóa = (chiều, nguồn, tham chiếu cấu trúc: impulse + phân số 1/3, 1/2, 2/3 / pivot HL-LH / trendline id + version). Tạo ở **nến H1 đóng đầu tiên** mà mọi điều kiện đều thỏa. Ứng viên đã CANCELLED / EXPIRED / đã chạm thì **không bao giờ** được tạo lại cho cùng tham chiếu; tham chiếu mới thì tạo ứng viên mới.

## 4. ENTRY-012 — HL/LH dùng cho retest và "structural leg"

**Câu hỏi:** ENTRY-002 retest HL/LH nào; "structural leg" của ENTRY-004 (giao vùng) và ENTRY-005 (hủy khi bị thay) là gì?

**Phương án:** (A) HL/LH mới nhất + impulse; (B) chỉ Protected HL/LH; (C) mọi HL/LH trong leg.

**Quyết định:** (A) – retest dùng pivot Structural đã xác nhận **gần nhất** mang nhãn HL (UP) / LH (DOWN), có thể trùng hoặc không trùng Protected; vùng = giá pivot ± `h`. Leg = `latest_impulse` của Dow lúc tạo. Leg bị thay khi Dow có impulse mới; retest bị thay khi có HL/LH mới hơn được xác nhận. Chỉ giao vùng giữa các **nguồn khác nhau** trong **cùng leg**.

## 5. Ảnh hưởng

- STRATEGY_RULES §5.1: thêm ENTRY-009…ENTRY-012 (LOCKED – chủ dự án).
- `configs/strategy.yaml` mục `entry`: `spread_source: h1_bar_spread`, `touch_rule: inside_zone`, `recreation: once_per_reference`, `retest_pivot: latest_labeled`, `structural_leg: dow_latest_impulse` – kiểm tra khi load, giá trị khác bị từ chối.
- Code `src/gold_forecast/strategy/entry/`, test `tests/test_entry_*.py`.

## 6. Hệ quả đã biết (không phải lỗi – ghi để chủ dự án xem lại ở Prompt #12, Q-104)

Khi Dow có impulse mới (HH/LL mới), mọi ứng viên của leg cũ bị hủy (`structural_leg_replaced`). Với `TRENDLINE_INTERACTION` và `HL_LH_RETEST`, tham chiếu (đường, pivot) thường **không đổi** sau impulse mới, nên theo ENTRY-011 chúng **không** được tạo lại trong leg mới. Ví dụ ở kịch bản E (`tests/entry_fixtures.py`): ứng viên trendline v2 và retest L2 tạo ở nến 51 bị hủy ở nến 54 (H2 xác nhận) và không quay lại. Nếu muốn khác, cần quyết định mới (ví dụ thêm `leg_id` vào khóa của hai nguồn này).
