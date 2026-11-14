"""Dashboard data access: which dataset is active, loading it, and how fresh it is.

Two datasets can exist side by side:

- **research** - the frozen pipeline outputs: ``data/interim/<stem>_cleaned.parquet``
  (step 02a) and ``data/processed/<stem>_{features,inference_ready}.parquet`` (step 02b).
  The models were trained and evaluated on these; the dashboard never rewrites them.
- **live** - written only by the dashboard's manual refresh (``refresh_service``):
  ``data/live/<stem>_{cleaned,features,inference_ready}.parquet`` + ``refresh_record.json``.
  The record is written last and acts as the commit marker of a successful refresh.

``resolve_data_files`` uses live data only when its record is a success, its files exist,
its feature schema is the one the models were trained with, and it is at least as recent
as the research snapshot; otherwise the research files are used (read-only fallback).

Freshness (``assess_freshness``) counts the H1 candles that the configured market
schedule (``quality.*`` in ``base.yaml``) expects to have *closed* after the last stored
candle. Weekend / daily-break hours are not expected; holidays are unknown (no broker
calendar), so a holiday can be counted as missing. Nothing here contacts MT5, and the
schedule is never used to claim that the market *is* open - only what the schedule says.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.dashboard.settings import DashboardSettings
from gold_forecast.data.cleaning import cleaned_dataset_path, metadata_path_for
from gold_forecast.data.dataset import TIME_COLUMN, output_paths, read_frame
from gold_forecast.data.quality import GapRules, detect_gaps
from gold_forecast.data.storage import read_metadata, read_parquet
from gold_forecast.models.inputs import load_schema

logger = logging.getLogger(__name__)

ONE_HOUR = pd.Timedelta(hours=1)
SOURCE_RESEARCH = "research"
SOURCE_LIVE = "live"
SOURCE_LABELS = {
    SOURCE_RESEARCH: "Research snapshot (data/processed)",
    SOURCE_LIVE: "Live refresh (data/live)",
}
LIVE_RECORD_FILE = "refresh_record.json"

FRESH, DELAYED, STALE, NO_DATA, CLOCK_MISMATCH = (
    "fresh",
    "delayed",
    "stale",
    "no_data",
    "clock_mismatch",
)
FRESHNESS_LABELS = {
    FRESH: "Up to date",
    DELAYED: "Delayed",
    STALE: "Stale Data",
    NO_DATA: "No data",
    CLOCK_MISMATCH: "Clock mismatch",
}
MARKET_STATE_LABELS = {
    "unclassified": "Trading hours per configured schedule",
    "weekend": "Weekend closure per configured schedule",
    "daily_break": "Daily break per configured schedule",
}


class DataUnavailableError(FileNotFoundError):
    """Raised when a dataset the dashboard needs does not exist yet."""


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def file_signature(path: Path) -> tuple[str, int, int] | None:
    """``(path, mtime_ns, size)`` - a cache key that changes whenever the file changes."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return (str(path), stat.st_mtime_ns, stat.st_size)


@dataclass(frozen=True)
class DataFiles:
    """The files of one dataset (research or live)."""

    source: str
    candles: Path
    features: Path
    inference_ready: Path

    @property
    def label(self) -> str:
        """Human-readable name of the source."""
        return SOURCE_LABELS[self.source]

    @property
    def candles_metadata(self) -> Path:
        """Provenance JSON written next to the cleaned candles."""
        return metadata_path_for(self.candles)

    def signature(self) -> tuple[Any, ...]:
        """Cache key covering every file of the dataset."""
        return (
            self.source,
            file_signature(self.candles),
            file_signature(self.features),
            file_signature(self.inference_ready),
        )


def research_files(settings: DashboardSettings) -> DataFiles:
    """Frozen pipeline outputs (steps 02a / 02b)."""
    processed = output_paths(settings.path("processed_dir"), settings.symbol, settings.timeframe)
    return DataFiles(
        source=SOURCE_RESEARCH,
        candles=cleaned_dataset_path(
            settings.path("interim_dir"), settings.symbol, settings.timeframe
        ),
        features=processed["features"],
        inference_ready=processed["inference_ready"],
    )


def live_files(settings: DashboardSettings) -> DataFiles:
    """Outputs of the dashboard refresh (same file names, in ``live_data_dir``)."""
    live = output_paths(settings.live_data_dir, settings.symbol, settings.timeframe)
    return DataFiles(
        source=SOURCE_LIVE,
        candles=cleaned_dataset_path(settings.live_data_dir, settings.symbol, settings.timeframe),
        features=live["features"],
        inference_ready=live["inference_ready"],
    )


def live_record_path(settings: DashboardSettings) -> Path:
    """``data/live/refresh_record.json``."""
    return settings.live_data_dir / LIVE_RECORD_FILE


def read_live_record(settings: DashboardSettings) -> dict[str, Any] | None:
    """The last successful refresh record (``None`` if absent or unreadable)."""
    path = live_record_path(settings)
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("Unreadable live refresh record %s: %s", path, exc)
        return None
    return record if isinstance(record, dict) else None


