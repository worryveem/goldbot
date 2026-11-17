# ENGINEERING RULES

Quy tắc phát triển phần mềm cho Gold Trading Signal Bot. Quy tắc chiến lược nằm ở
[STRATEGY_RULES.md](STRATEGY_RULES.md); file này **không** định nghĩa tham số giao dịch.
Mã quy tắc: `ENG-xx`. Thay đổi một quy tắc ENG cần ghi vào [DECISIONS.md](DECISIONS.md).

Các bất biến dữ liệu thời gian (ENG-20…ENG-29) kế thừa từ giai đoạn nghiên cứu (xem
[CLAUDE.md](../CLAUDE.md) – mục *Time-series invariants*) và vẫn có hiệu lực.

## 1. Ngôn ngữ, công cụ, môi trường

- **ENG-01** Python cho mọi module phân tích và bot. Runtime mục tiêu: Python 3.11 (Windows, vì MetaTrader5 chỉ có wheel Windows). *(Q-090, [DEC-AGENT-001](decisions/DEC-AGENT-001.md): giữ mục tiêu 3.11; Context 02 tạo lại `.venv` 3.11 nếu `py -3.11` có sẵn trước khi đánh dấu DONE; kết quả trên 3.13 chỉ là bằng chứng tạm thời.)*
- **ENG-02** Tái sử dụng hạ tầng hiện có trong package `gold_forecast` khi phù hợp (config, logger, MT5 client, quality, storage, cleaning). Danh sách: [architecture.md](architecture.md) mục 5.
- **ENG-03** Ruff (line length 100, rules `E,F,W,I,B,UP,N,SIM`), `pytest`; mọi file Python trong `src/`, `scripts/`, `app/` có module docstring (đã có test kiểm tra).
- **ENG-04** Dependency nặng hoặc tùy chọn (`MetaTrader5`, `torch`, `streamlit`, thư viện Telegram) import **lazy** trong hàm; module lõi phải import được chỉ với dependency cơ bản.
- **ENG-05** Không thêm Docker, FastAPI, React, database server hay hạ tầng khác khi chủ dự án chưa yêu cầu (lựa chọn storage cho tín hiệu: Q-004).
- **ENG-06** Ngôn ngữ: tài liệu `docs/`, README bằng tiếng Việt; identifier, tên file, comment, docstring bằng tiếng Anh.

## 2. Kiến trúc và giao diện module

- **ENG-10** Tách riêng các tầng: Market Data · Swing Detection · Dow Structure · Trendline · Entry Zone · Risk Management · Signal Engine · Telegram Notification · Backtest/Validation. Mỗi tầng một subpackage, không import vòng. *(Q-008, [DEC-AGENT-001](decisions/DEC-AGENT-001.md): subpackage trong `src/gold_forecast/` – `market_data/`, `strategy/{swing,dow,trendline,levels,entry,risk}/` + `strategy/contracts.py`, `signals/`, `notify/`, `backtest/`, `runtime/`; không đổi tên project trong MVP.)*
- **ENG-11** Giao diện dữ liệu rõ ràng: dataclass bất biến (`frozen=True`) hoặc DataFrame có schema được kiểm tra; không truyền dict tự do giữa các tầng.
- **ENG-12** Logic phân tích là **hàm thuần** trên dữ liệu đầu vào (nến đã đóng + cấu hình) → kết quả xác định; không đọc đồng hồ hệ thống, mạng hay file bên trong logic. I/O nằm ở rìa (scripts, service).
- **ENG-13** Hướng phụ thuộc: Market Data → Swing → Dow → Trendline → Entry → Risk → Signal → Notification. Tầng dưới không biết tầng trên. Telegram chỉ nhận tín hiệu đã hoàn chỉnh, không tính toán chiến lược.
- **ENG-14** Không hardcode tham số giao dịch (độ nhạy swing, buffer, R:R, tolerance chạm trendline...). Tất cả nằm trong file YAML dưới `configs/`, được load thành dict như các config hiện có, và được kiểm tra hợp lệ khi load.
- **ENG-15** Tham số có trạng thái `UNRESOLVED` **không có giá trị mặc định ngầm**: nếu thiếu trong config, code phải báo lỗi rõ ràng, không tự chọn số. Hành vi `PROPOSED` chỉ được bật bằng cờ cấu hình tắt mặc định và phải ghi rule ID trong comment.
- **ENG-16** Mỗi hàm hiện thực một quy tắc chiến lược phải ghi rule ID trong docstring (ví dụ `Implements DOW-02.`) để truy vết.

## 3. Dữ liệu thời gian thực, timestamp, timezone

