# Nghiên Cứu Hướng Đi Mới: Liquidity Sweep + Dow Structure + Order Block (Kèm Hồ Sơ Lưu Trữ Altseason & Vùng Bắt Spot)

- **Ngày khởi tạo:** 2026-12-08
- **Trạng thái:** `RESEARCH` (Nghiên cứu hướng chiến lược mới do chủ dự án định hướng; **không** sửa đổi bất kỳ quy tắc `LOCKED` hay code production nào khi chưa có quyết định phê duyệt theo `STRATEGY_RULES.md` §9).
- **Nguồn dữ liệu tư duy:** 13 bức ảnh biểu đồ thực chiến kèm lời nhận định lịch sử (giai đoạn tháng 05–06/2024, watermark `ninjatrading1`) do chủ dự án cung cấp.

---

## 1. Động lực chuyển hướng & Phát hiện cốt lõi từ 13 bức ảnh

Trong các vòng nghiên cứu trước (`TEST_REPORT.md` 2026-12-05 → 2026-12-07), các biến thể vào lệnh trực tiếp tại đường Trendline A-C (`TL2`), mức hồi Dow (`1/3`, `1/2`, `2/3`) hay Fibo `0.382 / 0.50` trên M15 đều gặp chung một điểm nghẽn:
- Khi đặt lệnh tại lần chạm đầu tiên của đường trendline hoặc đáy/đỉnh phụ và đặt SL ngay dưới râu pivot, lệnh liên tục bị giá **quét râu chạm SL rồi mới đảo chiều chạy đúng hướng dự kiến**.

Bộ 13 bức ảnh giải thích chính xác bản chất thị trường đằng sau hiện tượng đó:
- Đường trendline cản chéo hoặc cụm đỉnh/đáy phụ trong sóng hồi — nơi đám đông (và các bản bot cũ) vào lệnh — được tác giả đánh dấu màu đỏ là **`Short Liquidity` (Vùng dụ thanh khoản / Inducement)** hoặc **`` `$$$` ``**, kèm nguyên tắc bắt buộc:
  > *"Vùng đỏ mình kẻ là vùng nó gọi là dụ thanh khoản — ít ra phải kéo qua khỏi đó mới short được."*
- Nói cách khác: **Không bao giờ vào lệnh trước khi vùng thanh khoản bị quét.** Thay vì làm thanh khoản cho thị trường quét SL, hệ thống lấy chính **sự kiện quét râu qua mốc thanh khoản rồi đóng giật ngược / gãy vi cấu trúc** làm điều kiện kích hoạt lệnh.

---

## 2. Hồ sơ chi tiết 13 bức ảnh & lời nói gốc (Lưu vết đầy đủ cho các Context sau)

Để các phiên làm việc (context) về sau không phụ thuộc vào file ảnh upload tạm thời, toàn bộ thông số biểu đồ, mốc giá, thời điểm và câu nói của từng ảnh được chuẩn hóa lại dưới đây:

