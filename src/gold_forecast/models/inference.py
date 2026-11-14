"""Inference: forecast T+1H / T+4H from the latest feature-complete candle.

``predict_latest(settings)``:
    1. loads the registry and the trained models (never trains, never uses a model file
       that does not exist);
    2. loads ``data/processed/<stem>_inference_ready.parquet`` (step 02b) and checks it
       against the schema the models were trained with (fingerprint + feature names);
    3. takes the latest row (feature-complete by construction; checked again);
    4. predicts with every registered model of each horizon, keeping direct and return
       models apart (``objective``), and flags the model selected on validation;
    5. checks the forecast window against the known market calendar
       (``quality.GapRules``): if a candle inside ``(origin, origin + h]`` falls in the
       weekend or the daily break, the model was never trained for that situation (only
       contiguous horizons are labelled), so no forecast is stated (``predicted_close``
       = ``None``, ``status = "market_closed_in_horizon"``);
    6. reports how old the data is: no MT5 connection is made here, so if the latest
       candle is old, ``target_time`` may already be in the past and the output is a
       historical forecast, not a real-time one (``status = "target_time_passed"``).

No future target is used or needed. No trading signal is produced.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.eda import write_json
from gold_forecast.data.dataset import read_frame
from gold_forecast.data.quality import GapRules
from gold_forecast.data.targets import PREDICTION_ORIGIN
from gold_forecast.models.inputs import InputValidationError, ModelSettings, load_schema
from gold_forecast.models.registry import (
    ArtifactPaths,
    load_forecaster,
    read_registry,
    selection_complete,
    utc_now_iso,
)
from gold_forecast.models.xgboost_model import XGBoostForecaster

logger = logging.getLogger(__name__)

ONE_HOUR = pd.Timedelta(hours=1)
DISCLAIMER = (
    "Research forecast of the XAUUSD H1 close. Not a trading signal, not investment advice."
)


@dataclass
class HorizonForecast:
    """One model's forecast for one horizon."""

    horizon_hours: int
    model_name: str
    objective: str
    forecast_kind: str
    is_selected: bool
    prediction_origin: str
    target_time: str
    status: str
    predicted_close: float | None
    predicted_return: float | None
    note: str


def target_window_status(origin: pd.Timestamp, horizon: int, rules: GapRules) -> tuple[str, str]:
    """``ok`` or ``market_closed_in_horizon`` for the candles opening in [origin, origin+h)."""
    opens = pd.DatetimeIndex([origin + k * ONE_HOUR for k in range(horizon)])
    categories = rules.categorize(opens)
    closed = [
        f"{t:%Y-%m-%d %H:%M}Z ({c})"
        for t, c in zip(opens, categories, strict=True)
        if c != "unclassified"
    ]
    if closed:
        return "market_closed_in_horizon", (
            "Candle(s) inside the horizon fall in a known market closure: "
            + ", ".join(closed)
            + ". Models are trained only on contiguous horizons; no forecast is stated."
        )
    return "ok", (
        "No known weekend / daily break inside the horizon (holidays and broker-specific "
        "closures cannot be ruled out: no broker calendar is available)."
    )


def latest_row(frame: pd.DataFrame, feature_columns: list[str], required: list[str]) -> pd.Series:
    """Latest row of the inference frame; refuses missing features / NaN in required ones."""
    missing = [c for c in feature_columns if c not in frame.columns]
    if missing:
        raise InputValidationError(f"Inference data lacks feature columns {missing[:5]}")
    if frame.empty:
        raise InputValidationError("Inference data is empty")
    if not frame.index.is_monotonic_increasing:
        raise InputValidationError("Inference data must be sorted by time")
    row = frame.iloc[-1]
    nan_required = [c for c in required if c in feature_columns and pd.isna(row[c])]
    if nan_required:
        raise InputValidationError(f"Latest row has NaN in required features {nan_required}")
    values = row[feature_columns].to_numpy(dtype="float64")
    if np.isinf(values).any():
        raise InputValidationError("Latest row has infinite feature values")
    return row


