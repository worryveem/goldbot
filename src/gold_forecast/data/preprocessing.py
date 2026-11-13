"""Model-specific preprocessing that must be fitted on the training split only.

The canonical datasets in ``data/processed/`` stay **unscaled**. Models that need scaling
(LSTM / GRU) wrap their inputs with ``TrainOnlyScaler``:

- ``fit`` refuses any row whose ``split`` column is not ``"train"``, so validation / test
  data can never influence the statistics;
- ``transform`` returns a new frame (inputs are never modified) and can be applied to
  any split with the statistics learned on train;
- the fitted object records which columns, which period and which model it belongs to,
  so it can be saved with the model and reused at inference time.

NaN values are ignored when fitting (statistics over observed values) and stay NaN after
transforming; imputation, if a model needs it, is a separate explicit step.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.splits import SPLIT_COLUMN


class FitOnNonTrainDataError(ValueError):
    """Raised when a scaler is about to be fitted on validation / test rows."""


@dataclass
class TrainOnlyScaler:
    """Standard scaler (``(x - mean) / std``) that can only be fitted on train rows."""

    columns: Sequence[str]
    model_name: str = "unspecified"
    mean_: pd.Series | None = field(default=None, init=False)
    scale_: pd.Series | None = field(default=None, init=False)
    fitted_on: dict[str, Any] = field(default_factory=dict, init=False)

    def fit(self, frame: pd.DataFrame) -> TrainOnlyScaler:
        """Learn mean / std of ``columns`` from a frame made only of train rows."""
        if SPLIT_COLUMN not in frame.columns:
            raise FitOnNonTrainDataError(f"Frame has no '{SPLIT_COLUMN}' column to verify")
        splits = set(frame[SPLIT_COLUMN].unique())
        if splits != {"train"}:
            raise FitOnNonTrainDataError(f"Scaler may only be fitted on train rows, got {splits}")
        data = frame[list(self.columns)].astype("float64")
        self.mean_ = data.mean()
        std = data.std(ddof=0)
        self.scale_ = std.where(std > 0, 1.0)  # constant column: centre only
        self.fitted_on = {
            "model": self.model_name,
            "n_rows": len(frame),
            "first_index": str(frame.index.min()),
            "last_index": str(frame.index.max()),
        }
        return self

    def transform(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Return a copy of ``frame`` with ``columns`` standardised by the train statistics."""
        if self.mean_ is None or self.scale_ is None:
            raise RuntimeError("Scaler is not fitted")
        out = frame.copy()
        cols = list(self.columns)
        out[cols] = (frame[cols].astype("float64") - self.mean_) / self.scale_
        return out

    def to_dict(self) -> dict[str, Any]:
        """Serialisable state (store next to the model)."""
        if self.mean_ is None or self.scale_ is None:
            raise RuntimeError("Scaler is not fitted")
        return {
            "type": "standard",
            "model": self.model_name,
            "columns": list(self.columns),
            "mean": {k: float(v) for k, v in self.mean_.items()},
            "scale": {k: float(v) for k, v in self.scale_.items()},
            "fitted_on": self.fitted_on,
        }

    @classmethod
    def from_dict(cls, state: dict[str, Any]) -> TrainOnlyScaler:
        """Rebuild a fitted scaler from ``to_dict`` output."""
        scaler = cls(columns=state["columns"], model_name=state.get("model", "unspecified"))
        scaler.mean_ = pd.Series(state["mean"], dtype="float64")
        scaler.scale_ = pd.Series(state["scale"], dtype="float64")
        scaler.fitted_on = dict(state.get("fitted_on", {}))
        if not np.all(np.isfinite(scaler.scale_.to_numpy())):
            raise ValueError("Invalid scale values in scaler state")
        return scaler
