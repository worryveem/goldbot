"""Telegram notification configuration (``configs/notify.yaml``) and secrets (``.env``).

Values that restate the owner decision DEC-TG-001 (TG-11...TG-17) are **verified, not chosen**:
a different value is refused (ENG-14, ENG-52). Technical values (``enabled``,
``request_timeout_seconds``, ``api_base_url``) are validated. The delivery deadline
``delivery.max_delay_seconds`` is still undecided (``null``): with ``None`` nothing is ever
sent (TG-11, fail closed - ENG-15).

Secrets never live in the config or in Git (ENG-40): the bot token and the chat id allowlist
are read from environment variables (``.env`` via ``config.load_env``) whose *names* are
configured. ``TelegramCredentials`` hides both in ``repr`` and error messages name the
variable, never its value (ENG-41).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from gold_forecast.config import load_notify_config

ALGORITHM_ID = "telegram/v1.1"  # TG-11...TG-17 (DEC-TG-001)
NOTIFICATION_TYPE = "trade_signal"  # SIGNAL-003: one immutable event, no update / cancel type
TELEGRAM_MAX_MESSAGE_CHARS = 4096  # Bot API sendMessage text limit

LOCKED_CHANNEL = "telegram"  # ARCH-006, TG-12
LOCKED_TRANSPORT = "bot_api_https_stdlib"  # TG-12 (Q-073)
LOCKED_SEMANTICS = "at_least_once_with_deadline"  # TG-11 (Q-077, Q-110)
LOCKED_MAX_ATTEMPTS = 3  # TG-17
LOCKED_BACKOFF_BASE = 5.0  # TG-17
LOCKED_BACKOFF_FACTOR = 2.0  # TG-17
LOCKED_EXTRA_LINES = ("signal_id", "touched_at_utc", "disclaimer")  # TG-13
LOCKED_FORMAT = {  # TG-14, TG-15, TG-16
    "price_decimals": "trade_tick_size",
    "entry_band_rounding": "outward",
    "rr_value": "rr_net",
    "rr_decimals": 2,
    "rr_rounding": "down",
    "leverage_rounding": "floor_integer",
    "leverage_below_one": "not_available",
    "leverage_exchange_cap": "none",
    "price_conversion": "none",
}
FORMAT_RULES = {
    "price_decimals": "TG-14",
    "entry_band_rounding": "TG-14",
    "rr_value": "TG-15",
    "rr_decimals": "TG-15",
    "rr_rounding": "TG-15",
    "leverage_rounding": "TG-15",
    "leverage_below_one": "TG-15",
    "leverage_exchange_cap": "TG-15",
    "price_conversion": "TG-16",
}
SUPPORTED_PARSE_MODE = "plain_text"  # D-020: no entity parsing, nothing to escape

_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/-]{0,31}")
_ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
# patterns are applied with fullmatch (a trailing newline is never accepted)
# Bot API token: "<bot id>:<secret>" (format documented by Telegram; value never logged)
_TOKEN = re.compile(r"\d{5,20}:[A-Za-z0-9_-]{30,64}")
# chat id: signed integer (user / group / supergroup / channel) or a public "@channelname"
_CHAT_ID = re.compile(r"-?\d{1,20}|@[A-Za-z][A-Za-z0-9_]{4,31}")


class TelegramConfigError(ValueError):
    """Invalid or non-LOCKED notification configuration, or missing / malformed secrets."""


def _locked(value: Any, expected: Any, name: str, rule: str) -> None:
    if value != expected:
        raise TelegramConfigError(
            f"telegram.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


def _positive(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TelegramConfigError(f"telegram.{name} must be a number, got {value!r}")
    if not (math.isfinite(value) and value > 0):
        raise TelegramConfigError(f"telegram.{name} must be > 0, got {value!r}")
    return float(value)


def _label(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _LABEL.fullmatch(value):
        raise TelegramConfigError(
            f"telegram.format.{name} must be a short plain label (letters, digits, ' ._/-')"
        )
    return value


@dataclass(frozen=True)
class TelegramSettings:
    """Validated notification parameters (DEC-TG-001). ``max_delay_seconds`` None = undecided."""

    enabled: bool
    max_delay_seconds: float | None
    request_timeout_seconds: float
    price_source_label: str
    leverage_exchange_label: str
    api_base_url: str = "https://api.telegram.org"
    token_env: str = "TELEGRAM_BOT_TOKEN"
    chat_ids_env: str = "TELEGRAM_CHAT_IDS"
    channel: str = LOCKED_CHANNEL
    transport: str = LOCKED_TRANSPORT
    parse_mode: str = SUPPORTED_PARSE_MODE
    semantics: str = LOCKED_SEMANTICS
    max_attempts: int = LOCKED_MAX_ATTEMPTS
    backoff_base_seconds: float = LOCKED_BACKOFF_BASE
    backoff_factor: float = LOCKED_BACKOFF_FACTOR
    honor_retry_after: bool = True
    extra_lines: tuple[str, ...] = LOCKED_EXTRA_LINES
    algorithm_id: str = ALGORITHM_ID

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TelegramConfigError(
                f"telegram.enabled must be true / false, got {self.enabled!r}"
            )
        if self.max_delay_seconds is not None:
            age = _positive(self.max_delay_seconds, "delivery.max_delay_seconds")
            object.__setattr__(self, "max_delay_seconds", age)
        timeout = _positive(self.request_timeout_seconds, "request_timeout_seconds")
        object.__setattr__(self, "request_timeout_seconds", timeout)
        _label(self.price_source_label, "price_source_label")
        _label(self.leverage_exchange_label, "leverage_exchange_label")
        url = urlsplit(self.api_base_url) if isinstance(self.api_base_url, str) else None
        if (
            url is None
            or url.scheme != "https"
            or not url.hostname
            or url.path not in ("", "/")
            or url.query
            or url.fragment
            or url.username
            or url.password
        ):
            raise TelegramConfigError(
                "telegram.api_base_url must be a plain https://host URL (no path, query or user)"
            )
        object.__setattr__(self, "api_base_url", self.api_base_url.rstrip("/"))
        for name in ("token_env", "chat_ids_env"):
            if not isinstance(getattr(self, name), str) or not _ENV_NAME.fullmatch(
                getattr(self, name)
            ):
                raise TelegramConfigError(f"telegram.secrets.{name} must be an env variable name")
        _locked(self.channel, LOCKED_CHANNEL, "channel", "ARCH-006, TG-12")
        _locked(self.transport, LOCKED_TRANSPORT, "transport", "TG-12")
        _locked(self.parse_mode, SUPPORTED_PARSE_MODE, "parse_mode", "D-020")
        _locked(self.semantics, LOCKED_SEMANTICS, "delivery.semantics", "TG-11")
        _locked(self.max_attempts, LOCKED_MAX_ATTEMPTS, "delivery.max_attempts", "TG-17")
        _locked(
            float(self.backoff_base_seconds),
            LOCKED_BACKOFF_BASE,
            "delivery.backoff_base_seconds",
            "TG-17",
        )
        _locked(
            float(self.backoff_factor), LOCKED_BACKOFF_FACTOR, "delivery.backoff_factor", "TG-17"
        )
        _locked(self.honor_retry_after, True, "delivery.honor_retry_after", "TG-17")
        _locked(tuple(self.extra_lines), LOCKED_EXTRA_LINES, "format.extra_lines", "TG-13")
        _locked(self.algorithm_id, ALGORITHM_ID, "algorithm", "TG-11...TG-17")

    @property
    def deadline_resolved(self) -> bool:
        """False while the delivery deadline is undecided (TG-11) - nothing can be sent."""
        return self.max_delay_seconds is not None

    def backoff_seconds(self, attempts: int) -> float:
        """Wait after ``attempts`` failed attempts: base x factor^(attempts-1). Implements TG-17."""
        if attempts < 1:
            raise ValueError("backoff is defined after at least one attempt")
        return self.backoff_base_seconds * self.backoff_factor ** (attempts - 1)

    def identity(self) -> dict[str, Any]:
        """Parameters that determine what is sent and when (no secret, no switch)."""
        return {
            "algorithm_id": self.algorithm_id,
            "channel": self.channel,
            "transport": self.transport,
            "parse_mode": self.parse_mode,
            "semantics": self.semantics,
            "max_delay_seconds": self.max_delay_seconds,
            "max_attempts": self.max_attempts,
            "backoff_base_seconds": self.backoff_base_seconds,
            "backoff_factor": self.backoff_factor,
            "extra_lines": list(self.extra_lines),
            "price_source_label": self.price_source_label,
            "leverage_exchange_label": self.leverage_exchange_label,
            **LOCKED_FORMAT,
        }

    @property
    def params_hash(self) -> str:
        """SHA-256 (first 16 hex chars) of ``identity()``."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> TelegramSettings:
        """Build from the ``telegram`` section of ``configs/notify.yaml`` (missing key -> error)."""
        section = config.get("telegram", config)
        if not isinstance(section, dict) or not section:
            raise TelegramConfigError("Missing 'telegram' section in the notify configuration")
        _locked(section.get("algorithm"), "telegram_v1_1", "algorithm", "TG-11...TG-17")
        required = (
            "enabled",
            "channel",
            "transport",
            "api_base_url",
            "request_timeout_seconds",
            "parse_mode",
            "secrets",
            "delivery",
            "format",
        )
        missing = [k for k in required if k not in section]
        if missing:
            raise TelegramConfigError(f"telegram section is missing {missing} (ENG-15)")
        secrets, delivery, fmt = section["secrets"], section["delivery"], section["format"]
        for name, sub, keys in (
            ("secrets", secrets, ("token_env", "chat_ids_env")),
            (
                "delivery",
                delivery,
                (
                    "semantics",
                    "max_delay_seconds",
                    "max_attempts",
                    "backoff_base_seconds",
                    "backoff_factor",
                    "honor_retry_after",
                ),
            ),
            (
                "format",
                fmt,
                (*LOCKED_FORMAT, "extra_lines", "price_source_label", "leverage_exchange_label"),
            ),
        ):
            if not isinstance(sub, dict):
                raise TelegramConfigError(f"telegram.{name} must be a mapping")
            if absent := [k for k in keys if k not in sub]:
                raise TelegramConfigError(f"telegram.{name} is missing {absent} (ENG-15)")
        for key, expected in LOCKED_FORMAT.items():
            _locked(fmt[key], expected, f"format.{key}", FORMAT_RULES[key])
        return cls(
            enabled=section["enabled"],
            max_delay_seconds=delivery["max_delay_seconds"],
            request_timeout_seconds=section["request_timeout_seconds"],
            price_source_label=fmt["price_source_label"],
            leverage_exchange_label=fmt["leverage_exchange_label"],
            api_base_url=section["api_base_url"],
            token_env=secrets["token_env"],
            chat_ids_env=secrets["chat_ids_env"],
            channel=section["channel"],
            transport=section["transport"],
            parse_mode=section["parse_mode"],
            semantics=delivery["semantics"],
            max_attempts=delivery["max_attempts"],
            backoff_base_seconds=delivery["backoff_base_seconds"],
            backoff_factor=delivery["backoff_factor"],
            honor_retry_after=delivery["honor_retry_after"],
            extra_lines=tuple(fmt["extra_lines"]),
        )


