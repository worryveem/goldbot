"""Telegram Bot API transport and response classification (TG-12, TG-17; ENG-40, ENG-41, ENG-63).

No test opens a network connection: ``BotApiTransport`` gets an injected ``opener`` and the
``no_network`` fixture blocks sockets / ``urlopen``. Response bodies are hand-written in the
documented Bot API shape (``ok``, ``result.message_id``, ``error_code``, ``description``,
``parameters.retry_after``). The token and chat id are fakes.
"""

from __future__ import annotations

import http.client
import io
import json
import socket
import urllib.error
import urllib.request

import pytest

from gold_forecast.notify import BotApiTransport, SendOutcome, classify_response
from gold_forecast.notify.transport import _default_opener, _RefuseRedirect
from notify_fixtures import CHAT_A, FAKE_TOKEN

pytestmark = pytest.mark.usefixtures("no_network")
OUT = SendOutcome


def body(**data: object) -> bytes:
    return json.dumps(data).encode("utf-8")


OK = body(ok=True, result={"message_id": 4242, "chat": {"id": -1001234567890}})


@pytest.mark.parametrize(
    ("status", "raw", "outcome", "code", "retry_after"),
    [
        (200, OK, OUT.DELIVERED, None, None),
        (200, body(ok=True, result={}), OUT.UNKNOWN, None, None),
        (200, body(ok=True, result={"message_id": True}), OUT.UNKNOWN, None, None),
        (200, body(ok=True, result={"message_id": 0}), OUT.UNKNOWN, None, None),
        (200, body(ok=True, result={"message_id": "12"}), OUT.UNKNOWN, None, None),
        (200, body(ok=True), OUT.UNKNOWN, None, None),
        (200, b"<html>proxy</html>", OUT.UNKNOWN, None, None),
        (200, b"", OUT.UNKNOWN, None, None),
        (200, b"\xff\xfe", OUT.UNKNOWN, None, None),
        (200, body(ok=False), OUT.TRANSIENT, None, None),  # not delivered, cause unknown
        (200, body(ok=False, error_code=400, description="Bad Request"), OUT.PERMANENT, 400, None),
        (400, body(ok=False, error_code=400, description="Bad Request: chat not found"),
         OUT.PERMANENT, 400, None),
        (400, body(ok=False, error_code=400, description="Bad Request: message is too long"),
         OUT.PERMANENT, 400, None),
        (400, body(ok=False, error_code=400, description="group chat was upgraded",
                   parameters={"migrate_to_chat_id": -100555}), OUT.PERMANENT, 400, None),
        (401, body(ok=False, error_code=401, description="Unauthorized"), OUT.PERMANENT, 401, None),
        (403, body(ok=False, error_code=403, description="Forbidden: bot was blocked by the user"),
         OUT.PERMANENT, 403, None),
        (404, body(ok=False, error_code=404, description="Not Found"), OUT.PERMANENT, 404, None),
        (429, body(ok=False, error_code=429, description="Too Many Requests: retry after 7",
                   parameters={"retry_after": 7}), OUT.RATE_LIMITED, 429, 7.0),
        (429, body(ok=False, error_code=429), OUT.RATE_LIMITED, 429, None),
        (429, b"busy", OUT.RATE_LIMITED, None, None),
        (500, body(ok=False, error_code=500, description="Internal Server Error"),
         OUT.TRANSIENT, 500, None),
        (502, b"<html>Bad Gateway</html>", OUT.TRANSIENT, None, None),
        (400, b"<html>bad</html>", OUT.PERMANENT, None, None),
        (302, b"", OUT.PERMANENT, None, None),  # redirect refused
    ],
)  # fmt: skip
def test_tg_17_classify_response(status, raw, outcome, code, retry_after):
    r = classify_response(status, raw)
    assert r.outcome is outcome
    assert r.error_code == code and r.retry_after_seconds == retry_after
    assert (r.message_id == 4242) == (outcome is OUT.DELIVERED)


def test_http_200_alone_is_never_success():
    assert classify_response(200, body(ok=False, error_code=400)).outcome is not OUT.DELIVERED
    assert classify_response(200, b"OK").outcome is OUT.UNKNOWN


def test_eng_41_description_with_a_secret_is_redacted():
    raw = body(ok=False, error_code=400, description=f"bad token {FAKE_TOKEN} for chat {CHAT_A}")
    r = classify_response(400, raw, secrets=(FAKE_TOKEN, CHAT_A))
    assert FAKE_TOKEN not in r.error and CHAT_A not in r.error and "***" in r.error


class FakeResponse:
    def __init__(self, status: int, raw: bytes) -> None:
        self.status, self._raw, self.closed = status, raw, False

    def read(self, _n: int = -1) -> bytes:
        return self._raw

    def getcode(self) -> int:
        return self.status

    def close(self) -> None:
        self.closed = True


