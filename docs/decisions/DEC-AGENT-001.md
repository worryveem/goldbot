# DEC-AGENT-001 — Quyết định theo ủy quyền của chủ dự án (Q-091…Q-094, SWING-OPEN-06/07, Q-008, Q-090)

- **Ngày:** 2026-11-17
- **Căn cứ ủy quyền:** tin nhắn của chủ dự án ngày 2026-11-17, nguyên văn: *"các câu hỏi còn lại bạn tự quyết định . chúng ta sang promt 2 để chốt"*. Tin nhắn trả lời danh sách câu còn chờ mà Agent vừa báo: Q-091 (phần MQL5), Q-092, Q-093, Q-094, SWING-OPEN-06, SWING-OPEN-07.
- **Người quyết định:** Coding Agent, theo ủy quyền.
- **Trạng thái:** APPROVED BY DELEGATION. Chủ dự án có thể sửa bất kỳ mục nào qua quy trình STRATEGY_RULES §9.
- **Phạm vi:** chỉ các câu nêu trên, cộng hai câu kỹ thuật chặn Context 02 (Q-008, Q-090), vì chúng thuộc cùng lượt ủy quyền "các câu hỏi còn lại" và không phải quy tắc giao dịch. Các câu mở khác **không** được quyết định ở đây.
- **Nguyên tắc chọn:** ưu tiên bằng chứng có trong repository; khi có nhiều cách đọc, chọn cách **thận trọng** (ít tín hiệu hơn, fail closed); không thêm ngưỡng số mới nếu đã có tham số sẵn trong rule/config.
- **Giới hạn:** không tuyên bố lợi nhuận (GEN-05). Kiến trúc signal-only giữ nguyên (DEC-ARCH-002).

## 1. Q-091 — Nguồn giá trị tham chiếu `iATR` cho kiểm tra parity

**Quyết định:** cho phép **một** script hoặc indicator MQL5 **chỉ đọc**, dùng duy nhất để xuất giá trị `iATR(symbol, timeframe, 14)` kèm thời gian nến ra file CSV phục vụ kiểm tra parity offline (SWING-017). Điều kiện:

1. Không có chức năng lệnh. Cấm `OrderSend`, `OrderSendAsync`, `CTrade`, `#include <Trade\...>`, `PositionClose` và mọi hàm Trade/Position/Order. Một test tĩnh trong repo kiểm tra điều này (ENG-54).
2. Đặt dưới `tools/mql5/` hoặc một thư mục tương đương, có README ghi rõ mục đích. Không phải EA, không chạy tự động trên chart giao dịch.
3. Giá trị xuất ra **chỉ** dùng để kiểm thử parity. Tín hiệu live vẫn dùng ATR do Python tính (ENG-55).
4. Phương án dự phòng nếu không chạy được script: xuất thủ công. Khi chưa có dữ liệu đối chiếu, giữ `ATR PARITY UNVERIFIED` và không bật live alert (SWING-017).

**Lý do:** gói `MetaTrader5` không có hàm đọc chỉ báo. ARCH-003 chỉ cấm EA/script **thực hiện giao dịch**. Script xuất dữ liệu chỉ đọc vẫn giữ MT5 ở vai trò nguồn dữ liệu (ARCH-001).

## 2. Q-092 — Thời gian từ MT5

**Quyết định:** **không** áp dụng câu "MT5 market timestamps are UTC" của DEC-PACK §5.

- Thời gian bar **và** thời gian tick/quote từ MT5 được coi là **giờ server của broker**.
- Chuyển sang UTC qua `BrokerClock` theo `data.broker_timezone` / `broker_time_offset_hours` (ENG-20, D-006).
- Cấu hình phải được xác minh bằng `--check-only` cho mỗi broker.
- Giá trị `null` → từ chối thu thập. Đây là hành vi hiện có.

**Lý do:** bằng chứng đã kiểm chứng trong repo cho broker MetaQuotes-Demo là Europe/Athens, UTC+2/+3, xác minh ngày 2026-11-13. ENG-20 và D-006 là LOCKED. Nếu coi giờ server là UTC, mọi mốc nến sẽ lệch 2–3 giờ.

