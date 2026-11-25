"""Regression tests of the Telegram Notification Engine review (Context 09 - Prompt #18).

R1 a non-object delivery snapshot raised ``AttributeError`` instead of ``DeliveryStoreError``;
R2 a label with a Unicode line / paragraph separator added lines to the message (TG-02, TG-03);
R3 a clock failure after Telegram answered discarded the known result (``SENDING`` kept ->
resend after a restart although the ``message_id`` was known - TG-11); a backward clock
recorded a send time before the attempt; R4 tampered records (non-integer counters, non-string
error, malformed text hash) were loaded; R5 ``BotApiTransport.send_message`` raised on an
unencodable text instead of returning a classified result. Plus review checks: real Bot API
error bodies, Signal -> Telegram integration after a restart. Fake transport only (no network).
"""

from __future__ import annotations

import dataclasses
import json

import pandas as pd
import pytest

from gold_forecast.notify import (
    BotApiTransport,
    DeliveryStatus,
    DeliveryStore,
    DeliveryStoreError,
    DispatchAction,
    MessageFormatError,
    SendOutcome,
    classify_response,
    format_signal_message,
)
from gold_forecast.notify.models import DeliveryRecord, DeliveryState
from notify_fixtures import (
    CHAT_A,
    FAKE_TOKEN,
    LIVE_SIM,
    TICK,
    FakeClock,
    FakeTelegramTransport,
    ok,
    ready,
    service,
    signal_variant,
    start,
    unknown,
)

pytestmark = pytest.mark.usefixtures("no_network")


# -- R1: store content that is not an object ------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        "[1, 2]",
        "42",
        '"text"',
        "null",
        '{"schema": "telegram_deliveries/v1", "records": {"a": 1}}',
        '{"schema": "telegram_deliveries/v1", "records": [1]}',
    ],
)
def test_r1_non_object_snapshot_is_a_store_error(tmp_path, content):  # noqa: ANN001
    (tmp_path / "telegram_deliveries.json").write_text(content, encoding="utf-8")
    with pytest.raises(DeliveryStoreError):
        DeliveryStore(tmp_path).load()


def test_r1_non_object_log_line_is_a_store_error(tmp_path):  # noqa: ANN001
    (tmp_path / "telegram_deliveries.jsonl").write_text("[1]\n", encoding="utf-8")
    with pytest.raises(DeliveryStoreError):
        list(DeliveryStore(tmp_path).read_log())


def test_r1_service_refuses_to_start_on_a_non_object_snapshot(tmp_path):  # noqa: ANN001
    (tmp_path / "telegram_deliveries.json").write_text("[]", encoding="utf-8")
    transport = FakeTelegramTransport()
    with pytest.raises(DeliveryStoreError):
        service(transport=transport, store=DeliveryStore(tmp_path))
    assert transport.calls == []


# -- R2: line separators in labels ----------------------------------------------------------


@pytest.mark.parametrize("bad", ["XAU USDT", "XAU USDT", " XAUUSDT", "XAUUSDT "])
def test_r2_contract_label_cannot_add_lines(bad):  # noqa: ANN001
    sig = signal_variant(ready(), leverage_changes={"contract": bad})
    with pytest.raises(MessageFormatError):
        format_signal_message(sig, tick_size=TICK, settings=LIVE_SIM)


@pytest.mark.parametrize("kind", ["buy", "sell"])
def test_r2_message_has_exactly_ten_lines(kind):  # noqa: ANN001
    text = format_signal_message(ready(kind).signal, tick_size=TICK, settings=LIVE_SIM)
    assert len(text.splitlines()) == 10
    assert " " not in text and " " not in text


# -- R3: the clock read after Telegram answered ---------------------------------------------


class _FailingAfterFirst:
    def __init__(self, clock: FakeClock) -> None:
        self.clock, self.calls = clock, 0

    def __call__(self) -> pd.Timestamp:
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("clock unavailable")
        return self.clock()


def test_r3_clock_failure_after_send_keeps_the_delivery(tmp_path):  # noqa: ANN001
    d = ready()
    transport = FakeTelegramTransport(ok(901))
    store = DeliveryStore(tmp_path)
    svc = service(d, transport=transport, clock=_FailingAfterFirst(start(d)), store=store)
    out = svc.handle(d)
    assert out.results[0].action is DispatchAction.SENT
    rec = store.load().records[0]
    assert rec.status is DeliveryStatus.DELIVERED and rec.message_id == 901
    assert rec.delivered_at == rec.last_attempt_at
    # restart: nothing is sent again
    again = FakeTelegramTransport()
    svc2 = service(d, transport=again, clock=start(d, 5.0), store=DeliveryStore(tmp_path))
    assert svc2.handle(d).results[0].action is DispatchAction.ALREADY_FINAL
    assert again.calls == []


class _Backward:
    def __init__(self, first: pd.Timestamp) -> None:
        self.values = [first, first - pd.Timedelta(seconds=30)]

    def __call__(self) -> pd.Timestamp:
        return self.values.pop(0) if len(self.values) > 1 else self.values[0]


def test_r3_backward_clock_never_precedes_the_attempt():
    d = ready()
    t0 = d.processed_at + pd.Timedelta(seconds=1)
    svc = service(d, transport=FakeTelegramTransport(unknown()), clock=_Backward(t0))
    rec = svc.handle(d).results[0].record
    assert rec.status is DeliveryStatus.RETRY_WAIT
    assert rec.updated_at >= rec.last_attempt_at == t0
    assert rec.next_attempt_at == t0 + pd.Timedelta(seconds=5)  # TG-17: 5 s after attempt 1


