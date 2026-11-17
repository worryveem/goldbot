"""Walk-forward metrics on aligned out-of-sample predictions.

Every comparison with the naive baseline uses **the same prediction origins**:
``align_with_naive`` inner-joins a model's predictions with the naive predictions of the
same fold and horizon on ``prediction_origin`` (and checks that target time, current and
actual close agree). Definitions (pre-registered):

- ``MAE_model = mean |actual_close - predicted_close|``, ``MAE_naive = mean |actual_close -
  current_close|`` (USD/oz);
- ``improvement_pct = (MAE_naive - MAE_model) / MAE_naive * 100`` (``None`` if MAE_naive
  is 0 - undefined, never replaced by a number);
- fold **win**: ``MAE_model < MAE_naive`` (strict; a tie is not a win);
- ``win_rate = wins / valid folds`` (exact fraction, no rounding);
- **return correlation**: Pearson (primary) and Spearman (secondary) between the predicted
  and the actual ``h``-hour return, on the same samples; ``None`` with a reason when there
  are fewer than ``min_samples`` samples or a series has zero variance (e.g. naive);
- **pooled** metrics are computed on the concatenated aligned samples of every valid fold
  (sample-weighted), never as an average of fold MAEs.

A positive return correlation is not a trading edge: it ignores costs, sizing and the
magnitude of the errors.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.evaluation.metrics import mae, mae_improvement, rmse

ALIGNED_COLUMNS: tuple[str, ...] = (
    "fold_id",
    "model_name",
    "horizon",
    "prediction_origin",
    "target_time",
    "current_close",
    "actual_close",
    "predicted_close",
    "naive_close",
    "actual_return",
    "predicted_return",
    "abs_error_model",
    "abs_error_naive",
    "loss_differential",
)
PRICE_TOL = 1e-6


def align_with_naive(model_pred: pd.DataFrame, naive_pred: pd.DataFrame, fold_id: str):
    """Model and naive predictions on the same origins (inner join, consistency checked)."""
    if model_pred.empty:
        raise ValueError(f"{fold_id}: empty model predictions")
    m = model_pred.set_index("prediction_origin")
    n = naive_pred.set_index("prediction_origin")
    if m.index.has_duplicates or n.index.has_duplicates:
        raise ValueError(f"{fold_id}: duplicated prediction origins")
    common = m.index.intersection(n.index).sort_values()
    missing = m.index.difference(n.index)
    if len(missing):
        raise ValueError(f"{fold_id}: {len(missing)} model origins have no naive forecast")
    m, n = m.loc[common], n.loc[common]
    if not (m["target_time"] == n["target_time"]).all():
        raise ValueError(f"{fold_id}: target times differ between model and naive")
    for col in ("current_close", "actual_close"):
        if not np.allclose(m[col], n[col], rtol=0, atol=PRICE_TOL):
            raise ValueError(f"{fold_id}: {col} differs between model and naive")
    actual = m["actual_close"].to_numpy(dtype="float64")
    abs_m = np.abs(actual - m["predicted_close"].to_numpy(dtype="float64"))
    abs_n = np.abs(actual - n["predicted_close"].to_numpy(dtype="float64"))
    out = pd.DataFrame(
        {
            "fold_id": fold_id,
            "model_name": str(m["model_name"].iloc[0]),
            "horizon": int(m["horizon"].iloc[0]),
            "prediction_origin": common,
            "target_time": m["target_time"].to_numpy(),
            "current_close": m["current_close"].to_numpy(dtype="float64"),
            "actual_close": actual,
            "predicted_close": m["predicted_close"].to_numpy(dtype="float64"),
            "naive_close": n["predicted_close"].to_numpy(dtype="float64"),
            "actual_return": m["actual_return"].to_numpy(dtype="float64"),
            "predicted_return": m["predicted_return"].to_numpy(dtype="float64"),
            "abs_error_model": abs_m,
            "abs_error_naive": abs_n,
            "loss_differential": abs_n - abs_m,
        }
    )
    return out[list(ALIGNED_COLUMNS)].reset_index(drop=True)


def correlation(
    x: np.ndarray, y: np.ndarray, method: str = "pearson", min_samples: int = 30
) -> tuple[float | None, str]:
    """Correlation and a status (``ok`` / ``insufficient_samples`` / ``zero_variance``)."""
    from scipy import stats

    a = np.asarray(x, dtype="float64")
    b = np.asarray(y, dtype="float64")
    if a.shape != b.shape:
        raise ValueError("correlation inputs must have the same length")
    keep = np.isfinite(a) & np.isfinite(b)
    a, b = a[keep], b[keep]
    if len(a) < max(min_samples, 3):
        return None, "insufficient_samples"
    if np.ptp(a) == 0 or np.ptp(b) == 0:
        return None, "zero_variance"
    if method == "pearson":
        value = stats.pearsonr(a, b).statistic
    elif method == "spearman":
        value = stats.spearmanr(a, b).statistic
    else:
        raise ValueError(f"Unknown correlation method {method!r}")
    return float(value), "ok"


def sample_metrics(aligned: pd.DataFrame, min_corr_samples: int = 30) -> dict[str, Any]:
    """MAE, naive MAE, improvement, win, correlations of one aligned sample set."""
    if aligned.empty:
        raise ValueError("No aligned samples")
    actual = aligned["actual_close"].to_numpy()
    mae_m = mae(actual, aligned["predicted_close"])
    mae_n = mae(actual, aligned["naive_close"])
    pearson, p_status = correlation(
        aligned["predicted_return"], aligned["actual_return"], "pearson", min_corr_samples
    )
    spearman, _ = correlation(
        aligned["predicted_return"], aligned["actual_return"], "spearman", min_corr_samples
    )
    pred_dir = np.sign(aligned["predicted_return"].to_numpy())
    act_dir = np.sign(aligned["actual_return"].to_numpy())
    called = (pred_dir != 0) & (act_dir != 0)
    return {
        "n": len(aligned),
        "mae": mae_m,
        "naive_mae": mae_n,
        "rmse": rmse(actual, aligned["predicted_close"]),
        "naive_rmse": rmse(actual, aligned["naive_close"]),
        "improvement_pct": mae_improvement(mae_n, mae_m),
        "mean_loss_differential": float(aligned["loss_differential"].mean()),
        "win": bool(mae_m < mae_n),
        "return_corr_pearson": pearson,
        "return_corr_status": p_status,
        "return_corr_spearman": spearman,
        "directional_accuracy": float((pred_dir[called] == act_dir[called]).mean())
        if called.any()
        else None,
        "first_origin": aligned["prediction_origin"].min(),
        "last_origin": aligned["prediction_origin"].max(),
    }


def fold_win_rate(wins: list[bool]) -> dict[str, Any]:
    """Wins / valid folds as an exact fraction (and a float for display)."""
    valid = len(wins)
    n_wins = int(sum(bool(w) for w in wins))
    return {
        "valid_folds": valid,
        "winning_folds": n_wins,
        "win_rate": float(Fraction(n_wins, valid)) if valid else None,
        "win_rate_fraction": f"{n_wins}/{valid}",
    }


def meets_win_rate(n_wins: int, n_valid: int, threshold: float) -> bool:
    """``n_wins / n_valid >= threshold`` compared exactly (``0.70`` means 7/10, no rounding)."""
    if n_valid <= 0:
        return False
    return Fraction(n_wins, n_valid) >= Fraction(str(threshold))


def leave_one_fold_out(aligned: pd.DataFrame) -> pd.DataFrame:
    """Pooled improvement when each fold is removed (dependence on single folds)."""
    rows = []
    for fold_id in sorted(aligned["fold_id"].unique()):
        rest = aligned[aligned["fold_id"] != fold_id]
        if rest.empty:
            continue
        mae_m = mae(rest["actual_close"], rest["predicted_close"])
        mae_n = mae(rest["actual_close"], rest["naive_close"])
        rows.append(
            {"left_out": fold_id, "n": len(rest), "improvement_pct": mae_improvement(mae_n, mae_m)}
        )
    return pd.DataFrame(rows)


def grouped_metrics(aligned: pd.DataFrame, by: str) -> pd.DataFrame:
    """MAE / naive MAE / improvement per group (e.g. calendar year or volatility regime)."""
    rows = []
    for key, g in aligned.groupby(by, sort=True):
        mae_m = mae(g["actual_close"], g["predicted_close"])
        mae_n = mae(g["actual_close"], g["naive_close"])
        rows.append(
            {
                by: key,
                "n": len(g),
                "mae": mae_m,
                "naive_mae": mae_n,
                "improvement_pct": mae_improvement(mae_n, mae_m),
            }
        )
    return pd.DataFrame(rows)
