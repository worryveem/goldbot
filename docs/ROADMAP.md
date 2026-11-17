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
| 02 | Market Data Engine | #03, #04 | **IN PROGRESS** – #03 triển khai, #04 kiểm thử/hardening + chạy MT5 thật xong về kỹ thuật (2026-11-17); chủ dự án chấp nhận **đủ làm nền cho Context 03** (offline), **chưa** đủ điều kiện live | Q-095 (xác nhận diễn giải D-012), Q-096 (Python 3.11 không có trên máy – ENG-01, hoặc chấp nhận 3.13); Q-097 (lịch sử chưa đồng bộ lúc terminal khởi động – chốt trước live, Context 08); ATR parity SWING-017 UNVERIFIED (không chặn Context 03 offline) |
| 03 | Swing Detection Engine | #05, #06 | **READY FOR OWNER ACCEPTANCE** – #05 triển khai, #06 review + sửa 3 lỗi + kiểm thử biên (2026-11-17). Đề xuất: **DONE về offline**, Context 04 được bắt đầu; **live alert/Telegram vẫn DISABLED** | Chủ dự án nghiệm thu + Q-098 (D-013); live blockers: SWING-017 ATR parity UNVERIFIED, Q-097 (Context 08), Q-074, Q-096 |
| 04 | Dow Structure Engine | #07, #08 | **READY FOR ACCEPTANCE (offline)** – #07 triển khai `strategy/dow/`; #08 kiểm toán 6 lớp, sửa 3 lỗi kỹ thuật fail closed (R1–R3) + tối ưu kiểm tra hợp đồng pivot, 539 test Dow, pipeline ReplayMarketDataSource → Swing → Dow, kiểm chứng toàn bộ dữ liệu thật (2026-11-17). Đề xuất **DONE về offline**; **live alert/Telegram vẫn DISABLED** | Chủ dự án nghiệm thu + Q-101 (D-014); live blockers: SWING-017 ATR parity UNVERIFIED, Q-097, Q-074, Q-096; Context 03 chờ nghiệm thu + Q-098 |
| 05 | Trendline Engine | #09, #10 | TODO – rule đã LOCKED (TREND-001…007); bắt đầu sau nghiệm thu Context 04 (bàn giao: AGENT_HANDOFF) | Câu hỏi nhỏ cho #09: TREND-001 "L2 > L1" so giá strict hay theo nhãn HL (dung sai DOW-11)? |
| 06 | Entry Zone Engine | #11, #12 | TODO – rule đã LOCKED (ENTRY-001…008) | Q-074 (nhịp quote) cho phần live |
| 07 | SL / TP / Risk Engine | #13, #14 | TODO – rule đã LOCKED (RISK-001…013, **LEV-001…004**) | Không (hàm leverage nhận giá làm tham số; Q-099/Q-100 không chặn) |
| 08 | Signal Engine | #15, #16 | BLOCKED | Q-004, Q-070, Q-071, Q-074, Q-075 (Q-076 đã chốt: TG-08); Q-099 (giá Entry cho leverage) |
| 09 | Telegram Notification | #17, #18 | BLOCKED | Q-072, Q-073, Q-077; Q-100 (hiển thị leverage, R:R) |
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
*Prompt #05:* hiện thực theo SWING-001…023 – [swing_engine.md](swing_engine.md). Prompt #06: review, golden/boundary test, determinism, chuẩn bị bàn giao Context 04.

### 04 – Dow Structure Engine (#07, #08)
Gán HH/HL/LH/LL, Protected HL/LH, trạng thái xu hướng theo DOW-01…06, DOW-11…22 (DOW-07…10 đã SUPERSEDED).
*Prompt #07:* hiện thực – [dow_engine.md](dow_engine.md). Prompt #08: review, edge-case test, sửa lỗi, nghiệm thu trước Context 05.

### 05 – Trendline Engine (#09, #10)
Trendline từ swing đã xác nhận, sự kiện chạm/phá (TL-01…TL-07).

### 06 – Entry Zone Engine (#11, #12)
Vùng Entry từ các nguồn ENT-04, kiểm tra nhất quán với Dow (ENT-06, ENT-08).

### 07 – SL / TP / Risk Engine (#13, #14)
SL, TP, R:R theo SL-xx / TP-xx; đánh giá theo giá bất lợi nhất trong vùng (TP-04).
*(DEC-LEV-001)* Thêm hàm thuần tính **đòn bẩy lý thuyết Binance Futures XAUUSDT** (LEV-002: `target_loss / (margin × |entry − SL| / entry)`, mặc định 5/5 USDT, LONG/SHORT) + test tính tay. Không phí/funding/trượt giá, không liquidation, không kết nối Binance.

