# Báo cáo nghiên cứu: tìm biến thể đạt WR ≥ 34 % ở R:R 1:4 (chủ dự án ủy quyền, 2026-12-06)

## 1. Yêu cầu

Chủ dự án giao toàn quyền:

- **Mục tiêu:** WR ≥ 34 % ở R:R 1:4, 10–20 lệnh/tháng mỗi mã.
- **Cách làm:** agent tự sửa các điểm nghi vấn của lý thuyết, backtest, đánh giá, rồi lặp lại.
- **Điểm dừng:** khi đạt mục tiêu, hoặc khi tối ưu thêm không còn ý nghĩa.

Ràng buộc vẫn giữ nguyên:

- dữ liệu chỉ từ data.binance.vision;
- không chạy bot, không đặt lệnh, không gửi Telegram;
- không push.

**Code production không đổi:** M15 vẫn theo DEC-STRAT-006, xem §6.

## 2. Phương pháp

**Công cụ:** `scripts/18_m15_lab.py`. Script tái hiện cấu trúc TL2 của `strategy/tl` trong một vòng lặp gọn, gồm:

- swing thân 3 nến, dãy xen kẽ;
- Dow UP/DOWN/NEUTRAL với Protected;
- đường A-B-C-D, arming/reset;
- mô hình chạm nến đóng.

**Đối chiếu với production** (`--check`, BTCUSDT 2025-12-05 → 2026-12-05):

| | Lab | Production |
|---|---|---|
| Đường | 634 tăng / 677 giảm | trùng khớp |
| Lần chạm | 1 071 | trùng khớp |
| Tỷ lệ Dow | NEUTRAL 23,9 % / UP 36,6 % / DOWN 39,6 % | trùng khớp |
| Thời gian chạy | 0,7 s | khoảng 170 s |

**Mô hình lệnh** (chung cho mọi biến thể):

- Khớp ở giá xấu nhất của dải entry.
- Phí taker 0,05 %/chiều, trượt giá 1 tick/chiều.
- R:R tính **net**: TP = entry + 4 × (rủi ro + phí) + phí. Vì vậy thắng = +4R, thua = −1R sau phí, và **WR hòa vốn = 20 %**.
- Nến chạm cả SL lẫn TP thì tính SL. Không tính TP trên nến vào lệnh.
- Mỗi lần chạm đầu tiên là một lệnh độc lập. Lệnh còn mở ở cuối kỳ bị loại.

**Chống overfit:**

1. **Vòng 1–2:** chọn trên năm chính (2025-12-05 → 2026-12-05, IS 70 %).
2. **Holdout lần 1:** năm trước (2025-01-05 → 2025-12-05), chạy toàn bộ lưới cấu hình.
3. **Vòng 3 trở đi:** dùng gộp 2 năm BTC để chọn, rồi kiểm tra chéo trên ETH, SOL, XRP, BNB cùng 2 năm.

Archive 2025 của các coin đó được tải thêm từ data.binance.vision.

## 3. Các vòng thử

Cột "Năm" cho biết kết quả được đo trên năm nào:

- **2026** = năm chính 2025-12-05 → 2026-12-05;
- **2025** = năm trước 2025-01-05 → 2025-12-05.

