"""Trendline Engine time safety, replay and restart (Prompt #09 §11 E, D-restart).

No look-ahead (ENG-31): a run on data cut at ``T`` equals the full run viewed at ``T``.
No repaint (TREND-006, TL-06): a line available at ``T`` never changes its anchors, version
or id later. Real bar-index axis across weekends and missing bars (TREND-003). Restart from a
snapshot = batch; a changed past blocks (ENG-32). H1/H4 context uses closed H4 bars only.
"""

from __future__ import annotations

import dataclasses
import json

import pandas as pd
import pytest

from dow_fixtures import up_case
from gold_forecast.strategy.dow import TrendState
from gold_forecast.strategy.swing import SwingStatus
from gold_forecast.strategy.trendline import (
    Alignment,
    Side,
    TrendlineEngine,
    TrendlineSnapshot,
    TrendlineSnapshotError,
    TrendlineStatus,
    TrendlineStatusCode,
    analyze_trendlines,
    load_trendline_snapshot,
    save_trendline_snapshot,
    timeframe_context,
    trend_filter,
)
from trendline_fixtures import SETTINGS, padded, run, supersede_case, transition_case

CASES = {
    "up": up_case,
    "down": lambda: up_case().mirrored(),
    "transition": transition_case,
    "transition_mirror": lambda: transition_case().mirrored(),
    "supersede": supersede_case,
}


# -- no look-ahead / no repaint ----------------------------------------------------------


@pytest.mark.parametrize("name", list(CASES))
def test_eng_31_truncated_run_equals_full_run_viewed_at_t(name):
    case = CASES[name]()
    full = run(case).tl
    for k in range(1, len(case.rows) + 1):
        cut = run(case.truncated(k)).tl
        t = case.close_time(k - 1)
        assert cut.state == full.state_at(t), f"bar {k - 1}"


@pytest.mark.parametrize("name", list(CASES))
def test_trend_006_lines_never_repaint(name):
    case = CASES[name]()
    full = run(case).tl
    for k in range(1, len(case.rows) + 1):
        t = case.close_time(k - 1)
        for line in run(case.truncated(k)).tl.lines:
            later = full.line(line.trendline_id)
            assert later.anchors == line.anchors and later.version == line.version
            assert later.available_at == line.available_at <= t
            assert later.at(t) == line


def test_trend_006_line_does_not_exist_before_available_at():
    case = up_case()
    full = run(case).tl
    v2 = full.lines[1]
    assert v2.at(case.close_time(10)) is None
    assert v2.trendline_id not in {x.trendline_id for x in full.state_at(case.close_time(10)).lines}
    assert full.state_at(case.close_time(11)).active_bull == v2.at(case.close_time(11))


def test_trend_006_no_retroactive_filter_pass():
    """TREND-005 at T uses only what was known at T: no pass before the line existed."""
    case = up_case()
    full = run(case).tl
    passes = [
        k
        for k in range(len(case.rows))
        if trend_filter(full.state_at(case.close_time(k)), Side.BUY, 0.01).passed
    ]
    assert passes == [11, 12, 13]  # v2 available on bar 11, broken by the close of bar 14


def test_state_in_the_future_or_naive_is_refused():
    case = up_case()
    tl = run(case.truncated(12)).tl
    with pytest.raises(ValueError, match="look-ahead"):
        tl.state_at(case.close_time(12))
    with pytest.raises(ValueError):
        tl.state_at(pd.Timestamp("2026-01-12 10:00"))  # naive timestamp (ENG-20)


def test_every_published_time_is_utc():
    r = run(transition_case()).tl
    for line in r.lines:
        for t in (
            line.available_at,
            line.break_prerequisite_time,
            line.anchors.anchors_confirmed_at,
        ):
            assert str(t.tz) == "UTC"
    assert all(str(e.event_time.tz) == "UTC" for e in r.events)


