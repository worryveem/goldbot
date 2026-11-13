"""Deep learning pipeline: data preparation, training (+ staged tuning), selection, evaluation.

``run_dl_training(settings)`` (``scripts/05_train_dl.py``):

1. refuses to run once a deep learning test evaluation is recorded (unless explicitly
   allowed - the event is then recorded);
2. loads the schema, **train and validation only** (the test file is not opened), and
   the feature file as window context **truncated at the last validation bar**;
3. fits the feature preprocessor on train rows and one target scaler per horizon on train
   targets;
4. per (horizon, model type): default configuration or staged search (``tuning.py``),
   each trial = seeded network + ``train_network`` (early stopping on validation or a
   purged train tail) + validation predictions converted to USD;
5. saves the best trial per (model, horizon): checkpoint + metadata, validation
   predictions, every trial's history;
6. compares LSTM / GRU with the naive baseline and the saved XGBoost validation
   predictions **on the common samples** and selects the best model per horizon by
   validation MAE (USD);
7. writes the registry and tables, and checks that the input frames were not modified.

``evaluate_dl(settings, split)`` (``scripts/06_evaluate_dl.py``) reloads the checkpoints
(no training), predicts ``validation`` (checked against the saved predictions) or, once,
``test`` (after the selection is recorded), compares on common samples, writes metrics,
the error-by-regime table and the figures, and for ``test`` the lock record.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch

from gold_forecast.analysis.eda import write_json
from gold_forecast.data.dataset import read_frame
from gold_forecast.data.targets import PREDICTION_ORIGIN
from gold_forecast.evaluation.compare import (
    assign_regime,
    comparison_markdown,
    error_by_regime,
    metrics_for_predictions,
    select_best_by_mae,
    volatility_thresholds,
)
from gold_forecast.evaluation.compare_dl import (
    compare_on_common_samples,
    load_reference_predictions,
)
from gold_forecast.evaluation.metrics import mae, mae_improvement
from gold_forecast.models.deep_learning.base import build_network, count_parameters
from gold_forecast.models.deep_learning.checkpoints import (
    load_checkpoint,
    read_metadata,
    save_checkpoint,
)
from gold_forecast.models.deep_learning.dataset import (
    GoldSequenceDataset,
    SequenceContext,
    SequencePreprocessor,
    SequenceSamples,
    TargetScaler,
    build_dataset,
    check_context_consistency,
    select_samples,
)
from gold_forecast.models.deep_learning.settings import DLPaths, DLSettings, model_name
from gold_forecast.models.deep_learning.trainer import (
    TrainResult,
    device_info,
    predict_scaled,
    seed_everything,
    select_device,
    train_network,
)
from gold_forecast.models.deep_learning.tuning import TrialConfig, staged_search
from gold_forecast.models.inputs import (
    InputValidationError,
    TestDataAccessError,
    dataset_fingerprint,
    ensure_no_test_rows,
    feature_columns_for,
    load_schema,
    load_validated_split,
    make_prediction_frame,
    prepare_horizon_data,
    validate_prediction_frame,
)
from gold_forecast.models.registry import (
    read_json,
    read_predictions,
    utc_now_iso,
    write_predictions,
)
from gold_forecast.models.xgboost_model import ModelSpec

logger = logging.getLogger(__name__)

REGISTRY_VERSION = 1
CONSISTENCY_TOL_USD = 1e-3


class DLSelectionNotCompletedError(RuntimeError):
    """Raised when the test split is requested before a recorded selection."""


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------


@dataclass
class DLData:
    """Prepared inputs shared by every trial."""

    schema: Any
    feature_columns: list[str]
    nullable_columns: list[str]
    frames: dict[str, pd.DataFrame]
    context: SequenceContext
    preprocessor: SequencePreprocessor
    matrix: np.ndarray
    target_scalers: dict[int, TargetScaler]
    dataset_fingerprint: str
    _samples: dict[tuple[str, int, int], SequenceSamples] = field(default_factory=dict)

    def samples(self, split: str, horizon: int, sequence_length: int) -> SequenceSamples:
        """Cached sample selection."""
        key = (split, horizon, sequence_length)
        if key not in self._samples:
            self._samples[key] = select_samples(
                self.frames[split], horizon, split, self.context, sequence_length
            )
        return self._samples[key]


def feature_lists(settings: DLSettings, schema: Any) -> tuple[list[str], list[str]]:
    """Ordered feature columns of the configured set and the nullable ones among them."""
    features = feature_columns_for(schema, settings.feature_set)
    required = set(schema.required_features)
    return features, [c for c in features if c not in required]


def load_context(settings: DLSettings, schema: Any, path: Path | None = None) -> pd.DataFrame:
    """Feature file (all bars) validated against the schema."""
    path = path or settings.base.dataset_paths()["features"]
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found; run python scripts/02_build_dataset.py")
    frame = read_frame(path)
    errors = schema.validate(frame, "features")
    if errors:
        raise InputValidationError("Feature file failed schema validation: " + "; ".join(errors))
    return frame


def prepare_training_data(settings: DLSettings) -> DLData:
    """Schema, train/validation splits, context (no test bars), scalers fitted on train."""
    schema = load_schema(settings.base)
    features, nullable = feature_lists(settings, schema)
    frames = {n: load_validated_split(settings.base, schema, n) for n in ("train", "validation")}
    for name, f in frames.items():
        ensure_no_test_rows(f, f"{name} split")
    raw_context = load_context(settings, schema)
    context = SequenceContext.build(
        raw_context, features, nullable, settings.base.gap_rules, settings.allowed_gap_categories
    ).truncated(frames["validation"].index.max())
    for f in frames.values():
        check_context_consistency(context, f, features)
    preprocessor = SequencePreprocessor.fit(frames["train"], features, nullable)
    matrix = preprocessor.transform(context.frame)
    scalers = {}
    for h in settings.base.horizons:
        col = ModelSpec(settings.target_type, h).target_column
        rows = prepare_horizon_data(frames["train"], h, "train")
        scalers[h] = TargetScaler.fit(rows.target(col), settings.target_type, col)
    return DLData(
        schema=schema,
        feature_columns=features,
        nullable_columns=nullable,
        frames=frames,
        context=context,
        preprocessor=preprocessor,
        matrix=matrix,
        target_scalers=scalers,
        dataset_fingerprint=dataset_fingerprint(schema, frames),
    )


# ---------------------------------------------------------------------------
# Predictions
# ---------------------------------------------------------------------------


def predictions_frame(
    model: torch.nn.Module,
    samples: SequenceSamples,
    matrix: np.ndarray,
    target_scaler: TargetScaler,
    target_type: str,
    name: str,
    device: torch.device,
) -> pd.DataFrame:
    """Evaluation rows in USD: inverse-scale, convert return -> close, align with targets."""
    ds = build_dataset(samples, matrix, None)
    raw = target_scaler.inverse(predict_scaled(model, ds, device))
    spec = ModelSpec(target_type, samples.data.horizon)
    current = samples.data.current_close.to_numpy()
    frame = make_prediction_frame(
        samples.data,
        spec.to_close(raw, current),
        spec.to_return(raw, current),
        name,
        target_type,
    )
    errors = validate_prediction_frame(frame)
    if errors:
        raise InputValidationError(f"{name}: invalid prediction frame: {errors}")
    return frame


# ---------------------------------------------------------------------------
# Trials
# ---------------------------------------------------------------------------


@dataclass
class TrialOutcome:
    """One trained configuration and its validation scores."""

    trial_id: int
    config: TrialConfig
    name: str
    result: TrainResult
    validation: dict[str, Any]
    train_mae: float
    train_naive_mae: float
    n_samples: dict[str, int]
    parameters: dict[str, int]
    validation_predictions: pd.DataFrame
    model: torch.nn.Module | None = None

    @property
    def validation_mae(self) -> float:
        """Validation MAE of the predicted close (USD) on this trial's own samples."""
        return float(self.validation["mae"])

    @property
    def relative_mae(self) -> float:
        """Tuning score: ``MAE / naive MAE`` on the SAME samples (< 1 = better than naive).

        Different sequence lengths keep different samples (a longer window is invalid more
        often), so raw MAEs of two trials are not comparable; the ratio to the naive
        forecast on each trial's own samples is. Within one length both rank identically.
        """
        return float(self.validation["mae"]) / float(self.validation["naive_mae"])

    def summary(self) -> dict[str, Any]:
        """Flat row for ``trials.csv``."""
        return {
            "model_name": self.name,
            "model_type": self.config.model_type,
            "horizon": self.config.horizon,
            "trial_id": self.trial_id,
            "stage": self.config.stage,
            **self.config.params(),
            "parameters": self.parameters["trainable"],
            "epochs_run": self.result.epochs_run,
            "best_epoch": self.result.best_epoch,
            "stopped_early": self.result.stopped_early,
            "best_monitor_loss": self.result.best_monitor_loss,
            "monitor": self.result.monitor,
            "train_seconds": round(self.result.seconds, 2),
            "n_train": self.n_samples["train"],
            "n_monitor": self.n_samples["monitor"],
            "n_validation": self.n_samples["validation"],
            "validation_mae": self.validation_mae,
            "validation_relative_mae": self.relative_mae,
            "validation_rmse": float(self.validation["rmse"]),
            "validation_naive_mae": float(self.validation["naive_mae"]),
            "validation_improvement_pct": self.validation["improvement_vs_baseline_pct"],
            "validation_directional_accuracy": self.validation["directional_accuracy"],
            "train_mae": self.train_mae,
            "train_naive_mae": self.train_naive_mae,
        }


