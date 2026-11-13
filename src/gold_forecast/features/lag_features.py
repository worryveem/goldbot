"""Lag features: values of earlier candles, counted in BARS, with their real distance.

``x_lag_n`` at bar T is the value of the candle **n bars before T** (positive shift only,
never a future bar). Because the market closes every day and every weekend, n bars are
not always n hours: ``elapsed_hours_lag_n`` = hours between the open of bar T and the open
of the lagged bar, so a model (and a reader) can see when a lag reaches across a gap.
No column is called ``*_4h``: nothing here claims to be "4 hours ago" without checking.

Returns:
    return_1h      close_T / close_(T-1) - 1 only when bar T-1 opened exactly 1 hour
                   earlier; NaN after a gap (a weekend change is not a 1h return).
    bar_return     close_T / close_(previous bar) - 1 always (the change since the
                   previous candle, whatever the elapsed time; read with
                   ``elapsed_hours_lag_1`` / ``is_after_gap``).
    return_lag_n   return_1h of the bar n bars earlier (NaN if that return was across a gap).
"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from gold_forecast.analysis.statistics import hourly_returns
from gold_forecast.features.base import BlockBuilder, FeatureBlock

ONE_HOUR = pd.Timedelta(hours=1)


def lag_features(
    df: pd.DataFrame, lags: Sequence[int] = (1, 2, 3, 4, 6, 12, 24), bar: pd.Timedelta = ONE_HOUR
) -> FeatureBlock:
    """Returns plus close / return / range / tick-volume lags and elapsed hours."""
    if any(int(n) != n or n < 1 for n in lags):
        raise ValueError(f"lags must be positive integers, got {list(lags)}")
    close = df["close"].astype("float64")
    rng = df["high"].astype("float64") - df["low"].astype("float64")
    volume = df["tick_volume"].astype("float64")
    ret_1h = hourly_returns(df, bar)["return"]
    times = df.index.to_series()
    gap = {"nullable": True, "nan_reason": "time_gap", "gap_aware": True}

    b = BlockBuilder(df.index, "lag")
    b.add(
        "return_1h",
        ret_1h,
        "relative",
        "close/prev close - 1 when the previous candle is exactly 1h earlier",
        warmup_bars=1,
        **gap,
    )
    b.add(
        "bar_return",
        close / close.shift(1) - 1.0,
        "relative",
        "close / close of the previous candle - 1 (any elapsed time)",
        warmup_bars=1,
    )
    for n in lags:
        b.add(
            f"close_lag_{n}",
            close.shift(n),
            "price_level",
            f"close {n} bars earlier",
            warmup_bars=n,
        )
        b.add(
            f"return_lag_{n}",
            ret_1h.shift(n),
            "relative",
            f"return_1h of the candle {n} bars earlier",
            warmup_bars=n + 1,
            **gap,
        )
        b.add(
            f"range_lag_{n}",
            rng.shift(n),
            "price_level",
            f"high - low of the candle {n} bars earlier",
            warmup_bars=n,
        )
        b.add(
            f"tick_volume_lag_{n}",
            volume.shift(n),
            "activity",
            f"tick volume {n} bars earlier",
            warmup_bars=n,
        )
        b.add(
            f"elapsed_hours_lag_{n}",
            (times - times.shift(n)) / ONE_HOUR,
            "calendar",
            f"hours between this candle and the candle {n} bars earlier",
            warmup_bars=n,
        )
    return b.build()