| Vòng | Giả thuyết (điểm nghi vấn) | Đã thử | Năm | Kết quả chính | Kết luận |
|---|---|---|---|---|---|
| 1 | Cách đặt SL, lọc khung lớn, độ rộng swing | TL2 M15 ở RR 4. SL: swing gần nhất / Protected / C / 2 ATR. Lọc H1 / H4 / H1+H4. Swing 3 / 5 / 7 / 11 nến | 2026 | TL2 gốc: **WR 12,2 %, PF 0,56**, khoảng 80 lệnh/tháng. Swing 7 nến: WR 19–21 % | Swing 3 nến quá nhiễu; SL sát làm phí chiếm phần lớn R |
| 2 | Khung cơ sở lớn hơn, SL tối thiểu theo % giá | 936 cấu hình: khung 15m / 30m / 1h × swing × SL × khung lớn (H1 / H4 / D1) × SL tối thiểu 0 / 0,4 / 0,7 / 1 % | 2026 | Tốt nhất: 30m, SL ≥ 0,7–1 %, đạt **WR 37–39 %, PF 2,5**, khoảng 8 lệnh/tháng | Cần kiểm tra holdout |
| 2-holdout | Cùng 936 cấu hình | — | 2025 | Biến thể tốt nhất **tụt xuống WR 21 %**. Tương quan thứ hạng PF giữa 2 năm chỉ **0,18** | Phần lớn là may mắn chọn lọc. Quy luật còn đứng: 30m + biến động cao luôn tốt hơn |
| 3 | Tinh chỉnh nhóm 30m | 1 800 cấu hình: SL 1,5–3 ATR × SL tối thiểu × khung lớn × kiểu vào (chạm / đóng nến xác nhận) × lần chạm đầu × giới hạn số đỉnh | Cả 2 năm | Vùng ổn định: WR năm tệ hơn 27–30 %, năm tốt hơn 30–36 %, PF 1,5–2,2. Không biến thể nào ≥ 34 % ở cả hai năm khi có ≥ 8 lệnh/tháng | Có edge thật nhưng thấp hơn mục tiêu |
| 4 | Ngưỡng biến động dùng được cho mọi mã | ATR/giá tuyệt đối, hoặc ATR / trung vị ATR 30 ngày (tương đối), trên 5 coin | Cả 2 năm | Ngưỡng tương đối ≥ 1,0: năm 2025 trung vị WR 25 %, năm 2026 trung vị WR 32 %. Ngưỡng ≥ 1,4–1,6 cho WR 38–40 % ở năm 2026 nhưng chỉ 2–4 lệnh/tháng, và năm 2025 chỉ 22–25 % | Năm 2026 thuận lợi cho mọi mã (yếu tố chu kỳ) |
| 5 | Vào lệnh khi phá cấu trúc (đóng cửa vượt B) thay vì chờ giá hồi | 480 cấu hình, 3 coin | Cả 2 năm | WR 20–25 %, PF 1,0–1,3 | Kém hơn vào lệnh khi giá hồi chạm trendline, loại |
| 6 | Bộ lọc có cơ sở lý thuyết | Phiên EU/US/Á, bỏ cuối tuần, độ dốc đường, H1+D1, lần chạm đầu, số đỉnh của xu hướng; 5 coin | Cả 2 năm | Bộ lọc nào nâng WR cũng cắt số lệnh xuống 3–7/tháng và không giữ được ở cả hai năm | Lọc thêm chỉ là khớp dữ liệu |

## 4. Kết quả tốt nhất: ứng viên "TL2-30m-H1-Vol" (từ DEC-STRAT-007: **Trendline V1**)

Chủ dự án đã lưu ứng viên này với tên **Trendline V1**: đặc tả đóng băng, hằng số `TRENDLINE_V1`, xem [DEC-STRAT-007](decisions/DEC-STRAT-007.md). Bản này chưa được triển khai vào bot.

**Luật** (tái lập: `python scripts/18_m15_lab.py`):

1. **Cấu trúc:** TL2 nguyên bản (swing thân 3 nến, Dow, Protected, đường A-B-C-D, chạm dải 0,10 ATR), chạy trên **nến 30 phút** thay vì 15 phút.
2. **Lọc xu hướng:** chỉ vào lệnh khi **Dow H1** (cùng thuật toán, tính trên nến H1 đã đóng) cùng chiều.
3. **Lọc biến động:** ATR14 30m ≥ trung vị ATR14 của 30 ngày trước, tức thị trường đang biến động trên mức bình thường.
4. **SL:** 2,5 × ATR14 tính từ giá vào. Không dùng swing gần nhất, vì SL đó quá sát so với phí.
5. **TP:** net 4R. Không dùng rule cản trước 2R.

**Kết quả ở RR 1:4** (phí 0,05 %/chiều):

| Mã | Năm | Lệnh | Lệnh/tháng (min–max) | WR | PF | Net R | Max DD | Chuỗi thua dài nhất |
|---|---|---|---|---|---|---|---|---|
| **BTCUSDT** | 2025 | 155 | 12,9 (4–26) | **25,8 %** | 1,39 | **+45R** | 32R | 19 |
| **BTCUSDT** | 2026 | 157 | 12,1 (3–27) | **31,8 %** | 1,87 | **+93R** | 50R | 29 |
| ETHUSDT | 2025 | 175 | 14,6 (0–25) | 25,1 % | 1,34 | +45R | 25R | 25 |
| ETHUSDT | 2026 | 156 | 12,0 (2–17) | 23,7 % | 1,24 | +29R | 41R | 31 |
| SOLUSDT | 2025 | 142 | 11,8 (4–21) | 16,2 % | 0,77 | −27R | 27R | 16 |
| SOLUSDT | 2026 | 138 | 10,6 (0–19) | 31,9 % | 1,87 | +82R | 18R | 18 |
| XRPUSDT | 2025 | 170 | 14,2 (1–29) | 19,4 % | 0,96 | −5R | 36R | 29 |
| XRPUSDT | 2026 | 174 | 13,4 (2–27) | 32,8 % | 1,95 | +111R | 25R | 22 |
| BNBUSDT | 2025 | 176 | 14,7 (1–31) | 27,8 % | 1,54 | +69R | 29R | 29 |
| BNBUSDT | 2026 | 163 | 12,5 (1–21) | 19,6 % | 0,98 | −3R | 65R | 35 |
| **Tổng 10 mã-năm** | | **1 606** | khoảng 13 | **25,5 %** | | **+439R** (+0,27R/lệnh) | | |