- **ENG-20** Mọi timestamp là tz-aware **UTC**. MT5 trả giờ *server* của broker; chuyển đổi qua `mt5_client.BrokerClock` (`data.broker_timezone` / `broker_time_offset_hours`), cấu hình `null` thì từ chối thu thập. Xác minh bằng `--check-only` trước khi chuyển đổi. *(Q-092, [DEC-AGENT-001](decisions/DEC-AGENT-001.md): thời gian **tick/quote** từ MT5 cũng là giờ server và đi qua `BrokerClock`; câu "MT5 market timestamps are UTC" của DEC-PACK §5 không được áp dụng.)*
- **ENG-21** `time` = giờ **mở** nến. Một nến H1 mở lúc `t` chỉ được dùng sau `t + 1h` (H4: `t + 4h`).
- **ENG-22** Bỏ nến đang hình thành (`closed_candles_only`). Mọi quyết định yêu cầu "nến đóng cửa" chỉ dùng nến đã đóng.
- **ENG-23** Không forward-fill giá qua cuối tuần / giờ nghỉ. Gap được phát hiện và phân loại (`quality.detect_gaps`), không lấp. Lịch broker (giờ nghỉ hằng ngày, đóng cửa thứ Sáu) lấy từ `configs/base.yaml`.
- **ENG-24** Dữ liệu đầu vào phải được kiểm tra: timestamp trùng (giống hệt → giữ 1; mâu thuẫn → dừng), sai thứ tự (sắp xếp + cảnh báo, hoặc dừng nếu cấu hình yêu cầu), OHLC không hợp lệ, nến chưa đóng, thiếu nến. Không bao giờ sửa giá.
- **ENG-25** Nến H4 có hai nguồn khả dĩ (tải trực tiếp H4 từ MT5 hoặc gộp từ H1); chọn nguồn nào là quyết định kỹ thuật phải ghi vào DECISIONS trước khi dùng, vì ranh giới nến H4 phụ thuộc giờ server của broker. *(Đã quyết định – DEC-PACK §5: H4 tải **trực tiếp** từ broker; kiểm tra lưới H4 theo giờ server, không theo UTC.)*
- **ENG-26** Cửa sổ / lookback đếm theo **số nến**, không theo giờ; khoảng cách thời gian thực phải được tính riêng khi cần.

## 4. Chống look-ahead bias và repainting

- **ENG-30** Mỗi đối tượng phân tích (swing, mốc Protected, trendline, vùng Entry, tín hiệu) lưu tối thiểu: thời điểm sự kiện (ví dụ giờ của nến đỉnh/đáy) **và** thời điểm được xác nhận (`confirmed_at` = giờ đóng của nến cuối cùng cần để xác nhận). Chỉ dùng đối tượng có `confirmed_at <= thời điểm đánh giá`.
- **ENG-31** Kết quả tại thời điểm `T` chỉ phụ thuộc vào nến đóng trước hoặc tại `T`. Bắt buộc có **test cắt dữ liệu**: chạy trên dữ liệu bị cắt tại `T` và trên toàn bộ dữ liệu → mọi đối tượng đã xác nhận tới `T` phải giống hệt nhau.
- **ENG-32** Swing / mốc đã xác nhận là bất biến. Không sửa, xóa hay dời lịch sử khi có dữ liệu mới. Trạng thái "tạm thời" phải được gắn cờ riêng và không bao giờ đi vào quyết định yêu cầu xác nhận.
- **ENG-33** Backtest phải chạy **tuần tự theo thời gian** (event-driven / bar-by-bar) bằng đúng code của engine live, không có nhánh code riêng cho backtest có thể nhìn trước.
- **ENG-34** Không chọn tham số bằng dữ liệu kiểm định cuối; tách in-sample / out-of-sample theo thời gian, không shuffle; tập out-of-sample chỉ dùng một lần để báo cáo (kinh nghiệm từ giai đoạn nghiên cứu: `--retrain-after-test`, walk-forward manifest khóa theo hash).

## 5. Cấu hình và bảo mật

- **ENG-40** Không lưu token Telegram, mật khẩu MT5 hay API key trong Git. Bí mật đọc từ `.env` qua `config.load_env()`; mọi biến mới phải được thêm (rỗng) vào `.env.example`.
- **ENG-41** Không log bí mật (token, mật khẩu), kể cả ở mức DEBUG; che bớt khi cần in cấu hình.
- **ENG-42** Đường dẫn luôn resolve qua `config.get_path()` / `resolve_path()`; không dùng đường dẫn tuyệt đối trong code.
- **ENG-43** Seed mọi thành phần ngẫu nhiên từ `project.random_seed` (nếu có).

## 6. An toàn giao dịch

- **ENG-50** Cấm gọi hàm giao dịch của MT5 (`order_send`, `order_check`, các hàm mở/đóng/sửa vị thế) ở bất kỳ đâu trong repository. Một test tĩnh sẽ quét mã nguồn để thực thi quy tắc này (sẽ thêm ở Context 02).
- **ENG-51** Không thêm khả năng tự động đặt lệnh dưới bất kỳ hình thức nào (kể cả "tắt mặc định").
- **ENG-52** Không thay đổi quyết định `LOCKED` để làm code đơn giản hơn. Yêu cầu chưa rõ → ghi [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md), không tự phát minh quy tắc ảnh hưởng tới tín hiệu.

