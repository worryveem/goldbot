# RULE TRACEABILITY – Gold Trading Signal Bot

- Cập nhật: **2026-11-19** (Prompt #01; Entry hiện thực ở Prompt #11, review ở Prompt #12 – mục 1.5, 1.11, 4.10, 4.11; Swing hiện thực ở Prompt #05 – mục 1.2b, 4.3; Dow hiện thực ở Prompt #07, review ở Prompt #08 – mục 1.3, 1.9, 4.6, 4.7). Bộ luật: [STRATEGY_RULES.md](STRATEGY_RULES.md) V1.
- Mục đích: liên kết mỗi quy tắc với nguồn quyết định, module chịu trách nhiệm, file triển khai, test và trạng thái tuân thủ. Agent cập nhật file này **mỗi khi** hiện thực hoặc kiểm thử một rule (ENG-16, ENG-61).
- File này **không** định nghĩa luật. Nội dung rule ở đây là tóm tắt; văn bản chính thức nằm trong STRATEGY_RULES / ENGINEERING_RULES.

## 0. Quy ước

### 0.1. Rule ID

Giữ nguyên ID đã có trong STRATEGY_RULES (ID cố định, không tái sử dụng – STRATEGY_RULES §0). Prompt #01 gợi ý các nhóm `SWING-/TREND-/ENTRY-/RISK-/SIGNAL-/TELEGRAM-` *làm ví dụ*; ánh xạ sang ID hiện có (đề xuất giữ ID cũ: D-009 PROPOSED):

| Nhóm gợi ý (Prompt #01) | ID hiện có |
|---|---|
| `DOW-xxx` | `DOW-01…22` (DOW-11…22 = V1.1, DEC-PACK) |
| `SWING-xxx` | `SWG-01…04` (chung) + **`SWING-001…023`** (DEC-SWING-001, DEC-SWING-002, DEC-AGENT-001); `SWING-OPEN-01…07` đã giải quyết |
| `TREND-xxx` | `TL-01…07` + **`TREND-001…007`** (V1.1, DEC-PACK, DEC-AGENT-001) |
| `ENTRY-xxx` | `ENT-01…09` + **`ENTRY-001…013`** (V1.1, DEC-PACK; ENTRY-009…012 DEC-ENTRY-001; ENTRY-013 DEC-ENTRY-002, thay ENTRY-011) |
| `RISK-xxx` | `SL-xx`, `TP-xx` + **`RISK-001…018`** (V1.1, DEC-PACK, DEC-AGENT-001, DEC-RISK-001) |
| `SIGNAL-xxx` | chưa có nhóm riêng; yêu cầu tín hiệu nằm ở `ENT-08`, `TG-05`, và `ARC-06` (mục 3) |
| `TELEGRAM-xxx` | `TG-xx` |
| (chung) | `GEN-xx`; signal-only `ARCH-001…008` (LOCKED, DEC-ARCH-002); kỹ thuật `ENG-xx`; yêu cầu kiến trúc Prompt #01 `ARC-xx` (mục 3, chưa là luật) |

### 0.2. Trạng thái tuân thủ

| Giá trị | Ý nghĩa |
|---|---|
| `NOT IMPLEMENTED` | Chưa có code hiện thực rule. |
| `BLOCKED` | Rule LOCKED nhưng không hiện thực được đúng vì phụ thuộc rule/câu hỏi UNRESOLVED. |
| `N/A` | Rule không thể/không cần hiện thực bằng code (PROPOSED, UNRESOLVED, hoặc ràng buộc quy trình). |
| `PARTIAL EVIDENCE` | Có bằng chứng một phần (code hoặc test chưa phủ hết phạm vi rule). |
| `VERIFIED` | Có code + test mang rule ID + đã chạy pass. Chỉ được dùng khi đủ cả ba. |

Cột "Module" dùng tên tầng trong [architecture.md](architecture.md) mục 6. "File" và "Test" để `–` khi chưa có.

## 1. Quy tắc chiến lược (STRATEGY_RULES V1)

### 1.1. GEN – Phạm vi chung

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| GEN-01 | Phân tích Dow + Trendline, tạo tín hiệu, thông báo Telegram | LOCKED | D-001 | Toàn hệ thống | – | – | NOT IMPLEMENTED |
| GEN-02 | XAUUSD, H1/H4; không hardcode symbol | LOCKED | D-003 | Market Data, mọi tầng | `data/*` (H1) | `test_collect.py`, `test_mt5_client.py` (H1) | PARTIAL EVIDENCE – H4 chưa thu thập; `cleaning` loại nến H4 (audit 2.1/7) |
| GEN-03 | ML không là điều kiện tín hiệu | LOCKED | D-002 | Signal | – | – | N/A – chưa có code tín hiệu; cần test import khi có |
| GEN-04 | Không gửi lệnh tới broker | LOCKED | D-001 | Toàn repo | `data/mt5_client.py`, `market_data/adapters.py` (chỉ hàm đọc) | `tests/test_trading_safety.py`::`test_no_mt5_trading_function_anywhere_in_repository` (AST, toàn repo + notebook) | VERIFIED (quét tĩnh, Prompt #03) |
| GEN-05 | Không kết luận lợi nhuận trước backtest + OOS | LOCKED | D-001 | Backtest | – | – | N/A (quy trình) |
| GEN-06 | Vai trò từng timeframe | SUPERSEDED by ENTRY-006, TG-08 | Q-002, DEC-PACK | Signal, Market Data | – | – | N/A |

### 1.1a. ARCH – Signal-only architecture (DEC-ARCH-002)

Không nhầm với `ARC-xx` (mục 3 – yêu cầu kiến trúc Prompt #01, chưa đưa vào luật). Test là **test dự kiến** (chưa viết).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test dự kiến | Tuân thủ |
|---|---|---|---|---|---|---|---|
| ARCH-001 | Chỉ phân tích + thông báo Telegram; MT5 read-only | LOCKED | DEC-ARCH-002 | Toàn repo, Market Data | `data/mt5_client.py`, `market_data/` (chỉ hàm đọc) | `tests/test_trading_safety.py`::`test_mt5_client_only_uses_read_only_api` (allowlist ENG-53) | VERIFIED (quét tĩnh, Prompt #03) |
| ARCH-002 | Thuật toán Swing/Dow/Trendline/Entry/SL/TP bằng Python ngoài MT5 | LOCKED | DEC-ARCH-002 | Strategy | – | `test_arch_002_strategy_modules_do_not_import_mt5` | NOT IMPLEMENTED |
| ARCH-003 | Không EA/script giao dịch trong MT5 | LOCKED | DEC-ARCH-002 | Repository | – (không có file MQL) | `tests/test_trading_safety.py`::`test_no_trading_expert_advisor_or_script` (ENG-54) | VERIFIED (Prompt #03) |
| ARCH-004 | Không `order_send()` hay chức năng đặt/sửa/hủy/đóng lệnh | LOCKED | DEC-ARCH-002 | Toàn repo | – | `tests/test_trading_safety.py`::`test_no_mt5_trading_function_anywhere_in_repository` | VERIFIED (Prompt #03) |
| ARCH-005 | Không tự động gửi giao dịch đến broker | LOCKED | DEC-ARCH-002 | Toàn repo | – | như ARCH-004 | PARTIAL EVIDENCE |
| ARCH-006 | Telegram là kênh xuất tín hiệu chính thức | LOCKED | DEC-ARCH-002 | Telegram, Signal | – | `test_arch_006_signal_output_goes_to_telegram_notifier` | NOT IMPLEMENTED |
| ARCH-007 | Backtest chỉ mô phỏng, không lệnh thật | LOCKED | DEC-ARCH-002 | Backtest | – | `test_arch_007_backtest_does_not_import_mt5_client` (ENG-57) | NOT IMPLEMENTED |
| ARCH-008 | Tự động giao dịch tương lai ngoài phạm vi, cần phê duyệt riêng | LOCKED | DEC-ARCH-002 | Quy trình | – | – | N/A (quy trình) |

### 1.2. SWG – Swing

> *Prompt #05 (2026-11-17):* trạng thái hiện hành của SWG-01…04 xem **mục 1.2b**; bảng dưới giữ để lưu vết.

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| SWG-01 | Một thuật toán nhất quán cho backtest/paper/live | LOCKED | Prompt #00 | Swing | – | – | NOT IMPLEMENTED (cơ sở: SWING-015, SWING-018; cơ sở: SWING-021, SWING-022) |
| SWG-02 | Không dùng dữ liệu tương lai | LOCKED | Prompt #00 | Swing (+ mọi tầng) | – | – | NOT IMPLEMENTED (cơ sở: SWING-018) |
| SWG-03 | Swing tạm thời ≠ đã xác nhận | LOCKED | Prompt #00 | Swing | – | – | NOT IMPLEMENTED (cơ sở: SWING-008, SWING-012) |
| SWG-04 | Không repaint swing đã xác nhận | LOCKED | Prompt #00 | Swing | – | – | NOT IMPLEMENTED (cơ sở: SWING-008) |
| SWG-05 | Thuật toán, tham số, equal H/L, ATR, thời điểm xác nhận | SUPERSEDED by SWING-001…014 | DEC-SWING-001 | Swing | – | – | N/A |

### 1.2a. SWING – Swing V1.0 (DEC-SWING-001)

> *Prompt #05 (2026-11-17):* Swing Engine đã được hiện thực; file, test thật và trạng thái tuân thủ hiện hành xem **mục 1.2b**. Bảng dưới (test dự kiến, trạng thái trước Prompt #05) giữ để lưu vết.

Module dự kiến: `strategy/swing/` (vị trí package: Q-008). Chưa có code; test là **test dự kiến** (chưa viết, chưa chạy). Tên test đề xuất mang rule ID (ENG-61). Các test số (1)…(10) tương ứng "Các bất biến cần kiểm thử" trong [DEC-SWING-001](decisions/DEC-SWING-001.md) §4.

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test dự kiến | Tuân thủ |
|---|---|---|---|---|---|---|---|
| SWING-001 | ZigZag theo ATR(14), không Fractal N-nến | LOCKED | DEC-SWING-001 | Swing | – | `test_swing_001_zigzag_atr14_on_handwritten_series` | NOT IMPLEMENTED (cơ sở: SWING-018) |
| SWING-002 | ATR tương thích MT5 `iATR(symbol, tf, 14)`; parity bắt buộc; không mặc nhiên Wilder RMA/SMMA | LOCKED | DEC-SWING-001 | Swing / Market Data (ATR) | – (`features/indicators.atr` = Wilder RMA, **không** dùng) | `test_swing_002_atr_parity_with_mt5_export` (10) | NOT IMPLEMENTED (live alert cần parity – SWING-017; hiện ATR PARITY UNVERIFIED) |
| SWING-003 | Hai cấp độc lập: MINOR k=1.5, STRUCTURAL k=3.0 | LOCKED | DEC-SWING-001 | Swing | – | `test_swing_003_levels_independent` (4) | NOT IMPLEMENTED |
| SWING-004 | Cực trị ứng viên = High/Low gồm râu, không Close | LOCKED | DEC-SWING-001 | Swing | – | `test_swing_004_pivot_price_uses_high_low` | NOT IMPLEMENTED |
| SWING-005 | Xác nhận khi Close đảo chiều đủ `k * ATR_at_pivot` | LOCKED | DEC-SWING-001 | Swing | – | `test_swing_005_wick_beyond_threshold_does_not_confirm` (1), `test_swing_005_close_beyond_threshold_confirms` (2) | NOT IMPLEMENTED (cơ sở: SWING-018) |
| SWING-006 | Pivot xác nhận xen kẽ HIGH/LOW trong từng cấp | LOCKED | DEC-SWING-001 | Swing | – | `test_swing_006_confirmed_pivots_alternate` (5) | NOT IMPLEMENTED |
| SWING-007 | ATR đóng băng tại nến cực trị ứng viên; cập nhật cùng cực trị | LOCKED | DEC-SWING-001 | Swing | – | `test_swing_007_candidate_update_moves_reference_atr` (3) | NOT IMPLEMENTED |
| SWING-008 | Ứng viên được cập nhật; pivot xác nhận bất biến, không repaint | LOCKED | DEC-SWING-001 | Swing | – | `test_swing_008_confirmed_pivot_immutable` (3), test cắt dữ liệu ENG-31 | NOT IMPLEMENTED |
| SWING-009 | Lưu giá thực; `epsilon = max(2 * tick_size, 0.02 * ATR)` chỉ để phân loại; equal không tự thành HH/LL | LOCKED | DEC-SWING-001 | Swing (lưu giá), Dow (phân loại) | – | `test_swing_009_equal_high_not_labelled_hh` (8) | NOT IMPLEMENTED (`tick_size` đã có: `SymbolSpecification.trade_tick_size`, MT5 thật = 0.01 – Prompt #04; cơ sở: SWING-019) |
| SWING-010 | Outside bar: không suy trình tự H/L; tối đa một chuyển trạng thái mỗi cấp mỗi nến; hoãn nếu mơ hồ | LOCKED | DEC-SWING-001 | Swing | – | `test_swing_010_one_transition_per_bar`, `test_swing_010_outside_bar_defers` (2, 5) | NOT IMPLEMENTED (cơ sở: SWING-018) |
| SWING-011 | Không tạo nến giả qua cuối tuần/giờ nghỉ | LOCKED | DEC-SWING-001 | Swing, Market Data | – | `test_swing_011_no_event_from_weekend_gap` (9) | NOT IMPLEMENTED |
| SWING-012 | Lưu `pivot_time` + `confirmed_time`; Dow/Entry chỉ dùng pivot từ `confirmed_time` | LOCKED | DEC-SWING-001 | Swing, Dow, Entry | – | `test_swing_012_confirmed_time_not_before_pivot_time`, `test_swing_012_dow_ignores_unconfirmed` (6) | NOT IMPLEMENTED |
| SWING-013 | STRUCTURAL → Dow chính / HH-HL-LH-LL / Protected; MINOR → dao động phụ, nhịp hồi, Entry; MINOR không đảo trạng thái Dow | LOCKED | DEC-SWING-001 | Dow, Entry | – | `test_swing_013_minor_pivots_never_change_trend_state` | NOT IMPLEMENTED |
| SWING-014 | Cùng quy tắc causal cho batch, incremental replay, live | LOCKED | DEC-SWING-001 | Swing, Backtest, Runtime | – | `test_swing_014_batch_equals_incremental_replay` (7) | NOT IMPLEMENTED (cơ sở: SWING-015, SWING-018; cơ sở: SWING-021, SWING-022) |

| SWING-015 | Khởi tạo: warm-up 250 nến thực (cấu hình được), bootstrap pivot đầu tiên, mốc trong manifest, restart replay/snapshot, không đủ dữ liệu → không tín hiệu | LOCKED | DEC-SWING-002 | Swing, Runtime | – | `test_swing_015_restart_replays_from_manifest_anchor`, `test_swing_015_insufficient_warmup_no_signal` | NOT IMPLEMENTED (cơ sở: SWING-021, SWING-022) |
| SWING-016 | ATR(14) = SMA của 14 TR, TR dùng prevClose; không Wilder; chỉ nến đã đóng; làm tròn chỉ ở đầu ra | LOCKED | DEC-SWING-002 | Swing / Market Data (ATR) | `market_data/atr.py` (`true_range`, `calculate_atr`) | `test_market_data_atr.py::test_atr_matches_hand_computed_reference_swing_016`, `test_atr14_matches_independent_mt5_algorithm`, `test_atr_no_look_ahead_and_start_independent` | VERIFIED (công thức, Prompt #03) – tương thích MT5 thực tế: SWING-017 chưa chạy |
| SWING-017 | Parity ≥ 500 giá trị thực, ngưỡng `max(1e-8, 1e-6 × median ATR)`; không đối chiếu được → ATR PARITY UNVERIFIED, không live alert | LOCKED | DEC-SWING-002 | Swing, Runtime (cổng live) | `AtrResult.parity_status = UNVERIFIED`, `AnalysisManifest.live_alerts_allowed` | `test_market_data_config.py::test_manifest_roundtrip_and_no_silent_reseed` (cổng tắt khi UNVERIFIED); kiểm thử parity thật: chưa có | PARTIAL EVIDENCE – parity chưa chạy (cần dữ liệu `iATR` xuất bằng script chỉ đọc) |
| SWING-018 | State machine BOOTSTRAP → SEEK_HIGH/SEEK_LOW → CONFIRM → SWITCH; không xác nhận trên nến vừa cập nhật cực trị; ứng viên đối diện từ nến sau | LOCKED | DEC-SWING-002 | Swing | – | `test_swing_018_no_confirmation_on_extreme_update_bar`, `test_swing_018_opposite_candidate_starts_next_bar` | NOT IMPLEMENTED (cơ sở: SWING-021) |
| SWING-019 | Equal: epsilon theo ATR đóng băng tại pivot mới hơn; bằng tuyệt đối giữ lần đầu; EH/EL không thành HH/LL | LOCKED | DEC-SWING-002 | Swing, Dow | – | `test_swing_019_uses_newer_pivot_atr`, `test_swing_019_equal_extreme_keeps_first_occurrence` | NOT IMPLEMENTED (cần `tick_size` – Context 02) |
| SWING-020 | Dữ liệu lỗi: ATR ≤ 0 tạm dừng; OHLC sai từ chối; trùng mâu thuẫn báo lỗi; phân biệt nghỉ hợp lệ / mất dữ liệu; fail closed; replay từ checkpoint/mốc | LOCKED | DEC-SWING-002 | Swing, Market Data | `market_data/validation.py`, `atr.py` (`is_usable_atr`, `AtrCalculationError`) | `test_market_data_validation.py` (OHLC sai, trùng mâu thuẫn), `test_market_data_atr.py::test_invalid_candles_refused_swing_020`, `test_zero_atr_is_not_usable` | PARTIAL EVIDENCE – phía dữ liệu xong; tạm dừng swing khi ATR ≤ 0 thuộc Context 03 |
| SWING-021 | Bootstrap run_high/run_low, pivot đầu tiên trên nến không cập nhật phía tương ứng; cả hai cùng nến → hoãn | LOCKED (delegation) | DEC-AGENT-001 | Swing | – | `test_swing_021_bootstrap_does_not_default_side`, `test_swing_021_both_sides_same_bar_defers` | NOT IMPLEMENTED |
| SWING-022 | Warm-up = 250 nến thực đầu tiên sau mốc manifest; không ứng viên/tín hiệu trong warm-up; H1 phát chỉ khi H1 và H4 qua warm-up | LOCKED (delegation) | DEC-AGENT-001 | Swing, Signal, Runtime | – | `test_swing_022_no_candidates_during_warmup` | NOT IMPLEMENTED |
| SWING-023 | Gap unclassified: không nến giả/không reset; lịch sử chấp nhận + ghi report; ứng viên cắt gap > `max_unexpected_gap_hours` bị hủy; live fail closed | LOCKED (delegation) | DEC-AGENT-001 | Swing, Market Data, Entry, Runtime | `market_data/validation.py` (gap theo khoảng, `stale_data`), `atr.py` (prevClose nến thực) | `test_market_data_validation.py::test_stale_data_while_market_open_fails_closed`, `test_missing_h1_bar_in_session_is_unclassified_warning`, `test_market_data_atr.py::test_true_range_uses_previous_real_bar_across_gap_swing_023` | PARTIAL EVIDENCE – phía dữ liệu xong (diễn giải live: D-012/Q-095; Prompt #04: ngày lễ/thứ Sáu đóng sớm/cuối tuần DST trong `test_market_data_boundaries.py`; lịch sử chưa đồng bộ lúc khởi động: Q-097); hủy ứng viên thuộc Context 06 |

*(Ghi chú gốc)* Chi tiết còn mở, không có trong bảng rule vì **không phải luật**: SWING-OPEN-01…05. *Cập nhật: SWING-OPEN-01…05 đã giải quyết bởi DEC-SWING-002 (SWING-015…020); còn SWING-OPEN-06, SWING-OPEN-07.* ([OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) mục B.1).

### 1.2b. Swing – hiện thực và bằng chứng (Context 03, Prompt #05, 2026-11-17)

Code: `src/gold_forecast/strategy/swing/` (`zigzag.py` = state machine một cấp, `engine.py` = `SwingEngine`/`detect_swings`/`provision_swing_manifest`, `models.py`, `settings.py`, `snapshot.py`, `equality.py`); config `configs/strategy.yaml` (`swing`). Test: `tests/test_swing_zigzag.py` (Z), `test_swing_engine.py` (E), `test_swing_replay.py` (R), `test_swing_data_quality.py` (Q), `test_swing_equality_config.py` (C), `test_swing_safety.py` (S), `test_swing_review.py` (V – Prompt #06). Kết quả chạy: [TEST_REPORT.md](TEST_REPORT.md) mục Prompt #05. Lựa chọn kỹ thuật PROPOSED: D-013 / Q-098. "VERIFIED (tầng Swing)" = phần thuộc Swing đã có code + test mang rule ID + pass; phần của tầng sau ghi rõ.

| ID | Hiện thực (file / hàm) | Test chính | Tuân thủ |
|---|---|---|---|
| SWG-01 | Một đường code `SwingEngine.update` cho batch/replay/`LIVE`; `ALGORITHM_ID`, `params_hash` ghi trong manifest và kiểm tra | R `test_swing_014_018_batch_equals_bar_by_bar_replay_without_repaint`, E `test_warmup_policy_and_algorithm_mismatch_block` | VERIFIED (tầng Swing; backtest/paper chưa có – Context 10/11) |
| SWG-02 | Chỉ nến đóng của `CandleSeries`; mỗi nến chỉ dùng dữ liệu tới nó | R `test_eng_31_cut_at_t_keeps_exactly_the_pivots_confirmed_by_t`, R replay (`confirmed_time <= T`) | VERIFIED |
| SWG-03 | `SwingCandidate` (PENDING, không `confirmed_time`) tách khỏi `SwingPivot` (CONFIRMED) | E `test_swing_003_005_018_021_hand_case_both_levels` (`pending()`) | VERIFIED |
| SWG-04 | `SwingPivot` frozen; snapshot + hash chain, lịch sử đổi → BLOCKED | R replay (tiền tố không đổi), R `test_resume_refuses_changed_history_and_does_not_advance` | VERIFIED |
| SWING-001 | `zigzag.step` (ZigZag theo ngưỡng `k·ATR`), không fractal | Z (toàn bộ), E hand case | VERIFIED |
| SWING-002 | ATR lấy từ `market_data.atr.calculate_atr` (SMA), không Wilder | E `test_swing_016_atr_at_pivot_is_market_data_atr_of_the_pivot_bar` | PARTIAL EVIDENCE – **ATR PARITY UNVERIFIED** (SWING-017) |
| SWING-003 | Hai `LevelResult` độc lập, `SwingSettings.k(level)` 1.5/3.0 (LOCKED, kiểm tra khi load) | Z `test_swing_003_levels_with_different_k_are_independent`, E hand case (LOW xác nhận ở nến 15 vs 16), V `test_swing_003_structural_pivot_that_minor_never_has` | VERIFIED |
| SWING-004 | `Extreme.price` = High/Low của nến | E `test_swing_004_pivot_price_is_the_real_wick_not_the_close`, R `test_zigzag_invariants_hold_for_every_pivot` | VERIFIED |
| SWING-005 | `confirmation_threshold`, `_reaches` (`<=` / `>=`) | Z `test_swing_005_close_exactly_at_threshold_confirms_high_and_low`, `..._close_one_tick_short_does_not_confirm`, `..._wick_beyond_threshold_with_close_short_is_not_a_confirmation`, V `test_swing_005_structural_close_at_threshold_with_real_atr` (ATR thật của Market Data) | VERIFIED |
| SWING-006 | Chuyển pha sau xác nhận + kiểm tra chặn trong engine | Z `test_swing_006_pivots_alternate_and_switch_resets_candidate`, R invariants | VERIFIED |
| SWING-007 | `Extreme.atr` đóng băng tại nến cực trị, cập nhật cùng cực trị | Z `test_swing_007_atr_frozen_at_candidate_and_updated_with_it`, E hand case (`atr_at_pivot` 2.0/2.5) | VERIFIED |
| SWING-008 | Pivot bất biến; ứng viên cập nhật được | R replay tiền tố, R snapshot/history | VERIFIED |
| SWING-009 | Giá thật không làm tròn; `equal_tolerance`, `compare_pivots` | C `test_swing_009_epsilon_is_max_of_two_ticks_and_two_percent_atr`, `test_swing_009_equal_boundary_with_quarter_tick`, V `test_r2_swing_009_equal_boundary_is_exact_on_the_tick_grid` (8 ca: đúng epsilon, ±1 tick, tick 0.1 / 0.01) | VERIFIED (tầng Swing; nhãn EH/EL – Dow, Context 04; lỗi float biên sửa ở Prompt #06) |
| SWING-010 | Nến cập nhật cực trị không xác nhận; BOOTSTRAP hai phía → hoãn | Z `test_swing_021_swing_010_both_sides_on_one_bar_are_deferred`, Z `test_swing_018_no_confirmation_on_the_bar_that_moves_the_extreme`, R invariants (≥ 2 nến giữa hai xác nhận) | VERIFIED (diễn giải SEEK: D-013 #2) |
| SWING-011 | Chỉ nến thực, không nến giả | Q `test_q097_h4_hole_is_warning_data_that_live_mode_refuses` (`bars_processed`), Q weekend/DST | VERIFIED |
| SWING-012 | `pivot_time`, `confirmed_time` (= đóng nến xác nhận), `confirmed_pivots(as_of)` | E `test_swing_012_pivots_available_only_from_confirmed_time`, R invariants | VERIFIED (tầng Swing; Dow/Entry dùng đúng: Context 04/06) |
| SWING-013 | Trường `level` trên mọi pivot; Dow chỉ đọc `structural.confirmed(as_of)`, từ chối pivot không STRUCTURAL | Dow C `test_swing_013_minor_pivots_are_never_labeled_or_used`, F `test_swing_013_breaking_a_minor_low_is_not_a_protected_break`, E `test_pivots_breaking_the_swing_contract_block` | VERIFIED (Prompt #07; Entry dùng MINOR – Context 06) |
| SWING-014 | Cùng code cho batch / replay / live | R batch = từng nến = từng khối có restart JSON; kiểm chứng 3 000 nến thật H1/H4 | VERIFIED |
| SWING-015 | `provision_swing_manifest` (≥ warm-up nến, không ghi đè), warm-up mặc định 250 cấu hình được, snapshot restore | E `test_swing_015_default_warmup_is_250_and_counts_real_bars_after_anchor`, E `test_provisioning_needs_warmup_bars_and_a_real_bar_anchor`, R `test_swing_015_chunked_replay_with_json_restarts_equals_batch` | VERIFIED (tầng Swing; điều phối restart – runtime Context 08) |
| SWING-016 | `calculate_atr` trên nến từ mốc; engine không tự tính ATR | E `test_hand_case_atr_matches_swing_016_by_hand`, E `test_swing_016_atr_at_pivot_is_market_data_atr_of_the_pivot_bar` | VERIFIED (công thức) |
| SWING-017 | `atr_parity_status` mang theo pivot/kết quả; `live_alerts_allowed` cần `PASSED` | E `test_swing_016_...` (`not live_alerts_allowed`) | PARTIAL EVIDENCE – **ATR PARITY UNVERIFIED**, live alert tắt |
| SWING-018 | `zigzag.step` / `_seek` / `_bootstrap` | Z `test_swing_018_*`, E hand case, R invariants | VERIFIED |
| SWING-019 | So sánh strict khi cập nhật; epsilon theo ATR pivot mới hơn | Z `test_swing_019_*`, C `test_swing_019_epsilon_uses_atr_of_the_newer_pivot` | VERIFIED |
| SWING-020 | ATR không dùng được → `paused`/`PAUSED`; OHLC sai → `invalid_ohlc`; dữ liệu trùng/stale không vào được `CandleSeries`; không xác minh được → `BLOCKED`; phục hồi bằng snapshot/mốc | Z `test_swing_020_unusable_atr_pauses_updates_without_changing_state`, E `test_swing_020_zero_atr_pauses_both_levels`, Q `test_invalid_ohlc_*`, `test_stale_*`, `test_conflicting_duplicate_*` | VERIFIED (tầng Swing; diễn giải D-013 #4) |
| SWING-021 | `_bootstrap` (run_high/run_low, không mặc định phía) | Z `test_swing_021_*` (4 test), E hand case | VERIFIED |
| SWING-022 | Xử lý đầy đủ từ mốc, `in_warmup`, `WARMING_UP` | E `test_swing_022_warmup_pivots_kept_but_not_signal_eligible`, E `test_swing_015_default_warmup_*` | PARTIAL EVIDENCE – điều kiện H1 + H4 cùng qua warm-up thuộc Signal (Context 08) |
| SWING-023 | Không reset/không nến giả; prevClose nến thực; lịch sử chấp nhận + `gaps`; cờ `crosses_long_unclassified_gap`; `LIVE` chặn gap mới chưa xác minh | Q `test_swing_023_*` (2), Q `test_q097_*`, Q `test_holiday_*`, Q `test_friday_early_close_*`, Q `test_live_accepts_gaps_already_verified_in_the_snapshot` | PARTIAL EVIDENCE – hủy ứng viên `data_gap` (Context 06), mở lại live (Context 08, Q-097); diễn giải D-013 #7 |
| DOW-20 | Manifest swing: mốc cố định, snapshot khối warm-up, không ghi đè, thiếu → BLOCKED | E `test_dow_20_missing_manifest_blocks`, E `test_changed_warmup_block_does_not_match_manifest_snapshot`, E `test_anchor_absent_from_data_blocks` | PARTIAL EVIDENCE – phần Dow (UNDETERMINED) đã có ở Prompt #07 (mục 1.9); runtime Context 08 |
| ENG-12/13, ARCH-001/004, ENG-55 | Swing không import MT5/service/adapters/Telegram/mạng/tầng sau; không ghi file khi chạy | S (4 test) | VERIFIED (tầng Swing) |

### 1.3. DOW – Dow Theory V1

*Prompt #07 (2026-11-17):* code `src/gold_forecast/strategy/dow/`; test: C = `tests/test_dow_classifier.py`, F = `test_dow_fsm.py`, Rx = `test_dow_reaction.py`, T = `test_dow_temporal.py`, M = `test_dow_mtf.py`, E = `test_dow_engine.py`; *Prompt #08:* V = `test_dow_review.py`, P = `test_dow_pipeline.py`. Kết quả chạy: [TEST_REPORT.md](TEST_REPORT.md) mục Prompt #07. Diễn giải PROPOSED: D-014 / Q-101.

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| DOW-01 | Dùng HH/HL/LH/LL | LOCKED | Prompt #00 | Dow | `strategy/dow/classifier.py` `label_pivot`; `fsm.decide_on_pivot` | C `test_dow_11_engine_labels_the_base_scenario_by_hand`, F `test_dow_21_pivot_decision_table` | VERIFIED |
| DOW-02 | Protected HL; chỉ đóng cửa dưới mới vi phạm; râu không tính | LOCKED | Prompt #00 | Dow | `strategy/dow/classifier.py` `protection_violated`, `fsm.decide_on_close` | F `test_dow_02_wick_below_protected_hl_with_close_above_is_not_a_break`, F `test_dow_15_strict_close_below_protected_hl_enters_transition`, C `test_dow_02_wick_pierce_is_detected_but_is_not_a_violation`, V `test_scenario_02_wick_below_protected_hl_close_above`, V `test_scenario_03_close_below_protected_hl_is_transition_never_down` | VERIFIED |
| DOW-03 | Protected LH (đỉnh xác nhận dẫn tới LL mới); đóng cửa trên *có thể* xác nhận UP; râu không đủ | LOCKED | Prompt #00 | Dow | `strategy/dow/fsm.py` (DOW-13, DOW-14) | F `test_dow_16_down_confirmed_on_the_mirrored_case`, F `test_dow_14_mirror_wick_equal_and_break_of_protected_lh`, F `test_dow_21_mirrored_transition_exits_are_symmetric` | VERIFIED ("có thể" = DOW-14: phá → TRANSITION, UP cần cặp mới) |
| DOW-04 | Secondary reaction 1/3–2/3 tham khảo, không bắt buộc tối thiểu; không đóng cửa phá Protected HL | LOCKED | Prompt #00 | Dow, Entry | `strategy/dow/reaction.py` (`evaluate_reaction`, `classify_reaction`) | Rx `test_dow_04_19_bands_up`, Rx `test_dow_19_deep_reaction_without_close_break_keeps_up`, Rx `test_dow_04_close_break_enters_transition_whatever_the_reaction_label` | PARTIAL EVIDENCE – mô tả + quy tắc Close đã có; nhận diện secondary reaction ngoài mô tả còn mở (Q-028), vùng Entry – Context 06; diễn giải D-014 #9 (Q-101 d) |
| DOW-05 | Vi phạm Protected HL ≠ DOWN | LOCKED | Prompt #00 | Dow | `strategy/dow/fsm.py` `_on_close` → TRANSITION | F `test_dow_05_a_confirmed_trend_never_flips_to_the_opposite_on_a_pivot`, F `test_dow_15_21_transition_to_down_needs_post_break_lh_then_ll` | VERIFIED |
| DOW-06 | Không tự thêm ATR / số nến xác nhận / điều kiện đảo chiều | LOCKED | Prompt #00 | Dow | `strategy/dow/settings.py` (giá trị LOCKED kiểm tra khi load, `break_buffer_atr = 0`); quyết định chỉ trong `decide_on_pivot` / `decide_on_close` | E `test_dow_06_locked_values_are_verified_not_tuned`, Rx `test_dow_19_reaction_depth_never_changes_the_state`, C `test_dow_17_no_atr_buffer_a_sub_tick_difference_still_counts` | VERIFIED |
| DOW-07 | Chọn/cập nhật Protected HL; "LH không nhỏ" | SUPERSEDED by DOW-12, DOW-13 | Q-020, Q-021, DEC-PACK | Dow | – | – | N/A |
| DOW-08 | Xác nhận DOWN; trạng thái sau vi phạm | SUPERSEDED by DOW-15, DOW-21 | Q-022, DEC-PACK | Dow | – | – | N/A |
| DOW-09 | Trạng thái khởi đầu; đóng cửa bằng mốc; đủ một mình? | SUPERSEDED by DOW-14, DOW-16, DOW-17 | Q-023…Q-025, DEC-PACK | Dow | – | – | N/A |
| DOW-10 | Vai trò định lượng 1/3–2/3, Fibonacci | SUPERSEDED by DOW-19, ENTRY-001 | Q-026, DEC-PACK | Dow, Entry | – | – | N/A |

### 1.4. TL – Trendline

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TL-01 | Dựng từ swing hợp lệ đã xác nhận | LOCKED | Prompt #00 | Trendline | `strategy/trendline/` `machine.py` (`_triple`), `engine.py` | `test_trendline_engine.py` `test_tl_01_unconfirmed_pivot_is_never_an_anchor`, `test_trend_001_minor_pivots_are_ignored`; `test_trendline_temporal.py` `test_pivot_used_only_from_confirmed_at` | VERIFIED |
| TL-02 | Dow quyết định xu hướng; trendline hỗ trợ | LOCKED | Prompt #00 | Trendline, Dow | `strategy/trendline/` `engine.py` (`_trend_after` đọc sự kiện Dow) | `test_trendline_engine.py` `test_dow_reversal_event_is_read_not_recomputed`; `test_trendline_pipeline.py` `test_active_line_only_while_dow_matches_and_one_per_direction`, `test_package_only_depends_on_lower_layers` | VERIFIED |
| TL-03 | Trendline không thay tín hiệu đảo chiều Dow | LOCKED | Prompt #00 | Trendline, Dow | `strategy/trendline/` (không tạo `StructureEvent`) | `test_trendline_engine.py` `test_dow_22_trendline_break_never_touches_dow`; `test_trendline_pipeline.py` `test_trendline_never_changes_dow` | VERIFIED |
| TL-04 | Chạm ≠ phá | LOCKED | Prompt #00 | Trendline | `strategy/trendline/` `geometry.py` (`assess_touch` / `closes_beyond_line`) | `test_trendline_geometry.py` `test_tl_04_touch_is_not_a_break`, `test_trend_011_touch_needs_band_and_correct_closed_side` | VERIFIED |
| TL-05 | Phá cấu trúc Dow theo close + Protected, không theo trendline | LOCKED | Prompt #00 | Dow | `strategy/dow/` (DOW-14/15/17); trendline không ghi sự kiện Dow | `test_trendline_engine.py` `test_trend_002_close_beyond_line_breaks_it` (Dow vẫn UP), `test_trend_004_dow_transition_deactivates_line` (đường chưa phá, Dow quyết định) | VERIFIED |
| TL-06 | Không dùng swing tương lai vẽ lại trendline | LOCKED | Prompt #00 | Trendline | `strategy/trendline/` `models.py` (`at`), `engine.py` (`state_at`) | `test_trendline_temporal.py` `test_trend_006_lines_never_repaint`, `test_eng_31_truncated_run_equals_full_run_viewed_at_t` | VERIFIED |
| TL-07 | Neo, cập nhật, vô hiệu, chạm/phá, trục thời gian | SUPERSEDED by TREND-001…004 | Q-030…Q-032, DEC-PACK | Trendline | – | – | N/A |

### 1.5. ENT – Entry

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| ENT-01 | Entry là vùng giá | LOCKED | Prompt #00 | Entry | `strategy/entry/` `models.py` (`zone_low <= zone_high`), `touch.py` (`TouchEvent.entry_low/high`) | `test_entry_zones.py` `test_entry_008_band_keeps_low_below_high_and_refuses_bad_input`; `test_entry_touch.py` `test_touch_event_refuses_inverted_band` | VERIFIED |
| ENT-02 | Chạm trendline chỉ là một cách | LOCKED | Prompt #00 | Entry | `strategy/entry/` `sources.py` | `test_entry_engine.py` `test_ent_02_03_correction_zone_exists_far_from_the_line`, `test_ent_05_sources_are_independent` | VERIFIED |
| ENT-03 | Vùng điều chỉnh tạo Entry dù chưa chạm trendline | LOCKED | Prompt #00 | Entry | `strategy/entry/` `sources.py` (`correction_proposals`) | `test_entry_engine.py` `test_ent_02_03_correction_zone_exists_far_from_the_line` | VERIFIED |
| ENT-04 | Ba nguồn: trendline, correction zone, S/R/HL hợp lệ | LOCKED (danh sách) | Prompt #00, Prompt #01 (tên nguồn) | Entry | `strategy/entry/` `sources.py`, `models.py` (`EntrySource`) | `test_entry_engine.py` `test_three_sources_coexist_at_bar_51`; `test_entry_pipeline.py` `test_pipeline_produces_candidates_from_all_three_sources` | VERIFIED (nguồn c = ENTRY-002) |
| ENT-05 | Không bắt buộc mọi điều kiện đồng thời | LOCKED | Prompt #00 | Entry | `strategy/entry/` `machine.py` (`_proposals`) | `test_entry_engine.py` `test_ent_05_sources_are_independent` | VERIFIED |
| ENT-06 | Nhất quán với trạng thái Dow | LOCKED | Prompt #00 | Entry, Signal | `strategy/entry/` `eligibility.py` | `test_entry_engine.py` `test_entry_006_*` | VERIFIED (tầng Entry; Signal ở 08) |
| ENT-07 | Nến xác nhận – chưa chốt, không bắt buộc | SUPERSEDED by ENTRY-007 | Q-044, DEC-PACK | Entry | – | – | N/A |
| ENT-08 | Không phát tín hiệu khi tính hợp lệ chưa xác định | LOCKED | Prompt #00 | Entry, Signal | `strategy/entry/` `eligibility.py`, `touch.py` (`alert_eligible=False`) | `test_entry_engine.py` `test_entry_006_h4_warming_up_or_late_is_unavailable_not_guessed`, `test_mismatching_inputs_block_the_run`; `test_entry_touch.py` `test_q_074_unusable_quotes_are_never_evaluated` | PARTIAL EVIDENCE (Risk RISK-008 ở 07, tín hiệu ở 08) |
| ENT-09 | Tiêu chí setup hợp lệ, thời hạn, ngược xu hướng | SUPERSEDED by ENTRY-005, ENTRY-006 | Q-045, Q-046, DEC-PACK | Entry | – | – | N/A |

### 1.6. SL – Stop Loss

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| SL-01 | BUY: SL dưới HL gần nhất đã xác nhận | SUPERSEDED by RISK-001 | Prompt #00, DEC-PACK | Risk | – | – | N/A |
| SL-02 | SELL: đối xứng | SUPERSEDED by RISK-001, RISK-002 | Prompt #00, DEC-PACK | Risk | – | – | N/A |
| SL-03 | Có thể cần buffer | SUPERSEDED by RISK-001 | Prompt #00, DEC-PACK | Risk | – | – | N/A |
| SL-04 | Protected HL và HL đặt SL có thể khác nhau | LOCKED | Prompt #00 | Risk, Data contracts | `strategy/risk/` `models.py` (`StopReference` ≠ `protected_id`), `levels.py` (`resolve_stop_reference`) | `test_risk_levels.py` `test_sl_04_stop_pivot_and_protected_pivot_can_differ`; `test_risk_engine.py` `test_all_three_entry_sources_go_through_the_same_filters` | VERIFIED (Prompt #13) |
| SL-05 | Chọn swing SL, buffer, ngoại lệ | SUPERSEDED by RISK-001, RISK-002, RISK-008 | Q-050, Q-051, DEC-PACK | Risk | – | – | N/A |

### 1.7. TP – Take Profit / R:R

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TP-01 | R:R mặc định 1:2 | LOCKED | Prompt #00 | Risk | `strategy/risk/` `levels.py` (`tp_2r_price`, `plan_targets`) | `test_risk_levels.py` `test_risk_006_default_tp_2r_without_any_level`; `test_risk_pricing.py` `test_risk_004_net_rr_at_least_two` | VERIFIED (Prompt #13; 2.0 là ngưỡng net tối thiểu – RISK-004) |
| TP-02 | TP xa hơn khi cấu trúc/cản cho phép | LOCKED | Prompt #00 | Risk | `strategy/risk/` `levels.py` (`extension_level`, `plan_targets`) | `test_risk_levels.py` `test_risk_012_*`, `test_risk_006_extension_is_capped_at_4r` | VERIFIED (Prompt #13, theo RISK-006/012) |
| TP-03 | Xét S/R lịch sử khi đặt TP | LOCKED | Prompt #00 | Risk | `strategy/risk/` `levels.py` (`opposing_levels`, `find_obstacles`) | `test_risk_levels.py` `test_risk_009_*`, `test_risk_011_*` | VERIFIED (Prompt #13, theo RISK-009/011) |
| TP-04 | Đánh giá giá bất lợi nhất trong vùng | LOCKED | Prompt #00 | Risk | `strategy/risk/` `pricing.py` (`worst_entry`) | `test_risk_pricing.py` `test_risk_003_worst_entry_is_the_band_edge_never_the_midpoint`; `test_risk_engine.py` `test_risk_buy_confluence_hand_values` | VERIFIED (Prompt #13) |
| TP-05 | R từ giá nào, cản < 2R, buffer, spread, slippage, bỏ lệnh | SUPERSEDED by RISK-003…008, RISK-010 | Q-060, Q-061, Q-063, Q-064, DEC-PACK | Risk | – | – | N/A |
| TP-06 | Không tối ưu TP/SL để làm đẹp backtest | LOCKED | Prompt #00 | Backtest, Risk | `strategy/risk/settings.py` (mọi tham số LOCKED kiểm tra khi load; không có mã tối ưu) | `test_risk_safety.py` `test_eng_52_non_locked_values_are_refused` | N/A (quy trình; phía Risk: tham số không đổi được) |

### 1.8. TG – Telegram

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TG-01 | Chỉ thông báo, không đặt lệnh | LOCKED | D-001 | Telegram | `notify/` (chỉ `sendMessage` đi; không nhận lệnh, không client sàn/broker) | `test_notify_safety.py` `test_tg_01_no_order_or_command_reception_names`, `test_arch_notify_imports_no_trading_exchange_or_strategy_engine`, `test_tg_12_only_send_message_endpoint`; `test_trading_safety.py` | VERIFIED (static + offline) |
| TG-02 | Tin có symbol, chiều, xu hướng, Entry khoảng, SL, TP | LOCKED | Prompt #00, Prompt #01 | Telegram | `notify/formatter.py` (`format_signal_message`) | `test_notify_formatter.py` `test_tg_02_tg_10_tg_13_buy_message_exact_text`, `..._sell_message_exact_text`, `test_tg_02_side_and_trend_label_follow_the_signal`; `test_notify_pipeline.py` `test_e1_e2_*` | VERIFIED (offline) |
| TG-03 | Tin không có lý do, trạng thái chờ, timeframe | LOCKED | Prompt #00, Prompt #01 | Telegram | `notify/formatter.py` (không dòng phương pháp / nguồn / H1-H4 / trạng thái) | `test_notify_formatter.py` `test_tg_03_message_has_no_reason_timeframe_status_or_internal_id` | VERIFIED (offline). Xung đột prompt #17 (hiển thị phương pháp, H4/H1) → giữ TG-03 (DEC-TG-001 §3) |
| TG-04 | Dữ liệu bổ sung ở storage/log/giao diện nội bộ | LOCKED | Prompt #00 | Signal, Telegram | `signals/store.py`; `notify/store.py` (`DeliveryRecord`: trạng thái, lần thử, lỗi – không có trong tin) | `test_signal_store.py` `test_signal_005_*`; `test_notify_service.py` `test_tg_05_ready_buy_is_delivered_once_with_telegram_evidence` | VERIFIED (offline; không có giao diện quản trị – rule chỉ cho phép, không bắt buộc) |
| TG-05 | Chống gửi trùng, vòng đời tín hiệu | LOCKED | Prompt #00 | Signal, Telegram | `signals/` (một quyết định mỗi setup); `notify/service.py` (bản ghi cuối → không gửi lại), `notify/store.py` | Signal: như Prompt #16; `test_notify_service.py` `test_tg_09_repeated_polling_never_sends_twice`, `test_tg_05_restart_from_the_store_does_not_resend`, `test_concurrent_calls_send_once`, `test_crash_*`; `test_notify_pipeline.py` `test_e6_*` | VERIFIED (offline) – at-least-once, cửa sổ trùng sau crash được ghi nhận (TG-11) |
| TG-06 | Không gửi lệnh tới broker | LOCKED | D-001 | Toàn repo | như GEN-04; `notify/` không import client MT5/sàn | như GEN-04; `test_notify_safety.py` `test_arch_*` | PARTIAL EVIDENCE (như GEN-04) |
| TG-07 | Cập nhật sau phát, định dạng số, nhãn SELL | SUPERSEDED by SIGNAL-003, TG-14, TG-15 (DEC-TG-001) | Q-070, Q-072, DEC-PACK, DEC-TG-001 | Telegram | – | – | N/A |

### 1.9. V1.1 – DOW-11…22 (DEC-PACK)

*Prompt #07 (2026-11-17):* code `src/gold_forecast/strategy/dow/` – xem chú thích viết tắt test ở mục 1.3. Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| DOW-11 | So nhãn với pivot Structural cùng loại liền trước; equal → EH/EL | LOCKED | DEC-PACK | Dow | `strategy/dow/classifier.py` `label_pivot` (qua `compare_pivots` của Swing) | C `test_dow_11_hh_hl_lh_ll_against_previous_same_kind_pivot`, C `test_dow_11_equal_pivots_are_eh_el_never_hh_or_ll`, C `test_dow_11_equal_uses_atr_of_the_newer_pivot_and_symbol_tick_size`, C `test_dow_11_float_noise_at_the_equal_boundary_does_not_create_hh`, C `test_dow_11_equal_highs_do_not_confirm_up`, C `test_dow_11_equal_lows_do_not_confirm_down`, V `test_scenario_06_equal_high_tolerance_depends_on_the_symbol_tick`, V `test_scenario_06_absolutely_equal_lows_are_el` | VERIFIED |
| DOW-12 | Protected HL = HL Structural ngay trước HH xác nhận gần nhất; cập nhật sau HH | LOCKED | DEC-PACK | Dow | `strategy/dow/fsm.py` `decide_on_pivot`, `DowMachine._designate` | F `test_dow_12_hl_without_new_hh_does_not_replace_protected_hl`, F `test_dow_12_hl_leading_to_new_hh_is_promoted_and_old_one_superseded`, F `test_dow_12_hh_without_directly_preceding_hl_retains_protection`, T `test_swing_012_no_pivot_is_used_before_its_confirmation`, V `test_scenario_01_uptrend_continuation_hl1_hh1_hl2_hh2`, V `test_scenario_07_successive_updates_each_with_evidence_never_the_newest_low` | VERIFIED (văn bản); ca HH không có HL ngay trước: giữ mốc – PROPOSED D-014 #3, Q-101 b |
| DOW-13 | Protected LH = LH Structural ngay trước LL xác nhận gần nhất; cập nhật sau LL | LOCKED | DEC-PACK | Dow | `strategy/dow/fsm.py` (đối xứng DOW-12) | F `test_dow_16_down_confirmed_on_the_mirrored_case` (cập nhật 103 → 101), F `test_dow_15_21_transition_to_down_needs_post_break_lh_then_ll`, F `test_dow_21_lh_confirmed_before_the_break_does_not_count`, V `test_scenario_04_protected_lh_mirror_lh1_ll1_lh2_ll2` | VERIFIED |
| DOW-14 | Close > PLH (strict) → TRANSITION; UP sau HH+HL mới; râu không đủ | LOCKED | DEC-PACK | Dow | `strategy/dow/fsm.py` `decide_on_close`, `decide_on_pivot` | F `test_dow_14_mirror_wick_equal_and_break_of_protected_lh`, F `test_dow_21_mirrored_transition_exits_are_symmetric`, F `test_dow_02_14_15_17_close_decision` | VERIFIED |
| DOW-15 | Close < PHL (strict) → TRANSITION; DOWN sau LL+LH mới | LOCKED | DEC-PACK | Dow | `strategy/dow/fsm.py` | F `test_dow_15_strict_close_below_protected_hl_enters_transition`, F `test_dow_15_21_transition_to_down_needs_post_break_lh_then_ll` | VERIFIED |
| DOW-16 | Khởi đầu UNDETERMINED tới khi có cặp + mốc Protected; không tín hiệu | LOCKED | DEC-PACK | Dow | `strategy/dow/fsm.py` `decide_on_pivot`; `MarketStructure.direction_available` | F `test_dow_16_initial_state_is_undetermined_until_pair_and_protected`, F `test_dow_16_up_confirmed_on_the_hh_bar_with_protected_hl`, F `test_dow_16_down_confirmed_on_the_mirrored_case` | VERIFIED (tầng Dow; chặn tín hiệu thực thi ở Context 06/08) |
| DOW-17 | Bằng đúng mốc không phải phá; so strict theo độ chính xác chuẩn hóa | LOCKED | DEC-PACK | Dow | `strategy/dow/classifier.py` `close_relation` (`normalized_difference`, không đệm) | C `test_dow_17_strict_close_one_tick_matters_equality_does_not_break`, C `test_dow_17_float_noise_equal_close_is_not_a_break`, F `test_dow_17_close_equal_to_protected_hl_is_not_a_break`, V `test_scenario_06_equality_and_tick_sizes` (tick 0.01/0.1/0.25, symbol khác) | VERIFIED |
| DOW-18 | Cấu trúc dùng Close nến broker; BUY Ask / SELL Bid | LOCKED | DEC-PACK | Dow, Risk, Backtest | `strategy/dow/engine.py` (Close của `CandleSeries`) | E `test_dow_18_structure_uses_the_broker_candle_close` | PARTIAL EVIDENCE – phần cấu trúc VERIFIED; Ask/Bid thuộc Entry/Risk (Context 06/07) |
| DOW-19 | 1/3–2/3 chỉ tham khảo, không là điều kiện hiệu lực xu hướng | LOCKED | DEC-PACK | Dow | `strategy/dow/reaction.py` (không được `fsm` đọc) | Rx `test_dow_19_reaction_depth_never_changes_the_state`, Rx `test_dow_19_deep_reaction_without_close_break_keeps_up`, V `test_dow_19_state_machine_never_reads_the_secondary_reaction` | VERIFIED |
| DOW-20 | Lưu `analysis_start_utc` + metadata; không reseed; thiếu → UNDETERMINED | LOCKED | DEC-PACK | Dow, Runtime, Backtest | `market_data/manifest.py`; Swing `provision_swing_manifest`; `strategy/dow/engine.py` (Swing BLOCKED → Dow BLOCKED + UNDETERMINED), `snapshot.py` | E `test_dow_20_missing_manifest_blocks_with_undetermined`, T `test_restart_from_json_checkpoints_equals_batch`, T `test_changed_history_blocks_the_resume`, (Market Data/Swing: xem 1.2b), V `test_r2_*` (snapshot tự mâu thuẫn → BLOCKED), P `test_inconsistent_manifest_blocks` | PARTIAL EVIDENCE – điều phối restart/backtest dùng chung mốc thuộc runtime (Context 08/10) |
| DOW-21 | FSM UNDETERMINED/UP/DOWN/TRANSITION; xử lý theo thời điểm xác nhận | LOCKED | DEC-PACK | Dow | `strategy/dow/fsm.py` (`DowMachine.process_bar`), `engine.py` | F `test_dow_21_pivot_decision_table`, F `test_dow_21_transition_to_up_and_no_auto_restore_without_the_pair`, F `test_dow_21_lh_confirmed_before_the_break_does_not_count`, T `test_dow_21_events_are_in_availability_order`, T `test_fixture_exercises_every_transition_kind`, V `test_hard_1_2_*`, `test_hard_4_*`, `test_hard_5_*`, `test_hard_6_8_*`, `test_hard_7_*`, `test_hard_9_*`, `test_hard_10_*` (trạng thái từng nến), P `test_end_to_end_offline_timeline_matches_closes_and_confirmations` | VERIFIED (FSM tầng Dow); thứ tự cùng nến PROPOSED (D-014 #2, Q-101 a); "no countertrend alerts" thực thi ở Context 06/08 |
| DOW-22 | Chỉ Dow quyết định hướng; trendline không đổi trạng thái Dow | LOCKED | DEC-PACK | Dow, Trendline | `strategy/dow/engine.py` (không có đầu vào trendline) | F `test_dow_22_engine_has_no_trendline_input`, E `test_dow_imports_no_mt5_network_or_later_layers` | VERIFIED (tầng Dow); phía Trendline – Context 05 |

### 1.10. V1.1 – TREND-001…011 (DEC-PACK, DEC-AGENT-001, DEC-TREND-001)

*Prompt #09 (2026-11-17):* code `src/gold_forecast/strategy/trendline/`, test `tests/test_trendline_*.py`.

*Prompt #07 (2026-11-17):* code `src/gold_forecast/strategy/dow/` – xem chú thích viết tắt test ở mục 1.3. Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TREND-001 | Dựng L1→H1→L2 (L2>L1, nến đóng phá H1) / đối xứng; neo Structural | LOCKED | DEC-PACK | Trendline | `strategy/trendline/` `machine.py` | `test_trendline_engine.py` `test_trend_001_valid_structure_builds_line_through_anchor_1_and_anchor_2`, `test_trend_001_no_line_before_close_break`, `test_trend_001_anchors_are_three_consecutive_structural_pivots`; `test_trendline_pipeline.py` `test_end_to_end_lines_are_consistent_with_candles_pivots_and_dow` | VERIFIED (cửa sổ phá: D-015 LOCKED) |
| TREND-002 | Chạm = râu/giá live vào dải dung sai, nến đóng đúng phía; phá = nến đóng vượt epsilon | LOCKED | DEC-PACK | Trendline | `strategy/trendline/` `geometry.py`, `machine.py` (`_check_break`) | `test_trendline_engine.py` `test_trend_002_close_beyond_line_breaks_it`, `test_trend_002_wick_through_line_is_not_a_break`, `test_trend_002_broken_line_stays_invalid_when_price_returns`; `test_trendline_geometry.py` `test_trend_011_touch_*` | VERIFIED (TOUCH đánh giá bằng hàm; ghi sự kiện chạm ở Context 06) |
| TREND-003 | Nội suy theo chỉ số nến thực, không nến cuối tuần giả | LOCKED | DEC-PACK | Trendline | `strategy/trendline/` `geometry.py` (`line_value`), `models.py` (`value_at`) | `test_trendline_geometry.py` `test_trend_003_line_value_is_linear_in_bar_index`; `test_trendline_temporal.py` `test_trend_003_weekend_between_anchors_does_not_change_slope`, `test_trend_003_missing_bar_adds_no_index` | VERIFIED |
| TREND-004 | Một đường hoạt động mỗi symbol/tf/chiều; có phiên bản; vô hiệu khi Dow đổi hướng | LOCKED | DEC-PACK | Trendline | `strategy/trendline/` `machine.py` (bước 4–5), `snapshot.py` | `test_trendline_engine.py` `test_trend_004_*` (7 test), `test_no_duplicate_lines_or_candidates_for_one_structure_event` | VERIFIED |
| TREND-005 | Bộ lọc: BUY cần Close H1 trên đường tăng hoạt động; không đường → không tín hiệu | LOCKED | DEC-PACK | Entry, Signal | `strategy/trendline/` `filters.py` (`trend_filter`) | `test_trendline_engine.py` `test_trend_010_close_exactly_on_line_is_not_a_break`, `test_trend_009_opposite_line_born_in_transition_is_inactive`, `test_dow_not_ready_marks_trendlines_not_usable`; `test_trendline_temporal.py` `test_trend_006_no_retroactive_filter_pass` | VERIFIED (áp vào setup ở Context 06: `strategy/entry/eligibility.py`, `test_entry_engine.py` `test_trend_005_no_candidate_without_an_active_line`, `test_entry_005_superseded_line_invalidates_and_new_line_creates`; tín hiệu ở 08) |
| TREND-006 | Đường chỉ có sau khi neo + điều kiện phá xác nhận; không phát tín hiệu hồi tố | LOCKED | DEC-PACK | Trendline, Signal | `strategy/trendline/` `models.py` (`available_at`, `at`) | `test_trendline_temporal.py` `test_trend_006_line_does_not_exist_before_available_at`, `test_trend_006_lines_never_repaint`, `test_trend_006_no_retroactive_filter_pass` | VERIFIED (phía Signal: không phát tín hiệu hồi tố – SIGNAL-004, `test_signal_004_*`, `test_replayed_closed_bar_touches_are_never_deliverable`) |
| TREND-007 | Close > H1 / Close < L1 strict; TREND-001/005 là quyết định V1.1; bộ lọc không phải nguồn Entry | LOCKED (delegation) | DEC-AGENT-001 | Trendline | `strategy/trendline/` `geometry.py` (`breaks_middle_pivot`) | `test_trendline_geometry.py` `test_trend_007_break_prerequisite_is_strict_close`; `test_trendline_engine.py` `test_trend_007_close_beyond_middle_pivot_makes_line_available`, `test_trend_007_wick_beyond_h1_or_close_equal_does_not_build_line` | VERIFIED |
| TREND-008 | L2 phải có nhãn Dow HL / H2 nhãn LH | LOCKED (chủ dự án) | DEC-TREND-001 | Trendline | `strategy/trendline/` `machine.py` (`_REQUIRED_LABEL`), `settings.py` | `test_trendline_engine.py` `test_trend_008_anchor_2_must_carry_dow_label_hl_lh`, `test_trend_008_hl_just_beyond_epsilon_is_an_anchor` | VERIFIED |
| TREND-009 | ACTIVE chỉ khi Dow cùng chiều lúc hình thành; không tự bật lại | LOCKED (chủ dự án) | DEC-TREND-001 | Trendline | `strategy/trendline/` `machine.py` (`_birth`) | `test_trendline_engine.py` `test_trend_009_line_born_before_dow_confirms_is_never_active`, `test_trend_009_opposite_line_born_in_transition_is_inactive` | VERIFIED |
| TREND-010 | Phá strict theo độ chính xác tick, không buffer | LOCKED (chủ dự án) | DEC-TREND-001 | Trendline | `strategy/trendline/` `geometry.py` (`side_of`, `closes_beyond_line`) | `test_trendline_geometry.py` `test_trend_010_line_break_is_strict_close_without_buffer`, `test_side_of_uses_normalized_tick_precision`; `test_trendline_engine.py` `test_trend_010_close_exactly_on_line_is_not_a_break` | VERIFIED |
| TREND-011 | Dải chạm = `h` của ENTRY-003 | LOCKED (chủ dự án) | DEC-TREND-001 | Trendline, Entry | `strategy/trendline/` `geometry.py` (`assess_touch`, `h` bắt buộc) | `test_trendline_geometry.py` `test_trend_011_touch_needs_band_and_correct_closed_side`, `test_trend_011_band_has_no_default_and_must_be_positive`, `test_trend_011_touch_mirror_for_bear_lines` | VERIFIED (`h` tính ở Context 06: `strategy/entry/zones.py` `half_width`, `trendline_zone`; `test_entry_touch.py` `test_touch_event_freezes_the_band_and_is_not_an_alert`) |

### 1.11. V1.1 – ENTRY-001…013 (DEC-PACK, DEC-ENTRY-001, DEC-ENTRY-002)

*Prompt #11 (2026-11-18):* code `src/gold_forecast/strategy/entry/`, test `tests/test_entry_*.py`. Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| ENTRY-001 | Hành lang 1/3–2/3 của impulse Structural gần nhất + 3 vùng con 1/3, 1/2, 2/3 | LOCKED | DEC-PACK | Entry | `strategy/entry/` `zones.py` (`correction_levels`, `correction_corridor`, `correction_subzones`), `sources.py` | `test_entry_zones.py` `test_entry_001_*` (8 test); `test_entry_engine.py` `test_entry_001_correction_candidates_bar_51_hand_values`, `test_entry_001_new_leg_gives_new_correction_candidates`, `test_entry_001_sell_correction_mirrors_buy`, `test_dow_19_entry_001_shallow_pullback_keeps_trend_and_candidates_just_expire` | VERIFIED |
| ENTRY-002 | Nguồn thứ ba: retest HL/LH Structural đã xác nhận | LOCKED | DEC-PACK | Entry | `strategy/entry/` `zones.py` (`retest_zone`), `eligibility.py` (`latest_retest_pivot`), `sources.py` (`retest_proposal`) | `test_entry_zones.py` `test_entry_002_retest_zone_is_pivot_plus_minus_h`; `test_entry_engine.py` `test_entry_002_entry_012_retest_uses_latest_confirmed_hl`, `test_entry_002_sell_retest_uses_latest_lh` | VERIFIED |
| ENTRY-003 | `h=max(0.10*ATR14, 2*spread, 2*tick_size)` đóng băng; vùng trendline chiếu tới nến hiện tại rồi đóng băng khi cảnh báo; quy đổi Ask/Bid | LOCKED | DEC-PACK | Entry | `strategy/entry/` `zones.py` (`half_width`, `trendline_zone`, `executable_band`), `machine.py` (`_create`), `touch.py` | `test_entry_zones.py` `test_entry_003_*`; `test_entry_engine.py` `test_entry_003_risk_013_entry_009_frozen_h_atr_and_spread`, `test_entry_003_trendline_zone_follows_the_line_on_real_bars`; `test_entry_touch.py` `test_entry_003_contemporaneous_spread_shifts_the_buy_band`, `test_touch_event_freezes_the_band_and_is_not_an_alert` | VERIFIED (live alert cần parity – SWING-017) |
| ENTRY-004 | Vùng chồng lấn cùng chân cấu trúc → giao (không hợp); thứ tự nguồn xác định; một tín hiệu cho một tương tác | LOCKED | DEC-PACK | Entry | `strategy/entry/` `zones.py` (`intersection`), `touch.py` (`build_alertable_zones`, `detect_touches`) | `test_entry_zones.py` `test_entry_004_intersection_never_union`; `test_entry_touch.py` `test_entry_004_*` (3 test) | VERIFIED (cách gộp tập tối đa: D-016 PROPOSED) |
| ENTRY-005 | Hủy ứng viên (lệch H1/H4, phá Protected, mất trendline, đổi chân, chạm SL/TP trước, 12 nến H1); không tin hủy | LOCKED | DEC-PACK | Entry, Signal | `strategy/entry/` `eligibility.py` (`cancellation_reasons`), `machine.py` (`step`) | `test_entry_engine.py` `test_entry_006_h4_transition_cancels_at_the_h1_close_where_the_h4_bar_closed`, `test_entry_005_protected_break_cancels_on_the_break_bar`, `test_entry_005_superseded_line_invalidates_and_new_line_creates`, `test_entry_001_new_leg_gives_new_correction_candidates`, `test_entry_005_expiry_counts_twelve_real_bars_across_a_weekend` | VERIFIED (offline; điều kiện "SL/TP lý thuyết chạm trước khi vào" hiện thực ở Risk – RISK-017, `test_risk_engine.py` `test_entry_005_*`) |
| ENTRY-006 | H4 lọc hướng, H1 thực thi; không cảnh báo khi UNDETERMINED/TRANSITION/ngược xu hướng | LOCKED | DEC-PACK | Entry, Signal | `strategy/entry/` `eligibility.py` (`assess_eligibility`, `side_for`) | `test_entry_engine.py` `test_entry_006_*` (6 test); `test_entry_pipeline.py` `test_pipeline_candidates_respect_the_locked_conditions` | VERIFIED |
| ENTRY-007 | Cảnh báo ở lần chạm giá live đầu tiên; không nến xác nhận; setup từ nến H1/H4 đã đóng | LOCKED | DEC-PACK | Entry (chạm), Signal, Runtime | `strategy/entry/` `touch.py` (`TouchObservation`, `detect_touches`, `replay_bar_touches`) | `test_entry_touch.py` `test_entry_010_quote_already_inside_at_first_observation_is_the_first_touch`, `test_polling_and_restart_do_not_duplicate_the_first_touch`, `test_replay_bar_touches_hand_values` | PARTIAL EVIDENCE (sự kiện chạm có; cảnh báo ở 08/09; quote live bị chặn bởi Q-074) |
| ENTRY-008 | 3 nguồn; `entry_low <= entry_high`; BUY dải Ask, SELL dải Bid; snapshot đầy đủ | LOCKED | DEC-PACK | Entry, Data contracts | `strategy/entry/` `models.py` (`EntryCandidate`, `to_dict`), `zones.py` (`executable_band`) | `test_entry_zones.py` `test_entry_003_buy_band_is_ask_side_sell_band_is_bid_side`, `test_entry_008_band_keeps_low_below_high_and_refuses_bad_input`; `test_entry_touch.py` `test_entry_010_sell_touch_boundaries_on_the_bid_band` | VERIFIED |
| ENTRY-009 | `current_spread` của `h` = spread nến H1 đã đóng lúc tạo | LOCKED (chủ dự án) | DEC-ENTRY-001 | Entry | `strategy/entry/` `engine.py` (spread × `point`), `settings.py` | `test_entry_engine.py` `test_entry_003_risk_013_entry_009_frozen_h_atr_and_spread`; `test_entry_safety.py` `test_eng_52_non_locked_config_values_are_refused` | VERIFIED |
| ENTRY-010 | Chạm = quote nằm trong vùng (gồm biên); gap qua không tính; quote đầu đã trong vùng = chạm | LOCKED (chủ dự án) | DEC-ENTRY-001 | Entry | `strategy/entry/` `zones.py` (`ranges_meet`), `touch.py` (`evaluate_touch`) | `test_entry_zones.py` `test_entry_010_ranges_meet_is_inclusive_at_tick_precision`; `test_entry_touch.py` `test_entry_010_*` (3 test), `test_trend_002_trendline_touch_needs_the_last_close_on_the_correct_side` | VERIFIED |
| ENTRY-011 | Một ứng viên mỗi tham chiếu, không tạo lại | SUPERSEDED by ENTRY-013 | DEC-ENTRY-001 → DEC-ENTRY-002 | Entry | – | – | N/A (thay bằng ENTRY-013) |
| ENTRY-012 | Retest = HL/LH gần nhất; leg = `latest_impulse`; giao chỉ khác nguồn cùng leg | LOCKED (chủ dự án) | DEC-ENTRY-001 | Entry | `strategy/entry/` `eligibility.py` (`leg_from`, `latest_retest_pivot`), `touch.py` | `test_entry_engine.py` `test_entry_002_entry_012_retest_uses_latest_confirmed_hl`, `test_entry_012_newer_hl_gives_a_new_retest_candidate`; `test_entry_touch.py` `test_entry_004_same_source_zones_never_merge_and_maximal_sets_only` | VERIFIED |
| ENTRY-013 | Khóa ứng viên: CZ = impulse + phân số; retest = pivot + leg; trendline = id + version + leg; không bao giờ tạo lại cùng khóa | LOCKED (chủ dự án) | DEC-ENTRY-002 (Q-104) | Entry | `strategy/entry/` `sources.py` (`reference_key`), `models.py` (`candidate_id`), `machine.py` (`_create`), `settings.py` (`recreation`) | `test_entry_engine.py` `test_entry_013_one_candidate_per_reference_and_leg`, `test_ids_and_outputs_are_deterministic_across_runs`; `test_entry_review.py` `test_entry_013_new_leg_recreates_trendline_and_retest_with_fresh_frozen_values` | VERIFIED |

### 1.12. V1.1 – RISK-001…018 (DEC-PACK, DEC-AGENT-001, DEC-RISK-001)

*Prompt #13 (2026-11-19):* code `src/gold_forecast/strategy/risk/`; test `tests/test_risk_*.py` (đã chạy, PASS – [TEST_REPORT.md](TEST_REPORT.md)). Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| RISK-001 | SL dưới HL Structural gần nhất dưới `entry_low` (dự phòng Protected HL; không có → loại) + buffer | LOCKED | DEC-PACK | Risk | `strategy/risk/` `levels.py` (`resolve_stop_reference`), `pricing.py` (`sl_buffer`), `engine.py` | `test_risk_levels.py` `test_risk_015_*`, `test_risk_001_*`; `test_risk_pricing.py` `test_risk_001_buffer_is_the_max_of_three_terms`; `test_risk_engine.py` `test_risk_buy_confluence_hand_values` | VERIFIED (offline; nhánh dự phòng chỉ tới được trên cấu trúc sửa tay – Q-107; live cần parity – SWING-017) |
| RISK-002 | SELL đối xứng, khác phía giá | LOCKED | DEC-PACK | Risk | `strategy/risk/` (mọi hàm nhận `side`) | `test_risk_engine.py` `test_risk_002_sell_confluence_hand_values`, `test_entry_005_sell_mirror_checks_the_ask_side`; `test_risk_levels.py` `test_risk_002_sell_uses_the_latest_confirmed_lh_above_entry_high`, `test_risk_006_sell_targets_are_symmetric`; `test_risk_pricing.py` `test_risk_002_sell_is_symmetric_on_the_ask_exit_side` | VERIFIED |
| RISK-003 | R từ giá bất lợi nhất + slippage + phí; không dùng giữa vùng | LOCKED | DEC-PACK | Risk | `strategy/risk/` `pricing.py` (`worst_entry`, `CostModel`) | `test_risk_pricing.py` `test_risk_003_*`, `test_risk_007_buy_net_risk_and_reward_with_slippage_only` | VERIFIED |
| RISK-004 | R:R net ≥ 2.0, không đạt → loại | LOCKED | DEC-PACK | Risk | `strategy/risk/` `pricing.py` (`meets_ratio`), `engine.py` (`net_rr_below_min`, `cost_model_incomplete`) | `test_risk_pricing.py` `test_risk_004_net_rr_at_least_two`, `test_risk_016_rounding_tp_2r_toward_entry_would_break_risk_004`; `test_risk_engine.py` `test_risk_014_repository_config_rejects_with_cost_model_incomplete` | VERIFIED (TP luôn ≥ TP_2R nên < 2R chỉ xảy ra khi cản cắt mục tiêu → loại theo RISK-005) |
| RISK-005 | Cản "meaningful" trước 2R net → loại | LOCKED | DEC-PACK | Risk | `strategy/risk/` `levels.py` (`find_obstacles`), `engine.py` | `test_risk_engine.py` `test_risk_005_obstacles_before_2r_reject_every_replayed_touch`; `test_risk_pipeline.py` `test_pipeline_assesses_every_touch` | VERIFIED |
| RISK-006 | TP mặc định 2R; mở rộng ≤ 4R có điều kiện; không vượt cản gần hơn | LOCKED | DEC-PACK | Risk | `strategy/risk/` `levels.py` (`plan_targets`) | `test_risk_levels.py` `test_risk_006_*`, `test_risk_012_*`, `test_risk_016_extended_target_rounds_toward_entry_and_stays_below_l` | VERIFIED |
| RISK-007 | Bid/Ask, spread thật; slippage 1 tick/phía; thiếu phí → đánh dấu chi phí chưa đủ | LOCKED | DEC-PACK | Risk | `strategy/risk/` `pricing.py` (`CostModel`), `settings.py` (`slippage_ticks_per_side`, `fees`) | `test_risk_pricing.py` `test_risk_007_*`; `test_risk_safety.py` `test_risk_007_slippage_is_configurable_but_whole_ticks_only`; `test_risk_engine.py` `test_risk_008_spread_above_0_15_atr_rejects` | PARTIAL EVIDENCE (spread live lấy từ `TouchEvent`; quote live chặn bởi Q-074 ở tầng chạm) |
| RISK-008 | Quy tắc loại (dữ liệu lỗi/cũ, SL sai phía, SL > 4 ATR, spread > 0.15 ATR, cản trước 2R, hết hạn, trùng) | LOCKED | DEC-PACK | Risk, Signal | `strategy/risk/` `engine.py` (`RejectReason`) | `test_risk_engine.py` `test_risk_008_*`, `test_dow_21_transition_rejects`, `test_inputs_from_another_series_block_every_plan`, `test_touch_band_not_matching_its_zone_is_refused`; `test_risk_review.py` `test_r1_*` (trạng thái cũ), `test_risk_008_stop_exactly_4_atr_passes_one_tick_beyond_rejects`, `test_risk_008_corrupted_touch_spread_is_rejected`, `test_r3_*` | PARTIAL EVIDENCE (quote cũ: Q-074 ở tầng chạm; trùng qua restart cần Signal Store – Context 08; live cần parity – SWING-017) |
| RISK-009 | S/R = pivot Structural xác nhận trong 300 nến H1 đã đóng; không pivot tương lai | LOCKED | DEC-PACK | Risk (levels) | `strategy/risk/` `levels.py` (`opposing_levels`) | `test_risk_levels.py` `test_risk_009_*`; `test_risk_replay.py` `test_risk_009_levels_confirmed_after_creation_never_enter`; `test_risk_pipeline.py` `test_pipeline_plans_use_no_future_information` | VERIFIED |
| RISK-010 | Mô hình phía giá/slippage/phí rõ ràng; backtest đổi Ask/Bid; làm tròn thận trọng theo `trade_tick_size` | LOCKED | DEC-PACK | Risk, Backtest, Market Data | `strategy/risk/` `pricing.py` (`round_to_tick`, `CostModel`), `pre_entry.py` (SELL theo Ask) | `test_risk_pricing.py` `test_risk_010_round_to_tick`, `test_risk_016_*`; `test_risk_engine.py` `test_entry_005_sell_mirror_checks_the_ask_side` | PARTIAL EVIDENCE (mô phỏng khớp/SL/TP sau khi vào trong backtest: Context 10) |
| RISK-011 | Cản meaningful = mọi pivot Structural (RISK-009) giữa worst_entry và TP_2R (gồm đúng TP_2R); không tính MINOR | LOCKED (delegation) | DEC-AGENT-001 | Risk, Levels | `strategy/risk/` `levels.py` (`find_obstacles`) | `test_risk_levels.py` `test_risk_011_obstacle_includes_the_level_exactly_at_tp_2r`, `test_risk_011_minor_pivots_never_become_levels` | VERIFIED |
| RISK-012 | Mở rộng TP: L đầu tiên > TP_2R; TP_ext = L ∓ 0.10 ATR; ≥ 2.5R net → TP_ext (≤ 4R) else 2R | LOCKED (delegation) | DEC-AGENT-001 | Risk | `strategy/risk/` `levels.py` (`extension_level`, `plan_targets`) | `test_risk_levels.py` `test_risk_012_*`, `test_risk_006_extension_is_capped_at_4r` | VERIFIED |
| RISK-013 | ATR14 Entry/Risk = SWING-016 trên H1, đóng băng lúc tạo setup; spread live lúc chạm | LOCKED (delegation) | DEC-AGENT-001 | Entry, Risk | `strategy/risk/engine.py` (ATR = `EntryCandidate.atr14`, spread = `TouchEvent.spread_used`) | `test_risk_engine.py` `test_risk_buy_confluence_hand_values`, `test_risk_008_spread_above_0_15_atr_rejects` | VERIFIED (offline; parity ATR – SWING-017 UNVERIFIED) |
| RISK-014 | Phí null → cost model incomplete → loại; phí = tỷ lệ giá mỗi phía | LOCKED (chủ dự án) | DEC-RISK-001 | Risk | `strategy/risk/` `settings.py` (`FeeModel`), `pricing.py` (`CostModel`), `engine.py` | `test_risk_pricing.py` `test_risk_014_*`; `test_risk_engine.py` `test_risk_014_*`; `test_risk_safety.py` `test_risk_014_fee_section_shape`; `test_risk_pipeline.py` `test_pipeline_repository_config_rejects_everything_without_fees` | VERIFIED |
| RISK-015 | Pivot SL = HL/LH xác nhận muộn nhất, strict ngoài vùng, không cửa sổ | LOCKED (chủ dự án) | DEC-RISK-001 | Risk | `strategy/risk/levels.py` (`resolve_stop_reference`) | `test_risk_levels.py` `test_risk_015_*`; `test_risk_engine.py` `test_risk_015_live_spread_moves_entry_low_onto_the_hl` | VERIFIED |
| RISK-016 | Làm tròn giữ ràng buộc: SL/TP_2R ra xa Entry; TP_ext/TP_4R về phía Entry | LOCKED (chủ dự án) | DEC-RISK-001 | Risk | `strategy/risk/pricing.py` (`rounding_direction`, `round_for`), `levels.py` | `test_risk_pricing.py` `test_risk_016_*`; `test_risk_levels.py` `test_risk_016_extended_target_rounds_toward_entry_and_stays_below_l` | VERIFIED |
| RISK-017 | ENTRY-005: SL/TP bị nến đã đóng chạm trước lần chạm → loại (kiểm tra ở Risk) | LOCKED (chủ dự án) | DEC-RISK-001 | Risk | `strategy/risk/pre_entry.py` (`reached_before_entry`), `engine.py` | `test_risk_engine.py` `test_entry_005_tp_reached_by_a_closed_bar_before_the_touch_rejects`, `test_entry_005_sell_mirror_checks_the_ask_side` | VERIFIED (nến chạm của mô hình nến không xét – Context 10) |
| RISK-018 | Mốc hợp lưu = thành viên tạo muộn nhất (ATR14, cửa sổ 300 nến, cửa sổ RISK-017) | LOCKED (chủ dự án) | DEC-RISK-001 | Risk | `strategy/risk/engine.py` (`_reference_member`) | `test_risk_engine.py` `test_risk_018_confluence_reference_is_the_latest_created_member`; `test_risk_review.py` `test_risk_018_reference_is_the_member_created_last` (thành viên tạo ở nến 54 và 57); `test_risk_safety.py` `test_risk_018_reference_member_rule_id` | VERIFIED |

### 1.13. V1.1 – TG-08, TG-09 (DEC-PACK)

*Prompt #07 (2026-11-17):* code `src/gold_forecast/strategy/dow/` – xem chú thích viết tắt test ở mục 1.3. Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TG-08 | Chỉ H1 phát cảnh báo; H4 là bộ lọc hướng | LOCKED | DEC-PACK | Signal | `signals/settings.py` (`timeframe` H1 / `direction_timeframe` H4 LOCKED), `engine.decide` (H1 và H4 cùng chiều) | `test_signal_engine.py` `test_signal_ready_buy_and_sell_with_every_gate_simulated`, `test_signal_h1_h4_not_both_in_the_side_direction_is_blocked`; `test_signal_safety.py` `test_eng_52_*` (TG-08) | VERIFIED (offline) |
| TG-09 | Một cảnh báo cho mỗi setup identity ổn định; storage có thể lưu status/source/timeframe | LOCKED | DEC-PACK | Signal, Store | `signals/models.py` (`signal_id`, `SignalLedger`) | `test_signal_engine.py` `test_signal_001_*`, `test_signal_id_does_not_depend_on_the_processing_instant` | VERIFIED (offline; theo SIGNAL-001) |

### 1.14. LEV – Binance Futures leverage, TG-10 (DEC-LEV-001)

*Prompt #13 (2026-11-19):* hàm thuần `strategy/risk/leverage.py` (DEC-RISK-001 §6); TG-10 vẫn là test dự kiến (Context 09). Văn bản: [STRATEGY_RULES.md](STRATEGY_RULES.md) mục 7.2, 8.

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test dự kiến | Tuân thủ |
|---|---|---|---|---|---|---|---|
| LEV-001 | Tính + hiển thị đòn bẩy lý thuyết Binance Futures XAUUSDT; không giao dịch Binance/MT5 | LOCKED | DEC-LEV-001 | Risk (Context 07), Signal, Telegram | `strategy/risk/leverage.py`; gắn vào `TradeSignal.leverage` (`signals/engine.decide`) | `test_risk_leverage.py`; `test_signal_engine.py` `test_signal_ready_buy_and_sell_with_every_gate_simulated`; `test_signal_safety.py` `test_arch_signals_import_no_mt5_network_exchange_or_telegram` | VERIFIED (offline: tính – Context 07, gắn – 08, hiển thị – 09 `test_tg_15_*`, `test_e7_*`) |
| LEV-002 | `leverage = target_loss_usdt / (margin_usdt × abs(entry − SL) / entry)`; mặc định 5 / 5 USDT từ config | LOCKED | DEC-LEV-001 | Risk | `strategy/risk/leverage.py` (`compute_futures_leverage`), `settings.py` (`LeverageSettings`) | `test_risk_leverage.py` `test_lev_002_*`, `test_lev_config_defaults_and_missing_keys` | VERIFIED (không làm tròn – Q-100) |
| LEV-003 | Entry/SL từ tín hiệu đã có; LONG và SHORT cùng công thức | LOCKED | DEC-LEV-001 | Risk, Signal | `strategy/risk/leverage.py`; `signals/engine.decide` (SIGNAL-006: `worst_entry` + `sl_price`) | `test_risk_leverage.py` `test_lev_003_*`; `test_signal_engine.py` `test_signal_ready_buy_and_sell_with_every_gate_simulated` | VERIFIED (offline) |
| LEV-004 | Chỉ lý thuyết: không phí, funding, trượt giá; không liquidation; không lọc tín hiệu theo leverage | LOCKED | DEC-LEV-001 | Risk, Signal | `strategy/risk/leverage.py` (`includes_costs=False`); `signals/engine.decide` (leverage không là cổng lọc, chỉ `leverage_unavailable` khi hàm từ chối giá) | `test_risk_leverage.py` `test_lev_004_*`; `test_signal_engine.py` | VERIFIED (offline) |
| TG-10 | Tin Telegram hiển thị thêm leverage và R:R cùng Entry/SL/TP; TG-02/TG-03 giữ nguyên | LOCKED | DEC-LEV-001 | Telegram | `notify/formatter.py` (`format_rr`, `format_leverage`) | `test_notify_formatter.py` `test_tg_02_tg_10_tg_13_*`, `test_tg_15_*`; `test_notify_pipeline.py` `test_e7_leverage_line_follows_the_signal_contract` | VERIFIED (offline) |

### 1.15. SIGNAL – Signal V1.1 (DEC-SIGNAL-001)

*Prompt #15 (2026-11-20):* code `src/gold_forecast/signals/`; test `tests/test_signal_*.py` (đã chạy, PASS – [TEST_REPORT.md](TEST_REPORT.md)). Văn bản: [STRATEGY_RULES.md](STRATEGY_RULES.md) §8.1. *Prompt #16 (2026-11-20):* review, 6 lỗi sửa (R1…R6) + ma trận biên, test `tests/test_signal_review.py` (64, PASS); bằng chứng bổ sung ghi trong cột Test. "VERIFIED" ở đây = **offline** (fixture + replay); live vẫn BLOCKED (Q-074, SWING-017, phí).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| SIGNAL-001 | Setup identity = `zone_id` của lần chạm đầu; `signal_id` xác định | LOCKED (chủ dự án) | DEC-SIGNAL-001 | Signal | `signals/models.py` (`signal_id`, `SignalLedger`), `engine.py` | `test_signal_engine.py` `test_signal_001_*`, `test_signal_id_does_not_depend_on_the_processing_instant`; `test_signal_review.py` `test_out_of_order_touches_*`, `test_r5_concurrent_processing_*`, `test_batch_and_event_by_event_with_restart_*` | VERIFIED (offline) |
| SIGNAL-002 | Lần chạm đầu tiêu thụ vùng, không xét lại | LOCKED (chủ dự án) | DEC-SIGNAL-001 | Signal | `signals/engine.py` (`process`), `models.SignalLedger.add` | `test_signal_002_*` (3); `test_signal_review.py` `test_r3_*` (3), `test_r4_tampered_snapshot_fails_closed[shared_candidate]`, `test_trigger_reconnect_repeats_*`, `test_transient_block_leaves_the_zone_detectable` | VERIFIED (offline) |
| SIGNAL-003 | Một sự kiện bất biến, không cập nhật/hủy | LOCKED (chủ dự án) | DEC-SIGNAL-001 | Signal | `signals/models.py` (frozen) | `test_signal_003_decisions_are_immutable`, `test_signal_001_polling_never_creates_a_second_decision`; `test_signal_review.py` `test_contract_round_trip_*`, `test_r2_*` | VERIFIED (offline) |
| SIGNAL-004 | Không gửi muộn/hồi tố; chỉ quote live trong giới hạn tuổi; `null` → fail closed | LOCKED (chủ dự án) | DEC-SIGNAL-001 | Signal | `signals/engine.live_gate_reasons` | `test_signal_004_*`, `test_swing_017_parity_not_passed_blocks`, `test_signal_repository_configuration_is_never_deliverable`, `test_replayed_closed_bar_touches_are_never_deliverable`; `test_signal_review.py` `test_age_limit_*` (DST, biên ±), `test_r4_tampered_snapshot_fails_closed[ready_from_closed_bar]`, `test_trigger_unusable_quote_*`; E2E `data/raw` (151 chạm, 0 READY) | VERIFIED (offline; ngưỡng tuổi `null` – Q-074; quote live chưa có → LIVE BLOCKED) |
| SIGNAL-005 | JSON snapshot (nguyên tử) + JSONL, không database | LOCKED (chủ dự án) | DEC-SIGNAL-001 | Signal Store | `signals/store.py` | `test_signal_store.py` `test_signal_005_*` (7); `test_signal_review.py` `test_r3_*` (ghi lỗi → không quyết định; crash giữa snapshot và log), `test_r4_*` (14 nội dung bị sửa / NaN → `SignalStoreError`) | VERIFIED (offline; một tiến trình ghi – không khóa file) |
| SIGNAL-006 | Leverage trên `worst_entry` + `sl_price` đã làm tròn | LOCKED (chủ dự án) | DEC-SIGNAL-001 | Signal | `signals/engine.decide` | `test_signal_ready_buy_and_sell_with_every_gate_simulated`; `test_signal_review.py` `test_contract_signal_fields_are_copied_from_the_risk_plan`, `test_r4_tampered_snapshot_fails_closed[leverage_entry]` | VERIFIED (offline) |

### 1.16. TG – Telegram V1.1 (DEC-TG-001)

*Prompt #17 (2026-11-21):* code `src/gold_forecast/notify/`; test `tests/test_notify_*.py` (đã chạy, PASS – [TEST_REPORT.md](TEST_REPORT.md)). Văn bản: [STRATEGY_RULES.md](STRATEGY_RULES.md) §8.2. Mọi VERIFIED ở đây là **offline** (transport giả, không mạng); live Telegram **UNVERIFIED**.

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TG-11 | At-least-once trong hạn gửi từ `processed_at`; `null` → không gửi; quá hạn → EXPIRED; có thể trùng sau crash | LOCKED (chủ dự án) | DEC-TG-001 | Telegram | `notify/eligibility.py`, `notify/service.py` (`_expire_all`, `_after_send`) | `test_notify_eligibility.py` `test_tg_11_*`; `test_notify_service.py` `test_tg_11_*` (6); `test_notify_pipeline.py` `test_e8_stored_ready_replayed_after_the_deadline_expires_unsent` | VERIFIED (offline); giá trị hạn gửi chưa chốt (`null`) → LIVE BLOCKED |
| TG-12 | Bot API `sendMessage` stdlib; token + chat ids trong `.env`; đích độc lập | LOCKED (chủ dự án) | DEC-TG-001 | Telegram | `notify/transport.py` (`BotApiTransport`), `settings.py` (`TelegramCredentials`), `service.py` (`build_notification_service`) | `test_notify_transport.py` `test_tg_12_request_is_a_plain_text_post_to_send_message`; `test_notify_service.py` `test_tg_12_*` (4); `test_notify_safety.py` `test_tg_12_*` | VERIFIED (offline); live smoke test UNVERIFIED |
| TG-13 | Ba dòng phụ: ID, giờ chạm UTC, cảnh báo | LOCKED (chủ dự án) | DEC-TG-001 | Telegram | `notify/formatter.py` | `test_notify_formatter.py` `test_tg_02_tg_10_tg_13_*`, `test_time_line_is_the_touch_time_in_utc` | VERIFIED (offline) |
| TG-14 | Giá theo `trade_tick_size`; dải Entry mở rộng khi hiển thị; SL/TP trên lưới | LOCKED (chủ dự án) | DEC-TG-001 | Telegram | `notify/formatter.py` (`price_decimals`, `format_price`) | `test_notify_formatter.py` `test_tg_14_*` (6 nhóm) | VERIFIED (offline) |
| TG-15 | Leverage ⌊x⌋, < 1 → N/A, không trần; R:R net 2 chữ số xuống | LOCKED (chủ dự án) | DEC-TG-001 | Telegram | `notify/formatter.py` (`format_leverage`, `format_rr`) | `test_notify_formatter.py` `test_tg_15_*` (5 nhóm) | VERIFIED (offline) |
| TG-16 | Giá nguồn không quy đổi; nhãn sàn/hợp đồng/nguồn từ config | LOCKED (chủ dự án) | DEC-TG-001 | Telegram | `notify/formatter.py`, `configs/notify.yaml` (`format.price_source_label`, `leverage_exchange_label`) | `test_notify_formatter.py` `test_tg_16_labels_come_from_config_and_signal_not_from_code` | VERIFIED (offline) |
| TG-17 | 3 lần thử, 5 s × 2^(n−1) hoặc `retry_after`, 4xx không retry | LOCKED (chủ dự án) | DEC-TG-001 | Telegram | `notify/transport.py` (`classify_response`), `service.py` (`_after_send`), `settings.py` (`backoff_seconds`) | `test_notify_transport.py` `test_tg_17_*`; `test_notify_service.py` `test_tg_17_*` (4); `test_notify_pipeline.py` `test_e5_rate_limit_is_honoured_and_bounded` | VERIFIED (offline) |

## 2. Quy tắc kỹ thuật (ENGINEERING_RULES) liên quan trực tiếp tới tín hiệu

| ID | Tóm tắt | Module | Bằng chứng hiện có | Tuân thủ |
|---|---|---|---|---|
| ENG-04 | Import lazy dependency nặng | Mọi tầng | `test_core_module_imports`, `test_torch_free_modules_import_without_torch` | VERIFIED cho code hiện có; module mới phải được thêm vào test |
| ENG-11 | Dataclass bất biến / DataFrame có schema giữa tầng | Mọi tầng | [DATA_CONTRACTS.md](DATA_CONTRACTS.md) (thiết kế) | NOT IMPLEMENTED |
| ENG-12 | Logic thuần, I/O ở rìa | Swing…Signal | – | NOT IMPLEMENTED |
| ENG-13 | Phụ thuộc một chiều; Telegram không tính chiến lược | Mọi tầng | – | NOT IMPLEMENTED (đề xuất test import-graph) |
| ENG-14, ENG-15 | Tham số trong YAML, kiểm tra khi load; UNRESOLVED không có mặc định | Config | `config.load_yaml` không kiểm schema | NOT IMPLEMENTED |
| ENG-16 | Rule ID trong docstring | Mọi tầng | – | NOT IMPLEMENTED |
| ENG-20…ENG-24 | UTC, giờ mở nến, nến đã đóng, không ffill, kiểm tra dữ liệu | Market Data | `market_data/` + `test_market_data_validation.py`, `test_market_data_timeframes.py`, `test_market_data_service.py` (cùng các test H1 cũ) | VERIFIED cho **H1 và H4** (Prompt #03 mock; Prompt #04: terminal thật MetaQuotes-Demo – nến đang hình thành bị bỏ, tick/bar giờ server → UTC, DST lệch Mỹ/EU `test_market_data_boundaries.py`) |
| ENG-25 | Quyết định nguồn H4 trước khi dùng | Market Data | H4 trực tiếp từ broker; lưới giờ server: `quality.misaligned_to_bar_grid`, `cleaning.row_violations(clock)`; `test_cleaning_checks_h4_grid_in_server_time`, `test_h4_on_utc_grid_is_off_the_broker_grid` | VERIFIED (Prompt #03 mock; Prompt #04: H4 thu thập trực tiếp từ broker, 10 637 nến, 0 lỗi lưới, H1 gom theo khối 4h giờ server = H4 broker 100%) |
| ENG-26 | Cửa sổ đếm theo số nến | Swing, Trendline | Áp dụng ở `features/` (ML) | NOT IMPLEMENTED cho bot |
| ENG-30…ENG-32 | `confirmed_at`, test cắt dữ liệu, bất biến | Swing…Signal | [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §0, §10 (thiết kế); kinh nghiệm `test_dl_leakage.py`, `test_wf_leakage.py` (ML) | NOT IMPLEMENTED cho bot (phía dữ liệu: `test_no_look_ahead_truncated_equals_full`, `test_replay_across_dst_weekend_never_exposes_unclosed_h4`) |
| ENG-33 | Backtest dùng đúng code live | Backtest | – | NOT IMPLEMENTED |
| ENG-34 | Không chọn tham số trên OOS | Backtest | Cơ chế `--retrain-after-test`, manifest khóa hash (ML) | N/A cho bot tới Context 10 |
| ENG-40, ENG-41 | Bí mật trong `.env`; không log bí mật | Telegram, Market Data | `test_env_example_contains_no_values_for_secrets` (MT5); `test_notify_safety.py` `test_eng_40_env_example_has_empty_placeholders_only`, `test_eng_41_credentials_are_validated_and_hidden`; `test_notify_transport.py` `test_eng_41_*`, `test_tg_17_network_and_http_errors_are_classified_without_leaking_the_token`; `test_notify_service.py` `test_tg_12_live_build_uses_the_bot_api_transport_without_network`, `test_eng_41_errors_mentioning_a_chat_id_are_redacted` | VERIFIED (offline) cho Telegram; MT5 như trước |
| ENG-50, ENG-51 | Cấm hàm giao dịch MT5; không auto-trade | Toàn repo | `tests/test_trading_safety.py` (AST toàn repo + notebook, tự kiểm tra bộ quét) | VERIFIED (Prompt #03) |
| ENG-53…ENG-57 | MT5 read-only (allowlist), không EA/script giao dịch, thuật toán trong Python, Telegram là kênh xuất, backtest mô phỏng (DEC-ARCH-002) | Toàn repo | `tests/test_trading_safety.py`: allowlist ENG-53, MQL ENG-54 | PARTIAL EVIDENCE – ENG-53, ENG-54 VERIFIED (Prompt #03); ENG-55…57 chưa có tầng tương ứng |
| ENG-60…ENG-64 | Test viết tay, rule ID trong test, xfail strict, mock, ghi TEST_REPORT | Mọi tầng | `xfail_strict = true` trong `pyproject.toml`; `FakeMT5` | PARTIAL EVIDENCE (hạ tầng có sẵn) |

## 3. Yêu cầu kiến trúc của chủ dự án (Prompt #01 §VI) – `ARC-xx`

Các yêu cầu dưới đây do chủ dự án nêu trong Prompt #01. Chúng là yêu cầu **kiến trúc**, không phải tham số giao dịch. Chưa được ghi vào STRATEGY_RULES/ENGINEERING_RULES; đề xuất đưa vào ENGINEERING_RULES qua D-010 (PROPOSED).

| ID | Yêu cầu | Module | Ghi chú | Tuân thủ |
|---|---|---|---|---|
| ARC-01 | BUY và SELL đối xứng | Mọi tầng | Đối xứng về **cấu trúc dữ liệu và luồng xử lý**. Không được dùng ARC-01 để suy ra quy tắc SELL khi STRATEGY_RULES chưa chốt (DOW-08, Q-022; SL-02 PROPOSED). | NOT IMPLEMENTED |
| ARC-02 | Hỗ trợ H1/H4 | Market Data → Signal | Mỗi (symbol, timeframe) một pipeline độc lập; tương tác giữa khung: Q-002. | NOT IMPLEMENTED |
| ARC-03 | Mở rộng nhiều symbol | Mọi tầng | Trùng tinh thần GEN-02. | NOT IMPLEMENTED |
| ARC-04 | Backtest và live dùng chung logic | Backtest, Signal | Trùng ENG-33. | NOT IMPLEMENTED |
| ARC-05 | Không look-ahead bias | Mọi tầng | Trùng SWG-02, ENG-30, ENG-31. | NOT IMPLEMENTED |
| ARC-06 | Không repaint tín hiệu đã phát | Signal | Tín hiệu `NOTIFIED` bất biến; thay đổi là tin mới theo Q-070. | NOT IMPLEMENTED |
| ARC-07 | Module không chứa logic của module khác (Dow không tính TP; Risk không quyết định xu hướng; Telegram không nhận diện swing; Signal không triển khai lại thuật toán) | Mọi tầng | Trùng ENG-10, ENG-13. | NOT IMPLEMENTED |

## 4. Thống kê (2026-11-17, Prompt #02)

| Nhóm | Tổng | LOCKED | PROPOSED | UNRESOLVED | VERIFIED |
|---|---|---|---|---|---|
| Chiến lược V1 gốc (GEN/SWG/DOW/TL/ENT/SL/TP/TG, 55 ID) | 55 | 40 | 0 | 1 (TG-07 thu hẹp) + 14 SUPERSEDED | **0** |
| Swing V1.0 (SWING-001…023) | 23 | 23 | 0 | 0 (SWING-OPEN-01…07 đã giải quyết; parity chưa chạy) | **0** |
| Signal-only (ARCH) | 8 | 8 | 0 | 0 | **0** |
| V1.1 (DOW-11…22, TREND-001…007, ENTRY-001…008, RISK-001…013, TG-08/09) | 42 | 42 | 0 | 0 | **0** |
| ARC | 7 | – (yêu cầu chủ dự án) | – | – | 0 |

Không rule chiến lược nào được đánh dấu `VERIFIED` vì repository chưa có code chiến lược.

### 4.1. Cập nhật 2026-11-17 – Context 02, Prompt #03 (Market Data Engine)

- **VERIFIED** (code + test mang rule ID + pass): GEN-04, ARCH-001, ARCH-003, ARCH-004 (quét tĩnh toàn repo), SWING-016 (công thức ATR; tương thích MT5 thực tế vẫn chờ SWING-017). Kỹ thuật: ENG-20…ENG-25 (H1 + H4, dữ liệu mock), ENG-50, ENG-51, ENG-53, ENG-54.
- **PARTIAL EVIDENCE** (phần dữ liệu xong, phần engine thuộc context sau): SWING-017, SWING-020, SWING-023, DOW-20.
- Diễn giải chờ xác nhận: D-012 / Q-095 (SWING-023 khi live, vị trí ATR, phân loại gap theo khoảng).
- Chưa kiểm chứng trên terminal MT5 thật (test `mt5_live` chưa chạy).

### 4.2. Cập nhật 2026-11-17 – Context 02, Prompt #04 (Validation, Hardening & Handoff)

- **Xác minh thêm trên terminal MT5 thật** (MetaQuotes-Demo, build 6320): ENG-20…ENG-25 (nến đóng, giờ server → UTC cho bar và tick, H4 trực tiếp từ broker – H1 gom theo khối 4h giờ server trùng 100% với H4 broker trên 10 637 nến), ENG-53 (chỉ hàm đọc), `pytest --run-mt5` 6/6.
- **Boundary tests mới** (`test_market_data_boundaries.py`, `test_market_data_sync.py`): DST lệch Mỹ/EU, thứ Sáu đóng sớm, Good Friday, mất kết nối giữa `sync_history` (retry có giới hạn, không mất/trùng nến, không ghi khi chưa xong), đồng bộ H1/H4 qua cuối tuần DST, ATR H1/H4 độc lập.
- **Hợp đồng Context 03**: `CandleSeries` tự kiểm tra UTC, tăng dần, không trùng, kết quả kiểm tra dùng được và đúng symbol/timeframe; `new_manifest` mặc định warm-up 250 (SWING-015, DATA_CONTRACTS §1.3).
- Trạng thái không đổi: **SWING-017 PARTIAL – ATR PARITY UNVERIFIED** (chưa có `iATR` từ terminal); SWING-020, SWING-023, DOW-20 PARTIAL (phần engine thuộc Context 03+); D-012 vẫn PROPOSED (Q-095). Mới: Q-097 (CRITICAL cho live).

### 4.3. Cập nhật 2026-11-17 – Context 03, Prompt #05 (Swing Engine)

- **VERIFIED** (code + test mang rule ID + pass, mục 1.2b): SWG-01…04, SWING-001, 003…012, 014…016, 018…021 (một số ghi "tầng Swing" – phần tiêu thụ ở Dow/Entry/Signal chưa có).
- **PARTIAL EVIDENCE**: SWING-002, SWING-017 (**ATR PARITY UNVERIFIED**), SWING-013 (thực thi ở Dow), SWING-022 (điều kiện H1+H4 ở Signal), SWING-023 (hủy ứng viên ở Entry, mở lại live ở runtime), DOW-20 (phần Dow).
- Diễn giải chờ xác nhận: D-013 / Q-098. Không rule LOCKED nào bị sửa.

### 4.4. Cập nhật 2026-11-17 – Context 03, Prompt #06 (Review & kiểm thử Swing)

- Review toàn bộ `strategy/swing/` theo SWING-001…023. **Lỗi đã sửa** (có test hồi quy trong `tests/test_swing_review.py`): R1 `mode` có mặc định `HISTORICAL` (trái fail closed với Q-097) → bắt buộc; R2 sai số float ở biên equal (SWING-009/019) → so ở độ chính xác tick chuẩn hóa; R3 manifest không gắn spec symbol (tick size) → `symbol_spec` + `manifest_symbol_spec_mismatch`. Không rule LOCKED nào bị sửa; D-013 bổ sung #12–14 (PROPOSED).
- Bằng chứng thêm: SWING-003 (pivot STRUCTURAL không có trong MINOR), SWING-005 (ngưỡng đúng biên với ATR thật), SWING-007 (kiểm tra không rỗng: ATR lúc xác nhận khác ATR đóng băng), SWING-015 (chưa đủ nến → BOOTSTRAP, không pivot), SWING-020/Q-097 (H4 thủng: ATR khác thật, `LIVE` không xuất pivot/ứng viên, không snapshot), dữ liệu không UTC bị từ chối.
- Trạng thái mục 1.2b không đổi về phân loại: VERIFIED như 4.3; PARTIAL: SWING-002, **SWING-017 (ATR PARITY UNVERIFIED)**, SWING-013, SWING-022, SWING-023, DOW-20.

### 4.5. Cập nhật 2026-11-17 – DEC-LEV-001 (Binance Futures leverage, chỉ tài liệu)

- Rule mới LOCKED: LEV-001…LEV-004, TG-10 (mục 1.14) – đều `NOT IMPLEMENTED`; triển khai ở Context 07 (hàm), 08 (Signal), 09 (Telegram). Câu hỏi mở: Q-099, Q-100.
- Không rule nào của Swing (mục 1.2b) đổi trạng thái; không sửa code.

### 4.6. Cập nhật 2026-11-17 – Context 04, Prompt #07 (Dow Structure Engine)

- **VERIFIED** (code + test mang rule ID + pass – mục 1.3, 1.9): DOW-01, DOW-02, DOW-03, DOW-05, DOW-06, DOW-11, DOW-12 (văn bản), DOW-13, DOW-14, DOW-15, DOW-16 (tầng Dow), DOW-17, DOW-19, DOW-21 (FSM tầng Dow), DOW-22 (tầng Dow); SWING-013 (mục 1.2b).
- **PARTIAL EVIDENCE**: DOW-04 (Q-028 mở một phần, vùng Entry – Context 06), DOW-18 (Ask/Bid – Context 06/07), DOW-20 (điều phối runtime – Context 08/10).
- **Diễn giải PROPOSED chờ xác nhận**: D-014 / Q-101 (a thứ tự cùng nến, b giữ mốc khi HH/LL không có HL/LH ngay trước, c phạm vi post-break, d secondary reaction mô tả, e kiểm tra Close trên nến ATR tạm dừng). Không rule LOCKED nào bị sửa.
- Bằng chứng thêm: no-look-ahead / no-repaint (cắt dữ liệu tại T = `structure_at(T)` trên 72 mốc, replay từng nến có checkpoint = batch, restart JSON, lịch sử/pivot đổi → BLOCKED); kiểm chứng tạm trên 3 000 nến thật H1/H4 `data/raw` (replay 400 nến cuối = batch, 0 sai khác). Live alert vẫn tắt (SWING-017 ATR PARITY UNVERIFIED).

### 4.7. Cập nhật 2026-11-17 – Context 04, Prompt #08 (Review, kiểm thử & nghiệm thu Dow)

- Kiểm toán 6 lớp (rule, phân loại, Protected, FSM, thời gian, tích hợp) trên toàn bộ `strategy/dow/`. **Không** phát hiện sai logic Dow so với rule LOCKED. **Lỗi kỹ thuật đã sửa** (test hồi quy fail trước khi sửa, `tests/test_dow_review.py`): R1 pivot Swing xác nhận sau nến cuối bị lọc bỏ im lặng → `swing_contract_violation`; R2 snapshot tự mâu thuẫn làm engine crash → `snapshot_inconsistent`; R3 JSON snapshot hỏng ném lỗi thô → `DowSnapshotError`. D-014 bổ sung #11.
- Bằng chứng thêm: kịch bản Protected 01–07 và ca khó 1–10 với trạng thái **từng nến**; tick 0.1/0.25, symbol khác XAUUSD (GEN-02); prefix 100/200/300; pipeline ReplayMarketDataSource → MarketDataService → Swing → Dow (H1/H4) với replay từng nến = batch; cổng chất lượng dữ liệu (LIVE gap, manifest lệch, ATR tạm dừng, OHLC sai, thiếu dữ liệu, stale); kiểm chứng toàn bộ dữ liệu thật `data/raw` (TEST_REPORT).
- Phân loại không đổi so với 4.6: VERIFIED như 4.6; PARTIAL: DOW-04 (Q-028), DOW-18 (Ask/Bid – 06/07), DOW-20 (runtime – 08/10). Diễn giải D-014 vẫn PROPOSED (Q-101). Live alert tắt (SWING-017).

### 4.8. Cập nhật 2026-11-17 – Context 05, Prompt #09 (Trendline Engine)

- Trước khi code: chủ dự án chốt TREND-008…011 ([DEC-TREND-001](decisions/DEC-TREND-001.md)) và chấp nhận mặc định Q-101 (D-014 LOCKED).
- Hiện thực `strategy/trendline/`. **VERIFIED:** TL-01…06, TREND-001…004, TREND-006…010.
- **PARTIAL EVIDENCE:**
  - TREND-005: hàm `trend_filter` có, việc áp vào setup thuộc Context 06/08.
  - TREND-011: `assess_touch` có, việc tính `h` thuộc Context 06.
- Diễn giải kỹ thuật D-015: chủ dự án duyệt ở Prompt #10 (Q-102 đóng).
- Live alert vẫn tắt (SWING-017).

### 4.9. Cập nhật 2026-11-17 – Context 05, Prompt #10 (Review, kiểm thử & nghiệm thu Trendline)

- Kiểm toán lại từng rule TL-01…06, TREND-001…011 trên `strategy/trendline/`. **Không** phát hiện sai logic so với rule LOCKED, **không** có look-ahead/repaint.
- Lỗi kỹ thuật đã sửa, có test hồi quy trong `tests/test_trendline_review.py`; trước khi sửa đã tái hiện thực tế:
  - R1 (P2): hàm hình học công khai nhận NaN/inf → `OverflowError` hoặc NaN âm thầm.
  - R2 (P1): snapshot bị sửa neo/Close vẫn resume, cho lịch sử khác batch.
  - R3 (P2): snapshot JSON chứa NaN được nạp.
- Bằng chứng bổ sung cho TREND-001/007:
  - phá trên đúng nến xác nhận pivot kế tiếp;
  - sinh và bị phá cùng nến (TREND-002/010).
- Bằng chứng bổ sung cho TREND-003: tuần DST Mỹ/EU.
- Bằng chứng bổ sung cho TREND-004/009:
  - BULL và BEAR không bao giờ cùng ACTIVE;
  - snapshot tại mọi nến;
  - dữ liệu đến theo khối;
  - prefix pipeline 200/400 nến.
- Bằng chứng H1/H4: DST + chỉ nến H4 đã đóng.
- Bằng chứng GEN-02: tick 0.1/0.25, symbol XAGUSD.
- Phân loại không đổi so với 4.8: TREND-005, TREND-011 vẫn PARTIAL vì phần còn lại thuộc Context 06/08.
- D-015 LOCKED (Q-102).

### 4.10. Cập nhật 2026-11-18 – Context 06, Prompt #11 (Entry Zone Engine)

- Trước khi code: chủ dự án chốt ENTRY-009…012 ([DEC-ENTRY-001](decisions/DEC-ENTRY-001.md)).
- Hiện thực `strategy/entry/`. **VERIFIED:** ENT-01…06, ENTRY-001…004, ENTRY-006, ENTRY-008…012; TREND-005 và TREND-011 chuyển từ PARTIAL sang VERIFIED (phần áp vào Entry).
- **PARTIAL EVIDENCE:**
  - ENTRY-005: điều kiện "SL/TP lý thuyết bị chạm trước khi vào" cần Risk Engine (Context 07).
  - ENTRY-007: sự kiện chạm có; cảnh báo thuộc Context 08/09; quote live bị chặn bởi Q-074 (`FRESHNESS_UNKNOWN`).
  - ENT-08: phần Risk (RISK-008) và tín hiệu thuộc Context 07/08.
- Bằng chứng phía Entry cho rule Swing (bổ sung cho mục 1.2b): SWING-022 (không ứng viên trong warm-up H1/H4) – `test_entry_engine.py` `test_swing_022_no_candidate_during_warm_up`, `test_entry_006_h4_warming_up_or_late_is_unavailable_not_guessed`; SWING-023 (hủy ứng viên khi cắt gap `unclassified` dài) – `test_swing_023_long_unclassified_gap_cancels_at_the_gap_end`, `test_swing_023_short_gap_does_not_cancel`, `test_entry_touch.py` `test_replay_ignores_candidates_cancelled_by_a_gap_at_the_bar_open`. Tên test dự kiến ở mục 1.2a (Prompt #02) không đổi.
- Diễn giải kỹ thuật D-016 (PROPOSED, Q-103); hệ quả cần chủ dự án xem lại: Q-104.
- Live alert vẫn tắt (SWING-017).

### 4.11. Cập nhật 2026-11-19 – Context 06, Prompt #12 (Review, kiểm thử & nghiệm thu Entry)

- Trước khi review: chủ dự án chấp nhận mặc định Q-103 (D-016 LOCKED) và chọn thêm leg vào khóa (Q-104) → ENTRY-013 thay ENTRY-011 ([DEC-ENTRY-002](decisions/DEC-ENTRY-002.md)).
- Kiểm toán lại từng rule ENT-01…08, ENTRY-001…013 trên `strategy/entry/`. **Không** phát hiện sai logic so với rule LOCKED; không look-ahead/repaint.
- Lỗi đã sửa, có test hồi quy trong `tests/test_entry_review.py`:
  - R1 (P1, CONTRACT): kiểm tra đầu vào chỉ so số nến → nay so hash chain với Dow/Trendline (`test_r1_*`).
  - R2 (P2): chạm theo nến ghi lùi về giờ mở nến → nay `observed_at` = giờ đóng nến, giữ khoảng `window_start/window_end` (`test_r2_*`).
  - R3 (P2): quan sát không hợp lệ làm crash → nay `NOT_EVALUATED` (`test_r3_*`).
  - R4 (P3): leg ngược chiều/độ dài 0 không bị từ chối (`test_r4_*`).
  - G1 (P1 cho live): thêm `EntryEngine` incremental + `EntrySnapshot` JSON (`test_g1_*`, `test_entry_pipeline.py` `test_pipeline_incremental_engine_with_blocks_of_available_data_equals_batch`).
- Bằng chứng bổ sung:
  - ENTRY-006: tuần DST H1/H4 (`test_dst_weekend_inside_a_life_cycle`).
  - ENTRY-005 + DOW-15: phá Protected ngay trên nến chạm (`test_close_through_protected_hl_on_the_touch_bar`).
  - TREND-007 qua Entry: râu vượt H1 không tạo ứng viên (`test_wick_beyond_h1_without_close_builds_no_line_and_no_candidate`).
  - SWING-012: pivot chưa xác nhận không được dùng (`test_pivot_seen_but_not_yet_confirmed_is_never_used`).
  - ENTRY-010: gap qua vùng giữa hai quote (`test_quotes_passing_through_the_zone_between_observations_are_no_touch`).
  - GEN-02: tick 0.1 / 0.25 (`test_gen_02_other_tick_sizes`).
  - ENTRY-003: spread nến 0 (`test_entry_003_zero_bar_spread_leaves_atr_term`).
  - Dữ liệu đến muộn: `test_late_h4_data_never_rewrites_decisions_already_taken`.
- Phân loại không đổi so với 4.10:
  - ENTRY-005 vẫn PARTIAL – điều kiện SL/TP thuộc Context 07 (ROADMAP, D-005; Prompt #12 §2).
  - ENTRY-007 vẫn PARTIAL – cảnh báo ở 08/09; quote live chặn bởi Q-074 (Context 08).
  - ENT-08 vẫn PARTIAL.
- Q-105 (XAUUSD ↔ XAUUSDT) mở cho Context 08/09.

### 4.12. Cập nhật 2026-11-19 – Context 07, Prompt #13 (SL / TP / Risk Engine)

- Trước khi code: chủ dự án quyết định 7 điểm → RISK-014…018 + hàm leverage ([DEC-RISK-001](decisions/DEC-RISK-001.md)).
- Hiện thực `strategy/risk/` (D-017 PROPOSED, Q-106). **VERIFIED:** SL-04, TP-01…04, RISK-001…006, RISK-009, RISK-011…018, LEV-002; ENTRY-005 chuyển PARTIAL → VERIFIED (phần SL/TP qua RISK-017).
- **PARTIAL EVIDENCE:** RISK-007 (quote live chặn bởi Q-074 ở tầng chạm), RISK-008 (quote cũ – Q-074; trùng qua restart – Signal Store Context 08), RISK-010 (mô phỏng khớp backtest – Context 10), LEV-001/003/004 (gắn tín hiệu và hiển thị ở 08/09; giá Entry – Q-099).
- TP-06: N/A (quy trình) – phía Risk mọi tham số LOCKED được kiểm tra khi load.
- Phát hiện: nhánh dự phòng Protected của RISK-001 không chạy được trên dữ liệu Dow nhất quán khi áp RISK-015 (Q-107).
- Live alert vẫn tắt (SWING-017); config `fees: null` → mọi plan REJECTED `cost_model_incomplete` cho tới khi chủ dự án nhập phí (RISK-014).

### 4.13. Cập nhật 2026-11-20 – Context 07, Prompt #14 (Review, kiểm thử sâu & nghiệm thu Risk)

- Chủ dự án chấp nhận Q-106 (D-017 LOCKED, gồm (i) trạng thái chạm cũ → loại) và giữ nguyên RISK-001/RISK-015 (Q-107 đóng).
- Kiểm toán lại SL-04, TP-01…04, TP-06, RISK-001…018, LEV-001…004 trên `strategy/risk/`. **Không** sai công thức chiến lược. Lỗi đã sửa (test hồi quy `tests/test_risk_review.py`):
  - R1 (P1, ENTRY-007/RISK-008): quote đọc trên trạng thái cũ hơn nến H1 đóng gần nhất → nay `touch_state_stale` (`test_r1_*`; test cũ `test_risk_replay.py` khẳng định VALID là TEST_BUG, đã sửa kỳ vọng).
  - R2 (P3, contract): `plan_id` thiếu cấu hình Dow/Swing (`test_r2_*`).
  - R3 (P2, contract): Entry run từ Dow run khác cấu hình không bị chặn (`test_r3_*`).
- Bằng chứng biên mới: SL đúng 4·ATR / vượt 1 tick; hợp lưu thành viên tạo ở hai nến khác (RISK-018); tick 0,1 (GEN-02); cuối tuần thật giữa trạng thái và quote; spread NaN/inf/âm; H4 UNAVAILABLE; metadata tick 0/âm/NaN; vùng đảo ngược; bất biến chi phí/TP; `TP_ext = TP_4R`; replay Entry từng nến = batch → cùng plan; plan dùng được cho hàm leverage.
- Phân loại không đổi so với 4.12 (RISK-007/008/010, LEV-001/003/004 PARTIAL vì phụ thuộc Context 08/10 và Q-074). Context 07 → COMPLETED (offline).

### 4.14. Cập nhật 2026-11-20 – Context 08, Prompt #15 (Signal Engine)

- Trước khi code: chủ dự án quyết định Q-004, Q-070, Q-071, Q-075, Q-099 và giữ Q-074 = `null` → SIGNAL-001…006 ([DEC-SIGNAL-001](decisions/DEC-SIGNAL-001.md)).
- Hiện thực `signals/` (D-019 PROPOSED, Q-109). **VERIFIED (offline):** SIGNAL-001…006, TG-08, TG-09, LEV-003, LEV-004; TREND-006 phía Signal.
- **PARTIAL EVIDENCE:** TG-04, TG-05 (mức sự kiện chiến lược có; gửi / chống gửi trùng khi gửi: Context 09), LEV-001 (hiển thị: 09). TG-01…03, TG-10: NOT IMPLEMENTED (Context 09).
- Live: không tín hiệu nào `READY` với cấu hình repository (`fees: null` ở Risk, `quote.max_age_seconds: null`, ATR parity UNVERIFIED) – đúng fail closed.

### 4.15. Cập nhật 2026-11-20 – Context 08, Prompt #16 (Review, kiểm thử sâu & bàn giao Signal)

- Kiểm toán lại SIGNAL-001…006, TG-04/05/08/09, TREND-006 (phía Signal), LEV-003/004, SWING-017 (cổng), ARCH-001…008 trên `signals/`. **Không** sai rule chiến lược. Lỗi đã sửa (tái hiện trước khi sửa; hồi quy `tests/test_signal_review.py`): R1 chạm khác symbol làm crash → `BLOCKED symbol_mismatch` không lưu; R2 plan của quote khác cùng vùng được chấp nhận → `plan_touch_mismatch`; R3 sổ trong bộ nhớ đi trước file → callback `persist` trước khi nhận sổ mới; R4 snapshot bị sửa được nạp → bất biến chéo + từ chối NaN/Infinity; R5 hai luồng cùng chạm → khóa; R6 `processed_at` naive lọt qua nhánh đã quyết định → từ chối mọi nhánh.
- Phân loại: SIGNAL-001…006, TG-08, TG-09, LEV-003, LEV-004 **VERIFIED (offline)**; TG-04, TG-05, LEV-001 PARTIAL (gửi: Context 09); TG-01…03, TG-10 NOT IMPLEMENTED (Context 09). ARCH-001…008 / GEN-04 / TG-06 phía Signal: `test_signal_safety.py` (không import MT5/mạng/sàn/Telegram, không tên hàm gửi/đặt lệnh) – PASS.
- Xung đột tài liệu ghi nhận (không sửa code): dải Entry không được làm tròn tick dù DATA_CONTRACTS §9 nói có (RISK-010 "price limits") → Q-111; RISK-010 giữ PARTIAL.
- **LIVE BLOCKED:** Q-074 (`null`), SWING-017 (parity UNVERIFIED), `fees: null` (RISK-014), Q-097, Q-096. E2E `data/raw` (40 486 nến H1, 151 chạm): 151 REJECTED với cấu hình repo; bật cả ba công tắc mô phỏng vẫn 0 READY (3 plan VALID → BLOCKED `observation_not_live_quote`, chạm nến replay).

### 4.16. Cập nhật 2026-11-21 – Context 09, Prompt #17 (Telegram Notification Engine)

- Trước khi code: chủ dự án quyết định Q-072, Q-073, Q-077, Q-100, Q-105, Q-110, Q-111 + chính sách retry → TG-11…TG-17 ([DEC-TG-001](decisions/DEC-TG-001.md)); TG-07 → SUPERSEDED. Xung đột prompt ↔ TG-03 (phương pháp Entry, H4/H1 trong tin) → giữ TG-03.
- Hiện thực `notify/` (D-020 PROPOSED, Q-112). **VERIFIED (offline):** TG-01 (static), TG-02, TG-03, TG-04, TG-05, TG-10, TG-11…TG-17, LEV-001 (hiển thị), ENG-40/41 phía Telegram. TG-06 như GEN-04 (PARTIAL).
- Không VERIFIED: **Telegram API live smoke test** (chưa có token/chat, chưa được phép), giao nhận live end-to-end.
- **LIVE BLOCKED:** `telegram.enabled: false`, `delivery.max_delay_seconds: null` (TG-11), và phía trên: `fees: null`, `quote.max_age_seconds: null` (Q-074), SWING-017 parity UNVERIFIED, Q-097, Q-096.
