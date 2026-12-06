"""Trendline V1 run: TL2 structure on M30 + H1 Dow filter + volatility filter (DEC-STRAT-008).

``analyze_tlv1(series, spec, settings=, analysis_start_utc=, ...)`` runs the unchanged TL2
machine (``strategy/tl``, TL2-001...019) on the closed M30 bars (TLV1-002) and a second TL2
machine on the H1 bars built from the same closed M30 bars (TLV1-003: an H1 bar exists only
when both of its M30 bars are closed, so no H1 bar is ever read before its close). It returns
a ``TlV1RunResult``:

- ``state_at(T)``: the M30 state at the latest M30 bar closed at or before ``T`` plus the H1
  Dow known at that bar close (``TlV1EntryState.h4_trend`` = the direction-timeframe Dow the
  Signal Engine reads, TG-08 / DEC-STRAT-008);
- ``volatility_at(i)``: ATR14 of M30 bar ``i`` and the median of ATR14 over the 30 days of
  bars ending at ``i`` (TLV1-004; fewer than 10 days -> unknown);
- ``detect_quote_touches``: the TL2 realtime touch (TL2-019) of the M30 structure.

The filters (H1 Dow, volatility) and the stop / target (TLV1-005 / 006) are applied by
``TlV1RiskEngine``: a filtered touch still consumes its approach (SIGNAL-002), exactly as in
the frozen research model (``TRENDLINE_V1`` of ``scripts/18_m15_lab.py``).

``replay_tlv1_bar_touches`` is the closed-bar model of the backtest only (``replay_tl_bar_
touches`` of the M30 structure).
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification, Timeframe
from gold_forecast.strategy.dow.models import TrendState
from gold_forecast.strategy.entry.models import EntryStatus
from gold_forecast.strategy.entry.touch import TouchEvent, TouchObservation
from gold_forecast.strategy.tl.engine import (
    RiskStructureView,
    TlDetection,
    TlEntryState,
    TlRunResult,
    analyze_tl,
    replay_tl_bar_touches,
)
from gold_forecast.strategy.tl.models import DowTrend
from gold_forecast.strategy.tlv1.settings import TlV1Settings

_AGG = {
    "open": "first",
    "high": "max",
    "low": "min",
    "close": "last",
    "tick_volume": "sum",
    "spread": "max",
    "real_volume": "sum",
}


@dataclass(frozen=True)
class TlV1EntryState(TlEntryState):
    """M30 state view with the H1 Dow known at its bar close (``direction``)."""

    direction: DowTrend = DowTrend.NEUTRAL

    @property
    def h4_trend(self) -> TrendState:
        """Direction-timeframe Dow read by the Signal Engine: the H1 Dow (TLV1-003)."""
        return self.direction.trend_state


def h1_from_m30(series: CandleSeries) -> CandleSeries:
    """Closed H1 bars built from closed M30 bars (TLV1-003).

    An H1 bar ``[t, t + 1h)`` exists only when both M30 bars ``t`` and ``t + 30m`` are in
    ``series``; a missing M30 bar removes its hour (nothing is filled, ENG-24). Prices are the
    OHLC aggregation Binance applies to its own 1h klines.
    """
    if series.timeframe is not Timeframe.M30:
        raise ValueError(f"h1_from_m30 needs M30 bars, got {series.timeframe.value}")
    frame = series.frame
    if len(frame):
        grouped = frame.resample("1h", label="left", closed="left")
        h1 = grouped.agg({c: _AGG.get(c, "last") for c in frame.columns})
        h1 = h1[grouped["close"].count() == 2].astype(frame.dtypes.to_dict())
    else:
        h1 = frame.iloc[0:0].copy()
    h1.index.name = frame.index.name
    quality = dataclasses.replace(
        series.quality,
        timeframe=Timeframe.H1,
        n_rows=len(h1),
        first_open_time=h1.index[0] if len(h1) else None,
        last_open_time=h1.index[-1] if len(h1) else None,
    )
    return CandleSeries(
        symbol=series.symbol,
        timeframe=Timeframe.H1,
        frame=h1,
        as_of=series.as_of,
        quality=quality,
    )


@dataclass(frozen=True)
class TlV1RunResult:
    """Closed-bar run of Trendline V1 on one symbol (see module docstring)."""

    settings: TlV1Settings
    structure: TlRunResult
    direction: TlRunResult
    atr: np.ndarray  # ATR14 of the processed M30 bars (aligned with ``structure.states``)
    atr_median: np.ndarray  # median ATR14 over the window ending at each processed bar
    problems: tuple[str, ...] = ()

    # -- identity (the ``entry_run`` interface of the Signal Engine / backtest) ----------------
    @property
    def symbol(self) -> str:
        return self.structure.symbol

    @property
    def timeframe(self) -> Timeframe:
        return self.structure.timeframe

    @property
    def analysis_start_utc(self) -> pd.Timestamp | None:
        return self.structure.analysis_start_utc

    @property
    def observed_until(self) -> pd.Timestamp:
        return self.structure.observed_until

    @property
    def atr_parity_status(self) -> str:
        return self.structure.atr_parity_status

    @property
    def config_hash(self) -> str:
        return self.settings.params_hash

    @property
    def all_problems(self) -> tuple[str, ...]:
        return self.structure.problems + self.problems

    @property
    def is_blocked(self) -> bool:
        return bool(self.all_problems)

    @property
    def bars_processed(self) -> int:
        return self.structure.bars_processed

    # -- filters --------------------------------------------------------------------------
    def direction_at(self, t: pd.Timestamp) -> DowTrend:
        """H1 Dow known at ``t`` (latest H1 bar closed at or before ``t``); NEUTRAL before."""
        if self.direction.is_blocked:
            return DowTrend.NEUTRAL
        i = self.direction.last_index_at(t)
        if i < 0 or i >= len(self.direction.states):
            return DowTrend.NEUTRAL
        return self.direction.states[i].trend

    def volatility_at(self, index: int) -> tuple[float, float]:
        """(ATR14, median ATR14) of processed M30 bar ``index`` (NaN when unknown)."""
        if not 0 <= index < len(self.atr):
            return math.nan, math.nan
        return float(self.atr[index]), float(self.atr_median[index])

    # -- states ---------------------------------------------------------------------------
    def state_at(self, t: pd.Timestamp, *, history: bool = False) -> TlV1EntryState:  # noqa: ARG002
        base = self.structure.state_at(t)
        if self.is_blocked:
            return TlV1EntryState(t, base.index, None, EntryStatus.BLOCKED)
        if base.bar is None:
            return TlV1EntryState(base.as_of, base.index, None, base.status)
        return TlV1EntryState(
            base.as_of, base.index, base.bar, base.status, direction=self.direction_at(base.as_of)
        )

    @property
    def state(self) -> TlV1EntryState:
        return self.state_at(self.observed_until)

    def structure_at(self, t: pd.Timestamp) -> RiskStructureView:
        return self.structure.structure_at(t)

    def detect_quote_touches(
        self,
        state: TlEntryState,
        observation: TouchObservation,
        decided: frozenset[str] = frozenset(),
    ) -> TlDetection:
        """TL2-019 realtime touches of the M30 structure (filters: ``TlV1RiskEngine``)."""
        if self.is_blocked:
            return TlDetection(())
        return self.structure.detect_quote_touches(state, observation, decided)

    # -- dashboard / persistence view -------------------------------------------------------
    def to_view(self, max_lines: int = 30) -> dict[str, Any]:
        view = self.structure.to_view(max_lines=max_lines)
        state = self.state if self.bars_processed else None
        atr = med = math.nan
        if state is not None and state.bar is not None:
            atr, med = self.volatility_at(state.index)

        def num(x: float) -> float | None:
            return x if math.isfinite(x) else None

        view["problems"] = list(self.all_problems)
        view["trendline_v1"] = {
            "rule_version": self.settings.rule_version,
            "config_hash": self.config_hash,
            "h1_dow": None if state is None else state.direction.value,
            "atr14": num(atr),
            "atr14_median_30d": num(med),
            "volatility_ok": bool(
                math.isfinite(atr) and math.isfinite(med) and atr >= self.settings.min_ratio * med
            ),
            "stop_atr_mult": self.settings.stop_atr_mult,
            "target_net_rr": self.settings.target_net_rr,
        }
        return view


def _assemble(
    series: CandleSeries,
    spec: SymbolSpecification,
    settings: TlV1Settings,
    start: pd.Timestamp,
    structure: TlRunResult,
    atr_parity_status: str,
) -> TlV1RunResult:
    problems: list[str] = []
    if series.timeframe is not settings.timeframe:
        problems.append(f"series_timeframe:{series.timeframe.value}")
    direction_settings = settings.direction_structure
    if problems:
        empty = np.empty(0)
        return TlV1RunResult(settings, structure, structure, empty, empty, tuple(problems))
    h1 = h1_from_m30(series)
    direction = analyze_tl(
        h1,
        spec,
        settings=direction_settings,
        analysis_start_utc=pd.Timestamp(start).ceil("1h"),
        atr_parity_status=atr_parity_status,
    )
    if direction.is_blocked:
        problems.extend(f"h1_direction:{p}" for p in direction.problems)
    atr_full = calculate_atr(series, settings.structure.atr_period).values
    median = atr_full.rolling(
        settings.median_window_bars, min_periods=settings.median_min_bars
    ).median()
    times = structure.open_times
    atr = atr_full.reindex(times).to_numpy(dtype="float64")
    med = median.reindex(times).to_numpy(dtype="float64")
    return TlV1RunResult(settings, structure, direction, atr, med, tuple(problems))


def analyze_tlv1(
    series: CandleSeries,
    spec: SymbolSpecification,
    *,
    settings: TlV1Settings,
    analysis_start_utc: pd.Timestamp,
    atr_parity_status: str = "UNVERIFIED",
    consumed: Mapping[str, pd.Timestamp] | None = None,
) -> TlV1RunResult:
    """Run Trendline V1 over the closed M30 bars of ``series`` from ``analysis_start_utc``."""
    structure = analyze_tl(
        series,
        spec,
        settings=settings.structure,
        analysis_start_utc=analysis_start_utc,
        atr_parity_status=atr_parity_status,
        consumed=consumed,
    )
    return _assemble(series, spec, settings, analysis_start_utc, structure, atr_parity_status)


def replay_tlv1_bar_touches(
    series: CandleSeries,
    spec: SymbolSpecification,
    *,
    settings: TlV1Settings,
    analysis_start_utc: pd.Timestamp,
    atr_parity_status: str = "UNVERIFIED",
) -> tuple[TlV1RunResult, tuple[TouchEvent, ...]]:
    """Closed-bar replay (backtest only): TL2 bar touches of the M30 structure, each touch
    consuming its approach whatever the filters decide (SIGNAL-002, frozen research model)."""
    replay = replay_tl_bar_touches(
        series,
        spec,
        settings=settings.structure,
        analysis_start_utc=analysis_start_utc,
        atr_parity_status=atr_parity_status,
    )
    run = _assemble(series, spec, settings, analysis_start_utc, replay.run, atr_parity_status)
    return run, replay.events
