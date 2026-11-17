"""Closed-candle policy and H1/H4 synchronisation (ENG-21, ENG-22, ENG-31, ENTRY-006/008)."""

from __future__ import annotations

import pandas as pd
import pytest

from gold_forecast.market_data.models import CandleSeries, DataStatus, Timeframe
from gold_forecast.market_data.timeframes import (
    closed_as_of,
    current_bar_open,
    latest_closed_h4_for_h1,
    split_closed,
    synchronize,
    truncate_series,
)
from gold_forecast.market_data.validation import validate_candles
from md_fixtures import (
    CLOCK,
    RULES,
    candles_from_server,
    h1_server_times,
    h4_server_times,
    utc,
)


def series(frame: pd.DataFrame, tf: Timeframe, as_of: pd.Timestamp) -> CandleSeries:
    quality = validate_candles(
        frame,
        symbol="XAUUSD",
        timeframe=tf,
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3,
        as_of=as_of,
    )
    assert quality.is_usable, quality.summary()
    return CandleSeries("XAUUSD", tf, frame, as_of, quality)


def test_h1_bar_closes_exactly_at_open_plus_one_hour() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    last = frame.index[-1]
    closed, forming = split_closed(frame, Timeframe.H1, last + pd.Timedelta(minutes=59))
    assert closed.index[-1] == last - pd.Timedelta(hours=1)
    assert forming.index.tolist() == [last]
    closed, forming = split_closed(frame, Timeframe.H1, last + pd.Timedelta(hours=1))
    assert closed.index[-1] == last and forming.empty


def test_h4_bar_not_closed_just_because_new_h1_bars_exist() -> None:
    """Monday 20:00 server H4 bar = 18:00Z-22:00Z. At 21:30Z three newer H1 bars are closed,
    but the H4 bar is still forming; it closes only at its own server-grid boundary."""
    h4 = candles_from_server(h4_server_times(days=2))
    h1 = candles_from_server(h1_server_times(days=2))
    now = utc("2026-01-12 21:30")
    h1_closed = closed_as_of(h1, Timeframe.H1, now)
    assert h1_closed.index[-1] == utc("2026-01-12 20:00")  # 22:00 server bar, closed 21:00Z
    h4_closed, h4_forming = split_closed(h4, Timeframe.H4, now)
    assert h4_closed.index[-1] == utc("2026-01-12 14:00")  # 16:00 server bar
    assert h4_forming.index[0] == utc("2026-01-12 18:00")
    assert closed_as_of(h4, Timeframe.H4, utc("2026-01-12 22:00")).index[-1] == utc(
        "2026-01-12 18:00"
    )


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        ("2026-01-12 21:30", "2026-01-12 18:00"),  # winter, server UTC+2
        ("2026-01-12 22:00", "2026-01-12 22:00"),  # boundary belongs to the next bar
        ("2026-07-14 19:30", "2026-07-14 17:00"),  # summer, server UTC+3
    ],
)
def test_current_h4_bar_open_on_server_grid(now: str, expected: str) -> None:
    assert current_bar_open(utc(now), Timeframe.H4, CLOCK) == utc(expected)


def test_synchronize_only_exposes_closed_h4_at_h1_close() -> None:
    h1 = candles_from_server(h1_server_times(days=2))
    h4 = candles_from_server(h4_server_times(days=2))
    end = utc("2026-01-14 00:00")
    view = synchronize(
        series(h1, Timeframe.H1, end), series(h4, Timeframe.H4, end), utc("2026-01-12 21:00")
    )
    assert view.latest_h1 == utc("2026-01-12 20:00")
    assert view.latest_h4 == utc("2026-01-12 14:00")  # 18:00Z bar closes at 22:00Z
    assert (view.h4.frame.index + pd.Timedelta(hours=4) <= view.as_of).all()
    assert (view.h1.frame.index + pd.Timedelta(hours=1) <= view.as_of).all()


