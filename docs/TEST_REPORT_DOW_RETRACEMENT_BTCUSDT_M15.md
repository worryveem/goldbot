# Backtest Dow Pullback (Dow + mức hồi, lệnh LIMIT) – BTCUSDT M15

Ngày chạy: 2026-12-06. Đây là nghiên cứu, chỉ mô phỏng: không đặt lệnh, không gửi Telegram, không bật bot, không gọi API Binance. Code production không đổi.

- Script: `scripts/16_dow_pullback_backtest.py`
- Kết quả chi tiết, có danh sách từng lệnh: `artifacts/reports/backtest/btcusdt_m15_dow_pullback_20251205_20261205.json`

## 1. Dữ liệu

| | M15 | M1 (dùng để mô phỏng khớp lệnh) |
|---|---|---|
| Nguồn | data.binance.vision, USDⓈ-M Futures BTCUSDT | data.binance.vision, USDⓈ-M Futures BTCUSDT |
| Phân tích (UTC) | 2025-12-05 00:00 → 2026-12-05 00:00, nến cuối mở lúc 2026-12-04 23:45 | cùng khoảng |
| Khởi động Dow (không giao dịch) | từ 2025-11-14 00:00 (21 ngày) | – |
| Số nến / kỳ vọng | 37 056 / 37 056 (gồm cả khởi động) | 525 600 / 525 600 |
| Thiếu / trùng / trùng mâu thuẫn / lệch lưới thời gian / OHLC sai | 0 / 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 / 0 |
| High/Low M15 so với M1 gộp | – | khớp hoàn toàn (0 lệch) |

- **Vì sao dữ liệu dừng ở 2026-12-05 00:00 UTC, không đến nến M15 đóng gần nhất:** lúc chạy, archive ngày 2026-12-05 chưa được data.binance.vision công bố (HTTP 404). Lấy các nến còn thiếu thì phải gọi API Binance, mà theo quy định của dự án thì chỉ dùng data.binance.vision. Vì vậy dữ liệu dừng ở archive mới nhất, chỉ gồm nến đã đóng.
- Cả ba phiên bản A, B, C dùng chung một tập dữ liệu và chung một lần chạy Dow.

## 2. Logic đã dùng

**Phần dùng lại của repo**
- **Dow:** `strategy/tl` TlMachine, tức Dow M15 hiện tại.
  - Swing thân 3 nến (Body High = max(O,C), Body Low = min(O,C)), chỉ xác nhận khi nến bên phải đã đóng.
  - UP = HH + HL, DOWN = LH + LL, còn lại là NEUTRAL.
  - Protected HL/LH = swing dẫn tới HH/LL mới nhất.
  - Dow bị phá khi giá đóng cửa vượt Protected ± 0,1 %.
  - Không sửa dòng nào và không dùng dữ liệu tương lai (trạng thái tại nến k chỉ dùng các nến đã đóng đến k).
- **TP và cỡ lệnh:** dùng hàm production `CostModel` và `plan_targets` (Risk Engine).
  - TP = TP_2R net. Theo RISK-012, TP được kéo dài tới mức cản kế tiếp nếu đạt ≥ 2,5R, tối đa 4R.
  - TP được tính với cấu hình phí production (0,05 %/chiều + 1 tick trượt giá).
  - 1R = rủi ro net production. Cỡ lệnh = 5 USDT / R (`target_loss_usdt`).
- **Entry Engine V1.1 (CORRECTION_ZONE, `latest_impulse`):** không gọi trực tiếp được, vì engine này gắn với Swing ZigZag ATR và Dow V1.1 (khung H1, swing khác hẳn swing thân 3 nến). Tôi chỉ dùng lại định nghĩa các mức 1/3, 1/2, 2/3.

