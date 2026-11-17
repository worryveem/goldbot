"""Dow FSM and protected levels on hand cases (DOW-02...05, DOW-12...17, DOW-21, DOW-22).

Every scenario extends the base UP case of ``dow_fixtures`` (see the table there):
UP is confirmed on bar 8 with protected HL = L1 (97); on bar 12 the new HH promotes
L2 (99). Expected labels, levels and states below are worked out by hand from the bars.
DOWN cases are the exact price mirror (``p -> 200 - p``): protected LH 101 = mirror of 99.
"""

from __future__ import annotations

import itertools

import pytest

from dow_fixtures import PRIOR, UPDATED, Case, rows_from_closes, up_case
from gold_forecast.strategy.dow import (
    CloseAction,
    PivotAction,
    ProtectedRole,
    ProtectedStatus,
    StructureEventKind,
    StructureLabel,
    TrendState,
    decide_on_close,
    decide_on_pivot,
)

K = StructureEventKind
UP, DOWN, TRANS, UND = (
    TrendState.UP,
    TrendState.DOWN,
    TrendState.TRANSITION,
    TrendState.UNDETERMINED,
)


def kinds_at(result, bar: int) -> list[StructureEventKind]:  # noqa: ANN001
    return [e.kind for e in result.events if e.bar_index == bar]


def states(result) -> list[TrendState]:  # noqa: ANN001
    return [UND] + [e.state_after for e in result.state_history()]


# -- pure decision functions --------------------------------------------------------------

L = StructureLabel


@pytest.mark.parametrize(
    ("trend", "label", "preceding", "after", "expected"),
    [
        (UND, L.HH, L.HL, (False, False), (PivotAction.CONFIRM_TREND, UP)),  # DOW-16
        (UND, L.LL, L.LH, (False, False), (PivotAction.CONFIRM_TREND, DOWN)),
        (UND, L.HH, L.LL, (False, False), (PivotAction.DEFER, UP)),
        (UND, L.HH, L.EL, (False, False), (PivotAction.DEFER, UP)),
        (UND, L.HH, None, (False, False), (PivotAction.DEFER, UP)),
        (UP, L.HH, L.HL, (False, False), (PivotAction.UPDATE_PROTECTION, UP)),  # DOW-12
        (UP, L.HH, L.LL, (False, False), (PivotAction.RETAIN_PROTECTION, UP)),
        (DOWN, L.LL, L.LH, (False, False), (PivotAction.UPDATE_PROTECTION, DOWN)),  # DOW-13
        (DOWN, L.LL, L.EH, (False, False), (PivotAction.RETAIN_PROTECTION, DOWN)),
        (UP, L.LL, L.LH, (False, False), (PivotAction.NONE, None)),  # DOW-15: close only
        (DOWN, L.HH, L.HL, (False, False), (PivotAction.NONE, None)),  # DOW-14: close only
        (TRANS, L.HH, L.HL, (True, True), (PivotAction.CONFIRM_TREND, UP)),  # DOW-21
        (TRANS, L.LL, L.LH, (True, True), (PivotAction.CONFIRM_TREND, DOWN)),
        (TRANS, L.HH, L.HL, (True, False), (PivotAction.DEFER, UP)),  # HL before the break
        (TRANS, L.LL, L.LH, (False, False), (PivotAction.DEFER, DOWN)),  # on the break bar
        (TRANS, L.HH, L.LL, (True, True), (PivotAction.DEFER, UP)),
    ],
)
def test_dow_21_pivot_decision_table(trend, label, preceding, after, expected) -> None:  # noqa: ANN001
    decision = decide_on_pivot(
        trend, label, preceding, pivot_after_break=after[0], preceding_after_break=after[1]
    )
    assert (decision.action, decision.side) == expected


@pytest.mark.parametrize(
    ("trend", "label", "preceding"),
    list(
        itertools.product(
            list(TrendState), [L.HL, L.LH, L.EH, L.EL, L.FIRST], [*StructureLabel, None]
        )
    ),
)
def test_dow_11_only_hh_and_ll_can_move_anything(trend, label, preceding) -> None:  # noqa: ANN001
    assert decide_on_pivot(trend, label, preceding, pivot_after_break=True).action is (
        PivotAction.NONE
    )


