"""Live wiring of Trendline V1 for the M30 paper run (DEC-STRAT-008).

``TlV1LiveAnalyzer`` is the ``analyze(series, series)`` callable of ``PaperRunner`` for one
symbol of the M30 run: it recomputes Trendline V1 on the closed M30 bars from the manifest
anchor (the H1 filter is built from the same bars), replays the touches already decided (the
Signal ledger: a consumed approach is never touched again), checks the M30 structure against
the stored ``trendlines.json`` (repaint -> blocked, as the M15 run) and stores the new
snapshot with the Trendline V1 view. ``TlV1Layers`` gives the runner ``TlV1RiskEngine`` and
the TL2 realtime touch detection.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from gold_forecast.market_data.manifest import AnalysisManifest
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification
from gold_forecast.runtime.files import atomic_write_json
from gold_forecast.runtime.tl_live import consumed_from
from gold_forecast.runtime.trendline_store import (
    TrendlineStore,
    TrendlineStoreError,
    repaint_problems,
)
from gold_forecast.signals.models import SignalLedger
from gold_forecast.strategy.entry.touch import TouchObservation
from gold_forecast.strategy.risk.settings import RiskSettings
from gold_forecast.strategy.tl.engine import TlDetection, TlEntryState
from gold_forecast.strategy.tlv1.engine import TlV1RunResult, analyze_tlv1
from gold_forecast.strategy.tlv1.risk import TlV1RiskEngine
from gold_forecast.strategy.tlv1.settings import TlV1Settings


@dataclass(frozen=True)
class TlV1Layers:
    """Analysis of one cycle (the ``AnalysisLayers`` interface of ``PaperRunner``)."""

    entry_run: TlV1RunResult
    h1_series: CandleSeries  # the execution (M30) series; name of the runner interface
    spec: SymbolSpecification

    @property
    def dow_run(self) -> TlV1RunResult:
        return self.entry_run

    def make_risk_engine(self, settings: RiskSettings) -> TlV1RiskEngine:
        return TlV1RiskEngine(
            run=self.entry_run, series=self.h1_series, spec=self.spec, settings=settings
        )

    def detect_touches(
        self, state: TlEntryState, observation: TouchObservation, ledger: SignalLedger
    ) -> TlDetection:
        return self.entry_run.detect_quote_touches(state, observation, ledger.setup_identities)


class TlV1TrendlineStore(TrendlineStore):
    """``trendlines.json`` of one symbol with the Trendline V1 block (dashboard view)."""

    def save_v1(self, run: TlV1RunResult) -> None:
        view: dict[str, Any] = run.to_view(max_lines=10_000)
        atomic_write_json(self.path, view)


class TlV1LiveAnalyzer:
    """``analyze(series, series)`` of one symbol of the M30 paper run (module docstring).

    ``ledger_source`` returns the runner's current ledger (set after the runner exists).
    """

    def __init__(
        self,
        *,
        spec: SymbolSpecification,
        manifest: AnalysisManifest,
        settings: TlV1Settings,
        store: TlV1TrendlineStore | None = None,
    ) -> None:
        self.spec = spec
        self.manifest = manifest
        self.settings = settings
        self.store = store
        self.ledger_source: Callable[[], SignalLedger] | None = None

    def __call__(self, series: CandleSeries, direction: CandleSeries) -> TlV1Layers:
        if direction is not series:
            raise ValueError("Trendline V1 runs on the M30 series alone (DEC-STRAT-008)")
        ledger = self.ledger_source() if self.ledger_source is not None else None
        run = analyze_tlv1(
            series,
            self.spec,
            settings=self.settings,
            analysis_start_utc=self.manifest.analysis_start_utc,
            atr_parity_status=self.manifest.atr_parity_status.value,
            consumed=consumed_from(ledger),
        )
        if self.store is not None and not run.is_blocked:
            try:
                problems = repaint_problems(run.structure, self.store.load())
            except TrendlineStoreError:
                problems = ("trendline_store_unreadable",)
            if problems:
                run = replace(run, problems=run.problems + problems)
            else:
                self.store.save_v1(run)
        return TlV1Layers(run, series, self.spec)
