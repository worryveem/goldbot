"""Boundary cases of the Market Data Engine (Prompt #04, sections 8.1-8.3 and 8.5).

Every schedule below is written by hand from the real MetaQuotes-Demo XAUUSD history
collected on 2026-11-17 (``data/raw``, see docs/TEST_REPORT.md), not derived from the
code under test. Server clock Europe/Athens; New York (NY) = gold market reference.

- Autumn 2026: EU DST ends Sun 2026-10-25, US DST ends Sun 2026-11-01. Week of 10-19:
  server = UTC+3 = NY+7, H1 bars at server hours 01..22. Week of 10-26 (US/EU mismatch):
  server = UTC+2 = NY+6, H1 bars at server 00..22. Week of 11-02: server = UTC+2 = NY+7,
  H1 at 01..22. H4 bars always at server 00/04/08/12/16/20 (6 per weekday).
- Spring 2026: US DST starts 03-08, EU 03-29. Week of 03-23 (mismatch, old schedule with
  a 17:00-18:00 NY break): H1 at server 00..22. From Mon 03-30 (new schedule, break
  16:00-18:00 NY): H1 at 01..22. Good Friday 2026-04-03: no bars at all (holiday).
- Friday early close: Fri 2026-07-03 (US holiday observed), last H1 bar at server 20:00
  (= 17:00Z, summer); a normal Friday ends with the 22:00 server bar.
"""

from __future__ import annotations

import pandas as pd
import pytest

from fakes import FakeMT5, make_rates
from gold_forecast.data.mt5_client import MT5Client
from gold_forecast.market_data.adapters import MT5MarketDataSource, ReplayMarketDataSource
from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.market_data.models import DataStatus, Timeframe
from gold_forecast.market_data.service import MarketDataQualityError, MarketDataService
from gold_forecast.market_data.timeframes import current_bar_open, latest_closed_h4_for_h1
from gold_forecast.market_data.validation import validate_candles
from md_fixtures import CLOCK, RULES, candles_from_server, make_settings, utc

H1_TF, H4_TF = FakeMT5.TIMEFRAME_H1, FakeMT5.TIMEFRAME_H4


def server_hours(monday: str, hours: range, days: int = 5) -> pd.DatetimeIndex:
    """Naive server times: ``hours`` on each of ``days`` weekdays from ``monday``."""
    start = pd.Timestamp(monday)
    return pd.DatetimeIndex(
        [start + pd.Timedelta(days=d, hours=h) for d in range(days) for h in hours]
    )


def h4_week(monday: str, days: int = 5) -> pd.DatetimeIndex:
    return server_hours(monday, range(0, 24, 4), days)


# Autumn 2026 (hand schedule, see module docstring)
AUTUMN_H1 = server_hours("2026-10-19", range(1, 23)).append(
    [server_hours("2026-10-26", range(0, 23)), server_hours("2026-11-02", range(1, 23))]
)
AUTUMN_H4 = h4_week("2026-10-19").append([h4_week("2026-10-26"), h4_week("2026-11-02")])
# Spring 2026: mismatch week, new-schedule week with Good Friday closed, normal week
SPRING_H1 = server_hours("2026-03-23", range(0, 23)).append(
    [server_hours("2026-03-30", range(1, 23), days=4), server_hours("2026-04-06", range(1, 23))]
)
SPRING_H4 = h4_week("2026-03-23").append([h4_week("2026-03-30", days=4), h4_week("2026-04-06")])
# Week with the 2026-07-03 early close (Friday last bar 20:00 server)
EARLY_H1 = server_hours("2026-06-29", range(1, 23), days=4).append(
    pd.DatetimeIndex([pd.Timestamp("2026-07-03") + pd.Timedelta(hours=h) for h in range(1, 21)])
)
EARLY_H4 = h4_week("2026-06-29")


def validate(frame: pd.DataFrame, tf: str, as_of=None, check_freshness=False):  # noqa: ANN001, ANN201
    return validate_candles(
        frame,
        symbol="XAUUSD",
        timeframe=tf,
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3,
        as_of=as_of,
        check_freshness=check_freshness,
    )


