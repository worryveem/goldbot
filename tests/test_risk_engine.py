"""Risk Engine on the real Entry / Dow layers (RISK-001...018, SL-04, TP-01...04, ENTRY-005).

Hand values: ``risk_fixtures`` module docstring (scenario E, BUY confluence at bar 51 and its
SELL mirror). Every touch comes from the real Entry touch layer (hand quote or closed-bar
replay); nothing is random.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from entry_fixtures import down_run, entry_run, h4_case, scenario_w, up_run
from gold_forecast.strategy.entry import alertable_zones, replay_bar_touches
from gold_forecast.strategy.risk import (
    PreEntryHit,
    RejectReason,
    RiskStatus,
    StopSource,
    TargetRule,
    assess_risk,
)
from gold_forecast.strategy.trendline import Side
from risk_fixtures import (
    CONFIG,
    ZERO_FEES,
    buy_confluence,
    engine,
    fees,
    quote_touches,
    sell_confluence,
)

R = RejectReason


@pytest.fixture(scope="module")
def up():
    return up_run()


@pytest.fixture(scope="module")
def down():
    return down_run()


@pytest.fixture(scope="module")
def buy(up):
    run, touch = buy_confluence(up)
    return run, touch, engine(run).assess(touch)


@pytest.fixture(scope="module")
def sell(down):
    run, touch = sell_confluence(down)
    return run, touch, engine(run).assess(touch)


# -- hand-computed VALID plans ---------------------------------------------------------------


def test_risk_buy_confluence_hand_values(buy):
    run, touch, plan = buy
    assert plan.status is RiskStatus.VALID and plan.reject_reasons == ()
    assert [s for s in plan.sources] == ["TRENDLINE_INTERACTION", "HL_LH_RETEST"]
    assert (plan.entry_low, plan.entry_high) == pytest.approx((97.575, 98.4))
    assert plan.worst_entry == pytest.approx(98.4)  # RISK-003
    assert plan.stop.source is StopSource.STRUCTURAL and plan.stop.price == 97.5  # RISK-015
    assert plan.sl_buffer == pytest.approx(0.25 * plan.atr14)  # RISK-001
    assert plan.atr14 == pytest.approx(3.9142857142857)
    assert plan.sl_price == 96.52  # RISK-016: floor(96.5214)
    assert plan.risk_gross == pytest.approx(1.88)
    assert plan.risk_net == pytest.approx(1.90)  # + 1 tick slippage per side (RISK-007)
    assert plan.tp_2r_price == 102.22 and plan.obstacles == ()
    assert [lv.price for lv in plan.opposing_levels] == [105.0, 109.0]  # RISK-009
    assert plan.extension_level.price == 105.0  # RISK-012
    assert (plan.tp_ext_price, plan.tp_4r_price) == (104.6, 106.02)
    assert (plan.tp_price, plan.tp_rule) == (104.6, TargetRule.TP_EXTENDED)
    assert plan.rr_net == pytest.approx(6.18 / 1.90)
    assert plan.rr_gross == pytest.approx(6.2 / 1.88)
    assert plan.sl_price < plan.entry_low <= plan.entry_high < plan.tp_price
    assert plan.computed_at == touch.observed_at and plan.structure_as_of == run.close_time(51)
    assert plan.setup_created_at == run.close_time(51)
    assert plan.alerts_enabled is False


def test_risk_002_sell_confluence_hand_values(sell):
    _, _, plan = sell
    assert plan.status is RiskStatus.VALID
    assert (plan.entry_low, plan.entry_high) == pytest.approx((101.9, 102.725))
    assert plan.worst_entry == pytest.approx(101.9)  # RISK-003: SELL entry_low
    assert plan.stop.price == 103.0  # LH 102.5 lies inside the Bid band
    assert plan.sl_price == 103.98  # ceil(103.9786)
    assert plan.risk_net == pytest.approx(2.10)
    assert plan.tp_2r_price == 97.68
    assert (plan.tp_price, plan.tp_rule) == (95.4, TargetRule.TP_EXTENDED)
    assert plan.tp_4r_price == 93.48
    assert plan.rr_net == pytest.approx(6.48 / 2.10)
    assert plan.tp_price < plan.entry_low <= plan.entry_high < plan.sl_price


def test_risk_014_fee_rate_changes_net_values_by_hand_formula(up):
    run, touch = buy_confluence(up)
    r, s, e, sl = 0.001, 0.01, 98.4, 96.52
    plan = engine(run, fees(r)).assess(touch)
    e_eff = e + s + r * e
    risk = e_eff - (sl * (1 - r) - s)
    assert plan.status is RiskStatus.VALID and plan.cost_model_complete
    assert plan.risk_net == pytest.approx(risk)
    assert plan.tp_2r_price == 102.82  # ceil((e_eff + s + 2 risk) / (1 - r)) = ceil(102.8110)
    assert plan.tp_price == 104.6
    reward = 104.6 * (1 - r) - s - e_eff
    assert plan.rr_net == pytest.approx(reward / risk)
    assert plan.rr_net_excl_fees == pytest.approx(6.18 / 1.90)
    assert plan.fee_entry_rate == plan.fee_exit_rate == r


# -- RISK-007 / RISK-014: absent fee data --------------------------------------------------------


def test_risk_014_repository_config_rejects_with_cost_model_incomplete(up):
    run, touch = buy_confluence(up)
    plan = engine(run, CONFIG).assess(touch)
    assert CONFIG.fees is None
    assert plan.status is RiskStatus.REJECTED
    assert plan.reject_reasons == (R.COST_MODEL_INCOMPLETE.value,)
    assert plan.rr_net is None and plan.risk_net is None and not plan.cost_model_complete
    assert plan.rr_net_excl_fees == pytest.approx(6.18 / 1.90)  # audit value only
    assert plan.tp_price == 104.6


# -- spread / ATR / duplicates (RISK-008) --------------------------------------------------------


def test_risk_008_spread_above_0_15_atr_rejects(up):
    (touch,) = quote_touches(up, 51, 97.8, spread=0.7)  # 0.7 > 0.15 * 3.914 = 0.587
    plan = engine(up).assess(touch)
    assert R.SPREAD_TOO_WIDE.value in plan.reject_reasons
    assert plan.spread == pytest.approx(0.7)
    assert plan.sl_buffer == pytest.approx(0.25 * plan.atr14)  # live spread used (RISK-013)


def test_risk_015_live_spread_moves_entry_low_onto_the_hl(up):
    (touch,) = quote_touches(up, 51, 97.8, spread=0.225)  # Ask band low = 97.275+0.225 = 97.5
    plan = engine(up).assess(touch)
    assert plan.entry_low == pytest.approx(97.5)
    assert plan.stop.price == 97.0  # L2 97.5 is not strictly below -> older L1
    assert plan.sl_price == 96.02  # floor(97 - 0.978571)


def test_risk_008_duplicate_setup_rejects(buy, up):
    run, touch, _ = buy
    eng = engine(run)
    for key in (touch.zone_id, touch.touch_event_id, touch.candidate_ids[0]):
        plan = eng.assess(touch, alerted=frozenset({key}))
        assert R.DUPLICATE_SETUP.value in plan.reject_reasons


def with_atr(run, atr: float):
    """Entry run whose candidates carry a hand ATR14 (frozen value injected for the test)."""
    cands = tuple(dataclasses.replace(c, atr14=atr) for c in run.res.candidates)
    return dataclasses.replace(run.res, candidates=cands)


def test_risk_008_stop_beyond_4_atr_rejects_and_spread_at_limit_passes(up):
    replay = replay_bar_touches(up.res, up.series, up.spec)
    touch = replay.events[1]  # bar 55, 1/2 zone of leg 2, E = 106.15
    res = with_atr(up, 2.0)  # buffer 0.5 -> SL 97.0, distance 9.15 > 8.0; spread 0.30 = 0.30
    plan = engine(up, entry_run=res).assess(touch)
    assert plan.sl_price == 97.0 and plan.sl_distance == pytest.approx(9.15)
    assert R.SL_TOO_FAR.value in plan.reject_reasons
    assert R.SPREAD_TOO_WIDE.value not in plan.reject_reasons  # equal to 0.15 ATR is allowed


def corrupted_atr(res, bad: float):
    """Candidates whose ATR14 was corrupted behind the contract (simulated memory damage)."""
    out = []
    for c in res.candidates:
        copy = dataclasses.replace(c)
        object.__setattr__(copy, "atr14", bad)
        out.append(copy)
    return dataclasses.replace(res, candidates=tuple(out))


@pytest.mark.parametrize("bad", [float("nan"), 0.0, -1.0])
def test_risk_008_invalid_atr_cannot_enter_and_is_rejected_if_corrupted(up, bad):
    with pytest.raises(ValueError):  # the Entry contract refuses it (SWING-020)
        dataclasses.replace(up.res.candidates[0], atr14=bad)
    run = entry_run(up.case.truncated(54), h4_case())  # bars 0..53: bar-51 members still ACTIVE
    _, touch = buy_confluence(run)
    plan = engine(run, entry_run=corrupted_atr(run.res, bad)).assess(touch)
    assert plan.reject_reasons[0] == R.ATR_INVALID.value
    assert plan.sl_price is None and plan.tp_price is None


def test_corrupted_candidate_record_fails_closed_instead_of_crashing(buy):
    run, touch, _ = buy  # members end on bar 54 -> their past version is rebuilt and refused
    plan = engine(run, entry_run=corrupted_atr(run.res, float("nan"))).assess(touch)
    assert plan.reject_reasons == (R.INPUTS_INCONSISTENT.value,)
    assert any(n.startswith("candidate_invalid") for n in plan.notes)


# -- RISK-005 / RISK-011: obstacles before 2R, all three sources ---------------------------------


def test_risk_005_obstacles_before_2r_reject_every_replayed_touch(up):
    replay = replay_bar_touches(up.res, up.series, up.spec)
    plans = engine(up).assess_many(replay.events)
    assert [p.reject_reasons for p in plans] == [(R.OBSTACLE_BEFORE_2R.value,)] * 5
    first = plans[0]  # bar 55, 2/3 zone of leg 2: E = 103.5667, SL 96.36, TP_2R 118.04
    assert first.sl_price == 96.36 and first.tp_2r_price == 118.04
    assert [o.price for o in first.obstacles] == [105.0, 109.0, 113.0]
    assert first.tp_price is not None  # target kept for audit; the setup is rejected


def test_all_three_entry_sources_go_through_the_same_filters(up, buy):
    replay = replay_bar_touches(up.res, up.series, up.spec)
    plans = [*engine(up).assess_many(replay.events), buy[2]]
    seen = {s for p in plans for s in p.sources}
    assert seen == {"TRENDLINE_INTERACTION", "CORRECTION_ZONE", "HL_LH_RETEST"}
    retest = next(p for p in plans if p.sources == ("HL_LH_RETEST",))
    assert retest.stop.price == 97.5 and retest.protected_id is not None  # SL-04 at bar 61


# -- ENTRY-005 / RISK-017 ------------------------------------------------------------------------


def test_entry_005_tp_reached_by_a_closed_bar_before_the_touch_rejects(up):
    (touch,) = quote_touches(up, 52, 97.8)  # confluence at bar 53: TL [97.4, 98.6] n retest
    plan = engine(up).assess(touch)
    assert plan.tp_price == 104.6 and plan.sl_price == 96.52
    assert plan.reject_reasons == (R.SL_TP_REACHED_BEFORE_ENTRY.value,)
    assert plan.pre_entry_hit is PreEntryHit.TP  # bar 52 high 113 >= 104.6
    assert plan.pre_entry_hit_bar_time == up.case.times()[52]


def test_entry_005_sell_mirror_checks_the_ask_side(down):
    (touch,) = quote_touches(down, 52, 102.2)
    plan = engine(down).assess(touch)
    assert plan.pre_entry_hit is PreEntryHit.TP  # bar 52 low 87 + 0.30 <= 95.40
    assert R.SL_TP_REACHED_BEFORE_ENTRY.value in plan.reject_reasons


# -- candidate life cycle / Dow alignment (RISK-008, ENTRY-006, DOW-21) ---------------------------


def moved(touch, run, bar: int):
    """The same touch replayed late against the state of ``bar`` (stale input)."""
    t = run.close_time(bar)
    seen = t + pd.Timedelta(minutes=5)
    return dataclasses.replace(
        touch, state_as_of=t, window_start=seen, window_end=seen, observed_at=seen
    )


def test_risk_008_touch_of_a_cancelled_candidate_rejects(buy):
    run, touch, _ = buy
    plan = engine(run).assess(moved(touch, run, 54))  # leg replaced on bar 54
    assert R.CANDIDATE_NOT_ACTIVE.value in plan.reject_reasons


def test_risk_008_touch_of_an_expired_candidate_rejects():
    run = entry_run(scenario_w(), h4_case())
    expired = [c for c in run.res.candidates if c.status.value == "EXPIRED"]
    assert expired, "scenario W lets its zones expire after 12 H1 bars"
    cand = expired[0]
    state = run.res.state_at(run.close_time(cand.created_bar_index))
    zone = next(z for z in alertable_zones(state) if cand.candidate_id in z.candidate_ids)
    bid = zone.analysis_low
    (touch,) = [
        t for t in quote_touches(run, cand.created_bar_index, bid) if t.zone_id == zone.zone_id
    ]
    plan = engine(run).assess(moved(touch, run, cand.ended_bar_index))
    assert R.CANDIDATE_NOT_ACTIVE.value in plan.reject_reasons


def test_dow_21_transition_rejects(buy):
    run, touch, _ = buy
    plan = engine(run).assess(moved(touch, run, 61))  # bar 61: UP -> TRANSITION
    assert R.DOW_NOT_ALIGNED.value in plan.reject_reasons
    assert plan.status is RiskStatus.REJECTED


# -- fail closed on inconsistent input ------------------------------------------------------------


def test_inputs_from_another_series_block_every_plan(buy, down):
    run, touch, _ = buy
    eng = engine(run, dow_run=down.dow)
    assert eng.is_blocked
    plan = eng.assess(touch)
    assert plan.reject_reasons == (R.INPUTS_INCONSISTENT.value,)
    assert any("series_mismatch" in n or "symbol" in n for n in plan.notes)


def test_series_ahead_of_the_runs_blocks(buy, up):
    run, touch, _ = buy
    longer = entry_run(up.case, h4_case()).series  # same bars
    assert not engine(run, h1_series=longer).is_blocked
    cut = dataclasses.replace(run.series, frame=run.series.frame.iloc[:-1])
    assert "bars_processed_mismatch" in engine(run, h1_series=cut).input_problems[0]


def test_touch_band_not_matching_its_zone_is_refused(buy):
    run, touch, _ = buy
    bad = dataclasses.replace(touch, entry_high=touch.entry_high + 0.5)
    plan = engine(run).assess(bad)
    assert plan.reject_reasons == (R.INPUTS_INCONSISTENT.value,)
    assert "touch_band_inconsistent" in plan.notes


def test_unknown_candidate_is_refused(buy):
    run, touch, _ = buy
    plan = engine(run).assess(dataclasses.replace(touch, candidate_ids=("ent_unknown",)))
    assert plan.reject_reasons == (R.CANDIDATE_UNKNOWN.value,)


def test_touch_state_that_is_not_a_processed_bar_is_refused(buy):
    run, touch, _ = buy
    t = run.close_time(51) + pd.Timedelta(minutes=1)
    bad = dataclasses.replace(touch, state_as_of=t)
    plan = engine(run).assess(bad)
    assert "touch_state_not_a_processed_bar" in plan.notes


# -- RISK-018 confluence reference ----------------------------------------------------------------


def test_risk_018_confluence_reference_is_the_latest_created_member(buy):
    run, touch, plan = buy
    members = [run.res.candidate(c) for c in touch.candidate_ids]
    assert len({m.created_bar_index for m in members}) == 1  # same bar: source order decides
    assert plan.reference_candidate_id == members[0].candidate_id  # TRENDLINE first (ENTRY-004)


def test_assess_risk_one_shot_equals_engine(buy):
    run, touch, plan = buy
    again = assess_risk(
        touch,
        entry_run=run.res,
        dow_run=run.dow,
        h1_series=run.series,
        spec=run.spec,
        settings=ZERO_FEES,
    )
    assert again == plan and again.to_dict() == plan.to_dict()
    assert plan.side is Side.BUY
