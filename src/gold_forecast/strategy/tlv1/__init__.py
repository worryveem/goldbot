"""Trendline V1 (DEC-STRAT-007 frozen spec, deployed by DEC-STRAT-008): M30 execution.

The unchanged TL2 structure (``strategy/tl``, TL2-001...019) runs on closed M30 bars; a
touch is traded only with the H1 Dow (TL2 engine on H1 bars built from the closed M30 bars)
in the same direction and ATR14 at or above its 30-day median; SL = 2.5 x ATR14 from the
worst-case entry, TP at net 4R (TLV1-001...010). See ``docs/trendline_v1.md``.
"""

from gold_forecast.strategy.tlv1.engine import (
    TlV1EntryState,
    TlV1RunResult,
    analyze_tlv1,
    h1_from_m30,
    replay_tlv1_bar_touches,
)
from gold_forecast.strategy.tlv1.risk import TlV1RiskEngine
from gold_forecast.strategy.tlv1.settings import (
    TlV1ConfigError,
    TlV1Settings,
    load_tlv1_settings,
)

__all__ = [
    "TlV1ConfigError",
    "TlV1EntryState",
    "TlV1RiskEngine",
    "TlV1RunResult",
    "TlV1Settings",
    "analyze_tlv1",
    "h1_from_m30",
    "load_tlv1_settings",
    "replay_tlv1_bar_touches",
]