def load_telegram_settings(path: str | Path | None = None) -> TelegramSettings:
    """Load and validate ``configs/notify.yaml`` (section ``telegram``)."""
    return TelegramSettings.from_config(load_notify_config(path))


@dataclass(frozen=True)
class TelegramCredentials:
    """Bot token + destination allowlist. Implements TG-12, ENG-40, ENG-41.

    Both values are hidden from ``repr``; validation errors never echo them. Destinations are
    unique and come only from this trusted configuration - never from a signal or market data.
    """

    token: str = field(repr=False)
    chat_ids: tuple[str, ...] = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.token, str) or not _TOKEN.fullmatch(self.token):
            raise TelegramConfigError("the Telegram bot token is malformed (value not shown)")
        chats = tuple(self.chat_ids)
        if not chats:
            raise TelegramConfigError("at least one Telegram chat id is required")
        bad = [
            i for i, c in enumerate(chats) if not isinstance(c, str) or not _CHAT_ID.fullmatch(c)
        ]
        if bad:
            raise TelegramConfigError(
                f"Telegram chat id(s) at position(s) {bad} are malformed (values not shown)"
            )
        if len(set(chats)) != len(chats):
            raise TelegramConfigError("Telegram chat ids must be unique")
        object.__setattr__(self, "chat_ids", chats)

    @property
    def secrets(self) -> tuple[str, ...]:
        """Values that must never appear in a log, an error or a stored record."""
        return (self.token, *self.chat_ids)

    @classmethod
    def from_env(
        cls, settings: TelegramSettings, environ: Mapping[str, str] | None = None
    ) -> TelegramCredentials:
        """Read the token and chat ids from the environment (call ``config.load_env`` first).

        A missing or empty variable raises ``TelegramConfigError`` naming the variable only.
        """
        env = os.environ if environ is None else environ
        token = (env.get(settings.token_env) or "").strip()
        if not token:
            raise TelegramConfigError(f"{settings.token_env} is not set (see .env.example)")
        raw = (env.get(settings.chat_ids_env) or "").strip()
        if not raw:
            raise TelegramConfigError(f"{settings.chat_ids_env} is not set (see .env.example)")
        chats = tuple(part.strip() for part in raw.split(","))
        if any(not c for c in chats):
            raise TelegramConfigError(f"{settings.chat_ids_env} contains an empty entry")
        return cls(token=token, chat_ids=chats)
