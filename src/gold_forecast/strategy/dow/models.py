"""Data objects of the Dow Structure Engine (DATA_CONTRACTS §3, §4; DOW-11...22).

Everything here is an immutable value (ENG-11). A change of state is a **new event** or a
**new version** of a protected record, never an edit of an object already published
(ENG-32). Every derived object carries the instant it became available (``labeled_at``,
``designated_at``, ``event_time``, ``as_of``) = the close time of the last bar needed to
produce it; a consumer may use it at ``T`` only when that instant is ``<= T`` (ENG-30,
DATA_CONTRACTS §10).

Naming note: in this repository ``EH`` / ``EL`` mean **Equal High / Equal Low** (DOW-11,
SWING-009, SWING-019), not "extreme high / low". Extremes of the structure are exposed
separately (latest structural high / low, the latest impulse) and are never mixed up with
protected levels.
"""

from __future__ import annotations

import dataclasses
import hashlib
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.swing.models import PivotKind


class TrendState(StrEnum):
    """Dow finite state machine states (LOCKED DOW-21, DATA_CONTRACTS §3.3)."""

    UNDETERMINED = "UNDETERMINED"
    UP = "UP"
    DOWN = "DOWN"
    TRANSITION = "TRANSITION"

    @property
    def is_directional(self) -> bool:
        """True for a confirmed trend (UP / DOWN)."""
        return self in (TrendState.UP, TrendState.DOWN)


class DowStatus(StrEnum):
    """Data status of a Dow run - kept apart from ``TrendState`` on purpose.

    "Trend undetermined" (``TrendState.UNDETERMINED``), "trend changing"
    (``TrendState.TRANSITION``) and "data not usable" (``BLOCKED`` / ``PAUSED``) are three
    different things; a data problem is never reported as a reversal.

    ``READY``: Swing input READY (warm-up done, verified data, usable ATR).
    ``WARMING_UP``: structure is computed and kept but no signal may use it (SWING-022).
    ``PAUSED``: the latest bar has an unusable ATR on the swing side (SWING-020).
    ``BLOCKED``: the input could not be verified; trend is reported UNDETERMINED and no
    structure is published (fail closed, DOW-20, SWING-020).
    """

    READY = "READY"
    WARMING_UP = "WARMING_UP"
    PAUSED = "PAUSED"
    BLOCKED = "BLOCKED"


class StructureLabel(StrEnum):
    """Label of a confirmed Structural pivot (DOW-11).

    Compared with the previous confirmed same-kind Structural pivot; within the equal
    tolerance (SWING-009 / SWING-019) the label is ``EH`` / ``EL`` - never HH/HL/LH/LL.
    ``FIRST`` = no earlier same-kind pivot to compare with (DATA_CONTRACTS §3.1).
    """

    HH = "HH"
    HL = "HL"
    LH = "LH"
    LL = "LL"
    EH = "EH"
    EL = "EL"
    FIRST = "FIRST"


class ProtectedRole(StrEnum):
    """Role of a protected pivot (DATA_CONTRACTS §4)."""

    PROTECTED_HL = "PROTECTED_HL"
    PROTECTED_LH = "PROTECTED_LH"


class ProtectedStatus(StrEnum):
    """``VIOLATED`` only through a strict close beyond the level (DOW-14/15/17);
    ``SUPERSEDED`` when a newer HH / LL designates a new protected pivot (DOW-12/13)."""

    ACTIVE = "ACTIVE"
    VIOLATED = "VIOLATED"
    SUPERSEDED = "SUPERSEDED"


class StructureEventKind(StrEnum):
    """Append-only structure events (DATA_CONTRACTS §3.2).

    State-changing: ``TREND_CONFIRMED_UP`` / ``TREND_CONFIRMED_DOWN`` (DOW-16, DOW-21),
    ``PROTECTED_HL_VIOLATED`` (UP -> TRANSITION, DOW-15) and ``PROTECTED_LH_BROKEN``
    (DOW -> TRANSITION, logged as an independent trigger, DOW-14, DOW-21).
    Protection bookkeeping: ``PROTECTED_HL_SET`` / ``PROTECTED_LH_SET`` (DOW-12/13) and
    ``PROTECTED_HL_RETAINED`` / ``PROTECTED_LH_RETAINED`` (a new HH/LL without a directly
    preceding HL/LH: nothing to promote, the current protection stays - D-014, Q-101).
    Audit only (never change state): ``PROMOTION_DEFERRED`` (HH/LL seen while
    UNDETERMINED/TRANSITION but the confirmation conditions are not met),
    ``WICK_PIERCE_PROTECTED`` (DOW-02) and ``CLOSE_EQUAL_PROTECTED`` (DOW-17).
    """

    TREND_CONFIRMED_UP = "TREND_CONFIRMED_UP"
    TREND_CONFIRMED_DOWN = "TREND_CONFIRMED_DOWN"
    PROTECTED_HL_SET = "PROTECTED_HL_SET"
    PROTECTED_LH_SET = "PROTECTED_LH_SET"
    PROTECTED_HL_RETAINED = "PROTECTED_HL_RETAINED"
    PROTECTED_LH_RETAINED = "PROTECTED_LH_RETAINED"
    PROTECTED_HL_VIOLATED = "PROTECTED_HL_VIOLATED"
    PROTECTED_LH_BROKEN = "PROTECTED_LH_BROKEN"
    PROMOTION_DEFERRED = "PROMOTION_DEFERRED"
    WICK_PIERCE_PROTECTED = "WICK_PIERCE_PROTECTED"
    CLOSE_EQUAL_PROTECTED = "CLOSE_EQUAL_PROTECTED"

    @property
    def changes_state(self) -> bool:
        """True for the four kinds that move the FSM."""
        return self in _STATE_CHANGING


