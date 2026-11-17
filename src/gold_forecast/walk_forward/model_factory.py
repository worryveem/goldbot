"""Frozen model configurations and per-fold fit / predict for the walk-forward runner.

Hyper-parameters are **read, never tuned**: XGBoost Return from
``artifacts/models/xgboost/model_registry.json`` (Prompt #5 selection), GRU / LSTM from
``artifacts/models/deep_learning_registry.json`` and the checkpoint metadata (Prompt #6).
These files are opened read-only; no checkpoint or fitted scaler is reused - every fold
trains new models on its own history with the existing model classes:

- ``naive``: ``PersistenceBaseline`` (predicted close = current close);
- ``xgboost_return``: ``XGBoostForecaster`` on ``target_return_<h>h`` (scale-free features),
  fitted on the fold history (train + internal validation, like ``final_fit:
  train_validation``; no early stopping, ``n_estimators`` is part of the frozen config);
- ``gru`` / ``lstm``: ``build_network`` + ``train_network`` with early stopping on the
  fold's internal validation (never the fold test); feature preprocessor and target
  scaler fitted on the fold's GRU-train rows only.

``torch`` is imported inside the recurrent functions only, so this module imports with
the core dependencies.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.targets import target_return_column_name
from gold_forecast.models.baseline import PersistenceBaseline
from gold_forecast.models.inputs import make_prediction_frame, prepare_horizon_data
from gold_forecast.models.registry import read_json
from gold_forecast.walk_forward.config import WalkForwardSettings
from gold_forecast.walk_forward.data_preparation import FoldFrames, WalkForwardData, file_sha256

logger = logging.getLogger(__name__)

ONE_HOUR = pd.Timedelta(hours=1)
XGB_TRAINING_DEVICE = "cpu"  # Prompt #5 models were trained on CPU (recorded in the registry)


class FrozenConfigError(RuntimeError):
    """Raised when a selected configuration cannot be read from the existing artifacts."""


def model_name(key: str, horizon: int) -> str:
    """``naive_4h``, ``xgb_return_4h``, ``gru_4h``, ``lstm_1h``."""
    prefix = {"naive": "naive", "xgboost_return": "xgb_return", "gru": "gru", "lstm": "lstm"}
    return f"{prefix[key]}_{horizon}h"


@dataclass(frozen=True)
class FrozenModelSpec:
    """One (model, horizon) with its frozen hyper-parameters and their provenance."""

    key: str
    horizon: int
    params: dict[str, Any] = field(default_factory=dict)
    feature_set: str | None = None
    source: dict[str, Any] = field(default_factory=dict)
    exploratory: bool = False

    @property
    def name(self) -> str:
        """Model name used in every file."""
        return model_name(self.key, self.horizon)

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready (manifest)."""
        return {
            "key": self.key,
            "name": self.name,
            "horizon": self.horizon,
            "params": self.params,
            "feature_set": self.feature_set,
            "source": self.source,
            "exploratory": self.exploratory,
        }


def _registry(path: Path) -> dict[str, Any]:
    reg = read_json(path)
    if reg is None:
        raise FrozenConfigError(f"{path} not found: the selected configuration is unknown")
    return reg


def _source(path: Path, entry: str) -> dict[str, Any]:
    from gold_forecast.models.registry import relative_to_root

    return {"file": relative_to_root(path), "entry": entry, "sha256": file_sha256(path)}


def xgboost_spec(models_dir: Path, horizon: int) -> FrozenModelSpec:
    """XGBoost Return hyper-parameters selected in Prompt #5 (validation, never test)."""
    path = models_dir / "xgboost" / "model_registry.json"
    name = model_name("xgboost_return", horizon)
    entry = _registry(path).get("models", {}).get(name)
    if not entry or entry.get("objective") != "future_return":
        raise FrozenConfigError(f"{name} (future_return) missing from {path}")
    params = {
        "hyperparameters": dict(entry["hyperparameters"]),
        "return_target_scale": float(entry.get("return_target_scale", 1e4)),
        "objective": "future_return",
        "device": XGB_TRAINING_DEVICE,
    }
    return FrozenModelSpec(
        key="xgboost_return",
        horizon=horizon,
        params=params,
        feature_set=str(entry["feature_set"]),
        source=_source(path, f"models.{name}"),
    )


