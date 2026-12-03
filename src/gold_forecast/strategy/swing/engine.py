"""Swing Engine: two independent ZigZag ATR levels on closed candles (Context 03).

Input: a ``CandleSeries`` (closed, UTC, validated - Market Data Engine), the
``SymbolSpecification`` (``trade_tick_size``), the ``AnalysisManifest`` (fixed anchor and
warm-up, DOW-20 / SWING-015 / SWING-022) and the broker schedule (``GapPolicy``). The
engine never talks to MetaTrader 5 and never writes files (ENG-12, ARCH-001); it only
returns a ``SwingRunResult`` and an in-memory ``SwingSnapshot``.

Processing (SWING-014: the same code for historical batch, incremental replay and live):

1. Static checks: manifest present and matching symbol / timeframe / broker / warm-up /
   algorithm (DOW-20, SWING-015). Any mismatch -> ``BLOCKED`` (no pivots, fail closed).
2. Only bars from ``analysis_start_utc`` on are used (older bars are ignored, so the result
   depends only on the anchored data). The first ``warmup_bars`` bars after the anchor
   must hash to the manifest's ``data_snapshot_id`` (same snapshot for backtest and live).
3. Resume: a snapshot is accepted only if its identity matches and the bars it processed
   still hash to its chain; otherwise ``BLOCKED`` (history changed, no repaint).
4. Gaps (SWING-011, SWING-020, SWING-023): never filled; bars are processed in order and
   ATR uses the previous real close. ``unclassified`` gaps are accepted and reported in
   ``HISTORICAL`` mode; in ``LIVE`` mode a new gap with more than
   ``max_unexpected_gap_hours`` of missing open-market hours blocks the run (Q-097 is
   still open: fail closed until the data is re-collected and replayed).
5. ATR = ``market_data.atr.calculate_atr`` (SWING-016, SMA of 14 TR) over the anchored
   bars; each bar is fed to the MINOR (k=1.5) and STRUCTURAL (k=3.0) machines
   (``zigzag.step``), which share nothing but the bars (SWING-003).

Pivots confirmed during the warm-up are kept and flagged (``in_warmup``); the result is
``WARMING_UP`` until ``warmup_bars`` bars were processed (SWING-022). Live alerts also need
``atr_parity_status == PASSED`` in the manifest (SWING-017): for Binance OHLC (Q-108) it is
set at provisioning by the native ATR validation (``validate_native_atr``), never by an MT5
comparison; MT5 manifests stay UNVERIFIED.
"""

from __future__ import annotations

import bisect
import dataclasses
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from gold_forecast.data.quality import GapRules
from gold_forecast.market_data.atr import (
    AtrCalculationError,
    calculate_atr,
    validate_native_atr,
)
from gold_forecast.market_data.manifest import (
    AnalysisManifest,
    AtrParityStatus,
    data_snapshot_id,
    new_manifest,
    save_manifest,
)
from gold_forecast.market_data.models import (
    CandleSeries,
    PriceSource,
    SymbolSpecification,
    Timeframe,
    require_utc,
)
from gold_forecast.market_data.settings import MarketDataSettings
from gold_forecast.market_data.validation import detect_candle_gaps, open_market_hours
from gold_forecast.strategy.swing.models import (
    EventKind,
    GapRecord,
    InputMode,
    LevelResult,
    SwingEvent,
    SwingLevel,
    SwingPivot,
    SwingStatus,
    pivot_swing_id,
)
from gold_forecast.strategy.swing.settings import SwingSettings
from gold_forecast.strategy.swing.snapshot import CHAIN_SEED, SwingSnapshot, chain_hash
from gold_forecast.strategy.swing.zigzag import Bar, step

SNAPSHOT_SCOPE = "warmup_block"  # manifest data_snapshot_id = hash of the warm-up bars
ATR_SOURCE = "gold_forecast.market_data.atr.calculate_atr"


class SwingProvisioningError(ValueError):
    """The analysis anchor cannot be provisioned (SWING-015: not enough reliable data)."""


