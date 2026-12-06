"""SL / TP / Risk Engine V1.1 (Context 07): one ``RiskPlan`` per ``TouchEvent``.

Input (read only, never recomputed - ENG-13): the H1 ``EntryRunResult`` and the H1
``DowRunResult`` of the same anchored H1 ``CandleSeries``, the ``SymbolSpecification`` and a
``TouchEvent`` of the Entry touch layer. ``RiskEngine`` verifies once that the runs processed
exactly these bars (H1 hash chain against the Entry and Dow snapshots - fail closed, never
repaired) and then assesses touches with ``assess``; ``assess_risk`` is the one-shot form.

Order of one assessment (every applicable reason is collected; ``VALID`` = no reason):

1. touch / candidate consistency, touch read on the latest H1 bar closed before its price
   window (ENTRY-007), candidate still ACTIVE at the touch state (RISK-008);
2. reference member of a confluence = latest created (RISK-018); ATR14 frozen at its
   creation (RISK-013), live spread of the touch (RISK-007, RISK-013);
3. H1 and H4 Dow in the trade direction, Dow data READY (ENTRY-006, DOW-21, RISK-008);
4. ATR / spread / precision validity, duplicate setup, spread <= 0.15 ATR (RISK-008);
5. worst-case entry (RISK-003), stop pivot (RISK-001, RISK-015, SL-04), buffer (RISK-001),
   conservative rounding (RISK-016), stop beyond the band and <= 4 ATR (RISK-008);
6. opposing levels of the last 300 H1 bars as of creation (RISK-009), ``TP_2R`` and the
   obstacles up to it (RISK-005, RISK-011), target extension (RISK-006, RISK-012);
7. net R:R with the cost model (RISK-003, RISK-004, RISK-007, RISK-010, RISK-014);
8. SL / TP reached by a closed bar before the entry (ENTRY-005, RISK-017).

Structure is read at the touch state (``state_as_of`` = latest closed H1 bar, ENTRY-007), so
an assessment never uses later bars or pivots even when the runs cover more data (ENG-31).
The engine places no order, sends nothing and enables no alert (ARCH-001...008).
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import numpy as np
import pandas as pd

from gold_forecast.market_data.models import (
    EXECUTION_TIMEFRAMES,
    CandleSeries,
    SymbolSpecification,
    Timeframe,
)
from gold_forecast.strategy.dow.engine import DowRunResult
from gold_forecast.strategy.dow.models import DowStatus, TrendState
from gold_forecast.strategy.entry.engine import EntryRunResult
from gold_forecast.strategy.entry.models import CandidateStatus, EntryCandidate, EntryStatus
from gold_forecast.strategy.entry.touch import TouchEvent
from gold_forecast.strategy.entry.zones import PriceBasisError, executable_band
from gold_forecast.strategy.risk.levels import (
    find_obstacles,
    opposing_levels,
    plan_targets,
    resolve_stop_reference,
)
from gold_forecast.strategy.risk.models import (
    RejectReason,
    RiskPlan,
    RiskStatus,
    StopReference,
    plan_id,
)
from gold_forecast.strategy.risk.pre_entry import reached_before_entry
from gold_forecast.strategy.risk.pricing import (
    CostModel,
    PricePurpose,
    gross_rr,
    meets_ratio,
    round_for,
    sl_buffer,
    strictly_below,
    worst_entry,
)
from gold_forecast.strategy.risk.settings import RiskSettings
from gold_forecast.strategy.swing.equality import normalized_difference
from gold_forecast.strategy.swing.snapshot import chain_hash
from gold_forecast.strategy.trendline.filters import Side

_DIRECTION = {Side.BUY: TrendState.UP, Side.SELL: TrendState.DOWN}


def _input_problems(
    entry: EntryRunResult, dow: DowRunResult, series: CandleSeries, spec: SymbolSpecification
) -> list[str]:
    """Fail-closed checks that the runs belong to ``series`` (never repaired)."""
    problems: list[str] = []
    if entry.is_blocked:
        problems.append("entry_blocked")
    if dow.is_blocked:
        problems.append("dow_blocked")
    # DEC-M15-001: the execution timeframe of the Entry run (H1, or M15); same for all inputs
    exe = entry.timeframe if entry.timeframe in EXECUTION_TIMEFRAMES else Timeframe.H1
    tag = exe.value.lower()
    for name, tf in (
        ("entry", entry.timeframe),
        ("dow", dow.timeframe),
        ("series", series.timeframe),
    ):
        if tf is not exe:
            problems.append(f"{name}_not_{tag}:{tf.value}")
    symbols = {entry.symbol, dow.symbol, series.symbol, spec.symbol}
    if len(symbols) != 1:
        problems.append(f"symbol_mismatch:{sorted(symbols)}")
    if problems:
        return problems
    anchor = entry.analysis_start_utc
    if anchor is None or anchor != dow.analysis_start_utc:
        return ["analysis_anchor_mismatch"]
    ticks = {spec.trade_tick_size, entry.tick_size, dow.tick_size}
    if len(ticks) != 1:
        problems.append(f"tick_size_mismatch:{sorted(ticks)}")
    if entry.price_basis != spec.price_source.value:
        problems.append("price_basis_mismatch")
    work = series.frame.loc[anchor:]
    if not len(work) == entry.bars_processed == dow.bars_processed:
        problems.append(
            f"bars_processed_mismatch:series={len(work)},entry={entry.bars_processed},"
            f"dow={dow.bars_processed}"
        )
        return problems
    chain = chain_hash(work)
    for name, snap in (("entry", entry.snapshot), ("dow", dow.snapshot)):
        if snap is None or snap.chain != chain:
            problems.append(f"{name}_series_mismatch")
    # review R3 (Prompt #14): the Entry run must have been built from THIS Dow run (same Dow
    # and Swing parameters), not only from the same bars
    if entry.snapshot is not None:
        identity = entry.snapshot.identity()
        if identity.get("dow_params_hash") != dow.structure.config_hash:
            problems.append("entry_dow_params_mismatch")
        if identity.get("swing_params_hash") != dow.structure.swing_params_hash:
            problems.append("entry_swing_params_mismatch")
    return problems


def _reference_member(members: list[EntryCandidate]) -> EntryCandidate:
    """Latest created member; ties -> ENTRY-004 source order, then id. Implements RISK-018."""
    return sorted(members, key=lambda c: (-c.created_bar_index, c.source.order, c.candidate_id))[0]


class RiskEngine:
    """Risk assessment of touches against one verified set of H1 runs.

    Implements SL-04, TP-01...04, TP-06, RISK-001...018 (see module docstring). The engine is
    a pure function of its inputs: the same runs, settings and touch always give the same
    ``RiskPlan`` (replay / restart determinism, ENG-31); nothing is stored or sent.
    """

    def __init__(
        self,
        *,
        entry_run: EntryRunResult,
        dow_run: DowRunResult,
        h1_series: CandleSeries,
        spec: SymbolSpecification,
        settings: RiskSettings,
    ) -> None:
        self.settings = settings
        self._entry = entry_run
        self._dow = dow_run
        self._spec = spec
        self.input_problems: tuple[str, ...] = tuple(
            _input_problems(entry_run, dow_run, h1_series, spec)
        )
        self._open_times = pd.DatetimeIndex([])
        self._highs = self._lows = self._spreads = np.empty(0)
        if not self.input_problems:
            work = h1_series.frame.loc[entry_run.analysis_start_utc :]
            self._open_times = pd.DatetimeIndex(work.index)
            self._highs = work["high"].to_numpy(dtype="float64")
            self._lows = work["low"].to_numpy(dtype="float64")
            self._spreads = spec.bar_spreads(work)

    @property
    def is_blocked(self) -> bool:
        """True when the inputs could not be verified (every plan is then REJECTED)."""
        return bool(self.input_problems)

    def assess_many(
        self, touches: Iterable[TouchEvent], *, alerted: frozenset[str] = frozenset()
    ) -> tuple[RiskPlan, ...]:
        """``assess`` every touch (deterministic order = input order)."""
        return tuple(self.assess(t, alerted=alerted) for t in touches)

    def assess(self, touch: TouchEvent, *, alerted: frozenset[str] = frozenset()) -> RiskPlan:
        """Risk plan of ``touch``. Implements RISK-001...018, SL-04, TP-01...04, ENTRY-005.

        ``alerted``: setup identities already alerted by the Signal layer (``zone_id``,
        ``touch_event_id`` or candidate ids) - a match rejects as a duplicate (RISK-008).
        """
        a = _Assessment(self, touch)
        a.run(alerted)
        return a.finish()


class _Assessment:
    """Mutable draft of one plan (internal); ``finish`` freezes it into a ``RiskPlan``."""

    def __init__(self, engine: RiskEngine, touch: TouchEvent) -> None:
        self.e = engine
        self.t = touch
        self.s = engine.settings
        self.reasons: list[str] = []
        self.notes: list[str] = []
        tick = engine._spec.trade_tick_size
        self.f: dict[str, Any] = {
            "reference_candidate_id": None,
            "setup_created_at": None,
            "atr14": None,
            "protected_id": None,
            "stop": None,
            "sl_buffer": None,
            "sl_price_raw": None,
            "sl_price": None,
            "sl_distance": None,
            "sl_distance_atr": None,
            "spread_atr": None,
            "risk_gross": None,
            "risk_net": None,
            "risk_net_excl_fees": None,
            "opposing_levels": (),
            "obstacles": (),
            "tp_2r_price": None,
            "tp_4r_price": None,
            "extension_level": None,
            "tp_ext_price": None,
            "tp_price": None,
            "tp_rule": None,
            "reward_gross": None,
            "reward_net": None,
            "reward_net_excl_fees": None,
            "rr_gross": None,
            "rr_net": None,
            "rr_net_excl_fees": None,
            "pre_entry_hit": None,
            "pre_entry_hit_bar_time": None,
        }
        self.tick = tick

    def reject(self, reason: RejectReason, note: str | None = None) -> None:
        if reason.value not in self.reasons:
            self.reasons.append(reason.value)
        if note:
            self.notes.append(note)

    # -- steps ---------------------------------------------------------------------------
    def run(self, alerted: frozenset[str]) -> None:
        e, t = self.e, self.t
        if e.input_problems:
            for p in e.input_problems:
                self.reject(RejectReason.INPUTS_INCONSISTENT, p)
            return
        entry = e._entry
        if t.symbol != entry.symbol or t.timeframe is not entry.timeframe:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_symbol_or_timeframe_mismatch")
            return
        if t.price_basis != entry.price_basis:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_price_basis_mismatch")
            return
        if t.state_as_of > entry.observed_until:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_state_after_entry_run")
            return
        idx = entry.last_index_at(t.state_as_of)
        if idx < 0 or entry.close_time(idx) != t.state_as_of:
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_state_not_a_processed_bar")
            return
        # review R1 (Prompt #14, D-017 (i)): the touch must be read on the latest H1 bar closed
        # before its price window (ENTRY-007); a newer closed bar makes the state stale (RISK-008)
        latest = entry.last_index_at(t.window_start)
        if latest > idx:
            self.reject(
                RejectReason.STALE_TOUCH_STATE,
                f"state_bar={idx},latest_closed_bar_before_window={latest}",
            )
        members = self._members(idx)
        if members is None:
            return
        ref = _reference_member(members)
        self.f.update(
            reference_candidate_id=ref.candidate_id,
            setup_created_at=ref.created_at,
            atr14=ref.atr14,
            protected_id=ref.protected_id,
        )
        usable = self._validity(ref, alerted)
        self._alignment()
        if not usable:
            return
        self._prices(ref, idx)

    def _members(self, idx: int) -> list[EntryCandidate] | None:
        t, entry = self.t, self.e._entry
        members: list[EntryCandidate] = []
        for cid in t.candidate_ids:
            try:
                cand = entry.candidate(cid)
            except KeyError:
                self.reject(RejectReason.CANDIDATE_UNKNOWN, f"unknown_candidate:{cid}")
                continue
            try:
                version = cand.at(t.state_as_of)
            except ValueError as exc:  # corrupted candidate record: fail closed, never crash
                self.reject(RejectReason.INPUTS_INCONSISTENT, f"candidate_invalid:{cid}:{exc}")
                return None
            if version is None or version.status is not CandidateStatus.ACTIVE:
                self.reject(RejectReason.CANDIDATE_NOT_ACTIVE, f"not_active:{cid}")
            if cand.side is not t.side or cand.leg.leg_id != t.leg_id:
                self.reject(RejectReason.INPUTS_INCONSISTENT, f"member_side_or_leg_mismatch:{cid}")
            members.append(cand)
        if not members or RejectReason.CANDIDATE_UNKNOWN.value in self.reasons:
            return None
        return members

    def _validity(self, ref: EntryCandidate, alerted: frozenset[str]) -> bool:
        """ATR / spread / precision / band / duplicate checks (RISK-008). False = stop."""
        t, s, tick = self.t, self.s, self.tick
        usable = True
        atr = ref.atr14
        if not (atr is not None and math.isfinite(atr) and atr > 0):
            self.reject(RejectReason.ATR_INVALID)
            usable = False
        spread = t.spread_used
        if not (math.isfinite(spread) and spread >= 0):
            self.reject(RejectReason.SPREAD_INVALID)
            usable = False
        if ref.tick_size != tick:
            self.reject(RejectReason.PRECISION_INVALID, "candidate_tick_size_differs")
            usable = False
        if {t.zone_id, t.touch_event_id, *t.candidate_ids} & alerted:
            self.reject(RejectReason.DUPLICATE_SETUP)
        if not usable:
            return False
        try:
            low, high = executable_band(
                t.analysis_low, t.analysis_high, t.side, spread, t.price_basis
            )
        except (PriceBasisError, ValueError) as exc:
            self.reject(RejectReason.INPUTS_INCONSISTENT, f"touch_band_not_convertible:{exc}")
            return False
        if (
            normalized_difference(low, t.entry_low, tick) != 0.0
            or normalized_difference(high, t.entry_high, tick) != 0.0
        ):
            self.reject(RejectReason.INPUTS_INCONSISTENT, "touch_band_inconsistent")
            return False
        self.f["spread_atr"] = spread / atr
        if strictly_below(s.max_spread_atr * atr, spread, tick):
            self.reject(RejectReason.SPREAD_TOO_WIDE)
        return True

    def _alignment(self) -> None:
        """H1 and H4 Dow in the trade direction, data READY (ENTRY-006, DOW-21, RISK-008)."""
        t, want = self.t, _DIRECTION[self.t.side]
        state = self.e._entry.state_at(t.state_as_of, history=False)
        if state.status is not EntryStatus.READY:
            self.reject(RejectReason.STRUCTURE_UNAVAILABLE, f"entry_status:{state.status.value}")
        if state.h1_trend is not want or state.h4_trend is not want:
            self.reject(
                RejectReason.DOW_NOT_ALIGNED,
                f"h1={state.h1_trend.value},h4={getattr(state.h4_trend, 'value', None)}",
            )
        structure = self.e._dow.structure_at(t.state_as_of)
        if structure.status is not DowStatus.READY:
            self.reject(RejectReason.STRUCTURE_UNAVAILABLE, f"dow_status:{structure.status.value}")
        elif structure.trend_state is not want:
            self.reject(RejectReason.DOW_NOT_ALIGNED, f"dow={structure.trend_state.value}")

    def _prices(self, ref: EntryCandidate, idx: int) -> None:
        """Stop, targets, costs, R:R and the pre-entry check."""
        e, t, s, tick, f = self.e, self.t, self.s, self.tick, self.f
        side, atr, spread = t.side, ref.atr14, t.spread_used
        entry = worst_entry(side, t.entry_low, t.entry_high)  # RISK-003
        structure = e._dow.structure_at(t.state_as_of)
        stop = resolve_stop_reference(side, t.entry_low, t.entry_high, structure, tick)
        if stop is None:
            self.reject(RejectReason.NO_STOP_REFERENCE)
            return
        buffer = sl_buffer(
            atr,
            spread,
            tick,
            atr_mult=s.buffer_atr_mult,
            spread_mult=s.buffer_spread_mult,
            tick_mult=s.buffer_tick_mult,
        )
        raw = stop.price - buffer if side is Side.BUY else stop.price + buffer
        sl = round_for(side, PricePurpose.STOP, raw, tick)  # RISK-016
        distance = abs(entry - sl)
        f.update(
            stop=stop,
            sl_buffer=buffer,
            sl_price_raw=raw,
            sl_price=sl,
            sl_distance=distance,
            sl_distance_atr=distance / atr,
        )
        beyond = (
            strictly_below(sl, t.entry_low, tick)
            if side is Side.BUY
            else strictly_below(t.entry_high, sl, tick)
        )
        if not beyond:
            self.reject(RejectReason.SL_WRONG_SIDE)
            return
        if strictly_below(s.max_sl_atr * atr, distance, tick):
            self.reject(RejectReason.SL_TOO_FAR)
        fees = s.fees
        costs = CostModel(
            side,
            s.slippage_ticks_per_side * tick,
            None if fees is None else fees.entry_rate,
            None if fees is None else fees.exit_rate,
        )
        basis = costs if costs.complete else costs.without_fees()
        excl = costs.without_fees()
        f["risk_gross"] = entry - sl if side is Side.BUY else sl - entry
        if basis.risk(entry, sl) <= 0:
            self.reject(RejectReason.NON_POSITIVE_RISK)
            return
        tp = self._targets(ref, entry, sl, basis, atr, idx, stop)
        if tp is None:
            return
        on_side = (
            strictly_below(t.entry_high, tp, tick)
            if side is Side.BUY
            else strictly_below(tp, t.entry_low, tick)
        )
        if not on_side:
            self.reject(RejectReason.TP_WRONG_SIDE)
            return
        f["reward_gross"] = tp - entry if side is Side.BUY else entry - tp
        f["rr_gross"] = gross_rr(side, entry, sl, tp)
        risk_x, reward_x = excl.risk(entry, sl), excl.reward(entry, tp)
        f.update(
            risk_net_excl_fees=risk_x,
            reward_net_excl_fees=reward_x,
            rr_net_excl_fees=reward_x / risk_x,
        )
        if costs.complete:
            risk_n, reward_n = costs.risk(entry, sl), costs.reward(entry, tp)
            f.update(risk_net=risk_n, reward_net=reward_n, rr_net=reward_n / risk_n)
            if not meets_ratio(reward_n, risk_n, self._min_net_rr(), tick):
                self.reject(RejectReason.RR_BELOW_MIN)
        else:
            self.reject(RejectReason.COST_MODEL_INCOMPLETE, "fees_not_configured")
        reach = reached_before_entry(
            side,
            sl,
            tp,
            e._open_times,
            e._highs,
            e._lows,
            e._spreads,
            ref.created_bar_index + 1,
            idx,
            tick,
        )
        if reach is not None:
            f.update(pre_entry_hit=reach.hit, pre_entry_hit_bar_time=reach.bar_time)
            self.reject(RejectReason.SL_TP_REACHED_BEFORE_ENTRY)

    def _min_net_rr(self) -> float:
        """Minimum net R:R of a VALID plan (RISK-004: 2.0)."""
        return self.s.min_net_rr

    def _targets(
        self,
        ref: EntryCandidate,
        entry: float,
        sl: float,
        basis: CostModel,
        atr: float,
        idx: int,  # read by the M15 override (TL2-025...027)
        stop: StopReference,  # read by the M15 override
    ) -> float | None:
        """Take profit (RISK-005/006/009/011/012/016); ``None`` = no target, stop here."""
        e, t, s, tick, f = self.e, self.t, self.s, self.tick, self.f
        side = t.side
        creation = e._dow.structure_at(ref.created_at)
        levels = opposing_levels(
            side,
            creation,
            ref.created_bar_index,
            entry,
            lookback_bars=s.sr_lookback_h1_bars,
            tick_size=tick,
        )
        plan = plan_targets(
            side,
            entry,
            sl,
            basis,
            levels,
            atr,
            default_r=s.tp_default_r,
            max_r=s.tp_max_r,
            extension_min_r=s.tp_extension_min_r,
            offset_atr_mult=s.tp_offset_atr_mult,
            tick_size=tick,
        )
        obstacles = find_obstacles(side, levels, plan.tp_2r, tick)
        f.update(
            opposing_levels=levels,
            obstacles=obstacles,
            tp_2r_price=plan.tp_2r,
            tp_4r_price=plan.tp_4r,
            extension_level=plan.extension,
            tp_ext_price=plan.tp_ext,
            tp_price=plan.tp,
            tp_rule=plan.rule,
        )
        if obstacles:
            self.reject(RejectReason.OBSTACLE_BEFORE_2R)
        if plan.extension is not None and plan.tp == plan.tp_2r:
            self.notes.append("tp_extension_below_min_net_r")
        return plan.tp

    # -- result --------------------------------------------------------------------------
    def finish(self) -> RiskPlan:
        e, t, s = self.e, self.t, self.s
        fees = s.fees
        dow_hash = "" if e._dow.is_blocked else e._dow.structure.config_hash
        swing_hash = "" if e._dow.is_blocked else e._dow.structure.swing_params_hash
        return RiskPlan(
            plan_id=plan_id(
                t.touch_event_id, s.params_hash, e._entry.config_hash, dow_hash, swing_hash
            ),
            touch_event_id=t.touch_event_id,
            zone_id=t.zone_id,
            candidate_ids=t.candidate_ids,
            sources=tuple(src.value for src in t.sources),
            symbol=t.symbol,
            timeframe=t.timeframe,
            side=t.side,
            status=RiskStatus.REJECTED if self.reasons else RiskStatus.VALID,
            reject_reasons=tuple(self.reasons),
            notes=tuple(self.notes),
            computed_at=t.observed_at,
            structure_as_of=t.state_as_of,
            observation_kind=t.observation_kind.value,
            price_basis=t.price_basis,
            entry_low=t.entry_low,
            entry_high=t.entry_high,
            worst_entry=worst_entry(t.side, t.entry_low, t.entry_high),
            spread=t.spread_used,
            tick_size=self.tick,
            slippage_per_side=s.slippage_ticks_per_side * self.tick,
            fee_entry_rate=None if fees is None else fees.entry_rate,
            fee_exit_rate=None if fees is None else fees.exit_rate,
            cost_model_complete=s.cost_model_complete,
            rule_version=s.rule_version,
            algorithm_id=s.algorithm_id,
            risk_params_hash=s.params_hash,
            entry_config_hash=e._entry.config_hash,
            dow_config_hash=dow_hash,
            **self.f,
        )


def assess_risk(
    touch: TouchEvent,
    *,
    entry_run: EntryRunResult,
    dow_run: DowRunResult,
    h1_series: CandleSeries,
    spec: SymbolSpecification,
    settings: RiskSettings,
    alerted: frozenset[str] = frozenset(),
) -> RiskPlan:
    """One-shot risk plan of ``touch``. Implements RISK-001...018 (see ``RiskEngine``)."""
    engine = RiskEngine(
        entry_run=entry_run, dow_run=dow_run, h1_series=h1_series, spec=spec, settings=settings
    )
    return engine.assess(touch, alerted=alerted)
