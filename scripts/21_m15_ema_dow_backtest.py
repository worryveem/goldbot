"""Research backtest: M15 EMA touch in the Dow direction (owner idea, 2026-12-06).

Owner request: "EMA 55 + dow || EMA 34 + dow. dow tăng mới long. giá chạm EMA rồi long. cứ coi
như EMA như đường trend line. back test 2 năm M15".

The EMA plays the role of the TL2 trendline; everything else is the TL2 lab model of
``scripts/18_m15_lab.py``:
- Dow = the TL2 Dow (3-bar body swings, alternating sequence, UP / DOWN / NEUTRAL, Protected,
  break 0.1 %). Dow UP -> BUY touches only, Dow DOWN -> SELL touches only, NEUTRAL -> none.
- Line value of bar k = EMA(close, N) at the close of bar k - 1 (closed data only).
- Arming / reset like TL2: a closed bar whose body lies wholly beyond the band on the trade
  side (BUY: above EMA + h) arms the side; the next bar reaching the band (BUY: low <= EMA + h)
  is one touch, then the side waits for a new arming. h = max(0.10 x ATR14, 2 x tick) frozen
  at arming.
- Trade model (lab ``simulate``): fill at the worst price of the band, stop = the latest
  sequence swing (BUY: low) whose wick lies beyond the band, minus max(0.25 x ATR14, 2 x tick),
  rejected beyond 4 ATR (variant: stop 2.5 x ATR14); TP at net R:R (win = +rr R after costs);
  taker fee 0.05 % per side + 1 tick slippage per side; stop first when a bar reaches both, no
  TP on the entry bar; every touch is an independent trade; trades open at the end excluded.

Simulation only: no order, no Telegram, no Binance API request (data.binance.vision archives).

usage: python scripts/21_m15_ema_dow_backtest.py [--symbols BTCUSDT] [--start 2024-12-05]
                                                 [--end 2026-12-05]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from gold_forecast.config import get_path, load_config

_spec = importlib.util.spec_from_file_location("m15_lab", Path(__file__).with_name("18_m15_lab.py"))
lab = importlib.util.module_from_spec(_spec)
sys.modules["m15_lab"] = lab
_spec.loader.exec_module(lab)

EPS = lab.EPS
EMAS = (34, 55)
_NO_LINE = SimpleNamespace(a=SimpleNamespace(bar=0), c=SimpleNamespace(bar=0))
RULES = {
    "swing_sl_rr2": lab.Rules(rr=2.0, stop="swing"),
    "swing_sl_rr4": lab.Rules(rr=4.0, stop="swing"),
    "atr2.5_sl_rr2": lab.Rules(rr=2.0, stop="atr", stop_atr=2.5),
    "atr2.5_sl_rr4": lab.Rules(rr=4.0, stop="atr", stop_atr=2.5),
}


def ema_touches(f: pd.DataFrame, tick: float, span: int) -> lab.Engine:
    """TL2 Dow engine whose touches are EMA touches in the Dow direction."""
    e = lab.Engine(f, tick, lab.Params())
    ema = f.close.ewm(span=span, adjust=False).mean().to_numpy()
    armed: dict[int, tuple | None] = {1: None, -1: None}
    approach = {1: 0, -1: 0}
    for k in range(e.n):
        if k >= 1:
            for side in (1, -1):
                if armed[side] is None or e.trend != side:
                    continue
                _, h, atr = armed[side]
                ref = ema[k - 1]
                hit = e.l[k] <= ref + h + EPS if side == 1 else e.h[k] >= ref - h - EPS
                if not hit:
                    continue
                lows = [s for s in e.seq if s.kind == -1][-6:]
                highs = [s for s in e.seq if s.kind == 1][-6:]
                e.touches.append(
                    lab.Touch(
                        k,
                        side,
                        ref,
                        h,
                        atr,
                        e.trend_since,
                        e.protected,
                        lows,
                        highs,
                        _NO_LINE,
                        approach[side],
                        e.n_ext,
                    )
                )
                armed[side] = None
        e._step(k)
        atr = e.atr[k]
        if not (math.isfinite(atr) and atr > 0) or k < span:
            continue
        h = max(0.10 * atr, 2 * tick)
        v = ema[k]
        for side in (1, -1):
            if armed[side] is not None:
                continue
            outside = (e.bl[k] - (v + h) > EPS) if side == 1 else ((v - h) - e.bh[k] > EPS)
            if outside:
                approach[side] += 1
                armed[side] = (k, h, atr)
    return e


def periods(start: pd.Timestamp, end: pd.Timestamp) -> dict[str, tuple]:
    out, a = {}, start
    while a < end:
        b = min(end, a + pd.DateOffset(years=1))
        out[f"{a:%Y-%m-%d}_{b:%Y-%m-%d}"] = (a, b)
        a = b
    out["all"] = (start, end)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbols", default=",".join(lab.SYMBOLS))
    ap.add_argument("--start", default="2024-12-05")
    ap.add_argument("--end", default="2026-12-05")
    args = ap.parse_args()
    start, end = pd.Timestamp(args.start, tz="UTC"), pd.Timestamp(args.end, tz="UTC")
    report: dict = {"start": str(start), "end": str(end), "symbols": {}}
    for sym in [s.strip().upper() for s in args.symbols.split(",") if s.strip()]:
        f = lab.load_m15(sym, start - pd.Timedelta(days=34), end)
        tick = lab.TICK[sym]
        out: dict = {}
        for span in EMAS:
            e = ema_touches(f, tick, span)
            e.touches = [t for t in e.touches if f.index[t.k] >= start]
            ctx = lab.Ctx(f, tick, e)
            for name, rules in RULES.items():
                trades = lab.simulate(ctx, rules)
                key = f"ema{span}_{name}"
                per = {p: lab.summary(trades, f, a, b) for p, (a, b) in periods(start, end).items()}
                for m in per.values():
                    m["touches"] = len(e.touches)
                out[key] = per
                for p, m in per.items():
                    print(lab.fmt(f"{sym} {key} {p}", m), f"| streak {m.get('max_loss_streak')}")
        report["symbols"][sym] = out
    out_dir = get_path(load_config(), "reports_dir") / "backtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"m15_ema_dow_{start:%Y%m%d}_{end:%Y%m%d}.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
