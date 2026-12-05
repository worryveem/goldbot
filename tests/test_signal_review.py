"""Prompt #16 review of the Signal Engine: regressions R1...R6 and the deep test matrix.

Each regression was reproduced before the fix (scratch script, Prompt #16):

- R1 a touch of another symbol crashed ``process`` with a raw ledger ``ValueError`` -> now
  ``BLOCKED symbol_mismatch``, never stored;
- R2 ``decide`` bound a plan to a touch by ``touch_event_id`` only, which does not depend on
  the quote: a plan of an earlier quote of the same zone made a fresher touch READY -> now
  ``plan_touch_mismatch``;
- R3 the engine adopted the new ledger before it was written: a failed write made every
  retry ``is_new=False`` (never persisted, zone decided again after a restart) -> the
  ``persist=`` callback runs before the ledger is adopted;
- R4 a tampered snapshot (NaN, READY from a closed bar, foreign ids, unknown codes, a
  candidate in two zones, leverage on another entry) was accepted -> refused;
- R5 two threads processing the same touch: one crashed -> serialised by a lock;
- R6 a naive ``processed_at`` was accepted on the already-decided path -> refused.

Simulation switches (``signal_fixtures``): fees 0, age limit 30 s, ATR parity PASSED. The
repository configuration never yields a deliverable signal. No live quote, no real price.
"""

from __future__ import annotations

import dataclasses
import json
import threading

import pandas as pd
import pytest

from entry_fixtures import up_run
from gold_forecast.market_data.models import MarketQuote, QuoteStatus
from gold_forecast.signals import (
    GateReason,
    SignalDecision,
    SignalLedger,
    SignalOutcome,
    SignalSettings,
    SignalStore,
    SignalStoreError,
    decide,
    live_gate_reasons,
)
from gold_forecast.signals.engine import plan_matches_touch
from gold_forecast.strategy.entry import TouchObservation, detect_touches
from gold_forecast.strategy.trendline import Side
from risk_fixtures import (
    CONFIG,
    SPREAD,
    buy_confluence,
    engine,
    quote,
    quote_touches,
    sell_confluence,
)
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
def buy():
    return buy_confluence()


@pytest.fixture(scope="module")
def sell():
    return sell_confluence()


# -- R1 ...R6 regressions --------------------------------------------------------------------


def test_r1_touch_of_another_symbol_is_blocked_and_never_stored(buy):
    run, touch = buy
    foreign = dataclasses.replace(touch, symbol="OTHER")
    eng = signal_engine(run)
    p = eng.process(foreign, processed_at=soon(foreign))
    assert not p.is_new and p.decision.outcome is SignalOutcome.BLOCKED
    assert p.decision.gate_reasons == (G.SYMBOL_MISMATCH.value,)
    assert eng.ledger.decisions == ()
    # the real touch of the same zone is still decided normally afterwards
    assert eng.process(touch, processed_at=soon(touch)).decision.outcome is SignalOutcome.READY


def test_r2_plan_of_an_earlier_quote_of_the_same_zone_is_refused(buy):
    run, touch = buy
    res = parity_passed(run)
    old_plan = engine(run, entry_run=res).assess(touch)  # quote 5 min after bar 51
    (fresh,) = quote_touches(run, 51, 97.9, minutes=20)
    assert fresh.touch_event_id == touch.touch_event_id  # the id does not depend on the quote
    assert not plan_matches_touch(old_plan, fresh)
    d = decide(
        fresh,
        old_plan,
        entry_state=res.state_at(fresh.state_as_of, history=False),
        atr_parity_status="PASSED",
        settings=SIM_SIGNAL,
        leverage_settings=LEVERAGE,
        processed_at=soon(fresh),
    )
    assert d.outcome is SignalOutcome.BLOCKED and d.gate_reasons == (G.PLAN_TOUCH_MISMATCH.value,)
    assert d.signal is None


