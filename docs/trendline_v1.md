# Trendline V1 – chế độ M30 của bot

Tài liệu này hướng dẫn chế độ `--timeframe M30` của bot tín hiệu. Chế độ này chạy **Trendline V1**:

- đặc tả đóng băng ở [DEC-STRAT-007](decisions/DEC-STRAT-007.md);
- quyết định triển khai ở [DEC-STRAT-008](decisions/DEC-STRAT-008.md);
- luật TLV1-001…010 ở [STRATEGY_RULES §8.6](STRATEGY_RULES.md).

Bot chỉ gửi tín hiệu: không đặt lệnh, không có auto-trading (ARCH-001…008).

## 1. Chiến lược

| Bước | Trendline V1 |
|---|---|
| Nến | M30 Binance USDⓈ-M, chỉ dùng nến đã đóng |
| Cấu trúc | TL2 nguyên bản trên M30: swing thân 3 nến, dãy xen kẽ, Dow UP/DOWN/NEUTRAL, Protected, break 0,1 %, đường A-B-C-D, arming / reset |
| Điểm vào | Giá realtime chạm dải của đường ACTIVE cùng chiều Dow M30: BUY theo Ask, SELL theo Bid. Dải = max(0,10 × ATR14, 2 × spread, 2 × tick) |
| Lọc 1 | Dow H1 cùng chiều. H1 dựng từ hai nến M30 đã đóng của cùng giờ, không gọi thêm API |
| Lọc 2 | ATR14 nến M30 trạng thái ≥ trung vị ATR14 của 30 ngày (cần ít nhất 10 ngày) |
| SL | Giá vào xấu nhất ∓ 2,5 × ATR14 lúc arming |
| TP | Net 4R sau phí 0,05 %/chiều + trượt giá 1 tick/chiều: thắng +4R, thua −1R; WR hòa vốn khoảng 20 % |
| Số lệnh | Không giới hạn lệnh mở; mỗi lần chạm đầu của một arming là một tín hiệu |

Lần chạm bị lọc vẫn được ghi là REJECTED và dùng hết lần arming đó, giống backtest. Lần arming sau cần một nến reset (TL2-019).

Kiểm tra an toàn được giữ:

- quote cũ hơn `quote.max_age_seconds`;
- dữ liệu lỗi hoặc thiếu nến;
- spread > 0,15 ATR;
- phí chưa cấu hình (`risk.fees`);
- SL > 4 ATR.

Các luật không dùng cho M30: cản trước 2R, TP_2R / mở rộng, SL/TP đã chạm trước lúc vào.

## 2. Kết quả backtest bằng code production

Lệnh: `python scripts/24_trendline_v1_backtest.py`.

- Dữ liệu: data.binance.vision 30m, không tốn API weight.
- Mô hình nến đóng, phí 0,05 %/chiều.
- Báo cáo: `artifacts/reports/backtest/trendline_v1_production_20250105_20261205.json`.

| Mã | 2025 | 2026 | Cả kỳ 2025-01 → 2026-12 |
|---|---|---|---|
| BTCUSDT | 155 lệnh, WR 25,8 %, +45R | 157 lệnh, WR 31,8 %, +93R | 312 lệnh, WR 28,9 %, PF 1,62, +138R, DD 50R |
| ETHUSDT | 175 lệnh, WR 25,1 %, +45R | 156 lệnh, WR 23,7 %, +29R | 331 lệnh, WR 24,5 %, PF 1,30, +74R, DD 41R |

Số liệu trùng với bản nghiên cứu (lab), tức code của bot tái tạo đúng Trendline V1. Mỗi mã khoảng 14 tín hiệu/tháng. Khoảng một nửa số tháng là tháng âm (xem Prompt 35). Kết quả quá khứ không bảo đảm lợi nhuận.

## 3. Vận hành

Cùng lúc chỉ chạy **một** bot (H1, M15 hoặc M30), vì mọi bot dùng chung IP Binance. Binance từng chặn IP này (418).

```powershell
# 1. Kiểm tra offline (không mạng): manifest, phí, quote, Telegram, store
python scripts/12_paper_run.py --timeframe M30 --check-only

# 2. Tạo manifest M30 cho các mã trendline_v1.symbols (hiện BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT) (gọi Binance public, chỉ đọc)
#    Mốc nên cách hiện tại >= 30 ngày để trung vị ATR đủ dữ liệu; manifest có rồi thì không ghi đè
python scripts/12_paper_run.py --provision-m30 2026-11-01T00:00Z

# 3. Chạy (chỉ ghi quyết định, không gửi Telegram)
python scripts/12_paper_run.py --timeframe M30
#    Gửi Telegram: chỉ khi chủ dự án bật telegram.enabled: true trong configs/notify.yaml
python scripts/12_paper_run.py --timeframe M30 --send
#    Dừng sau tin Telegram đầu tiên
python scripts/12_paper_run.py --timeframe M30 --send --stop-after-sent 1
```

- `--symbol ETHUSDT`: chỉ chạy hoặc chỉ provision một mã.
- `--once`: chạy một chu kỳ.
- Dashboard: thêm `M30` vào `management.ui.bots` trong `configs/management.yaml` để hiện thẻ M30, có nút Bật / Tắt. Docker: `GOLDBOT_AUTOSTART=M30` hoặc `M30:send`.

Thư mục:

| Nội dung | Đường dẫn |
|---|---|
| Manifest | `data/paper/manifests/<mã>_m30.json`, spec `<mã>.symbol.json` |
| Khóa tiến trình | `data/signals/m30/paper_run.lock` |
| Ledger tín hiệu, Telegram store | `data/signals/m30/<mã>/` |
| Snapshot đường (dashboard) | `data/runtime/m30/<mã>/trendlines.json`. Đường đã lưu bị vẽ lại thì bot chặn mã đó (fail closed) |
| Heartbeat, yêu cầu dừng | `data/runtime/m30/` |

Mỗi 30 giây, với mỗi mã, bot đọc:

1. quote;
2. nến M30 đóng gần nhất;
3. toàn bộ nến M30 từ mốc manifest.

Với mốc 1 tháng, weight khoảng 16 mỗi mã mỗi 30 giây, tức khoảng 170/phút cho 5 mã, giới hạn của Binance là 2 400/phút. Lịch sử càng dài thì weight càng tăng.

## 4. Code

| Phần | File |
|---|---|
| Cấu hình | `configs/strategy.yaml` mục `trendline_v1`; `strategy/tlv1/settings.py` |
| Engine | `strategy/tlv1/engine.py`: `analyze_tlv1`, `h1_from_m30`, `TlV1RunResult`, `replay_tlv1_bar_touches` |
| Risk | `strategy/tlv1/risk.py`: `TlV1RiskEngine`, dùng lại `TlRiskEngine`, thay bước giá |
| Live | `runtime/tlv1_live.py`; `scripts/12_paper_run.py` (`run_m30`, `provision_m30`, `check_only_m30`) |
| Backtest | `backtest/trendline_v1.py`; `scripts/24_trendline_v1_backtest.py` |
| Test | `tests/test_trendline_v1.py` |

## 5. Chưa kiểm chứng

- Entry realtime trên bot thật (backtest dùng nến đóng). Replay M1 ở Prompt 35 cho kết quả gần như nhau.
- Phí thật, trượt giá thật, độ trễ quote.
- Các diễn giải của agent (Q-120).
