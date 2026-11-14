"""Forecast orchestration: one standardised result per (model, horizon).

The dashboard never re-implements a model. ``generate_forecasts`` calls the inference
functions of steps 03-06 for exactly the selected registry names:

- naive / XGBoost -> ``models.inference.predict_latest(..., models={name})`` - feature
  vector of the latest feature-complete candle, columns in the saved training order;
- LSTM / GRU -> ``models.deep_learning.inference.predict_latest_dl(..., models={name})``
  - window of the checkpoint's own ``sequence_length`` bars, train-fitted scalers from
  the checkpoint, the same window-validity rules as training.

Both validate the inference frame against the training schema, refuse NaN / Inf inputs,
convert a predicted return to a close (``close * (1 + return)``) and check the forecast
window against the configured market schedule. This module adds:

- the model status gate (only ``Available`` models are run, see ``model_service``);
- the alignment checks ``prediction_origin = last candle open + 1h`` and
  ``target_time = prediction_origin + h`` (clock hours, never "the next h bars");
- a numeric gate: a non-finite or non-positive predicted close is an ``error``, never a
  successful forecast;
- one schema (``ForecastResult``) for every model.

Status values: ``ok`` (target in the future: a live forecast), ``target_time_passed``
(data too old: historical forecast, shown but never logged), ``market_closed_in_horizon``
and ``invalid_sequence`` (no number is stated), ``model_unavailable`` and ``error``.
Every forecast is a point estimate: no uncertainty interval is calibrated.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.dashboard.model_service import (
    FAMILY_LABELS,
    KIND_DL,
    ModelCheck,
    ModelEntry,
    safe_message,
)
from gold_forecast.dashboard.settings import DashboardSettings
from gold_forecast.models.inference import predict_latest

logger = logging.getLogger(__name__)

ONE_HOUR = pd.Timedelta(hours=1)
STATUS_OK = "ok"
STATUS_TARGET_PASSED = "target_time_passed"
STATUS_MARKET_CLOSED = "market_closed_in_horizon"
STATUS_INVALID_SEQUENCE = "invalid_sequence"
STATUS_UNAVAILABLE = "model_unavailable"
STATUS_ERROR = "error"
STATUS_LABELS = {
    STATUS_OK: "Live forecast",
    STATUS_TARGET_PASSED: "Historical forecast (target time already passed)",
    STATUS_MARKET_CLOSED: "No forecast: known market closure inside the horizon",
    STATUS_INVALID_SEQUENCE: "No forecast: input window invalid",
    STATUS_UNAVAILABLE: "No forecast: model unavailable",
    STATUS_ERROR: "No forecast: error",
}
VALUE_STATUSES = (STATUS_OK, STATUS_TARGET_PASSED)
POINT_FORECAST_NOTE = "Point Forecast — No calibrated uncertainty interval available"
DL_MIN_CONTEXT_ROWS = 500


def _iso(ts: pd.Timestamp | None) -> str | None:
    return None if ts is None else f"{pd.Timestamp(ts).tz_convert('UTC'):%Y-%m-%dT%H:%M:%SZ}"


def _ts(value: Any) -> pd.Timestamp | None:
    if value in (None, ""):
        return None
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


@dataclass(frozen=True)
class ForecastResult:
    """Standardised forecast of one model for one horizon."""

    symbol: str
    timeframe: str
    broker_server: str | None
    model_family: str
    model_name: str
    model_label: str
    model_version: str | None
    horizon_hours: int
    last_candle_open: pd.Timestamp | None
    prediction_origin: pd.Timestamp | None
    target_time: pd.Timestamp | None
    current_close: float | None
    predicted_close: float | None
    predicted_return: float | None
    status: str
    note: str
    generated_at: pd.Timestamp
    data_source: str
    dataset_version: str | None
    schema_fingerprint: str | None
    is_selected_on_validation: bool = False
    sequence_length: int | None = None
    forecast_type: str = "point"

    @property
    def has_value(self) -> bool:
        """True when a number is stated (live or historical forecast)."""
        return self.predicted_close is not None

    @property
    def is_live(self) -> bool:
        """True only for a forecast whose target time is still in the future."""
        return self.status == STATUS_OK

    @property
    def status_label(self) -> str:
        """Human-readable status."""
        return STATUS_LABELS.get(self.status, self.status)

    @property
    def predicted_change(self) -> float | None:
        """Predicted close minus current close (USD)."""
        if self.predicted_close is None or self.current_close is None:
            return None
        return self.predicted_close - self.current_close

    @property
    def predicted_change_pct(self) -> float | None:
        """Predicted change in percent of the current close."""
        change = self.predicted_change
        if change is None or not self.current_close:
            return None
        return 100.0 * change / self.current_close

    def to_dict(self) -> dict[str, Any]:
        """JSON-friendly dict (UTC ISO timestamps)."""
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "broker_server": self.broker_server,
            "model": self.model_label,
            "model_family": self.model_family,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "horizon_hours": self.horizon_hours,
            "last_candle_open": _iso(self.last_candle_open),
            "prediction_origin": _iso(self.prediction_origin),
            "target_time": _iso(self.target_time),
            "current_close": self.current_close,
            "predicted_close": self.predicted_close,
            "predicted_return": self.predicted_return,
            "predicted_change": self.predicted_change,
            "predicted_change_percent": self.predicted_change_pct,
            "status": self.status,
            "note": self.note,
            "forecast_type": self.forecast_type,
            "uncertainty": POINT_FORECAST_NOTE,
            "is_selected_on_validation": self.is_selected_on_validation,
            "sequence_length": self.sequence_length,
            "data_source": self.data_source,
            "dataset_version": self.dataset_version,
            "schema_fingerprint": self.schema_fingerprint,
            "generated_at": _iso(self.generated_at),
        }


@dataclass
class ForecastContext:
    """Everything needed to forecast from the active dataset."""

    settings: DashboardSettings
    entries: dict[str, ModelEntry]
    checks: dict[str, ModelCheck]
    inference_frame: pd.DataFrame
    loader: Callable[[ModelEntry], Any]
    data_source: str
    broker_server: str | None
    schema_fingerprint: str | None
    selected_on_validation: frozenset[str] = frozenset()

    @property
    def dataset_version(self) -> str | None:
        """``<source>:<last candle>:n<rows>`` - identifies the input data of a forecast."""
        if self.inference_frame.empty:
            return None
        last = pd.Timestamp(self.inference_frame.index[-1])
        return f"{self.data_source}:{last:%Y%m%dT%H%MZ}:n{len(self.inference_frame)}"


def _base_result(
    ctx: ForecastContext, entry: ModelEntry, now: pd.Timestamp, **fields: Any
) -> ForecastResult:
    frame = ctx.inference_frame
    last = pd.Timestamp(frame.index[-1]) if not frame.empty else None
    origin = last + ONE_HOUR if last is not None else None
    check = ctx.checks.get(entry.name)
    values: dict[str, Any] = {
        "symbol": ctx.settings.symbol,
        "timeframe": ctx.settings.timeframe,
        "broker_server": ctx.broker_server,
        "model_family": entry.family,
        "model_name": entry.name,
        "model_label": f"{FAMILY_LABELS[entry.family]}",
        "model_version": check.version if check else None,
        "horizon_hours": entry.horizon,
        "last_candle_open": last,
        "prediction_origin": origin,
        "target_time": origin + entry.horizon * ONE_HOUR if origin is not None else None,
        "current_close": float(frame["close"].iloc[-1]) if not frame.empty else None,
        "predicted_close": None,
        "predicted_return": None,
        "status": STATUS_ERROR,
        "note": "",
        "generated_at": now,
        "data_source": ctx.data_source,
        "dataset_version": ctx.dataset_version,
        "schema_fingerprint": ctx.schema_fingerprint,
        "is_selected_on_validation": entry.name in ctx.selected_on_validation,
        "sequence_length": check.sequence_length if check else None,
    }
    values.update(fields)
    return ForecastResult(**values)


def dl_context_frame(frame: pd.DataFrame, checkpoint: Any) -> pd.DataFrame:
    """Tail of the inference frame that fully determines the latest LSTM / GRU window.

    The validity of the window ending at the last row depends only on its own ``L`` rows
    (gap steps *inside* the window, feature completeness) and the scaling only on those
    rows, so ``max(10 * L, DL_MIN_CONTEXT_ROWS)`` rows give exactly the same forecast as
    the full history while avoiding the gap classification of ~40k rows on every click.
    ``L`` is the checkpoint's own sequence length (never hard-coded).
    """
    length = int(checkpoint.sequence_length)
    return frame.iloc[-max(10 * length, DL_MIN_CONTEXT_ROWS) :]


def _raw_forecast(ctx: ForecastContext, entry: ModelEntry, now: pd.Timestamp) -> dict[str, Any]:
    """Run the step-03/05 inference for one model; returns its forecast dict + data block."""
    settings = ctx.settings
    if entry.kind == KIND_DL:
        from gold_forecast.models.deep_learning.inference import predict_latest_dl

        def checkpoint_loader(path: Path, **_: Any) -> Any:
            if entry.artifact is None or Path(path).resolve() != entry.artifact.resolve():
                raise ValueError(f"{entry.name}: checkpoint path differs from the registry")
            return ctx.loader(entry)

        out = predict_latest_dl(
            settings.dl,
            now=now.to_pydatetime(),
            inference_frame=dl_context_frame(ctx.inference_frame, ctx.loader(entry)),
            models={entry.name},
            checkpoint_loader=checkpoint_loader,
        )
    else:
        out = predict_latest(
            settings.model,
            now=now.to_pydatetime(),
            inference_frame=ctx.inference_frame,
            models={entry.name},
            loader=lambda name: ctx.loader(ctx.entries[name]),
        )
    forecasts = [f for f in out["forecasts"] if f["model_name"] == entry.name]
    if len(forecasts) != 1:
        raise RuntimeError(f"{entry.name}: expected one forecast, got {len(forecasts)}")
    return {**forecasts[0], "_data": out["data"]}


def _finite(value: Any) -> bool:
    return value is not None and isinstance(value, int | float) and math.isfinite(value)


def forecast_one(ctx: ForecastContext, name: str, now: datetime | None = None) -> ForecastResult:
    """Forecast of one registry model (never raises: problems become a status)."""
    now_ts = _ts(now or datetime.now(UTC))
    assert now_ts is not None
    entry = ctx.entries.get(name)
    if entry is None:
        raise KeyError(f"Unknown model {name!r}")
    if ctx.inference_frame.empty:
        return _base_result(ctx, entry, now_ts, note="The inference dataset is empty.")
    check = ctx.checks.get(name)
    if check is None or not check.available:
        note = f"{check.status}: {check.reason}" if check else "Model status unknown."
        return _base_result(ctx, entry, now_ts, status=STATUS_UNAVAILABLE, note=note)
    try:
        raw = _raw_forecast(ctx, entry, now_ts)
    except Exception as exc:  # noqa: BLE001 - shown to the user as a failed forecast
        logger.warning("Forecast failed for %s", name, exc_info=True)
        return _base_result(ctx, entry, now_ts, note=safe_message(exc))

    data = raw["_data"]
    last = _ts(data["latest_candle_open"])
    origin = _ts(raw["prediction_origin"])
    target = _ts(raw["target_time"])
    current = float(data["current_close"])
    fields: dict[str, Any] = {
        "last_candle_open": last,
        "prediction_origin": origin,
        "target_time": target,
        "current_close": current,
        "status": str(raw["status"]),
        "note": str(raw.get("note", "")),
    }
    if raw.get("sequence_length") is not None:
        fields["sequence_length"] = int(raw["sequence_length"])
    if last is None or origin != last + ONE_HOUR or target != origin + entry.horizon * ONE_HOUR:
        fields.update(status=STATUS_ERROR, note="Timestamp alignment check failed.")
        return _base_result(ctx, entry, now_ts, **fields)
    if fields["status"] in VALUE_STATUSES:
        close, ret = raw.get("predicted_close"), raw.get("predicted_return")
        if not (_finite(close) and _finite(ret) and close > 0 and math.isfinite(current)):
            fields.update(
                status=STATUS_ERROR,
                note="The model returned a non-finite or non-positive value; not a forecast.",
            )
            return _base_result(ctx, entry, now_ts, **fields)
        fields.update(predicted_close=float(close), predicted_return=float(ret))
    return _base_result(ctx, entry, now_ts, **fields)


def generate_forecasts(
    ctx: ForecastContext, names: list[str], now: datetime | None = None
) -> list[ForecastResult]:
    """``forecast_one`` for each name (one per horizon); the same ``now`` for all."""
    now = now or datetime.now(UTC)
    return [forecast_one(ctx, name, now) for name in names]
