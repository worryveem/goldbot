"""Artifact layout, model registry and the test-evaluation record.

Layout (family = ``xgboost``)::

    artifacts/models/xgboost/<name>.json                 final model (XGBoost format)
    artifacts/models/xgboost/validation_fit/<name>.json  train-only fit scored on validation
    artifacts/models/xgboost/model_registry.json         metadata of every model + selection
    artifacts/predictions/{baseline,xgboost}/<name>_<split>.{parquet,csv}
    artifacts/metrics/xgboost/...                        metrics, tuning history, comparison
    artifacts/metrics/xgboost/test_evaluation_record.json  written by the final test run
    artifacts/figures/xgboost/...

Model file paths inside the registry are relative to the registry's own folder
(``artifacts/models/xgboost``), so the folder can be copied or archived as a unit. The registry
holds no credentials: only dataset identity, hyper-parameters, metrics and file names.

``selection_fingerprint`` hashes the dataset identity, the hyper-parameters and the
per-horizon selection. The test record stores it, so ``scripts/03_train.py`` can detect
that the test split has already been looked at for the current selection and refuse to
retrain silently (no re-tuning after seeing test results).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.analysis.eda import write_json
from gold_forecast.config import PROJECT_ROOT
from gold_forecast.data.storage import atomic_write
from gold_forecast.models.baseline import PersistenceBaseline
from gold_forecast.models.xgboost_model import ModelSpec, XGBoostForecaster

REGISTRY_VERSION = 1
FAMILY = "xgboost"
BASELINE_FAMILY = "baseline"


def utc_now_iso() -> str:
    """Current UTC time as ISO-8601 with ``Z``."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def baseline_name(horizon: int) -> str:
    """``naive_<h>h``."""
    return f"naive_{horizon}h"


def relative_to_root(path: Path) -> str:
    """Project-relative POSIX path when possible (portable registry)."""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)


@dataclass(frozen=True)
class ArtifactPaths:
    """Where the XGBoost step reads and writes its artifacts."""

    models_dir: Path
    metrics_dir: Path
    figures_dir: Path
    predictions_dir: Path
    family: str = FAMILY

    @classmethod
    def from_settings(cls, settings: Any) -> ArtifactPaths:
        """From a ``ModelSettings``."""
        return cls(
            settings.models_dir,
            settings.metrics_dir,
            settings.figures_dir,
            settings.predictions_dir,
        )

    @property
    def model_dir(self) -> Path:
        """``artifacts/models/xgboost``."""
        return self.models_dir / self.family

    @property
    def registry(self) -> Path:
        """``model_registry.json``."""
        return self.model_dir / "model_registry.json"

    def model_file(self, name: str) -> Path:
        """Final model file."""
        return self.model_dir / self.model_file_entry(name)

    def validation_model_file(self, name: str) -> Path:
        """Train-only model file (the one whose validation metrics are reported)."""
        return self.model_dir / self.validation_model_file_entry(name)

    @staticmethod
    def model_file_entry(name: str) -> str:
        """Registry value of ``model_file`` (relative to ``model_dir``)."""
        return f"{name}.json"

    @staticmethod
    def validation_model_file_entry(name: str) -> str:
        """Registry value of ``validation_model_file`` (relative to ``model_dir``)."""
        return f"validation_fit/{name}.json"

    @property
    def metrics(self) -> Path:
        """``artifacts/metrics/xgboost``."""
        return self.metrics_dir / self.family

    @property
    def figures(self) -> Path:
        """``artifacts/figures/xgboost``."""
        return self.figures_dir / self.family

    def predictions(self, name: str, split: str) -> Path:
        """Per model and split, so no model overwrites another one's output."""
        family = BASELINE_FAMILY if name.startswith("naive_") else self.family
        return self.predictions_dir / family / f"{name}_{split}.parquet"

    @property
    def test_record(self) -> Path:
        """Record of the final test evaluation."""
        return self.metrics / "test_evaluation_record.json"


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def read_json(path: Path) -> dict[str, Any] | None:
    """Read a JSON object, ``None`` if the file does not exist."""
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def read_registry(paths: ArtifactPaths) -> dict[str, Any] | None:
    """The model registry, ``None`` if nothing was trained yet."""
    registry = read_json(paths.registry)
    if registry is not None and registry.get("registry_version") != REGISTRY_VERSION:
        raise ValueError(f"Unsupported registry version in {paths.registry}")
    return registry


