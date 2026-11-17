"""Orchestration of step 01: MT5 -> closed candles -> quality report -> raw files.

``collect()`` runs the full download (first run or ``--full-refresh``) or an incremental
update (existing files + a small overlap). ``run_check()`` backs ``--check-only``:
connection, symbol and configuration are inspected and nothing is written.

The MT5 client is passed in already connected, so the flow can be unit-tested with a
mocked MetaTrader5 module and the caller controls the connection lifetime.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.config import get_path, resolve_date_range
from gold_forecast.data.mt5_client import (
    BrokerClock,
    BrokerInfo,
    BrokerTimezoneError,
    MT5Client,
)
from gold_forecast.data.quality import (
    TIME_COLUMN,
    GapRules,
    QualityError,
    QualityReport,
    bar_duration,
    drop_unclosed_candles,
    empty_candles,
    validate_ohlcv,
)
from gold_forecast.data.storage import (
    SCHEMA_VERSION,
    SUPPORTED_FORMATS,
    MergeStats,
    RawPaths,
    backup_existing,
    check_metadata_compatible,
    load_candles,
    merge_candles,
    metadata_differences,
    read_metadata,
    save_dataset,
)

logger = logging.getLogger(__name__)

# Warn when the broker's first candle is this much later than the requested start.
_HISTORY_SHORTFALL_WARNING = timedelta(days=7)


@dataclass(frozen=True)
class CollectionSettings:
    """Everything step 01 needs, resolved from ``base.yaml`` plus CLI overrides."""

    symbol: str
    timeframe: str
    start: datetime
    end: datetime
    broker_timezone: str | None
    broker_time_offset_hours: int
    chunk_days: int
    incremental: bool
    overlap_hours: int
    output_formats: tuple[str, ...]
    raw_dir: Path
    closed_candles_only: bool
    gap_rules: GapRules
    max_unexpected_gap_hours: float

    @classmethod
    def from_config(
        cls,
        config: dict[str, Any],
        now: datetime,
        *,
        symbol: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> CollectionSettings:
        """Resolve settings; ``end`` is clamped to ``now`` (only closed candles exist)."""
        data_cfg = dict(config["data"])
        if str(data_cfg.get("timezone", "UTC")).upper() != "UTC":
            raise ValueError("data.timezone must be 'UTC': all stored timestamps are UTC")
        if start:
            data_cfg["start_date"] = start
        if end:
            data_cfg["end_date"] = end
        start_dt, end_dt = resolve_date_range({"data": data_cfg}, now=now)
        end_dt = min(end_dt, now)
        if start_dt >= end_dt:
            raise ValueError(f"start ({start_dt}) must be before end ({end_dt})")

        coll_cfg = config.get("data_collection", {})
        formats = tuple(coll_cfg.get("output_format", SUPPORTED_FORMATS))
        unknown = set(formats) - set(SUPPORTED_FORMATS)
        if not formats or unknown:
            raise ValueError(
                f"data_collection.output_format must be a subset of {SUPPORTED_FORMATS}"
            )
        quality_cfg = config.get("quality", {})
        return cls(
            symbol=symbol or data_cfg["symbol"],
            timeframe=str(data_cfg["timeframe"]).upper(),
            start=start_dt,
            end=end_dt,
            broker_timezone=data_cfg.get("broker_timezone"),
            broker_time_offset_hours=int(data_cfg.get("broker_time_offset_hours") or 0),
            chunk_days=int(coll_cfg.get("chunk_days", 30)),
            incremental=bool(coll_cfg.get("incremental", True)),
            overlap_hours=int(coll_cfg.get("overlap_hours", 24)),
            output_formats=formats,
            raw_dir=get_path(config, "raw_dir"),
            closed_candles_only=bool(data_cfg.get("closed_candles_only", True)),
            gap_rules=GapRules.from_config(quality_cfg),
            max_unexpected_gap_hours=float(quality_cfg.get("max_unexpected_gap_hours", 3)),
        )

    @property
    def bar(self) -> pd.Timedelta:
        """Bar length of the configured timeframe."""
        return bar_duration(self.timeframe)

    @property
    def paths(self) -> RawPaths:
        """Raw file locations for this symbol / timeframe."""
        return RawPaths.for_dataset(self.raw_dir, self.symbol, self.timeframe)

    def broker_clock(self) -> BrokerClock:
        """Broker clock from the settings (raises if the zone is not configured)."""
        return BrokerClock.from_config(
            {
                "broker_timezone": self.broker_timezone,
                "broker_time_offset_hours": self.broker_time_offset_hours,
            }
        )


# ---------------------------------------------------------------------------
# --check-only
# ---------------------------------------------------------------------------


@dataclass
class CheckResult:
    """Outcome of ``run_check`` (nothing downloaded or written)."""

    broker: BrokerInfo | None
    symbol: str
    estimated_offset_hours: int | None
    configured_offset_hours: float | None
    existing_rows: int | None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when collection could run with the current configuration."""
        return not self.problems


