"""Trendline Strategy V2 (DEC-STRAT-002): swings, Dow, A-B-C-D lines, lifecycle, entry.

Hand scenarios of ``tl_fixtures`` (centers -> bodies). Covers the mandatory cases of
Prompt 22 §8 (1-10) and the Prompt 21 §9 checks (no repaint, no look-ahead, no unclosed bar).
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from gold_forecast.strategy.dow.models import StructureLabel
from gold_forecast.strategy.entry.touch import TouchObservation
from gold_forecast.strategy.tl import (
    DowTrend,
    LineDirection,
    LineStatus,
    TlConfigError,
    TlStrategySettings,
    load_tl_settings,
)
from tl_fixtures import BASE, WARMUP, Bar, close_time, mirror, quote, run

LINE_A, LINE_C, SLOPE = 94.9, 97.9, 0.5  # base bullish line through A (x=20) and C (x=26)
PROTECTED_C = 97.9  # body low of C, Protected HL from the HH 110 (bar 30)
BREAK_LEVEL = PROTECTED_C * (1 - 0.001)  # 97.8021


def line_value(x: float) -> float:
    return LINE_A + SLOPE * (x - 20)


def only_line(r, direction=LineDirection.BULLISH):  # noqa: ANN001, ANN201
    lines = [ln for ln in r.trendlines if ln.direction is direction]
    assert len(lines) == 1, lines
    return lines[0]


# -- swings (TL2-001...003) ---------------------------------------------------------------


def test_body_swings_need_both_neighbours_and_ignore_wicks():
    r = run(BASE)
    assert [(s.kind.value, s.bar_index) for s in r.swings] == [
        ("HIGH", 17), ("LOW", 20), ("HIGH", 23), ("LOW", 26), ("HIGH", 30),
    ]  # fmt: skip
    a = r.swings[1]
    assert a.body_price == pytest.approx(94.9) and a.wick_price == pytest.approx(94.4)
    assert a.confirmed_index == 21 and a.confirmed_at == close_time(21)
    # a long wick does not make a swing: bar 24 wick far above, body below its neighbours
    items = list(BASE)
    items[24] = Bar(102.9, 103.1, high=130.0)
    assert [s.bar_index for s in run(items).swings] == [17, 20, 23, 26, 30]


def test_equal_bodies_are_no_swing():
    assert run([100.0] * 20).swings == ()
    # bars 18 / 19 have equal bodies: no swing low between the highs 17 and 20
    items = [100.0] * 16 + [102, 104, 103, 103, 104, 103.5, 101]
    assert [(s.kind.value, s.bar_index) for s in run(items).swings] == [
        ("HIGH", 17), ("HIGH", 20),
    ]  # fmt: skip


def test_swing_at_the_last_bar_is_not_confirmed_without_its_right_neighbour():
    assert all(s.bar_index != 30 for s in run(BASE[:31]).swings)  # bar 30 is the last bar
    assert run(BASE[:32]).swings[-1].bar_index == 30


# -- confirmed structure and Dow (TL2-005...008, TL2-021...024) ------------------------------


def test_hl_is_confirmed_only_by_the_close_beyond_b_and_then_the_dow_turns_up():
    r = run(BASE)
    # C (bar 26) is a swing from the close of bar 27, but not an HL before the close beyond B
    for k in (26, 27, 28):
        assert r.states[k].trend is DowTrend.NEUTRAL
        assert [x.swing.bar_index for x in r.states[k].sequence] == [17, 20]
    s29 = r.states[29]  # close 107.1 > body of B 106.1
    assert s29.trend is DowTrend.UP and s29.trend_since == close_time(29)
    assert [(x.swing.bar_index, x.label) for x in s29.sequence] == [
        (17, StructureLabel.FIRST), (20, StructureLabel.FIRST),
        (23, StructureLabel.HH), (26, StructureLabel.HL),
    ]  # fmt: skip
    assert [x.confirmed_index for x in s29.sequence] == [18, 23, 29, 29]
    assert s29.protected.swing.bar_index == 26 and s29.protected.led_to_swing_id == "H-" + (
        close_time(22).strftime("%Y%m%dT%H%M")
    )
    # the top 110 (bar 30) is a swing but not a confirmed HH yet: the protection stays C
    assert r.states[34].protected.swing.bar_index == 26
    assert all(x.swing.bar_index != 30 for x in r.states[34].sequence)


def test_first_low_of_the_trend_is_the_bottom_confirmed_by_the_close_beyond_the_high_before():
    r = run(BASE)
    # bar 23 closes 106.1 > H17 104.1 * 1.001: the bottom A (bar 20) is confirmed, so the
    # first line already joins A and the first HL C (owner: A = the confirmed bottom)
    assert r.states[22].sequence[-1].swing.bar_index == 17
    assert r.states[23].sequence[-1].swing.bar_index == 20
    line = only_line(r)
    assert (line.a.bar_index, line.c.bar_index) == (20, 26)


SHALLOW = WARMUP + [102, 104, 102, 99, 95, 98, 102, 106, 104, 108, 111, 114, 110, 106, 109]
SHALLOW += [113, 116]  # bars 31, 32


def test_shallow_pullback_is_no_pullback_and_the_hl_stays_at_a():
    r = run(SHALLOW)
    # dip 104 (bar 24): 106.1 - 103.9 = 2.2 < 0.382 * (106.1 - 94.9) -> B is absorbed
    assert r.states[25].trend is DowTrend.NEUTRAL
    assert [ln for ln in r.trendlines if ln.d_bar_index <= 31] == []
    assert all(x.swing.bar_index != 24 for x in r.states[-1].sequence)
    # pullback 106 (bar 29): 114.1 - 105.9 = 8.2 >= 0.382 * (114.1 - 94.9) = 7.33
    line = only_line(r)
    assert (line.a.bar_index, line.b.bar_index, line.c.bar_index) == (20, 27, 29)
    assert line.d_bar_index == 32 and r.states[32].trend is DowTrend.UP


EXACT = WARMUP + [102, 104, 102, 99, 95, 98, 102, 106, 120, 135, 144.8, 140, 130, 125.9]
EXACT += [130, 140, 146]  # bars 30...32


def test_pullback_of_exactly_0_382_counts_and_one_tick_less_does_not():
    # leg 94.9 -> 144.9 = 50.0, pullback 144.9 -> 125.8 = 19.1 = 0.382 * 50.0
    line = only_line(run(EXACT))
    assert (line.a.bar_index, line.c.bar_index, line.d_bar_index) == (20, 29, 32)
    less = list(EXACT)
    less[29] = 126.0  # pullback 19.0 < 19.1
    assert run(less).trendlines == ()


def test_wick_or_equal_close_above_b_does_not_confirm_the_hl():
    wick = BASE[:29] + [Bar(104.0, 106.1, high=109.0)]  # close = body of B, wick above
    r = run(wick)
    assert r.trendlines == () and r.states[-1].trend is DowTrend.NEUTRAL
    line = only_line(run(wick + [Bar(106.0, 106.2)]))  # first close beyond the body of B
    assert line.d_bar_index == 30


def test_pullback_to_or_below_a_without_a_break_is_not_an_hl():
    items = list(BASE)
    items[26] = Bar(96.0, 94.85)  # body low 94.85 < A 94.9, close above 94.9 * 0.999
    r = run(items)
    assert r.trendlines == () and r.states[34].trend is DowTrend.NEUTRAL
    # a later valid pullback joins the same A (owner: "HL cũ vẫn ở A")
    line = only_line(run(items + [100, 103, 112]))
    assert (line.a.bar_index, line.b.bar_index, line.c.bar_index) == (20, 30, 35)
    assert line.d_bar_index == 37


def test_pullback_ratio_is_locked():
    assert load_tl_settings().pullback_min_ratio == 0.382
    with pytest.raises(TlConfigError):
        TlStrategySettings(pullback_min_ratio=0.5)


def test_target_rules_are_locked():
    s = load_tl_settings()
    assert (s.target_min_net_rr, s.target_max_net_rr, s.target_offset_atr_mult) == (3.0, 4.0, 0.1)
    assert s.target_zone == "nearest_confirmed_extreme_beyond_leg_top"
    assert s.target_no_zone == "max_net_rr"
    bad_values = (
        {"target_min_net_rr": 2.0},
        {"target_max_net_rr": 6.0},
        {"target_offset_atr_mult": 0.0},
        {"target_zone": "x"},
        {"target_no_zone": "reject"},
    )
    for bad in bad_values:
        with pytest.raises(TlConfigError):
            TlStrategySettings(**bad)


def test_1_close_through_line_without_breaking_protection_weakens_only():
    r = run(BASE + [Bar(99.0, 98.5)])  # body below the line (102.4), close 98.5 > 97.80
    line = only_line(r)
    assert line.status is LineStatus.WEAKENED and line.history[-1].bar_index == 35
    assert r.states[-1].trend is DowTrend.UP
    assert r.states[-1].approaches == ()  # no entry on a WEAKENED line


def test_2_wick_through_the_line_is_not_weakening():
    r = run(BASE + [Bar(103.0, 103.2, low=100.0)])  # wick 100 < line 102.4, body above
    assert only_line(r).status is LineStatus.ACTIVE


def test_3_close_beyond_protection_by_less_than_0_1_percent_keeps_the_dow():
    close = 97.85
    assert BREAK_LEVEL < close < PROTECTED_C
    r = run(BASE + [Bar(99.0, close)])
    assert r.states[-1].trend is DowTrend.UP
    assert only_line(r).status is LineStatus.WEAKENED


def test_4_close_beyond_protection_by_0_1_percent_turns_neutral_and_invalidates_first():
    r = run(BASE + [Bar(99.0, 97.75)])  # < 97.8021, and the body is also below the line
    assert r.states[-1].trend is DowTrend.NEUTRAL
    line = only_line(r)
    assert [h.status for h in line.history] == [LineStatus.ACTIVE, LineStatus.INVALIDATED]
    assert line.history[-1].reason == "dow_protected_break"
    assert line.to_dict()["invalidated_at"] == close_time(35).isoformat()


def test_break_threshold_is_configurable():
    loose = TlStrategySettings(dow_break_pct=0.0)
    r = run(BASE + [Bar(99.0, 97.85)], settings=loose)  # 97.85 < 97.9 with 0 %
    assert r.states[-1].trend is DowTrend.NEUTRAL


AFTER_UP_BREAK = BASE + [Bar(99.5, 97.7), 96, 94, 97, 100, 97, 95, 93, 92]


def test_5_after_an_up_break_a_bearish_abcd_gives_the_sell_line():
    r = run(AFTER_UP_BREAK)
    assert r.states[35].trend is DowTrend.NEUTRAL
    # the break confirms the top 110 (bar 30); LL 94 + LH 100 only at the close below 93.9
    assert r.states[35].sequence[-1].swing.bar_index == 30
    assert r.states[41].trend is DowTrend.NEUTRAL
    assert r.states[42].trend is DowTrend.DOWN
    assert r.states[42].protected.swing.bar_index == 39  # the confirmed LH
    bear = only_line(r, LineDirection.BEARISH)
    assert (bear.a.bar_index, bear.b.bar_index, bear.c.bar_index) == (30, 37, 39)
    assert bear.d_bar_index == 42 and bear.status is LineStatus.ACTIVE
    assert only_line(r).status is LineStatus.INVALIDATED  # the old bullish line stays dead


def test_6_after_a_down_break_a_bullish_abcd_gives_the_buy_line():
    r = run(mirror([Bar(m - 0.1, m + 0.1) if not isinstance(m, Bar) else m
                    for m in AFTER_UP_BREAK]))  # fmt: skip
    assert r.states[35].trend is DowTrend.NEUTRAL
    assert r.states[41].trend is DowTrend.NEUTRAL and r.states[42].trend is DowTrend.UP
    bull = only_line(r, LineDirection.BULLISH)
    assert (bull.a.bar_index, bull.c.bar_index, bull.d_bar_index) == (30, 39, 42)
    assert only_line(r, LineDirection.BEARISH).status is LineStatus.INVALIDATED


def test_7_without_an_opposite_abcd_the_dow_stays_neutral():
    r = run(AFTER_UP_BREAK[:37])
    assert r.states[-1].trend is DowTrend.NEUTRAL
    assert [ln.direction for ln in r.trendlines] == [LineDirection.BULLISH]


# -- trendline (TL2-009...016) --------------------------------------------------------------


def test_bullish_abcd_line_is_born_at_the_close_beyond_b_with_a_fixed_equation():
    r = run(BASE)
    line = only_line(r)
    assert (line.a.bar_index, line.b.bar_index, line.c.bar_index) == (20, 23, 26)
    assert line.d_bar_index == 29 and line.created_at == close_time(29)
    assert line.value_at(26) == pytest.approx(LINE_C) and line.slope == pytest.approx(SLOPE)
    assert run(BASE[:29]).trendlines == ()  # close of bar 28 (104.1) is below B (106.1)


def test_new_same_direction_line_supersedes_and_rebuilds_from_c_to_the_new_hl():
    # the WEAKENED bar (body low 98.5 > C 97.9) is the new HL; a close above the high 110
    # (bar 39: 111.1) -> line C -> new HL (owner: "phá được đỉnh là nối luôn 2 HL")
    items = BASE + [Bar(99.0, 98.5), 100, 103, 108, 111]
    r = run(items)
    lines = sorted(r.trendlines, key=lambda ln: ln.created_at)
    old, new = lines
    assert old.status is LineStatus.SUPERSEDED and old.history[-2].status is LineStatus.WEAKENED
    assert (new.a.bar_index, new.b.bar_index, new.c.bar_index) == (26, 30, 35)
    assert new.status is LineStatus.ACTIVE and new.d_bar_index == 39


# -- realtime entry and de-duplication (TL2-017...020) --------------------------------------


def test_realtime_touch_uses_the_line_price_at_the_quote_instant():
    r = run(BASE)
    state = r.state_at(close_time(34))
    (ap, line), = r.tradable(state)  # fmt: skip
    at = close_time(34) + pd.Timedelta(minutes=7, seconds=30)  # x = 35.5
    value = line_value(35.5)
    h = ap.half_width
    far = TouchObservation.from_quote(quote(at, value + h + 1.0))
    assert r.detect_quote_touches(state, far).events == ()
    inside = TouchObservation.from_quote(quote(at, value + h - 0.2))  # Ask = bid + 0.1
    (ev,) = r.detect_quote_touches(state, inside).events
    assert ev.side.value == "BUY" and ev.zone_id == ap.approach_id
    assert ev.line_value == pytest.approx(value)
    assert (ev.entry_low, ev.entry_high) == pytest.approx((value - h, value + h))
    through = TouchObservation.from_quote(quote(at, value - 5.0))  # went through the band
    assert len(r.detect_quote_touches(state, through).events) == 1
    assert r.detect_quote_touches(state, inside, frozenset({ap.approach_id})).events == ()


def test_8_invalidated_line_gives_no_entry():
    r = run(BASE + [Bar(99.0, 97.75)])
    state = r.state_at(close_time(35))
    assert r.tradable(state) == []
    obs = TouchObservation.from_quote(quote(close_time(35) + pd.Timedelta(minutes=1), 80.0))
    assert r.detect_quote_touches(state, obs).events == ()


def test_entry_needs_the_dow_in_the_line_direction():
    r = run(AFTER_UP_BREAK[:37])  # NEUTRAL: even a live bullish approach cannot trade
    assert r.tradable(r.state_at(close_time(36))) == []


def test_one_signal_per_approach_and_a_reset_bar_opened_after_the_touch():
    touched = close_time(34) + pd.Timedelta(minutes=5)
    first = run(BASE)
    (ap,) = first.approaches_by_id.values()
    items = BASE + [108, 109]  # bar 35 opens before the touch, bar 36 after it
    r = run(items, consumed={ap.approach_id: touched})
    assert r.approach(ap.approach_id).consumed_at == touched
    assert r.states[34].approaches == (r.approach(ap.approach_id),)  # live until the touch
    assert r.states[35].approaches == ()  # consumed, bar 35 opened before the touch
    (second,) = r.states[36].approaches
    assert second.number == 2 and second.armed_index == 36
    # price staying near the line (no body outside the band) never re-arms
    near = run(BASE + [Bar(103.0, 102.5), Bar(103.2, 102.8)], consumed={ap.approach_id: touched})
    assert near.states[-1].approaches == ()


# -- no look-ahead, no repaint (TL2-017, TL2-018) -------------------------------------------


@pytest.mark.parametrize(
    "items", [AFTER_UP_BREAK, BASE + [Bar(99.0, 98.5), 100, 103, 108, 111], SHALLOW, EXACT]
)
def test_10_cut_history_equals_the_full_run_viewed_at_the_cut(items):
    full = run(items)
    for k in range(18, len(items)):
        cut = run(items[:k])
        assert cut.states == full.states[:k]
        for line in cut.trendlines:
            later = full.line(line.line_id)
            assert dataclasses.replace(later, history=()) == dataclasses.replace(line, history=())
            assert later.history[: len(line.history)] == line.history


# -- settings -------------------------------------------------------------------------------


def test_repository_config_loads_and_locked_values_are_checked():
    s = load_tl_settings()
    assert s.dow_break_pct == 0.001 and s.touch_atr_mult == 0.10
    with pytest.raises(TlConfigError):
        TlStrategySettings(touch_atr_mult=0.2)
    with pytest.raises(TlConfigError):
        TlStrategySettings(dow_break_pct=0.5)