_STATE_CHANGING = frozenset(
    {
        StructureEventKind.TREND_CONFIRMED_UP,
        StructureEventKind.TREND_CONFIRMED_DOWN,
        StructureEventKind.PROTECTED_HL_VIOLATED,
        StructureEventKind.PROTECTED_LH_BROKEN,
    }
)


class ReactionBand(StrEnum):
    """Descriptive depth of a correction against the Dow 1/3 - 1/2 - 2/3 references.

    Reference only (DOW-04, DOW-19): no band is a minimum, none confirms or ends a trend.
    Boundaries: a price exactly at a reference belongs to the deeper band, except that
    exactly 2/3 still belongs to ``HALF_TO_TWO_THIRDS`` (the 1/3 - 2/3 corridor of
    ENTRY-001 is inclusive on both ends).
    """

    BELOW_ONE_THIRD = "BELOW_ONE_THIRD"
    ONE_THIRD_TO_HALF = "ONE_THIRD_TO_HALF"
    HALF_TO_TWO_THIRDS = "HALF_TO_TWO_THIRDS"
    BEYOND_TWO_THIRDS = "BEYOND_TWO_THIRDS"
    BEYOND_IMPULSE_ORIGIN = "BEYOND_IMPULSE_ORIGIN"


def _digest(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def protected_id(symbol: str, timeframe: Timeframe, role: ProtectedRole, swing_id: str) -> str:
    """Deterministic id from (symbol, timeframe, role, swing_id) - DATA_CONTRACTS §4."""
    return _digest("dowp_", symbol, timeframe.value, role.value, swing_id)


def event_id(
    symbol: str,
    timeframe: Timeframe,
    kind: StructureEventKind,
    bar_time: pd.Timestamp,
    ordinal: int,
    reference_id: str | None,
) -> str:
    """Deterministic event id (same data -> same id, ENG-31)."""
    return _digest(
        "dowe_",
        symbol,
        timeframe.value,
        kind.value,
        require_utc(bar_time).isoformat(),
        str(ordinal),
        reference_id or "-",
    )


@dataclass(frozen=True)
class LabeledSwing:
    """A confirmed Structural pivot with its Dow label (DATA_CONTRACTS §3.1, DOW-11).

    ``labeled_at`` = the pivot's ``confirmed_time`` (SWING-012): the label does not exist
    before it. ``difference`` / ``epsilon`` record the comparison that produced the label
    (price difference at normalized tick precision, SWING-019 tolerance).
    """

    swing_id: str
    kind: PivotKind
    label: StructureLabel
    price: float
    pivot_time: pd.Timestamp
    pivot_bar_index: int
    labeled_at: pd.Timestamp
    confirmation_bar_index: int
    sequence: int
    compared_to: str | None
    difference: float | None
    epsilon: float | None
    in_warmup: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "pivot_time", require_utc(self.pivot_time, "pivot_time"))
        object.__setattr__(self, "labeled_at", require_utc(self.labeled_at, "labeled_at"))
        if (self.label is StructureLabel.FIRST) != (self.compared_to is None):
            raise ValueError("FIRST labels have no reference and only FIRST labels lack one")
        allowed = _LABELS_BY_KIND[self.kind]
        if self.label not in allowed:
            raise ValueError(f"Label {self.label} is not valid for a {self.kind} pivot")

    @property
    def confirmed_time(self) -> pd.Timestamp:
        """Alias of ``labeled_at`` (the pivot's confirmation time)."""
        return self.labeled_at


