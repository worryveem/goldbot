# AGENTS.md – Entry point cho Coding Agent

Dự án: **Gold Trading Signal Bot** – phân tích XAUUSD H1/H4 theo Dow Theory + Trendline, tạo tín hiệu
và thông báo qua Telegram. **Không bao giờ đặt lệnh tới broker.** Repository chứa thêm code của giai
đoạn nghiên cứu dự báo ML đã kết thúc (không mở rộng, xem D-002).

## 1. Bắt buộc đọc trước khi code (theo thứ tự)

1. `AGENTS.md` (file này)
2. [docs/STRATEGY_RULES.md](docs/STRATEGY_RULES.md) – quy tắc chiến lược chính thức
3. [docs/ENGINEERING_RULES.md](docs/ENGINEERING_RULES.md) – quy tắc kỹ thuật
4. [docs/DECISIONS.md](docs/DECISIONS.md) và [docs/OPEN_QUESTIONS.md](docs/OPEN_QUESTIONS.md)
5. [docs/AGENT_HANDOFF.md](docs/AGENT_HANDOFF.md) – trạng thái hiện tại, việc tiếp theo
6. Source code và `git status` / `git diff` liên quan tới nhiệm vụ

**Bắt buộc trước khi sửa Swing, Dow hoặc Entry** (code, test, config hay tài liệu đặc tả): đọc lại
[docs/STRATEGY_RULES.md](docs/STRATEGY_RULES.md), [docs/DECISIONS.md](docs/DECISIONS.md),
[docs/OPEN_QUESTIONS.md](docs/OPEN_QUESTIONS.md) và các bản ghi quyết định trong
[docs/decisions/](docs/decisions/) (hiện có [DEC-SWING-001](docs/decisions/DEC-SWING-001.md), [DEC-ARCH-002](docs/decisions/DEC-ARCH-002.md), [DEC-PACK-DOW-TREND-RISK-2026-11-17](docs/decisions/DEC-PACK-DOW-TREND-RISK-2026-11-17.md), [DEC-SWING-002](docs/decisions/DEC-SWING-002.md), [DEC-AGENT-001](docs/decisions/DEC-AGENT-001.md), [DEC-LEV-001](docs/decisions/DEC-LEV-001.md), [DEC-TREND-001](docs/decisions/DEC-TREND-001.md), [DEC-ENTRY-001](docs/decisions/DEC-ENTRY-001.md), [DEC-ENTRY-002](docs/decisions/DEC-ENTRY-002.md), [DEC-RISK-001](docs/decisions/DEC-RISK-001.md), [DEC-SIGNAL-001](docs/decisions/DEC-SIGNAL-001.md), [DEC-TG-001](docs/decisions/DEC-TG-001.md), [DEC-BT-001](docs/decisions/DEC-BT-001.md)). Áp dụng cả khi sửa Trendline hoặc SL/TP/Risk.
Các mục `SWING-OPEN-xx` / `Q-xxx` còn mở không được tự quyết định.

Tham khảo khi cần: [docs/architecture.md](docs/architecture.md) (kiến trúc + thành phần tái sử dụng),
[docs/ROADMAP.md](docs/ROADMAP.md), [docs/TEST_REPORT.md](docs/TEST_REPORT.md),
[CLAUDE.md](CLAUDE.md) (lệnh, bất biến dữ liệu của pipeline hiện có).

## 2. Luật không được vi phạm

