"""Forecast evaluation metrics.

Planned metrics:
    - MAE  (mean absolute error, in USD)
    - RMSE (root mean squared error, in USD)
    - MAPE (mean absolute percentage error)
    - Directional accuracy (sign of predicted vs. actual price change)
    - Skill score vs. persistence baseline: 1 - MAE_model / MAE_baseline

STATUS: PLACEHOLDER - no logic implemented yet.
"""

from __future__ import annotations

import numpy.typing as npt

ArrayLike = npt.ArrayLike


def mae(y_true: ArrayLike, y_pred: ArrayLike) -> float:
    """Mean absolute error."""
    raise NotImplementedError("mae is planned for step 4 (evaluation).")


def rmse(y_true: ArrayLike, y_pred: ArrayLike) -> float:
    """Root mean squared error."""
    raise NotImplementedError("rmse is planned for step 4 (evaluation).")


def mape(y_true: ArrayLike, y_pred: ArrayLike) -> float:
    """Mean absolute percentage error (in %)."""
    raise NotImplementedError("mape is planned for step 4 (evaluation).")


def directional_accuracy(y_current: ArrayLike, y_true: ArrayLike, y_pred: ArrayLike) -> float:
    """Share of rows where the predicted move direction matches the actual one."""
    raise NotImplementedError("directional_accuracy is planned for step 4 (evaluation).")


def evaluate_forecast(y_true: ArrayLike, y_pred: ArrayLike) -> dict[str, float]:
    """Return all regression metrics as a dict."""
    raise NotImplementedError("evaluate_forecast is planned for step 4 (evaluation).")


__all__ = ["mae", "rmse", "mape", "directional_accuracy", "evaluate_forecast"]
