"""Sequence datasets for LSTM / GRU: sliding windows of past H1 bars (no torch needed).

Alignment (same conventions as steps 02b / 03):

    time T             = open time of the last candle in the window (the one that just closed)
    prediction_origin  = T + 1h
    window             = the L consecutive *rows* (bars) ending at T: rows T-(L-1) .. T
    target             = target_return_<h>h(T) or target_close_<h>h(T) from the split file

Every bar in the window has an open time <= T, so it is fully known at the prediction
origin; the window never contains a bar after T (checked by construction and by a
look-ahead test). The window counts BARS, not hours.

Gap policy (``allowed_gap_categories``): XAUUSD H1 has a ~1h daily break every trading day,
so no gap-free run reaches 24 bars in this dataset. Windows may therefore cross only
known, scheduled closures (``daily_break``, ``weekend`` per ``quality.GapRules``); a
window crossing an *unclassified* gap (missing bars, holiday, data hole) is discarded.
Missing bars are never created or forward-filled. ``elapsed_hours_lag_1`` (a feature)
gives the real spacing to the previous bar, so the network can see each closure.
Windows are also discarded when a bar lacks a required feature (warm-up rows). Every
discarded sample is counted per reason.

Split handling: samples come from the split files (Prompt #4 boundaries, purge,
``use_<h>h``), so a sample's split is decided by its prediction origin / target exactly as
for XGBoost. The window context comes from the full feature file: a validation sample
may use train-period bars and a test sample earlier bars - all known at its origin. The
context is truncated at the last sample being built, so the test period never enters
training or validation datasets.

Scaling: ``SequencePreprocessor`` standardises features with TRAIN statistics only
(``TrainOnlyScaler`` refuses other rows); nullable features get train-mean imputation
plus an explicit ``<feature>__missing`` indicator. ``TargetScaler`` divides future returns
by their train standard deviation (no centring: an output of 0 is "no change").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.quality import GapRules
from gold_forecast.data.splits import SPLIT_COLUMN
from gold_forecast.models.inputs import (
    HorizonData,
    InputValidationError,
    prepare_horizon_data,
)

ONE_HOUR = pd.Timedelta(hours=1)
STEP_CONTIGUOUS = "contiguous"
STEP_START = "start"
MISSING_SUFFIX = "__missing"
DROP_REASONS: tuple[str, ...] = (
    "insufficient_history",
    "unclassified_gap_in_window",
    "incomplete_features_in_window",
)


# ---------------------------------------------------------------------------
# Window validity
# ---------------------------------------------------------------------------


def step_categories(index: pd.DatetimeIndex, rules: GapRules) -> np.ndarray:
    """Category of the step from row ``j-1`` to row ``j`` (row 0 = ``start``).

    ``contiguous`` (exactly 1h), ``daily_break`` / ``weekend`` (all missing bars inside a
    known closure) or ``unclassified`` (anything else, including off-grid spacing).
    """
    idx = pd.DatetimeIndex(index)
    if not idx.is_monotonic_increasing or idx.has_duplicates:
        raise InputValidationError("Context index must be sorted and unique")
    out = np.full(len(idx), STEP_CONTIGUOUS, dtype=object)
    if len(idx) == 0:
        return out
    out[0] = STEP_START
    delta = idx[1:] - idx[:-1]
    for j in np.flatnonzero(delta != ONE_HOUR) + 1:
        step = idx[j] - idx[j - 1]
        if step % ONE_HOUR != pd.Timedelta(0):
            out[j] = "unclassified"
            continue
        missing = pd.date_range(idx[j - 1] + ONE_HOUR, idx[j] - ONE_HOUR, freq="h")
        out[j] = rules.classify(missing)
    return out


def window_validity(
    steps: np.ndarray,
    complete: np.ndarray,
    sequence_length: int,
    allowed_gap_categories: tuple[str, ...],
) -> tuple[np.ndarray, np.ndarray]:
    """For every row as window end: ``(valid, reason)``.

    A window ending at row ``i`` covers rows ``i-L+1 .. i``. It is valid when there are
    ``L`` rows of history, every row is feature-complete and every step *inside* the
    window (rows ``i-L+2 .. i``) is contiguous or an allowed closure.
    """
    n, length = len(steps), int(sequence_length)
    if length < 2:
        raise ValueError("sequence_length must be >= 2")
    ok_step = np.isin(steps, (STEP_CONTIGUOUS, *allowed_gap_categories))
    bad_step = (~ok_step).astype("int64")
    bad_step[0] = 0  # the row before row 0 is not part of any window
    incomplete = (~np.asarray(complete, dtype=bool)).astype("int64")
    cum_bad = np.concatenate([[0], np.cumsum(bad_step)])
    cum_inc = np.concatenate([[0], np.cumsum(incomplete)])
    end = np.arange(n)
    start = end - length + 1
    has_history = start >= 0
    s = np.clip(start, 0, None)
    # steps strictly inside the window: rows s+1 .. end
    n_bad = cum_bad[end + 1] - cum_bad[np.minimum(s + 1, n)]
    n_inc = cum_inc[end + 1] - cum_inc[s]
    reason = np.full(n, "ok", dtype=object)
    reason[n_inc > 0] = "incomplete_features_in_window"
    reason[n_bad > 0] = "unclassified_gap_in_window"
    reason[~has_history] = "insufficient_history"
    return reason == "ok", reason


# ---------------------------------------------------------------------------
# Scaling
# ---------------------------------------------------------------------------


@dataclass
class SequencePreprocessor:
    """Train-only standardisation + explicit imputation of nullable features."""

    feature_columns: list[str]
    nullable_columns: list[str]
    mean_: dict[str, float] = field(default_factory=dict)
    scale_: dict[str, float] = field(default_factory=dict)
    fitted_on: dict[str, Any] = field(default_factory=dict)

    @property
    def input_columns(self) -> list[str]:
        """Network input columns: features, then one missing indicator per nullable one."""
        return self.feature_columns + [f"{c}{MISSING_SUFFIX}" for c in self.nullable_columns]

    @property
    def n_inputs(self) -> int:
        """Number of input columns (``input_size`` of the network)."""
        return len(self.input_columns)

    @classmethod
    def fit(
        cls,
        train_rows: pd.DataFrame,
        feature_columns: list[str],
        nullable_columns: list[str],
        model_name: str = "deep_learning",
    ) -> SequencePreprocessor:
        """Fit on train rows only (``TrainOnlyScaler`` refuses anything else)."""
        from gold_forecast.data.preprocessing import TrainOnlyScaler

        unknown = set(nullable_columns) - set(feature_columns)
        if unknown:
            raise ValueError(f"nullable columns not in the feature list: {sorted(unknown)}")
        scaler = TrainOnlyScaler(feature_columns, model_name=model_name).fit(train_rows)
        state = scaler.to_dict()
        return cls(
            feature_columns=list(feature_columns),
            nullable_columns=[c for c in feature_columns if c in set(nullable_columns)],
            mean_=state["mean"],
            scale_=state["scale"],
            fitted_on=state["fitted_on"],
        )

    def transform(self, frame: pd.DataFrame) -> np.ndarray:
        """``float32`` matrix ``[rows, n_inputs]``; the input frame is not modified.

        Required features keep NaN (such rows are excluded by ``window_validity``);
        nullable features: NaN -> 0 after scaling (= train mean), indicator = 1.
        """
        if not self.mean_:
            raise RuntimeError("SequencePreprocessor is not fitted")
        missing = [c for c in self.feature_columns if c not in frame.columns]
        if missing:
            raise InputValidationError(f"Missing feature columns {missing[:5]}")
        values = frame[self.feature_columns].to_numpy(dtype="float64")
        mean = np.array([self.mean_[c] for c in self.feature_columns])
        scale = np.array([self.scale_[c] for c in self.feature_columns])
        scaled = (values - mean) / scale
        if self.nullable_columns:
            pos = [self.feature_columns.index(c) for c in self.nullable_columns]
            sub = scaled[:, pos]
            indicator = np.isnan(sub).astype("float64")
            sub[np.isnan(sub)] = 0.0
            scaled[:, pos] = sub
            scaled = np.concatenate([scaled, indicator], axis=1)
        return scaled.astype("float32")

    def to_dict(self) -> dict[str, Any]:
        """Serialisable state (saved with every checkpoint)."""
        return {
            "type": "standard_train_only+nullable_indicator",
            "feature_columns": self.feature_columns,
            "nullable_columns": self.nullable_columns,
            "input_columns": self.input_columns,
            "mean": self.mean_,
            "scale": self.scale_,
            "fitted_on": self.fitted_on,
        }

    @classmethod
    def from_dict(cls, state: dict[str, Any]) -> SequencePreprocessor:
        """Rebuild from ``to_dict``."""
        out = cls(
            feature_columns=list(state["feature_columns"]),
            nullable_columns=list(state["nullable_columns"]),
            mean_={k: float(v) for k, v in state["mean"].items()},
            scale_={k: float(v) for k, v in state["scale"].items()},
            fitted_on=dict(state.get("fitted_on", {})),
        )
        if out.input_columns != list(state.get("input_columns", out.input_columns)):
            raise ValueError("Preprocessor state is inconsistent (input columns)")
        if not all(np.isfinite(v) and v > 0 for v in out.scale_.values()):
            raise ValueError("Invalid scale values in preprocessor state")
        return out


@dataclass(frozen=True)
class TargetScaler:
    """``z = (y - center) / scale``, statistics from train targets only."""

    target_type: str
    column: str
    center: float
    scale: float

    @classmethod
    def fit(cls, train_targets: pd.Series, target_type: str, column: str) -> TargetScaler:
        """Return: centre 0, scale = train std. Direct close: train mean / std."""
        values = np.asarray(train_targets, dtype="float64")
        if values.size == 0 or not np.isfinite(values).all():
            raise ValueError("Train targets must be finite and non-empty")
        center = 0.0 if target_type == "future_return" else float(values.mean())
        scale = float(values.std())
        if not np.isfinite(scale) or scale <= 0:
            raise ValueError("Train target has zero variance")
        return cls(target_type, column, center, scale)

    def transform(self, y: np.ndarray) -> np.ndarray:
        """Target units -> scaled."""
        return ((np.asarray(y, dtype="float64") - self.center) / self.scale).astype("float32")

    def inverse(self, z: np.ndarray) -> np.ndarray:
        """Scaled -> target units (float64)."""
        return np.asarray(z, dtype="float64") * self.scale + self.center

    def to_dict(self) -> dict[str, Any]:
        """Serialisable state."""
        return {
            "target_type": self.target_type,
            "column": self.column,
            "center": self.center,
            "scale": self.scale,
        }

    @classmethod
    def from_dict(cls, state: dict[str, Any]) -> TargetScaler:
        """Rebuild from ``to_dict``."""
        return cls(
            state["target_type"], state["column"], float(state["center"]), float(state["scale"])
        )


# ---------------------------------------------------------------------------
# Context and samples
# ---------------------------------------------------------------------------


@dataclass
class SequenceContext:
    """All bars available as window context, with their validity per sequence length."""

    frame: pd.DataFrame
    steps: np.ndarray
    complete: np.ndarray
    allowed_gap_categories: tuple[str, ...]
    _validity: dict[int, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        frame: pd.DataFrame,
        feature_columns: list[str],
        nullable_columns: list[str],
        rules: GapRules,
        allowed_gap_categories: tuple[str, ...],
    ) -> SequenceContext:
        """Context from the feature file (or the inference-ready file)."""
        idx = frame.index
        if not isinstance(idx, pd.DatetimeIndex) or str(idx.tz) != "UTC":
            raise InputValidationError("Context frame must have a UTC DatetimeIndex")
        required = [c for c in feature_columns if c not in set(nullable_columns)]
        missing = [c for c in feature_columns if c not in frame.columns]
        if missing:
            raise InputValidationError(f"Context lacks feature columns {missing[:5]}")
        values = frame[required].to_numpy(dtype="float64")
        complete = np.isfinite(values).all(axis=1)
        return cls(
            frame=frame,
            steps=step_categories(idx, rules),
            complete=complete,
            allowed_gap_categories=tuple(allowed_gap_categories),
        )

    @property
    def index(self) -> pd.DatetimeIndex:
        """Bar open times."""
        return pd.DatetimeIndex(self.frame.index)

    def validity(self, sequence_length: int) -> tuple[np.ndarray, np.ndarray]:
        """Cached ``window_validity`` for one sequence length."""
        if sequence_length not in self._validity:
            self._validity[sequence_length] = window_validity(
                self.steps, self.complete, sequence_length, self.allowed_gap_categories
            )
        return self._validity[sequence_length]

    def truncated(self, last_time: pd.Timestamp) -> SequenceContext:
        """Context restricted to bars opening at or before ``last_time``."""
        keep = self.index <= last_time
        return SequenceContext(
            frame=self.frame.loc[keep],
            steps=self.steps[keep],
            complete=self.complete[keep],
            allowed_gap_categories=self.allowed_gap_categories,
        )

    def window_times(self, end_position: int, sequence_length: int) -> pd.DatetimeIndex:
        """Open times of the bars of one window."""
        return self.index[end_position - sequence_length + 1 : end_position + 1]


def check_context_consistency(
    context: SequenceContext, split_frame: pd.DataFrame, feature_columns: list[str]
) -> None:
    """Split rows must exist in the context with identical feature values."""
    pos = context.index.get_indexer(split_frame.index)
    if (pos < 0).any():
        raise InputValidationError(
            f"{int((pos < 0).sum())} split rows are missing from the feature file; "
            "rebuild with python scripts/02_build_dataset.py"
        )
    a = context.frame[feature_columns].to_numpy(dtype="float64")[pos]
    b = split_frame[feature_columns].to_numpy(dtype="float64")
    if not np.allclose(a, b, rtol=0, atol=1e-9, equal_nan=True):
        raise InputValidationError("Feature values differ between split and feature files")


@dataclass
class SequenceSamples:
    """Samples of one (split, horizon, sequence length): rows + window end positions."""

    data: HorizonData
    positions: np.ndarray
    sequence_length: int
    report: dict[str, Any]

    def __len__(self) -> int:
        return len(self.positions)


def select_samples(
    split_frame: pd.DataFrame,
    horizon: int,
    split: str,
    context: SequenceContext,
    sequence_length: int,
) -> SequenceSamples:
    """Rows with ``use_<h>h`` whose window is valid (dropped rows counted per reason)."""
    labelled = prepare_horizon_data(split_frame, horizon, split)
    pos = context.index.get_indexer(labelled.index)
    if (pos < 0).any():
        raise InputValidationError(f"{split}: sample rows missing from the context")
    valid, reason = context.validity(sequence_length)
    keep = valid[pos]
    if not keep.any():
        raise InputValidationError(
            f"{split} {horizon}h: no valid window of {sequence_length} bars "
            f"(reasons: {pd.Series(reason[pos]).value_counts().to_dict()})"
        )
    frame = labelled.frame.loc[keep]
    kept_pos = pos[keep]
    spans = (context.index[kept_pos] - context.index[kept_pos - sequence_length + 1]) / ONE_HOUR + 1
    dropped = pd.Series(reason[pos][~keep]).value_counts().to_dict()
    report = {
        "split": split,
        "horizon_hours": horizon,
        "sequence_length": sequence_length,
        "labelled_rows": len(labelled),
        "samples": int(keep.sum()),
        "dropped": int((~keep).sum()),
        "dropped_by_reason": {r: int(dropped.get(r, 0)) for r in DROP_REASONS},
        "label_report": labelled.row_report,
        "window_span_hours": {
            "min": float(spans.min()),
            "median": float(np.median(spans)),
            "max": float(spans.max()),
        },
        "first_origin": str(frame["prediction_origin"].min()),
        "last_origin": str(frame["prediction_origin"].max()),
    }
    data = HorizonData(horizon, split, frame, row_report=labelled.row_report)
    return SequenceSamples(data, kept_pos, sequence_length, report)


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------


class GoldSequenceDataset:
    """Map-style dataset of ``(window, target)`` pairs (a ``torch`` Dataset by protocol).

    ``matrix`` is the scaled context ``[rows, n_inputs]``; item ``i`` is
    ``matrix[positions[i]-L+1 : positions[i]+1]`` - shape ``[L, n_inputs]`` - and its
    scaled target. Indexing with an array of indices returns a whole batch
    ``[B, L, n_inputs]`` (used with a ``BatchSampler`` and ``batch_size=None``).
    """

    def __init__(
        self,
        matrix: np.ndarray,
        positions: np.ndarray,
        sequence_length: int,
        targets: np.ndarray | None = None,
    ) -> None:
        self.matrix = np.ascontiguousarray(matrix, dtype="float32")
        self.positions = np.asarray(positions, dtype="int64")
        self.sequence_length = int(sequence_length)
        if (self.positions < self.sequence_length - 1).any():
            raise ValueError("A window would start before the first context row")
        if (self.positions >= len(self.matrix)).any():
            raise ValueError("A window end lies outside the context")
        self.targets = None if targets is None else np.asarray(targets, dtype="float32")
        if self.targets is not None and len(self.targets) != len(self.positions):
            raise ValueError("targets and positions differ in length")
        self._offsets = np.arange(-self.sequence_length + 1, 1, dtype="int64")
        # rows covered by at least one window (difference array; no window materialised)
        cover = np.zeros(len(self.matrix) + 1, dtype="int64")
        np.add.at(cover, self.positions - self.sequence_length + 1, 1)
        np.add.at(cover, self.positions + 1, -1)
        covered = np.cumsum(cover[:-1]) > 0
        if not np.isfinite(self.matrix[covered]).all():
            raise InputValidationError("Non-finite values inside input windows")

    def __len__(self) -> int:
        return len(self.positions)

    @property
    def n_inputs(self) -> int:
        """Features per time step."""
        return int(self.matrix.shape[1])

    def inputs(self, idx: Any) -> np.ndarray:
        """Windows for one index (``[L, F]``) or an index array (``[B, L, F]``)."""
        pos = self.positions[idx]
        return self.matrix[np.asarray(pos)[..., None] + self._offsets]

    def __getitem__(self, idx: Any) -> tuple[np.ndarray, np.ndarray]:
        if self.targets is None:
            raise RuntimeError("Dataset has no targets (inference); use .inputs()")
        return self.inputs(idx), self.targets[idx]


def build_dataset(
    samples: SequenceSamples,
    matrix: np.ndarray,
    target_scaler: TargetScaler | None,
) -> GoldSequenceDataset:
    """Dataset of one sample set (targets scaled when a scaler is given)."""
    targets = None
    if target_scaler is not None:
        targets = target_scaler.transform(samples.data.target(target_scaler.column).to_numpy())
    return GoldSequenceDataset(matrix, samples.positions, samples.sequence_length, targets)


def ensure_train_rows(frame: pd.DataFrame, context: str) -> None:
    """Refuse anything but train rows (scaler fitting)."""
    if SPLIT_COLUMN not in frame.columns or set(frame[SPLIT_COLUMN].unique()) != {"train"}:
        raise InputValidationError(f"{context}: only train rows are allowed here")
