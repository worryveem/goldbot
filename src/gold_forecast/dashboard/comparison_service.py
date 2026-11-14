"""Model comparison from the saved prediction files (no model is run or refitted here).

Per split (``validation`` or ``test``) the saved predictions of steps 04 and 06 are loaded
(``artifacts/predictions/{xgboost,deep_learning}/<model>_<split>.parquet``) and compared
with ``evaluation.compare_dl.compare_on_common_samples``: per horizon the intersection of
``prediction_origin`` values, a consistency check on ``target_time`` / ``current_close`` /
``actual_close``, and every metric recomputed on exactly those samples (the naive
forecast is recomputed on the same rows). Metrics of different sample sets are never
put side by side.

Test results are research results recorded once by ``04_evaluate.py --test`` /
``06_evaluate_dl.py --test``; the dashboard displays them but never uses them to select
a model.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from gold_forecast.dashboard.settings import DashboardSettings
from gold_forecast.evaluation.compare_dl import (
    compare_on_common_samples,
    load_reference_predictions,
)
from gold_forecast.models.deep_learning.settings import MODEL_TYPES, model_name
from gold_forecast.models.registry import read_json, read_predictions

logger = logging.getLogger(__name__)

SPLITS: tuple[str, ...] = ("validation", "test")


@dataclass
class ComparisonResult:
    """Common-sample comparison of one split."""

    split: str
    table: pd.DataFrame
    predictions: dict[str, pd.DataFrame]
    samples: dict[int, dict[str, Any]]
    notes: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        """True when nothing could be compared."""
        return self.table.empty


def load_split_predictions(
    settings: DashboardSettings, split: str
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], list[str]]:
    """Saved LSTM / GRU and XGBoost prediction frames of ``split`` (missing ones noted)."""
    if split not in SPLITS:
        raise ValueError(f"split must be one of {SPLITS}")
    paths = settings.dl.paths
    refs, notes = load_reference_predictions(paths, settings.horizons, split)
    dl: dict[str, pd.DataFrame] = {}
    for h in settings.horizons:
        for model_type in MODEL_TYPES:
            name = model_name(model_type, h)
            path = paths.predictions(name, split)
            if not path.is_file():
                notes.append(f"{name}: no saved {split} predictions; not compared")
                continue
            frame = read_predictions(path)
            if set(frame["split"].unique()) != {split}:
                raise ValueError(f"{path.name}: rows of another split")
            dl[name] = frame
    return dl, refs, notes


def compare_split(settings: DashboardSettings, split: str) -> ComparisonResult:
    """Comparison table + aligned predictions on the per-horizon common samples."""
    try:
        dl, refs, notes = load_split_predictions(settings, split)
    except (OSError, ValueError, KeyError) as exc:
        return ComparisonResult(split, pd.DataFrame(), {}, {}, [f"Cannot read predictions: {exc}"])
    if not dl and not refs:
        notes.append(f"No saved {split} predictions (scripts/04_evaluate.py, 06_evaluate_dl.py)")
        return ComparisonResult(split, pd.DataFrame(), {}, {}, notes)
    try:
        table, predictions, samples = compare_on_common_samples(
            dl, refs, zero_tolerance=settings.zero_tolerance
        )
    except ValueError as exc:
        notes.append(f"Models cannot be compared on common samples: {exc}")
        return ComparisonResult(split, pd.DataFrame(), {}, {}, notes)
    frames = {str(f["model_name"].iloc[0]): f for f in predictions}
    return ComparisonResult(split, table, frames, samples, notes)


def training_history(settings: DashboardSettings, name: str) -> pd.DataFrame | None:
    """Per-epoch losses of the selected LSTM / GRU trial (``histories/<name>_best_history``)."""
    path = settings.dl.paths.metrics / "histories" / f"{name}_best_history.csv"
    if not path.is_file():
        return None
    try:
        return pd.read_csv(path)
    except (OSError, ValueError) as exc:
        logger.warning("Unreadable training history %s: %s", path, exc)
        return None


def test_records(settings: DashboardSettings) -> dict[str, dict[str, Any] | None]:
    """The one-time test evaluation records of both families."""
    paths = {
        "xgboost": settings.model.metrics_dir / "xgboost" / "test_evaluation_record.json",
        "deep_learning": settings.dl.paths.test_record,
    }
    out: dict[str, dict[str, Any] | None] = {}
    for family, path in paths.items():
        try:
            out[family] = read_json(path)
        except (OSError, ValueError):
            out[family] = None
    return out