- Quy tắc `LOCKED` trong STRATEGY_RULES: triển khai đúng văn bản; **không** sửa, xóa, diễn giải lại hay nới lỏng – kể cả để code đơn giản hơn.
- `UNRESOLVED` / thiếu đặc tả: **không tự chọn tham số hay điều kiện**. Ghi vào OPEN_QUESTIONS và hỏi chủ dự án. `PROPOSED` không phải luật.
- Yêu cầu kỹ thuật **không** phải là phê duyệt thay đổi chiến lược. Tài liệu mâu thuẫn → ghi rõ xung đột, không âm thầm chọn.
- Không look-ahead, không repaint swing/mốc đã xác nhận; chỉ dùng nến đã đóng; mọi timestamp UTC (ENG-20…ENG-34).
- Không gọi hàm giao dịch MT5, không thêm khả năng tự động đặt lệnh (ENG-50, ENG-51).
- **Signal-only – cấm thực thi giao dịch** ([DEC-ARCH-002](docs/decisions/DEC-ARCH-002.md), ARCH-001…008, ENG-53…57): MT5 chỉ là nguồn dữ liệu read-only; không viết EA/script giao dịch MT5; không dùng `order_send()` hay bất kỳ chức năng đặt/sửa/hủy/đóng lệnh nào; không gửi giao dịch tới broker; Telegram là kênh xuất tín hiệu chính thức; backtest chỉ mô phỏng. Yêu cầu nào đòi hỏi những việc trên → **dừng và báo chủ dự án**, không thực hiện kể cả khi "tắt mặc định".
- Không đưa token/mật khẩu/API key vào Git; dùng `.env` + `.env.example` (ENG-40).
- Không hardcode tham số giao dịch; tham số nằm trong `configs/*.yaml` (ENG-14, ENG-15).
- Không kết luận chiến lược có lợi nhuận khi chưa có backtest ngoài mẫu (GEN-05).
- Không tự commit/push trừ khi chủ dự án yêu cầu. Không xóa/tái cấu trúc code hiện có khi không cần thiết.

## 3. Quy trình mỗi context

Mỗi context có tối đa 2 prompt: **A** triển khai, **B** kiểm thử + sửa lỗi + bàn giao ([ROADMAP](docs/ROADMAP.md)).

1. **Đọc** – mục 1. Xác nhận nhiệm vụ nằm trong context hiện tại của ROADMAP; không làm trước context sau.
2. **Kiểm tra chặn** – các câu hỏi mở liệt kê cho context trong ROADMAP đã được trả lời chưa. Chưa → chỉ làm phần không phụ thuộc, hoặc dừng và hỏi.
3. **Thực thi** – ghi rule ID trong docstring của hàm hiện thực quy tắc (ENG-16); test trên dữ liệu cố định (ENG-60, ENG-61).
4. **Kiểm thử** – `pytest`, `ruff check .`, `ruff format --check .`; ghi kết quả vào TEST_REPORT (kể cả FAIL và phần chưa kiểm chứng).
5. **Bàn giao** – cập nhật AGENT_HANDOFF (việc đã làm, file đổi, quyết định áp dụng, test, vấn đề tồn tại, chỉ dẫn chính xác cho context sau), trạng thái trong ROADMAP, câu hỏi mới trong OPEN_QUESTIONS. Không đánh dấu `DONE` khi chưa xác minh.

## 4. Thay đổi quy tắc

Theo [STRATEGY_RULES.md mục 9](docs/STRATEGY_RULES.md#9-quy-trình-thay-đổi-quy-tắc): xác định rule ID → đề xuất `PROPOSED` trong DECISIONS (lý do, tác động) → chờ chủ dự án duyệt → cập nhật rule + DECISIONS + OPEN_QUESTIONS.

## 5. Lệnh thường dùng

```powershell
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,mt5]"
pytest
ruff check .
ruff format --check .
```

Ngôn ngữ: giải thích, README, `docs/` bằng tiếng Việt; identifier, tên file, comment, docstring bằng tiếng Anh.

## 6.Chế độ Tối giản Token (Minimal Token Mode)

- Chỉ đọc các tệp tin liên quan.
- Thực hiện trực tiếp các tác vụ.
- Tránh phân tích và giải thích không cần thiết.
- Không tạo báo cáo, bản tóm tắt hoặc tài liệu bàn giao.
- Tuân thủ nghiêm ngặt mọi quy tắc đã được khóa (LOCKED).
- Chạy các kiểm thử cần thiết và khắc phục lỗi.
- Chỉ cập nhật tiến độ công việc hiện có.
- Phản hồi cuối cùng: DONE (Hoàn tất) hoặc BLOCKED (Bị chặn) kèm theo lý do ngắn gọn.