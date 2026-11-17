"""Cleaning of raw H1 candles: raw file -> validated, de-duplicated canonical candles.

Flow (``clean_candles``), applied to a *copy* of the raw rows - ``data/raw/`` is never
modified:

    1. schema      required columns, UTC timestamp column, numeric value columns
    2. missing     per-column missing / non-finite counts (reported before any change)
    3. sort        stable sort by time
    4. duplicates  same timestamp + identical OHLC -> keep the first row (counted);
                   same timestamp + different OHLC -> *conflict*: stop (default) or drop
                   every row of that timestamp; a version is never picked silently
    5. row checks  NaT time, NaN/Inf/<= 0 prices, high/low inconsistency, missing,
                   negative or non-integer volume/spread, timestamps off the bar grid
                   -> rows are removed and reported (default) or the export stops.
                   Prices are never repaired, filled or interpolated.
    6. gaps        ``quality.detect_gaps``: weekend / daily_break / unclassified. Gaps are
                   reported, never filled (no synthetic candles).
    7. final check ``quality.validate_ohlcv`` on the cleaned frame must pass.
    8. outliers    statistical screening of valid 1h returns (IQR, robust z, rolling
                   robust z). Candidates are only FLAGGED for research, never removed:
                   a large move in gold is usually a real market event, not a data error.

Blocking problems are collected in ``CleaningReport.errors``; the cleaned dataset must
not be exported when there is any (``save_cleaned_dataset`` refuses).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.statistics import (
    hourly_returns,
    iqr_bounds,
    robust_zscore,
    rolling_robust_zscore,
)
from gold_forecast.data.mt5_client import BrokerClock
from gold_forecast.data.quality import (
    NON_NEGATIVE_COLUMNS,
    PRICE_COLUMNS,
    REQUIRED_COLUMNS,
    TIME_COLUMN,
    GapRules,
    bar_duration,
    detect_gaps,
    empty_candles,
    misaligned_to_bar_grid,
    normalize_columns,
    validate_ohlcv,
)
from gold_forecast.data.storage import (
    SCHEMA_VERSION,
    RawPaths,
    dataset_stem,
    read_csv_table,
    read_metadata,
    read_parquet_table,
    write_metadata,
    write_parquet,
)

logger = logging.getLogger(__name__)

CONFLICT_POLICIES = ("error", "drop")
INVALID_ROW_POLICIES = ("drop", "error")
OUTLIER_METHODS = ("iqr", "robust_z", "rolling_z")
VOLUME_COLUMNS: tuple[str, ...] = NON_NEGATIVE_COLUMNS  # tick_volume, spread, real_volume
# Row-level rules, in report order. Each maps to a boolean column of ``row_violations``.
ROW_RULES: tuple[str, ...] = (
    "invalid_timestamp",
    "misaligned_timestamp",
    "price_missing",
    "price_infinite",
    "price_non_positive",
    "high_below_open_low_close",
    "low_above_open_high_close",
    "volume_missing",
    "volume_negative",
    "volume_not_integer",
)
# Rules that indicate a systematic problem (e.g. wrong broker clock): always blocking.
SYSTEMATIC_RULES: tuple[str, ...] = ("misaligned_timestamp",)
METADATA_IDENTITY_KEYS: tuple[str, ...] = (
    "source",
    "broker_server",
    "broker_company",
    "account_type",
    "broker_timezone",
    "broker_time_offset_hours",
    "collected_at_utc",
)


class CleaningError(RuntimeError):
    """Raised when a cleaned dataset with blocking errors is about to be exported."""


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OutlierSettings:
    """Thresholds for the statistical screening of 1h returns (``cleaning.outliers``)."""

    iqr_k: float = 3.0
    robust_z_threshold: float = 5.0
    rolling_window: int = 168
    rolling_min_periods: int = 48
    rolling_z_threshold: float = 5.0
    min_methods: int = 3

    def __post_init__(self) -> None:
        if not 1 <= self.min_methods <= len(OUTLIER_METHODS):
            raise ValueError(f"min_methods must be between 1 and {len(OUTLIER_METHODS)}")

    @classmethod
    def from_config(cls, cfg: dict[str, Any] | None) -> OutlierSettings:
        """Build from the ``cleaning.outliers`` mapping (defaults for missing keys)."""
        cfg = cfg or {}
        default = cls()
        return cls(
            iqr_k=float(cfg.get("iqr_k", default.iqr_k)),
            robust_z_threshold=float(cfg.get("robust_z_threshold", default.robust_z_threshold)),
            rolling_window=int(cfg.get("rolling_window", default.rolling_window)),
            rolling_min_periods=int(cfg.get("rolling_min_periods", default.rolling_min_periods)),
            rolling_z_threshold=float(cfg.get("rolling_z_threshold", default.rolling_z_threshold)),
            min_methods=int(cfg.get("min_methods", default.min_methods)),
        )


@dataclass(frozen=True)
class CleaningSettings:
    """Everything ``clean_candles`` needs, usually built with ``from_config``."""

    symbol: str = "XAUUSD"
    timeframe: str = "H1"
    duplicate_conflict_policy: str = "error"
    invalid_row_policy: str = "drop"
    max_invalid_row_ratio: float = 0.001
    max_unexpected_gap_hours: float = 3.0
    gap_rules: GapRules = field(default_factory=GapRules)
    outliers: OutlierSettings = field(default_factory=OutlierSettings)
    # Broker server clock used for the bar-grid check (required for bars longer than 1h,
    # e.g. H4, whose grid is aligned on server time - ENG-25). None = UTC grid.
    broker_clock: BrokerClock | None = None

    def __post_init__(self) -> None:
        if self.duplicate_conflict_policy not in CONFLICT_POLICIES:
            raise ValueError(
                f"duplicate_conflict_policy must be one of {CONFLICT_POLICIES}, "
                f"got {self.duplicate_conflict_policy!r}"
            )
        if self.invalid_row_policy not in INVALID_ROW_POLICIES:
            raise ValueError(
                f"invalid_row_policy must be one of {INVALID_ROW_POLICIES}, "
                f"got {self.invalid_row_policy!r}"
            )
        if not 0 <= self.max_invalid_row_ratio <= 1:
            raise ValueError("max_invalid_row_ratio must be in [0, 1]")
        if bar_duration(self.timeframe) > pd.Timedelta(hours=1) and self.broker_clock is None:
            raise ValueError(
                f"Cleaning {self.timeframe} candles needs the broker clock: their bar grid is "
                "aligned on server time (set data.broker_timezone in configs/base.yaml)"
            )

    @property
    def bar(self) -> pd.Timedelta:
        """Bar length of ``timeframe``."""
        return bar_duration(self.timeframe)

    @classmethod
    def from_config(cls, config: dict[str, Any], symbol: str | None = None) -> CleaningSettings:
        """Build from ``base.yaml`` sections ``data``, ``quality`` and ``cleaning``."""
        cleaning = config.get("cleaning", {}) or {}
        quality = config.get("quality", {}) or {}
        default = cls()
        return cls(
            symbol=symbol or config["data"]["symbol"],
            timeframe=config["data"]["timeframe"],
            duplicate_conflict_policy=cleaning.get(
                "duplicate_conflict_policy", default.duplicate_conflict_policy
            ),
            invalid_row_policy=cleaning.get("invalid_row_policy", default.invalid_row_policy),
            max_invalid_row_ratio=float(
                cleaning.get("max_invalid_row_ratio", default.max_invalid_row_ratio)
            ),
            max_unexpected_gap_hours=float(
                quality.get("max_unexpected_gap_hours", default.max_unexpected_gap_hours)
            ),
            gap_rules=GapRules.from_config(quality),
            outliers=OutlierSettings.from_config(cleaning.get("outliers")),
            broker_clock=(
                BrokerClock.from_config(config["data"])
                if config["data"].get("broker_timezone")
                else None
            ),
        )


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


@dataclass
class RawInput:
    """Raw rows exactly as stored, plus where they came from."""

    table: pd.DataFrame
    source: Path
    file_format: str
    metadata: dict[str, Any] | None
    metadata_path: Path


def read_candle_table(path: Path) -> pd.DataFrame:
    """Read a ``.parquet`` or ``.csv`` candle file as stored (no sort, no de-dup)."""
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        return read_parquet_table(path)
    if suffix == ".csv":
        return read_csv_table(path)
    raise ValueError(f"Unsupported input file type {path.suffix!r}; use .parquet or .csv")


def metadata_path_for(data_path: Path) -> Path:
    """``<dir>/<stem>.meta.json`` next to a data file (``xauusd_h1.csv`` -> ``xauusd_h1``)."""
    return data_path.with_name(f"{data_path.stem}.meta.json")


def locate_raw_file(
    raw_dir: Path, symbol: str, timeframe: str, input_path: str | Path | None = None
) -> Path:
    """Return the raw data file to read: ``input_path`` if given, else Parquet, else CSV."""
    if input_path is not None:
        path = Path(input_path)
        if not path.is_file():
            raise FileNotFoundError(f"Input file not found: {path}")
        return path
    paths = RawPaths.for_dataset(raw_dir, symbol, timeframe)
    if paths.parquet.is_file():
        return paths.parquet
    if paths.csv.is_file():
        logger.warning("%s not found; falling back to %s", paths.parquet.name, paths.csv.name)
        return paths.csv
    raise FileNotFoundError(
        f"No raw data for {symbol} {timeframe} in {raw_dir} (expected {paths.parquet.name} "
        f"or {paths.csv.name}). Collect it first: python scripts/01_collect_data.py"
    )


def load_raw_input(
    raw_dir: Path, symbol: str, timeframe: str, input_path: str | Path | None = None
) -> RawInput:
    """Locate and read the raw file and its metadata JSON (read-only)."""
    source = locate_raw_file(raw_dir, symbol, timeframe, input_path)
    table = read_candle_table(source)
    meta_path = metadata_path_for(source)
    logger.info("Loaded %d raw rows from %s", len(table), source)
    return RawInput(
        table=table,
        source=source,
        file_format=source.suffix.lower().lstrip("."),
        metadata=read_metadata(meta_path),
        metadata_path=meta_path,
    )


def check_metadata(
    metadata: dict[str, Any] | None, settings: CleaningSettings, n_rows: int | None = None
) -> tuple[list[str], list[str]]:
    """Compare provenance metadata with the expected dataset. Returns ``(errors, warnings)``.

    Symbol, timeframe, time zone or schema mismatches are errors (the file is not the
    dataset we think it is). Missing metadata and row-count drift are warnings.
    """
    errors: list[str] = []
    warnings: list[str] = []
    if metadata is None:
        warnings.append(
            "No metadata JSON next to the input file: broker, symbol and clock cannot be verified"
        )
        return errors, warnings
    expected = {
        "symbol": settings.symbol,
        "timeframe": settings.timeframe,
        "timezone": "UTC",
        "schema_version": SCHEMA_VERSION,
    }
    for key, value in expected.items():
        if metadata.get(key) != value:
            errors.append(f"Metadata {key}={metadata.get(key)!r}, expected {value!r}")
    if not metadata.get("broker_server"):
        warnings.append("Metadata has no broker_server: the data source cannot be verified")
    if n_rows is not None and metadata.get("n_rows") not in (None, n_rows):
        warnings.append(
            f"Metadata says {metadata.get('n_rows')} rows but the file has {n_rows} "
            "(file edited after collection?)"
        )
    return errors, warnings


# ---------------------------------------------------------------------------
# Individual checks (pure: inputs are never modified)
# ---------------------------------------------------------------------------


def validate_schema(table: pd.DataFrame) -> list[str]:
    """Blocking schema problems of a flat raw table (``time`` as a column)."""
    errors: list[str] = []
    missing = [c for c in (TIME_COLUMN, *REQUIRED_COLUMNS) if c not in table.columns]
    if missing:
        errors.append(f"Missing required columns: {missing}")
    if TIME_COLUMN in table.columns:
        dtype = table[TIME_COLUMN].dtype
        if not isinstance(dtype, pd.DatetimeTZDtype):
            errors.append(f"'time' must be a timezone-aware timestamp column, got {dtype}")
        elif str(dtype.tz) != "UTC":
            errors.append(f"'time' must be in UTC, got {dtype.tz}")
    non_numeric = [
        c
        for c in REQUIRED_COLUMNS
        if c in table.columns and not pd.api.types.is_numeric_dtype(table[c])
    ]
    if non_numeric:
        errors.append(f"Non-numeric value columns: {non_numeric}")
    return errors


def missing_value_summary(table: pd.DataFrame) -> dict[str, dict[str, float]]:
    """Missing (NaN/NaT) and infinite counts and ratios per column."""
    n = len(table)
    out: dict[str, dict[str, float]] = {}
    for col in (TIME_COLUMN, *REQUIRED_COLUMNS):
        if col not in table.columns:
            continue
        values = table[col]
        n_missing = int(values.isna().sum())
        n_inf = (
            int(np.isinf(values.to_numpy(dtype="float64", na_value=np.nan)).sum())
            if col != TIME_COLUMN and pd.api.types.is_numeric_dtype(values)
            else 0
        )
        out[col] = {
            "missing": n_missing,
            "missing_ratio": n_missing / n if n else 0.0,
            "infinite": n_inf,
        }
    return out


def zero_value_counts(table: pd.DataFrame) -> dict[str, int]:
    """Counts of exact zeros in volume/spread columns (informational, not errors)."""
    return {col: int((table[col] == 0).sum()) for col in VOLUME_COLUMNS if col in table.columns}


@dataclass
class DuplicateFindings:
    """Duplicated timestamps split into harmless copies and conflicts."""

    exact_extra: np.ndarray  # bool per row: redundant copy (OHLC identical to an earlier row)
    conflict: np.ndarray  # bool per row: belongs to a timestamp with differing OHLC
    n_duplicated_timestamps: int = 0
    n_exact_extra_rows: int = 0
    n_exact_with_volume_difference: int = 0
    n_conflicting_timestamps: int = 0
    n_conflicting_rows: int = 0
    conflict_examples: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable summary."""
        return {
            "duplicated_timestamps": self.n_duplicated_timestamps,
            "exact_duplicate_rows_removed": self.n_exact_extra_rows,
            "exact_duplicates_with_volume_difference": self.n_exact_with_volume_difference,
            "conflicting_timestamps": self.n_conflicting_timestamps,
            "conflicting_rows": self.n_conflicting_rows,
            "conflict_examples": self.conflict_examples,
        }


