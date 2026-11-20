"""Prompt #14 review of the Risk Engine: regressions and deep boundary tests.

R1 (P1): a quote touch observed after newer H1 bars had closed was assessed on the old state
(scenario E: quote 50 h after bar 51, 17 closed bars later incl. the TRANSITION bar 61, was
VALID). Now ``touch_state_stale`` (RISK-008 stale structural reference, ENTRY-007, D-017 (i)).

Boundaries with hand values (``risk_fixtures`` docstring for the base numbers): stop exactly
4 ATR vs one tick beyond, confluence members created on different bars (RISK-018), tick 0.1
(GEN-02), weekend between the state close and the quote, corrupted spread, missing H4
direction, monotonic cost / target invariants, bar-by-bar Entry replay = batch, plans as
leverage inputs, input contracts that refuse invalid metadata or bands.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from dow_fixtures import UPDATED
from entry_fixtures import SETTINGS as ENTRY_SETTINGS
from entry_fixtures import entry_run, h4_case, scenario_e, series_with_spread, up_run
from gold_forecast.market_data.models import PriceSource, SymbolSpecification
from gold_forecast.strategy.dow import analyze_dow
from gold_forecast.strategy.entry import EntryEngine, replay_bar_touches
from gold_forecast.strategy.risk import (
    CostModel,
    LeverageSettings,
    PricePurpose,
    RejectReason,
    RiskStatus,
    TargetRule,
    compute_futures_leverage,
    gross_rr,
    meets_ratio,
    plan_targets,
    round_for,
)
from gold_forecast.strategy.trendline import Side, TrendlineSettings, analyze_trendlines
from risk_fixtures import buy_confluence, engine, quote_touches, sell_confluence
from test_risk_levels import KW, lv
from trendline_fixtures import padded, transition_case

R = RejectReason


@pytest.fixture(scope="module")
def up():
    return up_run()


@pytest.fixture(scope="module")
def weekend():
    """Scenario E padded by 98 flat bars: case bar 51 becomes bar 109, the last bar of Friday
    (closes 2026-01-16 21:00 UTC); the next bar opens Sunday 23:00."""
    return entry_run(padded(transition_case(), 98), h4_case())


# -- R1: stale touch state --------------------------------------------------------------------


def test_r1_quote_after_newer_closed_bars_is_stale(up):
    (touch,) = quote_touches(up, 51, 97.8, minutes=60 * 50)  # bars 52..68 closed meanwhile
    plan = engine(up).assess(touch)
    assert R.STALE_TOUCH_STATE.value in plan.reject_reasons
    assert plan.status is RiskStatus.REJECTED
    assert any("latest_closed_bar_before_window=68" in n for n in plan.notes)


def test_r1_quote_at_the_exact_close_of_the_next_bar_is_stale(up):
    state_close = up.close_time(51)
    (touch,) = quote_touches(up, 51, 97.8, minutes=60)  # = close of bar 52
    assert touch.observed_at == up.close_time(52) == state_close + pd.Timedelta(hours=1)
    assert R.STALE_TOUCH_STATE.value in engine(up).assess(touch).reject_reasons


def test_r1_quote_inside_the_forming_bar_is_not_stale(up):
    (touch,) = quote_touches(up, 51, 97.8, minutes=59)
    assert engine(up).assess(touch).status is RiskStatus.VALID


def test_r1_closed_bar_touches_are_read_on_the_bar_before_them(up):
    replay = replay_bar_touches(up.res, up.series, up.spec)
    plans = engine(up).assess_many(replay.events)
    assert all(R.STALE_TOUCH_STATE.value not in p.reject_reasons for p in plans)


def test_r1_weekend_between_state_and_quote_is_not_stale(weekend):
    times = weekend.case.times()
    assert times[110] - times[109] == pd.Timedelta(days=2, hours=3)
    (touch,) = quote_touches(weekend, 109, 97.8, minutes=60 * 40)  # Sunday 13:00
    plan = engine(weekend).assess(touch)
    assert plan.status is RiskStatus.VALID
    assert plan.structure_as_of == weekend.close_time(109)
    assert (plan.sl_price, plan.tp_price) == (96.52, 104.6)  # same hand values as bar 51
    (late,) = quote_touches(weekend, 109, 97.8, minutes=60 * 52)  # Monday after bar 110
    assert R.STALE_TOUCH_STATE.value in engine(weekend).assess(late).reject_reasons


# -- RISK-008 stop distance boundary ---------------------------------------------------------


def with_atr(res, atr: float):
    """Candidates with a hand ATR14 (frozen value injected for the boundary)."""
    return dataclasses.replace(
        res, candidates=tuple(dataclasses.replace(c, atr14=atr) for c in res.candidates)
    )


@pytest.mark.parametrize(
    ("atr", "too_far"),
    [
        (2.3075, False),  # SL floor(97.5 - 0.576875) = 96.92, distance 9.23 = 4 * 2.3075
        (2.305, True),  # same SL and distance 9.23, limit 9.22: one tick beyond
    ],
)
def test_risk_008_stop_exactly_4_atr_passes_one_tick_beyond_rejects(up, atr, too_far):
    touch = replay_bar_touches(up.res, up.series, up.spec).events[1]  # E = 106.15
    plan = engine(up, entry_run=with_atr(up.res, atr)).assess(touch)
    assert plan.sl_price == 96.92 and plan.sl_distance == pytest.approx(9.23)
    assert (R.SL_TOO_FAR.value in plan.reject_reasons) is too_far
    assert R.SPREAD_TOO_WIDE.value not in plan.reject_reasons  # 0.30 <= 0.15 * ATR


# -- RISK-018 members created on different bars ------------------------------------------------


def test_risk_018_reference_is_the_member_created_last(up):
    """CZ 2/3 (bar 54) n retest L3 (bar 57) at the close of bar 57."""
    (touch,) = [t for t in quote_touches(up, 57, 103.0) if len(t.candidate_ids) == 2]
    created = {up.res.candidate(c).created_bar_index: c for c in touch.candidate_ids}
    assert sorted(created) == [54, 57]
    plan = engine(up).assess(touch)
    assert plan.reference_candidate_id == created[57]
    assert plan.setup_created_at == up.close_time(57)
    assert plan.atr14 == pytest.approx(up.res.candidate(created[57]).atr14)  # 4.1286, not 4.55
    assert plan.sl_buffer == pytest.approx(0.25 * plan.atr14)
    assert plan.sl_price == 96.46  # floor(97.5 - 1.03214)


# -- GEN-02 other tick size ------------------------------------------------------------------


def test_gen_02_tick_0_1_hand_values():
    run = entry_run(scenario_e(tick=0.1), h4_case())
    _, touch = buy_confluence(run)
    plan = engine(run).assess(touch)
    assert plan.tick_size == 0.1 and plan.slippage_per_side == pytest.approx(0.1)
    assert plan.sl_price == 96.5  # floor_0.1(96.5214)
    assert plan.risk_net == pytest.approx(98.4 - 96.5 + 0.2)  # 2.1
    assert plan.tp_2r_price == pytest.approx(102.8)  # 98.4 + 0.2 + 4.2 (on the grid)
    assert plan.tp_price == pytest.approx(104.6)  # floor_0.1(105 - 0.3914)
    assert plan.tp_rule is TargetRule.TP_EXTENDED
    assert plan.rr_net == pytest.approx((104.6 - 98.4 - 0.2) / 2.1)


# -- corrupted / missing inputs ---------------------------------------------------------------


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.1])
def test_risk_008_corrupted_touch_spread_is_rejected(bad):
    run, touch = buy_confluence()
    plan = engine(run).assess(dataclasses.replace(touch, spread_used=bad))
    assert plan.reject_reasons[0] == R.SPREAD_INVALID.value
    assert plan.sl_price is None


def test_entry_006_missing_h4_direction_at_the_touch_state_rejects():
    """H4 UNAVAILABLE at the state bar (record injected) -> no alignment, never a default."""
    run, touch = buy_confluence()
    records = list(run.res.bar_records)
    records[51] = dataclasses.replace(records[51], h4_trend=None, h4_as_of=None)
    res = dataclasses.replace(run.res, bar_records=tuple(records))
    plan = engine(run, entry_run=res).assess(touch)
    assert R.DOW_NOT_ALIGNED.value in plan.reject_reasons


@pytest.mark.parametrize("tick", [0.0, -0.01, float("nan")])
def test_risk_008_invalid_tick_size_metadata_cannot_be_built(tick):
    with pytest.raises(ValueError):
        SymbolSpecification(
            symbol="XAUUSD",
            broker_server="demo",
            digits=2,
            point=0.01,
            trade_tick_size=tick,
            price_source=PriceSource.BID,
            retrieved_at=pd.Timestamp("2026-01-01", tz="UTC"),
        )


def test_spec_with_another_tick_size_blocks_the_engine():
    run, touch = buy_confluence()
    spec = dataclasses.replace(run.spec, trade_tick_size=0.1)
    eng = engine(run, spec=spec)
    assert eng.is_blocked and eng.input_problems[0].startswith("tick_size_mismatch")
    assert eng.assess(touch).reject_reasons == (R.INPUTS_INCONSISTENT.value,)


def test_inverted_touch_band_cannot_be_built():
    _, touch = buy_confluence()
    with pytest.raises(ValueError):
        dataclasses.replace(touch, entry_low=touch.entry_high + 1.0)


# -- invariants (deterministic grids, not random) -----------------------------------------------


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_invariant_more_costs_never_improve_net_rr(side):
    entry, stop = (100.0, 98.0) if side is Side.BUY else (100.0, 102.0)
    target = 106.0 if side is Side.BUY else 94.0

    def rr(slip: float, rate: float) -> float:
        costs = CostModel(side, slip, rate, rate)
        return costs.reward(entry, target) / costs.risk(entry, stop)

    slips, rates = (0.0, 0.01, 0.05, 0.1), (0.0, 0.0001, 0.0005, 0.001)
    for slip in slips:
        values = [rr(slip, r) for r in rates]
        assert values == sorted(values, reverse=True)  # more fee -> lower net R:R
    for rate in rates:
        values = [rr(sl, rate) for sl in slips]
        assert values == sorted(values, reverse=True)  # more slippage -> lower net R:R
    assert rr(0.0, 0.0) == pytest.approx(3.0)  # no cost = gross 6 / 2


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_invariant_farther_target_never_reduces_gross_reward(side):
    entry, stop = (100.0, 98.0) if side is Side.BUY else (100.0, 102.0)
    step = 0.5 if side is Side.BUY else -0.5
    targets = [entry + step * k for k in range(1, 12)]
    rrs = [gross_rr(side, entry, stop, t) for t in targets]
    assert rrs == sorted(rrs)


def test_invariant_rounded_targets_keep_the_order_sl_entry_tp():
    """Off-grid entries (correction fractions) keep SL < E < TP_2R <= TP <= TP_4R after rounding."""
    for entry in (103.56666666, 105.85, 101.00333, 98.4):
        stop = round_for(Side.BUY, PricePurpose.STOP, entry - 3.123456, 0.01)
        costs = CostModel(Side.BUY, 0.01, 0.0, 0.0)
        plan = plan_targets(
            Side.BUY, entry, stop, costs, (lv(entry + 20),), 1.0, tick_size=0.01, **KW
        )
        assert stop < entry < plan.tp_2r <= plan.tp <= plan.tp_4r
        assert meets_ratio(costs.reward(entry, plan.tp_2r), costs.risk(entry, stop), 2.0, 0.01)


def test_tp_ext_equal_to_tp_4r_is_extended_not_capped():
    costs = CostModel(Side.BUY, 0.0, 0.0, 0.0)  # E 100, SL 98: TP_4R = 108
    plan = plan_targets(Side.BUY, 100.0, 98.0, costs, (lv(108.1),), 1.0, tick_size=0.01, **KW)
    assert (plan.tp, plan.tp_4r, plan.rule) == (108.0, 108.0, TargetRule.TP_EXTENDED)


# -- replay: bar-by-bar Entry = batch -----------------------------------------------------------


def test_bar_by_bar_entry_replay_gives_the_same_plans_as_batch(up):
    eng_entry = EntryEngine(settings=ENTRY_SETTINGS)
    for cut in range(45, len(up.case.rows) + 1):
        case = up.case.truncated(cut)
        series = series_with_spread(case, 30)
        swing = case.swing(series)
        dow = analyze_dow(series, swing, settings=UPDATED, swing_settings=case.swing_settings)
        tl = analyze_trendlines(series, swing, dow, settings=TrendlineSettings())
        step = eng_entry.update(series, swing, dow, tl, up.h4, up.spec)
    assert not step.is_blocked
    batch = replay_bar_touches(up.res, up.series, up.spec).events
    incremental = replay_bar_touches(step, up.series, up.spec).events
    assert batch == incremental
    a = engine(up).assess_many(batch)
    b = engine(up, entry_run=step).assess_many(incremental)
    assert [p.to_dict() for p in a] == [p.to_dict() for p in b]


# -- Context 08 readiness: plans are valid leverage inputs --------------------------------------


def test_valid_plans_are_usable_by_the_leverage_function_without_recomputation():
    settings = LeverageSettings("binance_futures", "XAUUSDT", 5.0, 5.0)
    for run, touch in (buy_confluence(), sell_confluence()):
        plan = engine(run).assess(touch)
        assert plan.is_valid
        lev = compute_futures_leverage(
            plan.side,
            plan.worst_entry,
            plan.sl_price,
            settings=settings,
            computed_at=plan.computed_at,
        )
        # margin = target loss -> entry / |entry - SL| (LEV-002); entry price choice is Q-099
        expected = plan.worst_entry / abs(plan.worst_entry - plan.sl_price)
        assert lev.leverage_theoretical == pytest.approx(expected)


# -- R2: plan id covers the Dow / Swing configuration ---------------------------------------------


def test_r2_another_dow_configuration_gives_another_plan_id():
    from dow_fixtures import PRIOR
    from gold_forecast.strategy.entry import analyze_entries

    run, touch = buy_confluence()
    case = scenario_e()
    series = series_with_spread(case, 30)
    swing = case.swing(series)
    dow = analyze_dow(series, swing, settings=PRIOR, swing_settings=case.swing_settings)
    tl = analyze_trendlines(series, swing, dow, settings=TrendlineSettings())
    res = analyze_entries(series, swing, dow, tl, run.h4, run.spec, settings=ENTRY_SETTINGS)
    a = engine(run).assess(touch)
    b = engine(run, entry_run=res, dow_run=dow).assess(touch)
    assert a.dow_config_hash != b.dow_config_hash
    assert a.plan_id != b.plan_id
    assert engine(run).assess(touch).plan_id == a.plan_id  # still deterministic


# -- R3: the Entry run must come from the given Dow run ---------------------------------------


def test_r3_dow_run_with_other_parameters_than_the_entry_run_blocks():
    from dow_fixtures import PRIOR

    run, touch = buy_confluence()
    case = scenario_e()
    series = series_with_spread(case, 30)
    other = analyze_dow(
        series, case.swing(series), settings=PRIOR, swing_settings=case.swing_settings
    )
    eng = engine(run, dow_run=other)  # same bars, same chain, other Dow configuration
    assert eng.is_blocked and "entry_dow_params_mismatch" in eng.input_problems
    assert eng.assess(touch).reject_reasons == (R.INPUTS_INCONSISTENT.value,)
