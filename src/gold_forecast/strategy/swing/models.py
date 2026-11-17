"""Data objects of the Swing Engine (DATA_CONTRACTS §2, DEC-SWING-001 §1.2).

Two kinds of swing objects exist and have different types on purpose, so that a consumer
cannot mistake one for the other (SWG-03, ENG-32):

- ``SwingPivot``: a **confirmed** pivot, immutable forever (SWING-008, SWG-04). It carries
  both ``pivot_time`` (open time of the extreme bar) and ``confirmed_time`` (close time of
  the confirmation bar, SWING-012); it may be used only at or after ``confirmed_time``.
- ``SwingCandidate``: a **pending** extreme (status ``PENDING``) that may still move or
  disappear. It has no ``confirmed_time`` and must never enter a decision that needs a
  confirmed swing.

Prices are the real bar High/Low (SWING-004, SWING-009); nothing is rounded here.
Timestamps are tz-aware UTC (ENG-20). No HH/HL/LH/LL label exists in this layer: that is
the Dow Engine's job (DOW-11, Context 04).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import StrEnum

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc


class SwingLevel(StrEnum):
    """ZigZag level (SWING-003). STRUCTURAL feeds the main Dow structure (SWING-013)."""

    MINOR = "MINOR"
    STRUCTURAL = "STRUCTURAL"


class PivotKind(StrEnum):
    """Type of a pivot (``type`` of DEC-SWING-001, ``kind`` of DATA_CONTRACTS)."""

    HIGH = "HIGH"
    LOW = "LOW"

    @property
    def opposite(self) -> PivotKind:
        """The other kind (SWING-006: confirmed pivots alternate)."""
        return PivotKind.LOW if self is PivotKind.HIGH else PivotKind.HIGH


class PivotStatus(StrEnum):
    """``CONFIRMED`` pivots are immutable; ``PENDING`` candidates are not swings yet."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"


class Phase(StrEnum):
    """State of one level's machine (SWING-018: BOOTSTRAP -> SEEK_HIGH / SEEK_LOW)."""

    BOOTSTRAP = "BOOTSTRAP"
    SEEK_HIGH = "SEEK_HIGH"
    SEEK_LOW = "SEEK_LOW"


class SwingStatus(StrEnum):
    """Outcome of a Swing Engine run.

    ``READY``: warm-up done, data verified, ATR usable on the last bar.
    ``WARMING_UP``: pivots are computed and kept (SWING-022) but no signal may use them.
    ``PAUSED``: the ATR of the latest bar is unusable, updates are paused (SWING-020).
    ``BLOCKED``: input could not be verified; no pivot is published (fail closed).
    """

    READY = "READY"
    WARMING_UP = "WARMING_UP"
    PAUSED = "PAUSED"
    BLOCKED = "BLOCKED"


class InputMode(StrEnum):
    """Origin of the candles (SWING-023 treats history and live data differently)."""

    HISTORICAL = "HISTORICAL"  # stored, quality-checked data (replay, backtest)
    LIVE = "LIVE"  # data just read from the terminal


class EventKind(StrEnum):
    """Non-pivot events kept in the per-level log (traceability)."""

    CONFIRMATION_DEFERRED = "CONFIRMATION_DEFERRED"  # SWING-010 / SWING-018 / SWING-021
    ATR_PAUSED = "ATR_PAUSED"  # SWING-020


class PivotRelation(StrEnum):
    """Price relation of a newer pivot to an older same-kind pivot (SWING-009, SWING-019).

    Classification only: ``EQUAL`` (within epsilon) is never turned into HH/LL here or by
    a consumer (SWING-019, DOW-11).
    """

    ABOVE = "ABOVE"
    BELOW = "BELOW"
    EQUAL = "EQUAL"


@dataclass(frozen=True)
class Extreme:
    """An extreme of the current run: real High/Low, its bar and the ATR frozen there."""

    price: float
    time: pd.Timestamp
    atr: float
    bar_index: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "time", require_utc(self.time, "extreme time"))


