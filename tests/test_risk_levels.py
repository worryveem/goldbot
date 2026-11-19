"""Stop pivot, opposing levels, obstacles and targets (RISK-001, RISK-002, RISK-005, RISK-006,
RISK-009, RISK-011, RISK-012, RISK-015, RISK-016, SL-04).

Structures come from the real Dow run of entry scenario E (``entry_fixtures``; padded bars):
L1 HL 97 (bar 45, conf 46), L2 HL 97.5 (49, 50), L3 HL 103 (55, 57); H0 105 (43, 44),
H1 109 (47, 48), H2 113 (52, 54), H3 114 (58, 60). Protected HL: L1 from bar 48, L2 from 54,
L3 from 60, violated on bar 61 (close 101 < 103). Targets use hand levels and hand numbers.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from entry_fixtures import down_run, up_run
from gold_forecast.strategy.dow.models import StructureLabel
from gold_forecast.strategy.risk import (
    CostModel,
    OpposingLevel,
    StopSource,
    TargetRule,
    extension_level,
    find_obstacles,
    opposing_levels,
    plan_targets,
    resolve_stop_reference,
)
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.trendline import Side

TICK = 0.01


@pytest.fixture(scope="module")
def up():
    return up_run()


@pytest.fixture(scope="module")
def down():
    return down_run()


def at(run, bar):
    return run.dow.structure_at(run.close_time(bar))


def relabel_hl_as_el(structure):
    """Hand-modified structure: every HL relabeled EL (to reach the RISK-001 fallback)."""
    swings = tuple(
        dataclasses.replace(s, label=StructureLabel.EL) if s.label is StructureLabel.HL else s
        for s in structure.labeled_swings
    )
    return dataclasses.replace(structure, labeled_swings=swings)


# -- RISK-001 / RISK-015 stop pivot ----------------------------------------------------------------


def test_risk_015_buy_uses_the_latest_confirmed_hl_below_entry_low(up):
    stop = resolve_stop_reference(Side.BUY, 97.575, 98.4, at(up, 51), TICK)
    assert stop is not None and stop.source is StopSource.STRUCTURAL
    assert (stop.label, stop.price, stop.pivot_bar_index) == (StructureLabel.HL, 97.5, 49)
    assert stop.confirmed_at == up.close_time(50)


def test_risk_015_equal_to_entry_low_is_not_below(up):
    stop = resolve_stop_reference(Side.BUY, 97.5, 98.4, at(up, 51), TICK)
    assert stop is not None and stop.price == 97.0  # L2 97.5 == entry_low -> older L1


def test_risk_015_latest_in_time_not_nearest_in_price(up):
    # at bar 57 the HLs are 97 (bar 45), 97.5 (49), 103 (55); entry_low 104: latest = L3 103
    stop = resolve_stop_reference(Side.BUY, 104.0, 105.0, at(up, 57), TICK)
    assert stop is not None and stop.price == 103.0


def test_risk_001_unconfirmed_hl_is_never_used(up):
    # L3 (pivot bar 55) is confirmed on bar 57: at the close of bar 56 it does not exist
    stop = resolve_stop_reference(Side.BUY, 104.0, 105.0, at(up, 56), TICK)
    assert stop is not None and stop.price == 97.5 and stop.pivot_bar_index == 49


def test_sl_04_stop_pivot_and_protected_pivot_can_differ(up):
    structure = at(up, 60)  # protected HL = L3 103 (designated at H3, bar 60)
    stop = resolve_stop_reference(Side.BUY, 102.7, 103.9, structure, TICK)
    assert stop is not None and stop.price == 97.5  # L3 103 is not below entry_low 102.7
    assert structure.protected_hl is not None and structure.protected_hl.price == 103.0
    assert stop.swing_id != structure.protected_hl.swing_id
    assert stop.protected_id is None


def test_risk_001_no_hl_and_no_protected_below_the_band_rejects(up):
    assert resolve_stop_reference(Side.BUY, 96.9, 98.0, at(up, 51), TICK) is None


def test_risk_001_fallback_to_the_active_protected_hl(up):
    """Unreachable on consistent Dow output (every Protected HL is labeled HL, D-014): tested on
    a hand-modified structure where the HLs carry another label."""
    structure = relabel_hl_as_el(at(up, 51))
    stop = resolve_stop_reference(Side.BUY, 97.4, 98.4, structure, TICK)
    assert stop is not None and stop.source is StopSource.PROTECTED_FALLBACK
    assert stop.price == 97.0 and stop.protected_id == structure.protected_hl.protected_id


def test_risk_001_violated_protected_is_not_a_valid_fallback(up):
    structure = relabel_hl_as_el(at(up, 61))  # protected L3 103 violated on bar 61
    assert structure.protected_hl is not None
    assert structure.protected_hl.status.value == "VIOLATED"
    assert resolve_stop_reference(Side.BUY, 104.0, 105.0, structure, TICK) is None


def test_risk_002_sell_uses_the_latest_confirmed_lh_above_entry_high(down):
    # LHs at bar 51: 103 (bar 45), 102.5 (49). Bid band high 102.725 -> 102.5 is inside
    stop = resolve_stop_reference(Side.SELL, 101.9, 102.725, at(down, 51), TICK)
    assert stop is not None and stop.price == 103.0 and stop.label is StructureLabel.LH
    stop = resolve_stop_reference(Side.SELL, 101.9, 102.4, at(down, 51), TICK)
    assert stop is not None and stop.price == 102.5


# -- RISK-009 opposing levels ----------------------------------------------------------------------


def test_risk_009_buy_resistance_levels_as_of_creation(up):
    levels = opposing_levels(Side.BUY, at(up, 51), 51, 98.4, lookback_bars=300, tick_size=TICK)
    assert [(lv.price, lv.pivot_bar_index) for lv in levels] == [(105.0, 43), (109.0, 47)]
    assert all(lv.kind is PivotKind.HIGH for lv in levels)


def test_risk_009_window_counts_300_completed_bars_ending_at_creation(up):
    # lookback 6 bars ending at bar 51 -> bars 46..51 -> only H1 (bar 47)
    levels = opposing_levels(Side.BUY, at(up, 51), 51, 98.4, lookback_bars=6, tick_size=TICK)
    assert [lv.price for lv in levels] == [109.0]


def test_risk_009_levels_must_be_on_the_opposing_side_and_not_future(up):
    levels = opposing_levels(Side.BUY, at(up, 51), 51, 105.0, lookback_bars=300, tick_size=TICK)
    assert [lv.price for lv in levels] == [109.0]  # 105 is not strictly above 105

    # H2 113 (bar 52) is confirmed on bar 54: absent at bar 53, present at bar 54
    def prices(bar: int) -> list[float]:
        found = opposing_levels(Side.BUY, at(up, bar), bar, 98.4, lookback_bars=300, tick_size=TICK)
        return [x.price for x in found]

    assert 113.0 not in prices(53)
    assert 113.0 in prices(54)


def test_risk_009_sell_support_levels_nearest_first(down):
    levels = opposing_levels(Side.SELL, at(down, 51), 51, 101.9, lookback_bars=300, tick_size=TICK)
    assert [lv.price for lv in levels] == [95.0, 91.0]


# -- RISK-005 / RISK-011 obstacles, RISK-012 extension level ---------------------------------------


def lv(price: float, kind: PivotKind = PivotKind.HIGH, sid: str | None = None) -> OpposingLevel:
    return OpposingLevel(
        swing_id=sid or f"s{price}",
        kind=kind,
        label=StructureLabel.HH,
        price=price,
        pivot_bar_index=1,
        confirmed_at=pd.Timestamp("2026-01-05 10:00", tz="UTC"),
    )


def test_risk_011_obstacle_includes_the_level_exactly_at_tp_2r():
    levels = (lv(103.0), lv(104.0), lv(104.01))
    assert [o.price for o in find_obstacles(Side.BUY, levels, 104.0, TICK)] == [103.0, 104.0]
    low = PivotKind.LOW
    sell = (lv(97.0, low), lv(96.0, low), lv(95.99, low))
    assert [o.price for o in find_obstacles(Side.SELL, sell, 96.0, TICK)] == [97.0, 96.0]


def test_risk_012_extension_level_is_the_first_strictly_beyond_tp_2r():
    levels = (lv(104.0), lv(107.0), lv(106.0))
    assert extension_level(Side.BUY, levels, 104.0, TICK).price == 106.0
    assert extension_level(Side.BUY, (lv(103.0),), 104.0, TICK) is None
    low = PivotKind.LOW
    assert extension_level(Side.SELL, (lv(94.0, low), lv(95.0, low)), 96.0, TICK).price == 95.0


# -- RISK-006 / RISK-012 / RISK-016 targets --------------------------------------------------------

COSTS0 = CostModel(Side.BUY, 0.0, 0.0, 0.0)  # E 100, SL 98 -> risk 2, TP_2R 104, TP_4R 108
KW = {"default_r": 2.0, "max_r": 4.0, "extension_min_r": 2.5, "offset_atr_mult": 0.10}


def targets(levels, atr=1.0, side=Side.BUY, entry=100.0, stop=98.0, costs=COSTS0):
    return plan_targets(side, entry, stop, costs, levels, atr, tick_size=TICK, **KW)


def test_risk_006_default_tp_2r_without_any_level():
    plan = targets(())
    assert (plan.tp_2r, plan.tp_4r, plan.tp, plan.rule) == (104.0, 108.0, 104.0, TargetRule.TP_2R)


def test_risk_012_extend_to_level_minus_offset_when_at_least_2_5r():
    plan = targets((lv(106.0),))  # TP_ext 105.9 -> 5.9 / 2 = 2.95R
    assert (plan.tp_ext, plan.tp, plan.rule) == (105.9, 105.9, TargetRule.TP_EXTENDED)


def test_risk_012_exactly_2_5r_extends():
    plan = targets((lv(105.1),))  # TP_ext 105.0 -> 2.5R exactly
    assert (plan.tp, plan.rule) == (105.0, TargetRule.TP_EXTENDED)


def test_risk_012_below_2_5r_keeps_tp_2r():
    plan = targets((lv(104.8),))  # TP_ext 104.7 -> 2.35R
    assert plan.extension is not None and plan.tp_ext == 104.7
    assert (plan.tp, plan.rule) == (104.0, TargetRule.TP_2R)


def test_risk_006_extension_is_capped_at_4r():
    plan = targets((lv(110.0),))  # TP_ext 109.9 beyond TP_4R 108
    assert (plan.tp, plan.rule) == (108.0, TargetRule.TP_4R_CAP)


def test_risk_016_extended_target_rounds_toward_entry_and_stays_below_l():
    plan = targets((lv(106.005),))  # raw 105.905 -> 105.90 (never beyond L - offset)
    assert plan.tp == 105.9


def test_risk_006_sell_targets_are_symmetric():
    costs = CostModel(Side.SELL, 0.0, 0.0, 0.0)
    low = PivotKind.LOW
    plan = targets((lv(94.0, low),), side=Side.SELL, entry=100.0, stop=102.0, costs=costs)
    assert (plan.tp_2r, plan.tp_4r) == (96.0, 92.0)
    assert (plan.tp, plan.rule) == (94.1, TargetRule.TP_EXTENDED)
    plan = targets((lv(90.0, low),), side=Side.SELL, entry=100.0, stop=102.0, costs=costs)
    assert (plan.tp, plan.rule) == (92.0, TargetRule.TP_4R_CAP)


def test_risk_011_minor_pivots_never_become_levels():
    """A MINOR high (bar 50, high 105.1) is invisible to Dow and therefore to RISK-009/011."""
    from entry_fixtures import entry_run, h4_case, scenario_e

    case = dataclasses.replace(scenario_e(), minor_specs=[("H", 50, 51)])
    run = entry_run(case, h4_case())
    assert any(p.price == 105.1 for p in run.swing.minor.pivots)
    levels = opposing_levels(Side.BUY, at(run, 51), 51, 98.4, lookback_bars=300, tick_size=TICK)
    assert [x.price for x in levels] == [105.0, 109.0]
