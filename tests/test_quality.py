"""Unit tests for data quality: normalisation, closed candles, gaps and the report."""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from fakes import make_candles
from gold_forecast.data.quality import (
    REQUIRED_COLUMNS,
    GapRules,
    QualityError,
    bar_duration,
    detect_gaps,
    drop_unclosed_candles,
    empty_candles,
    ensure_utc_index,
    normalize_columns,
    validate_ohlcv,
)

# Tuesday/Wednesday 9-10 Jan 2024: no weekend, New York is UTC-5.
WEEKDAY_HOURS = pd.date_range("2024-01-09 00:00", periods=20, freq="1h", tz="UTC")


# --- Normalisation -----------------------------------------------------------


def test_normalize_columns_orders_drops_extras_and_casts() -> None:
    df = make_candles(WEEKDAY_HOURS[:3])
    shuffled = df[["real_volume", "close", "spread", "low", "open", "tick_volume", "high"]].copy()
    shuffled["extra"] = 1
    shuffled["spread"] = shuffled["spread"].astype("int32")  # MT5 uses int32 for spread

    out = normalize_columns(shuffled)

    assert list(out.columns) == list(REQUIRED_COLUMNS)
    assert out["spread"].dtype == "int64"
    assert out["open"].dtype == "float64"
    pd.testing.assert_frame_equal(out, df)


def test_normalize_columns_reports_missing_columns() -> None:
    df = make_candles(WEEKDAY_HOURS[:2]).drop(columns=["spread", "close"])
    with pytest.raises(ValueError, match="close"):
        normalize_columns(df)


def test_ensure_utc_index_converts_other_zone_to_utc() -> None:
    df = make_candles(WEEKDAY_HOURS[:2])
    df.index = df.index.tz_convert("Europe/Athens")  # 02:00 / 03:00 local

    out = ensure_utc_index(df)

    assert str(out.index.tz) == "UTC"
    assert out.index[0] == pd.Timestamp("2024-01-09 00:00", tz="UTC")
    assert out.index.name == "time"


def test_ensure_utc_index_moves_time_column_to_index() -> None:
    df = make_candles(WEEKDAY_HOURS[:2]).reset_index()
    out = ensure_utc_index(df)
    assert out.index.name == "time"
    assert "time" not in out.columns


def test_ensure_utc_index_rejects_naive_timestamps() -> None:
    df = make_candles(WEEKDAY_HOURS[:2])
    df.index = df.index.tz_localize(None)
    with pytest.raises(ValueError, match="naive"):
        ensure_utc_index(df)


def test_ensure_utc_index_sorts_and_keeps_last_duplicate() -> None:
    df = make_candles(WEEKDAY_HOURS[:3])
    revised = df.iloc[[1]].assign(close=9999.5)
    messy = pd.concat([df.iloc[[2, 1, 0]], revised])  # unsorted + duplicated 01:00

    out = ensure_utc_index(messy)

    assert out.index.is_monotonic_increasing
    assert not out.index.duplicated().any()
    assert len(out) == 3
    assert out.loc[WEEKDAY_HOURS[1], "close"] == 9999.5


# --- Closed candles ----------------------------------------------------------


def test_drop_unclosed_candles_uses_open_time_plus_bar_length() -> None:
    df = make_candles(WEEKDAY_HOURS[:4])  # 00:00 .. 03:00
    exactly_on_close = datetime(2024, 1, 9, 3, 0, tzinfo=UTC)
    mid_bar = datetime(2024, 1, 9, 3, 30, tzinfo=UTC)

    # 02:00 bar closes at 03:00 -> kept; 03:00 bar is still forming -> dropped.
    assert drop_unclosed_candles(df, exactly_on_close).index.max() == WEEKDAY_HOURS[2]
    assert drop_unclosed_candles(df, mid_bar).index.max() == WEEKDAY_HOURS[2]
    assert len(drop_unclosed_candles(df, datetime(2024, 1, 9, 4, 0, tzinfo=UTC))) == 4


def test_drop_unclosed_candles_keeps_last_candle_during_market_close() -> None:
    # Last bar of the week: Friday 21:00 UTC. Running on Saturday must keep it.
    df = make_candles(["2024-01-05 20:00", "2024-01-05 21:00"])
    out = drop_unclosed_candles(df, datetime(2024, 1, 6, 12, 0, tzinfo=UTC))
    assert len(out) == 2


def test_drop_unclosed_candles_rejects_naive_now() -> None:
    with pytest.raises(ValueError):
        drop_unclosed_candles(make_candles(WEEKDAY_HOURS[:1]), datetime(2024, 1, 9, 5))


def test_bar_duration() -> None:
    assert bar_duration("H1") == pd.Timedelta(hours=1)
    assert bar_duration("m15") == pd.Timedelta(minutes=15)
    with pytest.raises(ValueError):
        bar_duration("H2")


# --- Gap detection -----------------------------------------------------------


def test_detect_gaps_none_for_continuous_hours() -> None:
    assert detect_gaps(make_candles(WEEKDAY_HOURS)).empty


