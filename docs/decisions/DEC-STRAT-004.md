# DEC-STRAT-004 — Luật lệnh M15: R:R net ≥ 3, TP tại vùng kháng cự / hỗ trợ cũ, tối đa 4R

- **Ngày:** 2026-12-06
- **Người quyết định:** chủ dự án (hình A-B-C với vùng E), trả lời 4 câu hỏi của agent trong phiên.
- **Trạng thái:** **WITHDRAWN** từ 2026-12-06 bởi [DEC-STRAT-006](DEC-STRAT-006.md) (chủ dự án quay lại TL2 R:R 1:2). Trước đó: LOCKED (chủ dự án), diễn giải PROPOSED (Q-117, nay đóng).
- **Phạm vi:** chỉ khung **M15** (TL2). H1/H4 giữ nguyên RISK-004…006, RISK-011, RISK-012.

## 1. Lời chủ dự án

- *"Giả sử mình entry ở điểm C, sl ở dưới râu nến HL tức là điểm A. Thì giờ RR sẽ không cố định 1:2 nữa sẽ phải là 1:3 hoặc 1:4. Nếu 1/2 thì không báo lệnh. Về TP mình sẽ căn cứ vào 1 vùng E nào đó gần nhất trong quá khứ. Vùng này chính là vùng kháng cự cũ (có thể gọi là đỉnh), mình sẽ tp quanh vùng đấy."*
- Trả lời các câu hỏi của agent:
  1. **Entry:** C chỉ là ví dụ của một điểm chạm trendline bất kỳ (sau này có thể thử entry ở mức hồi 0,382). Giữ nguyên cách vào lệnh và SL hiện tại.
  2. **R:R:** R:R net tại TP ≥ 3, **không giới hạn trên**. Dưới 3 thì không báo.
  3. **Vùng E:** đỉnh cũ gần nhất **nằm trên B**. *"Vì mình đang dự đoán rằng nó sẽ phá đỉnh và hình thành sóng tăng nên không đặt tp ở HH cũ."*
  4. **Vị trí TP:** dưới mép thân của đỉnh cũ, tức TP = thân cao nhất của đỉnh E − 0,10 × ATR14.
- **Bổ sung cùng ngày (TL2-028):** *"Mặc dù mở tp không giới hạn nhưng vẫn ưu tiên RR 1:4, tức là nếu quá xa thì cứ theo tp cũng được."* Agent đề xuất và chủ dự án chọn **cách 1**: TP tại vùng E nhưng tối đa 4R; không có vùng E thì đặt TP ở 4R. Điều này thay câu trả lời 2 ("không giới hạn trên") và thay việc "không có vùng thì không báo".

## 2. Rule mới (M15)

| ID | Quy tắc |
|---|---|
| TL2-025 | Plan chỉ VALID khi R:R net tại TP ≥ **3,0** (phí + trượt giá như RISK-007/014). Với M15, rule này thay ngưỡng 2,0 của RISK-004. |
| TL2-026 | **Vùng TP** (BUY) = đỉnh đã xác nhận (TL2-021…024) gần nhất về giá có **thân cao hơn hẳn đỉnh sóng hiện tại**, tức thân cao nhất của các nến từ pivot SL (HL) tới nến trạng thái lúc chạm (đó là "HH cũ", không đặt TP ở đây). Tập đỉnh xét là tập RISK-009: đỉnh đã biết lúc tạo setup (arming), pivot nằm trong 300 nến gần nhất. Không có vùng → TL2-028. SELL đối xứng (đáy cũ gần nhất thấp hơn đáy sóng). |
| TL2-027 | **TP** = thân của vùng − 0,10 × ATR14 (BUY), hoặc + 0,10 × ATR14 (SELL). ATR14 lấy lúc arming. Làm tròn về phía entry (RISK-016). Không còn rule "cản trước 2R": RISK-005 và RISK-011 không áp dụng cho M15; RISK-006 và RISK-012 được thay bằng TL2-026…028. |
| TL2-028 | *(bổ sung, chủ dự án chọn cách 1)* TP tối đa **net 4R**: nếu TP của vùng xa hơn 4R thì TP = giá net 4R (`TP_4R_CAP`). Không có vùng nào vượt đỉnh sóng thì TP = giá net 4R (`TP_4R_NO_ZONE`). Giá 4R làm tròn về phía entry, nên R:R net thực tế ≤ 4. |

Giữ nguyên: entry (TL2-019), SL dưới râu HL/LH đã xác nhận gần nhất + buffer max(0,25 × ATR14, spread, 2 tick) (RISK-001/015), giới hạn SL 4 ATR, spread, làm tròn, phí, kiểm tra "SL/TP chạm trước entry" (RISK-017, với TP mới), đòn bẩy, Signal, Telegram.

## 3. Thay đổi kèm theo (sửa lỗi của DEC-STRAT-003)

Khi Dow đang NEUTRAL, một lần **đảo chiều** (đóng cửa vượt LH cuối) xác nhận đáy là LL. Nếu đỉnh cuối là LH thì đủ nhãn LH + LL, nên code cũ đặt Dow = DOWN đúng lúc giá vừa đảo lên. Nay chỉ một **cặp đỉnh/đáy được xác nhận** mới tạo trend: cặp tăng (HH + HL) cho UP, cặp giảm (LL + LH) cho DOWN. Đây cũng đúng với câu trả lời D của DEC-STRAT-003: UP chỉ có khi HL đã được xác nhận. Có test hồi quy.

## 4. Diễn giải của agent — PROPOSED (Q-117)

1. "Đỉnh sóng hiện tại" (B) = thân cao nhất từ nến pivot SL tới nến trạng thái lúc chạm. Mọi đỉnh nằm giữa entry và vùng E (kể cả B) không còn là lý do loại lệnh.
2. Vùng E được so bằng **thân**. Trường hợp hiếm: thân E chỉ nhỉnh hơn B một chút, nên TP = thân E − 0,1 ATR có thể nằm dưới B. Khi đó vẫn giữ E (R:R vẫn phải ≥ 3).
3. Tập đỉnh xét là các pivot **đã xác nhận** của cấu trúc, trong 300 nến M15 (khoảng 3 ngày, cửa sổ của RISK-009). Đỉnh cũ xa hơn 300 nến hoặc nằm trước điểm bắt đầu phân tích thì không được xét. Khi đó lệnh dùng TP 4R (TL2-028).
4. Với M15, trường `tp_2r_price` để trống, còn `tp_4r_price` là giá net 4R. `tp_rule` có ba giá trị: `TP_RESISTANCE_ZONE`, `TP_4R_CAP`, `TP_4R_NO_ZONE`. `extension_level` = vùng E (giá thân), `tp_ext_price` = TP của vùng trước khi giới hạn.
5. Chưa backtest với luật mới.