def latest_closed(
    server_times: pd.DatetimeIndex, tf: str, now: pd.Timestamp, count: int
) -> pd.DataFrame:
    """Latest closed bars served at ``now`` by a FakeMT5 terminal that, like MT5, holds
    every bar opened up to ``now`` (the forming bar included)."""
    now_server = CLOCK.utc_index_to_server(pd.DatetimeIndex([now]))[0]
    visible = make_rates(server_times[server_times <= now_server])
    fake = FakeMT5(rates_by_timeframe={H1_TF if tf == "H1" else H4_TF: visible})
    source = MT5MarketDataSource(MT5Client(api=fake), CLOCK)
    service = MarketDataService(source, make_settings(), now=lambda: now, sleep=lambda _s: None)
    service.connect()
    return service.get_latest_closed_candles(tf, count).frame


# -- 8.1 US / EU DST --------------------------------------------------------------------


def test_autumn_dst_weeks_h1_convert_and_validate_without_false_gaps() -> None:
    frame = candles_from_server(AUTUMN_H1)
    result = validate(frame, "H1")
    assert result.status is DataStatus.OK, result.summary()
    assert len(frame) == 110 + 115 + 110  # no bar dropped, none duplicated or invented
    assert frame.index.is_unique and frame.index.is_monotonic_increasing
    assert result.gap_counts == {"daily_break": 12, "weekend": 2}
    # Hand conversions: summer UTC+3, then UTC+2 after 2026-10-25
    for ts in (
        "2026-10-18 22:00",  # Mon 10-19 01:00 server (first bar of the week)
        "2026-10-23 19:00",  # Fri 10-23 22:00 server (last bar, UTC+3)
        "2026-10-25 22:00",  # Mon 10-26 00:00 server (US still on DST: opens 18:00 NY)
        "2026-10-30 20:00",  # Fri 10-30 22:00 server (UTC+2)
        "2026-11-01 23:00",  # Mon 11-02 01:00 server (both on standard time)
    ):
        assert utc(ts) in frame.index
    assert utc("2026-10-23 20:00") not in frame.index  # weekend: nothing synthesised


def test_autumn_dst_weeks_h4_keep_six_bars_per_day_on_the_server_grid() -> None:
    frame = candles_from_server(AUTUMN_H4)
    result = validate(frame, "H4")
    assert result.status is DataStatus.OK, result.summary()
    assert len(frame) == 90 and result.gap_counts == {"weekend": 2}
    hours = pd.Series(frame.index.hour, index=frame.index)
    assert set(hours[:"2026-10-24"]) == {21, 1, 5, 9, 13, 17}  # server 00/04/... at UTC+3
    assert set(hours["2026-10-25":]) == {22, 2, 6, 10, 14, 18}  # same grid at UTC+2


def test_spring_mismatch_week_and_schedule_change_validate() -> None:
    # 03-23: server 00..22 (NY+6, old 17-18 NY break); 03-30: 01..22 (new 16-18 NY break)
    frame = candles_from_server(SPRING_H1[:203])
    result = validate(frame, "H1")
    assert result.status is DataStatus.OK, result.summary()
    assert result.gap_counts == {"daily_break": 7, "weekend": 1}
    assert utc("2026-03-22 22:00") in frame.index  # Mon 03-23 00:00 server = Sun 18:00 NY
    assert utc("2026-03-29 22:00") in frame.index  # Mon 03-30 01:00 server (UTC+3)


def test_h4_closes_only_at_its_own_server_boundary_across_dst() -> None:
    # Friday before the EU change: server 21:00 (UTC+3) -> H4 bar opened at 20:00 server
    assert current_bar_open(utc("2026-10-23 18:30"), Timeframe.H4, CLOCK) == utc("2026-10-23 17:00")
    # Monday after the EU change: server 04:30 (UTC+2) -> H4 bar opened at 04:00 server
    assert current_bar_open(utc("2026-10-26 02:30"), Timeframe.H4, CLOCK) == utc("2026-10-26 02:00")
    h4 = latest_closed(AUTUMN_H4, "H4", utc("2026-10-26 01:30"), 3)
    assert h4.index[-1] == utc("2026-10-23 17:00")  # Monday 00:00 server bar still forming
    h4 = latest_closed(AUTUMN_H4, "H4", utc("2026-10-26 02:00"), 3)
    assert h4.index[-1] == utc("2026-10-25 22:00")  # closed exactly at 04:00 server