def _split_train_tail(
    samples: SequenceSamples, fraction: float
) -> tuple[np.ndarray, np.ndarray, int]:
    """Purged chronological split of train samples into (fit, tail) positions."""
    from gold_forecast.models.tuning import purged_walk_forward_folds

    (fold,) = purged_walk_forward_folds(
        samples.data.prediction_origin, samples.data.target_time, 1, 1.0 - fraction
    )
    return fold.train_idx, fold.valid_idx, fold.n_purged


def run_trial(
    cfg: TrialConfig,
    trial_id: int,
    data: DLData,
    settings: DLSettings,
    device: torch.device,
    *,
    show_progress: bool = False,
) -> TrialOutcome:
    """Train one configuration and score it on validation (USD)."""
    h, length = cfg.horizon, cfg.sequence_length
    name = model_name(cfg.model_type, h)
    tr = data.samples("train", h, length)
    va = data.samples("validation", h, length)
    ensure_no_test_rows(tr.data.frame, f"{name} train")
    ensure_no_test_rows(va.data.frame, f"{name} validation")
    scaler = data.target_scalers[h]
    train_ds = build_dataset(tr, data.matrix, scaler)
    if cfg.train.monitor == "validation":
        fit_ds, monitor_ds = train_ds, build_dataset(va, data.matrix, scaler)
        monitor_name = "validation"
    else:
        fit_idx, tail_idx, n_purged = _split_train_tail(tr, cfg.train.train_tail_fraction)
        assert train_ds.targets is not None
        fit_ds = GoldSequenceDataset(
            data.matrix, tr.positions[fit_idx], length, train_ds.targets[fit_idx]
        )
        monitor_ds = GoldSequenceDataset(
            data.matrix, tr.positions[tail_idx], length, train_ds.targets[tail_idx]
        )
        monitor_name = f"train_tail(purged {n_purged})"
    seed_everything(settings.base.random_seed, cfg.train.deterministic)
    net = build_network(cfg.model_type, data.preprocessor.n_inputs, cfg.arch.to_dict())
    params = count_parameters(net)
    label = f"{name} trial {trial_id}"
    logger.info(
        "%s [%s]: %s, %d params, train %d / monitor %d (%s) / validation %d windows",
        label,
        cfg.stage,
        cfg.params(),
        params["trainable"],
        len(fit_ds),
        len(monitor_ds),
        monitor_name,
        len(va),
    )
    result = train_network(
        net,
        fit_ds,
        monitor_ds,
        cfg.train,
        device,
        settings.base.random_seed,
        label=label,
        monitor_name=monitor_name,
        show_progress=show_progress,
    )
    val_pred = predictions_frame(net, va, data.matrix, scaler, settings.target_type, name, device)
    train_pred = predictions_frame(net, tr, data.matrix, scaler, settings.target_type, name, device)
    val_metrics = metrics_for_predictions(val_pred, settings.base.zero_tolerance)
    naive_val = mae(val_pred["actual_close"], val_pred["current_close"])
    val_metrics["naive_mae"] = naive_val
    val_metrics["improvement_vs_baseline_pct"] = mae_improvement(naive_val, val_metrics["mae"])
    outcome = TrialOutcome(
        trial_id=trial_id,
        config=cfg,
        name=name,
        result=result,
        validation=val_metrics,
        train_mae=mae(train_pred["actual_close"], train_pred["predicted_close"]),
        train_naive_mae=mae(train_pred["actual_close"], train_pred["current_close"]),
        n_samples={"train": len(fit_ds), "monitor": len(monitor_ds), "validation": len(va)},
        parameters=params,
        validation_predictions=val_pred,
        model=net.cpu(),
    )
    logger.info(
        "%s: %d epochs (best %d) in %.1fs; validation MAE %.4f USD vs naive %.4f (%+.2f%%)",
        label,
        result.epochs_run,
        result.best_epoch,
        result.seconds,
        outcome.validation_mae,
        naive_val,
        val_metrics["improvement_vs_baseline_pct"] or 0.0,
    )
    return outcome


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def read_dl_registry(paths: DLPaths) -> dict[str, Any] | None:
    """The deep learning registry, ``None`` if nothing was trained."""
    reg = read_json(paths.registry)
    if reg is not None and reg.get("registry_version") != REGISTRY_VERSION:
        raise ValueError(f"Unsupported registry version in {paths.registry}")
    return reg


