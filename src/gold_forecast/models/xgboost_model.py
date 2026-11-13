"""XGBoost regressors for one (objective, horizon) pair on the tabular H1 features.

Four independent models are trained (``ModelSpec``):

    xgb_direct_1h   target_close_1h                         -> predicted close directly
    xgb_direct_4h   target_close_4h
    xgb_return_1h   target_return_1h  -> close_t * (1 + r)  -> predicted close
    xgb_return_4h   target_return_4h

Design notes:
    - Inputs are selected by name (``feature_columns`` from the saved schema) and their
      order is enforced at fit / predict / load time; extra columns in ``X`` are ignored,
      missing ones raise. Targets and target metadata can therefore never slip in.
    - NaN in nullable features is passed to XGBoost as missing (it learns a default
      branch direction); it is never converted to 0.
    - Return targets are multiplied by ``target_scale`` (1e4 = basis points) inside the
      model so that ``reg_alpha`` / ``reg_lambda`` / ``min_child_weight`` work on a sane
      scale; predictions are divided back. Direct close models use scale 1.
    - Models are saved with XGBoost's own format (``save_model`` to ``.json``); the
      metadata (spec, features, params) lives in ``model_registry.json``.
    - CPU by default (``device="cpu"``, ``tree_method="hist"``); ``device="cuda"`` is used
      only when asked (or ``auto`` and a CUDA build is usable).
"""

from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.targets import target_column_name, target_return_column_name

logger = logging.getLogger(__name__)

OBJECTIVES: tuple[str, ...] = ("direct_close", "future_return")
OBJECTIVE_SHORT = {"direct_close": "direct", "future_return": "return"}
DEFAULT_RETURN_SCALE = 1e4


