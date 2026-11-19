"""Trendline Engine review (Context 05, Prompt #10): regressions R1-R3 and boundary matrix.

R1  non-finite prices gave accidental ``OverflowError`` / silent NaN in the public geometry.
R2  a checkpoint whose anchors / closes disagree with the consumed swings and bars resumed
    silently and produced a different history than a continuous run.
R3  ``TrendlineSnapshot.from_dict`` accepted NaN prices.

The boundary cases (break on the next pivot's confirmation bar, born and broken on one bar,
DST weeks, other ticks / symbols, snapshot at every bar, late chunked data, bar-index edges,
duplicate / unsorted bars) have expected values computed by hand in the comments.
"""

from __future__ import annotations

import dataclasses
import json
import math
from dataclasses import dataclass

import pandas as pd
import pytest

from dow_fixtures import Case, up_case
from gold_forecast.market_data.models import CandleSeries
from gold_forecast.strategy.dow import TrendState
from gold_forecast.strategy.trendline import (
    Alignment,
    LineSide,
    Side,
    TrendlineDirection,
    TrendlineEngine,
    TrendlineSnapshot,
    TrendlineSnapshotError,
    TrendlineStatus,
    assess_touch,
    line_value,
    side_of,
    timeframe_context,
    trend_filter,
)
from swing_fixtures import h1_weeks, h4_weeks
from trendline_fixtures import SETTINGS, padded, run, supersede_case, transition_case

BULL, BEAR = TrendlineDirection.BULL, TrendlineDirection.BEAR
NON_FINITE = [math.nan, math.inf, -math.inf]


def _dir(mirrored: bool) -> TrendlineDirection:
    return BEAR if mirrored else BULL


# -- R1: non-finite prices ------------------------------------------------------------------


@pytest.mark.parametrize("bad", NON_FINITE)
def test_r1_side_of_refuses_non_finite_prices(bad):
    with pytest.raises(ValueError, match="finite"):
        side_of(bad, 100.0, 0.01)
    with pytest.raises(ValueError, match="finite"):
        side_of(100.0, bad, 0.01)


@pytest.mark.parametrize("bad", NON_FINITE)
def test_r1_line_value_refuses_non_finite_anchors(bad):
    with pytest.raises(ValueError, match="finite"):
        line_value(bad, 0, 1.0, 2, 1)


@pytest.mark.parametrize("bad", NON_FINITE)
def test_r1_touch_refuses_non_finite_quote(bad):
    line = run(up_case()).tl.lines[1]
    with pytest.raises(ValueError, match="finite"):
        assess_touch(line, 12, bad, 106.0, 0.4, 0.01)
    with pytest.raises(ValueError, match="finite"):
        assess_touch(line, 12, 100.5, bad, 0.4, 0.01)


# -- R2 / R3: corrupted checkpoints -----------------------------------------------------------


def _snap16():
    case = supersede_case()
    return case, run(case.truncated(16)).tl.snapshot  # v2 active, nothing pending


def _resume(case, snap):  # noqa: ANN001, ANN202
    return run(case, TrendlineEngine(settings=SETTINGS, snapshot=snap)).tl


def test_r2_line_anchor_differing_from_its_candidate_blocks():
    case, snap = _snap16()
    v2 = snap.lines[1]
    tampered = dataclasses.replace(v2, anchors=dataclasses.replace(v2.anchors, anchor_1_price=50.0))
    r = _resume(case, dataclasses.replace(snap, lines=(snap.lines[0], tampered)))
    assert r.is_blocked and r.reasons == ("snapshot_inconsistent",)
    assert r.snapshot.lines[1].anchors.anchor_1_price == 50.0  # the bad checkpoint is kept as is


def test_r2_line_and_candidate_both_tampered_block_against_consumed_swings():
    case, snap = _snap16()
    v2 = snap.lines[1]
    anchors = dataclasses.replace(v2.anchors, anchor_1_price=50.0)
    lines = (snap.lines[0], dataclasses.replace(v2, anchors=anchors))
    cands = tuple(
        dataclasses.replace(c, anchors=anchors) if c.candidate_id == v2.trendline_id else c
        for c in snap.candidates
    )
    r = _resume(case, dataclasses.replace(snap, lines=lines, candidates=cands))
    assert r.reasons == ("snapshot_inconsistent",)
    assert any("consumed swings" in n for n in r.notes)