def recurrent_spec(models_dir: Path, model_type: str, horizon: int) -> FrozenModelSpec:
    """GRU / LSTM configuration selected in Prompt #6 (registry params + training options)."""
    reg_path = models_dir / "deep_learning_registry.json"
    name = model_name(model_type, horizon)
    entry = _registry(reg_path).get("models", {}).get(name)
    meta_path = models_dir / model_type / f"{name}_best.meta.json"
    meta = read_json(meta_path)
    if not entry or meta is None:
        raise FrozenConfigError(f"{name}: registry entry or {meta_path.name} missing")
    p = dict(entry["params"])
    training = dict(meta["training"])
    # batch size / learning rate are part of the selected trial; the rest of the training
    # options (epochs, patience, scheduler, clipping, weight decay, loss) as used in Prompt #6.
    training.update(batch_size=int(p["batch_size"]), learning_rate=float(p["learning_rate"]))
    training["monitor"] = "validation"  # = the fold's internal validation window
    params = {
        "sequence_length": int(p["sequence_length"]),
        "arch": {
            "hidden_size": int(p["hidden_size"]),
            "num_layers": int(p["num_layers"]),
            "dropout": float(p["dropout"]),
            "bidirectional": bool(p.get("bidirectional", False)),
        },
        "training": training,
        "target_type": str(meta["target_type"]),
        "allowed_gap_categories": list(meta["allowed_gap_categories"]),
    }
    return FrozenModelSpec(
        key=model_type,
        horizon=horizon,
        params=params,
        feature_set=str(meta["feature_set"]),
        source={
            **_source(reg_path, f"models.{name}.params"),
            "training_options": _source(meta_path, "training"),
        },
        exploratory=model_type == "lstm",
    )


def resolve_frozen_specs(
    settings: WalkForwardSettings, models_dir: Path
) -> dict[tuple[str, int], FrozenModelSpec]:
    """Frozen spec for every configured (model, horizon)."""
    specs: dict[tuple[str, int], FrozenModelSpec] = {}
    for h in settings.horizons:
        for key in settings.models:
            if key == "naive":
                specs[(key, h)] = FrozenModelSpec(
                    key="naive",
                    horizon=h,
                    params={"strategy": "persistence"},
                    source={"formula": "predicted_close = current_close"},
                )
            elif key == "xgboost_return":
                specs[(key, h)] = xgboost_spec(models_dir, h)
            else:
                specs[(key, h)] = recurrent_spec(models_dir, key, h)
    return specs


def select_primary_candidate(settings: WalkForwardSettings, models_dir: Path) -> dict[str, Any]:
    """Primary candidate from the EXISTING validation results (never from walk-forward).

    Uses the Prompt #6 common-sample validation ranking (naive, XGBoost and GRU scored on
    the same samples); if it does not contain every candidate, the configured fallback.
    """
    h = settings.primary_horizon
    names = {model_name(k, h): k for k in settings.primary_candidates}
    reg_path = models_dir / "deep_learning_registry.json"
    reg = read_json(reg_path) or {}
    ranking = (reg.get("selection", {}).get(f"{h}h") or {}).get("ranking") or []
    scores = {
        r["model_name"]: float(r["validation_mae"])
        for r in ranking
        if r.get("model_name") in names and r.get("validation_mae") is not None
    }
    base = {"horizon": h, "candidates": sorted(names), "selection": settings.primary_selection}
    if set(scores) != set(names):
        key = settings.primary_fallback
        return {
            **base,
            "model_key": key,
            "model_name": model_name(key, h),
            "reason": "fallback: no common-sample validation result for every candidate",
            "validation_mae": scores,
        }
    best = min(scores, key=lambda n: scores[n])
    return {
        **base,
        "model_key": names[best],
        "model_name": best,
        "reason": "lowest validation MAE (USD) on the Prompt #6 common validation samples",
        "validation_mae": scores,
        "source": _source(reg_path, f"selection.{h}h.ranking"),
    }


# ---------------------------------------------------------------------------
# Fit / predict
# ---------------------------------------------------------------------------


