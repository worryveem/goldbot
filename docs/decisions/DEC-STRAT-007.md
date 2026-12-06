# DEC-STRAT-007 — Lưu biến thể TL2-30m-H1-Vol với tên "Trendline V1"

- **Ngày:** 2026-12-06
- **Người quyết định:** chủ dự án: *"hãy lưu lại bản trendline này commit lại và từ giờ gọi đó là bản trendline v1"*.
- **Trạng thái:** **LOCKED (chủ dự án)** cho phần đặt tên và đóng băng đặc tả. **Chưa triển khai** vào bot.
- **Phạm vi:** biến thể nghiên cứu. Bot không đổi: M15 vẫn chạy TL2 R:R 1:2 (DEC-STRAT-006), H1/H4 vẫn chạy V1.1.

## 1. Quyết định

Biến thể tốt nhất của đợt nghiên cứu ủy quyền ngày 2026-12-06 ([TEST_REPORT_M15_LAB.md](../TEST_REPORT_M15_LAB.md), tên nghiên cứu "TL2-30m-H1-Vol") từ nay gọi là **Trendline V1**.

Đặc tả dưới đây được **đóng băng**. Đổi bất kỳ giá trị nào sẽ tạo ra một biến thể khác, không phải Trendline V1.

| Thành phần | Trendline V1 |
|---|---|
| Khung chạy | Nến **30 phút**, gộp từ nến 15m của data.binance.vision |
| Cấu trúc | TL2 nguyên bản (TL2-001…018): swing thân 3 nến (`width` 1), dãy xen kẽ, Dow UP/DOWN/NEUTRAL, Protected, break 0,1 %, đường A-B-C-D, arming / reset |
| Dải chạm | max(0,10 × ATR14, 2 × tick), chạm theo mô hình nến đóng |
| Lọc xu hướng | Dow **H1** (cùng thuật toán, tính trên nến H1 đã đóng) phải cùng chiều |
| Lọc biến động | ATR14 30m ≥ **trung vị ATR14 của 30 ngày** trước (`vol_ratio_min` 1,0) |
| Giá vào | Giá xấu nhất của dải chạm |
| SL | **2,5 × ATR14** từ giá vào (`stop` = `atr`) |
| TP | **Net 4R**: TP = entry + 4 × (khoảng SL + phí) + phí, nên thắng là +4R và thua là −1R sau phí; WR hòa vốn 20 %. Không dùng rule cản trước 2R |
| Phí | Taker 0,05 %/chiều + trượt giá 1 tick/chiều |
| Thoát lệnh | Nếu cùng nến chạm cả hai thì tính SL trước; không TP trên nến vào; nến mở vượt SL thoát ở giá mở |
| Số lệnh | Mỗi lần chạm đầu là một lệnh độc lập; không giới hạn số lệnh mở cùng lúc |

Nguồn sự thật: hằng số `TRENDLINE_V1` trong [scripts/18_m15_lab.py](../../scripts/18_m15_lab.py). Git tag cục bộ `trendline-v1` trỏ vào commit lưu bản này. Tag không được push.

## 2. Kết quả khi đóng băng

Lệnh tái lập: `python scripts/18_m15_lab.py`, đọc dữ liệu từ data.binance.vision. Kết quả ghi vào `artifacts/reports/backtest/m15_lab_trendline_v1_20250105_20261205.json`.

Chạy lại ngày 2026-12-06 sau khi đổi tên: số liệu trùng với báo cáo nghiên cứu.

| Mã | 2025: lệnh / WR / PF / net | 2026: lệnh / WR / PF / net |
|---|---|---|
| BTCUSDT | 155 / 25,8 % / 1,39 / +45R | 157 / 31,8 % / 1,87 / +93R |
| ETHUSDT | 175 / 25,1 % / 1,34 / +45R | 156 / 23,7 % / 1,24 / +29R |
| SOLUSDT | 142 / 16,2 % / 0,77 / −27R | 138 / 31,9 % / 1,87 / +82R |
| XRPUSDT | 170 / 19,4 % / 0,96 / −5R | 174 / 32,8 % / 1,95 / +111R |
| BNBUSDT | 176 / 27,8 % / 1,54 / +69R | 163 / 19,6 % / 0,98 / −3R |

Tổng 10 mã-năm: 1 606 lệnh, WR 25,5 %, +439R (+0,27R/lệnh), khoảng 13 lệnh/tháng mỗi mã. Mục tiêu WR ≥ 34 % chưa đạt.

## 3. Phân biệt tên

- **Trendline V1**: biến thể này.
- **Trendline Engine V1.1** (Context 05, `strategy/trendline/`, TREND-xxx): engine của H1/H4. Không liên quan đến Trendline V1.
- **TL2 / Trendline Strategy V2** (DEC-STRAT-002, `strategy/tl/`, TL2-xxx): chiến lược M15 bot đang chạy. Trendline V1 dùng lại cấu trúc của TL2 nhưng thay khung, bộ lọc và SL/TP.

## 4. Chưa thuộc quyết định này

- *(Cập nhật 2026-12-06: đã triển khai thành chế độ M30 theo [DEC-STRAT-008](DEC-STRAT-008.md), chưa chạy; Q-118 đóng.)* Triển khai Trendline V1 vào bot vẫn là Q-118, mặc định không triển khai. Muốn triển khai cần một quyết định mới, viết code production trong `strategy/tl/` + Risk, test, và backtest lại bằng engine production.
- Chưa kiểm chứng:
  - entry realtime;
  - phí maker;
  - giới hạn số lệnh mở cùng lúc;
  - dữ liệu trước 2025.
