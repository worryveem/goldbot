"""Data objects of the Telegram Notification Engine (DATA_CONTRACTS §9.2; TG-05, TG-11...TG-17).

Three identities are kept apart:

- ``signal_id``: decided by the Signal Engine (SIGNAL-001), read here, never changed;
- ``delivery_id``: one delivery of one signal, of one notification type, to one destination
  (``"dlv_" + sha256(signal_id | type | channel | destination_ref)``) - deterministic, no
  clock, no random value, so it is the same after a restart or a replay;
- ``message_id``: returned by Telegram after an accepted ``sendMessage`` (delivery evidence).

Destinations are stored as ``destination_ref`` = ``"dst_" + sha256(channel | chat_id)`` - a
pseudonym (chat ids are small integers, so this is not a secret-grade hash): the chat id
itself never reaches a file or a log (ENG-41).

Every value is immutable (ENG-11); a state change is a new ``DeliveryRecord``. Nothing here
sends a message or places an order (ARCH-001...008, TG-01, TG-06).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

import pandas as pd

from gold_forecast.market_data.models import require_utc

MAX_ERROR_CHARS = 200
REDACTED = "***"


class SendOutcome(StrEnum):
    """Classified result of one ``sendMessage`` call (TG-11, TG-17)."""

    DELIVERED = "DELIVERED"  # ok=true with a valid message_id
    RATE_LIMITED = "RATE_LIMITED"  # HTTP / error_code 429 (retry_after honoured)
    TRANSIENT = "TRANSIENT"  # 5xx, ok=false without code, connection refused: not delivered
    UNKNOWN = "UNKNOWN"  # timeout / reset / malformed success: may have been delivered
    PERMANENT = "PERMANENT"  # 400 / 401 / 403 / 404, other 4xx, redirect: never retried


RETRYABLE_OUTCOMES = frozenset(
    {SendOutcome.RATE_LIMITED, SendOutcome.TRANSIENT, SendOutcome.UNKNOWN}
)


class DeliveryStatus(StrEnum):
    """Delivery state of one (signal, type, destination). Maps to the DATA_CONTRACTS §9
    PROPOSED names: SENDING / RETRY_WAIT = NOTIFYING, DELIVERED = NOTIFIED, FAILED / EXPIRED =
    NOTIFY_FAILED."""

    SENDING = "SENDING"  # attempt claimed + persisted before the API call; outcome not stored yet
    RETRY_WAIT = "RETRY_WAIT"  # retryable failure; next attempt not before next_attempt_at
    DELIVERED = "DELIVERED"  # Telegram confirmed (message_id) - terminal
    FAILED = "FAILED"  # permanent error or attempts exhausted - terminal
    EXPIRED = "EXPIRED"  # delivery deadline passed before a confirmation - terminal (TG-11)


TERMINAL_STATUSES = frozenset(
    {DeliveryStatus.DELIVERED, DeliveryStatus.FAILED, DeliveryStatus.EXPIRED}
)


def redact(text: str, secrets: Iterable[str]) -> str:
    """``text`` with every secret replaced by ``***`` and cut to ``MAX_ERROR_CHARS``. ENG-41."""
    out = str(text)
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        out = out.replace(secret, REDACTED)
    out = " ".join(out.split())  # no control characters / newlines in stored errors
    return out[:MAX_ERROR_CHARS]


def destination_ref(channel: str, chat_id: str) -> str:
    """Stable pseudonym of a destination (the chat id is never stored or logged - ENG-41)."""
    return "dst_" + hashlib.sha256(f"{channel}|{chat_id}".encode()).hexdigest()[:16]


def delivery_id(signal_id: str, notification_type: str, channel: str, dest_ref: str) -> str:
    """Deterministic id of one delivery (TG-05, TG-09): same inputs -> same id after restart."""
    raw = f"{signal_id}|{notification_type}|{channel}|{dest_ref}".encode()
    return "dlv_" + hashlib.sha256(raw).hexdigest()[:24]


def text_sha256(text: str) -> str:
    """SHA-256 of a message text (audit evidence of what was sent, without storing it)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SendResult:
    """Result of one transport call. ``error`` is already redacted (ENG-41)."""

    outcome: SendOutcome
    message_id: int | None = None
    http_status: int | None = None
    error_code: int | None = None
    retry_after_seconds: float | None = None
    error: str = ""

    def __post_init__(self) -> None:
        if self.outcome is SendOutcome.DELIVERED:
            mid = self.message_id
            if isinstance(mid, bool) or not isinstance(mid, int) or mid <= 0:
                raise ValueError("a DELIVERED result needs a positive integer message_id")
        elif self.message_id is not None:
            raise ValueError("only a DELIVERED result carries a message_id")
        ra = self.retry_after_seconds
        if ra is not None and (not math.isfinite(ra) or ra < 0):
            raise ValueError("retry_after_seconds must be finite and >= 0")
        object.__setattr__(self, "error", " ".join(str(self.error).split())[:MAX_ERROR_CHARS])

    @property
    def retryable(self) -> bool:
        """True for rate limits, transient errors and unknown outcomes (TG-17)."""
        return self.outcome in RETRYABLE_OUTCOMES


