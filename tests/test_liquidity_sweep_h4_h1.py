"""Causality and M1 replay unit tests for ``scripts/27_liquidity_sweep_h4_h1_deep.py``."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_SPEC = importlib.util.spec_from_file_location(
    "liquidity_sweep_h4_h1_deep",
    Path(__file__).resolve().parents[1] / "scripts" / "27_liquidity_sweep_h4_h1_deep.py",
)
assert _SPEC is not None and _SPEC.loader is not None
deep = importlib.util.module_from_spec(_SPEC)
sys.modules["liquidity_sweep_h4_h1_deep"] = deep
_SPEC.loader.exec_module(deep)


def _synthetic_h1(n_bars: int = 1600, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-10-01", periods=n_bars, freq="1h", tz="UTC")
    t = np.arange(n_bars, dtype=np.float64)
    wave = 100.0 + 7.0 * np.sin(t / 30.0) + 2.5 * np.sin(t / 7.0) + rng.normal(0.0, 0.4, n_bars)
    opens = np.r_[wave[0], wave[:-1]]
    closes = wave
    highs = np.maximum(opens, closes) + np.abs(rng.normal(0.6, 0.3, n_bars))
    lows = np.minimum(opens, closes) - np.abs(rng.normal(0.6, 0.3, n_bars))
    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes},
        index=idx,
    )


def test_signal_generation_strict_causality_all_architectures() -> None:
    """Truncating future H1/H4 bars at cutoff T must never alter signals emitted <= T."""
    full_h1 = _synthetic_h1(1600, seed=17)
    full_h4 = deep.resample_ohlc(full_h1, "4h", expected_subbars=4)
    eval_start = full_h1.index[320]
    cutoff = full_h1.index[1120]  # aligned to H4 boundary

    trunc_h1 = full_h1[full_h1.index < cutoff]
    trunc_h4 = deep.resample_ohlc(trunc_h1, "4h", expected_subbars=4)

    configs = (
        deep.DeepConfig("t1", "H4", "H4", "ob_limit", "fib_m027", dow_align=True, vol_filter=True),
        deep.DeepConfig("t2", "H4", "H4", "cluster_mkt", "fixed_4r", dow_align=True),
        deep.DeepConfig("t3", "H4", "H4", "poi_limit", "fixed_3r"),
        deep.DeepConfig("t4", "H4", "H1", "choch_mkt", "fib_m027", min_leg_atr=2.5),
    )
    for cfg in configs:
        full_plans = deep.generate_signals(full_h1, full_h4, 0.01, cfg, eval_start=eval_start)
        trunc_plans = deep.generate_signals(trunc_h1, trunc_h4, 0.01, cfg, eval_start=eval_start)
        expected = [p for p in full_plans if p.placed_time <= cutoff]
        assert trunc_plans == expected


def test_m1_replay_resolves_limit_fill_and_no_overlap() -> None:
    """M1 replay fills resting limit accurately and enforces no_overlap when enabled."""
    idx = pd.date_range("2025-01-01 04:00", periods=30, freq="1min", tz="UTC")
    opens = np.full(30, 102.0)
    highs = np.full(30, 102.5)
    lows = np.full(30, 101.5)
    # Minute 5 dips to fill BUY limit at 100.0; minute 15 rallies to hit TP (~108.4)
    lows[5] = 99.8
    highs[15] = 112.0
    m1 = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": opens}, index=idx)

    p1 = deep.SignalPlan(
        order_type="limit",
        side=1,
        placed_bar=0,
        placed_time=pd.Timestamp("2025-01-01 04:00", tz="UTC"),
        expiry_time=pd.Timestamp("2025-01-01 04:20", tz="UTC"),
        limit_price=100.0,
        sl=98.0,
        tp_mode="fixed_4r",
        fib_tp_price=110.0,
        rr_fixed=4.0,
    )
    p2 = deep.SignalPlan(
        order_type="market",
        side=1,
        placed_bar=1,
        placed_time=pd.Timestamp("2025-01-01 04:08", tz="UTC"),
        expiry_time=pd.Timestamp("2025-01-01 04:09", tz="UTC"),
        limit_price=102.0,
        sl=98.0,
        tp_mode="fixed_4r",
        fib_tp_price=120.0,
        rr_fixed=4.0,
    )

    trades_overlap = deep.execute_plans_on_bars([p1, p2], m1, 1, 0.01, no_overlap=False)
    trades_single = deep.execute_plans_on_bars([p1, p2], m1, 1, 0.01, no_overlap=True)
    assert len(trades_overlap) == 1  # p2 still open at minute 29 so excluded (BT-005)
    assert len(trades_single) == 1
    assert trades_single[0].entry == 100.0
    assert trades_single[0].entry_time == idx[5]
    assert trades_single[0].r_net == 4.0