@dataclass
class ModelRun:
    """Out-of-sample predictions of one (fold, model, horizon) and how to save the model."""

    predictions: pd.DataFrame
    info: dict[str, Any]
    save: Callable[[Path, Path], list[Path]] = lambda models_dir, scalers_dir: []
    history: pd.DataFrame | None = None


def predict_naive(frames: FoldFrames, horizon: int) -> ModelRun:
    """Persistence forecast on the fold test samples (nothing is fitted)."""
    test = prepare_horizon_data(frames.test, horizon, "test")
    model = PersistenceBaseline()
    x = test.frame[["close"]]
    pred = make_prediction_frame(
        test,
        model.predict(x).to_numpy(),
        model.predict_return(x).to_numpy(),
        model_name("naive", horizon),
        "persistence",
    )
    return ModelRun(pred, {"n_test": len(pred)})


def fit_predict_xgboost(
    spec: FrozenModelSpec, frames: FoldFrames, data: WalkForwardData, seed: int
) -> ModelRun:
    """Fit XGBoost Return on the fold history and predict the fold test."""
    from gold_forecast.models.xgboost_model import ModelSpec, XGBoostForecaster

    h = spec.horizon
    features = data.feature_sets[str(spec.feature_set)]
    hist = prepare_horizon_data(frames.history, h, "train")
    test = prepare_horizon_data(frames.test, h, "test")
    ms = ModelSpec("future_return", h, float(spec.params["return_target_scale"]))
    model = XGBoostForecaster(
        ms, spec.params["hyperparameters"], features, seed, device=spec.params["device"]
    )
    started = time.perf_counter()
    model.fit(hist.X(features), hist.target(target_return_column_name(h)))
    seconds = time.perf_counter() - started
    raw = model.predict_target(test.X(features))
    current = test.current_close.to_numpy()
    pred = make_prediction_frame(
        test, ms.to_close(raw, current), ms.to_return(raw, current), spec.name, "future_return"
    )
    info = {
        "n_train": len(hist),
        "train_first_origin": str(hist.prediction_origin.min()),
        "train_last_origin": str(hist.prediction_origin.max()),
        "train_last_target_time": str(hist.target_time.max()),
        "n_test": len(pred),
        "fit_seconds": round(seconds, 3),
        "device": spec.params["device"],
        "n_features": len(features),
    }

    def save(models_dir: Path, scalers_dir: Path) -> list[Path]:
        return [model.save(models_dir / f"{spec.name}.json")]

    return ModelRun(pred, info, save)


class RecurrentContextCache:
    """Sequence context of the full feature file, built once per feature set."""

    def __init__(self, data: WalkForwardData, gap_rules: Any) -> None:
        self.data = data
        self.gap_rules = gap_rules
        self._cache: dict[tuple[str, tuple[str, ...]], Any] = {}

    def get(self, feature_set: str, allowed: tuple[str, ...]) -> Any:
        """``SequenceContext`` over every bar (truncated per fold by the caller)."""
        from gold_forecast.models.deep_learning.dataset import SequenceContext

        key = (feature_set, allowed)
        if key not in self._cache:
            features = self.data.feature_sets[feature_set]
            nullable = [c for c in features if c in set(self.data.nullable_features)]
            self._cache[key] = SequenceContext.build(
                self.data.context, features, nullable, self.gap_rules, allowed
            )
        return self._cache[key]