def dl_selection_fingerprint(registry: dict[str, Any]) -> str:
    """Hash of dataset identity + checkpoints (weights hashes, configs) + selection."""
    models = {
        n: {"weights_sha256": m.get("weights_sha256"), "params": m.get("params")}
        for n, m in sorted(registry.get("models", {}).items())
    }
    sel = {h: s.get("best_model") for h, s in sorted(registry.get("selection", {}).items())}
    payload = [registry.get("dataset", {}).get("fingerprint"), models, sel]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[
        :16
    ]


def write_dl_registry(paths: DLPaths, registry: dict[str, Any]) -> Path:
    """Write the registry (adds version, update time and selection fingerprint)."""
    reg = dict(registry)
    reg["registry_version"] = REGISTRY_VERSION
    reg["updated_at_utc"] = utc_now_iso()
    reg["selection_fingerprint"] = dl_selection_fingerprint(reg)
    return write_json(reg, paths.registry)


def dl_selection_complete(registry: dict[str, Any] | None, horizons: tuple[int, ...]) -> bool:
    """True when every horizon has a completed selection."""
    if not registry:
        return False
    sel = registry.get("selection", {})
    return all(sel.get(f"{h}h", {}).get("status") == "completed" for h in horizons)


# ---------------------------------------------------------------------------
# Training entry point
# ---------------------------------------------------------------------------


