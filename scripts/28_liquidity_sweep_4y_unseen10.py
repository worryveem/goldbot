"""4-year (2023-2026) untouched 10-symbol test for the 2 proposed Liquidity Sweep candidates.

Owner request (2026-12-08):
- Run strictly 10 symbols never tested before across 4 years (2023-01-01 -> 2026-11-30, with
  2022-09..2022-12 warm-up) using the 2 frozen proposed candidates:
    1. ``H4H1_B1_MKT_4R_leg25_vol`` (H4 BOS >= 2.5 ATR + POI/IDM + H1 Micro-CHoCH + H4 Vol 30d)
    2. ``H4_B3_CLS_4R_leg25``       (H4 BOS >= 2.5 ATR + POI/IDM + H4 Cluster Reclaim)
- Output table matching the requested period breakdown (2023, 2024, 2025, 2026 H1, 2026 H2 7-11,
  TOTAL) with per-trade mean & t-stat, median, win rate, worst/best trade, plus total trades,
  WR, realized R:R, average trades per week, and Max Drawdown.

Data source: static ``data.binance.vision`` monthly ``1h`` klines (zero Binance REST API weight),
cached under ``data/raw/binance_vision/<SYMBOL>/1h/`` and resampled causally to ``4h``.
No production code or LOCKED rule is modified.

usage: python scripts/28_liquidity_sweep_4y_unseen10.py
"""

from __future__ import annotations

import argparse
import concurrent.futures
import importlib.util
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from gold_forecast.backtest.vision import archive_files, fetch_archives, read_kline_rows
from gold_forecast.config import get_path, load_config
from gold_forecast.market_data.models import Timeframe

_SPEC = importlib.util.spec_from_file_location(
    "liquidity_sweep_h4_h1_deep",
    Path(__file__).with_name("27_liquidity_sweep_h4_h1_deep.py"),
)
assert _SPEC is not None and _SPEC.loader is not None
deep = importlib.util.module_from_spec(_SPEC)
sys.modules["liquidity_sweep_h4_h1_deep"] = deep
_SPEC.loader.exec_module(deep)

# 10 liquid Binance USD-M perpetual symbols NEVER touched in Core-5, Holdout-7, or Unseen-6
UNSEEN_10 = (
    "ADAUSDT",
    "AVAXUSDT",
    "DOGEUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "ATOMUSDT",
    "FILUSDT",
    "NEARUSDT",
    "XLMUSDT",
    "GRTUSDT",
)

TICK_10 = {
    "ADAUSDT": 0.0001,
    "AVAXUSDT": 0.001,
    "DOGEUSDT": 0.00001,
    "LINKUSDT": 0.001,
    "LTCUSDT": 0.01,
    "ATOMUSDT": 0.001,
    "FILUSDT": 0.001,
    "NEARUSDT": 0.001,
    "XLMUSDT": 0.00001,
    "GRTUSDT": 0.00001,
}

WARMUP_4Y = pd.Timestamp("2022-09-01", tz="UTC")
EVAL_START_4Y = pd.Timestamp("2023-01-01", tz="UTC")
EVAL_END_4Y = pd.Timestamp("2026-12-01", tz="UTC")

CANDIDATES = (
    deep.DeepConfig(
        "H4H1_B1_MKT_4R_leg25_vol",
        "H4",
        "H1",
        "choch_mkt",
        "fixed_4r",
        min_leg_atr=2.5,
        vol_filter=True,
    ),
    deep.DeepConfig(
        "H4_B3_CLS_4R_leg25",
        "H4",
        "H4",
        "cluster_mkt",
        "fixed_4r",
        min_leg_atr=2.5,
    ),
)