@pytest.mark.parametrize(
    "field",
    ["entry_low", "entry_high", "zone_id", "symbol", "candidate_ids", "price_basis", "computed"],
)
def test_r2_every_copied_field_binds_the_plan(buy, field):
    run, touch = buy
    plan = engine(run).assess(touch)
    assert plan_matches_touch(plan, touch)
    changes = {
        "entry_low": {"entry_low": plan.entry_low - 0.01},
        "entry_high": {"entry_high": plan.entry_high + 0.01},
        "zone_id": {"zone_id": "other_zone"},
        "symbol": {"symbol": "OTHER"},
        "candidate_ids": {"candidate_ids": plan.candidate_ids[:1]},
        "price_basis": {"price_basis": "ask"},
        "computed": {"computed_at": plan.computed_at + pd.Timedelta(seconds=1)},
    }[field]
    assert not plan_matches_touch(dataclasses.replace(plan, **changes), touch)


def test_r3_failed_persistence_decides_nothing_and_the_retry_is_persisted(buy, tmp_path):
    run, touch = buy
    store = SignalStore(tmp_path)
    eng = signal_engine(run)

    def disk_full(_processing):  # noqa: ANN001, ANN202
        raise OSError("disk full")

    with pytest.raises(OSError):
        eng.process(touch, processed_at=soon(touch), persist=disk_full)
    assert eng.ledger.decisions == ()  # nothing decided, zone not consumed in memory
    assert eng.ledger.touch_ledger().accepts(touch)
    p = eng.process(touch, processed_at=soon(touch, 3), persist=store.record)
    assert p.is_new and p.decision.outcome is SignalOutcome.READY
    restored = store.load(run.res.symbol, SIM_SIGNAL.ledger_hash)
    assert restored.decisions == (p.decision,)
    assert list(store.read_log()) == [p.decision]
    again = signal_engine(run, ledger=restored).process(touch, processed_at=soon(touch, 9))
    assert not again.is_new and again.decision == p.decision  # restart: same decision


def test_r3_audit_append_failure_after_the_snapshot_stays_consistent(buy, tmp_path):
    """Snapshot written, audit line failed: the engine adopts nothing; the retry rewrites
    the snapshot with its own decision and appends it - snapshot and log agree."""
    run, touch = buy
    store = SignalStore(tmp_path)
    original = store.append
    calls = {"n": 0}

    def flaky(decision):  # noqa: ANN001, ANN202
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("log volume unavailable")
        original(decision)

    store.append = flaky  # type: ignore[method-assign]
    eng = signal_engine(run)
    with pytest.raises(OSError):
        eng.process(touch, processed_at=soon(touch), persist=store.record)
    assert eng.ledger.decisions == ()
    p = eng.process(touch, processed_at=soon(touch, 4), persist=store.record)
    assert store.load(run.res.symbol, SIM_SIGNAL.ledger_hash).decisions == (p.decision,)
    assert list(store.read_log()) == [p.decision]


def test_r3_crash_between_snapshot_and_log_keeps_deduplication(buy, tmp_path):
    """Known limit (documented): the snapshot is the source of truth; the log may miss the
    last line after a crash, but the zone is never decided twice."""
    run, touch = buy
    store = SignalStore(tmp_path)
    p = signal_engine(run).process(touch, processed_at=soon(touch))
    store.save(p.ledger)  # crash before ``append``
    restored = store.load(run.res.symbol, SIM_SIGNAL.ledger_hash)
    again = signal_engine(run, ledger=restored).process(touch, processed_at=soon(touch, 5))
    assert not again.is_new and again.decision == p.decision
    assert list(store.read_log()) == []  # the audit line is missing, nothing else


def _tamper(store: SignalStore, mutate) -> None:  # noqa: ANN001
    data = json.loads(store.ledger_path.read_text(encoding="utf-8"))
    mutate(data)
    store.ledger_path.write_text(json.dumps(data, allow_nan=True), encoding="utf-8")


def _second_decision_sharing_a_candidate(data) -> None:  # noqa: ANN001
    other = json.loads(json.dumps(data["decisions"][0]))
    other.update(setup_identity="zone_other", touch_event_id="touch_other", signal=None)
    other.update(outcome="REJECTED", risk_reasons=["obstacle_before_2r"], gate_reasons=[])
    from gold_forecast.market_data.models import Timeframe
    from gold_forecast.signals import signal_id

    other["decision_id"] = signal_id(other["symbol"], Timeframe.H1, "zone_other")
    data["decisions"].append(other)


