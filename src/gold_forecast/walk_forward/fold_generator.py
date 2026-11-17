"""Expanding-window fold schedule with purge boundaries (pure pandas, no data access).

Every boundary is a UTC timestamp on the ``prediction_origin`` axis (candle close time),
the axis used by the Prompt #4 split::

    train_start                  iv_start             test_start            test_end
        |---- GRU train ----|purge|---- internal val ----|purge| ---- fold test ---- |
        |---------------- XGBoost history (train + internal val) -------|purge|

- **fold test**: samples with ``test_start <= prediction_origin < test_end`` (2 calendar
  months by default, ``test_end`` exclusive).
- **history** (XGBoost fit, like ``final_fit: train_validation`` of Prompt #5): samples with
  ``train_start <= prediction_origin < test_start - purge``.
- **internal validation** (GRU early stopping): ``iv_start <= prediction_origin <
  test_start - purge`` with ``iv_start = test_start - internal_validation_months``.
- **GRU train**: ``train_start <= prediction_origin < iv_start - purge``.

``purge >= max(horizon)``, so for every kept training sample
``target_time = prediction_origin + h < boundary``: no training label is observed inside
the internal validation or the fold test window (checked again on the data by
``data_preparation.assert_labels_before``). The window is *expanding*: ``train_start`` is
the same for every fold and the history end moves forward with the test window, so labels
of an earlier fold test become training data of later folds once they are observed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from gold_forecast.walk_forward.config import WalkForwardSettings, to_utc


@dataclass(frozen=True)
class FoldSpec:
    """Boundaries of one walk-forward fold (all UTC, on the prediction-origin axis)."""

    index: int
    train_start: pd.Timestamp
    internal_validation_start: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    purge: pd.Timedelta

    @property
    def fold_id(self) -> str:
        """``fold_01`` ..."""
        return f"fold_{self.index:02d}"

    @property
    def history_end(self) -> pd.Timestamp:
        """Exclusive upper bound of training origins before the fold test (XGBoost)."""
        return self.test_start - self.purge

    @property
    def gru_train_end(self) -> pd.Timestamp:
        """Exclusive upper bound of GRU training origins (purged before internal val)."""
        return self.internal_validation_start - self.purge

    @property
    def internal_validation_end(self) -> pd.Timestamp:
        """Exclusive upper bound of internal validation origins (= history end)."""
        return self.history_end

    @property
    def label(self) -> str:
        """``2022 Jan-Feb``."""
        last = self.test_end - pd.Timedelta(days=1)
        if last.year == self.test_start.year:
            return f"{self.test_start:%Y %b}-{last:%b}"
        return f"{self.test_start:%Y %b}-{last:%Y %b}"

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready description (used in the manifest and the dry-run)."""
        return {
            "fold_id": self.fold_id,
            "label": self.label,
            "train_start": self.train_start.isoformat(),
            "gru_train_end_exclusive": self.gru_train_end.isoformat(),
            "internal_validation_start": self.internal_validation_start.isoformat(),
            "internal_validation_end_exclusive": self.internal_validation_end.isoformat(),
            "history_end_exclusive": self.history_end.isoformat(),
            "test_start": self.test_start.isoformat(),
            "test_end_exclusive": self.test_end.isoformat(),
            "purge_hours": self.purge / pd.Timedelta(hours=1),
        }


def month_start(value: str) -> pd.Timestamp:
    """``"2022-01"`` -> 2022-01-01 00:00 UTC (refuses anything but a month)."""
    ts = to_utc(f"{value}-01" if len(str(value)) == 7 else value)
    if ts != ts.normalize() or ts.day != 1:
        raise ValueError(f"Fold start {value!r} must be the first day of a month")
    return ts


def generate_folds(settings: WalkForwardSettings) -> list[FoldSpec]:
    """Folds in the configured order (validated with ``validate_folds``)."""
    purge = pd.Timedelta(hours=settings.purge_hours)
    folds = []
    for i, start in enumerate(settings.test_start_months, start=1):
        test_start = month_start(start)
        folds.append(
            FoldSpec(
                index=i,
                train_start=settings.train_start,
                internal_validation_start=test_start
                - pd.DateOffset(months=settings.internal_validation_months),
                test_start=test_start,
                test_end=test_start + pd.DateOffset(months=settings.fold_test_months),
                purge=purge,
            )
        )
    errors = validate_folds(folds, settings.evaluation_start, settings.evaluation_end)
    if errors:
        raise ValueError("Invalid fold schedule: " + "; ".join(errors))
    return folds


def validate_folds(
    folds: list[FoldSpec], evaluation_start: pd.Timestamp, evaluation_end: pd.Timestamp
) -> list[str]:
    """Schedule problems (empty list = valid). Nothing is re-ordered or replaced."""
    errors: list[str] = []
    if not folds:
        return ["no folds"]
    for f in folds:
        if f.purge <= pd.Timedelta(0):
            errors.append(f"{f.fold_id}: purge must be positive")
        if not f.train_start < f.gru_train_end:
            errors.append(f"{f.fold_id}: no GRU training period before internal validation")
        if not f.internal_validation_start < f.internal_validation_end:
            errors.append(f"{f.fold_id}: empty internal validation window")
        if not f.test_start < f.test_end:
            errors.append(f"{f.fold_id}: empty test window")
        if f.test_start < evaluation_start:
            errors.append(f"{f.fold_id}: test starts before evaluation_start")
        if f.test_end > evaluation_end:
            errors.append(f"{f.fold_id}: test window reaches evaluation_end (exclusive)")
        if f.history_end >= f.test_start:
            errors.append(f"{f.fold_id}: history overlaps the test window")
    for prev, cur in zip(folds, folds[1:], strict=False):
        if cur.test_start < prev.test_end:
            errors.append(f"{cur.fold_id}: test window overlaps or precedes {prev.fold_id}")
        if cur.train_start != prev.train_start:
            errors.append(f"{cur.fold_id}: expanding window must keep the same train_start")
        if cur.history_end <= prev.history_end:
            errors.append(f"{cur.fold_id}: history does not expand")
    return errors


def schedule_table(folds: list[FoldSpec]) -> pd.DataFrame:
    """One row per fold (dry-run and report)."""
    return pd.DataFrame([f.to_dict() for f in folds])