def find_duplicates(table: pd.DataFrame, max_examples: int = 10) -> DuplicateFindings:
    """Classify rows sharing a timestamp (rows with NaT time are ignored here).

    - *Exact* duplicates: same time and identical open/high/low/close; every copy after
      the first is marked redundant (volume/spread differences are counted separately).
    - *Conflicts*: same time but different OHLC; every row of that timestamp is marked.
    """
    n = len(table)
    exact_extra = np.zeros(n, dtype=bool)
    conflict = np.zeros(n, dtype=bool)
    findings = DuplicateFindings(exact_extra=exact_extra, conflict=conflict)
    has_time = table[TIME_COLUMN].notna().to_numpy()
    dup_any = table[TIME_COLUMN].duplicated(keep=False).to_numpy() & has_time
    if not dup_any.any():
        return findings

    dups = table.loc[dup_any, [TIME_COLUMN, *PRICE_COLUMNS]]
    versions = dups.drop_duplicates().groupby(TIME_COLUMN).size()
    conflict_times = versions.index[versions > 1]
    conflict[:] = table[TIME_COLUMN].isin(conflict_times).to_numpy() & has_time

    key = [TIME_COLUMN, *PRICE_COLUMNS]
    redundant = table.duplicated(subset=key, keep="first").to_numpy() & has_time & ~conflict
    exact_extra[:] = redundant
    full_copy = table.duplicated(subset=[TIME_COLUMN, *REQUIRED_COLUMNS], keep="first").to_numpy()

    findings.n_duplicated_timestamps = int(table.loc[dup_any, TIME_COLUMN].nunique())
    findings.n_exact_extra_rows = int(redundant.sum())
    findings.n_exact_with_volume_difference = int((redundant & ~full_copy).sum())
    findings.n_conflicting_timestamps = len(conflict_times)
    findings.n_conflicting_rows = int(conflict.sum())
    for ts in conflict_times[:max_examples]:
        rows = table.loc[table[TIME_COLUMN] == ts, list(PRICE_COLUMNS)]
        findings.conflict_examples.append(
            {"time": _iso(ts), "versions": rows.astype("float64").to_dict(orient="records")}
        )
    return findings


