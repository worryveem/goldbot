"""Delivery orchestration: state, de-duplication, retry, deadline, restart, crash windows.

Rules: TG-05, TG-09 (one alert per setup identity, no resend), TG-11 (at-least-once within the
deadline, never exactly-once), TG-12 (configured destinations only, secrets in .env), TG-17
(3 attempts, 5 s x 2^n backoff, ``retry_after``), ENG-40 / ENG-41 (no secret in logs / files).
Fake transport + fake clock; no network (``no_network``).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import threading

import pandas as pd
import pytest

from gold_forecast.notify import (
    DeliveryRecord,
    DeliveryState,
    DeliveryStatus,
    DeliveryStore,
    DeliveryStoreError,
    DispatchAction,
    IneligibleReason,
    NotificationService,
    SendOutcome,
    SendResult,
    TelegramConfigError,
    build_notification_service,
)
from notify_fixtures import (
    CHAT_A,
    CHAT_B,
    FAKE_TOKEN,
    LIVE_SIM,
    NO_DEADLINE_TG,
    REPO_TG,
    FakeTelegramTransport,
    blocked,
    permanent,
    rate_limited,
    ready,
    rejected,
    service,
    spec,
    start,
    transient,
    unknown,
    with_zone,
)

pytestmark = pytest.mark.usefixtures("no_network")
A = DispatchAction
S = DeliveryStatus


def only(outcome):  # noqa: ANN001, ANN201
    (r,) = outcome.results
    return r


# -- happy path, de-duplication -------------------------------------------------------------


def test_tg_05_ready_buy_is_delivered_once_with_telegram_evidence(tmp_path):
    d = ready("buy")
    fake = FakeTelegramTransport()
    clock = start(d)
    svc = service(d, transport=fake, clock=clock, store=DeliveryStore(tmp_path))
    out = svc.handle(d)
    r = only(out)
    assert out.eligibility.eligible and out.sent == 1 and r.action is A.SENT
    rec = r.record
    assert rec.status is S.DELIVERED and rec.message_id == 101 and rec.attempts == 1
    assert rec.processed_at == d.processed_at and rec.delivered_at == clock.t
    assert rec.signal_id == d.decision_id and rec.notification_type == "trade_signal"
    assert [c.chat_id for c in fake.calls] == [CHAT_A]
    assert fake.calls[0].text.startswith("XAUUSD | H1 | BUY\n")
    log = list(DeliveryStore(tmp_path).read_log())
    assert [x.status for x in log] == [S.SENDING, S.DELIVERED]  # claim persisted before the send
    assert DeliveryStore(tmp_path).load().get(rec.delivery_id) == rec


def test_tg_09_repeated_polling_never_sends_twice():
    d = ready()
    fake = FakeTelegramTransport()
    svc = service(d, transport=fake)
    first = svc.handle(d)
    for _ in range(5):
        again = svc.handle(d)
        assert only(again).action is A.ALREADY_FINAL and again.transport_calls == 0
    assert len(fake.calls) == 1 and only(first).record == only(again).record


def test_tg_12_each_destination_is_tracked_independently():
    d = ready()
    fake = FakeTelegramTransport(permanent(403), None)  # A blocked the bot, B accepts
    svc = service(d, transport=fake, destinations=(CHAT_A, CHAT_B))
    out = svc.handle(d)
    by_ref = {r.destination_ref: r for r in out.results}
    assert len(by_ref) == 2 and len({r.record.delivery_id for r in out.results}) == 2
    statuses = sorted(r.record.status.value for r in out.results)
    assert statuses == ["DELIVERED", "FAILED"]
    assert svc.handle(d).transport_calls == 0  # both final: nothing resent
    assert [c.chat_id for c in fake.calls] == [CHAT_A, CHAT_B]


def test_tg_09_two_events_with_the_same_prices_are_not_merged():
    d1 = ready()
    d2 = with_zone(d1, "zone_other_setup")
    assert d1.signal.entry_low == d2.signal.entry_low and d1.decision_id != d2.decision_id
    fake = FakeTelegramTransport()
    svc = service(d1, transport=fake)
    o1, o2 = svc.handle_many([d1, d2])
    assert o1.sent == o2.sent == 1 and len(fake.calls) == 2
    assert only(o1).record.delivery_id != only(o2).record.delivery_id
    assert "ID: " + d2.decision_id in fake.calls[1].text


# -- not sent ---------------------------------------------------------------------------------


@pytest.mark.parametrize("make", [blocked, rejected], ids=["blocked", "rejected"])
def test_signal_004_non_ready_decisions_never_reach_the_transport(make):
    fake = FakeTelegramTransport()
    svc = service(ready(), transport=fake)
    out = svc.handle(make())
    assert out.results == () and fake.calls == [] and svc.state.records == ()
    assert IneligibleReason.NOT_READY in out.eligibility.reasons


def test_tg_11_repository_settings_send_nothing():
    d = ready()
    svc = service(d, settings=REPO_TG)  # enabled false (deadline 120 s)
    out = svc.handle(d)
    assert out.results == () and svc.state.records == ()
    enabled = dataclasses.replace(NO_DEADLINE_TG, enabled=True)  # deadline null
    fake = FakeTelegramTransport()
    out = service(d, transport=fake, settings=enabled).handle(d)
    assert out.eligibility.reasons == (IneligibleReason.DEADLINE_UNRESOLVED,)
    assert fake.calls == []


def test_tg_11_expired_before_the_first_attempt_is_stored_and_never_sent():
    d = ready()
    fake = FakeTelegramTransport()
    svc = service(d, transport=fake, clock=start(d, 61), destinations=(CHAT_A, CHAT_B))
    out = svc.handle(d)
    assert [r.action for r in out.results] == [A.EXPIRED, A.EXPIRED]
    assert all(r.record.status is S.EXPIRED and r.record.attempts == 0 for r in out.results)
    assert fake.calls == []
    assert all(r.action is A.ALREADY_FINAL for r in svc.handle(d).results)


def test_format_error_sends_nothing_and_stores_nothing():
    d = ready()
    fake = FakeTelegramTransport()
    bad_spec = dataclasses.replace(spec(), trade_tick_size=0.05)  # SL 96.52 off this grid
    svc = NotificationService(
        settings=LIVE_SIM,
        spec=bad_spec,
        transport=fake,
        destinations=(CHAT_A,),
        clock=start(d),
    )
    out = svc.handle(d)
    assert out.format_error and out.results == () and fake.calls == []


# -- retry, rate limit, attempts, deadline ----------------------------------------------------


def test_tg_17_transient_error_is_retried_after_the_backoff():
    d = ready()
    fake = FakeTelegramTransport(transient(500), None)
    clock = start(d)
    svc = service(d, transport=fake, clock=clock)
    r1 = only(svc.handle(d))
    assert r1.action is A.RETRY_SCHEDULED and r1.record.status is S.RETRY_WAIT
    assert r1.record.next_attempt_at == clock.t + pd.Timedelta(seconds=5)
    clock.advance(3)
    assert only(svc.handle(d)).action is A.WAITING and len(fake.calls) == 1  # no busy retry
    clock.advance(2)
    r3 = only(svc.handle(d))
    assert r3.action is A.SENT and r3.record.attempts == 2 and len(fake.calls) == 2
    assert r3.record.first_attempt_at == d.processed_at + pd.Timedelta(seconds=1)


@pytest.mark.parametrize(("retry_after", "wait"), [(30, 30), (1, 5), (None, 5), (5, 5)])
def test_tg_17_rate_limit_waits_max_of_backoff_and_retry_after(retry_after, wait):
    d = ready()
    clock = start(d)
    svc = service(d, transport=FakeTelegramTransport(rate_limited(retry_after)), clock=clock)
    rec = only(svc.handle(d)).record
    assert rec.status is S.RETRY_WAIT and rec.last_outcome == "RATE_LIMITED"
    assert rec.next_attempt_at == clock.t + pd.Timedelta(seconds=wait)


def test_tg_17_attempts_are_bounded_and_never_spin():
    d = ready()
    fake = FakeTelegramTransport(transient(502), transient(503), transient(500), None)
    clock = start(d)
    svc = service(d, transport=fake, clock=clock)
    assert only(svc.handle(d)).record.next_attempt_at == clock.t + pd.Timedelta(seconds=5)
    clock.advance(5)
    assert only(svc.handle(d)).record.next_attempt_at == clock.t + pd.Timedelta(seconds=10)
    clock.advance(10)
    last = only(svc.handle(d))
    assert last.action is A.FAILED and last.record.status is S.FAILED
    assert last.record.attempts == 3 and last.record.last_error.startswith("attempts_exhausted")
    for _ in range(10):
        clock.advance(1)
        assert only(svc.handle(d)).action is A.ALREADY_FINAL
    assert len(fake.calls) == 3


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_tg_17_permanent_errors_are_not_retried(code):
    d = ready()
    fake = FakeTelegramTransport(permanent(code, "Bad"))
    clock = start(d)
    svc = service(d, transport=fake, clock=clock)
    rec = only(svc.handle(d)).record
    assert rec.status is S.FAILED and rec.attempts == 1 and rec.last_error.startswith(str(code))
    clock.advance(30)
    assert only(svc.handle(d)).action is A.ALREADY_FINAL and len(fake.calls) == 1


def test_tg_11_a_retry_beyond_the_deadline_expires():
    d = ready()
    clock = start(d, 57)  # next attempt would be at +62 s > 60 s
    svc = service(d, transport=FakeTelegramTransport(transient(500)), clock=clock)
    rec = only(svc.handle(d)).record
    assert rec.status is S.EXPIRED and rec.last_error.startswith("deadline_before_next_attempt")


def test_tg_11_waiting_record_expires_when_polled_after_the_deadline():
    d = ready()
    fake = FakeTelegramTransport(rate_limited(30))
    clock = start(d, 20)
    svc = service(d, transport=fake, clock=clock)
    assert only(svc.handle(d)).record.status is S.RETRY_WAIT  # next at +50 s
    clock.advance(45)  # +65 s: past the deadline
    r = only(svc.handle(d))
    assert r.action is A.EXPIRED and r.record.attempts == 1 and len(fake.calls) == 1


def test_unknown_outcome_is_counted_and_retried_at_least_once():
    d = ready()
    fake = FakeTelegramTransport(unknown(), None)
    clock = start(d)
    svc = service(d, transport=fake, clock=clock)
    rec = only(svc.handle(d)).record
    assert rec.status is S.RETRY_WAIT and rec.unknown_outcomes == 1
    clock.advance(5)
    rec = only(svc.handle(d)).record
    assert rec.status is S.DELIVERED and rec.unknown_outcomes == 1 and len(fake.calls) == 2


def test_transport_exception_or_bad_return_is_an_unknown_outcome():
    d = ready()
    fake = FakeTelegramTransport(RuntimeError(f"socket {FAKE_TOKEN}"), lambda c, t: "sent")
    clock = start(d)
    svc = service(d, transport=fake, clock=clock)
    rec = only(svc.handle(d)).record
    assert rec.last_outcome == "UNKNOWN" and FAKE_TOKEN not in rec.last_error
    clock.advance(5)
    rec = only(svc.handle(d)).record
    assert rec.last_outcome == "UNKNOWN" and rec.unknown_outcomes == 2


# -- restart, crash windows -------------------------------------------------------------------


def test_tg_05_restart_from_the_store_does_not_resend(tmp_path):
    d = ready()
    fake = FakeTelegramTransport()
    service(d, transport=fake, store=DeliveryStore(tmp_path)).handle(d)
    again = FakeTelegramTransport()
    restarted = service(d, transport=again, store=DeliveryStore(tmp_path))
    assert only(restarted.handle(d)).action is A.ALREADY_FINAL and again.calls == []


def test_restart_resumes_a_pending_retry(tmp_path):
    d = ready()
    clock = start(d)
    service(d, transport=FakeTelegramTransport(transient()), clock=clock,
            store=DeliveryStore(tmp_path)).handle(d)  # fmt: skip
    clock.advance(5)
    fake = FakeTelegramTransport()
    rec = only(service(d, transport=fake, clock=clock, store=DeliveryStore(tmp_path)).handle(d))
    assert rec.record.status is S.DELIVERED and rec.record.attempts == 2 and len(fake.calls) == 1


class FailingStore(DeliveryStore):
    """Store whose n-th ``record`` call raises (simulated crash / full disk)."""

    def __init__(self, directory, fail_on: int) -> None:  # noqa: ANN001
        super().__init__(directory)
        self.fail_on, self.n = fail_on, 0

    def record(self, state, record):  # noqa: ANN001, ANN201
        self.n += 1
        if self.n == self.fail_on:
            raise OSError("disk full")
        super().record(state, record)


def test_crash_before_send_sends_nothing(tmp_path):
    d = ready()
    fake = FakeTelegramTransport()
    svc = service(d, transport=fake, store=FailingStore(tmp_path, fail_on=1))
    with pytest.raises(DeliveryStoreError):
        svc.handle(d)  # the SENDING claim could not be written
    assert fake.calls == [] and svc.state.records == ()
    assert DeliveryStore(tmp_path).load().records == ()
    assert only(svc.handle(d)).action is A.SENT and len(fake.calls) == 1  # retry works


def test_tg_11_crash_after_send_before_persist_may_duplicate_at_least_once(tmp_path):
    d = ready()
    fake = FakeTelegramTransport()
    clock = start(d)
    svc = service(d, transport=fake, clock=clock, store=FailingStore(tmp_path, fail_on=2))
    with pytest.raises(DeliveryStoreError):
        svc.handle(d)  # Telegram accepted, DELIVERED could not be written
    assert len(fake.calls) == 1
    # same process: memory knows it was delivered -> no duplicate
    assert only(svc.handle(d)).action is A.ALREADY_FINAL and len(fake.calls) == 1
    # crash = new process: disk still has the SENDING claim -> unknown outcome -> sent again
    (disk,) = DeliveryStore(tmp_path).load().records
    assert disk.status is S.SENDING and disk.attempts == 1
    second = FakeTelegramTransport()
    clock.advance(10)
    rec = only(service(d, transport=second, clock=clock, store=DeliveryStore(tmp_path)).handle(d))
    assert len(second.calls) == 1  # the documented duplicate window (TG-11, never exactly-once)
    assert rec.record.status is S.DELIVERED and rec.record.attempts == 2
    assert rec.record.unknown_outcomes == 1 and "ID: " + d.decision_id in second.calls[0].text


def test_crash_after_persist_never_resends(tmp_path):
    d = ready()
    service(d, transport=FakeTelegramTransport(), store=DeliveryStore(tmp_path)).handle(d)
    fake = FakeTelegramTransport()
    svc = service(d, transport=fake, store=DeliveryStore(tmp_path))
    assert only(svc.handle(d)).action is A.ALREADY_FINAL and fake.calls == []


def test_stale_claim_with_exhausted_attempts_fails_without_sending(tmp_path):
    d = ready()
    clock = start(d)
    script = (transient(), transient())
    svc = service(d, transport=FakeTelegramTransport(*script), clock=clock,
                  store=FailingStore(tmp_path, fail_on=6))  # fmt: skip
    svc.handle(d)
    clock.advance(5)
    svc.handle(d)
    clock.advance(10)
    with pytest.raises(DeliveryStoreError):
        svc.handle(d)  # third claim written (call 5), its result write (call 6) fails
    fake = FakeTelegramTransport()
    restarted = service(d, transport=fake, clock=clock, store=DeliveryStore(tmp_path))
    r = only(restarted.handle(d))
    assert r.action is A.FAILED and r.record.unknown_outcomes == 1 and fake.calls == []


def test_tg_11_expiry_after_a_crash_marks_the_unknown_outcome(tmp_path):
    d = ready()
    clock = start(d)
    svc = service(d, transport=FakeTelegramTransport(), clock=clock,
                  store=FailingStore(tmp_path, fail_on=2))  # fmt: skip
    with pytest.raises(DeliveryStoreError):
        svc.handle(d)
    clock.advance(120)
    fake = FakeTelegramTransport()
    r = only(service(d, transport=fake, clock=clock, store=DeliveryStore(tmp_path)).handle(d))
    assert r.action is A.EXPIRED and r.record.unknown_outcomes == 1 and fake.calls == []


def test_concurrent_calls_send_once():
    d = ready()
    fake = FakeTelegramTransport(delay=0.05)
    svc = service(d, transport=fake)
    barrier = threading.Barrier(8)
    outcomes = []

    def worker() -> None:
        barrier.wait()
        outcomes.append(svc.handle(d))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(fake.calls) == 1
    assert sorted(only(o).action.value for o in outcomes) == ["ALREADY_FINAL"] * 7 + ["SENT"]


# -- persistence contract ---------------------------------------------------------------------


def test_store_round_trip_and_corruption_fails_closed(tmp_path):
    d = ready()
    store = DeliveryStore(tmp_path)
    service(d, store=store).handle(d)
    assert DeliveryStore(tmp_path).load() == store.load()
    raw = json.loads(store.state_path.read_text(encoding="utf-8"))
    for mutate in (
        lambda x: x.update(schema="other"),
        lambda x: x["records"][0].update(message_id=None),  # DELIVERED without evidence
        lambda x: x["records"][0].update(delivery_id="dlv_forged"),
        lambda x: x["records"][0].update(destination_ref=CHAT_A),  # raw chat id
        lambda x: x["records"][0].update(status="SENT"),
    ):
        bad = json.loads(json.dumps(raw))
        mutate(bad)
        store.state_path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(DeliveryStoreError):
            store.load()
    store.state_path.write_text('{"schema": "telegram_deliveries/v1", "records": [NaN]}')
    with pytest.raises(DeliveryStoreError):
        store.load()
    store.state_path.write_text("{not json")
    with pytest.raises(DeliveryStoreError):
        service(d, store=store)


def test_terminal_record_cannot_be_overwritten():
    d = ready()
    svc = service(d)
    rec = only(svc.handle(d)).record
    with pytest.raises(ValueError, match="final"):
        svc.state.put(rec.evolve(status=S.FAILED, message_id=None, delivered_at=None))
    with pytest.raises(ValueError):
        DeliveryState((rec, rec))


def test_record_invariants():
    rec = only(service(ready()).handle(ready())).record
    with pytest.raises(ValueError):
        rec.evolve(message_id=0)
    with pytest.raises(ValueError):
        rec.evolve(status=S.RETRY_WAIT, message_id=None, delivered_at=None)  # no next attempt
    with pytest.raises(ValueError):
        rec.evolve(unknown_outcomes=5)
    assert DeliveryRecord.from_dict(rec.to_dict()) == rec


def test_send_result_invariants():
    with pytest.raises(ValueError):
        SendResult(SendOutcome.DELIVERED)
    with pytest.raises(ValueError):
        SendResult(SendOutcome.TRANSIENT, message_id=5)
    with pytest.raises(ValueError):
        SendResult(SendOutcome.RATE_LIMITED, retry_after_seconds=float("nan"))


# -- configuration and secrets ----------------------------------------------------------------


def test_enabled_service_needs_a_transport_and_destinations():
    with pytest.raises(TelegramConfigError):
        NotificationService(settings=LIVE_SIM, spec=spec(), transport=None, destinations=(CHAT_A,))
    with pytest.raises(TelegramConfigError):
        NotificationService(
            settings=LIVE_SIM, spec=spec(), transport=FakeTelegramTransport(), destinations=()
        )
    with pytest.raises(TelegramConfigError):
        NotificationService(
            settings=LIVE_SIM,
            spec=spec(),
            transport=FakeTelegramTransport(),
            destinations=(CHAT_A, CHAT_A),
        )


class NoAccess(dict):
    def get(self, *_args, **_kwargs):  # noqa: ANN002, ANN003, ANN201
        raise AssertionError("secrets must not be read when notifications are disabled")


def test_disabled_build_reads_no_secret_and_sends_nothing():
    d = ready()
    svc = build_notification_service(
        settings=REPO_TG, spec=spec(), store=None, environ=NoAccess(), clock=start(d)
    )
    assert svc.handle(d).results == ()


@pytest.mark.parametrize(
    ("environ", "missing"),
    [
        ({}, "TELEGRAM_BOT_TOKEN"),
        ({"TELEGRAM_BOT_TOKEN": FAKE_TOKEN}, "TELEGRAM_CHAT_IDS"),
        ({"TELEGRAM_BOT_TOKEN": "  ", "TELEGRAM_CHAT_IDS": CHAT_A}, "TELEGRAM_BOT_TOKEN"),
    ],
)
def test_tg_12_missing_secret_is_a_clear_config_error(environ, missing):
    with pytest.raises(TelegramConfigError, match=missing):
        build_notification_service(settings=LIVE_SIM, spec=spec(), store=None, environ=environ)


def test_tg_12_live_build_uses_the_bot_api_transport_without_network(tmp_path, caplog):
    d = ready()
    requests = []

    class Resp:
        status = 200

        def read(self, _n: int = -1) -> bytes:
            return b'{"ok": true, "result": {"message_id": 9001}}'

        def close(self) -> None:
            pass

    def opener(request, timeout):  # noqa: ANN001, ANN202
        requests.append(request)
        return Resp()

    environ = {"TELEGRAM_BOT_TOKEN": FAKE_TOKEN, "TELEGRAM_CHAT_IDS": f"{CHAT_A}, {CHAT_B}"}
    svc = build_notification_service(
        settings=LIVE_SIM,
        spec=spec(),
        store=DeliveryStore(tmp_path),
        environ=environ,
        opener=opener,
        clock=start(d),
    )
    assert requests == []  # building sends nothing
    with caplog.at_level(logging.DEBUG, logger="gold_forecast.notify"):
        out = svc.handle(d)
    assert out.sent == 2 and len(requests) == 2
    assert all(r.record.message_id == 9001 for r in out.results)
    stored = (tmp_path / "telegram_deliveries.json").read_text(encoding="utf-8")
    stored += (tmp_path / "telegram_deliveries.jsonl").read_text(encoding="utf-8")
    for secret in (FAKE_TOKEN, CHAT_A, CHAT_B):  # ENG-40 / ENG-41
        assert secret not in stored and secret not in caplog.text and secret not in repr(svc)


def test_eng_41_errors_mentioning_a_chat_id_are_redacted(caplog):
    d = ready()
    fake = FakeTelegramTransport(permanent(400, f"Bad Request: chat {CHAT_A} not found"))
    with caplog.at_level(logging.INFO, logger="gold_forecast.notify"):
        rec = only(service(d, transport=fake).handle(d)).record
    assert CHAT_A not in rec.last_error and "***" in rec.last_error
    assert CHAT_A not in caplog.text and FAKE_TOKEN not in caplog.text
