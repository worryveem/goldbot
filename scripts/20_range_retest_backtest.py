"""Research backtest: RANGE_RETEST (owner spec, 2026-12-06) on Binance USDⓈ-M M15 + M1 archives.

The owner asked for a backtest before any bot integration ("backtest trước nhé chưa code triển
khai bot"). Nothing here touches the bot, the Trendline strategy, Telegram or the live feed.

Rules (owner spec):
- Range = the 16 consecutive closed M15 bars directly before the breakout bar. Upper = highest
  body high (max(open, close)), Lower = lowest body low (min(open, close)); wicks never set the
  boundaries. Valid only when Upper - Lower <= 2 x ATR14 (SWING-016: simple mean of 14 true
  ranges), ATR read at the last range bar.
- Breakout: an M15 close strictly above Upper (BUY) / below Lower (SELL). The breakout bar is
  not part of the range. Boundaries freeze at the breakout close.
- Retest: from the breakout close on, the first realtime price at or beyond the frozen boundary
  (BUY: price <= Upper, SELL: price >= Lower) is the signal; entry = that price. One signal per
  breakout. No confirmation candle, no other filter.
- SL = lowest wick low (BUY) / highest wick high (SELL) of the 16 range bars;
  TP = entry +- 2 x |entry - SL| (R:R 1:2 on price, fixed).

Interpretations (agent, to be confirmed by the owner):
- I1 "Nến breakout không được tính vào 16 nến tạo range" + "không phát tín hiệu trùng": a range
  window may not contain an earlier breakout bar, so one move does not stack breakouts on
  consecutive bars. Variant ``stacked_ranges`` drops this rule.
- I2 the spec gives no expiry: a pending retest waits until it happens. Variants
  ``expiry_4h`` / ``expiry_24h`` show the effect of an expiry (not in the spec).
- I3 several breakouts may wait at the same time; each is its own setup.

Execution model (M1, never the M15 bar):
- watching starts with the first M1 bar opening at or after the breakout close;
- trigger = first M1 bar whose low <= Upper (BUY) / high >= Lower (SELL); entry = the boundary,
  or the M1 open when the bar opens beyond it (gap through the boundary);
- trigger bar: SL counted if reached, TP never (order inside the bar unknown);
- later bars: SL and TP in the same M1 bar -> SL (conservative), unless the bar opens beyond
  TP; a bar opening beyond SL exits at its open, beyond TP at TP (BT-003);
- trades still open at the end are excluded; each signal is an independent trade;
- costs from ``configs/strategy.yaml`` ``risk``: fee rate of price per side (Binance taker
  0.05 %) + ``slippage_ticks_per_side`` ticks per side. Net R = (price PnL - costs) / |entry -
  SL|; gross R ignores costs. Spread is not modelled (archives hold trades, not quotes) and the
  bot's 30 s quote poll is not modelled (M1 touch = realtime touch).

Simulation only: no order, no Telegram, no Binance API request (data.binance.vision only).

usage: python scripts/20_range_retest_backtest.py [--symbols BTCUSDT,ETHUSDT] [--rr 2]
                                                  [--start 2024-12-05] [--end 2026-12-05]
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import zipfile
from dataclasses import dataclass

import numpy as np
import pandas as pd

from gold_forecast.backtest.vision import archive_files, fetch_archives
from gold_forecast.config import get_path, load_config, load_strategy_config
from gold_forecast.market_data.models import Timeframe

STRATEGY_ID = "RANGE_RETEST"
RANGE_BARS = 16
MAX_HEIGHT_ATR = 2.0
RR = 2.0
M15 = pd.Timedelta(minutes=15)
SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT")
TICK = {"BTCUSDT": 0.1, "ETHUSDT": 0.01, "SOLUSDT": 0.01, "XRPUSDT": 0.0001, "BNBUSDT": 0.01}
WARMUP = pd.Timedelta(days=2)
VARIANTS = {
    "main": {"exclude_breakout_bars": True, "expiry_bars": None},
    "stacked_ranges": {"exclude_breakout_bars": False, "expiry_bars": None},
    "expiry_4h": {"exclude_breakout_bars": True, "expiry_bars": 16},
    "expiry_24h": {"exclude_breakout_bars": True, "expiry_bars": 96},
}


@dataclass(frozen=True)
class Costs:
    fee_in: float
    fee_out: float
    slip_ticks: float
    tick: float

    def amount(self, entry: float, exit_: float) -> float:
        return self.fee_in * entry + self.fee_out * exit_ + 2 * self.slip_ticks * self.tick


@dataclass(frozen=True)
class Breakout:
    side: int  # +1 BUY, -1 SELL
    bar: int  # index of the breakout bar in the M15 frame
    range_start: pd.Timestamp
    confirmed_at: pd.Timestamp  # close of the breakout bar
    upper: float
    lower: float
    sl: float
    atr: float

    @property
    def setup_id(self) -> str:
        side = "BUY" if self.side == 1 else "SELL"
        return f"{STRATEGY_ID}_{side}_{self.range_start:%Y%m%d%H%M}_{self.confirmed_at:%Y%m%d%H%M}"

    @property
    def level(self) -> float:
        return self.upper if self.side == 1 else self.lower


@dataclass(frozen=True)
class Signal:
    breakout: Breakout
    m1_index: int
    time: pd.Timestamp
    entry: float


@dataclass(frozen=True)
class Trade:
    signal: Signal
    sl: float
    tp: float
    exit_time: pd.Timestamp
    exit_price: float
    gross_r: float
    net_r: float
    cost_r: float


# -- data -------------------------------------------------------------------------------------
def load_klines(symbol: str, interval: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """OHLC ``[start, end)`` from data.binance.vision archives (cached, no API weight)."""
    raw = get_path(load_config(), "raw_dir") / "binance_vision" / symbol / interval
    names = [
        p.replace("/15m/", f"/{interval}/").replace("-15m-", f"-{interval}-")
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
    df = df.drop_duplicates("t", keep="last").sort_values("t")
    df.index = pd.to_datetime(df.pop("t"), unit="ms", utc=True)
    df = df.astype("float64")
    return df[(df.index >= start) & (df.index < end)]


def atr14(h: np.ndarray, lo: np.ndarray, c: np.ndarray) -> np.ndarray:
    """SWING-016: simple mean of 14 true ranges (NaN until 14 ranges exist)."""
    prev = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.c_[h - lo, np.abs(h - prev), np.abs(lo - prev)], axis=1)
    return pd.Series(tr).rolling(14).mean().to_numpy()


# -- strategy ---------------------------------------------------------------------------------
def detect_breakouts(
    m15: pd.DataFrame,
    *,
    bars: int = RANGE_BARS,
    max_height_atr: float = MAX_HEIGHT_ATR,
    exclude_breakout_bars: bool = True,
) -> list[Breakout]:
    """Breakouts of valid ranges, each decided at the close of its breakout bar.

    Bar ``i`` only reads bars ``i - bars .. i`` (all closed when ``i`` closes), so the result
    for a prefix of the data equals the prefix of the result (no look-ahead, no repaint)."""
    t = m15.index
    o, h, lo, c = (m15[k].to_numpy() for k in ("open", "high", "low", "close"))
    bh, bl = np.maximum(o, c), np.minimum(o, c)

    def roll(x: np.ndarray, how: str) -> np.ndarray:  # value over bars i - bars .. i - 1
        r = getattr(pd.Series(x).rolling(bars), how)().to_numpy()
        return np.r_[np.nan, r[:-1]]

    upper, lower = roll(bh, "max"), roll(bl, "min")
    wick_low, wick_high = roll(lo, "min"), roll(h, "max")
    atr = np.r_[np.nan, atr14(h, lo, c)[:-1]]  # ATR14 at the last range bar
    out: list[Breakout] = []
    last_bo = -1
    for i in range(bars, len(m15)):
        if t[i] - t[i - bars] != bars * M15:
            continue  # the 16 range bars + the breakout bar must be consecutive
        if exclude_breakout_bars and i - bars <= last_bo:
            continue
        if not (np.isfinite(atr[i]) and atr[i] > 0):
            continue
        if upper[i] - lower[i] > max_height_atr * atr[i]:
            continue
        if c[i] > upper[i]:
            side, sl = 1, wick_low[i]
        elif c[i] < lower[i]:
            side, sl = -1, wick_high[i]
        else:
            continue
        out.append(
            Breakout(side, i, t[i - bars], t[i] + M15, upper[i], lower[i], sl, float(atr[i]))
        )
        last_bo = i
    return out


def _first(mask_of, a: int, b: int, chunk: int = 4096) -> int | None:
    """First index in ``[a, b)`` where ``mask_of(lo, hi)`` is true (chunked scan)."""
    while a < b:
        hi = min(b, a + chunk)
        m = mask_of(a, hi)
        if m.any():
            return a + int(np.argmax(m))
        a, chunk = hi, chunk * 2
    return None


def m1_arrays(m1: pd.DataFrame) -> tuple[np.ndarray, ...]:
    """Open times in nanoseconds (whatever the index unit) and open / high / low arrays."""
    t = m1.index.as_unit("ns").asi8
    return (t, *(m1[k].to_numpy() for k in ("open", "high", "low")))


def find_retest(
    bo: Breakout,
    m1_t: np.ndarray,
    m1_o: np.ndarray,
    m1_h: np.ndarray,
    m1_l: np.ndarray,
    expiry: pd.Timestamp | None = None,
) -> Signal | None:
    """First realtime touch of the frozen boundary after the breakout close (M1 model)."""
    a = int(np.searchsorted(m1_t, bo.confirmed_at.value, side="left"))
    b = len(m1_t) if expiry is None else int(np.searchsorted(m1_t, expiry.value, side="left"))
    lvl = bo.level
    if bo.side == 1:
        j = _first(lambda x, y: m1_l[x:y] <= lvl, a, b)
    else:
        j = _first(lambda x, y: m1_h[x:y] >= lvl, a, b)
    if j is None:
        return None
    entry = min(m1_o[j], lvl) if bo.side == 1 else max(m1_o[j], lvl)
    return Signal(bo, j, pd.Timestamp(m1_t[j], tz="UTC"), float(entry))


def simulate_exit(
    sig: Signal,
    m1_t: np.ndarray,
    m1_o: np.ndarray,
    m1_h: np.ndarray,
    m1_l: np.ndarray,
    costs: Costs,
    rr: float = RR,
) -> Trade | None:
    """Exit on M1 bars; None when the entry is beyond the stop or the trade is still open."""
    side, entry, sl, j = sig.breakout.side, sig.entry, sig.breakout.sl, sig.m1_index
    dist = (entry - sl) * side
    if dist <= 0:
        return None
    tp = entry + side * rr * dist

    def done(k: int, price: float) -> Trade:
        cost = costs.amount(entry, price)
        gross = (price - entry) * side / dist
        return Trade(
            sig,
            sl,
            tp,
            pd.Timestamp(m1_t[k], tz="UTC"),
            float(price),
            float(gross),
            float(gross - cost / dist),
            float(cost / dist),
        )

    if (m1_l[j] <= sl) if side == 1 else (m1_h[j] >= sl):
        return done(j, sl)  # trigger bar: SL counted, TP never

    def hit(x: int, y: int) -> np.ndarray:
        if side == 1:
            return (m1_l[x:y] <= sl) | (m1_h[x:y] >= tp)
        return (m1_h[x:y] >= sl) | (m1_l[x:y] <= tp)

    k = _first(hit, j + 1, len(m1_t))
    if k is None:
        return None
    o = m1_o[k]
    if (o - tp) * side >= 0:
        return done(k, tp)  # opened beyond TP: exit at TP (BT-003)
    if (o - sl) * side <= 0:
        return done(k, o)  # opened beyond SL: exit at the open
    if (m1_l[k] <= sl) if side == 1 else (m1_h[k] >= sl):
        return done(k, sl)  # SL alone or SL and TP in the same bar: SL first
    return done(k, tp)


def run_variant(
    m15: pd.DataFrame,
    m1: pd.DataFrame,
    costs: Costs,
    *,
    exclude_breakout_bars: bool,
    expiry_bars: int | None,
    rr: float = RR,
) -> tuple[list[Breakout], list[Signal], list[Trade]]:
    m1_t, m1_o, m1_h, m1_l = m1_arrays(m1)
    bos = detect_breakouts(m15, exclude_breakout_bars=exclude_breakout_bars)
    sigs, trades = [], []
    for bo in bos:
        expiry = None if expiry_bars is None else bo.confirmed_at + expiry_bars * M15
        sig = find_retest(bo, m1_t, m1_o, m1_h, m1_l, expiry)
        if sig is None:
            continue
        sigs.append(sig)
        tr = simulate_exit(sig, m1_t, m1_o, m1_h, m1_l, costs, rr)
        if tr is not None:
            trades.append(tr)
    return bos, sigs, trades


# -- report -----------------------------------------------------------------------------------
def metrics(
    bos: list[Breakout],
    sigs: list[Signal],
    trades: list[Trade],
    a: pd.Timestamp,
    b: pd.Timestamp,
    usdt_per_r: float,
) -> dict:
    """Statistics of one period; breakouts, signals and trades are counted at their own time."""
    nb = sum(a <= x.confirmed_at < b for x in bos)
    ns = [s for s in sigs if a <= s.time < b]
    ts = sorted((t for t in trades if a <= t.signal.time < b), key=lambda t: t.signal.time)
    out = {"breakouts": nb, "signals": len(ns), "trades": len(ts)}
    out["buy_sell_signals"] = [
        sum(s.breakout.side == 1 for s in ns),
        len(ns) - sum(s.breakout.side == 1 for s in ns),
    ]
    if not ts:
        return out
    r = np.array([t.net_r for t in ts])
    g = np.array([t.gross_r for t in ts])
    wins = r > 0
    eq = np.cumsum([t.net_r for t in sorted(ts, key=lambda t: t.exit_time)])
    dd = float(np.max(np.maximum.accumulate(np.r_[0.0, eq]) - np.r_[0.0, eq]))
    streak = cur = 0
    for x in r:
        cur = cur + 1 if x <= 0 else 0
        streak = max(streak, cur)
    months = pd.period_range(a, b - pd.Timedelta(seconds=1), freq="M")
    per = pd.Series([t.signal.time.tz_localize(None).to_period("M") for t in ts]).value_counts()
    per = per.reindex(months, fill_value=0)
    pos, neg = r[r > 0].sum(), -r[r <= 0].sum()
    out.update(
        {
            "buy_sell_trades": [
                sum(t.signal.breakout.side == 1 for t in ts),
                sum(t.signal.breakout.side == -1 for t in ts),
            ],
            "wr": round(float(wins.mean()) * 100, 1),
            "pf": round(float(pos / neg), 2) if neg > 0 else None,
            "expectancy_r": round(float(r.mean()), 3),
            "net_r": round(float(r.sum()), 1),
            "net_usdt": round(float(r.sum()) * usdt_per_r, 1),
            "gross_r": round(float(g.sum()), 1),
            "gross_wr": round(float((g > 0).mean()) * 100, 1),
            "avg_cost_r": round(float(np.mean([t.cost_r for t in ts])), 3),
            "max_dd_r": round(dd, 1),
            "max_loss_streak": streak,
            "per_month": {
                "mean": round(float(per.mean()), 1),
                "min": int(per.min()),
                "max": int(per.max()),
            },
            "median_sl_pct": round(
                float(np.median([abs(t.signal.entry - t.sl) / t.signal.entry * 100 for t in ts])), 3
            ),
            "median_hold_minutes": float(
                np.median([(t.exit_time - t.signal.time) / pd.Timedelta(minutes=1) for t in ts])
            ),
        }
    )
    for side, name in ((1, "buy"), (-1, "sell")):
        rs = np.array([t.net_r for t in ts if t.signal.breakout.side == side])
        out[name] = (
            {
                "trades": len(rs),
                "wr": round(float((rs > 0).mean()) * 100, 1),
                "net_r": round(float(rs.sum()), 1),
            }
            if len(rs)
            else {"trades": 0}
        )
    return out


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
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--start", default="2024-12-05")
    ap.add_argument("--end", default="2026-12-05")
    ap.add_argument("--rr", type=float, default=RR, help="R:R on price (spec: 2)")
    args = ap.parse_args()
    start, end = pd.Timestamp(args.start, tz="UTC"), pd.Timestamp(args.end, tz="UTC")
    cfg = load_strategy_config()
    risk = cfg["risk"]
    fees = risk["fees"]
    usdt_per_r = float(cfg["futures_leverage"]["target_loss_usdt"])
    report: dict = {
        "strategy": STRATEGY_ID,
        "rules": {"range_bars": RANGE_BARS, "max_height_atr": MAX_HEIGHT_ATR, "rr": args.rr},
        "costs": {
            "fee_entry": fees["entry_rate"],
            "fee_exit": fees["exit_rate"],
            "slippage_ticks_per_side": risk["slippage_ticks_per_side"],
        },
        "variants": VARIANTS,
        "symbols": {},
    }
    for sym in [s.strip().upper() for s in args.symbols.split(",") if s.strip()]:
        t0 = time.perf_counter()
        m15 = load_klines(sym, "15m", start - WARMUP, end)
        m1 = load_klines(sym, "1m", start - WARMUP, end)
        agg = m1.resample("15min").agg({"high": "max", "low": "min"}).dropna()
        both = m15[["high", "low"]].join(agg, rsuffix="_m1", how="inner")
        check = {
            "m15_bars": len(m15),
            "m1_bars": len(m1),
            "m1_missing": int((end - start + WARMUP) / pd.Timedelta(minutes=1)) - len(m1),
            "m15_vs_m1_high_low_mismatch": int(
                ((both.high - both.high_m1).abs() > 1e-9).sum()
                + ((both.low - both.low_m1).abs() > 1e-9).sum()
            ),
        }
        costs = Costs(
            fees["entry_rate"], fees["exit_rate"], risk["slippage_ticks_per_side"], TICK[sym]
        )
        out: dict = {"data_check": check}
        for name, v in VARIANTS.items():
            bos, sigs, trades = run_variant(m15, m1, costs, rr=args.rr, **v)
            bos = [x for x in bos if x.confirmed_at >= start]
            out[name] = {
                p: metrics(bos, sigs, trades, a, b, usdt_per_r)
                for p, (a, b) in periods(start, end).items()
            }
            for p, m in out[name].items():
                print(
                    sym,
                    name,
                    p,
                    json.dumps(
                        {
                            k: m.get(k)
                            for k in (
                                "breakouts",
                                "signals",
                                "trades",
                                "wr",
                                "pf",
                                "expectancy_r",
                                "net_r",
                                "gross_r",
                                "avg_cost_r",
                                "max_dd_r",
                                "max_loss_streak",
                                "per_month",
                            )
                        }
                    ),
                )
        report["symbols"][sym] = out
        print(sym, json.dumps(check), f"{time.perf_counter() - t0:.1f} s", flush=True)
    out_dir = get_path(load_config(), "reports_dir") / "backtest"
    suffix = "" if args.rr == RR else f"_rr{args.rr:g}"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"range_retest_{start:%Y%m%d}_{end:%Y%m%d}{suffix}.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
