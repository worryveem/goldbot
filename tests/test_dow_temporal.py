"""No look-ahead, no repaint, replay, restart (DOW-20, DOW-21, SWING-012, SWING-014, ENG-31).

Real Swing Engine output on the closed-form ``formula_rows`` series (deterministic, not
market-like): 6 trading weeks of H1 bars, warm-up 100. On this series the Dow run goes
through every transition kind (checked below), so the properties are exercised on UP,
DOWN and TRANSITION periods alike. The assertions hold for any data: the structure at T
from the full run equals a run on the data cut at T, bar-by-bar replay with checkpoints
equals the batch, later data never changes earlier decisions.
"""

from __future__ import annotations

import dataclasses
import json

import pandas as pd
import pytest

from dow_fixtures import PRIOR, UPDATED, Case, rows_from_closes, up_case
from gold_forecast.market_data.timeframes import truncate_series
from gold_forecast.strategy.dow import (
    DowEngine,
    DowSnapshot,
    DowSnapshotError,
    DowStatus,
    TrendState,
    analyze_dow,
    load_dow_snapshot,
    save_dow_snapshot,
)
from gold_forecast.strategy.swing import InputMode, SwingEngine
from swing_fixtures import (
    GAP_POLICY,
    formula_rows,
    frame_from_rows,
    h1_weeks,
    make_series,
    make_spec,
    provision,
    run,
)

TIMES = h1_weeks(6)  # 660 bars
FULL = make_series(frame_from_rows(TIMES, formula_rows(len(TIMES))))
SW_SETTINGS, MANIFEST = provision(FULL, warmup=100)
SWING = run(FULL, SW_SETTINGS, MANIFEST)
BATCH = analyze_dow(FULL, SWING, settings=UPDATED, swing_settings=SW_SETTINGS)
HOUR = pd.Timedelta(hours=1)


def close_of(i: int) -> pd.Timestamp:
    return TIMES[i] + HOUR


def cut(i: int):  # noqa: ANN201
    """The series as observed at the close of bar ``i``."""
    return truncate_series(FULL, close_of(i))


def dow_on(series, settings=UPDATED):  # noqa: ANN001, ANN201
    return analyze_dow(
        series, run(series, SW_SETTINGS, MANIFEST), settings=settings, swing_settings=SW_SETTINGS
    )


def swing_engine(snapshot=None) -> SwingEngine:  # noqa: ANN001
    return SwingEngine(
        manifest=MANIFEST,
        settings=SW_SETTINGS,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode=InputMode.HISTORICAL,
        snapshot=snapshot,
    )


def test_fixture_exercises_every_transition_kind() -> None:
    pairs = {(e.state_before, e.state_after) for e in BATCH.state_history()}
    ts = TrendState
    assert {
        (ts.UNDETERMINED, ts.UP),
        (ts.UP, ts.TRANSITION),
        (ts.TRANSITION, ts.UP),
        (ts.TRANSITION, ts.DOWN),
        (ts.DOWN, ts.TRANSITION),
    } <= pairs
    assert BATCH.status is DowStatus.READY


@pytest.mark.parametrize("i", list(range(20, len(TIMES), 9)))
def test_eng_31_structure_at_t_equals_a_run_on_data_cut_at_t(i: int) -> None:
    assert dow_on(cut(i)).structure == BATCH.structure_at(close_of(i))


@pytest.mark.parametrize("i", [130, 180, 245, 300, 470, 480, 526, 533, 590])
def test_eng_31_cut_equivalence_also_holds_for_prior_protection_order(i: int) -> None:
    full = analyze_dow(FULL, SWING, settings=PRIOR, swing_settings=SW_SETTINGS)
    assert dow_on(cut(i), PRIOR).structure == full.structure_at(close_of(i))


def test_swing_014_bar_by_bar_replay_with_checkpoints_equals_batch() -> None:
    swing, dow = swing_engine(), DowEngine(settings=UPDATED, swing_settings=SW_SETTINGS)
    for i in range(len(TIMES)):
        series = cut(i)
        result = dow.update(series, swing.update(series))
        if i % 23 == 0 or i == len(TIMES) - 1:
            assert result.structure == BATCH.structure_at(close_of(i))
    assert result.events == BATCH.events
    assert result.labeled_swings == BATCH.labeled_swings
    assert result.protected_swings == BATCH.protected_swings
    assert result.snapshot == BATCH.snapshot


def test_restart_from_json_checkpoints_equals_batch(tmp_path) -> None:  # noqa: ANN001
    path = tmp_path / "dow_h1.json"
    swing_snap = None
    for stop in (150, 333, 500, len(TIMES) - 1):  # process run in chunks, "rebooting" each time
        series = cut(stop)
        swing = swing_engine(swing_snap)
        swing_result = swing.update(series)
        dow = DowEngine(
            settings=UPDATED, swing_settings=SW_SETTINGS, snapshot=load_dow_snapshot(path)
        )
        result = dow.update(series, swing_result)
        assert not result.is_blocked
        save_dow_snapshot(result.snapshot, path)
        swing_snap = swing_result.snapshot
    assert result.events == BATCH.events
    assert result.structure == BATCH.structure
    assert load_dow_snapshot(path) == BATCH.snapshot


def test_update_is_idempotent_and_deterministic() -> None:
    dow = DowEngine(settings=UPDATED, swing_settings=SW_SETTINGS)
    first = dow.update(FULL, SWING)
    again = dow.update(FULL, SWING)
    assert again.events == first.events and again.snapshot == first.snapshot
    other = analyze_dow(FULL, SWING, settings=UPDATED, swing_settings=SW_SETTINGS)
    assert [e.event_id for e in other.events] == [e.event_id for e in BATCH.events]
    assert len({e.event_id for e in BATCH.events}) == len(BATCH.events)