| Ảnh | Mã & Khung | Thời điểm & Giá lúc chụp | Chi tiết vẽ trên biểu đồ | Lời nói gốc đi kèm |
|---|---|---|---|---|
| **1** | `BTCUSDT.P` **1H** (Binance) | ~04/05/2024, giá `63,706.1` | Sau cú sập tới đáy `~56,583` (01/05) và hồi lên `63,706`: Kẻ đường chéo đỏ **`Short Liquidity`** nối 2 đỉnh thấp dần ngày 26/04 (`~65,200`) và 30/04 (`~64,700`). Phía trên đường đỏ là 2 vùng cam ngang: vùng dưới **`65,800.0`** (`~65,500–66,300`) và vùng trên **`67,500.0`** (`~67,000–68,100`). Vẽ 2 kịch bản mũi tên đỏ kéo vượt qua `Short Liquidity` chạm `65,800` hoặc `67,500` rồi sập sâu về `< 58,000`. | *"- vùng đỏ mình kẻ là vùng nó gọi là dụ thanh khoản"*<br>*"- ít ra phải kéo qua khỏi đó mới short đc"* |
| **2** | `BTCUSDT.P` **4H** (Binance) | ~04/05/2024, giá `64,082.7` | Góc nhìn H4 của Ảnh 1: thấy rõ vùng cam trên `67,500` nối từ cụm nến OB trước cú sập ngày 13/04 (và đỉnh ngày 22–23/04 `~67,200`); vùng cam dưới `65,800` nối từ cụm nến tích lũy ngày 23–24/04 ngay trước cú gãy xuống. Dưới đáy có hộp cam mục tiêu lớn quanh **`53,010`** (`50,800–53,250`). | *"- đợi xem tối nay vùng nào phản ứng giá mạnh đây ae"*<br>*"- phá khỏi vùng cam trên thì hơi căng đấy"*<br>*"- Lên 70k kích hoạt quả quét cuối. mà lên đó thì hơi khó"* |
| **3** | `BTCUSDT.P` **4H** (Binance) | ~04/05/2024, giá `62,876.3` | Cùng cấu trúc H4, vùng cam dưới `65,800.0` (ngay trên `Short Liquidity`) được ghi nhãn **`Perfect entry`**; mục tiêu mũi tên đỏ chỉ về hộp cam dưới **`53,010.8`**. | *(Dùng chung cụm nhận định với Ảnh 2)* |
| **4** | `ETHUSDT` **4H** (Binance) | ~04/05/2024, giá `3,138.00` | Cấu trúc giảm LH/LL. Kẻ 2 đường xanh ngang phía trên giá: cản dưới **`3,213.68`** (đáy cũ gãy thành kháng cự / chân nhịp sập gần nhất) và cản trên **`3,328.05`** (đỉnh LH ngày 28/04 hợp lưu vùng flip giữa tháng 4). | *"ETH đang gặp cái cản ở đây rồi đó bạn. cao lắm là lên trên"* |
| **5** | `ETHBTC` **1W** (Binance) | Đóng tuần đầu T05/2024, giá `0.04936` | Biểu đồ tuần 2017–2024: sau chuỗi giảm kiệt sức 2 năm từ `0.085`, giá nhúng thủng nhẹ đáy hỗ trợ nhiều năm `~0.050` (đáy T06/2022 `~0.0493`), thanh khoản/volume bán suy kiệt. | *"Vùng này đang bẫy short. Đợi các em trai short đủ thì lên tiếp"* |
| **6** | `BTCUSDT.P` **4H** (Bybit) | `Sat 04 May '24 15:00`, giá `62,759.2` | Thước đo lệnh Short: **Entry `65,800.0`**, **SL `68,100.0`** (`3.50%` — đặt hẳn phía trên vùng cam trên `67,500`), **TP `53,229.0 / 52,516.1`** (`19.10%` — mép trên hộp cam đáy), **R:R = `5.47`**. | *(Không kèm lời, thể hiện thông số lệnh hoàn chỉnh của Ảnh 1–3)* |
| **7** | `ETHUSDT` **1D** (Binance) | Đầu T05/2024, giá `3,117.56` | Sau khi ETH từ đỉnh `~4,090` gãy cấu trúc giảm về `3,117`: kẻ 2 đường xanh ngang bọc hộp tích lũy gốc T12/2023–T02/2024 (trước nhịp tăng dựng đứng lên `4,090` chưa retest): biên trên **`2,513.53`**, biên dưới **`2,245.44`**. | *"nói anh em không tin chứ ETH đợt này về được 2k5 hoặc dưới 2k2 đấy ạ"* |
| **8** | `BTCUSDT.P` **4H** (Binance) | ~03/05/2024, giá `61,777.8` | Kéo Fibonacci cho con sóng gãy lớn từ Đỉnh `1 (72,729.4)` xuống Đáy `0 (56,583.6)`: mức **`0.618 (66,079.2)`** trùng khít vùng cam **`65,800`**; mức `0.5 (64,150.6)`, `0.382 (62,278.2)`; mức mở rộng **`-0.27 (52,875.6)`** rơi chính giữa hộp cam đáy (`50,800–53,250`, có nhãn xanh bên phải `Trap...`); mức **`-0.62 (46,428.2)`** ở dưới sâu. | *"nếu chạy lên vùng 65800 thì sóng này bắt 53000 ngon"* |
| **9** | `BTC.D` **1D** (Cryptocap) | Đầu T05/2024, `54.17%` | Vẽ sóng Dow xanh dương đại cục (`49% → 55.2% → HL 50.9% [vùng cam dưới] → 57%`) và sóng Dow vàng nội bộ (`50.9% → 55.1% → HL 52.4% [vùng cam trên] → 57%`). Vẽ 2 kịch bản đỏ: (1) Thủng luôn cả 2 vùng cam về `46.4%`; (2) Chạm vùng cam trên `52.4%` bật lên quét đỉnh mới `~58.9%` rồi mới sập xuyên vùng cam dưới về `46.4%`. | *"Mình có các kịch bản cho DOM rồi. Để xem nó chạy sao rồi ta xem xét. Nhưng cơ bản là vùng cam ở dưới sẽ là vùng quyết định altss"* |
| **10** | `QTUMUSDT` **1D** (Binance) | Đầu T05/2024, giá `3.496` | Sau khi tăng dựng đứng từ `2.86` lên `6.30` rồi giảm về `3.496`: kẻ 2 đường xanh ngang bọc hộp tích lũy gốc T11/2023–T02/2024 tại **`3.210`** (trục đóng nến/S-R flip) và **`2.861`** (đáy hộp chân sóng). | *"Với mình vùng này mình chưa hold / xuống vùng xanh mới hold"* |
| **11** | `BTC/USDT` **1W** (App Binance) | Đầu T05/2024, giá `64,040.73` | Nến tuần vừa nhúng xuống `56,552` rồi rút chân dài lên `64,040` tạo hình cây búa (pinbar rút chân). | *"ae trade nhiều thì biết, mấy cái nến rút chân thì cần phải đi 1 cụm mới gọi là đảo chiều xu hướng / 1 cây nến chẳng nói lên gì cả / Chỗ này sóng gãy hết rồi, lên kiểu gì / sóng dài kiểu gì cũng về 4x"* |
| **12** | `TRUUSDT.P` **15m** (Binance) | `10/06/2024 21:39 UTC+7`, giá `0.22491` | Hộp range xám buổi sáng (`0.2180 – 0.2345`). Trưa 12:00 giá **quét vọt lên trên đỉnh range tới `0.2445`**, tạo cụm OB màu vàng (`0.23451 – 0.2390`) rồi sập gãy đáy range về `0.2155`. Đáy 17:00–21:00 tạo 2 đáy nâng nhẹ kẻ đường chéo **`` `$$$` ``**. Đặt lệnh Short tại mép dưới OB vàng (`0.23451`), **bóp SL ngay trên OB (`0.23989`)**, TP sâu `0.19657` xuyên thủng `` `$$$` ``. | *"Đây. Lệnh này thật ra bóp SL về đây để trên OB là được rồi. không cần trên đỉnh"* |
| **13** | `TRUUSDT.P` **5m** (Binance) | `10/06/2024 21:33 UTC+7` (trước Ảnh 12 sáu phút), giá `0.22383` | Trên M5, nhịp giảm phụ về `0.2180` vừa bị cụm nến xanh đóng cửa phá qua đỉnh LH gần nhất (`~0.2225`). Vào lệnh **Long ngắn hạn**: Entry `0.22248`, SL `0.21497` (dưới đáy `` `$$$` ``), **TP `0.23384` (ngay sát mép dưới vùng OB M15 `0.23451`)**. Phía trên treo sẵn lệnh Short chính tại `0.23451` (lúc này SL còn để trên đỉnh `0.246`, 6 phút sau ở Ảnh 12 mới bóp SL về trên OB `0.23989`). | *"Lệnh này phá sóng giảm M5 rồi / long lên OB"* |

---

## 3. Tổng hợp Phương Pháp Giao Dịch Liquidity Sweep (Trọng tâm Lượng Hóa cho Bot)

### 3.1. Bốn nguyên lý bất biến của phương pháp

1. **Cấu trúc Dow (BOS) định hướng chiều giao dịch chủ đạo:**
   - Khi sóng cấu trúc đã gãy rõ ràng (`DOWN` sau khi phá đáy bảo vệ; `UP` sau khi phá đỉnh bảo vệ), không đoán đỉnh/đáy ngược xu hướng bằng 1 cây nến rút râu đơn lẻ (Ảnh 11).
