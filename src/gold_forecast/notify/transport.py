"""Telegram Bot API transport (TG-12, TG-17; ENG-40, ENG-41). Outbound ``sendMessage`` only.

``TelegramTransport`` is the injectable interface (tests use a fake - ENG-63, no network).
``BotApiTransport`` calls ``POST {api_base_url}/bot<token>/sendMessage`` with the Python
standard library (owner decision TG-12, Q-073: no new dependency), plain text (no
``parse_mode``, D-020), a timeout, and **no redirect** (a redirect is refused: the token is in
the URL path). Nothing is sent when the module is imported or the object is built.

Every call returns a classified ``SendResult`` and never raises (``classify_response``):

- ``DELIVERED``: HTTP 2xx, ``ok: true`` and a positive integer ``result.message_id``;
- ``RATE_LIMITED``: 429 (``parameters.retry_after`` kept);
- ``TRANSIENT``: 5xx, ``ok: false`` without an error code, connection refused / DNS failure
  (the request never reached Telegram);
- ``UNKNOWN``: timeout, reset, unreadable or malformed success - the message **may** have been
  delivered (each one is a possible duplicate under at-least-once, TG-11);
- ``PERMANENT``: 400 / 401 / 403 / 404 and other 4xx, 3xx redirect - never retried.

Errors are short codes + Telegram's ``description``, redacted: the token never appears in a
result, a log or an exception (exception text is never copied - it can contain the URL).
No order, no broker, no exchange (ARCH-001...008, TG-01, TG-06).
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, Protocol

from gold_forecast.notify.models import SendOutcome, SendResult, redact
from gold_forecast.notify.settings import TELEGRAM_MAX_MESSAGE_CHARS

MAX_RESPONSE_BYTES = 65536


class TelegramTransport(Protocol):
    """Sends one plain-text message to one configured destination; never raises."""

    def send_message(self, chat_id: str, text: str) -> SendResult:
        """Send ``text`` to ``chat_id`` and classify the outcome."""
        ...


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def classify_response(status: int, body: bytes, *, secrets: tuple[str, ...] = ()) -> SendResult:
    """Classify one HTTP response of ``sendMessage``. Implements TG-11, TG-17 (pure).

    HTTP 200 alone is never success: Telegram must answer ``ok: true`` with a ``message_id``.
    """
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        data = None
    if not isinstance(data, dict):
        if 200 <= status < 300:
            return SendResult(SendOutcome.UNKNOWN, http_status=status, error="malformed_response")
        if status == 429:
            return SendResult(SendOutcome.RATE_LIMITED, http_status=status, error="rate_limited")
        if status >= 500:
            return SendResult(SendOutcome.TRANSIENT, http_status=status, error="server_error")
        return SendResult(SendOutcome.PERMANENT, http_status=status, error=f"http_{status}")
    description = data.get("description")
    detail = redact(description, secrets) if isinstance(description, str) else ""
    if data.get("ok") is True:
        result = data.get("result")
        mid = _int(result.get("message_id")) if isinstance(result, dict) else None
        if 200 <= status < 300 and mid is not None and mid > 0:
            return SendResult(SendOutcome.DELIVERED, message_id=mid, http_status=status)
        return SendResult(
            SendOutcome.UNKNOWN, http_status=status, error="ok_without_valid_message_id"
        )
    code = _int(data.get("error_code")) or (status if status >= 300 else None)
    error = f"{code}: {detail}" if detail else f"{code}"
    params = data.get("parameters")
    if code == 429:
        ra = params.get("retry_after") if isinstance(params, dict) else None
        retry_after = float(ra) if _int(ra) is not None and ra >= 0 else None
        return SendResult(
            SendOutcome.RATE_LIMITED,
            http_status=status,
            error_code=code,
            retry_after_seconds=retry_after,
            error=error,
        )
    if code is None:
        return SendResult(SendOutcome.TRANSIENT, http_status=status, error="ok_false_without_code")
    if code >= 500:
        return SendResult(SendOutcome.TRANSIENT, http_status=status, error_code=code, error=error)
    # 400 (bad request, chat not found, group migrated - destination is config, never followed),
    # 401 (token), 403 (forbidden / bot blocked), 404 (bad token path), other 4xx, 3xx redirect
    return SendResult(SendOutcome.PERMANENT, http_status=status, error_code=code, error=error)


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect (the token is part of the URL path)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201, N802
        return None  # urllib then raises HTTPError(3xx) -> PERMANENT


Opener = Callable[[urllib.request.Request, float], Any]


def _default_opener() -> Opener:
    opener = urllib.request.build_opener(_RefuseRedirect())

    def open_url(request: urllib.request.Request, timeout: float) -> Any:
        return opener.open(request, timeout=timeout)

    return open_url


def _not_sent(reason: object) -> bool:
    """True when the connection failed before any byte reached Telegram."""
    return isinstance(reason, ConnectionRefusedError | socket.gaierror)


class BotApiTransport:
    """``sendMessage`` over HTTPS with the standard library. Implements TG-12 (Q-073).

    ``opener(request, timeout)`` is injectable for tests (default: urllib without redirects).
    The token is hidden from ``repr`` and redacted from every error.
    """

    def __init__(
        self,
        token: str,
        *,
        api_base_url: str,
        timeout_seconds: float,
        opener: Opener | None = None,
    ) -> None:
        if not api_base_url.startswith("https://"):
            raise ValueError("the Telegram API base URL must use https")
        if not (timeout_seconds > 0):
            raise ValueError("timeout_seconds must be > 0")
        self._token = token
        self._base = api_base_url.rstrip("/")
        self._timeout = float(timeout_seconds)
        self._open = opener or _default_opener()

    def __repr__(self) -> str:
        return f"BotApiTransport(api_base_url={self._base!r}, token=***)"

    def _secrets(self, chat_id: str) -> tuple[str, ...]:
        return (self._token, chat_id)

    def send_message(self, chat_id: str, text: str) -> SendResult:
        """POST one plain-text message; classified, never raises. Implements TG-12, TG-17."""
        secrets = self._secrets(chat_id)
        if not isinstance(text, str) or not text or len(text) > TELEGRAM_MAX_MESSAGE_CHARS:
            return SendResult(SendOutcome.PERMANENT, error="invalid_message_length")
        try:  # review R5 (Prompt #18): an unencodable text is refused, never raised
            payload = json.dumps({"chat_id": chat_id, "text": text}, ensure_ascii=False).encode(
                "utf-8"
            )
        except (TypeError, ValueError):
            return SendResult(SendOutcome.PERMANENT, error="invalid_message_encoding")
        request = urllib.request.Request(
            f"{self._base}/bot{self._token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            response = self._open(request, self._timeout)
            try:
                status = int(getattr(response, "status", None) or response.getcode())
                body = response.read(MAX_RESPONSE_BYTES)
            finally:
                close = getattr(response, "close", None)
                if close is not None:
                    close()
            return classify_response(status, body, secrets=secrets)
        except urllib.error.HTTPError as exc:  # 3xx / 4xx / 5xx with a body
            try:
                body = exc.read(MAX_RESPONSE_BYTES) if exc.fp is not None else b""
            except (OSError, ValueError):
                body = b""
            finally:
                exc.close()
            return classify_response(int(exc.code), body, secrets=secrets)
        except urllib.error.URLError as exc:
            if _not_sent(exc.reason):
                return SendResult(
                    SendOutcome.TRANSIENT, error=f"not_sent: {type(exc.reason).__name__}"
                )
            return SendResult(SendOutcome.UNKNOWN, error=f"network: {type(exc.reason).__name__}")
        except ConnectionRefusedError:
            return SendResult(SendOutcome.TRANSIENT, error="not_sent: ConnectionRefusedError")
        except (TimeoutError, OSError, ValueError) as exc:  # timeout, reset, bad response
            return SendResult(SendOutcome.UNKNOWN, error=f"network: {type(exc).__name__}")
        except Exception as exc:  # noqa: BLE001 - never leak a traceback with the URL
            return SendResult(SendOutcome.UNKNOWN, error=f"unexpected: {type(exc).__name__}")