### 08 – Signal Engine (#15, #16)
Ghép các tầng thành tín hiệu; vòng đời và chống trùng (TG-05); lưu trữ (Q-004).
*(DEC-LEV-001)* Gắn `FuturesLeverage` và R:R vào `TradeSignal` khi chốt tín hiệu, lưu vào Store; leverage không lọc tín hiệu.

### 09 – Telegram Notification (#17, #18)
Định dạng tin theo TG-02/TG-03, gửi qua Bot API, token trong `.env`, retry an toàn không gửi trùng.
*(DEC-LEV-001, TG-10)* Tin hiển thị thêm R:R và leverage cùng Entry, SL, TP; vẫn không có lý do/trạng thái chờ/timeframe (TG-03).

### 10 – Backtest & Validation (#19, #20)
Backtest tuần tự bằng chính engine live (ENG-33), **chỉ mô phỏng**, không lệnh thật (ARCH-007, ENG-57), đánh giá ngoài mẫu (GEN-05); có thể tái sử dụng ý tưởng fold/kiểm định từ `walk_forward/`.

### 11 – Paper Run & Deployment (#21, #22)
Chạy thật với Telegram (không đặt lệnh), giám sát, tài liệu vận hành. "Deployment" = triển khai **bot thông báo** trên máy có MT5 (đọc dữ liệu); không bao gồm bất kỳ chức năng giao dịch nào (DEC-ARCH-002, ARCH-005, ARCH-008).

## Lịch sử cập nhật

| Ngày | Prompt | Thay đổi |
|---|---|---|
| 2026-11-17 | #08 | Context 04 → READY FOR ACCEPTANCE (offline): review 6 lớp, không sai logic Dow so với rule LOCKED; sửa R1 (pivot vượt dữ liệu bị lọc im lặng), R2 (snapshot tự mâu thuẫn làm crash), R3 (JSON snapshot hỏng); +44 test (`test_dow_review.py`, `test_dow_pipeline.py`); live vẫn tắt. |
| 2026-11-17 | #07 | Context 04 → IMPLEMENTED – REVIEW PENDING: Dow Engine `strategy/dow/`, mục `dow` trong `configs/strategy.yaml`, 495 test mới, D-014 (PROPOSED), Q-101. Swing/Market Data không đổi. Live vẫn tắt. |
| 2026-11-17 | #00 | Khởi tạo roadmap. |
| 2026-11-17 | DEC-LEV-001 | Ghi nhận đòn bẩy Binance Futures XAUUSDT (LEV-001…004, TG-10): Context 07 hàm tính, 08 tích hợp Signal, 09 hiển thị Telegram. Chỉ tài liệu. Q-099, Q-100 mới. Context 03 không đổi. |
| 2026-11-17 | #06 | Context 03 → READY FOR OWNER ACCEPTANCE (offline): review, sửa R1 (`mode` bắt buộc), R2 (biên equal float), R3 (manifest gắn spec), 19 test review + tăng cường; live vẫn tắt. |
| 2026-11-17 | #05 | Context 03 → IN PROGRESS: Swing Engine `strategy/swing/` (ZigZag ATR 2 cấp, bootstrap, warm-up, manifest, snapshot, fail closed), `configs/strategy.yaml`, 84 test mới. Context 02 được chủ dự án cho phép làm nền (live chưa). Chờ #06. |
| 2026-11-17 | #04 | Context 02: kiểm thử, hardening, MT5 thật. |
| 2026-11-17 | #03 | Context 02 → IN PROGRESS: `market_data/` (MT5 read-only, nến đã đóng H1/H4, kiểm tra chất lượng, ATR SWING-016, quote, replay), sửa lưới H4, test tĩnh ENG-50/53/54. Chờ #04. |
| 2026-11-17 | #02 | Context 01 COMPLETED (chờ nghiệm thu); Context 02 READY; Context 03–07 TODO (không còn câu hỏi mở chặn); 08–10 còn câu hỏi mở. |
| 2026-11-17 | DEC-SWING-002 | SWING-OPEN-01…05 đã giải quyết; Context 03 còn chặn bởi SWING-OPEN-06, 07. |
| 2026-11-17 | DEC-PACK | Rule V1.1 Dow/Trendline/Entry/Risk LOCKED; cột chặn của Context 02–08 thu hẹp. |
| 2026-11-17 | DEC-ARCH-002 | Làm rõ Context 02 (test ENG-53/54), 10 (backtest chỉ mô phỏng), 11 (Deployment = bot thông báo). |
| 2026-11-17 | #01 | Context 01 → IN PROGRESS; Context 02–09 → BLOCKED (câu hỏi CRITICAL/IMPORTANT chưa trả lời); bổ sung câu hỏi mới vào cột chặn. Đặc tả: [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md). |