@dataclass(frozen=True)
class ModelSpec:
    """What a model predicts: objective + horizon (+ internal target scaling)."""

    objective: str
    horizon: int
    return_target_scale: float = DEFAULT_RETURN_SCALE

    def __post_init__(self) -> None:
        if self.objective not in OBJECTIVES:
            raise ValueError(f"Unknown objective {self.objective!r}; expected {OBJECTIVES}")
        if self.horizon <= 0:
            raise ValueError("horizon must be a positive number of hours")
        if self.return_target_scale <= 0:
            raise ValueError("return_target_scale must be > 0")

    @property
    def name(self) -> str:
        """``xgb_direct_1h``, ``xgb_return_4h``, ..."""
        return f"xgb_{OBJECTIVE_SHORT[self.objective]}_{self.horizon}h"

    @property
    def is_return(self) -> bool:
        """True for return models."""
        return self.objective == "future_return"

    @property
    def target_column(self) -> str:
        """Column of the split files used as ``y``."""
        if self.is_return:
            return target_return_column_name(self.horizon)
        return target_column_name(self.horizon)

    @property
    def target_scale(self) -> float:
        """Factor applied to ``y`` inside the model (1 for direct close)."""
        return self.return_target_scale if self.is_return else 1.0

    def to_close(self, prediction: np.ndarray, current_close: np.ndarray) -> np.ndarray:
        """Model output (target units) -> predicted future close (USD)."""
        prediction = np.asarray(prediction, dtype="float64")
        if self.is_return:
            return np.asarray(current_close, dtype="float64") * (1.0 + prediction)
        return prediction

    def to_return(self, prediction: np.ndarray, current_close: np.ndarray) -> np.ndarray:
        """Model output (target units) -> predicted future return (fraction)."""
        prediction = np.asarray(prediction, dtype="float64")
        if self.is_return:
            return prediction
        return prediction / np.asarray(current_close, dtype="float64") - 1.0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form."""
        return {
            "name": self.name,
            "objective": self.objective,
            "horizon_hours": self.horizon,
            "target_column": self.target_column,
            "target_scale": self.target_scale,
        }


def xgboost_version() -> str:
    """Installed XGBoost version."""
    import xgboost

    return str(xgboost.__version__)


def resolve_device(device: str = "cpu") -> str:
    """``cpu`` | ``cuda`` | ``auto`` -> ``cpu`` or ``cuda`` (auto falls back to cpu)."""
    if device in ("cpu", "cuda"):
        return device
    if device != "auto":
        raise ValueError(f"device must be cpu, cuda or auto, got {device!r}")
    import xgboost as xgb

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # XGBoost warns (not raises) on a CPU-only build
            probe = xgb.XGBRegressor(n_estimators=1, device="cuda", tree_method="hist")
            probe.fit(np.zeros((4, 1)), np.zeros(4))
        return "cuda"
    except Exception as exc:  # any failure means "no usable GPU"
        logger.info("CUDA not usable by XGBoost (%s); using CPU", type(exc).__name__)
        return "cpu"


class XGBoostForecaster:
    """``xgboost.XGBRegressor`` for one ``ModelSpec`` with a fixed, ordered feature list."""

    def __init__(
        self,
        spec: ModelSpec,
        params: dict[str, Any],
        feature_columns: list[str],
        random_seed: int = 42,
        device: str = "cpu",
    ) -> None:
        if not feature_columns:
            raise ValueError("feature_columns must not be empty")
        if len(set(feature_columns)) != len(feature_columns):
            raise ValueError("feature_columns contains duplicates")
        self.spec = spec
        self.params = dict(params)
        self.feature_columns = list(feature_columns)
        self.random_seed = int(random_seed)
        self.device = device
        self.model: Any = None

    # ------------------------------------------------------------------ helpers
    def estimator_params(self) -> dict[str, Any]:
        """Parameters passed to ``XGBRegressor`` (seed and device injected)."""
        params = {"objective": "reg:squarederror", "tree_method": "hist", **self.params}
        for forbidden in ("early_stopping_rounds", "eval_metric", "random_state", "device"):
            params.pop(forbidden, None)
        params["random_state"] = self.random_seed
        params["device"] = self.device
        return params

    def _matrix(self, X: pd.DataFrame) -> pd.DataFrame:  # noqa: N803
        missing = [c for c in self.feature_columns if c not in X.columns]
        if missing:
            raise KeyError(f"{self.spec.name}: missing feature columns {missing[:5]}")
        matrix = X[self.feature_columns]
        values = matrix.to_numpy(dtype="float64")
        if np.isinf(values).any():
            raise ValueError(f"{self.spec.name}: infinite values in features")
        return matrix.astype("float64")

    # ------------------------------------------------------------------ API
    def fit(self, X: pd.DataFrame, y: pd.Series) -> XGBoostForecaster:  # noqa: N803
        """Fit on ``X[feature_columns]`` and ``y`` in target units (close or return)."""
        import xgboost as xgb

        matrix = self._matrix(X)
        target = np.asarray(y, dtype="float64")
        if len(matrix) == 0:
            raise ValueError(f"{self.spec.name}: cannot train on an empty dataset")
        if len(target) != len(matrix):
            raise ValueError(f"{self.spec.name}: X and y lengths differ")
        if not np.isfinite(target).all():
            raise ValueError(f"{self.spec.name}: target contains NaN/Inf (unlabelled rows?)")
        if isinstance(y, pd.Series) and not y.index.equals(X.index):
            raise ValueError(f"{self.spec.name}: X and y are not aligned on the same index")
        self.model = xgb.XGBRegressor(**self.estimator_params())
        self.model.fit(matrix, target * self.spec.target_scale, verbose=False)
        return self

    def _require_fitted(self) -> None:
        if self.model is None:
            raise RuntimeError(f"{self.spec.name} is not fitted")

    def predict_target(self, X: pd.DataFrame) -> np.ndarray:  # noqa: N803
        """Predictions in target units (USD close for direct, fraction for return)."""
        self._require_fitted()
        raw = self.model.predict(self._matrix(X))
        return np.asarray(raw, dtype="float64") / self.spec.target_scale

    def predict_close(self, X: pd.DataFrame, current_close: np.ndarray) -> np.ndarray:  # noqa: N803
        """Predicted future close (USD)."""
        return self.spec.to_close(self.predict_target(X), current_close)

    def predict_return(self, X: pd.DataFrame, current_close: np.ndarray) -> np.ndarray:  # noqa: N803
        """Predicted future return (fraction)."""
        return self.spec.to_return(self.predict_target(X), current_close)

    def feature_importance(self, importance_type: str = "gain") -> pd.Series:
        """Importance per feature (0 for features never used in a split), sorted desc."""
        self._require_fitted()
        scores = self.model.get_booster().get_score(importance_type=importance_type)
        series = pd.Series(
            {c: float(scores.get(c, 0.0)) for c in self.feature_columns}, name=importance_type
        )
        return series.sort_values(ascending=False)

    def save(self, path: Path) -> Path:
        """Save with XGBoost's official format (``.json``)."""
        self._require_fitted()
        if path.suffix != ".json":
            raise ValueError("Save XGBoost models as .json (official, portable format)")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.stem}.tmp.json")
        try:
            self.model.save_model(tmp)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return path

    @classmethod
    def load(
        cls,
        path: Path,
        spec: ModelSpec,
        feature_columns: list[str],
        params: dict[str, Any] | None = None,
        random_seed: int = 42,
    ) -> XGBoostForecaster:
        """Load a saved model and verify that its feature names/order match the metadata."""
        import xgboost as xgb

        if not path.is_file():
            raise FileNotFoundError(f"Model file not found: {path}")
        forecaster = cls(spec, params or {}, feature_columns, random_seed, device="cpu")
        model = xgb.XGBRegressor()
        model.load_model(path)
        stored = list(model.get_booster().feature_names or [])
        if stored != list(feature_columns):
            raise ValueError(
                f"{path.name}: feature names in the model file do not match the metadata "
                f"({len(stored)} vs {len(feature_columns)} features or different order)"
            )
        forecaster.model = model
        return forecaster