@pytest.mark.parametrize("trend", [UP, DOWN])
@pytest.mark.parametrize("label", list(StructureLabel))
@pytest.mark.parametrize("preceding", [*StructureLabel, None])
def test_dow_05_a_confirmed_trend_never_flips_to_the_opposite_on_a_pivot(
    trend, label, preceding
) -> None:  # noqa: ANN001
    decision = decide_on_pivot(trend, label, preceding, pivot_after_break=True)
    assert decision.action is not PivotAction.CONFIRM_TREND


@pytest.mark.parametrize(
    ("role", "close", "high", "low", "expected"),
    [
        (ProtectedRole.PROTECTED_HL, 98.99, 100.0, 98.5, CloseAction.VIOLATION),
        (ProtectedRole.PROTECTED_HL, 99.00, 100.0, 98.9, CloseAction.CLOSE_EQUAL),
        (ProtectedRole.PROTECTED_HL, 99.50, 100.0, 98.5, CloseAction.WICK_PIERCE),
        (ProtectedRole.PROTECTED_HL, 99.50, 100.0, 99.0, CloseAction.NONE),  # touch only
        (ProtectedRole.PROTECTED_LH, 101.01, 101.5, 100.0, CloseAction.VIOLATION),
        (ProtectedRole.PROTECTED_LH, 101.00, 101.1, 100.0, CloseAction.CLOSE_EQUAL),
        (ProtectedRole.PROTECTED_LH, 100.50, 101.5, 100.0, CloseAction.WICK_PIERCE),
    ],
)
def test_dow_02_14_15_17_close_decision(role, close, high, low, expected) -> None:  # noqa: ANN001
    level = 99.0 if role is ProtectedRole.PROTECTED_HL else 101.0
    got = decide_on_close(role, level, close=close, high=high, low=low, tick_size=0.01)
    assert got is expected


# -- C. states on the base scenario -------------------------------------------------------


def test_dow_16_initial_state_is_undetermined_until_pair_and_protected() -> None:
    case = up_case()
    result = case.run()
    for bar in range(8):  # L1 (HL) confirmed on bar 6, H1 (HH) only on bar 8
        view = result.structure_at(case.close_time(bar))
        assert view.trend_state is UND and view.state_since is None
        assert view.active_protection is None and not view.direction_available
    empty = case.truncated(2).run()  # no pivot at all
    assert empty.trend_state is UND and empty.labeled_swings == ()


def test_dow_16_up_confirmed_on_the_hh_bar_with_protected_hl() -> None:
    case = up_case()
    result = case.run()
    confirm = next(e for e in result.events if e.kind is K.TREND_CONFIRMED_UP)
    assert confirm.bar_index == 8 and confirm.event_time == case.close_time(8)
    assert confirm.state_before is UND and confirm.state_after is UP
    assert "DOW-16" in confirm.reason_codes
    l1, h1 = result.labeled_swings[2], result.labeled_swings[3]
    assert confirm.evidence_swing_ids == (l1.swing_id, h1.swing_id)
    view = result.structure_at(case.close_time(8))
    assert view.trend_state is UP and view.state_since == case.close_time(8)
    phl = view.active_protection
    assert phl.price == 97.0 and phl.swing_id == l1.swing_id and phl.led_to_swing_id == h1.swing_id
    assert phl.designated_at == case.close_time(8)  # only after the HH confirmation (DOW-12)
    assert view.telegram_trend_label == "UPTREND"


def test_dow_16_down_confirmed_on_the_mirrored_case() -> None:
    case = up_case().mirrored()
    result = case.run()
    confirm = next(e for e in result.state_history())
    assert confirm.kind is K.TREND_CONFIRMED_DOWN and confirm.bar_index == 8
    view = result.structure_at(case.close_time(8))
    assert view.trend_state is DOWN and view.active_protection.price == pytest.approx(103.0)
    assert view.active_protection.role is ProtectedRole.PROTECTED_LH
    assert result.protected_lh.price == pytest.approx(101.0)  # updated on bar 12
    assert result.structure.telegram_trend_label == "DOWNTREND"


def test_dow_12_hl_without_new_hh_does_not_replace_protected_hl() -> None:
    case = up_case()
    result = case.run()
    view = result.structure_at(case.close_time(10))  # L2 (HL, 99) confirmed, H2 not yet
    assert view.labeled_swings[-1].label is L.HL and view.labeled_swings[-1].price == 99.0
    assert view.active_protection.price == 97.0


