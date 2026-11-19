"""Trendline Engine: construction, Dow integration and versions (Prompt #09 §11 A-D).

Expected values are computed by hand from the scenarios in ``dow_fixtures`` (base UP case)
and ``trendline_fixtures`` (scenarios T and S). Every BULL test also runs on the price
mirror (BEAR) - the rules are symmetric (TREND-001).
"""

from __future__ import annotations

import pytest

from dow_fixtures import up_case
from gold_forecast.strategy.dow import StructureEventKind, TrendState
from gold_forecast.strategy.swing import SwingStatus
from gold_forecast.strategy.trendline import (
    CandidateOutcome,
    Side,
    TrendlineDirection,
    TrendlineEventKind,
    TrendlineStatus,
    TrendlineStatusCode,
    trend_filter,
)
from trendline_fixtures import run, supersede_case, transition_case

BULL, BEAR = TrendlineDirection.BULL, TrendlineDirection.BEAR
K = TrendlineEventKind
MIRROR = [False, True]


def _case(case, mirrored: bool):  # noqa: ANN001, ANN202
    return case.mirrored() if mirrored else case


def _dir(mirrored: bool) -> TrendlineDirection:
    return BEAR if mirrored else BULL


def _lines(result, direction):  # noqa: ANN001, ANN202
    return [line for line in result.tl.lines if line.direction is direction]


# -- A / B: construction ------------------------------------------------------------------


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_001_valid_structure_builds_line_through_anchor_1_and_anchor_2(mirrored):
    r = run(_case(up_case(), mirrored))
    d = _dir(mirrored)
    v2 = _lines(r, d)[1]
    # base UP: L1 low 97 at bar 5, H1 high 109 at bar 7, L2 low 99 at bar 9 (HL)
    assert (v2.anchor_1_bar_index, v2.anchors.pivot_mid_bar_index, v2.anchor_2_bar_index) == (
        5,
        7,
        9,
    )
    price = (lambda p: 200.0 - p) if mirrored else (lambda p: p)
    assert v2.anchor_1_price == price(97.0) and v2.anchor_2_price == price(99.0)
    assert v2.anchors.break_level == price(109.0)
    assert v2.slope_per_bar == pytest.approx(-0.5 if mirrored else 0.5)
    assert v2.value_at(11) == price(100.0)
    assert v2.anchors.anchor_2_label == ("LH" if mirrored else "HL")
    assert v2.direction is d and v2.version == 2


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_007_close_beyond_middle_pivot_makes_line_available(mirrored):
    c = _case(up_case(), mirrored)
    r = run(c)
    v2 = _lines(r, _dir(mirrored))[1]
    assert v2.break_bar_index == 11  # close 110 > H1 109 (mirror: 90 < 91)
    assert v2.break_close == (90.0 if mirrored else 110.0)
    assert v2.break_prerequisite_time == c.close_time(11)
    assert (
        v2.available_at
        == c.close_time(11)
        == max(v2.anchors.anchors_confirmed_at, c.close_time(11))
    )
    assert v2.anchors.anchors_confirmed_at == c.close_time(10)


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_001_no_line_before_close_break(mirrored):
    c = _case(up_case(), mirrored)
    r = run(c.truncated(11))  # bars 0..10: L2 confirmed on bar 10, no close > 109 yet
    state = r.tl.state
    assert state.active(_dir(mirrored)) is None
    cand = state.candidate(_dir(mirrored))
    assert cand is not None and cand.outcome is CandidateOutcome.PENDING
    assert cand.anchors.anchor_2_bar_index == 9
    assert len(_lines(r, _dir(mirrored))) == 1  # only v1 (born inactive on bar 7)


@pytest.mark.parametrize("mirrored", MIRROR)
@pytest.mark.parametrize("close", [108.5, 109.0])
def test_trend_007_wick_beyond_h1_or_close_equal_does_not_build_line(mirrored, close):
    # bar 11: high 111 (H2 pivot) but close 108.5 / exactly 109 -> no break; H2 confirmed
    # on bar 12 expires the candidate (D-015). Equality is no break (TREND-007).
    closes = [100, 96, 100, 104, 101, 98, 103, 108, 104, 100, 105, close, 106, 103, 101]
    c = _case(up_case(closes=closes), mirrored)
    r = run(c)
    d = _dir(mirrored)
    assert len(_lines(r, d)) == 1
    expired = [e for e in r.tl.events if e.kind is K.CANDIDATE_EXPIRED]
    assert [e.bar_index for e in expired] == [12]
    assert r.dow.trend_state is (TrendState.DOWN if mirrored else TrendState.UP)