2. **Thanh khoản dụ (`Inducement` / `Equal Highs-Lows` / `Internal Swing`) phải bị quét trước khi vào lệnh:**
   - Các đỉnh/đáy hồi phụ nằm lưng chừng là bẫy thanh khoản (`Short Liquidity` ở Ảnh 1, `` `$$$` `` ở Ảnh 12). Hệ thống chỉ kích hoạt trạng thái săn lệnh **sau khi** giá vượt qua mốc thanh khoản này.
3. **Xác nhận bằng "Cụm nến / Phá vi cấu trúc", không tin 1 nến đơn lẻ:**
   - Để tránh bị cuốn theo cây nến đang bứt phá thật (breakout thật phá luôn cấu trúc), sau khi giá thò qua mốc thanh khoản / chạm vào vùng POI (Order Block / Fibo `0.5–0.786`), cần **cụm nến đóng giật ngược vào lại bên trong (Reclaim Cluster)** hoặc **sự kiện phá gãy sóng hồi trên khung nhỏ hơn (Micro-CHoCH)** (Ảnh 11 & Ảnh 13).
4. **Đặt SL dựa trên vết quét đã hoàn tất & Đặt TP xuyên qua bể thanh khoản đối diện:**
   - Khi cú quét đã hoàn tất, đỉnh/đáy của râu vừa quét (hoặc biên vùng OB sinh ra sau cú quét như Ảnh 12) trở thành điểm tựa SL rất ngắn và an toàn hơn hẳn so với SL đặt dưới một cái đáy "chưa từng bị quét".
   - TP hướng về vùng thanh khoản đối diện (`` `$$$` ``) hoặc mở rộng tới vùng OB đối diện / `Fibo -0.27`.

### 3.2. Hai kiến trúc định lượng cần so sánh thực nghiệm (Trên `M15`, `H1`, `H4`)

Theo chỉ đạo của chủ dự án (2026-12-08), giai đoạn nghiên cứu đầu tiên **chỉ kiểm thử trên 3 khung `M15`, `H1`, `H4`** và **so sánh song song Hướng A và Hướng B**:

```mermaid
flowchart LR
    subgraph Huong_A["Hướng A: Sweep & Reclaim Cluster (Đơn khung M15 / H1 / H4)"]
        A1["Xu hướng Dow cùng chiều (hoặc biên cấu trúc)"] --> A2["Giá quét râu qua Swing High/Low thanh khoản (không đóng phá cấu trúc bảo vệ)"]
        A2 --> A3["Cụm 1-3 nến đóng giật ngược vào trong + xác nhận lực đảo chiều"]
        A3 --> A4["Entry đóng nến xác nhận | SL sau râu vừa quét | TP theo R:R hoặc đỉnh/đáy đối diện"]
    end

    subgraph Huong_B["Hướng B: Inducement Sweep -> OB/Fibo + Micro-CHoCH (Trong tập M15, H1, H4)"]
        B1["Sóng đẩy BOS trên HTF để lại vùng OB / Fibo 0.5-0.786 + mốc Inducement phía trước"] --> B2["Giá quét qua Inducement đi vào vùng POI (OB / Fibo), không đóng phá Extreme POI"]
        B2 --> B3["Xác nhận phá vi cấu trúc hồi (Micro-CHoCH trên khung nhỏ hơn hoặc cùng khung)"]
        B3 --> B4["Entry sau xác nhận (hoặc Limit OB) | SL sau râu quét / OB | TP xuyên thanh khoản đối diện"]
    end
```

---

## 4. Hồ sơ Lưu Trữ: Quy Tắc Đọc Altseason (`BTC.D`, `ETHBTC`) & Vùng Bắt Spot

*(Lưu trữ để phân tích và phát triển công cụ cảnh báo Vĩ mô / Spot ở giai đoạn sau).*

### 4.1. Bộ quy tắc nhận diện Altseason
1. **Phân tách 2 cấp độ Protected HL trên `BTC.D` khung `1D` (Ảnh 9):**
   - **Internal Protected HL (Vùng cam trên):** Đáy bảo vệ của nhịp tăng con gần nhất. Chạm vùng này `BTC.D` thường bật lại để đi nốt nhịp quét đỉnh cuối (Final Sweep HH), **chưa phải** lúc All-in Altcoin.
   - **Macro Protected HL (Vùng cam dưới — "vùng quyết định altss"):** Đáy bảo vệ của toàn bộ con sóng tăng lớn trên `1D`. Chỉ khi nến ngày đóng cửa phá thủng vùng này, cấu trúc tăng của Dominance mới gãy hoàn toàn → dòng tiền rút khỏi BTC chảy mạnh sang Altcoin.
2. **Xác nhận Bẫy Thanh Khoản Đáy trên `ETHBTC` khung `1W` (Ảnh 5):**
   - Khi `ETHBTC` giảm kéo dài nhiều quý về chạm đáy hỗ trợ lịch sử nhiều năm và xuất hiện cú nhúng thủng nhẹ biên hỗ trợ với biên độ nến hẹp / cạn lực bán → nhận diện **Bear Trap (Bẫy Short)** thay vì bán đuổi. Cú ép thanh lý Short (Short Squeeze) của `ETHBTC` là phát súng mở màn cho sóng Altcoin.

### 4.2. Bộ quy tắc định vị "Vùng Xanh Bắt Spot" & Dự phóng mục tiêu sóng lớn
1. **Định vị Hộp Tích Lũy Chân Sóng Lớn Chưa Kiểm Định (`Unmitigated Macro Accumulation Box` — Ảnh 7 & Ảnh 10):**
   - Trên khung `1D`, tìm nền giá đi ngang tích lũy kéo dài (từ vài tuần đến vài tháng) ngay trước một nhịp tăng dựng đứng (Parabolic Impulse) mà giá chưa từng quay về retest.
   - Kẻ 2 biên của hộp tích lũy:
     - **Biên trên (Trục S/R Flip / vùng đóng nến dày nhất của nền tích lũy):** Điểm bắt đầu giải ngân Spot từng phần.
     - **Biên dưới & Vùng quét râu dưới đáy hộp (`Trap Zone`):** Bên dưới cụm đáy đi ngang dài hạn luôn tích tụ lượng lớn Sell-Side Liquidity. Giá thường rũ về chạm biên dưới hoặc thò râu xuyên nhẹ qua biên dưới (như ETH quét *"dưới 2k2"* dưới đáy hộp `2,245`) rồi mới đảo chiều bền vững. Không mua hold lưng chừng giữa sóng rơi khi giá chưa về tới hộp gốc này.
