"""Model comparison: metrics tables, validation-based selection, error by regime.

Rules enforced here:
    - Within one horizon, every model is scored on exactly the same samples (same
      ``prediction_origin`` set); otherwise ``compare_models`` raises.
    - All models are compared on the predicted **close in USD**; return errors are extra
      columns in return units and never mixed with USD errors.
    - Horizons are reported separately; nothing is averaged across 1h and 4h.
    - The best model per horizon is chosen by **validation MAE** only
      (``select_best_by_mae`` refuses any other split).
    - Volatility regimes use thresholds computed on train (stored in the registry), so the
      test split never influences them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.evaluation.metrics import (
    evaluate_forecast,
    mae,
    mae_improvement,
    return_metrics,
    rmse,
)

MODEL_LABELS: dict[str, str] = {
    "persistence": "Naive (persistence)",
    "direct_close": "XGBoost Direct",
    "future_return": "XGBoost Return",
}
# Model family key = model name without the horizon suffix (``xgb_return_4h`` ->
# ``xgb_return``). Families are identified by key, not by objective, because several
# families can share an objective (XGBoost, LSTM and GRU all predict future returns).
MODEL_KEYS: tuple[str, ...] = ("naive", "xgb_direct", "xgb_return", "lstm", "gru")
MODEL_KEY_LABELS: dict[str, str] = {
    "naive": "Naive (persistence)",
    "xgb_direct": "XGBoost Direct",
    "xgb_return": "XGBoost Return",
    "lstm": "LSTM",
    "gru": "GRU",
}
REGIMES: tuple[str, ...] = ("low", "medium", "high")
_HORIZON_SUFFIX = re.compile(r"_\d+h$")


def model_label(objective: str) -> str:
    """Display name of a model family from its objective (XGBoost-era helper)."""
    return MODEL_LABELS.get(objective, objective)


def model_key(model_name: str) -> str:
    """Family key of a model name: ``lstm_1h`` -> ``lstm``, ``naive_4h`` -> ``naive``."""
    return _HORIZON_SUFFIX.sub("", str(model_name))


def model_key_rank(key: str) -> int:
    """Fixed display order of model families (unknown families last)."""
    return MODEL_KEYS.index(key) if key in MODEL_KEYS else len(MODEL_KEYS)


def label_for(model_name: str, objective: str | None = None) -> str:
    """Display name of a model: by family key, falling back to the objective."""
    key = model_key(model_name)
    if key in MODEL_KEY_LABELS:
        return MODEL_KEY_LABELS[key]
    return model_label(objective) if objective else key


def _single(frame: pd.DataFrame, column: str) -> Any:
    values = frame[column].unique()
    if len(values) != 1:
        raise ValueError(f"Prediction frame mixes several {column} values: {values}")
    return values[0]


def metrics_for_predictions(frame: pd.DataFrame, zero_tolerance: float = 0.0) -> dict[str, Any]:
    """All metrics of one prediction frame (one model, one horizon, one split)."""
    out = evaluate_forecast(
        frame["actual_close"], frame["predicted_close"], frame["current_close"], zero_tolerance
    )
    out.update(return_metrics(frame["actual_return"], frame["predicted_return"]))
    return out


def compare_models(
    predictions: Iterable[pd.DataFrame], zero_tolerance: float = 0.0
) -> pd.DataFrame:
    """One row per (model, horizon): MAE, RMSE, DA, improvement vs. baseline, ..."""
    frames = list(predictions)
    if not frames:
        raise ValueError("No predictions to compare")
    rows = []
    by_horizon: dict[int, list[pd.DataFrame]] = {}
    for f in frames:
        by_horizon.setdefault(int(_single(f, "horizon")), []).append(f)
    for h, group in sorted(by_horizon.items()):
        reference = pd.DatetimeIndex(group[0]["prediction_origin"])
        for f in group[1:]:
            if not pd.DatetimeIndex(f["prediction_origin"]).equals(reference):
                raise ValueError(
                    f"{h}h: models are not evaluated on the same samples "
                    f"({_single(f, 'model_name')} vs {_single(group[0], 'model_name')})"
                )
        baselines = [f for f in group if _single(f, "objective") == "persistence"]
        base_mae = (
            mae(baselines[0]["actual_close"], baselines[0]["predicted_close"])
            if (baselines)
            else None
        )
        for f in group:
            m = metrics_for_predictions(f, zero_tolerance)
            rows.append(
                {
                    "model_name": _single(f, "model_name"),
                    "model": label_for(_single(f, "model_name"), _single(f, "objective")),
                    "model_key": model_key(_single(f, "model_name")),
                    "objective": _single(f, "objective"),
                    "horizon": h,
                    "split": _single(f, "split"),
                    "n": m["n"],
                    "first_origin": reference.min(),
                    "last_origin": reference.max(),
                    "mae": m["mae"],
                    "rmse": m["rmse"],
                    "mape": m["mape"],
                    "directional_accuracy": m["directional_accuracy"],
                    "da_n_evaluated": m["n_evaluated"],
                    "da_coverage": m["coverage"],
                    "n_flat_actual": m["n_flat_actual"],
                    "precision_up": m["precision_up"],
                    "recall_up": m["recall_up"],
                    "precision_down": m["precision_down"],
                    "recall_down": m["recall_down"],
                    "improvement_vs_baseline_pct": (
                        mae_improvement(base_mae, m["mae"]) if base_mae is not None else None
                    ),
                    "return_mae": m["return_mae"],
                    "return_rmse": m["return_rmse"],
                }
            )
    return pd.DataFrame(rows)


def select_best_by_mae(comparison: pd.DataFrame) -> dict[int, dict[str, Any]]:
    """Per horizon: lowest validation MAE wins. Refuses anything but validation rows."""
    splits = set(comparison["split"].unique())
    if splits != {"validation"}:
        raise ValueError(f"Model selection must use the validation split only, got {splits}")
    out = {}
    for h, group in comparison.groupby("horizon"):
        ranked = group.sort_values(["mae", "model_name"], kind="stable")
        out[int(h)] = {
            "best_model": str(ranked.iloc[0]["model_name"]),
            "criterion": "lowest validation MAE of the predicted close (USD)",
            "ranking": [
                {"model_name": r.model_name, "validation_mae": float(r.mae)}
                for r in ranked.itertuples()
            ],
        }
    return out


def _fmt(value: Any, pattern: str, na: str = "N/A") -> str:
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return na
    return pattern.format(value)


def comparison_markdown(comparison: pd.DataFrame, title: str | None = None) -> str:
    """Markdown table in the report format (DA of the baseline shown as N/A)."""
    lines = [f"### {title}", ""] if title else []
    lines += [
        "| Model | Horizon | n | MAE (USD) | RMSE (USD) | Directional Accuracy | "
        "DA coverage | Improvement vs Baseline |",
        "|---|---|---|---|---|---|---|---|",
    ]
    ordered = comparison.assign(
        _rank=comparison["model_name"].map(lambda n: model_key_rank(model_key(n)))
    ).sort_values(["horizon", "_rank", "model_name"], kind="stable")
    for r in ordered.itertuples():
        lines.append(
            f"| {r.model} | {r.horizon}H | {r.n:,} | {r.mae:.3f} | {r.rmse:.3f} | "
            f"{_fmt(r.directional_accuracy, '{:.2%}')} | {_fmt(r.da_coverage, '{:.1%}')} | "
            f"{_fmt(r.improvement_vs_baseline_pct, '{:+.2f}%')} |"
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Overfitting and volatility regimes
# ---------------------------------------------------------------------------


def train_vs_validation(train_cmp: pd.DataFrame, valid_cmp: pd.DataFrame) -> pd.DataFrame:
    """Side-by-side train (in-sample) and validation errors per model."""
    cols = ["model_name", "horizon", "mae", "rmse", "improvement_vs_baseline_pct"]
    merged = train_cmp[cols].merge(
        valid_cmp[cols], on=["model_name", "horizon"], suffixes=("_train", "_validation")
    )
    merged["mae_ratio_validation_to_train"] = merged["mae_validation"] / merged["mae_train"]
    return merged


def volatility_thresholds(train_values: pd.Series, quantiles: tuple[float, float]) -> list[float]:
    """Tercile-style thresholds from TRAIN values (finite only)."""
    values = pd.Series(train_values, dtype="float64")
    values = values[np.isfinite(values)]
    if values.empty:
        raise ValueError("No finite values to compute volatility thresholds")
    return [float(values.quantile(q)) for q in quantiles]


def assign_regime(values: pd.Series, thresholds: list[float]) -> pd.Series:
    """``low`` (<= t1) / ``medium`` (<= t2) / ``high``; NaN values -> ``unknown``."""
    v = pd.Series(values, dtype="float64")
    t1, t2 = thresholds
    labels = np.where(v <= t1, "low", np.where(v <= t2, "medium", "high")).astype(object)
    labels[~np.isfinite(v.to_numpy())] = "unknown"
    return pd.Series(labels, index=v.index, name="volatility_regime")


def error_by_regime(
    predictions: Iterable[pd.DataFrame], regime_by_origin: pd.Series
) -> pd.DataFrame:
    """MAE / RMSE per (model, horizon, volatility regime)."""
    rows = []
    for f in predictions:
        regime = regime_by_origin.reindex(pd.DatetimeIndex(f["prediction_origin"])).to_numpy()
        if pd.isna(regime).any():
            raise ValueError("Some prediction origins have no volatility regime")
        for name in (*REGIMES, "unknown"):
            sel = f[regime == name]
            if sel.empty:
                continue
            rows.append(
                {
                    "model_name": _single(f, "model_name"),
                    "model": label_for(_single(f, "model_name"), _single(f, "objective")),
                    "model_key": model_key(_single(f, "model_name")),
                    "objective": _single(f, "objective"),
                    "horizon": int(_single(f, "horizon")),
                    "split": _single(f, "split"),
                    "regime": name,
                    "n": len(sel),
                    "mae": mae(sel["actual_close"], sel["predicted_close"]),
                    "rmse": rmse(sel["actual_close"], sel["predicted_close"]),
                    "mean_abs_actual_change": float(
                        np.mean(np.abs(sel["actual_close"] - sel["current_close"]))
                    ),
                }
            )
    return pd.DataFrame(rows)