**Sóng chính và lệnh chờ**
- Một **tín hiệu** là một lần Dow xác nhận HH mới trong xu hướng UP (hoặc LL mới trong xu hướng DOWN), với Protected là swing dẫn tới HH/LL đó.
- L = HH − Protected HL (hoặc Protected LH − LL), tính theo **giá thân nến**, vì Dow của repo dùng giá thân.
- Mức vào: A = HH − L/3, B = HH − L/2, C = HH − 2L/3 (chiều SELL đối xứng). Giá được làm tròn về tick theo hướng ra xa thị trường.
- Lệnh LIMIT được tạo lúc nến xác nhận đóng cửa. Nếu giá đóng cửa đã vượt qua mức vào thì lệnh sẽ khớp ngay như lệnh market, nên không tạo, và được đếm là "mức vào đã bị vượt khi tạo".
- SL = Protected HL/LH (giá thân), không cộng buffer, không dùng ATR.

**Mô phỏng khớp lệnh trên M1, theo hướng bảo thủ**
- Lệnh chờ chỉ được xét trên các nến M1 mở từ lúc lệnh được tạo trở đi.
- **Khớp:** giá phải đi xuyên qua mức vào ít nhất 1 tick (BUY: Low ≤ Entry − 0,1). Chỉ chạm đúng mức vào thì không tính là khớp. Giá khớp luôn bằng giá limit, không tính trường hợp khớp được giá tốt hơn. Phí maker 0,02 %.
- **SL:** lệnh stop-market, kích hoạt khi Low ≤ SL (BUY). Thoát ở SL − 1 tick, hoặc ở giá mở cửa nếu giá nhảy qua SL. Phí taker 0,05 %.
- **TP:** lệnh limit chờ sẵn, cần giá xuyên qua mức TP. Phí maker 0,02 %.
- **Cùng một nến M1:**
  - SL trúng ngay trên nến khớp lệnh thì vẫn tính lỗ.
  - TP không bao giờ được tính trên nến khớp lệnh.
  - Nếu cả SL và TP cùng nằm trong một nến M1 thì tính SL trước.

**Quản lý lệnh**
- Mỗi phiên bản chỉ có tối đa 1 lệnh chờ và 1 vị thế mở. Không DCA, không nhồi lệnh, mỗi sóng tối đa 1 lệnh.
- Khi đang có vị thế mở, sóng mới bị bỏ qua.
- **Lệnh chờ bị hủy khi:** có HH/LL mới (sóng đổi), Dow chuyển NEUTRAL hoặc đổi hướng, hoặc giá chạm Protected.
- Lệnh chờ không có thời hạn, vì TL2 hiện không có quy tắc hết hạn. Thời gian tồn tại của từng lệnh được ghi lại.

**SL và Dow invalidation (mục 6 của yêu cầu)**
- Trong backtest, khi giá chạm Protected (tức SL), Dow được coi là NEUTRAL theo hướng đó: đóng vị thế, hủy lệnh chờ.
- Sau đó chỉ được đặt lệnh mới khi xuất hiện một sóng mới có Protected được xác nhận **sau** thời điểm bị phá. Cách này tương ứng TL2-008: xu hướng mới cần cấu trúc hình thành sau điểm phá.
- Ngưỡng 0,1 % của production chỉ còn dùng cho trạng thái Dow nội bộ của TlMachine. Logic production không bị sửa.

**Rule production không áp dụng, nêu rõ ở đây**
- **RISK-011 (cản trước 2R):** với lệnh vào hồi, đỉnh HH luôn nằm giữa giá vào và TP. Nếu áp dụng, rule này sẽ loại toàn bộ lệnh, nên không dùng.
- **SL tối đa 4 ATR (RISK-008):** không dùng để loại lệnh. Kết quả khi có áp dụng rule này được ghi ở mục 4; khác biệt không đáng kể.

## 3. Kết quả (tất cả đã trừ phí)