def forecast_row(
    row: pd.Series,
    registry: dict[str, Any],
    paths: ArtifactPaths,
    horizons: tuple[int, ...],
    rules: GapRules,
    now: datetime,
    *,
    models: Collection[str] | None = None,
    loader: Callable[[str], Any] | None = None,
) -> list[HorizonForecast]:
    """Forecasts of the registered models for one feature row (``row.name`` = open time).

    ``models`` restricts the output to these registry names (default: every model);
    ``loader(name)`` replaces ``load_forecaster`` (e.g. a cached loader in the dashboard).
    """
    origin = pd.Timestamp(row[PREDICTION_ORIGIN]).tz_convert("UTC")
    if origin != pd.Timestamp(row.name) + ONE_HOUR:
        raise InputValidationError("prediction_origin != candle open time + 1h")
    current = float(row["close"])
    out = []
    now_ts = pd.Timestamp(now).tz_convert("UTC")
    for h in horizons:
        status, note = target_window_status(origin, h, rules)
        target_time = origin + h * ONE_HOUR
        if status == "ok" and target_time <= now_ts:
            status = "target_time_passed"
            note = (
                f"Target time {target_time:%Y-%m-%d %H:%M}Z is already past (data ends at "
                f"origin {origin:%Y-%m-%d %H:%M}Z): historical forecast, not real time. "
                "Refresh data with steps 01 -> 02b."
            )
        best = registry["selection"].get(f"{h}h", {}).get("best_model")
        for name, meta in registry["models"].items():
            if meta["horizon_hours"] != h or (models is not None and name not in models):
                continue
            pred_close = pred_ret = None
            if status != "market_closed_in_horizon":
                model = (
                    loader(name)
                    if loader is not None
                    else load_forecaster(paths, registry, name, which="final")
                )
                x = row.to_frame().T
                if isinstance(model, XGBoostForecaster):
                    x = x[model.feature_columns].astype("float64")
                    raw = model.predict_target(x)
                    pred_close = float(model.spec.to_close(raw, np.array([current]))[0])
                    pred_ret = float(model.spec.to_return(raw, np.array([current]))[0])
                else:
                    pred_close = float(model.predict(x[["close"]].astype("float64")).iloc[0])
                    pred_ret = 0.0
            kind = {
                "direct_close": "direct (model predicts the close)",
                "future_return": "return (close = current_close * (1 + return))",
                "persistence": "baseline (close = current close)",
            }[meta["objective"]]
            out.append(
                HorizonForecast(
                    horizon_hours=h,
                    model_name=name,
                    objective=meta["objective"],
                    forecast_kind=kind,
                    is_selected=name == best,
                    prediction_origin=f"{origin:%Y-%m-%dT%H:%M:%SZ}",
                    target_time=f"{target_time:%Y-%m-%dT%H:%M:%SZ}",
                    status=status,
                    predicted_close=pred_close,
                    predicted_return=pred_ret,
                    note=note,
                )
            )
    return out


def predict_latest(
    settings: ModelSettings,
    *,
    now: datetime | None = None,
    inference_frame: pd.DataFrame | None = None,
    models: Collection[str] | None = None,
    loader: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Forecast from the latest inference-ready candle (see module docstring).

    ``models`` / ``loader``: see ``forecast_row`` (unknown names raise ``KeyError``).
    """
    paths = ArtifactPaths.from_settings(settings)
    registry = read_registry(paths)
    if registry is None or not registry.get("models"):
        raise FileNotFoundError(
            f"No trained models in {paths.registry}; run python scripts/03_train.py"
        )
    if not selection_complete(registry, settings.horizons):
        raise InputValidationError("Model selection is incomplete; retrain all horizons")
    unknown = sorted(set(models or ()) - set(registry["models"]))
    if unknown:
        raise KeyError(f"Models {unknown} are not in the registry; train them first")
    schema = load_schema(settings)
    if registry["dataset"]["schema_fingerprint"] != schema.fingerprint:
        raise InputValidationError(
            "Feature schema changed since training "
            f"({registry['dataset']['schema_fingerprint']} -> {schema.fingerprint}); retrain"
        )
    if inference_frame is None:
        path = settings.dataset_paths()["inference_ready"]
        if not path.is_file():
            raise FileNotFoundError(f"{path} not found; run python scripts/02_build_dataset.py")
        inference_frame = read_frame(path)
    errors = schema.validate(inference_frame, "inference")
    if errors:
        raise InputValidationError("Inference data failed schema validation: " + "; ".join(errors))
    row = latest_row(inference_frame, schema.feature_columns, schema.required_features)
    now = now or datetime.now(UTC)
    origin = pd.Timestamp(row[PREDICTION_ORIGIN]).tz_convert("UTC")
    age_hours = (pd.Timestamp(now).tz_convert("UTC") - origin) / ONE_HOUR
    forecasts = forecast_row(
        row,
        registry,
        paths,
        settings.horizons,
        settings.gap_rules,
        now,
        models=models,
        loader=loader,
    )
    return {
        "generated_at_utc": utc_now_iso(),
        "symbol": settings.symbol,
        "timeframe": settings.timeframe,
        "data": {
            "latest_candle_open": f"{pd.Timestamp(row.name):%Y-%m-%dT%H:%M:%SZ}",
            "prediction_origin": f"{origin:%Y-%m-%dT%H:%M:%SZ}",
            "current_close": float(row["close"]),
            "data_age_hours": round(float(age_hours), 2),
            "stale": bool(age_hours > 2),
            "note": "Data is read from data/processed only; MT5 is not contacted here.",
        },
        "schema_fingerprint": schema.fingerprint,
        "selection_fingerprint": registry.get("selection_fingerprint"),
        "forecasts": [asdict(f) for f in forecasts],
        "disclaimer": DISCLAIMER,
    }


def save_forecast(forecast: dict[str, Any], paths: ArtifactPaths) -> Path:
    """Write ``artifacts/predictions/xgboost/latest_forecast.json``."""
    return write_json(forecast, paths.predictions_dir / paths.family / "latest_forecast.json")