@dataclass(frozen=True)
class GapPolicy:
    """Broker schedule and gap threshold (``quality.*`` of base.yaml, SWING-020/023)."""

    rules: GapRules
    max_unexpected_gap_hours: float

    def __post_init__(self) -> None:
        hours = self.max_unexpected_gap_hours
        if not (isinstance(hours, int | float) and math.isfinite(hours) and hours > 0):
            raise ValueError("max_unexpected_gap_hours must be > 0")

    @classmethod
    def from_market_data_settings(cls, settings: MarketDataSettings) -> GapPolicy:
        """Reuse the schedule the Market Data Engine validated the candles with."""
        return cls(settings.gap_rules, settings.max_unexpected_gap_hours)


def manifest_algorithm_versions(
    settings: SwingSettings, spec: SymbolSpecification
) -> dict[str, str]:
    """Entries the swing engine requires in ``AnalysisManifest.algorithm_versions``.

    ``symbol_spec`` binds the anchor to the broker's price grid (``trade_tick_size``,
    ``point``, ``digits``, price basis): a changed specification blocks the run.
    """
    return {
        "swing": settings.algorithm_id,
        "swing_params": settings.params_hash,
        "atr": settings.atr_id,
        "swing_snapshot_scope": SNAPSHOT_SCOPE,
        "symbol_spec": spec.spec_hash,
    }


def warmup_block(frame: pd.DataFrame, anchor: pd.Timestamp, warmup_bars: int) -> pd.DataFrame:
    """The first ``warmup_bars`` real bars from ``anchor`` (inclusive) - SWING-022."""
    return frame.loc[anchor:].iloc[:warmup_bars]


def provision_swing_manifest(
    series: CandleSeries,
    *,
    analysis_start_utc: datetime,
    settings: SwingSettings,
    spec: SymbolSpecification,
    broker_timezone: str,
    broker_time_offset_hours: int,
    created_at: datetime,
    path: Path | None = None,
) -> AnalysisManifest:
    """Create (and optionally save, never overwriting) the manifest of one (symbol, timeframe).

    Implements the swing side of DOW-20 / SWING-015 / SWING-022. The anchor is chosen by
    the operator (it is not derived here) and must be the open time of a bar in
    ``series``; at least ``warmup_bars`` real bars must follow it (inclusive), otherwise
    provisioning is refused. ``data_snapshot_id`` hashes exactly that warm-up block, which
    never changes once the anchor is fixed, so every later replay can verify it.
    """
    anchor = require_utc(analysis_start_utc, "analysis_start_utc")
    if spec.symbol != series.symbol:
        raise SwingProvisioningError(f"Spec {spec.symbol!r} does not describe {series.symbol!r}")
    if anchor not in series.frame.index:
        raise SwingProvisioningError(
            f"analysis_start_utc {anchor} is not the open time of a bar of "
            f"{series.symbol} {series.timeframe.value}"
        )
    block = warmup_block(series.frame, anchor, settings.warmup_bars)
    if len(block) < settings.warmup_bars:
        raise SwingProvisioningError(
            f"Only {len(block)} bar(s) after {anchor}; {settings.warmup_bars} warm-up bars "
            "are required (SWING-015)"
        )
    manifest = new_manifest(
        symbol=series.symbol,
        timeframe=series.timeframe,
        broker_server=spec.broker_server,
        broker_timezone=broker_timezone,
        broker_time_offset_hours=broker_time_offset_hours,
        analysis_start_utc=anchor,
        frame=block,
        created_at=created_at,
        warmup_bars=settings.warmup_bars,
        algorithm_versions=manifest_algorithm_versions(settings, spec),
    )
    if spec.price_source is PriceSource.LAST:
        # Q-108: Binance OHLC - native ATR validation replaces the MT5 iATR parity gate.
        status = validate_native_atr(
            block, settings.atr_period, symbol=spec.symbol, timeframe=series.timeframe
        )
        manifest = dataclasses.replace(manifest, atr_parity_status=AtrParityStatus(status))
    if path is not None:
        save_manifest(manifest, Path(path))  # refuses to overwrite (DOW-20)
    return manifest


