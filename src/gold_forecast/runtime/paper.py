"""Paper run of the live signal pipeline (Context 11). Signal-only: no order ever exists.

One ``PaperRunner.run_cycle`` (ENG-33 - the live engines, no separate code path):

1. read the executable quote (read-only, ``MarketDataService.get_current_quote``);
2. **then** read the closed H1 / H4 bars from the manifest anchors (closed-candle policy,
   ENG-22; freshness checked, SWING-023), so every bar closed before the quote is visible;
3. when the closed bars changed: Swing (``InputMode.LIVE``) -> Dow -> Trendline -> Entry, and a
   new ``RiskEngine`` / ``SignalEngine`` carrying the persisted ``SignalLedger`` (SIGNAL-005);
4. touches of the Entry state of the latest H1 bar closed at the quote time (ENTRY-007); when
   an open-market H1 bar may have closed without being received yet, nothing is evaluated
   (no zone is consumed on a stale state - SIGNAL-002, RISK-008);
5. each first touch -> ``SignalEngine.process`` with the edge clock, persisted before it is
   adopted (``SignalStore.record``); a repeated touch returns the stored decision;
6. deliverable (READY) decisions are handed to the ``NotificationService`` when one is given
   (at-least-once within the TG-11 deadline, de-duplicated by its delivery store). Without a
   notifier (the default of the paper run) nothing is sent anywhere.

Restart: the ledger is reloaded from the store, the analysis is rebuilt from the fixed
manifests (deterministic, DOW-20), the touch de-duplication keys come from the ledger and the
pending READY decisions are retried by the notifier (TG-11, Q-110). One process per store
directory (``RunnerLock``). Failures fail closed: no data / blocked inputs / unusable quote /
store error -> no decision. Prices are the data source's prices, unconverted (Q-105): Binance
USDⓈ-M last-trade candles and best Bid / Ask since Prompt #23 (Q-108).

M15 (DEC-M15-001): the same pipeline runs on M15 as a second, independent execution
timeframe - its own manifest, series, Swing / Dow / Trendline / Entry / Risk / Signal state and
store directory; the "H1 / H4" pair of a runner is then (M15, M15): the direction Dow is the
M15 Dow itself, so no higher-timeframe state approves or rejects an M15 signal. Names that say
``h1`` below mean "the execution timeframe" (``h4`` = its direction timeframe).
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.market_data.binance import BinanceError
from gold_forecast.market_data.manifest import AnalysisManifest
from gold_forecast.market_data.models import (
    EXECUTION_TIMEFRAMES,
    CandleSeries,
    MarketQuote,
    SymbolSpecification,
    Timeframe,
    require_utc,
    run_manifests,
)
from gold_forecast.market_data.service import MarketDataError, MarketDataService
from gold_forecast.market_data.settings import MarketDataSettings
from gold_forecast.market_data.validation import unexpected_open_hours
from gold_forecast.notify.service import NotificationService
from gold_forecast.notify.store import DeliveryStoreError
from gold_forecast.signals.engine import SignalEngine
from gold_forecast.signals.models import SignalLedger
from gold_forecast.signals.settings import SignalSettings
from gold_forecast.signals.store import SignalStore, SignalStoreError
from gold_forecast.strategy.dow.engine import DowRunResult, analyze_dow
from gold_forecast.strategy.dow.settings import DowSettings
from gold_forecast.strategy.entry.engine import EntryRunResult, analyze_entries
from gold_forecast.strategy.entry.settings import EntrySettings
from gold_forecast.strategy.entry.touch import TouchObservation, detect_touches
from gold_forecast.strategy.risk.engine import RiskEngine
from gold_forecast.strategy.risk.settings import LeverageSettings, RiskSettings
from gold_forecast.strategy.swing.engine import GapPolicy, detect_swings
from gold_forecast.strategy.swing.models import InputMode
from gold_forecast.strategy.swing.settings import SwingSettings
from gold_forecast.strategy.trendline.engine import analyze_trendlines
from gold_forecast.strategy.trendline.settings import TrendlineSettings

_DATA_ERRORS = (MarketDataError, BinanceError, ConnectionError, TimeoutError)
_STORE_ERRORS = (OSError, SignalStoreError, DeliveryStoreError)

Clock = Callable[[], datetime]
SeriesFetcher = Callable[[pd.Timestamp], tuple[CandleSeries, CandleSeries]]
QuoteFetcher = Callable[[pd.Timestamp], MarketQuote]
MissingHours = Callable[[pd.Timestamp, pd.Timestamp], int]


def _utc_now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


class CycleStatus(StrEnum):
    """Outcome of one paper-run cycle (only ``OK`` evaluates touches)."""

    OK = "OK"
    DATA_UNAVAILABLE = "DATA_UNAVAILABLE"
    ANALYSIS_BLOCKED = "ANALYSIS_BLOCKED"
    QUOTE_UNUSABLE = "QUOTE_UNUSABLE"
    STATE_NOT_CURRENT = "STATE_NOT_CURRENT"
    STORE_ERROR = "STORE_ERROR"


@dataclass(frozen=True)
class AnalysisLayers:
    """The verified H1 layers the Risk / Signal engines read (one analysis of closed bars)."""

    h1_series: CandleSeries
    h4_series: CandleSeries
    dow_run: DowRunResult
    entry_run: EntryRunResult
    spec: SymbolSpecification


Analyzer = Callable[[CandleSeries, CandleSeries], AnalysisLayers]


@dataclass(frozen=True)
class LivePipelineConfig:
    """Settings of the live engines (all from ``configs/*.yaml`` and the fixed manifests)."""

    spec: SymbolSpecification
    h1_manifest: AnalysisManifest
    h4_manifest: AnalysisManifest
    swing_settings: SwingSettings
    gap_policy: GapPolicy
    dow_settings: DowSettings
    trendline_settings: TrendlineSettings
    entry_settings: EntrySettings


def analyze_live(h1: CandleSeries, h4: CandleSeries, config: LivePipelineConfig) -> AnalysisLayers:
    """Swing (LIVE) -> Dow -> Trendline -> Entry on closed bars; the same engines as the
    backtest (ENG-33). H4 is the source's own series (ENG-25), never built from H1."""
    c = config
    exe = c.entry_settings.timeframe
    if h1.timeframe is not exe or h4.timeframe is not EXECUTION_TIMEFRAMES[exe]:
        raise ValueError(
            "analyze_live needs an H1 and an H4 series (or the M15 series twice, DEC-M15-001)"
        )
    common = {"settings": c.swing_settings, "spec": c.spec, "gap_policy": c.gap_policy}
    w1 = detect_swings(h1, manifest=c.h1_manifest, mode=InputMode.LIVE, **common)
    d1 = analyze_dow(h1, w1, settings=c.dow_settings, swing_settings=c.swing_settings)
    if h4.timeframe is exe:
        if h4 is not h1:
            raise ValueError("an M15 run uses one series for both slots (DEC-M15-001)")
        d4 = d1  # no higher-timeframe filter: the direction Dow is the M15 Dow itself
    else:
        w4 = detect_swings(h4, manifest=c.h4_manifest, mode=InputMode.LIVE, **common)
        d4 = analyze_dow(h4, w4, settings=c.dow_settings, swing_settings=c.swing_settings)
    tl = analyze_trendlines(h1, w1, d1, settings=c.trendline_settings)
    entries = analyze_entries(h1, w1, d1, tl, d4, c.spec, settings=c.entry_settings)
    return AnalysisLayers(h1, h4, d1, entries, c.spec)


def market_data_fetchers(
    service: MarketDataService,
    *,
    h1_start: datetime,
    h4_start: datetime,
    timeframe: Timeframe = Timeframe.H1,
) -> tuple[SeriesFetcher, QuoteFetcher]:
    """Read-only fetchers on a connected ``MarketDataService`` (ENG-12, ENG-53).

    The series start at the manifest anchors (DOW-20); the latest closed bar of each
    timeframe is first read with the live freshness check (SWING-023). ``timeframe`` M15
    (DEC-M15-001) or M30 (DEC-STRAT-008: its H1 filter is built from the M30 bars): only the
    execution series is read (once) and returned in both slots."""
    exe = Timeframe.parse(timeframe)
    direction = EXECUTION_TIMEFRAMES[exe]
    single = run_manifests(exe) == (exe,)

    def fetch_series(now: pd.Timestamp) -> tuple[CandleSeries, CandleSeries]:
        if single:
            service.get_latest_closed_candles(exe, 1, now=now)  # raises when stale
            series = service.get_historical_candles(exe, h1_start, now=now)
            return series, series
        for tf in (exe, direction):
            service.get_latest_closed_candles(tf, 1, now=now)  # raises when stale
        h1 = service.get_historical_candles(exe, h1_start, now=now)
        h4 = service.get_historical_candles(direction, h4_start, now=now)
        return h1, h4

    def fetch_quote(now: pd.Timestamp) -> MarketQuote:
        return service.get_current_quote(now=now)

    return fetch_series, fetch_quote


def missing_hours_checker(
    settings: MarketDataSettings, timeframe: Timeframe = Timeframe.H1
) -> MissingHours:
    """Open-market hours of execution bars (H1, or M15 - DEC-M15-001) that should have closed
    between the state bar and the quote but are not in the analysis (source clock and
    sessions, ENG-20; 24/7 UTC for Binance). Counted in hour slots: one missing M15 bar is
    already one open-market hour (> 0, so the cycle is skipped)."""
    clock = settings.broker_clock()
    rules = settings.gap_rules
    tf = Timeframe.parse(timeframe)
    bar = tf.duration

    def missing(state_as_of: pd.Timestamp, observed_at: pd.Timestamp) -> int:
        return int(unexpected_open_hours(state_as_of - bar, tf, observed_at, clock, rules))

    return missing


@dataclass(frozen=True)
class DecisionSummary:
    """One Signal decision produced or returned in a cycle (no prices, no secrets)."""

    decision_id: str
    zone_id: str
    outcome: str
    is_new: bool
    deliverable: bool
    gate_reasons: tuple[str, ...]
    risk_reasons: tuple[str, ...]


@dataclass(frozen=True)
class CycleReport:
    """What one cycle did (for the operator log; the decisions themselves are in the store)."""

    started_at: pd.Timestamp
    status: CycleStatus
    reasons: tuple[str, ...] = ()
    quote_time: pd.Timestamp | None = None
    state_as_of: pd.Timestamp | None = None
    last_h1_close: pd.Timestamp | None = None
    reanalysed: bool = False
    touches: int = 0
    decisions: tuple[DecisionSummary, ...] = ()
    notifications_sent: int = 0
    notification_calls: int = 0

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe view."""

        def iso(t: pd.Timestamp | None) -> str | None:
            return None if t is None else t.isoformat()

        return {
            "started_at": iso(self.started_at),
            "status": self.status.value,
            "reasons": list(self.reasons),
            "quote_time": iso(self.quote_time),
            "state_as_of": iso(self.state_as_of),
            "last_h1_close": iso(self.last_h1_close),
            "reanalysed": self.reanalysed,
            "touches": self.touches,
            "decisions": [dataclasses.asdict(d) for d in self.decisions],
            "notifications_sent": self.notifications_sent,
            "notification_calls": self.notification_calls,
        }


def _fingerprint(series: CandleSeries) -> tuple[Any, ...]:
    frame = series.frame
    if not len(frame):
        return (series.timeframe.value, 0)
    return (series.timeframe.value, len(frame), frame.index[0], frame.index[-1])


@dataclass
class _Engines:
    key: tuple[Any, ...]
    layers: AnalysisLayers
    signal: SignalEngine
    blocked_reasons: tuple[str, ...] = field(default=())


class PaperRunner:
    """Live pipeline for one symbol, one cycle at a time (polling is the caller's loop).

    ``fetch_series(now)`` returns closed H1 / H4 series visible at ``now``; ``fetch_quote(now)``
    the current read-only quote; ``analyze(h1, h4)`` the engines' layers (``analyze_live``);
    ``missing_hours(state_as_of, observed_at)`` the open-market hours of bars that should have
    closed in between (``missing_hours_checker``). ``notifier`` None (default) = record only,
    nothing is sent. ``clock`` is the edge UTC clock (``processed_at`` of SIGNAL-004).

    ``quote_clock_tolerance_seconds``: the quote time comes from the venue clock, the series
    ``as_of`` from the edge clock; the source refuses a skew above its limit at connect
    (Binance ``max_clock_skew_seconds``). A quote at most this much later than the series read
    is still compared with it (a skipped cycle otherwise); a bar close in between is caught by
    ``missing_hours``, which uses the quote's own time. 0 (default) = no tolerance.
    """

    def __init__(
        self,
        *,
        symbol: str,
        fetch_series: SeriesFetcher,
        fetch_quote: QuoteFetcher,
        analyze: Analyzer,
        missing_hours: MissingHours,
        risk_settings: RiskSettings,
        signal_settings: SignalSettings,
        leverage_settings: LeverageSettings,
        signal_store: SignalStore,
        notifier: NotificationService | None = None,
        clock: Clock | None = None,
        quote_clock_tolerance_seconds: float = 0.0,
    ) -> None:
        tol = quote_clock_tolerance_seconds
        if isinstance(tol, bool) or not isinstance(tol, int | float) or not 0 <= tol < 60:
            raise ValueError("quote_clock_tolerance_seconds must be a number in [0, 60)")
        self._quote_tolerance = pd.Timedelta(seconds=float(tol))
        self.symbol = symbol
        self._fetch_series = fetch_series
        self._fetch_quote = fetch_quote
        self._analyze = analyze
        self._missing_hours = missing_hours
        self._risk_settings = risk_settings
        self._signal_settings = signal_settings
        self._leverage = leverage_settings
        self._store = signal_store
        self._notifier = notifier
        self._clock = clock or _utc_now
        # tampered / foreign ledger -> SignalStoreError / ValueError: refuse to start
        self.ledger: SignalLedger = signal_store.load(symbol, signal_settings.ledger_hash)
        self._engines: _Engines | None = None

    def _now(self) -> pd.Timestamp:
        return require_utc(self._clock(), "clock()")

    @property
    def sending_enabled(self) -> bool:
        """True only with a notifier whose configuration enables Telegram (TG-12)."""
        return self._notifier is not None and self._notifier.settings.enabled

    # -- recovery / notifications -------------------------------------------------------------

    def recover(self) -> tuple[int, int]:
        """Hand the stored READY decisions to the notifier (restart, TG-11). Returns
        (sent, transport calls); (0, 0) without a notifier."""
        return self._notify()

    def _notify(self) -> tuple[int, int]:
        if self._notifier is None:
            return 0, 0
        outs = self._notifier.handle_many(self.ledger.ready())
        return sum(o.sent for o in outs), sum(o.transport_calls for o in outs)

    # -- one cycle ----------------------------------------------------------------------------

    def _engines_for(self, h1: CandleSeries, h4: CandleSeries) -> tuple[_Engines, bool]:
        key = (_fingerprint(h1), _fingerprint(h4))
        if self._engines is not None and self._engines.key == key:
            return self._engines, False
        layers = self._analyze(h1, h4)
        make_risk = getattr(layers, "make_risk_engine", None)  # trendline strategy (DEC-STRAT-002)
        if make_risk is not None:
            risk = make_risk(self._risk_settings)
        else:
            risk = RiskEngine(
                entry_run=layers.entry_run,
                dow_run=layers.dow_run,
                h1_series=layers.h1_series,
                spec=layers.spec,
                settings=self._risk_settings,
            )
        signal = SignalEngine(
            risk_engine=risk,
            entry_run=layers.entry_run,
            settings=self._signal_settings,
            leverage_settings=self._leverage,
            ledger=self.ledger,
        )
        reasons: list[str] = []
        if layers.entry_run.symbol != self.symbol:
            reasons.append("analysis_symbol_mismatch")
        if layers.entry_run.is_blocked:
            reasons.append("entry_run_blocked")
        reasons.extend(f"risk_inputs:{p}" for p in risk.input_problems)
        self._engines = _Engines(key, layers, signal, tuple(reasons))
        return self._engines, True

    def run_cycle(self) -> CycleReport:
        """One poll: quote -> closed bars -> (re)analysis -> touches -> Signal -> notifier."""
        started = self._now()
        base: dict[str, Any] = {"started_at": started}
        try:
            quote = self._fetch_quote(started)
            fetched_at = self._now()
            h1, h4 = self._fetch_series(fetched_at)
        except _DATA_ERRORS as exc:
            return self._finish(CycleStatus.DATA_UNAVAILABLE, (type(exc).__name__,), **base)
        if h1.symbol != self.symbol or h4.symbol != self.symbol:
            return self._finish(CycleStatus.DATA_UNAVAILABLE, ("series_symbol_mismatch",), **base)
        if h1.as_of > fetched_at or h4.as_of > fetched_at:
            # a series claiming to be closed later than it was read (ENG-22)
            return self._finish(CycleStatus.DATA_UNAVAILABLE, ("series_as_of_in_future",), **base)
        latest = h1.latest()
        base["last_h1_close"] = None if latest is None else latest.open_time + h1.timeframe.duration
        engines, fresh = self._engines_for(h1, h4)
        base["reanalysed"] = fresh
        if engines.blocked_reasons:
            return self._finish(CycleStatus.ANALYSIS_BLOCKED, engines.blocked_reasons, **base)
        obs = TouchObservation.from_quote(quote)
        base["quote_time"] = obs.observed_at
        if obs.symbol != self.symbol:
            return self._finish(CycleStatus.QUOTE_UNUSABLE, ("quote_symbol_mismatch",), **base)
        if not obs.usable:
            return self._finish(CycleStatus.QUOTE_UNUSABLE, obs.reasons, **base)
        entry = engines.layers.entry_run
        if obs.observed_at > min(h1.as_of, h4.as_of) + self._quote_tolerance:
            return self._finish(
                CycleStatus.STATE_NOT_CURRENT, ("quote_after_observed_bars",), **base
            )
        # The cached analysis may come from an earlier poll of the same bars (same
        # fingerprint): the fetch at ``h1.as_of`` returned no newer closed bar, so the state at
        # ``observed_until`` is the state at the quote time (states change only at bar closes;
        # an expected but missing bar is caught by ``missing_hours`` below). No look-ahead.
        state = entry.state_at(min(obs.observed_at, entry.observed_until), history=False)
        base["state_as_of"] = state.as_of
        if self._missing_hours(state.as_of, obs.observed_at) > 0:
            # a newer open-market H1 bar may have closed: never consume a zone on this state
            reason = f"{h1.timeframe.value.lower()}_bar_not_received"
            return self._finish(CycleStatus.STATE_NOT_CURRENT, (reason,), **base)
        if obs.observed_at > self._now():
            # venue clock ahead of the edge clock: SIGNAL-004 would store the touch BLOCKED
            # observation_after_processing and consume the zone; skip, retry next cycle
            return self._finish(
                CycleStatus.STATE_NOT_CURRENT, ("quote_after_processing_clock",), **base
            )
        detector = getattr(engines.layers, "detect_touches", None)
        if detector is not None:  # trendline strategy: realtime line touch (DEC-STRAT-002)
            detection = detector(state, obs, self.ledger)
        else:
            detection = detect_touches(state, obs, self.ledger.touch_ledger())
        base["touches"] = len(detection.events)
        summaries: list[DecisionSummary] = []
        for event in detection.events:
            try:
                processing = engines.signal.process(
                    event, processed_at=self._now(), persist=self._store.record
                )
            except _STORE_ERRORS as exc:
                base["decisions"] = tuple(summaries)
                return self._finish(CycleStatus.STORE_ERROR, (type(exc).__name__,), **base)
            self.ledger = engines.signal.ledger
            d = processing.decision
            summaries.append(
                DecisionSummary(
                    decision_id=d.decision_id,
                    zone_id=d.setup_identity,
                    outcome=d.outcome.value,
                    is_new=processing.is_new,
                    deliverable=d.deliverable,
                    gate_reasons=tuple(d.gate_reasons),
                    risk_reasons=tuple(d.risk_reasons),
                )
            )
        base["decisions"] = tuple(summaries)
        return self._finish(CycleStatus.OK, (), **base)

    def _finish(self, status: CycleStatus, reasons: tuple[str, ...], **fields: Any) -> CycleReport:
        """Every cycle ends by retrying the pending READY deliveries (TG-11)."""
        try:
            sent, calls = self._notify()
        except _STORE_ERRORS as exc:
            reasons = (*reasons, f"notify:{type(exc).__name__}")
            if status is CycleStatus.OK:
                status = CycleStatus.STORE_ERROR
            sent = calls = 0
        return CycleReport(
            status=status,
            reasons=tuple(reasons),
            notifications_sent=sent,
            notification_calls=calls,
            **fields,
        )


class RunnerLockError(RuntimeError):
    """Another paper-run process holds the store directory."""


class RunnerLock:
    """Exclusive OS lock on ``<directory>/paper_run.lock``: one writer per store (SIGNAL-005).

    The OS releases it when the process dies, so a crash never blocks the restart."""

    def __init__(self, directory: str | Path) -> None:
        self.path = Path(directory) / "paper_run.lock"
        self._fd: int | None = None

    def acquire(self) -> RunnerLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            raise RunnerLockError(f"{self.path} is held by another paper-run process") from exc
        self._fd = fd
        return self

    def release(self) -> None:
        if self._fd is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(self._fd, 0, os.SEEK_SET)
                msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = None

    def __enter__(self) -> RunnerLock:
        return self.acquire()

    def __exit__(self, *exc_info: object) -> None:
        self.release()