@dataclass
class DLTrainingResult:
    """Products of ``run_dl_training``."""

    registry: dict[str, Any]
    validation_comparison: pd.DataFrame | None
    trials: pd.DataFrame
    outcomes: list[TrialOutcome]
    written: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _frame_hash(frame: pd.DataFrame) -> int:
    return int(pd.util.hash_pandas_object(frame, index=True).sum())


def _checkpoint_metadata(
    best: TrialOutcome,
    data: DLData,
    settings: DLSettings,
    dev: dict[str, Any],
    determinism: dict[str, Any],
    sample_reports: dict[str, Any],
) -> dict[str, Any]:
    cfg = best.config
    return {
        "model_name": best.name,
        "model_type": cfg.model_type,
        "horizon_hours": cfg.horizon,
        "target_type": settings.target_type,
        "prediction_target": data.target_scalers[cfg.horizon].column,
        "price_conversion": (
            "predicted_close = current_close * (1 + predicted_return)"
            if settings.target_type == "future_return"
            else "network predicts the close (USD) directly"
        ),
        "sequence_length": cfg.sequence_length,
        "allowed_gap_categories": list(settings.allowed_gap_categories),
        "feature_set": settings.feature_set,
        "feature_names": data.feature_columns,
        "input_columns": data.preprocessor.input_columns,
        "input_size": data.preprocessor.n_inputs,
        "schema_version": data.schema.schema_version,
        "schema_fingerprint": data.schema.fingerprint,
        "dataset_fingerprint": data.dataset_fingerprint,
        "params": cfg.params(),
        "training": cfg.train.to_dict(),
        "preprocessor": data.preprocessor.to_dict(),
        "target_scaler": data.target_scalers[cfg.horizon].to_dict(),
        "trial_id": best.trial_id,
        "stage": cfg.stage,
        "best_epoch": best.result.best_epoch,
        "best_monitor_loss": best.result.best_monitor_loss,
        "monitor": best.result.monitor,
        "epochs_run": best.result.epochs_run,
        "stopped_early": best.result.stopped_early,
        "train_seconds": round(best.result.seconds, 2),
        "parameters": best.parameters,
        "validation_metrics": {
            k: best.validation[k]
            for k in ("n", "mae", "rmse", "directional_accuracy", "naive_mae")
            if k in best.validation
        }
        | {"improvement_vs_baseline_pct": best.validation["improvement_vs_baseline_pct"]},
        "train_mae_in_sample": best.train_mae,
        "train_naive_mae": best.train_naive_mae,
        "samples": sample_reports,
        "random_seed": settings.base.random_seed,
        "determinism": determinism,
        "device": dev,
        "torch_version": torch.__version__,
        "trained_at_utc": utc_now_iso(),
    }