def trained_schema_fingerprint(settings: DashboardSettings) -> str | None:
    """Fingerprint of ``data/processed/<stem>_feature_schema.json`` (the training schema)."""
    try:
        return load_schema(settings.model).fingerprint
    except (FileNotFoundError, ValueError, KeyError) as exc:
        logger.warning("Feature schema unavailable: %s", exc)
        return None


def _last_time(path: Path) -> pd.Timestamp | None:
    """Latest ``time`` value of a frame / candle Parquet file (reads one column)."""
    if not path.is_file():
        return None
    try:
        times = pd.read_parquet(path, columns=[TIME_COLUMN], engine="pyarrow")[TIME_COLUMN]
    except (OSError, ValueError, KeyError) as exc:
        logger.warning("Cannot read %s: %s", path, exc)
        return None
    if times.empty:
        return None
    return pd.Timestamp(pd.DatetimeIndex(times).max()).tz_convert("UTC")


def _parse_ts(value: Any) -> pd.Timestamp | None:
    if value in (None, ""):
        return None
    try:
        ts = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


@dataclass(frozen=True)
class SourceResolution:
    """Active dataset and why it was chosen."""

    files: DataFiles
    notes: tuple[str, ...] = ()
    live_record: dict[str, Any] | None = None


def resolve_data_files(settings: DashboardSettings) -> SourceResolution:
    """Choose the live dataset when it is valid and current, otherwise the research one."""
    research = research_files(settings)
    live = live_files(settings)
    record = read_live_record(settings)
    if record is None:
        return SourceResolution(research)
    notes: list[str] = []
    problems: list[str] = []
    if record.get("status") != "success":
        problems.append("the last refresh record is not a success")
    if record.get("symbol") != settings.symbol or record.get("timeframe") != settings.timeframe:
        problems.append("it was built for another symbol / timeframe")
    live_paths = (live.candles, live.features, live.inference_ready)
    missing = [p.name for p in live_paths if not p.is_file()]
    if missing:
        problems.append(f"files are missing ({', '.join(missing)})")
    trained = trained_schema_fingerprint(settings)
    if trained is None or record.get("schema_fingerprint") != trained:
        problems.append("its feature schema differs from the schema the models were trained on")
    live_last = _last_time(live.inference_ready)
    if not problems and live_last != _parse_ts(record.get("inference_last_candle_utc")):
        problems.append("its inference file does not match the refresh record")
    if problems:
        notes.append("Live data ignored: " + "; ".join(problems) + ".")
        return SourceResolution(research, tuple(notes), record)
    research_last = _parse_ts((read_metadata(research.candles_metadata) or {}).get("data_end_utc"))
    candles_last = _last_time(live.candles)
    if research_last is not None and candles_last is not None and research_last > candles_last:
        notes.append("Research snapshot is newer than the live refresh; using research data.")
        return SourceResolution(research, tuple(notes), record)
    return SourceResolution(live, tuple(notes), record)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_candles(path: Path) -> pd.DataFrame:
    """Cleaned closed candles (UTC index ``time``)."""
    if not path.is_file():
        raise DataUnavailableError(
            "Cleaned candles not found. Run python scripts/01_collect_data.py and "
            "python scripts/02_eda.py (or use Refresh XAUUSD Data)."
        )
    frame = read_parquet(path)
    if frame.empty:
        raise DataUnavailableError("The cleaned candle file is empty.")
    return frame.sort_index()


def load_frame(path: Path, columns: list[str] | None = None) -> pd.DataFrame:
    """A step-02b frame (features / inference-ready), optionally only some columns."""
    if not path.is_file():
        raise DataUnavailableError(
            f"{path.name} not found. Run python scripts/02_build_dataset.py "
            "(or use Refresh XAUUSD Data)."
        )
    if columns is None:
        return read_frame(path)
    import pyarrow.parquet as pq

    available = set(pq.ParquetFile(path).schema_arrow.names)
    keep = [TIME_COLUMN, *[c for c in columns if c in available and c != TIME_COLUMN]]
    table = pd.read_parquet(path, columns=keep, engine="pyarrow")
    frame = table.set_index(TIME_COLUMN)
    frame.index = pd.DatetimeIndex(frame.index).tz_convert("UTC").as_unit("ns")
    return frame


@dataclass(frozen=True)
class SourceInfo:
    """Provenance of the active candles (no credentials: server name and company only)."""

    source: str
    label: str
    n_candles: int
    first_candle: pd.Timestamp | None
    last_candle: pd.Timestamp | None
    broker_server: str | None
    broker_company: str | None
    account_type: str | None
    collected_at: str | None
    built_at: str | None
    notes: tuple[str, ...] = field(default_factory=tuple)


