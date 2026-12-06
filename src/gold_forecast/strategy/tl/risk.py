"""Risk assessment of trendline-strategy touches with the **unchanged** Risk Engine code.

DEC-STRAT-002 §7 (owner): SL / TP / R:R / risk limits are kept 100 %. This module adds no
formula: ``TlRiskEngine`` exposes the attributes the Risk Engine's ``_Assessment`` reads and
reuses its ``_validity`` (ATR / spread / precision / duplicate / band, RISK-008), its
``_prices`` (worst-case entry RISK-003, stop pivot RISK-001/015, buffer, rounding RISK-016,
4 ATR, obstacles RISK-005/009/011, targets RISK-006/012, costs RISK-007/014, net R:R
RISK-004, pre-entry RISK-017) and its ``finish`` (the same ``RiskPlan``). Only the
identification of the setup differs (an approach instead of an Entry candidate) and the Dow
alignment reads the strategy's own Dow (TL2-016).

Mapping (owner decisions, DEC-STRAT-002 / 003): structural pivots = the confirmed pivots
(TL2-021...024) with their **wick** price ("SL đặt ngay dưới râu" of the latest HL / LH,
RISK-015); Protected HL / LH = TL2-024; setup creation = arming of the approach (ATR14,
300-bar window and RISK-017 window start there, RISK-013 / RISK-018).

Take profit (owner, DEC-STRAT-004, TL2-025...028) replaces RISK-004 (2.0) / RISK-005 /
RISK-006 / RISK-011 / RISK-012 for M15: the target is the nearest old confirmed high (BUY) /
low (SELL) beyond the leg top - the most extreme body since the stop pivot ("không đặt tp ở
HH cũ") - in the RISK-009 window, at its body edge minus (BUY) / plus (SELL) 0.10 ATR14,
capped at net 4R; without such a zone the target is net 4R (TL2-028, owner: "vẫn ưu tiên RR
1:4"). The plan is VALID only with a net R:R of at least 3.0. Nothing between the entry and
the target is an obstacle any more.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from gold_forecast.market_data.models import CandleSeries, SymbolSpecification
from gold_forecast.strategy.entry.touch import TouchEvent
from gold_forecast.strategy.risk.engine import _Assessment
from gold_forecast.strategy.risk.models import (
    OpposingLevel,
    RejectReason,
    RiskPlan,
    StopReference,
    TargetRule,
)
from gold_forecast.strategy.risk.pricing import CostModel, PricePurpose, round_for, strictly_below
from gold_forecast.strategy.risk.settings import RiskSettings
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.tl.engine import TlRunResult
from gold_forecast.strategy.tl.models import Approach, DowTrend
from gold_forecast.strategy.trendline.filters import Side

_WANT = {Side.BUY: DowTrend.UP, Side.SELL: DowTrend.DOWN}


@dataclass(frozen=True)
class ZoneTarget:
    """Result of ``plan_zone_target`` (prices on the tick grid)."""

    zone: OpposingLevel | None
    tp_zone: float | None  # zone body -/+ offset, None without zone
    tp_max: float  # net ``max_r`` R price, rounded toward the entry
    tp: float
    rule: TargetRule


def plan_zone_target(
    side: Side,
    entry: float,
    stop: float,
    costs: CostModel,
    levels: tuple[OpposingLevel, ...],
    atr14: float,
    *,
    max_r: float,
    offset_atr_mult: float,
    tick_size: float,
) -> ZoneTarget:
    """M15 take profit. Implements TL2-026...028 (DEC-STRAT-004).

    ``levels`` = the zones beyond the leg top, nearest first (BUY: lowest body above it).
    1. ``TP_max`` = net ``max_r`` (4.0) R price, rounded toward the entry (RISK-016).
    2. No zone -> ``TP = TP_max`` (``TP_4R_NO_ZONE``).
    3. ``TP_zone = body - offset*ATR14`` (BUY) / ``body + offset*ATR14`` (SELL), rounded toward
       the entry; beyond ``TP_max`` -> ``TP = TP_max`` (``TP_4R_CAP``), else ``TP = TP_zone``
       (``TP_RESISTANCE_ZONE``). The net R:R >= 3.0 check is the caller's (TL2-025).
    """
    tp_max = round_for(
        side, PricePurpose.TARGET_CAP, costs.target_for_r(entry, stop, max_r), tick_size
    )
    if not levels:
        return ZoneTarget(None, None, tp_max, tp_max, TargetRule.TP_4R_NO_ZONE)
    zone = levels[0]
    offset = offset_atr_mult * atr14
    raw = zone.price - offset if side is Side.BUY else zone.price + offset
    tp_zone = round_for(side, PricePurpose.TARGET_CAP, raw, tick_size)
    if side is Side.BUY:
        capped = strictly_below(tp_max, tp_zone, tick_size)
    else:
        capped = strictly_below(tp_zone, tp_max, tick_size)
    if capped:
        return ZoneTarget(zone, tp_zone, tp_max, tp_max, TargetRule.TP_4R_CAP)
    return ZoneTarget(zone, tp_zone, tp_max, tp_zone, TargetRule.TP_RESISTANCE_ZONE)


class _EntryIdentity:
    """``config_hash`` the plan id / ``entry_config_hash`` carry (strategy parameters)."""

    def __init__(self, run: TlRunResult) -> None:
        self.config_hash = run.config_hash


class TlRiskEngine:
    """Risk plans of trendline touches; same plan for the same inputs (ENG-31)."""

    def __init__(
        self,
        *,
        run: TlRunResult,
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
        self._body_highs = self._body_lows = np.empty(0)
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
                o = work["open"].to_numpy(dtype="float64")
                c = work["close"].to_numpy(dtype="float64")
                self._body_highs, self._body_lows = np.maximum(o, c), np.minimum(o, c)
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
            protected_id=None,
        )
        usable = self._validity(ap, alerted)  # type: ignore[arg-type]
        if state.trend is not _WANT[t.side]:
            self.reject(RejectReason.DOW_NOT_ALIGNED, f"dow={state.trend.value}")
        if not usable:
            return
        self._prices(ap, idx)  # type: ignore[arg-type]

    def _min_net_rr(self) -> float:
        """TL2-025: net R:R of at least 3.0 at the target (no upper limit)."""
        return self.e._run.settings.target_min_net_rr

    def _targets(
        self,
        ref: Approach,  # type: ignore[override]
        entry: float,
        sl: float,
        basis: CostModel,
        atr: float,
        idx: int,
        stop: StopReference,
    ) -> float | None:
        """Take profit at the nearest old resistance (BUY) / support (SELL) zone, TL2-026/027.

        Leg top = the highest body high (BUY; SELL: lowest body low) of the closed bars from the
        stop pivot bar to the state bar ``idx`` (the old HH the trade expects to be broken).
        Zone = the confirmed HIGH (BUY) / LOW (SELL) pivot of the structure known at the setup
        creation (arming) whose pivot bar lies in the RISK-009 window ending at the creation bar
        and whose **body** is strictly beyond the leg top; the nearest one in price wins. The
        target itself is chosen by ``plan_zone_target`` (zone, capped at net 4R; no zone ->
        4R). No obstacle rule (RISK-005/011).
        """
        run, ts, tick, f = self.e._run, self.e._run.settings, self.tick, self.f
        buy = self.t.side is Side.BUY
        first_bar = max(0, stop.pivot_bar_index)
        if buy:
            leg_top = float(np.max(self.e._body_highs[first_bar : idx + 1]))
        else:
            leg_top = float(np.min(self.e._body_lows[first_bar : idx + 1]))
        kind = PivotKind.HIGH if buy else PivotKind.LOW
        creation = ref.armed_index
        window_start = creation - self.s.sr_lookback_h1_bars + 1
        levels = []
        for x in run.states[creation].sequence:
            body = x.swing.body_price
            if x.kind is not kind or not window_start <= x.swing.bar_index <= creation:
                continue
            if not (
                strictly_below(leg_top, body, tick) if buy else strictly_below(body, leg_top, tick)
            ):
                continue
            levels.append(
                OpposingLevel(
                    swing_id=x.swing.swing_id,
                    kind=x.kind,
                    label=x.label,
                    price=body,
                    pivot_bar_index=x.swing.bar_index,
                    confirmed_at=x.confirmed_at,
                )
            )
        levels.sort(key=lambda lv: (lv.price, lv.swing_id), reverse=not buy)
        target = plan_zone_target(
            self.t.side,
            entry,
            sl,
            basis,
            tuple(levels),
            atr,
            max_r=ts.target_max_net_rr,
            offset_atr_mult=ts.target_offset_atr_mult,
            tick_size=tick,
        )
        f.update(
            opposing_levels=tuple(levels),
            obstacles=(),
            tp_4r_price=target.tp_max,
            extension_level=target.zone,
            tp_ext_price=target.tp_zone,
            tp_price=target.tp,
            tp_rule=target.rule,
        )
        self.notes.append(f"leg_top={leg_top}")
        return target.tp