def run_dl_training(
    settings: DLSettings,
    *,
    models: tuple[str, ...] | None = None,
    horizons: tuple[int, ...] | None = None,
    tune: bool | None = None,
    allow_retrain_after_test: bool = False,
    show_progress: bool = False,
) -> DLTrainingResult:
    """Train, tune (optional), save and select (see module docstring)."""
    paths = settings.paths
    if read_json(paths.test_record) is not None and not allow_retrain_after_test:
        raise TestDataAccessError(
            "The deep learning test evaluation is already recorded "
            f"({paths.test_record}); retraining now would let test results influence the "
            "models. Archive the artifacts or pass --retrain-after-test (recorded)."
        )
    models = tuple(models or settings.models)
    horizons = tuple(horizons or settings.base.horizons)
    unknown = set(horizons) - set(settings.base.horizons)
    if unknown:
        raise ValueError(f"Horizons {sorted(unknown)} are not configured in base.yaml")
    tune = settings.tuning.enabled if tune is None else tune

    data = prepare_training_data(settings)
    hashes = {n: _frame_hash(f) for n, f in data.frames.items()}
    device = select_device(settings.device)
    dev = device_info(device)
    determinism = seed_everything(settings.base.random_seed, settings.train.deterministic)
    logger.info("Device: %s", dev)
    logger.info(
        "Deep learning: models %s, horizons %s, tuning=%s, target=%s, %d inputs "
        "(%d features + %d missing indicators), default L=%d, batch %d, max epochs %d",
        list(models),
        list(horizons),
        tune,
        settings.target_type,
        data.preprocessor.n_inputs,
        len(data.feature_columns),
        len(data.nullable_columns),
        settings.sequence_length,
        settings.train.batch_size,
        settings.train.epochs,
    )

    previous = read_dl_registry(paths)
    if previous and previous.get("dataset", {}).get("fingerprint") != data.dataset_fingerprint:
        logger.warning("Existing deep learning registry belongs to another dataset; replacing")
        previous = None
    registry: dict[str, Any] = previous or {
        "family": "deep_learning",
        "created_at_utc": utc_now_iso(),
        "models": {},
        "selection": {},
        "trials": [],
        "history": [],
    }
    thresholds = volatility_thresholds(
        data.frames["train"][settings.base.volatility_feature], settings.base.volatility_quantiles
    )
    registry.update(
        {
            "dataset": {
                "fingerprint": data.dataset_fingerprint,
                "schema_version": data.schema.schema_version,
                "schema_fingerprint": data.schema.fingerprint,
                "symbol": settings.base.symbol,
                "timeframe": settings.base.timeframe,
                "train_last_time": str(data.frames["train"].index.max()),
                "validation_last_time": str(data.frames["validation"].index.max()),
                "context_last_time": str(data.context.index.max()),
            },
            "device": dev,
            "determinism": determinism,
            "torch_version": torch.__version__,
            "target_type": settings.target_type,
            "feature_set": settings.feature_set,
            "allowed_gap_categories": list(settings.allowed_gap_categories),
            "early_stopping_monitor": settings.train.monitor,
            "volatility_regimes": {
                "feature": settings.base.volatility_feature,
                "quantiles": list(settings.base.volatility_quantiles),
                "thresholds": thresholds,
                "fitted_on": "train split only",
            },
        }
    )
    registry["history"].append(
        {
            "event": "training",
            "at_utc": utc_now_iso(),
            "models": list(models),
            "horizons": list(horizons),
            "tuning": tune,
            "after_test_evaluation": read_json(paths.test_record) is not None,
        }
    )

    written: list[Path] = []
    all_outcomes: list[TrialOutcome] = []
    hist_dir = paths.metrics / "histories"
    for h in horizons:
        for m in models:
            default = TrialConfig(m, h, settings.sequence_length, settings.arch[m], settings.train)

            def run(cfg: TrialConfig, trial_id: int) -> TrialOutcome:
                return run_trial(cfg, trial_id, data, settings, device, show_progress=show_progress)

            if tune:
                outcomes, best = staged_search(
                    default,
                    settings.tuning.stages,
                    settings.tuning.max_trials,
                    run,
                    lambda o: o.relative_mae,
                )
            else:
                outcomes = [run(default, 0)]
                best = outcomes[0]
            for o in outcomes:
                hist_dir.mkdir(parents=True, exist_ok=True)
                path = hist_dir / f"{o.name}_trial{o.trial_id:02d}.csv"
                o.result.history.to_csv(path, index=False)
                written.append(path)
                if o is not best:
                    o.model = None  # free memory; only the best weights are kept
            name = best.name
            reports = {
                s: data.samples(s, h, best.config.sequence_length).report
                for s in ("train", "validation")
            }
            meta = _checkpoint_metadata(best, data, settings, dev, determinism, reports)
            assert best.model is not None
            ck, ck_meta = save_checkpoint(best.model, paths.checkpoint(m, h), meta)
            best.result.history.to_csv(hist_dir / f"{name}_best_history.csv", index=False)
            written += [ck, ck_meta, hist_dir / f"{name}_best_history.csv"]
            written += write_predictions(
                best.validation_predictions, paths.predictions(name, "validation")
            )
            registry["models"][name] = {
                "model_name": name,
                "model_type": m,
                "horizon_hours": h,
                "checkpoint": ck.relative_to(paths.models_dir).as_posix(),
                "weights_sha256": read_metadata(ck)["weights_sha256"],
                "params": best.config.params(),
                "trial_id": best.trial_id,
                "n_trials": len(outcomes),
                "best_epoch": best.result.best_epoch,
                "epochs_run": best.result.epochs_run,
                "train_seconds": round(best.result.seconds, 2),
                "validation_mae_own_samples": best.validation_mae,
                "validation_samples": best.n_samples["validation"],
                "trained_at_utc": utc_now_iso(),
            }
            registry["trials"] = [t for t in registry["trials"] if t["model_name"] != name] + [
                o.summary() for o in outcomes
            ]
            all_outcomes += outcomes

    comparison, notes = None, []
    trained = {n for n, meta in registry["models"].items() if meta["horizon_hours"] in horizons}
    complete = [h for h in horizons if all(model_name(m, h) in trained for m in settings.models)]
    if complete:
        comparison, sel_notes, report = _validation_selection(settings, registry, complete)
        notes += sel_notes
        for h, rep in report.items():
            registry["selection"][f"{h}h"]["common_samples"] = rep
        written += _write_validation_tables(paths, comparison, registry)
    else:
        notes.append("Selection skipped: not every configured model was trained for a horizon")
    trials = pd.DataFrame(registry["trials"])
    paths.metrics.mkdir(parents=True, exist_ok=True)
    trials.to_csv(paths.metrics / "trials.csv", index=False)
    written.append(paths.metrics / "trials.csv")
    written.append(write_dl_registry(paths, registry))
    for n, f in data.frames.items():
        if _frame_hash(f) != hashes[n]:
            raise RuntimeError(f"{n} split frame was modified during training (bug)")
    return DLTrainingResult(
        read_dl_registry(paths) or registry, comparison, trials, all_outcomes, written, notes
    )


