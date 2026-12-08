"""Live wiring of the Trendline Strategy V2 for the paper run (DEC-STRAT-002).

``TlLiveAnalyzer`` is the ``analyze(series, series)`` callable of ``PaperRunner`` for the M15
run: it recomputes the strategy on the closed bars from the manifest anchor, replays the
touches already decided (the Signal ledger: approach id -> touch time, so a consumed approach
is never touched again and the next one needs a reset bar), checks the result against the
stored ``trendlines.json`` (repaint -> blocked) and stores the new snapshot. ``TlLayers``
gives the runner the unchanged Risk Engine code (``TlRiskEngine``) and the realtime touch
detection.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from gold_forecast.market_data.manifest import AnalysisManifest
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification
from gold_forecast.runtime.trendline_store import (
    TrendlineStore,
    TrendlineStoreError,
    repaint_problems,
)
from gold_forecast.signals.models import SignalLedger
from gold_forecast.strategy.entry.touch import TouchObservation
from gold_forecast.strategy.risk.settings import RiskSettings
from gold_forecast.strategy.tl.engine import (
    TlDetection,
    TlEntryState,
    TlMtfRunResult,
    TlRunResult,
    analyze_tl,
    analyze_tl_mtf,
)
from gold_forecast.strategy.tl.risk import TlRiskEngine
from gold_forecast.strategy.tl.settings import TlStrategySettings


@dataclass(frozen=True)
class TlLayers:
    """Analysis of one cycle (the ``AnalysisLayers`` interface of ``PaperRunner``)."""

    entry_run: TlRunResult | TlMtfRunResult
    h1_series: CandleSeries
    spec: SymbolSpecification

    @property
    def dow_run(self) -> TlRunResult | TlMtfRunResult:
        return self.entry_run

    def make_risk_engine(self, settings: RiskSettings) -> TlRiskEngine:
        return TlRiskEngine(
            run=self.entry_run, series=self.h1_series, spec=self.spec, settings=settings
        )

    def detect_touches(
        self, state: TlEntryState, observation: TouchObservation, ledger: SignalLedger
    ) -> TlDetection:
        return self.entry_run.detect_quote_touches(state, observation, ledger.setup_identities)


def consumed_from(ledger: SignalLedger | None) -> dict:
    """Approach id -> touch time of every decided setup (SIGNAL-002: any outcome consumes)."""
    if ledger is None:
        return {}
    return {d.setup_identity: d.observed_at for d in ledger.decisions}


class TlLiveAnalyzer:
    """``analyze(series, series)`` of the M15 paper run (see module docstring).

    ``ledger_source`` returns the runner's current ledger (set after the runner exists).
    """

    def __init__(
        self,
        *,
        spec: SymbolSpecification,
        manifest: AnalysisManifest,
        settings: TlStrategySettings,
        store: TrendlineStore | None = None,
        direction_manifest: AnalysisManifest | None = None,
    ) -> None:
        self.spec = spec
        self.manifest = manifest
        self.direction_manifest = direction_manifest
        self.settings = settings
        self.store = store
        self.ledger_source: Callable[[], SignalLedger] | None = None

    def __call__(self, series: CandleSeries, direction: CandleSeries) -> TlLayers:
        ledger = self.ledger_source() if self.ledger_source is not None else None
        if self.direction_manifest is None:
            if direction is not series:
                raise ValueError("the trendline strategy runs on one series (DEC-M15-001)")
            run: TlRunResult | TlMtfRunResult = analyze_tl(
                series,
                self.spec,
                settings=self.settings,
                analysis_start_utc=self.manifest.analysis_start_utc,
                atr_parity_status=self.manifest.atr_parity_status.value,
                consumed=consumed_from(ledger),
            )
            structure_run = run
        else:
            run = analyze_tl_mtf(
                series,
                direction,
                self.spec,
                settings=self.settings,
                execution_start_utc=self.manifest.analysis_start_utc,
                direction_start_utc=self.direction_manifest.analysis_start_utc,
                atr_parity_status=self.manifest.atr_parity_status.value,
                consumed=consumed_from(ledger),
            )
            structure_run = run.execution
        if self.store is not None and not run.is_blocked:
            try:
                problems = repaint_problems(structure_run, self.store.load())
            except TrendlineStoreError:
                problems = ("trendline_store_unreadable",)
            if problems:
                run = replace(run, problems=run.problems + problems)
            else:
                self.store.save(structure_run)
        return TlLayers(run, series, self.spec)