def test_latest_closed_h4_for_each_h1_bar() -> None:
    h1 = candles_from_server(h1_server_times(days=1)).index
    h4 = candles_from_server(h4_server_times(days=1)).index  # first H4 = 22:00Z Sunday
    mapping = latest_closed_h4_for_h1(h1, h4)
    # H1 01:00 server (23:00Z) closes at 00:00Z: no H4 bar closed yet (first closes 02:00Z).
    assert pd.isna(mapping[utc("2026-01-11 23:00")])
    # H1 03:00 server (01:00Z) closes at 02:00Z = close of the 00:00 server H4 bar.
    assert mapping[utc("2026-01-12 01:00")] == utc("2026-01-11 22:00")
    # H1 05:00 server (03:00Z) closes at 04:00Z: still the 00:00 server H4 bar.
    assert mapping[utc("2026-01-12 03:00")] == utc("2026-01-11 22:00")
    # H1 06:00 server (04:00Z) closes at 05:00Z: H4 04:00 server (02:00Z) closes 06:00Z.
    assert mapping[utc("2026-01-12 04:00")] == utc("2026-01-11 22:00")
    # H1 07:00 server (05:00Z) closes at 06:00Z: now the 04:00 server H4 bar is closed.
    assert mapping[utc("2026-01-12 05:00")] == utc("2026-01-12 02:00")
    assert all(
        pd.isna(h4_open) or h4_open + pd.Timedelta(hours=4) <= h1_open + pd.Timedelta(hours=1)
        for h1_open, h4_open in mapping.items()
    )


def test_no_look_ahead_truncated_equals_full() -> None:
    """ENG-31: the view at T is identical whether later bars exist or not."""
    h1_full = candles_from_server(h1_server_times(days=5))
    h4_full = candles_from_server(h4_server_times(days=5))
    end = utc("2026-01-17 00:00")
    full = (series(h1_full, Timeframe.H1, end), series(h4_full, Timeframe.H4, end))
    for t in pd.date_range("2026-01-12 02:00", "2026-01-16 20:00", freq="7h", tz="UTC"):
        h1_cut = h1_full[h1_full.index + pd.Timedelta(hours=1) <= t]
        h4_cut = h4_full[h4_full.index + pd.Timedelta(hours=4) <= t]
        cut = (series(h1_cut, Timeframe.H1, t), series(h4_cut, Timeframe.H4, t))
        a, b = synchronize(*full, t), synchronize(*cut, t)
        pd.testing.assert_frame_equal(a.h1.frame, b.h1.frame)
        pd.testing.assert_frame_equal(a.h4.frame, b.h4.frame)


def test_truncate_refuses_unobserved_future() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    s = series(frame, Timeframe.H1, utc("2026-01-13 00:00"))
    with pytest.raises(ValueError, match="only observed"):
        truncate_series(s, utc("2026-01-14 00:00"))
    t = truncate_series(s, utc("2026-01-12 05:00"))
    assert t.quality.status is DataStatus.OK and len(t) == t.quality.n_rows


def test_series_rejects_unclosed_bars() -> None:
    frame = candles_from_server(h1_server_times(days=1))
    with pytest.raises(ValueError, match="not closed"):
        CandleSeries(
            "XAUUSD",
            Timeframe.H1,
            frame,
            frame.index[-1] + pd.Timedelta(minutes=10),
            validate_candles(
                frame,
                symbol="XAUUSD",
                timeframe="H1",
                clock=CLOCK,
                rules=RULES,
                max_unexpected_gap_hours=3,
            ),
        )


def test_series_contract_for_context_03() -> None:
    """A CandleSeries is always UTC, strictly increasing and backed by a usable result."""
    frame = candles_from_server(h1_server_times(days=1))
    as_of = frame.index[-1] + pd.Timedelta(hours=1)
    good = series(frame, Timeframe.H1, as_of)
    with pytest.raises(ValueError, match="strictly increasing"):
        CandleSeries("XAUUSD", Timeframe.H1, frame.iloc[::-1], as_of, good.quality)
    with pytest.raises(ValueError, match="strictly increasing"):
        CandleSeries("XAUUSD", Timeframe.H1, pd.concat([frame, frame.tail(1)]), as_of, good.quality)
    with pytest.raises(ValueError, match="UTC"):
        CandleSeries("XAUUSD", Timeframe.H1, frame.tz_convert("Europe/Athens"), as_of, good.quality)
    with pytest.raises(ValueError, match="does not describe"):
        CandleSeries("XAUUSD", Timeframe.H4, frame.iloc[:0], as_of, good.quality)
    with pytest.raises(ValueError, match="does not describe"):
        CandleSeries("XAUUSDm", Timeframe.H1, frame, as_of, good.quality)
    invalid = validate_candles(
        frame.iloc[:0].tz_localize(None),
        symbol="XAUUSD",
        timeframe="H1",
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3,
    )
    assert invalid.status is DataStatus.INVALID
    with pytest.raises(ValueError, match="must not be served"):
        CandleSeries("XAUUSD", Timeframe.H1, frame, as_of, invalid)
