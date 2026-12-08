# DECISIONS – Nhật ký quyết định

Nhật ký các quyết định chiến lược (S) và kỹ thuật (T). Chỉ **thêm** mục mới; không xóa mục cũ.
Khi một quyết định bị thay thế, đổi trạng thái thành `SUPERSEDED by D-xxx`.

Trạng thái: `LOCKED` (chủ dự án đã xác nhận) · `PROPOSED` (chờ phê duyệt) · `SUPERSEDED` · `REJECTED`.

Mẫu một mục mới:

```text
## D-xxx – <tiêu đề>
- Ngày: YYYY-MM-DD · Loại: S|T · Trạng thái: PROPOSED
- Rule ID ảnh hưởng: ...
- Nội dung: ...
- Lý do: ...
- Ảnh hưởng: code / test / backtest / tài liệu ...
- Thay đổi so với trước: ...
- Phê duyệt: (chủ dự án, ngày) – để trống khi PROPOSED
```

---

## D-000 – Phạm vi giai đoạn nghiên cứu dự báo (lịch sử)
- Ngày: 2026-11-12 → 2026-11-16 · Loại: S · Trạng thái: **SUPERSEDED by D-001**
- Nội dung: Dự án là nghiên cứu dự báo giá đóng cửa XAUUSD H1 tại T+1H/T+4H (Naive, XGBoost, LSTM, GRU) với dashboard Streamlit. `CLAUDE.md` ghi "no trading signals, BUY/SELL logic or order placement"; `docs/architecture.md` mục 4 ghi bot Dow Theory/Trendline và tín hiệu BUY/SELL nằm ngoài phạm vi.
- Ghi chú: Toàn bộ code giai đoạn này vẫn còn trong repository và các bất biến dữ liệu của nó tiếp tục áp dụng (D-006).