def _dl_predictions(paths: DLPaths, registry: dict[str, Any], horizons: list[int], split: str):
    frames = {}
    for name, meta in registry["models"].items():
        if meta["horizon_hours"] in horizons:
            frames[name] = read_predictions(paths.predictions(name, split))
    return frames


def _validation_selection(
    settings: DLSettings, registry: dict[str, Any], horizons: list[int]
) -> tuple[pd.DataFrame, list[str], dict[int, Any]]:
    paths = settings.paths
    dl = _dl_predictions(paths, registry, horizons, "validation")
    refs, notes = load_reference_predictions(paths, horizons, "validation")
    comparison, _, report = compare_on_common_samples(dl, refs, settings.base.zero_tolerance)
    selection = select_best_by_mae(comparison)
    for h, sel in selection.items():
        registry["selection"][f"{h}h"] = {
            **sel,
            "candidates": "naive + saved XGBoost validation predictions + LSTM / GRU",
            "status": "completed",
            "at_utc": utc_now_iso(),
        }
        for name, meta in registry["models"].items():
            if meta["horizon_hours"] == h:
                row = comparison[comparison["model_name"] == name].iloc[0]
                meta["validation_metrics_common"] = {
                    "n": int(row["n"]),
                    "mae": float(row["mae"]),
                    "rmse": float(row["rmse"]),
                    "directional_accuracy": row["directional_accuracy"],
                    "improvement_vs_baseline_pct": row["improvement_vs_baseline_pct"],
                }
                meta["selection_status"] = (
                    "selected" if name == sel["best_model"] else "not_selected"
                )
        logger.info("%dh: selected %s by validation MAE (common samples)", h, sel["best_model"])
    return comparison, notes, report


def _write_validation_tables(
    paths: DLPaths, comparison: pd.DataFrame, registry: dict[str, Any]
) -> list[Path]:
    out = paths.metrics
    out.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(out / "validation_comparison_common.csv", index=False)
    (out / "validation_comparison_common.md").write_text(
        comparison_markdown(comparison, "Validation (model selection split, common samples)"),
        encoding="utf-8",
    )
    return [out / "validation_comparison_common.csv", out / "validation_comparison_common.md"]


# ---------------------------------------------------------------------------
# Evaluation entry point
# ---------------------------------------------------------------------------


@dataclass
class DLEvaluationResult:
    """Products of ``evaluate_dl``."""

    split: str
    comparison: pd.DataFrame
    own_metrics: pd.DataFrame
    regime_table: pd.DataFrame
    predictions: list[pd.DataFrame]
    common_report: dict[int, Any]
    notes: list[str] = field(default_factory=list)
    written: list[Path] = field(default_factory=list)