| Chỉ số | A: 1/3 | B: 1/2 | C: 2/3 |
|---|---:|---:|---:|
| Total Signals (HH/LL mới được xác nhận) | 1 450 | 1 450 | 1 450 |
| Pending Orders (lệnh chờ đã tạo) | 539 | 847 | 1 082 |
| Filled Orders | 382 | 538 | 632 |
| Unfilled Orders | 157 | 309 | 450 |
| Cancelled Orders | 157 | 308 (+1 còn chờ cuối kỳ) | 449 (+1 còn chờ cuối kỳ) |
| BUY / SELL | 185 / 197 | 257 / 281 | 306 / 326 |
| Win Rate | 26,7 % | 22,9 % | 20,4 % |
| Profit Factor | 0,85 | 0,74 | 0,70 |
| Expectancy (R) | −0,102 | −0,184 | −0,214 |
| Net Profit (USDT) | −195,5 | −493,7 | −676,1 |
| Max Drawdown (R) | 47,4 | 112,2 | 145,8 |
| Max Drawdown (USDT) | 236,8 | 561,0 | 729,1 |
| Average R (thắng / thua) | +2,21 / −0,94 | +2,28 / −0,91 | +2,40 / −0,88 |
| Average Trades / Week | 7,3 | 10,3 | 12,1 |
| Total Fees (USDT / R) | 216,3 / 43,3R | 463,8 / 92,8R | 749,1 / 149,8R |
| Phí trung bình mỗi lệnh | 0,11R | 0,17R | 0,24R |
| Consecutive Losses (dài nhất) | 12 | 14 | 19 |
| **Trước phí:** Expectancy / PF | +0,011R / 1,02 | −0,011R / 0,98 | +0,023R / 1,05 |
| Nửa đầu / nửa sau kỳ: Expectancy | −0,12 / −0,08 | −0,18 / −0,18 | −0,23 / −0,20 |
| SL trung vị (theo ATR14) | 1,94 | 1,22 | 0,73 |
| Kiểu thoát (SL / TP / SL ngay nến khớp) | 279 / 102 / 1 | 411 / 123 / 4 | 477 / 129 / 26 |
| Kiểu TP (2R / kéo dài / chạm trần 4R) | 309 / 55 / 18 | 382 / 95 / 61 | 403 / 133 / 96 |

**Vì sao số lệnh chờ ít hơn số tín hiệu**

| Lý do | A | B | C |
|---|---:|---:|---:|
| Mức vào đã bị vượt khi tạo lệnh | 282 | 212 | 171 |
| Bỏ qua vì đang có vị thế mở | 578 | 320 | 120 |
| Bỏ qua vì Protected vừa bị phá (Dow coi là NEUTRAL) | 49 | 68 | 73 |

**Kiểm tra độ đúng**
- Toàn bộ 1 552 lệnh đã được dò lại trên M1 với 4 điều kiện:
  - lệnh khớp sau thời điểm tạo;
  - giá không xuyên qua mức vào trước lúc khớp;
  - nến khớp có xuyên qua ít nhất 1 tick;
  - giữa lúc khớp và lúc thoát không có nến M1 nào chạm SL/TP mà bị bỏ sót.
- Kết quả: 0 lệnh sai.
- Chạy lại lần hai cho ra đúng các số trên.

## 4. Phân tích

**1. Lệnh chờ không khớp.** A có 157 lệnh (29 %), B có 309 (36 %), C có 450 (42 %).
- Toàn bộ số này bị hủy vì xuất hiện sóng mới (HH/LL mới) trước khi giá hồi tới mức vào.
- Không có lệnh nào bị hủy vì Dow chuyển NEUTRAL hoặc vì giá chạm Protected. Lý do: muốn tới Protected thì giá phải đi qua mức vào trước, nên lệnh đã khớp từ trước đó.
- Chỉ 1–3 lệnh mỗi phiên bản có lúc chạm đúng mức vào mà chưa xuyên qua. Vì vậy cách tính khớp bảo thủ hầu như không làm thay đổi kết quả.

