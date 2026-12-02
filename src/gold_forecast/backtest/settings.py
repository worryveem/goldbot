"""Backtest configuration (``configs/strategy.yaml`` section ``backtest``).

Every value restates a LOCKED rule of the owner decision DEC-BT-001 (BT-001...BT-008, Q-080)
and is **verified, not chosen**: a different value is refused (ENG-52). Nothing here is tuned
on backtest results (TP-06, ENG-34); there is no acceptance threshold (BT-008, GEN-05).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gold_forecast.config import load_strategy_config

ALGORITHM_ID = "backtest/v1.1"  # BT-001...BT-008 (DEC-BT-001)
LOCKED_FILL_PRICE = "worst_entry"  # BT-001
LOCKED_SAME_BAR_SL_TP = "sl_first"  # BT-002
LOCKED_ENTRY_BAR_TP = "not_counted"  # BT-002
LOCKED_GAP_EXIT = "bar_open_beyond_sl_tp_at_level"  # BT-003
LOCKED_OVERLAP = "every_signal"  # BT-004
LOCKED_OPEN_TRADES = "excluded"  # BT-005
LOCKED_IS_FRACTION = 0.7  # BT-006
LOCKED_SEGMENT_BY = "entry_bar"  # BT-006
LOCKED_PNL_UNITS = ("r", "usdt", "price")  # BT-007
LOCKED_ACCEPTANCE = "none"  # BT-008


class BacktestConfigError(ValueError):
    """Invalid or non-LOCKED backtest configuration."""


def _locked(value: Any, expected: Any, name: str, rule: str) -> None:
    if value != expected:
        raise BacktestConfigError(
            f"backtest.{name} = {value!r} differs from the LOCKED value {expected!r} ({rule}); "
            "LOCKED rules are changed only through STRATEGY_RULES §9"
        )


@dataclass(frozen=True)
class BacktestSettings:
    """Validated backtest parameters (all LOCKED, DEC-BT-001)."""

    algorithm_id: str = ALGORITHM_ID
    fill_price: str = LOCKED_FILL_PRICE
    same_bar_sl_tp: str = LOCKED_SAME_BAR_SL_TP
    entry_bar_tp: str = LOCKED_ENTRY_BAR_TP
    gap_exit: str = LOCKED_GAP_EXIT
    overlap: str = LOCKED_OVERLAP
    open_trades: str = LOCKED_OPEN_TRADES
    in_sample_fraction: float = LOCKED_IS_FRACTION
    segment_by: str = LOCKED_SEGMENT_BY
    pnl_units: tuple[str, ...] = LOCKED_PNL_UNITS
    acceptance: str = LOCKED_ACCEPTANCE

    def __post_init__(self) -> None:
        _locked(self.algorithm_id, ALGORITHM_ID, "algorithm", "BT-001...BT-008")
        _locked(self.fill_price, LOCKED_FILL_PRICE, "fill_price", "BT-001")
        _locked(self.same_bar_sl_tp, LOCKED_SAME_BAR_SL_TP, "same_bar_sl_tp", "BT-002")
        _locked(self.entry_bar_tp, LOCKED_ENTRY_BAR_TP, "entry_bar_tp", "BT-002")
        _locked(self.gap_exit, LOCKED_GAP_EXIT, "gap_exit", "BT-003")
        _locked(self.overlap, LOCKED_OVERLAP, "overlap", "BT-004")
        _locked(self.open_trades, LOCKED_OPEN_TRADES, "open_trades", "BT-005")
        _locked(self.in_sample_fraction, LOCKED_IS_FRACTION, "in_sample_fraction", "BT-006")
        _locked(self.segment_by, LOCKED_SEGMENT_BY, "segment_by", "BT-006")
        _locked(tuple(self.pnl_units), LOCKED_PNL_UNITS, "pnl_units", "BT-007")
        _locked(self.acceptance, LOCKED_ACCEPTANCE, "acceptance", "BT-008")

    def identity(self) -> dict[str, Any]:
        """Parameters that define a backtest result (hashed into ``params_hash``)."""
        return {
            "algorithm_id": self.algorithm_id,
            "fill_price": self.fill_price,
            "same_bar_sl_tp": self.same_bar_sl_tp,
            "entry_bar_tp": self.entry_bar_tp,
            "gap_exit": self.gap_exit,
            "overlap": self.overlap,
            "open_trades": self.open_trades,
            "in_sample_fraction": self.in_sample_fraction,
            "segment_by": self.segment_by,
            "pnl_units": list(self.pnl_units),
            "acceptance": self.acceptance,
        }

    @property
    def params_hash(self) -> str:
        """Stable hash of ``identity``."""
        payload = json.dumps(self.identity(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> BacktestSettings:
        """Build from the strategy config (the whole file or its ``backtest`` section)."""
        section = config.get("backtest", config)
        if not isinstance(section, dict) or not section:
            raise BacktestConfigError("Missing 'backtest' section in the strategy configuration")
        _locked(section.get("algorithm"), "backtest_v1_1", "algorithm", "BT-001...BT-008")
        required = (
            "fill_price",
            "same_bar_sl_tp",
            "entry_bar_tp",
            "gap_exit",
            "overlap",
            "open_trades",
            "in_sample_fraction",
            "segment_by",
            "pnl_units",
            "acceptance",
        )
        missing = [key for key in required if key not in section]
        if missing:
            raise BacktestConfigError(f"backtest section is missing {missing} (ENG-15)")
        units = section["pnl_units"]
        if not isinstance(units, list):
            raise BacktestConfigError("backtest.pnl_units must be a list")
        fraction = section["in_sample_fraction"]
        if isinstance(fraction, bool) or not isinstance(fraction, int | float):
            raise BacktestConfigError("backtest.in_sample_fraction must be a number")
        values = {key: section[key] for key in required}
        values["pnl_units"] = tuple(units)
        values["in_sample_fraction"] = float(fraction)
        return cls(**values)


def load_backtest_settings(path: str | Path | None = None) -> BacktestSettings:
    """Load and validate the ``backtest`` section of ``configs/strategy.yaml`` (or ``path``)."""
    return BacktestSettings.from_config(load_strategy_config(path))