@pytest.mark.parametrize("mirrored", MIRROR)
@pytest.mark.parametrize(
    ("low", "label"),
    [(97.01, "EL"), (97.02, "EL"), (96.5, "LL")],  # epsilon = max(2*0.01, 0.02*ATR 1) = 0.02
)
def test_trend_008_anchor_2_must_carry_dow_label_hl_lh(mirrored, low, label):
    c = _case(up_case(lows={9: low}), mirrored)
    r = run(c)
    d = _dir(mirrored)
    rejected = [e for e in r.tl.events if e.kind is K.ANCHOR_REJECTED and e.bar_index == 10]
    want = {"EL": "EH", "LL": "HH"}[label] if mirrored else label
    need = "LH" if mirrored else "HL"
    assert rejected and rejected[0].reason_codes == (f"anchor_2_label_{want}_not_{need}",)
    assert all(line.anchor_2_bar_index != 9 for line in _lines(r, d))


def test_trend_008_hl_just_beyond_epsilon_is_an_anchor():
    r = run(up_case(lows={9: 97.03}))  # 0.03 > epsilon 0.02 -> HL
    assert [line.anchor_2_bar_index for line in _lines(r, BULL)] == [5, 9]


def test_tl_01_unconfirmed_pivot_is_never_an_anchor():
    c = up_case()
    full = run(c)
    # bar 9 is the L2 pivot bar but L2 is confirmed only on bar 10 (SWING-012)
    # (the (L0, H0, L1) candidate already became v1 on bar 7, so nothing is pending on bar 9)
    assert full.tl.state_at(c.close_time(9)).candidate_bull is None
    assert full.tl.state_at(c.close_time(10)).candidate_bull.anchors.anchor_2_bar_index == 9
    early = run(c.truncated(10))
    assert all(cand.anchors.anchor_2_bar_index != 9 for cand in early.tl.candidates)


def test_trend_001_anchors_are_three_consecutive_structural_pivots():
    r = run(transition_case())
    labeled = [s.swing_id for s in r.dow.labeled_swings]
    for line in r.tl.lines:
        a = line.anchors
        i = labeled.index(a.anchor_1_id)
        assert labeled[i : i + 3] == [a.anchor_1_id, a.pivot_mid_id, a.anchor_2_id]


def test_trend_001_minor_pivots_are_ignored():
    c = up_case(minor_specs=[("L", 12, 13), ("H", 13, 14)])
    assert [(x.trendline_id, x.status) for x in run(c).tl.lines] == [
        (x.trendline_id, x.status) for x in run(up_case()).tl.lines
    ]


# -- trendline break (TREND-002, TREND-010) -------------------------------------------------


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_002_close_beyond_line_breaks_it(mirrored):
    r = run(_case(up_case(), mirrored))
    v2 = _lines(r, _dir(mirrored))[1]
    # line(14) = 97 + 0.5*9 = 101.5; close 101 < 101.5 (mirror 99 > 98.5)
    assert v2.status is TrendlineStatus.BROKEN and v2.status_bar_index == 14
    assert v2.break_line_value == (98.5 if mirrored else 101.5)
    assert v2.break_trigger_close == (99.0 if mirrored else 101.0)
    assert r.dow.trend_state is (TrendState.DOWN if mirrored else TrendState.UP)  # DOW-22


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_002_wick_through_line_is_not_a_break(mirrored):
    # bar 13: low 99 (line(13) = 101), close 103 -> wick only
    c = _case(up_case(lows={13: 99.0}), mirrored)
    v2 = _lines(run(c), _dir(mirrored))[1]
    assert v2.status_bar_index == 14  # still broken only by the close of bar 14


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_010_close_exactly_on_line_is_not_a_break(mirrored):
    closes = [100, 96, 100, 104, 101, 98, 103, 108, 104, 100, 105, 110, 106, 103, 101.5]
    c = _case(up_case(closes=closes), mirrored)
    r = run(c)
    v2 = _lines(r, _dir(mirrored))[1]
    assert v2.status is TrendlineStatus.ACTIVE  # 101.5 == line(14): equality is no break
    f = trend_filter(r.tl.state, Side.SELL if mirrored else Side.BUY, 0.01)
    assert not f.passed  # TREND-005 needs the close strictly beyond (above / below) the line
    assert f.reasons[-1].startswith("close_not_strictly_")