def test_weekend_across_dst_change_is_not_stale_but_missing_monday_bars_are() -> None:
    week = candles_from_server(server_hours("2026-10-19", range(1, 23)))
    for now in ("2026-10-25 22:30", "2026-10-25 23:59"):  # 0 / 1 missing open hour
        assert validate(week, "H1", utc(now), check_freshness=True).status is DataStatus.OK
    late = validate(week, "H1", utc("2026-10-26 02:00"), check_freshness=True)
    assert late.status is DataStatus.STALE  # 4 open hours (18-21 NY) without a bar

    h4 = candles_from_server(h4_week("2026-10-19"))
    assert validate(h4, "H4", utc("2026-10-26 01:00"), check_freshness=True).is_usable
    stale_h4 = validate(h4, "H4", utc("2026-10-26 02:00"), check_freshness=True)
    assert stale_h4.status is DataStatus.STALE  # the Monday 00:00 server bar should exist


# -- 8.2 Friday early close -------------------------------------------------------------


def test_early_close_bar_is_not_completed_before_its_nominal_close() -> None:
    # The 20:00 server bar (17:00Z) is the broker's last of the day, but it is still forming
    assert latest_closed(EARLY_H1, "H1", utc("2026-07-03 17:30"), 3).index[-1] == utc(
        "2026-07-03 16:00"
    )
    assert latest_closed(EARLY_H1, "H1", utc("2026-07-03 18:00"), 3).index[-1] == utc(
        "2026-07-03 17:00"
    )
    # H4 20:00 server bar has no ticks after 21:00 server, yet closes only at 24:00 server
    assert latest_closed(EARLY_H4, "H4", utc("2026-07-03 18:30"), 2).index[-1] == utc(
        "2026-07-03 13:00"
    )
    assert latest_closed(EARLY_H4, "H4", utc("2026-07-03 21:00"), 2).index[-1] == utc(
        "2026-07-03 17:00"
    )


def test_early_close_weekend_is_not_stale_and_no_bar_is_created() -> None:
    frame = candles_from_server(EARLY_H1)
    saturday = validate(frame, "H1", utc("2026-07-04 10:00"), check_freshness=True)
    assert saturday.status is DataStatus.OK  # 2 open hours (14-15 NY) missing <= 3 h
    assert saturday.n_rows == len(EARLY_H1) == 4 * 22 + 20


def test_much_earlier_close_fails_closed_without_a_holiday_calendar() -> None:
    # Hypothetical close after the 18:00 server bar: 4 open hours missing -> STALE (no
    # broker holiday calendar is assumed; D-012 point 5 / Q-095).
    times = EARLY_H1
    cut = times[times <= pd.Timestamp("2026-07-03 18:00")]
    result = validate(candles_from_server(cut), "H1", utc("2026-07-04 10:00"), True)
    assert result.status is DataStatus.STALE and not result.is_usable


def test_history_across_early_close_reports_gap_and_fills_nothing() -> None:
    monday = server_hours("2026-07-06", range(1, 23), days=1)
    frame = candles_from_server(EARLY_H1.append(monday))
    result = validate(frame, "H1")
    assert result.status is DataStatus.WARNING and result.is_usable
    assert result.has("unclassified_gap") and result.gap_counts["unclassified"] == 1
    assert len(frame) == len(EARLY_H1) + 22


# -- 8.3 Broker holiday (Good Friday 2026-04-03) ----------------------------------------