def describe_source(resolution: SourceResolution, candles: pd.DataFrame | None) -> SourceInfo:
    """Summarise the active dataset from its metadata and candles."""
    files = resolution.files
    meta = read_metadata(files.candles_metadata) or {}
    src = meta.get("source_metadata") or {}
    record = resolution.live_record if files.source == SOURCE_LIVE else None
    has = candles is not None and not candles.empty
    return SourceInfo(
        source=files.source,
        label=files.label,
        n_candles=len(candles) if has else 0,
        first_candle=candles.index[0] if has else None,
        last_candle=candles.index[-1] if has else None,
        broker_server=src.get("broker_server"),
        broker_company=src.get("broker_company"),
        account_type=src.get("account_type"),
        collected_at=src.get("collected_at_utc"),
        built_at=(record or {}).get("refreshed_at_utc") or meta.get("created_at_utc"),
        notes=resolution.notes,
    )


# ---------------------------------------------------------------------------
# Freshness
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Freshness:
    """How far the last stored closed candle is behind the configured schedule."""

    status: str
    last_candle_open: pd.Timestamp | None
    expected_last_open: pd.Timestamp | None
    missing_expected_bars: int
    age_hours: float | None
    market_now: str
    threshold: float
    message: str

    @property
    def label(self) -> str:
        """Display label (``Stale Data`` etc.)."""
        return FRESHNESS_LABELS[self.status]

    @property
    def last_candle_close(self) -> pd.Timestamp | None:
        """Close time of the last candle (= prediction origin)."""
        return None if self.last_candle_open is None else self.last_candle_open + ONE_HOUR

    @property
    def is_stale(self) -> bool:
        """True for ``stale``, ``no_data`` and ``clock_mismatch``."""
        return self.status in (STALE, NO_DATA, CLOCK_MISMATCH)


def assess_freshness(
    last_candle_open: pd.Timestamp | None,
    now: datetime | pd.Timestamp,
    rules: GapRules,
    threshold_bars: float,
    *,
    use_schedule: bool = True,
) -> Freshness:
    """Freshness of the data at ``now`` (see module docstring)."""
    now_ts = pd.Timestamp(now)
    now_ts = now_ts.tz_localize("UTC") if now_ts.tzinfo is None else now_ts.tz_convert("UTC")
    market_now = str(rules.categorize(pd.DatetimeIndex([now_ts.floor("h")]))[0])
    if last_candle_open is None:
        return Freshness(NO_DATA, None, None, 0, None, market_now, threshold_bars, "No data.")
    last = pd.Timestamp(last_candle_open).tz_convert("UTC")
    latest_closed_open = now_ts.floor("h") - ONE_HOUR  # its candle closed at floor(now)
    age = float((now_ts - (last + ONE_HOUR)) / ONE_HOUR)
    if last > latest_closed_open:
        return Freshness(
            CLOCK_MISMATCH,
            last,
            None,
            0,
            age,
            market_now,
            threshold_bars,
            "The last stored candle has not closed yet according to the system clock: check the "
            "broker clock settings (data.broker_timezone) and the computer's clock.",
        )
    hours = pd.date_range(last + ONE_HOUR, latest_closed_open, freq="h")
    if use_schedule and len(hours):
        expected = hours[rules.categorize(hours) == "unclassified"]
    else:
        expected = hours
    missing = len(expected)
    expected_last = expected[-1] if missing else last
    if missing == 0:
        status = FRESH
        message = "No candle expected by the configured schedule is missing after the last one."
    else:
        status = DELAYED if missing <= threshold_bars else STALE
        message = (
            f"{missing} H1 candle(s) expected by the configured market schedule have closed "
            f"after the last stored candle (latest expected open "
            f"{expected_last:%Y-%m-%d %H:%M} UTC). Holidays are not known to the schedule."
        )
    return Freshness(status, last, expected_last, missing, age, market_now, threshold_bars, message)


# ---------------------------------------------------------------------------
# Reports (read, never recomputed)
# ---------------------------------------------------------------------------


def read_json_file(path: Path) -> dict[str, Any] | None:
    """A JSON object, ``None`` if missing or unreadable."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("Unreadable JSON %s: %s", path, exc)
        return None
    return data if isinstance(data, dict) else None


def load_quality_report(settings: DashboardSettings) -> dict[str, Any] | None:
    """``artifacts/reports/eda/data_quality.json`` (step 02a, research snapshot)."""
    return read_json_file(settings.path("reports_dir") / "eda" / "data_quality.json")


def load_eda_table(settings: DashboardSettings, name: str) -> pd.DataFrame | None:
    """A table of ``artifacts/reports/eda/tables/<name>.csv`` (``None`` if absent)."""
    path = settings.path("reports_dir") / "eda" / "tables" / f"{name}.csv"
    if not path.is_file():
        return None
    try:
        return pd.read_csv(path)
    except (OSError, ValueError) as exc:
        logger.warning("Unreadable EDA table %s: %s", path, exc)
        return None


def gap_table(candles: pd.DataFrame, rules: GapRules) -> pd.DataFrame:
    """Gaps of the active candles, classified with the configured schedule (step 01 rules)."""
    return detect_gaps(candles, "1h", rules)


def window(frame: pd.DataFrame, *, end: pd.Timestamp, hours: float) -> pd.DataFrame:
    """Rows with open time in ``(end - hours, end]`` (real rows only, never filled)."""
    start = end - pd.Timedelta(hours=hours)
    return frame.loc[(frame.index > start) & (frame.index <= end)]