TAMPERS = {
    "rr_nan": lambda d: d["decisions"][0]["signal"].__setitem__("rr", float("nan")),
    "sl_infinite": lambda d: d["decisions"][0]["signal"].__setitem__("sl_price", float("-inf")),
    "ready_from_closed_bar": lambda d: d["decisions"][0].__setitem__(
        "observation_kind", "CLOSED_BAR"
    ),
    "unknown_observation_kind": lambda d: d["decisions"][0].__setitem__("observation_kind", "X"),
    "decision_id": lambda d: d["decisions"][0].__setitem__("decision_id", "sig_x"),
    "signal_id": lambda d: d["decisions"][0]["signal"].__setitem__("signal_id", "sig_y"),
    "signal_side": lambda d: d["decisions"][0]["signal"].__setitem__("plan_id", "plan_other"),
    "leverage_entry": lambda d: d["decisions"][0]["signal"]["leverage"].__setitem__(
        "entry_price", 1.0
    ),
    "unknown_gate": lambda d: d["decisions"][0].update(
        outcome="BLOCKED", gate_reasons=["made_up_code"]
    ),
    "unknown_outcome": lambda d: d["decisions"][0].__setitem__("outcome", "SENT"),
    "missing_field": lambda d: d["decisions"][0].pop("processed_at"),
    "shared_candidate": _second_decision_sharing_a_candidate,
    "processed_before_observed": lambda d: d["decisions"][0].__setitem__(
        "processed_at", "2000-01-01T00:00:00+00:00"
    ),
}


@pytest.mark.parametrize("name", sorted(TAMPERS))
def test_r4_tampered_snapshot_fails_closed(buy, tmp_path, name):
    run, touch = buy
    store = SignalStore(tmp_path)
    store.record(signal_engine(run).process(touch, processed_at=soon(touch)))
    _tamper(store, TAMPERS[name])
    with pytest.raises(SignalStoreError):
        store.load(run.res.symbol, SIM_SIGNAL.ledger_hash)


def test_r4_non_finite_tokens_in_the_audit_log_fail_closed(buy, tmp_path):
    run, touch = buy
    store = SignalStore(tmp_path)
    store.record(signal_engine(run).process(touch, processed_at=soon(touch)))
    text = store.log_path.read_text(encoding="utf-8").replace('"rr": 3.', '"rr": NaN, "x": 3.')
    store.log_path.write_text(text, encoding="utf-8")
    with pytest.raises(SignalStoreError):
        list(store.read_log())


def test_r5_concurrent_processing_of_one_touch_gives_one_decision(buy):
    run, touch = buy
    eng = signal_engine(run)
    real = eng._risk.assess
    inside, release = threading.Event(), threading.Event()
    active = {"now": 0, "max": 0}
    lock = threading.Lock()

    def slow_assess(t, **kwargs):  # noqa: ANN001, ANN003, ANN202
        with lock:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        inside.set()
        release.wait(timeout=5)
        try:
            return real(t, **kwargs)
        finally:
            with lock:
                active["now"] -= 1

    eng._risk.assess = slow_assess  # type: ignore[method-assign]
    results: list = []

    def worker() -> None:
        try:
            results.append(eng.process(touch, processed_at=soon(touch)))
        except Exception as exc:  # pragma: no cover - the defect being guarded against
            results.append(exc)

    first = threading.Thread(target=worker)
    first.start()
    assert inside.wait(timeout=5)
    second = threading.Thread(target=worker)
    second.start()
    second.join(timeout=0.3)  # blocked on the engine lock, never inside ``assess``
    release.set()
    first.join(timeout=10)
    second.join(timeout=10)
    assert active["max"] == 1
    assert all(not isinstance(r, Exception) for r in results)
    assert sorted(r.is_new for r in results) == [False, True]
    assert results[0].decision == results[1].decision and len(eng.ledger.decisions) == 1


def test_r6_naive_processing_instant_is_refused_on_every_path(buy):
    run, touch = buy
    eng = signal_engine(run)
    eng.process(touch, processed_at=soon(touch))
    naive = pd.Timestamp("2026-01-14 07:05:02")
    with pytest.raises(ValueError, match="naive"):
        eng.process(touch, processed_at=naive)  # already decided
    with pytest.raises(ValueError, match="naive"):
        signal_engine(run).process(touch, processed_at=naive)  # new


