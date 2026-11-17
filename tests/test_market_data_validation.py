"""Validation of candles and quotes for the strategy-facing interface (ENG-20…25, SWING-020/023)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from gold_forecast.data.cleaning import CleaningSettings, clean_candles, row_violations
from gold_forecast.market_data.models import DataStatus, QuoteStatus, RawTick, Timeframe
from gold_forecast.market_data.validation import (
    detect_candle_gaps,
    drop_identical_duplicates,
    evaluate_quote,
    validate_candles,
)
from md_fixtures import (
    CLOCK,
    RULES,
    candles_from_server,
    h1_server_times,
    h4_server_times,
    utc,
)


def validate(frame, timeframe="H1", **kwargs):
    kwargs.setdefault("max_unexpected_gap_hours", 3.0)
    return validate_candles(
        frame, symbol="XAUUSD", timeframe=timeframe, clock=CLOCK, rules=RULES, **kwargs
    )


# -- valid / invalid OHLC -----------------------------------------------------


def test_valid_h1_week_is_ok() -> None:
    frame = candles_from_server(h1_server_times())
    result = validate(frame, as_of=utc("2026-01-17 12:00"))
    assert result.status is DataStatus.OK, result.summary()
    # nightly break (server 23:00-01:00) x4 nights, no unexpected gap
    assert result.gap_counts == {"daily_break": 4}
    assert result.first_open_time == utc("2026-01-11 23:00")  # Monday 01:00 server = UTC+2


def test_valid_h4_week_is_ok_on_server_grid() -> None:
    frame = candles_from_server(h4_server_times())
    assert frame.index[0] == utc("2026-01-11 22:00")  # Monday 00:00 server
    result = validate(frame, "H4", as_of=utc("2026-01-17 12:00"))
    assert result.status is DataStatus.OK, result.summary()


@pytest.mark.parametrize(
    ("column", "value", "code"),
    [
        ("high", 1.0, "high_below_open_close"),
        ("low", 99999.0, "low_above_open_close"),
        ("close", -1.0, "non_positive_price"),
        ("open", np.nan, "missing_values"),
        ("tick_volume", -5, "negative_volume"),
    ],
)
def test_invalid_ohlc_is_rejected_not_repaired(column: str, value: float, code: str) -> None:
    frame = candles_from_server(h1_server_times(days=1))
    if column == "open":
        frame[column] = frame[column].astype("float64")
    frame.iloc[3, frame.columns.get_loc(column)] = value
    before = frame.copy()
    result = validate(frame)
    assert result.status is DataStatus.INVALID
    assert result.has(code)
    assert not result.is_usable
    pd.testing.assert_frame_equal(frame, before)  # never modified


def test_high_below_low_detected() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    row = frame.index[2]
    frame.loc[row, ["open", "high", "low", "close"]] = [2000.0, 1999.0, 2001.0, 2000.0]
    result = validate(frame)
    assert result.has("high_below_low")
    assert result.status is DataStatus.INVALID


# -- duplicates / ordering ----------------------------------------------------


def test_identical_duplicates_dropped_conflicting_duplicates_block() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    identical = pd.concat([frame, frame.iloc[[5]]]).sort_index(kind="mergesort")
    cleaned, n = drop_identical_duplicates(identical)
    assert n == 1
    assert validate(cleaned).status is DataStatus.OK

    conflict = frame.iloc[[5]].copy()
    conflict["close"] += 0.5
    conflicting = pd.concat([frame, conflict]).sort_index(kind="mergesort")
    cleaned, n = drop_identical_duplicates(conflicting)
    assert n == 0
    result = validate(cleaned)
    assert result.status is DataStatus.INVALID
    assert result.has("duplicate_timestamp")


def test_non_increasing_timestamps_rejected() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    shuffled = frame.iloc[[0, 2, 1, 3]]
    result = validate(shuffled)
    assert result.has("non_increasing_timestamp")
    assert result.status is DataStatus.INVALID


# -- missing candles / gaps ---------------------------------------------------


def test_weekend_gap_is_expected_closure() -> None:
    times = h1_server_times(days=5).append(h1_server_times("2026-01-19", days=1))
    gaps = detect_candle_gaps(candles_from_server(times), Timeframe.H1, RULES)
    assert gaps["category"].value_counts().to_dict() == {"daily_break": 4, "weekend": 1}


def test_missing_h1_bar_in_session_is_unclassified_warning() -> None:
    times = h1_server_times(days=1).delete(10)  # server 11:00 Monday missing
    result = validate(candles_from_server(times))
    assert result.status is DataStatus.WARNING  # accepted in history, reported (SWING-023)
    assert result.is_usable
    assert result.has("unclassified_gap")
    assert not result.has("long_unclassified_gap")


def test_long_unclassified_gap_reported() -> None:
    times = h1_server_times(days=1).delete(slice(5, 10))  # 5 bars missing
    result = validate(candles_from_server(times))
    assert result.has("long_unclassified_gap")
    assert result.status is DataStatus.WARNING


def test_missing_h4_bar_midweek_is_unclassified() -> None:
    times = h4_server_times(days=2).delete(3)  # Monday 12:00 server
    gaps = detect_candle_gaps(candles_from_server(times), Timeframe.H4, RULES)
    assert gaps["category"].tolist() == ["unclassified"]


def test_missing_monday_open_h4_bar_is_not_a_weekend() -> None:
    """The Monday 00:00 server H4 bar opens at Sun 17:00 NY but holds 01:00-04:00 trading.

    Classifying by the missing bar's open time alone would call it 'weekend'; the whole
    interval is checked, so it is an unexpected gap.
    """
    friday = h4_server_times("2026-01-12", days=5)
    next_week = h4_server_times("2026-01-19", days=1).delete(0)
    gaps = detect_candle_gaps(candles_from_server(friday.append(next_week)), Timeframe.H4, RULES)
    assert gaps["category"].tolist() == ["unclassified"]

    complete = friday.append(h4_server_times("2026-01-19", days=1))
    gaps = detect_candle_gaps(candles_from_server(complete), Timeframe.H4, RULES)
    assert gaps["category"].tolist() == ["weekend"]


# -- timestamps / grid / closed policy ----------------------------------------


def test_naive_timestamps_rejected() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    frame.index = frame.index.tz_localize(None)
    result = validate(frame)
    assert result.has("naive_timestamp")
    assert result.status is DataStatus.INVALID


def test_non_utc_timezone_rejected() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    frame.index = frame.index.tz_convert("Europe/Athens")
    assert validate(frame).has("non_utc_timezone")


def test_h4_on_utc_grid_is_off_the_broker_grid() -> None:
    """00:00Z/04:00Z... is 02:00/06:00 server time: not an H4 boundary of this broker."""
    index = pd.date_range("2026-01-12 00:00", periods=6, freq="4h", tz="UTC", name="time")
    frame = candles_from_server(h4_server_times(days=1))
    frame.index = index.as_unit("ns")
    result = validate(frame, "H4")
    assert result.has("off_grid")
    assert result.status is DataStatus.INVALID


def test_summer_h4_grid_shifts_with_broker_dst() -> None:
    frame = candles_from_server(h4_server_times("2026-07-13", days=1))
    assert frame.index[0] == utc("2026-07-12 21:00")  # server UTC+3 in summer
    assert validate(frame, "H4").status is DataStatus.OK


def test_cleaning_checks_h4_grid_in_server_time() -> None:
    """Known gap fixed: cleaning used the UTC 4h grid and rejected every broker H4 bar."""
    frame = candles_from_server(h4_server_times(days=2))
    table = frame.reset_index()
    flags = row_violations(table, pd.Timedelta(hours=4), CLOCK)
    assert not flags["misaligned_timestamp"].any()
    assert row_violations(table, pd.Timedelta(hours=4))["misaligned_timestamp"].all()

    with pytest.raises(ValueError, match="broker clock"):
        CleaningSettings(timeframe="H4")
    settings = CleaningSettings(timeframe="H4", broker_clock=CLOCK, gap_rules=RULES)
    result = clean_candles(table, settings)
    assert result.report.passed, result.report.errors
    assert len(result.data) == len(frame)


def test_unclosed_and_future_bars_rejected() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    last_open = frame.index[-1]
    result = validate(frame, as_of=last_open + pd.Timedelta(minutes=30))
    assert result.has("unclosed_candle")
    assert result.status is DataStatus.INVALID
    result = validate(frame, as_of=last_open - pd.Timedelta(minutes=30))
    assert result.has("future_timestamp")


def test_insufficient_bars() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    result = validate(frame, min_bars=100)
    assert result.status is DataStatus.INSUFFICIENT
    assert not result.is_usable


def test_empty_data_is_not_usable() -> None:
    frame = candles_from_server(h1_server_times(days=1)).iloc[:0]
    result = validate(frame)
    assert result.status is DataStatus.EMPTY
    assert not result.is_usable


# -- freshness (SWING-023, live) ------------------------------------------------


def test_stale_data_while_market_open_fails_closed() -> None:
    frame = candles_from_server(h1_server_times(days=1)[:5])  # Monday 01:00-05:00 server
    # Monday 12:30 server = 10:30Z: bars 06..11 server should exist (6 open hours).
    result = validate(frame, as_of=utc("2026-01-12 10:30"), check_freshness=True)
    assert result.status is DataStatus.STALE
    assert result.has("stale_data")


def test_three_missing_open_hours_is_not_yet_stale() -> None:
    frame = candles_from_server(h1_server_times(days=1)[:5])  # last bar 05:00 server
    # 09:30 server: bars 06, 07, 08 missing = 3 open hours, limit is "more than 3 h".
    result = validate(frame, as_of=utc("2026-01-12 07:30"), check_freshness=True)
    assert result.status is DataStatus.OK


def test_weekend_is_not_stale() -> None:
    frame = candles_from_server(h1_server_times(days=5))
    result = validate(frame, as_of=utc("2026-01-17 12:00"), check_freshness=True)
    assert result.status is DataStatus.OK


def test_forming_h4_bar_is_not_counted_as_missing() -> None:
    frame = candles_from_server(h4_server_times(days=1)[:3])  # 00, 04, 08 server
    # 15:30 server: the 12:00 bar is forming, nothing is missing.
    result = validate(frame, "H4", as_of=utc("2026-01-12 13:30"), check_freshness=True)
    assert result.status is DataStatus.OK
    # 16:30 server: the 12:00 bar should be closed -> 4 open hours missing -> stale.
    result = validate(frame, "H4", as_of=utc("2026-01-12 14:30"), check_freshness=True)
    assert result.status is DataStatus.STALE


# -- quotes ------------------------------------------------------------------------

NOW = utc("2026-01-12 10:00:00")


def quote(tick, max_age=5.0):
    return evaluate_quote("XAUUSD", tick, received_at=NOW, max_age_seconds=max_age, point=0.01)


def test_valid_quote_and_spread() -> None:
    q = quote(RawTick(2650.10, 2650.35, NOW - pd.Timedelta(seconds=1)))
    assert q.status is QuoteStatus.VALID and q.is_valid
    assert q.spread == pytest.approx(0.25)
    assert q.spread_points == pytest.approx(25.0)
    assert q.age_seconds == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("bid", "ask"),
    [(2650.0, 2649.0), (0.0, 2650.0), (2650.0, float("nan")), (None, 2650.0), (-1.0, 1.0)],
)
def test_invalid_bid_ask_is_rejected(bid, ask) -> None:
    q = quote(RawTick(bid, ask, NOW))
    assert q.status is QuoteStatus.INVALID_PRICES
    assert not q.is_valid


def test_missing_tick_never_becomes_a_price() -> None:
    q = quote(None)
    assert q.status is QuoteStatus.MISSING
    assert q.bid is None and q.ask is None and q.spread is None


def test_stale_and_skewed_quotes() -> None:
    assert quote(RawTick(1.0, 1.1, NOW - pd.Timedelta(seconds=6))).status is QuoteStatus.STALE
    assert quote(RawTick(1.0, 1.1, NOW + pd.Timedelta(seconds=60))).status is QuoteStatus.CLOCK_SKEW


def test_unconfigured_max_age_fails_closed() -> None:
    """quote.max_age_seconds is UNRESOLVED (Q-074): no implicit threshold (ENG-15)."""
    q = quote(RawTick(1.0, 1.1, NOW), max_age=None)
    assert q.status is QuoteStatus.FRESHNESS_UNKNOWN
    assert not q.is_valid
