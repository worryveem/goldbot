"""Research backtest: Trendline V1 - M1 Execution Replay (owner request, 2026-12-06).

Trendline V1 (DEC-STRAT-007, ``TRENDLINE_V1`` in ``scripts/18_m15_lab.py``) was measured with the
M30 OHLC bar model. This script keeps every rule and parameter of V1 and replaces only the
execution: touches, entry, stop and target are replayed on Binance M1 bars. V1 itself, the lab
and production are not changed.

Three models on the same data (continuous run 2025-01-05 -> 2026-12-05, trades assigned to a
period by touch time, like the lab):
- (a) ``m30``: V1 as frozen (lab ``make_ctx`` + ``simulate``): M30 touch, M30 exits.
- (b) ``m30_entry_m1_exit``: the same touches and entry prices as (a); the entry minute is the
  first M1 bar of the touch bar reaching the M30 band; exits on M1. (b) - (a) = exit model.
- (c) ``m1``: M1 touch detection and M1 exits. (c) - (b) = touch detection / entry price.

Structure engine (all models): the lab TL2 engine on M30 bars aggregated from M15 (3-bar body
swings, Dow, Protected, A-B-C-D lines, WEAKENED / INVALIDATED / SUPERSEDED, arming), updated at
M30 closes only. M1 never confirms a swing or changes a line. In (c) the only feedback from M1
is the touch itself: a touch found by M1 inside M30 bar k replaces the M30 touch step of bar k
(the arming is consumed, ``last_touch = k``, so the earliest new arming is at the close of k + 1,
TL2-019), exactly where the lab consumes an M30 touch.

M1 touch rule (c): for each M1 bar of M30 bar k, with the state of the close of k - 1, the line
is evaluated at the fractional M30 coordinates of the minute start and end (x = k + elapsed /
30 min on the real M30 bar index); BUY uses the lower value, SELL the higher; BUY touches when
low <= line + h, SELL when high >= line - h, h frozen at arming. Entry = BUY band top / SELL
band bottom (lab fill model). The H1 Dow and the volatility filter are read exactly as in the
lab (H1 closed at the M30 bar open, ATR14 / 30-day median at bar k - 1). H1 bars close on M30
bar opens, so the H1 state cannot change inside an M30 bar.

Trade model (unchanged V1): SL = entry -+ 2.5 x ATR14 (M30, at arming), TP at net 4R
(TP = entry + 4 x (risk + cost) + cost, cost = 2 x 0.05 % x entry + 2 ticks); M1 exits: the
entry minute counts the stop, never the target; later minutes: open beyond the stop exits at the
open, open beyond the target at the target, stop first when a minute reaches both; open trades
at the end excluded; no limit on concurrent trades.

Limits: M1 archives hold trade OHLC, not Ask / Bid quotes (low / high are the touch proxy, no
spread); a wick of a few seconds counts as a touch although the bot polls quotes every 30 s;
the band-edge fill is conservative. Simulation only: no order, no Telegram, no Binance REST
request (data.binance.vision archives only).

usage: python scripts/22_trendline_v1_m1_replay.py [--symbols BTCUSDT,ETHUSDT]
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import sys
import time
import zipfile
from dataclasses import dataclass, fields
from pathlib import Path

import numpy as np
import pandas as pd

from gold_forecast.backtest.vision import archive_files, fetch_archives
from gold_forecast.config import get_path, load_config
from gold_forecast.market_data.models import Timeframe

_spec = importlib.util.spec_from_file_location("m15_lab", Path(__file__).with_name("18_m15_lab.py"))
lab = importlib.util.module_from_spec(_spec)
sys.modules["m15_lab"] = lab
_spec.loader.exec_module(lab)

EPS = lab.EPS
BAR = pd.Timedelta(minutes=30)
MINUTE = pd.Timedelta(minutes=1)
BAR_NS = BAR.value
MINUTE_NS = MINUTE.value
MODELS = ("m30", "m30_entry_m1_exit", "m1")
CHUNK = 2048


# -- data -------------------------------------------------------------------------------------
def load_m1(symbol: str, start: pd.Timestamp, end: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    """M1 OHLC ``[start, end)`` from data.binance.vision archives with a data check."""
    raw = get_path(load_config(), "raw_dir") / "binance_vision" / symbol / "1m"
    names = [
        p.replace("/15m/", "/1m/").replace("-15m-", "-1m-")
        for p in archive_files(symbol, Timeframe.M15, start, end)
    ]
    frames = []
    for path in fetch_archives(names, raw):
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                text = archive.read(member).decode("utf-8")
                header = 0 if not text[:1].isdigit() else None
                df = pd.read_csv(io.StringIO(text), header=header, usecols=[0, 1, 2, 3, 4])
                df.columns = ["t", "open", "high", "low", "close"]
                frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    t = df.t.astype("int64")
    df["t"] = np.where(t > 10**14, t // 1000, t)
    dup = df.duplicated("t", keep="last")
    conflict = int(df[df.t.duplicated(keep=False)].drop_duplicates().t.duplicated().sum())
    df = df[~dup].sort_values("t")
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("t"), unit="ms", utc=True)).as_unit("ns")
    df = df.astype("float64")
    df = df[(df.index >= start) & (df.index < end)]
    bad = (df.high < df[["open", "close"]].max(axis=1)) | (
        df.low > df[["open", "close"]].min(axis=1)
    )
    check = {
        "m1_bars": len(df),
        "m1_expected": int((end - start) / MINUTE),
        "m1_missing": int((end - start) / MINUTE) - len(df),
        "m1_duplicates": int(dup.sum()),
        "m1_conflicting_duplicates": conflict,
        "m1_invalid_ohlc": int(bad.sum()),
        "m1_off_grid": int((df.index.asi8 % MINUTE_NS != 0).sum()),
        "m1_non_increasing": int((np.diff(df.index.asi8) <= 0).sum()),
    }
    return df, check


def compare_high_low(coarse: pd.DataFrame, m1: pd.DataFrame, rule: str) -> int:
    """Bars of ``coarse`` whose high / low differ from the aggregated M1 bars."""
    agg = m1.resample(rule, label="left", closed="left").agg({"high": "max", "low": "min"})
    agg.columns = ["high_m1", "low_m1"]
    both = coarse[["high", "low"]].join(agg.dropna(), how="inner")
    return int(
        ((both.high - both.high_m1).abs() > 1e-9).sum()
        + ((both.low - both.low_m1).abs() > 1e-9).sum()
    )


# -- M1 execution helpers ---------------------------------------------------------------------
@dataclass(frozen=True)
class M1:
    t: np.ndarray  # open times, ns
    o: np.ndarray
    h: np.ndarray
    lo: np.ndarray

    @classmethod
    def of(cls, df: pd.DataFrame) -> M1:
        return cls(
            df.index.as_unit("ns").asi8,
            df.open.to_numpy(),
            df.high.to_numpy(),
            df.low.to_numpy(),
        )

    def span(self, t0: int, t1: int) -> tuple[int, int]:
        return int(np.searchsorted(self.t, t0)), int(np.searchsorted(self.t, t1))


def minute_refs(
    line, k: int, bar_open_ns: int, minute_open_ns: np.ndarray, side: int
) -> np.ndarray:
    """Line price used for each minute: the lower (BUY) / higher (SELL) of the minute's ends."""
    x0 = k + (minute_open_ns - bar_open_ns) / BAR_NS
    x1 = x0 + MINUTE_NS / BAR_NS
    v0, v1 = line.value(x0), line.value(x1)
    return np.minimum(v0, v1) if side == 1 else np.maximum(v0, v1)


