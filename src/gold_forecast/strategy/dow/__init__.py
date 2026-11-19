"""Dow Structure Engine V1.1 (Context 04): Dow FSM on confirmed Structural swings.

Rules: DOW-01...06, DOW-11...22 (docs/STRATEGY_RULES.md §3, DEC-PACK-DOW-TREND-RISK-2026-11-17)
on top of SWING-012 / SWING-013 (only confirmed **Structural** pivots, from their
confirmation time on). Input comes only from the Market Data Engine (``CandleSeries``) and
the Swing Engine (``SwingRunResult``); the engine never calls MetaTrader 5, never
recomputes swings, writes files only through the explicit snapshot helpers, and knows
nothing about trendlines, entries, risk, leverage or Telegram (ENG-13, DOW-22).

States: ``UNDETERMINED`` -> ``UP`` / ``DOWN`` (pair + protected pivot, DOW-16);
``UP`` / ``DOWN`` -> ``TRANSITION`` on a strict close beyond the active protection
(DOW-14, DOW-15, DOW-17); ``TRANSITION`` -> ``UP`` / ``DOWN`` only with a new post-break
pair and protected pivot (DOW-21). The same-bar order of a pivot confirmation and a close
check is an owner-approved choice (``dow.same_bar_order``, D-014, Q-101 closed).

Live alerts stay disabled while ATR parity is UNVERIFIED (SWING-017).
"""

from gold_forecast.strategy.dow.classifier import (
    CloseRelation,
    PivotLabel,
    close_relation,
    label_pivot,
    protection_violated,
    wick_pierced,
)
from gold_forecast.strategy.dow.engine import DowEngine, DowRunResult, analyze_dow
from gold_forecast.strategy.dow.fsm import (
    CloseAction,
    DowBar,
    DowMachine,
    FsmState,
    PivotAction,
    PivotDecision,
    decide_on_close,
    decide_on_pivot,
)
from gold_forecast.strategy.dow.models import (
    DowStatus,
    Impulse,
    LabeledSwing,
    MarketStructure,
    ProtectedRole,
    ProtectedStatus,
    ProtectedSwing,
    ReactionBand,
    SecondaryReaction,
    StructureEvent,
    StructureEventKind,
    StructureLabel,
    TrendState,
)
from gold_forecast.strategy.dow.reaction import (
    classify_reaction,
    evaluate_reaction,
    reference_levels,
    retracement,
)
from gold_forecast.strategy.dow.settings import (
    ALGORITHM_ID,
    DowConfigError,
    DowSettings,
    SameBarOrder,
    load_dow_settings,
)
from gold_forecast.strategy.dow.snapshot import (
    DowSnapshot,
    DowSnapshotError,
    load_dow_snapshot,
    save_dow_snapshot,
)

__all__ = [
    "ALGORITHM_ID",
    "CloseAction",
    "CloseRelation",
    "DowBar",
    "DowConfigError",
    "DowEngine",
    "DowMachine",
    "DowRunResult",
    "DowSettings",
    "DowSnapshot",
    "DowSnapshotError",
    "DowStatus",
    "FsmState",
    "Impulse",
    "LabeledSwing",
    "MarketStructure",
    "PivotAction",
    "PivotDecision",
    "PivotLabel",
    "ProtectedRole",
    "ProtectedStatus",
    "ProtectedSwing",
    "ReactionBand",
    "SameBarOrder",
    "SecondaryReaction",
    "StructureEvent",
    "StructureEventKind",
    "StructureLabel",
    "TrendState",
    "analyze_dow",
    "classify_reaction",
    "close_relation",
    "decide_on_close",
    "decide_on_pivot",
    "evaluate_reaction",
    "label_pivot",
    "load_dow_settings",
    "load_dow_snapshot",
    "protection_violated",
    "reference_levels",
    "retracement",
    "save_dow_snapshot",
    "wick_pierced",
]