def _iso(t: pd.Timestamp | None) -> str | None:
    return None if t is None else require_utc(t).isoformat()


def _ts(v: str | None) -> pd.Timestamp | None:
    return None if v is None else pd.Timestamp(v)


@dataclass(frozen=True)
class DeliveryRecord:
    """Durable state of one delivery (TG-05, TG-11, TG-17; DATA_CONTRACTS §9.2). Immutable.

    ``processed_at`` is the Signal decision instant; ``deadline_at`` = ``processed_at`` +
    ``max_delay_seconds`` (TG-11). ``delivered_at`` is the edge clock right after Telegram
    confirmed; ``unknown_outcomes`` counts attempts whose result is not known (crash while
    ``SENDING``, timeout, malformed success) - each one is a possible duplicate.
    """

    delivery_id: str
    signal_id: str
    symbol: str
    notification_type: str
    channel: str
    destination_ref: str
    status: DeliveryStatus
    attempts: int
    unknown_outcomes: int
    processed_at: pd.Timestamp
    deadline_at: pd.Timestamp
    updated_at: pd.Timestamp
    first_attempt_at: pd.Timestamp | None = None
    last_attempt_at: pd.Timestamp | None = None
    next_attempt_at: pd.Timestamp | None = None
    delivered_at: pd.Timestamp | None = None
    message_id: int | None = None
    text_sha256: str | None = None
    last_outcome: str | None = None
    last_error: str = ""
    schema: str = field(default="delivery_record/v1")

    def __post_init__(self) -> None:
        for name in ("processed_at", "deadline_at", "updated_at"):
            object.__setattr__(self, name, require_utc(getattr(self, name), name))
        for name in ("first_attempt_at", "last_attempt_at", "next_attempt_at", "delivered_at"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, require_utc(value, name))
        expected = delivery_id(
            self.signal_id, self.notification_type, self.channel, self.destination_ref
        )
        if self.delivery_id != expected:
            raise ValueError("delivery_id must be delivery_id(signal, type, channel, destination)")
        if not self.destination_ref.startswith("dst_"):
            raise ValueError("destination_ref must be a pseudonym (never the chat id)")
        object.__setattr__(self, "status", DeliveryStatus(self.status))
        # review R4 (Prompt #18): restored content is checked as strictly as built content
        for name in ("attempts", "unknown_outcomes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} must be an integer")
        if not isinstance(self.last_error, str):
            raise ValueError("last_error must be a string")
        if self.text_sha256 is not None and not (
            isinstance(self.text_sha256, str)
            and len(self.text_sha256) == 64
            and all(c in "0123456789abcdef" for c in self.text_sha256)
        ):
            raise ValueError("text_sha256 must be a SHA-256 hex digest")
        if not 0 <= self.unknown_outcomes <= self.attempts:
            raise ValueError("need 0 <= unknown_outcomes <= attempts")
        if self.deadline_at < self.processed_at:
            raise ValueError("deadline_at must not precede processed_at")
        if self.last_outcome is not None:
            SendOutcome(self.last_outcome)
        s = self.status
        if (self.attempts == 0) != (self.first_attempt_at is None and self.last_attempt_at is None):
            raise ValueError("attempt times are set exactly when attempts > 0")
        if s is DeliveryStatus.DELIVERED:
            mid = self.message_id
            if isinstance(mid, bool) or not isinstance(mid, int) or mid <= 0:
                raise ValueError("a DELIVERED record needs Telegram's message_id")
            if self.delivered_at is None or self.attempts < 1:
                raise ValueError("a DELIVERED record needs delivered_at and an attempt")
        elif self.message_id is not None or self.delivered_at is not None:
            raise ValueError("only a DELIVERED record carries message_id / delivered_at")
        if s is DeliveryStatus.SENDING and self.attempts < 1:
            raise ValueError("a SENDING record has at least one attempt")
        if (s is DeliveryStatus.RETRY_WAIT) != (self.next_attempt_at is not None):
            raise ValueError("next_attempt_at is set exactly for RETRY_WAIT")
        if self.schema != "delivery_record/v1":
            raise ValueError(f"unknown delivery record schema {self.schema!r}")

    @property
    def terminal(self) -> bool:
        """DELIVERED, FAILED or EXPIRED: never attempted again."""
        return self.status in TERMINAL_STATUSES

    def evolve(self, **changes: Any) -> DeliveryRecord:
        """A new record with ``changes`` (validated again)."""
        return replace(self, **changes)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record (contains no token and no chat id)."""
        return {
            "schema": self.schema,
            "delivery_id": self.delivery_id,
            "signal_id": self.signal_id,
            "symbol": self.symbol,
            "notification_type": self.notification_type,
            "channel": self.channel,
            "destination_ref": self.destination_ref,
            "status": self.status.value,
            "attempts": self.attempts,
            "unknown_outcomes": self.unknown_outcomes,
            "processed_at": _iso(self.processed_at),
            "deadline_at": _iso(self.deadline_at),
            "updated_at": _iso(self.updated_at),
            "first_attempt_at": _iso(self.first_attempt_at),
            "last_attempt_at": _iso(self.last_attempt_at),
            "next_attempt_at": _iso(self.next_attempt_at),
            "delivered_at": _iso(self.delivered_at),
            "message_id": self.message_id,
            "text_sha256": self.text_sha256,
            "last_outcome": self.last_outcome,
            "last_error": self.last_error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DeliveryRecord:
        """Rebuild from ``to_dict`` output; invalid content raises (fail closed)."""
        if not isinstance(data, dict):
            raise ValueError("a delivery record must be a JSON object")
        return cls(
            schema=data["schema"],
            delivery_id=data["delivery_id"],
            signal_id=data["signal_id"],
            symbol=data["symbol"],
            notification_type=data["notification_type"],
            channel=data["channel"],
            destination_ref=data["destination_ref"],
            status=DeliveryStatus(data["status"]),
            attempts=data["attempts"],
            unknown_outcomes=data["unknown_outcomes"],
            processed_at=pd.Timestamp(data["processed_at"]),
            deadline_at=pd.Timestamp(data["deadline_at"]),
            updated_at=pd.Timestamp(data["updated_at"]),
            first_attempt_at=_ts(data["first_attempt_at"]),
            last_attempt_at=_ts(data["last_attempt_at"]),
            next_attempt_at=_ts(data["next_attempt_at"]),
            delivered_at=_ts(data["delivered_at"]),
            message_id=data["message_id"],
            text_sha256=data["text_sha256"],
            last_outcome=data["last_outcome"],
            last_error=data["last_error"],
        )


@dataclass(frozen=True)
class DeliveryState:
    """All delivery records, keyed by ``delivery_id`` (TG-05). Immutable; ``put`` returns a new
    state. Persisted by ``DeliveryStore``; this class does no I/O."""

    records: tuple[DeliveryRecord, ...] = ()
    _index: dict[str, DeliveryRecord] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        index: dict[str, DeliveryRecord] = {}
        for r in self.records:
            if r.delivery_id in index:
                raise ValueError(f"duplicate delivery record {r.delivery_id}")
            index[r.delivery_id] = r
        object.__setattr__(self, "_index", index)

    def get(self, did: str) -> DeliveryRecord | None:
        """The record of ``did`` (None if never attempted)."""
        return self._index.get(did)

    def put(self, record: DeliveryRecord) -> DeliveryState:
        """New state with ``record`` inserted or replacing the record of the same id.

        A terminal record is never replaced (DELIVERED / FAILED / EXPIRED are final)."""
        old = self._index.get(record.delivery_id)
        if old is not None and old.terminal and old != record:
            raise ValueError(f"delivery {record.delivery_id} is final ({old.status.value})")
        if old is None:
            return DeliveryState((*self.records, record))
        return DeliveryState(
            tuple(record if r.delivery_id == record.delivery_id else r for r in self.records)
        )

    def for_signal(self, signal_id: str) -> tuple[DeliveryRecord, ...]:
        """Records of one signal (every destination)."""
        return tuple(r for r in self.records if r.signal_id == signal_id)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe snapshot."""
        return {"schema": "telegram_deliveries/v1", "records": [r.to_dict() for r in self.records]}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DeliveryState:
        """Rebuild from ``to_dict`` output; invalid content raises (fail closed)."""
        # review R1 (Prompt #18): a non-object snapshot is refused as invalid content
        if not isinstance(data, dict) or data.get("schema") != "telegram_deliveries/v1":
            schema = data.get("schema") if isinstance(data, dict) else type(data).__name__
            raise ValueError(f"unknown delivery state schema {schema!r}")
        records = data["records"]
        if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
            raise ValueError("delivery state records must be a list of objects")
        return cls(tuple(DeliveryRecord.from_dict(r) for r in records))
