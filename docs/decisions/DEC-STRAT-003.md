# DEC-STRAT-003 — Cấu trúc Dow đã xác nhận cho M15: pullback ≥ 0,382, HL chỉ có khi phá đỉnh

- **Ngày:** 2026-12-06
- **Người quyết định:** chủ dự án, trong phiên làm việc (hình A-B-C-D xu hướng tăng; xu hướng giảm đối xứng).
- **Trạng thái:** **WITHDRAWN** từ 2026-12-06 bởi [DEC-STRAT-005](DEC-STRAT-005.md) (chủ dự án quay lại cấu trúc TL2 bản đầu). Trước đó: LOCKED (chủ dự án), diễn giải PROPOSED (Q-116, nay đóng).
- **Phạm vi:** chỉ khung **M15** (TL2). H1/H4 giữ nguyên V1.1.
- **Mốc trước khi sửa:** commit `885399b` (TL2 bản cũ; backtest 3 tháng BTCUSDT M15: 25 lệnh, win rate 32 %, PF 0,94).

## 1. Lời chủ dự án

- *"1 điểm chỉ xác nhận là HL khi từ điểm đó là chân sóng phá HH cũ (phá ở đây nghĩa là cần nến đóng cửa vượt đỉnh cũ). Phần này tôi đã chốt rồi."*
- *"Nguyên tắc kẻ trend rất đơn giản: chỉ cần xác định được 2 HL là nối 2 điểm đó vào là được. Chỉ kẻ trend AC khi xác nhận D."*
- Trả lời các câu hỏi của agent:
  - **A:** pullback tối thiểu tính theo tỉ lệ của sóng đẩy, dùng **0,382** (Fibonacci). *"Nếu không hồi đủ thì không tính là hồi và HL cũ vẫn ở A."*
  - **B:** A cũng phải là đáy đã xác nhận. Đáy đầu tiên của trend được xác nhận khi sóng từ đáy đó đóng cửa vượt đỉnh ngay trước nó (LH cuối).
  - **C:** "vượt đỉnh" = giá đóng cửa vượt **thân** B, như code cũ.
  - **D:** trạng thái Dow và Protected chỉ dùng pivot đã xác nhận theo định nghĩa trên.

## 2. Rule mới

| ID | Quy tắc |
|---|---|
| TL2-021 | Cấu trúc chỉ gồm các pivot **đã xác nhận**. Từ pivot xác nhận gần nhất Z, theo dõi: E = swing thân ngược loại cực trị nhất sau Z (đỉnh của sóng đẩy khi Z là đáy), và R = swing thân cùng loại với Z cực trị nhất sau E (đáy của pullback). Swing 3 nến (TL2-001…003) chỉ còn là ứng viên. |
| TL2-022 | Pullback chỉ được tính khi \|E − R\| ≥ **0,382** × \|E − Z\| (giá thân, LOCKED). Pullback nông hơn thì không tính là hồi: E bị gộp vào sóng đẩy, Z giữ nguyên (*"HL cũ vẫn ở A"*), và lần hồi sau được đo so với sóng từ Z tới đỉnh mới. |
| TL2-023 | Một nến **đóng cửa vượt thân** E (strict theo tick) xác nhận cùng lúc E (HH) và R (HL), khi đồng thời: R nằm trên Z (bull; bear đối xứng), pullback đạt TL2-022, và E vượt đỉnh đã xác nhận trước đó. Nến đó là D: đường A-C nối Z (A) với R (C), B = E. Thay TL2-004 và điều kiện tạo đường của TL2-009. |
| TL2-024 | Nhãn HH/HL/LH/LL so với pivot đã xác nhận cùng loại liền trước. UP = đỉnh xác nhận cuối là HH và đáy xác nhận cuối là HL (DOWN đối xứng). Protected HL = HL xác nhận gần nhất, tức Z (Protected LH đối xứng). Sửa TL2-005 và TL2-006. Đáy đầu tiên của trend (A) được xác nhận khi giá đóng cửa vượt đỉnh xác nhận ngay trước nó. |

Giữ nguyên: TL2-001…003, TL2-007 (phá Dow = Close vượt Protected ± 0,1 %), TL2-008, TL2-010…020.

## 3. Tác động

- Dow chuyển UP muộn hơn: ở nến D, chứ không còn ở lúc swing C vừa xác nhận.
- Protected = HL vừa được xác nhận (C), chứ không còn là đáy đứng trước HH mới nhất của dãy xen kẽ.
- Đường chỉ còn sinh từ một cặp HH + HL đã xác nhận, nên không còn đường nào sinh khi Dow NEUTRAL.
- Risk (TL2-020): "pivot Structural" giờ là các pivot đã xác nhận.
  - SL nằm dưới râu của HL đã xác nhận gần nhất (trước đây là đáy swing 3 nến gần nhất).
  - Đỉnh của sóng hiện tại khi chưa được xác nhận **không còn bị tính là cản** trước 2R (RISK-011). Cách đặt TP sẽ được chủ dự án làm lại ở prompt sau.
- `trendline_strategy.sequence` = `confirmed_by_close_beyond_extreme`, thêm `pullback_min_ratio: 0.382`. `params_hash` đổi, nên `trendlines.json` cũ không còn so sánh được (dữ liệu mới, không bị chặn).
- Chưa chạy backtest với rule mới.

## 4. Diễn giải của agent — PROPOSED (Q-116)

1. **Đảo chiều:** khi Close vượt Z theo đúng công thức TL2-007 (Z × (1 ∓ 0,1 %)), E được xác nhận một mình và trở thành Z mới. Trong một trend, Z chính là Protected, nên sự kiện này trùng với việc phá Dow. Đáy A đầu tiên (B của câu hỏi) được xác nhận đúng lúc phá LH cuối.
2. **Hồi về đúng hoặc dưới A (R ≤ Z) mà chưa phá Dow:** không phải HL, E bị gộp vào sóng, Z giữ nguyên.
3. **Tie:** E chỉ được thay khi có đỉnh **cao hơn hẳn** (theo tick); với R, đáy bằng nhau thì giữ đáy sau. Tỉ lệ 0,382 so bằng số thực, chỉ bỏ qua sai số làm tròn float, nên đúng 0,382 thì được tính.
4. **Swing đầu tiên của dữ liệu** là mốc khởi đầu (nhãn FIRST) để chạy warm-up.
5. **Sau khi đảo chiều:** E/R của sóng mới được dựng lại từ các swing đã xác nhận sau Z mới. Các nến đóng trước đó không được xét lại.
6. Trên một nến có thể xảy ra nhiều sự kiện liên tiếp (đảo chiều rồi xác nhận cặp), tối đa 4.
7. Trend mới sau khi phá vẫn cần sự kiện xác nhận ở nến **sau** nến phá (TL2-008).
