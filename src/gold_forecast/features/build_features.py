"""Feature engineering for XAUUSD H1 forecasting.

Planned feature groups (to be implemented):
    - Returns and log-returns over several look-back windows.
    - Rolling statistics (mean, std, min, max) of close and volatility.
    - Candle shape: body, upper / lower wick, high-low range.
    - Volume / spread features (tick_volume, spread).
    - Calendar features derived from the UTC timestamp (hour of day, day of week).

Leakage rule: a feature at time t may only use candles with open time <= t.
Rolling windows must be right-aligned (no ``center=True``), and any scaler is
fitted on the training split only.

STATUS: PLACEHOLDER - no logic implemented yet.
"""

from __future__ import annotations

import pandas as pd


def build_features(df: pd.DataFrame, config: dict | None = None) -> pd.DataFrame:
    """Return a feature matrix indexed like ``df`` using only past information."""
    raise NotImplementedError("build_features is planned for step 3 (feature engineering).")
