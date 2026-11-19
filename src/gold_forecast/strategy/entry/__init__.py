"""Entry Zone Engine V1.1 (Context 06): entry candidates on H1, filtered by H4.

Rules: ENT-01...06, ENT-08, ENTRY-001...008 (docs/STRATEGY_RULES.md §5, §5.1, DEC-PACK) and
ENTRY-009...012 (DEC-ENTRY-001) and ENTRY-013 (DEC-ENTRY-002); inputs from TREND-005 / TREND-011
(trendline filter and touch band), RISK-013 (ATR14 source), SWING-022 (no candidate during
warm-up) and SWING-023 (data-gap cancellation). Input comes only from the Market Data
Engine (``CandleSeries``, ``SymbolSpecification``), the Swing, Dow and Trendline Engines;
the engine never calls MetaTrader 5, never recomputes swings, Dow or trendlines, and knows
nothing about SL / TP, leverage, Telegram or orders (ENG-13, ARCH-001...008).

Three independent sources (ENT-05): ``TRENDLINE_INTERACTION`` (active line projected to the
current bar +/- h), ``CORRECTION_ZONE`` (1/3, 1/2, 2/3 of the latest confirmed Structural
impulse, clipped to the 1/3 - 2/3 corridor) and ``HL_LH_RETEST`` (latest confirmed
Structural HL / LH +/- h). ``h = max(0.10*ATR14, 2*bar spread, 2*tick_size)`` frozen at
creation. Candidates exist only when H4 and H1 Dow agree and TREND-005 passes; they are
cancelled / expire per ENTRY-005 and are never re-created for the same reference
(ENTRY-013). Touches (``touch.py``) are input data for later layers - never an alert here.

Live alerts stay disabled while ATR parity is UNVERIFIED (SWING-017) and until the Risk
Engine (Context 07) validates touches.
"""

from gold_forecast.strategy.entry.eligibility import (
    Eligibility,
    EntryBarView,
    assess_eligibility,
    cancellation_reasons,
    latest_retest_pivot,
    leg_from,
    side_for,
)
from gold_forecast.strategy.entry.engine import EntryEngine, EntryRunResult, analyze_entries
from gold_forecast.strategy.entry.machine import BarRecord, EntryMachine
from gold_forecast.strategy.entry.models import (
    CandidateStatus,
    EndReason,
    EntryCandidate,
    EntryEvent,
    EntryEventKind,
    EntrySource,
    EntryState,
    EntryStatus,
    LegRef,
    PivotRef,
    PricePosition,
    candidate_id,
    leg_id,
)
from gold_forecast.strategy.entry.settings import (
    ALGORITHM_ID,
    EntryConfigError,
    EntrySettings,
    load_entry_settings,
)
from gold_forecast.strategy.entry.snapshot import EntrySnapshot, EntrySnapshotError
from gold_forecast.strategy.entry.sources import (
    ZoneProposal,
    correction_proposals,
    retest_proposal,
    trendline_proposal,
)
from gold_forecast.strategy.entry.touch import (
    AlertableZone,
    ObservationKind,
    TouchDetection,
    TouchEvaluation,
    TouchEvent,
    TouchLedger,
    TouchObservation,
    TouchOutcome,
    TouchReplay,
    alertable_zones,
    build_alertable_zones,
    confluence_id,
    detect_touches,
    evaluate_touch,
    replay_bar_touches,
    touch_event_id,
)
from gold_forecast.strategy.entry.zones import (
    PriceBasisError,
    correction_corridor,
    correction_levels,
    correction_subzones,
    executable_band,
    half_width,
    intersection,
    ranges_meet,
    retest_zone,
    trendline_zone,
)

__all__ = [
    "ALGORITHM_ID",
    "AlertableZone",
    "BarRecord",
    "CandidateStatus",
    "Eligibility",
    "EndReason",
    "EntryBarView",
    "EntryCandidate",
    "EntryConfigError",
    "EntryEngine",
    "EntryEvent",
    "EntryEventKind",
    "EntryMachine",
    "EntryRunResult",
    "EntrySettings",
    "EntrySnapshot",
    "EntrySnapshotError",
    "EntrySource",
    "EntryState",
    "EntryStatus",
    "LegRef",
    "ObservationKind",
    "PivotRef",
    "PriceBasisError",
    "PricePosition",
    "TouchDetection",
    "TouchEvaluation",
    "TouchEvent",
    "TouchLedger",
    "TouchObservation",
    "TouchOutcome",
    "TouchReplay",
    "ZoneProposal",
    "alertable_zones",
    "analyze_entries",
    "assess_eligibility",
    "build_alertable_zones",
    "cancellation_reasons",
    "candidate_id",
    "confluence_id",
    "correction_corridor",
    "correction_levels",
    "correction_proposals",
    "correction_subzones",
    "detect_touches",
    "evaluate_touch",
    "executable_band",
    "half_width",
    "intersection",
    "latest_retest_pivot",
    "leg_from",
    "leg_id",
    "load_entry_settings",
    "ranges_meet",
    "replay_bar_touches",
    "retest_proposal",
    "retest_zone",
    "side_for",
    "touch_event_id",
    "trendline_proposal",
    "trendline_zone",
]
