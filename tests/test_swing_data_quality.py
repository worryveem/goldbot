"""Gaps, live vs history, broken input (SWING-011, SWING-020, SWING-023, Q-097 fail closed).

Schedules are written by hand (server clock Europe/Athens, see md_fixtures and
test_market_data_boundaries): a normal H1 day has server hours 01..22, an H4 day server
00/04/.../20. Missing open-market hours are counted against the broker schedule.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pytest

from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.market_data.models import CandleSeries, DataStatus, Timeframe
from gold_forecast.market_data.validation import validate_candles
from gold_forecast.strategy.swing import InputMode, SwingEngine, SwingStatus
from md_fixtures import CLOCK, RULES
from swing_fixtures import (
    GAP_POLICY,
    formula_rows,
    frame_from_rows,
    h1_weeks,
    h4_weeks,
    make_series,
    make_spec,
    provision,
    run,
    server_hours,
)


def series_for(times: pd.DatetimeIndex, timeframe: str = "H1", amplitude: float = 15.0):  # noqa: ANN201
    return make_series(
        frame_from_rows(times, formula_rows(len(times), amplitude=amplitude)), timeframe
    )


def live_and_history(series, warmup: int):  # noqa: ANN001, ANN201
    settings, manifest = provision(series, warmup=warmup)
    history = run(series, settings, manifest, mode=InputMode.HISTORICAL)
    live = run(series, settings, manifest, mode=InputMode.LIVE)
    return history, live


# -- H4 bar missing in the middle of the chain (Q-097 evidence) --------------------------


HOLE = CLOCK.server_to_utc(pd.DatetimeIndex([pd.Timestamp("2026-01-21 08:00")]))[0]


def h4_complete():  # noqa: ANN201
    return series_for(h4_weeks(2), "H4", amplitude=40.0)


def h4_with_hole():  # noqa: ANN201
    """The complete two-week H4 series with one mid-session bar (Wed 08:00 server) removed."""
    complete = h4_complete()
    return make_series(complete.frame.drop(HOLE), "H4"), HOLE


def test_q097_h4_hole_is_warning_data_that_live_mode_refuses() -> None:
    series, hole = h4_with_hole()
    assert series.quality.status is DataStatus.WARNING  # Market Data still serves it
    assert series.quality.has("long_unclassified_gap")
    history, live = live_and_history(series, warmup=20)
    assert live.status is SwingStatus.BLOCKED
    assert live.reasons == ("unverified_unclassified_gap",)
    assert live.minor.pivots == () and live.structural.pivots == ()  # no plausible output
    assert not live.signal_eligible
    # SWING-023: in quality-checked history the gap is accepted and reported, not filled.
    assert history.status is SwingStatus.READY
    (gap,) = history.gaps
    assert gap.gap_end == hole + pd.Timedelta(hours=4) and gap.gap_hours == 8.0
    assert gap.missing_open_hours == 4 and gap.is_long and gap.category == "unclassified"
    assert history.bars_processed == len(series)  # no synthetic bar inserted


def test_swing_023_pivots_crossing_a_long_gap_are_flagged_in_history() -> None:
    series, hole = h4_with_hole()
    history, _ = live_and_history(series, warmup=20)
    gap_end_index = series.frame.index.get_loc(hole + pd.Timedelta(hours=4))
    for p in history.minor.pivots + history.structural.pivots:
        expected = p.pivot_bar_index < gap_end_index <= p.confirmation_bar_index
        assert p.crosses_long_unclassified_gap == expected


def test_swing_023_gap_does_not_reset_state_and_atr_uses_previous_real_close() -> None:
    series, hole = h4_with_hole()
    history, _ = live_and_history(series, warmup=20)
    base, _ = live_and_history(h4_complete(), warmup=20)
    gap_end = hole + pd.Timedelta(hours=4)
    gap_end_index = series.frame.index.get_loc(gap_end)
    for lvl in ("minor", "structural"):
        mine = getattr(history, lvl).pivots
        before = [p for p in mine if p.confirmation_bar_index < gap_end_index]
        assert before, "fixture must confirm pivots before the hole"
        assert before == [
            p for p in getattr(base, lvl).pivots if p.confirmation_bar_index < gap_end_index
        ]
        after = [p for p in mine if p.confirmation_bar_index >= gap_end_index]
        assert after and not any(p.bootstrap for p in after)  # no reset to BOOTSTRAP
    # TR of the bar after the hole uses the close of the previous REAL bar (SWING-016/023).
    tr = calculate_atr(series, 14).true_range
    frame = series.frame
    prev_close = frame["close"].iloc[gap_end_index - 1]
    h, lo = frame["high"].iloc[gap_end_index], frame["low"].iloc[gap_end_index]
    assert tr.iloc[gap_end_index] == max(h - lo, abs(h - prev_close), abs(lo - prev_close))


# -- valid broker closures must not look like missing data -----------------------------


def test_weekends_and_daily_breaks_are_expected_gaps_in_live_mode() -> None:
    series = series_for(h1_weeks(2))
    history, live = live_and_history(series, warmup=50)
    assert series.quality.gap_counts == {"daily_break": 8, "weekend": 1}
    assert live.status is SwingStatus.READY and live.gaps == ()
    assert live.minor.pivots == history.minor.pivots


def test_dst_weeks_are_not_missing_data() -> None:
    # Autumn 2026 (hand schedule of test_market_data_boundaries): EU DST ends 10-25,
    # US DST ends 11-01; the mismatch week has server hours 00..22.
    server = server_hours("2026-10-19", range(1, 23)).append(
        [server_hours("2026-10-26", range(0, 23)), server_hours("2026-11-02", range(1, 23))]
    )
    series = series_for(CLOCK.server_to_utc(server))
    _, live = live_and_history(series, warmup=100)
    assert live.status is SwingStatus.READY and live.gaps == ()


def test_friday_early_close_is_accepted_live_but_reported() -> None:
    # Fri 2026-07-03: last H1 bar at server 20:00 instead of 22:00 (2 open hours lost).
    server = server_hours("2026-06-29", range(1, 23), days=4).append(
        [
            pd.DatetimeIndex(
                [pd.Timestamp("2026-07-03") + pd.Timedelta(hours=h) for h in range(1, 21)]
            ),
            server_hours("2026-07-06", range(1, 23)),
        ]
    )
    series = series_for(CLOCK.server_to_utc(server))
    history, live = live_and_history(series, warmup=50)
    (gap,) = history.gaps
    assert gap.missing_open_hours == 2  # <= max_unexpected_gap_hours (3)
    assert live.status is SwingStatus.READY  # not mistaken for lost data
    assert live.minor.pivots == history.minor.pivots


def test_holiday_without_bars_blocks_live_but_not_history() -> None:
    # Good Friday 2026-04-03 has no bars at all (hand schedule from the real history).
    server = server_hours("2026-03-30", range(1, 23), days=4).append(
        server_hours("2026-04-06", range(1, 23))
    )
    series = series_for(CLOCK.server_to_utc(server))
    history, live = live_and_history(series, warmup=50)
    assert history.status is SwingStatus.READY and len(history.gaps) == 1
    assert history.gaps[0].missing_open_hours > 3
    assert live.reasons == ("unverified_unclassified_gap",)


def test_live_accepts_gaps_already_verified_in_the_snapshot() -> None:
    server = server_hours("2026-03-30", range(1, 23), days=4).append(
        [server_hours("2026-04-06", range(1, 23)), server_hours("2026-04-13", range(1, 23))]
    )
    series = series_for(CLOCK.server_to_utc(server))
    settings, manifest = provision(series, warmup=50)
    hist = SwingEngine(
        manifest=manifest,
        settings=settings,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.HISTORICAL,
    )
    hist.update(make_series(series.frame.iloc[:150]))  # history includes Good Friday
    live = SwingEngine(
        manifest=manifest,
        settings=settings,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.LIVE,
        snapshot=hist.snapshot,
    )
    result = live.update(series)
    assert result.status is SwingStatus.READY, result.reasons
    assert result.minor.pivots == run(series, settings, manifest).minor.pivots
    # A new mid-session hole after the snapshot blocks and keeps the last good snapshot.
    saved = live.snapshot
    holed = make_series(series.frame.drop(series.frame.index[-30:-25]))
    tail_live = SwingEngine(
        manifest=manifest,
        settings=settings,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.LIVE,
        snapshot=hist.snapshot,
    )
    blocked = tail_live.update(holed)
    assert blocked.reasons == ("unverified_unclassified_gap",)
    assert tail_live.snapshot == hist.snapshot and saved is not None


# -- invalid input never reaches the machine (SWING-020) -------------------------------


def test_stale_series_cannot_be_built_for_the_engine() -> None:
    frame = frame_from_rows(h1_weeks(1)[:40], formula_rows(40))
    now = frame.index[-1] + pd.Timedelta(hours=8)  # market open, 7 closed bars missing
    quality = validate_candles(
        frame,
        symbol="XAUUSD",
        timeframe="H1",
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3.0,
        as_of=now,
        check_freshness=True,
    )
    assert quality.status is DataStatus.STALE
    with pytest.raises(ValueError, match="fail closed"):
        CandleSeries("XAUUSD", Timeframe.H1, frame, now, quality)


def test_conflicting_duplicate_timestamps_are_rejected_before_swing() -> None:
    frame = frame_from_rows(h1_weeks(1)[:30], formula_rows(30))
    dup = pd.concat([frame, frame.iloc[[10]].assign(close=frame["close"].iloc[10] + 1)])
    quality = validate_candles(
        dup.sort_index(kind="stable"),
        symbol="XAUUSD",
        timeframe="H1",
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3.0,
    )
    assert quality.status is DataStatus.INVALID and quality.has("duplicate_timestamp")
    with pytest.raises(ValueError):
        CandleSeries(
            "XAUUSD",
            Timeframe.H1,
            dup.sort_index(kind="stable"),
            frame.index[-1] + pd.Timedelta(hours=1),
            quality,
        )


def test_invalid_ohlc_smuggled_past_validation_blocks_the_run() -> None:
    series = series_for(h1_weeks(1)[:60])
    settings, manifest = provision(series, warmup=20)
    frame = series.frame.copy()
    frame.iloc[40, frame.columns.get_loc("high")] = frame["low"].iloc[40] - 1.0  # high < low
    forged = CandleSeries("XAUUSD", Timeframe.H1, frame, series.as_of, series.quality)
    result = run(forged, settings, manifest)
    assert result.reasons == ("invalid_ohlc",) and result.minor.pivots == ()


def test_unclosed_bar_is_never_in_a_series() -> None:
    series = series_for(h1_weeks(1)[:30])
    with pytest.raises(ValueError, match="not closed"):
        dataclasses.replace(series, as_of=series.frame.index[-1] + pd.Timedelta(minutes=30))


def test_naive_timestamps_are_refused() -> None:
    frame = frame_from_rows(h1_weeks(1)[:30], formula_rows(30))
    naive = frame.set_axis(frame.index.tz_localize(None))
    quality = validate_candles(
        naive,
        symbol="XAUUSD",
        timeframe="H1",
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3.0,
    )
    assert quality.status is DataStatus.INVALID and quality.has("naive_timestamp")
    assert np.all(frame.index.tz is not None)