def row_violations(
    table: pd.DataFrame, bar: pd.Timedelta, clock: BrokerClock | None = None
) -> pd.DataFrame:
    """One boolean column per rule in ``ROW_RULES`` (True = row breaks the rule).

    ``misaligned_timestamp`` is checked on the broker server-time grid when ``clock`` is
    given (H4 bars open at 00/04/08... server time, not on the UTC 4h grid) and on the
    UTC grid otherwise (``quality.misaligned_to_bar_grid``).
    """
    time = table[TIME_COLUMN]
    prices = table[list(PRICE_COLUMNS)].astype("float64")
    vols = table[list(VOLUME_COLUMNS)].astype("float64")
    o, h, lo, c = (prices[col] for col in PRICE_COLUMNS)
    invalid_time = time.isna()
    off_grid = misaligned_to_bar_grid(pd.DatetimeIndex(time), bar, clock)
    misaligned = ~invalid_time & pd.Series(off_grid, index=table.index)
    finite_vol = vols.where(np.isfinite(vols))
    flags = pd.DataFrame(
        {
            "invalid_timestamp": invalid_time,
            "misaligned_timestamp": misaligned,
            "price_missing": prices.isna().any(axis=1),
            "price_infinite": np.isinf(prices).any(axis=1),
            "price_non_positive": (prices <= 0).any(axis=1),
            # Comparisons with NaN are False, so these only fire on finite values.
            "high_below_open_low_close": h < pd.concat([o, lo, c], axis=1).max(axis=1),
            "low_above_open_high_close": lo > pd.concat([o, h, c], axis=1).min(axis=1),
            "volume_missing": (~np.isfinite(vols)).any(axis=1),
            "volume_negative": (vols < 0).any(axis=1),
            "volume_not_integer": (finite_vol.notna() & (finite_vol % 1 != 0)).any(axis=1),
        },
        index=table.index,
    )
    return flags[list(ROW_RULES)]


