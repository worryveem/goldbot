"""Bar-by-bar exit simulation of one simulated trade (DEC-BT-001, ARCH-007: simulation only).

Prices are the broker's candle prices on the Bid basis (RISK-010): a BUY exits on the Bid
(``low`` / ``high`` / ``open`` of the bar), a SELL exits on the Ask = Bid + bar spread (same
convention as RISK-017). Comparisons are inclusive at normalized tick precision (``at_most``).

- BT-001: the fill is the plan's ``worst_entry`` (BUY ``entry_high`` Ask, SELL ``entry_low``
  Bid); slippage and fees come from the plan's ``CostModel`` (RISK-003, RISK-014).
- BT-002: a bar reaching both SL and TP counts as SL; on the entry bar the SL counts when
  reached and the TP never counts (the order of entry and exit inside it is unknown).
- BT-003: a later bar that **opens** beyond the SL exits at that open (exit quote side); a
  bar opening beyond the TP exits at the TP (no gain from the gap).
- BT-005: a trade with no exit before the data ends stays ``OPEN``.

Nothing here places, modifies or sends an order (ARCH-001...008, ENG-57).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import pandas as pd

from gold_forecast.strategy.risk.pricing import CostModel, at_most
from gold_forecast.strategy.trendline.filters import Side


class TradeStatus(StrEnum):
    """Simulated trade state at the end of the data."""

    CLOSED = "CLOSED"
    OPEN = "OPEN"


class ExitReason(StrEnum):
    """Why a simulated trade was closed (BT-002, BT-003)."""

    SL = "SL"
    TP = "TP"
    SL_GAP = "SL_GAP"  # bar opened beyond the SL: exit at the open
    TP_GAP = "TP_GAP"  # bar opened beyond the TP: exit at the TP


@dataclass(frozen=True)
class TradeSetup:
    """Prices and cost model of one simulated trade (copied from a VALID ``RiskPlan``)."""

    side: Side
    fill_price: float
    sl_price: float
    tp_price: float
    slippage: float
    entry_rate: float
    exit_rate: float
    tick_size: float
    risk_net: float

    def __post_init__(self) -> None:
        for name in ("fill_price", "sl_price", "tp_price", "risk_net", "tick_size"):
            value = getattr(self, name)
            if not (math.isfinite(value) and value > 0):
                raise ValueError(f"{name} must be finite and > 0, got {value!r}")
        if self.side is Side.BUY:
            ordered = self.sl_price < self.fill_price < self.tp_price
        else:
            ordered = self.tp_price < self.fill_price < self.sl_price
        if not ordered:
            raise ValueError("a simulated trade needs SL < fill < TP (BUY) / TP < fill < SL")

    @property
    def cost_model(self) -> CostModel:
        """The plan's cost model (RISK-003, RISK-014)."""
        return CostModel(self.side, self.slippage, self.entry_rate, self.exit_rate)

    def net_per_unit(self, exit_price: float) -> float:
        """Net result per unit after slippage and fees on both sides (BT-001, BT-007)."""
        cost = self.cost_model
        if self.side is Side.BUY:
            return cost.exit_value(exit_price) - cost.effective_entry(self.fill_price)
        return cost.effective_entry(self.fill_price) - cost.exit_value(exit_price)

    def gross_per_unit(self, exit_price: float) -> float:
        """Price difference per unit without costs."""
        if self.side is Side.BUY:
            return exit_price - self.fill_price
        return self.fill_price - exit_price


@dataclass(frozen=True)
class ExitResult:
    """Outcome of ``simulate_exit``; exit fields are ``None`` for an ``OPEN`` trade."""

    status: TradeStatus
    reason: ExitReason | None
    bar_index: int | None
    exit_price: float | None
    intrabar_ambiguous: bool


@dataclass(frozen=True)
class BarArrays:
    """Bid OHLC + bar spread (price units) of the analysed H1 bars, in time order."""

    open_times: pd.DatetimeIndex
    opens: np.ndarray
    highs: np.ndarray
    lows: np.ndarray
    spreads: np.ndarray

    def __len__(self) -> int:
        return len(self.open_times)


def _levels_reached(setup: TradeSetup, high: float, low: float, spread: float) -> tuple[bool, bool]:
    """(SL reached, TP reached) on one bar, exit quote side (RISK-010, RISK-017)."""
    tick = setup.tick_size
    if setup.side is Side.BUY:
        return at_most(low, setup.sl_price, tick), at_most(setup.tp_price, high, tick)
    return (
        at_most(setup.sl_price, high + spread, tick),
        at_most(low + spread, setup.tp_price, tick),
    )


def _gap_open(setup: TradeSetup, open_price: float, spread: float) -> ExitReason | None:
    """Bar opening beyond the SL / TP on the exit quote side (BT-003)."""
    tick = setup.tick_size
    if setup.side is Side.BUY:
        if at_most(open_price, setup.sl_price, tick):
            return ExitReason.SL_GAP
        if at_most(setup.tp_price, open_price, tick):
            return ExitReason.TP_GAP
        return None
    ask = open_price + spread
    if at_most(setup.sl_price, ask, tick):
        return ExitReason.SL_GAP
    if at_most(ask, setup.tp_price, tick):
        return ExitReason.TP_GAP
    return None


def simulate_exit(
    setup: TradeSetup, bars: BarArrays, *, entry_bar: int | None, first_later_bar: int
) -> ExitResult:
    """Walk the bars after the fill and return the first exit. Implements BT-002, BT-003, BT-005.

    ``entry_bar`` = index of the bar containing the touch (``None`` when the touch lies
    outside every bar); ``first_later_bar`` = first bar opening after the touch. Only bars
    from the entry onward are read; nothing before the touch can change the outcome.
    """
    if entry_bar is not None:
        sl_hit, tp_hit = _levels_reached(
            setup,
            float(bars.highs[entry_bar]),
            float(bars.lows[entry_bar]),
            float(bars.spreads[entry_bar]),
        )
        if sl_hit:  # BT-002: SL counts on the entry bar, the order is unknown
            return ExitResult(TradeStatus.CLOSED, ExitReason.SL, entry_bar, setup.sl_price, True)
        entry_ambiguous = tp_hit  # TP reached on the entry bar is never counted (BT-002)
    else:
        entry_ambiguous = False
    for k in range(max(first_later_bar, 0), len(bars)):
        spread = float(bars.spreads[k])
        gap = _gap_open(setup, float(bars.opens[k]), spread)
        if gap is ExitReason.SL_GAP:
            price = float(bars.opens[k]) + (spread if setup.side is Side.SELL else 0.0)
            return ExitResult(TradeStatus.CLOSED, gap, k, price, entry_ambiguous)
        if gap is ExitReason.TP_GAP:
            return ExitResult(TradeStatus.CLOSED, gap, k, setup.tp_price, entry_ambiguous)
        sl_hit, tp_hit = _levels_reached(setup, float(bars.highs[k]), float(bars.lows[k]), spread)
        if sl_hit:  # BT-002: both on one bar -> SL
            return ExitResult(
                TradeStatus.CLOSED, ExitReason.SL, k, setup.sl_price, entry_ambiguous or tp_hit
            )
        if tp_hit:
            return ExitResult(TradeStatus.CLOSED, ExitReason.TP, k, setup.tp_price, entry_ambiguous)
    return ExitResult(TradeStatus.OPEN, None, None, None, entry_ambiguous)