def test_trend_002_broken_line_stays_invalid_when_price_returns():
    r = run(up_case(extra_closes=[108, 112]))
    v2 = _lines(r, BULL)[1]
    assert v2.status is TrendlineStatus.BROKEN
    assert r.tl.state.active_bull is None


def test_dow_22_trendline_break_never_touches_dow():
    c = up_case()
    r = run(c)
    assert not any(e.kind.name.startswith("TREND") and e.bar_index == 14 for e in r.dow.events)
    assert [e.kind for e in r.dow.events if e.bar_index == 14] == []


# -- C: Dow integration (TREND-004, TREND-009) ------------------------------------------------


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_009_line_born_before_dow_confirms_is_never_active(mirrored):
    r = run(_case(up_case(), mirrored))
    v1 = _lines(r, _dir(mirrored))[0]
    assert not v1.born_active and v1.status is TrendlineStatus.INACTIVE_DOW
    assert v1.dow_state_at_birth is TrendState.UNDETERMINED
    assert v1.status_bar_index == v1.available_bar_index == 7
    # Dow confirms the trend on bar 8; v1 is not re-activated (TREND-009)
    for t in r.series.frame.index[7:] + r.case.tf.duration:
        assert r.tl.state_at(t).active(_dir(mirrored)) is not v1


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_004_dow_up_line_active(mirrored):
    c = _case(transition_case(), mirrored)
    r = run(c)
    state = r.tl.state_at(c.close_time(20))
    assert state.dow_trend is (TrendState.DOWN if mirrored else TrendState.UP)
    assert state.active(_dir(mirrored)).version == 2


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_004_dow_transition_deactivates_line(mirrored):
    c = _case(transition_case(), mirrored)
    r = run(c)
    v2 = _lines(r, _dir(mirrored))[1]
    assert v2.status is TrendlineStatus.INACTIVE_DOW and v2.status_bar_index == 21
    assert v2.status_reason == f"dow_left_{'DOWN' if mirrored else 'UP'}_now_TRANSITION"
    state = r.tl.state_at(c.close_time(21))
    assert state.dow_trend is TrendState.TRANSITION
    assert state.active_bull is None and state.active_bear is None
    # line(21) = 99 < close 101: the line itself was not broken - Dow decided (TL-02)
    assert v2.break_line_value is None


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_009_opposite_line_born_in_transition_is_inactive(mirrored):
    c = _case(transition_case(), mirrored)
    r = run(c)
    opposite = BULL if mirrored else BEAR
    (line,) = _lines(r, opposite)
    assert line.anchors.anchor_2_label == ("HL" if mirrored else "LH")
    assert line.available_bar_index == 28 and line.dow_state_at_birth is TrendState.TRANSITION
    assert line.status is TrendlineStatus.INACTIVE_DOW and not line.born_active
    f = trend_filter(r.tl.state, Side.BUY if mirrored else Side.SELL, 0.01)
    assert not f.passed and f"no_active_{opposite.value}_line" in f.reasons


def test_transition_and_undetermined_give_no_usable_line_anywhere():
    for c in (transition_case(), transition_case().mirrored(), up_case(), up_case().mirrored()):
        r = run(c)
        for t in r.series.frame.index + c.tf.duration:
            state = r.tl.state_at(t)
            if not state.dow_trend.is_directional:
                assert state.active_bull is None and state.active_bear is None
            for side in Side:
                f = trend_filter(state, side, c.tick)
                if f.passed:
                    assert state.dow_trend is side.trend


def test_protected_hl_change_does_not_rebuild_the_line():
    c = transition_case()
    r = run(c)
    before = r.tl.state_at(c.close_time(19)).active_bull
    after = r.tl.state_at(c.close_time(20)).active_bull
    s19, s20 = r.dow.structure_at(c.close_time(19)), r.dow.structure_at(c.close_time(20))
    assert s19.protected_hl.price == 97.5 and s20.protected_hl.price == 103.0
    assert before == after and after.version == 2  # protected HL moved, line unchanged


def test_dow_not_ready_marks_trendlines_not_usable():
    c = up_case(warmup=50)  # fewer bars than the warm-up
    r = run(c)
    assert r.tl.status is TrendlineStatusCode.WARMING_UP
    assert _lines(r, BULL)[1].status is TrendlineStatus.BROKEN  # lines are still computed
    state = r.tl.state_at(c.close_time(12))
    assert not state.usable
    f = trend_filter(state, Side.BUY, c.tick)
    assert not f.passed and f.reasons[0] == "data_not_ready_WARMING_UP"