## 3. Q-093 — TREND-001 / TREND-005

- (a) TREND-001 và TREND-005 được ghi nhận là **quyết định mới của V1.1** (DEC-PACK). Repository không có bản phê duyệt nào trước đó.
- (b) Bộ lọc trendline bắt buộc (TREND-005) **không mâu thuẫn** ENT-05 và TL-02:
  - ENT-05 nói các **nguồn/điều kiện Entry** không bắt buộc xuất hiện đồng thời. TREND-005 là **bộ lọc setup** chứ không phải nguồn Entry, và không yêu cầu giá chạm trendline.
  - TL-02 giữ nguyên, vì trendline không đổi trạng thái Dow (DOW-22).
- (c) "closed candle breaking above H1" nghĩa là **Close của nến đã đóng > giá H1**, so sánh strict theo độ chính xác giá chuẩn hóa. Râu vượt qua không tính. Bear đối xứng: **Close < giá L1**.
  - Lý do: nhất quán với DOW-17 (strict close), TREND-002 (râu không phải phá) và SWING-005 (xác nhận bằng Close).

## 4. Q-094 — RISK-005 / RISK-006

**"Meaningful" obstacle (RISK-005):** là **mọi** pivot **STRUCTURAL** đã xác nhận nằm trong tập mức của RISK-009 (300 nến H1 đã đóng, chỉ dùng bằng chứng có tại lúc tạo setup), thỏa:

- BUY: pivot HIGH có giá `worst_entry < level <= TP_2R`.
- SELL: pivot LOW có giá `TP_2R <= level < worst_entry`.

Không thêm tiêu chí "độ mạnh" trong V1.1. Pivot MINOR không được tính (SWING-013). Mức nằm **đúng tại** TP_2R vẫn tính là cản, vì đây là cách đọc thận trọng.

**Mở rộng TP (RISK-006):** trong đó `TP_2R` là giá cho net R:R = 2.0.

1. `L` = mức đối diện **đầu tiên** vượt quá `TP_2R` trong tập RISK-009: BUY là pivot HIGH thấp nhất có giá `> TP_2R`; SELL đối xứng.
2. Nếu không có `L` → `TP = TP_2R`.
3. `TP_ext = L − 0.10*ATR14` (BUY) hoặc `L + 0.10*ATR14` (SELL).
4. Nếu net reward tại `TP_ext` **≥ 2.5R** → `TP = TP_ext`, nhưng không vượt `TP_4R` (giá cho net 4R). Ngược lại → `TP = TP_2R`.
5. TP không bao giờ vượt một cản gần hơn (RISK-006). Sau cùng làm tròn thận trọng theo `trade_tick_size` (RISK-010).

**ATR14 cho Entry/Risk:** ENTRY-003, RISK-001, RISK-006, RISK-008 dùng ATR14 tính theo **SWING-016** (SMA của 14 TR) trên **H1**, giá trị của nến H1 đã đóng gần nhất **tại lúc tạo setup**, đóng băng trong snapshot (ENTRY-008).
- Spread dùng giá trị **live tại lúc chạm** cho RISK-001 buffer và RISK-008 (spread ≤ 0.15 ATR), theo RISK-007.
- Lý do: một nguồn ATR duy nhất đã chốt chuẩn và có kiểm thử parity; đóng băng theo ENTRY-003; spread phải là giá thật lúc cảnh báo.

## 5. SWING-OPEN-06 — Bootstrap và vị trí warm-up

**(a) Bootstrap (SWING-015, SWING-018):** từ nến đầu tiên có ATR hợp lệ (đủ 14 TR), mỗi cấp theo dõi đồng thời:

- `run_high`: High cao nhất kèm thời điểm và ATR tại nến đó;
- `run_low`: Low thấp nhất kèm thời điểm và ATR.

Mỗi lần cập nhật dùng quy tắc của SWING-018. Cực trị bằng tuyệt đối giữ lần đầu (SWING-019).

