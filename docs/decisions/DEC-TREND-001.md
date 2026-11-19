# DEC-TREND-001 — Quyết định của chủ dự án cho Trendline Engine (Context 05, Prompt #09)

- **Ngày:** 2026-11-17
- **Người quyết định:** chủ dự án. Agent trình bày 4 câu hỏi (mỗi câu có phương án và đề xuất) trước khi code Prompt #09; chủ dự án chọn trực tiếp trong phiên làm việc.
- **Trạng thái:** **LOCKED** (quyết định trực tiếp của chủ dự án). Sửa đổi theo STRATEGY_RULES §9.
- **Cùng lượt:** chủ dự án nhắn *"chấp nhận mặc định Q-101"* → D-014 (thiết kế Dow Engine, 5 điểm a–e của Q-101) được duyệt như đang hiện thực, gồm `dow.same_bar_order: updated_protection`.
- **Phạm vi:** làm rõ TREND-001, TREND-002, TREND-004 (V1.1, DEC-PACK) – không thay văn bản các rule đó. Không đổi Dow/Swing.
- **Giới hạn:** không tuyên bố lợi nhuận (GEN-05). Signal-only giữ nguyên (DEC-ARCH-002).

## 1. TREND-008 — "L2 > L1" / "H2 < H1"

**Câu hỏi:** TREND-001 viết "L2 > L1". Nhãn HL của Dow chỉ có khi L2 cao hơn L1 quá dung sai equal `max(2*tick_size, 0.02*ATR)` (DOW-11, SWING-019); trong dung sai là EL.

**Quyết định:** so theo **nhãn Dow**. Đường tăng chỉ dựng khi L2 được Dow gắn nhãn **HL**; đường giảm chỉ khi H2 được gắn nhãn **LH**. EL/EH/LL/HH/FIRST không làm anchor_2.

**Lý do:** nhất quán DOW-11 (Equal không phải HH/HL/LH/LL); loại các đường gần như nằm ngang; ít đường hơn (thận trọng).

## 2. TREND-009 — Dow chưa cùng chiều khi đường hình thành

**Câu hỏi:** đường đủ điều kiện (neo + Close phá) nhưng Dow cùng khung **không** ở chiều tương ứng (TRANSITION, UNDETERMINED hoặc chiều ngược).

**Quyết định:** đường được **ghi nhận** (có phiên bản, lưu vết) nhưng **không bao giờ ACTIVE**. Chỉ đường hình thành khi Dow đang cùng chiều mới ACTIVE. Đường đã vô hiệu do Dow (khi Dow rời chiều, TREND-004) không tự bật lại; phải chờ một đường mới.

**Lý do:** đúng chữ TREND-004 *"deactivate the line until a new eligible line emerges"*; thận trọng.

**Hệ quả đã biết (không phải lỗi):** khi Dow vừa từ UNDETERMINED/TRANSITION sang UP bằng chính cặp HH mới, đường dựng từ bộ ba ngay trước đó thường hình thành **trước** khi Dow xác nhận → bị ghi INACTIVE_DOW; đường dùng được đầu tiên là đường của bộ ba kế tiếp.

## 3. TREND-010 — Epsilon phá trendline

**Câu hỏi:** TREND-002 "closed candle beyond line by price-comparison epsilon".

**Quyết định:** so **strict theo độ chính xác giá chuẩn hóa theo tick**, giống DOW-17: hiệu `Close − giá trị đường` sau chuẩn hóa tick < 0 (đường tăng) / > 0 (đường giảm) là phá; bằng nhau (trong nhiễu float) **không** phá; **không** buffer ATR/tick.

## 4. TREND-011 — Dải dung sai chạm

**Câu hỏi:** dải dung sai "chạm" (TREND-002) đang PROPOSED trong TECHNICAL_SPEC §7 = nửa độ rộng `h` của ENTRY-003.

**Quyết định:** **chốt** dải chạm = `h = max(0.10*ATR14, 2*current_spread, 2*tick_size)` của ENTRY-003, đóng băng lúc tạo setup (ATR14 theo RISK-013). Vì `h` cần spread live, Trendline Engine chỉ cung cấp hàm đánh giá chạm nhận `h` làm tham số bắt buộc; Entry Engine (Context 06) tính `h`.

## 5. Ảnh hưởng

- STRATEGY_RULES §4.1: thêm TREND-008…TREND-011 (LOCKED).
- `configs/strategy.yaml` mục `trendline`: các khóa `anchor_relation: dow_label`, `dow_gating: matching_at_birth`, `line_break: strict_close_normalized_tick`, `touch_band: entry_half_width` – được kiểm tra khi load, giá trị khác bị từ chối.
- OPEN_QUESTIONS: đóng Q-101 (D-014 duyệt) và câu hỏi "L2 > L1" (ROADMAP Context 05); `touch_band` hết PROPOSED.