Các quy tắc ENG-53…ENG-57 có trạng thái **LOCKED** theo [DEC-ARCH-002](decisions/DEC-ARCH-002.md) (2026-11-17; STRATEGY_RULES ARCH-001…ARCH-008). Nguyên tắc là LOCKED; các chi tiết hiện thực do Agent viết thêm (danh sách hàm cụ thể, phần mở rộng file, "backtest không import client MT5", ví dụ kênh cấm) có trạng thái **PROPOSED** – chủ dự án có thể sửa qua DECISIONS, nhưng không được nới lỏng nguyên tắc:

- **ENG-53** MT5 chỉ dùng **đọc dữ liệu**. Chỉ được gọi các hàm kết nối/thông tin/dữ liệu của gói `MetaTrader5` (hiện dùng: `initialize`, `shutdown`, `last_error`, `account_info`, `terminal_info`, `symbol_info`, `symbol_info_tick`, `symbol_select`, `symbols_get`, `copy_rates_range`; các hàm `copy_rates_*` / `copy_ticks_*` cùng loại). Mọi hàm liên quan tới lệnh/vị thế (`order_send`, `order_check`, `order_calc_*`, `orders_*`, `positions_*`, `history_orders_*`, `history_deals_*`) bị cấm (ARCH-001, ARCH-004). Test tĩnh của ENG-50 phải quét toàn repository theo danh sách cấm này.
- **ENG-54** Repository không chứa EA hoặc script MQL4/MQL5 thực hiện giao dịch (`*.mq4`, `*.mq5`, `*.ex4`, `*.ex5` có chức năng lệnh); test tĩnh kiểm tra (ARCH-003). Chỉ báo/script MQL5 chỉ đọc (nếu có) cần chủ dự án duyệt riêng – Q-091. *(Q-091, [DEC-AGENT-001](decisions/DEC-AGENT-001.md): **cho phép** một script/indicator MQL5 **chỉ đọc**, chỉ xuất `iATR` + thời gian nến ra CSV để kiểm thử parity offline (SWING-017); đặt dưới `tools/mql5/` có README; cấm `OrderSend`, `OrderSendAsync`, `CTrade`, `#include <Trade\...>` và mọi hàm Trade/Position/Order – có test tĩnh; giá trị xuất ra không dùng cho tín hiệu live (ENG-55).)*
- **ENG-55** Toàn bộ thuật toán Swing, Dow, Trendline, Entry Zone, SL/TP nằm trong Python, ngoài MT5; không phụ thuộc chỉ báo chạy trong terminal để ra tín hiệu. Giá trị từ MT5 (ví dụ `iATR`) chỉ được dùng làm **tham chiếu kiểm chứng** khi một rule yêu cầu (SWING-002) (ARCH-002).
- **ENG-56** Đầu ra tín hiệu chính thức là Telegram (ARCH-006). Không thêm kênh xuất nào có khả năng chuyển tiếp lệnh tới broker (webhook giao dịch, bridge, copy-trade...).
- **ENG-57** Backtest là mô phỏng trên dữ liệu lịch sử, không kết nối tài khoản giao dịch và không gọi hàm lệnh; mô-đun backtest không import client MT5 (ARCH-007). Mọi đề xuất tự động giao dịch trong tương lai phải đi qua quyết định riêng của chủ dự án (ARCH-008), không được "tắt mặc định" trong code (ENG-51).

## 7. Kiểm thử

- **ENG-60** Mọi thuật toán có test trên **dữ liệu cố định, viết tay** (chuỗi nến nhỏ có kết quả kỳ vọng tính tay). Không tạo dữ liệu giả để "trông như thật", không viết test chỉ để pass.
- **ENG-61** Mỗi quy tắc `LOCKED` được hiện thực phải có ít nhất một test mang rule ID trong tên hoặc docstring, bao gồm trường hợp biên (râu xuyên qua nhưng đóng cửa không phá – DOW-02/DOW-03).
- **ENG-62** Spec test cho hàm chưa hiện thực dùng `xfail(raises=NotImplementedError, strict=True)`; gỡ marker khi hiện thực xong (`xfail_strict = true` toàn cục).
- **ENG-63** MT5 được mock bằng `tests/fakes.py::FakeMT5`; test cần terminal thật đánh dấu `mt5_live`. Telegram được mock; không gửi tin thật trong test.
- **ENG-64** Trước khi bàn giao: chạy `pytest` và `ruff check .` (và `ruff format --check .`), ghi kết quả vào [TEST_REPORT.md](TEST_REPORT.md). Không đánh dấu module hoàn thành khi chưa xác minh.

## 8. Git

- **ENG-70** Agent không tự commit hay push trừ khi chủ dự án yêu cầu. Tài liệu quản trị được lưu trong Git để theo dõi diff.
- **ENG-71** Dữ liệu sinh ra (`*.csv`, `*.parquet`), model, log runtime và `.env` nằm trong `.gitignore`; giữ các file `.gitkeep`.
