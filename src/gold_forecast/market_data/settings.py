"""Settings of the Market Data Engine, validated when loaded (ENG-14, ENG-15).

Built from ``configs/base.yaml`` (symbol default, broker clock, broker schedule, paths)
and ``configs/market_data.yaml`` (timeframes, fetch sizes, retries, quote age, ATR).
UNRESOLVED parameters have no implicit default: ``quote.max_age_seconds = null`` keeps
every quote ``FRESHNESS_UNKNOWN`` (not valid) instead of inventing a threshold.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gold_forecast.config import get_path
from gold_forecast.data.mt5_client import BrokerClock
from gold_forecast.data.quality import GapRules
from gold_forecast.market_data.atr import ATR_METHOD
from gold_forecast.market_data.models import Timeframe

logger = logging.getLogger(__name__)

LOCKED_ATR_PERIOD = 14  # SWING-016


class MarketDataConfigError(ValueError):
    """``configs/market_data.yaml`` (or the related base.yaml keys) is invalid."""


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise MarketDataConfigError(f"{name} must be a positive integer, got {value!r}")
    return value


@dataclass(frozen=True)
class MarketDataSettings:
    """Everything the Market Data Engine needs."""

    symbol: str
    timeframes: tuple[Timeframe, ...]
    latest_bars: dict[Timeframe, int]
    broker_timezone: str | None
    broker_time_offset_hours: int
    gap_rules: GapRules
    max_unexpected_gap_hours: float
    max_attempts: int = 3
    retry_delay_seconds: float = 2.0
    verify_broker_clock: bool = True
    quote_max_age_seconds: float | None = None
    atr_period: int = LOCKED_ATR_PERIOD
    atr_method: str = ATR_METHOD
    chunk_days: int = 30
    raw_dir: Path | None = None
    base_config: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.symbol or not str(self.symbol).strip():
            raise MarketDataConfigError("symbol must be a non-empty broker symbol name")
        if not self.timeframes:
            raise MarketDataConfigError("timeframes must not be empty")
        for tf in self.timeframes:
            _positive_int(self.latest_bars.get(tf), f"history.latest_bars.{tf.value}")
        _positive_int(self.max_attempts, "connection.max_attempts")
        if self.retry_delay_seconds < 0:
            raise MarketDataConfigError("connection.retry_delay_seconds must be >= 0")
        if self.quote_max_age_seconds is not None and self.quote_max_age_seconds <= 0:
            raise MarketDataConfigError("quote.max_age_seconds must be > 0 or null")
        _positive_int(self.atr_period, "atr.period")
        if self.atr_method != ATR_METHOD:
            raise MarketDataConfigError(
                f"atr.method must be {ATR_METHOD!r} (SWING-016), got {self.atr_method!r}"
            )
        if self.max_unexpected_gap_hours <= 0:
            raise MarketDataConfigError("quality.max_unexpected_gap_hours must be > 0")

    @classmethod
    def from_config(
        cls,
        base_config: dict[str, Any],
        market_config: dict[str, Any],
        *,
        symbol: str | None = None,
    ) -> MarketDataSettings:
        """Build and validate settings; ``symbol`` overrides both config files."""
        data = base_config.get("data", {}) or {}
        quality = base_config.get("quality", {}) or {}
        history = market_config.get("history", {}) or {}
        connection = market_config.get("connection", {}) or {}
        quote = market_config.get("quote", {}) or {}
        atr = market_config.get("atr", {}) or {}
        try:
            timeframes = tuple(Timeframe.parse(t) for t in market_config.get("timeframes", []))
            raw_bars = history.get("latest_bars", {}) or {}
            latest_bars = {Timeframe.parse(k): v for k, v in raw_bars.items()}
        except ValueError as exc:
            raise MarketDataConfigError(str(exc)) from exc
        atr_period = atr.get("period", LOCKED_ATR_PERIOD)
        if atr_period != LOCKED_ATR_PERIOD:
            logger.warning(
                "atr.period=%s differs from the LOCKED SWING-016 value %d; strategy engines "
                "must use period 14",
                atr_period,
                LOCKED_ATR_PERIOD,
            )
        max_age = quote.get("max_age_seconds")
        return cls(
            symbol=symbol or market_config.get("symbol") or data.get("symbol") or "",
            timeframes=timeframes,
            latest_bars=latest_bars,
            broker_timezone=data.get("broker_timezone"),
            broker_time_offset_hours=int(data.get("broker_time_offset_hours") or 0),
            gap_rules=GapRules.from_config(quality),
            max_unexpected_gap_hours=float(quality.get("max_unexpected_gap_hours", 3)),
            max_attempts=connection.get("max_attempts", 3),
            retry_delay_seconds=float(connection.get("retry_delay_seconds", 2.0)),
            verify_broker_clock=bool(connection.get("verify_broker_clock", True)),
            quote_max_age_seconds=None if max_age is None else float(max_age),
            atr_period=atr_period,
            atr_method=atr.get("method", ATR_METHOD),
            chunk_days=int((base_config.get("data_collection", {}) or {}).get("chunk_days", 30)),
            raw_dir=get_path(base_config, "raw_dir") if "paths" in base_config else None,
            base_config=base_config,
        )

    def broker_clock(self) -> BrokerClock:
        """Broker server clock; raises ``BrokerTimezoneError`` when not configured (ENG-20)."""
        return BrokerClock.from_config(
            {
                "broker_timezone": self.broker_timezone,
                "broker_time_offset_hours": self.broker_time_offset_hours,
            }
        )
