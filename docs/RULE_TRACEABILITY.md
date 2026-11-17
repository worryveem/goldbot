# RULE TRACEABILITY – Gold Trading Signal Bot

- Cập nhật: **2026-11-17** (Prompt #01). Bộ luật: [STRATEGY_RULES.md](STRATEGY_RULES.md) V1.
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
| `ENTRY-xxx` | `ENT-01…09` + **`ENTRY-001…008`** (V1.1, DEC-PACK) |
| `RISK-xxx` | `SL-xx`, `TP-xx` + **`RISK-001…013`** (V1.1, DEC-PACK, DEC-AGENT-001) |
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

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| SWG-01 | Một thuật toán nhất quán cho backtest/paper/live | LOCKED | Prompt #00 | Swing | – | – | NOT IMPLEMENTED (cơ sở: SWING-015, SWING-018; cơ sở: SWING-021, SWING-022) |
| SWG-02 | Không dùng dữ liệu tương lai | LOCKED | Prompt #00 | Swing (+ mọi tầng) | – | – | NOT IMPLEMENTED (cơ sở: SWING-018) |
| SWG-03 | Swing tạm thời ≠ đã xác nhận | LOCKED | Prompt #00 | Swing | – | – | NOT IMPLEMENTED (cơ sở: SWING-008, SWING-012) |
| SWG-04 | Không repaint swing đã xác nhận | LOCKED | Prompt #00 | Swing | – | – | NOT IMPLEMENTED (cơ sở: SWING-008) |
| SWG-05 | Thuật toán, tham số, equal H/L, ATR, thời điểm xác nhận | SUPERSEDED by SWING-001…014 | DEC-SWING-001 | Swing | – | – | N/A |

### 1.2a. SWING – Swing V1.0 (DEC-SWING-001)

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
| SWING-009 | Lưu giá thực; `epsilon = max(2 * tick_size, 0.02 * ATR)` chỉ để phân loại; equal không tự thành HH/LL | LOCKED | DEC-SWING-001 | Swing (lưu giá), Dow (phân loại) | – | `test_swing_009_equal_high_not_labelled_hh` (8) | NOT IMPLEMENTED (cần `tick_size` – Context 02; cơ sở: SWING-019) |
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
| SWING-023 | Gap unclassified: không nến giả/không reset; lịch sử chấp nhận + ghi report; ứng viên cắt gap > `max_unexpected_gap_hours` bị hủy; live fail closed | LOCKED (delegation) | DEC-AGENT-001 | Swing, Market Data, Entry, Runtime | `market_data/validation.py` (gap theo khoảng, `stale_data`), `atr.py` (prevClose nến thực) | `test_market_data_validation.py::test_stale_data_while_market_open_fails_closed`, `test_missing_h1_bar_in_session_is_unclassified_warning`, `test_market_data_atr.py::test_true_range_uses_previous_real_bar_across_gap_swing_023` | PARTIAL EVIDENCE – phía dữ liệu xong (diễn giải live: D-012/Q-095); hủy ứng viên thuộc Context 06 |

*(Ghi chú gốc)* Chi tiết còn mở, không có trong bảng rule vì **không phải luật**: SWING-OPEN-01…05. *Cập nhật: SWING-OPEN-01…05 đã giải quyết bởi DEC-SWING-002 (SWING-015…020); còn SWING-OPEN-06, SWING-OPEN-07.* ([OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) mục B.1).

### 1.3. DOW – Dow Theory V1

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| DOW-01 | Dùng HH/HL/LH/LL | LOCKED | Prompt #00 | Dow | – | – | NOT IMPLEMENTED (cơ sở: DOW-11, SWING-013) |
| DOW-02 | Protected HL; chỉ đóng cửa dưới mới vi phạm; râu không tính | LOCKED | Prompt #00 | Dow | – | – | NOT IMPLEMENTED (cơ sở: DOW-12, DOW-17) |
| DOW-03 | Protected LH (đỉnh xác nhận dẫn tới LL mới); đóng cửa trên *có thể* xác nhận UP; râu không đủ | LOCKED | Prompt #00 | Dow | – | – | NOT IMPLEMENTED (cơ sở: DOW-13, DOW-14) |
| DOW-04 | Secondary reaction 1/3–2/3 tham khảo, không bắt buộc tối thiểu; không đóng cửa phá Protected HL | LOCKED | Prompt #00 | Dow, Entry | – | – | NOT IMPLEMENTED (cơ sở: DOW-19, ENTRY-001) |
| DOW-05 | Vi phạm Protected HL ≠ DOWN | LOCKED | Prompt #00 | Dow | – | – | NOT IMPLEMENTED (cơ sở: DOW-15, DOW-21 – trạng thái TRANSITION) |
| DOW-06 | Không tự thêm ATR / số nến xác nhận / điều kiện đảo chiều | LOCKED | Prompt #00 | Dow | – | – | NOT IMPLEMENTED (cần review code + test config không có khóa lạ) |
| DOW-07 | Chọn/cập nhật Protected HL; "LH không nhỏ" | SUPERSEDED by DOW-12, DOW-13 | Q-020, Q-021, DEC-PACK | Dow | – | – | N/A |
| DOW-08 | Xác nhận DOWN; trạng thái sau vi phạm | SUPERSEDED by DOW-15, DOW-21 | Q-022, DEC-PACK | Dow | – | – | N/A |
| DOW-09 | Trạng thái khởi đầu; đóng cửa bằng mốc; đủ một mình? | SUPERSEDED by DOW-14, DOW-16, DOW-17 | Q-023…Q-025, DEC-PACK | Dow | – | – | N/A |
| DOW-10 | Vai trò định lượng 1/3–2/3, Fibonacci | SUPERSEDED by DOW-19, ENTRY-001 | Q-026, DEC-PACK | Dow, Entry | – | – | N/A |

### 1.4. TL – Trendline

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TL-01 | Dựng từ swing hợp lệ đã xác nhận | LOCKED | Prompt #00 | Trendline | – | – | NOT IMPLEMENTED (cơ sở: TREND-001) |
| TL-02 | Dow quyết định xu hướng; trendline hỗ trợ | LOCKED | Prompt #00 | Trendline, Dow | – | – | NOT IMPLEMENTED (ràng buộc phụ thuộc – test import/hướng ghi) |
| TL-03 | Trendline không thay tín hiệu đảo chiều Dow | LOCKED | Prompt #00 | Trendline, Dow | – | – | NOT IMPLEMENTED |
| TL-04 | Chạm ≠ phá | LOCKED | Prompt #00 | Trendline | – | – | NOT IMPLEMENTED (cơ sở: TREND-002) |
| TL-05 | Phá cấu trúc Dow theo close + Protected, không theo trendline | LOCKED | Prompt #00 | Dow | – | – | NOT IMPLEMENTED |
| TL-06 | Không dùng swing tương lai vẽ lại trendline | LOCKED | Prompt #00 | Trendline | – | – | NOT IMPLEMENTED (cơ sở: TREND-006) |
| TL-07 | Neo, cập nhật, vô hiệu, chạm/phá, trục thời gian | SUPERSEDED by TREND-001…004 | Q-030…Q-032, DEC-PACK | Trendline | – | – | N/A |

### 1.5. ENT – Entry

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| ENT-01 | Entry là vùng giá | LOCKED | Prompt #00 | Entry | – | – | NOT IMPLEMENTED |
| ENT-02 | Chạm trendline chỉ là một cách | LOCKED | Prompt #00 | Entry | – | – | NOT IMPLEMENTED |
| ENT-03 | Vùng điều chỉnh tạo Entry dù chưa chạm trendline | LOCKED | Prompt #00 | Entry | – | – | NOT IMPLEMENTED (cơ sở: ENTRY-001) |
| ENT-04 | Ba nguồn: trendline, correction zone, S/R/HL hợp lệ | LOCKED (danh sách) | Prompt #00, Prompt #01 (tên nguồn) | Entry | – | – | NOT IMPLEMENTED (cơ sở: ENTRY-001, ENTRY-002, ENTRY-008) |
| ENT-05 | Không bắt buộc mọi điều kiện đồng thời | LOCKED | Prompt #00 | Entry | – | – | NOT IMPLEMENTED |
| ENT-06 | Nhất quán với trạng thái Dow | LOCKED | Prompt #00 | Entry, Signal | – | – | NOT IMPLEMENTED (cơ sở: ENTRY-006) |
| ENT-07 | Nến xác nhận – chưa chốt, không bắt buộc | SUPERSEDED by ENTRY-007 | Q-044, DEC-PACK | Entry | – | – | N/A |
| ENT-08 | Không phát tín hiệu khi tính hợp lệ chưa xác định | LOCKED | Prompt #00 | Entry, Signal | – | – | NOT IMPLEMENTED (cơ sở: ENTRY-005, RISK-008) |
| ENT-09 | Tiêu chí setup hợp lệ, thời hạn, ngược xu hướng | SUPERSEDED by ENTRY-005, ENTRY-006 | Q-045, Q-046, DEC-PACK | Entry | – | – | N/A |

### 1.6. SL – Stop Loss

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| SL-01 | BUY: SL dưới HL gần nhất đã xác nhận | SUPERSEDED by RISK-001 | Prompt #00, DEC-PACK | Risk | – | – | N/A |
| SL-02 | SELL: đối xứng | SUPERSEDED by RISK-001, RISK-002 | Prompt #00, DEC-PACK | Risk | – | – | N/A |
| SL-03 | Có thể cần buffer | SUPERSEDED by RISK-001 | Prompt #00, DEC-PACK | Risk | – | – | N/A |
| SL-04 | Protected HL và HL đặt SL có thể khác nhau | LOCKED | Prompt #00 | Risk, Data contracts | [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §4, §8 (thiết kế) | – | NOT IMPLEMENTED (đã phản ánh trong hợp đồng dữ liệu) |
| SL-05 | Chọn swing SL, buffer, ngoại lệ | SUPERSEDED by RISK-001, RISK-002, RISK-008 | Q-050, Q-051, DEC-PACK | Risk | – | – | N/A |

### 1.7. TP – Take Profit / R:R

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TP-01 | R:R mặc định 1:2 | LOCKED | Prompt #00 | Risk | – | – | NOT IMPLEMENTED (cơ sở: RISK-003, RISK-004) |
| TP-02 | TP xa hơn khi cấu trúc/cản cho phép | LOCKED | Prompt #00 | Risk | – | – | NOT IMPLEMENTED (cơ sở: RISK-006, RISK-012) |
| TP-03 | Xét S/R lịch sử khi đặt TP | LOCKED | Prompt #00 | Risk | – | – | NOT IMPLEMENTED (cơ sở: RISK-009, RISK-011) |
| TP-04 | Đánh giá giá bất lợi nhất trong vùng | LOCKED | Prompt #00 | Risk | – | – | NOT IMPLEMENTED |
| TP-05 | R từ giá nào, cản < 2R, buffer, spread, slippage, bỏ lệnh | SUPERSEDED by RISK-003…008, RISK-010 | Q-060, Q-061, Q-063, Q-064, DEC-PACK | Risk | – | – | N/A |
| TP-06 | Không tối ưu TP/SL để làm đẹp backtest | LOCKED | Prompt #00 | Backtest | – | – | N/A (quy trình) |

### 1.8. TG – Telegram

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TG-01 | Chỉ thông báo, không đặt lệnh | LOCKED | D-001 | Telegram | – | – | NOT IMPLEMENTED |
| TG-02 | Tin có symbol, chiều, xu hướng, Entry khoảng, SL, TP | LOCKED | Prompt #00, Prompt #01 | Telegram | – | – | NOT IMPLEMENTED |
| TG-03 | Tin không có lý do, trạng thái chờ, timeframe | LOCKED | Prompt #00, Prompt #01 | Telegram | – | – | NOT IMPLEMENTED |
| TG-04 | Dữ liệu bổ sung ở storage/log/giao diện nội bộ | LOCKED | Prompt #00 | Signal, Telegram | – | – | BLOCKED (Q-004) |
| TG-05 | Chống gửi trùng, vòng đời tín hiệu | LOCKED | Prompt #00 | Signal | – | – | BLOCKED (Q-004, Q-071 một phần) |
| TG-06 | Không gửi lệnh tới broker | LOCKED | D-001 | Toàn repo | như GEN-04 | như GEN-04 | PARTIAL EVIDENCE |
| TG-07 | Cập nhật sau phát, định dạng số, nhãn SELL | UNRESOLVED (thu hẹp: chỉ còn định dạng số – Q-072) | Q-070, Q-072, DEC-PACK | Telegram | – | – | N/A |

### 1.9. V1.1 – DOW-11…22 (DEC-PACK)

Chưa có code; test là **test dự kiến** (chưa viết, chưa chạy). Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test dự kiến | Tuân thủ |
|---|---|---|---|---|---|---|---|
| DOW-11 | So nhãn với pivot Structural cùng loại liền trước; equal → EH/EL | LOCKED | DEC-PACK | Dow | – | `test_dow_11_labels_vs_previous_same_type_structural` | NOT IMPLEMENTED |
| DOW-12 | Protected HL = HL Structural ngay trước HH xác nhận gần nhất; cập nhật sau HH | LOCKED | DEC-PACK | Dow | – | `test_dow_12_protected_hl_promoted_after_hh_confirmation` | NOT IMPLEMENTED |
| DOW-13 | Protected LH = LH Structural ngay trước LL xác nhận gần nhất; cập nhật sau LL | LOCKED | DEC-PACK | Dow | – | `test_dow_13_protected_lh_promoted_after_ll_confirmation` | NOT IMPLEMENTED |
| DOW-14 | Close > PLH (strict) → TRANSITION; UP sau HH+HL mới; râu không đủ | LOCKED | DEC-PACK | Dow | – | `test_dow_14_close_above_plh_enters_transition_not_up` | NOT IMPLEMENTED |
| DOW-15 | Close < PHL (strict) → TRANSITION; DOWN sau LL+LH mới | LOCKED | DEC-PACK | Dow | – | `test_dow_15_close_below_phl_enters_transition_not_down` | NOT IMPLEMENTED |
| DOW-16 | Khởi đầu UNDETERMINED tới khi có cặp + mốc Protected; không tín hiệu | LOCKED | DEC-PACK | Dow | – | `test_dow_16_initial_state_undetermined` | NOT IMPLEMENTED |
| DOW-17 | Bằng đúng mốc không phải phá; so strict theo độ chính xác chuẩn hóa | LOCKED | DEC-PACK | Dow | – | `test_dow_17_close_equal_to_protected_is_not_break` | NOT IMPLEMENTED |
| DOW-18 | Cấu trúc dùng Close nến broker; BUY Ask / SELL Bid | LOCKED | DEC-PACK | Dow, Risk, Backtest | – | `test_dow_18_structure_uses_candle_close` | NOT IMPLEMENTED |
| DOW-19 | 1/3–2/3 chỉ tham khảo, không là điều kiện hiệu lực xu hướng | LOCKED | DEC-PACK | Dow | – | `test_dow_19_shallow_pullback_keeps_trend` | NOT IMPLEMENTED |
| DOW-20 | Lưu `analysis_start_utc` + metadata; không reseed; thiếu → UNDETERMINED | LOCKED | DEC-PACK | Dow, Runtime, Backtest | `market_data/manifest.py` (mô hình, lưu/đọc, không ghi đè) | `test_market_data_config.py::test_manifest_roundtrip_and_no_silent_reseed` | PARTIAL EVIDENCE – chọn mốc + replay/UNDETERMINED thuộc Context 03/04 |
| DOW-21 | FSM UNDETERMINED/UP/DOWN/TRANSITION; xử lý theo thời điểm xác nhận | LOCKED | DEC-PACK | Dow | – | `test_dow_21_events_ordered_by_confirmation_time` | NOT IMPLEMENTED |
| DOW-22 | Chỉ Dow quyết định hướng; trendline không đổi trạng thái Dow | LOCKED | DEC-PACK | Dow, Trendline | – | `test_dow_22_trendline_break_does_not_change_state` | NOT IMPLEMENTED |

### 1.10. V1.1 – TREND-001…006 (DEC-PACK)

Chưa có code; test là **test dự kiến** (chưa viết, chưa chạy). Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test dự kiến | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TREND-001 | Dựng L1→H1→L2 (L2>L1, nến đóng phá H1) / đối xứng; neo Structural | LOCKED | DEC-PACK | Trendline | – | `test_trend_001_bull_line_requires_close_break_of_h1` | NOT IMPLEMENTED (làm rõ: TREND-007) |
| TREND-002 | Chạm = râu/giá live vào dải dung sai, nến đóng đúng phía; phá = nến đóng vượt epsilon | LOCKED | DEC-PACK | Trendline | – | `test_trend_002_wick_breach_is_not_break` | NOT IMPLEMENTED |
| TREND-003 | Nội suy theo chỉ số nến thực, không nến cuối tuần giả | LOCKED | DEC-PACK | Trendline | – | `test_trend_003_interpolation_uses_bar_index` | NOT IMPLEMENTED |
| TREND-004 | Một đường hoạt động mỗi symbol/tf/chiều; có phiên bản; vô hiệu khi Dow đổi hướng | LOCKED | DEC-PACK | Trendline | – | `test_trend_004_single_active_line_versioned` | NOT IMPLEMENTED |
| TREND-005 | Bộ lọc: BUY cần Close H1 trên đường tăng hoạt động; không đường → không tín hiệu | LOCKED | DEC-PACK | Entry, Signal | – | `test_trend_005_no_active_line_no_signal` | NOT IMPLEMENTED (làm rõ: TREND-007) |
| TREND-006 | Đường chỉ có sau khi neo + điều kiện phá xác nhận; không phát tín hiệu hồi tố | LOCKED | DEC-PACK | Trendline, Signal | – | `test_trend_006_no_retroactive_signals` | NOT IMPLEMENTED |
| TREND-007 | Close > H1 / Close < L1 strict; TREND-001/005 là quyết định V1.1; bộ lọc không phải nguồn Entry | LOCKED (delegation) | DEC-AGENT-001 | Trendline | – | `test_trend_007_wick_above_h1_does_not_activate_line` | NOT IMPLEMENTED |

### 1.11. V1.1 – ENTRY-001…008 (DEC-PACK)

Chưa có code; test là **test dự kiến** (chưa viết, chưa chạy). Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test dự kiến | Tuân thủ |
|---|---|---|---|---|---|---|---|
| ENTRY-001 | Hành lang 1/3–2/3 của impulse Structural gần nhất + 3 vùng con 1/3, 1/2, 2/3 | LOCKED | DEC-PACK | Entry | – | `test_entry_001_correction_subzones_centered` | NOT IMPLEMENTED |
| ENTRY-002 | Nguồn thứ ba: retest HL/LH Structural đã xác nhận | LOCKED | DEC-PACK | Entry | – | `test_entry_002_hl_retest_source` | NOT IMPLEMENTED |
| ENTRY-003 | `h=max(0.10*ATR14, 2*spread, 2*tick_size)` đóng băng; vùng trendline chiếu tới nến hiện tại rồi đóng băng khi cảnh báo | LOCKED | DEC-PACK | Entry | – | `test_entry_003_half_width_frozen_at_creation` | NOT IMPLEMENTED (cơ sở: RISK-013; live alert cần parity – SWING-017) |
| ENTRY-004 | Vùng chồng lấn cùng chân cấu trúc → giao (không hợp); thứ tự nguồn xác định | LOCKED | DEC-PACK | Entry | – | `test_entry_004_overlap_uses_intersection` | NOT IMPLEMENTED |
| ENTRY-005 | Hủy ứng viên (lệch H1/H4, phá Protected, mất trendline, đổi chân, chạm SL/TP trước, 12 nến H1); không tin hủy | LOCKED | DEC-PACK | Entry, Signal | – | `test_entry_005_expires_after_12_closed_h1_bars` | NOT IMPLEMENTED |
| ENTRY-006 | H4 lọc hướng, H1 thực thi; không cảnh báo khi UNDETERMINED/TRANSITION/ngược xu hướng | LOCKED | DEC-PACK | Entry, Signal | – | `test_entry_006_requires_h4_and_h1_alignment` | NOT IMPLEMENTED |
| ENTRY-007 | Cảnh báo ở lần chạm giá live đầu tiên; không nến xác nhận; setup từ nến H1/H4 đã đóng | LOCKED | DEC-PACK | Signal, Runtime | – | `test_entry_007_alert_on_first_quote_touch` | BLOCKED (Q-074 một phần) |
| ENTRY-008 | 3 nguồn; `entry_low <= entry_high`; BUY dải Ask, SELL dải Bid; snapshot đầy đủ | LOCKED | DEC-PACK | Entry, Data contracts | – | `test_entry_008_buy_band_is_ask_band` | NOT IMPLEMENTED |

### 1.12. V1.1 – RISK-001…010 (DEC-PACK)

Chưa có code; test là **test dự kiến** (chưa viết, chưa chạy). Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test dự kiến | Tuân thủ |
|---|---|---|---|---|---|---|---|
| RISK-001 | SL dưới HL Structural gần nhất dưới `entry_low` (dự phòng Protected HL; không có → loại) + buffer | LOCKED | DEC-PACK | Risk | – | `test_risk_001_sl_under_nearest_structural_hl` | NOT IMPLEMENTED (cơ sở: RISK-013; live alert cần parity – SWING-017) |
| RISK-002 | SELL đối xứng, khác phía giá | LOCKED | DEC-PACK | Risk | – | `test_risk_002_sell_symmetric` | NOT IMPLEMENTED |
| RISK-003 | R từ giá bất lợi nhất + slippage + phí; không dùng giữa vùng | LOCKED | DEC-PACK | Risk | – | `test_risk_003_r_from_worst_entry` | NOT IMPLEMENTED |
| RISK-004 | R:R net ≥ 2.0, không đạt → loại | LOCKED | DEC-PACK | Risk | – | `test_risk_004_reject_below_two_r_net` | NOT IMPLEMENTED |
| RISK-005 | Cản "meaningful" trước 2R net → loại | LOCKED | DEC-PACK | Risk | – | `test_risk_005_obstacle_before_2r_rejects` | NOT IMPLEMENTED (làm rõ: RISK-011/RISK-012) |
| RISK-006 | TP mặc định 2R; mở rộng ≤ 4R có điều kiện; không vượt cản gần hơn | LOCKED | DEC-PACK | Risk | – | `test_risk_006_extension_never_beyond_obstacle` | NOT IMPLEMENTED (làm rõ: RISK-011/RISK-012) |
| RISK-007 | Bid/Ask, spread thật; slippage 1 tick/phía; thiếu phí → đánh dấu chi phí chưa đủ | LOCKED | DEC-PACK | Risk | – | `test_risk_007_missing_fee_marks_cost_incomplete` | NOT IMPLEMENTED |
| RISK-008 | Quy tắc loại (dữ liệu lỗi/cũ, SL sai phía, SL > 4 ATR, spread > 0.15 ATR, cản trước 2R, hết hạn, trùng) | LOCKED | DEC-PACK | Risk, Signal | – | `test_risk_008_reject_stop_beyond_4_atr` | NOT IMPLEMENTED (cơ sở: RISK-013; live alert cần parity – SWING-017) |
| RISK-009 | S/R = pivot Structural xác nhận trong 300 nến H1 đã đóng; không pivot tương lai | LOCKED | DEC-PACK | S/R Levels | – | `test_risk_009_levels_from_last_300_h1_bars` | NOT IMPLEMENTED |
| RISK-010 | Mô hình phía giá/slippage/phí rõ ràng; backtest đổi Ask/Bid; làm tròn thận trọng theo `trade_tick_size` | LOCKED | DEC-PACK | Risk, Backtest, Market Data | – | `test_risk_010_rounding_to_trade_tick_size` | NOT IMPLEMENTED (cần `trade_tick_size` – Context 02) |
| RISK-011 | Cản meaningful = mọi pivot Structural (RISK-009) giữa worst_entry và TP_2R (gồm đúng TP_2R); không tính MINOR | LOCKED (delegation) | DEC-AGENT-001 | Risk, Levels | – | `test_risk_011_level_at_tp2r_counts_as_obstacle`, `test_risk_011_minor_pivot_ignored` | NOT IMPLEMENTED |
| RISK-012 | Mở rộng TP: L đầu tiên > TP_2R; TP_ext = L ∓ 0.10 ATR; ≥ 2.5R net → TP_ext (≤ 4R) else 2R | LOCKED (delegation) | DEC-AGENT-001 | Risk | – | `test_risk_012_extension_capped_at_4r`, `test_risk_012_no_level_uses_2r` | NOT IMPLEMENTED |
| RISK-013 | ATR14 Entry/Risk = SWING-016 trên H1, đóng băng lúc tạo setup; spread live lúc chạm | LOCKED (delegation) | DEC-AGENT-001 | Entry, Risk | – | `test_risk_013_atr_frozen_at_setup_creation` | NOT IMPLEMENTED |

### 1.13. V1.1 – TG-08, TG-09 (DEC-PACK)

Chưa có code; test là **test dự kiến** (chưa viết, chưa chạy). Văn bản đầy đủ: [STRATEGY_RULES.md](STRATEGY_RULES.md).

| ID | Tóm tắt | Trạng thái | Nguồn | Module | File | Test dự kiến | Tuân thủ |
|---|---|---|---|---|---|---|---|
| TG-08 | Chỉ H1 phát cảnh báo; H4 là bộ lọc hướng | LOCKED | DEC-PACK | Signal | – | `test_tg_08_only_h1_emits_alerts` | NOT IMPLEMENTED |
| TG-09 | Một cảnh báo cho mỗi setup identity ổn định; storage có thể lưu status/source/timeframe | LOCKED | DEC-PACK | Signal, Store | – | `test_tg_09_one_alert_per_setup_identity` | BLOCKED (Q-004, Q-071 một phần) |

## 2. Quy tắc kỹ thuật (ENGINEERING_RULES) liên quan trực tiếp tới tín hiệu

| ID | Tóm tắt | Module | Bằng chứng hiện có | Tuân thủ |
|---|---|---|---|---|
| ENG-04 | Import lazy dependency nặng | Mọi tầng | `test_core_module_imports`, `test_torch_free_modules_import_without_torch` | VERIFIED cho code hiện có; module mới phải được thêm vào test |
| ENG-11 | Dataclass bất biến / DataFrame có schema giữa tầng | Mọi tầng | [DATA_CONTRACTS.md](DATA_CONTRACTS.md) (thiết kế) | NOT IMPLEMENTED |
| ENG-12 | Logic thuần, I/O ở rìa | Swing…Signal | – | NOT IMPLEMENTED |
| ENG-13 | Phụ thuộc một chiều; Telegram không tính chiến lược | Mọi tầng | – | NOT IMPLEMENTED (đề xuất test import-graph) |
| ENG-14, ENG-15 | Tham số trong YAML, kiểm tra khi load; UNRESOLVED không có mặc định | Config | `config.load_yaml` không kiểm schema | NOT IMPLEMENTED |
| ENG-16 | Rule ID trong docstring | Mọi tầng | – | NOT IMPLEMENTED |
| ENG-20…ENG-24 | UTC, giờ mở nến, nến đã đóng, không ffill, kiểm tra dữ liệu | Market Data | `market_data/` + `test_market_data_validation.py`, `test_market_data_timeframes.py`, `test_market_data_service.py` (cùng các test H1 cũ) | VERIFIED cho **H1 và H4** (Prompt #03, dữ liệu mock); terminal thật: UNVERIFIED |
| ENG-25 | Quyết định nguồn H4 trước khi dùng | Market Data | H4 trực tiếp từ broker; lưới giờ server: `quality.misaligned_to_bar_grid`, `cleaning.row_violations(clock)`; `test_cleaning_checks_h4_grid_in_server_time`, `test_h4_on_utc_grid_is_off_the_broker_grid` | VERIFIED (Prompt #03, mock); thu thập H4 thật: UNVERIFIED |
| ENG-26 | Cửa sổ đếm theo số nến | Swing, Trendline | Áp dụng ở `features/` (ML) | NOT IMPLEMENTED cho bot |
| ENG-30…ENG-32 | `confirmed_at`, test cắt dữ liệu, bất biến | Swing…Signal | [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §0, §10 (thiết kế); kinh nghiệm `test_dl_leakage.py`, `test_wf_leakage.py` (ML) | NOT IMPLEMENTED cho bot |
| ENG-33 | Backtest dùng đúng code live | Backtest | – | NOT IMPLEMENTED |
| ENG-34 | Không chọn tham số trên OOS | Backtest | Cơ chế `--retrain-after-test`, manifest khóa hash (ML) | N/A cho bot tới Context 10 |
| ENG-40, ENG-41 | Bí mật trong `.env`; không log bí mật | Telegram, Market Data | `test_env_example_contains_no_values_for_secrets` (MT5) | PARTIAL EVIDENCE |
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