def fit_predict_recurrent(
    spec: FrozenModelSpec,
    frames: FoldFrames,
    data: WalkForwardData,
    contexts: RecurrentContextCache,
    seed: int,
    device_preference: str = "auto",
) -> ModelRun:
    """Train a GRU / LSTM on the fold (early stopping on internal validation), predict test."""
    import torch

    from gold_forecast.evaluation.metrics import mae
    from gold_forecast.models.deep_learning.base import build_network, count_parameters
    from gold_forecast.models.deep_learning.checkpoints import save_checkpoint
    from gold_forecast.models.deep_learning.dataset import (
        SequencePreprocessor,
        TargetScaler,
        build_dataset,
        select_samples,
    )
    from gold_forecast.models.deep_learning.pipeline import predictions_frame
    from gold_forecast.models.deep_learning.settings import TrainConfig
    from gold_forecast.models.deep_learning.trainer import (
        device_info,
        seed_everything,
        select_device,
        train_network,
    )
    from gold_forecast.models.xgboost_model import ModelSpec

    h, p = spec.horizon, spec.params
    length = int(p["sequence_length"])
    target_type = str(p["target_type"])
    features = data.feature_sets[str(spec.feature_set)]
    nullable = [c for c in features if c in set(data.nullable_features)]
    allowed = tuple(p["allowed_gap_categories"])
    fold = frames.fold
    # Context: bars whose prediction origin is before the end of the fold test window.
    context = contexts.get(str(spec.feature_set), allowed).truncated(fold.test_end - 2 * ONE_HOUR)
    preprocessor = SequencePreprocessor.fit(frames.train, features, nullable, spec.name)
    matrix = preprocessor.transform(context.frame)
    tr = select_samples(frames.train, h, "train", context, length)
    iv = select_samples(frames.internal_validation, h, "validation", context, length)
    te = select_samples(frames.test, h, "test", context, length)
    column = ModelSpec(target_type, h).target_column
    labelled_train = prepare_horizon_data(frames.train, h, "train")
    scaler = TargetScaler.fit(labelled_train.target(column), target_type, column)
    train_ds = build_dataset(tr, matrix, scaler)
    iv_ds = build_dataset(iv, matrix, scaler)
    cfg = TrainConfig(**p["training"])
    determinism = seed_everything(seed, cfg.deterministic)
    device = select_device(device_preference)
    net = build_network(spec.key, preprocessor.n_inputs, p["arch"])
    label = f"{fold.fold_id} {spec.name}"
    result = train_network(
        net, train_ds, iv_ds, cfg, device, seed, label=label, monitor_name="internal_validation"
    )
    pred = predictions_frame(net, te, matrix, scaler, target_type, spec.name, device)
    iv_pred = predictions_frame(net, iv, matrix, scaler, target_type, spec.name, device)
    iv_mae = mae(iv_pred["actual_close"], iv_pred["predicted_close"])
    iv_naive = mae(iv_pred["actual_close"], iv_pred["current_close"])
    net = net.cpu()
    if device.type == "cuda":
        torch.cuda.empty_cache()
    info = {
        "n_train": len(tr),
        "n_internal_validation": len(iv),
        "n_test": len(pred),
        "train_first_origin": tr.report["first_origin"],
        "train_last_origin": tr.report["last_origin"],
        "internal_validation_first_origin": iv.report["first_origin"],
        "internal_validation_last_origin": iv.report["last_origin"],
        "test_samples_report": te.report,
        "best_epoch": result.best_epoch,
        "epochs_run": result.epochs_run,
        "stopped_early": result.stopped_early,
        "best_internal_validation_loss": result.best_monitor_loss,
        "internal_validation_mae": iv_mae,
        "internal_validation_naive_mae": iv_naive,
        "fit_seconds": round(result.seconds, 3),
        "device": device_info(device),
        "determinism": determinism,
        "parameters": count_parameters(net),
    }

    def save(models_dir: Path, scalers_dir: Path) -> list[Path]:
        from gold_forecast.analysis.eda import write_json

        scalers = {
            "preprocessor": preprocessor.to_dict(),
            "target_scaler": scaler.to_dict(),
        }
        meta = {
            "model_name": spec.name,
            "model_type": spec.key,
            "fold_id": fold.fold_id,
            "horizon_hours": h,
            "sequence_length": length,
            "feature_names": features,
            "input_columns": preprocessor.input_columns,
            "params": p,
            "best_epoch": result.best_epoch,
            "random_seed": seed,
            "note": "walk-forward fold model - research only, never deployed",
            **scalers,
        }
        weights, meta_path = save_checkpoint(net, models_dir / f"{spec.name}.pt", meta)
        scaler_path = write_json(scalers, scalers_dir / f"{spec.name}_scalers.json")
        return [weights, meta_path, scaler_path]

    return ModelRun(pred, info, save, history=result.history)


def regime_thresholds(frames: FoldFrames, feature: str, quantiles: tuple[float, float]) -> list:
    """Volatility thresholds from the fold HISTORY rows only (applied to its test rows)."""
    from gold_forecast.evaluation.compare import volatility_thresholds

    values = frames.history[feature].astype("float64")
    return volatility_thresholds(values[np.isfinite(values)], quantiles)
