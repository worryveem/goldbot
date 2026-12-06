# DEC-STRAT-002 — Trendline Strategy V2 cho khung M15 (đóng Q-114)

- **Ngày:** 2026-12-05
- **Người quyết định:** chủ dự án, qua Prompt 21 ("Thiết kế lại logic xu hướng và Entry"), Prompt 22 ("Vòng đời trendline và phá vỡ Dow") và bốn vòng trả lời câu hỏi trong phiên làm việc.
- **Trạng thái:**
  - Các rule do chủ dự án viết hoặc trả lời trực tiếp: **LOCKED (chủ dự án)**.
  - Các điểm agent tự diễn giải để code chạy được (mục 9): **PROPOSED**, chờ chủ dự án duyệt (Q-115).
- **Phạm vi:** chỉ khung thực thi **M15**. H1/H4 giữ nguyên engine V1.1. Lời chủ dự án: *"giữ nguyên đã tạm tôi sẽ xây dựng tập trung vào trade m15 trước"*.
- **Giữ nguyên:** SL / TP / R:R / Risk / đòn bẩy hiển thị (RISK-*, LEV-*), Signal (SIGNAL-*), Telegram (TG-*), nguồn dữ liệu Binance, dashboard, M15-001…004.
- **Giới hạn:** chỉ phát tín hiệu, không đặt lệnh (DEC-ARCH-002). Backtest chỉ là mô phỏng, không kết luận lợi nhuận (GEN-05, BT-008).

## 1. Rule V1.1 không còn áp dụng cho M15

Với M15, các rule sau được thay bằng TL2-001…020:

- SWING-001…023 (ZigZag ATR hai cấp);
- DOW-11…22 (FSM có TRANSITION);
- TREND-001…011;
- ENTRY-001…013 (ba nguồn vùng, hết hạn 12 nến).

Chúng **vẫn LOCKED cho H1/H4**. Văn bản các rule này không bị sửa.

Risk vẫn chạy nguyên code. Riêng các khái niệm "pivot Structural", "Protected HL/LH", "setup creation" và "leg" trong RISK-001/009/011/015/017 được ánh xạ sang cấu trúc mới, xem TL2-020.

## 2. Swing theo thân nến (TL2-001…004)

- **TL2-001:** Body High = max(Open, Close), Body Low = min(Open, Close). Không dùng ATR và không dùng râu để tìm swing.
- **TL2-002:** Swing high tại nến j khi Body High[j] lớn hơn **hẳn** Body High của nến j−1 và nến j+1, so ở độ chính xác tick (giá được chuẩn hóa về tick trước khi so). Swing low đối xứng theo Body Low. Hai thân bằng nhau thì không có swing.
- **TL2-003:** Swing j được xác nhận khi nến j+1 đóng. Nến cuối cùng (chưa có nến bên phải) không bao giờ là swing. Mỗi swing lưu cả giá thân (dùng cho Dow và đường) và giá râu (dùng cho Risk).
- **TL2-004:** Swing gộp thành dãy xen kẽ đỉnh/đáy. Gặp hai swing cùng loại liên tiếp thì giữ swing cực trị hơn; nếu bằng nhau thì giữ swing sau. Lời chủ dự án: *"Gộp thành dãy xen kẽ"*.

## 3. Dow đơn giản (TL2-005…008)

- **TL2-005:** Mỗi swing được gắn nhãn HH/HL/LH/LL bằng cách so với swing cùng loại liền trước trong dãy. Có ba trạng thái:
  - UP: đỉnh cuối là HH và đáy cuối là HL;
  - DOWN: đỉnh cuối là LH và đáy cuối là LL;
  - NEUTRAL: các trường hợp còn lại.

  Không có trạng thái TRANSITION. Một khi đã UP, trend giữ UP cho tới khi bị phá theo TL2-007, kể cả khi xuất hiện một LH.
- **TL2-006:** Protected HL là đáy dẫn tới HH mới nhất, tức đáy đứng ngay trước HH đó trong dãy. Protected LH đối xứng: đỉnh đứng ngay trước LL mới nhất. Mỗi khi có HH (LL) mới, mốc này được cập nhật.
- **TL2-007:** Dow bị phá chỉ dựa trên giá đóng cửa:
  - UP bị phá khi Close < Protected_HL × (1 − p);
  - DOWN bị phá khi Close > Protected_LH × (1 + p).

  p = `trendline_strategy.dow_break_pct`, mặc định 0,001 (0,1 %), cấu hình được. Mức Protected là giá **thân** của swing.
