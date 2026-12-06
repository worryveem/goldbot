"""Research lab: fast parametrised search of M15 strategy variants (owner-delegated, 2026-12-06).

The owner delegated the strategy search with a target (win rate >= 34 % at net R:R 1:4, 10-20
trades per month per symbol). This lab re-implements the TL2 structure of ``strategy/tl``
(3-bar body swings, alternating sequence, Dow UP/DOWN/NEUTRAL with Protected HL/LH, A-B-C-D
trendline, arming / reset, closed-bar touch model) in a compact single-pass loop so that a
variant takes seconds instead of minutes, then adds the parameters under test (swing width,
higher-timeframe Dow filter, stop placement, entry type, filters). ``--check`` compares the
baseline with the production replay (lines, touches) to show the re-implementation is
faithful.

Trade model (all variants): fill at the worst price of the entry band, stop below / above the
chosen structure + buffer max(0.25*ATR14, 2*tick), net R:R fixed (TP = entry + rr*(risk +
costs) + costs, so a win is +rr R and a stop is -1 R after fees), taker fee 0.05 % per side +
1 tick slippage per side, stop first when a bar reaches both, no TP on the entry bar, a bar
opening beyond the stop exits at its open, every first touch is an independent trade, trades
still open at the end are excluded. Simulation only: no order, no Telegram, no Binance API
request (data.binance.vision archives only). Production code is not changed.

The best variant found is frozen as ``TRENDLINE_V1`` ("Trendline V1", owner decision
DEC-STRAT-007; research name TL2-30m-H1-Vol). It is a research variant: the bot still runs TL2
(DEC-STRAT-006).

usage: python scripts/18_m15_lab.py [--check] [--symbols BTCUSDT,ETHUSDT]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from gold_forecast.backtest.vision import archive_files, fetch_archives, read_kline_rows
from gold_forecast.config import get_path, load_config
from gold_forecast.market_data.models import Timeframe

TICK = {"BTCUSDT": 0.1, "ETHUSDT": 0.01, "SOLUSDT": 0.01, "XRPUSDT": 0.0001, "BNBUSDT": 0.01}
FEE = 0.0005  # taker fee per side (production backtest default)
SLIP_TICKS = 1
EPS = 1e-9


# -- data -------------------------------------------------------------------------------------
def load_m15(symbol: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    base = load_config()
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol / "15m"
    rows = read_kline_rows(fetch_archives(archive_files(symbol, Timeframe.M15, start, end), cache))
    a = np.array([[float(x) for x in r[:5]] for r in rows])
    idx = pd.to_datetime(a[:, 0].astype("int64"), unit="ms", utc=True)
    f = pd.DataFrame(a[:, 1:5], index=idx, columns=["open", "high", "low", "close"])
    return f[(f.index >= start) & (f.index < end)]


def resample(f: pd.DataFrame, rule: str) -> pd.DataFrame:
    g = f.resample(rule, label="left", closed="left")
    out = pd.DataFrame(
        {"open": g.open.first(), "high": g.high.max(), "low": g.low.min(), "close": g.close.last()}
    )
    return out.dropna()


def atr14(f: pd.DataFrame) -> np.ndarray:
    """SWING-016: simple mean of 14 true ranges."""
    h, lo, c = (f[k].to_numpy() for k in ("high", "low", "close"))
    prev = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.c_[h - lo, np.abs(h - prev), np.abs(lo - prev)], axis=1)
    return pd.Series(tr).rolling(14).mean().to_numpy()


# -- structure (TL2 re-implementation, parametrised) ------------------------------------------
@dataclass
class Swing:
    kind: int  # +1 high, -1 low
    bar: int
    body: float
    wick: float
    conf: int
    label: str = "F"


@dataclass
class Line:
    side: int  # +1 bullish (BUY), -1 bearish (SELL)
    a: Swing
    b: Swing
    c: Swing
    d: int
    status: str = "ACTIVE"  # ACTIVE / WEAKENED; terminal lines are dropped
    armed: tuple | None = None  # (armed bar, half width, atr) of the live approach
    last_touch: int | None = None
    n_approach: int = 0
    n_touch: int = 0

    def value(self, x: float) -> float:
        slope = (self.c.body - self.a.body) / (self.c.bar - self.a.bar)
        return self.a.body + slope * (x - self.a.bar)


@dataclass
class Params:
    width: int = 1  # swing half width in bars (TL2: 1 -> 3-bar swing)
    break_pct: float = 0.001  # TL2-011 close beyond Protected x (1 -+ pct)
    touch_atr: float = 0.10  # band half width = max(touch_atr*ATR14, 2*tick)
    events: str = "touches"  # touches | breaks (entry at the open after the line birth)


@dataclass
class Touch:
    k: int  # bar index of the touch (state read at the close of k - 1)
    side: int
    ref: float  # line price used (hardest inside the bar)
    h: float
    atr: float  # ATR14 at arming
    trend_since: int
    protected: Swing | None
    lows: list  # last sequence lows (Swing) at k - 1, newest last
    highs: list
    line: Line
    approach: int
    n_hh: int  # HH (UP) / LL (DOWN) count since the trend began


class Engine:
    """Single-pass TL2 state machine with closed-bar touch replay (production order)."""

    def __init__(self, f: pd.DataFrame, tick: float, p: Params) -> None:
        self.p, self.tick = p, tick
        o, self.c = f.open.to_numpy(), f.close.to_numpy()
        self.h, self.l = f.high.to_numpy(), f.low.to_numpy()
        self.bh, self.bl = np.maximum(o, self.c), np.minimum(o, self.c)
        self.atr = atr14(f)
        self.n = len(f)
        self.trend = 0
        self.trend_since = -1
        self.n_ext = 0
        self.protected: Swing | None = None
        self.last_inv: int | None = None
        self.seq: list[Swing] = []
        self.lines: dict[int, Line] = {}  # side -> the one non-terminal line
        self.used: set = set()
        self.trend_arr = np.zeros(self.n, dtype=np.int8)
        self.touches: list[Touch] = []
        self.breaks: list[Touch] = []  # line births (close beyond B) in the Dow direction
        self.n_lines = {1: 0, -1: 0}

    def run(self) -> Engine:
        for k in range(self.n):
            if k >= 1:
                self._touches(k)
            self._step(k)
        return self

    # touches of bar k on the state at the close of k - 1
    def _touches(self, k: int) -> None:
        for side, ln in list(self.lines.items()):
            if ln.status != "ACTIVE" or ln.armed is None or side != self.trend:
                continue
            armed_bar, h, atr = ln.armed
            ends = (ln.value(k), ln.value(k + 1))
            if side == 1:
                ref = min(ends)
                hit = self.l[k] <= ref + h + EPS
            else:
                ref = max(ends)
                hit = self.h[k] >= ref - h - EPS
            if not hit:
                continue
            lows = [s for s in self.seq if s.kind == -1][-6:]
            highs = [s for s in self.seq if s.kind == 1][-6:]
            self.touches.append(
                Touch(
                    k,
                    side,
                    ref,
                    h,
                    atr,
                    self.trend_since,
                    self.protected,
                    lows,
                    highs,
                    ln,
                    ln.n_approach,
                    self.n_ext,
                )
            )
            ln.armed = None
            ln.last_touch = k
            ln.n_touch += 1

    def _step(self, i: int) -> None:
        self._invalidation(i)
        self._swings(i)
        self._existing(i)
        self._new_line(1, i)
        self._new_line(-1, i)
        self._arm(i)
        self.trend_arr[i] = self.trend

    def _set_trend(self, t: int, i: int) -> None:
        self.trend, self.trend_since, self.n_ext = t, i, 0

    def _invalidation(self, i: int) -> None:
        p = self.protected
        if p is None or self.trend == 0:
            return
        pct, c = self.p.break_pct, self.c[i]
        broken = (
            (p.body * (1 - pct) - c > EPS) if self.trend == 1 else (c - p.body * (1 + pct) > EPS)
        )
        if not broken:
            return
        old = self.trend
        self._set_trend(0, i)
        self.last_inv = i
        self.protected = None
        self.lines.pop(old, None)

    def _swings(self, i: int) -> None:
        w = self.p.width
        j = i - w
        if j < w:
            return
        bh, bl = self.bh, self.bl
        found = []
        if bh[j] - bh[j - w : j].max() > EPS and bh[j] - bh[j + 1 : i + 1].max() > EPS:
            found.append(Swing(1, j, bh[j], self.h[j], i))
        if bl[j - w : j].min() - bl[j] > EPS and bl[j + 1 : i + 1].min() - bl[j] > EPS:
            found.append(Swing(-1, j, bl[j], self.l[j], i))
        if len(found) == 2 and self.seq and self.seq[-1].kind == 1:
            found.reverse()
        for s in found:
            self._add(s)
            self._evaluate(i)

    def _add(self, s: Swing) -> None:
        seq = self.seq
        if seq and seq[-1].kind == s.kind:
            last = seq[-1]
            more = s.body >= last.body - EPS if s.kind == 1 else s.body <= last.body + EPS
            if not more:
                return
            seq.pop()
        prev = next((x for x in reversed(seq) if x.kind == s.kind), None)
        if prev is None:
            s.label = "F"
        else:
            d = s.body - prev.body
            hi = s.kind == 1
            s.label = (
                ("HH" if hi else "HL") if d > EPS else ("LH" if hi else "LL") if d < -EPS else "E"
            )
        seq.append(s)
        if len(seq) > 400:
            del seq[:100]

    def _latest(self, kind: int) -> int | None:
        for k in range(len(self.seq) - 1, -1, -1):
            if self.seq[k].kind == kind:
                return k
        return None

    def _protection(self, trend: int) -> Swing | None:
        k = self._latest(1 if trend == 1 else -1)
        if k is None or k == 0:
            return None
        return self.seq[k - 1]

    def _evaluate(self, i: int) -> None:
        kh, kl = self._latest(1), self._latest(-1)
        if kh is None or kl is None:
            return
        h, lo = self.seq[kh], self.seq[kl]
        if self.trend == 0:
            completing = max(h.conf, lo.conf)
            if self.last_inv is not None and completing <= self.last_inv:
                return
            if h.label == "HH" and lo.label == "HL":
                self._set_trend(1, i)
            elif h.label == "LH" and lo.label == "LL":
                self._set_trend(-1, i)
            else:
                return
            self.protected = self._protection(self.trend)
            return
        ext = h if self.trend == 1 else lo
        if ext.label == ("HH" if self.trend == 1 else "LL"):
            new = self._protection(self.trend)
            if new is not None and new is not self.protected:
                if self.protected is None or new.bar != self.protected.bar:
                    self.n_ext += 1
                self.protected = new

    def _existing(self, i: int) -> None:
        for side, ln in list(self.lines.items()):
            if self.trend == -side:
                del self.lines[side]
                continue
            if ln.status != "ACTIVE":
                continue
            v = ln.value(i)
            pierced = (v - self.bh[i] > EPS) if side == 1 else (self.bl[i] - v > EPS)
            if pierced:
                ln.status = "WEAKENED"
                ln.armed = None

    def _new_line(self, side: int, i: int) -> None:
        if self.trend == -side:
            return
        kind = -1 if side == 1 else 1
        idx = [
            k for k in range(max(0, len(self.seq) - 4), len(self.seq)) if self.seq[k].kind == kind
        ]
        if len(idx) < 2:
            return
        ka, kc = idx[-2], idx[-1]
        if kc - ka != 2:
            return
        a, b, c = self.seq[ka], self.seq[ka + 1], self.seq[kc]
        key = (side, a.bar, c.bar)
        if key in self.used:
            return
        close = self.c[i]
        if side == 1 and not (c.body - a.body > EPS and close - b.body > EPS):
            return
        if side == -1 and not (a.body - c.body > EPS and b.body - close > EPS):
            return
        self.used.add(key)
        self.lines[side] = Line(side, a, b, c, i)
        if self.trend == side and i + 1 < self.n:
            lows = [s for s in self.seq if s.kind == -1][-6:]
            highs = [s for s in self.seq if s.kind == 1][-6:]
            self.breaks.append(
                Touch(
                    i + 1,
                    side,
                    close,
                    0.0,
                    self.atr[i],
                    self.trend_since,
                    self.protected,
                    lows,
                    highs,
                    self.lines[side],
                    0,
                    self.n_ext,
                )
            )
        self.n_lines[side] += 1

    def _arm(self, i: int) -> None:
        for side, ln in self.lines.items():
            if ln.status != "ACTIVE" or ln.armed is not None:
                continue
            if ln.last_touch is not None and i <= ln.last_touch:
                continue
            atr = self.atr[i]
            if not (math.isfinite(atr) and atr > 0):
                continue
            h = max(self.p.touch_atr * atr, 2 * self.tick)
            v = ln.value(i)
            outside = (self.bl[i] - (v + h) > EPS) if side == 1 else ((v - h) - self.bh[i] > EPS)
            if outside:
                ln.n_approach += 1
                ln.armed = (i, h, atr)


# -- higher timeframe trend -------------------------------------------------------------------
def htf_trend(f15: pd.DataFrame, rule: str, minutes: int, tick: float, p: Params) -> pd.Series:
    """Dow trend of the HTF bars (same engine), indexed by the HTF bar close time."""
    hf = resample(f15, rule)
    e = Engine(hf, tick, p)
    for k in range(e.n):
        e._step(k)
    return pd.Series(e.trend_arr, index=hf.index + pd.Timedelta(minutes=minutes))


def trend_at(series: pd.Series, times: pd.DatetimeIndex) -> np.ndarray:
    """Trend known at ``times`` (last HTF bar closed at or before)."""
    pos = series.index.searchsorted(times, side="right") - 1
    out = np.zeros(len(times), dtype=np.int8)
    ok = pos >= 0
    out[ok] = series.to_numpy()[pos[ok]]
    return out


# -- trades -----------------------------------------------------------------------------------
@dataclass
class Rules:
    rr: float = 4.0
    stop: str = "swing"  # swing | protected | line_c | atr
    stop_atr: float = 2.0  # for stop == atr
    buffer_atr: float = 0.25
    max_sl_atr: float = 4.0
    min_sl_atr: float = 0.0
    min_sl_pct: float = 0.0  # stop distance >= this fraction of the entry price
    atr_pct_min: float = 0.0  # ATR14 / close at the state bar >= this
    vol_ratio_min: float = 0.0  # ATR14 / its 30-day median at the state bar >= this
    htf: tuple = ()  # e.g. ("H1",), ("H4",), ("H1", "H4")
    first_approach_only: bool = False
    max_n_ext: int = 99  # skip when the trend already made more than this many extremes
    min_n_ext: int = 0
    max_hold: int = 0  # bars, 0 = no limit
    line_min_bars: int = 0  # A->C span
    hours: tuple = ()  # allowed UTC hours (empty = all)
    no_weekend: bool = False
    slope_atr: tuple = ()  # (min, max) |line slope| in ATR14 per bar
    entry: str = "line"  # line | confirm (close back beyond the line on the touch bar)
    tag: str = ""


@dataclass
class Trade:
    k: int
    side: int
    entry: float
    sl: float
    tp: float
    r: float
    exit_k: int


@dataclass
class Ctx:
    f: pd.DataFrame
    tick: float
    eng: Engine
    htf: dict = field(default_factory=dict)  # name -> trend array aligned to touches
    atr_med: np.ndarray | None = None  # rolling 30-day median of ATR14 (past bars only)


HTF = {"H1": ("1h", 60), "H4": ("4h", 240), "D1": ("1D", 1440)}


def make_ctx(
    f: pd.DataFrame, tick: float, p: Params, start: pd.Timestamp, htf_p: Params | None = None
) -> Ctx:
    eng = Engine(f, tick, p).run()
    eng.touches = [t for t in eng.touches if f.index[t.k] >= start]
    eng.breaks = [t for t in eng.breaks if f.index[t.k] >= start]
    if p.events == "breaks":
        eng.touches = eng.breaks
    times = f.index[[t.k for t in eng.touches]]  # state time = open of k = close of k - 1
    bar = f.index[1] - f.index[0]
    htf = {}
    for name, (rule, minutes) in HTF.items():
        if pd.Timedelta(minutes=minutes) > bar:
            series = htf_trend(f, rule, minutes, tick, htf_p or Params())
            htf[name] = trend_at(series, times)
    per_day = int(pd.Timedelta(days=1) / bar)
    med = pd.Series(eng.atr).rolling(30 * per_day, min_periods=10 * per_day).median().to_numpy()
    return Ctx(f, tick, eng, htf, med)


def simulate(ctx: Ctx, rules: Rules) -> list[Trade]:
    f, tick, e = ctx.f, ctx.tick, ctx.eng
    h, lo, o, c = e.h, e.l, f.open.to_numpy(), e.c
    trades = []
    hours = f.index.hour
    for n, t in enumerate(e.touches):
        if any(ctx.htf[name][n] != t.side for name in rules.htf):
            continue
        if rules.first_approach_only and t.approach != 1:
            continue
        if not (rules.min_n_ext <= t.n_hh <= rules.max_n_ext):
            continue
        if t.line.c.bar - t.line.a.bar < rules.line_min_bars:
            continue
        if rules.hours and hours[t.k] not in rules.hours:
            continue
        if rules.no_weekend and f.index[t.k].dayofweek >= 5:
            continue
        if rules.slope_atr:
            ln = t.line
            slope = abs(ln.c.body - ln.a.body) / (ln.c.bar - ln.a.bar) / t.atr
            if not rules.slope_atr[0] <= slope <= rules.slope_atr[1]:
                continue
        k, side, atr = t.k, t.side, t.atr
        a_now = e.atr[k - 1]
        if rules.atr_pct_min and not a_now >= rules.atr_pct_min * c[k - 1]:
            continue
        if rules.vol_ratio_min and not a_now >= rules.vol_ratio_min * ctx.atr_med[k - 1]:
            continue
        band_low, band_high = t.ref - t.h, t.ref + t.h
        if rules.entry == "open":
            entry = o[k]
            start_k = k
        elif rules.entry == "confirm":
            # touch bar must close back on the trade side of the line; fill at that close
            if side == 1 and not c[k] > t.ref:
                continue
            if side == -1 and not c[k] < t.ref:
                continue
            entry = c[k]
            start_k = k + 1
        else:
            entry = band_high if side == 1 else band_low
            start_k = k
        buf = max(rules.buffer_atr * atr, 2 * tick)
        if rules.stop == "atr":
            sl = entry - side * rules.stop_atr * atr
        else:
            if rules.stop == "protected":
                cands = [t.protected] if t.protected is not None else []
            elif rules.stop == "line_c":
                cands = [t.line.c]
            else:
                cands = list(reversed(t.lows if side == 1 else t.highs))
                if t.protected is not None:
                    cands.append(t.protected)
            sl = None
            for s in cands:
                lvl = s.wick - side * buf
                if (side == 1 and s.wick < band_low) or (side == -1 and s.wick > band_high):
                    sl = lvl
                    break
            if sl is None:
                continue
        dist = (entry - sl) * side
        if dist <= 0 or dist > rules.max_sl_atr * atr or dist < rules.min_sl_atr * atr:
            continue
        if dist < rules.min_sl_pct * entry:
            continue
        cost = 2 * FEE * entry + 2 * SLIP_TICKS * tick
        unit = dist + cost
        tp = entry + side * (rules.rr * unit + cost)
        r = None
        exit_k = -1
        last = e.n if not rules.max_hold else min(e.n, start_k + rules.max_hold)
        for j in range(start_k, last):
            if side == 1:
                if j > start_k or rules.entry == "confirm":
                    if o[j] <= sl:
                        r = ((o[j] - entry) - cost) / unit
                        exit_k = j
                        break
                    if o[j] >= tp and j > k:
                        r, exit_k = rules.rr, j
                        break
                if lo[j] <= sl:
                    r, exit_k = -1.0, j
                    break
                if j > k and h[j] >= tp:
                    r, exit_k = rules.rr, j
                    break
            else:
                if j > start_k or rules.entry == "confirm":
                    if o[j] >= sl:
                        r = ((entry - o[j]) - cost) / unit
                        exit_k = j
                        break
                    if o[j] <= tp and j > k:
                        r, exit_k = rules.rr, j
                        break
                if h[j] >= sl:
                    r, exit_k = -1.0, j
                    break
                if j > k and lo[j] <= tp:
                    r, exit_k = rules.rr, j
                    break
        if r is None and rules.max_hold and last < e.n:
            j = last - 1
            r = (((c[j] - entry) * side) - cost) / unit
            exit_k = j
        if r is None:
            continue  # open at the end: excluded
        trades.append(Trade(k, side, entry, sl, tp, r, exit_k))
    return trades


def metrics(trades: list[Trade], f: pd.DataFrame, start, end) -> dict:
    def block(ts):
        rs = np.array([t.r for t in ts])
        if len(rs) == 0:
            return {"n": 0}
        wins = int((rs > 0).sum())
        gp, gl = rs[rs > 0].sum(), -rs[rs < 0].sum()
        eq = np.cumsum(rs)
        dd = float(np.max(np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq]))
        return {
            "n": len(rs),
            "wr": round(100 * wins / len(rs), 1),
            "pf": round(gp / gl, 2) if gl > 0 else None,
            "exp": round(float(rs.mean()), 3),
            "net": round(float(rs.sum()), 1),
            "dd": round(dd, 1),
        }

    cut = start + (end - start) * 0.7
    times = f.index
    is_t = [t for t in trades if times[t.k] < cut]
    oos_t = [t for t in trades if times[t.k] >= cut]
    months = pd.Series(1, index=times[[t.k for t in trades]]).resample("MS").sum() if trades else []
    out = {"all": block(trades), "is": block(is_t), "oos": block(oos_t)}
    if len(months):
        full = months.reindex(
            pd.date_range(start.normalize().replace(day=1), end, freq="MS", tz="UTC"), fill_value=0
        )
        full = full[(full.index >= start.normalize().replace(day=1)) & (full.index < end)]
        out["per_month"] = {
            "mean": round(float(full.mean()), 1),
            "min": int(full.min()),
            "max": int(full.max()),
        }
    return out


def fmt(name: str, m: dict) -> str:
    a, i, o = m["all"], m["is"], m["oos"]
    if not a["n"]:
        return f"{name:<46} n=0"
    pm = m.get("per_month", {})
    return (
        f"{name:<46} n={a['n']:>4} wr={a['wr']:>5} pf={a['pf']} exp={a['exp']:>6} "
        f"net={a['net']:>7} dd={a['dd']:>5} | IS wr={i.get('wr')} pf={i.get('pf')} "
        f"| OOS n={o['n']} wr={o.get('wr')} pf={o.get('pf')} "
        f"| /mo {pm.get('mean')} [{pm.get('min')}-{pm.get('max')}]"
    )


# "Trendline V1" (owner name, DEC-STRAT-007; research name TL2-30m-H1-Vol). Frozen: changing
# any value below makes a different variant, never a new Trendline V1.
TRENDLINE_V1 = {
    "timeframe": "30min",
    "params": Params(width=1),
    "rules": Rules(stop="atr", stop_atr=2.5, htf=("H1",), vol_ratio_min=1.0, tag="trendline_v1"),
}
BASELINE = {"timeframe": "15min", "params": Params(width=1), "rules": Rules(tag="tl2_m15_rr4")}
PERIODS = {
    "2025": (pd.Timestamp("2025-01-05", tz="UTC"), pd.Timestamp("2025-12-05", tz="UTC")),
    "2026": (pd.Timestamp("2025-12-05", tz="UTC"), pd.Timestamp("2026-12-05", tz="UTC")),
}
SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT")


def summary(trades: list[Trade], f: pd.DataFrame, a: pd.Timestamp, b: pd.Timestamp) -> dict:
    ts = [t for t in trades if a <= f.index[t.k] < b]
    m = metrics(ts, f, a, b)
    streak = cur = 0
    for t in ts:
        cur = cur + 1 if t.r < 0 else 0
        streak = max(streak, cur)
    events = sorted([(t.k, 1) for t in ts] + [(t.exit_k, -1) for t in ts])
    open_now = most = 0
    for _, d in events:
        open_now += d
        most = max(most, open_now)
    bar_h = (f.index[1] - f.index[0]) / pd.Timedelta(hours=1)
    hold = [(t.exit_k - t.k) * bar_h for t in ts]
    m["max_loss_streak"] = streak
    m["max_concurrent"] = most
    m["median_hold_hours"] = float(np.median(hold)) if hold else None
    return m


def run_setup(setup: dict, symbol: str, rr: float | None = None) -> dict:
    first = min(a for a, _ in PERIODS.values())
    last = max(b for _, b in PERIODS.values())
    f15 = load_m15(symbol, first - pd.Timedelta(days=34), last)
    f = f15 if setup["timeframe"] == "15min" else resample(f15, setup["timeframe"])
    ctx = make_ctx(f, TICK[symbol], setup["params"], first)
    rules = setup["rules"] if rr is None else replace(setup["rules"], rr=rr)
    trades = simulate(ctx, rules)
    return {name: summary(trades, f, a, b) for name, (a, b) in PERIODS.items()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--check", action="store_true", help="baseline counts vs production")
    args = ap.parse_args()
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    if args.check:
        start, end = PERIODS["2026"]
        f = load_m15("BTCUSDT", start, end)  # production starts the machine at the anchor
        e = Engine(f, TICK["BTCUSDT"], Params()).run()
        shares = {int(v): round(float((e.trend_arr == v).mean()) * 100, 1) for v in (-1, 0, 1)}
        print(
            json.dumps(
                {"bars": e.n, "lines": e.n_lines, "touches": len(e.touches), "dow_share": shares}
            )
        )
        return 0
    report: dict = {
        "periods": {k: [str(a), str(b)] for k, (a, b) in PERIODS.items()},
        "trendline_v1": {
            "decision": "DEC-STRAT-007",
            "timeframe": TRENDLINE_V1["timeframe"],
            "params": TRENDLINE_V1["params"].__dict__,
            "rules": TRENDLINE_V1["rules"].__dict__,
        },
        "symbols": {},
    }
    for sym in symbols:
        t0 = time.perf_counter()
        out = {"trendline_v1_rr4": run_setup(TRENDLINE_V1, sym)}
        for rr in (2.0, 3.0):
            out[f"trendline_v1_rr{rr:g}"] = run_setup(TRENDLINE_V1, sym, rr)
        out["tl2_m15_rr4"] = run_setup(BASELINE, sym)
        report["symbols"][sym] = out
        for name, per in out.items():
            for period, m in per.items():
                print(fmt(f"{sym} {name} {period}", m))
        print(f"{sym}: {time.perf_counter() - t0:.1f} s")
    out_dir = get_path(load_config(), "reports_dir") / "backtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "m15_lab_trendline_v1_20250105_20261205.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
