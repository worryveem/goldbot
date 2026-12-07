"""Settings of the Market Data Engine, validated when loaded (ENG-14, ENG-15).

Built from ``configs/market_data.yaml`` (data source, symbol, timeframes, fetch sizes,
retries, quote age, ATR) and ``configs/base.yaml`` (paths; for the legacy MT5 source also
the symbol default, broker clock and broker schedule).

Active source (Q-108): ``binance_usdm`` = Binance USDⓈ-M public market data, read-only, no
API key. Its timestamps are UTC (no broker clock conversion: the clock is UTC, H4 bars open
at 00/04/08/12/16/20 UTC) and the market is 24/7 (``GapRules.always_open``): every missing
H1 / H4 bar is a data gap. ``mt5`` is kept only for the research stage and its tests.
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
SOURCE_BINANCE_USDM = "binance_usdm"
SOURCE_MT5 = "mt5"
SOURCES = (SOURCE_BINANCE_USDM, SOURCE_MT5)
BINANCE_USDM_BASE_URL = "https://fapi.binance.com"


IP_GUARD_FILE = "binance_ip_guard.json"


def ip_guard_path(base_config: dict[str, Any]) -> Path | None:
    """``paths.runtime_dir/binance_ip_guard.json`` (None without ``paths.runtime_dir``)."""
    if "runtime_dir" not in (base_config.get("paths") or {}):
        return None
    return get_path(base_config, "runtime_dir") / IP_GUARD_FILE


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
    source: str = SOURCE_MT5
    binance_base_url: str = BINANCE_USDM_BASE_URL
    binance_timeout_seconds: float = 10.0
    binance_contract_type: str = "PERPETUAL"
    max_clock_skew_seconds: float = 5.0
    binance_ip_guard_path: Path | None = None  # shared 429 / 418 ban file (all local processes)
    base_config: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.source not in SOURCES:
            raise MarketDataConfigError(f"source must be one of {SOURCES}, got {self.source!r}")
        if self.source == SOURCE_BINANCE_USDM:
            if not str(self.binance_base_url).startswith("https://"):
                raise MarketDataConfigError("binance.base_url must be an https:// URL")
            if not self.binance_timeout_seconds > 0:
                raise MarketDataConfigError("binance.timeout_seconds must be > 0")
            if not self.max_clock_skew_seconds > 0:
                raise MarketDataConfigError("binance.max_clock_skew_seconds must be > 0")
            if self.broker_timezone != "UTC" or self.broker_time_offset_hours != 0:
                raise MarketDataConfigError("Binance timestamps are UTC: no broker clock (Q-108)")
            if not self.gap_rules.continuous:
                raise MarketDataConfigError("Binance trades 24/7: sessions must be continuous")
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
        source = market_config.get("source", SOURCE_MT5)
        if source == SOURCE_BINANCE_USDM:
            return cls._binance(base_config, market_config, symbol, timeframes, latest_bars)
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

    @classmethod
    def _binance(
        cls,
        base_config: dict[str, Any],
        market_config: dict[str, Any],
        symbol: str | None,
        timeframes: tuple[Timeframe, ...],
        latest_bars: dict[Timeframe, int],
    ) -> MarketDataSettings:
        """Binance USDⓈ-M settings: UTC clock, 24/7 market (Q-108); base.yaml ``data`` unused."""
        connection = market_config.get("connection", {}) or {}
        quote = market_config.get("quote", {}) or {}
        atr = market_config.get("atr", {}) or {}
        binance = market_config.get("binance", {}) or {}
        sessions = market_config.get("sessions", {}) or {}
        if sessions.get("continuous") is not True:
            raise MarketDataConfigError("sessions.continuous must be true for Binance (24/7)")
        max_age = quote.get("max_age_seconds")
        return cls(
            symbol=symbol or market_config.get("symbol") or "",
            timeframes=timeframes,
            latest_bars=latest_bars,
            broker_timezone="UTC",
            broker_time_offset_hours=0,
            gap_rules=GapRules.always_open(),
            max_unexpected_gap_hours=float(sessions.get("max_unexpected_gap_hours", 0.5)),
            max_attempts=connection.get("max_attempts", 3),
            retry_delay_seconds=float(connection.get("retry_delay_seconds", 2.0)),
            verify_broker_clock=bool(connection.get("verify_clock", True)),
            quote_max_age_seconds=None if max_age is None else float(max_age),
            atr_period=atr.get("period", LOCKED_ATR_PERIOD),
            atr_method=atr.get("method", ATR_METHOD),
            raw_dir=get_path(base_config, "raw_dir") if "paths" in base_config else None,
            source=SOURCE_BINANCE_USDM,
            binance_base_url=str(binance.get("base_url", BINANCE_USDM_BASE_URL)),
            binance_timeout_seconds=float(binance.get("timeout_seconds", 10.0)),
            binance_contract_type=str(binance.get("contract_type", "PERPETUAL")),
            max_clock_skew_seconds=float(binance.get("max_clock_skew_seconds", 5.0)),
            binance_ip_guard_path=ip_guard_path(base_config),
            base_config=base_config,
        )

    @property
    def is_binance(self) -> bool:
        """True for the active Binance USDⓈ-M source (Q-108)."""
        return self.source == SOURCE_BINANCE_USDM

    def broker_clock(self) -> BrokerClock:
        """Bar clock: UTC for Binance; MT5 server clock (``BrokerTimezoneError`` if unset)."""
        return BrokerClock.from_config(
            {
                "broker_timezone": self.broker_timezone,
                "broker_time_offset_hours": self.broker_time_offset_hours,
            }
        )