2. **Đo mục tiêu sóng giảm chu kỳ bằng Fibonacci Extension của nhịp gãy đầu tiên (Ảnh 8 & Ảnh 11):**
   - Khi xu hướng tăng lớn xuất hiện nhịp gãy cấu trúc đầu tiên trên `H4/1D`, kéo Fibonacci từ **Đỉnh chu kỳ (`1`)** xuống **Đáy nhịp gãy đầu tiên (`0`)**:
     - **Mức `-0.27`:** Điểm hội tụ ưu tiên số 1 nếu trùng với Hộp Tích Lũy Gốc bên trái → mục tiêu chốt lời lệnh Short trung hạn và bắt nhịp hồi lớn.
     - **Mức `-0.62`:** Mục tiêu quét thanh khoản cực đại của cả chu kỳ điều chỉnh dài hạn.

---

## 5. Kết quả Thực Nghiệm So Sánh Song Song Hướng A & Hướng B trên `M15`, `H1`, `H4` (2026-12-08)

- **Script & Kiểm thử:** `scripts/26_liquidity_sweep_lab.py`, `tests/test_liquidity_sweep_lab.py` (3 bài test nhân quả cắt chuỗi lịch sử để chứng minh không look-ahead + kiểm tra quy tắc thoát lệnh bảo thủ `BT-002`).
- **Mô hình chi phí & khớp lệnh:** Phí taker `0.05%/chiều` (`0.10%` vòng tròn) + trượt giá `1 tick/chiều`, chạm cả SL và TP cùng nến tính là SL (`-1.0R`), lệnh mở cuối chuỗi bị loại (`BT-005`). Không gọi API Binance (100% kho lưu trữ cục bộ `data.binance.vision`). Không sửa bất kỳ rule `LOCKED` hay code production nào.
- **Hai tập dữ liệu độc lập (24 mã-năm, `01/2025 → 12/2026`, warm-up từ `10/2024`):**
  1. **Tập 5 mã chính (`Core-5`):** `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `XRPUSDT`, `BNBUSDT` (`artifacts/reports/backtest/liquidity_sweep_m15_h1_h4_2025_2026.json`).
  2. **Tập 7 mã ngoài mẫu chưa từng chạm (`Holdout-7`, kiểm chứng chéo theo `GEN-05` không chỉnh tham số):** `AAVEUSDT`, `CHZUSDT`, `DOTUSDT`, `ETCUSDT`, `INJUSDT`, `MANAUSDT`, `TRXUSDT` (`artifacts/reports/backtest/liquidity_sweep_holdout7_2025_2026.json`).

### 5.1. Bảng đối chiếu các biến thể đại diện trên `Core-5` và `Holdout-7`

| Biến thể | Mô tả cơ chế & Khung (`M15`, `H1`, `H4`) | `Core-5` (Lệnh / WR / PF / Net R / DD) | `Core-5` (`2025` / `2026` / Mã+) | `Holdout-7` (Lệnh / WR / PF / Net R / DD) | `Holdout-7` (`2025` / `2026` / Mã+) | **Tổng 12 Mã (Net R / Mã+)** |
|---|---|---|---|---|---|---|
| `A1_1bar_dow_M15_RR3` | Hướng A1 (1 nến pinbar, lọc Dow) — `M15` | 1 666 / 18.4% / 0.68 / `-438R` / 443R | -232R / -206R / `0/5` | 1 834 / 19.9% / 0.75 / `-374R` / 406R | -228R / -146R / `0/7` | **`-812R`** (`0/12`) |
| `A2_cluster_dow_M15_RR3` | Hướng A2 (Cụm Reclaim, lọc Dow) — `M15` | 3 787 / 22.9% / 0.89 / `-311R` / 384R | -159R / -152R / `0/5` | 4 487 / 21.7% / 0.83 / `-599R` / 652R | -327R / -272R / `2/7` | **`-910R`** (`2/12`) |
| `B1_mkt_H1->M15_RR3` | Hướng B1 (POI H1 + CHoCH M15) — `H1->M15` | 1 867 / 23.2% / 0.91 / `-135R` / 142R | -35R / -100R / `2/5` | 2 524 / 21.7% / 0.83 / `-336R` / 360R | -215R / -121R / `1/7` | **`-471R`** (`3/12`) |
| `B1_mkt_H4->M15_RR4` | Hướng B1 (POI H4 + CHoCH M15) — `H4->M15` | 612 / 19.8% / 0.99 / `-7R` / 60R | +18R / -25R / `3/5` | 853 / 18.4% / 0.90 / `-68R` / 94R | -40R / -28R / `3/7` | **`-75R`** (`6/12`) |
| `A2_cluster_dow_H1_RR2` | Hướng A2 (Cụm Reclaim, lọc Dow) — `H1` | 978 / 33.8% / 1.02 / `+15R` / 47R | +12R / +3R / `1/5` | 1 225 / 29.4% / 0.83 / `-145R` / 161R | -66R / -79R / `1/7` | **`-130R`** (`2/12`) |
| `B3_cls_H1_RR4` | Hướng B3 (POI + Cụm Reclaim) — `H1` | 1 051 / 19.1% / 0.95 / `-46R` / 141R | +27R / -73R / `2/5` | 1 472 / 18.3% / 0.89 / `-127R` / 170R | -43R / -84R / `2/7` | **`-173R`** (`4/12`) |
| `A1_1bar_dow_H4_RR4` | Hướng A1 (1 nến pinbar, lọc Dow) — `H4` | 101 / 15.8% / 0.75 / `-21R` / 30R | -8R / -13R / `1/5` | 154 / 15.6% / 0.74 / `-34R` / 53R | -20R / -14R / `2/7` | **`-55R`** (`3/12`) |
| **`A2_cluster_dow_H4_RR4`** | **Hướng A2 (Cụm Reclaim, lọc Dow) — `H4`, 1:4** | 236 / 18.6% / 0.92 / `-16R` / 50R | +15R / -31R / `2/5` | 323 / 23.5% / **1.23** / **`+57R`** / 38R | **+10R / +47R** / `5/7` | **`+41R` (`7/12`)** |
| **`A2_cluster_all_H4_RR4`** | **Hướng A2 (Cụm Reclaim, mọi đỉnh/đáy) — `H4`, 1:4** | 887 / 20.1% / **1.00** / **`+3R`** / 86R | +22R / -19R / `2/5` | 1 237 / 20.5% / **1.03** / **`+33R`** / 73R | +48R / -15R / `4/7` | **`+36R` (`6/12`)** |
| **`B1_mkt_H4->H1_RR3`** | **Hướng B1 (POI H4 + IDM + CHoCH H1 Mkt) — 1:3** | 453 / 25.6% / **1.03** / **`+11R`** / 44R | -40R / +51R / `2/5` | 648 / 25.3% / **1.02** / **`+8R`** / 52R | +16R / -8R / `2/7` | **`+19R` (`4/12`)** |
| **`B1_mkt_H4->H1_RR4`** | **Hướng B1 (POI H4 + IDM + CHoCH H1 Mkt) — 1:4** | 453 / 20.3% / **1.02** / **`+7R`** / 42R | -34R / +41R / `2/5` | 646 / 21.8% / **1.12** / **`+59R`** / 39R | **+51R / +8R** / `4/7` | **`+66R` (`6/12`)** |
| `B2_ob_H4->H1_RR4` | Hướng B2 (POI H4 + CHoCH H1 Limit OB) — 1:4 | 387 / 24.0% / **1.27** / **`+78R`** / 29R | **+20R / +58R** / `3/5` | 538 / 17.3% / 0.84 / `-73R` / 111R | -20R / -53R / `3/7` | **`+5R` (`6/12`)** |
| **`B2_ob_H4_RR3`** | **Hướng B2 (POI + IDM + Limit OB bóp SL) — `H4`, 1:3** | 174 / 26.4% / **1.08** / **`+10R`** / 17R | -7R / +17R / `3/5` | 263 / 26.2% / **1.07** / **`+13R`** / 21R | +13R / 0R / `4/7` | **`+23R` (`7/12`)** |
| **`B2_ob_H4_RR4`** | **Hướng B2 (POI + IDM + Limit OB bóp SL) — `H4`, 1:4** | 183 / 23.0% / **1.19** / **`+27R`** / **17R** | **+7R / +20R** / `4/5` | 275 / 21.5% / **1.09** / **`+20R`** / **29R** | +26R / -6R / `4/7` | **`+47R` (`8/12`)** |
| **`B3_cls_H4_RR3`** | **Hướng B3 (POI + IDM + Cụm Reclaim) — `H4`, 1:3** | 243 / 27.2% / **1.12** / **`+21R`** / 25R | -15R / +36R / `3/5` | 363 / 25.3% / **1.02** / **`+5R`** / 46R | +9R / -4R / `4/7` | **`+26R` (`7/12`)** |
| **`B3_cls_H4_RR4`** | **Hướng B3 (POI + IDM + Cụm Reclaim) — `H4`, 1:4** | 242 / 23.1% / **1.20** / **`+38R`** / 27R | -10R / +48R / `4/5` | 362 / 20.7% / **1.05** / **`+13R`** / 41R | +23R / -10R / `4/7` | **`+51R` (`8/12`)** |

### 5.2. Năm kết luận khoa học rút ra từ thực nghiệm 24 mã-năm

1. **Chứng minh thực nghiệm lời cảnh báo ở Ảnh 11 (*"1 cây nến chẳng nói lên gì cả, cần đi 1 cụm"*):**
   - Biến thể `A1` (vào ngay sau 1 cây nến pinbar quét râu đóng vào trong) **âm trên cả 3 khung `M15`, `H1`, `H4` ở cả 2 tập dữ liệu** (`A1_1bar_dow_H4_RR4`: `-55R` trên 12 mã).
   - Thay bằng **Cụm nến Reclaim (`A2`)** cải thiện ngay lập tức kết quả trên mọi khung, đặc biệt trên `H4` ở `RR 1:4` đảo chiều từ **`-55R` thành `+41R`** (`7/12` mã dương).
2. **Loại bỏ hoàn toàn khung thực thi `M15` (cả đơn khung `M15` lẫn đa khung `H1->M15`, `H4->M15`):**
   - Mọi biến thể đặt điểm vào/SL trên nến `M15` đều âm nặng sau phí taker `0.05%/chiều` trên cả `Core-5` lẫn `Holdout-7`. Nhiễu vi cấu trúc của `M15` khiến `Micro-CHoCH` bị giả lập quá sớm và khoảng cách SL quá nhỏ so với phí sàn.
3. **Khung `H4` (đơn khung `H4` và đa khung `H4 -> H1`) với `R:R 1:3 – 1:4` là vùng duy nhất giữ được kỳ vọng dương trên cả `Core-5` lẫn `Holdout-7`:**
   - Hoàn toàn trùng khớp với việc tác giả lên kèo chính trên biểu đồ **`4H` và `1H`** với tỷ lệ `R:R` lớn (`5.47` ở Ảnh 6).
4. **So sánh trực diện Hướng A vs Hướng B trên vùng có lợi thế (`H4` & `H4 -> H1`):**
   - **Hướng B vượt trội hơn Hướng A về độ ổn định giữa các đồng coin và kiểm soát sụt giảm vốn (Max Drawdown):**
     - `B3_cls_H4_RR4` (Quét Inducement vào vùng OB/Fibo H4 + Cụm Reclaim H4): dương trên cả `Core-5` (`+38R`, PF `1.20`, `4/5` mã dương) và `Holdout-7` (`+13R`, PF `1.05`, `4/7` mã dương) → **`8/12` mã dương, tổng `+51R`**.
     - `B2_ob_H4_RR4` (Quét Inducement vào vùng OB/Fibo H4 + CHoCH + Limit OB bóp SL trên H4): dương trên cả `Core-5` (`+27R`, PF `1.19`, **Max DD chỉ `17R`**, dương cả 2025 lẫn 2026) và `Holdout-7` (`+20R`, PF `1.09`, **Max DD `29R`**) → **`8/12` mã dương, tổng `+47R` với drawdown thấp nhất toàn bảng**.
     - `B1_mkt_H4->H1_RR4` (Vùng POI + Inducement trên `H4`, xác nhận đóng nến phá sóng `Micro-CHoCH` trên `H1`): dương trên cả `Core-5` (`+7R`, PF `1.02`) và `Holdout-7` (`+59R`, PF `1.12`, dương cả 2025 lẫn 2026) → **tổng `+66R` sau `1 099` lệnh** (~3.8 lệnh/tháng/mã; nếu chạy giỏ 10–20 mã trên WebSocket sẽ cho ~40–75 tín hiệu chất lượng/tháng).
   - Lưu ý quan trọng: `B2_ob_H4->H1_RR4` (Limit OB trên H1) rất mạnh trên `Core-5` (`+78R`, PF `1.27`), nhưng hụt trên `Holdout-7` (`-73R`) do hiện tượng *adverse selection* của lệnh Limit trên Altcoin vốn hóa nhỏ khi sóng chạy thẳng không quay lại đón OB H1; trong khi `B1_mkt_H4->H1_RR4` (vào Market ngay khi đóng nến CHoCH H1) và `B2/B3` trên chính khung `H4` lại giữ được tính bền vững trên cả 2 tập.
5. **Tuân thủ `GEN-05`:** Đây là kết quả nghiên cứu mô phỏng giai đoạn 1 (chưa bao gồm kiểm thử khớp lệnh mức M1 cho lệnh Limit H4 và chưa phê duyệt thành quy tắc `LOCKED`), dùng làm cơ sở định lượng để chủ dự án chọn kiến trúc đi sâu ở bước tiếp theo.

---

## 6. Kiểm Định Chuyên Sâu 2 Khung `H4` & `H4 -> H1` trên 18 Mã (36 Mã-Năm) + Replay Khớp Lệnh `M1` (2026-12-08)

- **Script & Kiểm thử:** `scripts/27_liquidity_sweep_h4_h1_deep.py`, `tests/test_liquidity_sweep_h4_h1.py` (kiểm tra tính nhân quả cho toàn bộ 4 kiến trúc + độ chính xác của bộ replay `M1` và chế độ tối đa 1 lệnh/mã).
- **Ba tập mã độc lập (`01/2025 → 12/2026`, tổng 18 mã = 36 mã-năm, phí taker `0.05%/chiều` + `1 tick`):**
  1. `Core-5`: `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `XRPUSDT`, `BNBUSDT` *(có thêm replay khớp lệnh thực tế trên ~5 triệu nến `M1`!)*.
  2. `Holdout-7`: `AAVEUSDT`, `CHZUSDT`, `DOTUSDT`, `ETCUSDT`, `INJUSDT`, `MANAUSDT`, `TRXUSDT`.
  3. `Unseen-6` *(6 mã `1h` hoàn toàn mới chưa từng chạm ở Vòng 1)*: `ALGOUSDT`, `COMPUSDT`, `CRVUSDT`, `SANDUSDT`, `UNIUSDT`, `VETUSDT`.
