"""Data objects of the Trendline Engine (DATA_CONTRACTS §5; TL-01...06, TREND-001...011).

Everything here is an immutable value (ENG-11). A change of state is a **new event** or a
**new version** of a line record, never an edit of an object already published (ENG-32).
Every derived object carries the instant it became available (``opened_at``,
``available_at``, ``event_time``) = the close time of the last bar needed to produce it;
a consumer may use it at ``T`` only when that instant is ``<= T`` (ENG-30, DATA_CONTRACTS
§10, TREND-006).

Three kinds of object are kept apart on purpose:

- ``TrendlineCandidate``: anchors confirmed (L1 -> H1 -> L2 / H1 -> L1 -> H2), the close
  break of the middle pivot not seen yet. **Never** a line: it has no slope a consumer could
  use (TREND-001, TREND-006).
- ``Trendline``: a line whose anchors and break prerequisite are confirmed. Its ``status``
  says whether it is the active setup filter (``ACTIVE``) or why not.
- "Unavailable" is not an object: no active line (``None``) plus reason codes on the view.

A trendline never changes the Dow state (TL-02, TL-03, TL-05, DOW-22): nothing in this
package produces a ``StructureEvent``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.swing.models import PivotKind


class TrendlineDirection(StrEnum):
    """Direction of a line (DATA_CONTRACTS §5). BULL = rising support, BEAR = falling resistance."""

    BULL = "BULL"
    BEAR = "BEAR"

    @property
    def matching_trend(self) -> TrendState:
        """The Dow state a line of this direction serves (TREND-004, TREND-005)."""
        return TrendState.UP if self is TrendlineDirection.BULL else TrendState.DOWN

    @property
    def anchor_kind(self) -> PivotKind:
        """Kind of the two anchors: LOW for BULL (L1, L2), HIGH for BEAR (H1, H2)."""
        return PivotKind.LOW if self is TrendlineDirection.BULL else PivotKind.HIGH

    @classmethod
    def for_anchor_kind(cls, kind: PivotKind) -> TrendlineDirection:
        """BULL for a LOW anchor_2, BEAR for a HIGH anchor_2."""
        return cls.BULL if kind is PivotKind.LOW else cls.BEAR


class TrendlineStatus(StrEnum):
    """Status of a line record (DATA_CONTRACTS §5).

    ``ACTIVE``: the one usable line of its (symbol, timeframe, direction) (TREND-004).
    ``BROKEN``: a closed bar closed strictly beyond the line (TREND-002, TREND-010).
    ``INACTIVE_DOW``: Dow left the matching direction while the line was active, or the line
    was born while Dow was not in the matching direction (TREND-004, TREND-009). Never
    re-activated: only a new line can become active.
    ``SUPERSEDED``: a newer line of the same direction became active (TREND-004).
    """

    ACTIVE = "ACTIVE"
    BROKEN = "BROKEN"
    INACTIVE_DOW = "INACTIVE_DOW"
    SUPERSEDED = "SUPERSEDED"


class CandidateOutcome(StrEnum):
    """How a candidate ended. ``PENDING`` = still waiting for the close break."""

    PENDING = "PENDING"
    BORN = "BORN"  # the close break was seen -> a Trendline exists
    EXPIRED = "EXPIRED"  # the next Structural pivot was confirmed first (D-015)


class TrendlineEventKind(StrEnum):
    """Append-only trendline log (traceability, ENG-34).

    ``CANDIDATE_OPENED`` / ``CANDIDATE_EXPIRED``: candidate life cycle.
    ``ANCHOR_REJECTED``: a new Structural pivot could not be anchor_2 (reason codes say why,
    e.g. the Dow label is EL instead of HL - TREND-008).
    ``LINE_AVAILABLE``: anchors + close break confirmed (TREND-001, TREND-006, TREND-007).
    ``LINE_BREAK``: closed-bar break of an active line (TREND-002). Never a Dow event (DOW-22).
    ``LINE_INACTIVE_DOW`` / ``LINE_SUPERSEDED``: TREND-004 / TREND-009.
    ``TOUCH`` is not logged by the engine: the touch band needs the live spread (TREND-011),
    so touches are assessed by the caller with ``assess_touch`` (Context 06).
    """

    CANDIDATE_OPENED = "CANDIDATE_OPENED"
    CANDIDATE_EXPIRED = "CANDIDATE_EXPIRED"
    ANCHOR_REJECTED = "ANCHOR_REJECTED"
    LINE_AVAILABLE = "LINE_AVAILABLE"
    LINE_BREAK = "LINE_BREAK"
    LINE_INACTIVE_DOW = "LINE_INACTIVE_DOW"
    LINE_SUPERSEDED = "LINE_SUPERSEDED"


class LineSide(StrEnum):
    """Position of a price against a line value at normalized tick precision."""

    ABOVE = "ABOVE"
    ON = "ON"
    BELOW = "BELOW"


class TrendlineStatusCode(StrEnum):
    """Data status of a trendline run (mirrors the Dow status; kept apart from line status)."""

    READY = "READY"
    WARMING_UP = "WARMING_UP"
    PAUSED = "PAUSED"
    BLOCKED = "BLOCKED"


def _require_finite(obj: object, *names: str) -> None:
    """Refuse NaN / inf prices (review R3: a corrupted snapshot must not load silently)."""
    for name in names:
        value = getattr(obj, name)
        if value is not None and not math.isfinite(value):
            raise ValueError(f"{name} must be a finite price, got {value!r}")


def _digest(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def trendline_id(
    symbol: str,
    timeframe: Timeframe,
    direction: TrendlineDirection,
    anchor_1_id: str,
    pivot_mid_id: str,
    anchor_2_id: str,
) -> str:
    """Deterministic id from (symbol, timeframe, direction, the 3 anchor swing ids) - §5."""
    return _digest(
        "tl_", symbol, timeframe.value, direction.value, anchor_1_id, pivot_mid_id, anchor_2_id
    )


def trendline_event_id(
    symbol: str,
    timeframe: Timeframe,
    kind: TrendlineEventKind,
    bar_index: int,
    ordinal: int,
    reference_id: str,
) -> str:
    """Deterministic event id (same data -> same id, ENG-31)."""
    return _digest(
        "tle_", symbol, timeframe.value, kind.value, str(bar_index), str(ordinal), reference_id
    )


@dataclass(frozen=True)
class AnchorTriple:
    """Three consecutive confirmed Structural pivots: anchor_1 -> pivot_mid -> anchor_2.

    BULL: L1 (LOW) -> H1 (HIGH) -> L2 (LOW); BEAR: H1 (HIGH) -> L1 (LOW) -> H2 (HIGH).
    ``anchor_2_label`` is the Dow label of anchor_2 (HL for BULL, LH for BEAR - TREND-008).
    Bar indices count real bars from the analysis anchor (TREND-003).
    """

    direction: TrendlineDirection
    anchor_1_id: str
    anchor_1_price: float
    anchor_1_bar_index: int
    anchor_1_pivot_time: pd.Timestamp
    pivot_mid_id: str
    pivot_mid_price: float
    pivot_mid_bar_index: int
    anchor_2_id: str
    anchor_2_price: float
    anchor_2_bar_index: int
    anchor_2_pivot_time: pd.Timestamp
    anchor_2_label: str
    anchors_confirmed_at: pd.Timestamp
    anchors_confirmed_bar_index: int

    def __post_init__(self) -> None:
        for name in ("anchor_1_pivot_time", "anchor_2_pivot_time", "anchors_confirmed_at"):
            object.__setattr__(self, name, require_utc(getattr(self, name), name))
        _require_finite(self, "anchor_1_price", "pivot_mid_price", "anchor_2_price")
        if not (
            self.anchor_1_bar_index
            < self.pivot_mid_bar_index
            < self.anchor_2_bar_index
            < self.anchors_confirmed_bar_index
        ):
            raise ValueError(
                "Anchors must be in bar order anchor_1 < pivot_mid < anchor_2 < confirmation"
            )

    @property
    def break_level(self) -> float:
        """Price the close must strictly exceed: H1 (BULL) / L1 (BEAR) - TREND-001/007."""
        return self.pivot_mid_price

    @property
    def slope_per_bar(self) -> float:
        """(anchor_2 - anchor_1) / (bar distance) on the real-bar axis (TREND-003)."""
        return (self.anchor_2_price - self.anchor_1_price) / (
            self.anchor_2_bar_index - self.anchor_1_bar_index
        )


@dataclass(frozen=True)
class TrendlineCandidate:
    """Anchors confirmed, break not seen yet (or the record of how the wait ended).

    ``opened_at`` = confirmation of anchor_2 (the candidate does not exist before it).
    ``closed_at`` / ``closed_bar_index`` are set when the outcome is BORN or EXPIRED.
    A candidate is never a usable line (TREND-006).
    """

    candidate_id: str
    symbol: str
    timeframe: Timeframe
    anchors: AnchorTriple
    opened_at: pd.Timestamp
    opened_bar_index: int
    outcome: CandidateOutcome = CandidateOutcome.PENDING
    closed_at: pd.Timestamp | None = None
    closed_bar_index: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "opened_at", require_utc(self.opened_at, "opened_at"))
        if self.closed_at is not None:
            object.__setattr__(self, "closed_at", require_utc(self.closed_at, "closed_at"))
        pending = self.outcome is CandidateOutcome.PENDING
        if pending != (self.closed_at is None) or pending != (self.closed_bar_index is None):
            raise ValueError("closed_at / closed_bar_index are set exactly when not PENDING")

    @property
    def direction(self) -> TrendlineDirection:
        """Direction of the line this candidate may become."""
        return self.anchors.direction

    def at(self, as_of: pd.Timestamp) -> TrendlineCandidate | None:
        """The version valid at ``as_of`` (None if not yet opened) - ENG-30."""
        t = require_utc(as_of, "as_of")
        if self.opened_at > t:
            return None
        if self.closed_at is not None and self.closed_at > t:
            return dataclasses.replace(
                self, outcome=CandidateOutcome.PENDING, closed_at=None, closed_bar_index=None
            )
        return self


@dataclass(frozen=True)
class Trendline:
    """A trendline record (DATA_CONTRACTS §5). Latest version; ``at(T)`` gives the past one.

    The line passes through anchor_1 and anchor_2 on the real-bar axis (TREND-001,
    TREND-003): ``value_at(i) = anchor_1_price + slope_per_bar * (i - anchor_1_bar_index)``.
    ``break_bar_index`` / ``break_prerequisite_time`` = the first closed bar after the
    anchor_2 pivot bar that closed strictly beyond the middle pivot (TREND-007).
    ``available_at`` = ``max(anchors_confirmed_at, break_prerequisite_time)`` (TREND-006).
    ``born_active`` is False when Dow was not in the matching direction at ``available_at``
    (TREND-009): such a line is recorded but never usable.
    """

    trendline_id: str
    version: int
    symbol: str
    timeframe: Timeframe
    anchors: AnchorTriple
    break_bar_index: int
    break_bar_time: pd.Timestamp
    break_close: float
    break_prerequisite_time: pd.Timestamp
    available_at: pd.Timestamp
    available_bar_index: int
    dow_state_at_birth: TrendState
    born_active: bool
    status: TrendlineStatus
    status_changed_at: pd.Timestamp | None = None
    status_bar_index: int | None = None
    status_reason: str | None = None
    superseded_by: str | None = None
    break_line_value: float | None = None
    break_trigger_close: float | None = None
    rule_version: str = "V1.1"
    config_hash: str = ""

    def __post_init__(self) -> None:
        for name in ("break_bar_time", "break_prerequisite_time", "available_at"):
            object.__setattr__(self, name, require_utc(getattr(self, name), name))
        _require_finite(self, "break_close", "break_line_value", "break_trigger_close")
        if self.status_changed_at is not None:
            object.__setattr__(
                self, "status_changed_at", require_utc(self.status_changed_at, "status_changed_at")
            )
        if self.version < 1:
            raise ValueError("version starts at 1")
        if self.break_bar_index <= self.anchors.anchor_2_bar_index:
            raise ValueError("The close break must come after the anchor_2 pivot bar")
        expected = max(self.anchors.anchors_confirmed_at, self.break_prerequisite_time)
        if self.available_at != expected:
            raise ValueError("available_at must be max(anchors confirmed, break) (TREND-006)")
        active = self.status is TrendlineStatus.ACTIVE
        if active != (self.status_changed_at is None):
            raise ValueError("status_changed_at is set exactly when the line is not ACTIVE")
        if not self.born_active and self.status is not TrendlineStatus.INACTIVE_DOW:
            raise ValueError("A line born while Dow did not match stays INACTIVE_DOW")
        if (self.status is TrendlineStatus.SUPERSEDED) != (self.superseded_by is not None):
            raise ValueError("superseded_by is set exactly when SUPERSEDED")
        if (self.status is TrendlineStatus.BROKEN) != (self.break_line_value is not None):
            raise ValueError("break_line_value is set exactly when BROKEN")

    # -- convenience accessors (DATA_CONTRACTS names) -----------------------------------

    @property
    def direction(self) -> TrendlineDirection:
        """BULL / BEAR."""
        return self.anchors.direction

    @property
    def anchor_1_id(self) -> str:
        """L1 (BULL) / H1 (BEAR)."""
        return self.anchors.anchor_1_id

    @property
    def pivot_mid_id(self) -> str:
        """H1 (BULL) / L1 (BEAR)."""
        return self.anchors.pivot_mid_id

    @property
    def anchor_2_id(self) -> str:
        """L2 (BULL) / H2 (BEAR)."""
        return self.anchors.anchor_2_id

    @property
    def anchor_1_bar_index(self) -> int:
        """Real bar index of anchor_1 (TREND-003)."""
        return self.anchors.anchor_1_bar_index

    @property
    def anchor_2_bar_index(self) -> int:
        """Real bar index of anchor_2 (TREND-003)."""
        return self.anchors.anchor_2_bar_index

    @property
    def anchor_1_price(self) -> float:
        """Price of anchor_1 (real bar Low / High, SWING-004)."""
        return self.anchors.anchor_1_price

    @property
    def anchor_2_price(self) -> float:
        """Price of anchor_2 (real bar Low / High, SWING-004)."""
        return self.anchors.anchor_2_price

    @property
    def slope_per_bar(self) -> float:
        """Price change per real bar (TREND-003)."""
        return self.anchors.slope_per_bar

    @property
    def is_active(self) -> bool:
        """True while the line is the usable filter of its direction (TREND-004)."""
        return self.status is TrendlineStatus.ACTIVE

    def value_at(self, bar_index: int) -> float:
        """Line value at a real bar index (TREND-003). Deterministic float arithmetic.

        Bar indices before anchor_1 are refused: the line does not exist there.
        """
        if bar_index < self.anchors.anchor_1_bar_index:
            raise ValueError(
                f"bar {bar_index} precedes anchor_1 (bar {self.anchors.anchor_1_bar_index})"
            )
        a = self.anchors
        return a.anchor_1_price + a.slope_per_bar * (bar_index - a.anchor_1_bar_index)

    def is_available_at(self, as_of: pd.Timestamp) -> bool:
        """True when the line exists at ``as_of`` (TREND-006, DATA_CONTRACTS §10)."""
        return self.available_at <= require_utc(as_of, "as_of")

    def at(self, as_of: pd.Timestamp) -> Trendline | None:
        """The version valid at ``as_of`` (None before ``available_at``) - ENG-30, §10."""
        t = require_utc(as_of, "as_of")
        if self.available_at > t:
            return None
        if self.status_changed_at is not None and self.status_changed_at > t:
            return dataclasses.replace(
                self,
                status=TrendlineStatus.ACTIVE,
                status_changed_at=None,
                status_bar_index=None,
                status_reason=None,
                superseded_by=None,
                break_line_value=None,
                break_trigger_close=None,
            )
        return self


@dataclass(frozen=True)
class TrendlineEvent:
    """One append-only trendline event (``event_time`` = close of the bar that produced it).

    ``ordinal`` orders the events of one bar; ``reference_id`` is the candidate or line id.
    ``line_value`` / ``price_used`` are set for ``LINE_BREAK`` (and ``LINE_AVAILABLE``:
    the break close of the middle pivot). Never a Dow ``StructureEvent`` (DOW-22).
    """

    event_id: str
    kind: TrendlineEventKind
    direction: TrendlineDirection
    event_time: pd.Timestamp
    bar_index: int
    ordinal: int
    reference_id: str
    reason_codes: tuple[str, ...] = ()
    line_value: float | None = None
    price_used: float | None = None
    dow_state: TrendState | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_time", require_utc(self.event_time, "event_time"))


@dataclass(frozen=True)
class TrendlineState:
    """Trendlines of one (symbol, timeframe) as they were at ``as_of``.

    ``active_bull`` / ``active_bear``: the one ACTIVE line per direction (TREND-004) or None.
    ``candidate_bull`` / ``candidate_bear``: the PENDING candidate per direction or None.
    ``lines``: every line available at ``as_of`` with its status at ``as_of``.
    ``bar_index`` / ``last_close``: the last bar closed at ``as_of`` (-1 / None if none).
    ``status`` mirrors the Dow data status: only READY may feed a signal.
    ``dow_trend`` is the same-timeframe Dow state at ``as_of`` (read from the Dow Engine,
    never recomputed - TL-02).
    """

    symbol: str
    timeframe: Timeframe
    as_of: pd.Timestamp
    bar_index: int
    last_close: float | None
    status: TrendlineStatusCode
    reasons: tuple[str, ...]
    dow_trend: TrendState
    active_bull: Trendline | None
    active_bear: Trendline | None
    candidate_bull: TrendlineCandidate | None
    candidate_bear: TrendlineCandidate | None
    lines: tuple[Trendline, ...]
    events: tuple[TrendlineEvent, ...]
    rule_version: str
    config_hash: str

    def active(self, direction: TrendlineDirection) -> Trendline | None:
        """The active line of ``direction`` (None = unavailable)."""
        return self.active_bull if direction is TrendlineDirection.BULL else self.active_bear

    def candidate(self, direction: TrendlineDirection) -> TrendlineCandidate | None:
        """The pending candidate of ``direction``."""
        return self.candidate_bull if direction is TrendlineDirection.BULL else self.candidate_bear

    @property
    def usable(self) -> bool:
        """READY data (warm-up done, verified input, usable ATR on the swing side)."""
        return self.status is TrendlineStatusCode.READY
