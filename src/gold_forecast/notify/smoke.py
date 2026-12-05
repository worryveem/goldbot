"""Telegram live smoke test: one fixed, non-signal message per configured destination.

Checks that the bot token and the chat id allowlist of ``.env`` (TG-12) work, through the same
``BotApiTransport`` as the runtime. It is NOT a trading signal and touches no strategy, Signal
ledger or delivery store (nothing is written). Exactly one ``sendMessage`` attempt per
destination, never retried (TG-17 retries belong to real signals only). It refuses unless
``telegram.enabled`` is true and the caller confirms explicitly; the token and chat ids are never
printed (destinations are shown as ``dst_`` pseudonyms, errors are redacted - ENG-40, ENG-41).
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TextIO

from gold_forecast.notify.models import SendOutcome, destination_ref, redact
from gold_forecast.notify.settings import (
    TelegramConfigError,
    TelegramCredentials,
    TelegramSettings,
    load_telegram_settings,
)
from gold_forecast.notify.transport import BotApiTransport, Opener, TelegramTransport

SMOKE_TEST_MESSAGE = (
    "Gold Trading Signal Bot - Telegram smoke test.\n"
    "This is NOT a trading signal. No action is required."
)

EXIT_OK = 0  # every destination answered DELIVERED
EXIT_SEND_FAILED = 1  # at least one destination was not confirmed delivered
EXIT_REFUSED = 2  # configuration / secrets invalid, Telegram disabled or not confirmed


@dataclass(frozen=True)
class SmokeTestResult:
    """Outcome of the single attempt to one destination (pseudonym only, error redacted)."""

    destination_ref: str
    outcome: SendOutcome
    message_id: int | None = None
    http_status: int | None = None
    error: str = ""

    @property
    def delivered(self) -> bool:
        return self.outcome is SendOutcome.DELIVERED


def run_smoke_test(
    settings: TelegramSettings,
    credentials: TelegramCredentials,
    transport: TelegramTransport,
) -> tuple[SmokeTestResult, ...]:
    """Send ``SMOKE_TEST_MESSAGE`` once to every allowlisted destination (no retry).

    ``telegram.enabled`` false -> ``TelegramConfigError`` and nothing is sent.
    """
    if not settings.enabled:
        raise TelegramConfigError("telegram.enabled is false in configs/notify.yaml")
    out = []
    for chat_id in credentials.chat_ids:
        try:
            result = transport.send_message(chat_id, SMOKE_TEST_MESSAGE)
        except Exception as exc:  # noqa: BLE001 - a transport must never leak a secret
            out.append(
                SmokeTestResult(
                    destination_ref(settings.channel, chat_id),
                    SendOutcome.UNKNOWN,
                    error=f"unexpected: {type(exc).__name__}",
                )
            )
            continue
        out.append(
            SmokeTestResult(
                destination_ref(settings.channel, chat_id),
                result.outcome,
                message_id=result.message_id,
                http_status=result.http_status,
                error=redact(result.error, credentials.secrets),
            )
        )
    return tuple(out)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Telegram live smoke test: one fixed non-signal message per destination."
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Really send (without it nothing is sent and the command refuses)",
    )
    return parser


def cli(
    argv: Sequence[str] | None = None,
    *,
    out: TextIO,
    environ: Mapping[str, str] | None = None,
    settings_loader: Callable[[], TelegramSettings] = load_telegram_settings,
    opener: Opener | None = None,
) -> int:
    """Command line of ``scripts/13_telegram_smoke_test.py``; returns the exit code.

    Order: configuration (LOCKED values checked) -> secrets -> ``telegram.enabled`` ->
    ``--confirm`` -> one attempt per destination. Any failure before sending -> ``EXIT_REFUSED``
    without a network call.
    """
    args = _parser().parse_args(argv)

    def say(line: str) -> None:
        out.write(line + "\n")

    try:
        settings = settings_loader()
    except TelegramConfigError as exc:
        say(f"REFUSED: configs/notify.yaml invalid: {exc}")
        return EXIT_REFUSED
    try:
        creds = TelegramCredentials.from_env(settings, environ)
    except TelegramConfigError as exc:  # names the variable, never its value
        say(f"REFUSED: secrets invalid: {exc}")
        return EXIT_REFUSED
    if not settings.enabled:
        say("REFUSED: telegram.enabled is false in configs/notify.yaml (default) - nothing sent")
        return EXIT_REFUSED
    refs = [destination_ref(settings.channel, c) for c in creds.chat_ids]
    if not args.confirm:
        say(f"REFUSED: pass --confirm to send one test message to {len(refs)} destination(s)")
        return EXIT_REFUSED
    transport = BotApiTransport(
        creds.token,
        api_base_url=settings.api_base_url,
        timeout_seconds=settings.request_timeout_seconds,
        opener=opener,
    )
    results = run_smoke_test(settings, creds, transport)
    for r in results:
        detail = f"message_id={r.message_id}" if r.delivered else f"error={r.error or '-'}"
        say(f"{r.destination_ref}: {r.outcome.value} http={r.http_status} {detail}")
    ok = all(r.delivered for r in results)
    say("SMOKE TEST PASSED" if ok else "SMOKE TEST FAILED (not retried)")
    return EXIT_OK if ok else EXIT_SEND_FAILED