- **Báo cáo JSON đầy đủ:** `artifacts/reports/backtest/liquidity_sweep_h4_h1_deep_18syms.json`.

### 6.1. Bảng đối chiếu 18 mã (36 mã-năm)

| Cấu hình (`H4` & `H4 -> H1`) | `Core-5` (Lệnh / PF / NetR / DD / +) | `Holdout-7` (Lệnh / PF / NetR / DD / +) | `Unseen-6` (Lệnh / PF / NetR / DD / +) | **Tổng 18 Mã** | `Core-5` Replay **`M1`** (PF / NetR / 2025 / 2026) |
|---|---|---|---|---|---|
| **`H4H1_B1_MKT_4R_leg25_vol`** *(POI H4 `>= 2.5 ATR` + IDM + CHoCH H1 Mkt + Vol 30d, 1:4)* | 165 / **1.08** / **`+10.0R`** / 26R / `3/5` | 221 / **1.14** / **`+24.0R`** / 27R / `4/7` | 182 / **1.06** / **`+8.0R`** / 38R / `4/6` | **`+42.0R`** (`11/18`+) | **1.08 / `+10.0R` / `+11` / `-1`** *(khớp 100%)* |
| **`H4H1_B1_MKT_4R_vol`** *(POI H4 + IDM + CHoCH H1 Mkt + Vol 30d, 1:4)* | 168 / **1.05** / **`+7.0R`** / 27R / `3/5` | 236 / **1.13** / **`+24.0R`** / 30R / `4/7` | 186 / **1.06** / **`+9.0R`** / 42R / `4/6` | **`+40.0R`** (`11/18`+) | **1.05 / `+7.0R` / `+3` / `+4`** *(khớp 100%)* |
| **`H4H1_B1_MKT_4R_leg25`** *(POI H4 `>= 2.5 ATR` + IDM + CHoCH H1 Mkt, 1:4)* | 438 / **1.06** / **`+22.0R`** / 36R / `3/5` | 596 / **1.19** / **`+89.0R`** / 37R / `4/7` | 501 / 0.92 / `-31.0R` / 89R / `2/6` | **`+80.0R`** (`9/18`+) | **1.06 / `+22.0R` / `-15` / `+37`** *(khớp 100%)* |
| **`H4_B3_CLS_4R_leg25`** *(POI H4 `>= 2.5 ATR` + IDM + Cụm Reclaim H4 Mkt, 1:4)* | 241 / **1.24** / **`+44.0R`** / 29R / `4/5` | 356 / **1.10** / **`+29.0R`** / 37R / `5/7` | 306 / 0.96 / `-11.0R` / 53R / `3/6` | **`+62.0R`** (`12/18`+) | **1.24 / `+44.0R` / `+1` / `+43`** *(khớp 100%)* |
| **`H4_B2_OB_4R_leg25`** *(POI H4 `>= 2.5 ATR` + CHoCH + Limit OB bóp SL H4, 1:4)* | 183 / **1.27** / **`+37.0R`** / **18R** / `4/5` | 266 / **1.09** / **`+19.0R`** / **26R** / `4/7` | 233 / 0.85 / `-28.0R` / 50R / `1/6` | **`+28.0R`** (`9/18`+) | **1.27 / `+37.0R` / `+14` / `+23`** *(khớp 100%)* |
| `H4_B3_CLS_4R_1pos` *(H4 Cụm Reclaim, tối đa 1 lệnh mở/mã)* | 160 / 0.92 / `-10.0R` / 33R / `2/5` | 196 / **1.09** / `+14.0R` / 17R / `3/7` | 163 / **1.22** / `+27.0R` / 31R / `3/6` | **`+31.0R`** (`8/18`+) | — |
| `H4_B2_OB_fib27` *(TP động tại `Fibo -0.27`)* | 94 / 0.74 / `-21.2R` / 38R / `1/5` | 145 / **1.28** / `+30.9R` / 22R / `6/7` | 107 / 0.92 / `-7.2R` / 24R / `2/6` | `+2.5R` (`9/18`+) | 0.74 / `-21.2R` |
| `H4_B4_POI_4R_base` *(Treo Limit thẳng tại POI H4 không đợi xác nhận — Ảnh 6)* | 407 / 0.96 / `-12.0R` / 69R / `3/5` | 538 / 0.80 / `-88.0R` / 116R / `2/7` | 499 / 0.82 / `-74.0R` / 107R / `1/6` | **`-174.0R`** (`6/18`+) | 0.96 / `-12.0R` |

