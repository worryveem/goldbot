"""Data model of the Trendline Strategy V2 (DEC-STRAT-002).

Every record is immutable. Times are tz-aware UTC; ``bar_index`` counts the real closed bars
from the analysis anchor (TREND-003: no fabricated bars). A swing, a line and an approach
exist only from the close of the bar that confirmed / created / armed it (no look-ahead).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import pandas as pd

from gold_forecast.strategy.dow.models import StructureLabel, TrendState
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.trendline.filters import Side


def _iso(t: pd.Timestamp | None) -> str | None:
    return None if t is None else t.isoformat()


def short_hash(*parts: object) -> str:
    """Stable 12-hex identity of ``parts``."""
    text = "|".join(str(p) for p in parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


class DowTrend(StrEnum):
    """Dow state of TL2-005 (only UP / DOWN / NEUTRAL)."""

    UP = "UP"
    DOWN = "DOWN"
    NEUTRAL = "NEUTRAL"

    @property
    def trend_state(self) -> TrendState:
        """The shared ``TrendState`` (Signal / Telegram labels): NEUTRAL -> UNDETERMINED."""
        if self is DowTrend.UP:
            return TrendState.UP
        if self is DowTrend.DOWN:
            return TrendState.DOWN
        return TrendState.UNDETERMINED


class LineDirection(StrEnum):
    """Direction of a trendline (TL2-009)."""

    BULLISH = "BULLISH"
    BEARISH = "BEARISH"

    @property
    def side(self) -> Side:
        return Side.BUY if self is LineDirection.BULLISH else Side.SELL

    @property
    def trend(self) -> DowTrend:
        """Dow state that allows trading this line (TL2-016)."""
        return DowTrend.UP if self is LineDirection.BULLISH else DowTrend.DOWN


class LineStatus(StrEnum):
    """Lifecycle of a trendline (TL2-012...TL2-015)."""

    ACTIVE = "ACTIVE"
    WEAKENED = "WEAKENED"
    INVALIDATED = "INVALIDATED"
    SUPERSEDED = "SUPERSEDED"

    @property
    def terminal(self) -> bool:
        """INVALIDATED / SUPERSEDED never change again (never re-activated)."""
        return self in (LineStatus.INVALIDATED, LineStatus.SUPERSEDED)


@dataclass(frozen=True)
class BodySwing:
    """A confirmed 3-bar body swing (TL2-001...TL2-003).

    ``body_price`` = Body High (``max(open, close)``) of a HIGH / Body Low of a LOW: used by
    the swing, the Dow and the trendline. ``wick_price`` = High / Low of the same bar: used
    only by the unchanged Risk Engine (owner: "SL đặt ngay dưới râu"). ``confirmed_at`` =
    close of the bar after the pivot (the right neighbour).
    """

    swing_id: str
    kind: PivotKind
    bar_index: int
    pivot_time: pd.Timestamp
    body_price: float
    wick_price: float
    confirmed_index: int
    confirmed_at: pd.Timestamp

    def to_dict(self) -> dict[str, Any]:
        return {
            "swing_id": self.swing_id,
            "kind": self.kind.value,
            "bar_index": self.bar_index,
            "pivot_time": _iso(self.pivot_time),
            "body_price": self.body_price,
            "wick_price": self.wick_price,
            "confirmed_index": self.confirmed_index,
            "confirmed_at": _iso(self.confirmed_at),
        }


@dataclass(frozen=True)
class SequenceSwing:
    """A swing of the alternating sequence with its Dow label (TL2-004, TL2-005)."""

    swing: BodySwing
    label: StructureLabel
    compared_to: str | None
    sequence: int

    @property
    def kind(self) -> PivotKind:
        return self.swing.kind


@dataclass(frozen=True)
class ProtectedLevel:
    """Protected HL (Dow UP) / Protected LH (Dow DOWN).

    Official structural protection level: used for Dow invalidation (0.1 % close break).
    Updated ONLY when a Candidate HL / LH is confirmed by a closed bar breaking the old
    HH / LL.
    """

    swing: BodySwing
    role: str  # PROTECTED_HL / PROTECTED_LH
    led_to_swing_id: str
    designated_at: pd.Timestamp
    designated_index: int

    @property
    def protected_id(self) -> str:
        return f"prot_{short_hash(self.role, self.swing.swing_id, self.led_to_swing_id)}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "protected_id": self.protected_id,
            "role": self.role,
            "swing": self.swing.to_dict(),
            "led_to_swing_id": self.led_to_swing_id,
            "designated_at": _iso(self.designated_at),
        }


@dataclass(frozen=True)
class CandidateLevel:
    """Candidate HL (Dow UP) / Candidate LH (Dow DOWN) awaiting breakout confirmation.

    Never used for Dow invalidation; never automatically treated as a Protected Swing.
    At most one Candidate exists per HH / LL cycle.
    """

    swing: BodySwing
    role: str  # CANDIDATE_HL / CANDIDATE_LH
    against_swing_id: str
    formed_at: pd.Timestamp
    formed_index: int

    @property
    def candidate_id(self) -> str:
        return f"cand_{short_hash(self.role, self.swing.swing_id, self.against_swing_id)}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "role": self.role,
            "swing": self.swing.to_dict(),
            "against_swing_id": self.against_swing_id,
            "formed_at": _iso(self.formed_at),
            "formed_index": self.formed_index,
        }


@dataclass(frozen=True)
class StatusChange:
    """One lifecycle step of a line, known at the close of ``bar_index``."""

    status: LineStatus
    at: pd.Timestamp
    bar_index: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "at": _iso(self.at),
            "bar_index": self.bar_index,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class Trendline:
    """A trendline A-C, born at the close of the break bar D (TL2-009...TL2-011).

    Geometry is fixed at birth (TL2-018: never moved): the line through
    ``(a.bar_index, a.body_price)`` and ``(c.bar_index, c.body_price)`` on the real bar-index
    axis. ``history`` holds every status with the time it became known.
    """

    line_id: str
    direction: LineDirection
    a: BodySwing
    b: BodySwing
    c: BodySwing
    d_bar_index: int
    d_time: pd.Timestamp
    created_at: pd.Timestamp
    history: tuple[StatusChange, ...] = field(default=())

    @property
    def endpoint(self) -> BodySwing:
        """The second anchor ``c`` of the trendline (SL wick reference)."""
        return self.c

    @property
    def slope(self) -> float:
        return (self.c.body_price - self.a.body_price) / (self.c.bar_index - self.a.bar_index)

    def value_at(self, x: float) -> float:
        """Line price at bar position ``x`` (``x = i`` for bar ``i``; fractional = realtime)."""
        return self.a.body_price + self.slope * (x - self.a.bar_index)

    def status_at(self, bar_index: int) -> LineStatus | None:
        """Status known at the close of ``bar_index`` (None before birth)."""
        status = None
        for change in self.history:
            if change.bar_index > bar_index:
                break
            status = change.status
        return status

    @property
    def status(self) -> LineStatus:
        return self.history[-1].status

    def equation(self) -> dict[str, float]:
        return {
            "x_a": float(self.a.bar_index),
            "y_a": self.a.body_price,
            "x_c": float(self.c.bar_index),
            "y_c": self.c.body_price,
            "slope_per_bar": self.slope,
        }

    def to_dict(self) -> dict[str, Any]:
        invalid = next((h for h in self.history if h.status.terminal), None)
        return {
            "line_id": self.line_id,
            "direction": self.direction.value,
            "a": self.a.to_dict(),
            "b": self.b.to_dict(),
            "c": self.c.to_dict(),
            "d_bar_index": self.d_bar_index,
            "d_time": _iso(self.d_time),
            "created_at": _iso(self.created_at),
            "equation": self.equation(),
            "status": self.status.value,
            "invalidated_at": None if invalid is None else _iso(invalid.at),
            "invalidation_reason": None if invalid is None else invalid.reason,
            "history": [h.to_dict() for h in self.history],
        }


@dataclass(frozen=True)
class Approach:
    """One approach of an ACTIVE line = one possible signal (TL2-019, owner reset rule).

    Armed at the close of ``armed_index`` (a closed bar whose body lies wholly outside the band
    on the trading side). ``half_width`` and ``atr14`` are frozen there (TREND-011, RISK-013);
    it is the "setup" of the Risk Engine (creation = arming). ``consumed_at`` = the first
    touch (any Signal outcome consumes it - SIGNAL-002).
    """

    approach_id: str
    line_id: str
    number: int
    side: Side
    armed_index: int
    armed_at: pd.Timestamp
    atr14: float
    half_width: float
    spread_at_arm: float
    tick_size: float
    consumed_at: pd.Timestamp | None = None

    # Risk Engine reference-member interface (RISK-013 / RISK-017 / RISK-018 read these)
    @property
    def candidate_id(self) -> str:
        return self.approach_id

    @property
    def created_at(self) -> pd.Timestamp:
        return self.armed_at

    @property
    def created_bar_index(self) -> int:
        return self.armed_index

    @property
    def protected_id(self) -> str | None:
        return None

    def live_at(self, as_of: pd.Timestamp) -> bool:
        """Armed and not yet consumed at ``as_of``."""
        return self.armed_at <= as_of and (self.consumed_at is None or self.consumed_at > as_of)

    def to_dict(self) -> dict[str, Any]:
        return {
            "approach_id": self.approach_id,
            "line_id": self.line_id,
            "number": self.number,
            "side": self.side.value,
            "armed_index": self.armed_index,
            "armed_at": _iso(self.armed_at),
            "atr14": self.atr14,
            "half_width": self.half_width,
            "consumed_at": _iso(self.consumed_at),
        }


@dataclass(frozen=True)
class BarState:
    """Strategy state known at the close of bar ``index`` (closed bars only - TL2-017)."""

    index: int
    as_of: pd.Timestamp
    trend: DowTrend
    trend_since: pd.Timestamp | None
    protected: ProtectedLevel | None
    last_invalidation_index: int | None
    sequence: tuple[SequenceSwing, ...]
    live_lines: tuple[tuple[str, LineStatus], ...]
    approaches: tuple[Approach, ...]
    candidate: CandidateLevel | None = None
    extreme: BodySwing | None = None
    seeking_extreme: bool = False