_LABELS_BY_KIND = {
    PivotKind.HIGH: frozenset(
        {StructureLabel.HH, StructureLabel.LH, StructureLabel.EH, StructureLabel.FIRST}
    ),
    PivotKind.LOW: frozenset(
        {StructureLabel.HL, StructureLabel.LL, StructureLabel.EL, StructureLabel.FIRST}
    ),
}


@dataclass(frozen=True)
class ProtectedSwing:
    """A protected structural pivot (DATA_CONTRACTS §4, DOW-12, DOW-13).

    ``designated_at`` = ``confirmed_time`` of ``led_to_swing_id`` (the HH / LL that
    promoted it): a protected level never exists before the HH / LL is confirmed. Status
    changes produce a new version (``dataclasses.replace``); ``at(T)`` returns the version
    that was valid at ``T`` so a historical view never sees later violations.
    """

    protected_id: str
    role: ProtectedRole
    swing_id: str
    price: float
    pivot_time: pd.Timestamp
    swing_confirmed_at: pd.Timestamp
    led_to_swing_id: str
    designated_at: pd.Timestamp
    designation_bar_index: int
    status: ProtectedStatus = ProtectedStatus.ACTIVE
    violated_at: pd.Timestamp | None = None
    violation_bar_time: pd.Timestamp | None = None
    violation_bar_index: int | None = None
    violation_close: float | None = None
    superseded_at: pd.Timestamp | None = None
    superseded_by: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "pivot_time",
            "swing_confirmed_at",
            "designated_at",
            "violated_at",
            "violation_bar_time",
            "superseded_at",
        ):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, require_utc(value, name))
        if self.swing_confirmed_at > self.designated_at:
            raise ValueError("A protected pivot is designated only after its own confirmation")
        violated = self.status is ProtectedStatus.VIOLATED
        if violated != (self.violated_at is not None):
            raise ValueError("violated_at is set exactly when status is VIOLATED")
        superseded = self.status is ProtectedStatus.SUPERSEDED
        if superseded != (self.superseded_at is not None):
            raise ValueError("superseded_at is set exactly when status is SUPERSEDED")

    @property
    def kind(self) -> PivotKind:
        """LOW for a protected HL, HIGH for a protected LH."""
        return PivotKind.LOW if self.role is ProtectedRole.PROTECTED_HL else PivotKind.HIGH

    def at(self, as_of: pd.Timestamp) -> ProtectedSwing | None:
        """The version valid at ``as_of`` (None if not yet designated) - ENG-30, §10."""
        t = require_utc(as_of, "as_of")
        if self.designated_at > t:
            return None
        if self.violated_at is not None and self.violated_at > t:
            return dataclasses.replace(
                self,
                status=ProtectedStatus.ACTIVE,
                violated_at=None,
                violation_bar_time=None,
                violation_bar_index=None,
                violation_close=None,
            )
        if self.superseded_at is not None and self.superseded_at > t:
            return dataclasses.replace(
                self, status=ProtectedStatus.ACTIVE, superseded_at=None, superseded_by=None
            )
        return self


@dataclass(frozen=True)
class StructureEvent:
    """One append-only structure event (DATA_CONTRACTS §3.2).

    ``event_time`` is the close time of the bar that produced it (availability);
    ``bar_index`` counts real bars from the analysis anchor and ``ordinal`` orders the
    events of one bar (pivot events first, then the close check - D-014).
    ``evidence_swing_ids`` are the Structural pivots the decision rests on;
    ``trigger_event_id`` links a trend confirmation out of TRANSITION to the logged break
    that started it (DOW-21).
    """

    event_id: str
    kind: StructureEventKind
    event_time: pd.Timestamp
    trigger_bar_time: pd.Timestamp
    bar_index: int
    ordinal: int
    state_before: TrendState
    state_after: TrendState
    reason_codes: tuple[str, ...]
    reference_id: str | None = None
    reference_price: float | None = None
    trigger_close: float | None = None
    evidence_swing_ids: tuple[str, ...] = ()
    trigger_event_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_time", require_utc(self.event_time, "event_time"))
        object.__setattr__(
            self, "trigger_bar_time", require_utc(self.trigger_bar_time, "trigger_bar_time")
        )
        if not self.kind.changes_state and self.state_before is not self.state_after:
            raise ValueError(f"{self.kind} events never change the trend state")


@dataclass(frozen=True)
class Impulse:
    """Most recent fully confirmed Structural impulse (UP: Low -> High, DOWN: High -> Low).

    Both pivots are confirmed (ENTRY-001 wording); available from ``end``'s confirmation.
    """

    direction: TrendState
    start_swing_id: str
    end_swing_id: str
    start_price: float
    end_price: float
    start_pivot_bar_index: int
    end_pivot_bar_index: int
    available_at: pd.Timestamp

    def __post_init__(self) -> None:
        object.__setattr__(self, "available_at", require_utc(self.available_at, "available_at"))
        if not self.direction.is_directional:
            raise ValueError("An impulse has direction UP or DOWN")