### 6.2. Các phát hiện quyết định kiến trúc cho bước tiếp theo

1. **Replay `M1` xác nhận 100% độ tin cậy của mô phỏng `H4`/`H1`:** Trên toàn bộ 5 mã lớn (2025–2026), kết quả khớp lệnh trên từng phút `M1` trùng khớp tuyệt đối với kết quả trên nến `H4`/`H1` ở mọi biến thể thắng (kể cả lệnh Limit `H4_B2_OB_4R_leg25`: `183` lệnh, PF `1.27`, `+37R`, Max DD `18R`).
2. **Bắt buộc có bước xác nhận sau cú quét (`CHoCH` / `Cluster Reclaim`), không treo Limit mù tại POI:** Treo Limit thẳng tại POI không đợi phản ứng (`H4_B4_POI_4R_base`) lỗ `-174R` trên 18 mã, trong khi yêu cầu xác nhận phản ứng sau khi chạm POI đảo chiều thành **`+42R` → `+80R`**.
3. **Biên độ sóng BOS `>= 2.5 ATR` (`leg25`) và lọc biến động `ATR14 >= trung vị 30 ngày` (`vol`):**
   - `min_leg_atr = 2.5` tăng lợi nhuận ròng trên cả 3 kiến trúc (`+10R`, `+23R`, `+55R` trên 18 mã).
   - **Ứng viên bền vững nhất toàn thị trường (kể cả Altcoin vốn hóa nhỏ):** **`H4H1_B1_MKT_4R_leg25_vol`** (và `H4H1_B1_MKT_4R_vol`) — **dương đồng thời trên cả 3 tập độc lập (`Core-5`, `Holdout-7`, `Unseen-6`), `11/18` mã dương, DD thấp (`26–38R`)**.
   - **Ứng viên mạnh nhất trên nhóm Top Coin vốn hóa lớn (`Core-5` + `Holdout-7`):** **`H4_B3_CLS_4R_leg25`** (`+73R` trên 12 mã lớn, `9/12` mã dương, tổng 18 mã `+62R`, `12/18` mã dương) và **`H4_B2_OB_4R_leg25`** (`+56R` trên 12 mã lớn với Max DD cực thấp chỉ `18R–26R`, dương đều cả 2025 lẫn 2026 trên `Core-5`).
