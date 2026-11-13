"""Naive persistence baseline: predicted close(t + h) = close(t).

The forecast for every horizon is the close of the candle that has just closed at the
prediction origin, so the predicted return is exactly 0 and the predicted change is 0.
Consequences for evaluation (see ``evaluation/metrics.py``):

- MAE / RMSE are well defined: they measure how much the price actually moves in h hours;
- directional accuracy is N/A: a predicted change of 0 is "no call", never counted as
  up or down.

Every ML/DL model is compared with this baseline on exactly the same samples.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

STRATEGIES: tuple[str, ...] = ("persistence",)


class PersistenceBaseline:
    """Predict the last observed close for every horizon (no parameters to learn)."""

    strategy = "persistence"

    def __init__(self, price_column: str = "close") -> None:
        self.price_column = price_column

    @classmethod
    def from_config(cls, baseline_cfg: dict[str, Any] | None) -> PersistenceBaseline:
        """Build from the ``baseline`` section of ``models.yaml``."""
        strategy = (baseline_cfg or {}).get("strategy", "persistence")
        if strategy not in STRATEGIES:
            raise ValueError(f"Unknown baseline strategy {strategy!r}; expected {STRATEGIES}")
        return cls()

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> PersistenceBaseline:  # noqa: N803
        """No-op (kept for a scikit-learn-like interface); nothing is learned."""
        return self

    def _current_close(self, X: pd.DataFrame) -> pd.Series:  # noqa: N803
        if self.price_column not in X.columns:
            raise KeyError(f"Baseline needs the current '{self.price_column}' column")
        close = X[self.price_column].astype("float64")
        if not np.isfinite(close.to_numpy()).all():
            raise ValueError("Current close contains NaN/Inf; cannot form a persistence forecast")
        return close

    def predict(self, X: pd.DataFrame) -> pd.Series:  # noqa: N803
        """Predicted future close = current close (same index as ``X``, a new Series)."""
        return self._current_close(X).copy().rename("predicted_close")

    def predict_return(self, X: pd.DataFrame) -> pd.Series:  # noqa: N803
        """Predicted future return = 0 for every row."""
        close = self._current_close(X)
        return pd.Series(0.0, index=close.index, name="predicted_return")
