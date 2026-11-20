"""Replay determinism, no look-ahead and the offline pipeline up to the Signal Engine.

- Same touches + same configuration -> same decision history (ids and content), in one run,
  two runs or after a restart from the stored ledger.
- A decision built on runs cut at the touch equals the decision on the full history.
- Offline pipeline with the real engines (``test_entry_pipeline`` candles):
  ReplayMarketDataSource -> MarketDataService -> Swing -> Dow -> Trendline -> Entry -> touch
  replay -> Risk -> Signal; every closed-bar touch is never deliverable (SIGNAL-004).
"""

from __future__ import annotations

import dataclasses

import pytest

from entry_fixtures import entry_run, h4_case, up_run
from gold_forecast.signals import SignalEngine, SignalOutcome, SignalStore
from gold_forecast.strategy.entry import replay_bar_touches
from gold_forecast.strategy.risk import RiskEngine
from risk_fixtures import ZERO_FEES, buy_confluence, quote_touches
from signal_fixtures import LEVERAGE, SIM_SIGNAL, signal_engine, soon
from test_entry_pipeline import END, SPEC, pipeline


@pytest.fixture(scope="module")
def up():
    return up_run()


def history(run, touches):  # noqa: ANN001, ANN201
    eng = signal_engine(run)
    return [p.decision.to_dict() for p in eng.process_many(touches)]


def test_replay_twice_gives_the_same_history(up):
    touches = [*quote_touches(up, 51, 97.8), *replay_bar_touches(up.res, up.series, up.spec).events]
    assert history(up, touches) == history(up, touches)
    assert history(up, touches) == history(entry_run(up.case, h4_case()), touches)


def test_restart_mid_replay_gives_the_same_history(up, tmp_path):
    touches = [*quote_touches(up, 51, 97.8), *replay_bar_touches(up.res, up.series, up.spec).events]
    full = history(up, touches)
    store = SignalStore(tmp_path)
    eng = signal_engine(up)
    for t in touches[:3]:
        store.record(eng.process(t, processed_at=t.observed_at))
    restored = store.load(up.res.symbol, SIM_SIGNAL.ledger_hash)
    eng2 = signal_engine(up, ledger=restored)
    for t in touches:  # the whole sequence again: the first three are already decided
        store.record(eng2.process(t, processed_at=t.observed_at))
    assert [d.to_dict() for d in eng2.ledger.decisions] == full
    assert [d.to_dict() for d in store.read_log()] == full  # one line per decision


@pytest.mark.parametrize("cut", [52, 60])
def test_eng_31_decision_on_data_cut_at_the_touch_equals_full_history(up, cut):
    short = entry_run(up.case.truncated(cut), h4_case())
    (t_short,) = quote_touches(short, 51, 97.8)
    (t_full,) = quote_touches(up, 51, 97.8)
    a = signal_engine(short).process(t_short, processed_at=soon(t_short)).decision
    b = signal_engine(up).process(t_full, processed_at=soon(t_full)).decision
    assert a.to_dict() == b.to_dict()


def test_replayed_closed_bar_touches_are_never_deliverable(up):
    eng = signal_engine(up)
    decisions = [
        p.decision for p in eng.process_many(replay_bar_touches(up.res, up.series, up.spec).events)
    ]
    assert decisions and not any(d.deliverable for d in decisions)


def test_assessing_never_modifies_entry_or_risk_inputs(up):
    before = ([c.to_dict() for c in up.res.candidates], up.res.events)
    run, touch = buy_confluence(up)
    signal_engine(run).process(touch, processed_at=soon(touch))
    assert before == ([c.to_dict() for c in up.res.candidates], up.res.events)


# -- offline pipeline with the real engines -----------------------------------------------------


def test_offline_pipeline_up_to_signal():
    s1, d1, _tl, _d4, res = pipeline(END)
    touches = replay_bar_touches(res, s1, SPEC).events
    res_p = dataclasses.replace(res, atr_parity_status="PASSED")  # simulated live gate
    risk = RiskEngine(entry_run=res_p, dow_run=d1, h1_series=s1, spec=SPEC, settings=ZERO_FEES)
    eng = SignalEngine(
        risk_engine=risk, entry_run=res_p, settings=SIM_SIGNAL, leverage_settings=LEVERAGE
    )
    decisions = [p.decision for p in eng.process_many(touches)]
    assert len(decisions) == len(touches) == 2
    assert all(d.outcome is SignalOutcome.REJECTED for d in decisions)  # obstacles before 2R
    assert all(d.risk_reasons == ("obstacle_before_2r",) for d in decisions)
    assert len(eng.ledger.decisions) == 2 and eng.ledger.ready() == ()
