"""Pure price arithmetic of the Risk Engine (RISK-001, RISK-003, RISK-007, RISK-010, RISK-014,
RISK-016).

Quote sides (DOW-18, RISK-010, D-017): candles, pivots and the BUY exit (SL / TP) are on the
**Bid** basis; a BUY enters at **Ask** (``entry_high`` of the executable band already
includes the contemporaneous spread, ENTRY-003). A SELL enters at **Bid** and exits at
**Ask**: its SL / TP prices are Ask levels. The SL buffer ``max(0.25*ATR14, spread,
2*tick)`` keeps the SELL stop beyond the pivot on the Ask side. The spread is therefore
counted exactly once: in the entry price of a BUY and in the exit price of a SELL; it is
never added a second time to the costs.

Costs per side (RISK-003, RISK-007, RISK-014): ``slippage`` (price units, default 1 tick per
side, configurable) and the fee ``rate * price`` of that side. With the effective entry
``E_eff`` (BUY ``E + s + r_in*E``; SELL ``E - s - r_in*E``) and the exit value of a price
``X`` (BUY ``X*(1 - r_out) - s``; SELL buy-back cost ``X*(1 + r_out) + s``):

    BUY : risk = E_eff - exit(SL)      reward(TP) = exit(TP) - E_eff
    SELL: risk = exit(SL) - E_eff      reward(TP) = E_eff - exit(TP)

``net R:R = reward / risk``. The price of net ``k R`` solves ``reward(TP) = k * risk``:
BUY ``(E_eff + s + k*risk) / (1 - r_out)``, SELL ``(E_eff - s - k*risk) / (1 + r_out)``.
Gross R:R uses the plain price distances ``|TP - E| / |E - SL|`` without costs.

Comparisons are made at normalized tick precision (``normalized_difference``, the wording of
DOW-17): numerical hygiene only, no strategy tolerance is added.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from gold_forecast.strategy.swing.equality import TICK_GRID_REL_TOL, normalized_difference
from gold_forecast.strategy.trendline.filters import Side


class RoundDirection(StrEnum):
    """Direction of a conservative rounding onto the tick grid (RISK-010, RISK-016)."""

    UP = "UP"
    DOWN = "DOWN"


class PricePurpose(StrEnum):
    """What a rounded price is used for - decides the direction (RISK-016, DEC-RISK-001)."""

    STOP = "STOP"  # away from entry: wider stop
    TARGET_MIN_R = "TARGET_MIN_R"  # TP_2R away from entry: keeps net R:R >= 2.0
    TARGET_CAP = "TARGET_CAP"  # TP_ext / TP_4R toward entry: never beyond obstacle / 4R


def _finite(name: str, value: float) -> float:
    if value is None or not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return float(value)


def _decimals(tick_size: float) -> int:
    return max(0, -math.floor(math.log10(tick_size))) + 3


def round_to_tick(price: float, tick_size: float, direction: RoundDirection) -> float:
    """``price`` on the ``trade_tick_size`` grid, rounded ``direction``. Implements RISK-010.

    A price already on the grid up to float noise (``TICK_GRID_REL_TOL`` of a tick) stays
    where it is; otherwise it moves to the next grid price up / down. ``point`` is never
    used in place of the tick size (RISK-010).
    """
    p = _finite("price", price)
    tick = _finite("tick_size", tick_size)
    if tick <= 0:
        raise ValueError(f"tick_size must be > 0, got {tick!r}")
    ticks = p / tick
    nearest = round(ticks)
    if abs(ticks - nearest) <= TICK_GRID_REL_TOL:
        n = nearest
    elif direction is RoundDirection.UP:
        n = math.ceil(ticks)
    else:
        n = math.floor(ticks)
    return round(n * tick, _decimals(tick))


def rounding_direction(side: Side, purpose: PricePurpose) -> RoundDirection:
    """Conservative rounding direction. Implements RISK-016 (DEC-RISK-001).

    SL away from entry (BUY down, SELL up); TP_2R away from entry (BUY up, SELL down) so
    the net R:R stays >= 2.0; TP_ext and the TP_4R cap toward entry (BUY down, SELL up) so a
    target never passes the obstacle offset or 4R.
    """
    up_for_buy = purpose is PricePurpose.TARGET_MIN_R  # STOP and TARGET_CAP go down for BUY
    if side is Side.BUY:
        return RoundDirection.UP if up_for_buy else RoundDirection.DOWN
    return RoundDirection.DOWN if up_for_buy else RoundDirection.UP


def round_for(side: Side, purpose: PricePurpose, price: float, tick_size: float) -> float:
    """``round_to_tick`` with the RISK-016 direction of ``purpose``."""
    return round_to_tick(price, tick_size, rounding_direction(side, purpose))


def sl_buffer(
    atr14: float,
    spread: float,
    tick_size: float,
    *,
    atr_mult: float,
    spread_mult: float,
    tick_mult: float,
) -> float:
    """``max(atr_mult*ATR14, spread_mult*spread, tick_mult*tick)``. Implements RISK-001.

    ATR14 = the frozen SWING-016 H1 value of the setup (RISK-013); spread = the live spread
    at the touch (RISK-013, RISK-007); multipliers from the LOCKED config (0.25 / 1 / 2).
    """
    atr = _finite("atr14", atr14)
    spr = _finite("spread", spread)
    tick = _finite("tick_size", tick_size)
    if atr <= 0:
        raise ValueError(f"ATR14 must be > 0 (SWING-020), got {atr!r}")
    if spr < 0:
        raise ValueError(f"spread must be >= 0, got {spr!r}")
    if tick <= 0:
        raise ValueError(f"tick_size must be > 0, got {tick!r}")
    return max(atr_mult * atr, spread_mult * spr, tick_mult * tick)


def strictly_below(a: float, b: float, tick_size: float) -> bool:
    """``a < b`` at normalized tick precision (equality is not below)."""
    return normalized_difference(a, b, tick_size) < 0.0


def at_most(a: float, b: float, tick_size: float) -> bool:
    """``a <= b`` at normalized tick precision."""
    return normalized_difference(a, b, tick_size) <= 0.0


def worst_entry(side: Side, entry_low: float, entry_high: float) -> float:
    """Worst-case executable entry: BUY ``entry_high`` (Ask), SELL ``entry_low`` (Bid).

    Implements RISK-003 / TP-04 (never the zone midpoint).
    """
    low, high = _finite("entry_low", entry_low), _finite("entry_high", entry_high)
    if low > high:
        raise ValueError("entry_low must be <= entry_high (ENTRY-008)")
    return high if side is Side.BUY else low


@dataclass(frozen=True)
class CostModel:
    """Entry / exit cost model of one setup. Implements RISK-003, RISK-007, RISK-010, RISK-014.

    ``slippage`` is in price units per side (``slippage_ticks * trade_tick_size``);
    ``entry_rate`` / ``exit_rate`` are the fee fractions of the price per side, ``None`` when
    the fee data is absent (``complete`` False). Arithmetic with absent fees uses no fee
    (``without_fees``) and its results must be reported as *excluding fees*, never as a
    validated net R:R (RISK-007).
    """

    side: Side
    slippage: float
    entry_rate: float | None
    exit_rate: float | None

    def __post_init__(self) -> None:
        if not (math.isfinite(self.slippage) and self.slippage >= 0):
            raise ValueError(f"slippage must be >= 0, got {self.slippage!r}")
        if (self.entry_rate is None) != (self.exit_rate is None):
            raise ValueError("entry_rate and exit_rate are both set or both None")
        for name in ("entry_rate", "exit_rate"):
            value = getattr(self, name)
            if value is not None and not (math.isfinite(value) and 0 <= value < 1):
                raise ValueError(f"{name} must be in [0, 1), got {value!r}")

    @property
    def complete(self) -> bool:
        """True when the fee data is present (RISK-007)."""
        return self.entry_rate is not None

    def without_fees(self) -> CostModel:
        """Same slippage, no fee (for figures reported *excluding fees*)."""
        return CostModel(self.side, self.slippage, 0.0, 0.0)

    @property
    def _rates(self) -> tuple[float, float]:
        return (self.entry_rate or 0.0, self.exit_rate or 0.0)

    def effective_entry(self, entry: float) -> float:
        """Entry price after slippage and entry fee (BUY paid, SELL received)."""
        r_in, _ = self._rates
        if self.side is Side.BUY:
            return entry + self.slippage + r_in * entry
        return entry - self.slippage - r_in * entry

    def exit_value(self, price: float) -> float:
        """BUY: proceeds of selling at ``price``; SELL: cost of buying back at ``price``."""
        _, r_out = self._rates
        if self.side is Side.BUY:
            return price * (1.0 - r_out) - self.slippage
        return price * (1.0 + r_out) + self.slippage

    def risk(self, entry: float, stop: float) -> float:
        """Net risk per unit from the worst-case entry to the stop (RISK-003)."""
        if self.side is Side.BUY:
            return self.effective_entry(entry) - self.exit_value(stop)
        return self.exit_value(stop) - self.effective_entry(entry)

    def reward(self, entry: float, target: float) -> float:
        """Net reward per unit from the worst-case entry to ``target``."""
        if self.side is Side.BUY:
            return self.exit_value(target) - self.effective_entry(entry)
        return self.effective_entry(entry) - self.exit_value(target)

    def target_for_r(self, entry: float, stop: float, k: float) -> float:
        """Exact (unrounded) target price of net ``k`` R. Implements RISK-006 (``TP_2R``, 4R)."""
        risk = self.risk(entry, stop)
        if risk <= 0:
            raise ValueError("risk must be > 0 to place a target")
        _, r_out = self._rates
        e_eff = self.effective_entry(entry)
        if self.side is Side.BUY:
            return (e_eff + self.slippage + k * risk) / (1.0 - r_out)
        return (e_eff - self.slippage - k * risk) / (1.0 + r_out)


def meets_ratio(reward: float, risk: float, k: float, tick_size: float) -> bool:
    """``reward >= k * risk`` at normalized tick precision (RISK-004, RISK-012).

    Exactly ``k`` R passes (``at least 2.0``); float noise below one tick-grid step does not
    turn an exact 2R target into 1.9999... (numerical hygiene, no tolerance added).
    """
    if risk <= 0:
        return False
    return normalized_difference(reward, k * risk, tick_size) >= 0.0


def gross_rr(side: Side, entry: float, stop: float, target: float) -> float:
    """``|TP - E| / |E - SL|`` without costs (reported next to the net R:R)."""
    risk = entry - stop if side is Side.BUY else stop - entry
    reward = target - entry if side is Side.BUY else entry - target
    if risk <= 0:
        raise ValueError("gross risk must be > 0")
    return reward / risk