def detect_return_outliers(
    df: pd.DataFrame, settings: OutlierSettings | None = None, bar: pd.Timedelta | None = None
) -> pd.DataFrame:
    """Score every valid 1h return of canonical candles with three methods.

    Columns: ``return``, ``iqr_flag``, ``robust_z``, ``robust_z_flag``, ``rolling_z``,
    ``rolling_z_flag``, ``n_methods`` and ``is_candidate`` (``n_methods >= min_methods``),
    plus ``open/high/low/close`` and ``range_pct`` for context. Only rows with a valid
    1h return are included. Nothing is removed from ``df``.

    The IQR fences and the global robust z use the whole sample (research only); the
    rolling score uses past returns only.
    """
    settings = settings or OutlierSettings()
    bar = bar or pd.Timedelta(hours=1)
    r = hourly_returns(df, bar)["return"].dropna()
    lower, upper = iqr_bounds(r, settings.iqr_k)
    out = df.loc[r.index, list(PRICE_COLUMNS)].copy()
    out["return"] = r
    out["range_pct"] = (out["high"] - out["low"]) / out["open"]
    out["iqr_flag"] = (r < lower) | (r > upper)
    out["robust_z"] = robust_zscore(r)
    out["robust_z_flag"] = out["robust_z"].abs() > settings.robust_z_threshold
    out["rolling_z"] = rolling_robust_zscore(
        r, settings.rolling_window, settings.rolling_min_periods
    )
    out["rolling_z_flag"] = out["rolling_z"].abs() > settings.rolling_z_threshold
    flags = [f"{m}_flag" for m in OUTLIER_METHODS]
    out["n_methods"] = out[flags].sum(axis=1).astype("int64")
    out["is_candidate"] = out["n_methods"] >= settings.min_methods
    out.attrs["iqr_bounds"] = (lower, upper)
    out.attrs["min_methods"] = settings.min_methods
    return out


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


