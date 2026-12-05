"""Offline end-to-end: Entry touch -> Risk -> Signal Engine (+ SignalStore) -> Telegram service.

Real engines on the hand-built scenario E fixtures (``risk_fixtures``, ``signal_fixtures``);
``READY`` exists only with the explicit simulation switches (fees 0, quote age 30 s, ATR parity
PASSED, ``LIVE_SIM`` deadline 60 s). The transport is a fake (``FakeTelegramTransport``) - no
network (``no_network``). Integration cases of the Prompt #17 checklist (section 12 E).
"""

from __future__ import annotations

import hashlib

import pandas as pd
import pytest

from gold_forecast.notify import (
    DeliveryStatus,
    DeliveryStore,
    DispatchAction,
    IneligibleReason,
    NotificationService,
    TelegramConfigError,
    build_notification_service,
)
from gold_forecast.signals import SignalOutcome, SignalStore
from gold_forecast.strategy.entry import replay_bar_touches
from notify_fixtures import (
    CHAT_A,
    FAKE_TOKEN,
    LIVE_SIM,
    FakeClock,
    FakeTelegramTransport,
    rate_limited,
)
from risk_fixtures import CONFIG, buy_confluence, sell_confluence
from signal_fixtures import UNRESOLVED_SIGNAL, signal_engine, soon
from test_notify_formatter import BUY_TEXT, SELL_TEXT

pytestmark = pytest.mark.usefixtures("no_network")


def run_signal(kind: str, tmp_path, **engine_kwargs):  # noqa: ANN001, ANN003, ANN201
    run, touch = (buy_confluence if kind == "buy" else sell_confluence)()
    store = SignalStore(tmp_path / "signals")
    engine = signal_engine(run, **engine_kwargs)
    processing = engine.process(touch, processed_at=soon(touch), persist=store.record)
    return run, touch, engine, store, processing


def notifier(run, tmp_path, decision, *, transport=None, seconds=1.0):  # noqa: ANN001, ANN201
    clock = FakeClock(decision.processed_at + pd.Timedelta(seconds=seconds))
    svc = NotificationService(
        settings=LIVE_SIM,
        spec=run.spec,
        transport=transport or FakeTelegramTransport(),
        destinations=(CHAT_A,),
        store=DeliveryStore(tmp_path / "signals"),
        clock=clock,
        secrets=(FAKE_TOKEN,),
    )
    return svc, clock


@pytest.mark.parametrize(("kind", "text"), [("buy", BUY_TEXT), ("sell", SELL_TEXT)])
def test_e1_e2_ready_signal_is_formatted_sent_and_recorded(kind, text, tmp_path):
    run, _, _, store, p = run_signal(kind, tmp_path)
    assert p.is_new and p.decision.deliverable
    fake = FakeTelegramTransport()
    svc, _ = notifier(run, tmp_path, p.decision, transport=fake)
    out = svc.handle(p.decision)
    assert out.sent == 1 and [c.text for c in fake.calls] == [text]
    (r,) = out.results
    assert (
        r.record.status is DeliveryStatus.DELIVERED and r.record.signal_id == p.decision.decision_id
    )


def test_e3_blocked_signal_never_calls_the_transport(tmp_path):
    run, _, _, _, p = run_signal("buy", tmp_path, signal=UNRESOLVED_SIGNAL, parity=False)
    assert p.decision.outcome is SignalOutcome.BLOCKED
    fake = FakeTelegramTransport()
    svc, _ = notifier(run, tmp_path, p.decision, transport=fake)
    out = svc.handle(p.decision)
    assert out.results == () and fake.calls == []
    run2, _, _, _, p2 = run_signal("buy", tmp_path / "rej", risk=CONFIG)  # repo Risk config
    assert p2.decision.outcome is SignalOutcome.REJECTED
    assert svc.handle(p2.decision).results == () and fake.calls == []


def test_e4_missing_token_or_destination_is_a_config_error_and_sends_nothing(tmp_path):
    run, _, _, _, p = run_signal("buy", tmp_path)
    for environ in ({}, {"TELEGRAM_BOT_TOKEN": FAKE_TOKEN}, {"TELEGRAM_CHAT_IDS": CHAT_A}):
        with pytest.raises(TelegramConfigError) as err:
            build_notification_service(
                settings=LIVE_SIM, spec=run.spec, store=None, environ=environ
            )
        assert FAKE_TOKEN not in str(err.value) and CHAT_A not in str(err.value)