class Opener:
    """Records the request; returns a response or raises the scripted exception."""

    def __init__(self, result: object) -> None:
        self.result = result
        self.requests: list[tuple[urllib.request.Request, float]] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> object:
        self.requests.append((request, timeout))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def transport(result: object) -> tuple[BotApiTransport, Opener]:
    opener = Opener(result)
    t = BotApiTransport(
        FAKE_TOKEN, api_base_url="https://api.telegram.org", timeout_seconds=10, opener=opener
    )
    return t, opener


def http_error(code: int, raw: bytes) -> urllib.error.HTTPError:
    url = f"https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage"
    return urllib.error.HTTPError(url, code, "error", None, io.BytesIO(raw))  # type: ignore[arg-type]


def test_tg_12_request_is_a_plain_text_post_to_send_message():
    response = FakeResponse(200, OK)
    t, opener = transport(response)
    text = "XAUUSD — BUY\nTín hiệu tham khảo — không tự đặt lệnh. 🙂 <b>&</b>"
    r = t.send_message(CHAT_A, text)
    assert r.outcome is OUT.DELIVERED and r.message_id == 4242 and response.closed
    ((request, timeout),) = opener.requests
    assert timeout == 10.0 and request.get_method() == "POST"
    assert request.full_url == f"https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage"
    assert request.get_header("Content-type") == "application/json; charset=utf-8"
    payload = json.loads(request.data.decode("utf-8"))
    assert payload == {"chat_id": CHAT_A, "text": text}  # no parse_mode (D-020), exact text


@pytest.mark.parametrize(
    ("exc", "outcome"),
    [
        (http_error(429, body(ok=False, error_code=429, parameters={"retry_after": 3})),
         OUT.RATE_LIMITED),
        (http_error(403, body(ok=False, error_code=403, description="Forbidden")), OUT.PERMANENT),
        (http_error(401, body(ok=False, error_code=401, description="Unauthorized")),
         OUT.PERMANENT),
        (http_error(502, b"<html>gateway</html>"), OUT.TRANSIENT),
        (http_error(301, b""), OUT.PERMANENT),
        (urllib.error.URLError(ConnectionRefusedError()), OUT.TRANSIENT),
        (urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")), OUT.TRANSIENT),
        (urllib.error.URLError(TimeoutError()), OUT.UNKNOWN),
        (urllib.error.URLError("ssl handshake"), OUT.UNKNOWN),
        (TimeoutError("timed out"), OUT.UNKNOWN),
        (ConnectionResetError(), OUT.UNKNOWN),
        (ConnectionRefusedError(), OUT.TRANSIENT),
        (http.client.RemoteDisconnected("closed"), OUT.UNKNOWN),
        (http.client.IncompleteRead(b""), OUT.UNKNOWN),
        (RuntimeError(f"boom https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage"), OUT.UNKNOWN),
    ],
)  # fmt: skip
def test_tg_17_network_and_http_errors_are_classified_without_leaking_the_token(exc, outcome):
    t, _ = transport(exc)
    r = t.send_message(CHAT_A, "hello")
    assert r.outcome is outcome
    assert FAKE_TOKEN not in r.error and "api.telegram.org" not in r.error
    assert CHAT_A not in r.error


def test_rate_limit_from_http_error_keeps_retry_after():
    t, _ = transport(http_error(429, body(ok=False, error_code=429, parameters={"retry_after": 3})))
    assert t.send_message(CHAT_A, "x").retry_after_seconds == 3.0


@pytest.mark.parametrize("text", ["", "x" * 4097])
def test_invalid_length_is_refused_without_a_request(text):
    t, opener = transport(FakeResponse(200, OK))
    assert t.send_message(CHAT_A, text).outcome is OUT.PERMANENT
    assert opener.requests == []


def test_eng_41_repr_hides_the_token():
    t, _ = transport(FakeResponse(200, OK))
    assert FAKE_TOKEN not in repr(t) and "***" in repr(t)


@pytest.mark.parametrize("url", ["http://api.telegram.org", "ftp://x"])
def test_only_https_base_urls(url):
    with pytest.raises(ValueError):
        BotApiTransport(FAKE_TOKEN, api_base_url=url, timeout_seconds=5, opener=Opener(None))


def test_building_a_transport_sends_nothing():
    opener = Opener(FakeResponse(200, OK))
    BotApiTransport(
        FAKE_TOKEN, api_base_url="https://api.telegram.org", timeout_seconds=5, opener=opener
    )
    assert opener.requests == []


def test_redirects_are_never_followed():
    handler = _RefuseRedirect()
    req = urllib.request.Request("https://api.telegram.org/botX/sendMessage", data=b"{}")
    assert handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/") is None


def test_default_opener_is_blocked_in_tests():
    # proves the fixture: a real request cannot leave the machine during the test run
    t = BotApiTransport(FAKE_TOKEN, api_base_url="https://api.telegram.org", timeout_seconds=1)
    r = t.send_message(CHAT_A, "x")  # opener.open is patched to raise -> classified, no traffic
    assert r.outcome is OUT.UNKNOWN and FAKE_TOKEN not in r.error
    assert callable(_default_opener())
