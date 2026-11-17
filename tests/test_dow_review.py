"""Prompt #08 review: regressions for defects found in the audit, and the review scenarios.

R-tests reproduce a defect (they failed before the fix). Scenario tests assert the Dow
state at **every** bar of a hand case (expected timelines worked out by hand from the
bars and pivots in ``dow_fixtures``), so no transition can appear one bar early or late.
"""

from __future__ import annotations

import dataclasses
import json

import pandas as pd
import pytest

from dow_fixtures import UPDATED, Case, rows_from_closes, up_case
from gold_forecast.strategy.dow import (
    DowEngine,
    DowSnapshot,
    DowSnapshotError,
    DowStatus,
    FsmState,
    ProtectedStatus,
    StructureEventKind,
    StructureLabel,
    TrendState,
    analyze_dow,
)

K = StructureEventKind
L = StructureLabel
UP, DOWN, TRANS, UND = (
    TrendState.UP,
    TrendState.DOWN,
    TrendState.TRANSITION,
    TrendState.UNDETERMINED,
)


def timeline(case: Case, result=None) -> list[TrendState]:  # noqa: ANN001
    """Trend state at the close of every bar of ``case``."""
    result = result or case.run()
    return [result.structure_at(case.close_time(i)).trend_state for i in range(len(case.rows))]


# -- R. defects found in the audit (each test failed before its fix) ----------------------


def test_r1_pivot_confirmed_beyond_the_processed_bars_is_a_contract_violation() -> None:
    # A Swing result that claims the same bars but carries a pivot confirmed after its last
    # bar is corrupted. Before the fix it was dropped silently by ``confirmed(as_of)``.
    case = up_case()
    series = case.series()
    swing = case.swing(series)
    last = swing.structural.pivots[-1]
    future = dataclasses.replace(
        last,
        swing_id="swg_future",
        kind=last.kind.opposite,
        sequence=last.sequence + 1,
        pivot_bar_index=13,
        pivot_time=series.frame.index[13],
        price=series.frame["low"].iloc[13],
        confirmation_bar_index=15,
        confirmation_bar_time=series.frame.index[14] + pd.Timedelta(hours=1),
        confirmed_time=series.frame.index[14] + pd.Timedelta(hours=2),
    )
    bad = dataclasses.replace(
        swing,
        structural=dataclasses.replace(swing.structural, pivots=(*swing.structural.pivots, future)),
    )
    result = analyze_dow(series, bad, settings=UPDATED, swing_settings=case.swing_settings)
    assert result.is_blocked and result.reasons == ("swing_contract_violation",)
    assert any("outside the processed window" in n for n in result.notes)


def _resume(case: Case, snapshot: DowSnapshot):  # noqa: ANN202
    series = case.series()
    dow = DowEngine(settings=UPDATED, swing_settings=case.swing_settings, snapshot=snapshot)
    return dow, dow.update(series, case.swing(series))


def test_r2_snapshot_whose_state_contradicts_its_events_blocks_instead_of_crashing() -> None:
    # Same identity and chain, but the stored FSM state says UNDETERMINED while the stored
    # events say UP. Before the fix: AssertionError at the end of ``update``.
    case = up_case()
    snap = case.truncated(13).run().snapshot
    tampered = dataclasses.replace(snap, state=FsmState())
    dow, result = _resume(case, tampered)
    assert result.is_blocked and result.reasons == ("snapshot_inconsistent",)
    assert result.trend_state is UND and dow.snapshot == tampered


def test_r2_snapshot_missing_its_protected_records_blocks_instead_of_crashing() -> None:
    # Before the fix: ValueError from DowMachine (active protection id not found).
    case = up_case()
    snap = case.truncated(13).run().snapshot
    tampered = dataclasses.replace(snap, protected=())
    _, result = _resume(case, tampered)
    assert result.is_blocked and result.reasons == ("snapshot_inconsistent",)