def test_e5_rate_limit_is_honoured_and_bounded(tmp_path):
    run, _, _, _, p = run_signal("buy", tmp_path)
    fake = FakeTelegramTransport(rate_limited(2), rate_limited(20), None)
    svc, clock = notifier(run, tmp_path, p.decision, transport=fake)
    actions = []
    for _ in range(40):  # a runner polling every second
        actions.append(svc.handle(p.decision).results[0].action)
        clock.advance(1)
    assert len(fake.calls) == 3  # 429 -> wait 5 s; 429 retry_after 20 -> wait 20 s; delivered
    assert actions.count(DispatchAction.SENT) == 1
    assert actions.count(DispatchAction.RETRY_SCHEDULED) == 2


def test_e6_polling_and_restart_from_both_stores_do_not_resend(tmp_path):
    run, touch, engine, store, p = run_signal("buy", tmp_path)
    ledger_file = store.ledger_path.read_bytes()
    fake = FakeTelegramTransport()
    svc, clock = notifier(run, tmp_path, p.decision, transport=fake)
    svc.handle_many(engine.ledger.ready())
    # polling: the Signal Engine answers the same touch with the stored decision (is_new False)
    again = engine.process(touch, processed_at=soon(touch, 3), persist=store.record)
    assert not again.is_new and again.decision == p.decision
    svc.handle_many(engine.ledger.ready())
    # restart: both stores reloaded, the READY decision is still in ledger.ready()
    ledger = store.load(p.decision.symbol, engine.settings.ledger_hash)
    fake2 = FakeTelegramTransport()
    svc2, _ = notifier(run, tmp_path, p.decision, transport=fake2, seconds=5)
    outs = svc2.handle_many(ledger.ready())
    assert len(fake.calls) == 1 and fake2.calls == []
    assert [o.results[0].action for o in outs] == [DispatchAction.ALREADY_FINAL]
    assert store.ledger_path.read_bytes() == ledger_file  # SIGNAL-003: ledger never edited here


def test_e7_leverage_line_follows_the_signal_contract(tmp_path):
    run, _, _, _, p = run_signal("buy", tmp_path)
    fake = FakeTelegramTransport()
    svc, _ = notifier(run, tmp_path, p.decision, transport=fake)
    svc.handle(p.decision)
    lev = p.decision.signal.leverage
    assert lev.entry_price == p.decision.signal.entry_high  # SIGNAL-006: worst-case entry
    assert int(lev.leverage_theoretical) == 52
    assert "Leverage (Binance BTCUSDT, tham khảo): 52x" in fake.calls[0].text


def test_e8_replayed_history_has_no_live_side_effect(tmp_path):
    run, _ = buy_confluence()
    engine = signal_engine(run)
    replayed = engine.process_many(replay_bar_touches(run.res, run.series, run.spec).events)
    assert replayed and all(not x.decision.deliverable for x in replayed)  # SIGNAL-004
    fake = FakeTelegramTransport()
    svc = NotificationService(
        settings=LIVE_SIM,
        spec=run.spec,
        transport=fake,
        destinations=(CHAT_A,),
        clock=FakeClock(pd.Timestamp("2026-01-20T00:00:00Z")),
    )
    for x in replayed:
        assert svc.handle(x.decision).results == ()
    assert fake.calls == [] and svc.state.records == ()


def test_e8_stored_ready_replayed_after_the_deadline_expires_unsent(tmp_path):
    run, _, engine, _, p = run_signal("buy", tmp_path)
    fake = FakeTelegramTransport()
    svc, _ = notifier(run, tmp_path, p.decision, transport=fake, seconds=3600)
    (out,) = svc.handle_many(engine.ledger.ready())
    assert out.eligibility.reasons == (IneligibleReason.DEADLINE_PASSED,)
    assert out.results[0].record.status is DeliveryStatus.EXPIRED and fake.calls == []


def test_notification_layer_does_not_change_the_signal(tmp_path):
    run, _, engine, store, p = run_signal("sell", tmp_path)
    before = p.decision.to_dict()
    digest = hashlib.sha256(store.ledger_path.read_bytes()).hexdigest()
    svc, _ = notifier(run, tmp_path, p.decision)
    svc.handle(p.decision)
    assert (
        p.decision.to_dict() == before
        and engine.ledger.get(p.decision.setup_identity) == p.decision
    )
    assert hashlib.sha256(store.ledger_path.read_bytes()).hexdigest() == digest
