"""Signal Engine V1.1 (Context 08): first touch + Risk plan + safety gates -> SignalDecision.

Rules: SIGNAL-001...006 (owner decision DEC-SIGNAL-001: setup identity = zone id, the first
touch consumes the zone, one immutable event per signal, never a late or replayed signal,
JSON + JSONL persistence, leverage on the worst-case entry), TG-05, TG-08, TG-09, TREND-006,
LEV-001...004; safety gates Q-074 (quote age limit still UNRESOLVED -> fail closed) and
SWING-017 (ATR parity). Input comes only from the Entry touch layer, the Risk Engine and the
Entry run; nothing is recomputed (ENG-13, ARC-07).

Only ``READY`` decisions are deliverable to the Telegram layer (Context 09). Nothing here
sends a message, connects to an exchange or places an order (ARCH-001...008, TG-01, TG-06).
"""

from gold_forecast.signals.engine import SignalEngine, SignalProcessing, decide, live_gate_reasons
from gold_forecast.signals.models import (
    GateReason,
    SignalDecision,
    SignalLedger,
    SignalOutcome,
    SignalStatus,
    TradeSignal,
    signal_id,
    trend_label,
)
from gold_forecast.signals.settings import (
    ALGORITHM_ID,
    SignalConfigError,
    SignalSettings,
    load_signal_settings,
)
from gold_forecast.signals.store import SignalStore, SignalStoreError

__all__ = [
    "ALGORITHM_ID",
    "GateReason",
    "SignalConfigError",
    "SignalDecision",
    "SignalEngine",
    "SignalLedger",
    "SignalOutcome",
    "SignalProcessing",
    "SignalSettings",
    "SignalStatus",
    "SignalStore",
    "SignalStoreError",
    "TradeSignal",
    "decide",
    "live_gate_reasons",
    "load_signal_settings",
    "signal_id",
    "trend_label",
]