PERIODS = (
    ("2023", pd.Timestamp("2023-01-01", tz="UTC"), pd.Timestamp("2024-01-01", tz="UTC")),
    ("2024", pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2025-01-01", tz="UTC")),
    ("2025", pd.Timestamp("2025-01-01", tz="UTC"), pd.Timestamp("2026-01-01", tz="UTC")),
    ("2026 H1", pd.Timestamp("2026-01-01", tz="UTC"), pd.Timestamp("2026-07-01", tz="UTC")),
    ("2026 H2 (7-11)", pd.Timestamp("2026-07-01", tz="UTC"), pd.Timestamp("2026-12-01", tz="UTC")),
)


def fetch_and_load_h1_h4(symbol: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Download missing static 1h monthly archives (2022-09..2026-11) and resample to 4h."""
    base = load_config()
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol / "1h"
    files = archive_files(symbol, Timeframe.H1, WARMUP_4Y, EVAL_END_4Y)
    paths = fetch_archives(files, cache)
    rows = read_kline_rows(paths)
    arr = np.array([[float(x) for x in r[:5]] for r in rows], dtype=np.float64)
    idx = pd.to_datetime(arr[:, 0].astype("int64"), unit="ms", utc=True)
    h1 = pd.DataFrame(arr[:, 1:5], index=idx, columns=["open", "high", "low", "close"])
    h1 = h1[(h1.index >= WARMUP_4Y) & (h1.index < EVAL_END_4Y)]
    h4 = deep.resample_ohlc(h1, "4h", expected_subbars=4)
    return h1, h4


def _trade_pct_return(t: deep.TradeResult, tick: float) -> float:
    """Realized percentage price return of trade (after 0.05%/side taker fee + 1 tick slippage)."""
    cost = 2.0 * deep.FEE_TAKER * t.entry + 2.0 * deep.SLIP_TICKS * tick
    unit = (t.entry - t.sl) * t.side + cost
    pnl_price = t.r_net * unit
    return 100.0 * pnl_price / t.entry


def _run_symbol(symbol: str) -> tuple[str, dict[str, list[dict]]]:
    h1, h4 = fetch_and_load_h1_h4(symbol)
    tk = TICK_10[symbol]
    out: dict[str, list[dict]] = {}
    for cfg in CANDIDATES:
        plans = deep.generate_signals(h1, h4, tk, cfg, eval_start=EVAL_START_4Y)
        exec_frame = h4 if cfg.ltf == "H4" else h1
        trades = deep.execute_plans_on_bars(
            plans,
            exec_frame,
            deep.TF_MINUTES[cfg.ltf],
            tk,
            fee_in=deep.FEE_TAKER,
            fee_out=deep.FEE_TAKER,
        )
        out[cfg.name] = [
            {
                "symbol": symbol,
                "entry_time": t.entry_time.isoformat(),
                "exit_time": t.exit_time.isoformat(),
                "side": t.side,
                "r_net": float(t.r_net),
                "pct_net": float(_trade_pct_return(t, tk)),
            }
            for t in trades
        ]
    return symbol, out


def period_stats(rows: list[dict], weeks: float) -> dict:
    n = len(rows)
    if n == 0:
        return {
            "trades": 0,
            "mean_pct": 0.0,
            "t_pct": 0.0,
            "median_pct": 0.0,
            "mean_r": 0.0,
            "t_r": 0.0,
            "median_r": 0.0,
            "wr_pct": 0.0,
            "worst_pct": 0.0,
            "best_pct": 0.0,
            "worst_r": 0.0,
            "best_r": 0.0,
            "realized_rr": 0.0,
            "net_r": 0.0,
            "pf": 0.0,
            "max_dd_r": 0.0,
            "trades_per_week": 0.0,
        }
    ordered = sorted(rows, key=lambda x: x["exit_time"])
    rs = np.array([x["r_net"] for x in ordered], dtype=np.float64)
    pcts = np.array([x["pct_net"] for x in ordered], dtype=np.float64)

    mean_r = float(rs.mean())
    std_r = float(rs.std(ddof=1)) if n > 1 else 0.0
    t_r = (mean_r / (std_r / math.sqrt(n))) if std_r > 0 else 0.0

    mean_pct = float(pcts.mean())
    std_pct = float(pcts.std(ddof=1)) if n > 1 else 0.0
    t_pct = (mean_pct / (std_pct / math.sqrt(n))) if std_pct > 0 else 0.0

    wins_r = rs[rs > 0]
    losses_r = rs[rs < 0]
    avg_win = float(wins_r.mean()) if len(wins_r) else 0.0
    avg_loss = float(-losses_r.mean()) if len(losses_r) else 0.0
    realized_rr = (avg_win / avg_loss) if avg_loss > 0 else 0.0

    gw = float(wins_r.sum())
    gl = float(-losses_r.sum())
    pf = (gw / gl) if gl > 0 else (99.0 if gw > 0 else 0.0)

    eq = np.cumsum(rs)
    peaks = np.maximum.accumulate(np.r_[0.0, eq])[:-1]
    dd = float(np.max(np.maximum(0.0, peaks - eq)))

    return {
        "trades": n,
        "mean_pct": round(mean_pct, 2),
        "t_pct": round(t_pct, 2),
        "median_pct": round(float(np.median(pcts)), 2),
        "mean_r": round(mean_r, 3),
        "t_r": round(t_r, 2),
        "median_r": round(float(np.median(rs)), 2),
        "wr_pct": round(100.0 * len(wins_r) / n, 1),
        "worst_pct": round(float(pcts.min()), 1),
        "best_pct": round(float(pcts.max()), 1),
        "worst_r": round(float(rs.min()), 2),
        "best_r": round(float(rs.max()), 2),
        "realized_rr": round(realized_rr, 2),
        "net_r": round(float(rs.sum()), 1),
        "pf": round(pf, 2),
        "max_dd_r": round(dd, 1),
        "trades_per_week": round(n / weeks, 2) if weeks > 0 else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default="artifacts/reports/backtest/liquidity_sweep_4y_unseen10_2023_2026.json",
        help="Output JSON report path",
    )
    args = parser.parse_args()

    # Fetch missing static zip files concurrently via threads first (I/O bound)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as tpool:
        list(tpool.map(fetch_and_load_h1_h4, UNSEEN_10))

    # Run backtest concurrently across the 10 symbols
    by_sym: dict[str, dict[str, list[dict]]] = {}
    with concurrent.futures.ProcessPoolExecutor(max_workers=5) as ppool:
        futs = [ppool.submit(_run_symbol, sym) for sym in UNSEEN_10]
        for fut in concurrent.futures.as_completed(futs):
            sym, res = fut.result()
            by_sym[sym] = res

    total_weeks = (EVAL_END_4Y - EVAL_START_4Y).days / 7.0
    report: dict[str, dict] = {"symbols": list(UNSEEN_10), "candidates": {}}

    for cfg in CANDIDATES:
        all_rows: list[dict] = []
        per_symbol: dict[str, dict] = {}
        pos_syms = 0
        for sym in UNSEEN_10:
            s_rows = by_sym[sym][cfg.name]
            all_rows.extend(s_rows)
            sm = period_stats(s_rows, total_weeks)
            if sm["net_r"] > 0:
                pos_syms += 1
            per_symbol[sym] = sm

        periods_out: dict[str, dict] = {}
        for label, p_start, p_end in PERIODS:
            p_rows = [r for r in all_rows if p_start <= pd.Timestamp(r["entry_time"]) < p_end]
            p_weeks = (p_end - p_start).days / 7.0
            periods_out[label] = period_stats(p_rows, p_weeks)

        tot = period_stats(all_rows, total_weeks)
        report["candidates"][cfg.name] = {
            "periods": periods_out,
            "total": tot,
            "positive_symbols": f"{pos_syms}/{len(UNSEEN_10)}",
            "per_symbol": per_symbol,
        }

        print(f"\n================ {cfg.name} (10 UNSEEN SYMBOLS, 2023-2026) ================")
        hdr = (
            f"{'Giai doan':<15} | {'Lenh':>5} | {'Lai TB % (t)':>15} | {'Lai TB R (t)':>15} | "
            f"{'Med %':>7} | {'WR%':>5} | {'Te/Tot %':>15} | {'NetR':>7} | {'DD_R':>5}"
        )
        print(hdr)
        print("-" * len(hdr))
        for label, _, _ in PERIODS:
            st = periods_out[label]
            print(
                f"{label:<15} | {st['trades']:>5} | "
                f"{st['mean_pct']:>+6.2f}% ({st['t_pct']:>+5.2f}) | "
                f"{st['mean_r']:>+6.3f}R ({st['t_r']:>+5.2f}) | "
                f"{st['median_pct']:>+6.2f}% | {st['wr_pct']:>5.1f} | "
                f"{st['worst_pct']:>+6.1f}%/{st['best_pct']:>+6.1f}% | "
                f"{st['net_r']:>+7.1f} | {st['max_dd_r']:>5.1f}"
            )
        print("-" * len(hdr))
        print(
            f"{'TONG (2023-26)':<15} | {tot['trades']:>5} | "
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
            f"({tot['trades_per_week'] / 10.0:.2f}/ma) | Max DD: {tot['max_dd_r']:.1f}R | "
            f"Ma duong: {pos_syms}/10"
        )
        print("Per symbol NetR:", {s: per_symbol[s]["net_r"] for s in UNSEEN_10})

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved JSON report -> {out_path}")


if __name__ == "__main__":
    main()
