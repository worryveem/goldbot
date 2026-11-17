"""Dow Structure Engine: Dow FSM on confirmed Structural swings, one (symbol, timeframe) per run.

Input: the ``CandleSeries`` (closed, UTC, validated - Market Data Engine) and the
``SwingRunResult`` the Swing Engine produced **from the same series** (Context 03). The
engine never talks to MetaTrader 5, never recomputes swings and never writes files except
through the explicit snapshot helpers (ENG-12, ARCH-001). H1 and H4 are separate runs
with separate state (TECHNICAL_SPEC §6.1).

Processing (one code path for batch, incremental replay and live - SWING-014, ENG-33):

1. Input checks (fail closed): a blocked Swing run, a missing anchor, a Swing result that
   did not process exactly the bars of ``series`` (stale pivots or pivots from a longer
   series), or pivots that break the Swing contract (level, alternation, one pivot per bar,
   bar times / prices not matching the series, other swing parameters) -> ``BLOCKED`` with
   trend ``UNDETERMINED`` and no structure (DOW-20, SWING-020).
2. Only **Structural** pivots confirmed at or before the series' ``as_of`` are used
   (SWING-012, SWING-013); MINOR pivots and pending candidates are never read.
3. Resume: a ``DowSnapshot`` is accepted only if its identity matches, the processed bars
   still hash to its chain and the pivots it consumed are unchanged; otherwise
   ``BLOCKED`` (history changed: no silent re-derivation, no repaint - ENG-32).
4. Bars from the anchor are processed in order; each bar's Structural pivot (at most one,
   SWING-010) and close go through ``DowMachine`` (DOW-21 ordering, D-014 same-bar order).

Data status mirrors the Swing status (READY / WARMING_UP / PAUSED); only READY data with an
UP / DOWN trend is a usable direction (``MarketStructure.direction_available``). Live alerts
also need ATR parity (SWING-017) - currently UNVERIFIED.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field

import pandas as pd

from gold_forecast.market_data.manifest import AtrParityStatus
from gold_forecast.market_data.models import CandleSeries, Timeframe, require_utc
from gold_forecast.strategy.dow.fsm import DowBar, DowMachine, FsmState
from gold_forecast.strategy.dow.models import (
    DowStatus,
    Impulse,
    LabeledSwing,
    MarketStructure,
    ProtectedRole,
    ProtectedStatus,
    ProtectedSwing,
    StructureEvent,
    TrendState,
)
from gold_forecast.strategy.dow.reaction import evaluate_reaction
from gold_forecast.strategy.dow.settings import DowSettings
from gold_forecast.strategy.dow.snapshot import DowSnapshot
from gold_forecast.strategy.swing.engine import SwingRunResult
from gold_forecast.strategy.swing.models import (
    EventKind,
    PivotKind,
    SwingLevel,
    SwingPivot,
    SwingStatus,
)
from gold_forecast.strategy.swing.settings import SwingSettings
from gold_forecast.strategy.swing.snapshot import CHAIN_SEED, chain_hash

_STATUS = {
    SwingStatus.READY: DowStatus.READY,
    SwingStatus.WARMING_UP: DowStatus.WARMING_UP,
    SwingStatus.PAUSED: DowStatus.PAUSED,
}


@dataclass(frozen=True)
class _Bars:
    """Bar arrays of the anchored window (index = bar index from the anchor)."""

    open_times: tuple[pd.Timestamp, ...]
    close_times: tuple[pd.Timestamp, ...]
    highs: tuple[float, ...]
    lows: tuple[float, ...]
    closes: tuple[float, ...]
    paused: frozenset[int]

    def last_index_at(self, as_of: pd.Timestamp) -> int:
        """Index of the last bar closed at ``as_of`` (-1 if none)."""
        return bisect.bisect_right(self.close_times, as_of) - 1


_NO_BARS = _Bars((), (), (), (), (), frozenset())


@dataclass(frozen=True)
class DowRunResult:
    """Output of one Dow run for one (symbol, timeframe).

    ``structure`` is the ``MarketStructure`` at the last processed bar. ``labeled_swings``,
    ``protected_swings`` (latest version of every record) and ``events`` are the complete,
    append-only history; ``structure_at(T)`` replays them as they were at ``T``. When
    ``status`` is ``BLOCKED`` the structure is empty (trend ``UNDETERMINED``), ``reasons``
    say why and ``snapshot`` is the unchanged input snapshot.
    """

    symbol: str
    timeframe: Timeframe
    status: DowStatus
    reasons: tuple[str, ...]
    notes: tuple[str, ...]
    analysis_start_utc: pd.Timestamp | None
    observed_until: pd.Timestamp
    warmup_bars: int
    bars_processed: int
    structure: MarketStructure
    labeled_swings: tuple[LabeledSwing, ...]
    protected_swings: tuple[ProtectedSwing, ...]
    events: tuple[StructureEvent, ...]
    swing_status: SwingStatus
    atr_parity_status: str
    tick_size: float
    snapshot: DowSnapshot | None
    _settings: DowSettings = field(repr=False, compare=False)
    _swing_params_hash: str = field(repr=False, compare=False)
    _bars: _Bars = field(repr=False, compare=False, default=_NO_BARS)

    @property
    def is_blocked(self) -> bool:
        """True when the input could not be verified (fail closed)."""
        return self.status is DowStatus.BLOCKED

    @property
    def trend_state(self) -> TrendState:
        """Trend state at the last processed bar."""
        return self.structure.trend_state

    @property
    def direction_available(self) -> bool:
        """READY data and a confirmed UP / DOWN trend (see ``MarketStructure``)."""
        return self.structure.direction_available

    @property
    def live_alerts_allowed(self) -> bool:
        """``direction_available`` and a passed ATR parity test (SWING-017); False today."""
        return self.direction_available and self.atr_parity_status == AtrParityStatus.PASSED.value

    @property
    def protected_hl(self) -> ProtectedSwing | None:
        """Latest protected HL record at the last bar (check ``status``)."""
        return self.structure.protected_hl

    @property
    def protected_lh(self) -> ProtectedSwing | None:
        """Latest protected LH record at the last bar (check ``status``)."""
        return self.structure.protected_lh

    def state_history(self) -> tuple[StructureEvent, ...]:
        """All state-changing events (transition history with reasons and evidence)."""
        return tuple(e for e in self.events if e.kind.changes_state)

    def structure_at(self, as_of: pd.Timestamp) -> MarketStructure:
        """The structure exactly as it was at ``as_of`` (ENG-31, DATA_CONTRACTS §10).

        Uses only bars closed, pivots confirmed and events produced at or before
        ``as_of``; equal to the structure of a run on the series truncated at ``as_of``.
        ``as_of`` later than the last processed bar is refused (that future is unknown).
        """
        t = require_utc(as_of, "as_of")
        if self.is_blocked:
            return self.structure
        if t > self.observed_until:
            raise ValueError(
                f"{self.symbol} {self.timeframe.value} was observed only up to "
                f"{self.observed_until}; cannot view {t} (no look-ahead)"
            )
        if t >= self._bars.close_times[-1]:
            return self.structure
        last = self._bars.last_index_at(t)
        if last in self._bars.paused:
            status = DowStatus.PAUSED
        elif last + 1 < self.warmup_bars:
            status = DowStatus.WARMING_UP
        else:
            status = DowStatus.READY
        return _build_structure(
            symbol=self.symbol,
            timeframe=self.timeframe,
            as_of=self._bars.close_times[last] if last >= 0 else t,
            analysis_start_utc=self.analysis_start_utc,
            status=status,
            labeled=self.labeled_swings,
            protected=self.protected_swings,
            events=self.events,
            bars=self._bars,
            last_index=last,
            warmup_bars=self.warmup_bars,
            tick_size=self.tick_size,
            settings=self._settings,
            swing_params_hash=self._swing_params_hash,
        )


def _build_structure(
    *,
    symbol: str,
    timeframe: Timeframe,
    as_of: pd.Timestamp,
    analysis_start_utc: pd.Timestamp | None,
    status: DowStatus,
    labeled: tuple[LabeledSwing, ...],
    protected: tuple[ProtectedSwing, ...],
    events: tuple[StructureEvent, ...],
    bars: _Bars,
    last_index: int,
    warmup_bars: int,
    tick_size: float,
    settings: DowSettings,
    swing_params_hash: str,
    reasons: tuple[str, ...] = (),
) -> MarketStructure:
    """Assemble the ``MarketStructure`` at ``as_of`` from the append-only history."""
    swings = tuple(s for s in labeled if s.labeled_at <= as_of)
    evts = tuple(e for e in events if e.event_time <= as_of)
    changes = [e for e in evts if e.kind.changes_state]
    trend = changes[-1].state_after if changes else TrendState.UNDETERMINED
    since = changes[-1].event_time if changes else None
    transition_from = trigger = None
    if trend is TrendState.TRANSITION:
        transition_from, trigger = changes[-1].state_before, changes[-1].event_id

    latest: dict[ProtectedRole, ProtectedSwing] = {}
    for record in protected:
        version = record.at(as_of)
        if version is not None:
            latest[record.role] = version  # records are in designation order
    latest_high = next((s for s in reversed(swings) if s.kind is PivotKind.HIGH), None)
    latest_low = next((s for s in reversed(swings) if s.kind is PivotKind.LOW), None)

    impulse = reaction = None
    if trend.is_directional:
        end = latest_high if trend is TrendState.UP else latest_low
        position = swings.index(end) if end is not None else -1
        if position >= 1:
            start = swings[position - 1]
            impulse = Impulse(
                direction=trend,
                start_swing_id=start.swing_id,
                end_swing_id=end.swing_id,  # type: ignore[union-attr]
                start_price=start.price,
                end_price=end.price,  # type: ignore[union-attr]
                start_pivot_bar_index=start.pivot_bar_index,
                end_pivot_bar_index=end.pivot_bar_index,  # type: ignore[union-attr]
                available_at=end.labeled_at,  # type: ignore[union-attr]
            )
            reaction = evaluate_reaction(
                impulse,
                bar_times=bars.open_times,
                highs=bars.highs,
                lows=bars.lows,
                closes=bars.closes,
                to_index=last_index,
                as_of=as_of,
                tick_size=tick_size,
                fractions=settings.reaction_reference,
            )
    return MarketStructure(
        symbol=symbol,
        timeframe=timeframe,
        as_of=as_of,
        analysis_start_utc=analysis_start_utc,
        status=status,
        reasons=reasons,
        trend_state=trend,
        state_since=since,
        transition_from=transition_from,
        transition_trigger_event_id=trigger,
        labeled_swings=swings,
        protected_hl=latest.get(ProtectedRole.PROTECTED_HL),
        protected_lh=latest.get(ProtectedRole.PROTECTED_LH),
        latest_high=latest_high,
        latest_low=latest_low,
        latest_impulse=impulse,
        secondary_reaction=reaction,
        events=evts,
        bars_processed=last_index + 1,
        warmup_bars=warmup_bars,
        rule_version=settings.rule_version,
        config_hash=settings.params_hash,
        swing_params_hash=swing_params_hash,
    )


class DowEngine:
    """Stateful wrapper for incremental runs: ``update`` processes only bars it has not seen.

    ``update(series, swing_result)`` must receive the Swing result computed from the same
    ``series`` (same bars). Calling it again with the same data adds nothing; a batch run
    is ``DowEngine(...).update(...)`` without a snapshot and equals the bar-by-bar replay
    (SWING-014, ENG-31).
    """

    def __init__(
        self,
        *,
        settings: DowSettings,
        swing_settings: SwingSettings,
        snapshot: DowSnapshot | None = None,
    ) -> None:
        self.settings = settings
        self.swing_settings = swing_settings
        self._snapshot = snapshot

    @property
    def snapshot(self) -> DowSnapshot | None:
        """Latest valid checkpoint (unchanged by a blocked run)."""
        return self._snapshot

    def _identity(self, series: CandleSeries, anchor: pd.Timestamp, tick: float) -> dict:
        return {
            "symbol": series.symbol,
            "timeframe": series.timeframe.value,
            "analysis_start_utc": require_utc(anchor).isoformat(),
            "algorithm_id": self.settings.algorithm_id,
            "params_hash": self.settings.params_hash,
            "swing_params_hash": self.swing_settings.params_hash,
            "tick_size": tick,
        }

    def _blocked(
        self,
        series: CandleSeries,
        swing: SwingRunResult,
        *reasons: str,
        notes: tuple[str, ...] = (),
    ) -> DowRunResult:
        structure = MarketStructure(
            symbol=series.symbol,
            timeframe=series.timeframe,
            as_of=series.as_of,
            analysis_start_utc=swing.analysis_start_utc,
            status=DowStatus.BLOCKED,
            reasons=reasons,
            trend_state=TrendState.UNDETERMINED,  # DOW-20: unverifiable -> UNDETERMINED
            state_since=None,
            transition_from=None,
            transition_trigger_event_id=None,
            labeled_swings=(),
            protected_hl=None,
            protected_lh=None,
            latest_high=None,
            latest_low=None,
            latest_impulse=None,
            secondary_reaction=None,
            events=(),
            bars_processed=0,
            warmup_bars=swing.warmup_bars,
            rule_version=self.settings.rule_version,
            config_hash=self.settings.params_hash,
            swing_params_hash=self.swing_settings.params_hash,
        )
        return DowRunResult(
            symbol=series.symbol,
            timeframe=series.timeframe,
            status=DowStatus.BLOCKED,
            reasons=reasons,
            notes=notes,
            analysis_start_utc=swing.analysis_start_utc,
            observed_until=series.as_of,
            warmup_bars=swing.warmup_bars,
            bars_processed=0,
            structure=structure,
            labeled_swings=(),
            protected_swings=(),
            events=(),
            swing_status=swing.status,
            atr_parity_status=swing.atr_parity_status,
            tick_size=swing.tick_size,
            snapshot=self._snapshot,
            _settings=self.settings,
            _swing_params_hash=self.swing_settings.params_hash,
        )

    def _pivot_violations(
        self, pivots: tuple[SwingPivot, ...], work: pd.DataFrame, series: CandleSeries
    ) -> list[str]:
        """Swing contract checks on the Structural pivots (fail closed on any violation)."""
        out: list[str] = []
        n, tf = len(work), series.timeframe
        index_ns = pd.DatetimeIndex(work.index).as_unit("ns").asi8  # int lookups, not pandas
        highs = work["high"].to_numpy(dtype="float64")
        lows = work["low"].to_numpy(dtype="float64")
        last_conf = -1
        for pos, p in enumerate(pivots):
            where = f"pivot {pos} ({p.swing_id})"
            if p.level is not SwingLevel.STRUCTURAL:
                out.append(f"{where}: level {p.level} is not STRUCTURAL (SWING-013)")
            if (p.symbol, p.timeframe) != (series.symbol, tf):
                out.append(f"{where}: belongs to {p.symbol} {p.timeframe.value}")
            if p.sequence != pos:
                out.append(f"{where}: sequence {p.sequence} != position {pos}")
            if pos and pivots[pos - 1].kind is p.kind:
                out.append(f"{where}: two consecutive {p.kind} pivots (SWING-006)")
            if p.params_hash != self.swing_settings.params_hash:
                out.append(f"{where}: swing params {p.params_hash} differ from the settings")
            if p.confirmation_bar_index <= last_conf:
                out.append(f"{where}: not after the previous confirmation (SWING-010/018)")
            last_conf = p.confirmation_bar_index
            if not 0 <= p.pivot_bar_index < p.confirmation_bar_index < n:
                out.append(f"{where}: bar indices outside the processed window")
                continue
            if index_ns[p.confirmation_bar_index] != p.confirmation_bar_time.value:
                out.append(f"{where}: confirmation bar time does not match the series")
            if p.confirmed_time != p.confirmation_bar_time + tf.duration:
                out.append(f"{where}: confirmed_time is not the confirmation bar close")
            if index_ns[p.pivot_bar_index] != p.pivot_time.value:
                out.append(f"{where}: pivot bar time does not match the series")
            bar_price = (
                highs[p.pivot_bar_index] if p.kind is PivotKind.HIGH else lows[p.pivot_bar_index]
            )
            if p.price != bar_price:
                out.append(f"{where}: price {p.price} is not the bar's real High/Low (SWING-004)")
        return out

    def update(self, series: CandleSeries, swing_result: SwingRunResult) -> DowRunResult:
        """Process the bars of ``series`` not yet processed.

        Implements DOW-01...06, DOW-11...22 (via ``DowMachine``), DOW-20 (anchor from the
        manifest through the Swing run; absent or unverifiable -> UNDETERMINED, no signal)
        and SWING-012 / SWING-013 (only confirmed Structural pivots, from their
        confirmation on).
        """
        swing = swing_result
        if swing.is_blocked:
            return self._blocked(
                series, swing, "swing_blocked", *(f"swing:{r}" for r in swing.reasons)
            )
        reasons = []
        if (swing.symbol, swing.timeframe) != (series.symbol, series.timeframe):
            reasons.append("swing_series_identity_mismatch")
        anchor = swing.analysis_start_utc
        if anchor is None:
            reasons.append("analysis_start_missing")
        elif anchor not in series.frame.index:
            reasons.append("anchor_not_in_data")
        if reasons:
            return self._blocked(series, swing, *reasons)
        assert anchor is not None
        work = series.frame.loc[anchor:]
        n = len(work)
        if swing.bars_processed != n or swing.last_bar_time != work.index[-1]:
            return self._blocked(
                series,
                swing,
                "swing_series_mismatch",
                notes=(
                    f"swing processed {swing.bars_processed} bar(s) to {swing.last_bar_time}; "
                    f"series has {n} bar(s) to {work.index[-1]}",
                ),
            )
        # Every Structural pivot of the run is validated: a pivot confirmed after the last
        # processed bar is corrupted input and must not be dropped silently (review R1).
        pivots = swing.structural.pivots
        violations = self._pivot_violations(pivots, work, series)
        if violations:
            return self._blocked(
                series, swing, "swing_contract_violation", notes=tuple(violations[:10])
            )
        tick = swing.tick_size
        identity = self._identity(series, anchor, tick)

        snap = self._snapshot
        start, chain = 0, CHAIN_SEED
        machine_kwargs: dict = {}
        if snap is not None:
            if snap.identity() != identity:
                return self._blocked(series, swing, "snapshot_identity_mismatch")
            last = snap.last_bar_index
            if last >= n:
                return self._blocked(series, swing, "snapshot_ahead_of_data")
            if work.index[last] != snap.last_bar_time or chain_hash(work.iloc[: last + 1]) != (
                snap.chain
            ):
                return self._blocked(series, swing, "history_changed_since_snapshot")
            consumed = tuple(p for p in pivots if p.confirmation_bar_index <= last)
            # swing_id is keyed on pivot_time only: compare the full pivot content so a
            # pivot whose price or confirmation moved is caught too (ENG-32).
            if tuple(_pivot_key(p) for p in consumed) != tuple(
                (s.swing_id, s.kind, s.price, s.pivot_bar_index, s.confirmation_bar_index)
                for s in snap.labeled
            ):
                return self._blocked(series, swing, "swing_pivots_changed_since_snapshot")
            problems = snapshot_problems(snap)
            if problems:
                return self._blocked(
                    series, swing, "snapshot_inconsistent", notes=tuple(problems[:10])
                )
            start, chain = last + 1, snap.chain
            machine_kwargs = {
                "state": snap.state,
                "pivots": consumed,
                "labeled": snap.labeled,
                "protected": snap.protected,
                "events": snap.events,
            }
        try:
            machine = DowMachine(
                symbol=series.symbol,
                timeframe=series.timeframe,
                tick_size=tick,
                settings=self.settings,
                swing_settings=self.swing_settings,
                **machine_kwargs,
            )
        except ValueError as exc:  # defensive: snapshot_problems should catch these first
            return self._blocked(series, swing, "snapshot_inconsistent", notes=(str(exc),))

        tf = series.timeframe
        open_times = tuple(pd.DatetimeIndex(work.index))
        close_times = tuple(pd.DatetimeIndex(work.index) + tf.duration)
        highs = tuple(float(v) for v in work["high"].to_numpy(dtype="float64"))
        lows = tuple(float(v) for v in work["low"].to_numpy(dtype="float64"))
        closes = tuple(float(v) for v in work["close"].to_numpy(dtype="float64"))
        by_bar = {p.confirmation_bar_index: p for p in pivots if p.confirmation_bar_index >= start}
        for i in range(start, n):
            machine.process_bar(
                DowBar(i, open_times[i], close_times[i], highs[i], lows[i], closes[i]),
                by_bar.get(i),
            )
        if start < n:
            chain = chain_hash(work.iloc[start:], seed=chain)

        labeled = tuple(machine.labeled)
        protected = tuple(machine.protected.values())
        events = tuple(machine.events)
        new_snapshot = DowSnapshot(
            symbol=series.symbol,
            timeframe=tf,
            analysis_start_utc=anchor,
            algorithm_id=self.settings.algorithm_id,
            params_hash=self.settings.params_hash,
            swing_params_hash=self.swing_settings.params_hash,
            tick_size=tick,
            last_bar_time=work.index[-1],
            last_bar_index=n - 1,
            chain=chain,
            state=machine.state,
            consumed_swing_ids=tuple(s.swing_id for s in labeled),
            labeled=labeled,
            protected=protected,
            events=events,
        )
        self._snapshot = new_snapshot
        paused = frozenset(
            e.bar_index for e in swing.structural.events if e.kind is EventKind.ATR_PAUSED
        )
        bars = _Bars(open_times, close_times, highs, lows, closes, paused)
        status = _STATUS[swing.status]
        structure = _build_structure(
            symbol=series.symbol,
            timeframe=tf,
            as_of=close_times[-1],
            analysis_start_utc=anchor,
            status=status,
            labeled=labeled,
            protected=protected,
            events=events,
            bars=bars,
            last_index=n - 1,
            warmup_bars=swing.warmup_bars,
            tick_size=tick,
            settings=self.settings,
            swing_params_hash=self.swing_settings.params_hash,
        )
        _check_state(structure, machine.state)
        notes = tuple(f"swing:{note}" for note in swing.notes)
        return DowRunResult(
            symbol=series.symbol,
            timeframe=tf,
            status=status,
            reasons=(),
            notes=notes,
            analysis_start_utc=anchor,
            observed_until=series.as_of,
            warmup_bars=swing.warmup_bars,
            bars_processed=n,
            structure=structure,
            labeled_swings=labeled,
            protected_swings=protected,
            events=events,
            swing_status=swing.status,
            atr_parity_status=swing.atr_parity_status,
            tick_size=tick,
            snapshot=new_snapshot,
            _settings=self.settings,
            _swing_params_hash=self.swing_settings.params_hash,
            _bars=bars,
        )


def snapshot_problems(snap: DowSnapshot) -> list[str]:
    """Internal consistency of a checkpoint (review R2): state, events and records agree.

    A snapshot with a valid identity and hash chain can still be corrupted (edited file,
    partial write of an older version). Resuming from it would either crash or continue
    from a state the event log does not support, so the engine refuses (fail closed).
    """
    out: list[str] = []
    changes = [e for e in snap.events if e.kind.changes_state]
    trend = changes[-1].state_after if changes else TrendState.UNDETERMINED
    since = changes[-1].event_time if changes else None
    st = snap.state
    if st.trend is not trend or st.state_since != since:
        out.append(f"state {st.trend}/{st.state_since} != event log {trend}/{since}")
    if trend is TrendState.TRANSITION and (
        st.transition_from is not changes[-1].state_before
        or st.trigger_event_id != changes[-1].event_id
        or st.break_bar_index != changes[-1].bar_index
    ):
        out.append("transition fields do not match the logged break")
    active = [p for p in snap.protected if p.status is ProtectedStatus.ACTIVE]
    expected_role = {
        TrendState.UP: ProtectedRole.PROTECTED_HL,
        TrendState.DOWN: ProtectedRole.PROTECTED_LH,
    }.get(trend)
    if expected_role is None:
        if active or st.active_protection_id is not None:
            out.append(f"{trend} must have no active protection")
    elif (
        len(active) != 1
        or active[0].role is not expected_role
        or active[0].protected_id != st.active_protection_id
    ):
        out.append(f"{trend} must have exactly one active {expected_role}")
    labeled_ids = {s.swing_id for s in snap.labeled}
    for record in snap.protected:
        if record.swing_id not in labeled_ids or record.led_to_swing_id not in labeled_ids:
            out.append(f"protected {record.protected_id} refers to unknown swings")
    if [s.sequence for s in snap.labeled] != list(range(len(snap.labeled))):
        out.append("labeled swings are not in confirmation order")
    if any(e.bar_index > snap.last_bar_index for e in snap.events) or any(
        s.confirmation_bar_index > snap.last_bar_index for s in snap.labeled
    ):
        out.append("events or swings beyond the last processed bar")
    keys = [(e.bar_index, e.ordinal) for e in snap.events]
    if keys != sorted(keys) or len(set(keys)) != len(keys):
        out.append("events are not in availability order")
    return out


def _pivot_key(p: SwingPivot) -> tuple:
    """Content of a consumed pivot that a resume must find unchanged."""
    return (p.swing_id, p.kind, p.price, p.pivot_bar_index, p.confirmation_bar_index)


def _check_state(structure: MarketStructure, state: FsmState) -> None:
    """The structure rebuilt from the event log must agree with the machine state."""
    active = structure.active_protection
    if (
        structure.trend_state is not state.trend
        or structure.state_since != state.state_since
        or structure.transition_from is not state.transition_from
        or (active.protected_id if active else None) != state.active_protection_id
    ):
        raise AssertionError("Dow event log and machine state disagree")


def analyze_dow(
    series: CandleSeries,
    swing_result: SwingRunResult,
    *,
    settings: DowSettings,
    swing_settings: SwingSettings,
) -> DowRunResult:
    """Batch Dow run from the anchor (no snapshot). Implements DOW-21 / SWING-014."""
    engine = DowEngine(settings=settings, swing_settings=swing_settings)
    return engine.update(series, swing_result)