def test_dow_12_hl_leading_to_new_hh_is_promoted_and_old_one_superseded() -> None:
    case = up_case()
    result = case.run()
    assert kinds_at(result, 12) == [K.PROTECTED_HL_SET]
    assert result.trend_state is UP and result.protected_hl.price == 99.0
    old = next(p for p in result.protected_swings if p.price == 97.0)
    assert old.status is ProtectedStatus.SUPERSEDED
    assert old.superseded_at == case.close_time(12)
    assert old.superseded_by == result.protected_hl.protected_id
    # Viewed before bar 12 the old record is still ACTIVE (no rewrite of the past).
    assert result.structure_at(case.close_time(11)).protected_hl.status is ProtectedStatus.ACTIVE


def test_dow_12_hh_without_directly_preceding_hl_retains_protection() -> None:
    # L3 98.5 (LL: wick below 99, close 100 above) then H3 113 (HH): no HL directly
    # before the HH -> nothing to promote; protected HL stays L2 (99).
    case = up_case(
        [100, 104, 112, 108],
        lows={15: 98.5},
        highs={17: 113.0},
        extra_specs=[("L", 15, 16), ("H", 17, 18)],
    )
    result = case.run()
    assert [s.label for s in result.labeled_swings[-2:]] == [L.LL, L.HH]
    assert kinds_at(result, 15) == [K.WICK_PIERCE_PROTECTED]
    assert kinds_at(result, 18) == [K.PROTECTED_HL_RETAINED]
    assert result.trend_state is UP
    assert (
        result.protected_hl.price == 99.0 and result.protected_hl.status is ProtectedStatus.ACTIVE
    )


def test_dow_02_wick_below_protected_hl_with_close_above_is_not_a_break() -> None:
    result = up_case([100], lows={15: 98.5}).run()
    assert result.trend_state is UP
    assert kinds_at(result, 15) == [K.WICK_PIERCE_PROTECTED]


def test_dow_17_close_equal_to_protected_hl_is_not_a_break() -> None:
    result = up_case([99.0]).run()
    assert result.trend_state is UP
    assert kinds_at(result, 15) == [K.CLOSE_EQUAL_PROTECTED]


def test_dow_15_strict_close_below_protected_hl_enters_transition() -> None:
    case = up_case([98.99])
    result = case.run()
    assert result.trend_state is TRANS
    event = result.state_history()[-1]
    assert event.kind is K.PROTECTED_HL_VIOLATED and event.bar_index == 15
    assert event.trigger_close == 98.99 and event.reference_price == 99.0
    assert {"DOW-15", "DOW-17"} <= set(event.reason_codes)
    phl = result.protected_hl
    assert phl.status is ProtectedStatus.VIOLATED and phl.violation_close == 98.99
    view = result.structure
    assert view.transition_from is UP and view.transition_trigger_event_id == event.event_id
    assert view.active_protection is None and view.secondary_reaction is None
    assert not view.direction_available and view.telegram_trend_label is None


def test_swing_013_breaking_a_minor_low_is_not_a_protected_break() -> None:
    # Minor low 102.9 (bar 13) is closed below on bar 15 (100.5); protected HL 99 holds.
    case = up_case([100.5], minor_specs=[("H", 11, 12), ("L", 13, 14)])
    result = case.run()
    assert result.trend_state is UP
    assert result.events == up_case([100.5]).run().events


def test_dow_14_mirror_wick_equal_and_break_of_protected_lh() -> None:
    wick = up_case([100], lows={15: 98.5}).mirrored().run()
    assert wick.trend_state is DOWN and kinds_at(wick, 15) == [K.WICK_PIERCE_PROTECTED]
    equal = up_case([99.0]).mirrored().run()
    assert equal.trend_state is DOWN and kinds_at(equal, 15) == [K.CLOSE_EQUAL_PROTECTED]
    broken = up_case([98.99]).mirrored().run()
    event = broken.state_history()[-1]
    assert event.kind is K.PROTECTED_LH_BROKEN  # independently logged trigger (DOW-21)
    assert event.trigger_close == pytest.approx(101.01) and event.reference_price == 101.0
    assert broken.trend_state is TRANS and broken.structure.transition_from is DOWN


