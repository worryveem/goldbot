"""Naive baseline forecasters.

The persistence baseline predicts close(t + h) = close(t). Every ML/DL model must
beat this baseline on the test set to be considered useful.

STATUS: PLACEHOLDER - no logic implemented yet.
"""

from __future__ import annotations

import pandas as pd


class PersistenceBaseline:
    """Predict the last observed close for every horizon."""

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> PersistenceBaseline:  # noqa: N803
        """No-op fit kept for a scikit-learn-like interface."""
        raise NotImplementedError("PersistenceBaseline.fit is planned for step 4 (training).")

    def predict(self, X: pd.DataFrame) -> pd.Series:  # noqa: N803
        """Return the current close as the forecast."""
        raise NotImplementedError("PersistenceBaseline.predict is planned for step 4 (training).")