def test_r3_corrupted_snapshot_json_raises_snapshot_error() -> None:
    data = up_case().run().snapshot.to_dict()
    broken_label = json.loads(json.dumps(data))
    broken_label["labeled"][2]["label"] = "HH"  # a LOW pivot labeled HH
    missing_key = json.loads(json.dumps(data))
    del missing_key["protected"][0]["price"]
    bad_status = json.loads(json.dumps(data))
    bad_status["protected"][0]["status"] = "VIOLATED"  # without violated_at
    for corrupted in (broken_label, missing_key, bad_status):
        with pytest.raises(DowSnapshotError):
            DowSnapshot.from_dict(corrupted)


# -- §3 Protected HL / LH scenarios -------------------------------------------------------

BASE_TIMELINE = [UND] * 8 + [UP] * 7  # UP from the close of bar 8 (H1 confirmation)


def phl_prices(case: Case, result) -> list[float | None]:  # noqa: ANN001
    out = []
    for i in range(len(case.rows)):
        active = result.structure_at(case.close_time(i)).active_protection
        out.append(active.price if active else None)
    return out


def test_scenario_01_uptrend_continuation_hl1_hh1_hl2_hh2() -> None:
    case = up_case()
    result = case.run()
    assert timeline(case, result) == BASE_TIMELINE
    # Protected HL: L1 (97) from bar 8, L2 (99) only from H2's confirmation on bar 12.
    assert phl_prices(case, result) == [None] * 8 + [97.0] * 4 + [99.0] * 3
    # At the close of bar 11 (H2's own bar) H2 does not exist yet for the engine.
    at11 = result.structure_at(case.close_time(11))
    assert at11.labeled_swings[-1].label is L.HL and len(at11.labeled_swings) == 5
    # The past is not rewritten by H2: every earlier view equals a run on the cut data.
    for bar in range(12):
        assert case.truncated(bar + 1).run().structure == result.structure_at(case.close_time(bar))


def test_scenario_02_wick_below_protected_hl_close_above() -> None:
    case = up_case([100], lows={15: 98.5})
    result = case.run()
    assert timeline(case, result) == BASE_TIMELINE + [UP]
    assert [e.kind for e in result.events if e.bar_index == 15] == [K.WICK_PIERCE_PROTECTED]
    assert all(e.kind is not K.TREND_CONFIRMED_DOWN for e in result.events)


def test_scenario_03_close_below_protected_hl_is_transition_never_down() -> None:
    # Break on bar 15; then an LL (96.5) preceded by the HH: still no DOWN (needs LH->LL).
    case = up_case([98.99, 97, 101], lows={16: 96.5}, extra_specs=[("L", 16, 17)])
    result = case.run()
    assert timeline(case, result) == BASE_TIMELINE + [TRANS] * 3
    assert result.labeled_swings[-1].label is L.LL


def test_scenario_04_protected_lh_mirror_lh1_ll1_lh2_ll2() -> None:
    case = up_case().mirrored()
    result = case.run()
    assert timeline(case, result) == [UND] * 8 + [DOWN] * 7
    assert phl_prices(case, result) == [None] * 8 + [103.0] * 4 + [101.0] * 3
    wick = up_case([100], lows={15: 98.5}).mirrored()
    assert timeline(wick) == [UND] * 8 + [DOWN] * 8
    broken = up_case([98.99]).mirrored()
    assert timeline(broken) == [UND] * 8 + [DOWN] * 7 + [TRANS]


def test_scenario_05_minor_breaks_in_both_directions_do_not_reverse() -> None:
    minor = [("H", 11, 12), ("L", 13, 14)]
    up = up_case([100.5], minor_specs=minor)  # closes below the minor low 102.9
    assert timeline(up) == BASE_TIMELINE + [UP]
    down = up_case([100.5], minor_specs=minor).mirrored()  # closes above the minor high
    assert timeline(down) == [UND] * 8 + [DOWN] * 8


