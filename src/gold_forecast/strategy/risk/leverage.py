"""Theoretical Binance Futures leverage (LEV-001...004, DEC-LEV-001) - display only.

``leverage = target_loss_usdt / (margin_usdt * abs(entry - SL) / entry)`` (LEV-002): the
notional ``margin * leverage`` loses ``target_loss`` when the price moves from ``entry`` to
``SL``. Same formula for LONG (BUY) and SHORT (SELL) (LEV-003).

Boundaries (owner decisions, DATA_CONTRACTS §8.1):

- the caller passes ``entry_price`` and ``sl_price``; which price of the entry band to use
  is UNRESOLVED (Q-099) and is **not** chosen here; the prices are the signal's data-source
  prices (Binance USDⓈ-M BTCUSDT perpetual since Q-108), no conversion is made (Q-105);
- the result is not rounded or capped (display rounding / exchange maximum: Q-100);
- no fee, funding or slippage, no liquidation, no margin mode (LEV-004);
- leverage never filters a signal (no rule allows it);
- nothing here connects to an exchange, reads an API key or places an order (LEV-001,
  ARCH-001...008): ``exchange`` / ``contract`` are reference labels from the config.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import pandas as pd

from gold_forecast.market_data.models import require_utc
from gold_forecast.strategy.risk.settings import LEVERAGE_FORMULA_VERSION, LeverageSettings
from gold_forecast.strategy.trendline.filters import Side


@dataclass(frozen=True)
class FuturesLeverage:
    """Theoretical leverage of one signal (DATA_CONTRACTS §8.1). Never an order."""

    exchange: str
    contract: str
    side: Side
    entry_price: float
    sl_price: float
    margin_usdt: float
    target_loss_usdt: float
    distance_ratio: float
    leverage_theoretical: float
    notional_usdt: float
    computed_at: pd.Timestamp
    formula_version: str = LEVERAGE_FORMULA_VERSION
    includes_costs: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "computed_at", require_utc(self.computed_at, "computed_at"))
        if self.includes_costs:
            raise ValueError("LEV-004: the theoretical leverage includes no fee/funding/slippage")

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record."""
        return {
            "exchange": self.exchange,
            "contract": self.contract,
            "side": self.side.value,
            "entry_price": self.entry_price,
            "sl_price": self.sl_price,
            "margin_usdt": self.margin_usdt,
            "target_loss_usdt": self.target_loss_usdt,
            "distance_ratio": self.distance_ratio,
            "leverage_theoretical": self.leverage_theoretical,
            "notional_usdt": self.notional_usdt,
            "computed_at": self.computed_at.isoformat(),
            "formula_version": self.formula_version,
            "includes_costs": self.includes_costs,
        }


def compute_futures_leverage(
    side: Side,
    entry_price: float,
    sl_price: float,
    *,
    settings: LeverageSettings,
    computed_at: pd.Timestamp,
) -> FuturesLeverage:
    """Theoretical leverage. Implements LEV-001, LEV-002, LEV-003, LEV-004.

    ``distance_ratio = |entry - SL| / entry``; ``leverage = target_loss / (margin *
    distance_ratio)``; ``notional = margin * leverage``. Invalid input raises ``ValueError``
    (no invented number): non-finite or non-positive prices, ``entry == SL``, or a stop on the
    wrong side of the entry for ``side`` (BUY needs SL < entry, SELL SL > entry).
    """
    for name, value in (("entry_price", entry_price), ("sl_price", sl_price)):
        if value is None or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be a finite price > 0, got {value!r}")
    if entry_price == sl_price:
        raise ValueError("entry_price == sl_price: leverage is undefined (no invented number)")
    if (side is Side.BUY) != (sl_price < entry_price):
        raise ValueError(f"{side.value} needs the stop on the loss side of the entry")
    distance = abs(entry_price - sl_price) / entry_price
    leverage = settings.target_loss_usdt / (settings.margin_usdt * distance)
    return FuturesLeverage(
        exchange=settings.exchange,
        contract=settings.contract,
        side=side,
        entry_price=float(entry_price),
        sl_price=float(sl_price),
        margin_usdt=settings.margin_usdt,
        target_loss_usdt=settings.target_loss_usdt,
        distance_ratio=distance,
        leverage_theoretical=leverage,
        notional_usdt=settings.margin_usdt * leverage,
        computed_at=computed_at,
    )
