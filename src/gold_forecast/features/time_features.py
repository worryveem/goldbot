"""Calendar and gap features, evaluated at the prediction origin.

Convention: ``prediction_origin = candle open time + 1 bar`` (the moment the candle has
closed and a forecast can be made). All calendar values use that instant in **UTC**;
the machine's local time zone is never involved. Example: the candle opening Monday
09:00 UTC gives hour_utc = 10, day_of_week = 0.

    hour_utc, day_of_week (0 = Monday), month
    hour_sin/cos = sin/cos(2*pi*hour/24); day_sin/cos = sin/cos(2*pi*dow/7)
    is_weekend   1 if the origin falls on Saturday/Sunday UTC. In this market that only
                 happens for the first candles after the weekly open on Sunday evening.
    is_after_gap 1 if the previous candle opened more than 1 bar earlier (first candle
                 after a daily break, weekend, holiday or missing data); NaN for the very
                 first candle of the history (unknown).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from gold_forecast.features.base import BlockBuilder, FeatureBlock

ONE_HOUR = pd.Timedelta(hours=1)


def prediction_origin(index: pd.DatetimeIndex, bar: pd.Timedelta = ONE_HOUR) -> pd.DatetimeIndex:
    """Close time of each candle (open time + bar length), i.e. when it can be used."""
    idx = pd.DatetimeIndex(index)
    if idx.tz is None:
        raise ValueError("Timestamps must be timezone-aware UTC")
    return (idx + bar).tz_convert("UTC")


def time_features(df: pd.DataFrame, bar: pd.Timedelta = ONE_HOUR) -> FeatureBlock:
    """Cyclical UTC calendar features at prediction_origin, plus gap flags."""
    origin = prediction_origin(df.index, bar)
    hour = origin.hour.to_numpy(dtype="float64")
    dow = origin.day_of_week.to_numpy(dtype="float64")
    delta = df.index.to_series().diff()
    after_gap = (delta > bar).astype("float64").where(delta.notna())

    b = BlockBuilder(df.index, "time")
    cal = "calendar"
    b.add("hour_utc", hour, cal, "hour of prediction_origin (UTC, 0-23)")
    b.add("day_of_week", dow, cal, "weekday of prediction_origin (UTC, 0 = Monday)")
    b.add("month", origin.month.to_numpy(dtype="float64"), cal, "month of prediction_origin")
    b.add("is_weekend", (dow >= 5).astype("float64"), cal, "prediction_origin on Sat/Sun UTC")
    b.add("hour_sin", np.sin(2 * np.pi * hour / 24), cal, "sin(2*pi*hour_utc/24)")
    b.add("hour_cos", np.cos(2 * np.pi * hour / 24), cal, "cos(2*pi*hour_utc/24)")
    b.add("day_sin", np.sin(2 * np.pi * dow / 7), cal, "sin(2*pi*day_of_week/7)")
    b.add("day_cos", np.cos(2 * np.pi * dow / 7), cal, "cos(2*pi*day_of_week/7)")
    b.add("is_after_gap", after_gap, cal, "previous candle more than 1 bar earlier", warmup_bars=1)
    return b.build()