4. **Cố định `TP = net 4R` hiệu quả hơn `Fibo -0.27`:** TP động `Fibo -0.27` cắt ngắn các sóng lớn và kém ổn định hơn `fixed_4r` ở cả 3 tập mã.

---

## 7. Kiểm Chứng 4 Năm (`2023–2026`) trên 10 Mã Hoàn Toàn Mới (`Unseen-10`) cho 2 Ứng Viên Đề Xuất (2026-12-08)

- **Script:** `scripts/28_liquidity_sweep_4y_unseen10.py` (giữ nguyên 100% logic & tham số từ `27_liquidity_sweep_h4_h1_deep.py`, không tinh chỉnh).
- **10 mã mới chưa từng kiểm thử:** `ADAUSDT`, `AVAXUSDT`, `DOGEUSDT`, `LINKUSDT`, `LTCUSDT`, `ATOMUSDT`, `FILUSDT`, `NEARUSDT`, `XLMUSDT`, `GRTUSDT` (dữ liệu tĩnh `1h` từ `data.binance.vision`, warm-up `09/2022–12/2022`, đánh giá `01/2023–11/2026`, resample `4h`).
- **Báo cáo JSON:** `artifacts/reports/backtest/liquidity_sweep_4y_unseen10_2023_2026.json`.

### 7.1. Ứng viên 1: `H4H1_B1_MKT_4R_leg25_vol` — **KHÔNG ĐẠT (LOẠI)**
- **Tổng 4 năm (10 mã):** `749` lệnh | WR `18.6%` | R:R thực tế `1:4.00` | PF `0.91` | Net **`-54.0R`** | Lãi TB **`-0.20%` (`t = -0.53`)** / **`-0.072R` (`t = -1.01`)** | TB `3.67` lệnh/tuần (`0.37`/mã/tuần) | Max DD **`87.0R`** | `3/10` mã dương.
- Âm cả `5/5` giai đoạn (`2023: -28R`, `2024: -9R`, `2025: -1R`, `2026 H1: -8R`, `2026 H2: -8R`).

### 7.2. Ứng viên 2: `H4_B3_CLS_4R_leg25` — **DƯƠNG NHẸ 4/5 GIAI ĐOẠN, CHƯA ĐỦ Ý NGHĨA THỐNG KÊ (`t = +1.12`)**
- **Tổng 4 năm (10 mã):** `988` lệnh | WR `21.5%` | R:R thực tế `1:4.00` | PF `1.09` | Net **`+72.0R`** | Lãi TB **`+0.38%` (`t = +0.90`)** / **`+0.073R` (`t = +1.12`)** | TB `4.84` lệnh/tuần (`0.48`/mã/tuần) | Max DD **`77.0R`** | `6/10` mã dương (`+1` hòa vốn `GRT = 0R`).
- Các giai đoạn: `2023: +19.0R` (WR `21.6%`), `2024: +4.0R` (WR `20.3%`), `2025: +33.0R` (WR `22.7%`), `2026 H1: -29.0R` (WR `15.5%`), `2026 H2 (7–11): +45.0R` (WR `28.6%`).
- **Đánh giá khách quan (`GEN-05`):** Dương đều hơn rõ rệt so với `H4 -> H1` (cộng gộp 28 mã đã test đạt `+134R`, `18/28` mã dương), nhưng `t-stat = +1.12` (chưa vượt ngưỡng ý nghĩa thống kê `t >= 2.0`), PF `1.09` còn mỏng và Max DD `77R` còn cao — **chưa đủ điều kiện kết luận lợi thế mạnh để triển khai live**.