def test_pivot_used_only_from_confirmed_at():
    case = up_case()
    full = run(case)
    for line in full.tl.lines:
        for sid in (line.anchor_1_id, line.pivot_mid_id, line.anchor_2_id):
            swing = next(s for s in full.dow.labeled_swings if s.swing_id == sid)
            assert swing.labeled_at <= line.anchors.anchors_confirmed_at <= line.available_at
    for cand in full.tl.candidates:
        assert cand.opened_at == cand.anchors.anchors_confirmed_at


# -- TREND-003: real bar axis across weekends and missing bars -----------------------------


def test_trend_003_weekend_between_anchors_does_not_change_slope():
    case = padded(up_case(), 100)  # L1 bar 105, L2 bar 109 (last bar of week 1), break 111
    r = run(case)
    v2 = r.tl.lines[1]
    times = case.times()
    assert times[110] - times[109] > pd.Timedelta(hours=40)  # the weekend
    assert (v2.anchor_1_bar_index, v2.anchor_2_bar_index, v2.break_bar_index) == (105, 109, 111)
    assert v2.slope_per_bar == 0.5
    assert v2.value_at(111) == 100.0  # 6 real bars after L1, not ~55 wall-clock hours
    assert r.tl.bar_index_at(times[111] + pd.Timedelta(minutes=30)) == 111
    assert r.tl.bar_index_at(times[109] + pd.Timedelta(hours=20)) is None  # weekend: no bar


def test_trend_003_missing_bar_adds_no_index():
    plain, holed = run(up_case()), run(up_case(skip=(10,)))
    assert [(x.slope_per_bar, x.value_at(14)) for x in plain.tl.lines] == [
        (x.slope_per_bar, x.value_at(14)) for x in holed.tl.lines
    ]
    times = holed.case.times()
    missing = up_case().times()[10]  # the grid slot without a bar
    assert missing not in times
    assert holed.tl.bar_index_at(missing + pd.Timedelta(minutes=1)) is None


def test_next_bar_index_is_the_forming_bar():
    tl = run(up_case()).tl
    assert tl.next_bar_index == 15
    assert tl.lines[1].value_at(tl.next_bar_index) == 102.0
    with pytest.raises(ValueError):
        tl.bar_index_at(up_case().close_time(14))


# -- input checks: late / mismatched data (fail closed) ------------------------------------


def test_dow_from_a_longer_series_blocks():
    case = up_case()
    short = case.truncated(12)
    series = short.series()
    tl = analyze_trendlines(series, short.swing(series), case.run(), settings=SETTINGS)
    assert tl.is_blocked and tl.reasons == ("dow_series_mismatch",)


def test_swing_behind_the_series_blocks():
    case = up_case()
    series = case.series()
    short = case.truncated(12)
    tl = analyze_trendlines(series, short.swing(), case.run(), settings=SETTINGS)
    assert tl.is_blocked and tl.reasons == ("swing_series_mismatch",)


def test_dow_from_other_bars_of_same_length_blocks_by_hash_chain():
    case = up_case()
    other = up_case(
        closes=[100, 96, 100, 104, 101, 98, 103, 108, 104, 100, 105, 110, 106, 103.5, 101]
    )
    series = case.series()
    tl = analyze_trendlines(series, case.swing(series), other.run(), settings=SETTINGS)
    assert tl.is_blocked and tl.reasons == ("dow_series_mismatch",)


def test_dow_from_other_pivots_blocks():
    case = up_case()
    other = up_case()
    other.specs = other.specs[:-1]
    series = case.series()
    tl = analyze_trendlines(series, case.swing(series), other.run(), settings=SETTINGS)
    assert tl.is_blocked and tl.reasons == ("dow_swing_mismatch",)


def test_identity_mismatch_blocks():
    case, other = up_case(), up_case(symbol="XAUUSDm")
    series = case.series()
    tl = analyze_trendlines(series, case.swing(series), other.run(), settings=SETTINGS)
    assert tl.is_blocked and tl.reasons == ("input_identity_mismatch",)


# -- restart / replay ----------------------------------------------------------------------