def evaluate_dl(
    settings: DLSettings, split: str, *, make_figures: bool = True
) -> DLEvaluationResult:
    """Evaluate saved LSTM / GRU checkpoints on ``validation`` or (final) ``test``."""
    if split not in ("validation", "test"):
        raise ValueError("split must be 'validation' or 'test'")
    paths = settings.paths
    registry = read_dl_registry(paths)
    if registry is None or not registry.get("models"):
        raise FileNotFoundError(
            f"No deep learning registry at {paths.registry}; run python scripts/05_train_dl.py"
        )
    if split == "test" and not dl_selection_complete(registry, settings.base.horizons):
        raise DLSelectionNotCompletedError(
            "Model selection is not recorded for every horizon; train all models first"
        )
    schema = load_schema(settings.base)
    if registry["dataset"]["schema_fingerprint"] != schema.fingerprint:
        raise InputValidationError("Feature schema changed since training; retrain")
    purpose = "final_evaluation" if split == "test" else "training"
    frame = load_validated_split(settings.base, schema, split, purpose=purpose)
    features, nullable = feature_lists(settings, schema)
    context = SequenceContext.build(
        load_context(settings, schema),
        features,
        nullable,
        settings.base.gap_rules,
        settings.allowed_gap_categories,
    ).truncated(frame.index.max())
    check_context_consistency(context, frame, features)
    device = select_device(settings.device)
    notes: list[str] = []
    dl_frames: dict[str, pd.DataFrame] = {}
    matrices: dict[str, np.ndarray] = {}
    for name, meta in sorted(registry["models"].items()):
        h = int(meta["horizon_hours"])
        if h not in settings.base.horizons:
            continue
        ck = load_checkpoint(
            paths.models_dir / meta["checkpoint"],
            schema_fingerprint=schema.fingerprint,
            device=device,
        )
        key = json.dumps(ck.preprocessor.to_dict(), sort_keys=True)
        if key not in matrices:
            matrices[key] = ck.preprocessor.transform(context.frame)
        samples = select_samples(frame, h, split, context, ck.sequence_length)
        pred = predictions_frame(
            ck.model,
            samples,
            matrices[key],
            ck.target_scaler,
            ck.metadata["target_type"],
            name,
            device,
        )
        if split == "validation":
            saved = read_predictions(paths.predictions(name, "validation"))
            same_rows = pd.DatetimeIndex(saved["prediction_origin"]).equals(
                pd.DatetimeIndex(pred["prediction_origin"])
            )
            diff = (
                float(np.max(np.abs(saved["predicted_close"].to_numpy() - pred["predicted_close"])))
                if same_rows
                else float("inf")
            )
            if not same_rows or diff > CONSISTENCY_TOL_USD:
                raise InputValidationError(
                    f"{name}: reloaded checkpoint does not reproduce the saved validation "
                    f"predictions (same rows={same_rows}, max |diff|={diff:.3g} USD)"
                )
            notes.append(
                f"{name}: reloaded checkpoint reproduces validation (max |diff| {diff:.2e} USD)"
            )
        dl_frames[name] = pred
    refs, ref_notes = load_reference_predictions(paths, settings.base.horizons, split)
    notes += ref_notes
    comparison, predictions, report = compare_on_common_samples(
        dl_frames, refs, settings.base.zero_tolerance
    )
    selected = {s["best_model"] for s in registry.get("selection", {}).values()}
    comparison["selected_on_validation"] = comparison["model_name"].isin(selected)
    own_rows = []
    for name, f in dl_frames.items():
        m = metrics_for_predictions(f, settings.base.zero_tolerance)
        naive = mae(f["actual_close"], f["current_close"])
        own_rows.append(
            {
                "model_name": name,
                "horizon": int(f["horizon"].iloc[0]),
                "split": split,
                "n": m["n"],
                "mae": m["mae"],
                "rmse": m["rmse"],
                "naive_mae_same_samples": naive,
                "improvement_vs_baseline_pct": mae_improvement(naive, m["mae"]),
                "directional_accuracy": m["directional_accuracy"],
                "return_mae": m["return_mae"],
            }
        )
    own = pd.DataFrame(own_rows)
    vol = registry["volatility_regimes"]
    regime_by_origin = pd.Series(
        assign_regime(frame[vol["feature"]], vol["thresholds"]).to_numpy(),
        index=pd.DatetimeIndex(frame[PREDICTION_ORIGIN]),
    )
    regimes = error_by_regime(predictions, regime_by_origin)
    result = DLEvaluationResult(split, comparison, own, regimes, predictions, report, notes)
    result.written += _write_eval_outputs(paths, result, registry, dl_frames)
    if make_figures:
        result.written += write_dl_figures(result, paths, registry, settings)
    if split == "test":
        result.written.append(_write_dl_test_record(paths, registry, comparison))
    return result


def _write_eval_outputs(
    paths: DLPaths,
    result: DLEvaluationResult,
    registry: dict[str, Any],
    dl_frames: dict[str, pd.DataFrame],
) -> list[Path]:
    out = paths.metrics
    out.mkdir(parents=True, exist_ok=True)
    split = result.split
    written: list[Path] = []
    if split == "test":
        for name, f in dl_frames.items():
            written += write_predictions(f, paths.predictions(name, "test"))
    title = (
        "Final test (evaluated once, after validation-based selection), common samples"
        if split == "test"
        else "Validation, common samples"
    )
    result.comparison.to_csv(out / f"{split}_comparison_common.csv", index=False)
    (out / f"{split}_comparison_common.md").write_text(
        comparison_markdown(result.comparison, title), encoding="utf-8"
    )
    result.own_metrics.to_csv(out / f"{split}_own_samples.csv", index=False)
    result.regime_table.to_csv(out / f"{split}_error_by_regime.csv", index=False)
    written += [
        out / f"{split}_comparison_common.csv",
        out / f"{split}_comparison_common.md",
        out / f"{split}_own_samples.csv",
        out / f"{split}_error_by_regime.csv",
        write_json(
            {
                "split": split,
                "evaluated_at_utc": utc_now_iso(),
                "selection_fingerprint": registry.get("selection_fingerprint"),
                "selection": registry.get("selection"),
                "common_samples": {str(k): v for k, v in result.common_report.items()},
                "comparison": result.comparison.to_dict(orient="records"),
                "own_samples": result.own_metrics.to_dict(orient="records"),
                "error_by_regime": result.regime_table.to_dict(orient="records"),
                "notes": result.notes,
            },
            out / f"{split}_metrics.json",
        ),
    ]
    return written


