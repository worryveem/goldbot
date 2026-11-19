"""Data objects of the Entry Zone Engine (DATA_CONTRACTS §6, §7; ENT-01...08, ENTRY-001...013).

Everything here is an immutable value (ENG-11). A change of state is a **new event** or a
**new version** of a candidate record, never an edit of an object already published
(ENG-32). Every derived object carries the instant it became available (``created_at``,
``ended_at``, ``event_time``, ``as_of``) = the close time of the last bar needed to produce
it (a data-gap cancellation is available at the open time of the first bar after the gap);
a consumer may use it at ``T`` only when that instant is ``<= T`` (ENG-30, DATA_CONTRACTS
§10).

Three timestamps are kept apart on purpose:

- when a referenced pivot **happened** (``PivotRef.pivot_time``),
- when it was **confirmed** (``PivotRef.confirmed_at`` / ``LegRef.available_at``),
- when the candidate built on it became **available** (``EntryCandidate.created_at``, the
  close of the H1 bar whose information created it - ENTRY-007).

A candidate is an observation of a setup, not a trade signal: it carries no SL / TP, no
leverage and no order field (ARCH-001...008). A ``TouchEvent`` (``touch.py``) is input data
for the later Signal / Telegram layers; nothing in this package sends anything.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import pandas as pd

from gold_forecast.market_data.models import Timeframe, require_utc
from gold_forecast.strategy.dow.models import StructureLabel, TrendState
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.strategy.trendline.models import Trendline


class EntrySource(StrEnum):
    """The three entry sources (ENTRY-008, ENT-04). Independent: none requires another (ENT-05).

    The declaration order is the deterministic source-id order of ENTRY-004.
    """

    TRENDLINE_INTERACTION = "TRENDLINE_INTERACTION"
    CORRECTION_ZONE = "CORRECTION_ZONE"
    HL_LH_RETEST = "HL_LH_RETEST"

    @property
    def order(self) -> int:
        """Position in the deterministic source order (ENTRY-004)."""
        return _SOURCE_ORDER[self]


_SOURCE_ORDER = {source: i for i, source in enumerate(EntrySource)}


class CandidateStatus(StrEnum):
    """Closed-bar life cycle of a candidate (DATA_CONTRACTS §7).

    ``ACTIVE``: the setup holds at the latest evaluated H1 close.
    ``CANCELLED``: an ENTRY-005 / SWING-023 condition failed (``end_reasons`` say which).
    ``EXPIRED``: 12 closed H1 bars after creation (ENTRY-005).
    A touch does not change this status: touches are tracked by the touch layer
    (``TouchLedger``); ENTRY-013 forbids re-creating the same reference in any case.
    No Telegram message is ever produced for a cancellation or an expiry (ENTRY-005).
    """

    ACTIVE = "ACTIVE"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class EndReason(StrEnum):
    """Reason codes of a candidate end (internal only - never in a message, TG-03)."""

    DATA_GAP = "data_gap"  # SWING-023: long unclassified gap inside the life cycle
    ALIGNMENT_LOST = "h1_h4_alignment_lost"  # ENTRY-005 / ENTRY-006
    ALIGNMENT_UNVERIFIABLE = "h1_h4_alignment_unverifiable"  # H4 unavailable / H1 not READY
    PROTECTED_BROKEN = "protected_structure_broken"  # ENTRY-005, DOW-14 / DOW-15
    TRENDLINE_FILTER_INVALID = "trendline_filter_invalid"  # ENTRY-005, TREND-005
    LEG_REPLACED = "structural_leg_replaced"  # ENTRY-005, ENTRY-012
    RETEST_PIVOT_REPLACED = "retest_pivot_replaced"  # ENTRY-012
    EXPIRED = "expired_12_h1_bars"  # ENTRY-005


class PricePosition(StrEnum):
    """Close of the creation bar against the zone (audit only - never a condition)."""

    ABOVE = "ABOVE"
    INSIDE = "INSIDE"
    BELOW = "BELOW"


class EntryStatus(StrEnum):
    """Data status of an entry run (mirrors the Trendline / Dow status; kept apart from
    candidate status). Only ``READY`` bars may create candidates (SWING-022)."""

    READY = "READY"
    WARMING_UP = "WARMING_UP"
    PAUSED = "PAUSED"
    BLOCKED = "BLOCKED"


class EntryEventKind(StrEnum):
    """Append-only candidate log (traceability, ENG-34)."""

    CANDIDATE_CREATED = "CANDIDATE_CREATED"
    CANDIDATE_CANCELLED = "CANDIDATE_CANCELLED"
    CANDIDATE_EXPIRED = "CANDIDATE_EXPIRED"


def _digest(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def candidate_id(
    symbol: str,
    timeframe: Timeframe,
    side: Side,
    source: EntrySource,
    reference_key: tuple[str, ...],
) -> str:
    """Deterministic id from (symbol, timeframe, side, source, structural reference).

    Implements the identity of ENTRY-013 (supersedes ENTRY-011): one candidate per reference
    (trendline / retest references include the leg), ever - the same
    data always gives the same id (ENG-31), so replay / restart never duplicates it.
    """
    return _digest("ent_", symbol, timeframe.value, side.value, source.value, *reference_key)


def leg_id(symbol: str, timeframe: Timeframe, start_swing_id: str, end_swing_id: str) -> str:
    """Deterministic id of a structural leg = the Dow latest impulse (ENTRY-012)."""
    return _digest("leg_", symbol, timeframe.value, start_swing_id, end_swing_id)


def entry_event_id(
    symbol: str, kind: EntryEventKind, candidate: str, event_time: pd.Timestamp
) -> str:
    """Deterministic event id (same data -> same id, ENG-31)."""
    return _digest("ente_", symbol, kind.value, candidate, require_utc(event_time).isoformat())


def _require_finite(obj: object, *names: str) -> None:
    for name in names:
        value = getattr(obj, name)
        if value is not None and not math.isfinite(value):
            raise ValueError(f"{name} must be finite, got {value!r}")


@dataclass(frozen=True)
class LegRef:
    """The structural leg a candidate belongs to: Dow ``latest_impulse`` at creation.

    Implements ENTRY-012 (owner decision DEC-ENTRY-001): UP Low -> High, DOWN High -> Low,
    both pivots confirmed Structural swings; ``available_at`` = confirmation of the end
    pivot (the leg does not exist before it).
    """

    leg_id: str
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
        _require_finite(self, "start_price", "end_price")
        if not self.direction.is_directional:
            raise ValueError("A structural leg has direction UP or DOWN")
        rising = self.end_price > self.start_price
        if rising != (self.direction is TrendState.UP) or self.end_price == self.start_price:
            raise ValueError(
                "An UP leg must end above its start and a DOWN leg below it (review R4)"
            )
        if not self.start_pivot_bar_index < self.end_pivot_bar_index:
            raise ValueError("The leg start pivot must come before its end pivot")


@dataclass(frozen=True)
class PivotRef:
    """A confirmed Structural pivot used by ``HL_LH_RETEST`` (ENTRY-002, ENTRY-012)."""

    swing_id: str
    kind: PivotKind
    label: StructureLabel
    price: float
    pivot_time: pd.Timestamp
    pivot_bar_index: int
    confirmed_at: pd.Timestamp

    def __post_init__(self) -> None:
        object.__setattr__(self, "pivot_time", require_utc(self.pivot_time, "pivot_time"))
        object.__setattr__(self, "confirmed_at", require_utc(self.confirmed_at, "confirmed_at"))
        _require_finite(self, "price")
        if self.confirmed_at < self.pivot_time:
            raise ValueError("A pivot is confirmed after it happens")


@dataclass(frozen=True)
class EntryCandidate:
    """One entry candidate (DATA_CONTRACTS §7). Latest version; ``at(T)`` gives the past one.

    Zones are in **analysis prices** (the broker's candle basis, DOW-18); the executable
    band (BUY Ask / SELL Bid, ENTRY-003 / ENTRY-008) is derived from them with the
    contemporaneous spread at touch time (``touch.py``) and frozen in the ``TouchEvent``.

    ``zone_low`` / ``zone_high`` are fixed for ``CORRECTION_ZONE`` and ``HL_LH_RETEST``;
    for ``TRENDLINE_INTERACTION`` the zone follows the line projected to the current bar
    (ENTRY-003) - use ``zone_at(bar_index)``; the stored values are the zone of the bar
    forming right after creation.

    ``expiry_bar_index`` = creation bar + 12 real H1 bars (ENTRY-005); the wall-clock
    expiry time is known only once that bar has closed (``ended_at`` when EXPIRED),
    because future bar times (weekends, breaks) are never invented.
    """

    candidate_id: str
    symbol: str
    timeframe: Timeframe
    side: Side
    source: EntrySource
    reference_key: tuple[str, ...]
    fraction: str | None
    level_price: float | None
    corridor_low: float | None
    corridor_high: float | None
    zone_low: float
    zone_high: float
    half_width: float
    atr14: float
    spread: float
    spread_source: str
    tick_size: float
    price_basis: str
    leg: LegRef
    protected_id: str | None
    protected_price: float | None
    filter_line_id: str
    filter_line_version: int
    pivot: PivotRef | None
    line: Trendline | None
    h1_trend: TrendState
    h4_trend: TrendState
    h4_as_of: pd.Timestamp
    created_at: pd.Timestamp
    created_bar_index: int
    expiry_bar_index: int
    price_position: PricePosition
    status: CandidateStatus = CandidateStatus.ACTIVE
    ended_at: pd.Timestamp | None = None
    ended_bar_index: int | None = None
    end_reasons: tuple[str, ...] = ()
    rule_version: str = "V1.1"
    config_hash: str = ""

    def __post_init__(self) -> None:
        for name in ("created_at", "h4_as_of"):
            object.__setattr__(self, name, require_utc(getattr(self, name), name))
        if self.ended_at is not None:
            object.__setattr__(self, "ended_at", require_utc(self.ended_at, "ended_at"))
        _require_finite(
            self,
            "level_price",
            "corridor_low",
            "corridor_high",
            "zone_low",
            "zone_high",
            "half_width",
            "atr14",
            "spread",
            "tick_size",
            "protected_price",
        )
        if not self.zone_low <= self.zone_high:
            raise ValueError("zone_low must be <= zone_high (ENTRY-008)")
        if not (self.half_width > 0 and self.tick_size > 0 and self.atr14 > 0):
            raise ValueError("half_width, tick_size and atr14 must be > 0")
        if self.spread < 0:
            raise ValueError("spread must be >= 0")
        if self.h4_as_of > self.created_at:
            raise ValueError("The H4 view of a candidate cannot come from the future")
        if self.leg.available_at > self.created_at:
            raise ValueError("A candidate cannot use a leg confirmed after its creation")
        if self.pivot is not None and self.pivot.confirmed_at > self.created_at:
            raise ValueError("A candidate cannot use a pivot confirmed after its creation")
        if self.line is not None and self.line.available_at > self.created_at:
            raise ValueError("A candidate cannot use a line available after its creation")
        active = self.status is CandidateStatus.ACTIVE
        if active != (self.ended_at is None) or active != (self.ended_bar_index is None):
            raise ValueError("ended_at / ended_bar_index are set exactly when not ACTIVE")
        if active == bool(self.end_reasons):
            raise ValueError("end_reasons are set exactly when the candidate ended")
        if (self.source is EntrySource.TRENDLINE_INTERACTION) != (self.line is not None):
            raise ValueError("Only TRENDLINE_INTERACTION candidates carry a line")
        if (self.source is EntrySource.HL_LH_RETEST) != (self.pivot is not None):
            raise ValueError("Only HL_LH_RETEST candidates carry a retest pivot")
        if (self.source is EntrySource.CORRECTION_ZONE) != (self.fraction is not None):
            raise ValueError("Only CORRECTION_ZONE candidates carry a fraction")

    @property
    def setup_identity(self) -> str:
        """Stable setup key (TG-09). Signal layer may refine it (Q-071); here = id."""
        return self.candidate_id

    @property
    def valid_from(self) -> pd.Timestamp:
        """First instant the candidate may be touched (= ``created_at``, ENTRY-007)."""
        return self.created_at

    @property
    def is_active(self) -> bool:
        """True while the closed-bar life cycle has not ended."""
        return self.status is CandidateStatus.ACTIVE

    def zone_at(self, bar_index: int) -> tuple[float, float]:
        """Analysis zone ``(low, high)`` for the bar ``bar_index`` (ENTRY-003).

        Fixed zones ignore ``bar_index``; the trendline zone is the line value at that real
        bar (TREND-003) +/- the frozen half-width ``h`` (TREND-011).
        """
        if self.line is None:
            return self.zone_low, self.zone_high
        value = self.line.value_at(bar_index)
        return value - self.half_width, value + self.half_width

    def line_value_at(self, bar_index: int) -> float | None:
        """Line value at ``bar_index`` (trendline candidates only)."""
        return None if self.line is None else self.line.value_at(bar_index)

    def at(self, as_of: pd.Timestamp) -> EntryCandidate | None:
        """The version valid at ``as_of`` (None before creation) - ENG-30, §10."""
        t = require_utc(as_of, "as_of")
        if self.created_at > t:
            return None
        if self.ended_at is not None and self.ended_at > t:
            return dataclasses.replace(
                self,
                status=CandidateStatus.ACTIVE,
                ended_at=None,
                ended_bar_index=None,
                end_reasons=(),
            )
        return self

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe audit record (ENTRY-008 snapshot fields)."""
        return {
            "candidate_id": self.candidate_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "side": self.side.value,
            "source": self.source.value,
            "reference_key": list(self.reference_key),
            "fraction": self.fraction,
            "level_price": self.level_price,
            "corridor_low": self.corridor_low,
            "corridor_high": self.corridor_high,
            "zone_low": self.zone_low,
            "zone_high": self.zone_high,
            "half_width": self.half_width,
            "atr14": self.atr14,
            "spread": self.spread,
            "spread_source": self.spread_source,
            "tick_size": self.tick_size,
            "price_basis": self.price_basis,
            "leg_id": self.leg.leg_id,
            "leg_start_swing_id": self.leg.start_swing_id,
            "leg_end_swing_id": self.leg.end_swing_id,
            "leg_start_price": self.leg.start_price,
            "leg_end_price": self.leg.end_price,
            "leg_available_at": _iso(self.leg.available_at),
            "leg_direction": self.leg.direction.value,
            "leg_start_pivot_bar_index": self.leg.start_pivot_bar_index,
            "leg_end_pivot_bar_index": self.leg.end_pivot_bar_index,
            "protected_id": self.protected_id,
            "protected_price": self.protected_price,
            "filter_line_id": self.filter_line_id,
            "filter_line_version": self.filter_line_version,
            "pivot_swing_id": None if self.pivot is None else self.pivot.swing_id,
            "pivot_label": None if self.pivot is None else self.pivot.label.value,
            "pivot_price": None if self.pivot is None else self.pivot.price,
            "pivot_time": None if self.pivot is None else _iso(self.pivot.pivot_time),
            "pivot_confirmed_at": None if self.pivot is None else _iso(self.pivot.confirmed_at),
            "pivot_kind": None if self.pivot is None else self.pivot.kind.value,
            "pivot_bar_index": None if self.pivot is None else self.pivot.pivot_bar_index,
            "trendline_id": None if self.line is None else self.line.trendline_id,
            "trendline_version": None if self.line is None else self.line.version,
            "trendline_available_at": None if self.line is None else _iso(self.line.available_at),
            "h1_trend": self.h1_trend.value,
            "h4_trend": self.h4_trend.value,
            "h4_as_of": _iso(self.h4_as_of),
            "created_at": _iso(self.created_at),
            "created_bar_index": self.created_bar_index,
            "expiry_bar_index": self.expiry_bar_index,
            "price_position": self.price_position.value,
            "status": self.status.value,
            "ended_at": None if self.ended_at is None else _iso(self.ended_at),
            "ended_bar_index": self.ended_bar_index,
            "end_reasons": list(self.end_reasons),
            "rule_version": self.rule_version,
            "config_hash": self.config_hash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], line: Trendline | None = None) -> EntryCandidate:
        """Rebuild a candidate from ``to_dict`` output (snapshot restore).

        The trendline of a ``TRENDLINE_INTERACTION`` candidate is not serialised: the caller
        resolves ``trendline_id`` against the Trendline run (``line``) and the record checks
        it matches. Invalid content raises ``ValueError`` / ``KeyError`` (fail closed).
        """
        if (data["trendline_id"] is None) != (line is None):
            raise ValueError("trendline candidates need their line, others must not get one")
        if line is not None and (
            line.trendline_id != data["trendline_id"] or line.version != data["trendline_version"]
        ):
            raise ValueError("resolved line does not match the serialised trendline id/version")
        leg = LegRef(
            leg_id=data["leg_id"],
            direction=TrendState(data["leg_direction"]),
            start_swing_id=data["leg_start_swing_id"],
            end_swing_id=data["leg_end_swing_id"],
            start_price=float(data["leg_start_price"]),
            end_price=float(data["leg_end_price"]),
            start_pivot_bar_index=int(data["leg_start_pivot_bar_index"]),
            end_pivot_bar_index=int(data["leg_end_pivot_bar_index"]),
            available_at=pd.Timestamp(data["leg_available_at"]),
        )
        pivot = None
        if data["pivot_swing_id"] is not None:
            pivot = PivotRef(
                swing_id=data["pivot_swing_id"],
                kind=PivotKind(data["pivot_kind"]),
                label=StructureLabel(data["pivot_label"]),
                price=float(data["pivot_price"]),
                pivot_time=pd.Timestamp(data["pivot_time"]),
                pivot_bar_index=int(data["pivot_bar_index"]),
                confirmed_at=pd.Timestamp(data["pivot_confirmed_at"]),
            )
        ended = data["ended_at"]
        return cls(
            candidate_id=data["candidate_id"],
            symbol=data["symbol"],
            timeframe=Timeframe.parse(data["timeframe"]),
            side=Side(data["side"]),
            source=EntrySource(data["source"]),
            reference_key=tuple(str(x) for x in data["reference_key"]),
            fraction=data["fraction"],
            level_price=_opt_float(data["level_price"]),
            corridor_low=_opt_float(data["corridor_low"]),
            corridor_high=_opt_float(data["corridor_high"]),
            zone_low=float(data["zone_low"]),
            zone_high=float(data["zone_high"]),
            half_width=float(data["half_width"]),
            atr14=float(data["atr14"]),
            spread=float(data["spread"]),
            spread_source=data["spread_source"],
            tick_size=float(data["tick_size"]),
            price_basis=data["price_basis"],
            leg=leg,
            protected_id=data["protected_id"],
            protected_price=_opt_float(data["protected_price"]),
            filter_line_id=data["filter_line_id"],
            filter_line_version=int(data["filter_line_version"]),
            pivot=pivot,
            line=line,
            h1_trend=TrendState(data["h1_trend"]),
            h4_trend=TrendState(data["h4_trend"]),
            h4_as_of=pd.Timestamp(data["h4_as_of"]),
            created_at=pd.Timestamp(data["created_at"]),
            created_bar_index=int(data["created_bar_index"]),
            expiry_bar_index=int(data["expiry_bar_index"]),
            price_position=PricePosition(data["price_position"]),
            status=CandidateStatus(data["status"]),
            ended_at=None if ended is None else pd.Timestamp(ended),
            ended_bar_index=data["ended_bar_index"],
            end_reasons=tuple(str(x) for x in data["end_reasons"]),
            rule_version=data["rule_version"],
            config_hash=data["config_hash"],
        )


