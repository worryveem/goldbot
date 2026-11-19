"""Offline end-to-end pipeline up to the Risk Engine (real Swing, Dow, Trendline, Entry engines).

Same closed-form ``formula_rows`` candles as ``test_entry_pipeline`` (deterministic, not
market-like): ReplayMarketDataSource -> MarketDataService -> Swing -> Dow -> Trendline (H1),
Swing -> Dow (H4) -> Entry -> closed-bar touch replay -> Risk. Fees are declared 0 by the test
(``ZERO_FEES``) so that VALID plans can exist; the repository config (fees null) rejects every
plan with ``cost_model_incomplete`` (checked too).

Checked on every plan: no information later than its timestamps (stop pivot, opposing
levels, structure), RISK-008 limits, geometry and net R:R of VALID plans, determinism, and
prefix runs (data cut after the touch state) giving the same plans as the full run.
"""

from __future__ import annotations

import pandas as pd
import pytest

from gold_forecast.strategy.entry import replay_bar_touches
from gold_forecast.strategy.risk import RejectReason, RiskEngine, RiskStatus
from gold_forecast.strategy.trendline import Side
from risk_fixtures import CONFIG, ZERO_FEES
from test_entry_pipeline import END, SPEC, pipeline


def plans_of(now: pd.Timestamp, settings=ZERO_FEES):  # noqa: ANN001, ANN201
    s1, d1, _tl, _d4, res = pipeline(now)
    touches = replay_bar_touches(res, s1, SPEC).events
    eng = RiskEngine(entry_run=res, dow_run=d1, h1_series=s1, spec=SPEC, settings=settings)
    assert not eng.is_blocked
    return res, touches, eng.assess_many(touches)


@pytest.fixture(scope="module")
def full():
    return plans_of(END)


def test_pipeline_assesses_every_touch(full):
    _, touches, plans = full
    assert len(plans) == len(touches) == 2  # a confluence TL n CZ and a correction zone
    assert plans[0].sources == ("TRENDLINE_INTERACTION", "CORRECTION_ZONE")
    # both have Structural highs before their 2R target (RISK-005): rejected, never truncated
    assert [p.reject_reasons for p in plans] == [(RejectReason.OBSTACLE_BEFORE_2R.value,)] * 2
    assert all(p.rr_net >= 2.0 and p.tp_rule.value == "TP_2R" for p in plans)
    assert {s for p in plans for s in p.sources} <= {
        "TRENDLINE_INTERACTION",
        "CORRECTION_ZONE",
        "HL_LH_RETEST",
    }
    assert all(p.alerts_enabled is False for p in plans)


def test_pipeline_plans_use_no_future_information(full):
    res, _, plans = full
    for p in plans:
        assert p.structure_as_of <= p.computed_at
        if p.stop is not None:
            assert p.stop.confirmed_at <= p.structure_as_of
        if p.setup_created_at is not None:
            ref = res.candidate(p.reference_candidate_id)
            for lv in p.opposing_levels:
                assert lv.confirmed_at <= p.setup_created_at  # RISK-009 as of creation
                assert ref.created_bar_index - 299 <= lv.pivot_bar_index <= ref.created_bar_index


def test_pipeline_valid_plans_respect_every_locked_limit(full):
    _, _, plans = full
    for p in plans:
        if p.sl_distance is not None and RejectReason.SL_TOO_FAR.value not in p.reject_reasons:
            assert p.sl_distance <= 4.0 * p.atr14 + 1e-9
        if not p.is_valid:
            assert p.reject_reasons
            continue
        assert p.rr_net >= 2.0 - 1e-9 and p.obstacles == ()
        assert p.spread <= 0.15 * p.atr14 + 1e-9
        assert p.pre_entry_hit is None
        if p.side is Side.BUY:
            assert p.sl_price < p.entry_low <= p.entry_high < p.tp_price
        else:
            assert p.tp_price < p.entry_low <= p.entry_high < p.sl_price


def test_pipeline_repository_config_rejects_everything_without_fees():
    *_, plans = plans_of(END, CONFIG)
    assert all(p.status is RiskStatus.REJECTED for p in plans)
    priced = [p for p in plans if p.tp_price is not None]
    assert all(RejectReason.COST_MODEL_INCOMPLETE.value in p.reject_reasons for p in priced)


def test_pipeline_is_deterministic(full):
    _, _, plans = full
    _, _, again = plans_of(END)
    assert [p.to_dict() for p in plans] == [p.to_dict() for p in again]


def test_pipeline_prefix_runs_give_the_same_plans(full):
    _, touches, plans = full
    by_id = {p.touch_event_id: p for p in plans}
    for touch in touches[:: max(1, len(touches) // 4)]:
        cut = touch.observed_at  # the closed touch bar is the last bar served
        _, _, prefix_plans = plans_of(cut)
        same = [p for p in prefix_plans if p.touch_event_id == touch.touch_event_id]
        assert len(same) == 1
        assert same[0].to_dict() == by_id[touch.touch_event_id].to_dict()
