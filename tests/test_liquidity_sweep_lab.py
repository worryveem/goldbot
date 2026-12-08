"""Unit and causality tests for ``scripts/26_liquidity_sweep_lab.py`` (ENG-20, BT-001..005)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_SPEC = importlib.util.spec_from_file_location(
    "liquidity_sweep_lab",
    Path(__file__).resolve().parents[1] / "scripts" / "26_liquidity_sweep_lab.py",
)
assert _SPEC is not None and _SPEC.loader is not None
sweep_lab = importlib.util.module_from_spec(_SPEC)
sys.modules["liquidity_sweep_lab"] = sweep_lab
_SPEC.loader.exec_module(sweep_lab)


def _synthetic_m15(n_bars: int = 1600, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=n_bars, freq="15min", tz="UTC")
    # Create oscillatory waves with periodic stop-runs so both Mode A and Mode B trigger
    t = np.arange(n_bars, dtype=np.float64)
    wave = 100.0 + 4.0 * np.sin(t / 18.0) + 1.8 * np.sin(t / 4.5) + rng.normal(0.0, 0.25, n_bars)
    opens = np.r_[wave[0], wave[:-1]]
    closes = wave
    highs = np.maximum(opens, closes) + np.abs(rng.normal(0.35, 0.25, n_bars))
    lows = np.minimum(opens, closes) - np.abs(rng.normal(0.35, 0.25, n_bars))
    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes},
        index=idx,
    )


def test_mode_a_strict_causality_no_lookahead() -> None:
    """Truncating future bars at cutoff T must never alter any trade entered before T."""
    full_m15 = _synthetic_m15(1600, seed=7)
    eval_start = full_m15.index[200]
    cutoff_time = full_m15.index[1000]
    truncated_m15 = full_m15[full_m15.index <= cutoff_time]

    for cluster in (False, True):
        full_trades = sweep_lab.run_mode_a(
            full_m15, "M15", 0.01, eval_start, cluster_confirm=cluster, dow_filter=False, rr=2.0
        )
        trunc_trades = sweep_lab.run_mode_a(
            truncated_m15,
            "M15",
            0.01,
            eval_start,
            cluster_confirm=cluster,
            dow_filter=False,
            rr=2.0,
        )
        # Every trade entering and exiting before cutoff_time must match identically
        expected = [
            (t.entry_time, round(t.entry, 6), round(t.sl, 6), round(t.tp, 6), round(t.r_net, 6))
            for t in full_trades
            if t.exit_time <= cutoff_time
        ]
        observed = [
            (t.entry_time, round(t.entry, 6), round(t.sl, 6), round(t.tp, 6), round(t.r_net, 6))
            for t in trunc_trades
            if t.exit_time <= cutoff_time
        ]
        assert observed == expected


def test_mode_b_multitimeframe_strict_causality_no_lookahead() -> None:
    """HTF (H1/H4) state in Mode B must only become visible after HTF candle close."""
    full_m15 = _synthetic_m15(2400, seed=19)
    full_h1 = sweep_lab.resample_ohlc(full_m15, "1h", expected_subbars=4)
    eval_start = full_m15.index[300]
    cutoff_time = full_m15.index[1600]

    trunc_m15 = full_m15[full_m15.index < cutoff_time]
    trunc_h1 = sweep_lab.resample_ohlc(trunc_m15, "1h", expected_subbars=4)

    for style in ("market", "ob_limit", "poi_cluster"):
        full_trades = sweep_lab.run_mode_b(
            full_h1, "H1", full_m15, "M15", 0.01, eval_start, entry_style=style, rr=2.0
        )
        trunc_trades = sweep_lab.run_mode_b(
            trunc_h1, "H1", trunc_m15, "M15", 0.01, eval_start, entry_style=style, rr=2.0
        )
        expected = [
            (t.entry_time, round(t.entry, 6), round(t.sl, 6), round(t.tp, 6))
            for t in full_trades
            if t.exit_time < cutoff_time
        ]
        observed = [
            (t.entry_time, round(t.entry, 6), round(t.sl, 6), round(t.tp, 6))
            for t in trunc_trades
            if t.exit_time < cutoff_time
        ]
        assert observed == expected


def test_same_bar_sl_and_tp_resolves_to_sl_with_exact_net_r() -> None:
    """BT-002: ambiguous intrabar touch of both SL and TP resolves conservatively to -1.0R."""
    idx = pd.date_range("2025-01-01", periods=3, freq="1h", tz="UTC")
    opens = np.array([100.0, 100.0, 100.0])
    highs = np.array([101.0, 120.0, 101.0])  # Bar 1 hits both SL (98) and TP (~104.3)
    lows = np.array([99.0, 97.0, 99.0])
    res_ambig = sweep_lab.simulate_market_trade(
        1, 1, 98.0, 2.0, 0.1, opens, highs, lows, idx, pd.Timedelta(hours=1)
    )
    assert res_ambig is not None
    assert res_ambig.r_net == -1.0

    # Clean win on bar 2 must yield exact +rr net R after fees & slippage
    lows_win = np.array([99.0, 99.5, 99.5])
    highs_win = np.array([101.0, 101.0, 120.0])
    res_win = sweep_lab.simulate_market_trade(
        1, 1, 98.0, 3.0, 0.1, opens, highs_win, lows_win, idx, pd.Timedelta(hours=1)
    )
    assert res_win is not None
    assert res_win.r_net == 3.0
