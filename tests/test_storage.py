"""Unit tests for raw data storage: CSV/Parquet round trips, atomic writes, merge, metadata."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from fakes import make_candles
from gold_forecast.data.storage import (
    MetadataMismatchError,
    RawPaths,
    atomic_write,
    backup_existing,
    check_metadata_compatible,
    dataset_stem,
    load_candles,
    merge_candles,
    read_csv,
    read_metadata,
    read_parquet,
    save_dataset,
    write_csv,
    write_parquet,
)

HOURS = pd.date_range("2024-01-09 00:00", periods=6, freq="1h", tz="UTC")


def tricky_candles() -> pd.DataFrame:
    """Prices whose decimal form is long, to catch any rounding on write/read."""
    df = make_candles(HOURS)
    df["open"] = df["open"] + 0.1 + 0.2  # e.g. 2000.4230000000002
    df.iloc[0, df.columns.get_loc("close")] = 2034.5678912345678
    return df


def test_dataset_stem() -> None:
    assert dataset_stem("XAUUSD", "H1") == "xauusd_h1"
    assert dataset_stem("XAUUSD.a", "H1") == "xauusd_a_h1"


@pytest.mark.parametrize(
    ("writer", "reader"), [(write_csv, read_csv), (write_parquet, read_parquet)]
)
def test_round_trip_is_exact(tmp_path: Path, writer, reader) -> None:
    df = tricky_candles()
    path = tmp_path / "candles.data"
    writer(df, path)
    back = reader(path)
    pd.testing.assert_frame_equal(back, df, check_exact=True)
    assert str(back.index.dtype) == "datetime64[ns, UTC]"


def test_csv_uses_iso_8601_utc_and_canonical_column_order(tmp_path: Path) -> None:
    path = tmp_path / "c.csv"
    write_csv(make_candles(HOURS[:1]), path)
    header, first = path.read_text(encoding="utf-8").splitlines()[:2]
    assert header == "time,open,high,low,close,tick_volume,spread,real_volume"
    assert first.startswith("2024-01-09T00:00:00Z,")


def test_read_csv_rejects_timestamps_without_zone(tmp_path: Path) -> None:
    path = tmp_path / "naive.csv"
    path.write_text(
        "time,open,high,low,close,tick_volume,spread,real_volume\n"
        "2024-01-09 00:00:00,1,2,0.5,1.5,1,1,0\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        read_csv(path)


def test_atomic_write_keeps_old_file_when_writer_fails(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("old content", encoding="utf-8")

    def failing_writer(tmp: Path) -> None:
        tmp.write_text("half writ", encoding="utf-8")
        raise OSError("disk full")

    with pytest.raises(OSError):
        atomic_write(path, failing_writer)
    assert path.read_text(encoding="utf-8") == "old content"
    assert list(tmp_path.iterdir()) == [path]  # no temp file left behind


def test_save_and_load_dataset(tmp_path: Path) -> None:
    paths = RawPaths.for_dataset(tmp_path, "XAUUSD", "H1")
    df = tricky_candles()
    written = save_dataset(df, paths, ["parquet", "csv"], {"symbol": "XAUUSD"})
    assert written == [paths.parquet, paths.csv, paths.metadata]
    pd.testing.assert_frame_equal(load_candles(paths), df, check_exact=True)
    assert read_metadata(paths.metadata) == {"symbol": "XAUUSD"}

    paths.parquet.unlink()  # falls back to CSV
    pd.testing.assert_frame_equal(load_candles(paths), df, check_exact=True)


def test_merge_has_no_duplicates_and_new_values_win() -> None:
    existing = make_candles(HOURS[:4])
    new = make_candles(HOURS[2:], base=2100.0)  # overlaps 02:00, 03:00 with other values

    merged, stats = merge_candles(existing, new)

    assert merged.index.is_unique and merged.index.is_monotonic_increasing
    assert merged.index.equals(HOURS.rename("time"))
    assert stats.n_overlap == 2 and stats.n_changed == 2 and stats.n_added == 2
    assert merged.loc[HOURS[2], "open"] == new.loc[HOURS[2], "open"]
    pd.testing.assert_frame_equal(merged.iloc[:2], existing.iloc[:2])  # history untouched


def test_merge_identical_overlap_reports_no_change() -> None:
    df = make_candles(HOURS)
    merged, stats = merge_candles(df, df.iloc[3:])
    pd.testing.assert_frame_equal(merged, df)
    assert stats.n_added == 0 and stats.n_changed == 0 and stats.n_overlap == 3


def test_metadata_compatibility() -> None:
    expected = {
        "schema_version": 1,
        "symbol": "XAUUSD",
        "timeframe": "H1",
        "timezone": "UTC",
        "broker_server": "A-Demo",
        "broker_timezone": "America/New_York",
        "broker_time_offset_hours": 7,
    }
    check_metadata_compatible({**expected, "n_rows": 10}, expected)
    with pytest.raises(MetadataMismatchError, match="no metadata"):
        check_metadata_compatible(None, expected)
    with pytest.raises(MetadataMismatchError, match="broker_server"):
        check_metadata_compatible({**expected, "broker_server": "B-Live"}, expected)


def test_backup_existing_copies_files(tmp_path: Path) -> None:
    paths = RawPaths.for_dataset(tmp_path, "XAUUSD", "H1")
    assert backup_existing(paths) is None
    save_dataset(make_candles(HOURS), paths, ["csv"], {"symbol": "XAUUSD"})
    backup = backup_existing(paths)
    assert backup is not None
    assert sorted(p.name for p in backup.iterdir()) == ["xauusd_h1.csv", "xauusd_h1.meta.json"]
    assert paths.csv.exists()  # originals untouched