# -- TRANSITION exits ---------------------------------------------------------------------

# After the break on bar 15: L3 96.5 (LL, conf 17), H3 104.5 (LH, conf 19), L4 92.5 (LL, conf 22)
T_TO_DOWN = {
    "extra_closes": [98.99, 97, 101, 104, 100, 96, 93, 97, 95],
    "lows": {16: 96.5, 21: 92.5},
    "highs": {18: 104.5},
    "extra_specs": [("L", 16, 17), ("H", 18, 19), ("L", 21, 22)],
}
# After the break on bar 15: L3 96.5 (LL), H3 112 (HH, preceded by an LL), L4 101.5 (HL),
# H4 114 (HH preceded by the post-break HL) -> UP.
T_TO_UP = {
    "extra_closes": [98.99, 97, 101, 109, 106, 102, 107, 113, 110],
    "lows": {16: 96.5, 20: 101.5},
    "highs": {18: 112.0, 22: 114.0},
    "extra_specs": [("L", 16, 17), ("H", 18, 19), ("L", 20, 21), ("H", 22, 23)],
}


def test_dow_15_21_transition_to_down_needs_post_break_lh_then_ll() -> None:
    case = up_case(**T_TO_DOWN)
    result = case.run()
    assert [s.label for s in result.labeled_swings[-3:]] == [L.LL, L.LH, L.LL]
    assert kinds_at(result, 17) == [K.PROMOTION_DEFERRED]  # LL preceded by an HH
    assert kinds_at(result, 19) == []  # LH alone: nothing
    assert states(result) == [UND, UP, TRANS, DOWN]
    confirm = result.state_history()[-1]
    assert confirm.kind is K.TREND_CONFIRMED_DOWN and confirm.bar_index == 22
    violation = result.state_history()[-2]
    assert confirm.trigger_event_id == violation.event_id
    assert {"DOW-21", "DOW-15"} <= set(confirm.reason_codes)
    assert result.protected_lh.price == 104.5 and result.protected_lh.status is (
        ProtectedStatus.ACTIVE
    )
    for bar in range(15, 22):  # never DOWN before the full post-break pair (DOW-05)
        assert result.structure_at(case.close_time(bar)).trend_state is TRANS


def test_dow_21_transition_to_up_and_no_auto_restore_without_the_pair() -> None:
    case = up_case(**T_TO_UP)
    result = case.run()
    assert [s.label for s in result.labeled_swings[-4:]] == [L.LL, L.HH, L.HL, L.HH]
    deferred = [e for e in result.events if e.kind is K.PROMOTION_DEFERRED]
    assert [e.bar_index for e in deferred] == [17, 19]
    # Price closed far above the old protection on bars 18-22 but the trend is not restored.
    for bar in range(15, 23):
        assert result.structure_at(case.close_time(bar)).trend_state is TRANS
    assert states(result) == [UND, UP, TRANS, UP]
    confirm = result.state_history()[-1]
    assert confirm.kind is K.TREND_CONFIRMED_UP and confirm.bar_index == 23
    assert {"DOW-21", "DOW-14"} <= set(confirm.reason_codes)
    assert result.protected_hl.price == 101.5


def test_dow_21_lh_confirmed_before_the_break_does_not_count() -> None:
    # In UP: L3 100.5 (HL), H3 108.5 (LH, conf 18 - UP continues), break on bar 20,
    # L4 95.5 (LL, conf 22: its preceding LH is pre-break -> deferred), H4 102.5 (LH, conf
    # 24), L5 92.5 (LL, conf 27) -> DOWN with protected LH = H4.
    case = up_case(
        [101.5, 105, 108, 104, 100, 98.5, 96, 99, 102, 99, 95, 93, 96],
        lows={15: 100.5, 21: 95.5, 26: 92.5},
        highs={17: 108.5, 23: 102.5},
        extra_specs=[("L", 15, 16), ("H", 17, 18), ("L", 21, 22), ("H", 23, 24), ("L", 26, 27)],
    )
    result = case.run()
    assert [s.label for s in result.labeled_swings[-5:]] == [L.HL, L.LH, L.LL, L.LH, L.LL]
    assert result.structure_at(case.close_time(19)).trend_state is UP  # LH does not reverse
    deferred = next(e for e in result.events if e.kind is K.PROMOTION_DEFERRED)
    assert deferred.bar_index == 22
    assert "preceding_pivot_confirmed_before_or_on_break_bar" in deferred.reason_codes
    assert states(result) == [UND, UP, TRANS, DOWN]
    assert result.state_history()[-1].bar_index == 27
    assert result.protected_lh.price == 102.5


