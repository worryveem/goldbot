"""Telegram smoke test command (owner decision 2026-12-03): one fixed non-signal message per
destination, refuses without valid config / secrets / telegram.enabled / --confirm, no retry,
no state written, secrets never printed. Network is blocked (``no_network``); the transport is
a fake or a fake opener - nothing is ever sent from a test."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path

import pytest

from gold_forecast.config import PROJECT_ROOT
from gold_forecast.notify import SendOutcome, TelegramConfigError, TelegramCredentials
from gold_forecast.notify.models import destination_ref
from gold_forecast.notify.smoke import (
    EXIT_OK,
    EXIT_REFUSED,
    EXIT_SEND_FAILED,
    SMOKE_TEST_MESSAGE,
    cli,
    run_smoke_test,
)
from notify_fixtures import (
    CHAT_A,
    CHAT_B,
    FAKE_TOKEN,
    LIVE_SIM,
    REPO_TG,
    FakeTelegramTransport,
    permanent,
)

pytestmark = pytest.mark.usefixtures("no_network")

ENV = {"TELEGRAM_BOT_TOKEN": FAKE_TOKEN, "TELEGRAM_CHAT_IDS": f"{CHAT_A},{CHAT_B}"}
CREDS = TelegramCredentials(token=FAKE_TOKEN, chat_ids=(CHAT_A, CHAT_B))


class FakeResponse:
    def __init__(self, status: int, body: dict) -> None:
        self.status = status
        self._body = json.dumps(body).encode()

    def read(self, _n: int = -1) -> bytes:
        return self._body

    def close(self) -> None:
        pass


class FakeOpener:
    """Records the requests; answers each with the next scripted response."""

    def __init__(self, *responses: FakeResponse) -> None:
        self.responses = list(responses)
        self.requests: list = []

    def __call__(self, request, timeout):  # noqa: ANN001, ANN204
        self.requests.append((request, timeout))
        if self.responses:
            return self.responses.pop(0)
        return FakeResponse(200, {"ok": True, "result": {"message_id": 41 + len(self.requests)}})


def run(argv, *, environ=ENV, settings=LIVE_SIM, opener=None):  # noqa: ANN001, ANN201
    buf = io.StringIO()
    code = cli(argv, out=buf, environ=environ, settings_loader=lambda: settings, opener=opener)
    return code, buf.getvalue()


def test_sends_exactly_one_fixed_message_per_destination_without_retry():
    fake = FakeTelegramTransport(permanent(401, "Unauthorized"))
    results = run_smoke_test(LIVE_SIM, CREDS, fake)
    assert [c.chat_id for c in fake.calls] == [CHAT_A, CHAT_B]  # one attempt each, no retry
    assert all(c.text == SMOKE_TEST_MESSAGE for c in fake.calls)
    assert "NOT a trading signal" in SMOKE_TEST_MESSAGE
    assert [r.outcome for r in results] == [SendOutcome.PERMANENT, SendOutcome.DELIVERED]
    assert [r.destination_ref for r in results] == [
        destination_ref("telegram", CHAT_A),
        destination_ref("telegram", CHAT_B),
    ]


def test_disabled_settings_send_nothing():
    fake = FakeTelegramTransport()
    with pytest.raises(TelegramConfigError, match="enabled"):
        run_smoke_test(REPO_TG, CREDS, fake)
    assert fake.calls == []


def test_a_raising_transport_is_reported_without_leaking():
    fake = FakeTelegramTransport(RuntimeError(f"boom {FAKE_TOKEN}"))
    (first, second) = run_smoke_test(LIVE_SIM, CREDS, fake)
    assert first.outcome is SendOutcome.UNKNOWN and FAKE_TOKEN not in first.error
    assert second.delivered and len(fake.calls) == 2


def test_cli_delivered_everywhere_exits_zero_and_hides_secrets():
    opener = FakeOpener()
    code, text = run(["--confirm"], opener=opener)
    assert code == EXIT_OK and "SMOKE TEST PASSED" in text
    assert len(opener.requests) == 2  # one request per destination
    for request, timeout in opener.requests:
        assert request.full_url.startswith("https://api.telegram.org/bot")
        assert request.full_url.endswith("/sendMessage") and request.get_method() == "POST"
        assert json.loads(request.data)["text"] == SMOKE_TEST_MESSAGE
        assert "parse_mode" not in json.loads(request.data)  # plain text (D-020 a)
        assert timeout == LIVE_SIM.request_timeout_seconds
    assert FAKE_TOKEN not in text and CHAT_A not in text and CHAT_B not in text
    assert destination_ref("telegram", CHAT_A) in text


def test_cli_invalid_token_fails_clearly_and_is_not_retried():
    body = {"ok": False, "error_code": 401, "description": f"Unauthorized {FAKE_TOKEN}"}
    opener = FakeOpener(FakeResponse(401, body), FakeResponse(401, body))
    code, text = run(["--confirm"], opener=opener)
    assert code == EXIT_SEND_FAILED and "SMOKE TEST FAILED" in text and "PERMANENT" in text
    assert len(opener.requests) == 2 and FAKE_TOKEN not in text


@pytest.mark.parametrize(
    ("environ", "needle"),
    [
        ({}, "TELEGRAM_BOT_TOKEN is not set"),
        ({"TELEGRAM_BOT_TOKEN": FAKE_TOKEN}, "TELEGRAM_CHAT_IDS is not set"),
        ({"TELEGRAM_BOT_TOKEN": "not-a-token", "TELEGRAM_CHAT_IDS": CHAT_A}, "malformed"),
        ({"TELEGRAM_BOT_TOKEN": FAKE_TOKEN, "TELEGRAM_CHAT_IDS": "abc"}, "malformed"),
    ],
)
def test_cli_invalid_secrets_refuse_without_any_request(environ, needle):
    opener = FakeOpener()
    code, text = run(["--confirm"], environ=environ, opener=opener)
    assert code == EXIT_REFUSED and "REFUSED" in text and needle in text
    assert opener.requests == [] and "not-a-token" not in text


def test_cli_invalid_config_refuses():
    def broken():  # noqa: ANN202
        raise TelegramConfigError("algorithm must be telegram_v1_1")

    buf = io.StringIO()
    code = cli(["--confirm"], out=buf, environ=ENV, settings_loader=broken, opener=FakeOpener())
    assert code == EXIT_REFUSED and "configs/notify.yaml invalid" in buf.getvalue()


def test_cli_repository_config_is_disabled_and_refuses():
    assert REPO_TG.enabled is False  # Telegram disabled by default
    opener = FakeOpener()
    code, text = run(["--confirm"], settings=REPO_TG, opener=opener)
    assert code == EXIT_REFUSED and "telegram.enabled is false" in text
    assert opener.requests == []


def test_cli_without_confirm_sends_nothing():
    opener = FakeOpener()
    code, text = run([], opener=opener)
    assert code == EXIT_REFUSED and "--confirm" in text and opener.requests == []


def test_cli_writes_no_state(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    before = sorted(p for p in PROJECT_ROOT.joinpath("data").rglob("*") if p.is_file())
    assert run(["--confirm"], opener=FakeOpener())[0] == EXIT_OK
    after = sorted(p for p in PROJECT_ROOT.joinpath("data").rglob("*") if p.is_file())
    assert before == after and list(tmp_path.iterdir()) == []


def test_script_delegates_to_the_cli_with_the_repository_config(monkeypatch, capsys):
    path = Path(PROJECT_ROOT, "scripts", "13_telegram_smoke_test.py")
    spec = importlib.util.spec_from_file_location("telegram_smoke_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "load_env", lambda: None)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    assert module.main(["--confirm"]) == EXIT_REFUSED  # repository default: disabled
    out = capsys.readouterr().out
    assert "telegram.enabled is false" in out and FAKE_TOKEN not in out