def test_processing_instant_in_another_zone_is_stored_in_utc(buy):
    run, touch = buy
    local = soon(touch).tz_convert("Asia/Ho_Chi_Minh")
    d = signal_engine(run).process(touch, processed_at=local).decision
    assert str(d.processed_at.tz) == "UTC" and d.processed_at == local
    assert d.to_dict()["processed_at"].endswith("+00:00")


# -- trigger (ENTRY-010 via the Entry touch layer) ---------------------------------------------


def _quote_at(run, bid, *, minutes=5, status=QuoteStatus.VALID, symbol=None):  # noqa: ANN001, ANN202
    state = run.res.state_at(run.close_time(51))
    q = quote(state, bid, minutes=minutes)
    if status is not QuoteStatus.VALID or symbol is not None:
        q = dataclasses.replace(q, status=status, symbol=symbol or q.symbol)
    return state, q


@pytest.mark.parametrize(
    ("ask", "touched"),
    [
        (98.4, True),  # upper edge of the BUY Ask band, inclusive
        (97.575, True),  # lower edge
        (98.4 + 1e-9, True),  # float noise below one tick: same price at tick precision
        (98.41, False),  # one tick above: not reached yet
        (97.565, False),  # one tick below: gapped through the zone (no touch)
    ],
)
def test_trigger_buy_band_edges_at_tick_precision(buy, ask, touched):
    run, touch = buy
    assert (touch.entry_low, touch.entry_high) == pytest.approx((97.575, 98.4))
    state, q = _quote_at(run, ask - SPREAD)
    events = detect_touches(state, TouchObservation.from_quote(q)).events
    assert bool(events) is touched
    eng = signal_engine(run)
    for e in events:
        assert eng.process(e, processed_at=soon(e)).decision.outcome is SignalOutcome.READY
    assert len(eng.ledger.decisions) == len(events)  # no touch -> no decision at all


@pytest.mark.parametrize(
    ("bid", "touched"),
    [(101.9, True), (102.725, True), (101.89, False), (102.735, False)],
)
def test_trigger_sell_band_edges_at_tick_precision(sell, bid, touched):
    run, touch = sell
    assert (touch.entry_low, touch.entry_high) == pytest.approx((101.9, 102.725))
    state, q = _quote_at(run, bid)
    events = detect_touches(state, TouchObservation.from_quote(q)).events
    assert bool(events) is touched


@pytest.mark.parametrize(
    "status",
    [QuoteStatus.MISSING, QuoteStatus.STALE, QuoteStatus.CLOCK_SKEW, QuoteStatus.FRESHNESS_UNKNOWN],
)
def test_trigger_unusable_quote_never_produces_a_touch(buy, status):
    run, _ = buy
    state, q = _quote_at(run, 97.8, status=status)
    assert detect_touches(state, TouchObservation.from_quote(q)).events == ()


def test_trigger_quote_of_another_symbol_never_produces_a_touch(buy):
    run, _ = buy
    state, q = _quote_at(run, 97.8, symbol="OTHER")
    assert detect_touches(state, TouchObservation.from_quote(q)).events == ()


def test_trigger_quote_older_than_the_zone_state_is_not_evaluated(buy):
    run, _ = buy
    state = run.res.state_at(run.close_time(51))
    old = state.as_of - pd.Timedelta(seconds=1)
    q = MarketQuote(
        symbol=state.symbol,
        status=QuoteStatus.VALID,
        received_at=old,
        bid=97.8,
        ask=97.8 + SPREAD,
        quote_time=old,
        point=0.01,
    )
    detection = detect_touches(state, TouchObservation.from_quote(q))
    assert detection.events == ()
    assert {r for e in detection.evaluations for r in e.reasons} == {"observation_before_state"}


def test_trigger_reconnect_repeats_never_create_a_second_touch_or_decision(buy, tmp_path):
    """The same quote (or the zone still inside) after a reconnect / restart: the Entry
    touch ledger rebuilt from the Signal ledger accepts nothing new."""
    run, touch = buy
    store = SignalStore(tmp_path)
    eng = signal_engine(run)
    eng.process(touch, processed_at=soon(touch), persist=store.record)
    restored = store.load(run.res.symbol, SIM_SIGNAL.ledger_hash)
    state, q = _quote_at(run, 97.8, minutes=7)
    detection = detect_touches(state, TouchObservation.from_quote(q), restored.touch_ledger())
    assert detection.events == ()