def test_r2_anchor_label_or_confirmation_tampered_blocks():
    case, snap = _snap16()
    v2 = snap.lines[1]
    for change in ({"anchor_2_label": "EL"}, {"anchor_2_bar_index": 8}):
        anchors = dataclasses.replace(v2.anchors, **change)
        lines = (snap.lines[0], dataclasses.replace(v2, anchors=anchors))
        cands = tuple(
            dataclasses.replace(c, anchors=anchors) if c.candidate_id == v2.trendline_id else c
            for c in snap.candidates
        )
        r = _resume(case, dataclasses.replace(snap, lines=lines, candidates=cands))
        assert r.reasons == ("snapshot_inconsistent",), change


def test_r2_break_close_not_matching_the_bars_blocks():
    case, snap = _snap16()
    v2 = snap.lines[1]
    r = _resume(
        case,
        dataclasses.replace(
            snap, lines=(snap.lines[0], dataclasses.replace(v2, break_close=111.0))
        ),
    )
    assert r.reasons == ("snapshot_inconsistent",)
    assert any("break close" in n for n in r.notes)


def test_r2_valid_checkpoint_still_resumes_like_batch():
    case, snap = _snap16()
    r = _resume(case, snap)
    batch = run(case).tl
    assert not r.is_blocked and (r.lines, r.events) == (batch.lines, batch.events)


def test_r3_nan_price_in_snapshot_json_is_refused():
    _, snap = _snap16()
    data = snap.to_dict()
    data["lines"][1]["break_close"] = float("nan")
    with pytest.raises(TrendlineSnapshotError, match="Malformed"):
        TrendlineSnapshot.from_dict(json.loads(json.dumps(data)))
    data = snap.to_dict()
    data["candidates"][0]["anchors"]["anchor_2_price"] = float("inf")
    with pytest.raises(TrendlineSnapshotError):
        TrendlineSnapshot.from_dict(json.loads(json.dumps(data)))


# -- boundary: break on the next pivot's confirmation bar (D-015 #3, inclusive) ---------------


@pytest.mark.parametrize("mirrored", [False, True])
def test_break_on_the_next_pivot_confirmation_bar_still_builds_the_line(mirrored):
    # L2 (bar 9) confirmed on bar 10; bar 11: H2 wick 115, close 108 (no break);
    # bar 12: close 109.5 > H1 109 AND H2 confirmed -> step 1 (break) runs before step 2.
    case = up_case(
        closes=[100, 96, 100, 104, 101, 98, 103, 108, 104, 100, 105, 108, 109.5, 106, 103],
        highs={11: 115.0},
    )
    case.specs = case.specs[:5] + [("H", 11, 12)]
    case = case.mirrored() if mirrored else case
    r = run(case)
    v2 = [x for x in r.tl.lines if x.direction is _dir(mirrored)][1]
    assert (v2.break_bar_index, v2.available_bar_index) == (12, 12)
    assert v2.status is TrendlineStatus.ACTIVE
    assert not any(e.kind.value == "CANDIDATE_EXPIRED" for e in r.tl.events)


@pytest.mark.parametrize("mirrored", [False, True])
def test_line_born_and_broken_on_the_same_bar(mirrored):
    # L0 70, H0 105, L1 80 (HL), H1 109 (HH -> UP on bar 8), L2 99 at bar 9 confirmed on
    # bar 11; bar 10 closes 110 > 109 (break before the confirmation). Line through
    # (5, 80) and (9, 99): slope 4.75, value(11) = 108.5 > close 105 -> born and broken.
    case = up_case(
        closes=[100, 96, 100, 104, 101, 98, 103, 108, 104, 100, 110, 105, 106, 103, 101],
        lows={1: 70.0, 5: 80.0},
    )
    case.specs = [("L", 1, 2), ("H", 3, 4), ("L", 5, 6), ("H", 7, 8), ("L", 9, 11)]
    case = case.mirrored() if mirrored else case
    r = run(case)
    v2 = [x for x in r.tl.lines if x.direction is _dir(mirrored)][1]
    assert (v2.break_bar_index, v2.available_bar_index, v2.status_bar_index) == (10, 11, 11)
    assert v2.status is TrendlineStatus.BROKEN and v2.born_active
    assert v2.break_line_value == (91.5 if mirrored else 108.5)
    assert v2.break_trigger_close == (95.0 if mirrored else 105.0)
    assert r.tl.state_at(case.close_time(11)).active(_dir(mirrored)) is None