@pytest.mark.parametrize("name", list(CASES))
def test_incremental_bar_by_bar_equals_batch(name):
    case = CASES[name]()
    engine = TrendlineEngine(settings=SETTINGS)
    for k in range(1, len(case.rows) + 1):
        inc = run(case.truncated(k), engine).tl
        assert not inc.is_blocked
    batch = run(case).tl
    assert (inc.lines, inc.candidates, inc.events) == (batch.lines, batch.candidates, batch.events)
    assert inc.state == batch.state
    assert inc.snapshot == batch.snapshot


@pytest.mark.parametrize("name", list(CASES))
def test_restart_from_saved_snapshot_equals_batch(name, tmp_path):
    case = CASES[name]()
    mid = len(case.rows) // 2
    first = run(case.truncated(mid)).tl
    path = tmp_path / "tl.json"
    save_trendline_snapshot(first.snapshot, path)
    loaded = load_trendline_snapshot(path)
    assert loaded == first.snapshot
    assert TrendlineSnapshot.from_dict(json.loads(json.dumps(loaded.to_dict()))) == loaded
    resumed = run(case, TrendlineEngine(settings=SETTINGS, snapshot=loaded)).tl
    batch = run(case).tl
    assert (resumed.lines, resumed.candidates, resumed.events) == (
        batch.lines,
        batch.candidates,
        batch.events,
    )


def test_same_data_twice_adds_nothing():
    case = transition_case()
    engine = TrendlineEngine(settings=SETTINGS)
    a = run(case, engine).tl
    b = run(case, engine).tl
    assert (a.lines, a.events, a.snapshot) == (b.lines, b.events, b.snapshot)


def test_changed_history_blocks_resume():
    case = up_case()
    snap = run(case.truncated(12)).tl.snapshot
    changed = up_case(
        closes=[100, 96, 100, 104, 101, 98, 103.5, 108, 104, 100, 105, 110, 106, 103, 101]
    )
    r = run(changed, TrendlineEngine(settings=SETTINGS, snapshot=snap)).tl
    assert r.is_blocked and r.reasons == ("history_changed_since_snapshot",)
    assert r.snapshot is snap  # a blocked run keeps the last valid checkpoint


def test_changed_pivot_on_unchanged_bars_blocks_resume():
    case = up_case()
    snap = run(case.truncated(12)).tl.snapshot
    moved = up_case()
    moved.specs = [("L", 9, 11) if s == ("L", 9, 10) else s for s in moved.specs]
    r = run(moved, TrendlineEngine(settings=SETTINGS, snapshot=snap)).tl
    assert r.is_blocked and r.reasons == ("dow_structure_changed_since_snapshot",)


def test_snapshot_identity_and_progress_checks():
    case = up_case()
    snap = run(case).tl.snapshot
    other_tick = run(up_case(tick=0.001), TrendlineEngine(settings=SETTINGS, snapshot=snap)).tl
    assert other_tick.reasons == ("snapshot_identity_mismatch",)
    ahead = run(case.truncated(10), TrendlineEngine(settings=SETTINGS, snapshot=snap)).tl
    assert ahead.reasons == ("snapshot_ahead_of_data",)


def test_inconsistent_snapshot_blocks_instead_of_crashing():
    case = supersede_case()
    snap = run(case).tl.snapshot
    v2 = snap.lines[1]
    assert v2.status is TrendlineStatus.SUPERSEDED
    revived = dataclasses.replace(
        v2,
        status=TrendlineStatus.ACTIVE,
        status_changed_at=None,
        status_bar_index=None,
        status_reason=None,
        superseded_by=None,
    )
    bad = dataclasses.replace(snap, lines=(snap.lines[0], revived, snap.lines[2]))
    longer = supersede_case()
    longer.rows = longer.rows + [(112.0, 112.1, 110.9, 111.0)]
    r = run(longer, TrendlineEngine(settings=SETTINGS, snapshot=bad)).tl
    assert r.is_blocked and r.reasons == ("snapshot_inconsistent",)


def test_corrupted_snapshot_file_raises_snapshot_error(tmp_path):
    path = tmp_path / "tl.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(TrendlineSnapshotError):
        load_trendline_snapshot(path)
    path.write_text(json.dumps({"schema_version": 1, "symbol": "XAUUSD"}), encoding="utf-8")
    with pytest.raises(TrendlineSnapshotError, match="Malformed"):
        load_trendline_snapshot(path)
    path.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
    with pytest.raises(TrendlineSnapshotError, match="schema_version"):
        load_trendline_snapshot(path)