def test_blocked_dow_blocks_trendlines():
    r = run(up_case(status=SwingStatus.BLOCKED))
    assert r.tl.is_blocked and r.tl.reasons[0] == "swing_blocked"
    assert r.tl.lines == () and r.tl.state.active_bull is None
    assert r.tl.state.dow_trend is TrendState.UNDETERMINED


def test_dow_reversal_event_is_read_not_recomputed():
    r = run(transition_case())
    breaks = [e for e in r.dow.events if e.kind is StructureEventKind.PROTECTED_HL_VIOLATED]
    inactive = [e for e in r.tl.events if e.kind is K.LINE_INACTIVE_DOW]
    assert [e.bar_index for e in breaks] == [e.bar_index for e in inactive] == [21]


# -- D: versions (TREND-004) ----------------------------------------------------------------


def test_trend_004_initial_versions_count_from_one():
    r = run(up_case())
    assert [x.version for x in _lines(r, BULL)] == [1, 2]
    assert _lines(r, BEAR) == []


@pytest.mark.parametrize("mirrored", MIRROR)
def test_trend_004_new_anchor_pair_supersedes_active_line(mirrored):
    c = _case(supersede_case(), mirrored)
    r = run(c)
    v1, v2, v3 = _lines(r, _dir(mirrored))
    assert v2.status is TrendlineStatus.SUPERSEDED and v2.superseded_by == v3.trendline_id
    assert v2.status_bar_index == 18 == v3.available_bar_index
    assert (v3.anchor_1_bar_index, v3.anchor_2_bar_index, v3.break_bar_index) == (9, 15, 18)
    assert v3.status is TrendlineStatus.ACTIVE
    assert r.tl.state.active(_dir(mirrored)) == v3


def test_trend_004_superseding_does_not_rewrite_history():
    c = supersede_case()
    r = run(c)
    old = r.tl.state_at(c.close_time(17)).active_bull
    assert old.version == 2 and old.status is TrendlineStatus.ACTIVE
    v2 = _lines(r, BULL)[1]
    assert v2.at(c.close_time(17)) == old
    assert old.anchors == v2.anchors and old.trendline_id == v2.trendline_id


def test_trend_004_at_most_one_active_line_per_direction_at_every_bar():
    for c in (supersede_case(), transition_case(), up_case(), transition_case().mirrored()):
        r = run(c)
        for t in r.series.frame.index + c.tf.duration:
            state = r.tl.state_at(t)
            for d in TrendlineDirection:
                active = [x for x in state.lines if x.direction is d and x.is_active]
                assert len(active) <= 1
                assert state.active(d) == (active[0] if active else None)


def test_no_duplicate_lines_or_candidates_for_one_structure_event():
    for c in (supersede_case(), transition_case(), up_case()):
        r = run(c)
        ids = [x.trendline_id for x in r.tl.lines]
        cands = [x.candidate_id for x in r.tl.candidates]
        assert len(ids) == len(set(ids)) and len(cands) == len(set(cands))
        anchors = [x.anchors.anchor_2_id for x in r.tl.candidates]
        assert len(anchors) == len(set(anchors))
        born = {x.candidate_id for x in r.tl.candidates if x.outcome is CandidateOutcome.BORN}
        assert born == set(ids)


def test_every_status_change_has_a_logged_reason():
    for c in (supersede_case(), transition_case(), up_case()):
        r = run(c)
        for line in r.tl.lines:
            kinds = [e.kind for e in r.tl.events_for(line.trendline_id)]
            # a line keeps the id of the candidate it came from (same anchors)
            assert kinds[:2] == [K.CANDIDATE_OPENED, K.LINE_AVAILABLE]
            if line.status is not TrendlineStatus.ACTIVE:
                assert line.status_reason
            expected = {
                TrendlineStatus.BROKEN: K.LINE_BREAK,
                TrendlineStatus.SUPERSEDED: K.LINE_SUPERSEDED,
                TrendlineStatus.INACTIVE_DOW: K.LINE_INACTIVE_DOW if line.born_active else None,
            }.get(line.status)
            if expected is not None:
                assert kinds[-1] is expected


def test_ids_are_deterministic_across_runs():
    a, b = run(transition_case()), run(transition_case())
    assert a.tl.lines == b.tl.lines and a.tl.events == b.tl.events
    assert a.tl.candidates == b.tl.candidates
