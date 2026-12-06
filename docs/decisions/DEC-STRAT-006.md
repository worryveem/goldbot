# DEC-STRAT-006 — M15 quay lại nguyên bản TL2 đầu tiên (R:R 1:2)

- **Ngày:** 2026-12-06
- **Người quyết định:** chủ dự án: *"thôi được rồi hãy quay lại bản trendline RR 1:2. Nói chung là quay lại bản trendline đó, bản mà 32% winrate ấy, chạy backtest 1 năm để tôi xem"*.
- **Trạng thái:** **LOCKED (chủ dự án)**.
- **Phạm vi:** chỉ khung **M15** (TL2). H1/H4 không đổi.

## 1. Quyết định

M15 dùng lại **nguyên bản** Trendline Strategy V2 của DEC-STRAT-002 (commit `885399b`):

| Rule | Trạng thái |
|---|---|
| TL2-001…020 | Hiệu lực theo văn bản gốc DEC-STRAT-002 (dãy swing xen kẽ, Protected, A-B-C-D, entry chạm đường). |
| TL2-021…024 | WITHDRAWN (DEC-STRAT-005). |
| TL2-025…028 | **WITHDRAWN** (DEC-STRAT-004 rút lại). |
| RISK-004 (R:R net ≥ 2,0), RISK-005, RISK-006, RISK-011, RISK-012 | Áp dụng lại cho M15 như H1/H4: TP 2R, mở rộng tới cản nếu có, tối đa 4R, cản trước 2R thì loại. |

## 2. Code

`configs/strategy.yaml`, `strategy/tl/`, `strategy/risk/engine.py`, `strategy/risk/models.py`, `tests/test_tl_live.py`, `tests/test_tl_strategy.py` được khôi phục **y hệt** commit `885399b` (`RULE_VERSION` TL2-1.0). `scripts/17_m15_entry_compare.py` vẫn chạy được với bản này (entry trendline vs Dow 0,382, cùng luật).

Q-117 đóng (không còn áp dụng). DEC-STRAT-005 bị thay bởi quyết định này.
