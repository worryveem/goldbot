# DEC-ENTRY-002 — Nghiệm thu thiết kế Entry Engine (Q-103) và khóa ứng viên theo leg (Q-104)

- **Ngày:** 2026-11-19
- **Người quyết định:** chủ dự án, trong phiên Context 06 – Prompt #12. Agent trình bày 2 câu hỏi (mỗi câu có phương án và đề xuất) trước khi review/sửa; chủ dự án chọn phương án đề xuất cho cả hai.
- **Trạng thái:** **LOCKED** (quyết định trực tiếp của chủ dự án). Sửa đổi theo STRATEGY_RULES §9.
- **Giới hạn:** không tuyên bố lợi nhuận (GEN-05). Signal-only giữ nguyên (DEC-ARCH-002).

## 1. Q-103 — Chấp nhận mặc định D-016

**Quyết định:** chấp nhận cả 7 điểm (a)–(g) của D-016 như đang hiện thực → **D-016 LOCKED**:
(a) H4 không có dữ liệu / chưa READY hoặc H1 không READY khi ứng viên đang mở → hủy `h1_h4_alignment_unverifiable`;
(b) đường trendline dùng lúc tạo bị phá / bị thay / INACTIVE → hủy ứng viên của mọi nguồn (`trendline_filter_invalid`);
(c) hủy do gap dài có hiệu lực từ giờ mở nến sau gap;
(d) hợp lưu tính lại ở mỗi nến, tập tối đa, giao một điểm vẫn là chồng lấn, một lần chạm tiêu thụ mọi thành viên;
(e) replay chạm theo nến: nến `j` so với ứng viên biết ở nến `j−1`, spread nến là spread đồng thời;
(f) cơ sở giá nến khác `bid` → không quy đổi Ask/Bid, chạm `NOT_EVALUATED`;
(g) hủy và hết hạn cùng nến → `CANCELLED`.

## 2. Q-104 → ENTRY-013 (thay ENTRY-011)

**Câu hỏi:** sau impulse mới, ứng viên `TRENDLINE_INTERACTION` và `HL_LH_RETEST` của leg cũ bị hủy (`structural_leg_replaced`). Vì khóa ENTRY-011 không chứa leg, chúng không được tạo lại trong leg mới (dữ liệu thật: 24 trường hợp).

**Phương án:** (A) thêm leg vào khóa; (B) giữ nguyên.

**Quyết định:** (A) — **ENTRY-013**: khóa ứng viên = (chiều, nguồn, tham chiếu cấu trúc) với tham chiếu là
- `CORRECTION_ZONE`: impulse (start id, end id) + phân số – không đổi;
- `HL_LH_RETEST`: pivot HL/LH + **leg id**;
- `TRENDLINE_INTERACTION`: trendline id + version + **leg id**.

Ứng viên tạo ở nến H1 đóng đầu tiên thỏa mọi điều kiện; đã CANCELLED / EXPIRED / đã chạm thì không bao giờ tạo lại cho cùng khóa. Sau impulse mới, đường/pivot còn hợp lệ cho ứng viên mới với `h`, ATR, spread và hạn 12 nến mới. **ENTRY-011 → SUPERSEDED by ENTRY-013.**

## 3. Ảnh hưởng

- STRATEGY_RULES §5.1: ENTRY-011 SUPERSEDED, thêm ENTRY-013.
- `configs/strategy.yaml`: `entry.recreation: once_per_reference_and_leg` (giá trị cũ bị từ chối; `params_hash` đổi nên snapshot cũ không resume được).
- Code: `strategy/entry/sources.py` (`reference_key`). Test: `test_entry_013_*`.
- OPEN_QUESTIONS: Q-103, Q-104 đóng.
