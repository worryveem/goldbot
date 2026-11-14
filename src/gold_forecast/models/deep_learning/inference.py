"""LSTM / GRU inference from the latest window of the inference-ready features.

``predict_latest_dl(settings)``:

1. loads the deep learning registry and every registered checkpoint (never trains; a
   missing or incompatible checkpoint raises - see ``checkpoints.load_checkpoint``);
2. loads ``data/processed/<stem>_inference_ready.parquet`` (step 02b), validates it
   against the schema the models were trained with;
3. builds the window of ``L`` bars ending at the latest bar T and checks it with the same
   rules as training (no unclassified gap, every bar feature-complete); an invalid
   window yields ``status = "invalid_sequence"`` and no number;
4. scales the window with the preprocessor fitted on train (stored in the checkpoint),
   predicts, inverse-scales and converts the return to a close;
5. checks the forecast window against the known market calendar (weekend / daily break:
   ``market_closed_in_horizon``, no number) and the data age (``target_time_passed`` when
   the target time is already over - a historical, not a real-time forecast).

No target, no MT5 connection, no trading signal.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.eda import write_json
from gold_forecast.data.dataset import read_frame
from gold_forecast.data.targets import PREDICTION_ORIGIN
from gold_forecast.models.deep_learning.checkpoints import load_checkpoint
from gold_forecast.models.deep_learning.dataset import GoldSequenceDataset, SequenceContext
from gold_forecast.models.deep_learning.pipeline import (
    dl_selection_complete,
    feature_lists,
    read_dl_registry,
)
from gold_forecast.models.deep_learning.settings import DLSettings
from gold_forecast.models.deep_learning.trainer import predict_scaled, select_device
from gold_forecast.models.inference import DISCLAIMER, target_window_status
from gold_forecast.models.inputs import InputValidationError, load_schema
from gold_forecast.models.registry import utc_now_iso
from gold_forecast.models.xgboost_model import ModelSpec

logger = logging.getLogger(__name__)
ONE_HOUR = pd.Timedelta(hours=1)
LABELS = {"lstm": "LSTM", "gru": "GRU"}


def predict_latest_dl(
    settings: DLSettings,
    *,
    now: datetime | None = None,
    inference_frame: pd.DataFrame | None = None,
    models: Collection[str] | None = None,
    checkpoint_loader: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Forecasts of the registered LSTM / GRU from the latest window (see module doc).

    ``models`` restricts the output to these registry names (default: every model).
    ``checkpoint_loader(path, *, schema_fingerprint, device)`` replaces
    ``load_checkpoint`` (e.g. a cached loader in the dashboard); it must verify the
    checkpoint exactly like ``load_checkpoint``.
    """
    paths = settings.paths
    registry = read_dl_registry(paths)
    if registry is None or not registry.get("models"):
        raise FileNotFoundError(
            f"No trained LSTM/GRU in {paths.registry}; run python scripts/05_train_dl.py"
        )
    if not dl_selection_complete(registry, settings.base.horizons):
        raise InputValidationError("Model selection is incomplete; train every model first")
    unknown = sorted(set(models or ()) - set(registry["models"]))
    if unknown:
        raise KeyError(f"Models {unknown} are not in the registry; train them first")
    load = checkpoint_loader or load_checkpoint
    schema = load_schema(settings.base)
    if registry["dataset"]["schema_fingerprint"] != schema.fingerprint:
        raise InputValidationError("Feature schema changed since training; retrain")
    if inference_frame is None:
        path = settings.base.dataset_paths()["inference_ready"]
        if not path.is_file():
            raise FileNotFoundError(f"{path} not found; run python scripts/02_build_dataset.py")
        inference_frame = read_frame(path)
    errors = schema.validate(inference_frame, "inference")
    if errors:
        raise InputValidationError("Inference data failed schema validation: " + "; ".join(errors))
    if inference_frame.empty:
        raise InputValidationError("Inference data is empty")
    features, nullable = feature_lists(settings, schema)
    context = SequenceContext.build(
        inference_frame,
        features,
        nullable,
        settings.base.gap_rules,
        settings.allowed_gap_categories,
    )
    last_time = context.index[-1]
    origin = pd.Timestamp(inference_frame[PREDICTION_ORIGIN].iloc[-1]).tz_convert("UTC")
    if origin != last_time + ONE_HOUR:
        raise InputValidationError("prediction_origin != candle open time + 1h")
    current = float(inference_frame["close"].iloc[-1])
    now_ts = pd.Timestamp(now or datetime.now(UTC)).tz_convert("UTC")
    device = select_device(settings.device)
    best = {h: s.get("best_model") for h, s in registry.get("selection", {}).items()}
    forecasts = []
    for name, meta in sorted(registry["models"].items()):
        if models is not None and name not in models:
            continue
        h = int(meta["horizon_hours"])
        ck = load(
            paths.models_dir / meta["checkpoint"],
            schema_fingerprint=schema.fingerprint,
            device=device,
        )
        length = ck.sequence_length
        valid, reason = context.validity(length)
        status, note = target_window_status(origin, h, settings.base.gap_rules)
        target_time = origin + h * ONE_HOUR
        pred_close = pred_ret = None
        window = context.window_times(len(context.index) - 1, length)
        if not valid[-1]:
            status = "invalid_sequence"
            note = f"The latest {length}-bar window is not valid ({reason[-1]}); no forecast."
        elif status == "ok":
            matrix = ck.preprocessor.transform(inference_frame.iloc[-length:])
            ds = GoldSequenceDataset(matrix, np.array([length - 1]), length)
            raw = ck.target_scaler.inverse(predict_scaled(ck.model, ds, device))
            spec = ModelSpec(ck.metadata["target_type"], h)
            pred_close = float(spec.to_close(raw, np.array([current]))[0])
            pred_ret = float(spec.to_return(raw, np.array([current]))[0])
            if target_time <= now_ts:
                status = "target_time_passed"
                note = (
                    f"Target time {target_time:%Y-%m-%d %H:%M}Z is already past: historical "
                    "forecast, not real time. Refresh data with steps 01 -> 02b."
                )
        forecasts.append(
            {
                "model": LABELS.get(meta["model_type"], meta["model_type"]),
                "model_name": name,
                "horizon_hours": h,
                "target_type": ck.metadata["target_type"],
                "sequence_length": length,
                "window_first_bar": f"{window[0]:%Y-%m-%dT%H:%M:%SZ}" if len(window) else None,
                "window_last_bar": f"{last_time:%Y-%m-%dT%H:%M:%SZ}",
                "prediction_origin": f"{origin:%Y-%m-%dT%H:%M:%SZ}",
                "target_time": f"{target_time:%Y-%m-%dT%H:%M:%SZ}",
                "current_close": current,
                "predicted_return": pred_ret,
                "predicted_close": pred_close,
                "status": status,
                "is_selected_on_validation": name == best.get(f"{h}h"),
                "selected_model_for_horizon": best.get(f"{h}h"),
                "note": note,
            }
        )
    age = (now_ts - origin) / ONE_HOUR
    return {
        "generated_at_utc": utc_now_iso(),
        "symbol": settings.base.symbol,
        "timeframe": settings.base.timeframe,
        "data": {
            "latest_candle_open": f"{last_time:%Y-%m-%dT%H:%M:%SZ}",
            "prediction_origin": f"{origin:%Y-%m-%dT%H:%M:%SZ}",
            "current_close": current,
            "data_age_hours": round(float(age), 2),
            "stale": bool(age > 2),
            "note": "Read from data/processed only; MT5 is not contacted here.",
        },
        "schema_fingerprint": schema.fingerprint,
        "selection_fingerprint": registry.get("selection_fingerprint"),
        "forecasts": forecasts,
        "disclaimer": DISCLAIMER,
    }


def save_dl_forecast(forecast: dict[str, Any], settings: DLSettings) -> Path:
    """Write ``artifacts/predictions/deep_learning/latest_forecast.json``."""
    paths = settings.paths
    return write_json(forecast, paths.predictions_dir / paths.family / "latest_forecast.json")
