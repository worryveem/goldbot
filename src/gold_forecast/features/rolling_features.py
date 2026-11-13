"""Rolling features over the last N BARS (right-aligned: bar T and the N-1 bars before it).

A window of 24 bars covers 24 observed candles, which is more than 24 clock hours when a
daily break or a weekend falls inside it; names therefore say ``_<N>`` (bars), not hours.
No window is centred and nothing after bar T is used.

min_periods:
    - price, range and volume statistics need the full window (``min_periods = N``);
    - return statistics use only **valid 1h returns** (``return_1h``; returns across gaps
      are NaN and are skipped) and need at least ``max(2, N // 2)`` of them in the window.
      They are required features: a row where too few valid returns exist is reported
      as incomplete (``time_gap``) instead of being filled.

Derived scale-free features (NaN when the denominator is 0, documented):
    close_zscore_N          (close - mean_N) / std_N
    close_range_position_N  (close - min_N) / (max_N - min_N), 0 = at the N-bar low
"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from gold_forecast.analysis.statistics import hourly_returns
from gold_forecast.features.base import BlockBuilder, FeatureBlock

ONE_HOUR = pd.Timedelta(hours=1)


def return_min_periods(window: int) -> int:
    """Minimum number of valid 1h returns required in a window of ``window`` bars."""
    return max(2, window // 2)


def rolling_features(
    df: pd.DataFrame, windows: Sequence[int] = (6, 12, 24, 48), bar: pd.Timedelta = ONE_HOUR
) -> FeatureBlock:
    """Right-aligned rolling statistics of close, 1h returns, tick volume and range."""
    if any(int(w) != w or w < 2 for w in windows):
        raise ValueError(f"rolling windows must be integers >= 2, got {list(windows)}")
    close = df["close"].astype("float64")
    o = df["open"].astype("float64")
    rng = df["high"].astype("float64") - df["low"].astype("float64")
    volume = df["tick_volume"].astype("float64")
    ret_1h = hourly_returns(df, bar)["return"]
    undefined = {"nullable": True, "nan_reason": "undefined_division"}

    b = BlockBuilder(df.index, "rolling")
    for w in windows:
        full = {"warmup_bars": w - 1}
        roll = close.rolling(w, min_periods=w)
        mean, std, low, high = roll.mean(), roll.std(), roll.min(), roll.max()
        b.add(f"close_mean_{w}", mean, "price_level", f"mean close of last {w} bars", **full)
        b.add(f"close_std_{w}", std, "price_level", f"std of close over last {w} bars", **full)
        b.add(f"close_min_{w}", low, "price_level", f"min close of last {w} bars", **full)
        b.add(f"close_max_{w}", high, "price_level", f"max close of last {w} bars", **full)
        b.add(
            f"close_zscore_{w}",
            (close - mean) / std.where(std > 0),
            "relative",
            f"(close - mean_{w}) / std_{w}",
            **full,
            **undefined,
        )
        b.add(
            f"close_range_position_{w}",
            (close - low) / (high - low).where(high > low),
            "relative",
            f"(close - min_{w}) / (max_{w} - min_{w})",
            **full,
            **undefined,
        )
        mp = return_min_periods(w)
        r_roll = ret_1h.rolling(w, min_periods=mp)
        gap = {"warmup_bars": mp, "gap_aware": True}  # first return exists at bar 1
        b.add(
            f"return_mean_{w}",
            r_roll.mean(),
            "relative",
            f"mean of valid 1h returns in last {w} bars (>= {mp} needed)",
            **gap,
        )
        b.add(
            f"return_std_{w}",
            r_roll.std(),
            "relative",
            f"std of valid 1h returns in last {w} bars (>= {mp} needed)",
            **gap,
        )
        b.add(
            f"tick_volume_mean_{w}",
            volume.rolling(w, min_periods=w).mean(),
            "activity",
            f"mean tick volume of last {w} bars",
            **full,
        )
        b.add(
            f"range_mean_{w}",
            rng.rolling(w, min_periods=w).mean(),
            "price_level",
            f"mean high - low of last {w} bars (USD)",
            **full,
        )
        b.add(
            f"range_pct_mean_{w}",
            (rng / o).rolling(w, min_periods=w).mean(),
            "relative",
            f"mean (high - low) / open of last {w} bars",
            **full,
        )
    return b.build()
