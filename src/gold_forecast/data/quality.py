"""Data quality checks for H1 candle data.

Responsibilities (to be implemented):
    - Validate the schema (required columns, dtypes, positive prices, high >= low ...).
    - Enforce a sorted, unique, timezone-aware UTC index.
    - Keep only closed candles.
    - Detect gaps and classify them: expected (weekends, daily maintenance break)
      vs. unexpected (missing data). Gaps are reported, never forward-filled.

STATUS: PLACEHOLDER - no logic implemented yet.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

REQUIRED_COLUMNS: tuple[str, ...] = (
    "open",
    "high",
    "low",
    "close",
    "tick_volume",
    "spread",
    "real_volume",
)


def validate_schema(df: pd.DataFrame) -> None:
    """Raise ``ValueError`` if required columns are missing or values are invalid."""
    raise NotImplementedError("validate_schema is planned for step 2 (data quality).")


def ensure_utc_index(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with a sorted, de-duplicated, UTC ``DatetimeIndex``."""
    raise NotImplementedError("ensure_utc_index is planned for step 2 (data quality).")


def drop_unclosed_candles(df: pd.DataFrame, now: datetime, bar_hours: int = 1) -> pd.DataFrame:
    """Drop candles whose close time (open time + bar length) is after ``now`` (UTC)."""
    raise NotImplementedError("drop_unclosed_candles is planned for step 2 (data quality).")


def detect_gaps(df: pd.DataFrame, expected_freq: str = "1h") -> pd.DataFrame:
    """Return a table of gaps with start, end, length and type (weekend / unexpected)."""
    raise NotImplementedError("detect_gaps is planned for step 2 (data quality).")