@dataclass(frozen=True)
class Exit:
    index: int  # M1 index of the exit minute
    r: float
    kind: str  # tp / sl / sl_gap / tp_gap


def exit_on_m1(
    m1: M1,
    j: int,
    side: int,
    entry: float,
    sl: float,
    tp: float,
    unit: float,
    cost: float,
    rr: float,
) -> Exit | None:
    """V1 exit rules replayed from entry minute ``j`` (None = still open at the end)."""
    if (m1.lo[j] <= sl) if side == 1 else (m1.h[j] >= sl):
        return Exit(j, -1.0, "sl")  # entry minute: stop counted, target never
    a, n, size = j + 1, len(m1.t), CHUNK
    while a < n:
        b = min(n, a + size)
        if side == 1:
            hit = (m1.lo[a:b] <= sl) | (m1.h[a:b] >= tp)
        else:
            hit = (m1.h[a:b] >= sl) | (m1.lo[a:b] <= tp)
        if hit.any():
            k = a + int(np.argmax(hit))
            o = m1.o[k]
            if (o - sl) * side <= 0:
                return Exit(k, ((o - entry) * side - cost) / unit, "sl_gap")
            if (o - tp) * side >= 0:
                return Exit(k, rr, "tp_gap")
            if (m1.lo[k] <= sl) if side == 1 else (m1.h[k] >= sl):
                return Exit(k, -1.0, "sl")  # alone, or with the target: stop first
            return Exit(k, rr, "tp")
        a, size = b, size * 2
    return None