def test_bull_and_bear_are_never_active_together():
    for case in (transition_case(), transition_case().mirrored(), supersede_case(), up_case()):
        r = run(case)
        for t in r.series.frame.index + case.tf.duration:
            state = r.tl.state_at(t)
            assert state.active_bull is None or state.active_bear is None


# -- boundary: ticks and symbols (GEN-02) ----------------------------------------------------


@pytest.mark.parametrize(("tick", "symbol"), [(0.01, "XAUUSD"), (0.1, "XAUUSD"), (0.25, "XAGUSD")])
def test_other_tick_sizes_and_symbols_give_the_same_structure(tick, symbol):
    ref = run(up_case()).tl
    r = run(up_case(tick=tick, symbol=symbol)).tl
    assert [
        (x.version, x.anchor_1_bar_index, x.anchor_2_bar_index, x.break_bar_index, x.status)
        for x in r.lines
    ] == [
        (x.version, x.anchor_1_bar_index, x.anchor_2_bar_index, x.break_bar_index, x.status)
        for x in ref.lines
    ]
    assert all(x.symbol == symbol for x in r.lines)
    if symbol != "XAUUSD":
        assert {x.trendline_id for x in r.lines}.isdisjoint({x.trendline_id for x in ref.lines})


def test_tick_grid_equality_at_coarse_tick():
    # 101.5 exactly on the line at bar 14 with tick 0.25 -> ON, not a break (TREND-010)
    closes = [100, 96, 100, 104, 101, 98, 103, 108, 104, 100, 105, 110, 106, 103, 101.5]
    r = run(up_case(closes=closes, tick=0.25)).tl
    assert r.lines[1].status is TrendlineStatus.ACTIVE
    assert side_of(101.5, r.lines[1].value_at(14), 0.25) is LineSide.ON
    assert side_of(101.25, r.lines[1].value_at(14), 0.25) is LineSide.BELOW


# -- boundary: snapshot at every bar, late chunked data ---------------------------------------


@pytest.mark.parametrize(
    "make", [transition_case, supersede_case, lambda: transition_case().mirrored()]
)
def test_restart_from_a_snapshot_taken_at_every_bar_equals_batch(make):
    case = make()
    batch = run(case).tl
    for k in range(1, len(case.rows)):
        snap = TrendlineSnapshot.from_dict(
            json.loads(json.dumps(run(case.truncated(k)).tl.snapshot.to_dict()))
        )
        resumed = run(case, TrendlineEngine(settings=SETTINGS, snapshot=snap)).tl
        assert (resumed.lines, resumed.candidates, resumed.events) == (
            batch.lines,
            batch.candidates,
            batch.events,
        ), f"snapshot after bar {k - 1}"


@pytest.mark.parametrize("chunks", [(5, 12, None), (1, 2, 20, None), (17, None)])
def test_late_data_arriving_in_chunks_equals_batch(chunks):
    case = transition_case()
    engine = TrendlineEngine(settings=SETTINGS)
    for k in chunks:
        r = run(case if k is None else case.truncated(k), engine).tl
    batch = run(case).tl
    assert (r.lines, r.events, r.snapshot) == (batch.lines, batch.events, batch.snapshot)


# -- boundary: bar index at exact open / close times -----------------------------------------


def test_bar_index_at_exact_bar_edges():
    case = padded(up_case(), 100)  # weekend between bars 109 and 110
    tl = run(case).tl
    times = case.times()
    assert tl.bar_index_at(times[50]) == 50  # open time belongs to its bar
    assert tl.bar_index_at(times[50] + pd.Timedelta(hours=1) - pd.Timedelta(microseconds=1)) == 50
    assert tl.bar_index_at(times[50] + pd.Timedelta(hours=1)) == 51  # close = next open
    assert tl.bar_index_at(times[109] + pd.Timedelta(hours=1)) is None  # Friday close: gap
    assert tl.bar_index_at(times[110]) == 110
    assert tl.bar_index_at(times[0] - pd.Timedelta(minutes=1)) is None


# -- boundary: DST weeks (US 2026-03-08, EU 2026-03-29 / 2026-10-25, US 2026-11-01) ----------