def run_check(client: MT5Client, settings: CollectionSettings, now: datetime) -> CheckResult:
    """Inspect connection, symbol, broker clock and existing files without writing."""
    symbol = client.resolve_symbol(settings.symbol)
    problems: list[str] = []
    estimated = client.estimate_server_utc_offset(symbol, now)
    configured = None
    try:
        clock = settings.broker_clock()
        configured = clock.utc_offset_at(now).total_seconds() / 3600
        if estimated is not None and estimated != configured:
            problems.append(
                f"Configured broker clock is UTC{configured:+g} now, but the latest tick "
                f"implies UTC{estimated:+d}"
            )
    except BrokerTimezoneError as exc:
        problems.append(str(exc))
    if estimated is None:
        logger.warning("Server offset could not be estimated (market closed or no fresh tick)")

    paths = settings.paths
    existing_rows = None
    if paths.has_data():
        meta = read_metadata(paths.metadata)
        existing_rows = meta.get("n_rows") if meta else None
        if meta is None:
            problems.append(f"{paths.metadata.name} is missing; incremental update would stop")
        elif client.broker is not None:
            diffs = metadata_differences(meta, _identity(settings, symbol, client.broker))
            if diffs:
                problems.append("Existing data has a different source: " + "; ".join(diffs))
    return CheckResult(
        broker=client.broker,
        symbol=symbol,
        estimated_offset_hours=estimated,
        configured_offset_hours=configured,
        existing_rows=existing_rows,
        problems=problems,
    )


# ---------------------------------------------------------------------------
# Collection
# ---------------------------------------------------------------------------


@dataclass
class CollectionResult:
    """Outcome of ``collect``."""

    mode: str  # "full" | "incremental" | "up_to_date"
    symbol: str
    timeframe: str
    requested_start: datetime
    requested_end: datetime
    fetch_start: datetime
    n_downloaded: int
    n_rows: int
    data_start: pd.Timestamp | None
    data_end: pd.Timestamp | None
    report: QualityReport
    merge: MergeStats | None = None
    saved_paths: list[Path] = field(default_factory=list)
    backup_dir: Path | None = None


def verify_broker_clock(client: MT5Client, symbol: str, clock: BrokerClock, now: datetime) -> None:
    """Compare the configured clock with the offset implied by the latest tick."""
    configured = clock.utc_offset_at(now).total_seconds() / 3600
    estimated = client.estimate_server_utc_offset(symbol, now)
    if estimated is None:
        logger.warning(
            "Cannot verify the broker clock right now (market closed / no fresh tick); "
            "relying on configured %s%+d (UTC%+g)",
            clock.timezone,
            clock.offset_hours,
            configured,
        )
    elif estimated != configured:
        raise BrokerTimezoneError(
            f"Configured broker clock ({clock.timezone} {clock.offset_hours:+d}h) is "
            f"UTC{configured:+g} now, but the latest {symbol} tick implies UTC{estimated:+d}. "
            "Fix data.broker_timezone / broker_time_offset_hours (run --check-only)."
        )
    else:
        logger.info("Broker clock verified: server time is UTC%+d now", estimated)