# -- M1 touch engine (model c) ----------------------------------------------------------------
class M1Engine(lab.Engine):
    """Lab TL2 engine whose touch step of bar k scans the M1 bars of bar k."""

    def __init__(self, f: pd.DataFrame, tick: float, p, m1: M1) -> None:
        super().__init__(f, tick, p)
        self.m1 = m1
        self.bar_open = f.index.as_unit("ns").asi8
        self.touch_minute: list[int] = []  # M1 index of each touch, parallel to touches

    def _touches(self, k: int) -> None:
        live = [
            (side, ln)
            for side, ln in self.lines.items()
            if ln.status == "ACTIVE" and ln.armed is not None and side == self.trend
        ]
        if not live:
            return
        t0 = self.bar_open[k]
        a, b = self.m1.span(t0, t0 + BAR_NS)
        if a == b:
            return
        found = []
        for side, ln in live:
            _, h, atr = ln.armed
            refs = minute_refs(ln, k, t0, self.m1.t[a:b], side)
            hit = (
                self.m1.lo[a:b] <= refs + h + EPS if side == 1 else self.m1.h[a:b] >= refs - h - EPS
            )
            if hit.any():
                j = int(np.argmax(hit))
                found.append((a + j, side, ln, float(refs[j]), h, atr))
        for minute, side, ln, ref, h, atr in sorted(found, key=lambda x: (x[0], -x[1])):
            lows = [s for s in self.seq if s.kind == -1][-6:]
            highs = [s for s in self.seq if s.kind == 1][-6:]
            self.touches.append(
                lab.Touch(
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
            self.touch_minute.append(minute)
            ln.armed = None
            ln.last_touch = k
            ln.n_touch += 1


# -- plans and trades -------------------------------------------------------------------------
@dataclass(frozen=True)
class Plan:
    key: tuple  # (side, A bar, C bar, approach): setup identity shared by the models
    k: int  # M30 bar of the touch
    side: int
    entry: float
    sl: float
    tp: float
    unit: float
    cost: float


@dataclass(frozen=True)
class Trade:
    plan: Plan
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    r: float
    kind: str


def check_rules(rules) -> None:
    """The plan below implements the V1 rules only; refuse anything else."""
    default = lab.Rules()
    allowed = {"rr", "stop", "stop_atr", "vol_ratio_min", "htf", "tag"}
    for fld in fields(default):
        if fld.name not in allowed and getattr(rules, fld.name) != getattr(default, fld.name):
            raise ValueError(f"unsupported rule {fld.name}={getattr(rules, fld.name)!r}")
    if rules.stop != "atr" or rules.entry != "line":
        raise ValueError("only the Trendline V1 stop / entry model is supported")


def make_plan(
    t, rules, tick: float, htf_side: dict[str, int], atr_prev: float, med_prev: float
) -> Plan | None:
    """Lab ``simulate`` filters and V1 order for one touch (None = filtered out)."""
    if any(htf_side[name] != t.side for name in rules.htf):
        return None
    if rules.vol_ratio_min and not atr_prev >= rules.vol_ratio_min * med_prev:
        return None
    side, atr = t.side, t.atr
    entry = t.ref + t.h if side == 1 else t.ref - t.h
    sl = entry - side * rules.stop_atr * atr
    dist = (entry - sl) * side
    if dist <= 0 or dist > rules.max_sl_atr * atr or dist < rules.min_sl_atr * atr:
        return None
    if dist < rules.min_sl_pct * entry:
        return None
    cost = 2 * lab.FEE * entry + 2 * lab.SLIP_TICKS * tick
    unit = dist + cost
    tp = entry + side * (rules.rr * unit + cost)
    key = (side, t.line.a.bar, t.line.c.bar, t.approach)
    return Plan(key, t.k, side, entry, sl, tp, unit, cost)


def htf_series(f: pd.DataFrame, tick: float) -> dict[str, pd.Series]:
    out = {}
    for name, (rule, minutes) in lab.HTF.items():
        if pd.Timedelta(minutes=minutes) > BAR:
            out[name] = lab.htf_trend(f, rule, minutes, tick, lab.Params())
    return out


def plans_for(touches, f, tick, rules, htf, atr_med, atr) -> list[Plan | None]:
    times = f.index[[t.k for t in touches]]  # state time = open of bar k
    sides = {name: lab.trend_at(s, times) for name, s in htf.items() if name in rules.htf}
    out = []
    for n, t in enumerate(touches):
        hs = {name: int(v[n]) for name, v in sides.items()}
        out.append(make_plan(t, rules, tick, hs, atr[t.k - 1], atr_med[t.k - 1]))
    return out


def m30_trades(ctx, rules, f, plans: list[Plan | None]) -> list[Trade]:
    """Model (a): lab ``simulate`` as is; trades carry the matching plan."""
    by_k = {}
    for p in plans:
        if p is not None:
            by_k.setdefault((p.k, p.side, round(p.entry, 10)), p)
    out = []
    for tr in lab.simulate(ctx, rules):
        p = by_k[(tr.k, tr.side, round(tr.entry, 10))]
        if abs(p.sl - tr.sl) > 1e-9 or abs(p.tp - tr.tp) > 1e-9:
            raise AssertionError("plan does not reproduce the lab order")
        kind = "tp" if tr.r >= rules.rr - 1e-12 else ("sl" if tr.r == -1.0 else "sl_gap")
        out.append(Trade(p, f.index[tr.k], f.index[tr.exit_k], tr.r, kind))
    return out


def m1_trades(plans, minutes, m1: M1, rr: float) -> tuple[list[Trade], int]:
    out, unlocated = [], 0
    for p, j in zip(plans, minutes, strict=True):
        if p is None:
            continue
        if j is None:
            unlocated += 1
            continue
        ex = exit_on_m1(m1, j, p.side, p.entry, p.sl, p.tp, p.unit, p.cost, rr)
        if ex is None:
            continue
        ts = pd.Timestamp(m1.t[j], tz="UTC")
        out.append(Trade(p, ts, pd.Timestamp(m1.t[ex.index], tz="UTC"), ex.r, ex.kind))
    return out, unlocated


def locate_m30_touch(t, bar_open_ns: int, m1: M1) -> int | None:
    """First M1 bar of the M30 touch bar reaching the M30 band (model b)."""
    a, b = m1.span(bar_open_ns, bar_open_ns + BAR_NS)
    if a == b:
        return None
    hit = m1.lo[a:b] <= t.ref + t.h + EPS if t.side == 1 else m1.h[a:b] >= t.ref - t.h - EPS
    return a + int(np.argmax(hit)) if hit.any() else None


# -- statistics -------------------------------------------------------------------------------
def stats(trades: list[Trade], touches: int, a: pd.Timestamp, b: pd.Timestamp) -> dict:
    ts = sorted((t for t in trades if a <= t.entry_time < b), key=lambda t: t.entry_time)
    out: dict = {"touches": touches, "trades": len(ts)}
    if not ts:
        return out
    r = np.array([t.r for t in ts])
    eq = np.cumsum(r)  # entry order, like the V1 lab report
    gp, gl = r[r > 0].sum(), -r[r < 0].sum()
    streak = cur = 0
    for x in r:
        cur = cur + 1 if x < 0 else 0
        streak = max(streak, cur)
    events = sorted([(t.entry_time, 1) for t in ts] + [(t.exit_time, -1) for t in ts])
    open_now = most = 0
    for _, d in events:
        open_now += d
        most = max(most, open_now)
    months = pd.period_range(a, b - pd.Timedelta(seconds=1), freq="M")
    per = pd.Series([t.entry_time.tz_localize(None).to_period("M") for t in ts]).value_counts()
    per = per.reindex(months, fill_value=0)
    kinds = pd.Series([t.kind for t in ts]).value_counts().to_dict()
    out.update(
        {
            "wr": round(float((r > 0).mean()) * 100, 1),
            "pf": round(float(gp / gl), 2) if gl > 0 else None,
            "exp": round(float(r.mean()), 3),
            "net": round(float(r.sum()), 1),
            "dd": round(float(np.max(np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq])), 1),
            "max_loss_streak": streak,
            "max_concurrent": most,
            "median_hold_h": round(
                float(
                    np.median([(t.exit_time - t.entry_time) / pd.Timedelta(hours=1) for t in ts])
                ),
                2,
            ),
            "per_month": round(float(per.mean()), 1),
            "exits": {k: int(v) for k, v in kinds.items()},
        }
    )
    return out


def compare(x: list[Trade], y: list[Trade], a, b) -> dict:
    """Setup-level differences between two models (matched on the setup key)."""

    def index(ts):
        return {t.plan.key: t for t in ts if a <= t.entry_time < b}

    ix, iy = index(x), index(y)
    common = ix.keys() & iy.keys()
    flips = [k for k in common if (ix[k].r > 0) != (iy[k].r > 0)]
    entry_diff = [
        (iy[k].plan.entry - ix[k].plan.entry) * ix[k].plan.side / ix[k].plan.unit for k in common
    ]
    return {
        "common": len(common),
        "only_first": len(ix.keys() - iy.keys()),
        "only_second": len(iy.keys() - ix.keys()),
        "only_first_net_r": round(sum(ix[k].r for k in ix.keys() - iy.keys()), 1),
        "only_second_net_r": round(sum(iy[k].r for k in iy.keys() - ix.keys()), 1),
        "common_net_r_first": round(sum(ix[k].r for k in common), 1),
        "common_net_r_second": round(sum(iy[k].r for k in common), 1),
        "outcome_flips": len(flips),
        "win_to_loss": sum(1 for k in flips if ix[k].r > 0),
        "loss_to_win": sum(1 for k in flips if iy[k].r > 0),
        "median_entry_diff_r": round(float(np.median(entry_diff)), 4) if entry_diff else None,
        "same_touch_bar": sum(1 for k in common if ix[k].plan.k == iy[k].plan.k),
    }


# -- run --------------------------------------------------------------------------------------
def run_symbol(sym: str) -> dict:
    setup = lab.TRENDLINE_V1
    rules = setup["rules"]
    check_rules(rules)
    first = min(a for a, _ in lab.PERIODS.values())
    last = max(b for _, b in lab.PERIODS.values())
    tick = lab.TICK[sym]
    f15 = lab.load_m15(sym, first - pd.Timedelta(days=34), last)
    f = lab.resample(f15, setup["timeframe"])
    m1df, check = load_m1(sym, first, last)
    m1 = M1.of(m1df)
    check["m15_vs_m1_high_low_mismatch"] = compare_high_low(f15, m1df, "15min")
    check["m30_vs_m1_high_low_mismatch"] = compare_high_low(f, m1df, "30min")

    # (a) V1 as frozen
    ctx = lab.make_ctx(f, tick, setup["params"], first)
    htf = htf_series(f, tick)
    plans_a = plans_for(ctx.eng.touches, f, tick, rules, htf, ctx.atr_med, ctx.eng.atr)
    trades_a = m30_trades(ctx, rules, f, plans_a)
    # (b) same touches, M1 exits
    bar_open = f.index.as_unit("ns").asi8
    minutes_b = [locate_m30_touch(t, bar_open[t.k], m1) for t in ctx.eng.touches]
    trades_b, unlocated_b = m1_trades(plans_a, minutes_b, m1, rules.rr)
    # (c) M1 touches and exits
    e = M1Engine(f, tick, setup["params"], m1).run()
    keep = [n for n, t in enumerate(e.touches) if f.index[t.k] >= first]
    touches_c = [e.touches[n] for n in keep]
    minutes_c = [e.touch_minute[n] for n in keep]
    if e.n_lines != ctx.eng.n_lines:
        raise AssertionError("M1 replay changed the M30 line construction")
    plans_c = plans_for(touches_c, f, tick, rules, htf, ctx.atr_med, e.atr)
    trades_c, _ = m1_trades(plans_c, minutes_c, m1, rules.rr)
    check["m30_touch_unlocated_on_m1"] = unlocated_b
    check["lines"] = ctx.eng.n_lines

    out: dict = {"data_check": check}
    trades = {"m30": trades_a, "m30_entry_m1_exit": trades_b, "m1": trades_c}
    touch_times = {
        "m30": f.index[[t.k for t in ctx.eng.touches]],
        "m30_entry_m1_exit": f.index[[t.k for t in ctx.eng.touches]],
        "m1": f.index[[t.k for t in touches_c]],
    }
    for period, (a, b) in {**lab.PERIODS, "all": (first, last)}.items():
        block = {}
        for model in MODELS:
            tt = touch_times[model]
            block[model] = stats(trades[model], int(((tt >= a) & (tt < b)).sum()), a, b)
        block["diff_exit_model_a_vs_b"] = compare(trades_a, trades_b, a, b)
        block["diff_entry_model_b_vs_c"] = compare(trades_b, trades_c, a, b)
        out[period] = block
    lab_ref = lab.summary(lab.simulate(ctx, rules), f, *lab.PERIODS["2026"])["all"]
    out["lab_reference_2026"] = lab_ref
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbols", default=",".join(lab.SYMBOLS))
    args = ap.parse_args()
    report: dict = {
        "trendline_v1": {
            "decision": "DEC-STRAT-007",
            "timeframe": lab.TRENDLINE_V1["timeframe"],
            "params": lab.TRENDLINE_V1["params"].__dict__,
            "rules": lab.TRENDLINE_V1["rules"].__dict__,
        },
        "periods": {k: [str(a), str(b)] for k, (a, b) in lab.PERIODS.items()},
        "models": MODELS,
        "symbols": {},
    }
    for sym in [s.strip().upper() for s in args.symbols.split(",") if s.strip()]:
        t0 = time.perf_counter()
        res = run_symbol(sym)
        report["symbols"][sym] = res
        for period in (*lab.PERIODS, "all"):
            for model in MODELS:
                m = res[period][model]
                print(
                    sym,
                    period,
                    model,
                    json.dumps(
                        {
                            k: m.get(k)
                            for k in (
                                "touches",
                                "trades",
                                "wr",
                                "pf",
                                "exp",
                                "net",
                                "dd",
                                "max_loss_streak",
                                "max_concurrent",
                                "median_hold_h",
                                "per_month",
                                "exits",
                            )
                        }
                    ),
                )
        print(sym, json.dumps(res["data_check"]), f"{time.perf_counter() - t0:.1f} s", flush=True)
    out_dir = get_path(load_config(), "reports_dir") / "backtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "trendline_v1_m1_replay_20250105_20261205.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
