"""Trendline Strategy V2 (DEC-STRAT-002): body swings, simple Dow, A-B-C-D trendlines.

Execution timeframe M15 (H1 / H4 keep the V1.1 engines until the owner upgrades them).
Swing / Dow / Trendline lifecycle are computed on closed bars only; the entry is the realtime
touch of an ACTIVE line in the Dow direction; SL / TP / Risk are the unchanged Risk Engine
(``TlRiskEngine`` reuses its code). See ``docs/trendline_strategy.md``.
"""

from gold_forecast.strategy.tl.bootstrap import BootstrapConfirmation, StructureBootstrap
from gold_forecast.strategy.tl.engine import (
    RiskStructureView,
    TlDetection,
    TlEntryState,
    TlMtfEntryState,
    TlMtfRunResult,
    TlReplay,
    TlRunResult,
    analyze_tl,
    analyze_tl_mtf,
    replay_tl_bar_touches,
)
from gold_forecast.strategy.tl.machine import TlMachine, touch_half_width
from gold_forecast.strategy.tl.models import (
    Approach,
    BarState,
    BodySwing,
    CandidateLevel,
    DowTrend,
    LineDirection,
    LineStatus,
    ProtectedLevel,
    SequenceSwing,
    StatusChange,
    Trendline,
)
from gold_forecast.strategy.tl.risk import TlRiskEngine
from gold_forecast.strategy.tl.settings import TlConfigError, TlStrategySettings, load_tl_settings

__all__ = [
    "Approach",
    "BarState",
    "BodySwing",
    "BootstrapConfirmation",
    "CandidateLevel",
    "DowTrend",
    "LineDirection",
    "LineStatus",
    "ProtectedLevel",
    "RiskStructureView",
    "SequenceSwing",
    "StatusChange",
    "StructureBootstrap",
    "TlConfigError",
    "TlDetection",
    "TlEntryState",
    "TlMachine",
    "TlMtfEntryState",
    "TlMtfRunResult",
    "TlReplay",
    "TlRiskEngine",
    "TlRunResult",
    "TlStrategySettings",
    "Trendline",
    "analyze_tl",
    "analyze_tl_mtf",
    "load_tl_settings",
    "replay_tl_bar_touches",
    "touch_half_width",
]
