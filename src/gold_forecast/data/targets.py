"""Target construction and leakage-safe chronological splitting.

Target definition (``alignment: clock`` in ``configs/base.yaml``):
    target_close_<h>h at time t = close of the candle opening at t + h hours.
    If that candle does not exist (weekend, market break, missing data) the target
    is NaN and the row must be dropped - targets are never forward-filled.

Splitting:
    Train / Validation / Test are split chronologically (no shuffling) with a
    purge gap >= max horizon between splits so that no training target overlaps
    the validation / test period.

STATUS: ``target_column_name`` is implemented (naming convention);
``make_targets`` and ``chronological_split`` are PLACEHOLDERS.
"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd


def target_column_name(horizon_hours: int, price_column: str = "close") -> str:
    """Return the canonical target column name, e.g. ``target_close_1h``."""
    if horizon_hours <= 0:
        raise ValueError(f"horizon_hours must be positive, got {horizon_hours}")
    return f"target_{price_column}_{horizon_hours}h"


def make_targets(
    df: pd.DataFrame,
    horizons_hours: Sequence[int] = (1, 4),
    price_column: str = "close",
) -> pd.DataFrame:
    """Add one future-close target column per horizon, aligned by clock time (UTC).

    Args:
        df: closed H1 candles indexed by a sorted UTC ``DatetimeIndex``.
        horizons_hours: forecast horizons in hours.
        price_column: column to forecast.

    Returns:
        Copy of ``df`` with ``target_<price_column>_<h>h`` columns (NaN where the
        future candle does not exist).
    """
    raise NotImplementedError("make_targets is planned for step 3 (dataset building).")


def chronological_split(
    df: pd.DataFrame,
    train_ratio: float = 0.70,
    validation_ratio: float = 0.15,
    purge_gap_hours: int = 4,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Split ``df`` into train / validation / test in time order with purge gaps."""
    raise NotImplementedError("chronological_split is planned for step 3 (dataset building).")
