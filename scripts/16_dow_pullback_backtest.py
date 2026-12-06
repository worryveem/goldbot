"""Research backtest: Dow Pullback on BTCUSDT M15 (Dow only, retracement LIMIT entry).

Three independent variants enter on a LIMIT order at the 1/3 (A), 1/2 (B) or 2/3 (C)
retracement of the main wave Protected HL -> latest HH (UP) / Protected LH -> latest LL (DOWN).
The Dow structure is the repository's M15 Dow (``strategy/tl`` TlMachine: 3-bar body swings,
Protected HL/LH, close break 0.1 %); no trendline, no indicator. SL = the Protected swing
(body price, the level the Dow uses), TP = the production target (``plan_targets``: net 2R with
the production cost model, RISK-012 extension). Fills, SL and TP are simulated on Binance M1
bars with conservative rules (see the report). Simulation only: no order, no Telegram, no
Binance API request (data.binance.vision archives only). Production code is not changed.

usage: python scripts/16_dow_pullback_backtest.py [--end 2026-12-06] [--days 365]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from gold_forecast.backtest.vision import fetch_archives
from gold_forecast.config import get_path, load_config
from gold_forecast.strategy.dow.models import StructureLabel
from gold_forecast.strategy.risk import load_risk_settings
from gold_forecast.strategy.risk.levels import plan_targets
from gold_forecast.strategy.risk.models import OpposingLevel
from gold_forecast.strategy.risk.pricing import CostModel, RoundDirection, round_to_tick
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.tl import load_tl_settings
from gold_forecast.strategy.tl.machine import TlMachine
from gold_forecast.strategy.trendline.filters import Side

SYMBOL = "BTCUSDT"
MAKER, TAKER = 0.0002, 0.0005  # backtest fees per side (task section 9)
USDT_PER_R = 5.0  # futures_leverage.target_loss_usdt
WARMUP_DAYS = 21  # Dow history before the analysis start (no trade in the warm-up)
VARIANTS = {"A": 1 / 3, "B": 1 / 2, "C": 2 / 3}


# -- data -------------------------------------------------------------------------------------
def vision_files(interval: str, start: pd.Timestamp, end: pd.Timestamp) -> list[str]:
    """Monthly archives before the month of ``end``, daily archives of that month."""
    out = []
    month = pd.Timestamp(year=start.year, month=start.month, day=1, tz="UTC")
    end_month = pd.Timestamp(year=end.year, month=end.month, day=1, tz="UTC")
    while month < end_month:
        out.append(f"monthly/klines/{SYMBOL}/{interval}/{SYMBOL}-{interval}-{month:%Y-%m}.zip")
        month += pd.offsets.MonthBegin(1)
    day = max(end_month, start.normalize())
    while day < end.normalize():
        out.append(f"daily/klines/{SYMBOL}/{interval}/{SYMBOL}-{interval}-{day:%Y-%m-%d}.zip")
        day += pd.Timedelta(days=1)
    return out


def load_bars(interval: str, minutes: int, start, end, cache: Path) -> tuple[pd.DataFrame, dict]:
    """Bars ``[start, end)`` with a data check (duplicates, conflicts, grid, gaps)."""
    paths = fetch_archives(vision_files(interval, start, end), cache / interval)
    seen: dict[int, tuple] = {}
    dup = conflict = 0
    for path in paths:
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                for row in csv.reader(io.StringIO(archive.read(member).decode("utf-8"))):
                    if not row or not row[0].strip().isdigit():
                        continue
                    t = int(row[0])
                    t = t // 1000 if t > 10**14 else t
                    v = tuple(float(x) for x in row[1:5])
                    if t in seen:
                        dup += 1
                        conflict += seen[t] != v
                    seen[t] = v
    keys = sorted(seen)
    idx = pd.to_datetime(keys, unit="ms", utc=True)
    f = pd.DataFrame([seen[k] for k in keys], index=idx, columns=["open", "high", "low", "close"])
    f = f[(f.index >= start) & (f.index < end)]
    step = pd.Timedelta(minutes=minutes)
    off_grid = int(((f.index - f.index[0]) % step != pd.Timedelta(0)).sum())
    expected = int((end - start) / step)
    gaps = f.index.to_series().diff().dropna()
    bad_ohlc = int(
        (
            (f.high < f[["open", "close"]].max(axis=1)) | (f.low > f[["open", "close"]].min(axis=1))
        ).sum()
    )
    check = {
        "interval": interval,
        "first": str(f.index[0]),
        "last": str(f.index[-1]),
        "bars": len(f),
        "expected": expected,
        "missing": expected - len(f),
        "duplicates": dup,
        "conflicting_duplicates": int(conflict),
        "off_grid": off_grid,
        "largest_gap": str(gaps.max()) if len(gaps) else None,
        "bad_ohlc": bad_ohlc,
    }
    return f, check


# -- simulation -------------------------------------------------------------------------------
def max_consecutive_losses(rs: list[float]) -> int:
    best = cur = 0
    for r in rs:
        cur = cur + 1 if r < 0 else 0
        best = max(best, cur)
    return best


def run_variant(name, frac, ctx) -> dict:
    f, m1, states, atr, tick = (ctx[k] for k in ("f", "m1", "S", "atr", "tick"))
    risk_s, k0 = ctx["risk"], ctx["k0"]
    m_open = m1.index.values
    mo, mh, ml = (m1[c].to_numpy() for c in ("open", "high", "low"))
    t15 = f.index.values
    close15 = f["close"].to_numpy()
    slip = risk_s.slippage_ticks_per_side * tick
    n = len(f)
    pending = None
    position = None
    broken: set[str] = set()  # protected ids broken by price (experimental NEUTRAL)
    neutral_since: dict[str, pd.Timestamp] = {}  # direction -> time of the last price break
    waves_used: set[str] = set()
    orders, trades = [], []
    counts = {
        "signals": 0,
        "entry_passed_at_creation": 0,
        "skipped_position_open": 0,
        "skipped_protected_broken": 0,
        "skipped_wave_used": 0,
    }

    def close_order(status, at):
        nonlocal pending
        pending["status"], pending["closed_at"] = status, str(at)
        pending["lifetime_bars"] = (
            pd.Timestamp(at) - pd.Timestamp(pending["created_at"])
        ) / pd.Timedelta(minutes=15)
        orders.append(pending)
        pending = None

    def exit_position(price, reason, fee_rate, at):
        nonlocal position
        p = position
        d = 1 if p["side"] == "BUY" else -1
        q = p["qty"]
        fee_exit = q * price * fee_rate
        gross = q * (price - p["entry"]) * d
        pnl = gross - p["fee_entry"] - fee_exit
        trades.append(
            {
                **{
                    k: p[k]
                    for k in (
                        "side",
                        "entry",
                        "sl",
                        "tp",
                        "filled_at",
                        "wave",
                        "sl_atr",
                        "rule",
                        "created_at",
                    )
                },
                "exit": price,
                "exit_reason": reason,
                "exit_at": str(at),
                "fees_usdt": p["fee_entry"] + fee_exit,
                "gross_usdt": gross,
                "pnl_usdt": pnl,
                "r": pnl / USDT_PER_R,
                "r_gross": gross / USDT_PER_R,
            }
        )
        position = None

    for k in range(k0, n):
        # 1. M1 bars inside M15 bar k: orders created at the close of bar k-1 or earlier
        st_prev = states[k - 1]
        lo_i = np.searchsorted(m_open, t15[k])
        hi_i = np.searchsorted(m_open, t15[k] + np.timedelta64(15, "m"))
        prot = st_prev.protected
        watch = (
            prot is not None
            and st_prev.trend.value in ("UP", "DOWN")
            and prot.protected_id not in broken
        )
        if pending is not None or position is not None or watch:
            for j in range(lo_i, hi_i):
                at = pd.Timestamp(m_open[j], tz="UTC")
                if position is not None:
                    p = position
                    buy = p["side"] == "BUY"
                    hit_sl = ml[j] <= p["sl"] if buy else mh[j] >= p["sl"]
                    if hit_sl:  # stop market, taker, 1 tick slippage, gap -> open
                        px = (min(mo[j], p["sl"]) - slip) if buy else (max(mo[j], p["sl"]) + slip)
                        exit_position(px, "SL", TAKER, at)
                    elif (mh[j] > p["tp"]) if buy else (ml[j] < p["tp"]):  # resting limit
                        exit_position(p["tp"], "TP", MAKER, at)
                if pending is not None and position is None:
                    o = pending
                    buy = o["side"] == "BUY"
                    through = ml[j] <= o["entry"] - tick if buy else mh[j] >= o["entry"] + tick
                    touched = ml[j] <= o["entry"] if buy else mh[j] >= o["entry"]
                    if touched and not through:
                        o["touch_no_fill"] += 1
                    if through:  # passive limit filled at its price (maker)
                        qty = USDT_PER_R / o["risk_unit"]
                        position = {
                            **o,
                            "qty": qty,
                            "filled_at": str(at),
                            "fee_entry": qty * o["entry"] * MAKER,
                        }
                        close_order("FILLED", at)
                        p = position
                        # same M1 bar: SL counted (conservative), TP never on the fill bar
                        if (ml[j] <= p["sl"]) if buy else (mh[j] >= p["sl"]):
                            px = (
                                (min(mo[j], p["sl"]) - slip)
                                if buy
                                else (max(mo[j], p["sl"]) + slip)
                            )
                            exit_position(px, "SL_FILL_BAR", TAKER, at)
                # experimental Dow invalidation: price reaches the Protected level
                if watch and prot.protected_id not in broken:
                    lvl = prot.swing.body_price
                    up = st_prev.trend.value == "UP"
                    if (ml[j] <= lvl) if up else (mh[j] >= lvl):
                        broken.add(prot.protected_id)
                        neutral_since[st_prev.trend.value] = at
                        if pending is not None and pending["protected_id"] == prot.protected_id:
                            close_order("CANCELLED_PROTECTED_BROKEN", at)
        # 2. close of bar k: Dow state known at this close
        st = states[k]
        at_close = pd.Timestamp(t15[k], tz="UTC") + pd.Timedelta(minutes=15)
        if pending is not None:
            want = "UP" if pending["side"] == "BUY" else "DOWN"
            if st.trend.value != want:
                close_order("CANCELLED_DOW_" + st.trend.value, at_close)
            elif st.protected is None or st.protected.protected_id != pending["protected_id"]:
                close_order("CANCELLED_NEW_WAVE", at_close)
        if st.trend.value not in ("UP", "DOWN") or st.protected is None:
            continue
        up = st.trend.value == "UP"
        ext_label = StructureLabel.HH if up else StructureLabel.LL
        ext_kind = PivotKind.HIGH if up else PivotKind.LOW
        ext = next((x for x in reversed(st.sequence) if x.kind is ext_kind), None)
        if ext is None or ext.label is not ext_label or ext.swing.confirmed_index != k:
            continue
        if st.protected.led_to_swing_id != ext.swing.swing_id:
            continue
        counts["signals"] += 1
        wave = st.protected.protected_id
        if pending is not None:  # a new wave replaces the waiting order
            close_order("CANCELLED_NEW_WAVE", at_close)
        if position is not None:
            counts["skipped_position_open"] += 1
            continue
        since = neutral_since.get(st.trend.value)
        if wave in broken or (since is not None and st.protected.swing.confirmed_at <= since):
            # experimental NEUTRAL: a new wave needs its Protected swing confirmed after the break
            counts["skipped_protected_broken"] += 1
            continue
        if wave in waves_used:
            counts["skipped_wave_used"] += 1
            continue
        start_p, end_p = st.protected.swing.body_price, ext.swing.body_price
        length = (end_p - start_p) if up else (start_p - end_p)
        if length <= 0 or not math.isfinite(atr[k]):
            continue
        raw = end_p - frac * length if up else end_p + frac * length
        entry = round_to_tick(raw, tick, RoundDirection.DOWN if up else RoundDirection.UP)
        sl = start_p
        if (close15[k] <= entry) if up else (close15[k] >= entry):
            counts["entry_passed_at_creation"] += 1
            continue
        side = Side.BUY if up else Side.SELL
        fees = risk_s.fees
        costs = CostModel(side, slip, fees.entry_rate, fees.exit_rate)
        risk_unit = costs.risk(entry, sl)
        if risk_unit <= 0:
            continue
        levels = tuple(
            OpposingLevel(
                x.swing.swing_id,
                x.kind,
                x.label,
                x.swing.wick_price,
                x.swing.bar_index,
                x.swing.confirmed_at,
            )
            for x in st.sequence
            if x.kind is ext_kind
            and x.swing.bar_index >= k - risk_s.sr_lookback_h1_bars
            and ((x.swing.wick_price > entry) if up else (x.swing.wick_price < entry))
        )
        plan = plan_targets(
            side,
            entry,
            sl,
            costs,
            levels,
            float(atr[k]),
            default_r=risk_s.tp_default_r,
            max_r=risk_s.tp_max_r,
            extension_min_r=risk_s.tp_extension_min_r,
            offset_atr_mult=risk_s.tp_offset_atr_mult,
            tick_size=tick,
        )
        waves_used.add(wave)
        pending = {
            "side": side.value,
            "entry": entry,
            "sl": sl,
            "tp": plan.tp,
            "rule": plan.rule.value,
            "wave": wave,
            "protected_id": wave,
            "created_at": str(at_close),
            "risk_unit": risk_unit,
            "sl_atr": abs(entry - sl) / atr[k],
            "touch_no_fill": 0,
        }
    end_t = pd.Timestamp(t15[-1], tz="UTC") + pd.Timedelta(minutes=15)
    if pending is not None:
        close_order("OPEN_AT_END", end_t)
    open_at_end = position is not None
    return summarize(name, frac, orders, trades, counts, open_at_end, ctx)


def summarize(name, frac, orders, trades, counts, open_at_end, ctx) -> dict:
    o = pd.DataFrame(orders)
    t = pd.DataFrame(trades)
    weeks = (ctx["end"] - ctx["start"]) / pd.Timedelta(days=7)
    status = o.status.value_counts().to_dict() if len(o) else {}
    out = {
        "variant": name,
        "retracement": round(frac, 4),
        "signals": counts["signals"],
        "pending_orders": len(o),
        "filled": int(status.get("FILLED", 0)),
        "order_status": status,
        "counts": counts,
        "position_open_at_end": open_at_end,
    }
    out["unfilled"] = out["pending_orders"] - out["filled"]
    out["cancelled"] = int(sum(v for s, v in status.items() if s.startswith("CANCELLED")))
    out["fill_rate"] = out["filled"] / out["pending_orders"] if len(o) else None
    if len(o):
        out["lifetime_bars_median"] = float(o.lifetime_bars.median())
        out["lifetime_bars_p90"] = float(o.lifetime_bars.quantile(0.9))
        out["unfilled_with_touch"] = int(((o.status != "FILLED") & (o.touch_no_fill > 0)).sum())
        out["orders_with_touch_no_fill"] = int((o.touch_no_fill > 0).sum())
        out["cancel_lifetime_bars_median"] = float(
            o[o.status.str.startswith("CANCELLED")].lifetime_bars.median()
        )
        out["fill_lifetime_bars_median"] = float(o[o.status == "FILLED"].lifetime_bars.median())
    if len(t) == 0:
        return out
    t = t.sort_values("exit_at")
    eq_r = t.r.cumsum()
    dd_r = float((eq_r.cummax().clip(lower=0) - eq_r).max())
    wins, losses = t.r[t.r > 0].sum(), -t.r[t.r < 0].sum()
    gw, gl = t.r_gross[t.r_gross > 0].sum(), -t.r_gross[t.r_gross < 0].sum()
    within = t[t.sl_atr <= 4.0]
    out.update(
        {
            "trades": len(t),
            "buy": int((t.side == "BUY").sum()),
            "sell": int((t.side == "SELL").sum()),
            "win_rate": float((t.r > 0).mean()),
            "profit_factor": float(wins / losses) if losses else None,
            "expectancy_r": float(t.r.mean()),
            "net_r": float(t.r.sum()),
            "net_usdt": float(t.pnl_usdt.sum()),
            "max_dd_r": dd_r,
            "max_dd_usdt": dd_r * USDT_PER_R,
            "avg_win_r": float(t.r[t.r > 0].mean()) if (t.r > 0).any() else None,
            "avg_loss_r": float(t.r[t.r < 0].mean()) if (t.r < 0).any() else None,
            "trades_per_week": len(t) / weeks,
            "fees_usdt": float(t.fees_usdt.sum()),
            "fees_r": float(t.fees_usdt.sum() / USDT_PER_R),
            "gross_expectancy_r": float(t.r_gross.mean()),
            "gross_pf": float(gw / gl) if gl else None,
            "max_consecutive_losses": max_consecutive_losses(list(t.r)),
            "exits": t.exit_reason.value_counts().to_dict(),
            "tp_rule": t.rule.value_counts().to_dict(),
            "sl_atr_median": float(t.sl_atr.median()),
            "sl_over_4atr": int((t.sl_atr > 4.0).sum()),
            "within_4atr": {
                "trades": len(within),
                "expectancy_r": float(within.r.mean()) if len(within) else None,
                "net_r": float(within.r.sum()),
            },
            "half_1_exp_r": float(t.r.iloc[: len(t) // 2].mean()),
            "half_2_exp_r": float(t.r.iloc[len(t) // 2 :].mean()),
        }
    )
    out["trade_list"] = t.to_dict(orient="records")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--end", default=None, help="UTC day after the last bar (default: today)")
    ap.add_argument("--days", type=int, default=365)
    args = ap.parse_args()
    end = pd.Timestamp(args.end or pd.Timestamp.now(tz="UTC").normalize(), tz="UTC")
    start = end - pd.Timedelta(days=args.days)
    base = load_config()
    cache = get_path(base, "raw_dir") / "binance_vision" / SYMBOL
    spec = json.loads(
        (get_path(base, "paper_dir") / "manifests" / "btcusdt.symbol.json").read_text(
            encoding="utf-8"
        )
    )
    tick = float(spec["trade_tick_size"])
    warm = start - pd.Timedelta(days=WARMUP_DAYS)
    f, check15 = load_bars("15m", 15, warm, end, cache)
    m1, check1 = load_bars("1m", 1, start, end, cache)
    # M1 vs M15 consistency over the analysis window
    agg = m1.resample("15min").agg({"high": "max", "low": "min"}).dropna()
    agg.columns = ["high_m1", "low_m1"]
    both = f.loc[f.index >= start, ["high", "low"]].join(agg, how="inner")
    check1["m15_high_low_mismatch"] = int(
        ((both.high - both.high_m1).abs() > 1e-9).sum()
        + ((both.low - both.low_m1).abs() > 1e-9).sum()
    )
    o, h, lo, c = (f[k].to_numpy() for k in ("open", "high", "low", "close"))
    prev = np.concatenate([[np.nan], c[:-1]])
    tr = np.nanmax(np.vstack([h - lo, np.abs(h - prev), np.abs(lo - prev)]), axis=0)
    atr = pd.Series(tr).rolling(14).mean().to_numpy()
    settings = load_tl_settings()  # M15 settings (dow_break_pct 0.001, body swings)
    machine = TlMachine(
        f,
        bar=pd.Timedelta(minutes=15),
        atr=atr,
        spreads=np.zeros(len(f)),
        tick_size=tick,
        settings=settings,
    )
    machine.run()
    ctx = {
        "f": f,
        "m1": m1,
        "S": machine.states,
        "atr": atr,
        "tick": tick,
        "risk": load_risk_settings(),
        "k0": int(np.searchsorted(f.index, start)),
        "start": start,
        "end": end,
    }
    results = {v: run_variant(v, frac, ctx) for v, frac in VARIANTS.items()}
    report = {
        "symbol": SYMBOL,
        "timeframe": "M15",
        "analysis_start_utc": str(start),
        "analysis_end_utc": str(end),
        "warmup_start_utc": str(warm),
        "tick": tick,
        "fees": {"maker": MAKER, "taker": TAKER},
        "data_check": [check15, check1],
        "results": results,
    }
    out_dir = get_path(base, "reports_dir") / "backtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"btcusdt_m15_dow_pullback_{start:%Y%m%d}_{end:%Y%m%d}.json"
    path.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    for v, r in results.items():
        print(
            v,
            {
                k: r.get(k)
                for k in (
                    "signals",
                    "pending_orders",
                    "filled",
                    "trades",
                    "win_rate",
                    "profit_factor",
                    "expectancy_r",
                    "net_r",
                )
            },
        )
    print("report", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
