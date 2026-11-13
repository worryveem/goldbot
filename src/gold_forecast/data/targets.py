"""Forecast targets aligned on the real UTC timeline (never by row position).

Timestamps (``t`` = candle open time, the ``time`` index of every frame):

    prediction_origin  = t + 1h        candle t has closed; a forecast can be made
    target candle (h)  = candle opening at t + h hours
    target_time_<h>h   = t + h + 1h = prediction_origin + h   (target candle close time)

Example: candle 09:00-10:00 UTC -> origin 10:00; the 1h target is the close of the
10:00-11:00 candle (target_time 11:00); the 4h target is the close of the 13:00-14:00
candle (target_time 14:00).

Targets:
    target_close_<h>h   close of the target candle
    target_return_<h>h  target_close / close_t - 1

Availability (``target_available_<h>h``): the target candle must exist exactly h hours
later and, with ``require_contiguous=True``, so must every candle t+1h ... t+h (no
weekend, daily break, holiday or missing bar inside the horizon). The target candle must
also have closed by ``as_of`` (default: close time of the last candle in the data).
Unavailable targets are NaN - never shifted across a gap, forward-filled or interpolated.
``shift(-h)`` is deliberately not used: across a weekend it would label Friday's last
candle with Monday's price.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from gold_forecast.data.quality import GapRules

ONE_HOUR = pd.Timedelta(hours=1)
PREDICTION_ORIGIN = "prediction_origin"
UNAVAILABLE_REASONS: tuple[str, ...] = (
    "end_of_data",
    "weekend",
    "daily_break",
    "unclassified_gap",
)


def target_column_name(horizon_hours: int, price_column: str = "close") -> str:
    """Return the canonical target column name, e.g. ``target_close_1h``."""
    if horizon_hours <= 0:
        raise ValueError(f"horizon_hours must be positive, got {horizon_hours}")
    return f"target_{price_column}_{horizon_hours}h"


def target_return_column_name(horizon_hours: int) -> str:
    """``target_return_<h>h``."""
    target_column_name(horizon_hours)
    return f"target_return_{horizon_hours}h"


def target_time_column_name(horizon_hours: int) -> str:
    """``target_time_<h>h``: close time of the target candle (UTC)."""
    target_column_name(horizon_hours)
    return f"target_time_{horizon_hours}h"


def target_available_column_name(horizon_hours: int) -> str:
    """``target_available_<h>h``: True when the target is valid for training."""
    target_column_name(horizon_hours)
    return f"target_available_{horizon_hours}h"


def target_value_columns(horizons: Sequence[int], price_column: str = "close") -> list[str]:
    """Every target value column (close and return) for ``horizons``."""
    cols: list[str] = []
    for h in horizons:
        cols += [target_column_name(h, price_column), target_return_column_name(h)]
    return cols


def target_metadata_columns(horizons: Sequence[int]) -> list[str]:
    """Origin, target times and availability flags (never model inputs)."""
    cols = [PREDICTION_ORIGIN]
    for h in horizons:
        cols += [target_time_column_name(h), target_available_column_name(h)]
    return cols


def _check_index(df: pd.DataFrame) -> pd.DatetimeIndex:
    idx = df.index
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None:
        raise ValueError("Targets need a timezone-aware (UTC) DatetimeIndex of candle open times")
    if not idx.is_monotonic_increasing or idx.has_duplicates:
        raise ValueError("Targets need a sorted, unique time index")
    return idx


def bar_exists_after(index: pd.DatetimeIndex, k: int, bar: pd.Timedelta = ONE_HOUR) -> np.ndarray:
    """Boolean array: does a candle open exactly ``k`` bars of clock time after each row?"""
    return np.asarray((index + k * bar).isin(index))


def make_targets(
    df: pd.DataFrame,
    horizons_hours: Sequence[int] = (1, 4),
    price_column: str = "close",
    *,
    bar: pd.Timedelta = ONE_HOUR,
    require_contiguous: bool = True,
    as_of: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Return a copy of ``df`` with clock-aligned targets and their metadata.

    Adds ``prediction_origin`` and, per horizon, ``target_close_<h>h``,
    ``target_return_<h>h``, ``target_time_<h>h`` and ``target_available_<h>h``.
    ``df`` must be candles indexed by a sorted, unique UTC open-time index.
    """
    idx = _check_index(df)
    if not horizons_hours or any(int(h) != h or h <= 0 for h in horizons_hours):
        raise ValueError(f"horizons_hours must be positive integers, got {list(horizons_hours)}")
    price = df[price_column].astype("float64")
    origin = idx + bar
    cutoff = pd.Timestamp(as_of) if as_of is not None else (idx[-1] + bar if len(idx) else None)
    out = df.copy()
    out[PREDICTION_ORIGIN] = origin
    exists = {k: bar_exists_after(idx, k, bar) for k in range(1, max(horizons_hours) + 1)}
    for h in horizons_hours:
        target_time = origin + h * bar
        available = exists[h].copy()
        if require_contiguous:
            for k in range(1, h):
                available &= exists[k]
        if cutoff is not None:
            available &= np.asarray(target_time <= cutoff)
        future_close = price.reindex(idx + h * bar).to_numpy()
        target_close = np.where(available, future_close, np.nan)
        out[target_column_name(h, price_column)] = target_close
        out[target_return_column_name(h)] = target_close / price.to_numpy() - 1.0
        out[target_time_column_name(h)] = target_time
        out[target_available_column_name(h)] = available
    return out


def unavailability_reasons(
    df: pd.DataFrame,
    horizon_hours: int,
    *,
    bar: pd.Timedelta = ONE_HOUR,
    require_contiguous: bool = True,
    rules: GapRules | None = None,
) -> pd.Series:
    """Why the ``horizon_hours`` target of each row is unavailable (``"available"`` if not).

    ``end_of_data``: the target candle would open after the last candle in the data.
    Otherwise the first missing candle inside the horizon is classified with the market
    calendar of ``GapRules``: ``weekend``, ``daily_break`` or ``unclassified_gap``
    (holiday, broker session change, missing data - no broker calendar is available).
    """
    idx = _check_index(df)
    rules = rules or GapRules()
    ks = range(1, horizon_hours + 1) if require_contiguous else [horizon_hours]
    missing = np.column_stack([~bar_exists_after(idx, k, bar) for k in ks])
    any_missing = missing.any(axis=1)
    first_k = np.asarray(list(ks))[missing.argmax(axis=1)]
    reasons = np.full(len(idx), "available", dtype=object)
    if any_missing.any():
        rows = np.flatnonzero(any_missing)
        first_missing = idx[rows] + pd.to_timedelta(first_k[rows], unit="h") * (bar / ONE_HOUR)
        categories = rules.categorize(first_missing)
        categories = np.where(categories == "unclassified", "unclassified_gap", categories)
        reasons[rows] = categories
    beyond = np.asarray(idx + horizon_hours * bar > idx[-1]) if len(idx) else np.array([])
    reasons[beyond & any_missing] = "end_of_data"
    return pd.Series(reasons, index=idx, name=f"unavailable_reason_{horizon_hours}h")
