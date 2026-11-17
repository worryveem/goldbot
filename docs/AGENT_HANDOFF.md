# AGENT HANDOFF

Trạng thái bàn giao giữa các context. Mỗi context **thêm** một mục mới lên đầu mục "Nhật ký" và
cập nhật mục "Trạng thái hiện tại". Không xóa nhật ký cũ.

## Trạng thái hiện tại

- **Current Context:** 02 – Market Data Engine · **Completed Prompt:** #03 (triển khai, 2026-11-17). Trạng thái ROADMAP: IN PROGRESS – chờ **Prompt #04** (kiểm thử, sửa lỗi, bàn giao) và chủ dự án nghiệm thu.
- **Next Prompt:** #04 (Context 02 B). **Không** chuyển sang Context 03 trước khi #04 xong.
- Code: package `src/gold_forecast/market_data/` (MT5 read-only, nến H1/H4 đã đóng, kiểm tra chất lượng, ATR SWING-016, quote, replay, manifest) + sửa lưới H4 trong `data/`. Chưa có Swing/Dow/Trendline/Entry/Risk/Signal/Telegram.
- Test (2026-11-17, Prompt #03): `pytest` 665 passed, 6 skipped (`mt5_live`); `ruff check .` sạch; `ruff format --check .` 184 files OK. `.venv` Python 3.13.7; Python 3.11 không có trên máy (Q-096). Chi tiết: [TEST_REPORT.md](TEST_REPORT.md).
- Git: chủ dự án đã commit Stage 7 (`b8f3ae3`) và tài liệu Prompt #00–#02 (`600765a`). Thay đổi của Prompt #03 **chưa commit** (Agent không tự commit).

### Quy tắc đã khóa ([STRATEGY_RULES.md](STRATEGY_RULES.md))

| Nhóm | Rule | Nguồn |
|---|---|---|
| Chung / signal-only | GEN-01…05, ARCH-001…008 | D-001…D-003, DEC-ARCH-002 |
| Swing | SWG-01…04, SWING-001…020, SWING-021…023 (delegation) | DEC-SWING-001, DEC-SWING-002, DEC-AGENT-001 |
| Dow | DOW-01…06, DOW-11…22 | Prompt #00, DEC-PACK |
| Trendline | TL-01…06, TREND-001…006, TREND-007 (delegation) | Prompt #00, DEC-PACK, DEC-AGENT-001 |
| Entry | ENT-01…06, ENT-08, ENTRY-001…008 | Prompt #00, DEC-PACK |
| SL/TP/Risk | SL-04, TP-01…04, TP-06, RISK-001…010, RISK-011…013 (delegation) | Prompt #00, DEC-PACK, DEC-AGENT-001 |
| Telegram | TG-01…06, TG-08, TG-09 | D-001, DEC-PACK |
| Kỹ thuật | ENG-01…57 (ENG-53…57 LOCKED theo DEC-ARCH-002) | ENGINEERING_RULES |

VERIFIED sau Prompt #03 ([RULE_TRACEABILITY.md](RULE_TRACEABILITY.md) mục 4.1): GEN-04, ARCH-001, ARCH-003, ARCH-004, SWING-016 (công thức), ENG-20…25, ENG-50, ENG-51, ENG-53, ENG-54. PARTIAL: SWING-017, SWING-020, SWING-023, DOW-20. Giá trị số V1.1 là mặc định, chưa được chứng minh tối ưu (STRATEGY_RULES 7.1).

### Câu hỏi còn mở ([OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) mục J, J.1, L)

- **Mới (Prompt #03):** Q-095 – xác nhận diễn giải D-012 (SWING-023 "dữ liệu không cập nhật" khi live; ATR đặt ở Market Data; gap theo khoảng). Q-096 – Python 3.11 không có trên máy (ENG-01).
- Signal (Context 08): Q-004, Q-070, Q-071, Q-074 (gồm `quote.max_age_seconds`, hiện `null` → quote không bao giờ VALID), Q-075.
- Telegram (Context 09): Q-072, Q-073, Q-077. Backtest (Context 10): Q-080. Paper run (Context 11): Q-005, Q-081.
- Quản trị: Q-001, Q-003, Q-006; Q-007 có thể đóng (Stage 7 đã commit `b8f3ae3`) – chờ chủ dự án xác nhận.
- Decision PROPOSED: D-007…D-011, **D-012** (thiết kế Market Data).
- **Cổng live:** ATR PARITY UNVERIFIED → live alert tắt cho tới khi chạy kiểm thử SWING-017.

### Module bị chặn

| Module | Trạng thái |
|---|---|
| Market Data (02) | IMPLEMENTED (#03); chờ #04 + xác nhận Q-095; terminal thật UNVERIFIED |
| Swing (03), Dow (04), Trendline (05), Entry (06), Risk (07) | Rule đủ để code và test offline; live alert cần parity ATR |
| Signal (08), Telegram (09), Backtest (10) | BLOCKED bởi các câu hỏi liệt kê ở trên |

### Test chưa thể thực hiện

- 6 test `mt5_live` (cần terminal MT5 thật): `tests/integration/test_mt5_live.py`, `tests/integration/test_market_data_live.py`.
- Parity ATR với MT5 (SWING-017): chưa có dữ liệu `iATR` xuất bằng script MQL5 chỉ đọc.
- Thu thập H4 trực tiếp, quote live, `symbol_info` thật, `scripts/10_market_data.py` với terminal: UNVERIFIED.
- Python 3.11 (Q-096).

## Chỉ dẫn cho Context 02 – Prompt #04 (kiểm thử, sửa lỗi, bàn giao)

1. Đọc theo [AGENTS.md](../AGENTS.md) mục 1, rồi [market_data.md](market_data.md), D-012 trong [DECISIONS.md](DECISIONS.md), mục 4.1 của [RULE_TRACEABILITY.md](RULE_TRACEABILITY.md), mục Prompt #03 của [TEST_REPORT.md](TEST_REPORT.md).
2. Hỏi chủ dự án: Q-095 (diễn giải D-012), Q-096 (Python 3.11), Q-007 (đóng?), `quote.max_age_seconds` (thuộc Q-074 – không tự chọn số).
3. Nếu có terminal MT5: `python scripts/10_market_data.py` (không ghi file), `pytest --run-mt5 tests/integration`, rồi `python scripts/10_market_data.py --sync` để có `data/raw/xauusd_h4.*`; ghi kết quả thật vào TEST_REPORT (hiện UNVERIFIED). Không có terminal → giữ UNVERIFIED.
4. Rà lại code `market_data/` (review), bổ sung test biên nếu thiếu: tuần lệch DST Mỹ/EU, nến thứ Sáu đóng sớm, đổi lịch nghỉ broker tháng 4/2026 trên dữ liệu thật, khôi phục sau mất kết nối giữa chừng `sync_history`.
5. Tùy chọn nếu chủ dự án yêu cầu: script MQL5 chỉ đọc xuất `iATR` dưới `tools/mql5/` (ENG-54, Q-091) để chuẩn bị parity SWING-017 – test tĩnh đã sẵn sàng quét thư mục này.
6. **Không** làm: Swing/Dow/Trendline/Entry/Risk/Signal/Telegram; không chọn ngưỡng UNRESOLVED; không gọi hàm lệnh MT5; không coi giờ server là UTC.
7. Kết thúc: `pytest`, `ruff check .`, `ruff format --check .`; cập nhật TEST_REPORT, ROADMAP (Context 02 DONE chỉ khi đã xác minh + chủ dự án nghiệm thu), RULE_TRACEABILITY, file này.

**Interface cho Context 03 (Swing)**: nhận `CandleSeries` (nến đã đóng, UTC, đã kiểm tra) từ `MarketDataService.get_latest_closed_candles` / `get_historical_candles` hoặc `ReplayMarketDataSource`; ATR bằng `market_data.atr.calculate_atr` (SMA-14, NaN trong warm-up, `is_usable_atr` cho SWING-020); `tick_size` từ `get_symbol_info().trade_tick_size` (SWING-009/019); mốc khởi tạo qua `market_data.manifest` (`save_manifest` không ghi đè – DOW-20).

## Nhật ký

### 2026-11-17 – Context 02, Prompt #03 – Market Data Engine

**Đã làm**
- Đọc tài liệu bắt buộc theo AGENTS.md; đối chiếu Prompt #03 với rule LOCKED. Mâu thuẫn ghi nhận: Prompt #03 đề xuất ATR Wilder "nếu đặc tả chưa chọn phương pháp khác" – đặc tả đã chọn SMA của 14 TR (SWING-016 LOCKED) → dùng SMA, Wilder bị từ chối. AGENT_HANDOFF cũ xếp ATR vào Context 03, Prompt #03 yêu cầu ATR ở Market Data → đặt ở `market_data/atr.py` (D-012, Q-095).
- Package `src/gold_forecast/market_data/`: `models` (Timeframe, Candle, CandleSeries, SymbolSpecification, MarketQuote, RawTick, CandleValidationResult), `timeframes` (nến đã đóng, lưới giờ server, đồng bộ H1/H4), `validation` (mã lỗi, gap theo khoảng, dữ liệu cũ SWING-023, quote), `atr` (SWING-016), `adapters` (`MarketDataSource`, `MT5MarketDataSource`, `ReplayMarketDataSource`), `service` (`MarketDataService`, retry có giới hạn, `sync_history`), `settings`, `manifest` (DOW-20).
- Sửa `data/`: `mt5_client` (`MT5ConnectionLostError` theo mã IPC, `symbol_properties`, `latest_tick`, `fetch_latest_rates` = `copy_rates_from_pos`, `is_alive`, `BrokerClock.utc_index_to_server` / `server_epoch_to_utc`; `resolve_symbol` không báo nhầm "không có symbol" khi mất kết nối), `quality` (`misaligned_to_bar_grid`, `validate_ohlcv(grid_clock=)`), `cleaning` (lưới theo giờ server, `CleaningSettings.broker_clock`, H4 không có clock → lỗi rõ ràng), `collect` (truyền clock cho kiểm tra lưới), `config` (`load_market_data_config`).
- `configs/market_data.yaml`; `scripts/10_market_data.py`; `docs/market_data.md`.
- Test: 6 file mới + `tests/md_fixtures.py` + integration `mt5_live`; mở rộng `FakeMT5` (spec, tick, `copy_rates_from_pos`, theo timeframe, mất kết nối); test tĩnh toàn repo `tests/test_trading_safety.py`.
- Tài liệu: DECISIONS (D-012), OPEN_QUESTIONS (Q-095, Q-096), RULE_TRACEABILITY (4.1), TEST_REPORT, ROADMAP, file này, architecture.md, CLAUDE.md.

**Quyết định áp dụng**: SWING-016 (ATR), SWING-020/023 (phía dữ liệu), ENG-20…25, ENG-50/53/54, DEC-PACK §5 (H4 trực tiếp), Q-092 (tick qua BrokerClock), ENG-15 (`quote.max_age_seconds = null` → fail closed). Đề xuất mới: D-012 (PROPOSED).

**Vấn đề tồn tại**: chưa chạy với terminal thật; parity ATR chưa chạy; Python 3.11 không có (Q-096); không có timeout theo lệnh đọc MT5 (API đồng bộ); ngày lễ broker không có trong lịch → `STALE` khi live (an toàn nhưng có thể chặn tín hiệu cả ngày lễ).


### 2026-11-17 – Context 01, Prompt #02 – Finalize Strategy Specification & Context Handoff

**Đã làm**
- Đọc toàn bộ tài liệu bắt buộc; đối chiếu Prompt #02 (Swing V1.0, Dow V1.1, Trendline/Entry V1.1, Risk V1.1, signal-only) với STRATEGY_RULES. Mọi nội dung của Prompt #02 đều đã có rule LOCKED tương ứng, **không** phát hiện mâu thuẫn. Các chi tiết triển khai Swing (warm-up 250, ATR SMA, ngưỡng parity, state machine, thứ tự cùng nến, ATR pivot mới hơn, phục hồi dữ liệu) có bằng chứng phê duyệt là DEC-SWING-002, nên giữ LOCKED.
- Theo ủy quyền của chủ dự án (*"các câu hỏi còn lại bạn tự quyết định"*), ghi [DEC-AGENT-001](decisions/DEC-AGENT-001.md): Q-091, Q-092, Q-093, Q-094, SWING-OPEN-06, SWING-OPEN-07, Q-008, Q-090 → rule SWING-021…023, TREND-007, RISK-011…013 (LOCKED by delegation) và cập nhật ENG-01, ENG-10, ENG-20, ENG-25, ENG-54.
- Ghi chú giá trị mặc định V1.1 (chưa chứng minh tối ưu) vào STRATEGY_RULES 7.1.
- DATA_CONTRACTS: thêm `MarketQuote`, `SymbolSpecification`, `AnalysisManifest`; dòng signal-only, live = backtest; chuẩn hóa trạng thái. TECHNICAL_SPEC: cập nhật theo DEC-AGENT-001, phần còn chặn, config mẫu.
- OPEN_QUESTIONS: đóng 8 câu, viết lại bảng J và thêm J.1 (ảnh hưởng theo context); các câu không được ủy quyền giữ nguyên mở.
- RULE_TRACEABILITY, architecture.md (§6.2 đã chốt, §6.3, §6.8), AGENTS.md, ROADMAP (Context 01 COMPLETED, Context 02 READY), TEST_REPORT, CLAUDE.md, file này.
- Validation: xem TEST_REPORT mục Prompt #02.

### 2026-11-17 – Đồng bộ DEC-SWING-002 (SWING-OPEN-01…05) – chỉ tài liệu

**Đã làm**
- Lưu nguyên văn quyết định chủ dự án gửi thành [docs/decisions/DEC-SWING-002.md](decisions/DEC-SWING-002.md); thêm mục DEC-SWING-002 vào DECISIONS.
- STRATEGY_RULES mục 2.2: SWING-015…SWING-020 LOCKED (nguyên văn); cập nhật đoạn "Chưa chốt" của 2.1 (giữ đoạn gốc).
- OPEN_QUESTIONS: SWING-OPEN-02, 03, 04 RESOLVED; SWING-OPEN-01, 05 RESOLVED về quy tắc kèm phần dư → thêm SWING-OPEN-06, SWING-OPEN-07; Q-091 PARTIALLY RESOLVED; Q-092, Q-093, Q-094 giữ UNRESOLVED (nội dung khác quyết định); cập nhật bảng J và "Đã đóng".
- RULE_TRACEABILITY: SWING-015…020 (test dự kiến), cập nhật lý do BLOCKED của SWG/SWING/DOW-20/ENTRY-003/RISK-001/RISK-008, thống kê. TECHNICAL_SPEC: §1, §2.1, §5 (ATR SMA, parity, state machine, khởi tạo, equal, dữ liệu lỗi), §9, §13 config, §14, §15. ROADMAP, TEST_REPORT.
- Không sửa source code, config, test.

**Mâu thuẫn còn tồn tại**: Q-092 (thời gian MT5 – giữ `BrokerClock`), Q-093 (TREND-001/005), Q-094 (RISK-005/006) – không thuộc phạm vi DEC-SWING-002. Không phát hiện mâu thuẫn giữa DEC-SWING-002 và rule LOCKED. Ghi nhận: ngưỡng SWING-017 được chủ dự án viết là "đề xuất"; DEC-SWING-002 chỉ quy định ATR cho Swing – ATR14 trong ENTRY-003/RISK-001/RISK-008 dùng cùng chuẩn là diễn giải PROPOSED.

### 2026-11-17 – Đồng bộ DEC-PACK-DOW-TREND-RISK-2026-11-17 (Vòng 2–4) – chỉ tài liệu

**Đã làm**
- Lưu nguyên văn gói quyết định chủ dự án gửi thành [docs/decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md](decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md); thêm mục vào DECISIONS (kèm danh sách xung đột).
- STRATEGY_RULES: 3.1 DOW-11…22, 4.1 TREND-001…006, 5.1 ENTRY-001…008, 7.1 RISK-001…010, TG-08, TG-09 – LOCKED, văn bản giữ nguyên tiếng Anh. SUPERSEDED: GEN-06, DOW-07…10, TL-07, ENT-07, ENT-09, SL-01…03, SL-05, TP-05; TG-07 thu hẹp. Rule LOCKED cũ giữ nguyên văn.
- OPEN_QUESTIONS: đánh dấu 30 câu CLOSED, 10 câu đóng một phần (giữ nguyên văn câu gốc), SWING-OPEN-01 đóng một phần (DOW-20); thêm Q-092, Q-093, Q-094; viết lại bảng phân loại J; bảng "Đã đóng".
- RULE_TRACEABILITY: trạng thái rule cũ, bảng 1.9–1.13 (38 rule mới → module → test dự kiến), thống kê.
- TECHNICAL_SPEC: viết lại theo V1.1 (vòng chạy đa khung + Touch Monitor, FSM Dow, trendline, entry, risk, config mẫu với giá trị LOCKED, test, phần còn chặn). DATA_CONTRACTS: mục 3–9 theo V1.1 (TrendState 4 trạng thái, EH/EL, Trendline 3 neo + phiên bản, CorrectionZone 3 vùng con, EntryCandidate dải Ask/Bid + hết hạn, RiskPlan chi phí, TradeSignal tại lúc chạm). architecture.md: mục 6.8.
- ROADMAP, AGENTS.md (danh sách bản ghi quyết định), CLAUDE.md (dòng Status), TEST_REPORT.
- Không sửa source code, config, test.

**Xung đột / điểm cần xem** (chi tiết: DECISIONS mục DEC-PACK): Q-092 thời gian MT5 (không áp dụng câu "UTC", giữ ENG-20); Q-093 TREND-001/005; Q-094 RISK-005/006; tên nguồn `HL_LH_RETEST` thay `HL_SUPPORT_RETEST`; ENTRY-007 đòi hỏi theo dõi quote live (kiến trúc 6.8).

**Diễn giải của Agent (PROPOSED, ghi rõ trong TECHNICAL_SPEC)**: thứ tự xử lý pivot/Close cùng nến; dải dung sai chạm trendline = `h`; tâm vùng HL/LH retest = giá pivot; làm tròn "thận trọng"; kế hoạch Risk sơ bộ khi tạo + chốt khi chạm; giao vùng rỗng ≡ không chồng lấn.

### 2026-11-17 – Ghi nhận DEC-ARCH-002 – Signal-only architecture (chỉ tài liệu)

**Đã làm**
- Lưu nguyên văn quyết định chủ dự án gửi trong hội thoại thành [docs/decisions/DEC-ARCH-002.md](decisions/DEC-ARCH-002.md); thêm mục DEC-ARCH-002 vào DECISIONS.
- STRATEGY_RULES mục 1.1: ARCH-001…ARCH-008 LOCKED (củng cố GEN-04, TG-01, TG-06). ENGINEERING_RULES: ENG-53…ENG-57 LOCKED (nguyên tắc); chi tiết hiện thực do Agent viết (danh sách hàm cấm, đuôi file MQL, backtest không import client MT5) đánh dấu PROPOSED.
- architecture.md: §4 thêm ranh giới signal-only; mục mới §6.7 (sơ đồ một chiều MT5 → Python → Telegram, bảng được/không được phép).
- AGENTS.md mục 2: thêm chỉ thị cấm thực thi giao dịch, dừng và báo chủ dự án nếu yêu cầu đòi hỏi.
- Rà tài liệu: **không** tài liệu nào yêu cầu triển khai tự động đặt lệnh. Đã làm rõ: ROADMAP Context 02 (test ENG-53/54), 10 (backtest chỉ mô phỏng), 11 ("Deployment" = bot thông báo); Q-080 ("khớp lệnh" = mô phỏng), Q-081 ("vận hành" = bot thông báo); TECHNICAL_SPEC §1, §12.
- RULE_TRACEABILITY: mục 1.1a (ARCH-001…008), dòng ENG-53…57, thống kê.
- OPEN_QUESTIONS: thêm Q-091 (IMPORTANT).
- Không sửa source code, config, test.

**Phát hiện**
- Code hiện chỉ gọi hàm MT5 đọc (`initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`, `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range`); không có file MQL trong repo. Test quét toàn repo vẫn chưa có (Context 02).
- `README.md` (đang có thay đổi chưa commit của người dùng) vẫn ghi phạm vi nghiên cứu cũ "không tạo tín hiệu BUY/SELL" – không phải yêu cầu đặt lệnh, nhưng lỗi thời so với D-001; **không sửa** để tránh đè thay đổi của người dùng, chờ Q-001.
- Q-091: kiểm tra parity `iATR` (SWING-OPEN-02) cần giá trị từ MT5, mà gói Python không đọc được chỉ báo; script MQL5 *chỉ đọc* chưa được ARCH-003 nêu rõ → cần chủ dự án quyết định.

### 2026-11-17 – Đồng bộ quyết định Swing V1.0 (DEC-SWING-001) – chỉ tài liệu

**Đã làm**
- File quyết định `SWING_V1_DECISION.md` **không có trong workspace**; nội dung được chủ dự án đính kèm nguyên văn trong hội thoại và được lưu nguyên văn thành [docs/decisions/DEC-SWING-001.md](decisions/DEC-SWING-001.md) (không viết lại từ trí nhớ).
- STRATEGY_RULES: thêm mục 2.1 Swing V1.0 (SWING-001…014 LOCKED, công thức xác nhận, quy tắc dữ liệu); SWG-05 → SUPERSEDED; các mục SWING-OPEN chỉ được trỏ tới, không ghi là luật. Không đổi rule Dow/Trendline/Entry/SL/TP/Telegram.
- DECISIONS: thêm DEC-SWING-001; D-009 ghi chú "bị thay một phần" (nhóm ID `SWING-xxx`).
- OPEN_QUESTIONS: cột trạng thái cho Q-010…Q-018 (câu gốc giữ nguyên văn), bảng B.1 SWING-OPEN-01…05, cập nhật phân loại J, ghi chú K.1, bảng "Đã đóng".
- RULE_TRACEABILITY: mục 1.2a (14 rule → module → test dự kiến, đều chưa implemented/tested); cập nhật SWG-01…05, ánh xạ ID, thống kê.
- AGENTS.md: thêm **một** đoạn bắt buộc đọc STRATEGY_RULES / DECISIONS / OPEN_QUESTIONS / `docs/decisions/` trước khi sửa Swing, Dow, Entry.
- Đồng bộ các chỗ còn ghi swing là UNRESOLVED: TECHNICAL_SPEC (§1, §5.3, §6.2, §6.4, §13, §15), DATA_CONTRACTS (SwingPoint, LabeledSwing), ROADMAP (Context 03), REPOSITORY_AUDIT (ghi chú cập nhật §3.A).
- Không sửa source code, config, test.

**Phát hiện**
- `features/indicators.atr` = Wilder RMA trên True Range "gap-aware" → không được coi là `iATR` MT5 (SWING-002) khi chưa có parity (SWING-OPEN-02).
- SWING-009 cần `tick_size` của symbol – Market Data chưa thu thập (audit mục 2.1).
- Tên trường: DEC-SWING-001 dùng `type`, `confirmed_time`; DATA_CONTRACTS (PROPOSED) dùng `kind`, `confirmed_at` – đã ghi tương đương, thống nhất tên khi triển khai.

### 2026-11-17 – Context 01, Prompt #01 – Repository Audit & Technical Specification

**Đã làm**
- Đọc AGENTS.md và toàn bộ tài liệu bắt buộc; xác nhận các kết quả bàn giao của Prompt #00 (REPOSITORY_AUDIT §1.4). Q-001/Q-003/Q-007 chưa được trả lời – audit vẫn tiến hành vì không phụ thuộc, kết luận phạm vi ghi rõ phụ thuộc.
- Audit thực tế repository (14 hạng mục): không có module swing / Dow / trendline / S&R / Entry / Risk / Signal / Telegram / backtest chiến lược. Hạ tầng Market Data tái sử dụng được cho H1.
- **Phát hiện kỹ thuật**: (1) `data/cleaning.py::row_violations` kiểm lưới nến trên UTC → loại toàn bộ nến H4 của broker hiện tại (kiểm chứng bằng tính toán trong bộ nhớ); `quality.validate_ohlcv` thì bỏ qua kiểm tra lưới khi `bar > 1h`. (2) Không lưu `digits`/`point`/nguồn giá của symbol. (3) Test cấm hàm giao dịch chỉ quét `app/` + `dashboard/`, và cấm chữ `BUY`/`SELL` trong dashboard (ảnh hưởng Q-003). (4) Loader config không kiểm tra schema (ENG-14/15). (5) Logger chỉ ghi stderr.
- Viết đặc tả kỹ thuật, hợp đồng dữ liệu (9 đối tượng + thành phần), truy vết 55 rule + ENG + 7 yêu cầu ARC, kiến trúc module chi tiết; bổ sung 13 câu hỏi mới, phân loại 60 câu hỏi, phân tích phương án.

**File tạo mới**
- `docs/REPOSITORY_AUDIT.md`, `docs/TECHNICAL_SPEC.md`, `docs/DATA_CONTRACTS.md`, `docs/RULE_TRACEABILITY.md`

**File sửa**
- `docs/architecture.md`: viết lại mục 6 (kiến trúc module PROPOSED: sơ đồ, vị trí package, trách nhiệm/ranh giới, xử lý lỗi, trạng thái bền vững, ranh giới test); thêm 4 tài liệu mới vào bảng mục 7. Mục 1–5 giữ nguyên. (`docs/ARCHITECTURE.md` = file này trên Windows – D-008.)
- `docs/OPEN_QUESTIONS.md`: thêm Q-009, Q-017, Q-018, Q-028, Q-029, Q-033, Q-047, Q-066, Q-075, Q-076, Q-077, Q-090; mục J (phân loại), K (phân tích phương án), L (môi trường). Câu hỏi cũ giữ nguyên văn.
- `docs/DECISIONS.md`: thêm D-009, D-010, D-011 (PROPOSED).
- `docs/ROADMAP.md`, `docs/TEST_REPORT.md`, file này; `CLAUDE.md` (một dòng Status).
- **Không** sửa source code, config, test, notebook.

**Quyết định áp dụng**: không quyết định mới nào LOCKED. Đề xuất: D-009, D-010, D-011 (PROPOSED); D-007, D-008 vẫn PROPOSED.

**Vấn đề tồn tại**
- 32 câu hỏi CRITICAL chưa có câu trả lời → không engine chiến lược nào code được đúng luật. Context 02 chỉ cần Q-008, Q-009 (và nên có Q-090).
- Mọi tín hiệu SELL bị chặn bởi Q-022 (DOW-08). Đường vào UPTREND từ trạng thái khởi đầu chưa có (Q-023).
- Xung đột tiềm ẩn: dùng dải 1/3–2/3 làm điều kiện Entry sẽ mâu thuẫn DOW-04 "không bắt buộc hồi tối thiểu 1/3" (OPEN_QUESTIONS K.1, Q-040).
- `ENGINEERING_RULES.md` viết "ENG-20…ENG-29" nhưng chỉ định nghĩa tới ENG-26 (khoảng ghi danh từ Prompt #00, không ảnh hưởng nội dung).

**Test**: [TEST_REPORT.md](TEST_REPORT.md) – mục Prompt #01.

### 2026-11-17 – Context 00, Prompt #00 – Project Initialization & Governance

**Đã làm**
- Khảo sát repository: cấu trúc, `src/gold_forecast/*`, configs, scripts, tests, docs, `pyproject.toml`, `.env.example`, `.gitignore`, lịch sử Git, kết quả walk-forward. Không tìm thấy module Dow/swing/trendline/Telegram hay đặc tả V1 cho chúng.
- Tạo bộ tài liệu quản trị; phân loại luật LOCKED / PROPOSED / UNRESOLVED; ghi xung đột thay vì tự chọn.
- `/init` không được chạy vì `CLAUDE.md` đã tồn tại và chi tiết; cập nhật thủ công để tránh ghi đè nội dung.

**File tạo mới**
- `AGENTS.md`
- `docs/STRATEGY_RULES.md`, `docs/ENGINEERING_RULES.md`, `docs/DECISIONS.md`, `docs/OPEN_QUESTIONS.md`, `docs/ROADMAP.md`, `docs/AGENT_HANDOFF.md`, `docs/TEST_REPORT.md`

**File sửa**
- `CLAUDE.md`: thêm mục *Governance* trỏ tới AGENTS.md; cập nhật mục *Project* / *Scope limits* theo D-001 (giữ lệnh cấm đặt lệnh); thêm dòng trạng thái signal bot ở *Status*. Phần còn lại giữ nguyên.
- `docs/architecture.md`: thêm ghi chú đầu file; viết lại mục 4 (phạm vi cũ/mới); thêm mục 5 (thành phần tái sử dụng), 6 (kiến trúc mục tiêu – PROPOSED), 7 (bảng tài liệu quản trị). Mục 1–3 giữ nguyên.
- Không sửa source code, config, test.

**Quyết định áp dụng**: D-000 (SUPERSEDED), D-001…D-006 (LOCKED), D-007, D-008 (PROPOSED).

**Vấn đề tồn tại**
- Xung đột phạm vi cũ/mới (Q-001) – đã sửa tài liệu theo D-001 nhưng cần chủ dự án xác nhận.
- `docs/ARCHITECTURE.md` không được tạo vì trùng tên với `docs/architecture.md` trên Windows (D-008, Q-006).
- Working tree có thay đổi **chưa commit từ trước Prompt #00** (Stage 7 walk-forward: `src/gold_forecast/walk_forward/`, `scripts/07_*.py`, `scripts/08_*.py`, `configs/walk_forward.yaml`, `docs/walk_forward_validation.md`, `notebooks/05_*`, `tests/test_wf_*.py`, `tests/test_diebold_mariano.py`, `tests/wf_fixtures.py`, `artifacts/walk_forward/`; và sửa đổi ở `.gitignore`, `README.md`, `app/views/prediction.py`, `configs/dashboard.yaml`, `docs/dashboard.md`, `src/gold_forecast/config.py`, `src/gold_forecast/dashboard/settings.py`, `tests/test_dashboard_app.py`, `tests/test_project_structure.py`, một phần `CLAUDE.md`). Nên commit riêng trước (Q-007).
- `.venv` hiện chạy Python **3.13.7**, trong khi mục tiêu là 3.11 (ENG-01). Test vẫn pass; cần quyết định có tạo lại venv 3.11 không.
- README chưa được cập nhật theo định hướng mới (để dành Context 01 sau khi Q-001 được xác nhận).

**Test**: xem [TEST_REPORT.md](TEST_REPORT.md) – mục 2026-11-17.

## Lưu trữ – chỉ dẫn cũ (đã thực hiện)

Khôi phục ở Prompt #02 khi viết lại mục "Trạng thái hiện tại", vì file chưa có trong Git. Nội dung dưới đây đã được thực hiện hoặc thay thế; không dùng để định hướng nữa.

### Chỉ dẫn cho Context 02 – Market Data Engine (viết ở Prompt #02; đã thực hiện ở Prompt #03, 2026-11-17)

1. Đọc theo [AGENTS.md](../AGENTS.md) mục 1, sau đó đọc [TECHNICAL_SPEC.md](TECHNICAL_SPEC.md) §4, [DATA_CONTRACTS.md](DATA_CONTRACTS.md) §0–1.3, [architecture.md](architecture.md) §6.2, §6.7, §6.8, [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md) §2.1.
2. Khuyến nghị chủ dự án commit riêng Stage 7 trước (Q-007). Agent không tự commit.
3. Môi trường (ENG-01): kiểm tra `py -3.11`; nếu có thì tạo lại `.venv` 3.11 và chạy lại toàn bộ test.
4. Phạm vi Context 02, đặt trong `src/gold_forecast/market_data/` (ENG-10); tái sử dụng `data/*` theo ENG-02:
   - Thu thập **H4 trực tiếp** từ broker (DEC-PACK §5, ENG-25). Sửa `cleaning.row_violations` để kiểm lưới nến theo **giờ server** của broker (hiện kiểm lưới UTC → loại toàn bộ nến H4). Thêm test H4 cho gap/quality.
   - Thời gian bar và tick qua `BrokerClock` (ENG-20, Q-092). Không dùng nến đang hình thành.
   - `SymbolSpecification` (`trade_tick_size`, `point`, `digits`, nguồn giá) đọc bằng `symbol_info` và lưu kèm metadata. `MarketQuote` đọc bằng `symbol_info_tick`.
   - `AnalysisManifest` (mốc cố định, warm-up 250, snapshot id, `atr_parity_status`) – SWING-015, SWING-022, DOW-20.
   - Phân loại gap và tín hiệu "dữ liệu không cập nhật" phục vụ SWING-020/SWING-023 (`quality.max_unexpected_gap_hours`).
   - Test tĩnh toàn repo: không hàm lệnh MT5, không EA/script giao dịch MQL (ENG-50, ENG-53, ENG-54).
   - Mock MT5 (`FakeMT5`) cho mọi test; tích hợp thật đánh dấu `mt5_live` và ghi UNVERIFIED nếu chưa chạy.
5. **Không** làm trong Context 02: Swing/Dow/Trendline/Entry/Risk/Signal/Telegram; ATR của Swing thuộc Context 03 (có thể chuẩn bị công cụ xuất dữ liệu parity nếu chủ dự án yêu cầu).
6. Kết thúc Context: `pytest`, `ruff check .`, `ruff format --check .`; cập nhật TEST_REPORT, ROADMAP, RULE_TRACEABILITY (ENG-20…25, ENG-50, ENG-53, ENG-54), file này.

**Tuyệt đối không tự giả định**: các câu hỏi Signal/Telegram/Backtest còn mở; không coi diễn giải PROPOSED là luật; không gọi hàm lệnh MT5; không coi giờ server là UTC.

### Chỉ dẫn cho Prompt #02 (viết ở Prompt #01; đã thực hiện 2026-11-17)

1. Đọc theo thứ tự [AGENTS.md](../AGENTS.md) mục 1, rồi: REPOSITORY_AUDIT, TECHNICAL_SPEC, DATA_CONTRACTS, RULE_TRACEABILITY, architecture.md mục 6.
2. Kiểm tra (không viết engine): mọi chỗ gắn `[LOCKED X]` khớp văn bản rule X; không có threshold nào bị điền ngoài rule; bảng chuyển trạng thái Dow; kiểm chứng phát hiện lưới H4; chạy lại script kiểm tra liên kết/ID.
3. Hỏi chủ dự án: Q-001, Q-003, Q-007 (quản trị); Q-008, Q-009, Q-090 (Context 02); Q-002, SWING-OPEN-01…05 (Context 03; Q-010…Q-016, Q-018 đã chốt theo DEC-SWING-001); Q-017, Q-020…Q-029 (Context 04).
4. Duyệt/sửa các decision PROPOSED: D-007…D-011.
5. Cập nhật OPEN_QUESTIONS, DECISIONS, STRATEGY_RULES (theo §9), ROADMAP, TEST_REPORT, AGENT_HANDOFF.

### Chỉ dẫn cho Prompt #01 (viết ở Prompt #00; đã thực hiện 2026-11-17)

1. Đọc theo thứ tự trong AGENTS.md mục 1.
2. Kiểm tra chủ dự án đã trả lời Q-001 (xung đột phạm vi), Q-003 (số phận code ML/dashboard), Q-007 (commit Stage 7) chưa. Nếu chưa, hỏi trước khi kết luận phạm vi audit.
3. Nhiệm vụ Context 01 (theo ROADMAP):
   - Kiểm toán chi tiết các module trong architecture.md mục 5: API công khai, giả định, giới hạn (ví dụ lịch nghỉ broker, H4 từ MT5 hay gộp từ H1 – ENG-25). Chuyển D-007 sang LOCKED hoặc sửa theo kết quả, sau khi chủ dự án đồng ý.
   - Hỏi chủ dự án các câu chặn Context 02–04: Q-002, Q-008, Q-010…Q-016, Q-020…Q-027. Hỏi xem có bản đặc tả swing/trendline V1 nào nằm ngoài repository không.
   - Viết đặc tả kỹ thuật (đề xuất, chờ duyệt): giao diện dữ liệu giữa các tầng, schema đối tượng (swing, structure state, trendline, entry zone, signal) với `confirmed_at`, vị trí module, file config chiến lược (khóa cho mọi tham số, **không** điền giá trị cho tham số UNRESOLVED).
   - **Không** viết engine swing/Dow ở Context 01.
4. Prompt #02: kiểm tra đặc tả, cập nhật OPEN_QUESTIONS / DECISIONS / ROADMAP / TEST_REPORT / file này.