@dataclass
class CleaningReport:
    """Everything that was found and done. ``errors`` block the export."""

    symbol: str = ""
    timeframe: str = ""
    source_file: str | None = None
    source_format: str | None = None
    source_metadata: dict[str, Any] = field(default_factory=dict)
    original_rows: int = 0
    cleaned_rows: int = 0
    start_utc: str | None = None
    end_utc: str | None = None
    input_sorted: bool = True
    missing_values: dict[str, dict[str, float]] = field(default_factory=dict)
    zero_values: dict[str, int] = field(default_factory=dict)
    duplicates: dict[str, Any] = field(default_factory=dict)
    invalid_rows: dict[str, Any] = field(default_factory=dict)
    gaps: dict[str, Any] = field(default_factory=dict)
    outliers: dict[str, Any] = field(default_factory=dict)
    flat_candles: int = 0
    final_validation: dict[str, Any] = field(default_factory=dict)
    actions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """True when there is no blocking error."""
        return not self.errors

    @property
    def removed_rows(self) -> int:
        """Rows present in the raw input but not in the cleaned output."""
        return self.original_rows - self.cleaned_rows

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable report."""
        return {
            "passed": self.passed,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "source_file": self.source_file,
            "source_format": self.source_format,
            "source_metadata": self.source_metadata,
            "original_rows": self.original_rows,
            "cleaned_rows": self.cleaned_rows,
            "removed_rows": self.removed_rows,
            "start_utc": self.start_utc,
            "end_utc": self.end_utc,
            "input_sorted": self.input_sorted,
            "missing_values": self.missing_values,
            "zero_values": self.zero_values,
            "duplicates": self.duplicates,
            "invalid_rows": self.invalid_rows,
            "gaps": self.gaps,
            "outliers": self.outliers,
            "flat_candles": self.flat_candles,
            "final_validation": self.final_validation,
            "actions": self.actions,
            "errors": self.errors,
            "warnings": self.warnings,
            "notes": self.notes,
        }

    def summary_table(self) -> pd.DataFrame:
        """The headline numbers as a two-column table (for notebooks / logs)."""
        gaps = self.gaps.get("counts", {})
        rows = [
            ("Original rows", self.original_rows),
            ("Cleaned rows", self.cleaned_rows),
            ("Removed rows", self.removed_rows),
            ("Exact duplicate rows", self.duplicates.get("exact_duplicate_rows_removed", 0)),
            ("Conflicting duplicate rows", self.duplicates.get("conflicting_rows", 0)),
            ("Invalid OHLC/volume rows", self.invalid_rows.get("total", 0)),
            (
                "Missing values (all columns)",
                sum(int(v["missing"]) for v in self.missing_values.values()),
            ),
            ("Time gaps (all)", sum(gaps.values())),
            ("  weekend", gaps.get("weekend", 0)),
            ("  daily_break", gaps.get("daily_break", 0)),
            ("  unclassified", gaps.get("unclassified", 0)),
            ("Outlier candidates (flagged only)", self.outliers.get("candidates", 0)),
            ("Result", "PASS" if self.passed else "FAIL"),
        ]
        return pd.DataFrame(rows, columns=["item", "value"]).set_index("item")

    def summary_lines(self) -> list[str]:
        """Human-readable summary for logs and the CLI."""
        lines = [f"{item:<34}: {value}" for item, value in self.summary_table()["value"].items()]
        lines += [f"ACTION  : {msg}" for msg in self.actions]
        lines += [f"ERROR   : {msg}" for msg in self.errors]
        lines += [f"WARNING : {msg}" for msg in self.warnings]
        lines += [f"NOTE    : {msg}" for msg in self.notes]
        return lines


@dataclass
class CleaningResult:
    """Cleaned candles (canonical format) plus the report, gap table and outlier scores."""

    data: pd.DataFrame
    report: CleaningReport
    gaps: pd.DataFrame
    outliers: pd.DataFrame

    @property
    def outlier_candidates(self) -> pd.DataFrame:
        """Rows flagged by at least ``min_methods`` methods."""
        if self.outliers.empty:
            return self.outliers
        return self.outliers[self.outliers["is_candidate"]]


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def clean_candles(
    table: pd.DataFrame,
    settings: CleaningSettings | None = None,
    metadata: dict[str, Any] | None = None,
    source: Path | None = None,
) -> CleaningResult:
    """Clean raw rows (flat table with a ``time`` column). ``table`` is not modified.

    Returns a ``CleaningResult``. When ``result.report.passed`` is False, ``result.data``
    is a *provisional* frame (conflicting and invalid rows excluded, or empty if the schema
    is unusable) kept only so the report is complete; it must not be exported.
    """
    settings = settings or CleaningSettings()
    report = CleaningReport(
        symbol=settings.symbol,
        timeframe=settings.timeframe,
        source_file=str(source) if source else None,
        source_format=source.suffix.lower().lstrip(".") if source else None,
        source_metadata={k: metadata.get(k) for k in METADATA_IDENTITY_KEYS if k in metadata}
        if metadata
        else {},
        original_rows=len(table),
    )
    empty = CleaningResult(empty_candles(), report, pd.DataFrame(), pd.DataFrame())

    meta_errors, meta_warnings = check_metadata(metadata, settings, len(table))
    report.errors += meta_errors
    report.warnings += meta_warnings

    schema_errors = validate_schema(table)
    if schema_errors:
        report.errors += schema_errors
        return empty
    if table.empty:
        report.errors.append("Input has no rows")
        return empty

    report.missing_values = missing_value_summary(table)
    report.zero_values = zero_value_counts(table)

    # Work on a copy, stable-sorted by time (NaT last).
    work = table.loc[:, [TIME_COLUMN, *REQUIRED_COLUMNS]].copy()
    report.input_sorted = bool(work[TIME_COLUMN].dropna().is_monotonic_increasing)
    if not report.input_sorted:
        report.actions.append("Sorted rows by time (input was not in ascending order)")
    work = work.sort_values(TIME_COLUMN, kind="mergesort", na_position="last")
    work = work.reset_index(drop=True)

    _handle_duplicates(work, settings, report)
    work = work[~work.pop("_drop")]

    work = _handle_invalid_rows(work, settings, report)

    # From here on ``work`` holds only valid, unique rows. If blocking errors were found
    # above, the result is still computed (full report for --check-only) but must not be
    # exported: ``save_cleaned_dataset`` refuses when ``report.passed`` is False.
    cleaned = normalize_columns(work.set_index(TIME_COLUMN))
    cleaned.index = pd.DatetimeIndex(cleaned.index, name=TIME_COLUMN).as_unit("ns")
    report.cleaned_rows = len(cleaned)
    if cleaned.empty:
        report.errors.append("No valid rows left after cleaning")
        return empty
    report.start_utc, report.end_utc = _iso(cleaned.index[0]), _iso(cleaned.index[-1])

    gaps = detect_gaps(cleaned, settings.bar, settings.gap_rules)
    report.gaps = _gap_summary(gaps, settings)
    if report.gaps["counts"].get("unclassified"):
        report.warnings.append(
            f"{report.gaps['counts']['unclassified']} unclassified gap(s): holidays, broker "
            "outages or missing history; no trading calendar is available to tell them "
            "apart, so they are reported and NOT filled"
        )

    final = validate_ohlcv(
        cleaned,
        bar=settings.bar,
        rules=settings.gap_rules,
        max_unexpected_gap_hours=settings.max_unexpected_gap_hours,
        grid_clock=settings.broker_clock,
    )
    report.final_validation = {"passed": final.passed, "errors": final.errors}
    if not final.passed:  # pragma: no cover - every rule is enforced above
        report.errors += [f"Final validation: {msg}" for msg in final.errors]

    outliers = detect_return_outliers(cleaned, settings.outliers, settings.bar)
    report.outliers = _outlier_summary(outliers, settings.outliers)

    _add_informational_notes(cleaned, report)
    if report.removed_rows:
        report.actions.append(f"Removed {report.removed_rows} row(s) in total")
    else:
        report.actions.append("No rows removed")
    report.actions.append(
        "Prices were not modified, filled or interpolated; gaps were not filled; "
        "outliers were flagged only"
    )
    return CleaningResult(cleaned, report, gaps, outliers)


def _handle_duplicates(
    work: pd.DataFrame, settings: CleaningSettings, report: CleaningReport
) -> None:
    """Mark rows to drop in a ``_drop`` column and record findings."""
    dup = find_duplicates(work)
    report.duplicates = dup.to_dict()
    drop = dup.exact_extra.copy()
    if dup.n_exact_extra_rows:
        report.actions.append(
            f"Removed {dup.n_exact_extra_rows} exact duplicate row(s) (same time and OHLC; "
            "first occurrence kept)"
        )
        if dup.n_exact_with_volume_difference:
            report.warnings.append(
                f"{dup.n_exact_with_volume_difference} exact duplicate(s) had different "
                "volume/spread; the first occurrence was kept"
            )
    if dup.n_conflicting_timestamps:
        msg = (
            f"{dup.n_conflicting_timestamps} timestamp(s) appear with different OHLC values "
            f"({dup.n_conflicting_rows} rows)"
        )
        # Conflicting rows never reach the (provisional) cleaned frame; with policy
        # "error" the export is blocked as well.
        drop |= dup.conflict
        if settings.duplicate_conflict_policy == "drop":
            report.actions.append(
                f"{msg}: all of these rows were removed (policy 'drop'); the timestamps become gaps"
            )
            report.warnings.append(msg + " - removed, see duplicates.conflict_examples")
        else:
            report.errors.append(
                f"{msg}. Refusing to pick a version (duplicate_conflict_policy='error'); "
                "re-collect the data or set the policy to 'drop'"
            )
    work["_drop"] = drop


def _handle_invalid_rows(
    work: pd.DataFrame, settings: CleaningSettings, report: CleaningReport
) -> pd.DataFrame:
    """Flag rule violations; drop the rows or record a blocking error."""
    flags = row_violations(work, settings.bar, settings.broker_clock)
    invalid = flags.any(axis=1)
    n_invalid = int(invalid.sum())
    ratio = n_invalid / report.original_rows if report.original_rows else 0.0
    examples = [
        {
            "time": _iso(work.at[i, TIME_COLUMN]),
            "rules": [rule for rule in ROW_RULES if flags.at[i, rule]],
            **{c: _num(work.at[i, c]) for c in REQUIRED_COLUMNS},
        }
        for i in flags.index[invalid][:10]
    ]
    report.invalid_rows = {
        "total": n_invalid,
        "ratio": ratio,
        "valid_rows": len(work) - n_invalid,
        "by_rule": {rule: int(flags[rule].sum()) for rule in ROW_RULES},
        "examples": examples,
    }
    if not n_invalid:
        return work

    systematic = {r: int(flags[r].sum()) for r in SYSTEMATIC_RULES if flags[r].any()}
    if systematic:
        report.errors.append(
            f"Timestamps off the {settings.bar} grid: {systematic} (wrong broker clock "
            "offset at collection time?) - re-collect the data"
        )
    if settings.invalid_row_policy == "error":
        report.errors.append(
            f"{n_invalid} invalid row(s) found (invalid_row_policy='error'): "
            f"{ {k: v for k, v in report.invalid_rows['by_rule'].items() if v} }"
        )
    elif ratio > settings.max_invalid_row_ratio:
        report.errors.append(
            f"{n_invalid} invalid row(s) = {ratio:.4%} of the input, above "
            f"max_invalid_row_ratio={settings.max_invalid_row_ratio:.4%}: looks systematic, "
            "not dropping silently"
        )
    by_rule = {k: v for k, v in report.invalid_rows["by_rule"].items() if v}
    if report.errors:
        report.notes.append(
            f"{n_invalid} invalid row(s) excluded from the provisional analysis only: {by_rule}"
        )
    else:
        report.actions.append(f"Removed {n_invalid} invalid row(s) (not repaired): {by_rule}")
    # Invalid rows are never analysed; whether this is acceptable is decided above.
    return work[~invalid.to_numpy()]


def _gap_summary(gaps: pd.DataFrame, settings: CleaningSettings) -> dict[str, Any]:
    if gaps.empty:
        return {"counts": {}, "missing_bars": {}, "long_unclassified": 0, "examples": []}
    by_cat = gaps.groupby("category")
    unclassified = gaps[gaps["category"] == "unclassified"]
    longest = unclassified.sort_values("gap_hours", ascending=False).head(15)
    return {
        "counts": {k: int(v) for k, v in by_cat.size().items()},
        "missing_bars": {k: int(v) for k, v in by_cat["missing_bars"].sum().items()},
        "long_unclassified": int(
            (unclassified["gap_hours"] > settings.max_unexpected_gap_hours).sum()
        ),
        "long_unclassified_threshold_hours": settings.max_unexpected_gap_hours,
        "gap_hours_distribution": {
            f"{float(k):g}h": int(v)
            for k, v in gaps["gap_hours"].value_counts().sort_index().head(20).items()
        },
        "examples": [
            {
                "gap_start": _iso(row.gap_start),
                "gap_end": _iso(row.gap_end),
                "gap_hours": float(row.gap_hours),
                "missing_bars": int(row.missing_bars),
                "category": row.category,
            }
            for row in longest.itertuples(index=False)
        ],
    }


def _outlier_summary(outliers: pd.DataFrame, settings: OutlierSettings) -> dict[str, Any]:
    lower, upper = outliers.attrs.get("iqr_bounds", (float("nan"), float("nan")))
    candidates = outliers[outliers["is_candidate"]]
    top = candidates.reindex(candidates["return"].abs().sort_values(ascending=False).index)
    return {
        "scored_returns": len(outliers),
        "by_method": {m: int(outliers[f"{m}_flag"].sum()) for m in OUTLIER_METHODS},
        "candidates": len(candidates),
        "candidate_ratio": len(candidates) / len(outliers) if len(outliers) else 0.0,
        "iqr_bounds": {"lower": lower, "upper": upper},
        "settings": {
            "iqr_k": settings.iqr_k,
            "robust_z_threshold": settings.robust_z_threshold,
            "rolling_window": settings.rolling_window,
            "rolling_min_periods": settings.rolling_min_periods,
            "rolling_z_threshold": settings.rolling_z_threshold,
            "min_methods": settings.min_methods,
        },
        "largest_candidates": [
            {
                "time": _iso(ts),
                "return": float(row["return"]),
                "robust_z": _num(row["robust_z"]),
                "rolling_z": _num(row["rolling_z"]),
                "n_methods": int(row["n_methods"]),
            }
            for ts, row in top.head(15).iterrows()
        ],
        "policy": "flagged for research only; no candle was removed or modified",
    }


def _add_informational_notes(cleaned: pd.DataFrame, report: CleaningReport) -> None:
    n = len(cleaned)
    real_zero = int((cleaned["real_volume"] == 0).sum())
    if real_zero:
        report.notes.append(
            f"real_volume == 0 for {real_zero}/{n} candles: normal for XAUUSD CFD feeds "
            "(no exchange volume); tick_volume is the only activity measure"
        )
    tick_zero = int((cleaned["tick_volume"] == 0).sum())
    if tick_zero:
        report.warnings.append(f"{tick_zero} candle(s) with tick_volume == 0")
    spread_zero = int((cleaned["spread"] == 0).sum())
    if spread_zero:
        report.notes.append(
            f"spread == 0 for {spread_zero} candles: the feed reports the minimum spread of "
            "the bar in points; 0 is possible on demo/ECN feeds, kept as is"
        )
    report.flat_candles = int((cleaned["high"] == cleaned["low"]).sum())
    if report.flat_candles:
        report.notes.append(
            f"{report.flat_candles} flat candle(s) (high == low): valid OHLC, kept; usually "
            "an almost tickless hour around a market open/close"
        )


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def cleaned_dataset_path(interim_dir: Path, symbol: str, timeframe: str) -> Path:
    """``<interim_dir>/<symbol>_<tf>_cleaned.parquet``."""
    return interim_dir / f"{dataset_stem(symbol, timeframe)}_cleaned.parquet"


def save_cleaned_dataset(
    result: CleaningResult, interim_dir: Path, now: datetime | None = None
) -> list[Path]:
    """Write the cleaned candles (Parquet, atomic) and a provenance JSON next to them.

    Raises ``CleaningError`` if the report has blocking errors.
    """
    report = result.report
    if not report.passed:
        raise CleaningError(
            "Cleaned dataset not exported because of blocking errors: " + "; ".join(report.errors)
        )
    path = cleaned_dataset_path(interim_dir, report.symbol, report.timeframe)
    write_parquet(result.data, path)
    meta = {
        "schema_version": SCHEMA_VERSION,
        "symbol": report.symbol,
        "timeframe": report.timeframe,
        "timezone": "UTC",
        "time_semantics": "candle open time, UTC",
        "stage": "interim/cleaned",
        "source_file": report.source_file,
        "source_metadata": report.source_metadata,
        "data_start_utc": report.start_utc,
        "data_end_utc": report.end_utc,
        "n_rows": report.cleaned_rows,
        "original_rows": report.original_rows,
        "removed_rows": report.removed_rows,
        "actions": report.actions,
        "created_at_utc": _iso(now or datetime.now(UTC)),
    }
    meta_path = metadata_path_for(path)
    write_metadata(meta, meta_path)
    logger.info("Saved cleaned dataset %s (%d rows)", path, report.cleaned_rows)
    return [path, meta_path]


def _iso(ts: Any) -> str | None:
    if ts is None or pd.isna(ts):
        return None
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(value: Any) -> float | None:
    """Float for JSON (None for NaN/Inf)."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None
