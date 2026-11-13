"""Storage of raw candles: CSV / Parquet files, JSON metadata, incremental merge.

File layout in ``paths.raw_dir`` (e.g. for XAUUSD H1):
    xauusd_h1.parquet       - typed: time = timestamp[ns, UTC], prices float64, volumes int64
    xauusd_h1.csv           - time as ISO 8601 UTC ("2024-01-02T03:00:00Z"), full float precision
    xauusd_h1.meta.json     - provenance (symbol, broker server, time zone, range, schema version)
    backups/<UTC stamp>/    - copies of previous files, made before a full refresh

Writes are atomic per file: content goes to a temporary file in the same directory and
is then moved over the target with ``os.replace``, so a crash never leaves a half-written
file in place of the old one. Metadata is written last.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.data.quality import (
    COLUMN_DTYPES,
    REQUIRED_COLUMNS,
    TIME_COLUMN,
    ensure_utc_index,
    normalize_columns,
)

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
SUPPORTED_FORMATS: tuple[str, ...] = ("parquet", "csv")
CSV_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# pandas < 3 parses floats with a fast but slightly lossy routine unless asked for
# round-trip precision; pandas 3 is exact by default and deprecates the argument.
_CSV_FLOAT_KWARGS: dict[str, str] = (
    {"float_precision": "round_trip"} if int(pd.__version__.split(".")[0]) < 3 else {}
)

# Metadata fields that must match before new data may be merged into existing files.
IDENTITY_KEYS: tuple[str, ...] = (
    "schema_version",
    "symbol",
    "timeframe",
    "timezone",
    "broker_server",
    "broker_timezone",
    "broker_time_offset_hours",
)


class MetadataMismatchError(RuntimeError):
    """Existing raw data comes from a different / unknown source; refusing to merge."""


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


def dataset_stem(symbol: str, timeframe: str) -> str:
    """File stem for a dataset, e.g. ``("XAUUSD", "H1") -> "xauusd_h1"``."""
    return re.sub(r"[^a-z0-9]+", "_", f"{symbol}_{timeframe}".lower()).strip("_")


@dataclass(frozen=True)
class RawPaths:
    """Locations of one raw dataset."""

    parquet: Path
    csv: Path
    metadata: Path

    @classmethod
    def for_dataset(cls, raw_dir: Path, symbol: str, timeframe: str) -> RawPaths:
        """Build the paths for ``symbol`` / ``timeframe`` inside ``raw_dir``."""
        stem = dataset_stem(symbol, timeframe)
        return cls(
            parquet=raw_dir / f"{stem}.parquet",
            csv=raw_dir / f"{stem}.csv",
            metadata=raw_dir / f"{stem}.meta.json",
        )

    def data_file(self, fmt: str) -> Path:
        """Path of the data file in format ``fmt`` (``parquet`` or ``csv``)."""
        if fmt not in SUPPORTED_FORMATS:
            raise ValueError(f"Unsupported output format {fmt!r}; use {SUPPORTED_FORMATS}")
        return self.parquet if fmt == "parquet" else self.csv

    def existing_files(self) -> list[Path]:
        """Data and metadata files that currently exist."""
        return [p for p in (self.parquet, self.csv, self.metadata) if p.exists()]

    def has_data(self) -> bool:
        """True if at least one data file exists."""
        return self.parquet.exists() or self.csv.exists()


# ---------------------------------------------------------------------------
# Read / write
# ---------------------------------------------------------------------------


def atomic_write(path: Path, writer: Callable[[Path], None]) -> None:
    """Call ``writer(tmp_path)`` then atomically move the temp file to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        writer(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _to_table(df: pd.DataFrame) -> pd.DataFrame:
    """Canonical candles -> flat table with ``time`` as the first column."""
    return normalize_columns(df).reset_index(names=TIME_COLUMN)


def write_parquet(df: pd.DataFrame, path: Path) -> None:
    """Write candles to Parquet (types preserved, UTC timestamps)."""
    table = _to_table(df)
    atomic_write(path, lambda tmp: table.to_parquet(tmp, engine="pyarrow", index=False))


def write_csv(df: pd.DataFrame, path: Path) -> None:
    """Write candles to CSV with ISO 8601 UTC timestamps and round-trip float precision."""
    table = _to_table(df)
    table[TIME_COLUMN] = table[TIME_COLUMN].dt.strftime(CSV_TIME_FORMAT)
    # Python's default float repr is the shortest string that round-trips exactly.
    atomic_write(path, lambda tmp: table.to_csv(tmp, index=False, lineterminator="\n"))


def _from_table(table: pd.DataFrame, source: Path) -> pd.DataFrame:
    missing = [c for c in (TIME_COLUMN, *REQUIRED_COLUMNS) if c not in table.columns]
    if missing:
        raise ValueError(f"{source} is missing columns {missing}")
    return normalize_columns(ensure_utc_index(table))


def read_parquet_table(path: Path) -> pd.DataFrame:
    """Read a Parquet candle file as a flat table, **as stored** (no sort, no de-dup).

    ``time`` is returned as a ``datetime64[ns, UTC]`` column. Use this when the raw rows
    themselves must be inspected (e.g. to find duplicated timestamps); use
    ``read_parquet`` for canonical candles.
    """
    table = pd.read_parquet(path, engine="pyarrow")
    if TIME_COLUMN not in table.columns:
        raise ValueError(f"{path} has no '{TIME_COLUMN}' column")
    if not isinstance(table[TIME_COLUMN].dtype, pd.DatetimeTZDtype):
        raise ValueError(f"{path}: 'time' column is timezone-naive or not a timestamp")
    table[TIME_COLUMN] = table[TIME_COLUMN].dt.tz_convert("UTC").astype("datetime64[ns, UTC]")
    return table


def read_csv_table(path: Path) -> pd.DataFrame:
    """Read a CSV candle file as a flat table, **as stored** (no sort, no de-dup).

    Timestamps must be ISO 8601 UTC with the ``Z`` suffix. Numeric columns are parsed
    leniently (float) so missing values can be reported instead of failing the read.
    """
    table = pd.read_csv(path, dtype={TIME_COLUMN: str}, **_CSV_FLOAT_KWARGS)
    if TIME_COLUMN not in table.columns:
        raise ValueError(f"{path} has no '{TIME_COLUMN}' column")
    table[TIME_COLUMN] = pd.to_datetime(table[TIME_COLUMN], format=CSV_TIME_FORMAT, utc=True)
    table[TIME_COLUMN] = table[TIME_COLUMN].astype("datetime64[ns, UTC]")
    return table


def read_parquet(path: Path) -> pd.DataFrame:
    """Read candles written by ``write_parquet``."""
    return _from_table(read_parquet_table(path), path)


def read_csv(path: Path) -> pd.DataFrame:
    """Read candles written by ``write_csv`` (timestamps must carry the ``Z`` suffix)."""
    table = pd.read_csv(path, dtype={TIME_COLUMN: str, **COLUMN_DTYPES}, **_CSV_FLOAT_KWARGS)
    table[TIME_COLUMN] = pd.to_datetime(table[TIME_COLUMN], format=CSV_TIME_FORMAT, utc=True)
    return _from_table(table, path)


def load_candles(paths: RawPaths) -> pd.DataFrame | None:
    """Load an existing dataset, preferring Parquet; None if no data file exists."""
    if paths.parquet.exists():
        return read_parquet(paths.parquet)
    if paths.csv.exists():
        return read_csv(paths.csv)
    return None


def read_metadata(path: Path) -> dict[str, Any] | None:
    """Return the metadata dict, or None if the file does not exist."""
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_metadata(metadata: dict[str, Any], path: Path) -> None:
    """Write metadata as pretty-printed UTF-8 JSON (atomic)."""
    text = json.dumps(metadata, indent=2, ensure_ascii=False) + "\n"
    atomic_write(path, lambda tmp: tmp.write_text(text, encoding="utf-8"))


def save_dataset(
    df: pd.DataFrame, paths: RawPaths, formats: Iterable[str], metadata: dict[str, Any]
) -> list[Path]:
    """Write every requested format, then the metadata. Returns the written paths."""
    written = []
    for fmt in formats:
        target = paths.data_file(fmt)
        (write_parquet if fmt == "parquet" else write_csv)(df, target)
        written.append(target)
    write_metadata(metadata, paths.metadata)
    written.append(paths.metadata)
    for p in written:
        logger.info("Saved %s", p)
    return written


def backup_existing(paths: RawPaths, now: datetime | None = None) -> Path | None:
    """Copy current data + metadata files to ``backups/<UTC stamp>/``; None if nothing exists."""
    files = paths.existing_files()
    if not files:
        return None
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = paths.parquet.parent / "backups" / stamp
    backup_dir.mkdir(parents=True, exist_ok=False)
    for f in files:
        shutil.copy2(f, backup_dir / f.name)
    logger.info("Backed up %d existing file(s) to %s", len(files), backup_dir)
    return backup_dir


# ---------------------------------------------------------------------------
# Metadata compatibility & merge
# ---------------------------------------------------------------------------


def metadata_differences(existing: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    """List identity fields whose values differ (empty list = compatible)."""
    return [
        f"{key}: existing={existing.get(key)!r}, new={expected.get(key)!r}"
        for key in IDENTITY_KEYS
        if existing.get(key) != expected.get(key)
    ]


def check_metadata_compatible(existing: dict[str, Any] | None, expected: dict[str, Any]) -> None:
    """Raise ``MetadataMismatchError`` unless existing data has matching provenance."""
    if existing is None:
        raise MetadataMismatchError(
            "Raw data files exist but have no metadata JSON, so their source cannot be verified. "
            "Re-run with --full-refresh (existing files are backed up first)."
        )
    diffs = metadata_differences(existing, expected)
    if diffs:
        raise MetadataMismatchError(
            "Existing raw data has a different source and will not be merged: "
            + "; ".join(diffs)
            + ". Use --full-refresh to replace it (existing files are backed up first)."
        )


@dataclass
class MergeStats:
    """What an incremental merge changed."""

    n_existing: int
    n_downloaded: int
    n_overlap: int
    n_changed: int
    n_added: int
    changed_examples: list[str] = field(default_factory=list)


def merge_candles(existing: pd.DataFrame, new: pd.DataFrame) -> tuple[pd.DataFrame, MergeStats]:
    """Merge downloaded candles into existing ones.

    Overlapping timestamps take the **newly downloaded** values (deterministic: the
    latest download reflects the broker's current history); changed values are counted
    and logged. Every existing timestamp is kept, so history is never lost.
    """
    existing = normalize_columns(existing)
    new = normalize_columns(new)
    overlap = existing.index.intersection(new.index)
    old_vals, new_vals = existing.loc[overlap], new.loc[overlap]
    changed_mask = (old_vals != new_vals).any(axis=1)
    changed = overlap[changed_mask.to_numpy()]

    merged = pd.concat([existing[~existing.index.isin(new.index)], new]).sort_index(
        kind="mergesort"
    )
    if not existing.index.isin(merged.index).all():  # pragma: no cover - invariant
        raise AssertionError("Merge dropped existing candles")

    stats = MergeStats(
        n_existing=len(existing),
        n_downloaded=len(new),
        n_overlap=len(overlap),
        n_changed=len(changed),
        n_added=len(merged) - len(existing),
        changed_examples=[ts.strftime(CSV_TIME_FORMAT) for ts in changed[:5]],
    )
    logger.info(
        "Merge: %d existing, %d downloaded, %d overlapping, %d new",
        stats.n_existing,
        stats.n_downloaded,
        stats.n_overlap,
        stats.n_added,
    )
    if stats.n_changed:
        logger.warning(
            "%d overlapping candle(s) differ from stored values; keeping the new download "
            "(examples: %s)",
            stats.n_changed,
            ", ".join(stats.changed_examples),
        )
    return merged, stats
