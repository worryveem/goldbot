"""Training pipeline: persistence baseline + XGBoost (direct close and return) per horizon.

``run_training(settings)`` performs, in order:

     1. load configuration (``ModelSettings``) and the saved feature schema (fingerprint
        re-verified);
     2. load **train and validation only** (the test file is never opened here) and
        validate them (schema, UTC order, target alignment, ``use_<h>h`` flags);
     3. per horizon, keep rows with ``use_<h>h`` and record what was dropped and why;
     4. persistence baseline predictions;
     5. per objective (direct close / return): feature set from the schema, then either
        tuning (purged walk-forward CV on train + top-k scored on validation, see
        ``tuning.py``) or the default parameters;
     6. score the train-only model on validation (and in-sample on train, to look at
        overfitting) with the same samples as the baseline;
     7. final model: refit on train + validation with the selected parameters
        (``final_fit: train_validation``) or keep the train-only model;
     8. select the best model per horizon by validation MAE (baseline included);
     9. save models (XGBoost ``.json``), registry with metadata, validation predictions,
        comparison tables, tuning history, feature importance;
    10. verify that the input frames were not modified.

Guards: refuses to run once a test evaluation has been recorded unless explicitly told
(``allow_retrain_after_test``), every fitted / scored frame passes ``ensure_no_test_rows``,
and nothing is shuffled.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.eda import write_json
from gold_forecast.data.targets import target_column_name
from gold_forecast.evaluation.compare import (
    compare_models,
    comparison_markdown,
    select_best_by_mae,
    train_vs_validation,
    volatility_thresholds,
)
from gold_forecast.models.baseline import PersistenceBaseline
from gold_forecast.models.inputs import (
    HorizonData,
    ModelSettings,
    TestDataAccessError,
    concat_horizon_data,
    dataset_fingerprint,
    ensure_no_test_rows,
    feature_columns_for,
    load_schema,
    load_validated_split,
    make_prediction_frame,
    prepare_horizon_data,
)
from gold_forecast.models.registry import (
    ArtifactPaths,
    baseline_name,
    has_seen_test_results,
    read_registry,
    read_test_record,
    relative_to_root,
    utc_now_iso,
    write_predictions,
    write_registry,
)
from gold_forecast.models.tuning import tune_model
from gold_forecast.models.xgboost_model import (
    ModelSpec,
    XGBoostForecaster,
    resolve_device,
    xgboost_version,
)

logger = logging.getLogger(__name__)


@dataclass
class TrainingResult:
    """Products of ``run_training`` (also written to disk)."""

    registry: dict[str, Any]
    validation_comparison: pd.DataFrame
    train_comparison: pd.DataFrame
    validation_predictions: dict[str, pd.DataFrame] = field(default_factory=dict)
    written: list[Path] = field(default_factory=list)


def _frame_hash(frame: pd.DataFrame) -> int:
    return int(pd.util.hash_pandas_object(frame, index=True).sum())


def _period(data: HorizonData) -> dict[str, Any]:
    return {
        "first_prediction_origin": data.prediction_origin.min(),
        "last_prediction_origin": data.prediction_origin.max(),
        "last_target_time": data.target_time.max(),
        "n_rows": len(data),
    }


def check_inputs(settings: ModelSettings) -> dict[str, Any]:
    """Load + validate schema, train and validation (no test, nothing written)."""
    schema = load_schema(settings)
    frames = {n: load_validated_split(settings, schema, n) for n in ("train", "validation")}
    summary: dict[str, Any] = {
        "schema_version": schema.schema_version,
        "schema_fingerprint": schema.fingerprint,
        "n_features": len(schema.feature_columns),
        "feature_sets": {
            obj: f"{settings.feature_sets[obj]} ({len(feature_columns_for(schema, s))} features)"
            for obj, s in settings.feature_sets.items()
        },
        "dataset_fingerprint": dataset_fingerprint(schema, frames),
        "splits": {},
    }
    for name, frame in frames.items():
        info = {"rows": len(frame), "first": frame.index.min(), "last": frame.index.max()}
        for h in settings.horizons:
            info[f"usable_{h}h"] = len(prepare_horizon_data(frame, h, name))
        summary["splits"][name] = info
    return summary


def _baseline_predictions(data: HorizonData) -> pd.DataFrame:
    model = PersistenceBaseline()
    x = data.frame[["close"]]
    return make_prediction_frame(
        data,
        model.predict(x).to_numpy(),
        model.predict_return(x).to_numpy(),
        baseline_name(data.horizon),
        "persistence",
    )


def _xgb_predictions(model: XGBoostForecaster, data: HorizonData) -> pd.DataFrame:
    x = data.X(model.feature_columns)
    current = data.current_close.to_numpy()
    raw = model.predict_target(x)
    return make_prediction_frame(
        data,
        model.spec.to_close(raw, current),
        model.spec.to_return(raw, current),
        model.spec.name,
        model.spec.objective,
    )


def _metrics_record(comparison: pd.DataFrame, name: str) -> dict[str, Any]:
    row = comparison[comparison["model_name"] == name].iloc[0].to_dict()
    drop = {"model_name", "model", "objective", "horizon", "split"}
    return {k: v for k, v in row.items() if k not in drop}


def train_horizon(
    settings: ModelSettings,
    schema: Any,
    train_df: pd.DataFrame,
    valid_df: pd.DataFrame,
    horizon: int,
    paths: ArtifactPaths,
    *,
    tune: bool,
    device: str,
) -> dict[str, Any]:
    """Baseline + XGBoost models for one horizon. Returns predictions, metadata, tables."""
    tr = prepare_horizon_data(train_df, horizon, "train")
    va = prepare_horizon_data(valid_df, horizon, "validation")
    for report in (tr.row_report, va.row_report):
        logger.info(
            "%sh %s: %d/%d rows used, %d dropped (%s)",
            horizon,
            report["split"],
            report["rows_used"],
            report["rows_in_split"],
            report["rows_dropped"],
            report["drop_reason"],
        )
    ensure_no_test_rows(tr.frame, "train")
    ensure_no_test_rows(va.frame, "validation")

    val_preds = {baseline_name(horizon): _baseline_predictions(va)}
    train_preds = {baseline_name(horizon): _baseline_predictions(tr)}
    models_meta: dict[str, Any] = {
        baseline_name(horizon): {
            "model_name": baseline_name(horizon),
            "model_type": "persistence",
            "objective": "persistence",
            "horizon_hours": horizon,
            "prediction_target": target_column_name(horizon),
            "formula": "predicted_close = current_close; predicted_return = 0",
            "feature_names": ["close"],
            "training_period": None,
            "validation_period": _period(va),
        }
    }
    extras: dict[str, Any] = {
        "tuning": {},
        "importance": {},
        "row_reports": [tr.row_report, va.row_report],
    }
    for objective in settings.objectives:
        spec = ModelSpec(objective, horizon, settings.return_target_scale)
        set_name = settings.feature_sets[objective]
        features = feature_columns_for(schema, set_name)
        logger.info("%s: %d features (set %r)", spec.name, len(features), set_name)
        tuning_info: dict[str, Any] = {"enabled": tune}
        if tune:
            result = tune_model(
                spec,
                features,
                tr,
                va,
                settings.default_params,
                settings.tuning,
                settings.random_seed,
                device,
            )
            params, model = result.best_params, result.best_model
            extras["tuning"][spec.name] = result
            tuning_info.update(
                n_candidates=len(result.cv_history),
                cv_folds=[f.to_dict() for f in result.folds],
                n_validation_evaluations=len(result.validation_candidates),
                selected_candidate=int(result.validation_candidates.iloc[0]["candidate"]),
                selected_cv_rank=int(result.validation_candidates.iloc[0]["cv_rank"]),
            )
        else:
            params = dict(settings.default_params)
            model = XGBoostForecaster(spec, params, features, settings.random_seed, device)
            model.fit(tr.X(features), tr.target(spec.target_column))
        assert model is not None
        val_preds[spec.name] = _xgb_predictions(model, va)
        train_preds[spec.name] = _xgb_predictions(model, tr)
        model.save(paths.validation_model_file(spec.name))

        if settings.final_fit == "train_validation":
            both = concat_horizon_data([tr, va], "train_validation")
            ensure_no_test_rows(both.frame, f"{spec.name} final refit")
            final = XGBoostForecaster(spec, params, features, settings.random_seed, device)
            final.fit(both.X(features), both.target(spec.target_column))
            final_period = _period(both)
        else:
            final, final_period = model, _period(tr)
        final.save(paths.model_file(spec.name))
        extras["importance"][spec.name] = pd.DataFrame(
            {
                "gain_final": final.feature_importance("gain"),
                "gain_validation_fit": model.feature_importance("gain"),
                "weight_final": final.feature_importance("weight"),
            }
        ).sort_values("gain_final", ascending=False)
        models_meta[spec.name] = {
            "model_name": spec.name,
            "model_type": "xgboost.XGBRegressor",
            **spec.to_dict(),
            "prediction_target": spec.target_column,
            "return_target_scale": settings.return_target_scale,
            "price_conversion": (
                "predicted_close = current_close * (1 + predicted_return)"
                if spec.is_return
                else "model predicts the close directly"
            ),
            "feature_set": set_name,
            "feature_names": features,
            "n_features": len(features),
            "schema_version": schema.schema_version,
            "schema_fingerprint": schema.fingerprint,
            "hyperparameters": params,
            "estimator_params": final.estimator_params(),
            "random_seed": settings.random_seed,
            "device": device,
            "xgboost_version": xgboost_version(),
            "training_period": _period(tr),
            "validation_period": _period(va),
            "final_fit": settings.final_fit,
            "final_training_period": final_period,
            "model_file": paths.model_file_entry(spec.name),
            "validation_model_file": paths.validation_model_file_entry(spec.name),
            "model_paths_relative_to": "artifacts/models/xgboost (folder of model_registry.json)",
            "tuning": tuning_info,
            "trained_at_utc": utc_now_iso(),
        }
    return {
        "validation_predictions": val_preds,
        "train_predictions": train_preds,
        "models": models_meta,
        **extras,
    }


def run_training(
    settings: ModelSettings,
    *,
    horizons: tuple[int, ...] | None = None,
    tune: bool | None = None,
    allow_retrain_after_test: bool = False,
) -> TrainingResult:
    """Run the whole training pipeline (see module docstring) and write its outputs."""
    paths = ArtifactPaths.from_settings(settings)
    if has_seen_test_results(paths) and not allow_retrain_after_test:
        record = read_test_record(paths) or {}
        raise TestDataAccessError(
            "The test split was already evaluated "
            f"(at {record.get('evaluated_at_utc')}). Retraining / re-tuning now would let test "
            "results influence the model. If this is a deliberate new experiment, archive "
            f"{paths.metrics} and {paths.model_dir}, or pass --retrain-after-test (recorded)."
        )
    horizons = tuple(horizons or settings.horizons)
    unknown = set(horizons) - set(settings.horizons)
    if unknown:
        raise ValueError(f"Horizons {sorted(unknown)} are not configured in base.yaml")
    tune = settings.tuning.enabled if tune is None else tune

    schema = load_schema(settings)
    train_df = load_validated_split(settings, schema, "train")
    valid_df = load_validated_split(settings, schema, "validation")
    ensure_no_test_rows(train_df, "train split")
    ensure_no_test_rows(valid_df, "validation split")
    hashes = (_frame_hash(train_df), _frame_hash(valid_df))
    device = resolve_device(settings.device)
    ds_fp = dataset_fingerprint(schema, {"train": train_df, "validation": valid_df})
    logger.info(
        "Training horizons %s, objectives %s, tuning=%s, device=%s, final_fit=%s, dataset %s",
        list(horizons),
        list(settings.objectives),
        tune,
        device,
        settings.final_fit,
        ds_fp,
    )

    previous = read_registry(paths)
    if previous and previous.get("dataset", {}).get("fingerprint") != ds_fp:
        logger.warning("Existing registry belongs to another dataset version; replacing it")
        previous = None
    registry: dict[str, Any] = previous or {
        "family": "xgboost",
        "created_at_utc": utc_now_iso(),
        "models": {},
        "selection": {},
        "history": [],
    }
    vol_values = train_df[settings.volatility_feature]
    registry.update(
        {
            "dataset": {
                "fingerprint": ds_fp,
                "symbol": settings.symbol,
                "timeframe": settings.timeframe,
                "schema_version": schema.schema_version,
                "schema_fingerprint": schema.fingerprint,
                "train": {
                    "first_time": train_df.index.min(),
                    "last_time": train_df.index.max(),
                    "rows": len(train_df),
                },
                "validation": {
                    "first_time": valid_df.index.min(),
                    "last_time": valid_df.index.max(),
                    "rows": len(valid_df),
                },
                "source": relative_to_root(settings.processed_dir),
            },
            "random_seed": settings.random_seed,
            "xgboost_version": xgboost_version(),
            "device": device,
            "final_fit": settings.final_fit,
            "volatility_regimes": {
                "feature": settings.volatility_feature,
                "quantiles": list(settings.volatility_quantiles),
                "thresholds": volatility_thresholds(vol_values, settings.volatility_quantiles),
                "fitted_on": "train split only",
            },
        }
    )
    registry["history"].append(
        {
            "event": "training",
            "at_utc": utc_now_iso(),
            "horizons": list(horizons),
            "tuning": tune,
            "after_test_evaluation": has_seen_test_results(paths),
        }
    )

    all_val, all_train, written = {}, {}, []
    tuning_results, importances, row_reports = {}, {}, []
    for h in horizons:
        out = train_horizon(
            settings, schema, train_df, valid_df, h, paths, tune=tune, device=device
        )
        for name in [n for n, m in registry["models"].items() if m["horizon_hours"] == h]:
            registry["models"].pop(name)
        registry["models"].update(out["models"])
        all_val.update(out["validation_predictions"])
        all_train.update(out["train_predictions"])
        tuning_results.update(out["tuning"])
        importances.update(out["importance"])
        row_reports += out["row_reports"]

    val_cmp = compare_models(all_val.values(), settings.zero_tolerance)
    train_cmp = compare_models(all_train.values(), settings.zero_tolerance)
    selection = select_best_by_mae(val_cmp)
    for h, sel in selection.items():
        for name, meta in registry["models"].items():
            if meta["horizon_hours"] == h:
                meta["validation_metrics"] = _metrics_record(val_cmp, name)
                meta["train_metrics_in_sample"] = _metrics_record(train_cmp, name)
                meta["selection_status"] = (
                    "selected" if name == sel["best_model"] else "not_selected"
                )
        registry["selection"][f"{h}h"] = {**sel, "status": "completed", "at_utc": utc_now_iso()}
        logger.info("%dh: selected %s by validation MAE", h, sel["best_model"])

    written.append(write_registry(paths, registry))
    for name, frame in all_val.items():
        written += write_predictions(frame, paths.predictions(name, "validation"))
    written += _write_tables(paths, val_cmp, train_cmp, tuning_results, importances, row_reports)

    if hashes != (_frame_hash(train_df), _frame_hash(valid_df)):
        raise RuntimeError("Input frames were modified during training (bug)")
    return TrainingResult(read_registry(paths) or registry, val_cmp, train_cmp, all_val, written)


def _write_tables(
    paths: ArtifactPaths,
    val_cmp: pd.DataFrame,
    train_cmp: pd.DataFrame,
    tuning_results: dict[str, Any],
    importances: dict[str, pd.DataFrame],
    row_reports: list[dict[str, Any]],
) -> list[Path]:
    out_dir = paths.metrics
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    val_cmp.to_csv(out_dir / "validation_comparison.csv", index=False)
    (out_dir / "validation_comparison.md").write_text(
        comparison_markdown(val_cmp, "Validation (model selection split)"), encoding="utf-8"
    )
    overfit = train_vs_validation(train_cmp, val_cmp)
    overfit.to_csv(out_dir / "train_vs_validation.csv", index=False)
    written += [
        out_dir / "validation_comparison.csv",
        out_dir / "validation_comparison.md",
        out_dir / "train_vs_validation.csv",
        write_json(
            {
                "validation": val_cmp.to_dict(orient="records"),
                "train_in_sample": train_cmp.to_dict(orient="records"),
                "row_reports": row_reports,
            },
            # Not "validation_metrics.json": scripts/04_evaluate.py owns <split>_metrics.json.
            out_dir / "training_summary.json",
        ),
    ]
    tuning_dir = out_dir / "tuning"
    for name, result in tuning_results.items():
        tuning_dir.mkdir(parents=True, exist_ok=True)
        hist = result.cv_history.copy()
        hist["params"] = hist["params"].map(_json_params)
        hist.to_csv(tuning_dir / f"{name}_cv_history.csv", index=False)
        cands = result.validation_candidates.copy()
        cands["params"] = cands["params"].map(_json_params)
        cands.to_csv(tuning_dir / f"{name}_validation_candidates.csv", index=False)
        written += [
            tuning_dir / f"{name}_cv_history.csv",
            tuning_dir / f"{name}_validation_candidates.csv",
        ]
    for name, table in importances.items():
        path = out_dir / f"feature_importance_{name}.csv"
        table.rename_axis("feature").to_csv(path)
        written.append(path)
    return written


def _json_params(params: dict[str, Any]) -> str:
    plain = {k: (v.item() if isinstance(v, np.generic) else v) for k, v in params.items()}
    return json.dumps(plain, sort_keys=True)
