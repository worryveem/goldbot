"""Model inputs: settings, schema / split loading and validation, per-horizon matrices.

Everything a model consumes goes through this module, so the same rules hold for the
baseline, XGBoost and (later) LSTM / GRU:

- Feature columns come from the saved schema (``feature_schema.json``, a named feature
  set), never from "all numeric columns": targets, target times and availability flags
  live in the same files. The schema fingerprint is recomputed to detect drift.
- Each split file is validated (UTC sorted unique index, ``split`` column, schema,
  ``prediction_origin = time + 1h``, ``target_time_h = origin + h``, finite targets where
  ``use_<h>h``) before use; a failure stops training.
- Rows per horizon = rows with ``use_<h>h``. Rows without a label are not silently lost:
  the count and the reason are recorded in ``HorizonData.row_report``.
- **Test guard**: ``load_split(..., "test")`` raises ``TestDataAccessError`` unless the
  caller passes ``purpose="final_evaluation"``; training / tuning code calls
  ``ensure_no_test_rows`` on every frame it fits or scores.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.config import get_path
from gold_forecast.data.dataset import DatasetSchema, output_paths, read_frame
from gold_forecast.data.quality import GapRules
from gold_forecast.data.splits import SPLIT_COLUMN, SPLIT_NAMES, use_column_name
from gold_forecast.data.targets import (
    PREDICTION_ORIGIN,
    target_available_column_name,
    target_column_name,
    target_return_column_name,
    target_time_column_name,
)
from gold_forecast.features.base import FeatureInfo
from gold_forecast.models.xgboost_model import OBJECTIVES

ONE_HOUR = pd.Timedelta(hours=1)
PRICE_COLUMN = "close"


class TestDataAccessError(RuntimeError):
    """Raised when test rows reach training, tuning or model-selection code."""

    __test__ = False  # not a pytest test class


class InputValidationError(ValueError):
    """Raised when a dataset does not satisfy the model input contract."""


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TuningSettings:
    """``xgboost.tuning`` in ``models.yaml``."""

    enabled: bool = True
    n_iter: int = 15
    cv_splits: int = 3
    cv_min_train_fraction: float = 0.5
    n_validation_candidates: int = 3
    param_distributions: dict[str, list[Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.n_iter < 0 or self.cv_splits < 2 or self.n_validation_candidates < 1:
            raise ValueError("tuning: n_iter >= 0, cv_splits >= 2, n_validation_candidates >= 1")
        if not 0.1 <= self.cv_min_train_fraction < 1:
            raise ValueError("tuning.cv_min_train_fraction must be in [0.1, 1)")


@dataclass(frozen=True)
class ModelSettings:
    """Everything training / evaluation / inference need, from base + models YAML."""

    symbol: str
    timeframe: str
    horizons: tuple[int, ...]
    random_seed: int
    processed_dir: Path
    models_dir: Path
    metrics_dir: Path
    figures_dir: Path
    predictions_dir: Path
    gap_rules: GapRules
    objectives: tuple[str, ...] = OBJECTIVES
    feature_sets: dict[str, str] = field(
        default_factory=lambda: {"direct_close": "all", "future_return": "scale_free"}
    )
    default_params: dict[str, Any] = field(default_factory=dict)
    return_target_scale: float = 1e4
    device: str = "cpu"
    final_fit: str = "train_validation"
    tuning: TuningSettings = field(default_factory=TuningSettings)
    zero_tolerance: float = 0.0
    volatility_feature: str = "atr_14_pct"
    volatility_quantiles: tuple[float, float] = (0.3333, 0.6667)
    plot_last_n: int = 400
    baseline_cfg: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        unknown = set(self.objectives) - set(OBJECTIVES)
        if unknown:
            raise ValueError(f"Unknown objectives {sorted(unknown)}; expected {OBJECTIVES}")
        if self.final_fit not in ("train", "train_validation"):
            raise ValueError("training.final_fit must be 'train' or 'train_validation'")
        lo, hi = self.volatility_quantiles
        if not 0 < lo < hi < 1:
            raise ValueError("evaluation.volatility_quantiles must satisfy 0 < q1 < q2 < 1")

    @classmethod
    def from_configs(cls, config: dict[str, Any], model_cfg: dict[str, Any]) -> ModelSettings:
        """Build from ``base.yaml`` and ``models.yaml`` (no value is duplicated)."""
        xgb_cfg = model_cfg.get("xgboost") or {}
        train_cfg = model_cfg.get("training") or {}
        eval_cfg = model_cfg.get("evaluation") or {}
        if train_cfg.get("primary_metric", "mae") != "mae":
            raise ValueError("Only training.primary_metric: mae is supported")
        tuning_cfg = dict(xgb_cfg.get("tuning") or {})
        quantiles = eval_cfg.get("volatility_quantiles", [0.3333, 0.6667])
        return cls(
            symbol=config["data"]["symbol"],
            timeframe=config["data"]["timeframe"],
            horizons=tuple(int(h) for h in config["target"]["horizons_hours"]),
            random_seed=int(config["project"]["random_seed"]),
            processed_dir=get_path(config, "processed_dir"),
            models_dir=get_path(config, "models_dir"),
            metrics_dir=get_path(config, "metrics_dir"),
            figures_dir=get_path(config, "figures_dir"),
            predictions_dir=get_path(config, "predictions_dir"),
            gap_rules=GapRules.from_config(config.get("quality") or {}),
            objectives=tuple(xgb_cfg.get("objectives", OBJECTIVES)),
            feature_sets=dict(
                xgb_cfg.get("feature_sets", {"direct_close": "all", "future_return": "scale_free"})
            ),
            default_params=dict(xgb_cfg.get("default_params") or {}),
            return_target_scale=float(xgb_cfg.get("return_target_scale", 1e4)),
            device=str(train_cfg.get("device", "cpu")),
            final_fit=str(train_cfg.get("final_fit", "train_validation")),
            tuning=TuningSettings(
                enabled=bool(tuning_cfg.get("enabled", True)),
                n_iter=int(tuning_cfg.get("n_iter", 15)),
                cv_splits=int(tuning_cfg.get("cv_splits", 3)),
                cv_min_train_fraction=float(tuning_cfg.get("cv_min_train_fraction", 0.5)),
                n_validation_candidates=int(tuning_cfg.get("n_validation_candidates", 3)),
                param_distributions=dict(tuning_cfg.get("param_distributions") or {}),
            ),
            zero_tolerance=float(eval_cfg.get("directional_zero_tolerance", 0.0)),
            volatility_feature=str(eval_cfg.get("volatility_feature", "atr_14_pct")),
            volatility_quantiles=(float(quantiles[0]), float(quantiles[1])),
            plot_last_n=int(eval_cfg.get("plot_last_n", 400)),
            baseline_cfg=dict(model_cfg.get("baseline") or {}),
        )

    def dataset_paths(self) -> dict[str, Path]:
        """Processed files of step 02b."""
        return output_paths(self.processed_dir, self.symbol, self.timeframe)


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def schema_from_dict(data: dict[str, Any]) -> DatasetSchema:
    """Rebuild a ``DatasetSchema`` from ``feature_schema.json`` and verify its fingerprint."""
    schema = DatasetSchema(
        schema_version=int(data["schema_version"]),
        symbol=data["symbol"],
        timeframe=data["timeframe"],
        horizons_hours=tuple(int(h) for h in data["horizons_hours"]),
        feature_infos=[FeatureInfo(**f) for f in data["features"]],
        target_columns=list(data["target_columns"]),
        target_metadata_columns=list(data["target_metadata_columns"]),
        feature_settings=dict(data.get("feature_settings") or {}),
    )
    if schema.feature_columns != list(data["feature_columns"]):
        raise InputValidationError("Schema feature list does not match its feature metadata")
    if schema.fingerprint != data.get("fingerprint"):
        raise InputValidationError(
            f"Schema fingerprint mismatch ({schema.fingerprint} != {data.get('fingerprint')}); "
            "the schema file was edited or is corrupt - rebuild with scripts/02_build_dataset.py"
        )
    return schema


def load_schema(settings: ModelSettings) -> DatasetSchema:
    """Load and verify the saved feature schema."""
    path = settings.dataset_paths()["schema"]
    if not path.is_file():
        raise FileNotFoundError(
            f"Feature schema not found: {path}. Run: python scripts/02_build_dataset.py"
        )
    schema = schema_from_dict(json.loads(path.read_text(encoding="utf-8")))
    missing = set(settings.horizons) - set(schema.horizons_hours)
    if missing:
        raise InputValidationError(f"Horizons {sorted(missing)} are not in the dataset schema")
    return schema


def feature_columns_for(schema: DatasetSchema, set_name: str) -> list[str]:
    """Ordered feature list of a named set; refuses target / metadata columns."""
    sets = schema.feature_sets
    if set_name not in sets:
        raise InputValidationError(f"Unknown feature set {set_name!r}; available {sorted(sets)}")
    columns = list(sets[set_name])
    forbidden = set(schema.target_columns + schema.target_metadata_columns)
    leaked = [
        c for c in columns if c in forbidden or c.startswith(("target_", "use_")) or c == "split"
    ]
    if leaked:
        raise InputValidationError(f"Target / metadata columns in feature set: {leaked}")
    return columns


# ---------------------------------------------------------------------------
# Splits
# ---------------------------------------------------------------------------


def ensure_no_test_rows(frame: pd.DataFrame, context: str) -> None:
    """Raise ``TestDataAccessError`` if ``frame`` holds test rows (or no split label)."""
    if SPLIT_COLUMN not in frame.columns:
        raise TestDataAccessError(f"{context}: frame has no '{SPLIT_COLUMN}' column to verify")
    labels = set(frame[SPLIT_COLUMN].unique())
    if "test" in labels:
        raise TestDataAccessError(f"{context}: test rows must not be used here")
    unknown = labels - {"train", "validation"}
    if unknown:
        raise TestDataAccessError(f"{context}: unexpected split labels {sorted(unknown)}")


def load_split(settings: ModelSettings, name: str, *, purpose: str = "training") -> pd.DataFrame:
    """Read one split file. ``test`` requires ``purpose="final_evaluation"``."""
    if name not in SPLIT_NAMES:
        raise ValueError(f"Unknown split {name!r}")
    if name == "test" and purpose != "final_evaluation":
        raise TestDataAccessError(
            "The test split may only be loaded for the final evaluation "
            "(scripts/04_evaluate.py --test), never for training, tuning or selection"
        )
    path = settings.dataset_paths()[name]
    if not path.is_file():
        raise FileNotFoundError(f"Split file not found: {path}. Run scripts/02_build_dataset.py")
    return read_frame(path)


def validate_split_frame(
    frame: pd.DataFrame, schema: DatasetSchema, name: str, horizons: tuple[int, ...]
) -> list[str]:
    """Problems of a split frame w.r.t. the model input contract (empty list = valid)."""
    errors = list(schema.validate(frame, "split"))
    idx = frame.index
    if not isinstance(idx, pd.DatetimeIndex) or str(idx.tz) != "UTC":
        return errors + [f"{name}: index must be a UTC DatetimeIndex"]
    if not idx.is_monotonic_increasing or idx.has_duplicates:
        errors.append(f"{name}: index must be sorted and unique (never shuffled)")
    if len(frame) == 0:
        return errors + [f"{name}: empty split"]
    if SPLIT_COLUMN not in frame.columns or set(frame[SPLIT_COLUMN].unique()) != {name}:
        errors.append(f"{name}: '{SPLIT_COLUMN}' column must equal {name!r} on every row")
    origin = pd.DatetimeIndex(frame[PREDICTION_ORIGIN])
    if not (origin == idx + ONE_HOUR).all():
        errors.append(f"{name}: prediction_origin != time + 1h")
    for h in horizons:
        use, avail = use_column_name(h), target_available_column_name(h)
        for col in (use, avail, target_time_column_name(h), target_column_name(h)):
            if col not in frame.columns:
                errors.append(f"{name}: missing column {col}")
        if errors:
            continue
        used = frame[use].to_numpy(dtype=bool)
        if (used & ~frame[avail].to_numpy(dtype=bool)).any():
            errors.append(f"{name}: {use} set on rows without an available target")
        t_time = pd.DatetimeIndex(frame[target_time_column_name(h)])
        if not (t_time[used] == origin[used] + h * ONE_HOUR).all():
            errors.append(f"{name}: target_time_{h}h != prediction_origin + {h}h")
        for col in (target_column_name(h), target_return_column_name(h)):
            values = frame.loc[used, col].to_numpy(dtype="float64")
            if not np.isfinite(values).all():
                errors.append(f"{name}: non-finite {col} on usable rows")
        if not used.any():
            errors.append(f"{name}: no usable row for horizon {h}h")
    return errors


def load_validated_split(
    settings: ModelSettings, schema: DatasetSchema, name: str, *, purpose: str = "training"
) -> pd.DataFrame:
    """``load_split`` + ``validate_split_frame``; raises ``InputValidationError``."""
    frame = load_split(settings, name, purpose=purpose)
    errors = validate_split_frame(frame, schema, name, settings.horizons)
    if errors:
        raise InputValidationError(
            f"Split {name!r} failed validation: "
            + "; ".join(errors)
            + ". Rebuild with python scripts/02_build_dataset.py"
        )
    return frame


def dataset_fingerprint(schema: DatasetSchema, frames: dict[str, pd.DataFrame]) -> str:
    """Hash of schema fingerprint + split ranges / sizes (identifies the training data)."""
    parts: list[Any] = [schema.fingerprint]
    for name in sorted(frames):
        f = frames[name]
        parts.append([name, len(f), str(f.index.min()), str(f.index.max())])
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Per-horizon matrices
# ---------------------------------------------------------------------------


@dataclass
class HorizonData:
    """Rows of one split usable for one horizon, with X, y and timestamps aligned."""

    horizon: int
    split: str
    frame: pd.DataFrame  # full rows (features + targets), index = candle open time
    row_report: dict[str, Any] = field(default_factory=dict)

    @property
    def index(self) -> pd.DatetimeIndex:
        """Candle open times (``time``)."""
        return pd.DatetimeIndex(self.frame.index)

    def X(self, feature_columns: list[str]) -> pd.DataFrame:  # noqa: N802
        """Feature matrix with exactly ``feature_columns`` in that order (a copy)."""
        return self.frame[list(feature_columns)].copy()

    @property
    def current_close(self) -> pd.Series:
        """Close of the candle that just closed at the prediction origin."""
        return self.frame[PRICE_COLUMN].astype("float64")

    @property
    def actual_close(self) -> pd.Series:
        """``target_close_<h>h``."""
        return self.frame[target_column_name(self.horizon)].astype("float64")

    @property
    def actual_return(self) -> pd.Series:
        """``target_return_<h>h``."""
        return self.frame[target_return_column_name(self.horizon)].astype("float64")

    @property
    def prediction_origin(self) -> pd.DatetimeIndex:
        """Candle close times (UTC)."""
        return pd.DatetimeIndex(self.frame[PREDICTION_ORIGIN])

    @property
    def target_time(self) -> pd.DatetimeIndex:
        """Close time of the target candle (= origin + h)."""
        return pd.DatetimeIndex(self.frame[target_time_column_name(self.horizon)])

    def target(self, column: str) -> pd.Series:
        """A target column (must be one of this horizon's targets)."""
        allowed = (target_column_name(self.horizon), target_return_column_name(self.horizon))
        if column not in allowed:
            raise InputValidationError(f"{column} is not a {self.horizon}h target")
        return self.frame[column].astype("float64")

    def __len__(self) -> int:
        return len(self.frame)


def prepare_horizon_data(frame: pd.DataFrame, horizon: int, split: str) -> HorizonData:
    """Select rows with ``use_<h>h`` (count and reason for every dropped row)."""
    use = use_column_name(horizon)
    if use not in frame.columns:
        raise InputValidationError(f"{split}: missing {use}")
    mask = frame[use].to_numpy(dtype=bool)
    data = frame.loc[mask].copy()
    if data.empty:
        raise InputValidationError(f"{split}: no usable rows for horizon {horizon}h")
    report = {
        "split": split,
        "horizon_hours": horizon,
        "rows_in_split": len(frame),
        "rows_used": int(mask.sum()),
        "rows_dropped": int((~mask).sum()),
        "drop_reason": f"{use} is False: target_close_{horizon}h unavailable (a candle "
        f"t+1h..t+{horizon}h is missing: weekend, daily break, holiday or missing bar)",
        "first_origin": str(data[PREDICTION_ORIGIN].min()),
        "last_origin": str(data[PREDICTION_ORIGIN].max()),
    }
    return HorizonData(horizon=horizon, split=split, frame=data, row_report=report)


def concat_horizon_data(parts: list[HorizonData], split: str) -> HorizonData:
    """Chronological concatenation (e.g. train + validation for the final refit)."""
    if len({p.horizon for p in parts}) != 1:
        raise ValueError("Cannot concatenate different horizons")
    frame = pd.concat([p.frame for p in parts]).sort_index()
    if frame.index.has_duplicates:
        raise InputValidationError("Overlapping rows when concatenating splits")
    report = {"split": split, "parts": [p.row_report for p in parts], "rows_used": len(frame)}
    return HorizonData(horizon=parts[0].horizon, split=split, frame=frame, row_report=report)


# ---------------------------------------------------------------------------
# Prediction frames
# ---------------------------------------------------------------------------

PREDICTION_COLUMNS: tuple[str, ...] = (
    "prediction_origin",
    "target_time",
    "horizon",
    "current_close",
    "actual_close",
    "predicted_close",
    "actual_return",
    "predicted_return",
    "error",
    "absolute_error",
    "model_name",
    "objective",
    "split",
)


def make_prediction_frame(
    data: HorizonData,
    predicted_close: np.ndarray,
    predicted_return: np.ndarray,
    model_name: str,
    objective: str,
) -> pd.DataFrame:
    """Evaluation rows (labelled only). ``error = predicted_close - actual_close``."""
    predicted_close = np.asarray(predicted_close, dtype="float64")
    predicted_return = np.asarray(predicted_return, dtype="float64")
    if len(predicted_close) != len(data) or len(predicted_return) != len(data):
        raise ValueError("Prediction length does not match the evaluation rows")
    if not (np.isfinite(predicted_close).all() and np.isfinite(predicted_return).all()):
        raise ValueError(f"{model_name}: non-finite predictions")
    actual = data.actual_close.to_numpy()
    out = pd.DataFrame(
        {
            "prediction_origin": data.prediction_origin,
            "target_time": data.target_time,
            "horizon": data.horizon,
            "current_close": data.current_close.to_numpy(),
            "actual_close": actual,
            "predicted_close": predicted_close,
            "actual_return": data.actual_return.to_numpy(),
            "predicted_return": predicted_return,
            "error": predicted_close - actual,
            "absolute_error": np.abs(predicted_close - actual),
            "model_name": model_name,
            "objective": objective,
            "split": data.split,
        }
    )
    return out[list(PREDICTION_COLUMNS)]


def validate_prediction_frame(frame: pd.DataFrame) -> list[str]:
    """Problems with a prediction frame's schema and alignment."""
    errors = []
    missing = [c for c in PREDICTION_COLUMNS if c not in frame.columns]
    if missing:
        return [f"missing columns {missing}"]
    origin = pd.DatetimeIndex(frame["prediction_origin"])
    target = pd.DatetimeIndex(frame["target_time"])
    if origin.tz is None or str(origin.tz) != "UTC":
        errors.append("prediction_origin must be UTC")
    if not ((target - origin) == pd.to_timedelta(frame["horizon"], unit="h")).all():
        errors.append("target_time != prediction_origin + horizon")
    if not origin.is_monotonic_increasing or origin.has_duplicates:
        errors.append("rows must be sorted by prediction_origin and unique")
    num = frame[["actual_close", "predicted_close", "current_close"]].to_numpy(dtype="float64")
    if not np.isfinite(num).all():
        errors.append("non-finite prices (unlabelled rows do not belong in evaluation files)")
    if not np.allclose(frame["error"], frame["predicted_close"] - frame["actual_close"]):
        errors.append("error != predicted_close - actual_close")
    return errors