def test_detect_gaps_classifies_weekend() -> None:
    # Fri 21:00 UTC (16:00 NY, last bar) -> Sun 23:00 UTC (18:00 NY, reopening).
    df = make_candles(["2024-01-05 20:00", "2024-01-05 21:00", "2024-01-07 23:00"])
    gaps = detect_gaps(df)
    assert len(gaps) == 1
    gap = gaps.iloc[0]
    assert gap["category"] == "weekend"
    assert gap["gap_hours"] == 50
    assert gap["missing_bars"] == 49
    assert gap["gap_start"] == pd.Timestamp("2024-01-05 21:00", tz="UTC")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("2024-01-09 21:00", "2024-01-09 23:00"),  # winter: 22:00 UTC = 17:00 EST missing
        ("2024-07-09 20:00", "2024-07-09 22:00"),  # summer: 21:00 UTC = 17:00 EDT missing
    ],
)
def test_detect_gaps_classifies_daily_break_across_dst(before: str, after: str) -> None:
    gaps = detect_gaps(make_candles([before, after]))
    assert gaps["category"].tolist() == ["daily_break"]
    assert gaps["missing_bars"].tolist() == [1]


def test_detect_gaps_marks_unknown_gap_as_unclassified() -> None:
    # Tuesday 10:00 -> 14:00 UTC: three bars missing in normal trading hours.
    gaps = detect_gaps(make_candles(["2024-01-09 10:00", "2024-01-09 14:00"]))
    assert gaps["category"].tolist() == ["unclassified"]
    assert gaps["missing_bars"].tolist() == [3]


def test_gap_rules_from_config() -> None:
    rules = GapRules.from_config({"daily_break_hours": [16, 17], "weekly_open_hour": 17})
    assert rules.daily_break_hours == (16, 17)
    assert rules.weekly_open_hour == 17
    assert rules.market_timezone == "America/New_York"


# --- Validation report -------------------------------------------------------


def test_validate_passes_clean_data() -> None:
    df = make_candles(WEEKDAY_HOURS)
    report = validate_ohlcv(df, now=datetime(2024, 1, 10, tzinfo=UTC))
    assert report.passed, report.errors
    assert report.n_rows == 20
    assert report.start == WEEKDAY_HOURS[0] and report.end == WEEKDAY_HOURS[-1]
    assert report.valid_ratio == 1.0
    assert report.n_gaps == 0
    assert any("real_volume" in note for note in report.notes)  # all zero: note, not error
    report.raise_if_failed()


def test_validate_rejects_empty_data() -> None:
    report = validate_ohlcv(empty_candles())
    assert not report.passed
    assert "empty" in report.errors[0]
    with pytest.raises(QualityError):
        report.raise_if_failed()


def test_validate_rejects_missing_columns_and_naive_index() -> None:
    df = make_candles(WEEKDAY_HOURS[:3])
    assert not validate_ohlcv(df.drop(columns="close")).passed
    naive = df.copy()
    naive.index = naive.index.tz_localize(None)
    assert "naive" in validate_ohlcv(naive).errors[0]


def test_validate_detects_ohlc_violations() -> None:
    df = make_candles(WEEKDAY_HOURS[:10])
    df.iloc[2, df.columns.get_loc("high")] = df["close"].iloc[2] - 0.5  # high < close
    df.iloc[5, df.columns.get_loc("low")] = df["open"].iloc[5] + 0.5  # low > open
    report = validate_ohlcv(df)
    assert not report.passed
    assert report.n_ohlc_violations == 2
    assert report.valid_ratio == pytest.approx(0.8)


def test_validate_detects_nan_inf_non_positive_and_negative_values() -> None:
    df = make_candles(WEEKDAY_HOURS[:6])
    df.iloc[0, df.columns.get_loc("close")] = np.nan
    df.iloc[1, df.columns.get_loc("open")] = np.inf
    df.iloc[2, df.columns.get_loc("low")] = 0.0
    df["spread"] = df["spread"].astype("int64")
    df.iloc[3, df.columns.get_loc("spread")] = -1
    report = validate_ohlcv(df)
    assert report.nan_inf_counts == {"open": 1, "close": 1}
    assert report.n_non_positive_prices == 1
    assert report.negative_counts == {"spread": 1}
    assert not report.passed


def test_validate_flags_duplicates_and_unsorted_timestamps() -> None:
    df = make_candles(WEEKDAY_HOURS[:4])
    report = validate_ohlcv(pd.concat([df, df.iloc[[1]]]))
    assert report.n_duplicates == 1
    assert not report.is_sorted
    assert not report.passed


def test_validate_flags_unclosed_and_misaligned_candles() -> None:
    df = make_candles(["2024-01-09 00:00", "2024-01-09 01:00", "2024-01-09 02:30"])
    report = validate_ohlcv(df, now=datetime(2024, 1, 9, 2, 0, tzinfo=UTC))
    assert report.n_unclosed == 1  # 01:00 closes exactly at 02:00 (ok); 02:30 is not closed
    assert report.n_misaligned == 1
    assert not report.passed


def test_validate_reports_gaps_as_warnings_not_errors() -> None:
    times = [
        "2024-01-09 10:00",
        "2024-01-09 14:00",  # unclassified 4 h gap
        "2024-01-09 21:00",  # unclassified 7 h gap
        "2024-01-09 23:00",  # daily break
    ]
    report = validate_ohlcv(make_candles(times), max_unexpected_gap_hours=5)
    assert report.passed
    assert report.gap_counts == {"unclassified": 2, "daily_break": 1}
    assert report.n_long_unclassified_gaps == 1
    assert report.gap_examples[0]["category"] == "unclassified"
    assert report.gap_examples[0]["gap_hours"] == 7
    assert any("unclassified" in w for w in report.warnings)
