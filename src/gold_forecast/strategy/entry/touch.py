"""Touch detection of entry zones (ENTRY-004, ENTRY-007, ENTRY-010, TREND-002, TREND-011).

A **touch** (ENTRY-010, owner decision DEC-ENTRY-001) = the executable quote of the side
(BUY Ask, SELL Bid) inside ``[entry_low, entry_high]`` inclusive at tick precision, where
the executable band is the analysis zone converted with the contemporaneous spread
(ENTRY-003, ENTRY-008). A price beyond the zone (gap through) is not a touch; a quote
already inside the zone at the first observation after creation is the first touch.
``TRENDLINE_INTERACTION`` additionally needs the last **closed** H1 close strictly on the
correct side of the line (TREND-002).

Overlapping zones of the same side and structural leg from different sources are merged
into their **intersection** (never the union); a member of a confluence is not alertable
on its own while the confluence exists; one touch consumes every member - one event for
one interaction (ENTRY-004). Zones are evaluated on the bar forming after the latest
closed H1 bar (the trendline zone follows the line - ENTRY-003) and frozen in the event.

Observations:

- ``QUOTE``: a live read-only ``MarketQuote``; only ``QuoteStatus.VALID`` is usable. The
  freshness limit is UNRESOLVED (Q-074): with ``quote.max_age_seconds = null`` every quote is
  ``FRESHNESS_UNKNOWN`` and is never used (fail closed) - no age threshold is invented here.
- ``CLOSED_BAR``: the High / Low range of a **closed** H1 bar, for replay / backtest only
  (ENTRY-007: bar OHLC cannot tell the intrabar order - ``intrabar_order_unknown``); the
  bar spread is its contemporaneous spread. A forming bar is never an observation.

Identity and de-duplication: ``touch_event_id`` depends only on (symbol, timeframe, zone),
so polling, restart or replay produce the same id; ``TouchLedger`` refuses a second first
touch of the same zone or of any already consumed candidate. The ledger is an in-memory,
serialisable value: durable exactly-once across process restarts needs the Signal Store
(Context 08, Q-004) and is **not** claimed here.

A ``TouchEvent`` is input for the Signal / Telegram layers. It is not an alert and not a
trade: ``alert_eligible`` is always False and ``requires_risk_validation`` always True in
Context 06 (Risk Engine = Context 07; ENTRY-005 "SL/TP reached before entry" also needs it).
"""

from __future__ import annotations

import hashlib
import itertools
import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import pandas as pd

from gold_forecast.market_data.models import (
    CandleSeries,
    MarketQuote,
    QuoteStatus,
    SymbolSpecification,
    Timeframe,
    require_utc,
)
from gold_forecast.strategy.entry.engine import EntryRunResult
from gold_forecast.strategy.entry.models import (
    CandidateStatus,
    EntryCandidate,
    EntrySource,
    EntryState,
)
from gold_forecast.strategy.entry.zones import (
    PriceBasisError,
    executable_band,
    intersection,
    ranges_meet,
)
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.strategy.trendline.geometry import correct_side, side_of