def test_good_friday_gap_matches_real_data_and_is_accepted_in_history() -> None:
    frame = candles_from_server(SPRING_H1)
    result = validate(frame, "H1")
    assert result.status is DataStatus.WARNING and result.is_usable
    assert result.gap_counts == {"daily_break": 11, "weekend": 1, "unclassified": 1}
    assert len(frame) == 115 + 88 + 110  # no bar invented for the holiday
    gap = result.issues[[i.code for i in result.issues].index("unclassified_gap")]
    assert gap.examples == ("2026-04-05T22:00:00Z",)  # real log: 04-02 19:00Z -> 04-05 22:00Z
    h4 = validate(candles_from_server(SPRING_H4), "H4")
    assert h4.gap_counts == {"weekend": 1, "unclassified": 1}  # real: 04-02 17:00Z -> 04-05 21Z


def test_good_friday_live_fails_closed_then_reopens_with_new_bars() -> None:
    thursday = candles_from_server(server_hours("2026-03-30", range(1, 23), days=4))
    holiday = validate(thursday, "H1", utc("2026-04-03 12:00"), check_freshness=True)
    assert holiday.status is DataStatus.STALE  # no calendar: fail closed, no signal
    times = SPRING_H1
    reopened = candles_from_server(times[times <= pd.Timestamp("2026-04-06 04:00")])
    after = validate(reopened, "H1", utc("2026-04-06 02:00"), check_freshness=True)
    assert after.is_usable  # Monday 04:00 server bar (01:00Z) closed at 02:00Z: fresh again


def test_service_refuses_stale_holiday_data() -> None:
    with pytest.raises(MarketDataQualityError) as exc:
        latest_closed(SPRING_H1[:203], "H1", utc("2026-04-03 12:00"), 50)
    assert exc.value.result.status is DataStatus.STALE


# -- 8.5 H1 / H4 synchronisation --------------------------------------------------------


def test_replay_across_dst_weekend_never_exposes_unclosed_h4() -> None:
    h1 = candles_from_server(AUTUMN_H1)
    h4 = candles_from_server(AUTUMN_H4)
    frames = {Timeframe.H1: h1, Timeframe.H4: h4}
    replay = ReplayMarketDataSource("XAUUSD", frames, now=utc("2026-10-20 00:00"))
    service = MarketDataService(replay, make_settings())
    service._with_retries("connect", service._open, reconnect=False)  # no spec stored
    expected = latest_closed_h4_for_h1(h1.index, h4.index)
    window = h1.index[(h1.index >= utc("2026-10-22 00:00")) & (h1.index < utc("2026-10-27"))]
    for open_time in window:
        now = open_time + pd.Timedelta(hours=1)  # evaluation at the H1 close
        replay.set_now(now)
        view = service.get_multi_timeframe_view(now=now, h1_count=5, h4_count=3)
        assert view.latest_h1 == open_time
        assert view.latest_h4 == expected[open_time]
        assert view.latest_h4 + pd.Timedelta(hours=4) <= now  # never an unclosed H4 bar
        pd.testing.assert_frame_equal(view.h4.frame, h4.loc[view.h4.frame.index])
    # Hand values around the EU DST weekend
    assert expected[utc("2026-10-25 22:00")] == utc("2026-10-23 17:00")  # Fri 20:00 server
    assert expected[utc("2026-10-26 01:00")] == utc("2026-10-25 22:00")  # Mon 00:00 server


def test_h1_and_h4_atr_are_independent() -> None:
    h1 = candles_from_server(AUTUMN_H1)
    h4 = candles_from_server(AUTUMN_H4)
    atr_h1 = calculate_atr(h1, symbol="XAUUSD", timeframe="H1")
    atr_h4 = calculate_atr(h4, symbol="XAUUSD", timeframe="H4")
    changed = h4.copy()
    changed.iloc[-1, changed.columns.get_loc("high")] += 50.0  # touch H4 only
    pd.testing.assert_series_equal(
        calculate_atr(h1, symbol="XAUUSD", timeframe="H1").values, atr_h1.values
    )
    assert calculate_atr(changed, symbol="XAUUSD", timeframe="H4").latest() != atr_h4.latest()
    assert atr_h1.values.index.equals(h1.index) and atr_h4.values.index.equals(h4.index)