@dataclass(frozen=True)
class SwingRunResult:
    """Output of one Swing Engine run for one (symbol, timeframe).

    When ``status`` is ``BLOCKED`` both levels are empty and ``reasons`` say why; the
    ``snapshot`` is then the unchanged input snapshot (if any) so a caller can retry.
    """

    symbol: str
    timeframe: Timeframe
    mode: InputMode
    status: SwingStatus
    reasons: tuple[str, ...]
    notes: tuple[str, ...]
    as_of: pd.Timestamp
    analysis_start_utc: pd.Timestamp | None
    warmup_bars: int
    bars_processed: int
    last_bar_time: pd.Timestamp | None
    minor: LevelResult
    structural: LevelResult
    gaps: tuple[GapRecord, ...]
    tick_size: float
    atr_parity_status: str
    snapshot: SwingSnapshot | None

    @property
    def is_blocked(self) -> bool:
        """True when the input could not be verified (fail closed)."""
        return self.status is SwingStatus.BLOCKED

    @property
    def warmup_complete(self) -> bool:
        """True once ``warmup_bars`` bars after the anchor were processed (SWING-022)."""
        return not self.is_blocked and self.bars_processed >= self.warmup_bars

    @property
    def signal_eligible(self) -> bool:
        """Swing side of signal eligibility: READY only (SWING-015, SWING-020, SWING-022)."""
        return self.status is SwingStatus.READY

    @property
    def live_alerts_allowed(self) -> bool:
        """READY and a passed ATR parity test (SWING-017). False while UNVERIFIED."""
        return self.signal_eligible and self.atr_parity_status == AtrParityStatus.PASSED.value

    def level(self, level: SwingLevel) -> LevelResult:
        """Result of ``level``."""
        return self.minor if level is SwingLevel.MINOR else self.structural

    def confirmed_pivots(
        self, level: SwingLevel, as_of: pd.Timestamp | None = None
    ) -> tuple[SwingPivot, ...]:
        """Confirmed pivots of ``level`` available at ``as_of`` (SWING-012); () if blocked."""
        return self.level(level).confirmed(as_of)


