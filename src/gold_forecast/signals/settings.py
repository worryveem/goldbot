"""Signal Engine configuration (``configs/strategy.yaml`` section ``signal``).

Every value restates a LOCKED rule (SIGNAL-001...006 - owner decision DEC-SIGNAL-001, TG-08,
TG-09, TREND-006) and is **verified, not chosen**: a different value is refused (ENG-52).

The quote freshness limit is NOT a signal parameter: it is ``quote.max_age_seconds`` of
``configs/market_data.yaml`` (one source of truth, RISK-008 / Q-074). It is still UNRESOLVED
(``null``): with ``None`` no signal can ever be deliverable (fail closed, SIGNAL-004); the
engine never invents an age limit (ENG-15).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gold_forecast.config import load_market_data_config, load_strategy_config
from gold_forecast.market_data.models import EXECUTION_TIMEFRAMES, Timeframe

ALGORITHM_ID = "signal/v1.1"  # SIGNAL-001...006, TG-08, TG-09
RULE_VERSION = "V1.1"
LOCKED_TIMEFRAME = Timeframe.H1  # TG-08: H1 alone emits an alert
LOCKED_DIRECTION_TIMEFRAME = Timeframe.H4  # TG-08 / ENTRY-006: H4 = direction filter
LOCKED_SETUP_IDENTITY = "zone_id"  # SIGNAL-001 (Q-071)
LOCKED_FIRST_TOUCH = "consumes"  # SIGNAL-002
LOCKED_LIFECYCLE = "single_immutable_event"  # SIGNAL-003 (Q-070)
LOCKED_LATE_SIGNALS = "never"  # SIGNAL-004 (Q-075, TREND-006)
LOCKED_LIVE_OBSERVATION = "quote_only"  # SIGNAL-004
LOCKED_STORE = "json_snapshot_jsonl_log"  # SIGNAL-005 (Q-004)
LOCKED_LEVERAGE_ENTRY = "worst_entry"  # SIGNAL-006 (Q-099)


class SignalConfigError(ValueError):
    """Invalid or non-LOCKED signal configuration."""


def _locked(value: Any, expected: Any, name: str, rule: str) -> None:
    if value != expected:
        raise SignalConfigError(
            f"signal.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


@dataclass(frozen=True)
class SignalSettings:
    """Validated signal parameters. ``quote_max_age_seconds`` = ``None`` means UNRESOLVED."""

    quote_max_age_seconds: float | None
    timeframe: Timeframe = LOCKED_TIMEFRAME
    direction_timeframe: Timeframe = LOCKED_DIRECTION_TIMEFRAME
    setup_identity: str = LOCKED_SETUP_IDENTITY
    first_touch: str = LOCKED_FIRST_TOUCH
    lifecycle: str = LOCKED_LIFECYCLE
    late_signals: str = LOCKED_LATE_SIGNALS
    live_observation: str = LOCKED_LIVE_OBSERVATION
    store: str = LOCKED_STORE
    leverage_entry: str = LOCKED_LEVERAGE_ENTRY
    algorithm_id: str = ALGORITHM_ID
    rule_version: str = RULE_VERSION

    def __post_init__(self) -> None:
        age = self.quote_max_age_seconds
        if age is not None:
            if isinstance(age, bool) or not isinstance(age, int | float):
                raise SignalConfigError(f"quote.max_age_seconds must be a number, got {age!r}")
            if not (math.isfinite(age) and age > 0):
                raise SignalConfigError(f"quote.max_age_seconds must be > 0, got {age!r}")
            object.__setattr__(self, "quote_max_age_seconds", float(age))
        # DEC-M15-001: H1 (H4 direction filter, TG-08) or M15 (independent, no filter)
        timeframe = Timeframe.parse(self.timeframe)
        if timeframe not in EXECUTION_TIMEFRAMES:
            _locked(timeframe, LOCKED_TIMEFRAME, "timeframe", "TG-08, DEC-M15-001")
        _locked(
            Timeframe.parse(self.direction_timeframe),
            EXECUTION_TIMEFRAMES[timeframe],
            "direction_timeframe",
            "TG-08, DEC-M15-001",
        )
        object.__setattr__(self, "timeframe", timeframe)
        object.__setattr__(self, "direction_timeframe", EXECUTION_TIMEFRAMES[timeframe])
        _locked(self.setup_identity, LOCKED_SETUP_IDENTITY, "setup_identity", "SIGNAL-001")
        _locked(self.first_touch, LOCKED_FIRST_TOUCH, "first_touch", "SIGNAL-002")
        _locked(self.lifecycle, LOCKED_LIFECYCLE, "lifecycle", "SIGNAL-003")
        _locked(self.late_signals, LOCKED_LATE_SIGNALS, "late_signals", "SIGNAL-004")
        _locked(self.live_observation, LOCKED_LIVE_OBSERVATION, "live_observation", "SIGNAL-004")
        _locked(self.store, LOCKED_STORE, "store", "SIGNAL-005")
        _locked(self.leverage_entry, LOCKED_LEVERAGE_ENTRY, "leverage_entry", "SIGNAL-006")
        _locked(self.algorithm_id, ALGORITHM_ID, "algorithm", "SIGNAL-001...006")
        _locked(self.rule_version, RULE_VERSION, "rule_version", "DEC-PACK")

    def for_timeframe(self, timeframe: Timeframe | str) -> SignalSettings:
        """The same LOCKED rules for another execution timeframe (DEC-M15-001: H1 or M15).

        The timeframe is part of ``identity()``, so each timeframe has its own ledger."""
        tf = Timeframe.parse(timeframe)
        return dataclasses.replace(
            self, timeframe=tf, direction_timeframe=EXECUTION_TIMEFRAMES.get(tf, tf)
        )

    @property
    def freshness_resolved(self) -> bool:
        """False while the quote age limit is UNRESOLVED (Q-074) - nothing is deliverable."""
        return self.quote_max_age_seconds is not None

    def identity(self) -> dict[str, Any]:
        """Parameters that determine the output (hashed into ``params_hash``)."""
        return {
            "algorithm_id": self.algorithm_id,
            "rule_version": self.rule_version,
            "timeframe": Timeframe.parse(self.timeframe).value,
            "direction_timeframe": Timeframe.parse(self.direction_timeframe).value,
            "setup_identity": self.setup_identity,
            "first_touch": self.first_touch,
            "lifecycle": self.lifecycle,
            "late_signals": self.late_signals,
            "live_observation": self.live_observation,
            "store": self.store,
            "leverage_entry": self.leverage_entry,
            "quote_max_age_seconds": self.quote_max_age_seconds,
        }

    @property
    def params_hash(self) -> str:
        """SHA-256 (first 16 hex chars) of ``identity()`` = ``config_hash`` of each decision."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @property
    def ledger_hash(self) -> str:
        """Compatibility key of a ``SignalLedger``: the rule identity **without** the quote age
        limit. Resolving Q-074 (null -> a value) must keep the existing ledger, otherwise zones
        already consumed could be decided again (SIGNAL-002)."""
        rules = {k: v for k, v in self.identity().items() if k != "quote_max_age_seconds"}
        payload = json.dumps(rules, sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @classmethod
    def from_config(
        cls, strategy_config: dict[str, Any], market_config: dict[str, Any]
    ) -> SignalSettings:
        """Build from the strategy config (``signal`` section) and the market data config."""
        section = strategy_config.get("signal", strategy_config)
        if not isinstance(section, dict) or not section:
            raise SignalConfigError("Missing 'signal' section in the strategy configuration")
        _locked(section.get("algorithm"), "signal_v1_1", "algorithm", "SIGNAL-001...006")
        required = (
            "timeframe",
            "direction_timeframe",
            "setup_identity",
            "first_touch",
            "lifecycle",
            "late_signals",
            "live_observation",
            "store",
            "leverage_entry",
        )
        missing = [key for key in required if key not in section]
        if missing:
            raise SignalConfigError(f"signal section is missing {missing} (ENG-15)")
        quote = market_config.get("quote")
        if not isinstance(quote, dict) or "max_age_seconds" not in quote:
            raise SignalConfigError("market_data quote.max_age_seconds must be present (ENG-15)")
        rule_version = (
            strategy_config.get("rule_version", RULE_VERSION)
            if "signal" in strategy_config
            else RULE_VERSION
        )
        return cls(
            quote_max_age_seconds=quote["max_age_seconds"],
            timeframe=Timeframe.parse(section["timeframe"]),
            direction_timeframe=Timeframe.parse(section["direction_timeframe"]),
            setup_identity=section["setup_identity"],
            first_touch=section["first_touch"],
            lifecycle=section["lifecycle"],
            late_signals=section["late_signals"],
            live_observation=section["live_observation"],
            store=section["store"],
            leverage_entry=section["leverage_entry"],
            rule_version=rule_version,
        )


def load_signal_settings(
    strategy_path: str | Path | None = None, market_path: str | Path | None = None
) -> SignalSettings:
    """Load ``configs/strategy.yaml`` (``signal``) + ``configs/market_data.yaml`` (``quote``)."""
    return SignalSettings.from_config(
        load_strategy_config(strategy_path), load_market_data_config(market_path)
    )
