"""XGBoost regressor for tabular H1 features.

Responsibilities (to be implemented):
    - Build an ``xgboost.XGBRegressor`` from ``configs/models.yaml``.
    - Train one model per horizon with early stopping on the validation split.
    - Save / load models under ``artifacts/models/``.

STATUS: PLACEHOLDER - no logic implemented yet.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


class XGBoostForecaster:
    """Wrapper around ``xgboost.XGBRegressor`` for a single forecast horizon."""

    def __init__(self, params: dict[str, Any], random_seed: int = 42) -> None:
        self.params = params
        self.random_seed = random_seed

    def fit(
        self,
        X_train: pd.DataFrame,  # noqa: N803
        y_train: pd.Series,
        X_valid: pd.DataFrame,  # noqa: N803
        y_valid: pd.Series,
    ) -> XGBoostForecaster:
        """Train with early stopping on the validation set."""
        raise NotImplementedError("XGBoostForecaster.fit is planned for step 4 (training).")

    def predict(self, X: pd.DataFrame) -> pd.Series:  # noqa: N803
        """Predict the target for each row of ``X``."""
        raise NotImplementedError("XGBoostForecaster.predict is planned for step 4 (training).")

    def save(self, path: Path) -> None:
        """Persist the trained model."""
        raise NotImplementedError("XGBoostForecaster.save is planned for step 4 (training).")