def test_save_refuses_older_or_foreign_snapshot(tmp_path):
    case = up_case()
    path = tmp_path / "tl.json"
    save_trendline_snapshot(run(case).tl.snapshot, path)
    with pytest.raises(TrendlineSnapshotError, match="go back"):
        save_trendline_snapshot(run(case.truncated(10)).tl.snapshot, path)
    with pytest.raises(TrendlineSnapshotError, match="different run"):
        save_trendline_snapshot(run(up_case(symbol="XAUUSDm")).tl.snapshot, path)


# -- H1 / H4 context (closed H4 bars only, late H4 data) -----------------------------------


def _h1_h4(h4_bars: int | None = None, **h4_kwargs):  # noqa: ANN003, ANN202
    h1 = run(padded(up_case(), 40))
    h4_case = up_case(timeframe="H4", **h4_kwargs)
    if h4_bars is not None:
        h4_case = h4_case.truncated(h4_bars)
    return h1, h4_case.run()


def test_h4_context_uses_only_closed_h4_bars_and_reports_alignment():
    h1, h4 = _h1_h4()
    t = h1.case.close_time(52)  # v2 active on H1 (bar 51 + 40 pad - see padded)
    ctx = timeframe_context(h1.tl, h4, t)
    assert ctx.h4_as_of <= t < ctx.h4_as_of + pd.Timedelta(hours=4)
    assert ctx.h4_trend is h4.structure_at(t).trend_state is TrendState.UP
    assert ctx.h1.dow_trend is TrendState.UP
    assert ctx.alignment(Side.BUY) is Alignment.ALIGNED
    assert ctx.alignment(Side.SELL) is Alignment.MISALIGNED
    assert trend_filter(ctx.h1, Side.BUY, 0.01).passed


def test_h4_misaligned_when_h4_not_yet_up():
    h1, h4 = _h1_h4()
    t = h1.case.close_time(5)  # first H1 day: only a few H4 bars closed, H4 UNDETERMINED
    ctx = timeframe_context(h1.tl, h4, t)
    assert ctx.h4_trend is TrendState.UNDETERMINED and ctx.h4_status is not None
    assert ctx.alignment(Side.BUY) is Alignment.MISALIGNED


def test_late_h4_data_is_unavailable_not_guessed():
    h1, h4 = _h1_h4(h4_bars=6)
    t = h1.case.close_time(52)
    assert t > h4.observed_until
    ctx = timeframe_context(h1.tl, h4, t)
    assert ctx.h4_trend is None and ctx.h4_reasons == ("h4_data_not_observed_until_as_of",)
    assert ctx.alignment(Side.BUY) is Alignment.UNAVAILABLE


def test_blocked_or_warming_h4_is_unavailable():
    h1, h4 = _h1_h4(status=SwingStatus.BLOCKED)
    ctx = timeframe_context(h1.tl, h4, h1.case.close_time(52))
    assert (
        ctx.h4_reasons == ("h4_dow_blocked",) and ctx.alignment(Side.BUY) is Alignment.UNAVAILABLE
    )
    h1, h4 = _h1_h4(warmup=500)
    ctx = timeframe_context(h1.tl, h4, h1.case.close_time(52))
    assert ctx.h4_reasons == ("h4_WARMING_UP",) and ctx.alignment(Side.BUY) is Alignment.UNAVAILABLE


def test_context_and_filter_refuse_wrong_timeframes():
    h4_tl = run(up_case(timeframe="H4")).tl
    with pytest.raises(ValueError):
        trend_filter(h4_tl.state, Side.BUY, 0.01)
    h1, h4 = _h1_h4()
    with pytest.raises(ValueError):
        timeframe_context(h1.tl, h1.dow, h1.case.close_time(52))
    assert h4_tl.status is TrendlineStatusCode.READY  # H4 lines exist; only the filter is H1
