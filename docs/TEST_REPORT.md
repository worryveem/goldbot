# TEST REPORT

Nhật ký kiểm thử theo context. Mỗi lần chạy ghi: ngày, context/prompt, môi trường, lệnh, kết quả
PASS/FAIL, và **những gì chưa được kiểm chứng**. Mục mới thêm lên đầu. Không xóa mục cũ.

---

## 2026-11-17 – Context 02, Prompt #03 – Market Data Engine

Môi trường: Windows 11, `.venv` Python **3.13.7**, không có terminal MT5 (mọi test MT5 dùng `tests/fakes.py::FakeMT5`). Python 3.11 **không chạy được**: `py -0p` liệt kê 3.11 nhưng thư mục cài đặt `Python311` không tồn tại → `py -3.11 -m venv` lỗi "Unable to create process" (Q-096).

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Toàn bộ test | `pytest` | **PASS** – 665 passed, 6 skipped (`mt5_live`: 2 cũ + 4 mới), 118 warnings (cùng số với trước, đến từ test cũ) |
| Test mới + test bị ảnh hưởng, warning = lỗi | `pytest tests/test_market_data_*.py tests/test_trading_safety.py tests/test_cleaning.py tests/test_quality.py tests/test_collect.py tests/test_mt5_client.py -W error` | **PASS** – 200 passed, 0 warning |
| Lint | `ruff check .` | **PASS** – All checks passed |
| Format | `ruff format --check .` | **PASS** – 184 files already formatted (gồm khối code trong `docs/market_data.md`) |
| Script | `python scripts/10_market_data.py --help` | **PASS** (chưa chạy với terminal thật) |

Test mới (112): `test_market_data_validation.py` (OHLC hợp lệ/sai, trùng y hệt/mâu thuẫn, sai thứ tự, gap H1/H4 gồm nến H4 00:00 thứ Hai, naive/non-UTC, lưới H4 giờ server đông/hè, cleaning H4, nến chưa đóng/tương lai, thiếu nến, rỗng, dữ liệu cũ, quote hợp lệ/sai/thiếu/cũ/lệch giờ/chưa cấu hình tuổi), `test_market_data_timeframes.py` (ranh giới đóng H1, H4 không đóng khi có H1 mới, lưới H4, đồng bộ H1/H4, ánh xạ vector, cắt dữ liệu ENG-31), `test_market_data_atr.py` (số tính tay, so với bản port độc lập `ATR.mq5`, thiếu dữ liệu, gap, không look-ahead, độc lập điểm bắt đầu, từ chối Wilder/dữ liệu lỗi, giữ timeframe), `test_market_data_service.py` (kết nối, symbol suffix, không tự chọn symbol, symbol ẩn, spec lỗi, initialize lỗi có giới hạn, bỏ nến đang hình thành, H4 chờ ranh giới, UTC, thiếu lịch sử, MT5 rỗng, `None` không IPC, mất kết nối có/không phục hồi, dữ liệu cũ, OHLC lỗi từ MT5, quote, live = replay, replay không trả nến tương lai, multi-timeframe + ATR), `test_market_data_config.py` (config, spec, manifest), `test_trading_safety.py` (quét AST toàn repo + notebook, allowlist ENG-53, MQL ENG-54, tự kiểm tra bộ quét). Đối chiếu 15 trường hợp tối thiểu của Prompt #03 §14: đủ.

**Chưa kiểm chứng / giới hạn**
- 6 test `mt5_live` (2 cũ + `tests/integration/test_market_data_live.py`) chưa chạy: kết nối thật, `symbol_info` thật, H4 trực tiếp từ broker, quote thật → **UNVERIFIED**.
- Parity ATR với MT5 (SWING-017): chưa chạy → **ATR PARITY UNVERIFIED**, live alert tắt. Test ATR hiện so với số tính tay và một bản port độc lập của `ATR.mq5`, không phải dữ liệu xuất từ terminal.
- Chạy trên Python 3.11: không thực hiện được (Q-096).
- Timeout theo từng lệnh đọc MT5: không có (API đồng bộ) – chỉ `initialize(timeout)` + retry có giới hạn.

---

## 2026-11-17 – Context 01, Prompt #02 – Finalize Strategy Specification & Context Handoff

Môi trường: Windows 11, `.venv` Python **3.13.7** (mục tiêu 3.11 – Context 02 tạo lại venv), không dùng terminal MT5. Prompt chỉ sửa tài liệu.