Pivot đầu tiên được xác nhận trên một nến **không** cập nhật phía tương ứng:
- HIGH nếu `Close <= run_high − k*ATR(run_high)`;
- LOW nếu `Close >= run_low + k*ATR(run_low)`;
- nếu cả hai điều kiện cùng thỏa trên một nến → hoãn (SWING-010);
- sau đó chuyển `SWITCH` như SWING-018: ứng viên phía đối diện bắt đầu từ nến tiếp theo.

Không mặc định HIGH hay LOW.

**(b) Warm-up:** 250 nến warm-up là **250 nến thực đầu tiên tính từ mốc khởi tạo** (`analysis_start_utc`) ghi trong manifest.
- Engine xử lý đầy đủ các nến này (ATR, swing, Dow); pivot và cấu trúc hình thành trong warm-up được giữ.
- **Không** tạo ứng viên và **không** phát tín hiệu từ bất kỳ nến nào trong warm-up.
- Tín hiệu chỉ có thể xuất hiện sau warm-up, và chỉ khi Dow ≠ UNDETERMINED/TRANSITION.
- Áp dụng riêng cho từng (symbol, timeframe). H4 cần đủ warm-up trước khi H1 được phát tín hiệu.
- Lý do: mốc cố định trong manifest cho phép tái lập giống hệt giữa backtest và live (SWING-014, SWING-015, DOW-20).

## 6. SWING-OPEN-07 — Gap "unclassified" (SWING-020)

1. Không bao giờ tạo nến giả. Gap không reset trạng thái swing/Dow. TR dùng `prevClose` của nến thực liền trước (SWING-016).
2. **Lịch sử / replay / backtest:** gap `weekend` và `daily_break` là bình thường.
   - Gap `unclassified` được chấp nhận là "broker không có bar" (ngày lễ, sự cố), với điều kiện dữ liệu đã qua kiểm tra chất lượng (không trùng mâu thuẫn, OHLC hợp lệ).
   - Gap này được ghi vào quality report.
   - Mọi ứng viên Entry còn hiệu lực mà vòng đời của nó cắt qua một gap `unclassified` dài hơn `quality.max_unexpected_gap_hours` (cấu hình hiện có, 3h) bị **hủy** với lý do `data_gap`. Tham số này đã có sẵn, không phải ngưỡng mới. Đây là cách áp dụng thận trọng ENTRY-005 "dữ liệu không đáng tin cậy" và SWING-020.
3. **Live:** khi theo lịch broker thị trường đang mở nhưng không có nến đóng mới trong hơn `quality.max_unexpected_gap_hours`, hoặc lần thu thập mới nhất báo gap `unclassified` chạm tới hiện tại → **fail closed**.
   - Tắt Touch Monitor và không phát tín hiệu mới.
   - Chạy lại thu thập incremental (overlap đã có).
   - Chỉ mở lại khi đã có nến đóng mới hợp lệ và trạng thái được replay từ checkpoint/mốc (SWING-020).
4. Lịch ngày lễ trong `GapRules` là cải tiến tùy chọn sau này. Nó không thay đổi quy tắc trên.

## 7. Q-008 — Vị trí module (kỹ thuật)

Tạo subpackage mới trong `src/gold_forecast/`: `market_data/`, `strategy/` (gồm `swing/`, `dow/`, `trendline/`, `levels/`, `entry/`, `risk/`, `contracts.py`), `signals/`, `notify/`, `backtest/`, `runtime/`, như [architecture.md](../architecture.md) §6.2. Không đổi tên project/package trong MVP.

## 8. Q-090 — Python runtime (kỹ thuật)

- Mục tiêu giữ **Python 3.11** (ENG-01, `pyproject.toml`).
- Context 02 kiểm tra `py -3.11`, và nếu có thì tạo lại `.venv` 3.11 trước khi đánh dấu Context 02 DONE.
- Kết quả trên 3.13 chỉ là bằng chứng tạm thời.
- Không đổi `requires-python`.