**2. Tỷ lệ khớp tốt nhất là A (1/3): 71 %.** B đạt 64 %, C đạt 58 %.
- Thời gian chờ trung vị đến khi khớp: 0,8 / 1,5 / 2,1 nến M15.
- Lệnh bị hủy thì đã chờ khoảng 7–8 nến.

**3. Chất lượng điểm vào: không mức nào có lợi thế.**
- Trước phí, kỳ vọng của cả ba nằm trong khoảng ±0,02R (PF 0,98–1,05).
- Với 380–630 lệnh, sai số chuẩn khoảng ±0,06–0,07R, nên mức này coi như bằng 0.
- Hồi càng sâu thì SL càng hẹp (1,9 → 0,7 ATR). Kết quả là bị nhiễu quét SL nhiều hơn (win rate 26,7 % → 20,4 %), trong khi phí tính theo R lại tăng.

**4. Tần suất giao dịch:** A 7,3 lệnh/tuần, B 10,3, C 12,1. Hồi càng sâu thì lệnh khớp ít hơn, nhưng vị thế đóng nhanh hơn, nên bỏ qua ít sóng hơn.

**5. Ảnh hưởng của phí.** Tổng phí bằng 43R, 93R, 150R, gần bằng toàn bộ khoản lỗ (−39R, −99R, −135R).
- Dù vào lệnh bằng limit (maker), phí trung bình mỗi lệnh vẫn là 0,11–0,24R. Phần lớn đến từ phí taker khi chạm SL, cộng thêm SL hẹp.
- Hòa vốn ở mức thắng trung bình +2,2–2,4R cần win rate khoảng 27–30 %. Cả ba phiên bản đều thấp hơn.

**6. Rule SL tối đa 4 ATR:** nếu áp dụng thì A bỏ 18 lệnh (kỳ vọng −0,100R thay vì −0,102R), B bỏ 1 lệnh, C không đổi. Không đáng kể.

**7. Kết quả ổn định.** Nửa đầu và nửa sau kỳ đều âm ở cả ba phiên bản, nên kết quả âm không do một giai đoạn bất thường.

## 5. Kết luận

1. **Win rate tốt nhất:** A (1/3), 26,7 %. Vẫn thấp hơn mức hòa vốn khoảng 30 %.
2. **PF và Expectancy tốt nhất:** A, PF 0,85, −0,10R/lệnh. Phiên bản ít âm nhất, nhưng vẫn âm.
3. **Tần suất cao nhất:** C (2/3), 12,1 lệnh/tuần. Cũng là phiên bản lỗ nhiều nhất.
4. **Có phiên bản nào có lợi thế sau phí không?** Không. Cả ba âm sau phí, và trước phí cũng chỉ khoảng 0. Nghĩa là điểm vào ở mức hồi của sóng Dow trên BTCUSDT M15 không cho lợi thế thống kê. Phí làm kết quả âm rõ. Điều này khớp với các vòng nghiên cứu trước (TEST_REPORT, dòng 0–10): mọi kiểu điểm vào thử trên M15 đều có lợi thế trước phí gần 0.
5. **Có nên tiếp tục nghiên cứu Dow Pullback không?** Không nên tiếp tục ở dạng này trên M15, kể cả bằng cách thêm bộ lọc. Lý do: lợi thế trước phí bằng 0, nên bộ lọc chỉ chọn ngẫu nhiên một phần lệnh và dễ tạo ra kết quả đẹp giả. Nếu vẫn nghiên cứu, cần thay đổi yếu tố gốc (khung thời gian lớn hơn để phí chỉ còn phần nhỏ của R, hoặc nguồn lợi thế khác), và có tập dữ liệu kiểm tra riêng đặt trước.

Không phiên bản nào được chọn để thay chiến lược production. Rule LOCKED và cấu hình bot không đổi.
