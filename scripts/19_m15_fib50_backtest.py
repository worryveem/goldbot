"""Research backtest: M15 Fibonacci 0.5 pullback entry on the A-B impulse (owner idea, 2026-12-06).

Owner request: "giá hồi về 1/2 cây sóng đẩy là entry luôn ... fibo đo từ A lên B lấy 0.5 là entry,
SL dưới râu nến A, TP 1:4, backtest khung M15 1 năm".

Structure: the TL2 swing sequence of ``scripts/18_m15_lab.py`` (3-bar body swings, alternating
sequence, Dow UP / DOWN / NEUTRAL with Protected). A BUY impulse is a sequence low A followed by
the sequence high B (SELL: high A, low B). When B is confirmed (and, with the Dow filter, the Dow
trend is UP and B is a HH; SELL: DOWN and LL), a limit order is placed at the 0.5 level of the
wick range A -> B, stop 2 ticks beyond the wick of candle A, take profit at net 4R.

Order life: placed at the close of the bar that confirms B, live from the next bar; filled when
a bar trades through the level (fill at the level, or at the open when the bar opens beyond it);
cancelled when the next swing (C) is confirmed, when price trades beyond B, or when the Dow trend
leaves the trade direction (Dow filter only). A higher B (same A) replaces the order. Exits use
the lab model: stop first when a bar reaches both, no TP on the entry bar, a bar opening beyond
the stop exits at its open, open trades at the end are excluded. Costs: taker 0.05 % per side +
1 tick slippage per side unless the variant says otherwise.

Simulation only: no order, no Telegram, no Binance API request (data.binance.vision archives).
Production code is not changed.

usage: python scripts/19_m15_fib50_backtest.py [--symbol BTCUSDT] [--end 2026-12-05] [--days 365]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from gold_forecast.config import get_path, load_config

_spec = importlib.util.spec_from_file_location("m15_lab", Path(__file__).with_name("18_m15_lab.py"))
lab = importlib.util.module_from_spec(_spec)
sys.modules["m15_lab"] = lab
_spec.loader.exec_module(lab)

EPS = lab.EPS
STOP_TICKS = 2


@dataclass(frozen=True)
class Variant:
    name: str
    dow: bool = True  # require the Dow trend in the trade direction (B = HH / LL)
    rr: float = 4.0
    fee_in: float = lab.FEE
    fee_out: float = lab.FEE
    slip_ticks: float = lab.SLIP_TICKS


@dataclass
class Order:
    side: int
    a_bar: int
    b_bar: int
    level: float
    sl: float
    b_wick: float
    placed: int


VARIANTS = (
    Variant("fib50_dow_rr4"),
    Variant("fib50_nodow_rr4", dow=False),
    Variant("fib50_dow_rr4_maker_entry", fee_in=0.0002, slip_ticks=0.5),
    Variant("fib50_dow_rr4_no_costs", fee_in=0.0, fee_out=0.0, slip_ticks=0.0),
    Variant("fib50_dow_rr2", rr=2.0),
    Variant("fib50_dow_rr3", rr=3.0),
)


def _new_order(e: lab.Engine, i: int, v: Variant, tick: float) -> Order | None:
    """Order for the impulse whose B was confirmed at bar ``i`` (None if none)."""
    if len(e.seq) < 2:
        return None
    b, a = e.seq[-1], e.seq[-2]
    if b.conf != i or a.kind != -b.kind:
        return None
    side = 1 if b.kind == 1 else -1
    if v.dow and not (e.trend == side and b.label == ("HH" if side == 1 else "LL")):
        return None
    if (b.wick - a.wick) * side <= 0:
        return None
    level = (a.wick + b.wick) / 2
    sl = a.wick - side * STOP_TICKS * tick
    return Order(side, a.bar, b.bar, level, sl, b.wick, i)


def run(f: pd.DataFrame, tick: float, v: Variant, start: pd.Timestamp) -> list[lab.Trade]:
    e = lab.Engine(f, tick, lab.Params())
    o, h, lo = f.open.to_numpy(), e.h, e.l
    first = int(f.index.searchsorted(start))
    orders: dict[int, Order] = {}
    trades: list[lab.Trade] = []
    for k in range(e.n):
        # 1) fills of bar k on the orders live at the close of k - 1
        if k >= first:
            for side, od in list(orders.items()):
                touched = lo[k] <= od.level + EPS if side == 1 else h[k] >= od.level - EPS
                if not touched:
                    continue
                del orders[side]
                entry = min(o[k], od.level) if side == 1 else max(o[k], od.level)
                t = _trade(k, side, entry, od.sl, v, tick, o, h, lo, e.n)
                if t is not None:
                    trades.append(t)
        # 2) structure at the close of k
        e._step(k)
        # 3) cancellations, then a new / replacing order
        for side, od in list(orders.items()):
            last = e.seq[-1] if e.seq else None
            beyond_b = h[k] > od.b_wick + EPS if side == 1 else lo[k] < od.b_wick - EPS
            next_swing = last is not None and last.kind == -side and last.conf > od.placed
            replaced = last is not None and last.kind == side and last.bar != od.b_bar
            if beyond_b or next_swing or replaced or (v.dow and e.trend != side):
                del orders[side]
        od = _new_order(e, k, v, tick)
        if od is not None and k + 1 < e.n:
            orders[od.side] = od
    return trades


def _trade(k, side, entry, sl, v, tick, o, h, lo, n) -> lab.Trade | None:
    dist = (entry - sl) * side
    if dist <= 0:
        return None  # opened beyond the stop: no trade
    cost = (v.fee_in + v.fee_out) * entry + 2 * v.slip_ticks * tick
    unit = dist + cost
    tp = entry + side * (v.rr * unit + cost)
    for j in range(k, n):
        if j > k:
            if (o[j] - sl) * side <= 0:
                return lab.Trade(k, side, entry, sl, tp, ((o[j] - entry) * side - cost) / unit, j)
            if (o[j] - tp) * side >= 0:
                return lab.Trade(k, side, entry, sl, tp, v.rr, j)
        if (lo[j] - sl if side == 1 else sl - h[j]) <= 0:
            return lab.Trade(k, side, entry, sl, tp, -1.0, j)
        if j > k and (h[j] - tp if side == 1 else tp - lo[j]) >= 0:
            return lab.Trade(k, side, entry, sl, tp, v.rr, j)
    return None  # still open at the end: excluded


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--end", default="2026-12-05")
    ap.add_argument("--days", type=int, default=365)
    args = ap.parse_args()
    sym = args.symbol.upper()
    end = pd.Timestamp(args.end, tz="UTC")
    start = end - pd.Timedelta(days=args.days)
    f = lab.load_m15(sym, start - pd.Timedelta(days=34), end)
    tick = lab.TICK[sym]
    report: dict = {"symbol": sym, "start": str(start), "end": str(end), "variants": {}}
    for v in VARIANTS:
        trades = run(f, tick, v, start)
        m = lab.summary(trades, f, start, end)
        sl_pct = [abs(t.entry - t.sl) / t.entry * 100 for t in trades]
        m["median_sl_pct"] = round(float(np.median(sl_pct)), 3) if sl_pct else None
        m["buy_sell"] = [sum(t.side == 1 for t in trades), sum(t.side == -1 for t in trades)]
        report["variants"][v.name] = {"settings": v.__dict__, "metrics": m}
        print(lab.fmt(v.name, m), f"| sl% {m['median_sl_pct']} | streak {m['max_loss_streak']}")
    out_dir = get_path(load_config(), "reports_dir") / "backtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{sym.lower()}_m15_fib50_{start:%Y%m%d}_{end:%Y%m%d}.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