| # | Kiểm tra (Prompt #02 §XI) | Phương pháp | Kết quả |
|---|---|---|---|
| – | Test suite | `pytest` | **PASS** – 553 passed, 2 skipped (`mt5_live`), 118 warnings |
| – | Lint / format | `ruff check .`, `ruff format --check .` | **PASS** – All checks passed; 165 files already formatted |
| 1 | Rule LOCKED nhất quán | Đối chiếu tay Prompt #02 §III–VII với STRATEGY_RULES; các ghi chú đối chiếu trong STRATEGY_RULES 2.2, 3.1, 5.1, 7.1 | **PASS** – không mâu thuẫn; chi tiết Swing có căn cứ DEC-SWING-002 |
| 2 | Rule ID không trùng | Script tạm `validate_p02.py` (ngoài repo) | **PASS** – 128 rule ID duy nhất trong STRATEGY_RULES; 44 ENG; 71 ID câu hỏi (Q + SWING-OPEN) mỗi ID định nghĩa một lần |
| 3 | STRATEGY_RULES ↔ DECISIONS | Như trên | **PASS** – mọi decision được tham chiếu (D-001, D-002, D-005, DEC-SWING-001/002, DEC-ARCH-002, DEC-PACK, DEC-AGENT-001) đều có trong DECISIONS; 5 bản ghi `docs/decisions/*.md` đều được liên kết |
| 4 | PROPOSED không bị viết thành LOCKED | Như trên + rà tay | **PASS** – SL-01…03 là SUPERSEDED; không SWING-OPEN nào LOCKED; 7 rule theo ủy quyền gắn nhãn "LOCKED (delegation)" kèm căn cứ; diễn giải trong TECHNICAL_SPEC vẫn [PROPOSED]; D-007…D-011 vẫn PROPOSED |
| 5 | Câu đã giải quyết được cập nhật | Như trên | **PASS** – 42 dòng CLOSED/RESOLVED đều trích decision/rule |
| 6 | Câu chưa giải quyết giữ nguyên | Như trên | **PASS** – Q-001, Q-003…Q-007, Q-073, Q-075, Q-077, Q-081 không bị đánh dấu |
| 7 | Data Contracts đủ cho Market Data Engine | Rà tay DATA_CONTRACTS §0–1.3 | **PASS** – Candle, MarketQuote, SymbolSpecification, AnalysisManifest; UTC, thời điểm sẵn có, dùng chung live/backtest, không có trường thực thi lệnh |
| 8 | Không có yêu cầu tự động giao dịch | Quét regex docs + `src` + `app`, rà tay các kết quả | **PASS** (sau rà tay) – 2 kết quả của bộ lọc tự động là câu cấm: DEC-ARCH-002 dòng 21 ("loại bỏ mọi yêu cầu ... tự động đặt lệnh") và docstring `mt5_client.py:18` ("never calls `order_send`") |
| 9 | Handoff đúng tiến độ | Rà tay AGENT_HANDOFF, ROADMAP | **PASS** – Context 01 COMPLETED (chờ nghiệm thu), Context 02 READY, Prompt #03 kế tiếp |
| – | Liên kết + tham chiếu ID | Script tạm `check_docs.py` | **PASS** – không link hỏng; mọi ID được tham chiếu đều định nghĩa (trừ cách viết khoảng `ENG-27`/`ENG-29` có từ trước) |
| – | Không sửa code | `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | **PASS** – 6 file, 57+/17−, giống hệt trước (thay đổi có từ trước Prompt #00) |

**Chưa kiểm chứng / BLOCKED**
- Không có code chiến lược → 0 rule VERIFIED.
- Parity ATR với MT5 (SWING-017): chưa chạy → ATR PARITY UNVERIFIED, live alert tắt.
- 2 test `mt5_live`; thu thập H4 trực tiếp, quote, `symbol_info` thật: UNVERIFIED.
- Chưa chạy trên Python 3.11.

---

## 2026-11-17 – Đồng bộ DEC-SWING-002 (chỉ tài liệu)

| Kiểm tra | Kết quả |
|---|---|
| Script kiểm tra liên kết + ID | PASS – không link hỏng; 64 Q, 15 D/DEC, 20 SWING (đều LOCKED), 7 SWING-OPEN (đều có trong bảng J, không cái nào LOCKED), 69 rule GEN/SWG/DOW/TL/ENT/SL/TP/TG, 8 ARCH, 24 TREND/ENTRY/RISK. `ENG-27`/`ENG-29` chỉ là cách viết khoảng có từ trước |
| `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | 6 file, 57+/17− – giống hệt trước (thay đổi có từ trước Prompt #00); không file code nào bị sửa |
| `pytest` / `ruff` | Không chạy lại (chỉ sửa `.md`) |

**Chưa kiểm chứng**: ATR PARITY UNVERIFIED (chưa có code, chưa có giá trị tham chiếu MT5 – Q-091).

---

## 2026-11-17 – Đồng bộ DEC-PACK-DOW-TREND-RISK-2026-11-17 (chỉ tài liệu)

| Kiểm tra | Kết quả |
|---|---|
| Script kiểm tra liên kết + ID (thêm `TREND-`, `ENTRY-`, `RISK-`) | PASS – không link hỏng; 64 Q (đều có trong bảng phân loại J), 14 D/DEC, 69 rule GEN/SWG/DOW/TL/ENT/SL/TP/TG, 14 SWING, 8 ARCH, 24 TREND/ENTRY/RISK (đều LOCKED), 5 SWING-OPEN (không cái nào LOCKED). `ENG-27`/`ENG-29` chỉ là cách viết khoảng có từ trước |
| `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | 6 file, 57+/17− – giống hệt trước (thay đổi có từ trước Prompt #00); không file code nào bị sửa |
| `pytest` / `ruff` | Không chạy lại (chỉ sửa `.md`) |

**Chưa kiểm chứng**: toàn bộ rule V1.1 chưa có code/test (0 VERIFIED). Tích hợp MT5 thật (quote live, H4 trực tiếp, thời gian) chưa chạy → UNVERIFIED.

---

## 2026-11-17 – Ghi nhận DEC-ARCH-002 (chỉ tài liệu)

| Kiểm tra | Kết quả |
|---|---|
| Grep lời gọi MT5 trong `src`, `app`, `scripts`, `tests/fakes.py` | Chỉ hàm đọc: `initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`, `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range` |
| Tìm file `*.mq4`, `*.mq5`, `*.ex4`, `*.ex5` (ngoài `.venv`) | Không có |
| Grep tài liệu `*.md` tìm yêu cầu đặt lệnh / EA / auto-trading / deployment | Không có yêu cầu triển khai tự động đặt lệnh; các cách diễn đạt dễ hiểu nhầm đã được làm rõ (AGENT_HANDOFF) |
| Script kiểm tra liên kết + ID (gồm `ARCH-`) | PASS – không link hỏng; 61 Q, 14 D/DEC, 55 rule, 14 SWING, 5 SWING-OPEN, 8 ARCH (đều LOCKED), 44 ENG; mọi Q đã phân loại. `ENG-27`/`ENG-29` chỉ là cách viết khoảng có từ trước |
| `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | 6 file, 57+/17− – giống hệt trước (thay đổi có từ trước Prompt #00); không file code nào bị sửa |
| `pytest` / `ruff` | Không chạy lại (chỉ sửa `.md`) |

---

## 2026-11-17 – Đồng bộ DEC-SWING-001 (chỉ tài liệu)

| Kiểm tra | Kết quả |
|---|---|
| Script tạm ngoài repo: liên kết tương đối (gồm `docs/decisions/`), tham chiếu `Q-/D-/DEC-/rule/SWING-/SWING-OPEN-/ENG-/ARC-` | PASS – không link hỏng; 60 Q, 13 D/DEC, 55 rule, 14 SWING (đều LOCKED), 5 SWING-OPEN; mọi Q và SWING-OPEN có trong bảng phân loại; **không** SWING-OPEN nào được ghi LOCKED trong STRATEGY_RULES. `ENG-27`/`ENG-29` chỉ xuất hiện trong cách viết khoảng có từ trước |
| `git diff --stat -- src scripts app tests configs pyproject.toml notebooks` | 6 file, 57+/17− – giống hệt trước khi đồng bộ (thay đổi có từ trước Prompt #00); không file code nào bị sửa |
| `pytest` / `ruff` | Không chạy lại (chỉ sửa `.md`; lần chạy gần nhất: mục Prompt #01) |

**Chưa kiểm chứng**: parity ATR với MT5 `iATR` (SWING-OPEN-02) – chưa có code, chưa có dữ liệu xuất từ MT5.

---

## 2026-11-17 – Context 01, Prompt #01 – Repository Audit & Technical Specification

Môi trường: Windows 11, `.venv` Python **3.13.7** (mục tiêu 3.11 – Q-090), không dùng terminal MT5. Prompt chỉ đọc code + viết tài liệu; không sửa source code, config, test.

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Test suite trước khi viết tài liệu | `pytest` | PASS – 553 passed, 2 skipped (`mt5_live`), 118 warnings |
| Test suite sau khi viết tài liệu | `pytest` | PASS – 553 passed, 2 skipped, 118 warnings (không đổi) |
| Lint | `ruff check .` | PASS – All checks passed (cả hai lần) |
| Format | `ruff format --check .` | PASS – "156 files already formatted" (lần 1), "160 files" (lần 2). Số đếm thay đổi dù Prompt #01 không thêm file Python nào vào repo (`git status` không có `.py`/`.ipynb` mới; script kiểm tra nằm ngoài repo). Nguyên nhân chưa điều tra – có thể do file sinh ra trong thư mục bị gitignore. |
| Không sửa code | `git diff --stat -- src scripts app tests configs pyproject.toml` | 6 file có diff – **đều là thay đổi có từ trước Prompt #00** (đã liệt kê trong AGENT_HANDOFF Prompt #00); Prompt #01 không dùng công cụ sửa file nào trên chúng |
| Tìm module chiến lược | Grep `swing|fractal|zigzag|trendline|support|resistance|telegram|stop_loss|take_profit|order_send|positions_get` trên `*.py,*.yaml,*.toml,*.ipynb` | Không có module chiến lược; không có lời gọi hàm giao dịch MT5 |
| Lưới nến H4 | Tính trong bộ nhớ: `BrokerClock("Europe/Athens", 0).server_to_utc` cho 4 nến H4 giờ server (tháng 1, tháng 7) so với `floor("4h")` UTC | Cả 4 nến **lệch** lưới UTC (22:00Z, 02:00Z, 21:00Z, 17:00Z) → `cleaning.row_violations` sẽ gắn `misaligned_timestamp` cho nến H4 (Q-009) |
| Liên kết tương đối + tham chiếu ID trong `AGENTS.md`, `CLAUDE.md`, `docs/*.md` | Script tạm ngoài repo (kiểm tra đích tồn tại đúng hoa/thường; mọi `Q-/D-/rule/ENG-/ARC-` được tham chiếu đều đã định nghĩa; mọi Q có trong bảng phân loại mục J) | PASS – không link hỏng; 60 Q, 12 D, 55 rule, 39 ENG, 7 ARC; mọi Q đã phân loại. Một ghi chú: `ENG-29` chỉ xuất hiện trong cách viết khoảng "ENG-20…ENG-29" (có từ Prompt #00), ENG-27…29 không tồn tại |

**Chưa kiểm chứng**
- Không có code chiến lược nào để kiểm thử (đúng phạm vi Prompt #01). Không rule chiến lược nào `VERIFIED` ([RULE_TRACEABILITY.md](RULE_TRACEABILITY.md)).
- Phát hiện H4 mới được kiểm chứng bằng tính toán, **chưa** chạy `clean_candles` trên dữ liệu H4 thật (repo không có dữ liệu H4).
- Nguồn giá của nến MT5 (bid/ask/last) cho broker hiện tại: UNKNOWN (Q-027).
- 2 test `mt5_live` không chạy; chưa chạy trên Python 3.11.
- Nội dung đặc tả chưa được chủ dự án duyệt.

---

## 2026-11-17 – Context 00, Prompt #00 – Project Initialization & Governance

Môi trường: Windows 11, `.venv` Python **3.13.7** (mục tiêu dự án: 3.11 – xem AGENT_HANDOFF), terminal MT5 không dùng.

| Kiểm tra | Lệnh | Kết quả |
|---|---|---|
| Test suite trước khi sửa | `pytest` | PASS – 553 passed, 2 skipped (`mt5_live`, cần `--run-mt5`), 118 warnings |
| Test suite sau khi sửa tài liệu | `pytest` | PASS – 553 passed, 2 skipped, 118 warnings (giống trước) |
| Lint | `ruff check .` | PASS – All checks passed |
| Format | `ruff format --check .` | PASS – 155 files already formatted |
| Liên kết tương đối trong `AGENTS.md`, `CLAUDE.md`, `docs/*.md` | script kiểm tra tạm (không lưu trong repo) | PASS sau khi tạo file này – mọi đích tồn tại, đúng chữ hoa/thường |
| Tham chiếu ID | cùng script | PASS – mọi rule ID (GEN/SWG/DOW/TL/ENT/SL/TP/TG), Q-xxx, D-xxx được tham chiếu đều đã định nghĩa |

Thống kê bộ luật V1: 55 quy tắc – 40 LOCKED, 3 PROPOSED, 12 UNRESOLVED; 48 câu hỏi mở; 9 quyết định.

**Chưa kiểm chứng**
- Không có code chiến lược nào được viết hay kiểm thử (đúng phạm vi Prompt #00).
- 2 test `mt5_live` không chạy (cần terminal MT5 thật).
- Chưa chạy trên Python 3.11.
- Nội dung bộ luật chưa được chủ dự án duyệt.