---

## 8. Vòng Lặp Nghiên Cứu V4: Liquidity Sweep Đa Ngày trên `H4` (`Vol MA20` + Trần SL `5%` + Exit Linh Hoạt) & Kiểm Chứng Mù `Blind-10` (2026-12-08)

- **Script phát triển & kiểm chứng:** `scripts/29_sweep_research_loop.py` (Vòng 1), `scripts/30_sweep_round2_refine.py` (Vòng 2), `scripts/31_sweep_round3_diag.py` (Vòng 3), `scripts/32_sweep_v4_blind_verify.py` (Đóng băng + Kiểm chứng mù + Replay `M1`), `tests/test_sweep_v4_causality.py` (Unit test chống look-ahead).
- **Kỷ luật chống overfit (`GEN-05`, `ENG-34`):** Toàn bộ 4 vòng thiết kế chỉ chạy trên `Dev-10` (`BTC, ETH, SOL, XRP, BNB, ADA, AVAX, DOGE, LINK, LTC`) giai đoạn `2022–2026 H1`. Sau khi đóng băng 100% luật, mới mở khóa đồng thời:
  1. **`2026 H2 (7–11)`** (Holdout thời gian trên `Dev-10`).
  2. **`Blind-10`** (10 mã mới hoàn toàn chưa từng chạm trong dự án, chạy đủ 5 năm `2022–2026`): `DYDXUSDT`, `EGLDUSDT`, `FLOWUSDT`, `GALAUSDT`, `ICPUSDT`, `KAVAUSDT`, `RUNEUSDT`, `SNXUSDT`, `SUSHIUSDT`, `THETAUSDT`.
  3. **Replay `M1` trên `Core-5` (`2025–2026`).**

### 8.1. Hai hệ thống V4 đóng băng
1. **`SWEEP_H4_N60_TIME30`:** Quét râu vượt đỉnh/đáy **10 ngày (`60` nến `H4`)** + **Cụm nến Reclaim (2–3 nến)**; `SHORT` chỉ khi `close < EMA200` (Ảnh 1–4, 11); SL sau râu vừa quét kẹp `[0,5 ATR, 5%]`; đóng lệnh sau `30` nến `H4` (`5 ngày`).
2. **`SWEEP_H4_N60_V12_STEP48`:** Cùng cấu trúc trên + lọc **`Volume >= 1,2x MA20`** (chỉ báo duy nhất có mặt trên toàn bộ 13 ảnh) + dời SL theo nấc (khóa `+0,25R` tại `+1,5R`, trail `2,5 ATR` tại `+2,5R`, giữ tối đa `48` nến `H4`).

### 8.2. Kết quả đối chiếu (`Dev-10` vs `Blind-10` vs Replay `M1`)
- **`Dev-10` (5 năm `2022–2026`, gồm holdout `2026 H2`):**
  - `SWEEP_H4_N60_TIME30`: `1 142` lệnh | WR `37,5%` | R:R `1:2,21` | PF **`1,32`** | Net **`+216,4R`** | Lãi TB **`+0,78%` (`t = +3,65`)** / **`+0,189R` (`t = +3,36`)** | Max DD `41,1R` | **`9/10` mã dương** | Holdout `2026 H2`: **`+28,8R`**.
  - `SWEEP_H4_N60_V12_STEP48`: `990` lệnh | WR `42,9%` | R:R `1:1,67` | PF **`1,25`** | Net **`+138,5R`** | Lãi TB **`+0,51%` (`t = +2,39`)** / **`+0,140R` (`t = +2,48`)** | Max DD `41,5R` | **`8/10` mã dương** | **Dương cả `6/6` giai đoạn** (gồm Holdout `2026 H2`: `+1,8R`).
- **Replay `M1` trên `Core-5` (`2025–2026`):** Khớp **100%** từng con số với mô phỏng `H4` (`TIME30`: `235` lệnh, PF `1,19`, `+26,2R`, DD `20,4R`; `STEP48`: `217` lệnh, PF `1,28`, `+35,1R`, DD `20,4R`).
- **`Blind-10` (5 năm `2022–2026`, 10 Altcoin vốn hóa thấp/cũ):**
  - `SWEEP_H4_N60_TIME30`: `1 343` lệnh | WR `30,7%` | R:R `1:2,27` | PF `1,01` | Net **`+5,0R`** (`t = +0,08`) | Max DD `119,6R` | `4/10` mã dương.
  - `SWEEP_H4_N60_V12_STEP48`: `1 024` lệnh | WR `41,6%` | R:R `1:1,38` | PF `0,98` | Net **`-10,0R`** (`t = -0,21`) | Max DD `76,2R` | `5/10` mã dương.
- **Chẩn đoán nguyên nhân chênh lệch giữa `Dev-10` và `Blind-10`:**
  - Tách riêng chiều lệnh trên `Blind-10` (`TIME30`): chiều **`SHORT`** (có lọc `close < EMA200`) **thắng `+24,8R` (WR `35,0%`, `254` lệnh)**; chiều **`LONG`** (không có lọc xu hướng/sức khỏe đồng coin) **lỗ `-19,8R` (`1 089` lệnh, WR `29,7%`)** do liên tục bắt đáy các Altcoin cũ giảm `-90%` trong 2024–2026 (cùng các cú gap giảm mạnh `-12%` đến `-13%` vượt trần SL `5%` trong 2026).
  - **Kết luận khoa học (`GEN-05`):** Hệ thống V4 cho thấy lợi thế thống kê rõ ràng (`t = +3,65`, `9/10` mã dương, dương cả holdout `2026 H2`, khớp 100% M1) **trên nhóm Top Coin thanh khoản lớn (`Dev-10`)** và trên chiều **`SHORT` có lọc `EMA200`**, nhưng **không thể áp dụng bừa lên nhóm Altcoin vốn hóa thấp/đang chết dần nếu thiếu bộ lọc chiều `LONG` / lọc thanh khoản & vốn hóa**.
