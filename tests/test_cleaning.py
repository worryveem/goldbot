"""Unit tests for data cleaning: loading, schema, duplicates, OHLC rules, gaps, outliers.

All frames here are SYNTHETIC TEST DATA built by ``tests/fakes.py``; none of it is market
data and none of it reaches the EDA report.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fakes import make_candles, make_random_walk_candles
from gold_forecast.data.cleaning import (
    ROW_RULES,
    CleaningError,
    CleaningSettings,
    OutlierSettings,
    check_metadata,
    clean_candles,
    cleaned_dataset_path,
    detect_return_outliers,
    find_duplicates,
    load_raw_input,
    missing_value_summary,
    row_violations,
    save_cleaned_dataset,
    validate_schema,
)
from gold_forecast.data.storage import (
    RawPaths,
    read_parquet,
    write_csv,
    write_metadata,
    write_parquet,
)

# Tue 9 Jan 2024 00:00-19:00 UTC: inside one trading session, no expected gap.
HOURS = pd.date_range("2024-01-09 00:00", periods=20, freq="1h", tz="UTC")
META = {
    "schema_version": 1,
    "symbol": "XAUUSD",
    "timeframe": "H1",
    "timezone": "UTC",
    "broker_server": "TestBroker-Demo",
}


def raw_table(times: pd.DatetimeIndex = HOURS) -> pd.DataFrame:
    """Flat raw table (``time`` column) of valid synthetic candles."""
    return make_candles(times).reset_index()


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- Loading -------------------------------------------------------------------


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    paths = RawPaths.for_dataset(tmp_path, "XAUUSD", "H1")
    candles = make_candles(HOURS)
    write_parquet(candles, paths.parquet)
    write_csv(candles, paths.csv)
    write_metadata({**META, "n_rows": len(candles)}, paths.metadata)
    return tmp_path


def test_load_prefers_parquet_and_reads_metadata(raw_dir: Path) -> None:
    raw = load_raw_input(raw_dir, "XAUUSD", "H1")
    assert raw.file_format == "parquet"
    assert raw.metadata is not None and raw.metadata["broker_server"] == "TestBroker-Demo"
    assert list(raw.table.columns[:1]) == ["time"]
    assert str(raw.table["time"].dt.tz) == "UTC"
    assert len(raw.table) == len(HOURS)


def test_load_falls_back_to_csv_with_same_values(raw_dir: Path) -> None:
    from_parquet = load_raw_input(raw_dir, "XAUUSD", "H1").table
    (raw_dir / "xauusd_h1.parquet").unlink()
    raw = load_raw_input(raw_dir, "XAUUSD", "H1")
    assert raw.file_format == "csv"
    pd.testing.assert_frame_equal(raw.table, from_parquet, check_dtype=False, check_exact=True)


def test_load_explicit_input_path(raw_dir: Path) -> None:
    raw = load_raw_input(raw_dir, "XAUUSD", "H1", raw_dir / "xauusd_h1.csv")
    assert raw.file_format == "csv"
    assert raw.metadata is not None  # xauusd_h1.meta.json next to the file


def test_load_missing_data_points_to_step_01(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="01_collect_data"):
        load_raw_input(tmp_path, "XAUUSD", "H1")


def test_load_keeps_duplicates_as_stored(tmp_path: Path) -> None:
    table = pd.concat([raw_table(HOURS[:3]), raw_table(HOURS[1:2])], ignore_index=True)
    path = tmp_path / "xauusd_h1.parquet"
    table.to_parquet(path, index=False)
    raw = load_raw_input(tmp_path, "XAUUSD", "H1")
    assert len(raw.table) == 4  # storage.read_parquet would have de-duplicated silently


# --- Schema & metadata -----------------------------------------------------------


def test_validate_schema_accepts_canonical_table() -> None:
    assert validate_schema(raw_table()) == []


def test_validate_schema_reports_missing_column() -> None:
    errors = validate_schema(raw_table().drop(columns=["spread"]))
    assert errors and "spread" in errors[0]


def test_validate_schema_rejects_naive_and_non_utc_time() -> None:
    naive = raw_table().assign(time=lambda t: t["time"].dt.tz_localize(None))
    athens = raw_table().assign(time=lambda t: t["time"].dt.tz_convert("Europe/Athens"))
    assert any("timezone-aware" in e for e in validate_schema(naive))
    assert any("UTC" in e for e in validate_schema(athens))


def test_validate_schema_rejects_non_numeric_values() -> None:
    table = raw_table().astype({"close": "object"})
    table.loc[0, "close"] = "n/a"
    assert any("close" in e for e in validate_schema(table))


def test_check_metadata_symbol_mismatch_is_error() -> None:
    errors, _ = check_metadata({**META, "symbol": "XAUEUR"}, CleaningSettings())
    assert any("symbol" in e for e in errors)


def test_check_metadata_missing_is_warning_only() -> None:
    errors, warnings = check_metadata(None, CleaningSettings())
    assert not errors and warnings


# --- Missing values ---------------------------------------------------------------


def test_missing_value_summary_separates_columns() -> None:
    table = raw_table().astype({"spread": "float64", "tick_volume": "float64"})
    table.loc[2, "close"] = np.nan
    table.loc[3, "tick_volume"] = np.nan
    table.loc[4, "spread"] = np.inf
    summary = missing_value_summary(table)
    assert summary["close"]["missing"] == 1
    assert summary["tick_volume"]["missing"] == 1
    assert summary["spread"]["infinite"] == 1
    assert summary["open"]["missing"] == 0
    assert summary["close"]["missing_ratio"] == pytest.approx(1 / len(table))


def test_missing_prices_are_dropped_not_filled() -> None:
    table = raw_table().astype({"spread": "float64"})
    table.loc[5, "close"] = np.nan
    table.loc[6, "spread"] = np.nan
    settings = CleaningSettings(max_invalid_row_ratio=0.5)
    result = clean_candles(table, settings, META)
    assert result.report.passed
    assert result.report.cleaned_rows == len(table) - 2
    assert HOURS[5] not in result.data.index and HOURS[6] not in result.data.index
    assert not result.data.isna().any().any()
    assert result.report.invalid_rows["by_rule"]["price_missing"] == 1
    assert result.report.invalid_rows["by_rule"]["volume_missing"] == 1


def test_real_volume_zero_is_a_note_not_an_error() -> None:
    result = clean_candles(raw_table(), CleaningSettings(), META)
    assert result.report.passed
    assert result.report.zero_values["real_volume"] == len(HOURS)
    assert any("real_volume" in n for n in result.report.notes)


# --- Duplicates ---------------------------------------------------------------------


def test_exact_duplicates_are_removed_and_counted() -> None:
    table = pd.concat([raw_table(), raw_table().iloc[[3, 7]]], ignore_index=True)
    result = clean_candles(table, CleaningSettings(), META)
    assert result.report.passed
    assert result.report.duplicates["exact_duplicate_rows_removed"] == 2
    assert result.report.cleaned_rows == len(HOURS)
    assert result.data.index.is_unique


def test_exact_duplicate_with_volume_difference_is_flagged() -> None:
    copy = raw_table().iloc[[3]].assign(tick_volume=1)
    findings = find_duplicates(pd.concat([raw_table(), copy], ignore_index=True))
    assert findings.n_exact_extra_rows == 1
    assert findings.n_exact_with_volume_difference == 1
    assert findings.n_conflicting_timestamps == 0


def test_conflicting_duplicates_block_export_by_default(tmp_path: Path) -> None:
    conflict = raw_table().iloc[[4]].assign(close=lambda t: t["close"] + 5.0)
    table = pd.concat([raw_table(), conflict], ignore_index=True)
    result = clean_candles(table, CleaningSettings(), META)
    assert not result.report.passed
    assert result.report.duplicates["conflicting_timestamps"] == 1
    assert result.report.duplicates["conflicting_rows"] == 2
    assert result.report.duplicates["conflict_examples"][0]["time"] == "2024-01-09T04:00:00Z"
    with pytest.raises(CleaningError):
        save_cleaned_dataset(result, tmp_path)
    assert not any(tmp_path.iterdir())


def test_conflicting_duplicates_dropped_with_policy_drop() -> None:
    conflict = raw_table().iloc[[4]].assign(close=lambda t: t["close"] + 5.0)
    table = pd.concat([raw_table(), conflict], ignore_index=True)
    settings = CleaningSettings(duplicate_conflict_policy="drop")
    result = clean_candles(table, settings, META)
    assert result.report.passed
    assert HOURS[4] not in result.data.index  # neither version is kept
    assert result.report.cleaned_rows == len(HOURS) - 1
    assert result.report.gaps["counts"] == {"unclassified": 1}


# --- OHLC validation -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("column", "value", "rule"),
    [
        ("high", 1.0, "high_below_open_low_close"),
        ("low", 99_999.0, "low_above_open_high_close"),
        ("open", 0.0, "price_non_positive"),
        ("close", -1.0, "price_non_positive"),
        ("open", np.inf, "price_infinite"),
        ("spread", -3, "volume_negative"),
        ("tick_volume", -1, "volume_negative"),
    ],
)
def test_row_violations_detect_each_rule(column: str, value: float, rule: str) -> None:
    table = raw_table()
    table[column] = table[column].astype("float64")
    table.loc[2, column] = value
    flags = row_violations(table, pd.Timedelta(hours=1))
    assert list(flags.columns) == list(ROW_RULES)
    assert flags.loc[2, rule]
    assert flags[rule].sum() == 1


def test_invalid_ohlc_rows_dropped_and_reported() -> None:
    table = raw_table()
    table.loc[3, "high"] = table.loc[3, "low"] - 1.0
    result = clean_candles(table, CleaningSettings(max_invalid_row_ratio=0.1), META)
    assert result.report.passed
    assert result.report.invalid_rows["total"] == 1
    assert result.report.invalid_rows["valid_rows"] == len(HOURS) - 1
    assert result.report.invalid_rows["examples"][0]["time"] == "2024-01-09T03:00:00Z"
    assert (result.data["high"] >= result.data[["open", "close", "low"]].max(axis=1)).all()


def test_invalid_rows_above_ratio_block_export() -> None:
    table = raw_table()
    table.loc[3, "high"] = 1.0
    result = clean_candles(table, CleaningSettings(max_invalid_row_ratio=0.0), META)
    assert not result.report.passed
    assert any("max_invalid_row_ratio" in e for e in result.report.errors)


def test_invalid_rows_with_policy_error_block_export() -> None:
    table = raw_table()
    table.loc[3, "high"] = 1.0
    settings = CleaningSettings(invalid_row_policy="error", max_invalid_row_ratio=1.0)
    assert not clean_candles(table, settings, META).report.passed


# --- UTC timestamps ---------------------------------------------------------------------


def test_misaligned_timestamp_is_blocking() -> None:
    table = raw_table()
    table.loc[5, "time"] = table.loc[5, "time"] + pd.Timedelta(minutes=30)
    result = clean_candles(table, CleaningSettings(max_invalid_row_ratio=1.0), META)
    assert not result.report.passed
    assert any("grid" in e for e in result.report.errors)


def test_output_index_is_sorted_unique_utc_ns() -> None:
    table = raw_table().iloc[::-1].reset_index(drop=True)  # reversed order
    result = clean_candles(table, CleaningSettings(), META)
    idx = result.data.index
    assert str(idx.tz) == "UTC" and idx.name == "time" and idx.unit == "ns"
    assert idx.is_monotonic_increasing and idx.is_unique
    assert not result.report.input_sorted
    assert any("Sorted" in a for a in result.report.actions)


# --- Gaps -------------------------------------------------------------------------------


def test_gaps_are_classified_and_never_filled() -> None:
    # Fri 12 Jan 2024 (NY = UTC-5): weekend from Fri 22:00 UTC to Sun 23:00 UTC.
    friday = pd.date_range("2024-01-12 18:00", "2024-01-12 21:00", freq="1h", tz="UTC")
    sunday = pd.date_range("2024-01-14 23:00", "2024-01-15 05:00", freq="1h", tz="UTC")
    times = friday.append(sunday).delete(-3)  # Mon 03:00 missing -> unclassified gap
    result = clean_candles(raw_table(times), CleaningSettings(), META)
    assert result.report.passed
    assert result.report.gaps["counts"] == {"weekend": 1, "unclassified": 1}
    assert result.report.cleaned_rows == len(times)  # no synthetic candle added
    assert len(result.gaps) == 2


# --- Outliers -----------------------------------------------------------------------------


def test_outlier_spike_is_flagged_by_all_methods_and_kept() -> None:
    df = make_random_walk_candles(days=21)
    spike_at = df.index[300]
    df.loc[spike_at:, ["open", "high", "low", "close"]] *= 1.06  # +6% jump in one hour
    df.loc[spike_at, "open"] = df["close"].iloc[299]
    df.loc[spike_at, "low"] = min(df.loc[spike_at, "low"], df.loc[spike_at, "open"])

    out = detect_return_outliers(df, OutlierSettings())
    assert out.loc[spike_at, "iqr_flag"]
    assert out.loc[spike_at, "robust_z_flag"]
    assert out.loc[spike_at, "rolling_z_flag"]
    assert out.loc[spike_at, "is_candidate"]
    assert out["is_candidate"].sum() <= 3  # the random walk itself is not flagged wholesale

    result = clean_candles(df.reset_index(), CleaningSettings(), META)
    assert result.report.cleaned_rows == len(df)  # flagged only, never removed
    assert result.report.outliers["candidates"] >= 1
    assert spike_at in result.outlier_candidates.index


def test_outliers_only_scored_on_valid_hourly_returns() -> None:
    df = make_random_walk_candles(days=10)
    out = detect_return_outliers(df)
    gaps = df.index.to_series().diff() != pd.Timedelta(hours=1)
    assert not out.index.isin(df.index[gaps.to_numpy()]).any()


def test_outlier_settings_reject_impossible_min_methods() -> None:
    with pytest.raises(ValueError):
        OutlierSettings(min_methods=4)


# --- Immutability and output ----------------------------------------------------------------


def test_cleaning_does_not_modify_input_table() -> None:
    table = pd.concat([raw_table(), raw_table().iloc[[2]]], ignore_index=True)
    table.loc[5, "high"] = 1.0
    before = table.copy(deep=True)
    clean_candles(table, CleaningSettings(max_invalid_row_ratio=0.5), META)
    pd.testing.assert_frame_equal(table, before)


def test_full_cycle_leaves_raw_files_untouched(raw_dir: Path, tmp_path: Path) -> None:
    raw_files = sorted(p for p in raw_dir.iterdir() if p.is_file())
    hashes = {p.name: file_hash(p) for p in raw_files}
    raw = load_raw_input(raw_dir, "XAUUSD", "H1")
    result = clean_candles(raw.table, CleaningSettings(), raw.metadata, raw.source)
    save_cleaned_dataset(result, tmp_path / "interim")
    assert {p.name: file_hash(p) for p in raw_files} == hashes


def test_save_cleaned_dataset_round_trip(tmp_path: Path) -> None:
    result = clean_candles(raw_table(), CleaningSettings(), META)
    written = save_cleaned_dataset(result, tmp_path)
    path = cleaned_dataset_path(tmp_path, "XAUUSD", "H1")
    assert written[0] == path and path.name == "xauusd_h1_cleaned.parquet"
    assert written[1].name == "xauusd_h1_cleaned.meta.json"
    pd.testing.assert_frame_equal(read_parquet(path), result.data, check_freq=False)


def test_settings_from_config_reads_cleaning_section() -> None:
    from gold_forecast.config import load_config

    settings = CleaningSettings.from_config(load_config())
    assert settings.symbol == "XAUUSD" and settings.timeframe == "H1"
    assert settings.duplicate_conflict_policy in ("error", "drop")
    assert settings.outliers.rolling_window > 0


def test_settings_reject_unknown_policy() -> None:
    with pytest.raises(ValueError):
        CleaningSettings(duplicate_conflict_policy="keep_last")
