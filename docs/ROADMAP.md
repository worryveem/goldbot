# ROADMAP – Gold Trading Signal Bot

12 context, 23 prompt (#00…#22). Context 00 có 1 prompt; Context 01–11 mỗi context có 2 prompt:
**A** = triển khai, **B** = kiểm thử, sửa lỗi, cập nhật handoff. Quyết định: [D-005](DECISIONS.md).

Trạng thái: `TODO` · `IN PROGRESS` · `BLOCKED` (chờ câu hỏi mở) · `DONE` (đã xác minh bằng test + chủ dự án nghiệm thu).

> Chuỗi "Prompt 1–8" trong lịch sử commit thuộc giai đoạn nghiên cứu dự báo (đã kết thúc) và
> khác chuỗi #00–#22 này.

| Context | Tên | Prompt | Trạng thái | Câu hỏi phải trả lời trước khi xong |
|---|---|---|---|---|
| 00 | Project Initialization & Governance | #00 | IN PROGRESS – chờ chủ dự án duyệt tài liệu | Q-001 |
| 01 | Repository Audit & Specification | #01, #02 | COMPLETED (#01, #02) – chờ chủ dự án nghiệm thu | Q-001, Q-003, Q-007 còn mở (quản trị, không chặn) |
| 02 | Market Data Engine | #03, #04 | **IN PROGRESS** – #03 triển khai xong (2026-11-17), chờ #04 kiểm thử/bàn giao | Q-095 (xác nhận diễn giải D-012), Q-096 (Python 3.11 không có trên máy – ENG-01); test `mt5_live` chưa chạy |
| 03 | Swing Detection Engine | #05, #06 | TODO – rule đã LOCKED (SWING-001…023) | Không câu hỏi mở; live alert cần chạy parity ATR (SWING-017) |
| 04 | Dow Structure Engine | #07, #08 | TODO – rule đã LOCKED (DOW-01…06, 11…22) | Phụ thuộc Context 03; thứ tự pivot/Close cùng nến ở tầng Dow là PROPOSED (TECHNICAL_SPEC §6.2) |
| 05 | Trendline Engine | #09, #10 | TODO – rule đã LOCKED (TREND-001…007) | Không |
| 06 | Entry Zone Engine | #11, #12 | TODO – rule đã LOCKED (ENTRY-001…008) | Q-074 (nhịp quote) cho phần live |
| 07 | SL / TP / Risk Engine | #13, #14 | TODO – rule đã LOCKED (RISK-001…013) | Không |
| 08 | Signal Engine | #15, #16 | BLOCKED | Q-004, Q-070, Q-071, Q-074, Q-075 (Q-076 đã chốt: TG-08) |
| 09 | Telegram Notification | #17, #18 | BLOCKED | Q-072, Q-073, Q-077 |
| 10 | Backtest & Validation | #19, #20 | TODO | Q-080 |
| 11 | Paper Run & Deployment | #21, #22 | TODO | Q-005, Q-081 |

## Mô tả từng context

### 00 – Project Initialization & Governance (#00)
Tạo AGENTS.md, bộ tài liệu `docs/` quản trị, phân loại LOCKED/PROPOSED/UNRESOLVED, quy trình thay đổi luật và bàn giao. Không viết code chiến lược.

### 01 – Repository Audit & Specification (#01, #02)
Kiểm toán chi tiết code hiện có (cái gì tái sử dụng, cái gì đóng băng), xác nhận D-007, thu thập câu trả lời cho các câu hỏi mở chặn Context 02–04 và viết đặc tả kỹ thuật (giao diện dữ liệu giữa các tầng, schema đối tượng swing/structure/signal). Không viết engine.

### 02 – Market Data Engine (#03, #04)
Nến H1/H4 đã đóng, UTC, đã kiểm tra chất lượng (trùng, sai thứ tự, thiếu, chưa đóng) cho phân tích tuần tự và live. Tái sử dụng `data/*` hiện có. Test tĩnh quét toàn repo cấm hàm lệnh MT5 và EA/script giao dịch (ENG-50, ENG-53, ENG-54).

### 03 – Swing Detection Engine (#05, #06)
Swing có `confirmed_at`, bất biến, không look-ahead (SWG-01…SWG-05). Test cắt dữ liệu (ENG-31).

### 04 – Dow Structure Engine (#07, #08)
Gán HH/HL/LH/LL, Protected HL/LH, trạng thái xu hướng theo DOW-01…DOW-10.

### 05 – Trendline Engine (#09, #10)
Trendline từ swing đã xác nhận, sự kiện chạm/phá (TL-01…TL-07).

### 06 – Entry Zone Engine (#11, #12)
Vùng Entry từ các nguồn ENT-04, kiểm tra nhất quán với Dow (ENT-06, ENT-08).

### 07 – SL / TP / Risk Engine (#13, #14)
SL, TP, R:R theo SL-xx / TP-xx; đánh giá theo giá bất lợi nhất trong vùng (TP-04).

### 08 – Signal Engine (#15, #16)
Ghép các tầng thành tín hiệu; vòng đời và chống trùng (TG-05); lưu trữ (Q-004).

### 09 – Telegram Notification (#17, #18)
Định dạng tin theo TG-02/TG-03, gửi qua Bot API, token trong `.env`, retry an toàn không gửi trùng.

### 10 – Backtest & Validation (#19, #20)
Backtest tuần tự bằng chính engine live (ENG-33), **chỉ mô phỏng**, không lệnh thật (ARCH-007, ENG-57), đánh giá ngoài mẫu (GEN-05); có thể tái sử dụng ý tưởng fold/kiểm định từ `walk_forward/`.

### 11 – Paper Run & Deployment (#21, #22)
Chạy thật với Telegram (không đặt lệnh), giám sát, tài liệu vận hành. "Deployment" = triển khai **bot thông báo** trên máy có MT5 (đọc dữ liệu); không bao gồm bất kỳ chức năng giao dịch nào (DEC-ARCH-002, ARCH-005, ARCH-008).

## Lịch sử cập nhật

| Ngày | Prompt | Thay đổi |
|---|---|---|
| 2026-11-17 | #00 | Khởi tạo roadmap. |
| 2026-11-17 | #03 | Context 02 → IN PROGRESS: `market_data/` (MT5 read-only, nến đã đóng H1/H4, kiểm tra chất lượng, ATR SWING-016, quote, replay), sửa lưới H4, test tĩnh ENG-50/53/54. Chờ #04. |
| 2026-11-17 | #02 | Context 01 COMPLETED (chờ nghiệm thu); Context 02 READY; Context 03–07 TODO (không còn câu hỏi mở chặn); 08–10 còn câu hỏi mở. |
| 2026-11-17 | DEC-SWING-002 | SWING-OPEN-01…05 đã giải quyết; Context 03 còn chặn bởi SWING-OPEN-06, 07. |
| 2026-11-17 | DEC-PACK | Rule V1.1 Dow/Trendline/Entry/Risk LOCKED; cột chặn của Context 02–08 thu hẹp. |
| 2026-11-17 | DEC-ARCH-002 | Làm rõ Context 02 (test ENG-53/54), 10 (backtest chỉ mô phỏng), 11 (Deployment = bot thông báo). |
| 2026-11-17 | #01 | Context 01 → IN PROGRESS; Context 02–09 → BLOCKED (câu hỏi CRITICAL/IMPORTANT chưa trả lời); bổ sung câu hỏi mới vào cột chặn. Đặc tả: [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md). |
