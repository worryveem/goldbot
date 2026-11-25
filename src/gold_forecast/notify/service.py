"""Delivery orchestrator: SignalDecision -> eligibility -> text -> transport -> delivery record.

Implements TG-05, TG-09, TG-11, TG-12, TG-17 (owner decision DEC-TG-001). For each configured
destination of a deliverable ``READY`` decision (``SignalLedger.ready()`` or a new
``SignalProcessing``), at most **one** attempt per call:

1. a terminal record (DELIVERED / FAILED / EXPIRED) -> nothing is sent again (de-duplication
   across polling, retries, restarts and replays - TG-05, TG-09);
2. ``RETRY_WAIT`` not yet due -> wait (no busy loop; the caller polls later);
3. attempts exhausted (``max_attempts`` = 3, unknown outcomes included) -> FAILED;
4. **claim**: a ``SENDING`` record (attempt + 1) is persisted **before** the API call - if that
   write fails nothing is sent;
5. send; the result is recorded **after** Telegram answered: DELIVERED only with Telegram's
   ``message_id``; permanent error -> FAILED; retryable -> RETRY_WAIT at
   ``max(5 s x 2^(n-1), retry_after)``, or EXPIRED when that is past the deadline (TG-11, TG-17).

Delivery semantics (TG-11): **at-least-once within the deadline, never exactly-once.** A crash
(or a failed write) after Telegram accepted a message but before ``DELIVERED`` was stored leaves
a ``SENDING`` record; the next run counts it as an unknown outcome and may send again (a
duplicate carrying the same signal ID line). A timeout is also an unknown outcome. The deadline
(``max_delay_seconds`` from ``processed_at``) bounds every retry; null -> nothing is sent.

The clock is injected (edge I/O, ENG-12): ``delivered_at`` is read after Telegram answered, so
the record keeps the touch time (signal), the decision time (``processed_at``) and the send
time apart. Calls are serialised by a lock (one instance); one writer process per store.
Nothing here decides a signal, recomputes a price or places an order (ENG-13, TG-01, TG-06).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from gold_forecast.market_data.models import SymbolSpecification, require_utc
from gold_forecast.notify.eligibility import Eligibility, IneligibleReason, assess_eligibility
from gold_forecast.notify.formatter import MessageFormatError, format_signal_message
from gold_forecast.notify.models import (
    DeliveryRecord,
    DeliveryState,
    DeliveryStatus,
    SendOutcome,
    SendResult,
    delivery_id,
    destination_ref,
    redact,
    text_sha256,
)
from gold_forecast.notify.settings import (
    NOTIFICATION_TYPE,
    TelegramConfigError,
    TelegramCredentials,
    TelegramSettings,
)
from gold_forecast.notify.store import DeliveryStore, DeliveryStoreError
from gold_forecast.notify.transport import BotApiTransport, Opener, TelegramTransport
from gold_forecast.signals.models import SignalDecision

logger = logging.getLogger(__name__)

Clock = Callable[[], pd.Timestamp]


def _utc_now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


class DispatchAction(StrEnum):
    """What happened for one destination in one call."""

    SENT = "SENT"  # Telegram confirmed now (DELIVERED)
    RETRY_SCHEDULED = "RETRY_SCHEDULED"  # retryable failure, RETRY_WAIT
    FAILED = "FAILED"  # permanent error or attempts exhausted
    EXPIRED = "EXPIRED"  # deadline passed (TG-11)
    ALREADY_FINAL = "ALREADY_FINAL"  # terminal record exists: not sent again
    WAITING = "WAITING"  # RETRY_WAIT not due yet


@dataclass(frozen=True)
class DestinationResult:
    """Result for one destination (identified by its pseudonym, never the chat id)."""

    destination_ref: str
    action: DispatchAction
    record: DeliveryRecord | None
    send_result: SendResult | None = None


@dataclass(frozen=True)
class NotificationOutcome:
    """Result of ``NotificationService.handle`` for one decision."""

    signal_id: str | None
    eligibility: Eligibility
    results: tuple[DestinationResult, ...] = ()
    format_error: str | None = None

    @property
    def sent(self) -> int:
        """Destinations confirmed by Telegram in this call."""
        return sum(r.action is DispatchAction.SENT for r in self.results)

    @property
    def transport_calls(self) -> int:
        """Transport calls made in this call."""
        return sum(r.send_result is not None for r in self.results)


class NotificationService:
    """Telegram delivery of READY signal decisions for one symbol. Implements TG-05, TG-11.

    ``spec`` is the trusted ``SymbolSpecification`` of the signal symbol (tick size for the
    display - TG-14). ``destinations`` are the configured chat ids (never from an event).
    ``store`` persists the delivery state (None = memory only, e.g. tests). ``clock`` returns
    the edge UTC time (default: system clock).
    """

    def __init__(
        self,
        *,
        settings: TelegramSettings,
        spec: SymbolSpecification,
        transport: TelegramTransport | None = None,
        destinations: Iterable[str] = (),
        store: DeliveryStore | None = None,
        state: DeliveryState | None = None,
        clock: Clock | None = None,
        secrets: Iterable[str] = (),
    ) -> None:
        dests = tuple(destinations)
        if len(set(dests)) != len(dests) or any(not isinstance(d, str) or not d for d in dests):
            raise TelegramConfigError("destinations must be unique non-empty chat ids")
        if settings.enabled and (transport is None or not dests):
            raise TelegramConfigError(
                "telegram.enabled is true but no transport / destination is configured"
            )
        self.settings = settings
        self.spec = spec
        self._transport = transport
        self._dest = tuple((d, destination_ref(settings.channel, d)) for d in dests)
        self._store = store
        self._state = state if state is not None else (store.load() if store else DeliveryState())
        self._clock = clock or _utc_now
        self._secrets = tuple(s for s in (*secrets, *dests) if s)
        self._lock = threading.RLock()

    @property
    def state(self) -> DeliveryState:
        """Current delivery state (immutable snapshot)."""
        return self._state

    @property
    def destination_refs(self) -> tuple[str, ...]:
        """Pseudonyms of the configured destinations."""
        return tuple(ref for _, ref in self._dest)

    def _now(self) -> pd.Timestamp:
        return require_utc(self._clock(), "clock()")

    def handle(self, decision: SignalDecision) -> NotificationOutcome:
        """Deliver one decision to every configured destination (idempotent, at most one
        attempt per destination per call). Implements TG-05, TG-09, TG-11, TG-17."""
        with self._lock:
            now = self._now()
            elig = assess_eligibility(
                decision, now=now, settings=self.settings, symbol=self.spec.symbol
            )
            sid = decision.decision_id if isinstance(decision, SignalDecision) else None
            if elig.expired_only:
                return NotificationOutcome(sid, elig, self._expire_all(decision, elig, now))
            if not elig.eligible:
                logger.info("not sent %s: %s", sid, ",".join(r.value for r in elig.reasons))
                return NotificationOutcome(sid, elig)
            assert decision.signal is not None and elig.deadline_at is not None
            try:
                text = format_signal_message(
                    decision.signal, tick_size=self.spec.trade_tick_size, settings=self.settings
                )
            except MessageFormatError as exc:
                logger.warning("not sent %s: format error (%s)", sid, exc)
                return NotificationOutcome(sid, elig, format_error=str(exc))
            results = tuple(
                self._deliver_one(decision, chat, ref, text, elig.deadline_at, now)
                for chat, ref in self._dest
            )
            return NotificationOutcome(sid, elig, results)

    def handle_many(self, decisions: Iterable[SignalDecision]) -> tuple[NotificationOutcome, ...]:
        """``handle`` each decision in order (e.g. ``SignalLedger.ready()`` after a restart)."""
        return tuple(self.handle(d) for d in decisions)

    # -- internals -------------------------------------------------------------------------

    def _write(self, record: DeliveryRecord) -> None:
        """Persist first, then adopt (a failed write leaves memory and disk unchanged)."""
        new_state = self._state.put(record)
        if self._store is not None:
            try:
                self._store.record(new_state, record)
            except OSError as exc:
                raise DeliveryStoreError(
                    f"delivery state write failed: {type(exc).__name__}"
                ) from None
        self._state = new_state

    def _write_after_send(self, record: DeliveryRecord) -> None:
        """Adopt first (Telegram already answered), then persist; a failed write raises and
        the disk keeps the SENDING claim -> next run = unknown outcome (possible duplicate)."""
        new_state = self._state.put(record)
        self._state = new_state
        if self._store is not None:
            try:
                self._store.record(new_state, record)
            except OSError as exc:
                raise DeliveryStoreError(
                    f"delivery state write failed: {type(exc).__name__}"
                ) from None

    def _base(
        self, decision: SignalDecision, ref: str, deadline: pd.Timestamp, now: pd.Timestamp
    ) -> dict:
        return {
            "delivery_id": delivery_id(
                decision.decision_id, NOTIFICATION_TYPE, self.settings.channel, ref
            ),
            "signal_id": decision.decision_id,
            "symbol": decision.symbol,
            "notification_type": NOTIFICATION_TYPE,
            "channel": self.settings.channel,
            "destination_ref": ref,
            "processed_at": decision.processed_at,
            "deadline_at": deadline,
            "updated_at": now,
        }

    def _expire_all(
        self, decision: SignalDecision, elig: Eligibility, now: pd.Timestamp
    ) -> tuple[DestinationResult, ...]:
        """TG-11: past the deadline -> EXPIRED, stored only, never sent."""
        assert elig.deadline_at is not None
        out = []
        for _, ref in self._dest:
            base = self._base(decision, ref, elig.deadline_at, now)
            rec = self._state.get(base["delivery_id"])
            if rec is not None and rec.terminal:
                out.append(DestinationResult(ref, DispatchAction.ALREADY_FINAL, rec))
                continue
            if rec is None:
                new = DeliveryRecord(
                    **base,
                    status=DeliveryStatus.EXPIRED,
                    attempts=0,
                    unknown_outcomes=0,
                    last_error=IneligibleReason.DEADLINE_PASSED.value,
                )
            else:
                stale = rec.status is DeliveryStatus.SENDING
                new = rec.evolve(
                    status=DeliveryStatus.EXPIRED,
                    unknown_outcomes=rec.unknown_outcomes + int(stale),
                    last_outcome=SendOutcome.UNKNOWN.value if stale else rec.last_outcome,
                    next_attempt_at=None,
                    updated_at=now,
                    last_error=IneligibleReason.DEADLINE_PASSED.value,
                )
            self._write(new)
            logger.info("expired %s -> %s", decision.decision_id, ref)
            out.append(DestinationResult(ref, DispatchAction.EXPIRED, new))
        return tuple(out)

    def _deliver_one(
        self,
        decision: SignalDecision,
        chat_id: str,
        ref: str,
        text: str,
        deadline: pd.Timestamp,
        now: pd.Timestamp,
    ) -> DestinationResult:
        base = self._base(decision, ref, deadline, now)
        rec = self._state.get(base["delivery_id"])
        if rec is not None and rec.terminal:
            return DestinationResult(ref, DispatchAction.ALREADY_FINAL, rec)
        if (
            rec is not None
            and rec.status is DeliveryStatus.RETRY_WAIT
            and rec.next_attempt_at is not None
            and now < rec.next_attempt_at
        ):
            return DestinationResult(ref, DispatchAction.WAITING, rec)
        stale = rec is not None and rec.status is DeliveryStatus.SENDING  # crash: outcome unknown
        attempts = 0 if rec is None else rec.attempts
        unknown = (0 if rec is None else rec.unknown_outcomes) + int(stale)
        if rec is not None and attempts >= self.settings.max_attempts:
            failed = rec.evolve(
                status=DeliveryStatus.FAILED,
                unknown_outcomes=unknown,
                last_outcome=SendOutcome.UNKNOWN.value if stale else rec.last_outcome,
                next_attempt_at=None,
                updated_at=now,
                last_error="attempts_exhausted",
            )
            self._write(failed)
            return DestinationResult(ref, DispatchAction.FAILED, failed)
        claim = DeliveryRecord(
            **base,
            status=DeliveryStatus.SENDING,
            attempts=attempts + 1,
            unknown_outcomes=unknown,
            first_attempt_at=now
            if rec is None or rec.first_attempt_at is None
            else rec.first_attempt_at,
            last_attempt_at=now,
            text_sha256=text_sha256(text),
            last_outcome=SendOutcome.UNKNOWN.value
            if stale
            else (rec.last_outcome if rec else None),
            last_error="" if rec is None else rec.last_error,
        )
        self._write(claim)  # raises -> nothing sent
        result = self._send(chat_id, text)
        after = self._after_clock(now)
        final = self._after_send(claim, result, after)
        self._write_after_send(final)
        action = {
            DeliveryStatus.DELIVERED: DispatchAction.SENT,
            DeliveryStatus.RETRY_WAIT: DispatchAction.RETRY_SCHEDULED,
            DeliveryStatus.FAILED: DispatchAction.FAILED,
            DeliveryStatus.EXPIRED: DispatchAction.EXPIRED,
        }[final.status]
        logger.info(
            "delivery %s -> %s: %s (%s) %s",
            decision.decision_id,
            ref,
            final.status.value,
            result.outcome.value,
            final.last_error,
        )
        return DestinationResult(ref, action, final, result)

    def _after_clock(self, now: pd.Timestamp) -> pd.Timestamp:
        """Edge time once Telegram answered, never earlier than the attempt (review R3, Prompt
        #18): a failing or backward clock must not discard a known result - losing Telegram's
        ``message_id`` would leave ``SENDING`` and cause a resend after a restart."""
        try:
            after = self._now()
        except Exception as exc:  # noqa: BLE001 - the send result must still be recorded
            logger.warning(
                "clock() failed after send (%s); using the attempt time", type(exc).__name__
            )
            return now
        return max(after, now)

    def _send(self, chat_id: str, text: str) -> SendResult:
        assert self._transport is not None
        try:
            result = self._transport.send_message(chat_id, text)
        except Exception as exc:  # noqa: BLE001 - a transport must not crash the service
            return SendResult(
                SendOutcome.UNKNOWN, error=f"transport_exception: {type(exc).__name__}"
            )
        if not isinstance(result, SendResult):
            return SendResult(SendOutcome.UNKNOWN, error="transport_returned_no_result")
        if result.error:
            safe = redact(result.error, self._secrets)
            if safe != result.error:
                result = SendResult(
                    result.outcome,
                    message_id=result.message_id,
                    http_status=result.http_status,
                    error_code=result.error_code,
                    retry_after_seconds=result.retry_after_seconds,
                    error=safe,
                )
        return result

    def _after_send(
        self, claim: DeliveryRecord, result: SendResult, after: pd.Timestamp
    ) -> DeliveryRecord:
        """Record transition for ``result``. Implements TG-11, TG-17."""
        common = {"updated_at": after, "last_outcome": result.outcome.value}
        if result.outcome is SendOutcome.DELIVERED:
            return claim.evolve(
                status=DeliveryStatus.DELIVERED,
                message_id=result.message_id,
                delivered_at=after,
                last_error="",
                **common,
            )
        error = redact(result.error or result.outcome.value, self._secrets)
        if result.outcome is SendOutcome.PERMANENT:
            return claim.evolve(status=DeliveryStatus.FAILED, last_error=error, **common)
        unknown = claim.unknown_outcomes + int(result.outcome is SendOutcome.UNKNOWN)
        if claim.attempts >= self.settings.max_attempts:
            return claim.evolve(
                status=DeliveryStatus.FAILED,
                unknown_outcomes=unknown,
                last_error=f"attempts_exhausted; {error}",
                **common,
            )
        wait = self.settings.backoff_seconds(claim.attempts)
        if self.settings.honor_retry_after and result.retry_after_seconds is not None:
            wait = max(wait, result.retry_after_seconds)
        next_at = after + pd.Timedelta(seconds=wait)
        if next_at > claim.deadline_at:
            return claim.evolve(
                status=DeliveryStatus.EXPIRED,
                unknown_outcomes=unknown,
                last_error=f"deadline_before_next_attempt; {error}",
                **common,
            )
        return claim.evolve(
            status=DeliveryStatus.RETRY_WAIT,
            unknown_outcomes=unknown,
            next_attempt_at=next_at,
            last_error=error,
            **common,
        )


def build_notification_service(
    *,
    settings: TelegramSettings,
    spec: SymbolSpecification,
    store: DeliveryStore | None,
    environ: Mapping[str, str] | None = None,
    opener: Opener | None = None,
    clock: Clock | None = None,
) -> NotificationService:
    """Service from the configuration. Implements TG-12, ENG-40.

    ``telegram.enabled`` false -> a service that never sends (no secret read). Enabled -> the
    token and chat ids are read from the environment (``config.load_env`` first); missing or
    malformed -> ``TelegramConfigError`` naming the variable only. Building sends nothing.
    """
    if not settings.enabled:
        return NotificationService(settings=settings, spec=spec, store=store, clock=clock)
    creds = TelegramCredentials.from_env(settings, environ)
    transport = BotApiTransport(
        creds.token,
        api_base_url=settings.api_base_url,
        timeout_seconds=settings.request_timeout_seconds,
        opener=opener,
    )
    return NotificationService(
        settings=settings,
        spec=spec,
        transport=transport,
        destinations=creds.chat_ids,
        store=store,
        clock=clock,
        secrets=creds.secrets,
    )
