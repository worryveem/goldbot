"""Synthetic fixtures for the walk-forward tests (never used as model results)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.data.targets import (
    PREDICTION_ORIGIN,
    target_available_column_name,
    target_column_name,
    target_return_column_name,
    target_time_column_name,
)
from gold_forecast.walk_forward.config import (
    DecisionRuleSettings,
    StatisticalTestSettings,
    WalkForwardSettings,
)
from gold_forecast.walk_forward.data_preparation import WalkForwardData

FEATURES = ["f1", "f2", "f3", "atr_14_pct", "nullable_x"]
ONE_HOUR = pd.Timedelta(hours=1)


def synthetic_supervised(
    start: str = "2020-01-01",
    end: str = "2020-09-01",
    horizons: tuple[int, ...] = (1, 4),
    seed: int = 0,
    drop_weekends: bool = False,
) -> pd.DataFrame:
    """Hourly random-walk candles with clock-aligned targets (missing bars -> unavailable)."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, end, freq="h", tz="UTC", inclusive="left", name="time")
    if drop_weekends:
        idx = idx[idx.day_of_week < 5]
    n = len(idx)
    close = 1800 + np.cumsum(rng.normal(0, 2, n))
    frame = pd.DataFrame(index=idx)
    frame["close"] = close
    frame["f1"] = rng.normal(size=n)
    frame["f2"] = np.r_[0.0, np.diff(close)]  # last 1h change, known at t
    frame["f3"] = rng.normal(size=n)
    frame["atr_14_pct"] = np.abs(rng.normal(0.002, 0.0005, n))
    frame["nullable_x"] = np.where(rng.random(n) < 0.05, np.nan, rng.normal(size=n))
    frame[PREDICTION_ORIGIN] = idx + ONE_HOUR
    pos = pd.Series(np.arange(n), index=idx)
    for h in horizons:
        ok = np.ones(n, dtype=bool)
        for k in range(1, h + 1):
            ok &= pos.reindex(idx + k * ONE_HOUR).notna().to_numpy()
        target_idx = idx + h * ONE_HOUR
        tclose = pd.Series(close, index=idx).reindex(target_idx).to_numpy()
        frame[target_available_column_name(h)] = ok
        frame[target_time_column_name(h)] = pd.Series(idx + (h + 1) * ONE_HOUR, index=idx).where(ok)
        frame[target_column_name(h)] = np.where(ok, tclose, np.nan)
        frame[target_return_column_name(h)] = np.where(ok, tclose / close - 1.0, np.nan)
    return frame


def synthetic_data(**kw: Any) -> WalkForwardData:
    """``WalkForwardData`` built from ``synthetic_supervised``."""
    sup = synthetic_supervised(**kw)
    return WalkForwardData(
        supervised=sup,
        context=sup[["close", *FEATURES]].copy(),
        feature_sets={"scale_free": FEATURES},
        nullable_features=["nullable_x"],
        horizons=tuple(kw.get("horizons", (1, 4))),
        dataset_version="synthetic",
    )


def small_settings(**overrides: Any) -> WalkForwardSettings:
    """Two 1-month folds on the synthetic 2020 data."""
    base: dict[str, Any] = {
        "experiment_id": "wf_test",
        "train_start": pd.Timestamp("2020-01-01", tz="UTC"),
        "evaluation_start": pd.Timestamp("2020-04-01", tz="UTC"),
        "evaluation_end": pd.Timestamp("2020-08-01", tz="UTC"),
        "test_start_months": ("2020-05", "2020-07"),
        "fold_test_months": 1,
        "internal_validation_months": 1,
        "min_test_samples_per_horizon": 50,
        "models": ("naive", "xgboost_return"),
        "statistical_test": StatisticalTestSettings(min_samples=100),
        "decision_rules": DecisionRuleSettings(minimum_valid_folds=2, min_fold_samples=100),
    }
    base.update(overrides)
    return WalkForwardSettings(**base)


def tiny_xgb_params() -> dict[str, Any]:
    """Small, fast XGBoost configuration."""
    return {
        "hyperparameters": {"n_estimators": 15, "max_depth": 2, "learning_rate": 0.1, "n_jobs": 1},
        "return_target_scale": 1e4,
        "objective": "future_return",
        "device": "cpu",
    }


def make_plan(tmp_path: Path, settings: WalkForwardSettings | None = None, **kw: Any):
    """``ExperimentPlan`` on synthetic data with naive + tiny XGBoost (output in tmp)."""
    from gold_forecast.walk_forward.fold_generator import generate_folds
    from gold_forecast.walk_forward.model_factory import FrozenModelSpec
    from gold_forecast.walk_forward.runner import ExperimentPaths, ExperimentPlan

    settings = settings or small_settings()
    data = kw.pop("data", None) or synthetic_data()
    specs = {}
    for h in settings.horizons:
        specs[("naive", h)] = FrozenModelSpec("naive", h, {"strategy": "persistence"})
        if "xgboost_return" in settings.models:
            specs[("xgboost_return", h)] = FrozenModelSpec(
                "xgboost_return", h, tiny_xgb_params(), "scale_free", {"file": "synthetic"}
            )
    return ExperimentPlan(
        settings=settings,
        seed=42,
        data=data,
        folds=generate_folds(settings),
        specs=specs,
        primary={
            "model_key": "xgboost_return",
            "model_name": "xgb_return_4h",
            "horizon": 4,
            "reason": "test",
        },
        holdout={"status": "none_configured", "untouched": False},
        paths=ExperimentPaths(tmp_path / "walk_forward", settings.experiment_id),
        gap_rules=None,
        regime={"feature": "atr_14_pct", "quantiles": [0.3333, 0.6667]},
        **kw,
    )
