"""Manual "Refresh XAUUSD Data": MT5 -> raw -> cleaned -> features -> live inference data.

Runs only when the user presses the button; reuses the pipeline functions (nothing is
copied):

1. environment check: Windows + ``MetaTrader5`` package (otherwise read-only mode);
2. ``MT5Client.connect`` + ``collect.collect`` (step 01, incremental): symbol resolution,
   broker-clock check, metadata identity check, merge, quality validation, atomic write of
   ``data/raw``. If validation fails nothing is written;
3. ``cleaning.clean_candles`` (step 02a rules) on the raw file; blocking errors stop here;
4. ``dataset.build_dataset`` (step 02b) on the cleaned candles; every check must pass and
   the feature schema fingerprint must equal the one the models were trained with (no
   retraining, ever);
5. writes ``data/live/<stem>_cleaned.parquet`` (+ meta), ``<stem>_features.parquet`` and
   ``<stem>_inference_ready.parquet``, then ``refresh_record.json`` last (commit marker).

What is never touched: ``data/interim``, ``data/processed`` (features, splits, schema) and
every model artifact - the research datasets and the train/validation/test boundaries stay
exactly as the models were evaluated on them. Heavy EDA reports and figures are not
regenerated. On any failure the previous live files and the cache stay as they were.

The MT5 connection is read-only: no order function is ever called.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from gold_forecast.analysis.eda import write_json
from gold_forecast.config import load_env
from gold_forecast.dashboard.data_service import (
    live_files,
    live_record_path,
    trained_schema_fingerprint,
)
from gold_forecast.dashboard.model_service import safe_message
from gold_forecast.dashboard.settings import DashboardSettings
from gold_forecast.data.cleaning import (
    CleaningSettings,
    clean_candles,
    load_raw_input,
    save_cleaned_dataset,
)
from gold_forecast.data.collect import CollectionSettings, collect
from gold_forecast.data.dataset import DatasetSettings, build_dataset, write_frame
from gold_forecast.data.mt5_client import MT5Client, MT5Credentials, MT5Error
from gold_forecast.data.quality import QualityError, validate_ohlcv
from gold_forecast.data.storage import MetadataMismatchError

logger = logging.getLogger(__name__)

STEP_OK, STEP_FAILED, STEP_SKIPPED = "ok", "failed", "skipped"


@dataclass
class RefreshStep:
    """One step of the refresh, for display."""

    name: str
    status: str
    detail: str


@dataclass
class RefreshResult:
    """Outcome of ``refresh_data``."""

    success: bool
    message: str
    steps: list[RefreshStep] = field(default_factory=list)
    raw_updated: bool = False
    live_written: bool = False
    record: dict[str, Any] | None = None


def mt5_environment() -> tuple[bool, str]:
    """Whether a refresh can be attempted here (does not import or start MT5)."""
    if sys.platform != "win32":
        return False, "MetaTrader 5 only runs on Windows: read-only mode."
    if importlib.util.find_spec("MetaTrader5") is None:
        return False, (
            "The MetaTrader5 package is not installed (pip install -e .[mt5]): read-only mode."
        )
    return True, "MetaTrader5 package installed (the terminal must be running and logged in)."


def refresh_data(
    settings: DashboardSettings,
    *,
    now: datetime | None = None,
    client_factory: Callable[[], MT5Client] | None = None,
    progress: Callable[[str], None] | None = None,
) -> RefreshResult:
    """Run the refresh (see module docstring). Never raises for expected failures."""
    now = now or datetime.now(UTC)
    report = progress or (lambda _msg: None)
    steps: list[RefreshStep] = []

    def fail(step: str, detail: str, message: str, **kw: Any) -> RefreshResult:
        steps.append(RefreshStep(step, STEP_FAILED, detail))
        logger.error("Refresh failed at %s: %s", step, detail)
        return RefreshResult(False, message, steps, **kw)

    # 1. environment ------------------------------------------------------------------
    if client_factory is None:
        ok, detail = mt5_environment()
        if not ok:
            return fail("Environment", detail, "Refresh unavailable: " + detail)
        load_env()

        def client_factory() -> MT5Client:
            return MT5Client(MT5Credentials.from_env())

    steps.append(RefreshStep("Environment", STEP_OK, "MT5 client available."))
    config = settings.config
    trained_fp = trained_schema_fingerprint(settings)
    if trained_fp is None:
        return fail(
            "Environment",
            "The training feature schema (data/processed) is missing.",
            "Refresh refused: no trained feature schema to check the new data against.",
        )

    # 2. MT5 incremental collection (step 01) ---------------------------------------
    report("Connecting to MetaTrader 5 and downloading new candles...")
    try:
        coll_settings = CollectionSettings.from_config(config, now)
        client = client_factory()
        client.connect()
        try:
            collected = collect(client, coll_settings, now)
            broker = client.broker
        finally:
            client.shutdown()
    except (MT5Error, QualityError, MetadataMismatchError, ValueError, KeyError, OSError) as exc:
        return fail(
            "MT5 collection",
            safe_message(exc),
            "Refresh failed while collecting data; existing data was kept.",
        )
    raw_updated = bool(collected.saved_paths)
    steps.append(
        RefreshStep(
            "MT5 collection",
            STEP_OK,
            f"{collected.mode}: {collected.n_downloaded} candles downloaded, "
            f"{collected.merge.n_added if collected.merge else collected.n_rows} new; "
            f"raw data ends {collected.data_end}.",
        )
    )

    # 3. Cleaning (step 02a rules, no EDA) -------------------------------------------
    report("Cleaning candles (step 02a rules)...")
    try:
        raw = load_raw_input(settings.path("raw_dir"), settings.symbol, settings.timeframe)
        cleaned = clean_candles(
            raw.table, CleaningSettings.from_config(config), raw.metadata, raw.source
        )
    except (OSError, ValueError, KeyError) as exc:
        return fail(
            "Cleaning",
            safe_message(exc),
            "Refresh failed during cleaning.",
            raw_updated=raw_updated,
        )
    if not cleaned.report.passed:
        return fail(
            "Cleaning",
            "; ".join(cleaned.report.errors),
            "Raw data was updated, but cleaning found blocking errors: live data not updated.",
            raw_updated=raw_updated,
        )
    steps.append(
        RefreshStep("Cleaning", STEP_OK, f"{cleaned.report.cleaned_rows:,} clean candles.")
    )

    # 4. Features (step 02b) ---------------------------------------------------------
    report("Building features (step 02b pipeline)...")
    try:
        ds_settings = DatasetSettings.from_configs(config, settings.feature_config)
        quality = validate_ohlcv(cleaned.data, bar=ds_settings.bar, rules=ds_settings.gap_rules)
        if quality.errors:
            raise ValueError("; ".join(quality.errors))
        built = build_dataset(cleaned.data, ds_settings, lookahead=False)
    except (ValueError, KeyError) as exc:
        return fail(
            "Features",
            safe_message(exc),
            "Refresh failed while building features.",
            raw_updated=raw_updated,
        )
    failed = [c["check"] for c in built.checks if not c["passed"]]
    if failed:
        return fail(
            "Features",
            f"Failed checks: {failed}",
            "Feature checks failed.",
            raw_updated=raw_updated,
        )
    if built.schema.fingerprint != trained_fp:
        return fail(
            "Schema",
            f"New features have schema {built.schema.fingerprint}, models were trained on "
            f"{trained_fp} (configs/features.yaml changed?).",
            "Refresh refused: the feature schema no longer matches the trained models "
            "(retraining would be needed; the dashboard never retrains).",
            raw_updated=raw_updated,
        )
    if built.inference_ready.empty:
        return fail(
            "Features",
            "No feature-complete row.",
            "No usable inference row.",
            raw_updated=raw_updated,
        )
    steps.append(
        RefreshStep(
            "Features",
            STEP_OK,
            f"{len(built.inference_ready):,} inference-ready rows; schema {trained_fp} matches.",
        )
    )

    # 5. Write live files, record last ----------------------------------------------
    report("Writing live dataset...")
    files = live_files(settings)
    try:
        # Order matters: if a write fails midway, the inference file no longer matches the
        # previous record and data_service falls back to the research snapshot.
        write_frame(built.features, files.features)
        write_frame(built.inference_ready, files.inference_ready)
        save_cleaned_dataset(cleaned, settings.live_data_dir, now=now)
        report_ = cleaned.report
        record = {
            "status": "success",
            "refreshed_at_utc": f"{now.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}",
            "symbol": settings.symbol,
            "timeframe": settings.timeframe,
            "broker_server": getattr(broker, "server", None),
            "collection_mode": collected.mode,
            "n_downloaded": collected.n_downloaded,
            "n_added": collected.merge.n_added if collected.merge else collected.n_rows,
            "cleaned_rows": report_.cleaned_rows,
            "candles_last_utc": report_.end_utc,
            "inference_rows": len(built.inference_ready),
            "inference_last_candle_utc": f"{built.inference_ready.index[-1]:%Y-%m-%dT%H:%M:%SZ}",
            "schema_fingerprint": built.schema.fingerprint,
            "quality": {
                "passed": bool(report_.passed),
                "warnings": list(report_.warnings),
            },
            "note": "Research datasets (data/interim, data/processed) were not modified.",
        }
        write_json(record, live_record_path(settings))
    except OSError as exc:
        return fail(
            "Write",
            safe_message(exc),
            "Could not write the live dataset (permissions / disk?); previous data kept.",
            raw_updated=raw_updated,
        )
    steps.append(RefreshStep("Write", STEP_OK, f"Live data up to {record['candles_last_utc']}."))
    return RefreshResult(
        True,
        f"Data refreshed: last closed candle {record['candles_last_utc']}.",
        steps,
        raw_updated=raw_updated,
        live_written=True,
        record=record,
    )
