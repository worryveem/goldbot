# TECHNICAL SPECIFICATION – Gold Trading Signal Bot (MVP, quy tắc V1.1)

- Trạng thái tài liệu: **PROPOSED (D-011)** – đặc tả làm việc cho Context 02 trở đi (chuẩn hóa ở Prompt #02, 2026-11-17, theo DEC-SWING-001, DEC-ARCH-002, DEC-PACK-DOW-TREND-RISK-2026-11-17, DEC-SWING-002, DEC-AGENT-001). Nội dung trích từ rule LOCKED có hiệu lực theo STRATEGY_RULES; các diễn giải gắn **[PROPOSED]** chưa phải luật.
- Nguồn luật: [STRATEGY_RULES.md](STRATEGY_RULES.md) (thắng mọi tài liệu khác). Đặc tả này **không** thêm quy tắc giao dịch và **không** chọn threshold. Điểm chưa chốt được đánh dấu **[UNRESOLVED → Q-xxx / SWING-OPEN-xx]** ([OPEN_QUESTIONS.md](OPEN_QUESTIONS.md)).
- Tài liệu đi kèm: [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md), [DATA_CONTRACTS.md](DATA_CONTRACTS.md), [RULE_TRACEABILITY.md](RULE_TRACEABILITY.md), [architecture.md](architecture.md) mục 6.

Ký hiệu:
- **[LOCKED X]** – hành vi bắt buộc theo rule X.
- **[PROPOSED]** – thiết kế/diễn giải kỹ thuật của Agent, chưa duyệt, không phải luật chiến lược.
- **[UNRESOLVED → Q]** – không được code cho tới khi Q được trả lời; config tương ứng không có giá trị mặc định (ENG-15).

---

## 1. Phạm vi MVP

**Trong phạm vi** (GEN-01, GEN-02, D-001, D-003, ARCH-001…008):
1. Nến XAUUSD H1 và H4 đã đóng, UTC, từ MT5 (chỉ đọc); H4 tải trực tiếp từ broker (DEC-PACK §5). Giá Bid/Ask live đọc bằng hàm MT5 chỉ đọc (ENG-53).
2. Swing (2 cấp) → Dow (H1 và H4) → trendline → vùng Entry → SL/TP → cảnh báo BUY/SELL khi giá live chạm vùng.
3. Thông báo Telegram tối giản (TG-02, TG-03), chỉ H1 phát cảnh báo (TG-08), một cảnh báo mỗi setup (TG-09).
4. Backtest tuần tự dùng chung code với live (ENG-33), **chỉ mô phỏng** (ARCH-007), đánh giá ngoài mẫu trước khi dựa vào cảnh báo (GEN-05, DEC-PACK §4).
5. Lưu trữ nội bộ tín hiệu, lý do, trạng thái, nguồn, timeframe (TG-04, TG-09).
6. *(DEC-LEV-001)* Đòn bẩy **lý thuyết** Binance Futures XAUUSDT (LEV-001…004) tính từ Entry/SL của tín hiệu, hiển thị trong tin cùng R:R (TG-10). Chỉ hiển thị – không kết nối Binance, không đặt lệnh, không liquidation.

**Ngoài phạm vi**: đặt/sửa/hủy/đóng lệnh dưới mọi hình thức, EA/script giao dịch trong MT5, tự động gửi giao dịch tới broker (GEN-04, TG-06, ARCH-001…008, ENG-50…57); ML làm điều kiện tín hiệu (GEN-03); tối ưu SL/TP theo kết quả backtest (TP-06); Docker/FastAPI/React/DB server (ENG-05); tin hủy/trạng thái trên Telegram trong V1.1 (ENTRY-005).

**Còn chặn** (Prompt #02, 2026-11-17): **không** câu hỏi mở nào chặn Context 02–07. Live alert bị cấm cho tới khi chạy kiểm thử parity ATR (SWING-017; dữ liệu tham chiếu lấy bằng script MQL5 chỉ đọc – ENG-54). Signal/Telegram/Backtest còn Q-004, Q-070, Q-071, Q-072, Q-073, Q-074, Q-075, Q-077, Q-080. Các diễn giải đánh dấu PROPOSED trong tài liệu này cần chủ dự án xác nhận khi triển khai.

---

## 2. Kiến trúc tổng quát

```text
             ┌──────────── pipeline phân tích thuần theo (symbol, timeframe, closed bars) ───────────┐
H4 closed ─► │ Swing(H4) ─► Dow(H4) ───────────────────────────────── direction filter (ENTRY-006)   │
H1 closed ─► │ Swing(H1) ─► Dow(H1) ─┬─► Trendline(H1) ─┐                                             │
             │                       └─► S/R levels ────┼─► Entry candidates ─► Risk (sơ bộ)          │
             └──────────────────────────────────────────┴─────────────────────────────┬────────────────┘
                                                                                       ▼
Bid/Ask live (read-only) ─────────────► Touch monitor (ENTRY-007) ─► Risk (chốt theo giá live, RISK-007/008)
                                                                                       ▼
                                      Signal Engine ◄──► Signal Store ─► Telegram Notifier (H1 only, TG-08)
```

- Tầng phân tích là **hàm thuần** trên nến đã đóng + config (ENG-12). Touch monitor là hàm thuần trên (ứng viên đã đóng băng, quote) – I/O lấy quote nằm ở rìa.
- Trạng thái thật cần lưu: Signal Store (ứng viên đã cảnh báo, `NotificationRecord`), mốc `analysis_start_utc` + metadata (DOW-20).
- Live và backtest dùng **cùng** `analyze` + touch logic (ENG-33); backtest thay quote live bằng mô hình chạm thận trọng trên OHLC hoặc tick lịch sử (ENTRY-007, ENTRY-008, RISK-010).

### 2.1. Vòng chạy (PROPOSED)

```text
on H4 bar close T4:  dow_h4 = analyze_dow(closed H4 bars from analysis_start_utc .. T4)
on H1 bar close T1:  snap = analyze_h1(closed H1 bars .. T1, dow_h4 as of T1)   # candidates, frozen h, expiry
                     store.refresh_candidates(snap)                                # cancel per ENTRY-005
every quote tick q:  for c in active candidates: if first_touch(c, q):           # BUY Ask / SELL Bid in band
                         plan = finalize_risk(c, q)                                # RISK-001..010 with live spread
                         if plan.valid and not store.alerted(c.setup_id): store.create_signal(); notify()
```

- Setup và bộ lọc hướng chỉ dùng thông tin tới nến H1/H4 **đã đóng** gần nhất (ENTRY-007, ENTRY-008). H4 chỉ dùng nến đã đóng.
- `analysis_start_utc` / mốc khởi tạo được chọn một lần, ghi vào **manifest** và giữ cố định; restart phục hồi snapshot hợp lệ hoặc replay từ mốc; không reseed bằng 250 nến gần nhất; thiếu/không tin cậy → UNDETERMINED, không tín hiệu (DOW-20, SWING-015). Warm-up mặc định 250 nến thực (SWING-015); warm-up là 250 nến thực đầu tiên **sau** mốc, không ứng viên/tín hiệu trong warm-up; H1 chỉ phát khi H1 và H4 qua warm-up (SWING-022); bootstrap theo SWING-021.
- Nhịp đọc quote, máy chạy: [UNRESOLVED → Q-074]. Xử lý tín hiệu lỡ trong lúc dừng: [UNRESOLVED → Q-075].
- Batch và incremental phải cho kết quả giống nhau (SWING-014; test bắt buộc).

---

## 3. Quy tắc LOCKED ràng buộc thiết kế

| Nhóm | Rule | Hệ quả bắt buộc cho code |
|---|---|---|
| Chung | GEN-01…05, ARCH-001…008 | Chỉ phân tích + thông báo; MT5 read-only; không ML trong điều kiện; không kết luận lợi nhuận trước OOS. |
| Swing | SWG-01…04, SWING-001…014 | ZigZag ATR(14) MT5-compatible, 2 cấp độc lập, xác nhận bằng Close, bất biến, causal. |
| Dow | DOW-01…06, DOW-11…22 | FSM `UNDETERMINED/UP/DOWN/TRANSITION`; phá mốc bằng Close **strict**; phá → TRANSITION, không thẳng sang chiều ngược; chỉ Structural đổi Dow; trendline không đổi Dow. |
| Trendline | TL-01…06, TREND-001…006 | Dựng L1→H1→L2 / H1→L1→H2 trên Structural; chạm ≠ phá; phá bằng nến đóng; trục số nến thực; một đường hoạt động mỗi chiều; bộ lọc bắt buộc. |
| Entry | ENT-01…06, ENT-08, ENTRY-001…008 | 3 nguồn; `h` đóng băng; giao vùng chồng lấn; hủy sau 12 nến H1; H4+H1 cùng hướng; cảnh báo khi giá live chạm lần đầu; không nến xác nhận. |
| Risk | SL-04, TP-01…04, TP-06, RISK-001…010 | SL dưới/ trên pivot Structural + buffer; R từ giá bất lợi nhất + chi phí; R:R net ≥ 2.0; loại khi có cản trước 2R; làm tròn theo `trade_tick_size`. |
| Telegram | TG-01…06, TG-08, TG-09 | 6 trường; không lý do/timeframe/trạng thái; chỉ H1 phát; một tin mỗi setup; không tin hủy (ENTRY-005). |

---

## 4. Market Data (Context 02)

**Trách nhiệm**: chuỗi nến đã đóng H1/H4, UTC, đã kiểm tra; quote Bid/Ask live; thông tin symbol. Không phân tích.

**Tái sử dụng** (D-007 PROPOSED): `MT5Client.fetch_rates`, `BrokerClock`, `quality.*`, `storage.*`, `collect.collect`. Chi tiết: [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) mục 2.1.

1. Bỏ nến chưa đóng theo `open_time + bar_duration <= now` (ENG-22); không đưa nến đang hình thành (ví dụ `copy_rates_from_pos(..., 0, ...)`) vào engine dựa trên Close (DEC-PACK §5).
2. Trùng/sai thứ tự/OHLC sai: theo ENG-24; không sửa giá. Gap: phân loại, không lấp (ENG-23, SWING-011).
3. **H4 tải trực tiếp từ broker** (DEC-PACK §5, đóng Q-009). Phải sửa `cleaning.row_violations` để kiểm lưới H4 theo giờ server broker (hiện kiểm lưới UTC → loại toàn bộ nến H4).
4. **Thời gian**: giữ chuyển đổi giờ server → UTC qua `BrokerClock` (ENG-20, D-006). Câu "MT5 market timestamps are UTC" của DEC-PACK mâu thuẫn bằng chứng đã kiểm chứng → **không áp dụng**; thời gian tick/quote cũng là giờ server, đi qua `BrokerClock` (ENG-20, Q-092 đã đóng – DEC-AGENT-001).
5. Thông tin symbol cần thu thập/lưu: `trade_tick_size`, `point`, `digits` (SWING-009, ENTRY-003, RISK-001, RISK-010 – `point` không phải lúc nào cũng bằng `tick_size`); nguồn giá nến (Bid) – DOW-18.
6. Quote live: `symbol_info_tick` (Bid, Ask, thời điểm) – kiểm tra quote cũ/không hợp lệ (RISK-008). Ngưỡng "stale": [UNRESOLVED – thuộc Q-074, PROPOSED đặt trong config].
7. Test tĩnh toàn repo: không hàm lệnh MT5, không EA/script giao dịch (ENG-50, ENG-53, ENG-54).

**Edge cases**: nến H4 cuối tuần đóng sớm; đổi lịch nghỉ broker; DST lệch lưới H4 UTC; history ngắn hơn yêu cầu; mất kết nối (không ghi file nửa vời); terminal vắng mặt → test bằng mock, tích hợp thật ghi UNVERIFIED.

---

## 5. Swing Detection (Context 03)

### 5.1. Đặc tả

[LOCKED SWG-01…04, SWING-001…020] ([DEC-SWING-001](decisions/DEC-SWING-001.md), [DEC-SWING-002](decisions/DEC-SWING-002.md)):
- **ATR** (SWING-002, SWING-016): period 14; `TR = max(H-L, |H-prevClose|, |L-prevClose|)` với `prevClose` là Close của nến **thực** liền trước (không nến giả – SWING-011); ATR = **SMA của 14 TR gần nhất**; không Wilder RMA; chỉ nến đã đóng; giữ float đầy đủ nội bộ, chỉ làm tròn theo `tick_size` ở đầu ra cần thiết. Tự hiện thực trong Python (gói Python không có `mt5.iATR()`). `features/indicators.atr` (Wilder RMA, TR gap-aware) **không** dùng.
- **Parity** (SWING-017): đối chiếu ≥ 500 giá trị ATR hợp lệ trên dữ liệu thực cùng symbol/timeframe/broker; sai lệch ≤ `max(1e-8, 1e-6 × median ATR)`; không đối chiếu được → trạng thái `ATR PARITY UNVERIFIED`, không tuyên bố khớp MT5, **không bật live alert**. Giá trị tham chiếu MT5 lấy bằng script/indicator MQL5 **chỉ đọc** xuất `iATR` ra CSV (ENG-54), dự phòng xuất thủ công.
- **Hai cấp độc lập** MINOR k=1.5 / STRUCTURAL k=3.0; trạng thái riêng `(symbol, timeframe, level)` (SWING-003, SWING-015).
- **Khởi tạo** (SWING-015): warm-up mặc định 250 nến thực (cấu hình được); pivot đầu tiên qua bootstrap, không mặc định HIGH/LOW; mốc trong manifest, cố định; restart = snapshot hợp lệ hoặc replay từ mốc; không đủ dữ liệu / không tin cậy → không tín hiệu.
- **Equal** (SWING-009, SWING-019): giữ giá thực; `epsilon = max(2*tick_size, 0.02*ATR)` với ATR **đóng băng tại pivot mới hơn**; cực trị bằng tuyệt đối → giữ **lần xuất hiện đầu tiên**; equal không thành HH/LL.
- **Dữ liệu lỗi** (SWING-020): ATR không hợp lệ/0 → tạm dừng cập nhật; OHLC sai → từ chối; trùng mâu thuẫn → lỗi; không nến giả; phân biệt nghỉ hợp lệ / mất dữ liệu trong phiên (tái sử dụng `quality.detect_gaps`); không xác minh được → fail closed; phục hồi bằng replay từ checkpoint/mốc. Gap "unclassified" theo SWING-023: lịch sử chấp nhận + ghi report; ứng viên cắt gap > `quality.max_unexpected_gap_hours` bị hủy (`data_gap`); live fail closed khi dữ liệu không cập nhật.
- STRUCTURAL → Dow chính, Protected, neo Trendline, SL, S/R; MINOR → dao động phụ/nhịp hồi/Entry, không đổi Dow (SWING-013).

### 5.2. State machine (SWING-018, SWING-005…008, SWING-010, SWING-012)

```text
BOOTSTRAP ──(SWING-021: theo dõi run_high + run_low; pivot đầu tiên = phía có Close đảo chiều đủ k*ATR trên nến không cập nhật phía đó; cả hai cùng nến → hoãn)──► SEEK_HIGH | SEEK_LOW
SEEK_HIGH: ứng viên = High cao nhất (giá, thời điểm, ATR đóng băng tại nến đó)
   nến có High > ứng viên        → cập nhật ứng viên (giá, pivot_time, ATR); KHÔNG xác nhận trên nến này
   nến không cập nhật cực trị, Close <= H - k*A, không mơ hồ → CONFIRM (pivot HIGH, confirmed_time = close_time)
   outside bar / thứ tự không suy ra được → hoãn xác nhận
CONFIRM ─► SWITCH: pivot bất biến; ứng viên LOW bắt đầu từ NẾN TIẾP THEO ─► SEEK_LOW (đối xứng)
Tối đa một pivot xác nhận mỗi nến mỗi cấp; batch ≡ incremental replay với cùng dữ liệu + mốc.
```

Cực trị bằng tuyệt đối với ứng viên hiện tại: **không** cập nhật (giữ lần đầu – SWING-019). Phân định "outside bar gây mơ hồ" khi ứng viên đang SEEK_HIGH mà nến vừa có High mới vừa có Close thỏa ngưỡng: theo SWING-018 nến cập nhật cực trị không được xác nhận → không có mơ hồ cần suy đoán [diễn giải của Agent – PROPOSED, cần xác nhận].

### 5.3. Giao diện (PROPOSED)

`detect_swings(candles, swing_config, level, anchor) -> SwingSeries`; `SwingSeries.confirmed(as_of=T)`; `SwingSeries.tentative(as_of=T)` chỉ để hiển thị/log; `SwingState` có thể snapshot/khôi phục (SWING-015).

*Hiện thực (Prompt #05, 2026-11-17 – [swing_engine.md](swing_engine.md), D-013 PROPOSED):* `detect_swings(series, *, manifest, settings, spec, gap_policy, mode)` / `SwingEngine(...).update(series) -> SwingRunResult` (cả hai cấp trong một lần chạy, trạng thái độc lập); `LevelResult.confirmed(as_of)`; ứng viên là `LevelResult.pending()` → `SwingCandidate` (PENDING); checkpoint `SwingSnapshot` (`save_snapshot` / `load_snapshot`); mốc qua `provision_swing_manifest`. Diễn giải outside bar ở §5.2 được hiện thực như ghi (D-013 #2, chờ xác nhận Q-098). *Prompt #06:* `mode` (`HISTORICAL`/`LIVE`) là tham số bắt buộc; manifest gắn `symbol_spec` (D-013 #12–14).

### 5.4. Edge cases phải có test

Hai đỉnh bằng nhau (EH/EL); outside bar (hoãn); râu vượt ngưỡng nhưng Close chưa (không xác nhận); ứng viên cập nhật cực trị + ATR; swing sát gap cuối tuần; nến phẳng; swing ở nến cuối (chỉ tạm thời); dữ liệu bắt đầu giữa sóng.

---

## 6. Dow Structure (Context 04)

### 6.1. Trách nhiệm

Chạy độc lập trên H1 và H4 với pivot **STRUCTURAL** đã xác nhận: gán nhãn, chọn Protected HL/LH, phát hiện phá mốc bằng Close, duy trì FSM. Không tính trendline, Entry, SL, TP.

### 6.2. Thuật toán (mức đặc tả)

Sự kiện được xử lý theo **thời điểm sẵn có/xác nhận tăng dần**, không theo `pivot_time` (DOW-21). Với mỗi nến đã đóng:
1. Nhận pivot STRUCTURAL có `confirmed_time` = `close_time` nến này → nhãn so với pivot Structural **cùng loại liền trước** đã xác nhận: HH/HL/LH/LL; trong epsilon → **EH/EL** (DOW-11, SWING-009). ATR dùng cho epsilon: [UNRESOLVED → SWING-OPEN-04].
2. Protected HL = HL Structural đã xác nhận **ngay trước và dẫn tới** HH Structural xác nhận gần nhất; chỉ cập nhật sau khi HH xác nhận. Protected LH đối xứng với LL (DOW-12, DOW-13).
3. So Close của nến với mốc đang hoạt động, so sánh **strict** theo độ chính xác giá chuẩn hóa, không buffer ATR (DOW-17):
   - `close < PHL` → sự kiện `PROTECTED_HL_VIOLATED`; UP → TRANSITION (DOW-15). `close == PHL` không phải phá. Râu xuyên nhưng Close không vượt → không phá (DOW-02).
   - `close > PLH` → sự kiện `PROTECTED_LH_BROKEN` (ghi log là trigger độc lập); DOWN → TRANSITION (DOW-14, DOW-21).
4. Chuyển trạng thái theo bảng 6.3. Không có ngưỡng ATR/số nến xác nhận nào khác (DOW-06).

Thứ tự trong cùng một nến khi vừa có pivot mới xác nhận vừa có Close vượt mốc: theo DOW-21 (thời điểm sẵn có); hai sự kiện cùng `close_time` – [PROPOSED: xử lý xác nhận pivot trước, rồi so Close với mốc **trước** cập nhật; SWING-018 chỉ quy định tầng Swing, thứ tự ở tầng Dow cần chủ dự án xác nhận].

### 6.3. FSM (DOW-21)

| Từ | Sự kiện / điều kiện | Đến | Rule |
|---|---|---|---|
| (khởi đầu / thiếu `analysis_start_utc`) | – | `UNDETERMINED` | DOW-16, DOW-20 |
| `UNDETERMINED` | Cặp HH+HL rõ ràng đã xác nhận **và** xác lập được Protected HL | `UP` | DOW-16 |
| `UNDETERMINED` | Cặp LL+LH rõ ràng đã xác nhận **và** xác lập được Protected LH | `DOWN` | DOW-16 |
| `UP` | `close < Protected HL` (strict) | `TRANSITION` | DOW-15, DOW-22 |
| `DOWN` | `close > Protected LH` (strict) | `TRANSITION` | DOW-14, DOW-22 |
| `TRANSITION` | Sau điểm phá: HH và HL mới đã xác nhận + mốc Protected xác định được | `UP` | DOW-14, DOW-21 |
| `TRANSITION` | Sau điểm phá: LL và LH mới đã xác nhận + mốc Protected xác định được | `DOWN` | DOW-15, DOW-21 |
| `TRANSITION` | Giá hồi về nhưng chưa có cặp cần thiết | `TRANSITION` (không tự khôi phục xu hướng cũ) | DOW-21 |
| bất kỳ | Râu xuyên mốc, Close không vượt; Close bằng mốc | không đổi | DOW-02, DOW-17 |
| bất kỳ | Trendline bị chạm/phá; pivot MINOR | không đổi | DOW-22, SWING-013 |

Không cảnh báo trong `UNDETERMINED`/`TRANSITION` (DOW-16, DOW-21, ENTRY-006). Nhãn Telegram: `UP` → `UPTREND`, `DOWN` → `DOWNTREND`.

### 6.4. Secondary reaction

Dải 1/3–2/3 chỉ là tham khảo, không điều kiện hiệu lực xu hướng (DOW-04, DOW-19); được dùng để dựng vùng Entry (ENTRY-001). Nhận diện secondary reaction ngoài phạm vi đó: [UNRESOLVED → Q-028 một phần]. Ngưỡng 1.5/3.0 ATR của ZigZag không phải mức hồi tối thiểu (DEC-SWING-001 §5).

### 6.5. Edge cases

Râu xuyên mốc; Close bằng mốc; phá mốc rồi hồi về trong TRANSITION; pivot mới xác nhận cùng nến phá mốc; gap cuối tuần mở vượt mốc (chỉ xét Close); thiếu Protected khi có cặp (vẫn UNDETERMINED); H1 và H4 lệch hướng (không tín hiệu).

### 6.6. Hiện thực (Prompt #07, 2026-11-17 – [dow_engine.md](dow_engine.md), D-014 PROPOSED)

`DowEngine(settings, swing_settings, snapshot).update(series, swing_result) -> DowRunResult`; `analyze_dow(...)` (batch); `DowRunResult.structure` / `structure_at(T)` → `MarketStructure` (DATA_CONTRACTS §3.4); checkpoint `DowSnapshot`. Bảng §6.3 được hiện thực đúng như ghi (hàm thuần `decide_on_pivot` / `decide_on_close`). Thứ tự cùng nến ở §6.2 thành khóa cấu hình bắt buộc `dow.same_bar_order` (`updated_protection` – cấu hình hiện tại – hoặc `prior_protection` = đề xuất ở §6.2); "sau điểm phá" = cả hai pivot của cặp xác nhận trên nến sau nến phá; HH/LL không có HL/LH ngay trước trong UP/DOWN → giữ mốc. Các điểm này chờ xác nhận ở Q-101. §6.4: secondary reaction được hiện thực ở dạng mô tả (nhãn theo 1/3–1/2–2/3), không tham gia FSM.

---

## 7. Trendline (Context 05)

- Input: pivot STRUCTURAL đã xác nhận, `MarketStructure` (chỉ đọc), nến H1. Output: `Trendline` có phiên bản + `TrendlineEvent`.
- Dựng (TREND-001): đường tăng từ L1→H1→L2 với L2 > L1, **và** một nến đã đóng phá lên trên H1 trước khi đường được dùng; đường qua L1–L2. Đường giảm đối xứng H1→L1→H2, H2 < H1, nến đóng dưới L1; đường qua H1–H2. "Phá lên trên H1" = **Close > H1** strict, râu không tính; bear: Close < L1 (TREND-007).
- Nội suy theo **chỉ số nến thực** (không nến cuối tuần giả), tuyến tính theo chỉ số nến (TREND-003).
- Chạm: râu hoặc quote live đi vào dải dung sai, trong khi nến H1 **đã đóng** gần nhất vẫn ở đúng phía. Phá: nến đã đóng vượt đường quá epsilon so sánh giá; râu không tính. Phá → vô hiệu đường như bộ lọc setup; **không** đổi Dow (TREND-002, DOW-22). Độ rộng dải dung sai chạm = nửa độ rộng `h` của ENTRY-003 (**TREND-011, LOCKED** – DEC-TREND-001). Phá strict theo độ chính xác tick, không buffer (**TREND-010**).
- Một đường hoạt động mỗi (symbol, timeframe, chiều); lưu phiên bản và lưu trữ đường cũ; cặp neo xác nhận mới có thể thay đường; Dow rời chiều tương ứng → vô hiệu cho tới khi có đường hợp lệ mới (TREND-004).
- Không repaint: đường chỉ khả dụng khi neo + điều kiện phá đã xác nhận; chiếu từ chỉ số nến của pivot lịch sử nhưng không phát tín hiệu hồi tố (TREND-006).
- Bộ lọc (TREND-005): BUY cần Dow UP và Close H1 đã đóng gần nhất **trên** đường tăng hoạt động; SELL đối xứng; không có đường hợp lệ → không tín hiệu. Không yêu cầu giá chạm đường.

- L2 phải được Dow gắn nhãn HL, H2 nhãn LH (**TREND-008**); đường chỉ ACTIVE nếu Dow cùng khung đang cùng chiều lúc đường hình thành, không tự bật lại (**TREND-009**).

### 7.1. Hiện thực (Prompt #09, 2026-11-17 – [trendline_engine.md](trendline_engine.md), D-015 LOCKED – Q-102)

`src/gold_forecast/strategy/trendline/`: `TrendlineEngine(settings).update(series, swing_result, dow_result)` → `TrendlineRunResult` (`lines`, `candidates`, `events`, `state_at(T)`, `bar_index_at`, `next_bar_index`, `snapshot`); `trend_filter(state, side, tick)` (TREND-005, H1); `assess_touch(line, bar_index, probe, last_close, h, tick)` (TREND-011); `timeframe_context(h1_trendlines, h4_dow, T)`. Bộ neo = 3 pivot Structural liên tiếp; Close phá đầu tiên sau nến pivot anchor_2 và trước/tại nến xác nhận pivot kế tiếp (nếu không: ứng viên hết hạn); đường mới nhất thay đường ACTIVE; thứ tự trong nến và các điểm khác: D-015 (Q-102).

Edge cases: hai neo cùng giá (→ nhãn EL/EH, không dựng đường – TREND-008); neo mới thay đường khi đang có ứng viên (ứng viên trendline bị hủy theo ENTRY-005 "structural leg replaced"? – [PROPOSED diễn giải]); đường bị phá rồi giá quay lại (đường vẫn vô hiệu).

---

## 8. Entry Zone (Context 06)

### 8.1. Khái niệm

| Khái niệm | Định nghĩa kỹ thuật | Rule |
|---|---|---|
| Entry Candidate | Vùng giá ứng viên từ một nguồn (hoặc giao của nhiều nguồn) tạo tại `created_at` = `close_time` nến H1, gắn trạng thái Dow H1/H4 | ENT-01, ENTRY-008 |
| Zone boundaries | `CORRECTION_ZONE`: tâm tại 1/3, 1/2, 2/3 của impulse Structural đã xác nhận gần nhất, nửa rộng `h`, cắt trong hành lang 1/3–2/3. `HL_LH_RETEST`: quanh HL (UP)/LH (DOWN) Structural đã xác nhận, nửa rộng `h` [PROPOSED tâm = giá pivot]. `TRENDLINE_INTERACTION`: quanh giá trị đường chiếu tới nến hiện tại, nửa rộng `h`, đóng băng khi cảnh báo | ENTRY-001…003 |
| `h` | `max(0.10*ATR14, 2*current_spread, 2*tick_size)`, **đóng băng** khi tạo setup | ENTRY-003 |
| Phía giá | BUY: dải **Ask**; SELL: dải **Bid**; quy đổi mức phân tích (Bid) sang giá thực thi bằng spread đồng thời; `entry_low <= entry_high` | ENTRY-003, ENTRY-008 |
| Chồng lấn | Cùng symbol, H1, chiều, chân cấu trúc → **giao**; thứ tự source ID xác định; một tín hiệu cho cùng tương tác; không chồng lấn → ứng viên riêng | ENTRY-004 |
| Hiệu lực / hủy | Hủy khi: lệch hướng H1/H4; phá Protected; bộ lọc trendline mất hiệu lực; chân cấu trúc bị thay; SL/TP lý thuyết bị chạm trước khi vào (chỉ dùng thông tin đã có); sau **12 nến H1 đã đóng**. Không gửi tin hủy | ENTRY-005 |
| Đủ điều kiện | H4 và H1 cùng UP (BUY) / cùng DOWN (SELL); TREND-005 thỏa; không UNDETERMINED/TRANSITION/ngược xu hướng | ENTRY-006, TREND-005 |
| Cảnh báo | Ở **lần chạm đầu tiên** của quote live vào vùng của ứng viên đủ điều kiện; không cảnh báo khi còn xa; không nến xác nhận | ENTRY-007 |
| Snapshot | ID neo cấu trúc, ATR/spread, phiên bản đường, nguồn, thời điểm tạo và hết hạn | ENTRY-008 |

Hồi < 1/3 không làm mất xu hướng nhưng không tạo `CORRECTION_ZONE`; có thể tạo nguồn khác nếu đủ điều kiện (ENTRY-001).

### 8.2. Edge cases

Quote đã nằm trong vùng ngay khi ứng viên được tạo (lần chạm đầu tiên = quote đầu tiên sau khi tạo? – [PROPOSED diễn giải, cần xác nhận]); giao vùng rỗng (không có vùng hợp lưu, giữ ứng viên riêng?) – [PROPOSED: giao rỗng ≡ không chồng lấn]; ứng viên hết hạn đúng lúc chạm; spread tăng đột biến giữa lúc tạo và lúc chạm (RISK-008 kiểm tra lại).

### 8.3. Hiện thực (Prompt #11, 2026-11-18 – [entry_engine.md](entry_engine.md), D-016 PROPOSED – Q-103)

`src/gold_forecast/strategy/entry/`: `analyze_entries(h1_series, h1_swing, h1_dow, h1_trendlines, h4_dow, spec, settings=)` → `EntryRunResult` (`candidates`, `events`, `bar_records`, `state_at(T)`); `EntryMachine.step(EntryBarView)` là đường code duy nhất cho replay và live; `alertable_zones(state)` (hợp lưu ENTRY-004 ở nến đang hình thành); `evaluate_touch` / `detect_touches(state, TouchObservation, TouchLedger)` → `TouchEvent`; `replay_bar_touches` (mô hình chạm theo nến, chỉ replay). Quyết định của chủ dự án trước khi code: ENTRY-009…012 ([DEC-ENTRY-001](decisions/DEC-ENTRY-001.md)) – trả lời các điểm mở của §8.2: quote đã trong vùng lúc tạo = chạm đầu (ENTRY-010); giao rỗng = không chồng lấn (ENTRY-004, D-016 #6). Ứng viên hết hạn đúng lúc chạm: hết hạn ở **close** nến thứ 12, chạm trong nến đó vẫn tính (D-016). Spread tăng giữa tạo và chạm: kiểm tra ở Risk (RISK-008, Context 07). Không cảnh báo nào được phát ở Context 06 (`alert_eligible=False`).

*Prompt #12 (review, 2026-11-19 – D-016 LOCKED, ENTRY-013):* luồng đã xác nhận – (1) kiểm tra đầu vào fail closed gồm hash chain nến H1 ↔ Dow/Trendline; (2) mỗi nến H1 đóng: hủy do gap → hủy/hết hạn ENTRY-005 → điều kiện ENTRY-006/TREND-005 → 3 nguồn → ứng viên mới (khóa ENTRY-013); (3) tầng chạm tách riêng: vùng chạm được (hợp lưu ENTRY-004) → `evaluate_touch` (ENTRY-010) → `TouchEvent` (không phải cảnh báo) + `TouchLedger`. `EntryEngine.update` xử lý chỉ nến mới (≈ 0,05 s/nến trên dữ liệu thật) và `EntrySnapshot` cho restart; `analyze_entries` dùng cùng đường code.

---

## 9. Risk Engine – SL / TP (Context 07)

| Bước | Đặc tả | Rule |
|---|---|---|
| Giá vào để tính R | Giá thực thi bất lợi nhất: BUY `entry_high` (Ask), SELL `entry_low` (Bid); cộng slippage mô phỏng (mặc định 1 tick mỗi phía, cấu hình được) và phí broker; không dùng giữa vùng | RISK-003, RISK-007 |
| SL | BUY: dưới HL **Structural** đã xác nhận gần nhất **dưới `entry_low`**; không có → Protected HL hợp lệ dưới vùng; không có → loại. SELL đối xứng (LH / Protected LH). `buffer=max(0.25*ATR14, current_spread, 2*tick_size)`. Swing đặt SL có thể khác Protected (SL-04) | RISK-001, RISK-002 |
| S/R lịch sử | Pivot Structural đã xác nhận trong **300 nến H1 đã đóng** tính tới lúc tạo setup, nằm phía đối diện của entry, không dùng pivot tương lai | RISK-009, TP-03 |
| TP | `TP_2R` = giá cho net R:R 2.0. `L` = mức đối diện đầu tiên vượt `TP_2R` trong tập RISK-009; không có `L` → `TP = TP_2R`; `TP_ext = L − 0.10*ATR14` (BUY) / `L + 0.10*ATR14` (SELL); net reward tại `TP_ext` ≥ 2.5R → `TP = TP_ext` nhưng không vượt `TP_4R`; ngược lại `TP_2R` | RISK-006, RISK-012, TP-02 |
| Cản trước 2R | Có pivot STRUCTURAL đã xác nhận trong tập RISK-009 nằm giữa giá vào bất lợi nhất và `TP_2R` (gồm đúng `TP_2R`; BUY: HIGH `worst_entry < level <= TP_2R`; SELL đối xứng) → **loại**; không tính pivot MINOR | RISK-005, RISK-011 |
| Ngưỡng R:R | R:R **net ≥ 2.0**, không đạt → loại | RISK-004, TP-01 |
| Quy tắc loại | Dữ liệu cấu trúc/ATR/độ chính xác/spread/quote không hợp lệ hoặc cũ; SL nằm trong/sai phía vùng; SL cách giá vào bất lợi nhất > **4 ATR**; spread > **0.15 ATR**; cản trước 2R; ứng viên hết hạn; trùng setup đã cảnh báo | RISK-008 |
| Chi phí | Dùng Bid/Ask và spread thật; thiếu dữ liệu phí → đánh dấu `cost_model_incomplete`, không tuyên bố R:R net đã kiểm chứng | RISK-007 |
| Làm tròn | SL/TP/giới hạn giá làm tròn **giữ ràng buộc** theo `trade_tick_size`: SL ra xa Entry (BUY xuống, SELL lên); `TP_2R` ra xa Entry (giữ net ≥ 2.0); `TP_ext`/`TP_4R` về phía Entry. *(Đề xuất PROPOSED cũ "mọi TP về phía Entry" bị thay bởi RISK-016 – DEC-RISK-001.)* | RISK-010, RISK-016 |
| Backtest | Chạm trên OHLC Bid: BUY entry quy đổi sang Ask; SL/TP SELL theo đúng phía giá | RISK-010, DOW-18 |

Thời điểm tính: kế hoạch **chốt** tại lúc chạm với spread live (RISK-007, RISK-008); *(Prompt #13: không có kế hoạch sơ bộ lúc tạo ứng viên – điều kiện "SL/TP chạm trước khi vào" của ENTRY-005 được kiểm tra lúc chạm trên các nến đã đóng, RISK-017.)* **ATR14** cho Entry/Risk = SWING-016 trên H1, giá trị của nến H1 đã đóng gần nhất lúc tạo setup, đóng băng; spread trong RISK-001/RISK-008 là spread live lúc chạm (RISK-013).

Validation hình học (PROPOSED): BUY `sl < entry_low <= entry_high < tp`; SELL `tp < entry_low <= entry_high < sl`. Vi phạm → loại, không sửa giá.

*Bổ sung (DEC-RISK-001, 2026-11-19):* phí null → loại (RISK-014); pivot SL = HL/LH xác nhận muộn nhất ngoài vùng (RISK-015); làm tròn giữ ràng buộc (RISK-016); SL/TP chạm trước khi vào kiểm tra ở Risk (RISK-017); mốc hợp lưu = thành viên tạo muộn nhất (RISK-018).

*Hiện thực (Prompt #13):* `src/gold_forecast/strategy/risk/` – `RiskEngine(entry_run, dow_run, h1_series, spec, settings).assess(touch, alerted=)` → `RiskPlan`; `assess_risk` (một lần). Phía giá: BUY SL/TP theo Bid, SELL SL/TP theo Ask; spread chỉ tính một lần. Công thức chi phí và các bước: [risk_engine.md](risk_engine.md) §3. Diễn giải kỹ thuật: [D-017](DECISIONS.md) (LOCKED, Prompt #14 – gồm (i): lần chạm đọc trên trạng thái cũ hơn nến đóng gần nhất → loại).

### 9.1. Đòn bẩy Binance Futures (Context 07 – LEV-001…004, DEC-LEV-001)

Hàm thuần (ENG-12), đặt trong tầng Risk (vị trí đề xuất `strategy/risk/leverage.py` – PROPOSED), **không** import client Binance/MT5, không I/O:

```text
compute_futures_leverage(side, entry_price, sl_price, *, margin_usdt, target_loss_usdt, contract) -> FuturesLeverage
  distance_ratio       = abs(entry_price - sl_price) / entry_price
  leverage_theoretical = target_loss_usdt / (margin_usdt * distance_ratio)        # LEV-002, không làm tròn
```

| Hạng mục | Đặc tả | Rule / câu hỏi |
|---|---|---|
| Công thức | Như trên; LONG (BUY) và SHORT (SELL) cùng công thức | LEV-002, LEV-003 |
| Tham số | `margin_usdt = 5`, `target_loss_usdt = 5`, `contract = "XAUUSDT"` từ config (`futures_leverage`, §13) | LEV-002, ENG-14, GEN-02 |
| Đầu vào | Giá do Signal Engine truyền vào; hàm không tự chọn giá trong vùng | LEV-003; chọn giá: Q-099 |
| Đầu vào lỗi | Giá không hữu hạn/≤ 0, `entry == SL`, tham số ≤ 0 → lỗi rõ ràng, không tạo số giả. Hướng SL sai phía đã bị RISK-008 loại trước đó | ENG-15, RISK-008 |
| Phạm vi | Không phí, funding, trượt giá; không liquidation, không margin mode; không lọc tín hiệu theo leverage | LEV-004 |
| Hiển thị | Làm tròn / giới hạn sàn / leverage < 1: chưa chốt → hàm trả số lý thuyết, định dạng ở Context 09 | Q-100 |
| Test (ENG-60/61) | Ví dụ tính tay: entry 3002, SL 2996, margin 5, loss 5 → `d = 6/3002`, leverage = 3002/6 ≈ 500.33; SHORT đối xứng; margin ≠ loss (ví dụ 10 / 5 → một nửa); `entry == SL` → lỗi; test tĩnh không có import Binance/hàm lệnh | LEV-001…004 |

---

## 10. Signal Engine (Context 08)

- Phối hợp: ứng viên + kế hoạch chốt → `TradeSignal`; **không** tự tính swing/Dow/trendline/vùng/SL/TP (ARC-07).
- Chỉ H1 phát cảnh báo; H4 là bộ lọc hướng (TG-08). Một cảnh báo cho mỗi setup identity ổn định (TG-09); thành phần khóa: [UNRESOLVED → Q-071 một phần – PROPOSED: symbol + side + chân cấu trúc (ID pivot) + nguồn/nguồn giao đã sắp xếp].
- Tín hiệu đã gửi bất biến (ARC-06); V1.1 không gửi tin hủy/trạng thái (ENTRY-005); vòng đời nội bộ: [UNRESOLVED → Q-070 một phần].
- Khởi động lại: Store là nguồn sự thật; không gửi lại setup đã cảnh báo; tín hiệu lỡ trong lúc dừng: [UNRESOLVED → Q-075]. Lưu trữ: [UNRESOLVED → Q-004].
- *(DEC-LEV-001, Context 08)* Khi chốt tín hiệu: gọi `compute_futures_leverage` với Entry/SL của `RiskPlan` (giá nào: [UNRESOLVED → Q-099]); gắn `FuturesLeverage` và `rr` (= `rr_net`, xác nhận Q-100 c) vào `TradeSignal`; lưu cả hai trong Store. Leverage không làm đổi trạng thái hợp lệ của tín hiệu (LEV-004).

*Hiện thực (Prompt #15, [DEC-SIGNAL-001](decisions/DEC-SIGNAL-001.md), SIGNAL-001…006):* `src/gold_forecast/signals/` – `SignalEngine(risk_engine=, entry_run=, settings=, leverage_settings=, ledger=).process(touch, processed_at=)` → `SignalProcessing(decision, is_new, ledger)`; `decide(...)` thuần; `live_gate_reasons(...)`; `SignalStore` (JSON + JSONL). Khóa = `zone_id` (Q-071 đóng); lần chạm đầu tiêu thụ vùng; không tin cập nhật/hủy (Q-070 đóng); không gửi muộn/hồi tố (Q-075 đóng, TREND-006); lưu file (Q-004 đóng); leverage trên `worst_entry` (Q-099 đóng). Ngưỡng tuổi quote vẫn `null` (Q-074) → không tín hiệu nào `READY`. Diễn giải kỹ thuật: [D-019](DECISIONS.md) (PROPOSED, Q-109). Hướng dẫn: [signal_engine.md](signal_engine.md).

*Review (Prompt #16):* `process(touch, processed_at=, persist=)` – callback ghi chạy trước khi nhận sổ mới (lỗi ghi = chưa quyết định); plan phải khớp đúng lần quan sát (`plan_matches_touch`); chạm khác symbol → `BLOCKED symbol_mismatch` không lưu; khóa trong engine; bất biến chéo khi nạp store. Trạng thái: OFFLINE VERIFIED, LIVE BLOCKED. Bàn giao Telegram: [AGENT_HANDOFF.md](AGENT_HANDOFF.md) "Bàn giao Context 09 – Prompt #17"; hạn gửi một READY đã lưu: Q-110.

---

## 11. Telegram Notification (Context 09)

### 11.1. Yêu cầu LOCKED

TG-01…06, TG-08, TG-09, **TG-10**, ARCH-006. Mẫu gốc (giữ để lưu vết):

```text
XAUUSD — BUY
Xu hướng: UPTREND
Entry: 3000 - 3002
SL: 2996
TP: 3014
```

Mẫu TG-10 (DEC-LEV-001) – thêm R:R và leverage *(mẫu hiện hành đã chốt theo TG-13…TG-16: STRATEGY_RULES §8.2)*:

```text
XAUUSD — BUY
Xu hướng: UPTREND
Entry: 3000 - 3002
SL: 2996
TP: 3014
R:R: {rr}
Leverage (Binance XAUUSDT): {leverage}x
```

### 11.2. Chi tiết kỹ thuật (PROPOSED trừ khi ghi khác)

| Hạng mục | Đề xuất | Câu hỏi |
|---|---|---|
| Signal ID / dedup | ID xác định từ setup identity; kiểm tra Store trước khi gửi | Q-071 |
| Telegram API | Bot API `sendMessage` qua HTTPS; import lazy | Q-073 |
| Secret | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` trong `.env`, rỗng trong `.env.example` | Q-073 |
| Retry | Có giới hạn, backoff cho mạng/5xx/429; 4xx khác → `NOTIFY_FAILED` | – |
| Ngữ nghĩa giao nhận | at-least-once hay at-most-once | Q-077 |
| Số trong tin | Giá đã làm tròn theo `trade_tick_size` (RISK-010); định dạng hiển thị | Q-072 |
| Test | Mock HTTP; tin gồm 6 trường TG-02 + R:R + leverage (TG-10), không timeframe/lý do/trạng thái | – |
| Leverage | Hiển thị `FuturesLeverage.leverage_display`; làm tròn / giới hạn sàn / leverage < 1 | Q-100 |

*Đã chốt (2026-11-21, [DEC-TG-001](decisions/DEC-TG-001.md), TG-11…TG-17) và hiện thực (Prompt #17 – [telegram_engine.md](telegram_engine.md), `src/gold_forecast/notify/`, D-020 PROPOSED – Q-112):* bảng trên chỉ còn để lưu vết. Thực tế: Bot API `sendMessage` bằng thư viện chuẩn (không thư viện Telegram, không import nặng); bí mật `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_IDS` (danh sách, thay cho `TELEGRAM_CHAT_ID`); giao nhận at-least-once trong hạn gửi `telegram.delivery.max_delay_seconds` (`null` → không gửi); trạng thái `DeliveryRecord` riêng (`SENDING`/`RETRY_WAIT`/`DELIVERED`/`FAILED`/`EXPIRED`, DATA_CONTRACTS §9.2) – `TradeSignal` không đổi; retry 3 lần, 5 s × 2^(n−1) hoặc `retry_after`; định dạng theo TG-13…TG-16 (mẫu hiện hành: STRATEGY_RULES §8.2); leverage hiển thị tính trong formatter (không có trường `leverage_display`). Trạng thái: OFFLINE FUNCTIONAL, LIVE BLOCKED.

---

## 12. Backtest & Validation (Context 10)

Bar-by-bar bằng đúng `analyze` + touch logic (ENG-33); **chỉ mô phỏng** (ARCH-007, ENG-57). Chạm mô phỏng thận trọng trên OHLC, ghi rõ sự mơ hồ trong nến; ưu tiên tick lịch sử nếu có (ENTRY-007, ENTRY-008); quy đổi Ask/Bid (RISK-010). Mô hình khớp chi tiết, nến chạm cả SL và TP, IS/OOS, chỉ số: [UNRESOLVED → Q-080 một phần]. Không chọn tham số trên OOS (ENG-34); không tối ưu TP/SL (TP-06); không kết luận lợi nhuận (GEN-05, DEC-PACK §4).

---

## 13. Cấu hình chiến lược (PROPOSED – chưa tạo file)

`configs/strategy.yaml`, loader có kiểm tra schema (ENG-14); khóa UNRESOLVED = `null` → engine phụ thuộc từ chối chạy (ENG-15). Tên khóa là PROPOSED; giá trị LOCKED lấy đúng từ rule.

```yaml
rule_version: V1.1
timeframes: {direction_filter: H4, execution: H1}        # ENTRY-006, TG-08
analysis_start_utc: null        # DOW-20: chosen once at provisioning, persisted with metadata (not a config default)
swing:
  algorithm: zigzag_atr
  atr: {period: 14, method: sma_true_range}             # SWING-001, SWING-016 (no Wilder RMA)
  atr_parity: {min_values: 500, abs_tol: 1.0e-8, rel_median_tol: 1.0e-6}   # SWING-017
  levels: {minor: 1.5, structural: 3.0}                  # SWING-003
  warmup_bars: 250                                       # SWING-015 (configurable)
  equal_tolerance: {tick_mult: 2, atr_mult: 0.02, atr_at: newer_pivot}     # SWING-009, SWING-019
  bootstrap: run_high_run_low  # SWING-021
  warmup_position: after_anchor_no_signals   # SWING-022
  unclassified_gap: {history: accept_and_report, cancel_candidates_over_hours: quality.max_unexpected_gap_hours, live: fail_closed}   # SWING-023
dow:
  close_break: strict           # DOW-14, DOW-15, DOW-17 (no ATR buffer)
trendline:                      # implemented (Prompt #09) - all values LOCKED, checked on load
  anchor_relation: dow_label    # TREND-008
  break_prerequisite: strict_close   # TREND-001 / TREND-007
  axis: real_bar_index          # TREND-003
  line_break: strict_close_normalized_tick   # TREND-002 / TREND-010
  dow_gating: matching_at_birth # TREND-004 / TREND-009
  touch_band: entry_half_width  # TREND-011 (h of ENTRY-003)
entry:                          # implemented (Prompt #11) - all values LOCKED, checked on load
  timeframe: H1                 # ENTRY-006
  direction_timeframe: H4       # ENTRY-006
  sources: [TRENDLINE_INTERACTION, CORRECTION_ZONE, HL_LH_RETEST]   # ENTRY-008 (order = ENTRY-004 source order)
  correction_fractions: ["1/3", "1/2", "2/3"]                       # ENTRY-001 (exact fractions as strings)
  half_width: {atr_mult: 0.10, spread_mult: 2, tick_mult: 2}         # ENTRY-003
  atr_period: 14                # RISK-013
  spread_source: h1_bar_spread  # ENTRY-009
  expiry_h1_bars: 12            # ENTRY-005
  touch_rule: inside_zone       # ENTRY-010
  recreation: once_per_reference_and_leg  # ENTRY-013 (supersedes ENTRY-011)
  retest_pivot: latest_labeled  # ENTRY-012
  structural_leg: dow_latest_impulse  # ENTRY-012
  confluence: intersection      # ENTRY-004
risk:                           # implemented (Prompt #13) - see configs/strategy.yaml for the exact keys
  sl_buffer: {atr_mult: 0.25, spread_mult: 1, tick_mult: 2}          # RISK-001
  min_net_rr: 2.0               # RISK-004 (TP-01)
  tp_default_r: 2.0             # RISK-006
  tp_extension: {max_r: 4.0, min_net_r: 2.5, offset_atr_mult: 0.10}  # RISK-006, RISK-012
  obstacle: {source: structural_pivots, include_tp2r_level: true}    # RISK-005, RISK-011
  atr_source: {method: swing_016_sma, timeframe: H1, frozen_at: setup_creation}   # RISK-013
  slippage_ticks_per_side: 1    # RISK-007
  fees: null                    # RISK-007 / RISK-014: absent -> cost model incomplete -> REJECTED
  max_sl_atr: 4.0               # RISK-008
  max_spread_atr: 0.15          # RISK-008
  sr_lookback_h1_bars: 300      # RISK-009
futures_leverage:               # LEV-001…004, DEC-LEV-001 (display only, no trading)
  exchange: binance_futures
  contract: XAUUSDT             # GEN-02: not hardcoded in logic
  margin_usdt: 5.0              # LEV-002 default
  target_loss_usdt: 5.0         # LEV-002 default
  entry_price_source: null      # Q-099 (PROPOSED: worst_entry of RiskPlan)
  display_rounding: null        # Q-100
  max_exchange_leverage: null   # Q-100 (from config, never from an API call)
signal:                         # implemented (Prompt #15) - see configs/strategy.yaml (all LOCKED, DEC-SIGNAL-001)
  setup_identity: zone_id       # SIGNAL-001 (Q-071)
  # quote age limit = configs/market_data.yaml quote.max_age_seconds (null, Q-074)
```

`configs/telegram.yaml` [PROPOSED]: retry, timeout, định dạng số (Q-072). Bí mật chỉ trong `.env`.

---

## 14. Quy tắc kiểm thử

| Quy tắc | Nguồn |
|---|---|
| Thuật toán test trên chuỗi nến viết tay, kỳ vọng tính tay | ENG-60 |
| Mỗi rule LOCKED hiện thực có ≥ 1 test mang rule ID | ENG-61 |
| Biên bắt buộc: râu xuyên mốc không phá; Close **bằng** mốc không phá (DOW-17); phá → TRANSITION, không thẳng sang chiều ngược (DOW-14/15); TRANSITION không tự khôi phục (DOW-21); trendline phá không đổi Dow (DOW-22); pivot MINOR không đổi Dow (SWING-013); không tín hiệu khi H1/H4 lệch hoặc UNDETERMINED/TRANSITION (ENTRY-006); không đường hợp lệ → không tín hiệu (TREND-005); hết hạn sau 12 nến H1 (ENTRY-005); R:R net < 2 → loại (RISK-004); SL > 4 ATR / spread > 0.15 ATR → loại (RISK-008); tin không có timeframe/lý do/trạng thái (TG-03) | ENG-61 |
| Test cắt dữ liệu mọi tầng; batch ≡ incremental replay ≡ live | ENG-31, SWING-014 |
| Parity ATR với MT5: ≥ 500 giá trị thực, ngưỡng `max(1e-8, 1e-6 × median ATR)`; chưa chạy → `ATR PARITY UNVERIFIED` và live alert tắt | SWING-002, SWING-016, SWING-017 (dữ liệu tham chiếu: ENG-54) |
| Spec test hàm chưa hiện thực: `xfail(raises=NotImplementedError, strict=True)` | ENG-62 |
| MT5, Telegram mock; tích hợp MT5 thật chưa chạy → ghi UNVERIFIED | ENG-63, DEC-PACK §5 |
| Test tĩnh toàn repo: không hàm lệnh MT5, không EA/script giao dịch | ENG-50, ENG-53, ENG-54 |
| BUY/SELL đối xứng (RISK-002) có test cho cả hai chiều và đúng phía giá Ask/Bid | RISK-002, ENTRY-008 |

---

## 15. Phần chưa đủ thông tin để code

| Module | Có thể làm khi rule đã đủ | Còn chặn |
|---|---|---|
| Market Data | Sửa lưới H4, `SymbolSpecification`, `MarketQuote`, manifest, test ENG-50/53/54 | **Không** (Q-008, Q-090, Q-092 đã đóng) |
| Swing | SWING-001…023 | Không câu hỏi mở; live alert cần chạy parity (SWING-017) |
| Dow | FSM DOW-11…22 trên pivot viết tay | Phụ thuộc Swing; thứ tự pivot/Close cùng nến ở tầng Dow (PROPOSED §6.2) |
| Trendline | TREND-001…011 – **đã hiện thực** (Prompt #09) | Không (D-015 LOCKED; review Prompt #10 xong) |
| Entry | ENTRY-001…012 – **đã hiện thực** (Prompt #11) | D-016 (Q-103), Q-104 chờ nghiệm thu; ENTRY-005 "SL/TP chạm trước" cần Risk (07); quote live cần Q-074; live alert cần parity |
| Risk | RISK-001…018; LEV-001…004 (hàm leverage nhận giá làm tham số) – **đã hiện thực** (Prompt #13) | D-017 LOCKED (Prompt #14); phí chưa nhập (RISK-014); live cần parity ATR |
| Signal | SIGNAL-001…006, TG-05/08/09; gắn leverage + R:R – **đã hiện thực** (Prompt #15), **review xong** (Prompt #16, OFFLINE VERIFIED) | D-019 (Q-109) chờ xác nhận; Q-074 ngưỡng tuổi quote `null` → không tín hiệu READY; live cần parity ATR (LIVE BLOCKED) |
| Telegram | TG-01…06, TG-08…TG-17 – **đã hiện thực** (Prompt #17, offline) | D-020 (Q-112) chờ xác nhận; hạn gửi `null` (TG-11) + mọi live gate phía trên → LIVE BLOCKED; smoke test Telegram live chưa chạy |
| Backtest | – | Q-080 |