def test_snapshot_json_round_trip_is_exact() -> None:
    snap = BATCH.snapshot
    text = json.dumps(snap.to_dict())
    assert DowSnapshot.from_dict(json.loads(text)) == snap


def test_save_refuses_other_run_or_going_back(tmp_path) -> None:  # noqa: ANN001
    path = tmp_path / "dow.json"
    save_dow_snapshot(BATCH.snapshot, path)
    earlier = dow_on(cut(300)).snapshot
    with pytest.raises(DowSnapshotError, match="refusing to go back"):
        save_dow_snapshot(earlier, path)
    other = dataclasses.replace(BATCH.snapshot, params_hash="other")
    with pytest.raises(DowSnapshotError, match="different run"):
        save_dow_snapshot(other, path)
    with pytest.raises(DowSnapshotError, match="schema_version"):
        DowSnapshot.from_dict({**BATCH.snapshot.to_dict(), "schema_version": 99})


def test_swing_012_no_pivot_is_used_before_its_confirmation() -> None:
    for swing in BATCH.labeled_swings:
        assert swing.pivot_time < swing.labeled_at  # pivot_time is not when it is known
        before = BATCH.structure_at(swing.labeled_at - HOUR)
        assert swing.swing_id not in {s.swing_id for s in before.labeled_swings}
        assert swing.swing_id in {
            s.swing_id for s in BATCH.structure_at(swing.labeled_at).labeled_swings
        }
    labeled_at = {s.swing_id: s.labeled_at for s in BATCH.labeled_swings}
    for event in BATCH.events:
        for sid in event.evidence_swing_ids:
            assert labeled_at[sid] <= event.event_time
    for record in BATCH.protected_swings:
        assert record.designated_at == labeled_at[record.led_to_swing_id]


def test_dow_21_events_are_in_availability_order() -> None:
    keys = [(e.bar_index, e.ordinal) for e in BATCH.events]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    times = [e.event_time for e in BATCH.events]
    assert times == sorted(times)


def test_more_data_never_changes_earlier_decisions() -> None:
    i = 400
    short = dow_on(cut(i))
    t = close_of(i)
    assert short.events == tuple(e for e in BATCH.events if e.event_time <= t)
    assert short.labeled_swings == tuple(s for s in BATCH.labeled_swings if s.labeled_at <= t)
    assert tuple(p.at(t) for p in short.protected_swings) == tuple(
        p.at(t) for p in BATCH.protected_swings if p.designated_at <= t
    )


def test_structure_at_refuses_the_unobserved_future() -> None:
    short = dow_on(cut(300))
    with pytest.raises(ValueError, match="no look-ahead"):
        short.structure_at(close_of(301))


def test_warm_up_status_then_ready() -> None:
    assert BATCH.structure_at(close_of(50)).status is DowStatus.WARMING_UP
    assert not BATCH.structure_at(close_of(50)).direction_available
    assert BATCH.structure_at(close_of(99)).status is DowStatus.READY
    early = BATCH.labeled_swings[0]
    assert early.in_warmup  # structure formed in the warm-up is kept (SWING-022)


def test_changed_history_blocks_the_resume() -> None:
    first = dow_on(cut(300))
    frame = FULL.frame.copy()
    frame.iloc[120, frame.columns.get_loc("close")] += 0.5  # a past bar changed
    frame.iloc[120, frame.columns.get_loc("high")] += 0.5
    changed = make_series(frame)
    swing = run(changed, SW_SETTINGS, MANIFEST)
    dow = DowEngine(settings=UPDATED, swing_settings=SW_SETTINGS, snapshot=first.snapshot)
    result = dow.update(changed, swing)
    assert result.is_blocked and result.reasons == ("history_changed_since_snapshot",)
    assert result.trend_state is TrendState.UNDETERMINED and result.structure.events == ()
    assert dow.snapshot == first.snapshot  # checkpoint untouched


def test_changed_pivots_on_unchanged_bars_block_the_resume() -> None:
    case = up_case()
    first = case.truncated(13).run()
    other = Case(case.rows, case.specs[:4] + [("L", 9, 11), ("H", 11, 12)])  # L2 moved
    series = other.series()
    dow = DowEngine(settings=UPDATED, swing_settings=case.swing_settings, snapshot=first.snapshot)
    result = dow.update(series, other.swing(series))
    assert result.reasons == ("swing_pivots_changed_since_snapshot",)


def test_pivot_confirmation_delay_on_a_hand_case() -> None:
    # H1 (109) is the high of bar 7 but only confirmed on bar 10: UP exists from bar 10's
    # close, never at bars 7-9 even though the HH bar is in the data.
    case = Case(
        rows_from_closes(
            [100, 96, 100, 104, 101, 98, 103, 108, 107, 106, 104, 104],
            {3: 105.0, 7: 109.0},
            {1: 95.0, 5: 97.0},
        ),
        [("L", 1, 2), ("H", 3, 4), ("L", 5, 6), ("H", 7, 10)],
    )
    result = case.run()
    for bar in (7, 8, 9):
        assert result.structure_at(case.close_time(bar)).trend_state is TrendState.UNDETERMINED
        assert case.truncated(bar + 1).run().trend_state is TrendState.UNDETERMINED
    assert result.structure_at(case.close_time(10)).trend_state is TrendState.UP