def _opt_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _iso(t: pd.Timestamp) -> str:
    return require_utc(t).isoformat()


@dataclass(frozen=True)
class EntryEvent:
    """One append-only candidate event (``event_time`` = when it became known)."""

    event_id: str
    kind: EntryEventKind
    candidate_id: str
    source: EntrySource
    side: Side
    event_time: pd.Timestamp
    bar_index: int
    ordinal: int
    reason_codes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_time", require_utc(self.event_time, "event_time"))

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record."""
        return {
            "event_id": self.event_id,
            "kind": self.kind.value,
            "candidate_id": self.candidate_id,
            "source": self.source.value,
            "side": self.side.value,
            "event_time": _iso(self.event_time),
            "bar_index": self.bar_index,
            "ordinal": self.ordinal,
            "reason_codes": list(self.reason_codes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EntryEvent:
        """Rebuild from ``to_dict`` output."""
        return cls(
            event_id=data["event_id"],
            kind=EntryEventKind(data["kind"]),
            candidate_id=data["candidate_id"],
            source=EntrySource(data["source"]),
            side=Side(data["side"]),
            event_time=pd.Timestamp(data["event_time"]),
            bar_index=int(data["bar_index"]),
            ordinal=int(data["ordinal"]),
            reason_codes=tuple(str(x) for x in data["reason_codes"]),
        )


@dataclass(frozen=True)
class EntryState:
    """Entry candidates of one (symbol, H1) as they were at ``as_of`` (an H1 close).

    ``active``: candidates whose life cycle holds at ``as_of`` (deterministic order:
    source order, then id). ``side`` / ``eligible`` / ``reasons`` describe the evaluation
    of this bar: ``eligible`` is True when every LOCKED creation condition held (ENTRY-006,
    TREND-005, READY data, usable ATR and spread); ``reasons`` explain why not (internal
    codes, TG-03). ``source_reasons`` explain why a source produced nothing new.
    ``next_bar_index`` is the real bar forming after ``as_of`` (zones of a touch observed
    before the next close are evaluated there - ENTRY-003).

    Nothing here is an alert: ``alerts_enabled`` is False in Context 06 (Risk validation,
    Context 07, and ATR parity, SWING-017, are still missing).
    """

    symbol: str
    timeframe: Timeframe
    as_of: pd.Timestamp
    bar_index: int
    last_close: float | None
    status: EntryStatus
    h1_trend: TrendState
    h4_trend: TrendState | None
    h4_as_of: pd.Timestamp | None
    side: Side | None
    eligible: bool
    reasons: tuple[str, ...]
    source_reasons: tuple[tuple[str, tuple[str, ...]], ...]
    half_width: float | None
    filter_line: Trendline | None
    active: tuple[EntryCandidate, ...]
    candidates: tuple[EntryCandidate, ...]
    events: tuple[EntryEvent, ...]
    tick_size: float
    price_basis: str
    rule_version: str
    config_hash: str
    alerts_enabled: bool = False

    @property
    def next_bar_index(self) -> int:
        """Real bar index of the bar forming after ``as_of`` (TREND-003, ENTRY-003)."""
        return self.bar_index + 1

    def active_by_source(self, source: EntrySource) -> tuple[EntryCandidate, ...]:
        """Active candidates of one source."""
        return tuple(c for c in self.active if c.source is source)