## D-001 – Chuyển hướng sang Gold Trading Signal Bot (Dow + Trendline + Telegram)
- Ngày: 2026-11-17 · Loại: S · Trạng thái: **LOCKED** (Prompt #00 của chủ dự án)
- Rule ID: GEN-01, GEN-04, TG-01…TG-06
- Nội dung: Xây dựng hệ thống phân tích giá theo Dow Theory và Trendline, tạo tín hiệu và thông báo qua Telegram; không tự động đặt lệnh.
- Lý do: Định hướng mới của chủ dự án sau khi hướng dự báo ML không cho ưu thế ổn định (D-002).
- Ảnh hưởng: Bộ luật V1 trong [STRATEGY_RULES.md](STRATEGY_RULES.md); roadmap 12 context ([ROADMAP.md](ROADMAP.md)).
- **Xung đột đã ghi nhận** (không âm thầm chọn): giới hạn phạm vi cũ trong `CLAUDE.md` ("no trading signals, BUY/SELL logic") và `docs/architecture.md` mục 4 mâu thuẫn với quyết định này. Prompt #00 đã cập nhật hai chỗ đó để trỏ tới D-001, giữ nguyên lệnh cấm đặt lệnh. Chủ dự án cần xác nhận cách xử lý → **Q-001**.
- Thay đổi so với trước: thay thế D-000. Giữ nguyên: không đặt lệnh tới broker.

## D-002 – ML không là điều kiện tín hiệu; không mở rộng hướng dự báo trong MVP
- Ngày: 2026-11-17 · Loại: S · Trạng thái: **LOCKED**
- Rule ID: GEN-03
- Nội dung: Không dùng mô hình ML làm điều kiện bắt buộc để tạo tín hiệu. Không tiếp tục mở rộng hướng dự báo return bằng XGBoost/GRU trong MVP.
- Bằng chứng trong repository:
  - Lần chạy 2026-11-13: Naive được chọn cho cả hai horizon; XGBoost dự báo return kém hơn nhẹ (`artifacts/metrics/xgboost/test_evaluation_record.json`).
  - GRU được chọn trên validation (+0.06% / +0.26% so với Naive, không có ý nghĩa thống kê), trên test kém Naive ~0.01% (`artifacts/metrics/deep_learning/test_evaluation_record.json`).
  - Walk-forward `wf_v1` (14 fold, 2026-11-16): **FAIL** cho `gru_4h` – thắng 3/14 fold (ngưỡng ≥ 70%), DM p ≈ 1.0 (ngưỡng < 0.05), pooled MAE −0.69% (`artifacts/walk_forward/experiments/wf_v1/decision.json`).
- Ảnh hưởng: Code ML giữ nguyên, không xóa; không phát triển thêm. Số phận code ML và dashboard: Q-003.

## D-003 – Phạm vi thị trường MVP
- Ngày: 2026-11-17 · Loại: S · Trạng thái: **LOCKED**
- Rule ID: GEN-02, GEN-06
- Nội dung: XAUUSD, dữ liệu H1/H4; thiết kế mở rộng được sang mã khác. Vai trò từng timeframe chưa chốt (Q-002).

## D-004 – Cơ chế quản trị luật
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **LOCKED** (Prompt #00)
- Nội dung: [STRATEGY_RULES.md](STRATEGY_RULES.md) là nguồn chính thức; ba trạng thái LOCKED/PROPOSED/UNRESOLVED; chỉ chủ dự án chuyển sang LOCKED; quy trình thay đổi tại STRATEGY_RULES mục 9; [AGENTS.md](../AGENTS.md) là entry point bắt buộc của mọi Agent; tài liệu nằm trong Git.

## D-005 – Quản trị context và roadmap
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **LOCKED** (Prompt #00)
- Nội dung: 12 context (00–11); Context 00 có 1 prompt, Context 01–11 mỗi context 2 prompt (triển khai; kiểm thử + sửa + handoff) – tổng 23 prompt (#00…#22). Mỗi context bắt đầu bằng quy trình đọc tài liệu trong AGENTS.md và kết thúc bằng cập nhật [AGENT_HANDOFF.md](AGENT_HANDOFF.md) + [TEST_REPORT.md](TEST_REPORT.md).
- Ghi chú: Chuỗi "Prompt 1–8" trong lịch sử commit thuộc giai đoạn nghiên cứu và **khác** chuỗi #00–#22 này.

## D-006 – Kế thừa bất biến dữ liệu thời gian của giai đoạn nghiên cứu
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **LOCKED** (đã áp dụng từ các stage trước, nay ghi lại tường minh)
- Nội dung: UTC tz-aware; chuyển giờ server → UTC qua `BrokerClock`; bỏ nến chưa đóng; không forward-fill qua giờ nghỉ; gap chỉ phân loại; không sửa giá; cửa sổ đếm theo số nến. Xem [ENGINEERING_RULES.md](ENGINEERING_RULES.md) ENG-20…ENG-26.

## D-007 – Tái sử dụng hạ tầng Market Data hiện có
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **PROPOSED** (xác nhận ở Context 01 – Repository Audit)
- Nội dung: Market Data Engine dựa trên `gold_forecast.config`, `utils/logger`, `data/mt5_client` (`MT5Client`, `BrokerClock`), `data/quality`, `data/storage`, `data/collect`, `data/cleaning` (đã hỗ trợ timeframe `H4`). Module mới đặt trong subpackage của `gold_forecast` hay package riêng: Q-008.
- Lý do: Đã được kiểm thử (553 test pass ngày 2026-11-17) và đã giải quyết timezone, gap, nến chưa đóng, merge incremental.

## D-008 – Giữ tên `docs/architecture.md` (chữ thường)
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **PROPOSED**
- Nội dung: Prompt #00 yêu cầu `docs/ARCHITECTURE.md`, nhưng repository đã có `docs/architecture.md`. Trên Windows (`core.ignorecase = true`) hai tên là **cùng một file**, và `tests/test_project_structure.py` yêu cầu `docs/architecture.md`. Vì vậy file hiện có được giữ tên và mở rộng (mục 4–7) thay vì tạo file mới. Đổi tên: Q-006.

## D-009 – Giữ nguyên hệ rule ID hiện có
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **PROPOSED** (Prompt #01) – *một phần bị thay bởi DEC-SWING-001*: nhóm Swing V1.0 dùng ID `SWING-001…SWING-014` do chủ dự án phê duyệt; `SWG-01…SWG-04` giữ nguyên, `SWG-05` → SUPERSEDED. Phần còn lại của D-009 vẫn PROPOSED.
- Nội dung: Prompt #01 gợi ý nhóm `DOW-/SWING-/TREND-/ENTRY-/RISK-/SIGNAL-/TELEGRAM-xxx` *làm ví dụ*. Giữ nguyên ID của STRATEGY_RULES (`GEN, SWG, DOW, TL, ENT, SL, TP, TG`) vì STRATEGY_RULES §0 quy định ID cố định, không tái sử dụng; bảng ánh xạ ở [RULE_TRACEABILITY.md](RULE_TRACEABILITY.md) §0.1. Yêu cầu kiến trúc của chủ dự án dùng nhóm mới `ARC-xx`.
- Ảnh hưởng: tài liệu, docstring (ENG-16), tên test (ENG-61).

## D-010 – Đưa yêu cầu kiến trúc Prompt #01 (ARC-01…ARC-07) vào ENGINEERING_RULES
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **PROPOSED** (Prompt #01)
- Nội dung: BUY/SELL đối xứng (về cấu trúc dữ liệu, **không** về quy tắc chiến lược), H1/H4, nhiều symbol, backtest = live, không look-ahead, không repaint tín hiệu đã phát, module không chứa logic của module khác. Danh sách: [RULE_TRACEABILITY.md](RULE_TRACEABILITY.md) §3.
- Lý do: chủ dự án nêu trong Prompt #01 §VI; hiện chỉ một phần trùng ENG-10/13/30–33.
- Ảnh hưởng: ENGINEERING_RULES (thêm ENG mới sau khi duyệt), test kiến trúc.

## D-011 – Đặc tả kỹ thuật, hợp đồng dữ liệu và kiến trúc module của Signal Bot
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **PROPOSED** (Prompt #01, duyệt ở Prompt #02)
- Nội dung: [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md), [DATA_CONTRACTS.md](DATA_CONTRACTS.md), [architecture.md](architecture.md) mục 6. Gồm: pipeline phân tích thuần theo (symbol, timeframe) + Signal Engine/Store có trạng thái; tập `TrendState` có trạng thái riêng `UP_STRUCTURE_VIOLATED` (DOW-05); đối tượng mang thời điểm sẵn có; `configs/strategy.yaml` với khóa UNRESOLVED = `null`.
- Kết quả audit cho D-007 ([REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md)): tái sử dụng `config`, `logger`, `mt5_client`, `quality`, `storage`, `collect` là khả thi (đã kiểm thử cho H1); `cleaning` **không** dùng được cho H4 khi chưa sửa kiểm tra lưới (Q-009). D-007 vẫn PROPOSED tới khi chủ dự án duyệt.
- Không chứa threshold chiến lược nào; mọi điểm chưa chốt trỏ tới OPEN_QUESTIONS.

## DEC-SWING-001 – Swing Detection V1.0 (ZigZag ATR(14), 2 cấp độc lập)
- Ngày: 2026-11-17 · Loại: S · Trạng thái: **APPROVED – LOCKED PRINCIPLES** (chủ dự án, qua hội thoại); sẵn sàng triển khai: **PARTIAL**
- Bản ghi đầy đủ: [docs/decisions/DEC-SWING-001.md](decisions/DEC-SWING-001.md)
- Tóm tắt: `DEC-SWING-001 | 2026-11-17 | APPROVED | Swing ZigZag ATR(14), 2 cấp độc lập | xem docs/decisions/DEC-SWING-001.md`
- Rule ID: thêm SWING-001…SWING-014 (LOCKED, [STRATEGY_RULES.md](STRATEGY_RULES.md) mục 2.1); SWG-05 → SUPERSEDED. SWG-01…SWG-04 giữ nguyên.
- Câu hỏi đóng: Q-010, Q-012, Q-013, Q-014, Q-016, Q-018 (CLOSED/LOCKED); Q-011, Q-015 (CLOSED về nguyên tắc, chi tiết còn mở ở SWING-OPEN-04 / SWING-OPEN-03).
- Còn mở (không được tự chọn): SWING-OPEN-01…05 ([OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) mục B).
- Ảnh hưởng: Swing Engine (Context 03) – vẫn **chưa** triển khai; Market Data cần `tick_size` (SWING-009) và ATR tương thích MT5 `iATR` (SWING-002) – `features/indicators.atr` hiện dùng Wilder RMA trên True Range "gap-aware" nên **không** được coi là tương đương khi chưa kiểm chứng parity (SWING-OPEN-02).
- Thay đổi so với trước: D-009 bị thay một phần (xem D-009).

## DEC-ARCH-002 – Signal-only architecture
- Ngày: 2026-11-17 · Loại: S/T · Trạng thái: **APPROVED / LOCKED** (chủ dự án, qua hội thoại)
- Bản ghi đầy đủ (nguyên văn): [docs/decisions/DEC-ARCH-002.md](decisions/DEC-ARCH-002.md)
- Tóm tắt: `DEC-ARCH-002 | 2026-11-17 | APPROVED | Chỉ phân tích + thông báo Telegram; MT5 read-only; không EA/script giao dịch; không order_send hay chức năng lệnh; backtest chỉ mô phỏng | xem docs/decisions/DEC-ARCH-002.md`
- Rule ID: thêm ARCH-001…ARCH-008 (LOCKED, [STRATEGY_RULES.md](STRATEGY_RULES.md) mục 1.1) và ENG-53…ENG-57 (LOCKED, [ENGINEERING_RULES.md](ENGINEERING_RULES.md) mục 6). Củng cố, không thay thế: GEN-04, TG-01, TG-06, ENG-50, ENG-51.
- Kiểm tra tài liệu: không tài liệu nào yêu cầu triển khai tự động đặt lệnh. Đã làm rõ các cách diễn đạt dễ hiểu nhầm ("khớp lệnh" trong backtest = mô phỏng; "Deployment"/"vận hành" ở Context 11 = vận hành bot thông báo).
- Hiện trạng code (bằng chứng, chưa phải xác minh đầy đủ): các hàm MT5 đang được gọi chỉ gồm `initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`, `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range` – đều không phải hàm lệnh. Test quét toàn repo (ENG-50) vẫn chưa có.
- Câu hỏi phát sinh: Q-091 (có được dùng chỉ báo/script MQL5 **chỉ đọc** để xuất giá trị `iATR` phục vụ kiểm tra parity SWING-OPEN-02 không).
- Ảnh hưởng: không sửa source code trong lần cập nhật này.

## DEC-PACK-DOW-TREND-RISK-2026-11-17 – Quyết định Vòng 2 (Dow), 3 (Trendline/Entry), 4 (SL/TP/Risk) – V1.1
- Ngày: 2026-11-17 · Loại: S · Trạng thái: **APPROVED BY DELEGATION for V1.1** (theo văn bản gói quyết định: *subject to code/backtest validation; no profitability claim*). Chủ dự án gửi gói này trong hội thoại.
- Bản ghi đầy đủ (nguyên văn): [docs/decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md)
- Rule mới (LOCKED, [STRATEGY_RULES.md](STRATEGY_RULES.md)): DOW-11…DOW-22 (3.1), TREND-001…TREND-006 (4.1), ENTRY-001…ENTRY-008 (5.1), RISK-001…RISK-010 (7.1), TG-08, TG-09 (8).
- SUPERSEDED: GEN-06, DOW-07…DOW-10, TL-07, ENT-07, ENT-09, SL-01…SL-03 (PROPOSED), SL-05, TP-05. TG-07 thu hẹp (còn định dạng số). Rule LOCKED cũ (DOW-01…06, TL-01…06, ENT-01…06/08, SL-04, TP-01…04/06, TG-01…06) **giữ nguyên văn**.
- Quyết định kỹ thuật kèm theo (§5): nến H4 tải trực tiếp từ broker H4 → **đóng Q-009** (thỏa ENG-25); không đưa nến đang hình thành (`copy_rates_from_pos(..., 0, ...)`) vào engine dựa trên Close; ATR tương thích MT5 tự hiện thực trên OHLC đã đóng và kiểm chứng (không có `mt5.iATR()` trong gói Python); tích hợp MT5 thật ghi UNVERIFIED khi chưa chạy.
- Câu hỏi đóng / đóng một phần: xem [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) mục "Đã đóng".
- **Xung đột / điểm cần chủ dự án xem lại** (đã ghi, không âm thầm chọn):
  1. *"MT5 market timestamps are UTC"* (§5) **mâu thuẫn** với bằng chứng đã kiểm chứng trong repository: broker MetaQuotes-Demo trả giờ **server** (Europe/Athens, UTC+2/+3; xác minh 2026-11-13, `configs/base.yaml`), và ENG-20 / D-006 (LOCKED) yêu cầu chuyển đổi qua `BrokerClock`. Câu này **không** được áp dụng; ENG-20 giữ nguyên → **Q-092**.
  2. TREND-001 / TREND-005 ghi "previously approved V1" / "V1 filter preserved" nhưng repository không có bằng chứng phê duyệt trước (TL-07 từng UNRESOLVED). Bộ lọc trendline bắt buộc (TREND-005: không có trendline hợp lệ → không tín hiệu) cần xác nhận không mâu thuẫn ENT-05 ("không bắt buộc mọi điều kiện Entry đồng thời") và TL-02 ("trendline là công cụ hỗ trợ") → **Q-093**. Rule vẫn được ghi LOCKED theo gói quyết định (chỉ thị mới nhất thắng đề xuất cũ).
  3. RISK-005 ("meaningful" obstacle) và RISK-006 (công thức mở rộng TP tới 4R) chưa đủ định lượng để code → **Q-094**.
  4. Tên nguồn Entry thứ ba: `HL_LH_RETEST` (gói, mới hơn) thay `HL_SUPPORT_RETEST` (Prompt #01).
  5. ENTRY-007 (cảnh báo khi giá **live** chạm vùng) đổi mô hình chạy: cần theo dõi Bid/Ask giữa các lần đóng nến, không chỉ chạy khi nến đóng → kiến trúc cập nhật ([architecture.md](architecture.md) §6.8); nhịp kiểm tra giá vẫn mở (Q-074).
  6. DOW-20 chỉ giải quyết một phần SWING-OPEN-01 (mốc lịch sử, lưu metadata, không reseed); quy tắc tạo pivot đầu tiên vẫn mở.
- Ảnh hưởng: chỉ tài liệu; không sửa source code.

## DEC-SWING-002 – Resolve Swing Implementation Gaps (SWING-OPEN-01…05)
- Ngày: 2026-11-17 · Loại: S · Trạng thái: **LOCKED** (quyết định bổ sung của chủ dự án cho Swing V1)
- Bản ghi đầy đủ (nguyên văn): [docs/decisions/DEC-SWING-002.md](decisions/DEC-SWING-002.md)
- Rule mới: SWING-015 (khởi tạo, warm-up 250 nến thực, manifest), SWING-016 (ATR = SMA của 14 TR, không Wilder), SWING-017 (parity ≥ 500 giá trị, ngưỡng `max(1e-8, 1e-6 × median ATR)`, UNVERIFIED → không live alert), SWING-018 (state machine BOOTSTRAP → SEEK_HIGH/SEEK_LOW → CONFIRM → SWITCH), SWING-019 (equal: ATR tại pivot mới hơn, bằng tuyệt đối giữ lần đầu), SWING-020 (dữ liệu lỗi, fail closed) – [STRATEGY_RULES.md](STRATEGY_RULES.md) mục 2.2.
- Mục mở: SWING-OPEN-02…05 **RESOLVED**; SWING-OPEN-01 **RESOLVED** về quy tắc, điều kiện bootstrap chính xác chưa nêu → SWING-OPEN-06; SWING-OPEN-05 **RESOLVED** về quy tắc, cách xử lý gap "unclassified" (ngày lễ / thiếu lịch sử) chưa nêu → SWING-OPEN-07. Cổng parity ATR vẫn còn hiệu lực về mặt thực thi (ATR PARITY UNVERIFIED cho tới khi chạy kiểm thử SWING-017).
- Q-091…Q-094: Q-091 **PARTIALLY RESOLVED** (phương pháp + tiêu chí parity đã có; quyền dùng script MQL5 chỉ đọc để lấy giá trị tham chiếu vẫn chưa được trả lời); Q-092, Q-093, Q-094 **UNRESOLVED** (nội dung khác các quyết định này).
- Ảnh hưởng: tài liệu; không sửa source code. Kiến trúc signal-only giữ nguyên (DEC-ARCH-002).

## DEC-AGENT-001 – Quyết định theo ủy quyền: Q-091…Q-094, SWING-OPEN-06/07, Q-008, Q-090
- Ngày: 2026-11-17 · Loại: S/T · Trạng thái: **APPROVED BY DELEGATION**. Chủ dự án ủy quyền nguyên văn: *"các câu hỏi còn lại bạn tự quyết định . chúng ta sang promt 2 để chốt"*. Agent quyết định và ghi lại.
- Bản ghi đầy đủ (lý do, điều kiện): [docs/decisions/DEC-AGENT-001.md](decisions/DEC-AGENT-001.md)
- Rule mới (LOCKED by delegation, [STRATEGY_RULES.md](STRATEGY_RULES.md)): SWING-021 (bootstrap), SWING-022 (warm-up sau mốc, không tín hiệu trong warm-up), SWING-023 (gap unclassified), TREND-007 (Close > H1 / Close < L1 strict), RISK-011 (obstacle "meaningful"), RISK-012 (công thức mở rộng TP), RISK-013 (ATR14 cho Entry/Risk = SWING-016, đóng băng lúc tạo setup; spread live lúc chạm).
- Kỹ thuật ([ENGINEERING_RULES.md](ENGINEERING_RULES.md)):
  - ENG-20 bổ sung: thời gian tick cũng là giờ server (Q-092);
  - ENG-54 cho phép script MQL5 **chỉ đọc** để xuất `iATR` với điều kiện (Q-091);
  - ENG-10 ghi vị trí package (Q-008);
  - ENG-01 giữ 3.11 (Q-090).
- Đóng: Q-091, Q-092, Q-093, Q-094, SWING-OPEN-06, SWING-OPEN-07, Q-008, Q-090.
- **Không** quyết định ở đây (vẫn mở, không chặn Context 02): Q-001, Q-003, Q-004, Q-005, Q-006, Q-007, Q-073, Q-075, Q-077, Q-081 và phần còn lại của Q-026, Q-028, Q-070, Q-071, Q-072, Q-074, Q-080. Các decision D-007…D-011 vẫn PROPOSED. Context 02 tái sử dụng hạ tầng dữ liệu theo ENG-02.
- Ảnh hưởng: chỉ tài liệu; không sửa source code.

## D-012 – Thiết kế kỹ thuật Market Data Engine (Context 02, Prompt #03)
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **LOCKED** (chủ dự án chấp nhận 2026-12-03, Q-095 – DEC-OPS-001); điểm 7 nay: `quote.max_age_seconds = 15`
- Rule ID ảnh hưởng: ENG-02, ENG-10…ENG-15, ENG-20…ENG-25, ENG-50, ENG-53, ENG-54, SWING-016, SWING-017, SWING-020, SWING-023, DOW-20, RISK-008. Không rule chiến lược nào bị sửa.
- Nội dung (chi tiết: [market_data.md](market_data.md)):
  1. Package `src/gold_forecast/market_data/` (ENG-10) bọc `data/*` hiện có; interface `MarketDataSource` với hai nguồn: `MT5MarketDataSource` (read-only) và `ReplayMarketDataSource` (chỉ trả nến đã đóng tại `now` mô phỏng). Cấu hình mới `configs/market_data.yaml`.
  2. **ATR (SWING-016) đặt ở Market Data** (`market_data/atr.py`) theo yêu cầu Prompt #03, thay vì Context 03 như AGENT_HANDOFF dự kiến. Công thức đúng SWING-016 (SMA của 14 TR, TR đầu tiên không xác định giống `ATR.mq5`), mỗi cửa sổ tính độc lập. Prompt #03 đề xuất Wilder smoothing "nếu đặc tả chưa chọn" – đặc tả **đã chọn** SMA (SWING-016 LOCKED) nên Wilder bị từ chối khi load config. Parity MT5 vẫn UNVERIFIED (SWING-017).
  3. Kiểm lưới nến theo **giờ server** (`quality.misaligned_to_bar_grid`, tham số `grid_clock` của `validate_ohlcv`, `clock` của `cleaning.row_violations`, `CleaningSettings.broker_clock`) → sửa lỗi đã biết: `cleaning` loại toàn bộ nến H4 của broker. Với H1 và offset nguyên giờ, kết quả không đổi.
  4. Phân loại gap theo **toàn bộ khoảng** giữa giờ đóng nến trước và giờ mở nến sau (từng giờ phải thuộc lịch nghỉ) – đúng cho cả H4; với H1 trùng cách cũ.
  5. **Diễn giải SWING-023 "dữ liệu không cập nhật" khi live**: đếm số giờ thị trường mở (theo lịch broker) bị phủ bởi các nến *đáng lẽ đã đóng* nhưng thiếu, từ giờ đóng nến cuối tới giờ mở nến đang hình thành; `> quality.max_unexpected_gap_hours` → `STALE`, fail closed. Lý do: đọc theo chữ "không có nến đóng mới quá 3 h" sẽ luôn báo cũ với H4 (chu kỳ 4 h). Hệ quả: một nến H4 thiếu trọn 4 giờ mở → `STALE`; ngày lễ → `STALE`.
  6. Retry có giới hạn: `connection.max_attempts` (3) và `retry_delay_seconds` (2 s); lỗi IPC `-10001…-10005` = mất kết nối → đánh dấu ngắt, kết nối lại trong giới hạn. Không có timeout theo lệnh cho các hàm đọc đồng bộ của MetaTrader5 (chỉ `initialize(timeout)`).
  7. `quote.max_age_seconds = null` (Q-074 chưa chốt) → quote `FRESHNESS_UNKNOWN`, không hợp lệ (ENG-15). Không chọn ngưỡng thay chủ dự án.
  8. Tên trường: `Candle.open_time` (alias `timestamp_utc` theo Prompt #03), `Candle.spread_points` (= cột `spread` của DataFrame, đơn vị point) để tách khỏi `MarketQuote.spread` (giá). DATA_CONTRACTS §1 cho phép đổi tên khi giữ ngữ nghĩa.
  9. `AnalysisManifest`: chỉ mô hình + lưu/đọc, `save_manifest` từ chối ghi đè (DOW-20); chọn mốc và replay thuộc Context 03+.
  10. Test tĩnh toàn repo `tests/test_trading_safety.py` (AST, cả notebook; allowlist ENG-53 cho các wrapper MT5; file MQL chỉ được ở `tools/mql5/`, không lệnh giao dịch).
- Lý do: hoàn thành Context 02 theo TECHNICAL_SPEC §4 mà không thêm quy tắc giao dịch; các điểm 2, 5 là diễn giải cần chủ dự án xác nhận.
- Ảnh hưởng: code (`market_data/`, `data/mt5_client.py`, `data/quality.py`, `data/cleaning.py`, `data/collect.py`, `config.py`), test, tài liệu. Pipeline nghiên cứu H1 không đổi hành vi (toàn bộ test cũ pass).
- Phê duyệt: (chủ dự án) – để trống khi PROPOSED

## D-013 – Thiết kế kỹ thuật Swing Engine (Context 03, Prompt #05)
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **PROPOSED** (chờ chủ dự án duyệt ở Prompt #06 / nghiệm thu Context 03; câu hỏi xác nhận: Q-098)
- Rule ID ảnh hưởng: SWG-01…04, SWING-001…023, DOW-20, ENG-10…16, ENG-30…33. **Không** rule chiến lược nào bị sửa; giá trị LOCKED (k 1.5/3.0, ATR 14 SMA, epsilon 2 tick / 0.02 ATR) được kiểm tra khi load, không được chọn lại.
- Nội dung (chi tiết: [swing_engine.md](swing_engine.md)):
  1. Package `src/gold_forecast/strategy/swing/` (ENG-10, DEC-AGENT-001 Q-008); cấu hình `configs/strategy.yaml` mục `swing` (TECHNICAL_SPEC §13) – giá trị khác LOCKED bị từ chối; chỉ `warmup_bars` cấu hình được (SWING-015).
  2. **Outside bar trong SEEK_HIGH/SEEK_LOW**: nến tạo/cập nhật cực trị không bao giờ xác nhận (SWING-018), nên không có trường hợp cần suy đoán thứ tự High/Low; hoãn tường minh chỉ xảy ra ở BOOTSTRAP khi cả hai phía cùng đạt (SWING-021). Đây là diễn giải PROPOSED đã ghi ở TECHNICAL_SPEC §5.2, nay được hiện thực. Nến chứa sự kiện bị hoãn được ghi log (`CONFIRMATION_DEFERRED`).
  3. **ATR chỉ tính trên nến từ mốc** `analysis_start_utc` (nến trước mốc bị bỏ qua) → bootstrap bắt đầu ở nến thứ 15 sau mốc. Lý do: kết quả chỉ phụ thuộc dữ liệu đã neo trong manifest (DOW-20, SWING-015).
  4. **Tạm dừng khi ATR không dùng được** (SWING-020) = bỏ qua trọn nến ở mọi cấp (không cập nhật ứng viên, không xác nhận), gắn `paused`, kết quả `PAUSED` (không đủ điều kiện tín hiệu).
  5. **Manifest**: `data_snapshot_id` = hash của **khối warm-up** (`warmup_bars` nến đầu tiên từ mốc, không đổi khi mốc cố định); `algorithm_versions` phải chứa `swing`, `swing_params`, `atr`, `swing_snapshot_scope`; mọi sai khác (kể cả `warmup_bars` của config ≠ manifest) → `BLOCKED`. Mốc do người vận hành chọn (`provision_swing_manifest`), không tự suy ra.
  6. **Snapshot** (`SwingSnapshot`, JSON chính xác): trạng thái từng cấp, toàn bộ pivot, log sự kiện, **hash chain** trên mọi nến đã xử lý. Resume chỉ khi danh tính khớp và chain khớp; lịch sử đã xử lý bị thay đổi → `BLOCKED` (`history_changed_since_snapshot`), **không** tự replay lại (tránh repaint pivot đã phát – SWING-008). Replay lại từ mốc là thao tác tường minh (chạy không snapshot).
  7. **Chế độ `LIVE` (tạm thời cho Q-097)**: gap `unclassified` nằm trong phần dữ liệu mới (sau checkpoint) có số giờ thị trường mở bị thiếu > `quality.max_unexpected_gap_hours` → `BLOCKED` (`unverified_unclassified_gap`). Đo theo giờ thị trường mở (cùng thước đo với D-012 (a)), nên thứ Sáu đóng sớm ≤ 3 giờ không bị chặn, còn một nến H4 thiếu giữa phiên (4 giờ) hay ngày lễ thì bị chặn. Chế độ `HISTORICAL` giữ đúng SWING-023 (chấp nhận + ghi report).
  8. Pivot có cờ `crosses_long_unclassified_gap` (gap `unclassified` với `gap_hours > max_unexpected_gap_hours` – cùng tiêu chí `long_unclassified_gap` của Market Data – nằm giữa nến pivot và nến xác nhận); chỉ là thông tin cho Entry (SWING-023), không đổi hành vi swing.
  9. Equal (SWING-009/019): `|Δ| <= epsilon` (bao gồm biên) → `EQUAL`; `compare_pivots` chỉ trả `ABOVE/BELOW/EQUAL`, nhãn HH/HL/LH/LL/EH/EL thuộc Dow (DOW-11).
  10. Kết quả `BLOCKED` không xuất pivot nào và không đổi snapshot. Pivot trong warm-up được giữ, gắn `in_warmup`; trạng thái `WARMING_UP` tới khi đủ `warmup_bars` nến (SWING-022).
  11. Tên trường: `kind` (alias `type`), `confirmed_time` (alias `confirmed_at`), `pivot_bar_index` / `confirmation_bar_index` (đếm nến thực từ mốc) thay cho `pivot_bar_id` / `confirmation_bar_id` dạng chuỗi của DATA_CONTRACTS §2; `swing_id` theo khóa tự nhiên của DATA_CONTRACTS §2. `detected_at` của DATA_CONTRACTS không lưu (ứng viên không phải swing).
  12. *Bổ sung Prompt #06 (review, 2026-11-17):* `mode` (`HISTORICAL`/`LIVE`) **bắt buộc**, không còn mặc định `HISTORICAL` (một runtime quên khai báo sẽ chấp nhận gap live chưa xác minh – trái fail closed, Q-097).
  13. *Bổ sung Prompt #06:* manifest ghi thêm `algorithm_versions["symbol_spec"] = SymbolSpecification.spec_hash`; spec khác (tick size, point, digits, nguồn giá, broker) → `BLOCKED` (`manifest_symbol_spec_mismatch`), kể cả khi chạy không snapshot.
  14. *Bổ sung Prompt #06:* phân loại equal so sánh chênh lệch giá ở **độ chính xác giá chuẩn hóa** (cách nói của DOW-17): chênh lệch là số nguyên tick tới sai số float (`1e-6` tick) được thay bằng `n * tick_size`; nếu không thì giữ nguyên. Sửa lỗi `100.2 − 100.0 = 0.20000000000000284 > 0.2`. Không làm tròn giá lưu trữ, không thêm ngưỡng chiến lược.
- Lý do: hiện thực đúng văn bản LOCKED, fail closed ở mọi điểm không xác minh được, tái lập giống hệt giữa batch / replay / live.
- Ảnh hưởng: code (`strategy/swing/`, `config.py`), `configs/strategy.yaml`, test (`tests/test_swing_*.py`, `tests/swing_fixtures.py`), tài liệu. Market Data không đổi.
- Phê duyệt: (chủ dự án) – để trống khi PROPOSED

## DEC-LEV-001 – Binance Futures leverage XAUUSDT (tính và hiển thị đòn bẩy lý thuyết)
- Ngày: 2026-11-17 · Loại: S · Trạng thái: **APPROVED / LOCKED** (yêu cầu trực tiếp của chủ dự án, gửi sau Context 03 – Prompt #06)
- Bản ghi đầy đủ (nguyên văn yêu cầu + ghi chú đối chiếu): [docs/decisions/DEC-LEV-001.md](decisions/DEC-LEV-001.md)
- Rule mới ([STRATEGY_RULES.md](STRATEGY_RULES.md)): LEV-001…LEV-004 (mục 7.2), TG-10 (mục 8). Công thức `leverage = target_loss_usdt / (margin_usdt × abs(entry − SL) / entry)`, mặc định margin 5 USDT, lỗ mục tiêu 5 USDT; LONG/SHORT; chỉ lý thuyết, không gồm phí/funding/trượt giá, không liquidation.
- **Xung đột đã ghi nhận** (không âm thầm chọn): mẫu tin Telegram LOCKED (DEC-PACK §4, STRATEGY_RULES §8, DATA_CONTRACTS §9.1 "không có trường nào khác") nay có thêm Leverage và R:R. Xử lý theo quyết định mới hơn của chủ dự án → TG-10; văn bản TG-02/TG-03 giữ nguyên, mẫu gốc giữ để lưu vết.
- Signal-only giữ nguyên (DEC-ARCH-002): không API Binance, không API key, không kênh chuyển lệnh, không giao dịch trên Binance/MT5. Leverage không phải điều kiện lọc tín hiệu.
- Câu hỏi mở: Q-099 (giá Entry dùng trong công thức, phía giá, chênh lệch giá MT5 XAUUSD và Binance XAUUSDT), Q-100 (làm tròn/giới hạn hiển thị leverage, định dạng R:R).
- Triển khai: Context 07 (hàm), 08 (Signal Engine), 09 (Telegram). Lúc ghi nhận: chỉ tài liệu, không sửa code; Swing Engine (Context 03) không bị ảnh hưởng.

## D-014 – Thiết kế kỹ thuật Dow Structure Engine (Context 04, Prompt #07)
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **LOCKED** – chủ dự án chấp nhận mặc định Q-101 (2026-11-17, trước Prompt #09: *"chấp nhận mặc định Q-101"*), gồm `dow.same_bar_order: updated_protection` và các điểm a–e
- Rule ID ảnh hưởng: DOW-01…06, DOW-11…22, SWING-012, SWING-013, SWING-022, ENG-10…16, ENG-30…33. **Không** rule chiến lược nào bị sửa; giá trị LOCKED (`pivot_level` STRUCTURAL, Close strict, không đệm ATR, equal theo Swing, mốc 1/3–1/2–2/3) được kiểm tra khi load.
- Nội dung (chi tiết: [dow_engine.md](dow_engine.md)):
  1. Package `src/gold_forecast/strategy/dow/` (ENG-10): `models.py` (TrendState, DowStatus, LabeledSwing, ProtectedSwing, StructureEvent, Impulse, SecondaryReaction, MarketStructure), `classifier.py` (nhãn DOW-11, so Close strict DOW-17), `fsm.py` (hàm quyết định thuần `decide_on_pivot` / `decide_on_close` + `DowMachine`), `reaction.py`, `engine.py` (`DowEngine.update`, `analyze_dow`, `DowRunResult.structure_at`), `snapshot.py`, `settings.py`; config `configs/strategy.yaml` mục `dow`. Đầu vào: `CandleSeries` + `SwingRunResult` của **cùng** chuỗi; Swing không bị sửa.
  2. **Thứ tự cùng nến** (TECHNICAL_SPEC §6.2 ghi PROPOSED, cần chủ dự án xác nhận): khóa cấu hình bắt buộc `dow.same_bar_order`, không mặc định trong code (ENG-15). `updated_protection` (cấu hình hiện tại): pivot trước, rồi so Close với mốc **sau** pivot – nhất quán ma trận sẵn có DATA_CONTRACTS §10 (mốc `designated_at = T` dùng được tại `T`) và thận trọng hơn (ít tín hiệu hơn). `prior_protection`: so Close với mốc lúc nến mở, rồi pivot – tương đương đề xuất đầu tiên của TECHNICAL_SPEC §6.2 (khi Close phá mốc cũ, pivot cùng nến được xử lý **sau** điểm phá nên không cập nhật mốc đã bị phá). Trên 3 000 nến thật H1/H4 hai cách cho cùng lịch sử.
  3. **HH (LL) không có HL (LH) ngay trước** trong UP (DOWN) – DOW-12/13 không nói rõ: **giữ** mốc hiện tại (không cập nhật vì không có HL để đề cử), ghi `PROTECTED_*_RETAINED`. Không tạo đường chuyển trạng thái mới. Thận trọng: mốc cũ cao hơn đáy mới (UP), phá sớm hơn. Xảy ra thật (H1 thật: 5 lần).
  4. **"Post-break"** (DOW-14, DOW-15, DOW-21): **cả hai** pivot của cặp (HL và HH / LH và LL) phải được xác nhận trên nến **sau** nến phá (`confirmation_bar_index > break_bar_index`); pivot xác nhận trên chính nến phá không tính là "subsequent". Cặp đi theo thứ tự (HL rồi HH) vì mốc phải "dẫn tới" HH mới (DOW-12).
  5. **UNDETERMINED → UP/DOWN** (DOW-16): HH xác nhận có HL ngay trước (hoặc LL có LH ngay trước) – "cặp rõ ràng" = nhãn đúng HH/HL (không EH/EL/FIRST) và mốc xác lập được ngay khi xác nhận.
  6. **Trạng thái dữ liệu tách khỏi trạng thái xu hướng**: `DowStatus` (READY/WARMING_UP/PAUSED/BLOCKED) phản chiếu Swing; `BLOCKED` → trend `UNDETERMINED`, không cấu trúc. Nến có ATR không dùng được (Swing `PAUSED`) vẫn được kiểm tra Close phá mốc (Close là dữ liệu hợp lệ; bỏ qua sẽ ít thận trọng hơn); kết quả `PAUSED` không đủ điều kiện tín hiệu.
  7. **Kiểm tra đầu vào (fail closed)**: Swing phải xử lý đúng các nến của `series` (chống pivot cũ và pivot từ chuỗi dài hơn – look-ahead); pivot phải đúng hợp đồng (STRUCTURAL, xen kẽ, một pivot mỗi nến, giờ và giá khớp High/Low thật của nến, `params_hash` = cấu hình Swing).
  8. **Checkpoint** `DowSnapshot`: danh tính (symbol, timeframe, mốc, hash tham số Dow/Swing, tick size), hash chain (cùng hàm `chain_hash` của Swing), trạng thái FSM, nhãn, bản ghi Protected, sự kiện; resume kiểm tra nến và **nội dung** pivot đã dùng (`swing_id` chỉ khóa theo `pivot_time` nên không đủ – lỗi tìm ra khi viết test, đã sửa trước bàn giao). Không gắn khóa `dow` vào `AnalysisManifest.algorithm_versions` (tránh đổi interface Context 03); danh tính Dow nằm trong snapshot và `config_hash`.
  9. **Secondary reaction**: chỉ mô tả (DOW-04, DOW-19); impulse = cặp Structural xác nhận gần nhất theo hướng (UP: LOW→HIGH cuối cùng; DOWN: HIGH→LOW); đo trên nến sau nến pivot cuối impulse; nhãn theo 3 mốc LOCKED, biên đúng mốc thuộc dải sâu hơn trừ 2/3 (dải 1/3–2/3 gồm hai biên). Không tham gia máy trạng thái.
  10. Tên trường: theo DATA_CONTRACTS §3–4; thêm `ordinal`, `bar_index`, `evidence_swing_ids`, `trigger_event_id`, `reason_codes` trên `StructureEvent`; sự kiện audit `PROMOTION_DEFERRED`, `PROTECTED_*_RETAINED`, `WICK_PIERCE_PROTECTED`, `CLOSE_EQUAL_PROTECTED` (không đổi trạng thái). `EH`/`EL` = Equal High/Low.
  11. *Bổ sung Prompt #08 (review, 2026-11-17):* (a) mọi pivot Structural của kết quả Swing đều được kiểm tra hợp đồng – pivot xác nhận sau nến cuối đã xử lý là dữ liệu hỏng → `BLOCKED` `swing_contract_violation` (trước đó bị lọc bỏ im lặng); (b) snapshot có danh tính + hash chain hợp lệ nhưng nội dung tự mâu thuẫn (trạng thái ≠ log sự kiện, thiếu/thừa mốc ACTIVE, tham chiếu swing lạ, sự kiện vượt nến cuối) → `BLOCKED` `snapshot_inconsistent` (trước đó crash `AssertionError`/`ValueError`); (c) `DowSnapshot.from_dict` với nội dung hỏng → `DowSnapshotError`. Đây là sửa lỗi kỹ thuật fail closed, không đổi hành vi trên dữ liệu hợp lệ.
- Lý do: hiện thực đúng văn bản LOCKED; ở mọi điểm văn bản không quyết định, chọn cách thận trọng/fail closed và để chủ dự án đổi được bằng cấu hình (điểm 2) mà không viết lại module.
- Ảnh hưởng: code (`strategy/dow/`), `configs/strategy.yaml`, test (`tests/test_dow_*.py`, `tests/dow_fixtures.py`, `test_project_structure.py`), tài liệu. Swing/Market Data không đổi.
- Phê duyệt: chủ dự án, 2026-11-17 (chấp nhận mặc định Q-101 – ghi trong [DEC-TREND-001](decisions/DEC-TREND-001.md)). `same_bar_order` vẫn là khóa cấu hình bắt buộc (ENG-15); đổi giá trị = thay đổi quyết định theo STRATEGY_RULES §9.

## DEC-TREND-001 – Trendline: anchor_2 theo nhãn, Dow gating, epsilon phá, dải chạm (+ duyệt Q-101)
- Ngày: 2026-11-17 · Loại: S · Trạng thái: **LOCKED** (quyết định trực tiếp của chủ dự án, trước Prompt #09)
- Bản ghi đầy đủ: [docs/decisions/DEC-TREND-001.md](decisions/DEC-TREND-001.md)
- Rule mới: TREND-008 (L2 phải là HL, H2 phải là LH theo nhãn Dow), TREND-009 (đường chỉ ACTIVE nếu Dow cùng chiều lúc hình thành; không tự bật lại), TREND-010 (phá = Close strict theo độ chính xác tick, không buffer), TREND-011 (dải chạm = `h` của ENTRY-003).
- Cùng lượt: chủ dự án chấp nhận mặc định Q-101 → D-014 LOCKED.
- Ảnh hưởng: `strategy/trendline/`, mục `trendline` của `configs/strategy.yaml` (giá trị kiểm tra khi load), test `tests/test_trendline_*.py`.

## D-015 – Thiết kế kỹ thuật Trendline Engine (Context 05, Prompt #09)
- Ngày: 2026-11-17 · Loại: T · Trạng thái: **LOCKED** – chủ dự án chấp nhận mặc định Q-102 (Prompt #10, 2026-11-17)
- Rule ID ảnh hưởng: TL-01…06, TREND-001…011, DOW-22, SWING-012/013, ENG-10…16, ENG-30…33. **Không** rule chiến lược nào bị sửa; mọi giá trị trong mục `trendline` là LOCKED và được kiểm tra khi load.
- Nội dung (chi tiết: [trendline_engine.md](trendline_engine.md)):
  1. Package `src/gold_forecast/strategy/trendline/` (ENG-10): `models.py`, `settings.py`, `geometry.py` (hàm thuần: giá trị đường, phía, phá, chạm), `machine.py` (`TrendlineMachine` từng nến), `engine.py` (`TrendlineEngine.update`, `analyze_trendlines`, `TrendlineRunResult.state_at`), `snapshot.py`, `filters.py` (`trend_filter` TREND-005, `timeframe_context` H1/H4). Đầu vào: `CandleSeries` + `SwingRunResult` + `DowRunResult` của **cùng** chuỗi; Swing/Dow không bị sửa.
  2. **Bộ neo** = 3 pivot Structural đã xác nhận **liên tiếp** (L1→H1→L2 / H1→L1→H2), lấy từ `DowRunResult.labeled_swings`; ứng viên mở tại nến xác nhận anchor_2. Không ràng buộc nhãn của anchor_1/pivot giữa (rule không yêu cầu).
  3. **Cửa sổ Close phá** (TREND-001/007 không nói): nến phá phải **sau nến pivot anchor_2** và **không muộn hơn nến xác nhận pivot Structural kế tiếp**; nếu pivot kế tiếp xác nhận trước khi có Close phá → ứng viên `EXPIRED` (cấu trúc đã quay đầu). Lấy nến phá **đầu tiên**; `available_at = max(xác nhận anchor_2, close_time nến phá)` (DATA_CONTRACTS §5).
  4. **Thứ tự trong một nến**: (1) ứng viên đang chờ – kiểm tra Close phá; (2) pivot xác nhận – hết hạn ứng viên còn chờ, mở ứng viên mới (TREND-008), quét ngược tìm Close phá; (3) đường ACTIVE – kiểm tra phá (TREND-010); (4) đường ACTIVE – Dow rời chiều → `INACTIVE_DOW`; (5) đường mới sinh – ACTIVE nếu Dow cùng chiều (TREND-009), thay đường ACTIVE cùng chiều (`SUPERSEDED`), rồi kiểm tra phá ngay trên nến sinh.
  5. **Thay đường** (TREND-004 "may replace"): đường hợp lệ mới nhất luôn thay đường ACTIVE cùng chiều.
  6. Close **trước** `available_at` không được so với đường (đường chưa tồn tại – TREND-006); một đường có thể sinh và bị phá trên cùng một nến.
  7. Trạng thái Dow dùng = trạng thái **sau** nến, đọc từ sự kiện đổi trạng thái của Dow (không tính lại – TL-02). Trạng thái dữ liệu (READY/WARMING_UP/PAUSED/BLOCKED) tách khỏi trạng thái đường; chỉ READY được dùng cho bộ lọc.
  8. **Hợp đồng dữ liệu**: giữ 4 trạng thái `ACTIVE/BROKEN/INACTIVE_DOW/SUPERSEDED`; thêm `TrendlineCandidate` (kiểu riêng, không bao giờ là đường), `AnchorTriple`, trường `pivot_mid_*`, `break_close`, `available_bar_index`, `born_active`, `dow_state_at_birth`, `status_bar_index`, `status_reason`, `break_line_value`, `break_trigger_close`. Sự kiện ở **log của lần chạy** (`TrendlineEvent`) với các loại vòng đời (`CANDIDATE_OPENED/EXPIRED`, `ANCHOR_REJECTED`, `LINE_AVAILABLE`, `LINE_BREAK`, `LINE_INACTIVE_DOW`, `LINE_SUPERSEDED`) thay cho `Trendline.events`; `TOUCH` **không** do engine ghi (cần spread live – TREND-011), Context 06 dùng `assess_touch`. `version` đếm mọi đường của một chiều, kể cả đường sinh ra INACTIVE. `trendline_id` = hash(symbol, timeframe, direction, 3 swing id) và trùng id ứng viên.
  9. **TREND-005** (`trend_filter`, chỉ H1): READY + Dow cùng chiều + có đường ACTIVE + Close nến H1 đã đóng gần nhất **strict** đúng phía; Close bằng đường → không qua (không phá, không qua lọc). `assess_touch`: râu/quote vào dải `[line−h, line+h]` từ phía đúng hoặc xuyên qua dải, **và** Close nến đã đóng strict đúng phía.
  10. **H1/H4** (`timeframe_context`): H4 qua `DowRunResult.structure_at(T)` (chỉ nến H4 đã đóng); H4 chưa quan sát tới `T` (trễ), BLOCKED hoặc chưa READY → `UNAVAILABLE`, không đoán. Căn chỉnh H1/H4 chỉ **báo cáo** (`ALIGNED/MISALIGNED/UNAVAILABLE`); áp ENTRY-006 là việc của Context 06.
  11. **Kiểm tra đầu vào fail closed**: Swing/Dow BLOCKED, khác danh tính/mốc/tick, số nến khác chuỗi, nhãn Dow không khớp pivot Structural của Swing, hash chain của Dow ≠ chuỗi → `BLOCKED`, không đường nào.
  12. **Checkpoint** `TrendlineSnapshot`: danh tính (gồm hash tham số trendline/Dow/Swing, tick), hash chain (hàm `chain_hash` của Swing), nội dung nhãn swing và id sự kiện đổi trạng thái Dow đã dùng, mọi đường/ứng viên/sự kiện; resume kiểm tra cả ba (nến, swing, Dow) → khác thì `BLOCKED`; snapshot tự mâu thuẫn → `snapshot_inconsistent`; file hỏng → `TrendlineSnapshotError`.
- Lý do: hiện thực đúng văn bản LOCKED; điểm văn bản không quyết định → chọn cách thận trọng/fail closed, mỗi điểm có test.
- Ảnh hưởng: code `strategy/trendline/`, `configs/strategy.yaml` (mục `trendline`), test (`tests/test_trendline_*.py`, `tests/trendline_fixtures.py`, `test_project_structure.py`), tài liệu. Swing/Dow/Market Data không đổi.
  13. *Bổ sung Prompt #10 (review, 2026-11-17):* (a) hàm hình học công khai từ chối giá NaN/inf bằng `ValueError` rõ ràng (R1); (b) resume kiểm tra neo của mọi ứng viên/đường so với swing đã dùng (3 pivot liên tiếp, giá, nến, nhãn anchor_2, nến xác nhận, id deterministic, đường = ứng viên) và Close phá / Close gây phá / `available_at` so với nến thật → sai thì `snapshot_inconsistent` (R2); (c) model từ chối giá không hữu hạn nên snapshot JSON chứa NaN/inf → `TrendlineSnapshotError` (R3). Sửa lỗi kỹ thuật fail closed, không đổi hành vi trên dữ liệu hợp lệ.
- Phê duyệt: chủ dự án, 2026-11-17 (chấp nhận mặc định Q-102, Prompt #10).

## DEC-ENTRY-001 – Entry: spread của `h`, định nghĩa chạm, không tạo lại, HL/LH gần nhất + leg = impulse
- Ngày: 2026-11-18 · Loại: S · Trạng thái: **LOCKED** (quyết định trực tiếp của chủ dự án, trước Prompt #11)
- Bản ghi đầy đủ: [docs/decisions/DEC-ENTRY-001.md](decisions/DEC-ENTRY-001.md)
- Rule mới: ENTRY-009 (`current_spread` của `h` = spread nến H1 đã đóng lúc tạo), ENTRY-010 (chạm = quote phía thực thi nằm trong vùng, gồm biên; gap qua vùng không tính; quote đầu tiên đã trong vùng = chạm đầu), ENTRY-011 (một ứng viên mỗi tham chiếu cấu trúc, không bao giờ tạo lại), ENTRY-012 (retest = HL/LH Structural gần nhất; leg = `latest_impulse` của Dow; chỉ giao vùng giữa nguồn khác nhau cùng leg).
- Ảnh hưởng: `strategy/entry/`, mục `entry` của `configs/strategy.yaml` (giá trị kiểm tra khi load), test `tests/test_entry_*.py`.
- Hệ quả cần xem lại: Q-104 (ứng viên trendline/retest không quay lại sau impulse mới).

## D-016 – Thiết kế kỹ thuật Entry Zone Engine (Context 06, Prompt #11)
- Ngày: 2026-11-18 · Loại: T · Trạng thái: **LOCKED** – chủ dự án chấp nhận mặc định Q-103 (Prompt #12, 2026-11-19, [DEC-ENTRY-002](decisions/DEC-ENTRY-002.md))
- Rule ID ảnh hưởng: ENT-01…06, ENT-08, ENTRY-001…012, TREND-005, TREND-011, RISK-013, SWING-022, SWING-023, DOW-14/15/21, ENG-10…16, ENG-30…33. **Không** rule chiến lược nào bị sửa; mọi giá trị trong mục `entry` là LOCKED và được kiểm tra khi load.
- Nội dung (chi tiết: [entry_engine.md](entry_engine.md)):
  1. Package `src/gold_forecast/strategy/entry/` (ENG-10): `models.py`, `settings.py`, `zones.py` (hình học thuần), `eligibility.py` (điều kiện tạo + lý do hủy), `sources.py` (3 nguồn), `machine.py` (`EntryMachine.step` – một đường code cho replay và live), `engine.py` (`analyze_entries`, `EntryRunResult.state_at`), `touch.py` (quan sát, hợp lưu, `evaluate_touch`, `TouchLedger`, replay theo nến). Đầu vào: `CandleSeries` H1 + `SwingRunResult`/`DowRunResult`/`TrendlineRunResult` H1 của **cùng** chuỗi + `DowRunResult` H4 (chuỗi H4 của broker) + `SymbolSpecification`. Không gọi MT5, không tính lại Swing/Dow/Trendline.
  2. **Điều kiện tạo** ở nến H1 đóng `T`: dữ liệu H1 READY; Dow H1 UP → BUY / DOWN → SELL; `timeframe_context(...).alignment(side) == ALIGNED` (H4 READY, chỉ nến H4 đã đóng); TREND-005 qua; có leg = `latest_impulse` cùng chiều; ATR14 của nến dùng được; spread nến hợp lệ. Thiếu điều kiện nào → không ứng viên + mã lý do trong `bar_records`.
  3. **Hủy** (ENTRY-005) kiểm tra ở mỗi nến H1 đóng sau nến tạo: (a) MISALIGNED → `h1_h4_alignment_lost`; H4 UNAVAILABLE (trễ/BLOCKED/chưa READY) hoặc H1 không READY → `h1_h4_alignment_unverifiable` (fail closed, và theo ENTRY-011 không tạo lại); (b) sự kiện phá Protected của Dow trên nến đó → `protected_structure_broken`; (c) TREND-005 không qua **hoặc** đường dùng lúc tạo không còn là đường ACTIVE (bị phá / bị thay / INACTIVE) → `trendline_filter_invalid` – áp cho **mọi** nguồn (bộ lọc bắt buộc); (d) `latest_impulse` khác leg lúc tạo → `structural_leg_replaced`; (e) chỉ `HL_LH_RETEST`: có HL/LH mới hơn → `retest_pivot_replaced`. Ghi **mọi** lý do áp dụng. Không lý do hủy và đủ 12 nến → `EXPIRED`; hủy và hết hạn cùng nến → `CANCELLED`.
  4. **Gap dài** (SWING-023): gap `unclassified` có `is_long` (theo `GapRecord` của Swing) kết thúc ở giờ mở nến `i` → mọi ứng viên đang hoạt động bị hủy `data_gap` với `ended_at` = giờ mở nến `i` (gap đã biết lúc đó), trước mọi kiểm tra khác của nến `i`.
  5. "Theoretical SL/TP reached before entry" (ENTRY-005) cần Risk Engine → **chưa** đánh giá ở Context 06; mọi `TouchEvent` mang `requires_risk_validation=True`, `alert_eligible=False`.
  6. **Hợp lưu** (ENTRY-004) tính trên các vùng ở nến đang hình thành sau trạng thái (vùng trendline di chuyển): trong cùng (chiều, leg), mọi tập ứng viên thuộc **nguồn khác nhau** có giao chung không rỗng; giữ các tập **tối đa**; vùng = giao; giao một điểm (biên chạm nhau) vẫn tính là chồng lấn; thành viên của hợp lưu không được chạm riêng; một lần chạm tiêu thụ mọi thành viên; trong cùng một quan sát, vùng có thành viên đã bị tiêu thụ bị bỏ qua. `zone_id` hợp lưu = hash các id thành viên đã sắp xếp. Ba vùng con của `CORRECTION_ZONE` (cùng nguồn) không bao giờ giao với nhau.
  7. **Chạm**: đánh giá với trạng thái của nến H1 đã đóng gần nhất; quan sát không được cũ hơn trạng thái; vùng phải là vùng của nến đang hình thành. Quote chỉ dùng khi `QuoteStatus.VALID` (Q-074: `FRESHNESS_UNKNOWN` → `NOT_EVALUATED`). Quy đổi Ask/Bid chỉ khi nến có cơ sở giá `bid` (DOW-18); `last`/`unknown` → `NOT_EVALUATED`. Mô hình nến (chỉ replay): nến `j` so với ứng viên biết ở nến `j−1` và còn hoạt động lúc mở nến `j`; spread nến là spread đồng thời; `intrabar_order_unknown=True`.
  8. **Định danh / chống trùng**: `touch_event_id` = hash(symbol, timeframe, zone_id, FIRST_TOUCH) – không phụ thuộc quote nào chạm; `TouchLedger` (giá trị bất biến, `to_dict`/`from_dict`) từ chối chạm lần hai của cùng vùng hoặc của ứng viên đã tiêu thụ. Không hứa exactly-once qua restart khi chưa có lưu trữ bền (Q-004, Context 08).
  9. Trạng thái ứng viên chỉ gồm `ACTIVE/CANCELLED/EXPIRED` (vòng đời theo nến đóng); việc "đã chạm" do tầng chạm theo dõi. `expires_at` không biết trước (giờ nến tương lai không được bịa) → lưu `expiry_bar_index`; `ended_at` khi hết hạn. `price_position` (Close nến tạo so với vùng) chỉ để kiểm toán, không là điều kiện.
  10. Cấu trúc Dow H1 tại mỗi nến đọc bằng `DowRunResult.structure_at`, gọi lại chỉ ở nến có pivot xác nhận / sự kiện Dow (giá trị dùng tới không đổi giữa các nến đó; có test so với gọi trực tiếp từng nến).
  11. Hiệu năng: mỗi nến gọi `timeframe_context` (`TrendlineRunResult.state_at` O(số đường)) – ~1,5 ms/nến trên 3 000 nến thật; backtest dài cần tối ưu ở Context 10 (không sửa Context 05 trong Prompt #11).
- Lý do: hiện thực đúng văn bản LOCKED; điểm văn bản không quyết định → chọn cách thận trọng/fail closed, mỗi điểm có test.
- Ảnh hưởng: code `strategy/entry/`, `configs/strategy.yaml` (mục `entry`), test (`tests/test_entry_*.py`, `tests/entry_fixtures.py`, `test_project_structure.py`), tài liệu. Market Data/Swing/Dow/Trendline không đổi.
  12. *Bổ sung Prompt #12 (review, 2026-11-19):* (a) R1 – kiểm tra đầu vào so **hash chain** của nến H1 (từ mốc) với `snapshot.chain` của Dow và Trendline, không chỉ số nến → `dow_series_mismatch` / `trendlines_series_mismatch`; (b) R2 – quan sát nến đóng có `observed_at` = giờ **đóng** nến (lúc biết), `window_start`/`window_end` = khoảng của nến; `TouchEvent` thêm `window_start`, `window_end`, `price_basis`; không ghi lùi thời điểm chạm; (c) R3 – quan sát khai báo dùng được nhưng giá không hữu hạn/≤ 0, spread âm, khoảng đảo ngược, Ask < Bid → chuyển `usable=False` (`observation_invalid_prices`), không crash; (d) R4 – `LegRef` từ chối leg ngược chiều/độ dài 0/thứ tự pivot sai, `leg_from` trả None (không ứng viên); (e) G1 – `EntryEngine.update` (incremental, giữ máy giữa các lần gọi) + `EntrySnapshot` JSON (identity gồm hash tham số Entry/Dow/Swing/Trendline/Dow H4, tick, point, cơ sở giá; hash chain nến; ứng viên, sự kiện, bản ghi từng nến; đường trendline phân giải lại từ Trendline run); lịch sử đổi → `history_changed_since_snapshot`, snapshot tự mâu thuẫn → `snapshot_inconsistent`, JSON hỏng/NaN → `EntrySnapshotError`; `analyze_entries` = `EntryEngine` không snapshot (một đường code). Dữ liệu đến muộn (ví dụ H4 trễ) không viết lại quyết định đã đưa ra.
- Phê duyệt: chủ dự án, 2026-11-19 (chấp nhận mặc định Q-103 – DEC-ENTRY-002).

## DEC-ENTRY-002 – Nghiệm thu D-016 (Q-103) và khóa trendline/retest theo leg (Q-104 → ENTRY-013)
- Ngày: 2026-11-19 · Loại: S · Trạng thái: **LOCKED** (quyết định trực tiếp của chủ dự án, Prompt #12)
- Bản ghi đầy đủ: [docs/decisions/DEC-ENTRY-002.md](decisions/DEC-ENTRY-002.md)
- Nội dung: D-016 LOCKED (7 điểm a–g); ENTRY-011 SUPERSEDED by ENTRY-013 – khóa `HL_LH_RETEST` = pivot + leg, `TRENDLINE_INTERACTION` = trendline id + version + leg; `CORRECTION_ZONE` không đổi.
- Ảnh hưởng: `strategy/entry/sources.py`, `configs/strategy.yaml` (`recreation: once_per_reference_and_leg`), test `test_entry_013_*`, OPEN_QUESTIONS (Q-103, Q-104 đóng).

## DEC-RISK-001 – Risk Engine: phí, pivot SL, làm tròn, SL/TP chạm trước khi vào, hợp lưu, hàm leverage
- Ngày: 2026-11-19 · Loại: S · Trạng thái: **LOCKED** (quyết định trực tiếp của chủ dự án, trước khi code Prompt #13)
- Bản ghi đầy đủ: [docs/decisions/DEC-RISK-001.md](decisions/DEC-RISK-001.md)
- Rule mới: RISK-014 (phí null → cost model incomplete → loại; phí = tỷ lệ của giá mỗi phía), RISK-015 (pivot SL = HL/LH Structural xác nhận muộn nhất nằm strict ngoài vùng, không cửa sổ), RISK-016 (làm tròn giữ ràng buộc: SL/TP_2R ra xa Entry, TP_ext/TP_4R về phía Entry), RISK-017 (ENTRY-005: SL/TP bị nến đóng chạm trước lần chạm → loại, kiểm tra ở Risk), RISK-018 (mốc hợp lưu = thành viên tạo muộn nhất). Hàm leverage LEV-002 viết ở Context 07 (không rule mới).
- Ảnh hưởng: `strategy/risk/`, mục `risk` + `futures_leverage` của `configs/strategy.yaml`, test `tests/test_risk_*.py`; TECHNICAL_SPEC §9 (đề xuất làm tròn cũ bị thay).

## D-017 – Thiết kế kỹ thuật SL / TP / Risk Engine (Context 07, Prompt #13)
- Ngày: 2026-11-19 · Loại: T · Trạng thái: **LOCKED** – chủ dự án chấp nhận (a)–(i) (Q-106, Prompt #14, 2026-11-20)
- Rule ID ảnh hưởng: SL-04, TP-01…04, TP-06, RISK-001…018, LEV-001…004, DOW-18, ENTRY-005, ENTRY-006, ENG-10…16, ENG-30…33. **Không** rule chiến lược nào bị sửa.
- Nội dung (chi tiết: [risk_engine.md](risk_engine.md)):
  1. Package `src/gold_forecast/strategy/risk/` (ENG-10): `settings.py`, `models.py` (`RiskPlan`, mã lý do), `pricing.py` (buffer, làm tròn, mô hình chi phí), `levels.py` (pivot SL, mức đối diện, cản, TP), `pre_entry.py` (RISK-017), `engine.py` (`RiskEngine`, `assess_risk`), `leverage.py`. Đầu vào: `EntryRunResult` + `DowRunResult` H1 của **cùng** chuỗi H1 + `SymbolSpecification` + `TouchEvent`. Kiểm tra một lần khi dựng engine: symbol, khung H1, mốc phân tích, tick, cơ sở giá, số nến và **hash chain** nến H1 so với snapshot của Entry và Dow → sai thì mọi plan REJECTED `inputs_inconsistent` (không sửa).
  2. **Phía giá** (DOW-18, RISK-010): nến/pivot/BUY SL-TP theo **Bid**; BUY vào ở **Ask** (`entry_high` đã gồm spread – ENTRY-003); SELL vào ở Bid, SL/TP của SELL là mức **Ask**. Buffer `max(0.25·ATR14, spread, 2·tick)` dùng nguyên văn – thành phần spread giữ SL của SELL ở ngoài pivot theo phía Ask. Spread chỉ tính **một lần** (trong giá vào BUY / giá thoát SELL); chi phí chỉ cộng slippage và phí.
  3. **Thời điểm**: cấu trúc, pivot SL và Dow đọc tại `state_as_of` của lần chạm (nến H1 đóng gần nhất – ENTRY-007); ATR14 và cửa sổ RISK-009 tại lúc tạo của thành viên tham chiếu (RISK-013, RISK-018); `computed_at` = `observed_at` của lần chạm.
  4. **So sánh** theo độ chính xác tick chuẩn hóa (như DOW-17): "dưới `entry_low`" là strict (bằng không tính); SL > 4 ATR và spread > 0,15 ATR là strict (bằng vẫn qua); R:R ≥ ngưỡng gồm bằng (2R chính xác qua; nhiễu float không làm 2R thành 1,9999).
  5. **Cửa sổ RISK-009**: pivot có `pivot_bar_index` trong `[c − 299, c]` (c = nến tạo, 300 nến đã đóng kết thúc ở nến tạo) và `labeled_at ≤ created_at`; strict phía đối diện của giá vào bất lợi nhất.
  6. **Công thức net** (RISK-003/007/014): `E_eff` BUY `E + s + r_in·E`, SELL `E − s − r_in·E`; giá trị thoát BUY `X·(1 − r_out) − s`, SELL `X·(1 + r_out) + s`; risk/reward/giá `k`R như [risk_engine.md](risk_engine.md) §3. Phí null → các số `*_excl_fees` (chỉ spread + slippage) chỉ để kiểm toán, `rr_net = None`.
  7. **Mọi lý do** được thu thập (không dừng ở lý do đầu), trừ khi thiếu dữ liệu để tính bước sau (ATR/spread/tick không hợp lệ, không có pivot SL, SL sai phía, risk ≤ 0, TP sai phía). `VALID` ⇔ không lý do. Plan bị loại vẫn giữ SL/TP đã tính để kiểm toán.
  8. **Trùng setup** (RISK-008): người gọi truyền `alerted` (zone_id / touch_event_id / candidate id đã cảnh báo); lưu bền là việc của Signal Store (Context 08, Q-004).
  9. **RISK-017**: chỉ xét nến đã đóng `c+1 … state_bar`; nến đang hình thành và nến chạm của mô hình nến không xét (thứ tự trong nến không biết – ENTRY-007; mô phỏng khớp là Context 10). Nến chạm cả SL và TP → báo `SL`.
  10. Ứng viên bị hỏng (giá trị sai sau hợp đồng) → `inputs_inconsistent`, không crash. `RiskPlan.alerts_enabled` luôn False.
  11. *Bổ sung Prompt #14 (review, 2026-11-20):* (a) R1 – lần chạm phải được đọc trên nến H1 đóng gần nhất **trước** khoảng giá của nó (ENTRY-007): có nến đã xử lý đóng trong (`state_as_of`, `window_start`] (gồm nến đóng đúng lúc quote) → loại `touch_state_stale` (RISK-008 "stale structural reference") – đây là điểm (i) chủ dự án chấp nhận; chạm theo mô hình nến không bị ảnh hưởng (nến chạm đóng ở `observed_at`); (b) R2 – `plan_id` gồm cả hash cấu hình Dow và tham số Swing; (c) R3 – `RiskEngine` kiểm tra identity snapshot của Entry (`dow_params_hash`, `swing_params_hash`) khớp Dow run truyền vào → `entry_dow_params_mismatch` / `entry_swing_params_mismatch`. Sửa lỗi kỹ thuật fail closed, không đổi kết quả trên đầu vào hợp lệ.
- Lý do: hiện thực đúng văn bản LOCKED và DEC-RISK-001; điểm văn bản không quyết định → cách thận trọng/fail closed, mỗi điểm có test.
- Ảnh hưởng: code `strategy/risk/`, `configs/strategy.yaml`, test `tests/test_risk_*.py`, `tests/risk_fixtures.py`, `test_project_structure.py`, tài liệu. Market Data/Swing/Dow/Trendline/Entry không đổi.
- Phê duyệt: chủ dự án, 2026-11-20 (Q-106 chấp nhận (a)–(i); Q-107 giữ nguyên RISK-001/RISK-015).

## D-018 – Ghi nhận lộ trình sau Prompt #22: chuyển nguồn dữ liệu sang Binance USDⓈ-M Futures BTCUSDT (Prompt #23, #24)
- Ngày: 2026-11-20 · Loại: G (lộ trình) · Trạng thái: **GHI NHẬN** – chủ dự án nêu trong yêu cầu Prompt #14 ("Quyết định roadmap đã thống nhất")
- Nội dung: sau Prompt #22, Prompt #23 chuyển nguồn dữ liệu từ MT5 sang **Binance USDⓈ-M Futures BTCUSDT**; Prompt #24 kiểm thử / backtest lại. Prompt #14…#22 **không** làm migration, nhưng tránh tạo phụ thuộc MT5 mới không cần thiết (dùng data contract / adapter có sẵn).
- Chưa phải thay đổi rule: nhiều rule LOCKED đang gắn với MT5 XAUUSD (GEN-02 phạm vi XAUUSD, DOW-18 / ENTRY-003 / RISK-010 cơ sở giá Bid và quy đổi Ask/Bid, LEV-001/002 hợp đồng XAUUSDT, lịch phiên broker, SWING-017 parity `iATR`). Việc sửa các rule này phải đi qua STRATEGY_RULES §9 trước Prompt #23 → Q-108.
- Ảnh hưởng hiện tại: ROADMAP (thêm #23, #24); Risk Engine không có phụ thuộc MT5 trực tiếp (chỉ nhận `CandleSeries`, `SymbolSpecification`, kết quả Entry/Dow).

## DEC-SIGNAL-001 – Signal Engine: định danh setup, lần chạm đầu, vòng đời, không gửi muộn, lưu trữ, giá leverage
- Ngày: 2026-11-20 · Loại: S · Trạng thái: **LOCKED** (quyết định trực tiếp của chủ dự án, trước khi code Prompt #15)
- Bản ghi đầy đủ: [docs/decisions/DEC-SIGNAL-001.md](decisions/DEC-SIGNAL-001.md)
- Rule mới: SIGNAL-001 (định danh = `zone_id`), SIGNAL-002 (lần chạm đầu tiêu thụ vùng), SIGNAL-003 (một sự kiện bất biến), SIGNAL-004 (không gửi muộn/hồi tố; chỉ quote live trong giới hạn tuổi; `null` → fail closed), SIGNAL-005 (JSON + JSONL), SIGNAL-006 (leverage trên `worst_entry`). Q-074: giữ `null`.
- Ảnh hưởng: `signals/`, mục `signal` của `configs/strategy.yaml`, `paths.signals_dir`, test `tests/test_signal_*.py`; Q-004, Q-070, Q-071, Q-075, Q-099 đóng.

## D-019 – Thiết kế kỹ thuật Signal Engine (Context 08, Prompt #15)
- Ngày: 2026-11-20 · Loại: T · Trạng thái: **LOCKED** (chủ dự án 2026-12-03, Q-109 – DEC-OPS-001: chấp nhận (a)–(j); (k) đổi: `touch_state_stale` **không** tiêu thụ vùng)
- Rule ID ảnh hưởng: SIGNAL-001…006, TG-05, TG-08, TG-09, TREND-006, LEV-001…004, RISK-004…008, SWING-017, ENG-10…16, ENG-30…33. Không rule chiến lược nào bị sửa.
- Nội dung (chi tiết: [signal_engine.md](signal_engine.md)):
  1. Package `src/gold_forecast/signals/` (ENG-10): `settings.py`, `models.py` (`TradeSignal`, `SignalDecision`, `SignalLedger`), `engine.py` (`decide` thuần, `live_gate_reasons`, `SignalEngine`), `store.py` (I/O ở rìa). Đầu vào: `TouchEvent`, `RiskEngine`, `EntryRunResult` H1, `LeverageSettings`; không tính lại swing/Dow/vùng/SL/TP.
  2. **Kết quả**: `READY` (Risk VALID + mọi cổng an toàn qua – duy nhất được giao cho Context 09); `BLOCKED` (Risk VALID nhưng cổng an toàn chưa qua – giữ `TradeSignal` để kiểm toán, không bao giờ gửi); `REJECTED` (Risk REJECTED, giữ nguyên mã lý do Risk); `SUPPRESSED_DUPLICATE` (trả lời tạm, không lưu).
  3. **Cổng an toàn** (`live_gate_reasons`): quan sát phải là `QUOTE` (`observation_not_live_quote`); giới hạn tuổi chưa chốt → `quote_freshness_unresolved`; `processed_at − observed_at` > giới hạn → `processed_late` (bằng giới hạn vẫn tươi); quan sát sau lúc xử lý → `observation_after_processing`; parity ATR khác PASSED → `atr_parity_unverified`. Nhất quán: plan của lần chạm khác → `plan_touch_mismatch`; H1/H4 tại trạng thái chạm không cùng chiều lệnh → `trend_state_inconsistent`; hàm leverage từ chối giá → `leverage_unavailable`.
  4. `processed_at` do người gọi truyền (đồng hồ ở rìa khi live; khi replay = `observed_at`); logic không đọc đồng hồ.
  5. **Lỗi kỹ thuật ≠ từ chối chiến lược**: `RiskEngine` bị khóa (đầu vào không xác minh được) → trả `BLOCKED inputs_unverified` tạm thời, **không lưu, không tiêu thụ** vùng.
  6. **Idempotent**: vùng đã quyết định → trả lại đúng quyết định đã lưu (`is_new=False`); vùng mới nhưng chứa ứng viên đã tiêu thụ / `touch_event_id` đã biết → `SUPPRESSED_DUPLICATE`.
  7. **Sổ (ledger)**: khóa tương thích = `ledger_hash` (tham số quy tắc, **không** gồm ngưỡng tuổi quote – chốt Q-074 không làm mất sổ); mỗi quyết định ghi `config_hash` đầy đủ. `touch_ledger()` dựng lại `TouchLedger` của Entry khi restart.
  8. **Store**: `signal_ledger.json` (ghi nguyên tử: file tạm + `os.replace`) **trước**, rồi một dòng `signal_decisions.jsonl`; snapshot hỏng / của symbol hay tham số khác → `SignalStoreError` (không tự bắt đầu lại rỗng).
  9. `TradeSignal` lấy giá hiển thị từ RiskPlan (đã làm tròn – RISK-016), `rr` = `rr_net`, `trend_label` `UPTREND`/`DOWNTREND`, leverage theo SIGNAL-006; trường nội bộ (timeframe, nguồn, lý do) chỉ lưu (TG-03, TG-04). `status = CREATED`; trạng thái gửi thuộc Context 09.
- Lý do: hiện thực đúng văn bản LOCKED và DEC-SIGNAL-001; điểm văn bản không quyết định → cách thận trọng/fail closed, mỗi điểm có test.
- Ảnh hưởng: code `signals/`, `configs/strategy.yaml` (mục `signal`), `configs/base.yaml` (`paths.signals_dir`), `.gitignore` (`data/signals/*`), test `tests/test_signal_*.py`, `tests/signal_fixtures.py`, `test_project_structure.py`, tài liệu. Market Data/Swing/Dow/Trendline/Entry/Risk không đổi.
- *Bổ sung Prompt #16 (2026-11-20, review – vẫn PROPOSED, Q-109 (g)…(k)):*
  10. **Ràng buộc plan ↔ lần chạm** (`plan_matches_touch`): ngoài `touch_event_id` (không phụ thuộc quote) còn so `zone_id`, `symbol`, `side`, `timeframe`, `candidate_ids`, `computed_at = observed_at`, `structure_as_of = state_as_of`, `entry_low/high`, `observation_kind`, `price_basis` – lệch → `plan_touch_mismatch` (R2).
  11. **Chạm khác symbol** của sổ → `BLOCKED symbol_mismatch` tạm thời, không lưu, không tiêu thụ (R1).
  12. **Ghi trước, nhận sau**: `SignalEngine.process(..., persist=)` gọi callback (vd. `SignalStore.record`) với quyết định mới **trước** khi engine nhận sổ mới; lỗi ghi → ngoại lệ, không quyết định gì, chạm có thể thử lại (R3). Snapshot là nguồn sự thật; log có thể thiếu dòng cuối sau crash.
  13. `process` tuần tự hóa bằng khóa (R5) – chỉ bảo vệ một engine; một thư mục store chỉ một tiến trình ghi (không khóa file).
  14. Bất biến khi dựng/nạp (R4): `decision_id = signal_id(...)`; mã lý do ∈ `GateReason` / `RejectReason`; `observation_kind` ∈ `QUOTE`/`CLOSED_BAR`; READY ⇒ `QUOTE` và `observed_at ≤ processed_at`; `TradeSignal` cùng setup với quyết định; giá + R:R hữu hạn, R:R > 0; leverage trên `worst_entry` + `sl_price`; không ứng viên nào thuộc hai vùng đã quyết định; JSON `NaN`/`Infinity` bị từ chối. `processed_at` phải có múi giờ ở mọi nhánh (R6).

## DEC-TG-001 – Telegram: ngữ nghĩa giao nhận, hạn gửi, kênh gửi, dòng phụ, định dạng số, nguồn giá, retry
- Ngày: 2026-11-21 · Loại: S · Trạng thái: **LOCKED** (quyết định trực tiếp của chủ dự án, trước khi code tầng gửi – Prompt #17)
- Bản ghi đầy đủ: [docs/decisions/DEC-TG-001.md](decisions/DEC-TG-001.md)
- Rule mới: TG-11 (at-least-once trong hạn gửi `telegram.delivery.max_delay_seconds` tính từ `processed_at`; `null` → không gửi; quá hạn → EXPIRED; có thể trùng sau crash), TG-12 (Bot API `sendMessage` bằng thư viện chuẩn, token + danh sách chat trong `.env`), TG-13 (ba dòng phụ ID / giờ chạm UTC / cảnh báo), TG-14 (giá theo `trade_tick_size`, dải Entry mở rộng khi hiển thị), TG-15 (leverage nguyên làm tròn xuống, < 1 → N/A; R:R net 2 chữ số làm tròn xuống), TG-16 (giá nguồn không quy đổi, nhãn hợp đồng/nguồn từ config), TG-17 (3 lần thử, 5 s × 2^(n−1) hoặc `retry_after`, 4xx không retry). TG-07 → SUPERSEDED. Xung đột prompt ↔ TG-03 (phương pháp Entry, H4/H1 trong tin) giải quyết theo TG-03: không hiển thị.
- Ảnh hưởng: `notify/`, `configs/notify.yaml`, `.env.example`, test `tests/test_notify_*.py`; Q-072, Q-073, Q-077, Q-100, Q-105, Q-110, Q-111 đóng.

## D-020 – Thiết kế kỹ thuật Telegram Notification Engine (Context 09, Prompt #17)
- Ngày: 2026-11-21 · Loại: T · Trạng thái: **LOCKED** (chủ dự án chấp nhận 2026-12-03, Q-112 – DEC-OPS-001)
- Rule ID ảnh hưởng: TG-01…06, TG-08…17, SIGNAL-003/004, LEV-001…004, ARCH-001…008, ENG-10…16, ENG-40/41, ENG-56, ENG-63. Không rule chiến lược nào bị sửa.
- Nội dung (chi tiết: [telegram_engine.md](telegram_engine.md)):
  1. Package `src/gold_forecast/notify/` (ENG-10): `settings.py` (`TelegramSettings`, `TelegramCredentials`), `models.py` (`SendResult`, `DeliveryRecord`, `DeliveryState`), `eligibility.py` (thuần), `formatter.py` (thuần), `transport.py` (`TelegramTransport` injectable, `BotApiTransport`), `store.py` (I/O ở rìa), `service.py` (`NotificationService`, `build_notification_service`). Chỉ đọc `SignalDecision` / `TradeSignal` + `SymbolSpecification` (tick size); không import engine chiến lược, hàm leverage, Signal engine/store.
  2. **Đủ điều kiện gửi**: `SignalDecision` `READY` (`deliverable`), `TradeSignal` khớp định danh, symbol có spec tin cậy, quan sát `QUOTE`, `telegram.enabled = true`, hạn gửi đã chốt và chưa quá (`now − processed_at ≤ max_delay`, gồm bằng); đồng hồ sớm hơn `processed_at` → từ chối. Không tính lại cổng của Signal.
  3. **Văn bản thuần** (không `parse_mode`): Telegram không phân tích Markdown/HTML → không cần escape, ký hiệu không thể chèn định dạng. Symbol/nhãn có ký tự điều khiển hoặc quá 32 ký tự, SL/TP lệch lưới tick, thứ tự SL/Entry/TP sau làm tròn sai, tin > 4096 ký tự → `MessageFormatError`, không gửi.
  4. **Định danh**: `delivery_id = "dlv_" + sha256(signal_id | "trade_signal" | "telegram" | destination_ref)`; `destination_ref = "dst_" + sha256("telegram" | chat_id)` (bút danh – chat id không vào file/log; không phải băm cấp bí mật). `message_id` của Telegram là bằng chứng giao nhận.
  5. **Trạng thái** `DeliveryStatus`: `SENDING` (đã claim + ghi trước khi gọi API), `RETRY_WAIT` (`next_attempt_at`), `DELIVERED` (có `message_id`, `delivered_at`), `FAILED` (lỗi vĩnh viễn hoặc hết lượt), `EXPIRED` (quá hạn). Ba trạng thái cuối là cuối cùng (không ghi đè). Tương ứng tên PROPOSED của DATA_CONTRACTS §9: NOTIFYING / NOTIFIED / NOTIFY_FAILED.
  6. **Thứ tự một lần thử**: ghi claim `SENDING` → gọi transport → ghi kết quả. Ghi claim lỗi → không gửi. Ghi kết quả lỗi → nhận trạng thái trong bộ nhớ (không gửi lại trong tiến trình), đĩa giữ `SENDING` → lần chạy sau tính là kết quả không rõ (`unknown_outcomes`) và có thể gửi lại (cửa sổ trùng của TG-11).
  7. **Phân loại phản hồi** (`classify_response`): DELIVERED chỉ khi 2xx + `ok: true` + `message_id` nguyên dương; 429 → RATE_LIMITED (`retry_after`); 5xx / `ok: false` không mã / kết nối bị từ chối, DNS → TRANSIENT (chắc chắn chưa gửi); timeout, reset, phản hồi thành công hỏng → UNKNOWN (có thể đã gửi); 3xx (không theo redirect) / 4xx → PERMANENT.
  8. **Không vòng lặp chờ**: mỗi lần gọi `handle` thử tối đa một lần mỗi đích; `RETRY_WAIT` chưa tới hạn → `WAITING`; runtime (Context 11) gọi lại theo nhịp của nó. Khóa trong một service; một tiến trình ghi mỗi thư mục store (không khóa file) – như D-019 mục 13.
  9. **Store**: `telegram_deliveries.json` (ghi nguyên tử) trước, rồi `telegram_deliveries.jsonl`, trong `paths.signals_dir`; không sửa `signal_ledger.json`. Snapshot hỏng / schema lạ / NaN → `DeliveryStoreError` (không tự bắt đầu rỗng – sẽ gửi lại mọi thứ).
  10. **Bí mật**: token trong URL chỉ nằm trong request; lỗi chỉ gồm mã + `description` của Telegram đã che token/chat id; không chép chuỗi ngoại lệ (có thể chứa URL); `repr` che token; `enabled: false` → không đọc biến môi trường.
  11. `request_timeout_seconds: 10` (kỹ thuật); `api_base_url` chỉ `https://host` không path/user.
- Lý do: hiện thực đúng DEC-TG-001; điểm văn bản không quyết định → cách thận trọng, fail closed, mỗi điểm có test.
- Ảnh hưởng: code `notify/`, `configs/notify.yaml`, `config.load_notify_config`, `.env.example`, `scripts/11_telegram.py` (offline), test `tests/test_notify_*.py`, `tests/notify_fixtures.py`, fixture `no_network` (`tests/conftest.py`), `test_project_structure.py`. Market Data/Swing/Dow/Trendline/Entry/Risk/Signal không đổi.

## DEC-BT-001 – Backtest: giá khớp mô phỏng, SL/TP cùng nến, gap, lệnh chồng, IS/OOS, đơn vị, ngưỡng

- Ngày 2026-11-25, Prompt #19, chủ dự án quyết định trước khi code (đóng Q-080). Trạng thái **LOCKED**. Chi tiết: [decisions/DEC-BT-001.md](decisions/DEC-BT-001.md); rule BT-001…BT-008 trong STRATEGY_RULES §8.3.

## DEC-Q108-001 – Chuyển nguồn dữ liệu sang Binance USDⓈ-M BTCUSDT (đóng Q-108)

- Ngày 2026-12-03, Prompt #23, chủ dự án quyết định (cuối cùng cho lần chuyển này). Trạng thái **LOCKED**.
- (1) Nguồn runtime: Binance USDⓈ-M public market data, read-only, không API key, không endpoint lệnh/tài khoản; symbol BTCUSDT perpetual; MT5 chỉ còn cho giai đoạn nghiên cứu/test. (2) Nến lịch sử = OHLC giá khớp cuối (`PriceSource.LAST`), không Bid, không Mark; không có spread lịch sử và không bịa → điều chỉnh spread của vùng Entry = 0 (ENTRY-003/009, DOW-18 cho cơ sở LAST); chạm live kiểm trên best Bid/Ask. (3) ATR tính độc lập từ OHLC Binance (SWING-016 giữ nguyên); cổng parity MT5 (SWING-017) thay bằng kiểm định ATR gốc Binance khi tạo manifest. (4) LEV: hợp đồng BTCUSDT USDⓈ-M perpetual, công thức không đổi, chỉ hiển thị. (5) Giao dịch 24/7: không phiên; mọi nến H1/H4 thiếu là data gap, hủy setup bị ảnh hưởng (SWING-023), không fill. (6) Phí cấu hình được, mặc định taker 0.05 %/chiều cho backtest/paper; `tickSize`/`stepSize` từ `exchangeInfo`, không suy từ `pricePrecision`. (7) Thời gian UTC trực tiếp, không BrokerClock; H4 mở lúc 00/04/08/12/16/20 UTC.
- Rule ảnh hưởng: GEN-02, ARCH-001, DOW-18, ENTRY-003/008/009, RISK-010/013/014, SWING-002/016/017/023, LEV-001/002. Không thay đổi logic Dow/Trendline/Entry/SL/TP/Leverage ngoài các điểm trên.
- Ảnh hưởng code: `market_data/binance.py`, `market_data/settings.py` (`source: binance_usdm`), `GapRules.always_open`, `SymbolSpecification.bar_spreads` / `quantity_step`, `executable_band` (LAST), `validate_native_atr`, `configs/market_data.yaml`, `configs/strategy.yaml` (fees, contract), `configs/notify.yaml` (nhãn nguồn), `scripts/10_market_data.py`, `scripts/12_paper_run.py`; test `tests/test_market_data_binance.py`.

## DEC-OPS-001 – Tham số vận hành live, nghiệm thu D-012 / D-019 / D-020, smoke test Telegram

- Ngày 2026-12-03, chủ dự án quyết định. Trạng thái **LOCKED**.
- (1) Q-074: `quote.max_age_seconds = 15` (`configs/market_data.yaml`); nhịp paper run 30 s (`quote.poll_interval_seconds: 30`, mặc định của `scripts/12_paper_run.py`, `--once` = một chu kỳ). (2) TG-11: `telegram.delivery.max_delay_seconds = 120` (`configs/notify.yaml`). (3) Q-095 / D-012: chấp nhận. (4) Q-109 / D-019: chấp nhận (a)–(j); (k) **đổi**: lần chạm bị Risk loại `touch_state_stale` không tiêu thụ vùng → Signal trả `BLOCKED touch_state_stale` tạm thời, không lưu (làm rõ SIGNAL-002). (5) Q-112 / D-020: chấp nhận. (6) Q-081 vẫn mở, không chặn smoke test.
- Smoke test Telegram: `scripts/13_telegram_smoke_test.py --confirm` (`notify/smoke.py`) – một tin cố định không phải tín hiệu mỗi đích, một lần thử, không ghi trạng thái; từ chối khi config/bí mật sai, `telegram.enabled: false` (mặc định giữ nguyên) hoặc thiếu `--confirm`.
- Ảnh hưởng code: `signals/engine.py`, `signals/models.py` (`GateReason.TOUCH_STATE_STALE`), `notify/smoke.py`, `scripts/12_paper_run.py`, `scripts/13_telegram_smoke_test.py`; test `tests/test_notify_smoke.py`, `tests/test_signal_engine.py` và fixture (`UNRESOLVED_SIGNAL`, `NO_DEADLINE_TG`). Không đổi rule chiến lược khác, không tối ưu tham số.

## DEC-OPS-002 – Dashboard quản lý bot + danh sách mã nhiều symbol

- Ngày 2026-12-05, chủ dự án quyết định. Trạng thái **LOCKED**.
- (1) Mã thêm từ dashboard là Binance USDⓈ-M PERPETUAL, TRADING, quote USDT; chạy cùng bộ rule/tham số LOCKED như BTCUSDT (mở rộng DEC-Q108-001 mục 1, GEN-02); mỗi mã cần manifest riêng + kiểm định ATR gốc trước khi phát tín hiệu; Telegram theo cùng điều kiện `--send` + `telegram.enabled`. (2) Mốc `analysis_start_utc` H1/H4 do người vận hành nhập trên dashboard (DOW-20, không ghi đè). (3) Áp dụng khi bot đang chạy chỉ khi `management.bot.apply_registry: true` (mặc định `false`, chủ dự án bật sau, cần khởi động lại bot một lần); dashboard không bao giờ khởi động/dừng bot.
- Ảnh hưởng code: `runtime/{registry,heartbeat,supervisor,provisioning,files,management_settings}.py`, `management/` (API, server, UI tĩnh), `scripts/12_paper_run.py` (heartbeat + nhánh supervisor), `scripts/14_management_dashboard.py`, `configs/management.yaml`, `configs/base.yaml` (`paths.runtime_dir`). Không đổi rule chiến lược, không đổi engine. Hướng dẫn: [management_dashboard.md](management_dashboard.md).

## DEC-M15-001 – Khung M15 độc lập (đóng Q-113)

- Ngày 2026-12-05, chủ dự án quyết định. Trạng thái **LOCKED**. Chi tiết: [decisions/DEC-M15-001.md](decisions/DEC-M15-001.md); rule M15-001…005 ([STRATEGY_RULES §8.4](STRATEGY_RULES.md)).
- (a) M15 độc lập, không lọc H1/H4; (b) giữ số nến (12 / 300 / 250 / ATR14), `max_unexpected_gap_hours` giữ đơn vị giờ; (c) TG-03 sửa: dòng đầu `SYMBOL | TF | SIDE` cho mọi khung; (d) chống trùng theo symbol + timeframe + setup; (e) chưa backtest M15.
- Ảnh hưởng code: `Timeframe.M15`, `EXECUTION_TIMEFRAMES`; Entry/Risk/Signal đọc khung thực thi từ settings; `runtime/paper.py`; `scripts/12_paper_run.py --timeframe M15 --provision-m15`; `notify/formatter.py`. Hash/ID của luồng H1 không đổi.

## DEC-OPS-003 – Bật / tắt bot từ dashboard + Docker `bot_trade`

- Ngày 2026-12-05, chủ dự án quyết định. Trạng thái **LOCKED**. Chi tiết:
  [decisions/DEC-OPS-003.md](decisions/DEC-OPS-003.md). Thay thế câu "dashboard không bao giờ
  khởi động/dừng bot" của DEC-OPS-002 mục (3).
- Nội dung:
  - (1) Dashboard hiển thị riêng từng bot H1 và M15.
  - (2) Nút Bật / Tắt / Buộc dừng. Mặc định tối đa 1 bot cùng lúc
    (`management.bot.max_running_bots`, một IP Binance). Tắt mềm qua `stop_request.json`.
  - (3) Image và container `bot_trade` chứa cả backend và frontend; mount data, logs, configs;
    `.env` truyền qua `env_file`; cổng chỉ mở trên loopback.
- Ảnh hưởng code:
  - `runtime/control.py` (mới), `runtime/heartbeat.py`, `runtime/management_settings.py`,
    `runtime/provisioning.py` (manifest M15);
  - `management/control.py` (mới), `management/{api,server,status}.py`, UI tĩnh;
  - `scripts/12_paper_run.py` (yêu cầu dừng, SIGTERM), `scripts/14_management_dashboard.py`;
  - `configs/management.yaml`; `Dockerfile`, `docker-compose.yml`, `.dockerignore`.
- Không đổi rule chiến lược.

## DEC-OPS-004 – Dữ liệu live của chế độ M30 qua WebSocket Binance

- Ngày 2026-12-07. Chủ dự án: "có làm websocket và nếu khả khi thì làm cho 200 mã luôn xem có chạm giới hạn không". Trạng thái: **ACCEPTED (chủ dự án)**; chi tiết kỹ thuật do agent đề xuất.
- Lý do: REST poll mỗi 30 s tải lại toàn bộ lịch sử của từng mã. Weight tăng theo số mã và dùng chung giới hạn IP (2 400/phút) với các chương trình khác trên cùng IP. Ngày 05–06/12 đã gặp 429 rồi bị 418.
- Nội dung:
  - `market_data/binance_stream.py`:
    - `BinanceStreamHub` mở 2 kết nối: `/public` nhận `<mã>@bookTicker`, `/market` nhận `<mã>@kline_30m`. Từ 2026-04-23 Binance bắt buộc tách đường dẫn như vậy.
    - SUBSCRIBE theo lô 100 stream, 0,5 s một lô. Nối lại theo back-off 5 → 60 s; đóng và mở lại kết nối nếu im lặng quá 90 s.
    - `BinanceStreamSource` là `MarketDataSource` của từng mã. Giá lấy từ stream. Cache nến đóng: tải lịch sử bằng REST một lần, sau đó nhận nến đóng từ stream. REST chỉ dùng để vá phần thiếu (nến đóng trễ quá 20 s, stream rớt, lỗ sau khi nối lại), tối đa một lần mỗi 30 s mỗi mã. Lỗ thật của Binance không tải lại; validation vẫn báo.
  - REST (`binance.py`):
    - `request_weight`;
    - `weight_budget_per_minute` (900): tự chờ thay vì gửi dồn, chờ hết cool-down do weight; 429 / 418 vẫn dừng ngay;
    - `exchangeInfo` dùng lại 1 giờ;
    - `klines` chỉ xin đúng số nến cần (vá 1 nến = weight 1).
  - `12_paper_run.py`: M30 dùng WebSocket mặc định (`--rest-poll` = cách cũ), `--symbols-file`, `--skip-missing`. `--provision-m30` dùng một client REST chung có điều tiết, bỏ qua mã lỗi, dừng ngay khi gặp 429 / 418.
  - `scripts/25_binance_stream_probe.py`: xếp hạng N mã theo volume 24h bằng `!miniTicker@arr`, và đo tải stream. Không gọi REST.
  - `websockets` thành dependency chính (Docker cài sẵn).
- Đo thực tế 200 mã (2026-12-06 ~17:40Z, mạng 4G):
  - bookTicker khoảng 5 300 tin/s, kline khoảng 100 tin/s;
  - CPU 13,8 % một nhân (35 % trước khi lưu tin thô);
  - live sau 1,5 s; 200/200 mã có giá; 0 tin lỗi; 0 rớt kết nối trong 90 s.
  - Giới hạn của Binance: 200 stream mỗi kết nối (≤ 1 024), client gửi 2 tin/s lúc subscribe (≤ 10). REST lúc khởi động khoảng 13 weight mỗi mã, ở mức ≤ 900/phút; sau đó gần 0.
- Không đổi rule chiến lược. Chế độ H1 / M15 vẫn dùng REST poll.
- Bổ sung 2026-12-07 (Prompt 41, agent; chủ dự án yêu cầu "tuyệt đối đừng để chặn IP"):
  - Lệnh cấm 429 / 418 được ghi vào `paths.runtime_dir/binance_ip_guard.json` (`BinanceIpGuard`). Mọi client REST tạo từ settings (bot H1 / M15 / M30, provision, dashboard) đọc file trước mỗi request và từ chối tại máy khi còn cấm, kể cả sau khi khởi động lại. File hỏng → chặn tới khi người vận hành xóa.
  - Risk Trendline V1 loại plan có TP ≤ 0 (`tp_not_positive`), không phải rule mới mà là kiểm tra hình học fail closed (TLV1-006 không định nghĩa TP âm).

## DEC-STRAT-008 – Đưa Trendline V1 vào bot: chế độ M30 riêng

- Ngày 2026-12-06. Chủ dự án: "triển khai trendline V1 vào bot nhưng chưa chạy bot", rồi "thôi tiếp tục triển khai M30 vào bot theo recommend hết nhé". Trạng thái: **LOCKED (chủ dự án)**, diễn giải agent PROPOSED (Q-120). Đóng Q-118.
- 4 quyết định:
  - chế độ `--timeframe M30` riêng, TL2 M15 giữ nguyên;
  - BTCUSDT + ETHUSDT trong một tiến trình;
  - không giới hạn lệnh mở;
  - SL 2,5 ATR / TP net 4R, bỏ luật cản / TP_2R / RISK-017, giữ kiểm tra quote cũ, dữ liệu lỗi, spread > 0,15 ATR, phí chưa nhập.
- Luật TLV1-001…010 (STRATEGY_RULES §8.6). Code: `strategy/tlv1/`, `runtime/tlv1_live.py`, `backtest/trendline_v1.py`, `--timeframe M30` / `--provision-m30`, dashboard M30.
- Backtest bằng code production trùng hoàn toàn với lab (BTC 312 lệnh, +138R; ETH 331 lệnh, +74R; 2025-01 → 2026-12).
- Bot **chưa chạy**, manifest M30 chưa tạo, Telegram tắt. Chi tiết: [decisions/DEC-STRAT-008.md](decisions/DEC-STRAT-008.md).

## DEC-STRAT-007 – Lưu biến thể TL2-30m-H1-Vol với tên "Trendline V1"

- Ngày 2026-12-06. Chủ dự án: "hãy lưu lại bản trendline này commit lại và từ giờ gọi đó là bản trendline v1". Trạng thái: **LOCKED (chủ dự án)** cho tên gọi và đặc tả đóng băng.
- Trendline V1 gồm TL2 trên nến 30m, lọc Dow H1 cùng chiều, ATR14 ≥ trung vị 30 ngày, SL 2,5 ATR, TP net 4R. Nguồn sự thật là `TRENDLINE_V1` trong `scripts/18_m15_lab.py`; tag cục bộ `trendline-v1`.
- Chỉ là biến thể nghiên cứu. Bot không đổi (DEC-STRAT-006); việc triển khai vẫn là Q-118. Chi tiết: [decisions/DEC-STRAT-007.md](decisions/DEC-STRAT-007.md).

## D-021 – Ứng viên Protected HL trong cấu trúc UP
- Ngày: 2026-12-07 · Loại: S · Trạng thái: **LOCKED** (chủ dự án xác nhận mục 1; yêu cầu áp dụng đối xứng mục 2, 2026-12-07)
- Rule ID ảnh hưởng: DOW-11…15, DOW-21; RISK-001 (SL được chốt riêng tại D-022)
- Nội dung đã duyệt: Sau một Structural HH đã xác nhận, Structural LOW đầu tiên tiếp theo được giữ làm ứng viên HL; các LOW sau không thay ứng viên. Khi Close strict trên HH cũ và HH mới được xác nhận, ứng viên đó mới trở thành Protected HL. Đối xứng, sau Structural LL là Structural HIGH đầu tiên làm ứng viên LH; chỉ nâng thành Protected LH khi Close strict dưới LL cũ và LL mới được xác nhận. Áp dụng cùng nguyên tắc trong các pha đảo chiều. Structural HIGH/LOW trung gian giữa ứng viên và lần phá HH/LL không nhận nhãn Dow HH/HL/LH/LL, nhưng swing engine vẫn giữ pivot thô. Nếu Close strict phá Protected HL/LH đang có trước khi mốc mới được xác nhận, vào TRANSITION theo DOW-14/15; ứng viên chưa xác nhận không dời mốc bảo vệ.
- Lý do: Chủ dự án mô tả bot đang lấy các đáy trung gian giữa E và F làm HL và đặt SL tại đó; mong muốn là bảo vệ dưới E, trong khi C chỉ được xác nhận khi giá đóng cửa vượt B.
- Ảnh hưởng: Cập nhật STRATEGY_RULES; cần kiểm tra Dow Engine và các tầng Trendline/Entry/Risk phụ thuộc nhãn pivot, test hồi quy cố định, backtest/replay trước khi coi triển khai là xác minh.
- Thay đổi so với trước: DOW-12/13 cũ (pivot ngay trước HH/LL mới nhất) được thay bởi DOW-23; áp dụng cả UP, DOWN và đảo chiều.
- Phê duyệt: Chủ dự án xác nhận rõ ràng trong trao đổi ngày 2026-12-07.

## D-023 – Trendline nối các Protected HL/LH Dow liên tiếp
- Ngày: 2026-12-07 · Loại: S · Trạng thái: **LOCKED** (chủ dự án xác nhận nguyên tắc A-C rồi C-E, đường mới thay đường cũ)
- Rule ID ảnh hưởng: TREND-001, TREND-004, TREND-008, TREND-012; DOW-23
- Nội dung đã duyệt: Bullish line nối Protected HL Dow cũ L1 với Protected HL mới L2, HH xác nhận H1 nằm giữa; bearish đối xứng với Protected LH liên tiếp và LL ở giữa. Pivot Structural không có nhãn Dow bị bỏ qua khi chọn anchor và không làm hết hạn cửa sổ Close phá. Khi đường mới đủ điều kiện/ACTIVE, supersede và lưu trữ đường cũ theo TREND-004.
- Lý do: Giữ cách vẽ theo hình chủ dự án nêu: A-C, rồi khi E là Protected HL mới vẽ C-E; đường trước được thay. Đảm bảo các pivot giữa sóng không làm đổi anchor.
- Ảnh hưởng: Cập nhật đặc tả Trendline; hiện thực hiện tại chọn ba pivot Structural liên tiếp nên cần sửa để dùng các pivot Dow đủ điều kiện. Cần test hồi quy và replay/backtest trước khi coi triển khai là xác minh.
- Thay đổi so với trước: Giữ cách vẽ qua hai đáy/đỉnh Dow cùng hướng và điều kiện đóng cửa phá mốc xen giữa; thay tiêu chí liên tiếp pivot Structural bằng liên tiếp Protected HL/LH Dow. Thay các lựa chọn D-015/Q-102 (a) và (b) về nguồn neo và hết hạn; các lựa chọn (c)–(f) tiếp tục hiệu lực.
- Phê duyệt: Chủ dự án xác nhận rõ ràng trong trao đổi ngày 2026-12-07.

## D-022 – SL theo Protected HL/LH thay vì pivot Structural gần nhất
- Ngày: 2026-12-07 · Loại: S · Trạng thái: **LOCKED** (chủ dự án xác nhận: SL bắt buộc dưới râu HL; các pivot giữa sóng không phải HL/LH, 2026-12-07)
- Rule ID ảnh hưởng: RISK-001, RISK-002, RISK-019; DOW-23
- Nội dung đã duyệt: BUY SL bắt buộc nằm dưới râu (pivot low) của Protected HL đang hiệu lực, với buffer hiện có; không dùng pivot giữa sóng. SELL đối xứng trên râu (pivot high) của Protected LH. Không có Protected HL/LH đã xác nhận thì setup không đủ điều kiện theo DOW-16.
- Lý do: RISK-001 hiện chọn Structural HL/LH gần Entry nhất nên có thể vẫn đặt SL tại pivot trung gian, trái với mong muốn đặt SL dưới râu HL E / trên râu LH đối xứng.
- Ảnh hưởng: Thay lựa chọn pivot SL; cần kiểm tra Risk Engine, test hồi quy và backtest trước khi coi triển khai là xác minh.
- Thay đổi so với trước: RISK-001 được SUPERSEDED; RISK-019 thay thế.
- Phê duyệt: Chủ dự án xác nhận rõ ràng trong trao đổi ngày 2026-12-07.

## DEC-STRAT-006 – M15 quay lại nguyên bản TL2 đầu tiên (R:R 1:2)

- Ngày 2026-12-06. Chủ dự án: "quay lại bản trendline RR 1:2 ... bản mà 32% winrate ấy": **LOCKED (chủ dự án)**.
- TL2-025…028 (DEC-STRAT-004) WITHDRAWN; RISK-004…006/011/012 áp dụng lại cho M15; code y hệt `885399b`. Thay DEC-STRAT-005. Chi tiết: [decisions/DEC-STRAT-006.md](decisions/DEC-STRAT-006.md).

## DEC-STRAT-005 – M15 quay lại cấu trúc TL2 bản đầu, giữ luật lệnh DEC-STRAT-004

- Ngày 2026-12-06. Chủ dự án: "thôi được rồi quay lại bản winrate 32% và theo luật RR mới": **LOCKED (chủ dự án)**.
- TL2-021…024 (DEC-STRAT-003) WITHDRAWN; TL2-004 và văn bản gốc TL2-005/006/009 hiệu lực lại; TL2-025…028 giữ nguyên. Lý do: backtest 1 năm với cấu trúc đã xác nhận chỉ có 18 pivot và 3 lệnh. Chi tiết: [decisions/DEC-STRAT-005.md](decisions/DEC-STRAT-005.md).

## DEC-STRAT-004 – Luật lệnh M15: R:R net ≥ 3, TP tại vùng kháng cự cũ, tối đa 4R

- Ngày 2026-12-06. Chủ dự án trả lời trực tiếp (entry / SL giữ nguyên; R:R net ≥ 3; vùng E = đỉnh cũ gần nhất trên đỉnh sóng hiện tại; TP = thân đỉnh cũ − 0,10 ATR14; bổ sung cách 1: TP tối đa 4R, không có vùng → 4R): **LOCKED (chủ dự án)**. Diễn giải agent: **PROPOSED** (Q-117).
- Rule TL2-025…028; với M15, RISK-004 (2,0), RISK-005/006/011/012 không áp dụng. Kèm sửa lỗi DEC-STRAT-003: lần đảo chiều không còn tạo trend, chỉ cặp đỉnh/đáy xác nhận mới tạo. Chi tiết: [decisions/DEC-STRAT-004.md](decisions/DEC-STRAT-004.md). Chưa backtest.

## DEC-STRAT-003 – Cấu trúc Dow đã xác nhận cho M15 (pullback ≥ 0,382)

- Ngày 2026-12-06. Chủ dự án trả lời trực tiếp (A: tỉ lệ 0,382 của sóng đẩy, không đủ thì HL cũ vẫn ở A; B: A là đáy đã xác nhận, đáy đầu trend xác nhận khi phá LH cuối; C: đóng cửa vượt thân B; D: Dow và Protected chỉ dùng pivot đã xác nhận): **LOCKED (chủ dự án)**. Diễn giải agent: **PROPOSED** (Q-116).
- Rule TL2-021…024; TL2-004 SUPERSEDED; TL2-005/006/009 sửa phạm vi. Chi tiết và tác động (Dow UP muộn hơn, Protected = HL vừa xác nhận, Risk dùng pivot đã xác nhận): [decisions/DEC-STRAT-003.md](decisions/DEC-STRAT-003.md).
- Mốc trước khi sửa: commit `885399b`. Chưa backtest rule mới.

## DEC-STRAT-002 – Trendline Strategy V2 cho M15 (đóng Q-114)

- Ngày 2026-12-05. Chủ dự án quyết định qua Prompt 21, Prompt 22 và trả lời trực tiếp: **LOCKED (chủ dự án)**. Diễn giải của agent (§9): **PROPOSED** (Q-115). Chi tiết: [decisions/DEC-STRAT-002.md](decisions/DEC-STRAT-002.md); rule TL2-001…020 ([STRATEGY_RULES §8.5](STRATEGY_RULES.md)).
- Nội dung (chỉ M15):
  - swing 3 nến theo thân, dãy xen kẽ;
  - Dow UP / DOWN / NEUTRAL; Protected HL/LH = swing dẫn tới HH/LL mới nhất; bị phá khi Close vượt Protected ± 0,1 % → NEUTRAL;
  - trendline A-B-C-D (đóng cửa qua B → đường A-C);
  - vòng đời ACTIVE / WEAKENED (thân vượt đường) / INVALIDATED (Dow bị phá) / SUPERSEDED (đường mới cùng chiều);
  - Entry = chạm realtime (Ask/Bid) khi Dow cùng chiều và đường ACTIVE; một tín hiệu mỗi lần arming; reset = nến đóng có thân ngoài dải.
- Giữ nguyên: Risk (code cũ, ánh xạ TL2-020), Signal, Telegram, Binance feed, dashboard. Với H1/H4, SWING/DOW/TREND/ENTRY V1.1 không đổi.
- Ảnh hưởng code:
  - mới: `strategy/tl/`, `runtime/tl_live.py`, `runtime/trendline_store.py`, `backtest/trendline.py`;
  - sửa: `backtest/engine.py` (`run_touches`), `runtime/paper.py` (hook `make_risk_engine` / `detect_touches`), `scripts/12_paper_run.py` (M15 → `build_tl_runner`), `scripts/15_backtest.py`;
  - config: `configs/strategy.yaml` mục `trendline_strategy`.
- Hướng dẫn: [trendline_strategy.md](trendline_strategy.md).

## DEC-STRAT-009 – Chiến lược Sweep_Liquidity_v1 (H4, Top-10 Coin, Set-and-Forget Net 4R)

- Ngày 2026-12-08. Chủ dự án phê duyệt trực tiếp: *"N60_v0_RR4.0 chốt luôn đổi tên thành Sweep_Liquidity_v1 . triển khai bot luôn nhé"*. Trạng thái: **LOCKED (chủ dự án)**. Chi tiết: [decisions/DEC-STRAT-009.md](decisions/DEC-STRAT-009.md); rule `SLV1-001…SLV1-010` ([STRATEGY_RULES §8.7](STRATEGY_RULES.md)).
- Nội dung: nến `H4` Binance USDⓈ-M (chỉ nến đóng), quét đỉnh/đáy 10 ngày (`60` nến H4) + cụm Reclaim tối đa 3 nến, `SELL` chỉ khi `close < EMA200`, SL sau râu quét kẹp `[0,5 ATR14, 5% entry]`, TP cố định `net 4,0R` (`CostModel` + `RISK-016`), tối đa 1 lệnh mở/mã, signal-only Telegram mẫu icon gọn, mặc định 10 Top Coin (`BTC, ETH, SOL, XRP, BNB, ADA, AVAX, DOGE, LINK, LTC`).
- Ảnh hưởng code: `strategy/sweep_v1/`, `runtime/sweep_v1_live.py`, `scripts/bot_sweep_liquidity_v1.py`, `configs/sweep_liquidity_v1.yaml`, `configs/strategy.yaml` (`sweep_liquidity_v1`), `tests/test_sweep_liquidity_v1.py`. Không đổi H1/H4 V1.1, M15 TL2, M30 TLV1.
