"""Risk assessment of trendline-strategy touches with the **unchanged** Risk Engine code.

DEC-STRAT-002 §7 (owner): SL / TP / R:R / risk limits are kept 100 %. This module adds no
formula: ``TlRiskEngine`` exposes the attributes the Risk Engine's ``_Assessment`` reads and
reuses its ``_validity`` (ATR / spread / precision / duplicate / band, RISK-008), its
``_prices`` (worst-case entry RISK-003, stop pivot RISK-001/015, buffer, rounding RISK-016,
4 ATR, obstacles RISK-005/009/011, targets RISK-006/012, costs RISK-007/014, net R:R
RISK-004, pre-entry RISK-017) and its ``finish`` (the same ``RiskPlan``). Only the
identification of the setup differs (an approach instead of an Entry candidate) and the Dow
alignment reads the strategy's own Dow (TL2-016).

Mapping (owner decisions, DEC-STRAT-002): structural pivots = the swings of the Dow sequence
with their **wick** price ("SL đặt ngay dưới râu" of the latest HL / LH, RISK-015);
Protected HL / LH = TL2-006; setup creation = arming of the approach (ATR14, 300-bar window
and RISK-017 window start there, RISK-013 / RISK-018).
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from gold_forecast.market_data.models import CandleSeries, SymbolSpecification
from gold_forecast.strategy.dow.models import StructureLabel
from gold_forecast.strategy.entry.touch import TouchEvent
from gold_forecast.strategy.risk.engine import _Assessment
from gold_forecast.strategy.risk.levels import _beyond_zone
from gold_forecast.strategy.risk.models import RejectReason, RiskPlan, StopReference, StopSource
from gold_forecast.strategy.risk.settings import RiskSettings
from gold_forecast.strategy.tl.engine import TlMtfRunResult, TlRunResult
from gold_forecast.strategy.tl.models import DowTrend
from gold_forecast.strategy.trendline.filters import Side

_WANT = {Side.BUY: DowTrend.UP, Side.SELL: DowTrend.DOWN}


class _EntryIdentity:
    """``config_hash`` the plan id / ``entry_config_hash`` carry (strategy parameters)."""

    def __init__(self, run: TlRunResult) -> None:
        self.config_hash = run.config_hash


class TlRiskEngine:
    """Risk plans of trendline touches; same plan for the same inputs (ENG-31)."""

    def __init__(
        self,
        *,
        run: TlRunResult | TlMtfRunResult,
        series: CandleSeries,
        spec: SymbolSpecification,
        settings: RiskSettings,
    ) -> None:
        self.settings = settings
        self._spec = spec
        self._run = run
        self._dow = run  # structure_at / structure / is_blocked (risk.levels interface)
        self._entry = _EntryIdentity(run)
        problems = list(run.problems)
        if run.symbol != spec.symbol or series.symbol != spec.symbol:
            problems.append("symbol_mismatch")
        if run.tick_size != spec.trade_tick_size:
            problems.append("tick_size_mismatch")
        if series.timeframe is not run.timeframe:
            problems.append("series_timeframe_mismatch")
        self._open_times = pd.DatetimeIndex([])
        self._highs = self._lows = self._spreads = np.empty(0)
        if not problems and run.analysis_start_utc is not None:
            work = series.frame.loc[run.analysis_start_utc :]
            if len(work) < run.bars_processed or not pd.DatetimeIndex(
                work.index[: run.bars_processed]
            ).equals(run.open_times):
                problems.append("series_does_not_match_run")
            else:
                work = work.iloc[: run.bars_processed]
                self._open_times = pd.DatetimeIndex(work.index)
                self._highs = work["high"].to_numpy(dtype="float64")
                self._lows = work["low"].to_numpy(dtype="float64")
                self._spreads = spec.bar_spreads(work)
        self.input_problems: tuple[str, ...] = tuple(problems)

    @property
    def is_blocked(self) -> bool:
        return bool(self.input_problems)

    def assess_many(
        self, touches: Iterable[TouchEvent], *, alerted: frozenset[str] = frozenset()
    ) -> tuple[RiskPlan, ...]:
        return tuple(self.assess(t, alerted=alerted) for t in touches)

    def assess(self, touch: TouchEvent, *, alerted: frozenset[str] = frozenset()) -> RiskPlan:
        a = _TlAssessment(self, touch)
        a.run(alerted)
        return a.finish()


class _TlAssessment(_Assessment):
    """``_Assessment`` with the approach as reference member (formulas untouched)."""

    e: TlRiskEngine  # type: ignore[assignment]

    def run(self, alerted: frozenset[str]) -> None:
        e, t = self.e, self.t
        if e.input_problems:
            for p in e.input_problems:
                self.reject(RejectReason.INPUTS_INCONSISTENT, p)
            return
        run = e._run
        if t.symbol != run.symbol or t.timeframe is not run.timeframe:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_symbol_or_timeframe_mismatch")
            return
        if t.price_basis != run.price_basis:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_price_basis_mismatch")
            return
        if t.state_as_of > run.observed_until:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_state_after_run")
            return
        idx = run.last_index_at(t.state_as_of)
        if idx < 0 or idx >= run.bars_processed or run.close_time(idx) != t.state_as_of:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_state_not_a_processed_bar")
            return
        latest = run.last_index_at(t.window_start)
        if latest > idx:  # ENTRY-007 / RISK-008: a newer bar had closed before the touch
            self.reject(
                RejectReason.STALE_TOUCH_STATE,
                f"state_bar={idx},latest_closed_bar_before_window={latest}",
            )
        ap = run.approach(t.zone_id)
        if ap is None or tuple(t.candidate_ids) != (t.zone_id,):
            self.reject(RejectReason.CANDIDATE_UNKNOWN, f"unknown_approach:{t.zone_id}")
            return
        state = run.states[idx]
        if all(x.approach_id != ap.approach_id for x in state.approaches):
            self.reject(RejectReason.CANDIDATE_NOT_ACTIVE, f"not_active:{ap.approach_id}")
        if ap.side is not t.side or ap.line_id != t.leg_id:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "approach_side_or_line_mismatch")
        self.f.update(
            reference_candidate_id=ap.approach_id,
            setup_created_at=ap.armed_at,
            atr14=ap.atr14,
            protected_id=None if state.protected is None else state.protected.protected_id,
        )
        usable = self._validity(ap, alerted)  # type: ignore[arg-type]
        if state.trend is not _WANT[t.side]:
            self.reject(RejectReason.DOW_NOT_ALIGNED, f"dow={state.trend.value}")
        if isinstance(run, TlMtfRunResult):
            dir_trend = run.direction_trend_at(t.state_as_of)
            if dir_trend is not _WANT[t.side]:
                self.reject(RejectReason.DOW_NOT_ALIGNED, f"direction_dow={dir_trend.value}")
        if not usable:
            return
        self._prices(ap, idx)  # type: ignore[arg-type]

    def _resolve_stop(self, ref, structure) -> StopReference | None:  # noqa: ANN001
        """SL uses the wick (Low/High) of the active Trendline endpoint (section 10)."""
        line = self.e._run.line(ref.line_id)
        ep = line.endpoint
        side = self.t.side
        if not _beyond_zone(side, ep.wick_price, self.t.entry_low, self.t.entry_high, self.tick):
            return None
        return StopReference(
            source=StopSource.STRUCTURAL,
            swing_id=ep.swing_id,
            kind=ep.kind,
            label=StructureLabel.HL if side is Side.BUY else StructureLabel.LH,
            price=ep.wick_price,
            pivot_time=ep.pivot_time,
            pivot_bar_index=ep.bar_index,
            confirmed_at=ep.confirmed_at,
            protected_id=None,
        )
