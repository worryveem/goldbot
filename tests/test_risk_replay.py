"""Replay / restart / no look-ahead of the Risk Engine (ENG-31, SWING-014, RISK-009, RISK-017).

- A plan built on runs cut at the touch equals the plan built on the full history (no future
  bar, pivot or level enters an assessment).
- Same inputs -> same plan (deterministic id and content); restarting the Entry Engine from a
  JSON snapshot gives the same plans as the batch run.
- Assessing never modifies the Entry / Dow results; plans are immutable.
- Real bars only across data gaps (no fabricated bar); a quote read on an old state is refused.
"""

from __future__ import annotations

import dataclasses

import pytest

from dow_fixtures import UPDATED
from entry_fixtures import SETTINGS as ENTRY_SETTINGS
from entry_fixtures import entry_run, h4_case, scenario_e, series_with_spread, up_run
from gold_forecast.strategy.dow import analyze_dow
from gold_forecast.strategy.entry import EntryEngine, EntrySnapshot, replay_bar_touches
from gold_forecast.strategy.risk import RiskStatus
from gold_forecast.strategy.trendline import TrendlineSettings, analyze_trendlines
from risk_fixtures import buy_confluence, engine, quote_touches


@pytest.fixture(scope="module")
def up():
    return up_run()


def layers(case):
    series = series_with_spread(case, 30)
    swing = case.swing(series)
    dow = analyze_dow(series, swing, settings=UPDATED, swing_settings=case.swing_settings)
    tl = analyze_trendlines(series, swing, dow, settings=TrendlineSettings())
    return series, swing, dow, tl


@pytest.mark.parametrize(("cut", "state_bar"), [(52, 51), (53, 52), (60, 51)])
def test_eng_31_plan_on_data_cut_at_the_touch_equals_full_history(up, cut, state_bar):
    """``cut`` closed bars (0 .. cut-1) are enough for a touch read on ``state_bar``."""
    short = entry_run(up.case.truncated(cut), h4_case())
    (t_short,) = quote_touches(short, state_bar, 97.8)
    (t_full,) = quote_touches(up, state_bar, 97.8)
    assert t_short == t_full
    p_short = engine(short).assess(t_short)
    p_full = engine(up).assess(t_full)
    assert p_short.to_dict() == p_full.to_dict()


def test_risk_009_levels_confirmed_after_creation_never_enter(up):
    _, touch = buy_confluence(up)
    plan = engine(up).assess(touch)
    # H2 113 (confirmed bar 54) exists in the full run but after the setup creation (bar 51)
    assert 113.0 not in [lv.price for lv in plan.opposing_levels]
    assert all(lv.confirmed_at <= plan.setup_created_at for lv in plan.opposing_levels)
    assert plan.stop.confirmed_at <= plan.structure_as_of


def test_determinism_same_inputs_same_plan(up):
    _, touch = buy_confluence(up)
    a = engine(up).assess(touch)
    b = engine(up).assess(touch)
    c = engine(entry_run(scenario_e(), h4_case())).assess(touch)  # everything rebuilt
    assert a == b == c
    assert a.plan_id == b.plan_id and a.plan_id.startswith("risk_")


@pytest.mark.parametrize("cut", [52, 55, 58])
def test_restart_from_entry_json_snapshot_gives_the_same_plans(up, cut):
    first = EntryEngine(settings=ENTRY_SETTINGS)
    first.update(*layers(up.case.truncated(cut)), up.h4, up.spec)
    restarted = EntryEngine(
        settings=ENTRY_SETTINGS, snapshot=EntrySnapshot.from_json(first.snapshot.to_json())
    )
    res = restarted.update(up.series, up.swing, up.dow, up.tl, up.h4, up.spec)
    assert not res.is_blocked
    replay_batch = replay_bar_touches(up.res, up.series, up.spec)
    replay_restart = replay_bar_touches(res, up.series, up.spec)
    assert replay_batch.events == replay_restart.events
    batch = engine(up).assess_many(replay_batch.events)
    after = engine(up, entry_run=res).assess_many(replay_restart.events)
    assert [p.to_dict() for p in batch] == [p.to_dict() for p in after]


def test_assessing_never_modifies_the_earlier_layers(up):
    before = ([c.to_dict() for c in up.res.candidates], up.res.events, up.dow.labeled_swings)
    _, touch = buy_confluence(up)
    plan = engine(up).assess(touch)
    engine(up).assess_many(replay_bar_touches(up.res, up.series, up.spec).events)
    after = ([c.to_dict() for c in up.res.candidates], up.res.events, up.dow.labeled_swings)
    assert before == after
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.tp_price = 1.0  # type: ignore[misc]


def test_swing_011_gap_without_fabricated_bars(up):
    """Missing broker slots 56..59: the risk check walks real bars only and stays unblocked."""
    case = dataclasses.replace(scenario_e(), skip=(56, 57, 58, 59))
    run = entry_run(case, h4_case(), detect_gaps=True)
    eng = engine(run)
    assert not eng.is_blocked
    assert len(eng._open_times) == run.res.bars_processed == len(case.rows)
    plans = eng.assess_many(replay_bar_touches(run.res, run.series, run.spec).events)
    assert plans and all(p.status is RiskStatus.REJECTED for p in plans)
    assert plans == eng.assess_many(replay_bar_touches(run.res, run.series, run.spec).events)


def test_quote_long_after_the_state_close_never_uses_the_old_state():
    """A quote 50 h after bar 51 (17 H1 bars closed meanwhile - no weekend in this calendar)
    is never assessed as VALID on the bar-51 state (Prompt #14 R1, ENTRY-007). Prompt #13
    expected VALID here (TEST_BUG); a real weekend is in ``test_risk_review.py``."""
    run, _ = buy_confluence()
    (touch,) = quote_touches(run, 51, 97.8, minutes=60 * 50)  # 50 h later
    plan = engine(run).assess(touch)
    assert plan.structure_as_of == run.close_time(51)
    assert plan.computed_at > plan.structure_as_of
    assert plan.status is RiskStatus.REJECTED
    assert "touch_state_stale" in plan.reject_reasons