def collect(
    client: MT5Client,
    settings: CollectionSettings,
    now: datetime,
    *,
    full_refresh: bool = False,
) -> CollectionResult:
    """Download, merge, validate and save candles. Nothing is written if validation fails."""
    symbol = client.resolve_symbol(settings.symbol)
    clock = settings.broker_clock()
    verify_broker_clock(client, symbol, clock, now)
    broker = client.broker or BrokerInfo(None, None, None, None, None, None)
    identity = _identity(settings, symbol, broker)
    paths = settings.paths
    replace_existing = full_refresh or not settings.incremental

    existing: pd.DataFrame | None = None
    if paths.has_data() and not replace_existing:
        check_metadata_compatible(read_metadata(paths.metadata), identity)
        existing = load_candles(paths)

    if existing is not None and len(existing):
        mode = "incremental"
        fetch_start = (
            existing.index.max() - pd.Timedelta(hours=settings.overlap_hours)
        ).to_pydatetime()
        if settings.start < existing.index.min():
            logger.info(
                "Stored data starts at %s, after the requested start %s; incremental mode only "
                "appends newer candles (use --full-refresh to re-download the full range)",
                existing.index.min(),
                settings.start,
            )
    else:
        mode = "full"
        fetch_start = settings.start

    logger.info(
        "Mode=%s, downloading %s %s from %s to %s (UTC)",
        mode,
        symbol,
        settings.timeframe,
        fetch_start.isoformat(),
        settings.end.isoformat(),
    )
    if fetch_start < settings.end:
        downloaded = client.fetch_rates(
            symbol, settings.timeframe, fetch_start, settings.end, clock, settings.chunk_days
        )
    else:  # --end lies before the stored data: nothing new to download
        downloaded = empty_candles()
    if settings.closed_candles_only:
        downloaded = drop_unclosed_candles(downloaded, now, settings.bar)

    if mode == "full" and len(downloaded):
        first = downloaded.index.min()
        if first - pd.Timestamp(settings.start) > _HISTORY_SHORTFALL_WARNING:
            logger.warning(
                "Broker/terminal history starts at %s, later than the requested %s. Increase "
                "'Max. bars in chart' (currently %s) and load more history in MT5 if needed.",
                first,
                settings.start,
                broker.max_bars,
            )

    merge_stats = None
    if existing is not None:
        data, merge_stats = merge_candles(existing, downloaded)
    else:
        data = downloaded

    report = validate_ohlcv(
        data,
        bar=settings.bar,
        now=now,
        rules=settings.gap_rules,
        max_unexpected_gap_hours=settings.max_unexpected_gap_hours,
        grid_clock=clock,  # H4 grid is aligned on broker server time (ENG-25)
    )
    for line in report.summary_lines():
        logger.info("Quality | %s", line)
    if not report.passed:
        raise QualityError(report)

    result = CollectionResult(
        mode=mode,
        symbol=symbol,
        timeframe=settings.timeframe,
        requested_start=settings.start,
        requested_end=settings.end,
        fetch_start=fetch_start,
        n_downloaded=len(downloaded),
        n_rows=len(data),
        data_start=data.index.min(),
        data_end=data.index.max(),
        report=report,
        merge=merge_stats,
    )
    if merge_stats is not None and merge_stats.n_added == 0 and merge_stats.n_changed == 0:
        result.mode = "up_to_date"
        logger.info("Raw data is already up to date; files left unchanged")
        return result

    if replace_existing and paths.has_data():
        _warn_if_history_shrinks(paths, data)
        result.backup_dir = backup_existing(paths, now)
    metadata = _build_metadata(identity, settings, broker, data, report, now)
    result.saved_paths = save_dataset(data, paths, settings.output_formats, metadata)
    return result


def _warn_if_history_shrinks(paths: RawPaths, new: pd.DataFrame) -> None:
    try:
        previous = load_candles(paths)
    except Exception as exc:  # unreadable old file: it is backed up anyway
        logger.warning("Could not read existing raw data for comparison: %s", exc)
        return
    if previous is not None and len(previous) and previous.index.min() < new.index.min():
        logger.warning(
            "Full refresh covers less history than the existing file (%s vs %s); the previous "
            "files are kept in the backup directory",
            new.index.min(),
            previous.index.min(),
        )


def _identity(settings: CollectionSettings, symbol: str, broker: BrokerInfo) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "symbol": symbol,
        "timeframe": settings.timeframe,
        "timezone": "UTC",
        "broker_server": broker.server,
        "broker_timezone": settings.broker_timezone,
        "broker_time_offset_hours": settings.broker_time_offset_hours,
    }


def _iso(ts: datetime | pd.Timestamp | None) -> str | None:
    return None if ts is None else pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def _build_metadata(
    identity: dict[str, Any],
    settings: CollectionSettings,
    broker: BrokerInfo,
    data: pd.DataFrame,
    report: QualityReport,
    now: datetime,
) -> dict[str, Any]:
    return {
        **identity,
        "source": "MetaTrader5",
        "requested_symbol": settings.symbol,
        "broker_company": broker.company,
        "account_type": broker.account_type,
        "time_semantics": "candle open time, UTC",
        "columns": [TIME_COLUMN, *data.columns],
        "data_start_utc": _iso(data.index.min()),
        "data_end_utc": _iso(data.index.max()),
        "n_rows": len(data),
        "requested_start_utc": _iso(settings.start),
        "collected_at_utc": _iso(now),
        "files": {fmt: settings.paths.data_file(fmt).name for fmt in settings.output_formats},
        "quality": {
            "passed": report.passed,
            "gap_counts": report.gap_counts,
            "warnings": report.warnings,
        },
    }
