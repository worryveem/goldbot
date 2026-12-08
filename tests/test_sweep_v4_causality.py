"""Causality (zero look-ahead) & M1 replay tests for ``scripts/32_sweep_v4_blind_verify.py``."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_SPEC = importlib.util.spec_from_file_location(
    "sweep_v4",
    Path(__file__).resolve().parents[1] / "scripts" / "32_sweep_v4_blind_verify.py",
)
assert _SPEC is not None and _SPEC.loader is not None
v4 = importlib.util.module_from_spec(_SPEC)
sys.modules["sweep_v4"] = v4
_SPEC.loader.exec_module(v4)


def _synthetic_h4(n_bars: int = 1200, seed: int = 23) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2022-01-01", periods=n_bars, freq="4h", tz="UTC")
    t = np.arange(n_bars, dtype=np.float64)
    wave = 100.0 + 14.0 * np.sin(t / 45.0) + 4.0 * np.sin(t / 11.0) + rng.normal(0.0, 0.8, n_bars)
    opens = np.r_[wave[0], wave[:-1]]
    closes = wave
    highs = np.maximum(opens, closes) + np.abs(rng.normal(1.2, 0.6, n_bars))
    lows = np.minimum(opens, closes) - np.abs(rng.normal(1.2, 0.6, n_bars))
    vols = np.abs(rng.normal(1000.0, 400.0, n_bars)) + 200.0
    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols},
        index=idx,
    )


def test_frozen_systems_strict_causality_no_lookahead() -> None:
    """Truncating future H4 bars at cutoff T must never alter trades closed <= T."""
    full_h4 = _synthetic_h4(1200, seed=31)
    eval_start = full_h4.index[250]
    cutoff = full_h4.index[800]
    trunc_h4 = full_h4[full_h4.index < cutoff]

    for sys_cfg in v4.SYSTEMS:
        full_trades = v4.run_frozen_system("BTCUSDT", full_h4, sys_cfg, eval_start=eval_start)
        trunc_trades = v4.run_frozen_system("BTCUSDT", trunc_h4, sys_cfg, eval_start=eval_start)
        expected = [
            (t.entry_time, t.exit_time, t.side, round(t.entry, 6), round(t.r_net, 6))
            for t in full_trades
            if t.exit_time <= cutoff
        ]
        observed = [
            (t.entry_time, t.exit_time, t.side, round(t.entry, 6), round(t.r_net, 6))
            for t in trunc_trades
            if t.exit_time <= cutoff
        ]
        assert observed == expected
