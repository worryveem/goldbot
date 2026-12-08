"""Trendline Strategy V2 run: states, realtime touches and the bar model (DEC-STRAT-002).

``analyze_tl(series, spec, settings=, analysis_start_utc=, ...)`` runs ``TlMachine`` over the
closed bars of one execution series and returns a ``TlRunResult``:

- ``state_at(T)``: the state known at the close of the latest bar closed at or before ``T``;
- ``detect_quote_touches(state, observation)``: realtime touches (TL2-019): the executable
  quote (BUY Ask / SELL Bid) at or beyond the line band at the quote instant - a price that
  went through the band counts (owner) - on an armed approach of an ACTIVE line whose
  direction matches the Dow (TL2-016); the line price is the A-C equation at the fractional
  bar position of the quote (``x = i + 1 + elapsed / bar``);
- ``structure_at(T)``: the read-only structure view the unchanged Risk Engine needs (labeled
  swings and protected level with **wick** prices, as the owner decided for the stop).

``replay_tl_bar_touches`` is the closed-bar model of the backtest only: a bar touches when its
Ask low (BUY) / Bid high (SELL) reaches the band at the line value that is hardest to reach
inside the bar; the touch is known at the bar close and its intrabar instant is unknown
(ENTRY-007). It never claims the intrabar order.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification, Timeframe
from gold_forecast.strategy.dow.models import (
    DowStatus,
    LabeledSwing,
    ProtectedRole,
    ProtectedSwing,
    TrendState,
)
from gold_forecast.strategy.entry.models import EntrySource, EntryStatus
from gold_forecast.strategy.entry.touch import ObservationKind, TouchEvent, TouchObservation
from gold_forecast.strategy.entry.zones import executable_band
from gold_forecast.strategy.swing.equality import normalized_difference
from gold_forecast.strategy.tl.machine import TlMachine
from gold_forecast.strategy.tl.models import (
    Approach,
    BarState,
    DowTrend,
    LineDirection,
    LineStatus,
    Trendline,
    short_hash,
)
from gold_forecast.strategy.tl.settings import TlStrategySettings
from gold_forecast.strategy.trendline.filters import Side


def at_or_below(a: float, b: float, tick: float) -> bool:
    return normalized_difference(a, b, tick) <= 0.0


@dataclass(frozen=True)
class TlEntryState:
    """State view at one bar close (the Signal / runtime ``EntryState`` interface)."""

    as_of: pd.Timestamp
    index: int
    bar: BarState | None
    status: EntryStatus

    @property
    def trend(self) -> DowTrend:
        return DowTrend.NEUTRAL if self.bar is None else self.bar.trend

    @property
    def h1_trend(self) -> TrendState:
        """Execution-timeframe Dow (Signal reads ``h1_trend`` / ``h4_trend``)."""
        return self.trend.trend_state

    @property
    def h4_trend(self) -> TrendState:
        """No higher-timeframe filter (M15-001): the direction Dow is the same Dow."""
        return self.trend.trend_state


@dataclass(frozen=True)
class TlDetection:
    """Result of ``detect_quote_touches`` (``events`` like the Entry ``TouchDetection``)."""

    events: tuple[TouchEvent, ...]


@dataclass(frozen=True)
class RiskStructureView:
    """Duck-typed ``MarketStructure`` for ``risk.levels`` (labeled swings + protection)."""

    as_of: pd.Timestamp
    status: DowStatus
    trend_state: TrendState
    labeled_swings: tuple[LabeledSwing, ...]
    protected_hl: ProtectedSwing | None
    protected_lh: ProtectedSwing | None
    config_hash: str
    swing_params_hash: str


@dataclass(frozen=True)
class TlRunResult:
    """Closed-bar run of the trendline strategy on one series (see module docstring)."""

    symbol: str
    timeframe: Timeframe
    settings: TlStrategySettings
    tick_size: float
    price_basis: str
    analysis_start_utc: pd.Timestamp | None
    observed_until: pd.Timestamp
    atr_parity_status: str
    open_times: pd.DatetimeIndex
    states: tuple[BarState, ...]
    trendlines: tuple[Trendline, ...]
    approaches_by_id: Mapping[str, Approach]
    events: tuple[dict, ...]
    problems: tuple[str, ...] = ()
    _lines: dict[str, Trendline] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_lines", {ln.line_id: ln for ln in self.trendlines})

    # -- identity / status ------------------------------------------------------------------
    @property
    def is_blocked(self) -> bool:
        return bool(self.problems)

    @property
    def config_hash(self) -> str:
        return self.settings.params_hash

    @property
    def bars_processed(self) -> int:
        return len(self.states)

    @property
    def bar(self) -> pd.Timedelta:
        return self.timeframe.duration

    def close_time(self, i: int) -> pd.Timestamp:
        return self.open_times[i] + self.bar

    def last_index_at(self, t: pd.Timestamp) -> int:
        """Index of the latest bar closed at or before ``t`` (-1: none)."""
        closes = self.open_times + self.bar
        return int(closes.searchsorted(t, side="right")) - 1

    def line(self, line_id: str) -> Trendline:
        return self._lines[line_id]

    def approach(self, approach_id: str) -> Approach | None:
        return self.approaches_by_id.get(approach_id)

    # -- states -----------------------------------------------------------------------------
    def state_at(self, t: pd.Timestamp, *, history: bool = False) -> TlEntryState:  # noqa: ARG002
        """State at ``t`` (latest closed bar at or before ``t``; no look-ahead)."""
        if t > self.observed_until:
            raise ValueError(f"{self.symbol} observed only up to {self.observed_until}")
        i = self.last_index_at(t)
        if i < 0 or self.is_blocked:
            status = EntryStatus.BLOCKED if self.is_blocked else EntryStatus.WARMING_UP
            return TlEntryState(t, i, None, status)
        return TlEntryState(self.close_time(i), i, self.states[i], EntryStatus.READY)

    @property
    def state(self) -> TlEntryState:
        return self.state_at(self.observed_until)

    def structure_at(self, t: pd.Timestamp) -> RiskStructureView:
        """Risk view at ``t``: sequence swings labeled by the Dow, **wick** prices (owner),
        and the Protected HL / LH while the Dow defends it."""
        i = self.last_index_at(t)
        bar = self.states[i] if 0 <= i < len(self.states) else None
        as_of = self.close_time(i) if bar is not None else t
        swings: list[LabeledSwing] = []
        protected_hl = protected_lh = None
        if bar is not None:
            for x in bar.sequence:
                s = x.swing
                swings.append(
                    LabeledSwing(
                        swing_id=s.swing_id,
                        kind=s.kind,
                        label=x.label,
                        price=s.wick_price,
                        pivot_time=s.pivot_time,
                        pivot_bar_index=s.bar_index,
                        labeled_at=s.confirmed_at,
                        confirmation_bar_index=s.confirmed_index,
                        sequence=x.sequence,
                        compared_to=x.compared_to,
                        difference=None,
                        epsilon=None,
                        in_warmup=False,
                    )
                )
            p = bar.protected
            if p is not None and bar.trend is not DowTrend.NEUTRAL:
                prot = ProtectedSwing(
                    protected_id=p.protected_id,
                    role=ProtectedRole.PROTECTED_HL
                    if bar.trend is DowTrend.UP
                    else ProtectedRole.PROTECTED_LH,
                    swing_id=p.swing.swing_id,
                    price=p.swing.wick_price,
                    pivot_time=p.swing.pivot_time,
                    swing_confirmed_at=p.swing.confirmed_at,
                    led_to_swing_id=p.led_to_swing_id,
                    designated_at=p.designated_at,
                    designation_bar_index=p.designated_index,
                )
                if bar.trend is DowTrend.UP:
                    protected_hl = prot
                else:
                    protected_lh = prot
        trend = bar.trend.trend_state if bar is not None else TrendState.UNDETERMINED
        return RiskStructureView(
            as_of=as_of,
            status=DowStatus.READY
            if bar is not None and not self.is_blocked
            else DowStatus.BLOCKED,
            trend_state=trend,
            labeled_swings=tuple(swings),
            protected_hl=protected_hl,
            protected_lh=protected_lh,
            config_hash=self.config_hash,
            swing_params_hash=f"{self.settings.swing}:{self.settings.sequence}",
        )

    @property
    def structure(self) -> RiskStructureView:
        return self.structure_at(self.observed_until)

    # -- realtime touches -------------------------------------------------------------------
    def tradable(self, state: TlEntryState) -> list[tuple[Approach, Trendline]]:
        """Armed approaches of ACTIVE lines in the Dow direction at ``state`` (TL2-016)."""
        if state.bar is None:
            return []
        out = []
        for ap in state.bar.approaches:
            line = self.line(ap.line_id)
            if line.status_at(state.index) is not LineStatus.ACTIVE:
                continue
            if line.direction.trend is not state.bar.trend:
                continue
            out.append((ap, line))
        return out

    def detect_quote_touches(
        self,
        state: TlEntryState,
        observation: TouchObservation,
        decided: frozenset[str] = frozenset(),
    ) -> TlDetection:
        """Realtime first touches of ``observation`` on the tradable approaches of ``state``.

        ``decided``: approach ids already decided by the Signal layer (never re-processed).
        """
        if (
            not observation.usable
            or observation.kind is not ObservationKind.QUOTE
            or state.bar is None
            or observation.observed_at < state.as_of
        ):
            return TlDetection(())
        x = state.index + 1 + (observation.observed_at - state.as_of) / self.bar
        events = []
        for ap, line in self.tradable(state):
            if ap.approach_id in decided:
                continue
            value = line.value_at(x)
            event = self._touch(ap, line, value, observation, state, x)
            if event is not None:
                events.append(event)
        return TlDetection(tuple(events))

    def _touch(
        self,
        ap: Approach,
        line: Trendline,
        value: float,
        obs: TouchObservation,
        state: TlEntryState,
        x: float,
    ) -> TouchEvent | None:
        h, tick = ap.half_width, self.tick_size
        low, high = value - h, value + h
        spread = float(obs.spread or 0.0)
        try:
            ex_low, ex_high = executable_band(low, high, ap.side, spread, self.price_basis)
        except ValueError:
            return None
        if ap.side is Side.BUY:
            price = obs.ask_low
            hit = price is not None and at_or_below(price, ex_high, tick)
        else:
            price = obs.bid_high
            hit = price is not None and at_or_below(ex_low, price, tick)
        if not hit:
            return None
        return TouchEvent(
            touch_event_id=f"tch_{short_hash(ap.approach_id, obs.observed_at, price, obs.kind)}",
            symbol=self.symbol,
            timeframe=self.timeframe,
            side=ap.side,
            zone_id=ap.approach_id,
            candidate_ids=(ap.approach_id,),
            sources=(EntrySource.TRENDLINE_INTERACTION,),
            source_refs=((line.line_id, (line.a.swing_id, line.b.swing_id, line.c.swing_id)),),
            leg_id=line.line_id,
            analysis_low=low,
            analysis_high=high,
            entry_low=ex_low,
            entry_high=ex_high,
            spread_used=spread,
            half_widths=(h,),
            line_value=value,
            bar_index=int(np.floor(x)),
            observed_at=obs.observed_at,
            observation_kind=obs.kind,
            intrabar_order_unknown=obs.intrabar_order_unknown,
            state_as_of=state.as_of,
            window_start=obs.window_start,
            window_end=obs.window_end,
            price_basis=self.price_basis,
        )

    # -- dashboard / persistence view -------------------------------------------------------
    def to_view(self, max_lines: int = 30) -> dict[str, Any]:
        """JSON view (dashboard, ``trendlines.json``): Dow, protection, recent lines."""
        bar = self.states[-1] if self.states else None
        lines = sorted(self.trendlines, key=lambda ln: ln.created_at)[-max_lines:]
        live = []
        if bar is not None:
            live = [ap.to_dict() for ap in bar.approaches]
        return {
            "schema": "tl_strategy/v1",
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "rule_version": self.settings.rule_version,
            "config_hash": self.config_hash,
            "analysis_start_utc": None
            if self.analysis_start_utc is None
            else self.analysis_start_utc.isoformat(),
            "as_of": None if bar is None else bar.as_of.isoformat(),
            "problems": list(self.problems),
            "dow": {
                "trend": None if bar is None else bar.trend.value,
                "since": None
                if bar is None or bar.trend_since is None
                else bar.trend_since.isoformat(),
                "protected": None
                if bar is None or bar.protected is None
                else bar.protected.to_dict(),
                "candidate": None
                if bar is None or bar.candidate is None
                else bar.candidate.to_dict(),
                "extreme": None if bar is None or bar.extreme is None else bar.extreme.to_dict(),
                "seeking_extreme": False if bar is None else bar.seeking_extreme,
            },
            "armed_approaches": live,
            "lines_total": len(self.trendlines),
            "lines": [ln.to_dict() for ln in lines],
        }


def analyze_tl(
    series: CandleSeries,
    spec: SymbolSpecification,
    *,
    settings: TlStrategySettings,
    analysis_start_utc: pd.Timestamp,
    atr_parity_status: str = "UNVERIFIED",
    consumed: Mapping[str, pd.Timestamp] | None = None,
) -> TlRunResult:
    """Run the strategy over the closed bars of ``series`` from ``analysis_start_utc``."""
    machine, problems = _machine(series, spec, settings, analysis_start_utc, consumed)
    if machine is not None:
        machine.run()
    return _result(series, spec, settings, analysis_start_utc, atr_parity_status, machine, problems)


def _machine(
    series: CandleSeries,
    spec: SymbolSpecification,
    settings: TlStrategySettings,
    start: pd.Timestamp,
    consumed: Mapping[str, pd.Timestamp] | None,
) -> tuple[TlMachine | None, tuple[str, ...]]:
    problems: list[str] = []
    if series.timeframe is not settings.timeframe:
        problems.append(f"series_timeframe:{series.timeframe.value}")
    if series.symbol != spec.symbol:
        problems.append("series_symbol_mismatch")
    if problems:
        return None, tuple(problems)
    atr = calculate_atr(series, settings.atr_period).values
    work = series.frame.loc[start:]
    return (
        TlMachine(
            work,
            bar=series.timeframe.duration,
            atr=atr.loc[work.index].to_numpy(dtype="float64"),
            spreads=spec.bar_spreads(work),
            tick_size=spec.trade_tick_size,
            settings=settings,
            consumed=consumed,
        ),
        (),
    )


def _result(
    series: CandleSeries,
    spec: SymbolSpecification,
    settings: TlStrategySettings,
    start: pd.Timestamp,
    atr_parity_status: str,
    machine: TlMachine | None,
    problems: tuple[str, ...],
) -> TlRunResult:
    if machine is None:
        return TlRunResult(
            symbol=series.symbol,
            timeframe=series.timeframe,
            settings=settings,
            tick_size=spec.trade_tick_size,
            price_basis=spec.price_source.value,
            analysis_start_utc=start,
            observed_until=series.as_of,
            atr_parity_status=atr_parity_status,
            open_times=pd.DatetimeIndex([], tz="UTC"),
            states=(),
            trendlines=(),
            approaches_by_id={},
            events=(),
            problems=problems,
        )
    return TlRunResult(
        symbol=series.symbol,
        timeframe=series.timeframe,
        settings=settings,
        tick_size=spec.trade_tick_size,
        price_basis=spec.price_source.value,
        analysis_start_utc=start,
        observed_until=max(series.as_of, machine.close_times[-1]) if machine.n else series.as_of,
        atr_parity_status=atr_parity_status,
        open_times=machine.open_times,
        states=tuple(machine.states),
        trendlines=machine.trendlines(),
        approaches_by_id={ap.approach_id: ap for ap in machine.approaches()},
        events=tuple(machine.events),
        problems=problems,
    )


@dataclass(frozen=True)
class TlReplay:
    """Bar-model replay of a whole series (backtest only)."""

    run: TlRunResult
    events: tuple[TouchEvent, ...]


def replay_tl_bar_touches(
    series: CandleSeries,
    spec: SymbolSpecification,
    *,
    settings: TlStrategySettings,
    analysis_start_utc: pd.Timestamp,
    atr_parity_status: str = "UNVERIFIED",
) -> TlReplay:
    """Closed-bar replay: touches of bar ``k`` read the state at the close of ``k - 1``; each
    touch consumes its approach (SIGNAL-002), so the next approach needs a reset bar."""
    machine, problems = _machine(series, spec, settings, analysis_start_utc, None)
    if machine is None:
        return TlReplay(
            _result(series, spec, settings, analysis_start_utc, atr_parity_status, None, problems),
            (),
        )
    tick = machine.tick
    events: list[TouchEvent] = []
    basis = spec.price_source.value
    for k in range(machine.n):
        if k >= 1:
            bar = machine.states[k - 1]
            for ap in bar.approaches:
                rec = machine.lines[ap.line_id]
                if rec.status is not LineStatus.ACTIVE:  # status at the close of k - 1
                    continue
                if rec.line.direction.trend is not bar.trend:
                    continue
                ev = _bar_touch(machine, k, ap, rec.line, bar, tick, basis, series)
                if ev is not None:
                    events.append(ev)
                    machine.consume(ap.approach_id, ev.observed_at)
        machine.step()
    run = _result(series, spec, settings, analysis_start_utc, atr_parity_status, machine, problems)
    return TlReplay(run, tuple(events))


def _bar_touch(
    m: TlMachine,
    k: int,
    ap: Approach,
    line: Trendline,
    bar: BarState,
    tick: float,
    basis: str,
    series: CandleSeries,
) -> TouchEvent | None:
    ends = (line.value_at(k), line.value_at(k + 1))
    spread = float(m.spreads[k])
    h = ap.half_width
    if line.direction is LineDirection.BULLISH:
        ref = min(ends)  # hardest line price for a BUY inside the bar
        ask_low = float(m.lows[k]) + (spread if basis == "BID" else 0.0)
        low, high = ref - h, ref + h
        ex_low, ex_high = executable_band(low, high, Side.BUY, spread, basis)
        if not at_or_below(ask_low, ex_high, tick):
            return None
        price = ask_low
    else:
        ref = max(ends)
        bid_high = float(m.highs[k])
        low, high = ref - h, ref + h
        ex_low, ex_high = executable_band(low, high, Side.SELL, spread, basis)
        if not at_or_below(ex_low, bid_high, tick):
            return None
        price = bid_high
    open_k, close_k = m.open_times[k], m.close_times[k]
    return TouchEvent(
        touch_event_id=f"tch_{short_hash(ap.approach_id, close_k, price, 'BAR')}",
        symbol=series.symbol,
        timeframe=series.timeframe,
        side=ap.side,
        zone_id=ap.approach_id,
        candidate_ids=(ap.approach_id,),
        sources=(EntrySource.TRENDLINE_INTERACTION,),
        source_refs=((line.line_id, (line.a.swing_id, line.b.swing_id, line.c.swing_id)),),
        leg_id=line.line_id,
        analysis_low=low,
        analysis_high=high,
        entry_low=ex_low,
        entry_high=ex_high,
        spread_used=spread,
        half_widths=(h,),
        line_value=ref,
        bar_index=k,
        observed_at=close_k,
        observation_kind=ObservationKind.CLOSED_BAR,
        intrabar_order_unknown=True,
        state_as_of=bar.as_of,
        window_start=open_k,
        window_end=close_k,
        price_basis=basis,
    )


@dataclass(frozen=True)
class TlMtfEntryState(TlEntryState):
    """Execution-timeframe state paired with a higher-timeframe Dow filter (ENTRY-006)."""

    direction_trend: DowTrend = DowTrend.NEUTRAL

    @property
    def h4_trend(self) -> TrendState:
        """Direction-timeframe Dow read by Signal / Risk (e.g. H4 for H1)."""
        return self.direction_trend.trend_state


@dataclass(frozen=True)
class TlMtfRunResult:
    """Two-timeframe run: execution structure (e.g. H1) filtered by direction Dow (e.g. H4)."""

    execution: TlRunResult
    direction: TlRunResult
    problems: tuple[str, ...] = ()

    @property
    def symbol(self) -> str:
        return self.execution.symbol

    @property
    def timeframe(self) -> Timeframe:
        return self.execution.timeframe

    @property
    def tick_size(self) -> float:
        return self.execution.tick_size

    @property
    def price_basis(self) -> str:
        return self.execution.price_basis

    @property
    def analysis_start_utc(self) -> pd.Timestamp | None:
        return self.execution.analysis_start_utc

    @property
    def observed_until(self) -> pd.Timestamp:
        return self.execution.observed_until

    @property
    def atr_parity_status(self) -> str:
        return self.execution.atr_parity_status

    @property
    def open_times(self) -> pd.DatetimeIndex:
        return self.execution.open_times

    @property
    def states(self) -> tuple[BarState, ...]:
        return self.execution.states

    @property
    def trendlines(self) -> tuple[Trendline, ...]:
        return self.execution.trendlines

    @property
    def approaches_by_id(self) -> Mapping[str, Approach]:
        return self.execution.approaches_by_id

    @property
    def events(self) -> tuple[dict, ...]:
        return self.execution.events

    @property
    def is_blocked(self) -> bool:
        return bool(self.problems or self.execution.is_blocked or self.direction.is_blocked)

    @property
    def config_hash(self) -> str:
        return short_hash("tl_mtf", self.execution.config_hash, self.direction.config_hash)

    @property
    def bars_processed(self) -> int:
        return self.execution.bars_processed

    @property
    def bar(self) -> pd.Timedelta:
        return self.execution.bar

    def close_time(self, i: int) -> pd.Timestamp:
        return self.execution.close_time(i)

    def last_index_at(self, t: pd.Timestamp) -> int:
        return self.execution.last_index_at(t)

    def line(self, line_id: str) -> Trendline:
        return self.execution.line(line_id)

    def approach(self, approach_id: str) -> Approach | None:
        return self.execution.approach(approach_id)

    def direction_trend_at(self, t: pd.Timestamp) -> DowTrend:
        """Direction-timeframe Dow from bars closed at or before ``t`` (no look-ahead)."""
        if self.direction.is_blocked:
            return DowTrend.NEUTRAL
        idx = self.direction.last_index_at(t)
        if idx < 0:
            return DowTrend.NEUTRAL
        return self.direction.states[idx].trend

    def state_at(self, t: pd.Timestamp, *, history: bool = False) -> TlMtfEntryState:
        base = self.execution.state_at(t, history=history)
        status = EntryStatus.BLOCKED if self.is_blocked else base.status
        dir_trend = DowTrend.NEUTRAL if self.is_blocked else self.direction_trend_at(base.as_of)
        return TlMtfEntryState(
            as_of=base.as_of,
            index=base.index,
            bar=None if self.is_blocked else base.bar,
            status=status,
            direction_trend=dir_trend,
        )

    @property
    def state(self) -> TlMtfEntryState:
        return self.state_at(self.observed_until)

    def structure_at(self, t: pd.Timestamp) -> RiskStructureView:
        return self.execution.structure_at(t)

    @property
    def structure(self) -> RiskStructureView:
        return self.execution.structure

    def tradable(self, state: TlMtfEntryState) -> list[tuple[Approach, Trendline]]:
        """Armed approaches of ACTIVE lines aligned with both execution and direction Dow."""
        if self.is_blocked or state.bar is None:
            return []
        return [
            (ap, line)
            for ap, line in self.execution.tradable(state)
            if line.direction.trend is state.direction_trend
        ]

    def detect_quote_touches(
        self,
        state: TlMtfEntryState,
        observation: TouchObservation,
        decided: frozenset[str] = frozenset(),
    ) -> TlDetection:
        if (
            self.is_blocked
            or not observation.usable
            or observation.kind is not ObservationKind.QUOTE
            or state.bar is None
            or observation.observed_at < state.as_of
        ):
            return TlDetection(())
        x = state.index + 1 + (observation.observed_at - state.as_of) / self.bar
        events = []
        for ap, line in self.tradable(state):
            if ap.approach_id in decided:
                continue
            value = line.value_at(x)
            event = self.execution._touch(ap, line, value, observation, state, x)
            if event is not None:
                events.append(event)
        return TlDetection(tuple(events))

    def to_view(self, max_lines: int = 30) -> dict[str, Any]:
        view = self.execution.to_view(max_lines=max_lines)
        dir_bar = self.direction.states[-1] if self.direction.states else None
        view["direction_filter"] = {
            "timeframe": self.direction.timeframe.value,
            "trend": None if dir_bar is None else dir_bar.trend.value,
            "as_of": None if dir_bar is None else dir_bar.as_of.isoformat(),
        }
        if self.problems:
            view["problems"] = list(dict.fromkeys([*view["problems"], *self.problems]))
        return view


def analyze_tl_mtf(
    execution_series: CandleSeries,
    direction_series: CandleSeries,
    spec: SymbolSpecification,
    *,
    settings: TlStrategySettings,
    execution_start_utc: pd.Timestamp,
    direction_start_utc: pd.Timestamp,
    atr_parity_status: str = "UNVERIFIED",
    consumed: Mapping[str, pd.Timestamp] | None = None,
) -> TlMtfRunResult:
    """Run the unified Dow + Trendline engine on execution (H1) and direction (H4) series."""
    exe_run = analyze_tl(
        execution_series,
        spec,
        settings=settings.for_timeframe(execution_series.timeframe),
        analysis_start_utc=execution_start_utc,
        atr_parity_status=atr_parity_status,
        consumed=consumed,
    )
    dir_run = analyze_tl(
        direction_series,
        spec,
        settings=settings.for_timeframe(direction_series.timeframe),
        analysis_start_utc=direction_start_utc,
        atr_parity_status=atr_parity_status,
    )
    problems = tuple(dict.fromkeys([*exe_run.problems, *dir_run.problems]))
    return TlMtfRunResult(execution=exe_run, direction=dir_run, problems=problems)
