"""Signal Engine decisions (SIGNAL-001...006, TG-08, TG-09, TREND-006, Q-074, SWING-017).

Hand values: ``risk_fixtures`` docstring (BUY confluence E 98.4, SL 96.52, TP 104.60, R:R net
3.2526; SELL mirror E 101.9, SL 103.98, TP 95.40, R:R 3.0857). Simulation switches are listed
in ``signal_fixtures``; the repository configuration never yields a deliverable signal.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pytest

from entry_fixtures import up_run
from gold_forecast.signals import (
    GateReason,
    SignalEngine,
    SignalLedger,
    SignalOutcome,
    SignalSettings,
    decide,
    live_gate_reasons,
    signal_id,
)
from gold_forecast.strategy.entry import replay_bar_touches
from gold_forecast.strategy.trendline import Side
from risk_fixtures import CONFIG, buy_confluence, engine, quote_touches, sell_confluence
from signal_fixtures import (
    LEVERAGE,
    SIM_SIGNAL,
    UNRESOLVED_SIGNAL,
    parity_passed,
    signal_engine,
    soon,
)

G = GateReason


@pytest.fixture(scope="module")
def up():
    return up_run()


# -- A. eligibility and the Risk gate --------------------------------------------------------


@pytest.mark.parametrize(
    ("factory", "side", "label", "values"),
    [
        (buy_confluence, Side.BUY, "UPTREND", (97.575, 98.4, 96.52, 104.6, 6.18 / 1.90)),
        (sell_confluence, Side.SELL, "DOWNTREND", (101.9, 102.725, 103.98, 95.4, 6.48 / 2.10)),
    ],
)
def test_signal_ready_buy_and_sell_with_every_gate_simulated(factory, side, label, values):
    run, touch = factory()
    processing = signal_engine(run).process(touch, processed_at=soon(touch))
    d = processing.decision
    assert processing.is_new and d.outcome is SignalOutcome.READY and d.deliverable
    s = d.signal
    assert (s.side, s.trend_label) == (side, label)
    assert (s.entry_low, s.entry_high, s.sl_price, s.tp_price, s.rr) == pytest.approx(values)
    assert s.signal_id == d.decision_id == signal_id(touch.symbol, touch.timeframe, touch.zone_id)
    assert s.setup_identity == touch.zone_id and s.touched_at == touch.observed_at
    assert (s.timeframe.value, s.direction_timeframe.value) == ("H1", "H4")  # TG-08
    # SIGNAL-006: leverage on the worst-case entry and the rounded SL (= E / |E - SL| at 5/5)
    worst = values[1] if side is Side.BUY else values[0]
    assert s.leverage.entry_price == pytest.approx(worst)
    assert s.leverage.leverage_theoretical == pytest.approx(worst / abs(worst - values[2]))


def test_signal_repository_configuration_is_never_deliverable():
    run, touch = buy_confluence()
    d = (
        signal_engine(run, risk=CONFIG, signal=UNRESOLVED_SIGNAL, parity=False)
        .process(touch, processed_at=soon(touch))
        .decision
    )
    assert d.outcome is SignalOutcome.REJECTED and not d.deliverable
    assert d.risk_reasons == ("cost_model_incomplete",)  # Risk reasons kept, never upgraded
    assert d.signal is None


def test_signal_risk_valid_but_gates_unresolved_is_blocked_not_ready():
    run, touch = buy_confluence()
    d = (
        signal_engine(run, signal=UNRESOLVED_SIGNAL, parity=False)
        .process(touch, processed_at=soon(touch))
        .decision
    )
    assert d.outcome is SignalOutcome.BLOCKED and not d.deliverable
    assert d.gate_reasons == (G.QUOTE_FRESHNESS_UNRESOLVED.value, G.ATR_PARITY_UNVERIFIED.value)
    assert d.signal is not None  # kept for audit, never delivered (SIGNAL-004)


def test_signal_risk_rejection_reasons_are_copied_verbatim(up):
    replay = replay_bar_touches(up.res, up.series, up.spec)
    eng = signal_engine(up)
    decisions = [p.decision for p in eng.process_many(replay.events)]
    assert [d.outcome for d in decisions] == [SignalOutcome.REJECTED] * 5
    assert all(d.risk_reasons == ("obstacle_before_2r",) for d in decisions)


def test_signal_all_three_entry_sources_use_the_same_decision_path(up):
    _, confluence = buy_confluence(up)
    replay = replay_bar_touches(up.res, up.series, up.spec).events
    eng = signal_engine(up)
    decisions = [p.decision for p in eng.process_many([confluence, *replay])]
    sources = {s for t in [confluence, *replay] for s in t.sources}
    assert sources == {"TRENDLINE_INTERACTION", "CORRECTION_ZONE", "HL_LH_RETEST"}
    assert decisions[0].outcome is SignalOutcome.READY
    assert all(d.outcome is SignalOutcome.REJECTED for d in decisions[1:])


def test_signal_plan_of_another_touch_is_blocked():
    run, touch = buy_confluence()
    _, other = sell_confluence()
    res = parity_passed(run)
    plan = engine(run).assess(touch)
    wrong = dataclasses.replace(plan, touch_event_id=other.touch_event_id)
    d = decide(
        touch,
        wrong,
        entry_state=res.state_at(touch.state_as_of, history=False),
        atr_parity_status="PASSED",
        settings=SIM_SIGNAL,
        leverage_settings=LEVERAGE,
        processed_at=soon(touch),
    )
    assert d.outcome is SignalOutcome.BLOCKED and d.gate_reasons == (G.PLAN_TOUCH_MISMATCH.value,)


@pytest.mark.parametrize("h4", [None, "DOWN", "TRANSITION"])
def test_signal_h1_h4_not_both_in_the_side_direction_is_blocked(h4):
    """Trend labels are read from the Entry state; a VALID plan with an inconsistent state
    (injected) is never turned into a signal."""
    from gold_forecast.strategy.dow.models import TrendState

    run, touch = buy_confluence()
    plan = engine(run).assess(touch)
    state = run.res.state_at(touch.state_as_of, history=False)
    state = dataclasses.replace(state, h4_trend=None if h4 is None else TrendState(h4))
    d = decide(
        touch,
        plan,
        entry_state=state,
        atr_parity_status="PASSED",
        settings=SIM_SIGNAL,
        leverage_settings=LEVERAGE,
        processed_at=soon(touch),
    )
    assert d.outcome is SignalOutcome.BLOCKED
    assert d.gate_reasons == (G.TREND_STATE_INCONSISTENT.value,) and d.signal is None


def test_signal_dow_transition_before_the_touch_is_rejected_by_risk():
    run, touch = buy_confluence()
    t = run.close_time(61)  # bar 61 closes below the protected HL -> TRANSITION
    seen = t + pd.Timedelta(minutes=5)
    late = dataclasses.replace(
        touch, state_as_of=t, window_start=seen, window_end=seen, observed_at=seen
    )
    d = signal_engine(run).process(late, processed_at=soon(late)).decision
    assert d.outcome is SignalOutcome.REJECTED
    assert {"dow_not_aligned", "candidate_not_active"} <= set(d.risk_reasons)


# -- B. time and safety gates ------------------------------------------------------------------


def gates(touch, processed_at, *, age=30.0, parity="PASSED"):  # noqa: ANN001, ANN201
    return live_gate_reasons(
        touch,
        processed_at=processed_at,
        settings=SignalSettings(quote_max_age_seconds=age),
        atr_parity_status=parity,
    )


def test_signal_004_age_limit_boundary():
    _, touch = buy_confluence()
    assert gates(touch, soon(touch, 30)) == ()  # exactly the limit: still fresh
    assert gates(touch, soon(touch, 30.001)) == (G.PROCESSED_LATE.value,)


def test_signal_004_null_age_limit_fails_closed():
    _, touch = buy_confluence()
    assert gates(touch, soon(touch), age=None) == (G.QUOTE_FRESHNESS_UNRESOLVED.value,)


def test_signal_004_observation_after_processing_is_blocked():
    _, touch = buy_confluence()
    assert G.OBSERVATION_AFTER_PROCESSING.value in gates(touch, soon(touch, -1))


@pytest.mark.parametrize("parity", ["UNVERIFIED", "FAILED"])
def test_swing_017_parity_not_passed_blocks(parity):
    _, touch = buy_confluence()
    assert gates(touch, soon(touch), parity=parity) == (G.ATR_PARITY_UNVERIFIED.value,)


def test_signal_004_closed_bar_touches_are_never_live(up):
    touch = replay_bar_touches(up.res, up.series, up.spec).events[0]
    assert G.OBSERVATION_NOT_LIVE_QUOTE.value in gates(touch, touch.observed_at)


def test_signal_004_late_processing_of_a_valid_setup_is_blocked():
    run, touch = buy_confluence()
    d = signal_engine(run).process(touch, processed_at=soon(touch, 600)).decision
    assert d.outcome is SignalOutcome.BLOCKED and d.gate_reasons == (G.PROCESSED_LATE.value,)


def test_signal_q109k_stale_touch_state_is_transient_and_consumes_no_zone():
    """Q-109 (k), owner 2026-12-03: Risk touch_state_stale -> BLOCKED, never stored, the
    zone stays available for a touch read on the current state."""
    run, touch = buy_confluence()
    (late,) = quote_touches(run, 51, 97.8, minutes=60 * 50)  # newer H1 bars had closed
    eng = signal_engine(run)
    p = eng.process(late, processed_at=soon(late))
    d = p.decision
    assert d.outcome is SignalOutcome.BLOCKED and not d.deliverable and not p.is_new
    assert d.gate_reasons == (G.TOUCH_STATE_STALE.value,) and d.signal is None
    assert p.ledger.decisions == () and eng.ledger.decisions == ()
    assert not (set(late.candidate_ids) & eng.ledger.consumed)
    again = eng.process(late, processed_at=soon(late))  # not remembered as a duplicate
    assert again.decision.gate_reasons == (G.TOUCH_STATE_STALE.value,)
    assert late.zone_id == touch.zone_id  # same zone, touched again on the current state
    fresh = eng.process(touch, processed_at=soon(touch))
    assert fresh.is_new and fresh.decision.outcome is SignalOutcome.READY


def test_signal_engine_with_unverified_inputs_stores_nothing():
    run, touch = buy_confluence()
    _, other = sell_confluence()
    res = parity_passed(run)
    eng = SignalEngine(
        risk_engine=engine(run, entry_run=res, dow_run=other_run_dow()),
        entry_run=res,
        settings=SIM_SIGNAL,
        leverage_settings=LEVERAGE,
    )
    p = eng.process(touch, processed_at=soon(touch))
    assert not p.is_new and p.ledger.decisions == ()
    assert p.decision.outcome is SignalOutcome.BLOCKED
    assert p.decision.gate_reasons == (G.INPUTS_UNVERIFIED.value,)


def other_run_dow():  # noqa: ANN201
    from entry_fixtures import down_run

    return down_run().dow


# -- C. lifecycle ----------------------------------------------------------------------------------


def test_signal_untouched_candidates_produce_no_decision(up):
    eng = signal_engine(up)
    assert up.res.state_at(up.close_time(51)).active  # candidates exist, nothing touched yet
    assert eng.ledger.decisions == ()


def test_signal_002_first_touch_consumes_even_when_rejected():
    run, touch = buy_confluence()
    eng = signal_engine(run, risk=CONFIG)
    first = eng.process(touch, processed_at=soon(touch)).decision
    assert first.outcome is SignalOutcome.REJECTED
    # same zone touched again later (another quote): stored decision, never re-evaluated
    (again,) = quote_touches(run, 51, 97.9, minutes=10)
    assert again.zone_id == touch.zone_id
    p = eng.process(again, processed_at=soon(again))
    assert not p.is_new and p.decision == first


def test_signal_002_zone_with_a_consumed_candidate_is_a_suppressed_duplicate(up):
    replay = replay_bar_touches(up.res, up.series, up.spec).events
    eng = signal_engine(up)
    eng.process(replay[0], processed_at=replay[0].observed_at)  # CZ 2/3 of leg 2 (bar 55)
    (conf,) = [t for t in quote_touches(up, 57, 103.0) if len(t.candidate_ids) == 2]
    assert set(conf.candidate_ids) & set(replay[0].candidate_ids)  # CZ 2/3 n retest L3
    p = eng.process(conf, processed_at=soon(conf))
    assert p.decision.outcome is SignalOutcome.SUPPRESSED_DUPLICATE
    assert not p.is_new and len(p.ledger.decisions) == 1


def test_signal_003_decisions_are_immutable():
    run, touch = buy_confluence()
    d = signal_engine(run).process(touch, processed_at=soon(touch)).decision
    with pytest.raises(dataclasses.FrozenInstanceError):
        d.outcome = SignalOutcome.REJECTED  # type: ignore[misc]


# -- D. identity and de-duplication ---------------------------------------------------------------


def test_signal_001_polling_never_creates_a_second_decision():
    run, touch = buy_confluence()
    eng = signal_engine(run)
    first = eng.process(touch, processed_at=soon(touch))
    for k in range(5):
        p = eng.process(touch, processed_at=soon(touch, 3 + k))
        assert not p.is_new and p.decision == first.decision
    assert len(eng.ledger.decisions) == 1


def test_signal_001_ids_do_not_collide_across_symbol_side_or_zone():
    from gold_forecast.market_data.models import Timeframe

    ids = {
        signal_id("XAUUSD", Timeframe.H1, "zone_a"),
        signal_id("XAUUSDm", Timeframe.H1, "zone_a"),
        signal_id("XAUUSD", Timeframe.H1, "zone_b"),
        signal_id("XAUUSD", Timeframe.H4, "zone_a"),
    }
    assert len(ids) == 4
    _, buy = buy_confluence()
    _, sell = sell_confluence()
    assert buy.zone_id != sell.zone_id  # the zone id already encodes side and leg


def test_signal_id_does_not_depend_on_the_processing_instant():
    run, touch = buy_confluence()
    a = signal_engine(run).process(touch, processed_at=soon(touch, 1)).decision
    b = signal_engine(run).process(touch, processed_at=soon(touch, 20)).decision
    assert a.decision_id == b.decision_id and a.signal.signal_id == b.signal.signal_id


def test_signal_ledger_refuses_foreign_or_duplicate_content():
    run, touch = buy_confluence()
    eng = signal_engine(run)
    p = eng.process(touch, processed_at=soon(touch))
    with pytest.raises(ValueError):
        p.ledger.add(p.decision)
    with pytest.raises(ValueError):
        SignalEngine(
            risk_engine=engine(run),
            entry_run=run.res,
            settings=SIM_SIGNAL,
            leverage_settings=LEVERAGE,
            ledger=SignalLedger("OTHER", SIM_SIGNAL.ledger_hash),  # another symbol
        )
    assert SignalLedger.from_dict(p.ledger.to_dict()) == p.ledger


def test_signal_002_resolving_the_quote_age_limit_keeps_the_ledger():
    """Q-074 null -> 30 s: the ledger built while null stays valid, its consumed zones stay
    consumed (no second decision for a zone already decided)."""
    run, touch = buy_confluence()
    before = signal_engine(run, signal=UNRESOLVED_SIGNAL).process(touch, processed_at=soon(touch))
    assert before.decision.outcome is SignalOutcome.BLOCKED
    assert UNRESOLVED_SIGNAL.ledger_hash == SIM_SIGNAL.ledger_hash
    assert UNRESOLVED_SIGNAL.params_hash != SIM_SIGNAL.params_hash
    after = signal_engine(run, signal=SIM_SIGNAL, ledger=before.ledger)
    p = after.process(touch, processed_at=soon(touch))
    assert not p.is_new and p.decision == before.decision