class SwingEngine:
    """Stateful wrapper for incremental runs: ``update`` processes only bars it has not seen.

    ``mode`` has no default on purpose (fail closed): the caller must state whether the
    candles are stored, quality-checked history (``HISTORICAL``, SWING-023 accepts its
    unclassified gaps) or fresh terminal data (``LIVE``, new unverified gaps block - Q-097).

    ``update`` is idempotent: calling it again with the same (or a shorter but consistent)
    series adds nothing. A batch run is ``SwingEngine(...).update(series)`` without a
    snapshot; the per-bar replay of the same data gives an identical result (SWING-014,
    SWING-018).
    """

    def __init__(
        self,
        *,
        manifest: AnalysisManifest | None,
        settings: SwingSettings,
        spec: SymbolSpecification,
        gap_policy: GapPolicy,
        mode: InputMode,
        snapshot: SwingSnapshot | None = None,
    ) -> None:
        self.manifest = manifest
        self.settings = settings
        self.spec = spec
        self.gap_policy = gap_policy
        self.mode = InputMode(mode)
        self._snapshot = snapshot

    @property
    def snapshot(self) -> SwingSnapshot | None:
        """Latest valid checkpoint (unchanged by a blocked run)."""
        return self._snapshot

    # -- helpers ----------------------------------------------------------------------

    def _empty_levels(self, series: CandleSeries) -> tuple[LevelResult, LevelResult]:
        return tuple(  # type: ignore[return-value]
            LevelResult(series.symbol, series.timeframe, lvl, self.settings.k(lvl))
            for lvl in SwingLevel
        )

    def _result(
        self,
        series: CandleSeries,
        *,
        status: SwingStatus,
        reasons: tuple[str, ...] = (),
        notes: tuple[str, ...] = (),
        levels: tuple[LevelResult, LevelResult] | None = None,
        bars_processed: int = 0,
        last_bar_time: pd.Timestamp | None = None,
        gaps: tuple[GapRecord, ...] = (),
        snapshot: SwingSnapshot | None = None,
    ) -> SwingRunResult:
        minor, structural = levels if levels is not None else self._empty_levels(series)
        manifest = self.manifest
        return SwingRunResult(
            symbol=series.symbol,
            timeframe=series.timeframe,
            mode=self.mode,
            status=status,
            reasons=reasons,
            notes=notes,
            as_of=series.as_of,
            analysis_start_utc=manifest.analysis_start_utc if manifest else None,
            warmup_bars=self.settings.warmup_bars,
            bars_processed=bars_processed,
            last_bar_time=last_bar_time,
            minor=minor,
            structural=structural,
            gaps=gaps,
            tick_size=self.spec.trade_tick_size,
            atr_parity_status=(
                manifest.atr_parity_status.value if manifest else AtrParityStatus.UNVERIFIED.value
            ),
            snapshot=snapshot if status is not SwingStatus.BLOCKED else self._snapshot,
        )

    def _blocked(
        self, series: CandleSeries, *reasons: str, notes: tuple[str, ...] = ()
    ) -> SwingRunResult:
        return self._result(series, status=SwingStatus.BLOCKED, reasons=reasons, notes=notes)

    def _static_reasons(self, series: CandleSeries) -> list[str]:
        manifest = self.manifest
        if manifest is None:
            return ["manifest_missing"]  # DOW-20 / SWING-015: UNDETERMINED, no signals
        reasons = []
        if manifest.symbol != series.symbol:
            reasons.append("manifest_symbol_mismatch")
        if manifest.timeframe is not series.timeframe:
            reasons.append("manifest_timeframe_mismatch")
        if self.spec.symbol != series.symbol:
            reasons.append("spec_symbol_mismatch")
        if (
            manifest.broker_server is not None
            and self.spec.broker_server is not None
            and manifest.broker_server != self.spec.broker_server
        ):
            reasons.append("broker_server_mismatch")
        if manifest.warmup_bars != self.settings.warmup_bars:
            reasons.append("warmup_policy_mismatch")
        for key, expected in manifest_algorithm_versions(self.settings, self.spec).items():
            if manifest.algorithm_versions.get(key) != expected:
                reasons.append(f"manifest_{key}_mismatch")
        return reasons

    def _identity(self) -> dict[str, object]:
        manifest = self.manifest
        assert manifest is not None
        return {
            "symbol": manifest.symbol,
            "timeframe": manifest.timeframe.value,
            "analysis_start_utc": manifest.analysis_start_utc.isoformat(),
            "warmup_bars": self.settings.warmup_bars,
            "algorithm_id": self.settings.algorithm_id,
            "params_hash": self.settings.params_hash,
            "manifest_snapshot_id": manifest.data_snapshot_id,
            "spec_hash": self.spec.spec_hash,
        }

    def _gaps(self, work: pd.DataFrame, timeframe: Timeframe) -> tuple[GapRecord, ...]:
        rules = self.gap_policy.rules
        limit = self.gap_policy.max_unexpected_gap_hours
        table = detect_candle_gaps(work, timeframe, rules)
        records = []
        for row in table[table["category"] == "unclassified"].itertuples(index=False):
            start, end = pd.Timestamp(row.gap_start), pd.Timestamp(row.gap_end)
            records.append(
                GapRecord(
                    gap_start=start,
                    gap_end=end,
                    gap_hours=float(row.gap_hours),
                    missing_open_hours=open_market_hours(start + timeframe.duration, end, rules),
                    category=str(row.category),
                    is_long=float(row.gap_hours) > limit,
                )
            )
        return tuple(records)

    # -- main entry point -------------------------------------------------------------

    def update(self, series: CandleSeries) -> SwingRunResult:
        """Process the bars of ``series`` not yet processed. Implements SWING-001...023."""
        reasons = self._static_reasons(series)
        if reasons:
            return self._blocked(series, *reasons)
        manifest = self.manifest
        assert manifest is not None
        settings, tf = self.settings, series.timeframe
        anchor = manifest.analysis_start_utc
        frame = series.frame
        if anchor not in frame.index:
            return self._blocked(series, "anchor_not_in_data")
        work = frame.loc[anchor:]
        n = len(work)
        notes: list[str] = []

        # Same anchored data snapshot as at provisioning (DOW-20).
        if n >= settings.warmup_bars:
            block = work.iloc[: settings.warmup_bars]
            if data_snapshot_id(block) != manifest.data_snapshot_id:
                return self._blocked(series, "manifest_snapshot_mismatch")
        else:
            notes.append("manifest_snapshot_pending")

        # Resume from a verified checkpoint (SWING-015, SWING-020).
        snap = self._snapshot
        start, chain = 0, CHAIN_SEED
        levels = self._empty_levels(series)
        if snap is not None:
            if snap.identity() != self._identity():
                return self._blocked(series, "snapshot_identity_mismatch")
            last = snap.last_bar_index
            if last >= n:
                return self._blocked(series, "snapshot_ahead_of_data")
            if work.index[last] != snap.last_bar_time:
                return self._blocked(series, "history_changed_since_snapshot")
            if chain_hash(work.iloc[: last + 1]) != snap.chain:
                return self._blocked(series, "history_changed_since_snapshot")
            start, chain = last + 1, snap.chain
            levels = (snap.level(SwingLevel.MINOR), snap.level(SwingLevel.STRUCTURAL))

        # Gaps: reported in history (SWING-023); new long ones block a live run (Q-097).
        gaps = self._gaps(work, tf)
        if gaps:
            notes.append(f"unclassified_gaps={len(gaps)}")
        if self.mode is InputMode.LIVE:
            limit = self.gap_policy.max_unexpected_gap_hours
            new_bad = [
                g
                for g in gaps
                if work.index.get_loc(g.gap_end) >= start and g.missing_open_hours > limit
            ]
            if new_bad:
                where = ", ".join(g.gap_end.isoformat() for g in new_bad[:5])
                return self._blocked(
                    series, "unverified_unclassified_gap", notes=(f"gap_ends={where}",)
                )

        if start < n:
            try:
                levels = self._process(series, work, start, levels, gaps)
            except AtrCalculationError as exc:
                return self._blocked(series, "invalid_ohlc", notes=(str(exc),))
            chain = chain_hash(work.iloc[start:], seed=chain)

        new_snapshot = SwingSnapshot(
            symbol=series.symbol,
            timeframe=tf,
            analysis_start_utc=anchor,
            warmup_bars=settings.warmup_bars,
            algorithm_id=settings.algorithm_id,
            params_hash=settings.params_hash,
            manifest_snapshot_id=manifest.data_snapshot_id,
            spec_hash=self.spec.spec_hash,
            tick_size=self.spec.trade_tick_size,
            last_bar_time=work.index[-1],
            last_bar_index=n - 1,
            chain=chain,
            levels=levels,
        )
        if any(lvl.state.paused for lvl in levels):
            status = SwingStatus.PAUSED
        elif n < settings.warmup_bars:
            status = SwingStatus.WARMING_UP
        else:
            status = SwingStatus.READY
        self._snapshot = new_snapshot
        return self._result(
            series,
            status=status,
            notes=tuple(notes),
            levels=levels,
            bars_processed=n,
            last_bar_time=work.index[-1],
            gaps=gaps,
            snapshot=new_snapshot,
        )

    def _process(
        self,
        series: CandleSeries,
        work: pd.DataFrame,
        start: int,
        levels: tuple[LevelResult, LevelResult],
        gaps: tuple[GapRecord, ...],
    ) -> tuple[LevelResult, LevelResult]:
        """Feed bars ``start..`` to both level machines (SWING-003: independent states)."""
        settings, tf = self.settings, series.timeframe
        period = settings.atr_period
        atr_from = max(0, start - period)  # ATR is window-local: 14 earlier bars suffice
        atr_values = calculate_atr(
            work.iloc[atr_from:], period, symbol=series.symbol, timeframe=tf
        ).values.to_numpy()[start - atr_from :]
        new = work.iloc[start:]
        highs = new["high"].to_numpy(dtype="float64")
        lows = new["low"].to_numpy(dtype="float64")
        closes = new["close"].to_numpy(dtype="float64")
        times = list(pd.DatetimeIndex(new.index))
        close_times = list(pd.DatetimeIndex(new.index) + tf.duration)
        bars = [
            Bar(
                index=start + i,
                open_time=times[i],
                close_time=close_times[i],
                high=float(highs[i]),
                low=float(lows[i]),
                close=float(closes[i]),
                atr=None if np.isnan(atr_values[i]) else float(atr_values[i]),
            )
            for i in range(len(times))
        ]
        long_gap_ends = sorted(work.index.get_loc(g.gap_end) for g in gaps if g.is_long)
        parity = (
            self.manifest.atr_parity_status.value
            if self.manifest
            else AtrParityStatus.UNVERIFIED.value
        )

        out = []
        for result in levels:
            k = settings.k(result.level)
            state = result.state
            pivots = list(result.pivots)
            events = list(result.events)
            for bar in bars:
                outcome = step(state, bar, k)
                state = outcome.state
                if outcome.paused:
                    events.append(
                        SwingEvent(
                            result.level,
                            EventKind.ATR_PAUSED,
                            bar.open_time,
                            bar.index,
                            "atr_not_usable",
                        )
                    )
                if outcome.deferred is not None:
                    events.append(
                        SwingEvent(
                            result.level,
                            EventKind.CONFIRMATION_DEFERRED,
                            bar.open_time,
                            bar.index,
                            outcome.deferred,
                        )
                    )
                conf = outcome.confirmation
                if conf is None:
                    continue
                if pivots and pivots[-1].kind is conf.kind:  # SWING-006 guard
                    raise AssertionError("Two consecutive pivots of the same kind (SWING-006)")
                ext = conf.extreme
                lo = bisect.bisect_right(long_gap_ends, ext.bar_index)
                crosses = lo < len(long_gap_ends) and long_gap_ends[lo] <= bar.index
                pivots.append(
                    SwingPivot(
                        swing_id=pivot_swing_id(
                            series.symbol,
                            tf,
                            result.level,
                            conf.kind,
                            ext.time,
                            settings.algorithm_id,
                        ),
                        symbol=series.symbol,
                        timeframe=tf,
                        level=result.level,
                        kind=conf.kind,
                        price=ext.price,
                        pivot_time=ext.time,
                        pivot_bar_index=ext.bar_index,
                        confirmed_time=bar.close_time,
                        confirmation_bar_time=bar.open_time,
                        confirmation_bar_index=bar.index,
                        confirmation_close=bar.close,
                        threshold=conf.threshold,
                        atr_at_pivot=ext.atr,
                        k=k,
                        sequence=len(pivots),
                        bootstrap=conf.bootstrap,
                        in_warmup=bar.index < settings.warmup_bars,
                        crosses_long_unclassified_gap=crosses,
                        algorithm_id=settings.algorithm_id,
                        params_hash=settings.params_hash,
                        atr_source=f"{ATR_SOURCE}({settings.atr_id})",
                        atr_parity_status=parity,
                    )
                )
            out.append(
                LevelResult(
                    symbol=series.symbol,
                    timeframe=tf,
                    level=result.level,
                    k=k,
                    pivots=tuple(pivots),
                    events=tuple(events),
                    state=state,
                )
            )
        return out[0], out[1]


def detect_swings(
    series: CandleSeries,
    *,
    manifest: AnalysisManifest | None,
    settings: SwingSettings,
    spec: SymbolSpecification,
    gap_policy: GapPolicy,
    mode: InputMode,
) -> SwingRunResult:
    """Batch run from the manifest anchor (no snapshot). Implements SWING-014.

    ``mode`` must be given explicitly (see ``SwingEngine``).
    """
    engine = SwingEngine(
        manifest=manifest, settings=settings, spec=spec, gap_policy=gap_policy, mode=mode
    )
    return engine.update(series)