- **TL2-008:** Sau khi bị phá, trend về **NEUTRAL**, không bao giờ nhảy thẳng sang chiều ngược. Trend mới chỉ hình thành khi có cấu trúc HH+HL (LH+LL) mà swing hoàn tất được xác nhận **sau** nến phá.

## 4. Trendline A-B-C-D (TL2-009…011)

- **TL2-009:** Đường tăng hình thành từ ba swing liên tiếp trong dãy: A (đáy), B (đỉnh), C (đáy), với C > A. Nến đầu tiên **đóng cửa** trên B (thân B, so strict theo tick) là D, và tạo đường A-C. Đường giảm đối xứng: A, C là đỉnh, C < A, D đóng cửa dưới B. Lời chủ dự án: *"chỉ cần phá được đỉnh là nối luôn 2 HL lại"*.
- **TL2-010:** Phương trình đường đi qua (chỉ số nến của A, thân A) và (chỉ số nến của C, thân C), trên trục chỉ số nến thực, và kéo dài về phía trước. Khi chạy realtime, x lấy giá trị lẻ theo thời gian trôi trong nến đang hình thành.
- **TL2-011:** Đường mới cùng chiều thay đường cũ: đường cũ chuyển **SUPERSEDED**. Lời chủ dự án: *"Đường mới thay đường cũ"*. Mỗi cặp (A, C) chỉ tạo đường một lần.

## 5. Vòng đời (TL2-012…016) — Prompt 22

- **TL2-012:** Một đường có bốn trạng thái: ACTIVE, WEAKENED, INVALIDATED, SUPERSEDED. INVALIDATED và SUPERSEDED là trạng thái cuối, đường không bao giờ được kích hoạt lại. Mỗi đường lưu:
  - id, chiều, tham chiếu A/B/C/D, phương trình;
  - thời điểm tạo, trạng thái;
  - lịch sử chuyển trạng thái, gồm thời điểm và lý do vô hiệu.
- **TL2-013:** **WEAKENED** khi một nến đã đóng có **toàn bộ thân** nằm phía bên kia đường. Râu xuyên qua đường không tính. Đường WEAKENED tạm dừng Entry nhưng Dow không đảo chiều. Lời chủ dự án: *"trend không bị phá khi nến xuyên thủng trend, trend chỉ bị phá khi cấu trúc bị phá"*.
- **TL2-014:** **INVALIDATED** khi Dow bị phá (TL2-007). Trên cùng một nến, việc phá Dow được xử lý **trước**, nên một nến vừa xuyên đường vừa phá Protected cho kết quả INVALIDATED, không phải WEAKENED. Đường đang sống cũng bị INVALIDATED khi Dow chuyển hẳn sang chiều ngược (`dow_opposite_direction`).
- **TL2-015:** Dựng lại đường:
  - Sau WEAKENED: một HL mới nằm dưới đường nhưng không phá Dow, cộng với việc giá phá đỉnh, tạo đường mới **từ C tới HL mới** (chính là TL2-009 với A = C cũ) và thay đường cũ. Lời chủ dự án: *"vẽ lại trend mới với HL mới tạo dưới trend nhưng không phá được dow"*, *"C đến HL mới"*.
  - Sau INVALIDATED: cần một A-B-C-D đầy đủ, ưu tiên chiều ngược lại.
- **TL2-016:** Entry chỉ được phép khi Dow cùng chiều với đường **và** đường đang ACTIVE (bảng đồng bộ của Prompt 22). Không bao giờ sinh đường ngược chiều Dow.

## 6. Thứ tự xử lý, chống repaint, Entry (TL2-017…019)

- **TL2-017:** Mỗi nến đóng được xử lý theo thứ tự cố định:
  1. phá Dow;
  2. swing được xác nhận, nhãn, trạng thái Dow, mốc Protected;
  3. các đường hiện có (Dow ngược chiều → INVALIDATED; thân vượt đường → WEAKENED);
  4. đường mới;
  5. lượt vào lệnh (arming).
- **TL2-018:** Không repaint và không nhìn trước:
  - chỉ đọc các nến đã đóng;
  - không có gì đã công bố tại nến i được phép đổi về sau;
  - trạng thái đường được lưu vào `trendlines.json` (thư mục runtime). Khi khởi động lại, nếu hình học hoặc lịch sử đã lưu không còn là phần đầu của lần chạy mới, phân tích bị chặn (`trendline_repaint:*`).
