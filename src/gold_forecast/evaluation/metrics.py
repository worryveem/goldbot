"""Forecast evaluation metrics (pure NumPy, no model code).

Price metrics are in USD per troy ounce (the unit of ``close``):

    MAE   = mean(|y_true - y_pred|)
    RMSE  = sqrt(mean((y_true - y_pred)^2))
    MAPE  = mean(|y_true - y_pred| / |y_true|) * 100

Improvement vs. baseline (in %):

    improvement = (MAE_baseline - MAE_model) / MAE_baseline * 100

positive = better than the baseline, negative = worse; ``None`` when MAE_baseline == 0
(undefined, never replaced by an arbitrary number).

Directional metrics compare the *change from the current close*:

    actual_change    = actual_future_close    - current_close
    predicted_change = predicted_future_close - current_close

``direction(change) = +1 if change > tol, -1 if change < -tol, else 0`` (``tol`` defaults
to 0.0, i.e. exactly zero). Then:

    - rows with actual direction 0 ("flat actual") are excluded from every directional
      metric: there is no up/down to be right or wrong about;
    - rows with predicted direction 0 are "no call": the forecast states no direction.
      They are NOT counted as "up" (or "down"). They are excluded from the accuracy, but
      reported through ``coverage`` and they count as misses in the recalls;
    - ``directional_accuracy`` = share of correct directions over rows where both the
      actual and the predicted direction are non-zero. ``None`` (N/A) when there is no
      such row, e.g. the persistence baseline, which always predicts a change of 0;
    - ``coverage`` = share of rows with a non-zero actual direction where the model made
      a call.

Return metrics (``return_mae`` / ``return_rmse``) are in return units (fraction). They are
reported for return models but must never be compared with USD price errors.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

ArrayLike = npt.ArrayLike


def _as_float_arrays(*arrays: ArrayLike) -> tuple[np.ndarray, ...]:
    """Convert to 1-D float64 arrays of equal, non-zero length with finite values."""
    out = tuple(np.asarray(a, dtype="float64").reshape(-1) for a in arrays)
    lengths = {len(a) for a in out}
    if len(lengths) != 1:
        raise ValueError(f"Arrays must have the same length, got {sorted(lengths)}")
    if not out[0].size:
        raise ValueError("Cannot compute metrics on empty arrays")
    for a in out:
        if not np.isfinite(a).all():
            raise ValueError("Metric inputs contain NaN or Inf; filter unlabelled rows first")
    return out


def mae(y_true: ArrayLike, y_pred: ArrayLike) -> float:
    """Mean absolute error (same unit as the inputs)."""
    t, p = _as_float_arrays(y_true, y_pred)
    return float(np.mean(np.abs(t - p)))


def rmse(y_true: ArrayLike, y_pred: ArrayLike) -> float:
    """Root mean squared error (same unit as the inputs)."""
    t, p = _as_float_arrays(y_true, y_pred)
    return float(np.sqrt(np.mean((t - p) ** 2)))


def mape(y_true: ArrayLike, y_pred: ArrayLike) -> float:
    """Mean absolute percentage error (in %). Refuses zero true values."""
    t, p = _as_float_arrays(y_true, y_pred)
    if np.any(t == 0):
        raise ValueError("MAPE is undefined when y_true contains zeros")
    return float(np.mean(np.abs(t - p) / np.abs(t)) * 100.0)


def mae_improvement(mae_baseline: float, mae_model: float) -> float | None:
    """``(MAE_baseline - MAE_model) / MAE_baseline * 100``; ``None`` if MAE_baseline == 0."""
    if not (np.isfinite(mae_baseline) and np.isfinite(mae_model)):
        raise ValueError("MAE values must be finite")
    if mae_baseline < 0 or mae_model < 0:
        raise ValueError("MAE values cannot be negative")
    if mae_baseline == 0:
        return None
    return float((mae_baseline - mae_model) / mae_baseline * 100.0)


def direction(change: ArrayLike, zero_tolerance: float = 0.0) -> np.ndarray:
    """``+1`` / ``-1`` / ``0`` per element (``|change| <= zero_tolerance`` -> 0)."""
    if zero_tolerance < 0:
        raise ValueError("zero_tolerance must be >= 0")
    (c,) = _as_float_arrays(change)
    return np.where(c > zero_tolerance, 1, np.where(c < -zero_tolerance, -1, 0)).astype("int8")


def _ratio(num: int, den: int) -> float | None:
    return float(num / den) if den else None


def directional_metrics(
    y_current: ArrayLike,
    y_true: ArrayLike,
    y_pred: ArrayLike,
    zero_tolerance: float = 0.0,
) -> dict[str, Any]:
    """Directional accuracy, coverage and up/down precision / recall (see module doc)."""
    cur, t, p = _as_float_arrays(y_current, y_true, y_pred)
    actual = direction(t - cur, zero_tolerance)
    pred = direction(p - cur, zero_tolerance)
    moving = actual != 0
    called = pred != 0
    evaluated = moving & called
    correct = evaluated & (actual == pred)
    out: dict[str, Any] = {
        "n_total": int(len(t)),
        "n_flat_actual": int((~moving).sum()),
        "n_no_call": int((moving & ~called).sum()),
        "n_evaluated": int(evaluated.sum()),
        "n_correct": int(correct.sum()),
        "directional_accuracy": _ratio(int(correct.sum()), int(evaluated.sum())),
        "coverage": _ratio(int(evaluated.sum()), int(moving.sum())),
        "zero_tolerance": float(zero_tolerance),
    }
    for name, sign in (("up", 1), ("down", -1)):
        pred_s = moving & (pred == sign)
        act_s = actual == sign
        hit = int((pred_s & act_s).sum())
        out[f"n_actual_{name}"] = int(act_s.sum())
        out[f"n_predicted_{name}"] = int(pred_s.sum())
        out[f"precision_{name}"] = _ratio(hit, int(pred_s.sum()))
        out[f"recall_{name}"] = _ratio(hit, int(act_s.sum()))
    return out


def directional_accuracy(
    y_current: ArrayLike, y_true: ArrayLike, y_pred: ArrayLike, zero_tolerance: float = 0.0
) -> float | None:
    """Share of correct move directions; ``None`` (N/A) if no row has a call and a move."""
    return directional_metrics(y_current, y_true, y_pred, zero_tolerance)["directional_accuracy"]


def return_metrics(r_true: ArrayLike, r_pred: ArrayLike) -> dict[str, float]:
    """MAE / RMSE in return units (fraction, not %, not USD)."""
    return {"return_mae": mae(r_true, r_pred), "return_rmse": rmse(r_true, r_pred)}


def evaluate_forecast(
    y_true: ArrayLike,
    y_pred: ArrayLike,
    y_current: ArrayLike | None = None,
    zero_tolerance: float = 0.0,
) -> dict[str, Any]:
    """MAE, RMSE, MAPE (+ directional metrics when ``y_current`` is given)."""
    out: dict[str, Any] = {
        "n": int(np.asarray(y_true).size),
        "mae": mae(y_true, y_pred),
        "rmse": rmse(y_true, y_pred),
        "mape": mape(y_true, y_pred),
    }
    if y_current is not None:
        out.update(directional_metrics(y_current, y_true, y_pred, zero_tolerance))
    return out


__all__ = [
    "direction",
    "directional_accuracy",
    "directional_metrics",
    "evaluate_forecast",
    "mae",
    "mae_improvement",
    "mape",
    "return_metrics",
    "rmse",
]