def test_transient_block_leaves_the_zone_detectable(buy):
    """D-019 (d): a technical block consumes nothing - the Entry ledger derived from the
    Signal ledger still accepts the touch (single source of truth for the caller)."""
    run, touch = buy
    from entry_fixtures import down_run

    res = parity_passed(run)
    eng = type(signal_engine(run))(
        risk_engine=engine(run, entry_run=res, dow_run=down_run().dow),
        entry_run=res,
        settings=SIM_SIGNAL,
        leverage_settings=LEVERAGE,
    )
    p = eng.process(touch, processed_at=soon(touch))
    assert p.decision.gate_reasons == (G.INPUTS_UNVERIFIED.value,)
    assert eng.ledger.touch_ledger().accepts(touch)


def test_out_of_order_touches_of_one_zone_keep_the_first_processed_decision(buy):
    run, early = buy
    (later,) = quote_touches(run, 51, 97.9, minutes=20)
    eng = signal_engine(run)
    first = eng.process(later, processed_at=soon(later))
    p = eng.process(early, processed_at=soon(later, 3))  # arrives after, observed before
    assert not p.is_new and p.decision == first.decision


# -- time gates --------------------------------------------------------------------------------


def _gates(touch, processed_at, age=30.0):  # noqa: ANN001, ANN202
    return live_gate_reasons(
        touch,
        processed_at=processed_at,
        settings=SignalSettings(quote_max_age_seconds=age),
        atr_parity_status="PASSED",
    )


@pytest.mark.parametrize(
    "instant",
    [
        "2026-03-08 06:59:50+00:00",  # US DST starts 2026-03-08 07:00Z
        "2026-03-29 00:59:50+00:00",  # EU DST starts 2026-03-29 01:00Z
        "2026-10-25 00:59:50+00:00",  # EU DST ends
        "2026-11-01 05:59:50+00:00",  # US DST ends
    ],
)
def test_age_limit_is_measured_in_utc_across_dst_changes(buy, instant):
    _, touch = buy
    seen = pd.Timestamp(instant)
    moved = dataclasses.replace(touch, observed_at=seen, window_start=seen, window_end=seen)
    assert _gates(moved, seen + pd.Timedelta(seconds=30)) == ()
    assert _gates(moved, seen + pd.Timedelta(seconds=31)) == (G.PROCESSED_LATE.value,)


@pytest.mark.parametrize("delta", [-0.001, 0.0, 29.999, 30.0])
def test_age_limit_just_before_at_and_after_the_observation(buy, delta):
    _, touch = buy
    reasons = _gates(touch, soon(touch, delta))
    if delta < 0:
        assert reasons == (G.OBSERVATION_AFTER_PROCESSING.value,)
    else:
        assert reasons == ()


def test_touch_on_a_state_after_the_entry_run_is_rejected(buy):
    """A touch read on a bar the engine has not processed (future structure): fail closed."""
    run, touch = buy
    future = run.res.observed_until + pd.Timedelta(hours=1)
    seen = future + pd.Timedelta(minutes=5)
    t = dataclasses.replace(
        touch, state_as_of=future, window_start=seen, window_end=seen, observed_at=seen
    )
    d = signal_engine(run).process(t, processed_at=soon(t)).decision
    assert d.outcome is SignalOutcome.REJECTED and d.risk_reasons == ("inputs_inconsistent",)


# -- failure modes -----------------------------------------------------------------------------


def test_exception_inside_risk_is_never_turned_into_a_decision(buy):
    run, touch = buy
    eng = signal_engine(run)

    def broken(*_a, **_k):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("adapter failure")

    eng._risk.assess = broken  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        eng.process(touch, processed_at=soon(touch))
    assert eng.ledger.decisions == () and eng.ledger.touch_ledger().accepts(touch)


def test_invalid_trade_signal_content_raises_instead_of_ready(buy):
    """A VALID plan whose prices break the signal invariants (injected) never becomes a
    decision: the construction raises and nothing is stored."""
    run, touch = buy
    eng = signal_engine(run)
    real = eng._risk.assess
    eng._risk.assess = lambda t, **k: dataclasses.replace(real(t, **k), rr_gross=float("nan"))  # type: ignore[method-assign]
    with pytest.raises(ValueError):
        eng.process(touch, processed_at=soon(touch))
    assert eng.ledger.decisions == ()