def selection_fingerprint(registry: dict[str, Any]) -> str:
    """Hash of dataset identity + hyper-parameters + per-horizon selection."""
    models = {
        name: {
            "hyperparameters": meta.get("hyperparameters"),
            "feature_names": meta.get("feature_names"),
            "final_fit": meta.get("final_fit"),
        }
        for name, meta in sorted(registry.get("models", {}).items())
    }
    selection = {h: s.get("best_model") for h, s in sorted(registry.get("selection", {}).items())}
    payload = [registry.get("dataset", {}).get("fingerprint"), models, selection]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[
        :16
    ]


def write_registry(paths: ArtifactPaths, registry: dict[str, Any]) -> Path:
    """Write the registry (adds ``selection_fingerprint`` and ``updated_at_utc``)."""
    registry = dict(registry)
    registry["registry_version"] = REGISTRY_VERSION
    registry["updated_at_utc"] = utc_now_iso()
    registry["selection_fingerprint"] = selection_fingerprint(registry)
    return write_json(registry, paths.registry)


def selection_complete(registry: dict[str, Any] | None, horizons: tuple[int, ...]) -> bool:
    """True when every horizon has a recorded selection with status ``completed``."""
    if not registry:
        return False
    selection = registry.get("selection", {})
    return all(selection.get(f"{h}h", {}).get("status") == "completed" for h in horizons)


def load_forecaster(
    paths: ArtifactPaths, registry: dict[str, Any], name: str, which: str = "final"
) -> XGBoostForecaster | PersistenceBaseline:
    """Load a registered model (``which`` = ``final`` or ``validation``)."""
    meta = registry.get("models", {}).get(name)
    if meta is None:
        raise KeyError(f"Model {name!r} is not in the registry; train it first (03_train.py)")
    if meta["model_type"] == "persistence":
        return PersistenceBaseline()
    key = "model_file" if which == "final" else "validation_model_file"
    spec = ModelSpec(
        objective=meta["objective"],
        horizon=int(meta["horizon_hours"]),
        return_target_scale=float(meta.get("return_target_scale", 1e4)),
    )
    if spec.name != name:
        raise ValueError(f"Registry entry {name!r} describes model {spec.name!r}")
    return XGBoostForecaster.load(
        paths.model_dir / meta[key],
        spec,
        list(meta["feature_names"]),
        params=meta.get("hyperparameters"),
        random_seed=int(meta.get("random_seed", 42)),
    )


# ---------------------------------------------------------------------------
# Predictions and test record
# ---------------------------------------------------------------------------


def write_predictions(frame: pd.DataFrame, path: Path) -> list[Path]:
    """Parquet (exact types) + CSV (easy to open) side by side, written atomically."""
    atomic_write(path, lambda tmp: frame.to_parquet(tmp, engine="pyarrow", index=False))
    csv_path = path.with_suffix(".csv")
    table = frame.copy()
    for col in ("prediction_origin", "target_time"):
        table[col] = pd.DatetimeIndex(table[col]).strftime("%Y-%m-%dT%H:%M:%SZ")
    atomic_write(csv_path, lambda tmp: table.to_csv(tmp, index=False))
    return [path, csv_path]


def read_predictions(path: Path) -> pd.DataFrame:
    """Read a prediction Parquet file written by ``write_predictions``."""
    if not path.is_file():
        raise FileNotFoundError(f"Prediction file not found: {path}")
    frame = pd.read_parquet(path, engine="pyarrow")
    for col in ("prediction_origin", "target_time"):
        frame[col] = pd.DatetimeIndex(frame[col]).tz_convert("UTC")
    return frame


def read_test_record(paths: ArtifactPaths) -> dict[str, Any] | None:
    """The final test-evaluation record, if the test split has been evaluated."""
    return read_json(paths.test_record)


def has_seen_test_results(paths: ArtifactPaths) -> bool:
    """True once any final test evaluation has been recorded for this artifact folder."""
    return read_test_record(paths) is not None