# -- R4: tampered records -------------------------------------------------------------------


def _stored_record() -> dict:
    d = ready()
    svc = service(d, transport=FakeTelegramTransport(unknown()))
    return svc.handle(d).results[0].record.to_dict()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("unknown_outcomes", 0.5),
        ("unknown_outcomes", True),
        ("attempts", 1.0),
        ("last_error", 123),
        ("last_error", None),
        ("text_sha256", "not-a-hash"),
        ("text_sha256", "A" * 64),
        ("status", "SENT"),
    ],
)
def test_r4_tampered_record_is_refused(key, value):  # noqa: ANN001
    data = _stored_record()
    DeliveryRecord.from_dict(data)  # the untouched record loads
    data[key] = value
    with pytest.raises((ValueError, TypeError)):
        DeliveryRecord.from_dict(data)


def test_r4_tampered_snapshot_fails_closed(tmp_path):  # noqa: ANN001
    data = _stored_record()
    data["unknown_outcomes"] = 0.5
    snapshot = {"schema": "telegram_deliveries/v1", "records": [data]}
    (tmp_path / "telegram_deliveries.json").write_text(json.dumps(snapshot), encoding="utf-8")
    with pytest.raises(DeliveryStoreError):
        DeliveryStore(tmp_path).load()


def test_r4_status_string_is_coerced_to_the_enum():
    rec = DeliveryRecord.from_dict(_stored_record())
    raw = dataclasses.replace(rec, status="RETRY_WAIT")
    assert raw.status is DeliveryStatus.RETRY_WAIT and not raw.terminal
    assert DeliveryState((raw,)).get(raw.delivery_id) == rec


# -- R5: transport never raises -------------------------------------------------------------


def _never_called(request, timeout):  # noqa: ANN001, ANN202
    raise AssertionError("the opener must not be called")


@pytest.mark.parametrize("text", ["bad \ud800 surrogate", None, 42])
def test_r5_unencodable_text_is_a_classified_result(text):  # noqa: ANN001
    t = BotApiTransport(
        FAKE_TOKEN,
        api_base_url="https://api.telegram.org",
        timeout_seconds=5,
        opener=_never_called,
    )
    result = t.send_message(CHAT_A, text)
    assert result.outcome is SendOutcome.PERMANENT
    assert FAKE_TOKEN not in result.error and CHAT_A not in result.error


# -- review checks: real Bot API error bodies -----------------------------------------------


def _body(**data: object) -> bytes:
    return json.dumps(data).encode()


def test_review_group_migrated_is_permanent_and_new_chat_not_stored():
    body = _body(
        ok=False,
        error_code=400,
        description="Bad Request: group chat was upgraded to a supergroup chat",
        parameters={"migrate_to_chat_id": -1009999999999},
    )
    r = classify_response(400, body, secrets=(FAKE_TOKEN, CHAT_A))
    assert r.outcome is SendOutcome.PERMANENT and not r.retryable
    assert "-1009999999999" not in r.error


@pytest.mark.parametrize(
    ("status", "description", "code"),
    [
        (400, "Bad Request: message is too long", 400),
        (403, "Forbidden: bot was blocked by the user", 403),
        (401, "Unauthorized", 401),
        (404, "Not Found", 404),
    ],
)
def test_review_config_errors_are_never_retried(status, description, code):  # noqa: ANN001
    r = classify_response(status, _body(ok=False, error_code=code, description=description))
    assert r.outcome is SendOutcome.PERMANENT and r.error_code == code


def test_review_429_retry_after_is_kept():
    body = _body(
        ok=False,
        error_code=429,
        description="Too Many Requests: retry after 35",
        parameters={"retry_after": 35},
    )
    r = classify_response(429, body)
    assert r.outcome is SendOutcome.RATE_LIMITED and r.retry_after_seconds == 35.0


def test_review_token_in_description_is_redacted():
    body = _body(ok=False, error_code=400, description=f"bad /bot{FAKE_TOKEN}/ chat {CHAT_A}")
    r = classify_response(400, body, secrets=(FAKE_TOKEN, CHAT_A))
    assert FAKE_TOKEN not in r.error and CHAT_A not in r.error


# -- review checks: Signal -> Telegram after a restart --------------------------------------


def test_review_restart_with_a_stale_sending_claim_resends_once_and_counts_unknown(tmp_path):  # noqa: ANN001
    """TG-11: a crash after the claim leaves SENDING; the restart counts an unknown outcome and
    may resend (possible duplicate, accepted), then the record is final."""
    d = ready()
    store = DeliveryStore(tmp_path)

    class _Crash:
        calls: list = []

        def send_message(self, chat_id: str, text: str):  # noqa: ANN201
            raise KeyboardInterrupt  # process killed during the call

    svc = service(d, transport=_Crash(), store=store)
    with pytest.raises(KeyboardInterrupt):
        svc.handle(d)
    assert store.load().records[0].status is DeliveryStatus.SENDING
    transport = FakeTelegramTransport(ok(55))
    svc2 = service(d, transport=transport, clock=start(d, 2.0), store=DeliveryStore(tmp_path))
    rec = svc2.handle(d).results[0].record
    assert rec.status is DeliveryStatus.DELIVERED and rec.attempts == 2
    assert rec.unknown_outcomes == 1 and len(transport.calls) == 1
    assert svc2.handle(d).results[0].action is DispatchAction.ALREADY_FINAL
    assert len(transport.calls) == 1