# -- contract and persistence ----------------------------------------------------------------


def _decisions(buy, sell):  # noqa: ANN001, ANN202
    (run_b, tb), (run_s, ts) = buy, sell
    return [
        signal_engine(run_b).process(tb, processed_at=soon(tb)).decision,  # READY
        signal_engine(run_s).process(ts, processed_at=soon(ts)).decision,  # READY
        signal_engine(run_b, signal=UNRESOLVED_SIGNAL).process(tb, processed_at=soon(tb)).decision,
        signal_engine(run_b, risk=CONFIG).process(tb, processed_at=soon(tb)).decision,
    ]


def test_contract_round_trip_keeps_every_field_exactly(buy, sell):
    outcomes = []
    for d in _decisions(buy, sell):
        text = json.dumps(d.to_dict(), sort_keys=True, allow_nan=False)
        back = SignalDecision.from_dict(json.loads(text))
        assert back == d and back.to_dict() == d.to_dict()
        for key in ("observed_at", "processed_at", "structure_as_of"):
            assert d.to_dict()[key].endswith("+00:00")
        outcomes.append(d.outcome)
    assert outcomes == [
        SignalOutcome.READY,
        SignalOutcome.READY,
        SignalOutcome.BLOCKED,
        SignalOutcome.REJECTED,
    ]


def test_contract_signal_fields_are_copied_from_the_risk_plan(buy, sell):
    for run, touch in (buy, sell):
        plan = engine(run, entry_run=parity_passed(run)).assess(touch)
        s = signal_engine(run).process(touch, processed_at=soon(touch)).decision.signal
        assert (s.entry_low, s.entry_high, s.sl_price, s.tp_price) == (
            plan.entry_low,
            plan.entry_high,
            plan.sl_price,
            plan.tp_price,
        )
        assert (s.rr, s.rr_gross, s.plan_id, s.setup_created_at) == (
            plan.rr_net,
            plan.rr_gross,
            plan.plan_id,
            plan.setup_created_at,
        )
        assert s.leverage.entry_price == plan.worst_entry and s.leverage.sl_price == plan.sl_price
        assert s.leverage.side is s.side and not s.leverage.includes_costs
        assert s.symbol == touch.symbol and s.price_basis == plan.price_basis


def test_contract_buy_never_becomes_sell(buy, sell):
    for (run, touch), side, label in ((buy, Side.BUY, "UPTREND"), (sell, Side.SELL, "DOWNTREND")):
        d = signal_engine(run).process(touch, processed_at=soon(touch)).decision
        assert d.side is side is d.signal.side is d.signal.leverage.side
        assert d.signal.trend_label == label


def test_batch_and_event_by_event_with_restart_give_the_same_history(tmp_path):
    run = up_run()
    from gold_forecast.strategy.entry import replay_bar_touches

    touches = [
        *quote_touches(run, 51, 97.8),
        *replay_bar_touches(run.res, run.series, run.spec).events,
    ]
    batch = [p.decision.to_dict() for p in signal_engine(run).process_many(touches)]
    store = SignalStore(tmp_path)
    one_by_one = []
    for t in touches:  # a restart from the store before every touch
        eng = signal_engine(run, ledger=store.load(run.res.symbol, SIM_SIGNAL.ledger_hash))
        one_by_one.append(
            eng.process(t, processed_at=t.observed_at, persist=store.record).decision.to_dict()
        )
    assert one_by_one == batch
    assert [d.to_dict() for d in store.read_log()] == batch


def test_store_files_hold_no_secret_like_keys(buy, tmp_path):
    run, touch = buy
    store = SignalStore(tmp_path)
    store.record(signal_engine(run).process(touch, processed_at=soon(touch)))
    for path in (store.ledger_path, store.log_path):
        text = path.read_text(encoding="utf-8").lower()
        assert not any(k in text for k in ("token", "password", "api_key", "secret", "login"))


def test_ledger_rejects_a_stored_duplicate_answer(buy):
    run, touch = buy
    eng = signal_engine(run)
    eng.process(touch, processed_at=soon(touch))
    dup = eng.process(touch, processed_at=soon(touch))  # stored decision returned
    assert not dup.is_new
    with pytest.raises(ValueError):
        SignalLedger(eng.ledger.symbol, eng.ledger.params_hash, eng.ledger.decisions * 2)