@dataclass(frozen=True)
class SwingCandidate:
    """A pending (not confirmed) extreme of one level. Never a swing (SWG-03, ENG-32).

    ``threshold`` is the Close level that would confirm it on a later bar that does not
    update it: ``price - k*atr`` for HIGH, ``price + k*atr`` for LOW (SWING-005).
    """

    symbol: str
    timeframe: Timeframe
    level: SwingLevel
    kind: PivotKind
    price: float
    pivot_time: pd.Timestamp
    atr_at_pivot: float
    threshold: float
    bar_index: int
    bootstrap: bool
    status: PivotStatus = PivotStatus.PENDING


def pivot_swing_id(
    symbol: str,
    timeframe: Timeframe,
    level: SwingLevel,
    kind: PivotKind,
    pivot_time: pd.Timestamp,
    algorithm_id: str,
) -> str:
    """Deterministic id from the natural key of DATA_CONTRACTS §2 (same data -> same id)."""
    key = "|".join(
        [
            symbol,
            timeframe.value,
            level.value,
            kind.value,
            require_utc(pivot_time).isoformat(),
            algorithm_id,
        ]
    )
    return "swg_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


@dataclass(frozen=True)
class SwingPivot:
    """A confirmed swing pivot. Immutable (SWING-008); usable from ``confirmed_time`` on.

    Bar indices count real bars from the analysis anchor (index 0 = the bar opening at
    ``analysis_start_utc``); weekends and gaps add no index (SWING-011, TREND-003).
    ``in_warmup`` is True when the confirmation bar lies in the first ``warmup_bars``
    bars after the anchor: the pivot is kept but no signal may come from that bar
    (SWING-022). ``crosses_long_unclassified_gap`` marks a pivot whose pivot bar and
    confirmation bar are separated by an ``unclassified`` gap longer than
    ``quality.max_unexpected_gap_hours`` (information for SWING-023 consumers).
    """

    swing_id: str
    symbol: str
    timeframe: Timeframe
    level: SwingLevel
    kind: PivotKind
    price: float
    pivot_time: pd.Timestamp
    pivot_bar_index: int
    confirmed_time: pd.Timestamp
    confirmation_bar_time: pd.Timestamp
    confirmation_bar_index: int
    confirmation_close: float
    threshold: float
    atr_at_pivot: float
    k: float
    sequence: int
    bootstrap: bool
    in_warmup: bool
    crosses_long_unclassified_gap: bool
    algorithm_id: str
    params_hash: str
    atr_source: str
    atr_parity_status: str
    status: PivotStatus = PivotStatus.CONFIRMED

    def __post_init__(self) -> None:
        for name in ("pivot_time", "confirmed_time", "confirmation_bar_time"):
            object.__setattr__(self, name, require_utc(getattr(self, name), name))
        if self.status is not PivotStatus.CONFIRMED:
            raise ValueError("SwingPivot is for confirmed pivots only; use SwingCandidate")
        if self.confirmation_bar_index <= self.pivot_bar_index:
            raise ValueError(
                "A pivot is never confirmed on its own bar (SWING-018): confirmation bar "
                f"{self.confirmation_bar_index} <= pivot bar {self.pivot_bar_index}"
            )
        if self.confirmed_time < self.pivot_time:
            raise ValueError("confirmed_time must not precede pivot_time (SWING-012)")

    @property
    def confirmed_at(self) -> pd.Timestamp:
        """Alias of ``confirmed_time`` (DATA_CONTRACTS name)."""
        return self.confirmed_time

    @property
    def type(self) -> PivotKind:
        """Alias of ``kind`` (DEC-SWING-001 name)."""
        return self.kind

    def is_available_at(self, as_of: pd.Timestamp) -> bool:
        """True when the pivot may be used at ``as_of`` (SWING-012, ENG-30)."""
        return self.confirmed_time <= require_utc(as_of, "as_of")


