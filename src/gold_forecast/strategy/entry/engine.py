"""Entry Zone Engine: entry candidates of one symbol on H1, filtered by H4 (Context 06).

Input (all already computed by the earlier engines, never recomputed here - TL-02, DOW-22):
the H1 ``CandleSeries`` (closed, UTC, validated - Market Data), the H1 ``SwingRunResult``,
H1 ``DowRunResult`` and H1 ``TrendlineRunResult`` computed from that series, the H4
``DowRunResult`` computed from the broker's own H4 series (ENTRY-008: H4 loaded directly,
closed bars only) and the ``SymbolSpecification`` (tick size, point, candle price basis).
The engine never talks to MetaTrader 5, Telegram or any exchange, never writes a file and
knows nothing about SL / TP, leverage or orders (ENG-12, ENG-13, ARCH-001...008).

Processing (one code path for batch, replay and live - SWING-014, ENG-33):

1. Input checks (fail closed): a blocked or mismatching input (symbol, timeframe, anchor,
   tick size, bars processed, observation end, and the hash chain of the H1 bars against
   the Dow / Trendline runs - review R1) -> ``BLOCKED``, no candidate.
2. For each H1 bar from the analysis anchor, in order, the views at its close are built
   from the published histories only: ``timeframe_context`` (H1 trendline state + H4 Dow
   from H4 bars closed at that instant), the H1 Dow structure at that instant, the bar's
   ATR14 (SWING-016, RISK-013) and spread (ENTRY-009), and whether a long unclassified gap
   ends at the bar (SWING-023). ``EntryMachine.step`` applies the life cycle.
3. ``state_at(T)`` replays the published candidates as they were at ``T``; a run on data
   truncated at ``T`` gives the same state (no look-ahead, no repaint - ENG-31).
4. ``EntryEngine`` keeps the machine between calls and processes only new bars; its
   ``EntrySnapshot`` (JSON) lets a restarted process resume after verifying identity and
   the hash chain of the processed bars (changed history -> ``BLOCKED``, never repainted).
   ``analyze_entries`` = ``EntryEngine`` without snapshot: same code path.

Live alerts stay disabled: ATR parity is UNVERIFIED (SWING-017) and touches still need the
Risk Engine (Context 07) and the Signal layer (Context 08).
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field

import pandas as pd

from gold_forecast.market_data.atr import calculate_atr
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification, Timeframe
from gold_forecast.market_data.models import require_utc as _utc
from gold_forecast.strategy.dow.engine import DowRunResult
from gold_forecast.strategy.dow.models import MarketStructure, StructureEventKind, TrendState
from gold_forecast.strategy.entry.eligibility import EntryBarView
from gold_forecast.strategy.entry.machine import BarRecord, EntryMachine
from gold_forecast.strategy.entry.models import (
    CandidateStatus,
    EntryCandidate,
    EntryEvent,
    EntryState,
    EntryStatus,
)
from gold_forecast.strategy.entry.settings import EntrySettings
from gold_forecast.strategy.entry.snapshot import EntrySnapshot, EntrySnapshotError, record_to_dict
from gold_forecast.strategy.swing.engine import SwingRunResult
from gold_forecast.strategy.swing.snapshot import chain_hash
from gold_forecast.strategy.trendline.engine import TrendlineRunResult
from gold_forecast.strategy.trendline.filters import timeframe_context

_BREAKS = frozenset(
    {StructureEventKind.PROTECTED_HL_VIOLATED, StructureEventKind.PROTECTED_LH_BROKEN}
)


@dataclass(frozen=True)
class EntryRunResult:
    """Output of one entry run for one symbol on H1.

    ``candidates`` (latest version of each, creation order) and ``events`` are the complete,
    append-only history; ``state_at(T)`` replays them as they were at ``T``. ``bar_records``
    keep the per-bar evaluation (eligibility, reasons, frozen ``h``). When ``status`` is
    ``BLOCKED`` there is no candidate and ``reasons`` say why.
    """

    symbol: str
    timeframe: Timeframe
    status: EntryStatus
    reasons: tuple[str, ...]
    analysis_start_utc: pd.Timestamp | None
    observed_until: pd.Timestamp
    bars_processed: int
    candidates: tuple[EntryCandidate, ...]
    events: tuple[EntryEvent, ...]
    bar_records: tuple[BarRecord, ...]
    tick_size: float
    price_basis: str
    atr_parity_status: str
    rule_version: str
    config_hash: str
    _close_times: tuple[pd.Timestamp, ...] = field(repr=False, compare=False, default=())
    snapshot: EntrySnapshot | None = field(default=None, compare=False)

    alerts_enabled: bool = False  # Context 06 never alerts (Risk, Signal, SWING-017 missing)

    @property
    def is_blocked(self) -> bool:
        """True when the input could not be verified (fail closed)."""
        return self.status is EntryStatus.BLOCKED

    @property
    def state(self) -> EntryState:
        """State at the last processed bar."""
        if self.is_blocked or not self._close_times:
            return self._empty_state(self.observed_until)
        return self.state_at(self._close_times[-1])

    def candidate(self, cid: str) -> EntryCandidate:
        """Latest version of candidate ``cid``."""
        for cand in self.candidates:
            if cand.candidate_id == cid:
                return cand
        raise KeyError(cid)

    def events_for(self, cid: str) -> tuple[EntryEvent, ...]:
        """Events of one candidate, in availability order."""
        return tuple(e for e in self.events if e.candidate_id == cid)

    def last_index_at(self, as_of: pd.Timestamp) -> int:
        """Index of the last H1 bar closed at ``as_of`` (-1 if none)."""
        return bisect.bisect_right(self._close_times, _utc(as_of, "as_of")) - 1

    def close_time(self, bar_index: int) -> pd.Timestamp:
        """Close time of processed bar ``bar_index``."""
        return self._close_times[bar_index]

    def _empty_state(self, as_of: pd.Timestamp) -> EntryState:
        return EntryState(
            symbol=self.symbol,
            timeframe=self.timeframe,
            as_of=as_of,
            bar_index=-1,
            last_close=None,
            status=EntryStatus.BLOCKED if self.is_blocked else EntryStatus.WARMING_UP,
            h1_trend=TrendState.UNDETERMINED,
            h4_trend=None,
            h4_as_of=None,
            side=None,
            eligible=False,
            reasons=self.reasons or ("no_closed_bar",),
            source_reasons=(),
            half_width=None,
            filter_line=None,
            active=(),
            candidates=(),
            events=(),
            tick_size=self.tick_size,
            price_basis=self.price_basis,
            rule_version=self.rule_version,
            config_hash=self.config_hash,
        )

    def state_at(self, as_of: pd.Timestamp, *, history: bool = True) -> EntryState:
        """Candidates exactly as they were at ``as_of`` (ENG-31, DATA_CONTRACTS §10).

        Uses only candidates created, ended and events produced at or before ``as_of``.
        ``as_of`` after the observed data is refused (that future is unknown).
        ``history=False`` skips the full ``candidates`` / ``events`` tuples (faster).
        """
        t = _utc(as_of, "as_of")
        if self.is_blocked:
            return self._empty_state(t)
        if t > self.observed_until:
            raise ValueError(
                f"{self.symbol} H1 was observed only up to {self.observed_until}; "
                f"cannot view {t} (no look-ahead)"
            )
        last = self.last_index_at(t)
        if last < 0:
            return self._empty_state(t)
        t_bar = self.bar_records[last].as_of
        versions = [
            v
            for v in (c.at(t_bar) for c in self.candidates if c.created_at <= t_bar)
            if v is not None
        ]
        active = tuple(v for v in versions if v.status is CandidateStatus.ACTIVE)
        events = tuple(e for e in self.events if e.event_time <= t_bar) if history else ()
        return self.state_for_bar(last, active, tuple(versions) if history else (), events)

    def state_for_bar(
        self,
        bar_index: int,
        active: tuple[EntryCandidate, ...],
        candidates: tuple[EntryCandidate, ...] = (),
        events: tuple[EntryEvent, ...] = (),
    ) -> EntryState:
        """Assemble the state of processed bar ``bar_index`` from already selected candidates.

        Used by ``state_at`` and by sequential replays that track the active set
        themselves (``touch.replay_bar_touches``); ``active`` is sorted here
        deterministically (source order, then id).
        """
        rec = self.bar_records[bar_index]
        return EntryState(
            symbol=self.symbol,
            timeframe=self.timeframe,
            as_of=rec.as_of,
            bar_index=bar_index,
            last_close=rec.last_close,
            status=rec.status,
            h1_trend=rec.h1_trend,
            h4_trend=rec.h4_trend,
            h4_as_of=rec.h4_as_of,
            side=rec.side,
            eligible=rec.eligible,
            reasons=rec.reasons,
            source_reasons=rec.source_reasons,
            half_width=rec.half_width,
            filter_line=rec.filter_line,
            active=tuple(sorted(active, key=lambda c: (c.source.order, c.candidate_id))),
            candidates=candidates,
            events=events,
            tick_size=self.tick_size,
            price_basis=self.price_basis,
            rule_version=self.rule_version,
            config_hash=self.config_hash,
        )


class _StructureViews:
    """H1 Dow structure at each close, read from the Dow run (never recomputed).

    The fields the Entry layer uses (latest impulse, labeled swings, protection of the
    current trend) change only on bars where a Structural pivot is confirmed or a Dow event
    happens, so ``structure_at`` is called on those bars only and reused in between
    (identical values, much cheaper; verified by a test against a direct call per bar).
    """

    def __init__(self, dow: DowRunResult) -> None:
        self._dow = dow
        self._changes = {s.confirmation_bar_index for s in dow.labeled_swings} | {
            e.bar_index for e in dow.events
        }
        self._current: MarketStructure | None = None

    def at(self, bar_index: int, as_of: pd.Timestamp) -> MarketStructure:
        if self._current is None or bar_index in self._changes:
            self._current = self._dow.structure_at(as_of)
        return self._current


def _input_problems(
    series: CandleSeries,
    swing: SwingRunResult,
    dow: DowRunResult,
    trendlines: TrendlineRunResult,
    h4_dow: DowRunResult,
    spec: SymbolSpecification,
    settings: EntrySettings,
) -> tuple[list[str], str | None]:
    """Fail-closed input checks; returns (problems, hash chain of the anchored bars).

    The execution timeframe is ``settings.timeframe`` (H1, or M15 per DEC-M15-001) and the
    direction Dow must be on ``settings.direction_timeframe`` (H4 for H1; for M15 the M15
    Dow run itself)."""
    problems: list[str] = []
    exe, direction = settings.timeframe, settings.direction_timeframe
    tag = exe.value.lower()
    if series.timeframe is not exe:
        problems.append(f"series_not_{tag}:{series.timeframe.value}")
    for name, tf in (("swing", swing.timeframe), ("dow", dow.timeframe)):
        if tf is not exe:
            problems.append(f"{name}_not_{tag}:{tf.value}")
    if trendlines.timeframe is not exe:
        problems.append(f"trendlines_not_{tag}:{trendlines.timeframe.value}")
    if h4_dow.timeframe is not direction:
        problems.append(f"h4_dow_not_{direction.value.lower()}:{h4_dow.timeframe.value}")
    elif direction is exe and h4_dow is not dow:
        problems.append("direction_dow_not_execution_dow")  # DEC-M15-001: no other filter
    symbols = {series.symbol, swing.symbol, dow.symbol, trendlines.symbol, h4_dow.symbol}
    if len(symbols | {spec.symbol}) != 1:
        problems.append(f"symbol_mismatch:{sorted(symbols | {spec.symbol})}")
    if swing.is_blocked:
        problems.append("swing_blocked")
    if dow.is_blocked:
        problems.append("dow_blocked")
    if trendlines.is_blocked:
        problems.append("trendlines_blocked")
    if problems:
        return problems, None
    anchors = {swing.analysis_start_utc, dow.analysis_start_utc, trendlines.analysis_start_utc}
    if len(anchors) != 1 or None in anchors:
        problems.append("analysis_anchor_mismatch")
        return problems, None
    ticks = {spec.trade_tick_size, swing.tick_size, dow.tick_size, trendlines.tick_size}
    if len(ticks) != 1:
        problems.append(f"tick_size_mismatch:{sorted(ticks)}")
    for name, until in (("dow", dow.observed_until), ("trendlines", trendlines.observed_until)):
        if until != series.as_of:
            problems.append(f"{name}_observed_until_mismatch")
    anchor = next(iter(anchors))
    work = series.frame.loc[anchor:]
    n = len(work)
    if not (n == dow.bars_processed == trendlines.bars_processed):
        problems.append(
            f"bars_processed_mismatch:series={n},dow={dow.bars_processed},"
            f"trendlines={trendlines.bars_processed}"
        )
        return problems, None
    # review R1: same number of bars is not enough - the runs must have processed THESE bars
    chain = chain_hash(work)
    for name, snap in (("dow", dow.snapshot), ("trendlines", trendlines.snapshot)):
        if snap is None or snap.chain != chain:
            problems.append(f"{name}_series_mismatch")
    return problems, chain


def _identity(
    series: CandleSeries,
    dow: DowRunResult,
    trendlines: TrendlineRunResult,
    h4_dow: DowRunResult,
    spec: SymbolSpecification,
    settings: EntrySettings,
) -> dict:
    assert trendlines.snapshot is not None
    return {
        "symbol": series.symbol,
        "timeframe": settings.timeframe.value,
        "analysis_start_utc": _utc(trendlines.analysis_start_utc).isoformat(),  # type: ignore[arg-type]
        "algorithm_id": settings.algorithm_id,
        "params_hash": settings.params_hash,
        "dow_params_hash": dow.structure.config_hash,
        "swing_params_hash": dow.structure.swing_params_hash,
        "trendline_params_hash": trendlines.snapshot.identity()["params_hash"],
        "h4_dow_params_hash": h4_dow.structure.config_hash,
        "tick_size": spec.trade_tick_size,
        "point": spec.point,
        "price_basis": spec.price_source.value,
    }


class EntryEngine:
    """Stateful wrapper for incremental runs: ``update`` processes only bars it has not seen.

    ``update`` must receive the H1 Swing / Dow / Trendline results of the same ``series``
    and the H4 Dow result. Calling it again with the same data adds nothing; a batch run
    equals the bar-by-bar replay (SWING-014, ENG-31). Decisions already taken are never
    rewritten: if later data (e.g. late H4 bars) would have changed an earlier bar, the
    earlier record stays as it was decided with the information available then.
    """

    def __init__(self, *, settings: EntrySettings, snapshot: EntrySnapshot | None = None) -> None:
        self.settings = settings
        self._snapshot = snapshot
        self._machine: EntryMachine | None = None
        self._records: list[BarRecord] = []

    @property
    def snapshot(self) -> EntrySnapshot | None:
        """Latest valid checkpoint (unchanged by a blocked run)."""
        return self._snapshot

    def update(
        self,
        series: CandleSeries,
        swing: SwingRunResult,
        dow: DowRunResult,
        trendlines: TrendlineRunResult,
        h4_dow: DowRunResult,
        spec: SymbolSpecification,
    ) -> EntryRunResult:
        """Process the H1 bars not yet processed. Implements ENTRY-001...013, ENT-01...08."""
        base = {
            "symbol": series.symbol,
            "timeframe": self.settings.timeframe,
            "observed_until": series.as_of,
            "tick_size": spec.trade_tick_size,
            "price_basis": spec.price_source.value,
            "atr_parity_status": trendlines.atr_parity_status,
            "rule_version": self.settings.rule_version,
            "config_hash": self.settings.params_hash,
        }

        def blocked(*reasons: str) -> EntryRunResult:
            return EntryRunResult(
                status=EntryStatus.BLOCKED,
                reasons=tuple(reasons),
                analysis_start_utc=trendlines.analysis_start_utc,
                bars_processed=0,
                candidates=(),
                events=(),
                bar_records=(),
                snapshot=self._snapshot,
                **base,
            )

        problems, chain = _input_problems(
            series, swing, dow, trendlines, h4_dow, spec, self.settings
        )
        if problems:
            return blocked(*problems)
        assert chain is not None
        anchor = trendlines.analysis_start_utc
        work = series.frame.loc[anchor:]
        n = len(work)
        identity = _identity(series, dow, trendlines, h4_dow, spec, self.settings)
        close_times = tuple(pd.DatetimeIndex(work.index) + self.settings.timeframe.duration)

        machine, records = self._resume(identity, work, trendlines, close_times)
        if isinstance(machine, str):
            return blocked(machine, *records)  # type: ignore[arg-type]

        atr = calculate_atr(series, self.settings.atr_period).values.loc[anchor:]
        spreads = spec.bar_spreads(work)  # ENTRY-009
        long_gap_ends = {g.gap_end for g in swing.gaps if g.is_long}
        breaks: dict[int, set[StructureEventKind]] = {}
        for e in dow.events:
            if e.kind in _BREAKS:
                breaks.setdefault(e.bar_index, set()).add(e.kind)
        structures = _StructureViews(dow)
        closes = work["close"].to_numpy(dtype="float64")
        atr_values = atr.to_numpy(dtype="float64")
        for i in range(machine.last_index + 1, n):
            open_time = work.index[i]
            as_of = close_times[i]
            atr_i, spread_i = float(atr_values[i]), float(spreads[i])
            view = EntryBarView(
                symbol=series.symbol,
                bar_index=i,
                open_time=open_time,
                as_of=as_of,
                close=float(closes[i]),
                spread=spread_i if math.isfinite(spread_i) else None,
                atr14=atr_i if math.isfinite(atr_i) else None,
                tick_size=spec.trade_tick_size,
                price_basis=spec.price_source.value,
                context=timeframe_context(trendlines, h4_dow, as_of),
                structure=structures.at(i, as_of),
                protected_breaks=frozenset(breaks.get(i, ())),
                long_gap_before=open_time in long_gap_ends,
            )
            records.append(machine.step(view))
        self._machine, self._records = machine, records
        new_snapshot = None
        if n:
            new_snapshot = EntrySnapshot(
                identity_fields=tuple(sorted(identity.items())),
                last_bar_index=n - 1,
                last_bar_time=work.index[-1],
                chain=chain,
                candidates=tuple(c.to_dict() for c in machine.candidates),
                events=tuple(e.to_dict() for e in machine.events),
                records=tuple(record_to_dict(r) for r in records),
            )
            self._snapshot = new_snapshot
        status = records[-1].status if records else EntryStatus.WARMING_UP
        return EntryRunResult(
            status=status,
            reasons=(),
            analysis_start_utc=anchor,
            bars_processed=len(records),
            candidates=machine.candidates,
            events=machine.events,
            bar_records=tuple(records),
            _close_times=close_times,
            snapshot=new_snapshot,
            **base,
        )

    def _resume(
        self,
        identity: dict,
        work: pd.DataFrame,
        trendlines: TrendlineRunResult,
        close_times: tuple[pd.Timestamp, ...],
    ) -> tuple[EntryMachine | str, list]:
        """Machine + records to continue from, or (blocking reason, notes)."""
        snap = self._snapshot
        if snap is None:
            return EntryMachine(settings=self.settings, symbol=identity["symbol"]), []
        if snap.identity() != identity:
            return "snapshot_identity_mismatch", []
        last = snap.last_bar_index
        if last >= len(work):
            return "snapshot_ahead_of_data", []
        if (
            work.index[last] != snap.last_bar_time
            or chain_hash(work.iloc[: last + 1]) != snap.chain
        ):
            return "history_changed_since_snapshot", []
        if self._machine is not None and self._machine.last_index == last:
            return self._machine, list(self._records)  # in-memory continuation
        try:
            candidates, events, records = snap.restore(trendlines)
        except EntrySnapshotError as exc:
            return "snapshot_inconsistent", [str(exc)[:300]]
        if tuple(r.as_of for r in records) != close_times[: last + 1]:
            return "snapshot_inconsistent", ["record times differ from the bars"]
        machine = EntryMachine.restore(
            settings=self.settings,
            symbol=identity["symbol"],
            candidates=candidates,
            events=events,
            last_index=last,
        )
        return machine, list(records)


def analyze_entries(
    series: CandleSeries,
    swing: SwingRunResult,
    dow: DowRunResult,
    trendlines: TrendlineRunResult,
    h4_dow: DowRunResult,
    spec: SymbolSpecification,
    *,
    settings: EntrySettings,
) -> EntryRunResult:
    """Batch entry run (= bar-by-bar replay). Implements ENTRY-001...013, ENT-01...08.

    ``swing``, ``dow`` and ``trendlines`` must be the H1 results computed from ``series``;
    ``h4_dow`` the H4 Dow result of the broker's H4 series (same symbol). Any mismatch
    blocks the run (fail closed) instead of being repaired. Same code path as
    ``EntryEngine.update`` without a snapshot.
    """
    return EntryEngine(settings=settings).update(series, swing, dow, trendlines, h4_dow, spec)
