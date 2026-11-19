"""ENTRY-005 "theoretical SL/TP is reached before entry" (RISK-017, owner decision DEC-RISK-001).

Checked by the Risk Engine when a touch is assessed, with the SL / TP of that plan: if any
**closed** H1 bar after the setup creation bar and up to the latest closed bar before the
touch reached the SL or the TP on the exit quote side, the setup is rejected. The Entry
Engine (Context 06) is not modified; the observable effect equals a cancellation (no
Telegram message for cancellations in V1.1, ENTRY-005).

Quote sides (DOW-18, RISK-010): bars are on the Bid basis.

- BUY exits at Bid: SL reached when ``low <= SL``, TP reached when ``high >= TP``.
- SELL exits at Ask = Bid + bar spread: SL reached when ``high + spread >= SL``, TP reached
  when ``low + spread <= TP``.

"Reached" includes equality (tick precision). The forming bar and, for a bar-model touch, the
touch bar itself are **not** examined: only closed bars before the touch window are known
without future information, and the intrabar order of the touch bar is unknown (ENTRY-007;
simulated fills are a Context 10 matter).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from gold_forecast.strategy.risk.models import PreEntryHit
from gold_forecast.strategy.risk.pricing import at_most
from gold_forecast.strategy.trendline.filters import Side


@dataclass(frozen=True)
class PreEntryReach:
    """First closed bar that reached the SL or the TP before the entry."""

    hit: PreEntryHit
    bar_index: int
    bar_time: pd.Timestamp


def reached_before_entry(
    side: Side,
    sl: float,
    tp: float,
    open_times: pd.DatetimeIndex,
    highs: np.ndarray,
    lows: np.ndarray,
    spreads: np.ndarray,
    first_bar: int,
    last_bar: int,
    tick_size: float,
) -> PreEntryReach | None:
    """First bar in ``[first_bar, last_bar]`` reaching SL or TP. Implements ENTRY-005, RISK-017.

    ``highs`` / ``lows`` are Bid prices of the anchored H1 bars; ``spreads`` the bar spreads in
    price units (``spread * point``). When one bar reaches both levels, ``SL`` is reported
    (the conservative reading: the order inside a bar is unknown). ``None`` when no bar did.
    """
    for i in range(max(first_bar, 0), last_bar + 1):
        high, low, spread = float(highs[i]), float(lows[i]), float(spreads[i])
        if side is Side.BUY:
            sl_hit = at_most(low, sl, tick_size)
            tp_hit = at_most(tp, high, tick_size)
        else:
            sl_hit = at_most(sl, high + spread, tick_size)
            tp_hit = at_most(low + spread, tp, tick_size)
        if sl_hit or tp_hit:
            hit = PreEntryHit.SL if sl_hit else PreEntryHit.TP
            return PreEntryReach(hit, i, pd.Timestamp(open_times[i]))
    return None
