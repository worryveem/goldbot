"""Trendline Engine: versioned trendlines from confirmed Structural swings, one (symbol, timeframe).

Input: the ``CandleSeries`` (closed, UTC, validated - Market Data Engine), the
``SwingRunResult`` computed from that series (Context 03) and the ``DowRunResult`` computed
from both (Context 04). The engine never talks to MetaTrader 5, never recomputes swings or
Dow (TL-02), never changes the Dow state (DOW-22) and writes files only through the explicit
snapshot helpers (ENG-12, ARCH-001). H1 and H4 are separate runs with separate state.

Processing (one code path for batch, incremental replay and live - SWING-014, ENG-33):

1. Input checks (fail closed): blocked Swing or Dow run, identity / anchor mismatch, a Swing
   or Dow result that did not process exactly the bars of ``series``, Dow labeled swings that
   are not the Structural pivots of the Swing run, or a Dow hash chain that does not match
   the series -> ``BLOCKED``, no line is published.
2. Anchors come only from the Dow ``labeled_swings`` (= confirmed Structural pivots with their
   DOW-11 label), each from its confirmation bar on (TL-01, TL-06, TREND-001, SWING-012).
   The Dow trend after each bar is read from the Dow state-change events.
3. Resume: a ``TrendlineSnapshot`` is accepted only if its identity matches, the processed
   bars still hash to its chain, and the labeled swings and Dow state changes it consumed are
   unchanged; otherwise ``BLOCKED`` (no silent re-derivation, no repaint - ENG-32).
4. Bars from the anchor are processed in order by ``TrendlineMachine`` (D-015 bar order).

Data status mirrors the Dow status (READY / WARMING_UP / PAUSED); only READY data may feed a
signal. Live alerts also need ATR parity (SWING-017) - currently UNVERIFIED.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field

import pandas as pd

from gold_forecast.market_data.manifest import AtrParityStatus
from gold_forecast.market_data.models import CandleSeries, Timeframe, require_utc
from gold_forecast.strategy.dow.engine import DowRunResult
from gold_forecast.strategy.dow.models import DowStatus, LabeledSwing, TrendState
from gold_forecast.strategy.swing.engine import SwingRunResult
from gold_forecast.strategy.swing.models import EventKind
from gold_forecast.strategy.swing.snapshot import CHAIN_SEED, chain_hash
from gold_forecast.strategy.trendline.machine import TrendlineBar, TrendlineMachine
from gold_forecast.strategy.trendline.models import (
    CandidateOutcome,
    Trendline,
    TrendlineCandidate,
    TrendlineDirection,
    TrendlineEvent,
    TrendlineState,
    TrendlineStatus,
    TrendlineStatusCode,
)
from gold_forecast.strategy.trendline.settings import TrendlineSettings
from gold_forecast.strategy.trendline.snapshot import TrendlineSnapshot, snapshot_problems

_STATUS = {
    DowStatus.READY: TrendlineStatusCode.READY,
    DowStatus.WARMING_UP: TrendlineStatusCode.WARMING_UP,
    DowStatus.PAUSED: TrendlineStatusCode.PAUSED,
}


@dataclass(frozen=True)
class _Bars:
    """Bar arrays of the anchored window (index = bar index from the anchor)."""

    open_times: tuple[pd.Timestamp, ...]
    close_times: tuple[pd.Timestamp, ...]
    closes: tuple[float, ...]
    trend_after: tuple[TrendState, ...]
    paused: frozenset[int]

    def last_index_at(self, as_of: pd.Timestamp) -> int:
        """Index of the last bar closed at ``as_of`` (-1 if none)."""
        return bisect.bisect_right(self.close_times, as_of) - 1


_NO_BARS = _Bars((), (), (), (), frozenset())


def labeled_key(s: LabeledSwing) -> tuple:
    """Content of a consumed labeled swing that a resume must find unchanged."""
    return (
        s.swing_id,
        s.kind.value,
        s.label.value,
        s.price,
        s.pivot_bar_index,
        s.confirmation_bar_index,
    )


@dataclass(frozen=True)
class TrendlineRunResult:
    """Output of one trendline run for one (symbol, timeframe).

    ``lines`` (latest version of every record, in birth order), ``candidates`` and ``events``
    are the complete, append-only history; ``state_at(T)`` replays them as they were at
    ``T`` (equal to a run on the series truncated at ``T``). When ``status`` is ``BLOCKED``
    there is no line, ``reasons`` say why and ``snapshot`` is the unchanged input snapshot.
    """

    symbol: str
    timeframe: Timeframe
    status: TrendlineStatusCode
    reasons: tuple[str, ...]
    notes: tuple[str, ...]
    analysis_start_utc: pd.Timestamp | None
    observed_until: pd.Timestamp
    warmup_bars: int
    bars_processed: int
    lines: tuple[Trendline, ...]
    candidates: tuple[TrendlineCandidate, ...]
    events: tuple[TrendlineEvent, ...]
    tick_size: float
    atr_parity_status: str
    snapshot: TrendlineSnapshot | None
    _settings: TrendlineSettings = field(repr=False, compare=False)
    _bars: _Bars = field(repr=False, compare=False, default=_NO_BARS)

    @property
    def is_blocked(self) -> bool:
        """True when the input could not be verified (fail closed)."""
        return self.status is TrendlineStatusCode.BLOCKED

    @property
    def live_alerts_allowed(self) -> bool:
        """READY data and a passed ATR parity test (SWING-017); False today."""
        return (
            self.status is TrendlineStatusCode.READY
            and self.atr_parity_status == AtrParityStatus.PASSED.value
        )

    @property
    def state(self) -> TrendlineState:
        """State at the last processed bar."""
        if self.is_blocked or not self._bars.close_times:
            return self._empty_state(self.observed_until, -1)
        return self.state_at(self._bars.close_times[-1])

    def active_line(self, direction: TrendlineDirection) -> Trendline | None:
        """Active line of ``direction`` at the last processed bar (None = unavailable)."""
        return self.state.active(direction)

    def line(self, line_id: str) -> Trendline:
        """Latest version of the line ``line_id``."""
        for line in self.lines:
            if line.trendline_id == line_id:
                return line
        raise KeyError(line_id)

    def events_for(self, reference_id: str) -> tuple[TrendlineEvent, ...]:
        """Events of one line or candidate, in availability order."""
        return tuple(e for e in self.events if e.reference_id == reference_id)

    def bar_index_at(self, time: pd.Timestamp) -> int | None:
        """Real bar index whose [open, close) contains ``time``; None inside a gap.

        Never invents a bar: a time on a weekend / break / missing bar has no index
        (TREND-003). Times after the last processed bar are refused (use ``next_bar_index``
        for the forming bar of a live projection).
        """
        t = require_utc(time, "time")
        if not self._bars.close_times:
            return None
        if t >= self._bars.close_times[-1]:
            raise ValueError(f"{t} is after the last processed bar (no look-ahead)")
        i = bisect.bisect_right(self._bars.open_times, t) - 1
        if i < 0 or t >= self._bars.close_times[i]:
            return None
        return i

    @property
    def next_bar_index(self) -> int:
        """Index of the next real bar after the last closed one (the forming bar).

        ENTRY-003 projects the trendline zone "to the current bar": that is this index on
        the real-bar axis, whatever wall-clock gap lies before it (TREND-003). The caller
        must make sure the data is current (runtime freshness, Q-097) before using it live.
        """
        return self.bars_processed

    def _empty_state(self, as_of: pd.Timestamp, last: int) -> TrendlineState:
        return TrendlineState(
            symbol=self.symbol,
            timeframe=self.timeframe,
            as_of=as_of,
            bar_index=last,
            last_close=None,
            status=self.status,
            reasons=self.reasons,
            dow_trend=TrendState.UNDETERMINED,
            active_bull=None,
            active_bear=None,
            candidate_bull=None,
            candidate_bear=None,
            lines=(),
            events=(),
            rule_version=self._settings.rule_version,
            config_hash=self._settings.params_hash,
        )

    def state_at(self, as_of: pd.Timestamp) -> TrendlineState:
        """The trendlines exactly as they were at ``as_of`` (ENG-31, DATA_CONTRACTS §10).

        Uses only bars closed, lines available and events produced at or before ``as_of``.
        ``as_of`` later than the last processed bar is refused (that future is unknown).
        """
        t = require_utc(as_of, "as_of")
        if self.is_blocked:
            return self._empty_state(t, -1)
        if t > self.observed_until:
            raise ValueError(
                f"{self.symbol} {self.timeframe.value} was observed only up to "
                f"{self.observed_until}; cannot view {t} (no look-ahead)"
            )
        last = self._bars.last_index_at(t)
        if last < 0:
            return self._empty_state(t, -1)
        bar_close = self._bars.close_times[last]
        if last == len(self._bars.close_times) - 1:
            status = self.status
        elif last in self._bars.paused:
            status = TrendlineStatusCode.PAUSED
        elif last + 1 < self.warmup_bars:
            status = TrendlineStatusCode.WARMING_UP
        else:
            status = TrendlineStatusCode.READY
        lines = tuple(v for v in (line.at(bar_close) for line in self.lines) if v is not None)
        active = {line.direction: line for line in lines if line.is_active}
        pending = {
            c.direction: c
            for c in (cand.at(bar_close) for cand in self.candidates)
            if c is not None and c.outcome is CandidateOutcome.PENDING
        }
        return TrendlineState(
            symbol=self.symbol,
            timeframe=self.timeframe,
            as_of=bar_close,
            bar_index=last,
            last_close=self._bars.closes[last],
            status=status,
            reasons=(),
            dow_trend=self._bars.trend_after[last],
            active_bull=active.get(TrendlineDirection.BULL),
            active_bear=active.get(TrendlineDirection.BEAR),
            candidate_bull=pending.get(TrendlineDirection.BULL),
            candidate_bear=pending.get(TrendlineDirection.BEAR),
            lines=lines,
            events=tuple(e for e in self.events if e.event_time <= bar_close),
            rule_version=self._settings.rule_version,
            config_hash=self._settings.params_hash,
        )


def _trend_after(dow: DowRunResult, n: int) -> tuple[TrendState, ...]:
    """Dow trend after each bar, from the state-change events (never recomputed, TL-02)."""
    changes = sorted(
        ((e.bar_index, e.ordinal, e.state_after) for e in dow.state_history()),
        key=lambda x: (x[0], x[1]),
    )
    out: list[TrendState] = []
    trend, k = TrendState.UNDETERMINED, 0
    for i in range(n):
        while k < len(changes) and changes[k][0] <= i:
            trend = changes[k][2]
            k += 1
        out.append(trend)
    return tuple(out)


class TrendlineEngine:
    """Stateful wrapper for incremental runs: ``update`` processes only bars it has not seen.

    ``update(series, swing_result, dow_result)`` must receive the Swing and Dow results
    computed from the same ``series``. Calling it again with the same data adds nothing; a
    batch run equals the bar-by-bar replay (SWING-014, ENG-31).
    """

    def __init__(
        self, *, settings: TrendlineSettings, snapshot: TrendlineSnapshot | None = None
    ) -> None:
        self.settings = settings
        self._snapshot = snapshot

    @property
    def snapshot(self) -> TrendlineSnapshot | None:
        """Latest valid checkpoint (unchanged by a blocked run)."""
        return self._snapshot

    def _identity(
        self, series: CandleSeries, anchor: pd.Timestamp, tick: float, dow: DowRunResult
    ) -> dict:
        return {
            "symbol": series.symbol,
            "timeframe": series.timeframe.value,
            "analysis_start_utc": require_utc(anchor).isoformat(),
            "algorithm_id": self.settings.algorithm_id,
            "params_hash": self.settings.params_hash,
            "dow_params_hash": dow.structure.config_hash,
            "swing_params_hash": dow.structure.swing_params_hash,
            "tick_size": tick,
        }

    def _blocked(
        self,
        series: CandleSeries,
        swing: SwingRunResult,
        *reasons: str,
        notes: tuple[str, ...] = (),
    ) -> TrendlineRunResult:
        return TrendlineRunResult(
            symbol=series.symbol,
            timeframe=series.timeframe,
            status=TrendlineStatusCode.BLOCKED,
            reasons=reasons,
            notes=notes,
            analysis_start_utc=swing.analysis_start_utc,
            observed_until=series.as_of,
            warmup_bars=swing.warmup_bars,
            bars_processed=0,
            lines=(),
            candidates=(),
            events=(),
            tick_size=swing.tick_size,
            atr_parity_status=swing.atr_parity_status,
            snapshot=self._snapshot,
            _settings=self.settings,
        )

    def _input_problems(
        self, series: CandleSeries, swing: SwingRunResult, dow: DowRunResult
    ) -> tuple[list[str], list[str]]:
        """Reasons (and notes) why the inputs cannot be used together (fail closed)."""
        ident = (series.symbol, series.timeframe)
        if (swing.symbol, swing.timeframe) != ident or (dow.symbol, dow.timeframe) != ident:
            return ["input_identity_mismatch"], []
        anchor = swing.analysis_start_utc
        if anchor is None:
            return ["analysis_start_missing"], []
        if dow.analysis_start_utc != anchor:
            return ["dow_anchor_mismatch"], []
        if anchor not in series.frame.index:
            return ["anchor_not_in_data"], []
        work = series.frame.loc[anchor:]
        n = len(work)
        if swing.bars_processed != n or swing.last_bar_time != work.index[-1]:
            return ["swing_series_mismatch"], [
                f"swing processed {swing.bars_processed} bar(s); series has {n}"
            ]
        if dow.bars_processed != n or dow.observed_until != series.as_of:
            return ["dow_series_mismatch"], [
                f"dow processed {dow.bars_processed} bar(s) to {dow.observed_until}; "
                f"series has {n} bar(s) to {series.as_of}"
            ]
        if dow.tick_size != swing.tick_size:
            return ["tick_size_mismatch"], []
        pivots = swing.structural.pivots
        labeled = dow.labeled_swings
        expected = [
            (p.swing_id, p.kind.value, p.price, p.pivot_bar_index, p.confirmation_bar_index)
            for p in pivots
        ]
        got = [labeled_key(s)[:2] + labeled_key(s)[3:] for s in labeled]
        if expected != got or any(
            s.labeled_at != p.confirmed_time for s, p in zip(labeled, pivots, strict=True)
        ):
            return ["dow_swing_mismatch"], [
                "Dow labeled swings are not the confirmed Structural pivots of the Swing run"
            ]
        return [], []

    def update(
        self, series: CandleSeries, swing_result: SwingRunResult, dow_result: DowRunResult
    ) -> TrendlineRunResult:
        """Process the bars of ``series`` not yet processed.

        Implements TL-01...06 and TREND-001...011 (via ``TrendlineMachine``); fail closed on
        any input that cannot be verified.
        """
        swing, dow = swing_result, dow_result
        if swing.is_blocked:
            return self._blocked(series, swing, "swing_blocked")
        if dow.is_blocked:
            return self._blocked(series, swing, "dow_blocked", *(f"dow:{r}" for r in dow.reasons))
        reasons, notes = self._input_problems(series, swing, dow)
        if reasons:
            return self._blocked(series, swing, *reasons, notes=tuple(notes))
        anchor = swing.analysis_start_utc
        assert anchor is not None
        work = series.frame.loc[anchor:]
        n = len(work)
        tick = swing.tick_size
        identity = self._identity(series, anchor, tick, dow)
        labeled = dow.labeled_swings
        trend_after = _trend_after(dow, n)
        changes = dow.state_history()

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
            consumed = tuple(s for s in labeled if s.confirmation_bar_index <= last)
            if tuple(labeled_key(s) for s in consumed) != snap.consumed_swing_keys:
                return self._blocked(series, swing, "dow_structure_changed_since_snapshot")
            if tuple(e.event_id for e in changes if e.bar_index <= last) != (
                snap.consumed_dow_change_ids
            ):
                return self._blocked(series, swing, "dow_structure_changed_since_snapshot")
            problems = snapshot_problems(snap) + _bar_problems(snap, work, series.timeframe)
            if problems:
                return self._blocked(
                    series, swing, "snapshot_inconsistent", notes=tuple(problems[:10])
                )
            start, chain = last + 1, snap.chain
            machine_kwargs = {
                "labeled": consumed,
                "lines": snap.lines,
                "candidates": snap.candidates,
                "events": snap.events,
            }

        tf = series.timeframe
        index = pd.DatetimeIndex(work.index)
        open_times = tuple(index)
        close_times = tuple(index + tf.duration)
        closes = tuple(float(v) for v in work["close"].to_numpy(dtype="float64"))
        try:
            machine = TrendlineMachine(
                symbol=series.symbol,
                timeframe=tf,
                tick_size=tick,
                settings=self.settings,
                closes=closes,
                close_times=close_times,
                **machine_kwargs,
            )
        except ValueError as exc:  # defensive: snapshot_problems should catch these first
            return self._blocked(series, swing, "snapshot_inconsistent", notes=(str(exc),))
        by_bar = {s.confirmation_bar_index: s for s in labeled if s.confirmation_bar_index >= start}
        for i in range(start, n):
            machine.process_bar(
                TrendlineBar(i, open_times[i], close_times[i], closes[i]),
                by_bar.get(i),
                trend_after[i],
            )
        if start < n:
            chain = chain_hash(work.iloc[start:], seed=chain)
        if dow.snapshot is None or dow.snapshot.chain != chain:
            return self._blocked(
                series,
                swing,
                "dow_series_mismatch",
                notes=("the Dow run did not process the bars of this series (hash chain)",),
            )

        lines = tuple(machine.lines.values())
        candidates = tuple(machine.candidates.values())
        events = tuple(machine.events)
        new_snapshot = TrendlineSnapshot(
            symbol=series.symbol,
            timeframe=tf,
            analysis_start_utc=anchor,
            algorithm_id=self.settings.algorithm_id,
            params_hash=self.settings.params_hash,
            dow_params_hash=dow.structure.config_hash,
            swing_params_hash=dow.structure.swing_params_hash,
            tick_size=tick,
            last_bar_time=work.index[-1],
            last_bar_index=n - 1,
            chain=chain,
            consumed_swing_keys=tuple(labeled_key(s) for s in machine.labeled),
            consumed_dow_change_ids=tuple(e.event_id for e in changes),
            lines=lines,
            candidates=candidates,
            events=events,
        )
        self._snapshot = new_snapshot
        paused = frozenset(
            e.bar_index for e in swing.structural.events if e.kind is EventKind.ATR_PAUSED
        )
        bars = _Bars(open_times, close_times, closes, trend_after, paused)
        return TrendlineRunResult(
            symbol=series.symbol,
            timeframe=tf,
            status=_STATUS[dow.status],
            reasons=(),
            notes=tuple(f"dow:{note}" for note in dow.notes),
            analysis_start_utc=anchor,
            observed_until=series.as_of,
            warmup_bars=swing.warmup_bars,
            bars_processed=n,
            lines=lines,
            candidates=candidates,
            events=events,
            tick_size=tick,
            atr_parity_status=swing.atr_parity_status,
            snapshot=new_snapshot,
            _settings=self.settings,
            _bars=bars,
        )


def _bar_problems(snap: TrendlineSnapshot, work: pd.DataFrame, tf: Timeframe) -> list[str]:
    """Closes / times recorded in the checkpoint must be those of the real bars (review R2)."""
    out: list[str] = []
    closes = work["close"].to_numpy(dtype="float64")
    close_times = pd.DatetimeIndex(work.index) + tf.duration
    last = snap.last_bar_index
    for line in snap.lines:
        where = f"line {line.trendline_id}"
        indices = [line.break_bar_index, line.available_bar_index]
        if line.status_bar_index is not None:
            indices.append(line.status_bar_index)
        if any(not 0 <= i <= last for i in indices):
            out.append(f"{where}: bar index outside the processed bars")
            continue
        if closes[line.break_bar_index] != line.break_close:
            out.append(f"{where}: break close is not the close of bar {line.break_bar_index}")
        if close_times[line.available_bar_index] != line.available_at:
            out.append(f"{where}: available_at is not the close of its bar")
        if line.status is TrendlineStatus.BROKEN and (
            closes[line.status_bar_index] != line.break_trigger_close
        ):
            out.append(f"{where}: break trigger close is not the close of its bar")
    return out


def analyze_trendlines(
    series: CandleSeries,
    swing_result: SwingRunResult,
    dow_result: DowRunResult,
    *,
    settings: TrendlineSettings,
) -> TrendlineRunResult:
    """Batch trendline run from the anchor (no snapshot). Implements TREND-001...011."""
    return TrendlineEngine(settings=settings).update(series, swing_result, dow_result)