def test_dow_21_mirrored_transition_exits_are_symmetric() -> None:
    down_to_up = up_case(**T_TO_DOWN).mirrored().run()
    assert states(down_to_up) == [UND, DOWN, TRANS, UP]
    assert down_to_up.protected_hl.price == pytest.approx(95.5)  # mirror of 104.5
    down_to_down = up_case(**T_TO_UP).mirrored().run()
    assert states(down_to_down) == [UND, DOWN, TRANS, DOWN]


# -- same-bar order (PROPOSED, D-014 / Q-101) ---------------------------------------------


def _undetermined_to_up_with_close_below_new_phl() -> Case:
    # H1 (109) confirmed on bar 8 whose close 96.5 is already below L1 (97); bar 9 closes 98.
    return Case(
        rows_from_closes(
            [100, 96, 100, 104, 101, 98, 103, 108, 96.5, 98],
            {3: 105.0, 7: 109.0},
            {1: 95.0, 5: 97.0},
        ),
        [("L", 1, 2), ("H", 3, 4), ("L", 5, 6), ("H", 7, 8)],
    )


def test_same_bar_order_updated_protection_breaks_on_the_confirmation_bar() -> None:
    result = _undetermined_to_up_with_close_below_new_phl().run(UPDATED)
    assert kinds_at(result, 8) == [
        K.TREND_CONFIRMED_UP,
        K.PROTECTED_HL_SET,
        K.PROTECTED_HL_VIOLATED,
    ]
    assert result.trend_state is TRANS


def test_same_bar_order_prior_protection_checks_the_new_level_from_the_next_bar() -> None:
    result = _undetermined_to_up_with_close_below_new_phl().run(PRIOR)
    assert kinds_at(result, 8) == [K.TREND_CONFIRMED_UP, K.PROTECTED_HL_SET]
    assert result.trend_state is UP  # bar 9 closes 98 > 97 (wick 96.4 only)
    assert kinds_at(result, 9) == [K.WICK_PIERCE_PROTECTED]


def test_same_bar_order_on_a_protection_update_bar() -> None:
    closes = list(up_case().rows[i][3] for i in range(15))
    closes[12] = 98.5  # H2 confirmed on a bar closing between L1 (97) and L2 (99)
    case = up_case(closes=closes)
    updated, prior = case.run(UPDATED), case.run(PRIOR)
    assert kinds_at(updated, 12) == [K.PROTECTED_HL_SET, K.PROTECTED_HL_VIOLATED]
    assert updated.trend_state is TRANS and updated.state_history()[-1].reference_price == 99.0
    assert kinds_at(prior, 12) == [K.PROTECTED_HL_SET]
    assert prior.trend_state is UP and prior.protected_hl.price == 99.0


def test_same_bar_order_prior_break_bar_pivot_is_not_post_break() -> None:
    closes = list(up_case().rows[i][3] for i in range(15))
    closes[12] = 96.0  # below both L1 (97) and L2 (99) on the H2 confirmation bar
    case = up_case(closes=closes)
    updated, prior = case.run(UPDATED), case.run(PRIOR)
    assert updated.trend_state is TRANS and prior.trend_state is TRANS
    assert updated.state_history()[-1].reference_price == 99.0  # L2 designated, then broken
    assert kinds_at(prior, 12) == [K.PROTECTED_HL_VIOLATED, K.PROMOTION_DEFERRED]
    assert prior.state_history()[-1].reference_price == 97.0
    assert "pivot_confirmed_on_break_bar" in prior.events[-1].reason_codes
    assert all(p.price != 99.0 for p in prior.protected_swings)  # L2 never designated


def test_dow_22_engine_has_no_trendline_input() -> None:
    import inspect

    from gold_forecast.strategy.dow import DowEngine

    params = set(inspect.signature(DowEngine.update).parameters)
    assert params == {"self", "series", "swing_result"}
