"""Swing Engine V1.1 (Context 03): ZigZag ATR(14) with independent MINOR / STRUCTURAL levels.

Rules: SWG-01...04, SWING-001...023 (docs/STRATEGY_RULES.md §2, DEC-SWING-001,
DEC-SWING-002, DEC-AGENT-001). Input comes only from the Market Data Engine
(``CandleSeries``, ``SymbolSpecification``, ``AnalysisManifest``, ``calculate_atr``); the
engine never calls MetaTrader 5, never writes files except through the explicit snapshot
helpers, and knows nothing about Dow, trendlines, entries, risk or Telegram (ENG-13).

ATR parity with MT5 ``iATR`` is UNVERIFIED (SWING-017): ``SwingRunResult.live_alerts_allowed``
stays False until the manifest records a passed parity test.
"""

from gold_forecast.strategy.swing.engine import (
    GapPolicy,
    SwingEngine,
    SwingProvisioningError,
    SwingRunResult,
    detect_swings,
    manifest_algorithm_versions,
    provision_swing_manifest,
    warmup_block,
)
from gold_forecast.strategy.swing.equality import PivotComparison, compare_pivots, equal_tolerance
from gold_forecast.strategy.swing.models import (
    EventKind,
    Extreme,
    GapRecord,
    InputMode,
    LevelResult,
    LevelState,
    Phase,
    PivotKind,
    PivotRelation,
    PivotStatus,
    SwingCandidate,
    SwingEvent,
    SwingLevel,
    SwingPivot,
    SwingStatus,
)
from gold_forecast.strategy.swing.settings import (
    ALGORITHM_ID,
    SwingConfigError,
    SwingSettings,
    load_swing_settings,
)
from gold_forecast.strategy.swing.snapshot import (
    SnapshotError,
    SwingSnapshot,
    chain_hash,
    load_snapshot,
    save_snapshot,
)

__all__ = [
    "ALGORITHM_ID",
    "EventKind",
    "Extreme",
    "GapPolicy",
    "GapRecord",
    "InputMode",
    "LevelResult",
    "LevelState",
    "Phase",
    "PivotComparison",
    "PivotKind",
    "PivotRelation",
    "PivotStatus",
    "SnapshotError",
    "SwingCandidate",
    "SwingConfigError",
    "SwingEngine",
    "SwingEvent",
    "SwingLevel",
    "SwingPivot",
    "SwingProvisioningError",
    "SwingRunResult",
    "SwingSettings",
    "SwingSnapshot",
    "SwingStatus",
    "chain_hash",
    "compare_pivots",
    "detect_swings",
    "equal_tolerance",
    "load_snapshot",
    "load_swing_settings",
    "manifest_algorithm_versions",
    "provision_swing_manifest",
    "save_snapshot",
    "warmup_block",
]
