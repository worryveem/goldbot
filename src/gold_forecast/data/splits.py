"""Chronological train / validation / test split with purging at the boundaries.

Rules (no shuffling, ever):

1. Only *labelled* samples take part: feature-complete rows with at least one available
   target. They are ordered by ``prediction_origin`` (candle close time).
2. Two boundaries are placed on that timeline at the target ratios (default 70 / 15 / 15
   of labelled samples): ``B1`` = start of validation, ``B2`` = start of test.
   Period of a sample = train if origin < B1, validation if B1 <= origin < B2, else test.
3. **Purge**: a train sample whose origin lies within ``purge_gap_hours`` before B1 (or a
   validation sample within ``purge_gap_hours`` before B2) is dropped from every split,
   because its forecast horizon would reach into the next period. With
   ``purge_gap_hours >= max(horizon)`` every kept label satisfies
   ``target_time < next boundary``: no training target is observed inside validation,
   no validation target inside test.
4. One sample appears in at most one split. Each split row keeps per-horizon flags
   ``use_<h>h`` (= target available): a 1h model uses rows with ``use_1h``, a 4h model
   rows with ``use_4h``, so a valid 1h sample is not lost because its 4h target is missing.

Features of validation / test rows legitimately use price history from earlier periods
(it existed at their prediction origin); features are causal, see ``build_features``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.targets import (
    PREDICTION_ORIGIN,
    target_available_column_name,
    target_time_column_name,
)

SPLIT_NAMES: tuple[str, ...] = ("train", "validation", "test")
SPLIT_COLUMN = "split"


def use_column_name(horizon_hours: int) -> str:
    """``use_<h>h``: the row may be used for the ``h``-hour model in its split."""
    return f"use_{horizon_hours}h"


@dataclass(frozen=True)
class SplitSettings:
    """Split parameters (``split`` in ``base.yaml`` + horizons from ``target``)."""

    train_ratio: float = 0.70
    validation_ratio: float = 0.15
    test_ratio: float = 0.15
    purge_gap_hours: int = 4
    horizons_hours: tuple[int, ...] = (1, 4)

    def __post_init__(self) -> None:
        ratios = (self.train_ratio, self.validation_ratio, self.test_ratio)
        if any(r <= 0 for r in ratios) or not np.isclose(sum(ratios), 1.0):
            raise ValueError(f"Split ratios must be positive and sum to 1, got {ratios}")
        if self.purge_gap_hours < max(self.horizons_hours):
            raise ValueError(
                f"purge_gap_hours ({self.purge_gap_hours}) must be >= the longest horizon "
                f"({max(self.horizons_hours)} h)"
            )

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> SplitSettings:
        """Build from ``base.yaml``; refuses any method other than ``chronological``."""
        split = config["split"]
        if split.get("method", "chronological") != "chronological":
            raise ValueError("Only chronological splitting is allowed for time series")
        if split.get("shuffle", False):
            raise ValueError("shuffle must be false for time series")
        return cls(
            train_ratio=float(split["train_ratio"]),
            validation_ratio=float(split["validation_ratio"]),
            test_ratio=float(split["test_ratio"]),
            purge_gap_hours=int(split["purge_gap_hours"]),
            horizons_hours=tuple(int(h) for h in config["target"]["horizons_hours"]),
        )


@dataclass(frozen=True)
class SplitBoundaries:
    """``validation_start`` (B1) and ``test_start`` (B2) on the prediction-origin timeline."""

    validation_start: pd.Timestamp
    test_start: pd.Timestamp


@dataclass
class SplitResult:
    """The three splits plus what happened at the boundaries."""

    train: pd.DataFrame
    validation: pd.DataFrame
    test: pd.DataFrame
    boundaries: SplitBoundaries
    assignment: pd.Series  # per labelled row: train / validation / test / purged
    checks: list[dict[str, Any]] = field(default_factory=list)

    def frames(self) -> dict[str, pd.DataFrame]:
        """``{"train": ..., "validation": ..., "test": ...}``."""
        return {"train": self.train, "validation": self.validation, "test": self.test}

    @property
    def passed(self) -> bool:
        """True when every leakage check passed."""
        return all(c["passed"] for c in self.checks)


def labelled_mask(frame: pd.DataFrame, horizons: Sequence[int]) -> pd.Series:
    """Feature-complete rows with at least one available target."""
    any_target = np.zeros(len(frame), dtype=bool)
    for h in horizons:
        any_target |= frame[target_available_column_name(h)].to_numpy(dtype=bool)
    complete = frame["feature_complete"].to_numpy(dtype=bool)
    return pd.Series(complete & any_target, index=frame.index)


def compute_boundaries(origins: pd.Series, settings: SplitSettings) -> SplitBoundaries:
    """Place B1 / B2 at the target ratios of the sorted labelled origins."""
    o = pd.DatetimeIndex(origins.sort_values())
    n = len(o)
    if n < 10:
        raise ValueError(f"Not enough labelled samples to split ({n})")
    i1 = int(round(n * settings.train_ratio))
    i2 = int(round(n * (settings.train_ratio + settings.validation_ratio)))
    if not 0 < i1 < i2 < n:
        raise ValueError("Split ratios leave an empty split")
    return SplitBoundaries(validation_start=o[i1], test_start=o[i2])


def assign_splits(
    frame: pd.DataFrame, boundaries: SplitBoundaries, settings: SplitSettings
) -> pd.Series:
    """Split label for every row: train / validation / test / purged / unlabelled."""
    origin = pd.DatetimeIndex(frame[PREDICTION_ORIGIN])
    gap = pd.Timedelta(hours=settings.purge_gap_hours)
    b1, b2 = boundaries.validation_start, boundaries.test_start
    period = np.where(origin < b1, "train", np.where(origin < b2, "validation", "test"))
    purged = ((period == "train") & (origin >= b1 - gap)) | (
        (period == "validation") & (origin >= b2 - gap)
    )
    label = np.where(purged, "purged", period).astype(object)
    label[~labelled_mask(frame, settings.horizons_hours).to_numpy()] = "unlabelled"
    return pd.Series(label, index=frame.index, name=SPLIT_COLUMN)


def split_dataset(supervised: pd.DataFrame, settings: SplitSettings) -> SplitResult:
    """Chronologically split a supervised frame (see module docstring)."""
    if not supervised.index.is_monotonic_increasing:
        raise ValueError("Supervised frame must be sorted by time (never shuffled)")
    labelled = labelled_mask(supervised, settings.horizons_hours)
    boundaries = compute_boundaries(supervised.loc[labelled, PREDICTION_ORIGIN], settings)
    assignment = assign_splits(supervised, boundaries, settings)
    parts = {}
    for name in SPLIT_NAMES:
        part = supervised[assignment.to_numpy() == name].copy()
        part[SPLIT_COLUMN] = name
        for h in settings.horizons_hours:
            part[use_column_name(h)] = part[target_available_column_name(h)].astype(bool)
        parts[name] = part
    result = SplitResult(
        parts["train"], parts["validation"], parts["test"], boundaries, assignment[labelled]
    )
    result.checks = leakage_checks(result, settings)
    return result


def leakage_checks(result: SplitResult, settings: SplitSettings) -> list[dict[str, Any]]:
    """Run the split-level leakage checks; every entry records what was actually tested."""
    checks: list[dict[str, Any]] = []
    frames = result.frames()

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    origins = {k: pd.DatetimeIndex(v[PREDICTION_ORIGIN]) for k, v in frames.items()}
    ordered = all(len(o) for o in origins.values()) and (
        origins["train"].max() < origins["validation"].min()
        and origins["validation"].max() < origins["test"].min()
    )
    add("chronological_order", ordered, "max(origin) of each split < min(origin) of the next split")

    overlap = (
        frames["train"].index.intersection(frames["validation"].index).size
        + frames["validation"].index.intersection(frames["test"].index).size
        + frames["train"].index.intersection(frames["test"].index).size
    )
    add("no_shared_rows", overlap == 0, f"{overlap} timestamp(s) present in more than one split")

    for name, nxt in (("train", "validation"), ("validation", "test")):
        limit = origins[nxt].min()
        worst = None
        for h in settings.horizons_hours:
            used = frames[name][frames[name][use_column_name(h)]]
            if len(used):
                t_max = pd.DatetimeIndex(used[target_time_column_name(h)]).max()
                worst = t_max if worst is None or t_max > worst else worst
        ok = worst is None or worst < limit
        add(
            f"{name}_targets_before_{nxt}",
            ok,
            f"latest used target_time in {name} = {worst}; first {nxt} origin = {limit}",
        )

    for name, frame in frames.items():
        bad = 0
        for h in settings.horizons_hours:
            col = use_column_name(h)
            bad += int((frame[col] & ~frame[target_available_column_name(h)]).sum())
        add(
            f"{name}_labels_available",
            bad == 0,
            f"{bad} row(s) flagged usable without an available target",
        )

    add(
        "purge_gap_covers_horizons",
        settings.purge_gap_hours >= max(settings.horizons_hours),
        f"purge_gap_hours={settings.purge_gap_hours}, max horizon={max(settings.horizons_hours)}",
    )
    return checks


def split_summary(result: SplitResult, settings: SplitSettings) -> dict[str, Any]:
    """JSON-ready description of the split (periods, sizes, purges, checks)."""
    labelled_total = len(result.assignment)
    counts = result.assignment.value_counts()
    out: dict[str, Any] = {
        "method": "chronological by prediction_origin, no shuffling",
        "target_ratios": {
            "train": settings.train_ratio,
            "validation": settings.validation_ratio,
            "test": settings.test_ratio,
        },
        "purge_gap_hours": settings.purge_gap_hours,
        "boundaries": {
            "validation_start_origin": _iso(result.boundaries.validation_start),
            "test_start_origin": _iso(result.boundaries.test_start),
        },
        "labelled_samples": labelled_total,
        "purged_samples": int(counts.get("purged", 0)),
        "splits": {},
        "leakage_checks": result.checks,
        "leakage_checks_passed": result.passed,
    }
    for name, frame in result.frames().items():
        info: dict[str, Any] = {
            "n_samples": len(frame),
            "share_of_labelled": len(frame) / labelled_total if labelled_total else 0.0,
        }
        if len(frame):
            origin = pd.DatetimeIndex(frame[PREDICTION_ORIGIN])
            info.update(
                first_candle_open=_iso(frame.index[0]),
                last_candle_open=_iso(frame.index[-1]),
                first_prediction_origin=_iso(origin.min()),
                last_prediction_origin=_iso(origin.max()),
            )
        for h in settings.horizons_hours:
            used = frame[frame[use_column_name(h)]] if len(frame) else frame
            info[f"n_usable_{h}h"] = len(used)
            if len(used):
                info[f"last_target_time_{h}h"] = _iso(
                    pd.DatetimeIndex(used[target_time_column_name(h)]).max()
                )
        out["splits"][name] = info
    purged = result.assignment[result.assignment == "purged"]
    out["purged_by_boundary"] = {
        "before_validation": int(
            (purged.index < result.boundaries.validation_start - pd.Timedelta(hours=1)).sum()
        ),
        "before_test": int(
            (purged.index >= result.boundaries.validation_start - pd.Timedelta(hours=1)).sum()
        ),
    }
    return out


def _iso(ts: Any) -> str | None:
    if ts is None or pd.isna(ts):
        return None
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
