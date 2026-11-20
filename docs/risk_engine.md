# SL / TP / Risk Engine V1.1 (Context 07)

Hướng dẫn kỹ thuật cho `src/gold_forecast/strategy/risk/`. Luật nằm ở [STRATEGY_RULES.md](STRATEGY_RULES.md) §6, §7, §7.1, §7.2 (SL-04, TP-01…04, TP-06, RISK-001…018, LEV-001…004). File này chỉ mô tả cách hiện thực.

- Quyết định của chủ dự án trước khi code: [DEC-RISK-001](decisions/DEC-RISK-001.md) (RISK-014…018, hàm leverage).
- Thiết kế kỹ thuật: [D-017](DECISIONS.md) – **LOCKED** (chủ dự án chấp nhận Q-106, Prompt #14).
- Trạng thái: Prompt #13 triển khai, Prompt #14 review + sửa R1–R3 → **COMPLETED (offline)**. **Không** cảnh báo/Telegram: Signal Engine (Context 08) chưa có, ATR parity UNVERIFIED (SWING-017).

## 1. Vị trí trong pipeline

```text
H1 CandleSeries ─► Swing ─► Dow (H1) ─► Trendline ─┐
H4 CandleSeries ─► Swing ─► Dow (H4) ──────────────┼─► Entry ─► EntryRunResult ─┐
                                                   │                           │
quote / nến đã đóng ─► TouchObservation ─► detect_touches ─► TouchEvent ───────┤
                                                                               ▼
                         RiskEngine(entry_run, dow_run (H1), h1_series, spec, settings)
                                          .assess(touch) ─► RiskPlan (VALID / REJECTED + lý do)
```

- Engine chỉ **đọc**: `EntryRunResult.candidate/state_at`, `DowRunResult.structure_at`, nến H1 (high/low/spread cho RISK-017). Không tính lại swing, Dow, trendline hay vùng Entry; không sửa kết quả của chúng (ENG-13; có test so trước/sau).
- Không gọi MT5, không Telegram, không sàn giao dịch, không ghi file, không lệnh (ARCH-001…008). Test quét tĩnh: `tests/test_risk_safety.py`.
- `RiskEngine` kiểm tra **một lần** khi dựng: symbol, khung H1, mốc phân tích, tick, cơ sở giá, số nến, **hash chain** nến H1 so với snapshot của Entry và Dow, và identity snapshot Entry (hash tham số Dow/Swing) khớp Dow run truyền vào (Prompt #14 R3). Sai → `is_blocked`, mọi plan `REJECTED inputs_inconsistent` (không sửa dữ liệu).

## 2. API

```python
from gold_forecast.strategy.risk import (
    RiskEngine,
    assess_risk,
    compute_futures_leverage,
    load_leverage_settings,
    load_risk_settings,
)

settings = load_risk_settings()  # mục `risk` của configs/strategy.yaml
engine = RiskEngine(entry_run=res, dow_run=h1_dow, h1_series=h1, spec=spec, settings=settings)
# alerted: zone_id / touch_event_id / candidate id đã được cảnh báo (Signal Store - Context 08)
plan = engine.assess(touch, alerted=frozenset())
plans = engine.assess_many(touches)

plan.status, plan.reject_reasons  # VALID ⇔ không lý do
plan.worst_entry, plan.sl_price, plan.tp_price, plan.rr_net, plan.rr_gross
plan.stop  # StopReference: pivot đặt SL (≠ protected – SL-04)
plan.opposing_levels, plan.obstacles  # RISK-009 / RISK-011
plan.to_dict()  # bản ghi JSON (lưu trữ: Context 08)

lev = compute_futures_leverage(side, entry, sl, settings=load_leverage_settings(), computed_at=t)
```

Hàm thuần dùng lại được (unit test, backtest): `sl_buffer`, `round_to_tick`, `rounding_direction`, `worst_entry`, `CostModel`, `meets_ratio`, `resolve_stop_reference`, `opposing_levels`, `find_obstacles`, `extension_level`, `plan_targets`, `reached_before_entry`.

## 3. Các bước của một đánh giá

| # | Bước | Chi tiết | Rule |
|---|---|---|---|
| 1 | Nhất quán đầu vào | Lần chạm cùng symbol/H1/cơ sở giá; `state_as_of` là close của một nến đã xử lý **và** là nến đóng gần nhất trước `window_start` (có nến mới hơn đã đóng → `touch_state_stale`, Prompt #14 R1); mỗi thành viên tồn tại, **ACTIVE** tại `state_as_of`, cùng chiều và leg; vùng thực thi khớp `executable_band(analysis, spread)` | RISK-008 |
| 2 | Mốc tham chiếu | Thành viên tạo muộn nhất (hòa → thứ tự nguồn ENTRY-004, rồi id). ATR14 = `atr14` đóng băng của thành viên đó; spread = spread live của lần chạm | RISK-018, RISK-013 |
| 3 | Dow | H1 và H4 (bản ghi Entry tại `state_as_of`) cùng chiều lệnh; Dow H1 READY và cùng chiều; TRANSITION/UNDETERMINED → loại | ENTRY-006, DOW-21 |
| 4 | Hợp lệ | ATR > 0 hữu hạn, spread ≥ 0, tick khớp; trùng setup; spread > 0,15·ATR (strict) → loại | RISK-008 |
| 5 | Giá vào | BUY `entry_high` (Ask), SELL `entry_low` (Bid) | RISK-003, TP-04 |
| 6 | Pivot SL | HL (BUY) / LH (SELL) Structural xác nhận **muộn nhất** tới `state_as_of`, giá strict ngoài vùng; không có → Protected ACTIVE ngoài vùng; không có → loại | RISK-001, RISK-015, SL-04 |
| 7 | SL | `buffer = max(0.25·ATR14, spread, 2·tick)`; BUY `pivot − buffer` làm tròn **xuống**, SELL `pivot + buffer` làm tròn **lên**; SL phải strict ngoài vùng; `|E − SL| > 4·ATR` (strict) → loại | RISK-001, RISK-008, RISK-016 |
| 8 | Mức đối diện | Pivot Structural HIGH (BUY) / LOW (SELL), nến pivot trong 300 nến kết thúc ở nến tạo, xác nhận ≤ lúc tạo, strict phía đối diện của E | RISK-009 |
| 9 | TP | `TP_2R` (net 2R, làm tròn **ra xa** E); cản = mọi mức tới **và bằng** `TP_2R` → loại; `L` = mức đầu tiên strict sau `TP_2R`; `TP_ext = L ∓ 0,10·ATR` làm tròn **về phía** E; net tại `TP_ext` ≥ 2,5R → `TP_ext` nhưng không vượt `TP_4R` (làm tròn về phía E); ngược lại `TP_2R` | RISK-005, RISK-006, RISK-011, RISK-012, RISK-016 |
| 10 | Net R:R | Phí null → `rr_net = None`, loại `cost_model_incomplete` (vẫn lưu `rr_net_excl_fees`); có phí → `rr_net ≥ 2,0` | RISK-004, RISK-007, RISK-014 |
| 11 | Chạm trước khi vào | Nến đã đóng `c+1 … state_bar` chạm SL/TP theo phía thoát → loại | ENTRY-005, RISK-017 |

Mọi lý do áp dụng được thu thập (không dừng ở lý do đầu), trừ khi thiếu dữ liệu để tính bước sau.

### Công thức chi phí (RISK-003, RISK-007, RISK-014)

`s` = slippage mỗi phía (`slippage_ticks_per_side × trade_tick_size`, mặc định 1 tick); `r_in`, `r_out` = tỷ lệ phí của giá mỗi phía.

| | BUY | SELL |
|---|---|---|
| Giá vào hiệu dụng `E_eff` | `E + s + r_in·E` | `E − s − r_in·E` |
| Giá trị thoát tại `X` | `X·(1 − r_out) − s` | `X·(1 + r_out) + s` (chi phí mua lại) |
| Risk | `E_eff − thoát(SL)` | `thoát(SL) − E_eff` |
| Reward | `thoát(TP) − E_eff` | `E_eff − thoát(TP)` |
| Giá `k`R | `(E_eff + s + k·risk) / (1 − r_out)` | `(E_eff − s − k·risk) / (1 + r_out)` |

Spread chỉ tính **một lần**: BUY vào ở Ask (`entry_high` đã gồm spread), thoát ở Bid; SELL vào ở Bid, SL/TP là mức Ask. Gross R:R = `|TP − E| / |E − SL|` không chi phí.

## 4. Ví dụ tính tay (fixture `tests/risk_fixtures.py`, tick 0,01, spread 0,30, phí khai báo 0 trong test)

| | BUY (hợp lưu TL ∩ retest, nến 51) | SELL (bản đối xứng) |
|---|---|---|
| Vùng thực thi | Ask [97,575; 98,4] | Bid [101,9; 102,725] |
| Giá vào bất lợi nhất | 98,4 | 101,9 |
| Pivot SL | HL 97,5 (xác nhận nến 50) | LH 103 (LH 102,5 nằm **trong** vùng) |
| Buffer | 0,25 × 3,9143 = 0,9786 | 0,9786 |
| SL | ⌊96,5214⌋ = 96,52 | ⌈103,9786⌉ = 103,98 |
| Risk net | 1,88 + 0,02 = 1,90 | 2,08 + 0,02 = 2,10 |
| TP_2R | 102,22 | 97,68 |
| Mức đối diện (nến tạo 51) | 105, 109 – không cản trước 2R | 95, 91 – không cản |
| L / TP_ext | 105 → ⌊104,6086⌋ = 104,60 (3,25R ≥ 2,5R) | 95 → ⌈95,3914⌉ = 95,40 (3,09R) |
| TP_4R | 106,02 | 93,48 |
| **TP** | **104,60 (TP_EXTENDED)** | **95,40 (TP_EXTENDED)** |
| R:R net / gross | 3,2526 / 3,2979 | 3,0857 / 3,1250 |

Với config của repository (`fees: null`) cả hai bị **REJECTED** chỉ vì `cost_model_incomplete` (RISK-014). Các chạm theo mô hình nến của kịch bản E (nến 55, 57, 61) đều bị loại `obstacle_before_2r` (ví dụ nến 55: E 103,5667, SL 96,36, TP_2R 118,04, cản 105/109/113).

## 5. Leverage (LEV-001…004)

`leverage = target_loss / (margin × |entry − SL| / entry)`, mặc định 5/5 USDT (mục `futures_leverage`). Người gọi truyền `entry` và `SL` – hàm **không** tự chọn giá trong vùng (Q-099), không làm tròn/giới hạn (Q-100), không phí/funding/trượt giá, không liquidation (LEV-004). Giá là giá MT5, không quy đổi sang XAUUSDT (Q-105). Chưa gắn vào `RiskPlan`: Signal Engine (Context 08) gắn khi chốt tín hiệu.

## 6. Cấu hình (`configs/strategy.yaml`)

- Mục `risk`: mọi giá trị LOCKED được kiểm tra khi load (khác → `RiskConfigError`, thiếu khóa → lỗi ENG-15). Hai giá trị cấu hình được theo rule: `slippage_ticks_per_side` (số tick nguyên ≥ 0, RISK-007) và `fees` (`null` hoặc `{model: rate_of_price, entry_rate, exit_rate}`, RISK-014). Không có số phí mặc định.
- Mục `futures_leverage`: `exchange`, `contract` (nhãn), `margin_usdt`, `target_loss_usdt` (> 0).

## 7. Giới hạn đã biết

- `fees: null` ⇒ không plan nào VALID cho tới khi chủ dự án nhập phí thật (đúng RISK-004 + RISK-014).
- Trùng setup qua restart cần Signal Store (Context 08, Q-004); engine chỉ nhận danh sách `alerted`.
- Quote live chưa dùng được (Q-074); live alert tắt (SWING-017).
- RISK-017 không xét nến chạm của mô hình nến (thứ tự trong nến không biết); mô phỏng khớp/SL/TP sau khi vào là Context 10.
- Nhánh dự phòng Protected của RISK-001 không bao giờ chạy trên dữ liệu Dow nhất quán (Q-107).
- Giá MT5 XAUUSD ≠ Binance XAUUSDT: không quy đổi (Q-105).

## 8. Review Prompt #14

- R1 (P1): quote quan sát sau khi đã có nến H1 mới đóng vẫn được đánh giá trên trạng thái cũ (ví dụ quote 50 giờ sau nến 51, 17 nến đã đóng gồm nến 61 chuyển Dow sang TRANSITION → VALID). Nay `touch_state_stale`. Cuối tuần thật (nến thứ Sáu cuối → quote Chủ nhật) vẫn hợp lệ.
- R2 (P3): `plan_id` gồm hash cấu hình Dow/Swing (cấu hình Dow khác → id khác).
- R3 (P2): Entry run tính từ Dow run khác cấu hình (cùng nến) → engine BLOCKED (`entry_dow_params_mismatch`).
- Runtime (Context 08) phải luôn cập nhật Entry/Dow tới nến đóng mới nhất trước khi đánh giá quote; Risk chỉ phát hiện được trạng thái cũ so với các nến đã có trong run.