@pytest.mark.parametrize(
    ("tick", "close", "expected"),
    [
        (0.01, 99.0, UP),  # exactly at the level
        (0.01, 98.99, TRANS),  # one tick below
        (0.25, 99.0, UP),
        (0.25, 98.75, TRANS),  # one 0.25 tick below
        (0.25, 98.9, TRANS),  # off-grid price strictly below: no invented tolerance
        (0.1, 99.0 + 1e-12, UP),  # float noise of an equal close
        (0.1, 98.9, TRANS),
    ],
)
def test_scenario_06_equality_and_tick_sizes(tick, close, expected) -> None:  # noqa: ANN001
    case = up_case([close], tick=tick, symbol="XAGUSD")  # any symbol (GEN-02)
    result = case.run()
    assert result.trend_state is expected
    assert result.symbol == "XAGUSD"
    mirror = up_case([close], tick=tick).mirrored()  # protected LH 101 vs close 200 - c
    assert mirror.run().trend_state is (DOWN if expected is UP else TRANS)


@pytest.mark.parametrize(("tick", "label", "state"), [(0.01, L.HH, UP), (0.25, L.EH, UND)])
def test_scenario_06_equal_high_tolerance_depends_on_the_symbol_tick(tick, label, state) -> None:  # noqa: ANN001
    # H1 = 105.5 vs H0 = 105: epsilon = max(2*tick, 0.02*ATR 1.0) = 0.02 (tick 0.01) -> HH,
    # but 0.5 with tick 0.25 -> EH (inclusive bound), so no UP.
    case = Case(
        rows_from_closes(
            [100, 96, 100, 104, 101, 98, 103, 105, 102, 101],
            {3: 105.0, 7: 105.5},
            {1: 95.0, 5: 97.0},
        ),
        [("L", 1, 2), ("H", 3, 4), ("L", 5, 6), ("H", 7, 8)],
        tick=tick,
    )
    result = case.run()
    assert result.labeled_swings[-1].label is label and result.trend_state is state


def test_scenario_06_absolutely_equal_lows_are_el() -> None:
    case = Case(
        rows_from_closes(
            [100, 104, 100, 96, 99, 102, 97, 95.5, 98, 99],
            {1: 105.0, 5: 103.0},
            {3: 95.0, 7: 95.0},
        ),
        [("H", 1, 2), ("L", 3, 4), ("H", 5, 6), ("L", 7, 8)],
    )
    result = case.run()
    assert result.labeled_swings[-1].label is L.EL and result.labeled_swings[-1].difference == 0
    assert result.trend_state is UND


# L3 100.5 (HL, conf 16), H3 115 (HH, conf 18), L4 105.5 (HL, conf 20 - newest low).
SEVEN = {
    "extra_closes": [102, 107, 114, 110, 106, 108],
    "lows": {15: 100.5, 19: 105.5},
    "highs": {17: 115.0},
    "extra_specs": [("L", 15, 16), ("H", 17, 18), ("L", 19, 20)],
}


def test_scenario_07_successive_updates_each_with_evidence_never_the_newest_low() -> None:
    case = up_case(**SEVEN)
    result = case.run()
    assert phl_prices(case, result) == [None] * 8 + [97.0] * 4 + [99.0] * 6 + [100.5] * 3
    sets = [e for e in result.events if e.kind is K.PROTECTED_HL_SET]
    by_id = {s.swing_id: s for s in result.labeled_swings}
    assert [e.bar_index for e in sets] == [8, 12, 18]
    for event in sets:
        hl, hh = (by_id[i] for i in event.evidence_swing_ids)
        assert (hl.label, hh.label) == (L.HL, L.HH)
        assert hl.sequence + 1 == hh.sequence  # directly preceding
        assert hh.labeled_at == event.event_time  # designated at the HH confirmation
    records = {p.price: p for p in result.protected_swings}
    assert records[97.0].superseded_by == records[99.0].protected_id
    assert records[99.0].superseded_by == records[100.5].protected_id
    assert records[100.5].status is ProtectedStatus.ACTIVE  # L4 (105.5) never promoted
    assert 105.5 not in records


# -- §4 hard FSM cases (full timelines) -----------------------------------------------------

PRE_BREAK_LH = {
    "extra_closes": [101.5, 105, 108, 104, 100, 98.5, 96, 99, 102, 99, 95, 93, 96],
    "lows": {15: 100.5, 21: 95.5, 26: 92.5},
    "highs": {17: 108.5, 23: 102.5},
    "extra_specs": [("L", 15, 16), ("H", 17, 18), ("L", 21, 22), ("H", 23, 24), ("L", 26, 27)],
}


