"""Log of live (forward) forecasts and their evaluation once the target candle exists.

File: ``artifacts/predictions/live/prediction_history.csv`` (one row per forecast, UTC ISO
timestamps). Single-user design: every write rewrites the whole file through
``storage.atomic_write`` (temp file + rename), so a crash never leaves half a file.

Logging rules (``append_forecasts``):

- only ``status == "ok"`` forecasts with a finite value whose ``target_time`` is still
  after ``generated_at`` are logged - historical forecasts made from stale data are not
  forward forecasts and would contaminate the evaluation;
- ``prediction_id`` is a hash of symbol, broker, timeframe, model, model version,
  horizon and prediction origin: the same forecast (Streamlit reruns, repeated clicks)
  is logged once; a new model version or a new candle gives a new id;
- a logged forecast is never modified - evaluation only fills the actual / error /
  status columns.

Evaluation rules (``update_actuals``), per ``Pending`` row:

- the data source must have the same symbol, timeframe and broker server - otherwise the
  row stays ``Pending`` (prices of another broker are never used);
- the target candle is the one opening at ``target_time - 1h`` and must exist with that
  exact timestamp (no nearest-neighbour match). As for the training targets, every candle
  opening in ``[prediction_origin, target_time - 1h]`` must exist;
- data not yet reaching the target candle -> ``Pending``; data past it but a required
  candle missing (holiday, outage) -> ``Unavailable``; otherwise ``Evaluated`` with
  ``error = predicted - actual`` and ``absolute_error``;
- an internally inconsistent row (target_time != origin + h, non-finite forecast) ->
  ``Invalidated``.

A file that cannot be parsed raises ``HistoryCorruptedError`` and is never overwritten.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.dashboard.prediction_service import STATUS_OK, ForecastResult
from gold_forecast.data.storage import atomic_write
from gold_forecast.evaluation.metrics import directional_metrics, mae, rmse

logger = logging.getLogger(__name__)

ONE_HOUR = pd.Timedelta(hours=1)
PENDING, EVALUATED, UNAVAILABLE, INVALIDATED = "Pending", "Evaluated", "Unavailable", "Invalidated"
STATUSES = (PENDING, EVALUATED, UNAVAILABLE, INVALIDATED)

TIME_COLUMNS = ("prediction_origin", "target_time", "generated_at", "evaluated_at")
FLOAT_COLUMNS = (
    "current_close",
    "predicted_close",
    "predicted_return",
    "actual_close",
    "error",
    "absolute_error",
)
HISTORY_COLUMNS: tuple[str, ...] = (
    "prediction_id",
    "symbol",
    "timeframe",
    "broker_server",
    "model_family",
    "model_name",
    "model_version",
    "horizon_hours",
    "prediction_origin",
    "target_time",
    "current_close",
    "predicted_close",
    "predicted_return",
    "generated_at",
    "data_source",
    "dataset_version",
    "schema_fingerprint",
    "actual_close",
    "error",
    "absolute_error",
    "status",
    "status_reason",
    "evaluated_at",
)
FORECAST_COLUMNS: tuple[str, ...] = HISTORY_COLUMNS[:17]  # never changed after logging


class HistoryError(RuntimeError):
    """Problem reading or writing the forecast log."""


class HistoryCorruptedError(HistoryError):
    """The log file exists but cannot be parsed; it is left untouched."""


def prediction_id(
    *,
    symbol: str,
    broker_server: str | None,
    timeframe: str,
    model_name: str,
    model_version: str | None,
    horizon_hours: int,
    prediction_origin: pd.Timestamp,
) -> str:
    """Stable identifier of one forecast (idempotency key)."""
    origin = pd.Timestamp(prediction_origin).tz_convert("UTC")
    key = "|".join(
        [
            symbol,
            str(broker_server),
            timeframe,
            model_name,
            str(model_version),
            str(int(horizon_hours)),
            f"{origin:%Y-%m-%dT%H:%M:%SZ}",
        ]
    )
    return hashlib.sha256(key.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# File I/O
# ---------------------------------------------------------------------------


def empty_history() -> pd.DataFrame:
    """An empty log with the right columns and types."""
    frame = pd.DataFrame({c: pd.Series(dtype="object") for c in HISTORY_COLUMNS})
    return _coerce(frame)


def _coerce(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    for col in TIME_COLUMNS:
        out[col] = pd.to_datetime(out[col], utc=True, format="ISO8601").dt.as_unit("ns")
    for col in FLOAT_COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="raise").astype("float64")
    out["horizon_hours"] = pd.to_numeric(out["horizon_hours"], errors="raise").astype("int64")
    for col in set(HISTORY_COLUMNS) - set(TIME_COLUMNS) - set(FLOAT_COLUMNS) - {"horizon_hours"}:
        out[col] = out[col].astype("object").where(out[col].notna(), None)
    return out[list(HISTORY_COLUMNS)]


def read_history(path: Path) -> pd.DataFrame:
    """The forecast log (empty if the file does not exist yet)."""
    if not path.is_file():
        return empty_history()
    try:
        raw = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    except (OSError, ValueError, pd.errors.ParserError) as exc:
        raise HistoryCorruptedError(f"Prediction history cannot be read: {exc}") from exc
    missing = [c for c in HISTORY_COLUMNS if c not in raw.columns]
    if missing:
        raise HistoryCorruptedError(f"Prediction history lacks columns {missing}")
    try:
        frame = _coerce(raw)
    except (ValueError, TypeError) as exc:
        raise HistoryCorruptedError(f"Prediction history has invalid values: {exc}") from exc
    if frame["prediction_id"].isna().any() or frame["prediction_id"].duplicated().any():
        raise HistoryCorruptedError("Prediction history has missing or duplicated prediction ids")
    bad_status = set(frame["status"].dropna()) - set(STATUSES)
    if bad_status or frame["status"].isna().any():
        raise HistoryCorruptedError(f"Prediction history has unknown statuses {bad_status}")
    return frame


def write_history(frame: pd.DataFrame, path: Path) -> Path:
    """Write the whole log atomically (UTC ISO timestamps)."""
    table = frame[list(HISTORY_COLUMNS)].copy()
    for col in TIME_COLUMNS:
        values = pd.DatetimeIndex(table[col])
        table[col] = np.where(values.isna(), "", values.strftime("%Y-%m-%dT%H:%M:%SZ"))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, lambda tmp: table.to_csv(tmp, index=False))
    except OSError as exc:
        raise HistoryError(f"Cannot write the prediction history: {exc}") from exc
    return path


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def record_from_forecast(f: ForecastResult) -> dict[str, Any]:
    """Log row of a live forecast (status ``Pending``)."""
    assert f.prediction_origin is not None
    return {
        "prediction_id": prediction_id(
            symbol=f.symbol,
            broker_server=f.broker_server,
            timeframe=f.timeframe,
            model_name=f.model_name,
            model_version=f.model_version,
            horizon_hours=f.horizon_hours,
            prediction_origin=f.prediction_origin,
        ),
        "symbol": f.symbol,
        "timeframe": f.timeframe,
        "broker_server": f.broker_server,
        "model_family": f.model_family,
        "model_name": f.model_name,
        "model_version": f.model_version,
        "horizon_hours": f.horizon_hours,
        "prediction_origin": f.prediction_origin,
        "target_time": f.target_time,
        "current_close": f.current_close,
        "predicted_close": f.predicted_close,
        "predicted_return": f.predicted_return,
        "generated_at": f.generated_at,
        "data_source": f.data_source,
        "dataset_version": f.dataset_version,
        "schema_fingerprint": f.schema_fingerprint,
        "actual_close": np.nan,
        "error": np.nan,
        "absolute_error": np.nan,
        "status": PENDING,
        "status_reason": "Waiting for the target candle.",
        "evaluated_at": pd.NaT,
    }


def loggable(f: ForecastResult) -> tuple[bool, str]:
    """Whether a forecast may enter the forward log, and why not."""
    if f.status != STATUS_OK:
        return False, f"status is {f.status!r} (only live forecasts are logged)"
    values = (f.predicted_close, f.predicted_return, f.current_close)
    if any(v is None or not np.isfinite(v) for v in values):
        return False, "forecast value is missing or not finite"
    if f.target_time is None or f.prediction_origin is None:
        return False, "missing timestamps"
    if f.generated_at >= f.target_time:
        return False, "target time had already passed when the forecast was made"
    return True, ""


@dataclass
class AppendResult:
    """Outcome of ``append_forecasts``."""

    added: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    rejected: list[tuple[str, str]] = field(default_factory=list)
    path: Path | None = None


def append_forecasts(path: Path, forecasts: Iterable[ForecastResult]) -> AppendResult:
    """Add live forecasts to the log once each (see module docstring)."""
    result = AppendResult(path=path)
    history = read_history(path)  # raises on a corrupted file: never overwrite it
    known = set(history["prediction_id"])
    rows = []
    for f in forecasts:
        ok, reason = loggable(f)
        if not ok:
            result.rejected.append((f.model_name, reason))
            continue
        row = record_from_forecast(f)
        if row["prediction_id"] in known:
            result.duplicates.append(row["prediction_id"])
            continue
        known.add(row["prediction_id"])
        rows.append(row)
        result.added.append(row["prediction_id"])
    if rows:
        new = _coerce(pd.DataFrame(rows, columns=list(HISTORY_COLUMNS)))
        combined = new if history.empty else pd.concat([history, new], ignore_index=True)
        write_history(combined, path)
    return result


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


@dataclass
class UpdateSummary:
    """Outcome of ``update_actuals``."""

    evaluated: int = 0
    unavailable: int = 0
    invalidated: int = 0
    still_pending: int = 0
    source_mismatch: int = 0

    @property
    def changed(self) -> int:
        """Rows whose status changed."""
        return self.evaluated + self.unavailable + self.invalidated


def update_actuals(
    history: pd.DataFrame,
    candles: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    broker_server: str | None,
    now: datetime | None = None,
) -> tuple[pd.DataFrame, UpdateSummary]:
    """Fill actual close / error for pending rows whose target candle exists (pure)."""
    now_ts = pd.Timestamp(now or datetime.now(UTC)).tz_convert("UTC")
    out = history.copy()
    summary = UpdateSummary()
    if out.empty:
        return out, summary
    index = pd.DatetimeIndex(candles.index) if candles is not None else pd.DatetimeIndex([])
    closes = candles["close"] if candles is not None and len(candles) else pd.Series(dtype=float)
    last_open = index.max() if len(index) else None
    for i in out.index[out["status"] == PENDING]:
        row = out.loc[i]
        h = int(row["horizon_hours"])
        origin, target = row["prediction_origin"], row["target_time"]
        if (
            pd.isna(origin)
            or pd.isna(target)
            or target != origin + h * ONE_HOUR
            or not np.isfinite(row["predicted_close"])
        ):
            out.loc[i, ["status", "status_reason"]] = [INVALIDATED, "Inconsistent record."]
            out.loc[i, "evaluated_at"] = now_ts
            summary.invalidated += 1
            continue
        if (row["symbol"], row["timeframe"], row["broker_server"]) != (
            symbol,
            timeframe,
            broker_server,
        ):
            summary.source_mismatch += 1
            continue
        target_open = target - ONE_HOUR
        if last_open is None or last_open < target_open:
            summary.still_pending += 1
            continue
        required = pd.date_range(origin, target_open, freq="h")
        missing = required.difference(index)
        if len(missing):
            reason = (
                "Target candle missing in broker data."
                if target_open in missing
                else f"Candle(s) inside the horizon missing ({missing[0]:%Y-%m-%d %H:%M} UTC)."
            )
            out.loc[i, ["status", "status_reason"]] = [UNAVAILABLE, reason]
            out.loc[i, "evaluated_at"] = now_ts
            summary.unavailable += 1
            continue
        actual = float(closes.loc[target_open])
        error = float(row["predicted_close"]) - actual
        out.loc[i, ["actual_close", "error", "absolute_error"]] = [actual, error, abs(error)]
        out.loc[i, ["status", "status_reason"]] = [EVALUATED, "Matched the target candle exactly."]
        out.loc[i, "evaluated_at"] = now_ts
        summary.evaluated += 1
    return out, summary


def refresh_actuals(
    path: Path,
    candles: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    broker_server: str | None,
    now: datetime | None = None,
) -> UpdateSummary:
    """Read the log, ``update_actuals``, write it back only if something changed."""
    history = read_history(path)
    updated, summary = update_actuals(
        history,
        candles,
        symbol=symbol,
        timeframe=timeframe,
        broker_server=broker_server,
        now=now,
    )
    if summary.changed:
        write_history(updated, path)
    return summary


# ---------------------------------------------------------------------------
# Metrics of the logged forecasts
# ---------------------------------------------------------------------------


def _metrics(rows: pd.DataFrame, zero_tolerance: float) -> dict[str, Any]:
    ev = rows[rows["status"] == EVALUATED]
    out: dict[str, Any] = {
        "total": len(rows),
        "evaluated": len(ev),
        "pending": int((rows["status"] == PENDING).sum()),
        "unavailable": int((rows["status"] == UNAVAILABLE).sum()),
        "invalidated": int((rows["status"] == INVALIDATED).sum()),
        "mae": None,
        "rmse": None,
        "directional_accuracy": None,
        "da_evaluated": 0,
    }
    if len(ev):
        out["mae"] = mae(ev["actual_close"], ev["predicted_close"])
        out["rmse"] = rmse(ev["actual_close"], ev["predicted_close"])
        da = directional_metrics(
            ev["current_close"], ev["actual_close"], ev["predicted_close"], zero_tolerance
        )
        out["directional_accuracy"] = da["directional_accuracy"]
        out["da_evaluated"] = da["n_evaluated"]
    return out


def history_metrics(history: pd.DataFrame, zero_tolerance: float = 0.0) -> dict[str, Any]:
    """Overall counts, MAE, RMSE and directional accuracy of the evaluated forecasts."""
    return _metrics(history, zero_tolerance)


def metrics_by(history: pd.DataFrame, keys: list[str], zero_tolerance: float = 0.0) -> pd.DataFrame:
    """``history_metrics`` per group (e.g. ``["model_name"]``, ``["horizon_hours"]``)."""
    if history.empty:
        return pd.DataFrame(columns=[*keys, "total", "evaluated", "mae", "rmse"])
    rows = []
    for key, group in history.groupby(keys, sort=True):
        values = key if isinstance(key, tuple) else (key,)
        rows.append({**dict(zip(keys, values, strict=True)), **_metrics(group, zero_tolerance)})
    return pd.DataFrame(rows)
