# DEC-SIGNAL-001 — Signal Engine: định danh setup, lần chạm đầu, vòng đời, không gửi muộn, lưu trữ, giá leverage

- **Ngày:** 2026-11-20
- **Người quyết định:** chủ dự án, trong phiên Context 08 – Prompt #15, **trước khi code**. Agent trình 6 câu hỏi (mỗi câu có phương án và đề xuất) cho các câu mở đang chặn Context 08 (Q-004, Q-070, Q-071, Q-074, Q-075, Q-099); chủ dự án chọn phương án đề xuất cho cả 6.
- **Trạng thái:** **LOCKED** (quyết định trực tiếp của chủ dự án). Sửa đổi theo STRATEGY_RULES §9.
- **Giới hạn:** không tuyên bố lợi nhuận (GEN-05). Signal-only giữ nguyên (DEC-ARCH-002): không gửi Telegram ở Context 08, không đặt lệnh.

## 1. Q-004 — Lưu trữ → SIGNAL-005

**Phương án:** (A) file JSON snapshot (ghi nguyên tử) + nhật ký JSONL append-only; (B) SQLite một file; (C) chỉ giá trị serialize, việc ghi để sau.

**Quyết định:** (A). Không database, không server (ENG-05).

## 2. Q-071 — Khóa chống trùng → SIGNAL-001

**Phương án:** (A) mỗi vùng chạm (`zone_id` của lần chạm đầu: một ứng viên, hoặc vùng hợp lưu theo ENTRY-004); (B) mỗi chân cấu trúc (symbol + chiều + leg); (C) mỗi Protected pivot.

**Quyết định:** (A). `signal_id` = hash(symbol, timeframe, `zone_id`) – không phụ thuộc quote nào chạm, đồng hồ máy hay giá trị cục bộ của tiến trình.

## 3. Lần chạm đầu bị Risk loại → SIGNAL-002

**Phương án:** (A) lần chạm đầu tiêu thụ vùng bất kể kết quả; (B) cho xét lại khi lý do là tạm thời (spread/quote).

**Quyết định:** (A) – đúng chữ ENTRY-007/ENTRY-010 ("first touch") và `TouchLedger` hiện có. Ứng viên thuộc một vùng đã quyết định không bao giờ phát lại.

## 4. Q-070 + Q-075 — Vòng đời và tín hiệu lỡ → SIGNAL-003, SIGNAL-004

**Phương án:** (A) mỗi tín hiệu một sự kiện bất biến, không cập nhật/hủy; chạm phát hiện khi replay quá khứ (sau restart hoặc từ nến đã đóng) chỉ ghi nhận, không bao giờ gửi; (B) cho gửi muộn nếu còn hiệu lực.

**Quyết định:** (A) – nhất quán TREND-006 ("never retroactively issue past signals"), ENTRY-005, TG-09.

## 5. Q-074 — Tuổi tối đa của quote (không thành rule)

**Phương án:** giữ `null` (fail closed) / 5 / 15 / 60 giây.

**Quyết định:** **giữ `null`** – chưa chốt số. Hệ quả: mọi quote `FRESHNESS_UNKNOWN`, không tín hiệu nào "gửi được"; Signal Engine vẫn chạy và kiểm thử offline với ngưỡng giả lập ghi rõ trong test. Phải chốt trước paper run (Q-074 vẫn mở phần ngưỡng và nhịp chạy).

## 6. Q-099 — Giá Entry cho leverage → SIGNAL-006

**Phương án:** (A) giá vào bất lợi nhất `worst_entry` của RiskPlan + `sl_price` đã làm tròn; (B) giữa vùng; (C) quote lúc chạm.

**Quyết định:** (A).

## 7. Ảnh hưởng

- STRATEGY_RULES: thêm §8.1 SIGNAL-001…006 (LOCKED – chủ dự án).
- `configs/strategy.yaml`: mục `signal` (giá trị LOCKED kiểm tra khi load); ngưỡng tuổi quote vẫn là `quote.max_age_seconds: null` của `configs/market_data.yaml`; `configs/base.yaml` `paths.signals_dir: data/signals`.
- Code: `src/gold_forecast/signals/`. Test: `tests/test_signal_*.py`.
- OPEN_QUESTIONS: Q-004, Q-070, Q-071, Q-075, Q-099 đóng; Q-074 còn mở phần ngưỡng/nhịp chạy.
