"""Cached access to the dashboard services (the only module that uses Streamlit caching).

Cache keys always contain a *file signature* ``(path, mtime_ns, size)``: when a dataset,
registry or checkpoint changes on disk, the key changes and the cached object is not
reused. ``clear_data_caches`` additionally drops every data cache after a successful
refresh. Models (``st.cache_resource``) are keyed by their artifact + registry signature,
so a widget change never reloads a model, while a retrained checkpoint is never served
from a stale cache.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pandas as pd
import streamlit as st

from gold_forecast.dashboard import comparison_service as cmp
from gold_forecast.dashboard import data_service as ds
from gold_forecast.dashboard import history_service as hist
from gold_forecast.dashboard import model_service as ms
from gold_forecast.dashboard.settings import DashboardSettings
from gold_forecast.models.inputs import load_schema

logger = logging.getLogger("gold_forecast.dashboard.app")

INDICATOR_COLUMNS = [
    "close",
    "ema_20",
    "ema_50",
    "ema_200",
    "sma_20",
    "rsi_14",
    "macd_line",
    "macd_signal",
    "macd_hist",
    "atr_14",
    "return_1h",
    "return_std_24",
]


# ---------------------------------------------------------------------------
# Settings and data
# ---------------------------------------------------------------------------


@st.cache_resource(show_spinner=False)
def get_settings() -> DashboardSettings:
    """Configuration (``configs/*.yaml``); restart the app after editing configs."""
    return DashboardSettings.load()


def _resolution_key(settings: DashboardSettings) -> tuple[Any, ...]:
    live, research = ds.live_files(settings), ds.research_files(settings)
    return (
        ds.file_signature(ds.live_record_path(settings)),
        ds.file_signature(live.inference_ready),
        ds.file_signature(research.candles_metadata),
        ds.file_signature(research.inference_ready),
    )


@st.cache_data(show_spinner=False)
def _resolve(_settings: DashboardSettings, key: tuple[Any, ...]) -> ds.SourceResolution:
    return ds.resolve_data_files(_settings)


def resolution(settings: DashboardSettings) -> ds.SourceResolution:
    """Active dataset (live or research)."""
    return _resolve(settings, _resolution_key(settings))


@st.cache_data(show_spinner="Loading candles...", max_entries=4)
def _candles(signature: tuple[str, int, int]) -> pd.DataFrame:
    from pathlib import Path

    return ds.load_candles(Path(signature[0]))


def candles(files: ds.DataFiles) -> pd.DataFrame:
    """Cleaned candles of the active dataset (raises ``DataUnavailableError``)."""
    sig = ds.file_signature(files.candles)
    if sig is None:
        raise ds.DataUnavailableError(
            "No cleaned candles yet: run the data pipeline (steps 01 and 02a)."
        )
    return _candles(sig)


@st.cache_data(show_spinner="Loading dataset...", max_entries=6)
def _frame(signature: tuple[str, int, int], columns: tuple[str, ...] | None) -> pd.DataFrame:
    from pathlib import Path

    return ds.load_frame(Path(signature[0]), list(columns) if columns else None)


def frame(path: Any, columns: list[str] | None = None) -> pd.DataFrame:
    """A step-02b frame of the active dataset (raises ``DataUnavailableError``)."""
    sig = ds.file_signature(path)
    if sig is None:
        raise ds.DataUnavailableError(f"{path.name} not found: run scripts/02_build_dataset.py.")
    return _frame(sig, tuple(columns) if columns else None)


@st.cache_data(show_spinner=False, max_entries=4)
def _gaps(signature: tuple[str, int, int], _rules: Any) -> pd.DataFrame:
    from pathlib import Path

    return ds.gap_table(ds.load_candles(Path(signature[0])), _rules)


def gaps(files: ds.DataFiles, settings: DashboardSettings) -> pd.DataFrame:
    """Gap table of the active candles."""
    return _gaps(ds.file_signature(files.candles), settings.gap_rules)


@st.cache_data(show_spinner=False)
def eda_table(_settings: DashboardSettings, name: str, key: Any) -> pd.DataFrame | None:
    """An EDA table (research snapshot); ``key`` = its file signature."""
    return ds.load_eda_table(_settings, name)


def eda(settings: DashboardSettings, name: str) -> pd.DataFrame | None:
    """EDA table with a file-signature cache key."""
    path = settings.path("reports_dir") / "eda" / "tables" / f"{name}.csv"
    return eda_table(settings, name, ds.file_signature(path))


def clear_data_caches() -> None:
    """Drop every cached dataset (after a successful refresh only)."""
    for fn in (_resolve, _candles, _frame, _gaps, _history, eda_table):
        fn.clear()


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


def _registry_key(settings: DashboardSettings) -> tuple[Any, ...]:
    from gold_forecast.models.registry import ArtifactPaths

    return (
        ds.file_signature(ArtifactPaths.from_settings(settings.model).registry),
        ds.file_signature(settings.dl.paths.registry),
        ds.file_signature(settings.model.dataset_paths()["schema"]),
    )


@st.cache_resource(show_spinner="Reading model registries...", max_entries=2)
def _registries(_settings: DashboardSettings, key: tuple[Any, ...]) -> ms.Registries:
    return ms.read_registries(_settings)


@st.cache_resource(show_spinner=False, max_entries=24)
def _model(
    _settings: DashboardSettings,
    _entry: ms.ModelEntry,
    _registries: ms.Registries,
    name: str,
    artifact_sig: Any,
    registry_key: tuple[Any, ...],
    schema_fp: str | None,
) -> Any:
    return ms.load_model(_entry, _settings, _registries, schema_fp)


@st.cache_resource(show_spinner="Checking models...", max_entries=2)
def _schema(_settings: DashboardSettings, key: tuple[Any, ...]) -> Any:
    try:
        return load_schema(_settings.model)
    except (FileNotFoundError, ValueError, KeyError) as exc:
        logger.warning("Feature schema unavailable: %s", exc)
        return None


@dataclass
class ModelState:
    """Registries, catalogue, statuses and the validation selection."""

    registries: ms.Registries
    schema: Any
    entries: dict[str, ms.ModelEntry]
    checks: dict[str, ms.ModelCheck]
    best: dict[int, ms.BestChoice]
    loader: Any

    @property
    def n_available(self) -> int:
        """Available models."""
        return sum(c.available for c in self.checks.values())


@st.cache_resource(show_spinner="Loading and verifying models...", max_entries=2)
def _checks(
    _settings: DashboardSettings,
    _entries: dict[str, ms.ModelEntry],
    _registries: ms.Registries,
    _schema: Any,
    key: tuple[Any, ...],
) -> dict[str, ms.ModelCheck]:
    loader = make_loader(_settings, _registries, _schema, key)
    return ms.check_all(_entries, _registries, _schema, loader)


def make_loader(settings: DashboardSettings, registries: ms.Registries, schema: Any, key: Any):
    """Cached model loader keyed by artifact + registry signatures."""
    fp = getattr(schema, "fingerprint", None)

    def loader(entry: ms.ModelEntry) -> Any:
        sig = ds.file_signature(entry.artifact) if entry.artifact else None
        return _model(settings, entry, registries, entry.name, sig, key, fp)

    return loader


def models(settings: DashboardSettings) -> ModelState:
    """Model catalogue with verified statuses (cached until an artifact changes)."""
    key = _registry_key(settings)
    registries = _registries(settings, key)
    schema = _schema(settings, key)
    entries = ms.catalog(settings, registries)
    artifacts = tuple(
        ds.file_signature(e.artifact) if e.artifact else None for e in entries.values()
    )
    checks = _checks(settings, entries, registries, schema, (*key, artifacts))
    best = ms.best_validation(registries, settings.horizons)
    loader = make_loader(settings, registries, schema, key)
    return ModelState(registries, schema, entries, checks, best, loader)


# ---------------------------------------------------------------------------
# Comparison and history
# ---------------------------------------------------------------------------


@st.cache_data(show_spinner="Comparing models on common samples...", max_entries=4)
def _comparison(_settings: DashboardSettings, split: str, key: Any) -> cmp.ComparisonResult:
    return cmp.compare_split(_settings, split)


def comparison(settings: DashboardSettings, split: str) -> cmp.ComparisonResult:
    """Common-sample comparison of a split (cached until a prediction file changes)."""
    folder = settings.model.predictions_dir
    files = sorted(folder.glob(f"*/*_{split}.parquet")) if folder.is_dir() else []
    key = tuple(ds.file_signature(p) for p in files)
    return _comparison(settings, split, key)


@st.cache_data(show_spinner=False, max_entries=4)
def _history(signature: Any, path_str: str) -> pd.DataFrame:
    from pathlib import Path

    return hist.read_history(Path(path_str))


def history(settings: DashboardSettings) -> pd.DataFrame:
    """Forecast log (raises ``HistoryCorruptedError``)."""
    path = settings.history_path
    return _history(ds.file_signature(path), str(path))


# ---------------------------------------------------------------------------
# One object per page run
# ---------------------------------------------------------------------------


@dataclass
class AppState:
    """What every page needs, built once per rerun from the caches."""

    settings: DashboardSettings
    resolution: ds.SourceResolution
    candles: pd.DataFrame | None
    source: ds.SourceInfo
    freshness: ds.Freshness
    data_error: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def files(self) -> ds.DataFiles:
        """Active dataset files."""
        return self.resolution.files

    @property
    def local_tz(self) -> str | None:
        """Display time zone when the user enabled it."""
        show = st.session_state.get("show_local_time", self.settings.show_local_time)
        return self.settings.display_timezone if show else None


def app_state() -> AppState:
    """Settings, active data, provenance and freshness (never raises for missing data)."""
    settings = get_settings()
    res = resolution(settings)
    data, error = None, None
    try:
        data = candles(res.files)
    except ds.DataUnavailableError as exc:
        error = str(exc)
    except (OSError, ValueError) as exc:
        logger.exception("Cannot load candles")
        error = f"Cannot read the candle file ({type(exc).__name__})."
    info = ds.describe_source(res, data)
    fresh = ds.assess_freshness(
        info.last_candle,
        datetime.now(UTC),
        settings.gap_rules,
        settings.stale_threshold_hours,
        use_schedule=settings.use_market_schedule,
    )
    return AppState(settings, res, data, info, fresh, error)
