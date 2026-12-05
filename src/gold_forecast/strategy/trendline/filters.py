"""Trendline filter data for the Entry layer (TREND-005) and the H1 / H4 context (ENTRY-006 data).

- ``trend_filter``: evaluates TREND-005 at one H1 state - BUY needs Dow UP and the latest
  **completed** H1 close strictly above the active BULL line; SELL needs Dow DOWN and the
  close strictly below the active BEAR line; no active line -> no signal. Price does **not**
  have to touch the line (TREND-005, ENT-02, ENT-03): correction-zone and HL/LH-retest entries
  of Context 06 may sit far from it. It is a **setup filter, not an entry source**
  (TREND-007).
- ``timeframe_context``: the H1 trendline state plus the H4 Dow state at the same instant,
  built only from H4 bars **closed** at that instant (``DowRunResult.structure_at``). When the
  H4 data does not reach the H1 instant (late / missing H4 data) the H4 side is reported
  unavailable - never guessed (fail closed). The H1/H4 alignment is reported, not enforced:
  enforcing ENTRY-006 is the Entry layer's job (Context 06).

Nothing here emits a signal, an alert or an order (ARCH-001...008), and nothing changes the
Dow state (DOW-22).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from gold_forecast.market_data.models import EXECUTION_TIMEFRAMES, Timeframe, require_utc
from gold_forecast.strategy.dow.engine import DowRunResult
from gold_forecast.strategy.dow.models import DowStatus, TrendState
from gold_forecast.strategy.trendline.engine import TrendlineRunResult
from gold_forecast.strategy.trendline.geometry import LinePosition, position
from gold_forecast.strategy.trendline.models import (
    Trendline,
    TrendlineDirection,
    TrendlineState,
    TrendlineStatusCode,
)

FILTER_TIMEFRAME = Timeframe.H1  # TREND-005 / ENTRY-006: H1 is the execution-analysis timeframe
# DEC-M15-001: TREND-005 is evaluated on the execution timeframe, H1 or M15 (independent runs)
FILTER_TIMEFRAMES = tuple(EXECUTION_TIMEFRAMES)


class Side(StrEnum):
    """Signal side (DATA_CONTRACTS §0). BUY uses the BULL line, SELL the BEAR line."""

    BUY = "BUY"
    SELL = "SELL"

    @property
    def direction(self) -> TrendlineDirection:
        """Trendline direction serving this side (TREND-005)."""
        return TrendlineDirection.BULL if self is Side.BUY else TrendlineDirection.BEAR

    @property
    def trend(self) -> TrendState:
        """Dow state this side needs (TREND-005, ENTRY-006)."""
        return TrendState.UP if self is Side.BUY else TrendState.DOWN


@dataclass(frozen=True)
class TrendFilterResult:
    """TREND-005 evaluation at ``as_of`` (the close time of the latest completed H1 bar).

    ``passed`` is True only when ``reasons`` is empty. ``position`` gives the line value at
    the evaluated bar, the side and the distance of the close (data for Context 06).
    """

    side: Side
    as_of: pd.Timestamp
    bar_index: int
    passed: bool
    reasons: tuple[str, ...]
    dow_trend: TrendState
    line: Trendline | None
    position: LinePosition | None


def trend_filter(state: TrendlineState, side: Side, tick_size: float) -> TrendFilterResult:
    """Evaluate the mandatory trendline filter. Implements TREND-005 (with TREND-004, TREND-010).

    ``state`` must be an H1 state (``TrendlineRunResult.state_at(T)``). Reasons are internal
    codes (never sent to Telegram, TG-03).
    """
    if state.timeframe not in FILTER_TIMEFRAMES:
        raise ValueError(
            f"TREND-005 is evaluated on execution-timeframe states (H1 / M15), "
            f"got {state.timeframe.value}"
        )
    reasons: list[str] = []
    if state.status is not TrendlineStatusCode.READY:
        reasons.append(f"data_not_ready_{state.status.value}")
    if state.dow_trend is not side.trend:
        reasons.append(f"dow_not_{side.trend.value}_is_{state.dow_trend.value}")
    line = state.active(side.direction)
    pos = None
    if line is None:
        reasons.append(f"no_active_{side.direction.value}_line")
    elif state.last_close is None:
        reasons.append("no_completed_bar")
    else:
        pos = position(line, state.bar_index, state.last_close, tick_size)
        if not pos.on_correct_side:
            where = "above" if side is Side.BUY else "below"
            reasons.append(f"close_not_strictly_{where}_line")
    return TrendFilterResult(
        side=side,
        as_of=state.as_of,
        bar_index=state.bar_index,
        passed=not reasons,
        reasons=tuple(reasons),
        dow_trend=state.dow_trend,
        line=line,
        position=pos,
    )


class Alignment(StrEnum):
    """H1 / H4 Dow alignment for one side, reported for the Entry layer (ENTRY-006)."""

    ALIGNED = "ALIGNED"  # H1 and H4 both in the side's trend, H4 data READY
    MISALIGNED = "MISALIGNED"  # H4 available but not in the side's trend (or H1 not)
    UNAVAILABLE = "UNAVAILABLE"  # H4 state unknown at this instant (fail closed)


@dataclass(frozen=True)
class TimeframeContext:
    """H1 trendline state and H4 Dow state at the same instant ``as_of``.

    ``h4_trend`` / ``h4_status`` / ``h4_as_of`` come from H4 bars closed at or before
    ``as_of`` only; they are None when the H4 side is unavailable (``h4_reasons`` say why).
    """

    as_of: pd.Timestamp
    h1: TrendlineState
    h4_trend: TrendState | None
    h4_status: DowStatus | None
    h4_as_of: pd.Timestamp | None
    h4_reasons: tuple[str, ...]

    def alignment(self, side: Side) -> Alignment:
        """Alignment of H1 and H4 Dow with ``side`` (ENTRY-006 data, not a decision)."""
        if self.h4_trend is None or self.h4_status is not DowStatus.READY:
            return Alignment.UNAVAILABLE
        if self.h4_trend is side.trend and self.h1.dow_trend is side.trend:
            return Alignment.ALIGNED
        return Alignment.MISALIGNED


def timeframe_context(
    h1: TrendlineRunResult, h4_dow: DowRunResult, as_of: pd.Timestamp
) -> TimeframeContext:
    """Build the H1 / H4 view at ``as_of`` without look-ahead (ENTRY-006, ENTRY-008).

    The H1 side is ``h1.state_at(as_of)``; the H4 side is ``h4_dow.structure_at(as_of)``,
    which uses only H4 bars closed at ``as_of``. H4 never comes from H1 bars here (H4 is the
    broker's own series - Market Data contract). DEC-M15-001: for an M15 run ``h4_dow`` is the
    M15 Dow run itself (no higher-timeframe filter), so the alignment adds no condition.
    """
    expected = EXECUTION_TIMEFRAMES.get(h1.timeframe)
    if expected is None or h4_dow.timeframe is not expected:
        raise ValueError(
            "timeframe_context needs an H1 trendline run and an H4 Dow run "
            "(or an M15 trendline run and the same M15 Dow run, DEC-M15-001)"
        )
    if h1.symbol != h4_dow.symbol:
        raise ValueError(f"symbol mismatch: H1 {h1.symbol} vs H4 {h4_dow.symbol}")
    t = require_utc(as_of, "as_of")
    h1_state = h1.state_at(t)
    if h4_dow.is_blocked:
        return TimeframeContext(t, h1_state, None, None, None, ("h4_dow_blocked",))
    if t > h4_dow.observed_until:
        return TimeframeContext(
            t, h1_state, None, None, None, ("h4_data_not_observed_until_as_of",)
        )
    structure = h4_dow.structure_at(t)
    if structure.bars_processed == 0:
        return TimeframeContext(t, h1_state, None, None, None, ("h4_no_closed_bar",))
    reasons = () if structure.status is DowStatus.READY else (f"h4_{structure.status.value}",)
    return TimeframeContext(
        as_of=t,
        h1=h1_state,
        h4_trend=structure.trend_state,
        h4_status=structure.status,
        h4_as_of=structure.as_of,
        h4_reasons=reasons,
    )