def test_hard_1_2_small_lh_in_up_and_small_hl_in_down_do_not_reverse() -> None:
    expected = [UND] * 8 + [UP] * 12 + [TRANS] * 7 + [DOWN]
    assert timeline(up_case(**PRE_BREAK_LH)) == expected  # LH confirmed on bar 18: still UP
    mirrored = [{UP: DOWN, DOWN: UP}.get(s, s) for s in expected]
    assert timeline(up_case(**PRE_BREAK_LH).mirrored()) == mirrored


def test_hard_4_break_and_confirmation_on_the_same_bar() -> None:
    closes = [r[3] for r in up_case().rows]
    closes[12] = 98.5  # H2 confirmed on a bar closing below the new protected HL (99)
    case = up_case(closes=closes)
    assert timeline(case) == [UND] * 8 + [UP] * 4 + [TRANS] * 3


def test_hard_5_price_crossing_the_old_level_many_times_logs_one_break() -> None:
    case = up_case([98.99, 100, 98, 100.5, 97.5, 101])
    result = case.run()
    assert timeline(case, result) == BASE_TIMELINE + [TRANS] * 6
    assert sum(e.kind.changes_state for e in result.events) == 2  # confirm UP + one break
    wicks = up_case([100, 101, 100.2], lows={15: 98.5, 16: 98.7, 17: 98.8})
    result = wicks.run()
    assert timeline(wicks, result) == BASE_TIMELINE + [UP] * 3
    assert [e.bar_index for e in result.events if e.kind is K.WICK_PIERCE_PROTECTED] == [15, 16, 17]


# After the break (bar 15): LL 96.5, HH 112 (after an LL), LL 95.0 (after an HH), HH 113.5
# (after an LL) -> no valid pair; then HL 103.5 and HH 116 -> UP on bar 28.
LONG_TRANSITION = {
    "extra_closes": [98.99, 97, 101, 109, 106, 99, 96, 104, 112, 108, 104, 109, 115, 111],
    "lows": {16: 96.5, 21: 95.0, 25: 103.5},
    "highs": {18: 112.0, 23: 113.5, 27: 116.0},
    "extra_specs": [
        ("L", 16, 17),
        ("H", 18, 19),
        ("L", 21, 22),
        ("H", 23, 24),
        ("L", 25, 26),
        ("H", 27, 28),
    ],
}


def test_hard_6_8_long_transition_then_new_trend_after_many_swings() -> None:
    case = up_case(**LONG_TRANSITION)
    result = case.run()
    assert [s.label for s in result.labeled_swings[6:]] == [L.LL, L.HH, L.LL, L.HH, L.HL, L.HH]
    assert timeline(case, result) == BASE_TIMELINE + [TRANS] * 13 + [UP]
    deferred = [e.bar_index for e in result.events if e.kind is K.PROMOTION_DEFERRED]
    assert deferred == [17, 19, 22, 24]
    assert result.protected_hl.price == 103.5


def test_hard_7_recovery_after_transition_needs_the_pair() -> None:
    from test_dow_fsm import T_TO_UP

    case = up_case(**T_TO_UP)
    assert timeline(case) == BASE_TIMELINE + [TRANS] * 8 + [UP]


def test_hard_9_missing_bar_mid_chain_changes_times_not_decisions() -> None:
    from test_dow_fsm import T_TO_UP

    plain, gap = up_case(**T_TO_UP), up_case(**T_TO_UP, skip=(20,))
    a, b = plain.run(), gap.run()
    assert [(e.kind, e.bar_index) for e in a.events] == [(e.kind, e.bar_index) for e in b.events]
    assert timeline(gap, b) == timeline(plain, a)
    assert b.events[-1].event_time == a.events[-1].event_time + pd.Timedelta(hours=1)


