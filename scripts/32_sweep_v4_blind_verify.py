"""Frozen Liquidity Sweep V4 verification: Causality, M1 Replay, 2026 H2 Holdout & 5y Blind-10.

Two frozen systems derived strictly on ``Dev-10`` during ``2022-01 -> 2026-06`` (no changes made
after unlocking holdouts):
  1. ``SWEEP_H4_N60_TIME30``:
     - 10-day (60 H4 bars) high/low liquidity sweep + 2-to-3 bar cluster reclaim.
     - Asymmetric structure (Images 1-4, 11): LONG on 10-day low sweep; SHORT on 10-day high sweep
       ONLY when ``close < EMA200``.
     - Swept-wick SL clamped to ``[0.5 * ATR14, 5.0% of entry]``; hard time exit after 30 H4 bars
       (5 days).
  2. ``SWEEP_H4_N60_V12_STEP48``:
     - Same 10-day asymmetric cluster sweep + ``Volume >= 1.2 * Vol_MA20`` (the indicator shown on
       all 13 reference charts).
     - Swept-wick SL clamped to ``[0.5 * ATR14, 5.0%]``; step trailing exit (lock +0.25R once
       +1.5R reached, trail 2.5 ATR once +2.5R reached, max hold 48 H4 bars = 8 days).

Verification battery (GEN-05 / BT-001..BT-008):
  - ``Dev-10`` full 2022-2026 (unlocking ``2026 H2 (7-11)`` time holdout).
  - ``Blind-10`` full 2022-2026 on 10 completely unseen Binance USD-M symbols never touched in any
    previous round: ``DYDX, EGLD, FLOW, GALA, ICP, KAVA, RUNE, SNX, SUSHI, THETA``.
  - Ground-truth ``M1`` (1-minute) execution replay on ``Core-5`` (2025-2026) checking exact SL,
    trailing stop updates, and time-exit bars.

Costs: taker fee 0.05 % per side + 1 tick slippage per side. Static ``data.binance.vision`` ``1h``
archives only (zero Binance REST API weight). No production code or LOCKED rule is modified.

usage: python scripts/32_sweep_v4_blind_verify.py
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import urllib.error
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from gold_forecast.backtest.vision import archive_files, fetch_archives, read_kline_rows
from gold_forecast.config import get_path, load_config
from gold_forecast.market_data.models import Timeframe

DEV_10 = (
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "BNBUSDT",
    "ADAUSDT",
    "AVAXUSDT",
    "DOGEUSDT",
    "LINKUSDT",
    "LTCUSDT",
)

CORE_5 = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT")

# 10 brand-new Binance USD-M perpetual symbols NEVER touched in any earlier round
BLIND_10 = (
    "DYDXUSDT",
    "EGLDUSDT",
    "FLOWUSDT",
    "GALAUSDT",
    "ICPUSDT",
    "KAVAUSDT",
    "RUNEUSDT",
    "SNXUSDT",
    "SUSHIUSDT",
    "THETAUSDT",
)

TICK = {
    "BTCUSDT": 0.1,
    "ETHUSDT": 0.01,
    "SOLUSDT": 0.01,
    "XRPUSDT": 0.0001,
    "BNBUSDT": 0.01,
    "ADAUSDT": 0.0001,
    "AVAXUSDT": 0.001,
    "DOGEUSDT": 0.00001,
    "LINKUSDT": 0.001,
    "LTCUSDT": 0.01,
    "DYDXUSDT": 0.001,
    "EGLDUSDT": 0.01,
    "FLOWUSDT": 0.001,
    "GALAUSDT": 0.00001,
    "ICPUSDT": 0.001,
    "KAVAUSDT": 0.0001,
    "RUNEUSDT": 0.001,
    "SNXUSDT": 0.001,
    "SUSHIUSDT": 0.0001,
    "THETAUSDT": 0.001,
}

WARMUP_START = pd.Timestamp("2021-09-01", tz="UTC")
EVAL_START = pd.Timestamp("2022-01-01", tz="UTC")
EVAL_END = pd.Timestamp("2026-12-01", tz="UTC")
FEE = 0.0005
SLIP_TICKS = 1.0
EPS = 1e-9

PERIODS = (
    ("2022", pd.Timestamp("2022-01-01", tz="UTC"), pd.Timestamp("2023-01-01", tz="UTC")),
    ("2023", pd.Timestamp("2023-01-01", tz="UTC"), pd.Timestamp("2024-01-01", tz="UTC")),
    ("2024", pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2025-01-01", tz="UTC")),
    ("2025", pd.Timestamp("2025-01-01", tz="UTC"), pd.Timestamp("2026-01-01", tz="UTC")),
    ("2026 H1", pd.Timestamp("2026-01-01", tz="UTC"), pd.Timestamp("2026-07-01", tz="UTC")),
    ("2026 H2 (7-11)", pd.Timestamp("2026-07-01", tz="UTC"), pd.Timestamp("2026-12-01", tz="UTC")),
)


@dataclass(frozen=True)
class FrozenSystem:
    name: str
    lookback: int  # 60 H4 bars = 10 days
    vol_mult: float  # 0.0 or 1.2
    exit_mode: str  # "time" or "step"
    hold_bars: int  # 30 or 48 H4 bars
    cluster_window: int = 3
    min_sl_atr: float = 0.5
    max_sl_pct: float = 0.05


SYSTEMS = (
    FrozenSystem("SWEEP_H4_N60_TIME30", lookback=60, vol_mult=0.0, exit_mode="time", hold_bars=30),
    FrozenSystem(
        "SWEEP_H4_N60_V12_STEP48", lookback=60, vol_mult=1.2, exit_mode="step", hold_bars=48
    ),
)


@dataclass(frozen=True)
class TradeRecord:
    symbol: str
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    side: int
    entry: float
    sl: float
    exit_price: float
    pct_net: float
    r_net: float


def fetch_load_h4(symbol: str) -> pd.DataFrame:
    """Fetch static 1h archives (2021-09..2026-11) from binance.vision and resample to 4h OHLCV."""
    base = load_config()
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol / "1h"
    files = archive_files(symbol, Timeframe.H1, WARMUP_START, EVAL_END)
    paths: list[Path] = []
    for name in files:
        target = cache / Path(name).name
        if not target.is_file():
            try:
                paths.extend(fetch_archives([name], cache))
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    continue  # early warm-up month before listing
                raise
        else:
            paths.append(target)
    rows = read_kline_rows(paths)
    arr = np.array([[float(x) for x in r[:6]] for r in rows], dtype=np.float64)
    idx = pd.to_datetime(arr[:, 0].astype("int64"), unit="ms", utc=True)
    h1 = pd.DataFrame(arr[:, 1:6], index=idx, columns=["open", "high", "low", "close", "volume"])
    h1 = h1[(h1.index >= WARMUP_START) & (h1.index < EVAL_END)]
    g = h1.resample("4h", label="left", closed="left")
    cnt = g.close.count()
    h4 = pd.DataFrame(
        {
            "open": g.open.first(),
            "high": g.high.max(),
            "low": g.low.min(),
            "close": g.close.last(),
            "volume": g.volume.sum(),
        }
    )
    return h4[cnt >= 4].dropna()


def load_m1(symbol: str) -> pd.DataFrame:
    base = load_config()
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol / "1m"
    zips = sorted(cache.glob("*.zip"))
    rows = read_kline_rows(zips)
    arr = np.array([[float(x) for x in r[:5]] for r in rows], dtype=np.float64)
    idx = pd.to_datetime(arr[:, 0].astype("int64"), unit="ms", utc=True)
    return pd.DataFrame(arr[:, 1:5], index=idx, columns=["open", "high", "low", "close"])


def compute_indicators(h4: pd.DataFrame) -> dict[str, np.ndarray]:
    o = h4["open"].to_numpy()
    h = h4["high"].to_numpy()
    lo = h4["low"].to_numpy()
    c = h4["close"].to_numpy()
    v = h4["volume"].to_numpy()
    prev_c = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.c_[h - lo, np.abs(h - prev_c), np.abs(lo - prev_c)], axis=1)
    atr14 = pd.Series(tr).rolling(14).mean().to_numpy()
    vol_ma20 = pd.Series(v).rolling(20).mean().to_numpy()
    ema200 = pd.Series(c).ewm(span=200, adjust=False).mean().to_numpy()
    return {
        "o": o,
        "h": h,
        "l": lo,
        "c": c,
        "v": v,
        "atr": atr14,
        "vol_ma20": vol_ma20,
        "ema200": ema200,
    }


def _sim_h4(
    symbol: str,
    entry_bar: int,
    side: int,
    wick_sl: float,
    ind: dict[str, np.ndarray],
    times: pd.DatetimeIndex,
    tick: float,
    sys_cfg: FrozenSystem,
) -> TradeRecord | None:
    o, h, lo, c, atr = ind["o"], ind["h"], ind["l"], ind["c"], ind["atr"]
    n = len(o)
    if entry_bar >= n - 1:
        return None
    entry = float(o[entry_bar])
    a0 = float(atr[entry_bar - 1])
    if entry <= 0 or not (math.isfinite(a0) and a0 > 0):
        return None
    raw_dist = (entry - wick_sl) * side
    if raw_dist <= 2.0 * tick:
        return None
    dist = min(max(raw_dist, sys_cfg.min_sl_atr * a0), entry * sys_cfg.max_sl_pct)
    sl = entry - side * dist
    cost_px = 2.0 * FEE * entry + 2.0 * SLIP_TICKS * tick
    unit = dist + cost_px

    def _rec(exit_px: float, j: int) -> TradeRecord:
        pnl_px = (exit_px - entry) * side - cost_px
        return TradeRecord(
            symbol=symbol,
            entry_time=times[entry_bar],
            exit_time=times[j] + pd.Timedelta(hours=4),
            side=side,
            entry=entry,
            sl=sl,
            exit_price=exit_px,
            pct_net=100.0 * pnl_px / entry,
            r_net=pnl_px / unit,
        )

    cur_sl = sl
    best = entry
    end_j = min(n - 1, entry_bar + sys_cfg.hold_bars)
    for j in range(entry_bar, end_j + 1):
        if j > entry_bar and (o[j] - cur_sl) * side <= 0:
            return _rec(float(o[j]), j)
        if (lo[j] <= cur_sl + EPS) if side == 1 else (h[j] >= cur_sl - EPS):
            return _rec(cur_sl, j)
        if sys_cfg.exit_mode == "step":
            a = float(atr[j]) if math.isfinite(atr[j]) and atr[j] > 0 else dist
            if side == 1:
                best = max(best, float(h[j]))
                gain = best - entry
                if gain >= 1.5 * dist:
                    cur_sl = max(cur_sl, entry + 0.25 * dist)
                    if gain >= 2.5 * dist:
                        cur_sl = max(cur_sl, best - 2.5 * a)
            else:
                best = min(best, float(lo[j]))
                gain = entry - best
                if gain >= 1.5 * dist:
                    cur_sl = min(cur_sl, entry - 0.25 * dist)
                    if gain >= 2.5 * dist:
                        cur_sl = min(cur_sl, best + 2.5 * a)
    return _rec(float(c[end_j]), end_j)


def _sim_m1(
    symbol: str,
    entry_bar: int,
    side: int,
    wick_sl: float,
    ind: dict[str, np.ndarray],
    times: pd.DatetimeIndex,
    tick: float,
    sys_cfg: FrozenSystem,
    m1_o: np.ndarray,
    m1_h: np.ndarray,
    m1_l: np.ndarray,
    m1_c: np.ndarray,
    m1_ns: np.ndarray,
) -> TradeRecord | None:
    """Ground-truth 1-minute execution replay; SL/trail updates occur strictly at H4 bar closes."""
    o, h, lo, atr = ind["o"], ind["h"], ind["l"], ind["atr"]
    n = len(o)
    if entry_bar >= n - 1:
        return None
    entry_t = times[entry_bar]
    m_start = int(np.searchsorted(m1_ns, entry_t.value, side="left"))
    if m_start >= len(m1_o) or m1_ns[m_start] != entry_t.value:
        return None

    entry = float(m1_o[m_start])
    a0 = float(atr[entry_bar - 1])
    if entry <= 0 or not (math.isfinite(a0) and a0 > 0):
        return None
    raw_dist = (entry - wick_sl) * side
    if raw_dist <= 2.0 * tick:
        return None
    dist = min(max(raw_dist, sys_cfg.min_sl_atr * a0), entry * sys_cfg.max_sl_pct)
    sl = entry - side * dist
    cost_px = 2.0 * FEE * entry + 2.0 * SLIP_TICKS * tick
    unit = dist + cost_px

    def _rec(exit_px: float, m_idx: int) -> TradeRecord:
        pnl_px = (exit_px - entry) * side - cost_px
        exit_t = pd.Timestamp(int(m1_ns[m_idx]), tz="UTC") + pd.Timedelta(minutes=1)
        return TradeRecord(
            symbol=symbol,
            entry_time=entry_t,
            exit_time=exit_t,
            side=side,
            entry=entry,
            sl=sl,
            exit_price=exit_px,
            pct_net=100.0 * pnl_px / entry,
            r_net=pnl_px / unit,
        )

    cur_sl = sl
    best = entry
    end_j = min(n - 1, entry_bar + sys_cfg.hold_bars)
    for j in range(entry_bar, end_j + 1):
        bar_start_ns = times[j].value
        bar_end_ns = (times[j] + pd.Timedelta(hours=4)).value
        m0 = int(np.searchsorted(m1_ns, bar_start_ns, side="left"))
        m1_end = int(np.searchsorted(m1_ns, bar_end_ns, side="left"))
        for m in range(m0, m1_end):
            if m > m_start and (m1_o[m] - cur_sl) * side <= 0:
                return _rec(float(m1_o[m]), m)
            if (m1_l[m] <= cur_sl + EPS) if side == 1 else (m1_h[m] >= cur_sl - EPS):
                return _rec(cur_sl, m)
        if sys_cfg.exit_mode == "step":
            a = float(atr[j]) if math.isfinite(atr[j]) and atr[j] > 0 else dist
            if side == 1:
                best = max(best, float(h[j]))
                gain = best - entry
                if gain >= 1.5 * dist:
                    cur_sl = max(cur_sl, entry + 0.25 * dist)
                    if gain >= 2.5 * dist:
                        cur_sl = max(cur_sl, best - 2.5 * a)
            else:
                best = min(best, float(lo[j]))
                gain = entry - best
                if gain >= 1.5 * dist:
                    cur_sl = min(cur_sl, entry - 0.25 * dist)
                    if gain >= 2.5 * dist:
                        cur_sl = min(cur_sl, best + 2.5 * a)

    last_end_ns = (times[end_j] + pd.Timedelta(hours=4)).value
    m_close = int(np.searchsorted(m1_ns, last_end_ns, side="left")) - 1
    if m_close < m_start or m_close >= len(m1_c):
        return None
    return _rec(float(m1_c[m_close]), m_close)


def run_frozen_system(
    symbol: str,
    h4: pd.DataFrame,
    sys_cfg: FrozenSystem,
    *,
    eval_start: pd.Timestamp = EVAL_START,
    m1_frame: pd.DataFrame | None = None,
) -> list[TradeRecord]:
    """Run one frozen system causally on ``h4`` (with optional ground-truth ``m1_frame`` replay)."""
    ind = compute_indicators(h4)
    o, h, lo, c, v = ind["o"], ind["h"], ind["l"], ind["c"], ind["v"]
    atr, vma, ema200 = ind["atr"], ind["vol_ma20"], ind["ema200"]
    times = h4.index
    n = len(h4)
    first_eval = int(times.searchsorted(eval_start))
    tick = TICK[symbol]

    lb = sys_cfg.lookback
    prev_hi = pd.Series(h).shift(1).rolling(lb).max().to_numpy()
    prev_lo = pd.Series(lo).shift(1).rolling(lb).min().to_numpy()
    vol_ratio = np.divide(v, vma, out=np.zeros_like(v), where=np.isfinite(vma) & (vma > 0))

    m1_arrs = None
    if m1_frame is not None:
        m1_arrs = (
            m1_frame["open"].to_numpy(),
            m1_frame["high"].to_numpy(),
            m1_frame["low"].to_numpy(),
            m1_frame["close"].to_numpy(),
            m1_frame.index.as_unit("ns").asi8,
        )

    trades: list[TradeRecord] = []
    cooldown_ns = -1
    pending: dict[int, tuple[int, float, float, float, float]] = {}

    for i in range(max(lb + 2, 205), n - 2):
        if not (math.isfinite(atr[i]) and atr[i] > 0):
            continue
        bar_close_ns = (times[i] + pd.Timedelta(hours=4)).value

        for side, (s_bar, lvl, ext_w, b_edge, max_vr) in list(pending.items()):
            if i - s_bar > sys_cfg.cluster_window:
                del pending[side]
                continue
            cur_vr = max(max_vr, float(vol_ratio[i]))
            if side == 1:
                if lo[i] < ext_w:
                    ext_w = float(lo[i])
                    b_edge = float(max(o[i], c[i]))
                    pending[side] = (s_bar, lvl, ext_w, b_edge, cur_vr)
                    continue
                ok = c[i] > lvl + EPS and c[i] > b_edge + EPS and c[i] > o[i] + EPS
            else:
                if h[i] > ext_w:
                    ext_w = float(h[i])
                    b_edge = float(min(o[i], c[i]))
                    pending[side] = (s_bar, lvl, ext_w, b_edge, cur_vr)
                    continue
                ok = c[i] < lvl - EPS and c[i] < b_edge - EPS and c[i] < o[i] - EPS

            if ok:
                del pending[side]
                if i < first_eval or bar_close_ns < cooldown_ns or cur_vr < sys_cfg.vol_mult:
                    continue
                if side == -1 and c[i] >= ema200[i]:
                    continue
                wick_sl = ext_w - side * max(0.15 * atr[i], 2.0 * tick)
                if m1_arrs is None:
                    tr = _sim_h4(symbol, i + 1, side, wick_sl, ind, times, tick, sys_cfg)
                else:
                    tr = _sim_m1(symbol, i + 1, side, wick_sl, ind, times, tick, sys_cfg, *m1_arrs)
                if tr is not None:
                    trades.append(tr)
                    cooldown_ns = tr.exit_time.value

        if bar_close_ns < cooldown_ns:
            continue

        if math.isfinite(prev_lo[i]) and lo[i] < prev_lo[i] - EPS and 1 not in pending:
            pending[1] = (
                i,
                float(prev_lo[i]),
                float(lo[i]),
                float(max(o[i], c[i])),
                float(vol_ratio[i]),
            )

        if math.isfinite(prev_hi[i]) and h[i] > prev_hi[i] - EPS and -1 not in pending:
            pending[-1] = (
                i,
                float(prev_hi[i]),
                float(h[i]),
                float(min(o[i], c[i])),
                float(vol_ratio[i]),
            )

    return trades


def compute_period_stats(trades: list[TradeRecord], weeks: float) -> dict:
    n = len(trades)
    if n == 0:
        return {
            "trades": 0,
            "mean_pct": 0.0,
            "t_pct": 0.0,
            "median_pct": 0.0,
            "mean_r": 0.0,
            "t_r": 0.0,
            "wr_pct": 0.0,
            "worst_pct": 0.0,
            "best_pct": 0.0,
            "realized_rr": 0.0,
            "pf": 0.0,
            "net_r": 0.0,
            "max_dd_r": 0.0,
            "trades_per_week": 0.0,
        }
    ordered = sorted(trades, key=lambda x: x.exit_time)
    pcts = np.array([t.pct_net for t in ordered], dtype=np.float64)
    rs = np.array([t.r_net for t in ordered], dtype=np.float64)

    mp, sp = float(pcts.mean()), float(pcts.std(ddof=1)) if n > 1 else 0.0
    mr, sr = float(rs.mean()), float(rs.std(ddof=1)) if n > 1 else 0.0
    tp = mp / (sp / math.sqrt(n)) if sp > 0 else 0.0
    tr = mr / (sr / math.sqrt(n)) if sr > 0 else 0.0

    wins_r = rs[rs > 0]
    losses_r = rs[rs < 0]
    avg_win = float(wins_r.mean()) if len(wins_r) else 0.0
    avg_loss = float(-losses_r.mean()) if len(losses_r) else 0.0
    rr = (avg_win / avg_loss) if avg_loss > 0 else 0.0

    gw, gl = float(wins_r.sum()), float(-losses_r.sum())
    pf = (gw / gl) if gl > 0 else (99.0 if gw > 0 else 0.0)
    eq = np.cumsum(rs)
    peaks = np.maximum.accumulate(np.r_[0.0, eq])[:-1]
    dd = float(np.max(np.maximum(0.0, peaks - eq)))
    return {
        "trades": n,
        "mean_pct": round(mp, 2),
        "t_pct": round(tp, 2),
        "median_pct": round(float(np.median(pcts)), 2),
        "mean_r": round(mr, 3),
        "t_r": round(tr, 2),
        "wr_pct": round(100.0 * len(wins_r) / n, 1),
        "worst_pct": round(float(pcts.min()), 1),
        "best_pct": round(float(pcts.max()), 1),
        "realized_rr": round(rr, 2),
        "pf": round(pf, 2),
        "net_r": round(float(rs.sum()), 1),
        "max_dd_r": round(dd, 1),
        "trades_per_week": round(n / weeks, 2) if weeks > 0 else 0.0,
    }


def evaluate_universe(
    label: str, symbols: tuple[str, ...], h4_map: dict[str, pd.DataFrame]
) -> dict[str, dict]:
    total_weeks = (EVAL_END - EVAL_START).days / 7.0
    out: dict[str, dict] = {}
    for sys_cfg in SYSTEMS:
        all_t: list[TradeRecord] = []
        per_sym: dict[str, dict] = {}
        pos_syms = 0
        for sym in symbols:
            ts = run_frozen_system(sym, h4_map[sym], sys_cfg, eval_start=EVAL_START)
            all_t.extend(ts)
            sm = compute_period_stats(ts, total_weeks)
            if sm["net_r"] > 0:
                pos_syms += 1
            per_sym[sym] = sm

        per_period: dict[str, dict] = {}
        for plbl, ps, pe in PERIODS:
            sub = [t for t in all_t if ps <= t.entry_time < pe]
            per_period[plbl] = compute_period_stats(sub, (pe - ps).days / 7.0)
        tot = compute_period_stats(all_t, total_weeks)
        out[sys_cfg.name] = {
            "periods": per_period,
            "total": tot,
            "positive_symbols": f"{pos_syms}/{len(symbols)}",
            "per_symbol": per_sym,
        }

        print(f"\n================ {label} | {sys_cfg.name} ================")
        hdr = (
            f"{'Giai doan':<15} | {'Lenh':>4} | {'Lai TB % (t)':>15} | {'Lai TB R (t)':>15} | "
            f"{'Med %':>7} | {'WR%':>5} | {'Te/Tot %':>15} | {'NetR':>7} | {'DD_R':>5}"
        )
        print(hdr)
        print("-" * len(hdr))
        for plbl, _, _ in PERIODS:
            st = per_period[plbl]
            print(
                f"{plbl:<15} | {st['trades']:>4} | "
                f"{st['mean_pct']:>+6.2f}% ({st['t_pct']:>+5.2f}) | "
                f"{st['mean_r']:>+6.3f}R ({st['t_r']:>+5.2f}) | "
                f"{st['median_pct']:>+6.2f}% | {st['wr_pct']:>5.1f} | "
                f"{st['worst_pct']:>+6.1f}%/{st['best_pct']:>+6.1f}% | "
                f"{st['net_r']:>+7.1f} | {st['max_dd_r']:>5.1f}"
            )
        print("-" * len(hdr))
        print(
            f"{'TONG (2022-26)':<15} | {tot['trades']:>4} | "
            f"{tot['mean_pct']:>+6.2f}% ({tot['t_pct']:>+5.2f}) | "
            f"{tot['mean_r']:>+6.3f}R ({tot['t_r']:>+5.2f}) | "
            f"{tot['median_pct']:>+6.2f}% | {tot['wr_pct']:>5.1f} | "
            f"{tot['worst_pct']:>+6.1f}%/{tot['best_pct']:>+6.1f}% | "
            f"{tot['net_r']:>+7.1f} | {tot['max_dd_r']:>5.1f}"
        )
        print(
            f"Summary -> Tong lenh: {tot['trades']} | WR: {tot['wr_pct']:.1f}% | "
            f"RR thuc te: 1:{tot['realized_rr']:.2f} | PF: {tot['pf']:.2f} | "
            f"TB lenh/tuan (10 ma): {tot['trades_per_week']:.2f} "
            f"({tot['trades_per_week'] / len(symbols):.2f}/ma) | Max DD: {tot['max_dd_r']:.1f}R | "
            f"Ma duong: {pos_syms}/{len(symbols)}"
        )
        print("Per symbol NetR:", {s: per_sym[s]["net_r"] for s in symbols})

    return out


def verify_m1_core5(h4_map: dict[str, pd.DataFrame]) -> dict[str, dict]:
    m1_start = pd.Timestamp("2025-01-01", tz="UTC")
    weeks = (EVAL_END - m1_start).days / 7.0
    m1_map = {sym: load_m1(sym) for sym in CORE_5}
    out: dict[str, dict] = {}
    print("\n================ GROUND-TRUTH M1 REPLAY CHECK ON CORE-5 (2025-2026) ================")
    for sys_cfg in SYSTEMS:
        h4_t: list[TradeRecord] = []
        m1_t: list[TradeRecord] = []
        for sym in CORE_5:
            h4_t.extend(run_frozen_system(sym, h4_map[sym], sys_cfg, eval_start=m1_start))
            m1_t.extend(
                run_frozen_system(
                    sym, h4_map[sym], sys_cfg, eval_start=m1_start, m1_frame=m1_map[sym]
                )
            )
        sh = compute_period_stats(h4_t, weeks)
        sm = compute_period_stats(m1_t, weeks)
        out[sys_cfg.name] = {"h4_bar": sh, "m1_replay": sm}
        print(
            f"{sys_cfg.name:<26} | H4: n={sh['trades']} WR={sh['wr_pct']}% PF={sh['pf']} "
            f"NetR={sh['net_r']:+.1f} DD={sh['max_dd_r']}R | "
            f"M1: n={sm['trades']} WR={sm['wr_pct']}% PF={sm['pf']} "
            f"NetR={sm['net_r']:+.1f} DD={sm['max_dd_r']}R"
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default="artifacts/reports/backtest/liquidity_sweep_v4_blind10_2022_2026.json",
        help="Output JSON report path",
    )
    args = parser.parse_args()

    all_syms = DEV_10 + BLIND_10
    print(
        f"Loading / fetching 5y 1h->4h OHLCV for {len(all_syms)} symbols (static binance.vision)..."
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        h4_map = dict(zip(all_syms, pool.map(fetch_load_h4, all_syms), strict=True))

    dev_res = evaluate_universe("DEV-10 (2022-2026, incl. unlocked 2026 H2)", DEV_10, h4_map)
    blind_res = evaluate_universe("BLIND-10 (10 UNSEEN SYMBOLS, 2022-2026)", BLIND_10, h4_map)
    m1_res = verify_m1_core5(h4_map)

    payload = {
        "dev_10": dev_res,
        "blind_10": blind_res,
        "core_5_m1_replay": m1_res,
        "dev_symbols": list(DEV_10),
        "blind_symbols": list(BLIND_10),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved full JSON report -> {out_path}")


if __name__ == "__main__":
    main()