@dataclass
class DstCase(Case):
    """A hand case placed on the broker grid of a chosen week (BrokerClock handles DST)."""

    monday: str = "2026-03-23"

    def times(self) -> pd.DatetimeIndex:
        n = len(self.rows) + len(self.skip)
        per_week, weeks = (110, h1_weeks) if self.timeframe == "H1" else (30, h4_weeks)
        return weeks(n // per_week + 1, monday=self.monday)[:n].delete(list(self.skip))


@pytest.mark.parametrize("monday", ["2026-03-02", "2026-03-23", "2026-10-19", "2026-10-26"])
def test_dst_weekend_changes_wall_clock_gap_but_not_the_line(monday):
    base = padded(up_case(), 100)  # weekend (with a DST switch) between bars 109 and 110
    case = DstCase(rows=base.rows, specs=base.specs, monday=monday)
    r = run(case)
    times = case.times()
    assert times.tz is not None and str(times.tz) == "UTC"
    assert pd.Timedelta(hours=49) <= times[110] - times[109] <= pd.Timedelta(hours=53)
    assert [(x.slope_per_bar, x.value_at(111), x.break_bar_index) for x in r.tl.lines] == [
        (x.slope_per_bar, x.value_at(111), x.break_bar_index) for x in run(base).tl.lines
    ]


@pytest.mark.parametrize("monday", ["2026-03-23", "2026-10-19"])
def test_dst_h4_context_uses_only_closed_h4_bars(monday):
    base = padded(up_case(), 40)
    h1 = run(DstCase(rows=base.rows, specs=base.specs, monday=monday))
    h4_base = up_case(timeframe="H4")
    h4_case = DstCase(rows=h4_base.rows, specs=h4_base.specs, timeframe="H4", monday=monday)
    h4 = h4_case.run()
    h4_closes = h4_case.times() + pd.Timedelta(hours=4)
    checked = 0
    for i in range(len(base.rows)):
        t = h1.case.close_time(i)
        ctx = timeframe_context(h1.tl, h4, t)
        if t > h4.observed_until:
            assert ctx.alignment(Side.BUY) is Alignment.UNAVAILABLE
            continue
        if ctx.h4_as_of is None:  # no H4 bar closed yet at t
            assert t < h4_closes[0]
            continue
        # the H4 state is the one of the latest H4 bar closed at t: never a later bar
        latest = h4_closes[h4_closes <= t][-1]
        assert ctx.h4_as_of == latest <= t
        later = h4_closes[h4_closes > t]
        assert len(later) == 0 or later[0] > t
        assert ctx.h4_trend is h4.structure_at(latest).trend_state
        checked += 1
    assert checked > 20


# -- inputs the Market Data contract refuses never reach the engine ---------------------------


def test_duplicate_or_unsorted_bars_cannot_form_a_series():
    series = up_case().series()
    frame = series.frame
    for bad in (pd.concat([frame.iloc[:5], frame.iloc[4:5], frame.iloc[5:]]), frame.iloc[::-1]):
        with pytest.raises(ValueError, match="strictly increasing"):
            CandleSeries(series.symbol, series.timeframe, bad, series.as_of, series.quality)


def test_filter_never_passes_without_a_usable_line_in_transition_or_undetermined():
    for case in (transition_case(), transition_case().mirrored(), up_case(), up_case().mirrored()):
        r = run(case)
        for t in r.series.frame.index + case.tf.duration:
            state = r.tl.state_at(t)
            for side in Side:
                f = trend_filter(state, side, case.tick)
                if state.dow_trend in (TrendState.TRANSITION, TrendState.UNDETERMINED):
                    assert not f.passed
                if f.passed:
                    assert f.line is not None and f.line.is_active and f.position.on_correct_side


# -- pipeline (formula series through Market Data / Swing / Dow) ------------------------------


@pytest.mark.parametrize(("tf", "warmup"), [("H1", 100), ("H4", 60)])
def test_pipeline_prefix_runs_equal_full_run_and_never_two_active_lines(tf, warmup):
    from gold_forecast.market_data.timeframes import truncate_series
    from gold_forecast.strategy.dow import analyze_dow
    from gold_forecast.strategy.trendline import analyze_trendlines
    from swing_fixtures import run as swing_run
    from test_dow_pipeline import _settings, pipeline

    series, settings, manifest, swing, dow = pipeline(tf, warmup)
    full = analyze_trendlines(series, swing, dow, settings=SETTINGS)
    closes = series.frame.index + series.timeframe.duration
    for k in (200, 400):
        cut = truncate_series(series, closes[k - 1])
        sw = swing_run(cut, settings, manifest)
        d = analyze_dow(cut, sw, settings=_settings(), swing_settings=settings)
        part = analyze_trendlines(cut, sw, d, settings=SETTINGS)
        assert part.state == full.state_at(closes[k - 1]), f"prefix {k}"
    for t in closes:
        state = full.state_at(t)
        assert state.active_bull is None or state.active_bear is None
