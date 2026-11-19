"""SL / TP / Risk Engine V1.1 (Context 07): risk assessment of entry touches on H1.

Rules: SL-04, TP-01...04, TP-06 (docs/STRATEGY_RULES.md §6, §7), RISK-001...010 (DEC-PACK),
RISK-011...013 (DEC-AGENT-001), RISK-014...018 (owner decision DEC-RISK-001) and LEV-001...004
(DEC-LEV-001, theoretical leverage, display only). Input comes only from the Entry Zone Engine
(``EntryRunResult``, ``TouchEvent``), the H1 Dow Engine (``DowRunResult``) and the Market Data
Engine (``CandleSeries``, ``SymbolSpecification``); swings, Dow states, trendlines and entry
zones are read, never recomputed or modified (ENG-13).

One ``RiskPlan`` per touch: stop beyond the latest confirmed Structural HL / LH outside the
band (RISK-001, RISK-015) with ``buffer = max(0.25*ATR14, spread, 2*tick)``; worst-case entry
(RISK-003); net 2R target, extension up to 4R behind the first opposing Structural level
(RISK-006, RISK-012); rejection on any obstacle before 2R (RISK-005, RISK-011), stop > 4 ATR,
spread > 0.15 ATR (RISK-008), absent fee data (RISK-007, RISK-014), net R:R < 2 (RISK-004) or
SL / TP reached before the entry (ENTRY-005, RISK-017). Prices are rounded on
``trade_tick_size`` preserving each constraint (RISK-016).

No order, no exchange connection, no Telegram (ARCH-001...008): ``RiskPlan.alerts_enabled`` is
always False here (Signal Engine = Context 08; live alerts also need ATR parity, SWING-017).
"""

from gold_forecast.strategy.risk.engine import RiskEngine, assess_risk
from gold_forecast.strategy.risk.levels import (
    TargetPlan,
    extension_level,
    find_obstacles,
    opposing_levels,
    plan_targets,
    resolve_stop_reference,
    tp_2r_price,
)
from gold_forecast.strategy.risk.leverage import FuturesLeverage, compute_futures_leverage
from gold_forecast.strategy.risk.models import (
    OpposingLevel,
    PreEntryHit,
    RejectReason,
    RiskPlan,
    RiskStatus,
    StopReference,
    StopSource,
    TargetRule,
    plan_id,
)
from gold_forecast.strategy.risk.pre_entry import PreEntryReach, reached_before_entry
from gold_forecast.strategy.risk.pricing import (
    CostModel,
    PricePurpose,
    RoundDirection,
    gross_rr,
    meets_ratio,
    round_for,
    round_to_tick,
    rounding_direction,
    sl_buffer,
    worst_entry,
)
from gold_forecast.strategy.risk.settings import (
    ALGORITHM_ID,
    FeeModel,
    LeverageSettings,
    RiskConfigError,
    RiskSettings,
    load_leverage_settings,
    load_risk_settings,
)

__all__ = [
    "ALGORITHM_ID",
    "CostModel",
    "FeeModel",
    "FuturesLeverage",
    "LeverageSettings",
    "OpposingLevel",
    "PreEntryHit",
    "PreEntryReach",
    "PricePurpose",
    "RejectReason",
    "RiskConfigError",
    "RiskEngine",
    "RiskPlan",
    "RiskSettings",
    "RiskStatus",
    "RoundDirection",
    "StopReference",
    "StopSource",
    "TargetPlan",
    "TargetRule",
    "assess_risk",
    "compute_futures_leverage",
    "extension_level",
    "find_obstacles",
    "gross_rr",
    "load_leverage_settings",
    "load_risk_settings",
    "meets_ratio",
    "opposing_levels",
    "plan_id",
    "plan_targets",
    "reached_before_entry",
    "resolve_stop_reference",
    "round_for",
    "round_to_tick",
    "rounding_direction",
    "sl_buffer",
    "tp_2r_price",
    "worst_entry",
]
