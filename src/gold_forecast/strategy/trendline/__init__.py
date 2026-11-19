"""Trendline Engine V1.1 (Context 05): versioned trendlines from confirmed Structural swings.

Rules: TL-01...06, TREND-001...007 (docs/STRATEGY_RULES.md §4, §4.1, DEC-PACK, DEC-AGENT-001)
and TREND-008...011 (owner decision DEC-TREND-001). Input comes only from the Market Data
Engine (``CandleSeries``), the Swing Engine (``SwingRunResult``) and the Dow Engine
(``DowRunResult``); the engine never calls MetaTrader 5, never recomputes swings or Dow,
never changes the Dow state (DOW-22) and knows nothing about entries, risk, leverage or
Telegram (ENG-13).

Construction (TREND-001, TREND-007, TREND-008): BULL L1 -> H1 -> L2 (three consecutive
confirmed Structural pivots, L2 labeled HL by Dow) and a closed bar with Close > H1 after the
L2 pivot bar, before the next Structural pivot; the line passes through L1 and L2 on the real
bar-index axis (TREND-003). BEAR symmetric (H2 labeled LH, Close < L1). One active line per
direction, versioned (TREND-004); active only while the same-timeframe Dow is in the matching
direction, and only if it already was when the line was born (TREND-009). A strict close
beyond the line breaks it (TREND-002, TREND-010). The touch band is the Entry ``h`` of
ENTRY-003 (TREND-011), supplied by the caller.

Live alerts stay disabled while ATR parity is UNVERIFIED (SWING-017).
"""

from gold_forecast.strategy.trendline.engine import (
    TrendlineEngine,
    TrendlineRunResult,
    analyze_trendlines,
)
from gold_forecast.strategy.trendline.filters import (
    Alignment,
    Side,
    TimeframeContext,
    TrendFilterResult,
    timeframe_context,
    trend_filter,
)
from gold_forecast.strategy.trendline.geometry import (
    LinePosition,
    TouchAssessment,
    assess_touch,
    breaks_middle_pivot,
    closes_beyond_line,
    line_value,
    position,
    side_of,
)
from gold_forecast.strategy.trendline.machine import TrendlineBar, TrendlineMachine
from gold_forecast.strategy.trendline.models import (
    AnchorTriple,
    CandidateOutcome,
    LineSide,
    Trendline,
    TrendlineCandidate,
    TrendlineDirection,
    TrendlineEvent,
    TrendlineEventKind,
    TrendlineState,
    TrendlineStatus,
    TrendlineStatusCode,
)
from gold_forecast.strategy.trendline.settings import (
    ALGORITHM_ID,
    TrendlineConfigError,
    TrendlineSettings,
    load_trendline_settings,
)
from gold_forecast.strategy.trendline.snapshot import (
    TrendlineSnapshot,
    TrendlineSnapshotError,
    load_trendline_snapshot,
    save_trendline_snapshot,
)

__all__ = [
    "ALGORITHM_ID",
    "Alignment",
    "AnchorTriple",
    "CandidateOutcome",
    "LinePosition",
    "LineSide",
    "Side",
    "TimeframeContext",
    "TouchAssessment",
    "TrendFilterResult",
    "Trendline",
    "TrendlineBar",
    "TrendlineCandidate",
    "TrendlineConfigError",
    "TrendlineDirection",
    "TrendlineEngine",
    "TrendlineEvent",
    "TrendlineEventKind",
    "TrendlineMachine",
    "TrendlineRunResult",
    "TrendlineSettings",
    "TrendlineSnapshot",
    "TrendlineSnapshotError",
    "TrendlineState",
    "TrendlineStatus",
    "TrendlineStatusCode",
    "analyze_trendlines",
    "assess_touch",
    "breaks_middle_pivot",
    "closes_beyond_line",
    "line_value",
    "load_trendline_settings",
    "load_trendline_snapshot",
    "position",
    "save_trendline_snapshot",
    "side_of",
    "timeframe_context",
    "trend_filter",
]