@dataclass(frozen=True)
class SecondaryReaction:
    """Descriptive retracement of the latest impulse (DOW-04, DOW-19) - reference only.

    ``extreme_*`` uses the deepest High/Low (wicks included) of the bars after the
    impulse-end pivot bar up to ``as_of``; ``close_*`` uses the latest close. Fractions
    are ``(end - price) / (end - start)`` for UP and ``(price - end) / (start - end)`` for
    DOWN. Nothing in this object changes the Dow state or is a condition for anything in
    Context 04 (the Protected HL / LH close rule alone decides violations).
    """

    impulse: Impulse
    as_of: pd.Timestamp
    level_one_third: float
    level_half: float
    level_two_thirds: float
    extreme_price: float
    extreme_bar_time: pd.Timestamp
    extreme_retracement: float
    extreme_band: ReactionBand
    close_price: float
    close_retracement: float
    close_band: ReactionBand
    within_corridor: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "as_of", require_utc(self.as_of, "as_of"))
        object.__setattr__(
            self, "extreme_bar_time", require_utc(self.extreme_bar_time, "extreme_bar_time")
        )


@dataclass(frozen=True)
class MarketStructure:
    """Dow structure of one (symbol, timeframe) at ``as_of`` (DATA_CONTRACTS §3.4).

    Built only from Structural pivots confirmed at or before ``as_of`` and bars closed at
    or before ``as_of``. A snapshot of the data cut at ``T`` equals the full run viewed at
    ``T`` (ENG-31, SWING-014). ``protected_hl`` / ``protected_lh`` are the latest records
    of each role (their ``status`` says whether they are active); ``active_protection`` is
    the one the current state defends (UP: protected HL, DOWN: protected LH, else None).
    """

    symbol: str
    timeframe: Timeframe
    as_of: pd.Timestamp
    analysis_start_utc: pd.Timestamp | None
    status: DowStatus
    reasons: tuple[str, ...]
    trend_state: TrendState
    state_since: pd.Timestamp | None
    transition_from: TrendState | None
    transition_trigger_event_id: str | None
    labeled_swings: tuple[LabeledSwing, ...]
    protected_hl: ProtectedSwing | None
    protected_lh: ProtectedSwing | None
    latest_high: LabeledSwing | None
    latest_low: LabeledSwing | None
    latest_impulse: Impulse | None
    secondary_reaction: SecondaryReaction | None
    events: tuple[StructureEvent, ...]
    bars_processed: int
    warmup_bars: int
    rule_version: str
    config_hash: str
    swing_params_hash: str

    @property
    def active_protection(self) -> ProtectedSwing | None:
        """The protection of the current trend (DOW-02, DOW-12, DOW-13), else None."""
        if self.trend_state is TrendState.UP:
            return self.protected_hl
        if self.trend_state is TrendState.DOWN:
            return self.protected_lh
        return None

    @property
    def warmup_complete(self) -> bool:
        """True once ``warmup_bars`` bars after the anchor were processed (SWING-022)."""
        return self.status is not DowStatus.BLOCKED and self.bars_processed >= self.warmup_bars

    @property
    def direction_available(self) -> bool:
        """READY data and a confirmed trend (UP / DOWN).

        Dow side of signal eligibility only: no signal in UNDETERMINED / TRANSITION
        (DOW-16, DOW-21) nor on non-READY data. Entry still needs H4/H1 alignment
        (ENTRY-006, Context 06) and live alerts need ATR parity (SWING-017).
        """
        return self.status is DowStatus.READY and self.trend_state.is_directional

    @property
    def telegram_trend_label(self) -> str | None:
        """``UPTREND`` / ``DOWNTREND`` for a confirmed trend (TECHNICAL_SPEC §6.3), else None."""
        if self.trend_state is TrendState.UP:
            return "UPTREND"
        if self.trend_state is TrendState.DOWN:
            return "DOWNTREND"
        return None

    def labels(self, *labels: StructureLabel) -> tuple[LabeledSwing, ...]:
        """Labeled swings with one of ``labels`` (all if none given), in confirmation order."""
        if not labels:
            return self.labeled_swings
        wanted = set(labels)
        return tuple(s for s in self.labeled_swings if s.label in wanted)

    def state_changes(self) -> tuple[StructureEvent, ...]:
        """The state-changing events up to ``as_of`` (transition history)."""
        return tuple(e for e in self.events if e.kind.changes_state)