**So sánh trên cùng dữ liệu và mô hình lệnh:**

| Biến thể | Lệnh (10 mã-năm) | WR | Net R | R/lệnh |
|---|---|---|---|---|
| TL2 M15 gốc, RR 1:4 | 10 648 | 15,8 % | −2 258R | −0,21 |
| Ứng viên, RR 1:2 | 1 606 | 35,3 % | +95R | +0,06 |
| Ứng viên, RR 1:3 | 1 606 | 30,0 % | +318R | +0,20 |
| **Ứng viên, RR 1:4** | 1 606 | 25,5 % | **+439R** | **+0,27** |

Lưu ý ở RR 1:4:

- Thời gian giữ lệnh trung vị khoảng 12–24 giờ.
- Có lúc 6–10 lệnh cùng mở trên một mã.
- Chuỗi thua dài nhất 16–35 lệnh.

## 5. Đánh giá

- **Mục tiêu WR ≥ 34 % ở RR 1:4 không đạt.** Không có mã-năm nào đạt; cao nhất là 32,8 % (XRP 2026). Trên BTC đạt 25,8 % / 31,8 %.
- **Số lệnh đạt mục tiêu:** khoảng 12–15 lệnh/tháng mỗi mã.
- **Có edge, nhưng không ổn định giữa các mã và các năm:**
  - BTC và ETH có lãi ở cả 2 năm.
  - Tổng 10 mã-năm có PF khoảng 1,4, trong đó 7/10 dương.
  - 2026 tốt hơn 2025 ở 3/5 mã.
- **Vì sao dừng:**
  1. Mọi bộ lọc nâng WR lên ≥ 34 % đều cắt còn 2–7 lệnh/tháng.
  2. Các biến thể WR cao nhất ở năm chính tụt 10–18 điểm ở holdout; tương quan thứ hạng giữa 2 năm chỉ 0,18.
  3. Với khoảng 150 lệnh/năm, sai số chuẩn của WR khoảng ±3,5 điểm, nên chênh lệch 1–3 điểm giữa các biến thể chỉ là nhiễu.

  Tối ưu thêm trên cùng dữ liệu chỉ cho con số đẹp hơn trên giấy, không phải edge.
- **Lý do edge xuất hiện** (có cơ sở, không phải tham số ngẫu nhiên):
  - khung 30m + swing 3 nến giảm nhiễu so với M15;
  - lọc Dow H1 là lọc đa khung kiểu Dow cổ điển;
  - chỉ giao dịch khi biến động cao, lúc xu hướng crypto có quán tính;
  - SL theo ATR đủ rộng để phí chỉ còn khoảng 0,1R.
- **Chưa kiểm chứng:**
  - entry realtime (mô hình nến đóng);
  - phí maker thay vì taker;
  - giới hạn số lệnh mở cùng lúc;
  - năm 2024 trở về trước;
  - trượt giá khi biến động mạnh.

## 6. Production

Không đổi code, config hay rule production: M15 vẫn là TL2 R:R 1:2 (DEC-STRAT-006).

Lý do không triển khai ứng viên: nó không đạt mục tiêu chủ dự án đặt ra. Việc triển khai cũng đổi khung thực thi (M15 → 30m), thêm lọc H1, SL theo ATR và lọc biến động, tức gần như một chiến lược mới.

Muốn dùng ứng viên này (Trendline V1, DEC-STRAT-007), chủ dự án quyết định qua Q-118.

## 7. Kiểm tra bổ sung: Trendline V1 – M1 Execution Replay (2026-12-06)

Script [scripts/22_trendline_v1_m1_replay.py](../scripts/22_trendline_v1_m1_replay.py) chạy lại Trendline V1 bằng nến M1. Cấu trúc vẫn dựng trên M30; M1 chỉ dùng để phát hiện lần chạm, giá vào, SL và TP. V1 không đổi.

- Tổng 10 mã-năm: M30 có 1 606 lệnh, WR 25,5 %, +439R. M1 có 1 680 lệnh, WR 25,7 %, +475R.
- Chỉ đổi cách thoát lệnh sang M1 thì kết quả không khác.
- Khác biệt đến từ cách phát hiện chạm: M1 thấy thêm khoảng 4,6 % lệnh, vì giá đường trong nến được nội suy theo từng phút.
- V1 giữ được edge khi kiểm tra bằng M1. Chi tiết ở [TEST_REPORT.md](TEST_REPORT.md) mục 2026-12-06.
