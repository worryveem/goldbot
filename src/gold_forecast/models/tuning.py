"""Hyper-parameter tuning without touching the test split.

Procedure (per model = objective x horizon):

1. **Candidates**: ``default_params`` + ``n_iter`` configurations sampled with
   ``sklearn.model_selection.ParameterSampler`` (seeded) from ``param_distributions``.
2. **Purged walk-forward CV inside TRAIN** (``purged_walk_forward_folds``): the last
   ``1 - cv_min_train_fraction`` of the train rows (ordered by prediction_origin) is cut
   into ``cv_splits`` consecutive blocks. Fold k validates on block k and trains on every
   earlier row **whose target_time is before the first origin of block k**. Plain
   ``TimeSeriesSplit`` does not do that: a train row whose label is observed inside the
   validation block (overlapping forecast windows, up to h hours) would leak. No row
   after the validation block is used (features are causal, labels are not).
3. Each candidate is scored by the mean fold MAE of the **predicted close in USD** (return
   predictions are converted with the fold's current close), the selection metric.
4. The best ``n_validation_candidates`` by CV MAE are fitted on all of train and scored
   once on validation; the lowest validation MAE is selected. Validation is therefore
   used a small, fixed, recorded number of times; test never.

No early stopping: ``n_estimators`` is a tuned hyper-parameter, so the same number of
boosting rounds can be reused when the selected configuration is refitted on train +
validation, without needing a further hold-out (and never the test split).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.targets import target_column_name
from gold_forecast.evaluation.metrics import mae
from gold_forecast.models.inputs import HorizonData, TuningSettings, ensure_no_test_rows
from gold_forecast.models.xgboost_model import ModelSpec, XGBoostForecaster

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PurgedFold:
    """Row positions (into the train ``HorizonData``) of one walk-forward fold."""

    fold: int
    train_idx: np.ndarray
    valid_idx: np.ndarray
    n_purged: int
    valid_start_origin: pd.Timestamp
    max_train_target_time: pd.Timestamp

    def to_dict(self) -> dict[str, Any]:
        """Summary (no index arrays)."""
        return {
            "fold": self.fold,
            "n_train": int(len(self.train_idx)),
            "n_valid": int(len(self.valid_idx)),
            "n_purged": self.n_purged,
            "valid_start_origin": str(self.valid_start_origin),
            "max_train_target_time": str(self.max_train_target_time),
        }


def purged_walk_forward_folds(
    origins: pd.DatetimeIndex,
    target_times: pd.DatetimeIndex,
    n_splits: int = 3,
    min_train_fraction: float = 0.5,
) -> list[PurgedFold]:
    """Expanding-window folds with label purging (see module docstring)."""
    origins = pd.DatetimeIndex(origins)
    target_times = pd.DatetimeIndex(target_times)
    n = len(origins)
    if len(target_times) != n:
        raise ValueError("origins and target_times must have the same length")
    if not origins.is_monotonic_increasing:
        raise ValueError("Rows must be in chronological order (never shuffled)")
    if (target_times <= origins).any():
        raise ValueError("target_time must be after prediction_origin")
    start = int(np.floor(n * min_train_fraction))
    bounds = np.linspace(start, n, n_splits + 1).astype(int)
    if start < 1 or np.any(np.diff(bounds) < 1):
        raise ValueError(f"Not enough rows ({n}) for {n_splits} folds")
    folds = []
    for k in range(n_splits):
        lo, hi = int(bounds[k]), int(bounds[k + 1])
        valid_start = origins[lo]
        before = np.arange(lo)
        keep = np.asarray(target_times[before] < valid_start)
        train_idx = before[keep]
        if len(train_idx) == 0:
            raise ValueError(f"Fold {k}: no training rows left after purging")
        folds.append(
            PurgedFold(
                fold=k,
                train_idx=train_idx,
                valid_idx=np.arange(lo, hi),
                n_purged=int((~keep).sum()),
                valid_start_origin=valid_start,
                max_train_target_time=target_times[train_idx].max(),
            )
        )
    return folds


def sample_candidates(
    default_params: dict[str, Any],
    param_distributions: dict[str, list[Any]],
    n_iter: int,
    random_seed: int,
) -> list[dict[str, Any]]:
    """``[default_params, *sampled]``; sampled configs override the default keys."""
    from sklearn.model_selection import ParameterSampler

    candidates = [dict(default_params)]
    if n_iter and param_distributions:
        sampler = ParameterSampler(param_distributions, n_iter=n_iter, random_state=random_seed)
        for sampled in sampler:
            params = {**default_params, **{k: _plain(v) for k, v in sampled.items()}}
            if params not in candidates:
                candidates.append(params)
    return candidates


def _plain(value: Any) -> Any:
    """numpy scalar -> Python scalar (JSON-friendly params)."""
    return value.item() if hasattr(value, "item") else value


def _fold_score(
    spec: ModelSpec,
    params: dict[str, Any],
    features: list[str],
    data: HorizonData,
    fold: PurgedFold,
    seed: int,
    device: str,
) -> float:
    train = data.frame.iloc[fold.train_idx]
    valid = data.frame.iloc[fold.valid_idx]
    model = XGBoostForecaster(spec, params, features, seed, device)
    model.fit(train[features], train[spec.target_column])
    predicted = model.predict_close(valid[features], valid["close"].to_numpy())
    return mae(valid[target_column_name(spec.horizon)].to_numpy(), predicted)


@dataclass
class TuningResult:
    """Everything the tuning produced (all candidates are kept for the record)."""

    spec: ModelSpec
    folds: list[PurgedFold]
    cv_history: pd.DataFrame
    validation_candidates: pd.DataFrame = field(default_factory=pd.DataFrame)
    best_params: dict[str, Any] = field(default_factory=dict)
    best_model: XGBoostForecaster | None = None


def cross_validate_candidates(
    spec: ModelSpec,
    candidates: list[dict[str, Any]],
    features: list[str],
    train: HorizonData,
    settings: TuningSettings,
    seed: int,
    device: str = "cpu",
) -> tuple[pd.DataFrame, list[PurgedFold]]:
    """Purged walk-forward CV of every candidate on train rows only."""
    ensure_no_test_rows(train.frame, f"{spec.name} CV")
    if set(train.frame["split"].unique()) != {"train"}:
        raise ValueError("Cross-validation must run on train rows only")
    folds = purged_walk_forward_folds(
        train.prediction_origin,
        train.target_time,
        settings.cv_splits,
        settings.cv_min_train_fraction,
    )
    for fold in folds:
        logger.info("%s CV fold %s", spec.name, fold.to_dict())
    rows = []
    for i, params in enumerate(candidates):
        started = time.perf_counter()
        scores = [_fold_score(spec, params, features, train, f, seed, device) for f in folds]
        rows.append(
            {
                "candidate": i,
                "is_default": i == 0,
                "cv_mae_mean": float(np.mean(scores)),
                "cv_mae_std": float(np.std(scores)),
                **{f"cv_mae_fold{f.fold}": s for f, s in zip(folds, scores, strict=True)},
                "seconds": round(time.perf_counter() - started, 2),
                "params": params,
            }
        )
        logger.info(
            "%s candidate %d/%d: CV MAE %.4f USD (+/- %.4f)",
            spec.name,
            i + 1,
            len(candidates),
            rows[-1]["cv_mae_mean"],
            rows[-1]["cv_mae_std"],
        )
    history = pd.DataFrame(rows).sort_values("cv_mae_mean", kind="stable")
    history["cv_rank"] = np.arange(1, len(history) + 1)
    return history.sort_values("candidate").reset_index(drop=True), folds


def select_on_validation(
    spec: ModelSpec,
    cv_history: pd.DataFrame,
    features: list[str],
    train: HorizonData,
    validation: HorizonData,
    n_candidates: int,
    seed: int,
    device: str = "cpu",
) -> tuple[pd.DataFrame, dict[str, Any], XGBoostForecaster]:
    """Fit the top CV candidates on train, score each once on validation, pick the best."""
    ensure_no_test_rows(train.frame, f"{spec.name} selection (train)")
    ensure_no_test_rows(validation.frame, f"{spec.name} selection (validation)")
    if set(validation.frame["split"].unique()) != {"validation"}:
        raise ValueError("Model selection must score on validation rows only")
    top = cv_history.sort_values("cv_rank").head(n_candidates)
    rows, models = [], {}
    x_train, x_valid = train.X(features), validation.X(features)
    for _, cand in top.iterrows():
        model = XGBoostForecaster(spec, cand["params"], features, seed, device)
        model.fit(x_train, train.target(spec.target_column))
        predicted = model.predict_close(x_valid, validation.current_close.to_numpy())
        score = mae(validation.actual_close.to_numpy(), predicted)
        models[int(cand["candidate"])] = model
        rows.append(
            {
                "candidate": int(cand["candidate"]),
                "cv_rank": int(cand["cv_rank"]),
                "cv_mae_mean": float(cand["cv_mae_mean"]),
                "validation_mae": score,
                "params": cand["params"],
            }
        )
        logger.info(
            "%s validation candidate %d (CV rank %d): validation MAE %.4f USD",
            spec.name,
            rows[-1]["candidate"],
            rows[-1]["cv_rank"],
            score,
        )
    table = pd.DataFrame(rows).sort_values("validation_mae", kind="stable").reset_index(drop=True)
    table["selected"] = False
    table.loc[0, "selected"] = True
    best = int(table.loc[0, "candidate"])
    return table, dict(table.loc[0, "params"]), models[best]


def tune_model(
    spec: ModelSpec,
    features: list[str],
    train: HorizonData,
    validation: HorizonData,
    default_params: dict[str, Any],
    settings: TuningSettings,
    seed: int,
    device: str = "cpu",
) -> TuningResult:
    """Full procedure: sample -> purged CV on train -> top-k scored on validation."""
    candidates = sample_candidates(
        default_params, settings.param_distributions, settings.n_iter, seed
    )
    logger.info("%s: tuning %d candidate configuration(s)", spec.name, len(candidates))
    history, folds = cross_validate_candidates(
        spec, candidates, features, train, settings, seed, device
    )
    table, best_params, best_model = select_on_validation(
        spec, history, features, train, validation, settings.n_validation_candidates, seed, device
    )
    return TuningResult(spec, folds, history, table, best_params, best_model)