@dataclass(frozen=True)
class SwingEvent:
    """A logged non-pivot event of one level (deferred confirmation, ATR pause)."""

    level: SwingLevel
    kind: EventKind
    bar_time: pd.Timestamp
    bar_index: int
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "bar_time", require_utc(self.bar_time, "bar_time"))


@dataclass(frozen=True)
class GapRecord:
    """A gap between two consecutive real bars that the broker schedule does not explain.

    ``gap_hours`` is the wall-clock distance between the two open times (as in
    ``market_data.validation``); ``missing_open_hours`` counts the hour slots of the gap in
    which the market should have been open. Gaps are reported, never filled (SWING-011).
    """

    gap_start: pd.Timestamp
    gap_end: pd.Timestamp
    gap_hours: float
    missing_open_hours: int
    category: str
    is_long: bool


@dataclass(frozen=True)
class LevelState:
    """Machine state of one level (SWING-018, SWING-021). Immutable; a step returns a new one.

    In ``BOOTSTRAP`` the run extremes ``run_high`` / ``run_low`` are tracked (both None
    until the first bar with a usable ATR). In ``SEEK_HIGH`` / ``SEEK_LOW`` ``candidate``
    is the pending extreme; it is None right after a confirmation, because the opposite
    candidate only starts on the next bar (SWING-018). ``paused`` is True when the latest
    processed bar had an unusable ATR (SWING-020).
    """

    phase: Phase = Phase.BOOTSTRAP
    run_high: Extreme | None = None
    run_low: Extreme | None = None
    candidate: Extreme | None = None
    last_kind: PivotKind | None = None
    paused: bool = False

    @property
    def started(self) -> bool:
        """True once the bootstrap has seen its first bar with a usable ATR (SWING-021)."""
        return self.phase is not Phase.BOOTSTRAP or self.run_high is not None


@dataclass(frozen=True)
class LevelResult:
    """Confirmed pivots, event log and machine state of one level."""

    symbol: str
    timeframe: Timeframe
    level: SwingLevel
    k: float
    pivots: tuple[SwingPivot, ...] = ()
    events: tuple[SwingEvent, ...] = ()
    state: LevelState = field(default_factory=LevelState)

    def confirmed(self, as_of: pd.Timestamp | None = None) -> tuple[SwingPivot, ...]:
        """Confirmed pivots, optionally only those available at ``as_of`` (SWING-012)."""
        if as_of is None:
            return self.pivots
        cutoff = require_utc(as_of, "as_of")
        return tuple(p for p in self.pivots if p.confirmed_time <= cutoff)

    def pending(self) -> tuple[SwingCandidate, ...]:
        """Pending extremes (never confirmed swings): the candidate, or both bootstrap runs."""
        state = self.state

        def make(ext: Extreme, kind: PivotKind, bootstrap: bool) -> SwingCandidate:
            delta = self.k * ext.atr
            threshold = ext.price - delta if kind is PivotKind.HIGH else ext.price + delta
            return SwingCandidate(
                symbol=self.symbol,
                timeframe=self.timeframe,
                level=self.level,
                kind=kind,
                price=ext.price,
                pivot_time=ext.time,
                atr_at_pivot=ext.atr,
                threshold=threshold,
                bar_index=ext.bar_index,
                bootstrap=bootstrap,
            )

        if state.phase is Phase.BOOTSTRAP:
            out = []
            if state.run_high is not None:
                out.append(make(state.run_high, PivotKind.HIGH, True))
            if state.run_low is not None:
                out.append(make(state.run_low, PivotKind.LOW, True))
            return tuple(out)
        if state.candidate is None:
            return ()
        kind = PivotKind.HIGH if state.phase is Phase.SEEK_HIGH else PivotKind.LOW
        return (make(state.candidate, kind, False),)
