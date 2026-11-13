"""Evaluation runs on saved models: validation report and the one-time final test.

``evaluate_split(settings, "validation")``
    Reloads the train-only models (``validation_fit/``) from disk, recomputes their
    validation predictions and checks them against the files written by training
    (save / load consistency), then rebuilds the comparison, regime table and figures.

``evaluate_split(settings, "test")``
    Allowed only after the model selection has been recorded for every horizon in the
    registry. Loads the test split (the only place it is loaded, with
    ``purpose="final_evaluation"``), predicts with the *final* models and the baseline on
    the same samples, writes predictions / metrics / figures and a
    ``test_evaluation_record.json``. Nothing is selected or tuned here: the "selected"
    flags come from the validation-based selection in the registry. Re-running it with
    the same registry reproduces the same numbers and is recorded as a re-run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.eda import write_json
from gold_forecast.data.targets import PREDICTION_ORIGIN
from gold_forecast.evaluation.compare import (
    assign_regime,
    compare_models,
    comparison_markdown,
    error_by_regime,
)
from gold_forecast.models.inputs import (
    HorizonData,
    InputValidationError,
    ModelSettings,
    load_schema,
    load_validated_split,
    make_prediction_frame,
    prepare_horizon_data,
    validate_prediction_frame,
)
from gold_forecast.models.registry import (
    ArtifactPaths,
    load_forecaster,
    read_predictions,
    read_registry,
    read_test_record,
    selection_complete,
    utc_now_iso,
    write_predictions,
)
from gold_forecast.models.xgboost_model import XGBoostForecaster

logger = logging.getLogger(__name__)


class SelectionNotCompletedError(RuntimeError):
    """Raised when the test split is requested before a recorded model selection."""


@dataclass
class EvaluationResult:
    """Products of ``evaluate_split``."""

    split: str
    comparison: pd.DataFrame
    regime_table: pd.DataFrame
    predictions: list[pd.DataFrame]
    importances: dict[str, pd.Series] = field(default_factory=dict)
    written: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _require_registry(paths: ArtifactPaths, settings: ModelSettings) -> dict[str, Any]:
    registry = read_registry(paths)
    if registry is None:
        raise FileNotFoundError(
            f"No model registry at {paths.registry}. Train first: python scripts/03_train.py"
        )
    if not selection_complete(registry, settings.horizons):
        raise SelectionNotCompletedError(
            "Model selection is not recorded for every horizon "
            f"{list(settings.horizons)}; run python scripts/03_train.py --all first"
        )
    return registry


def _predict(model: Any, data: HorizonData, name: str, objective: str) -> pd.DataFrame:
    if isinstance(model, XGBoostForecaster):
        raw = model.predict_target(data.X(model.feature_columns))
        current = data.current_close.to_numpy()
        return make_prediction_frame(
            data,
            model.spec.to_close(raw, current),
            model.spec.to_return(raw, current),
            name,
            objective,
        )
    x = data.frame[["close"]]
    return make_prediction_frame(
        data, model.predict(x).to_numpy(), model.predict_return(x).to_numpy(), name, objective
    )


def _models_by_horizon(registry: dict[str, Any], horizon: int) -> list[tuple[str, dict]]:
    order = {"persistence": 0, "direct_close": 1, "future_return": 2}
    items = [(n, m) for n, m in registry["models"].items() if m["horizon_hours"] == horizon]
    return sorted(items, key=lambda item: order.get(item[1]["objective"], 9))


def evaluate_split(
    settings: ModelSettings, split: str, *, make_figures: bool = True
) -> EvaluationResult:
    """Evaluate the registered models on ``validation`` or (final) ``test``."""
    if split not in ("validation", "test"):
        raise ValueError("evaluate_split: split must be 'validation' or 'test'")
    paths = ArtifactPaths.from_settings(settings)
    registry = _require_registry(paths, settings)
    schema = load_schema(settings)
    if registry["dataset"]["schema_fingerprint"] != schema.fingerprint:
        raise InputValidationError(
            "Models were trained on another feature schema "
            f"({registry['dataset']['schema_fingerprint']} vs {schema.fingerprint}); retrain"
        )
    purpose = "final_evaluation" if split == "test" else "training"
    frame = load_validated_split(settings, schema, split, purpose=purpose)
    which = "final" if split == "test" else "validation"
    notes: list[str] = []
    predictions: list[pd.DataFrame] = []
    for h in settings.horizons:
        data = prepare_horizon_data(frame, h, split)
        for name, meta in _models_by_horizon(registry, h):
            model = load_forecaster(paths, registry, name, which=which)
            pred = _predict(model, data, name, meta["objective"])
            errors = validate_prediction_frame(pred)
            if errors:
                raise InputValidationError(f"{name}: invalid prediction frame: {errors}")
            if split == "validation":
                saved = read_predictions(paths.predictions(name, "validation"))
                diff = float(
                    np.max(
                        np.abs(
                            saved["predicted_close"].to_numpy() - pred["predicted_close"].to_numpy()
                        )
                    )
                )
                same_rows = pd.DatetimeIndex(saved["prediction_origin"]).equals(
                    pd.DatetimeIndex(pred["prediction_origin"])
                )
                if not same_rows or diff > 1e-6:
                    raise InputValidationError(
                        f"{name}: reloaded model does not reproduce the saved validation "
                        f"predictions (same rows={same_rows}, max |diff|={diff:.3g})"
                    )
                notes.append(
                    f"{name}: reloaded model reproduces validation predictions "
                    f"(max |diff| = {diff:.2e} USD)"
                )
            predictions.append(pred)

    comparison = compare_models(predictions, settings.zero_tolerance)
    selected = {s["best_model"] for s in registry["selection"].values()}
    comparison["selected_on_validation"] = comparison["model_name"].isin(selected)
    vol = registry["volatility_regimes"]
    regime_by_origin = pd.Series(
        assign_regime(frame[vol["feature"]], vol["thresholds"]).to_numpy(),
        index=pd.DatetimeIndex(frame[PREDICTION_ORIGIN]),
    )
    regimes = error_by_regime(predictions, regime_by_origin)
    importances = {
        name: load_forecaster(paths, registry, name, which="final").feature_importance("gain")
        for name, meta in registry["models"].items()
        if meta["model_type"] != "persistence"
    }

    result = EvaluationResult(split, comparison, regimes, predictions, importances, notes=notes)
    result.written += _write_outputs(paths, result, registry)
    if make_figures:
        result.written += write_figures(result, paths, vol["thresholds"], settings.plot_last_n)
    if split == "test":
        result.written.append(_write_test_record(paths, registry, comparison))
    return result


def _write_outputs(
    paths: ArtifactPaths, result: EvaluationResult, registry: dict[str, Any]
) -> list[Path]:
    out = paths.metrics
    out.mkdir(parents=True, exist_ok=True)
    split = result.split
    written = []
    if split == "test":
        for pred in result.predictions:
            written += write_predictions(
                pred, paths.predictions(str(pred["model_name"].iloc[0]), "test")
            )
    title = "Final test (evaluated once, after selection)" if split == "test" else "Validation"
    result.comparison.to_csv(out / f"{split}_comparison.csv", index=False)
    (out / f"{split}_comparison.md").write_text(
        comparison_markdown(result.comparison, title), encoding="utf-8"
    )
    result.regime_table.to_csv(out / f"{split}_error_by_regime.csv", index=False)
    written += [
        out / f"{split}_comparison.csv",
        out / f"{split}_comparison.md",
        out / f"{split}_error_by_regime.csv",
        write_json(
            {
                "split": split,
                "evaluated_at_utc": utc_now_iso(),
                "selection_fingerprint": registry.get("selection_fingerprint"),
                "selection": registry.get("selection"),
                "comparison": result.comparison.to_dict(orient="records"),
                "error_by_regime": result.regime_table.to_dict(orient="records"),
                "volatility_regimes": registry.get("volatility_regimes"),
                "notes": result.notes,
            },
            out / f"{split}_metrics.json",
        ),
    ]
    return written


def _write_test_record(
    paths: ArtifactPaths, registry: dict[str, Any], comparison: pd.DataFrame
) -> Path:
    previous = read_test_record(paths) or {}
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
    if same:
        logger.warning(
            "Test split already evaluated for this selection at %s; numbers are reproduced, "
            "not a new selection",
            runs[-2]["evaluated_at_utc"],
        )
    record = {
        "selection_fingerprint": fp,
        "evaluated_at_utc": runs[0]["evaluated_at_utc"] if same else runs[-1]["evaluated_at_utc"],
        "selected_models": {h: s["best_model"] for h, s in registry["selection"].items()},
        "rule": "Model selection used validation MAE only. Do not re-tune after reading these "
        "results; scripts/03_train.py refuses to retrain unless --retrain-after-test is given.",
        "test_mae": {r.model_name: float(r.mae) for r in comparison.itertuples()},
        "runs": runs,
    }
    return write_json(record, paths.test_record)


def write_figures(
    result: EvaluationResult, paths: ArtifactPaths, thresholds: list[float], last_n: int
) -> list[Path]:
    """Render the ten evaluation charts (+ one interactive HTML) for one split."""
    from gold_forecast.evaluation import visualization as viz

    out = paths.figures / result.split
    preds = result.predictions
    horizons = sorted({int(p["horizon"].iloc[0]) for p in preds})
    jobs: dict[str, Any] = {}
    for i, h in enumerate(horizons[:2], start=1):
        jobs[f"{i:02d}_actual_vs_predicted_{h}h.png"] = lambda h=h: viz.plot_actual_vs_predicted(
            preds, h, last_n
        )
    jobs.update(
        {
            "03_prediction_scatter.png": lambda: viz.plot_prediction_scatter(preds),
            "04_error_distribution.png": lambda: viz.plot_error_distribution(preds),
            "05_mae_comparison.png": lambda: viz.plot_metric_comparison(result.comparison, "mae"),
            "06_rmse_comparison.png": lambda: viz.plot_metric_comparison(result.comparison, "rmse"),
            "07_directional_accuracy.png": lambda: viz.plot_directional_accuracy(result.comparison),
            "08_feature_importance.png": lambda: viz.plot_feature_importance(result.importances),
            "09_residuals_over_time.png": lambda: viz.plot_residuals_over_time(preds),
            "10_error_by_volatility_regime.png": lambda: viz.plot_error_by_regime(
                result.regime_table, thresholds
            ),
            "actual_vs_predicted.html": lambda: viz.plot_actual_vs_predicted_interactive(preds),
        }
    )
    written = []
    for name, make in jobs.items():
        written.append(viz.save_figure(make(), out / name))
    logger.info("Saved %d figure(s) to %s", len(written), out)
    return written
