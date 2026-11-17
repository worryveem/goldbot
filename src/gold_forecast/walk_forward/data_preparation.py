"""Walk-forward data: load the processed dataset read-only and cut it per fold.

Sources (step 02b, never modified here):

- ``data/processed/<stem>_supervised.parquet``: every labelled, feature-complete sample
  (features + ``target_*`` columns), **without** the Prompt #4 split labels - the
  walk-forward folds define their own roles;
- ``data/processed/<stem>_features.parquet``: every bar, used as the window context of
  the sequence models (bars before a sample's origin only, see ``SequenceContext``);
- ``data/processed/<stem>_feature_schema.json``: feature lists (fingerprint verified).

Per fold, ``build_fold_frames`` returns copies with a role-specific ``split`` label
(``train`` / ``validation`` / ``test``) and ``use_<h>h = target_available_<h>h``, so the
existing helpers (``prepare_horizon_data``, ``TrainOnlyScaler``, ``select_samples``) work
unchanged. Roles are decided by ``prediction_origin`` and the fold boundaries
(``fold_generator``); ``assert_labels_before`` re-checks on the data that no training
label (``target_time_<h>h``) reaches the next window. Missing targets are never created:
a sample whose target is unavailable (weekend, break, missing bar) is simply unused.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.splits import SPLIT_COLUMN, use_column_name
from gold_forecast.data.targets import (
    PREDICTION_ORIGIN,
    target_available_column_name,
    target_column_name,
    target_return_column_name,
    target_time_column_name,
)
from gold_forecast.walk_forward.fold_generator import FoldSpec

ONE_HOUR = pd.Timedelta(hours=1)


class LeakageError(RuntimeError):
    """Raised when a training label would be observed inside a later window."""


def file_sha256(path: Path) -> str:
    """SHA-256 of a file (streamed)."""
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def frame_hash(frame: pd.DataFrame) -> int:
    """Content hash of a frame (used to prove that inputs are not modified)."""
    return int(pd.util.hash_pandas_object(frame, index=True).sum())


@dataclass
class WalkForwardData:
    """Read-only inputs shared by every fold."""

    supervised: pd.DataFrame
    context: pd.DataFrame
    feature_sets: dict[str, list[str]]
    nullable_features: list[str]
    horizons: tuple[int, ...]
    dataset_version: str
    sources: dict[str, Any] = field(default_factory=dict)
    schema_fingerprint: str | None = None

    def __post_init__(self) -> None:
        errors = validate_supervised(self.supervised, self.horizons)
        if errors:
            raise ValueError("Supervised dataset failed validation: " + "; ".join(errors))
        for name, cols in self.feature_sets.items():
            leaked = [c for c in cols if c.startswith(("target_", "use_")) or c == SPLIT_COLUMN]
            if leaked:
                raise ValueError(f"Feature set {name!r} contains target/metadata columns {leaked}")
            missing = [c for c in cols if c not in self.supervised.columns]
            if missing:
                raise ValueError(f"Feature set {name!r}: columns missing {missing[:5]}")
        self._hashes = (frame_hash(self.supervised), frame_hash(self.context))

    def assert_unchanged(self) -> None:
        """Raise if a fold modified the shared input frames in place."""
        if (frame_hash(self.supervised), frame_hash(self.context)) != self._hashes:
            raise RuntimeError("Walk-forward input frames were modified in place")

    @property
    def first_origin(self) -> pd.Timestamp:
        """Earliest prediction origin of a labelled sample."""
        return pd.Timestamp(self.supervised[PREDICTION_ORIGIN].min())

    @property
    def last_origin(self) -> pd.Timestamp:
        """Latest prediction origin of a labelled sample."""
        return pd.Timestamp(self.supervised[PREDICTION_ORIGIN].max())


def validate_supervised(frame: pd.DataFrame, horizons: tuple[int, ...]) -> list[str]:
    """Index / alignment / target checks (empty list = valid)."""
    errors: list[str] = []
    idx = frame.index
    if not isinstance(idx, pd.DatetimeIndex) or str(idx.tz) != "UTC":
        return ["index must be a UTC DatetimeIndex"]
    if not idx.is_monotonic_increasing or idx.has_duplicates:
        errors.append("index must be sorted and unique")
    if PREDICTION_ORIGIN not in frame.columns:
        return errors + [f"missing {PREDICTION_ORIGIN}"]
    origin = pd.DatetimeIndex(frame[PREDICTION_ORIGIN])
    if not (origin == idx + ONE_HOUR).all():
        errors.append("prediction_origin != time + 1h")
    if "close" not in frame.columns or not np.isfinite(frame["close"].to_numpy(float)).all():
        errors.append("close must be present and finite")
    for h in horizons:
        cols = [
            target_available_column_name(h),
            target_time_column_name(h),
            target_column_name(h),
            target_return_column_name(h),
        ]
        missing = [c for c in cols if c not in frame.columns]
        if missing:
            errors.append(f"missing {missing}")
            continue
        avail = frame[cols[0]].to_numpy(dtype=bool)
        t_time = pd.DatetimeIndex(frame[cols[1]])
        if not (t_time[avail] == origin[avail] + h * ONE_HOUR).all():
            errors.append(f"target_time_{h}h != prediction_origin + {h}h")
        for c in cols[2:]:
            if not np.isfinite(frame.loc[avail, c].to_numpy(dtype="float64")).all():
                errors.append(f"non-finite {c} where available")
    return errors


def load_walk_forward_data(model_settings: Any, horizons: tuple[int, ...]) -> WalkForwardData:
    """Read schema, supervised and feature files (read-only) and check their consistency."""
    from gold_forecast.data.dataset import read_frame
    from gold_forecast.models.inputs import load_schema

    schema = load_schema(model_settings)
    paths = model_settings.dataset_paths()
    for key in ("supervised", "features", "schema"):
        if not paths[key].is_file():
            raise FileNotFoundError(f"{paths[key]} not found; run scripts/02_build_dataset.py")
    supervised = read_frame(paths["supervised"])
    context = read_frame(paths["features"])
    for kind, frame in (("supervised", supervised), ("features", context)):
        errors = schema.validate(frame, kind)
        if errors:
            raise ValueError(f"{kind} file failed schema validation: " + "; ".join(errors))
    check_context_matches(supervised, context, schema.feature_columns)
    from gold_forecast.models.registry import relative_to_root

    sources = {
        key: {"path": relative_to_root(paths[key]), "sha256": file_sha256(paths[key])}
        for key in ("supervised", "features", "schema")
    }
    version_payload = json.dumps(
        [schema.fingerprint, sources["supervised"]["sha256"], sources["features"]["sha256"]]
    )
    required = set(schema.required_features)
    return WalkForwardData(
        supervised=supervised,
        context=context,
        feature_sets={k: list(v) for k, v in schema.feature_sets.items()},
        nullable_features=[c for c in schema.feature_columns if c not in required],
        horizons=tuple(horizons),
        dataset_version=hashlib.sha256(version_payload.encode()).hexdigest()[:16],
        sources=sources,
        schema_fingerprint=schema.fingerprint,
    )


def check_context_matches(
    supervised: pd.DataFrame, context: pd.DataFrame, feature_columns: list[str]
) -> None:
    """Every supervised row must exist in the context file with identical features."""
    pos = context.index.get_indexer(supervised.index)
    if (pos < 0).any():
        raise ValueError(f"{int((pos < 0).sum())} supervised rows are missing from the features")
    a = context[feature_columns].to_numpy(dtype="float64")[pos]
    b = supervised[feature_columns].to_numpy(dtype="float64")
    if not np.allclose(a, b, rtol=0, atol=1e-9, equal_nan=True):
        raise ValueError("Feature values differ between the supervised and feature files")


# ---------------------------------------------------------------------------
# Per-fold frames
# ---------------------------------------------------------------------------


@dataclass
class FoldFrames:
    """Role-labelled copies of the samples of one fold."""

    fold: FoldSpec
    history: pd.DataFrame  # XGBoost fit (train + internal validation), label "train"
    train: pd.DataFrame  # GRU fit, label "train"
    internal_validation: pd.DataFrame  # GRU early stopping, label "validation"
    test: pd.DataFrame  # fold test, label "test"
    report: dict[str, Any] = field(default_factory=dict)


def _role_frame(frame: pd.DataFrame, mask: np.ndarray, label: str, horizons: tuple[int, ...]):
    out = frame.loc[mask].copy()
    out[SPLIT_COLUMN] = label
    for h in horizons:
        out[use_column_name(h)] = out[target_available_column_name(h)].astype(bool)
    return out


def assert_labels_before(
    frame: pd.DataFrame, boundary: pd.Timestamp, horizons: tuple[int, ...], context: str
) -> None:
    """Raise ``LeakageError`` if a usable label is observed at or after ``boundary``."""
    for h in horizons:
        used = frame[use_column_name(h)].to_numpy(dtype=bool)
        if not used.any():
            continue
        last = pd.DatetimeIndex(frame[target_time_column_name(h)])[used].max()
        if last >= boundary:
            raise LeakageError(
                f"{context}: a {h}h training label is observed at {last} >= boundary {boundary}"
            )


def build_fold_frames(
    supervised: pd.DataFrame, fold: FoldSpec, horizons: tuple[int, ...]
) -> FoldFrames:
    """Cut the samples of one fold by prediction origin (see ``fold_generator``)."""
    origin = pd.DatetimeIndex(supervised[PREDICTION_ORIGIN])
    started = np.asarray(origin >= fold.train_start)
    history_mask = started & np.asarray(origin < fold.history_end)
    train_mask = started & np.asarray(origin < fold.gru_train_end)
    iv_mask = np.asarray(
        (origin >= fold.internal_validation_start) & (origin < fold.internal_validation_end)
    )
    test_mask = np.asarray((origin >= fold.test_start) & (origin < fold.test_end))
    purged_test = np.asarray((origin >= fold.history_end) & (origin < fold.test_start))
    purged_iv = np.asarray(
        (origin >= fold.gru_train_end) & (origin < fold.internal_validation_start)
    )
    frames = FoldFrames(
        fold=fold,
        history=_role_frame(supervised, history_mask, "train", horizons),
        train=_role_frame(supervised, train_mask, "train", horizons),
        internal_validation=_role_frame(supervised, iv_mask, "validation", horizons),
        test=_role_frame(supervised, test_mask, "test", horizons),
    )
    assert_labels_before(frames.history, fold.test_start, horizons, f"{fold.fold_id} history")
    assert_labels_before(
        frames.train, fold.internal_validation_start, horizons, f"{fold.fold_id} GRU train"
    )
    assert_labels_before(
        frames.internal_validation, fold.test_start, horizons, f"{fold.fold_id} internal val"
    )
    if (test_mask & history_mask).any() or (iv_mask & train_mask).any():
        raise LeakageError(f"{fold.fold_id}: overlapping roles")
    report: dict[str, Any] = {
        "fold_id": fold.fold_id,
        "purged_before_test": int(purged_test.sum()),
        "purged_before_internal_validation": int(purged_iv.sum()),
    }
    for role in ("history", "train", "internal_validation", "test"):
        f = getattr(frames, role)
        info: dict[str, Any] = {"rows": len(f)}
        if len(f):
            info["first_origin"] = str(f[PREDICTION_ORIGIN].min())
            info["last_origin"] = str(f[PREDICTION_ORIGIN].max())
        for h in horizons:
            used = f[use_column_name(h)].to_numpy(dtype=bool)
            info[f"labelled_{h}h"] = int(used.sum())
            if used.any():
                info[f"last_target_time_{h}h"] = str(
                    pd.DatetimeIndex(f[target_time_column_name(h)])[used].max()
                )
        report[role] = info
    frames.report = report
    return frames


def fold_availability(
    data: WalkForwardData, folds: list[FoldSpec], min_test_samples: int
) -> list[dict[str, Any]]:
    """Per fold: is the test window covered by the data and labelled enough, per horizon."""
    origin = pd.DatetimeIndex(data.supervised[PREDICTION_ORIGIN])
    rows = []
    for fold in folds:
        in_test = np.asarray((origin >= fold.test_start) & (origin < fold.test_end))
        in_hist = np.asarray((origin >= fold.train_start) & (origin < fold.history_end))
        entry: dict[str, Any] = {
            "fold_id": fold.fold_id,
            "label": fold.label,
            "covered": bool(data.last_origin >= fold.test_end)
            and bool(data.first_origin < fold.gru_train_end),
            "history_rows": int(in_hist.sum()),
            "horizons": {},
        }
        for h in data.horizons:
            avail = data.supervised[target_available_column_name(h)].to_numpy(dtype=bool)
            n = int((in_test & avail).sum())
            entry["horizons"][str(h)] = {
                "test_labelled": n,
                "available": bool(entry["covered"] and n >= min_test_samples),
            }
        rows.append(entry)
    return rows