- **TL2-019:** Entry và chống trùng:
  - Dải chạm có nửa bề rộng h = max(0,10 × ATR14, 2 × spread, 2 × tick) (giống TREND-011), cố định tại lúc arming.
  - BUY chạm khi giá **Ask realtime** ≤ L + h. Giá xuyên qua dải vẫn tính là chạm (lời chủ dự án: *"giá xuyên qua dải đường là được tính là chạm"*). SELL chạm khi Bid ≥ L − h. Không chờ nến đóng.
  - Mỗi lượt arming cho tối đa một tín hiệu. Lần chạm đầu tiêu thụ lượt đó, dù Risk cho kết quả gì (SIGNAL-002).
  - **Reset:** cần một nến đã đóng, mở cửa từ lúc chạm trở đi, có toàn bộ thân nằm ngoài dải về phía giao dịch. Lời chủ dự án: *"Nến đóng xa hẳn dải"*.
  - Việc tiêu thụ được dựng lại từ Signal ledger, nên giữ nguyên sau khi khởi động lại.

## 7. Risk giữ nguyên (TL2-020)

`TlRiskEngine` dùng lại code của Risk Engine (`_validity`, `_prices`, `finish`), với cùng tham số, lý do loại, cách làm tròn và chi phí. Phần ánh xạ cấu trúc như sau:

- **Pivot Structural** (RISK-015, RISK-011, TP mở rộng): các swing thân của dãy, nhưng mang giá **râu**. Lời chủ dự án: *"sl đặt ngay dưới râu của đáy B (đáy Swing gần nhất với entry để xác nhận rằng nếu phá thì cũng đồng nghĩa dow cũng bị phá)"*. Buffer SL vẫn là max(0,25 × ATR14, spread, 2 × tick).
- **Protected dự phòng** (RISK-001): mốc Protected TL2-006.
- **Setup creation** (RISK-017, ATR14, cửa sổ 300 nến): là lúc arming của lượt vào lệnh.
- **`reference_candidate_id` / `zone_id`:** `<line_id>_a<n>`.

## 8. Backtest (Prompt 21 §9)

`scripts/15_backtest.py` dùng engine mới trên nến M15 đã đóng, theo **mô hình nến OHLC**:

- một nến được tính là chạm khi biên độ của nó với tới dải, tại giá đường khó chạm nhất trong nến;
- trạng thái dùng là trạng thái ở lúc đóng nến trước;
- lần chạm chỉ được biết ở lúc đóng nến.

Mô hình này **khác** với Entry realtime: thứ tự giá trong nến không biết được, và live cổng gửi chặn mọi lần chạm theo nến (BT-001…008).

## 9. Diễn giải của agent — PROPOSED (Q-115)

1. Protected = swing ngược loại đứng ngay trước HH/LL mới nhất trong dãy xen kẽ.
2. Trend mới sau khi phá cần swing hoàn tất được xác nhận sau nến phá.
3. Đường có thể sinh khi Dow NEUTRAL (nhưng không được vào lệnh), và không bao giờ sinh khi Dow ngược chiều. Dow chuyển hẳn sang chiều ngược thì đường INVALIDATED.
4. Nến outside bar: hai swing được xác nhận trên cùng một nến được đưa vào dãy theo thứ tự giữ cho dãy xen kẽ.
5. Phá B dùng close strict theo tick so với **thân** B, không có ngưỡng %.
6. Trên cùng một nến, cả hai chiều đều được thử tạo đường. Mỗi chiều có đường riêng, nên "ưu tiên chiều ngược" thực tế là: chiều ngược được vào lệnh ngay khi Dow xác nhận.
7. Reset: nến reset phải mở cửa từ lúc chạm trở đi.
8. Risk: setup creation = arming. Đỉnh tạo ra sau arming không được tính là cản trước 2R (giữ RISK-017 như cũ).
9. Live đọc giá mỗi 30 s (`quote.poll_interval_seconds`): một cú chạm rất nhanh giữa hai lần đọc có thể bị bỏ lỡ.
10. Code engine M15 cũ (V1.1) vẫn còn trong repo nhưng bot M15 không dùng tới.
11. Swing có thân bằng swing cùng loại liền trước (so theo tick) được gắn nhãn EH/EL. EH/EL không được tính là HH/HL hay LH/LL, nên không tạo trend.
