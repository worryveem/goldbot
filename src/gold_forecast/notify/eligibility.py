"""Which Signal decisions may be sent, and until when (TG-05, TG-09, TG-11, SIGNAL-003/004).

Pure function of the decision, the edge clock value ``now`` (supplied by the caller), the
settings and the configured symbol (ENG-12). Nothing is recomputed: the Signal Engine already
applied every strategic and live safety gate (Risk VALID, live quote, quote age, ATR parity -
SIGNAL-004, SWING-017); this layer only refuses what is not a deliverable ``READY`` decision,
what contradicts its own contract, and what is past the delivery deadline (TG-11). It never
upgrades a decision (fail closed).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from gold_forecast.market_data.models import require_utc
from gold_forecast.notify.settings import TelegramSettings
from gold_forecast.signals.models import SignalDecision, SignalOutcome, signal_id


class IneligibleReason(StrEnum):
    """Why a decision is not sent (internal - never in a message, TG-03)."""

    NOTIFICATIONS_DISABLED = "notifications_disabled"  # telegram.enabled = false
    INVALID_EVENT = "invalid_event"  # not a SignalDecision
    NOT_READY = "not_ready"  # BLOCKED / REJECTED / SUPPRESSED_DUPLICATE (SIGNAL-004)
    SIGNAL_MISSING = "signal_missing"  # READY without its TradeSignal
    IDENTITY_MISMATCH = "identity_mismatch"  # signal id / setup do not match (SIGNAL-001)
    SYMBOL_NOT_CONFIGURED = "symbol_not_configured"  # no trusted tick size for this symbol
    NOT_LIVE_QUOTE = "not_live_quote"  # SIGNAL-004: replay / closed-bar touch
    DEADLINE_UNRESOLVED = "delivery_deadline_unresolved"  # TG-11: max_delay_seconds null
    CLOCK_BEFORE_PROCESSING = "clock_before_processing"  # edge clock earlier than processed_at
    DEADLINE_PASSED = "delivery_deadline_passed"  # TG-11: stored as EXPIRED, never sent


@dataclass(frozen=True)
class Eligibility:
    """Result of ``assess_eligibility``. ``deadline_at`` is set when the deadline is known."""

    reasons: tuple[IneligibleReason, ...]
    deadline_at: pd.Timestamp | None

    @property
    def eligible(self) -> bool:
        """True when the decision may be sent now."""
        return not self.reasons

    @property
    def expired_only(self) -> bool:
        """True when the only obstacle is the passed deadline (record EXPIRED - TG-11)."""
        return self.reasons == (IneligibleReason.DEADLINE_PASSED,)


def assess_eligibility(
    decision: object,
    *,
    now: pd.Timestamp,
    settings: TelegramSettings,
    symbol: str,
) -> Eligibility:
    """Delivery eligibility of one decision. Implements TG-05, TG-09, TG-11 (SIGNAL-003/004).

    Only a ``READY`` decision whose ``TradeSignal`` matches it, of the configured ``symbol``,
    observed on a live quote, can be sent - and only while ``now - processed_at`` does not
    exceed ``max_delay_seconds`` (inclusive). ``max_delay_seconds`` null -> nothing is sent.
    """
    t = require_utc(now, "now")
    if not isinstance(decision, SignalDecision):
        return Eligibility((IneligibleReason.INVALID_EVENT,), None)
    reasons: list[IneligibleReason] = []
    if not settings.enabled:
        reasons.append(IneligibleReason.NOTIFICATIONS_DISABLED)
    if decision.outcome is not SignalOutcome.READY or not decision.deliverable:
        reasons.append(IneligibleReason.NOT_READY)
    s = decision.signal
    if s is None:
        reasons.append(IneligibleReason.SIGNAL_MISSING)
    elif (
        s.signal_id != decision.decision_id
        or s.signal_id != signal_id(decision.symbol, decision.timeframe, decision.setup_identity)
        or s.setup_identity != decision.setup_identity
        or s.symbol != decision.symbol
        or s.side is not decision.side
    ):
        reasons.append(IneligibleReason.IDENTITY_MISMATCH)
    if decision.symbol != symbol or (s is not None and s.symbol != symbol):
        reasons.append(IneligibleReason.SYMBOL_NOT_CONFIGURED)
    if decision.observation_kind != "QUOTE" or (s is not None and s.observation_kind != "QUOTE"):
        reasons.append(IneligibleReason.NOT_LIVE_QUOTE)
    deadline = None
    if settings.max_delay_seconds is None:
        reasons.append(IneligibleReason.DEADLINE_UNRESOLVED)
    else:
        deadline = decision.processed_at + pd.Timedelta(seconds=settings.max_delay_seconds)
        if t < decision.processed_at:
            reasons.append(IneligibleReason.CLOCK_BEFORE_PROCESSING)
        elif t > deadline:
            reasons.append(IneligibleReason.DEADLINE_PASSED)
    return Eligibility(tuple(reasons), deadline)