def _write_dl_test_record(
    paths: DLPaths, registry: dict[str, Any], comparison: pd.DataFrame
) -> Path:
    previous = read_json(paths.test_record) or {}
    runs = list(previous.get("runs", []))
    fp = registry.get("selection_fingerprint")
    same = bool(runs) and runs[-1].get("selection_fingerprint") == fp
    runs.append(
        {
            "evaluated_at_utc": utc_now_iso(),
            "selection_fingerprint": fp,
            "kind": "re-run with the same selection (results reproduced)" if same else "first",
        }
    )
    record = {
        "selection_fingerprint": fp,
        "evaluated_at_utc": runs[0]["evaluated_at_utc"] if same else runs[-1]["evaluated_at_utc"],
        "selected_models": {h: s["best_model"] for h, s in registry["selection"].items()},
        "rule": "Selection used validation MAE only. The test split had already been used to "
        "report XGBoost (Prompt #5), so it is not a fully unseen holdout for the project as a "
        "whole; it was never used to choose LSTM/GRU settings. scripts/05_train_dl.py refuses "
        "to retrain unless --retrain-after-test is given.",
        "test_mae_common_samples": {r.model_name: float(r.mae) for r in comparison.itertuples()},
        "runs": runs,
    }
    return write_json(record, paths.test_record)


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def write_dl_figures(
    result: DLEvaluationResult, paths: DLPaths, registry: dict[str, Any], settings: DLSettings
) -> list[Path]:
    """The twelve deep learning charts for one split (``artifacts/figures/deep_learning``)."""
    from gold_forecast.evaluation import visualization as viz

    out = paths.figures / result.split
    preds = result.predictions
    no_direct = [p for p in preds if not str(p["model_name"].iloc[0]).startswith("xgb_direct")]
    histories = {}
    for name in registry["models"]:
        path = paths.metrics / "histories" / f"{name}_best_history.csv"
        if path.is_file():
            histories[name] = (pd.read_csv(path), registry["models"][name])
    trials = pd.DataFrame(registry.get("trials", []))
    cmp_dl = result.comparison[result.comparison["model_name"].str.match(r"^(naive|lstm|gru)_")]
    jobs: dict[str, Any] = {}
    for i, m in enumerate(("lstm", "gru"), start=1):
        h_m = {n: v for n, v in histories.items() if n.startswith(f"{m}_")}
        if h_m:
            jobs[f"{i:02d}_{m}_learning_curves.png"] = lambda h_m=h_m: viz.plot_learning_curves(h_m)
    for i, h in enumerate(settings.base.horizons[:2], start=3):
        jobs[f"{i:02d}_actual_vs_predicted_{h}h.png"] = lambda h=h: viz.plot_actual_vs_predicted(
            no_direct, h, settings.base.plot_last_n
        )
    jobs.update(
        {
            "05_lstm_vs_gru_mae.png": lambda: viz.plot_metric_comparison(cmp_dl, "mae"),
            "06_model_mae_comparison.png": lambda: viz.plot_metric_comparison(
                result.comparison, "mae"
            ),
            "06b_model_rmse_comparison.png": lambda: viz.plot_metric_comparison(
                result.comparison, "rmse"
            ),
            "07_error_distribution.png": lambda: viz.plot_error_distribution(no_direct),
            "08_residuals_over_time.png": lambda: viz.plot_residuals_over_time(no_direct),
            "09_directional_accuracy.png": lambda: viz.plot_directional_accuracy(result.comparison),
            "10_error_by_volatility_regime.png": lambda: viz.plot_error_by_regime(
                result.regime_table[
                    ~result.regime_table["model_name"].str.startswith("xgb_direct")
                ],
                registry["volatility_regimes"]["thresholds"],
            ),
        }
    )
    if not trials.empty:
        jobs["11_training_time.png"] = lambda: viz.plot_training_time(trials)
        if trials["sequence_length"].nunique() > 1:
            jobs["12_sequence_length_comparison.png"] = lambda: viz.plot_sequence_length_comparison(
                trials
            )
        else:
            result.notes.append(
                "Chart 12 skipped: only one sequence length was trained (run --tune)"
            )
    written = []
    for name, make in jobs.items():
        written.append(viz.save_figure(make(), out / name))
    logger.info("Saved %d figure(s) to %s", len(written), out)
    return written