def test_hard_10_engine_started_mid_trend_assumes_nothing() -> None:
    # Same bars as scenario 07 but the data starts at bar 9 (L2): the earlier uptrend is
    # unknown, so L2/H2 are FIRST and UP needs L3 (HL) -> H3 (HH), confirmed on bar 18-9=9.
    full = up_case(**SEVEN)
    shift = 9
    case = Case(
        rows=full.rows[shift:],
        specs=[(k, p - shift, c - shift) for k, p, c in full.specs if p >= shift],
    )
    result = case.run()
    assert [s.label for s in result.labeled_swings] == [L.FIRST, L.FIRST, L.HL, L.HH, L.HL]
    assert timeline(case, result) == [UND] * 9 + [UP] * 3


# -- §7 multi-timeframe combinations -------------------------------------------------------


@pytest.mark.parametrize(
    ("h4", "h1", "expected"),
    [
        (up_case(timeframe="H4"), up_case(), (UP, UP)),
        (up_case(timeframe="H4").mirrored(), up_case().mirrored(), (DOWN, DOWN)),
    ],
)
def test_mtf_aligned_combinations(h4, h1, expected) -> None:  # noqa: ANN001
    assert (h4.run().trend_state, h1.run().trend_state) == expected


def test_mtf_one_timeframe_without_data_does_not_affect_the_other() -> None:
    from gold_forecast.strategy.swing import detect_swings
    from swing_fixtures import GAP_POLICY, make_spec

    h4 = up_case(timeframe="H4")
    h4_series = h4.series()
    blocked = detect_swings(
        h4_series,
        manifest=None,
        settings=h4.swing_settings,
        spec=make_spec(),
        gap_policy=GAP_POLICY,
        mode="LIVE",
    )
    h4_result = analyze_dow(h4_series, blocked, settings=UPDATED, swing_settings=h4.swing_settings)
    h1_result = up_case().run()
    assert h4_result.is_blocked and h4_result.trend_state is UND
    assert h1_result.status is DowStatus.READY and h1_result.trend_state is UP


# -- §6 prefix invariance -------------------------------------------------------------------


@pytest.mark.parametrize("bars", [100, 200, 300])
def test_prefix_invariance_state_timeline(bars: int) -> None:
    from test_dow_temporal import BATCH, TIMES, close_of, cut, dow_on

    short = dow_on(cut(bars - 1))
    for i in range(0, bars, 3):
        t = close_of(i)
        assert short.structure_at(t) == BATCH.structure_at(t)
    assert short.events == tuple(e for e in BATCH.events if e.event_time <= close_of(bars - 1))
    assert len(TIMES) > bars


def test_dow_19_state_machine_never_reads_the_secondary_reaction() -> None:
    # The FSM module imports nothing from ``reaction`` and no Fibonacci/retracement name.
    import ast
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "src/gold_forecast/strategy/dow/fsm.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "gold_forecast.strategy.dow.reaction" not in modules
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not names & {"evaluate_reaction", "classify_reaction", "retracement", "ReactionBand"}


@pytest.mark.parametrize(
    ("field", "fragment"),
    [
        ("pivot_time", "pivot bar time"),
        ("confirmation_bar_time", "confirmation bar time"),
    ],
)
def test_pivot_times_not_matching_the_series_block(field, fragment) -> None:  # noqa: ANN001
    # Guards the vectorised time checks of the swing contract (Prompt #08 performance fix).
    case = up_case()
    series = case.series()
    swing = case.swing(series)
    pivots = list(swing.structural.pivots)
    p = pivots[3]
    shifted = getattr(p, field) + pd.Timedelta(minutes=30)
    changes = {field: shifted}
    if field == "confirmation_bar_time":
        changes["confirmed_time"] = shifted + pd.Timedelta(hours=1)
    pivots[3] = dataclasses.replace(p, **changes)
    bad = dataclasses.replace(
        swing, structural=dataclasses.replace(swing.structural, pivots=tuple(pivots))
    )
    result = analyze_dow(series, bad, settings=UPDATED, swing_settings=case.swing_settings)
    assert result.reasons == ("swing_contract_violation",)
    assert any(fragment in n for n in result.notes)