def _digest(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


class ObservationKind(StrEnum):
    """Where a price observation comes from (DATA_CONTRACTS §1.1 ``source``)."""

    QUOTE = "QUOTE"  # live read-only Bid/Ask (ENTRY-007)
    CLOSED_BAR = "CLOSED_BAR"  # closed-bar range, replay / backtest only (ENTRY-007)


class TouchOutcome(StrEnum):
    """Result of evaluating one zone against one observation."""

    TOUCH = "TOUCH"
    NO_TOUCH = "NO_TOUCH"
    NOT_EVALUATED = "NOT_EVALUATED"  # unusable observation / price basis (fail closed)


@dataclass(frozen=True)
class TouchObservation:
    """One price observation on both quote sides.

    ``bid_low`` / ``bid_high`` and ``ask_low`` / ``ask_high`` are the observed price range
    of each side (a quote: one price each). ``spread`` is the contemporaneous spread used to
    convert analysis zones to executable bands (ENTRY-003).

    Time semantics (review R2 - never backdate): ``observed_at`` = when the observation is
    **known** (quote time, UTC via ``BrokerClock`` - ENG-20; for a bar: its close time);
    ``window_start`` / ``window_end`` = the interval the prices come from (a quote: its own
    time; a bar: open -> close). A bar touch is only known at the bar close; its exact
    intrabar instant is unknown (ENTRY-007).

    ``usable`` is False when the observation must not be used (``reasons`` say why); an
    observation declared usable with non-finite / non-positive prices, a negative spread or
    inverted ranges is downgraded to unusable (review R3: fail closed, never crash).
    """

    symbol: str
    kind: ObservationKind
    observed_at: pd.Timestamp
    bid_low: float | None
    bid_high: float | None
    ask_low: float | None
    ask_high: float | None
    spread: float | None
    usable: bool
    reasons: tuple[str, ...] = ()
    window_end: pd.Timestamp | None = None
    source: str = ""
    window_start: pd.Timestamp | None = None

    def __post_init__(self) -> None:
        observed = require_utc(self.observed_at, "observed_at")
        object.__setattr__(self, "observed_at", observed)
        start = observed if self.window_start is None else require_utc(self.window_start)
        end = observed if self.window_end is None else require_utc(self.window_end)
        object.__setattr__(self, "window_start", start)
        object.__setattr__(self, "window_end", end)
        if not start <= end <= observed:
            raise ValueError("need window_start <= window_end <= observed_at (no backdating)")
        if self.usable and not _consistent_prices(self):
            object.__setattr__(self, "usable", False)
            object.__setattr__(self, "reasons", (*self.reasons, "observation_invalid_prices"))

    @property
    def intrabar_order_unknown(self) -> bool:
        """True for bar observations: OHLC cannot establish the intrabar order (ENTRY-007)."""
        return self.kind is ObservationKind.CLOSED_BAR

    @classmethod
    def from_quote(cls, quote: MarketQuote) -> TouchObservation:
        """Observation from a read-only live quote. Only ``VALID`` quotes are usable (RISK-008
        spirit; Q-074: ``FRESHNESS_UNKNOWN`` is refused - no invented age limit)."""
        reasons: list[str] = []
        if quote.status is not QuoteStatus.VALID:
            reasons.append(f"quote_{quote.status.value.lower()}")
        if quote.bid is None or quote.ask is None or quote.quote_time is None:
            reasons.append("quote_incomplete")
        observed = quote.quote_time if quote.quote_time is not None else quote.received_at
        return cls(
            symbol=quote.symbol,
            kind=ObservationKind.QUOTE,
            observed_at=observed,
            bid_low=quote.bid,
            bid_high=quote.bid,
            ask_low=quote.ask,
            ask_high=quote.ask,
            spread=quote.spread,
            usable=not reasons,
            reasons=tuple(reasons) + tuple(quote.reasons),
            source=quote.source,
        )

    @classmethod
    def from_closed_bar(
        cls,
        symbol: str,
        open_time: pd.Timestamp,
        high: float,
        low: float,
        spread: float,
        timeframe: Timeframe = Timeframe.H1,
    ) -> TouchObservation:
        """Observation from a **closed** bar on the Bid basis (replay / backtest only).

        Ask range = Bid range + bar spread (the bar's contemporaneous spread summary).
        """
        t = require_utc(open_time, "open_time")
        close = t + timeframe.duration
        return cls(
            symbol=symbol,
            kind=ObservationKind.CLOSED_BAR,
            observed_at=close,  # known only when the bar has closed (R2)
            bid_low=low,
            bid_high=high,
            ask_low=low + spread,
            ask_high=high + spread,
            spread=spread,
            usable=True,  # downgraded by __post_init__ if the bar values are invalid
            window_end=close,
            source="bar_model",
            window_start=t,
        )


def _consistent_prices(ob: TouchObservation) -> bool:
    """Finite positive prices, spread >= 0, low <= high on both sides, ask >= bid."""
    values = (ob.bid_low, ob.bid_high, ob.ask_low, ob.ask_high)
    if any(v is None or not math.isfinite(v) or v <= 0 for v in values):
        return False
    if ob.spread is None or not math.isfinite(ob.spread) or ob.spread < 0:
        return False
    bid_low, bid_high, ask_low, ask_high = values  # type: ignore[misc]
    return bid_low <= bid_high and ask_low <= ask_high and ask_low >= bid_low


@dataclass(frozen=True)
class AlertableZone:
    """A zone that can receive a first touch on bar ``bar_index`` (ENTRY-004).

    A single candidate (``zone_id`` = its id) or a confluence of candidates from different
    sources whose zones overlap (``zone_id`` = hash of the sorted member ids; zone = the
    intersection). ``members`` follow the deterministic source order, then id.
    """

    zone_id: str
    side: Side
    leg_id: str
    bar_index: int
    analysis_low: float
    analysis_high: float
    members: tuple[EntryCandidate, ...]
    line_value: float | None

    @property
    def is_confluence(self) -> bool:
        """True when several sources share the zone (ENTRY-004)."""
        return len(self.members) > 1

    @property
    def sources(self) -> tuple[EntrySource, ...]:
        """Member sources in deterministic order (ENTRY-004)."""
        return tuple(m.source for m in self.members)

    @property
    def candidate_ids(self) -> tuple[str, ...]:
        """Member candidate ids in deterministic order."""
        return tuple(m.candidate_id for m in self.members)


def confluence_id(candidate_ids: tuple[str, ...]) -> str:
    """Deterministic id of a confluence zone from its (sorted) member ids (ENTRY-004)."""
    return _digest("conf_", *sorted(candidate_ids))


def _order(c: EntryCandidate) -> tuple[int, str]:
    return (c.source.order, c.candidate_id)


def build_alertable_zones(
    candidates: tuple[EntryCandidate, ...] | list[EntryCandidate],
    bar_index: int,
    tick_size: float,
) -> tuple[AlertableZone, ...]:
    """Alertable zones of ``candidates`` on bar ``bar_index``. Implements ENTRY-004.

    Within one (side, structural leg), every set of candidates from **distinct** sources
    whose zones have a non-empty common intersection is a confluence candidate set; the
    maximal sets become confluence zones (zone = intersection, never the union). Candidates
    that belong to no confluence stay separate zones. Members of a confluence are not
    alertable alone. Deterministic: same input -> same zones, same order.
    """
    groups: dict[tuple[Side, str], list[EntryCandidate]] = {}
    for c in sorted(candidates, key=_order):
        groups.setdefault((c.side, c.leg.leg_id), []).append(c)
    zones: list[AlertableZone] = []
    for (side, leg), members in sorted(groups.items(), key=lambda kv: (kv[0][0].value, kv[0][1])):
        spans = {c.candidate_id: c.zone_at(bar_index) for c in members}
        valid: list[tuple[tuple[EntryCandidate, ...], tuple[float, float]]] = []
        for size in range(len(EntrySource), 1, -1):
            for combo in itertools.combinations(members, size):
                if len({c.source for c in combo}) != size:
                    continue
                common = intersection([spans[c.candidate_id] for c in combo], tick_size)
                if common is None:
                    continue
                ids = {c.candidate_id for c in combo}
                if any(ids < {m.candidate_id for m in other} for other, _ in valid):
                    continue  # not maximal
                valid.append((combo, common))
        grouped: set[str] = set()
        for combo, (low, high) in valid:
            ids = tuple(c.candidate_id for c in combo)
            grouped.update(ids)
            zones.append(
                AlertableZone(
                    zone_id=confluence_id(ids),
                    side=side,
                    leg_id=leg,
                    bar_index=bar_index,
                    analysis_low=low,
                    analysis_high=high,
                    members=combo,
                    line_value=_line_value(combo, bar_index),
                )
            )
        for c in members:
            if c.candidate_id in grouped:
                continue
            low, high = spans[c.candidate_id]
            zones.append(
                AlertableZone(
                    zone_id=c.candidate_id,
                    side=side,
                    leg_id=leg,
                    bar_index=bar_index,
                    analysis_low=low,
                    analysis_high=high,
                    members=(c,),
                    line_value=_line_value((c,), bar_index),
                )
            )
    return tuple(zones)


def _line_value(members: tuple[EntryCandidate, ...], bar_index: int) -> float | None:
    for m in members:
        if m.line is not None:
            return m.line.value_at(bar_index)
    return None


def alertable_zones(
    state: EntryState, consumed: frozenset[str] = frozenset()
) -> tuple[AlertableZone, ...]:
    """Alertable zones of ``state`` for the bar forming after it, without ``consumed``."""
    active = [c for c in state.active if c.candidate_id not in consumed]
    return build_alertable_zones(active, state.next_bar_index, state.tick_size)


@dataclass(frozen=True)
class TouchEvaluation:
    """Outcome of ``evaluate_touch`` for one zone (internal reasons, TG-03)."""

    zone_id: str
    outcome: TouchOutcome
    reasons: tuple[str, ...]
    entry_low: float | None = None
    entry_high: float | None = None
    probe_low: float | None = None
    probe_high: float | None = None


def evaluate_touch(
    zone: AlertableZone, observation: TouchObservation, state: EntryState
) -> TouchEvaluation:
    """Is ``zone`` touched by ``observation``? Pure. Implements ENTRY-010, ENTRY-003, TREND-002.

    ``state`` is the entry state at the latest closed H1 bar (``zone`` must come from it):
    the observation must not be older than that close, and for a trendline member the
    last closed close must be strictly on the correct side of the line.
    """
    if not observation.usable:
        return TouchEvaluation(zone.zone_id, TouchOutcome.NOT_EVALUATED, observation.reasons)
    if observation.symbol != state.symbol:
        return TouchEvaluation(zone.zone_id, TouchOutcome.NOT_EVALUATED, ("symbol_mismatch",))
    if observation.window_start < state.as_of:  # type: ignore[operator]
        return TouchEvaluation(
            zone.zone_id, TouchOutcome.NOT_EVALUATED, ("observation_before_state",)
        )
    if zone.bar_index != state.next_bar_index:
        return TouchEvaluation(zone.zone_id, TouchOutcome.NOT_EVALUATED, ("zone_not_current",))
    assert observation.spread is not None
    try:
        low, high = executable_band(
            zone.analysis_low, zone.analysis_high, zone.side, observation.spread, state.price_basis
        )
    except PriceBasisError:
        return TouchEvaluation(
            zone.zone_id,
            TouchOutcome.NOT_EVALUATED,
            (f"price_basis_{state.price_basis}_not_convertible",),
        )
    if zone.side is Side.BUY:
        probe = (observation.ask_low, observation.ask_high)
    else:
        probe = (observation.bid_low, observation.bid_high)
    assert probe[0] is not None and probe[1] is not None
    reasons: list[str] = []
    for m in zone.members:
        if m.line is not None:
            if state.last_close is None:
                reasons.append("no_closed_bar")
                continue
            value = m.line.value_at(state.bar_index)
            if side_of(state.last_close, value, state.tick_size) is not correct_side(
                m.line.direction
            ):
                reasons.append("last_close_not_on_correct_side_of_line")
    inside = ranges_meet(probe[0], probe[1], low, high, state.tick_size)
    if not inside:
        reasons.append("price_outside_zone")
    outcome = TouchOutcome.TOUCH if not reasons else TouchOutcome.NO_TOUCH
    return TouchEvaluation(zone.zone_id, outcome, tuple(reasons), low, high, probe[0], probe[1])


@dataclass(frozen=True)
class TouchEvent:
    """First touch of an alertable zone (input of the Signal / Telegram layers).

    ``entry_low`` / ``entry_high`` = the executable band frozen at the touch (BUY Ask, SELL
    Bid - ENTRY-003, ENTRY-008); ``analysis_low`` / ``analysis_high`` = the zone in candle
    prices; ``line_value`` = the projected line for a trendline member. Never an alert, never
    an order: ``alert_eligible`` False, ``requires_risk_validation`` True (Context 07).

    ``observed_at`` = when the touch became known (quote time; bar close for a bar - never
    the bar open, review R2); ``window_start`` / ``window_end`` = the observed interval.
    Prices are the **broker's** ``symbol`` prices on ``price_basis`` (MT5 XAUUSD by default);
    they are not prices of any other instrument (e.g. Binance XAUUSDT - Q-105).
    """

    touch_event_id: str
    symbol: str
    timeframe: Timeframe
    side: Side
    zone_id: str
    candidate_ids: tuple[str, ...]
    sources: tuple[EntrySource, ...]
    source_refs: tuple[tuple[str, tuple[str, ...]], ...]
    leg_id: str
    analysis_low: float
    analysis_high: float
    entry_low: float
    entry_high: float
    spread_used: float
    half_widths: tuple[float, ...]
    line_value: float | None
    bar_index: int
    observed_at: pd.Timestamp
    observation_kind: ObservationKind
    intrabar_order_unknown: bool
    state_as_of: pd.Timestamp
    window_start: pd.Timestamp
    window_end: pd.Timestamp
    price_basis: str
    requires_risk_validation: bool = True
    alert_eligible: bool = False
    kind: str = "FIRST_TOUCH"

    def __post_init__(self) -> None:
        if not self.state_as_of <= self.window_start <= self.window_end <= self.observed_at:
            raise ValueError("touch times must satisfy state <= window_start <= window_end <= seen")
        if not self.entry_low <= self.entry_high:
            raise ValueError("entry_low must be <= entry_high (ENTRY-008)")
        if self.alert_eligible or not self.requires_risk_validation:
            raise ValueError("Context 06 touch events are never alerts (Risk not validated)")

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record (internal storage; reasons / sources never go to Telegram)."""
        return {
            "touch_event_id": self.touch_event_id,
            "kind": self.kind,
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "side": self.side.value,
            "zone_id": self.zone_id,
            "candidate_ids": list(self.candidate_ids),
            "sources": [s.value for s in self.sources],
            "source_refs": [[s, list(r)] for s, r in self.source_refs],
            "leg_id": self.leg_id,
            "analysis_low": self.analysis_low,
            "analysis_high": self.analysis_high,
            "entry_low": self.entry_low,
            "entry_high": self.entry_high,
            "spread_used": self.spread_used,
            "half_widths": list(self.half_widths),
            "line_value": self.line_value,
            "bar_index": self.bar_index,
            "observed_at": self.observed_at.isoformat(),
            "observation_kind": self.observation_kind.value,
            "intrabar_order_unknown": self.intrabar_order_unknown,
            "state_as_of": self.state_as_of.isoformat(),
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "price_basis": self.price_basis,
            "requires_risk_validation": self.requires_risk_validation,
            "alert_eligible": self.alert_eligible,
        }


def touch_event_id(symbol: str, timeframe: Timeframe, zone_id: str) -> str:
    """Stable id of the first touch of ``zone_id`` (independent of which quote touched)."""
    return _digest("touch_", symbol, timeframe.value, zone_id, "FIRST_TOUCH")


@dataclass(frozen=True)
class TouchLedger:
    """Which zones were touched and which candidates are consumed (de-duplication).

    Immutable: ``add`` returns a new ledger. ``to_dict`` / ``from_dict`` let a caller persist
    the ids; this package never writes files (durable storage: Context 08, Q-004).
    """

    event_ids: frozenset[str] = frozenset()
    consumed: frozenset[str] = frozenset()
    events: tuple[TouchEvent, ...] = field(default=(), compare=False)

    def accepts(self, event: TouchEvent) -> bool:
        """False for a repeated zone touch or a touch of an already consumed candidate."""
        return event.touch_event_id not in self.event_ids and not (
            set(event.candidate_ids) & self.consumed
        )

    def add(self, event: TouchEvent) -> TouchLedger:
        """Record ``event``; a duplicate is refused (``ValueError``)."""
        if not self.accepts(event):
            raise ValueError(f"duplicate first touch {event.touch_event_id}")
        return TouchLedger(
            event_ids=self.event_ids | {event.touch_event_id},
            consumed=self.consumed | set(event.candidate_ids),
            events=self.events + (event,),
        )

    def to_dict(self) -> dict[str, Any]:
        """The de-duplication keys (sorted, JSON-safe)."""
        return {"event_ids": sorted(self.event_ids), "consumed": sorted(self.consumed)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TouchLedger:
        """Restore the de-duplication keys saved by ``to_dict``."""
        return cls(
            event_ids=frozenset(str(x) for x in data.get("event_ids", ())),
            consumed=frozenset(str(x) for x in data.get("consumed", ())),
        )


@dataclass(frozen=True)
class TouchDetection:
    """Result of ``detect_touches``: new first-touch events, all evaluations, new ledger."""

    events: tuple[TouchEvent, ...]
    evaluations: tuple[TouchEvaluation, ...]
    ledger: TouchLedger


def detect_touches(
    state: EntryState, observation: TouchObservation, ledger: TouchLedger | None = None
) -> TouchDetection:
    """First touches of the alertable zones of ``state`` by ``observation`` (ENTRY-007/010).

    Zones are processed in deterministic order; a zone with a member consumed earlier in
    the same call is skipped (one event per interaction - ENTRY-004). Already touched zones
    or consumed candidates never produce a second first touch (restart / polling safe as
    long as the caller keeps the ledger).
    """
    ledger = ledger or TouchLedger()
    events: list[TouchEvent] = []
    evaluations: list[TouchEvaluation] = []
    for zone in alertable_zones(state, ledger.consumed):
        if set(zone.candidate_ids) & ledger.consumed:
            continue
        ev = evaluate_touch(zone, observation, state)
        evaluations.append(ev)
        if ev.outcome is not TouchOutcome.TOUCH:
            continue
        event = TouchEvent(
            touch_event_id=touch_event_id(state.symbol, state.timeframe, zone.zone_id),
            symbol=state.symbol,
            timeframe=state.timeframe,
            side=zone.side,
            zone_id=zone.zone_id,
            candidate_ids=zone.candidate_ids,
            sources=zone.sources,
            source_refs=tuple((m.source.value, m.reference_key) for m in zone.members),
            leg_id=zone.leg_id,
            analysis_low=zone.analysis_low,
            analysis_high=zone.analysis_high,
            entry_low=ev.entry_low,  # type: ignore[arg-type]
            entry_high=ev.entry_high,  # type: ignore[arg-type]
            spread_used=observation.spread,  # type: ignore[arg-type]
            half_widths=tuple(m.half_width for m in zone.members),
            line_value=zone.line_value,
            bar_index=zone.bar_index,
            observed_at=observation.observed_at,
            observation_kind=observation.kind,
            intrabar_order_unknown=observation.intrabar_order_unknown,
            state_as_of=state.as_of,
            window_start=observation.window_start,  # type: ignore[arg-type]
            window_end=observation.window_end,  # type: ignore[arg-type]
            price_basis=state.price_basis,
        )
        if ledger.accepts(event):
            ledger = ledger.add(event)
            events.append(event)
    return TouchDetection(tuple(events), tuple(evaluations), ledger)


@dataclass(frozen=True)
class TouchReplay:
    """Bar-model touches of a whole run (replay / backtest only, ENTRY-007)."""

    events: tuple[TouchEvent, ...]
    ledger: TouchLedger


def replay_bar_touches(
    run: EntryRunResult,
    series: CandleSeries,
    spec: SymbolSpecification,
    ledger: TouchLedger | None = None,
) -> TouchReplay:
    """Replay first touches with closed-bar observations (conservative bar model).

    Bar ``j`` is checked against the candidates known at the close of bar ``j - 1`` that
    are still active at bar ``j``'s open (a data-gap cancellation at the gap end applies);
    only closed bars are used and the intrabar order is flagged unknown (ENTRY-007).
    This is a simulation aid (ARCH-007), not a live path.
    """
    ledger = ledger or TouchLedger()
    if run.is_blocked or run.bars_processed < 2:
        return TouchReplay((), ledger)
    if series.symbol != run.symbol or series.timeframe is not Timeframe.H1:
        raise ValueError("replay_bar_touches needs the H1 series of the run")
    work = series.frame.loc[run.analysis_start_utc :]
    if len(work) != run.bars_processed:
        raise ValueError("series does not match the processed bars of the run")
    order = sorted(run.candidates, key=lambda c: c.created_bar_index)
    pointer = 0
    active: dict[str, EntryCandidate] = {}
    events: list[TouchEvent] = []
    opens = work.index
    highs = work["high"].to_numpy(dtype="float64")
    lows = work["low"].to_numpy(dtype="float64")
    spreads = work["spread"].to_numpy(dtype="float64") * spec.point
    for j in range(1, len(work)):
        i = j - 1
        while pointer < len(order) and order[pointer].created_bar_index <= i:
            active[order[pointer].candidate_id] = order[pointer]
            pointer += 1
        for cid in [
            cid
            for cid, c in active.items()
            if c.ended_bar_index is not None and c.ended_bar_index <= i
        ]:
            del active[cid]
        if not active:
            continue
        open_j = opens[j]
        alive = tuple(
            c
            for c in active.values()
            if (v := c.at(open_j)) is not None and v.status is CandidateStatus.ACTIVE
        )
        if not alive:
            continue
        versions = tuple(c.at(run.close_time(i)) for c in alive)
        state = run.state_for_bar(i, tuple(v for v in versions if v is not None))
        obs = TouchObservation.from_closed_bar(
            run.symbol, open_j, float(highs[j]), float(lows[j]), float(spreads[j])
        )
        detection = detect_touches(state, obs, ledger)
        ledger = detection.ledger
        events.extend(detection.events)
    return TouchReplay(tuple(events), ledger)
