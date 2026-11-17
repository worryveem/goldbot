# Swing Engine (Context 03)

Hướng dẫn kỹ thuật của `src/gold_forecast/strategy/swing/` (Prompt #05, review + sửa ở Prompt #06, 2026-11-17). Luật chính thức:
[STRATEGY_RULES.md](STRATEGY_RULES.md) mục 2 (SWG-01…04, SWING-001…023), [DEC-SWING-001](decisions/DEC-SWING-001.md),
[DEC-SWING-002](decisions/DEC-SWING-002.md), [DEC-AGENT-001](decisions/DEC-AGENT-001.md). Các lựa chọn thiết kế
chưa phải luật: [D-013](DECISIONS.md) (PROPOSED), câu hỏi xác nhận: Q-098.

> Phạm vi: chỉ Swing. Không có Dow (HH/HL/LH/LL, Protected), Trendline, Entry, Risk, Signal, Telegram.
> Không gọi MT5, không ghi file (trừ hàm snapshot khi được gọi rõ ràng). **ATR PARITY UNVERIFIED** (SWING-017)
> → `live_alerts_allowed` luôn `False`.

## 1. Cấu trúc

| File | Vai trò |
|---|---|
| `models.py` | `SwingPivot` (đã xác nhận, bất biến), `SwingCandidate` (PENDING, không có `confirmed_time`), `LevelState`, `LevelResult`, `SwingEvent`, `GapRecord`, các enum |
| `settings.py` | `SwingSettings` đọc `configs/strategy.yaml` mục `swing`; giá trị LOCKED được **kiểm tra**, khác → `SwingConfigError`; chỉ `warmup_bars` cấu hình được |
| `zigzag.py` | State machine thuần của **một** cấp (`step(state, bar, k)`) |
| `engine.py` | `SwingEngine.update(series)`, `detect_swings(...)` (batch), `provision_swing_manifest(...)`, `GapPolicy` |
| `snapshot.py` | `SwingSnapshot` (checkpoint JSON, hash chain), `save_snapshot` / `load_snapshot` |
| `equality.py` | `equal_tolerance`, `compare_pivots` (SWING-009/019, chỉ phân loại) |

## 2. Đầu vào (chỉ từ Market Data)

- `CandleSeries`: nến **đã đóng**, UTC, tăng dần, không trùng, chất lượng `OK`/`WARNING` (Market Data không bao giờ
  phục vụ `STALE`/`INVALID`). H1 và H4 là hai lần chạy độc lập (mỗi lần một manifest).
- `SymbolSpecification.trade_tick_size` (không giả định 0.01).
- `AnalysisManifest` tạo bằng `provision_swing_manifest` (mốc do người vận hành chọn, phải là giờ mở của một nến
  có trong dữ liệu, cần ≥ `warmup_bars` nến sau mốc; `save_manifest` không ghi đè – DOW-20).
- `GapPolicy.from_market_data_settings(md_settings)` – lịch broker và `quality.max_unexpected_gap_hours`.
- `mode` (**bắt buộc**, không có mặc định – Prompt #06): `InputMode.HISTORICAL` cho dữ liệu đã lưu và đã kiểm tra
  (`data/raw`, backtest), `InputMode.LIVE` cho dữ liệu vừa đọc từ terminal.
- ATR: `market_data.atr.calculate_atr` (SMA 14 TR – SWING-016), tính **chỉ trên nến từ mốc trở đi**.

## 3. Thuật toán (mỗi cấp, mỗi nến – theo đúng thứ tự)

1. ATR không dùng được (NaN/≤ 0): trước khi bootstrap bắt đầu = ATR warm-up (bỏ qua nến); sau đó = **tạm dừng**
   (trạng thái giữ nguyên, sự kiện `ATR_PAUSED`, kết quả `PAUSED`) – SWING-020.
2. `BOOTSTRAP` (SWING-021): nến đầu tiên có ATR → `run_high` = High, `run_low` = Low (kèm thời điểm + ATR). Mỗi phía
   chỉ cập nhật khi **tốt hơn hẳn** (bằng nhau giữ lần đầu – SWING-019). Pivot đầu tiên xác nhận trên nến **không**
   cập nhật phía đó: HIGH nếu `Close <= run_high − k·ATR(run_high)`, LOW nếu `Close >= run_low + k·ATR(run_low)`;
   cả hai cùng nến → hoãn (`bootstrap_both_sides`).
3. `SEEK_HIGH` (`SEEK_LOW` đối xứng): nến đầu tiên sau xác nhận mở ứng viên; High cao hơn hẳn → cập nhật giá, thời
   điểm, ATR (SWING-007) và **không xác nhận trên nến đó** (SWING-018, sự kiện `extreme_updated_this_bar` nếu Close
   đã chạm ngưỡng mới); ngược lại `Close <= H − k·A` → pivot HIGH, chuyển `SEEK_LOW`; ứng viên LOW bắt đầu từ nến kế.

Vì nến tạo/cập nhật cực trị không bao giờ xác nhận chính nó, không cần suy đoán thứ tự High/Low trong outside bar
(SWING-010). Hệ quả kiểm chứng được: tối đa một pivot/nến/cấp, hai xác nhận cách nhau ≥ 2 nến, HIGH/LOW xen kẽ.
MINOR (k = 1.5) và STRUCTURAL (k = 3.0) chạy trên cùng nến nhưng không chia sẻ trạng thái (SWING-003).

## 4. Đầu ra

`SwingRunResult`: `status` (`READY` / `WARMING_UP` / `PAUSED` / `BLOCKED`), `reasons`, `notes`, `minor`,
`structural` (`LevelResult`: `pivots`, `events`, `state`, `pending()`), `gaps`, `snapshot`, `tick_size`,
`atr_parity_status`. Thuộc tính: `signal_eligible` (chỉ `READY`), `live_alerts_allowed` (`READY` **và** parity
`PASSED` – hiện luôn `False`), `confirmed_pivots(level, as_of)` (chỉ pivot có `confirmed_time <= as_of` – SWING-012).

`SwingPivot`: `swing_id` (hash xác định từ symbol, timeframe, level, kind, pivot_time, algorithm), `kind` (alias
`type`), `price` (High/Low thật, không làm tròn), `pivot_time`, `confirmed_time` (alias `confirmed_at`) = giờ đóng nến
xác nhận, `confirmation_bar_time`, `pivot_bar_index` / `confirmation_bar_index` (đếm nến thực từ mốc – dùng được cho
TREND-003), `atr_at_pivot`, `threshold`, `confirmation_close`, `k`, `sequence`, `bootstrap`, `in_warmup`,
`crosses_long_unclassified_gap`, `algorithm_id`, `params_hash`, `atr_source`, `atr_parity_status`, `status = CONFIRMED`.

Cho Context 04 (Dow): dùng `result.structural.confirmed(as_of)` theo thứ tự `confirmed_time`; so sánh cùng loại bằng
`compare_pivots(older, newer, tick_size, settings)` → `ABOVE` / `BELOW` / `EQUAL` (EQUAL không bao giờ là HH/LL).
MINOR không được đổi trạng thái Dow (SWING-013). Lưu ý: một pivot STRUCTURAL **không nhất thiết** là pivot MINOR
(hai cấp độc lập; ví dụ High của chính nến xác nhận một LOW MINOR không thuộc ứng viên MINOR – test
`test_swing_003_structural_pivot_that_minor_never_has`). So sánh equal dùng độ chính xác giá chuẩn hóa theo tick
(chênh lệch đúng n tick không bị sai số float đẩy ra ngoài epsilon – Prompt #06 R2).

## 5. Fail closed (`BLOCKED`, không xuất pivot nào)

| Lý do | Khi nào |
|---|---|
| `manifest_missing` | Không có manifest (DOW-20 → UNDETERMINED) |
| `manifest_symbol_mismatch`, `manifest_timeframe_mismatch`, `spec_symbol_mismatch`, `broker_server_mismatch` | Dữ liệu/spec không khớp manifest |
| `warmup_policy_mismatch`, `manifest_swing_mismatch`, `manifest_swing_params_mismatch`, `manifest_atr_mismatch`, `manifest_swing_snapshot_scope_mismatch` | Cấu hình/thuật toán khác lúc khởi tạo |
| `manifest_symbol_spec_mismatch` | Spec symbol (`trade_tick_size`, `point`, `digits`, nguồn giá, broker) khác lúc khởi tạo (Prompt #06) |
| `anchor_not_in_data` | Dữ liệu không chứa nến mở đúng `analysis_start_utc` |
| `manifest_snapshot_mismatch` | 250 nến warm-up sau mốc khác dữ liệu đã ghi trong manifest |
| `snapshot_identity_mismatch`, `snapshot_ahead_of_data`, `history_changed_since_snapshot` | Checkpoint không khớp hoặc lịch sử đã xử lý bị thay đổi (không tự replay lại để tránh repaint) |
| `unverified_unclassified_gap` | Chế độ `LIVE`: gap `unclassified` mới (sau checkpoint) thiếu > `max_unexpected_gap_hours` giờ thị trường mở (Q-097, tạm thời) |
| `invalid_ohlc` | OHLC sai lọt qua kiểm tra (SWING-020) |

Lịch sử (`HISTORICAL`): gap `unclassified` được chấp nhận và ghi vào `gaps` (SWING-023); pivot có gap dài nằm giữa
nến pivot và nến xác nhận được gắn `crosses_long_unclassified_gap = True`. Cuối tuần, nghỉ hằng ngày, tuần lệch DST
không phải gap bất thường; thứ Sáu đóng sớm ≤ 3 giờ mở không chặn `LIVE`.

## 6. Replay, restart

```python
from gold_forecast.strategy.swing import (
    GapPolicy,
    InputMode,
    SwingEngine,
    load_swing_settings,
    load_snapshot,
    save_snapshot,
)

engine = SwingEngine(
    manifest=manifest,
    settings=load_swing_settings(),
    spec=spec,
    gap_policy=GapPolicy.from_market_data_settings(md_settings),
    mode=InputMode.HISTORICAL,  # bắt buộc: HISTORICAL (data/raw) hoặc LIVE
    snapshot=load_snapshot(path),
)  # None → replay từ mốc
result = engine.update(series)  # chỉ xử lý nến mới; gọi lại = không đổi
if not result.is_blocked:
    save_snapshot(engine.snapshot, path)  # từ chối snapshot của run khác / lùi lại
```

Batch (`detect_swings`) = replay từng nến = replay từng khối có restart qua JSON (test + kiểm chứng trên 3 000 nến
thật H1/H4). Live: nên khởi động từ snapshot tạo bằng replay `HISTORICAL` trên `data/raw` đã kiểm tra.

## 7. Test

`tests/test_swing_zigzag.py` (state machine, tính tay), `test_swing_engine.py` (ca tính tay với ATR thật, warm-up,
manifest), `test_swing_replay.py` (batch = replay, cắt dữ liệu, snapshot, bất biến ZigZag), `test_swing_data_quality.py`
(gap H4, LIVE/HISTORICAL, DST, thứ Sáu đóng sớm, ngày lễ, stale, trùng, OHLC sai), `test_swing_equality_config.py`,
`test_swing_safety.py`, `test_swing_review.py` (hồi quy các lỗi sửa ở Prompt #06 + ca biên bổ sung). Fixture: `tests/swing_fixtures.py`.

## 8. Giới hạn còn lại

- ATR parity với `iATR` MT5: **UNVERIFIED** (SWING-017) – không bật live alert.
- Quy trình mở lại sau khi `LIVE` bị chặn bởi gap (thu thập lại → replay `HISTORICAL` → snapshot mới) thuộc runtime
  Context 08 (Q-097).
- "H1 chỉ phát tín hiệu khi cả H1 và H4 qua warm-up" (SWING-022) là việc của tầng Signal: kiểm tra
  `warmup_complete` của cả hai kết quả.
- Hủy ứng viên Entry cắt qua gap dài (SWING-023) thuộc Context 06 – dùng `crosses_long_unclassified_gap` / `gaps`.
