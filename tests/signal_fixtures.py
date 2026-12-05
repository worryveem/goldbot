"""Hand-built fixtures for the Signal Engine tests (TEST DATA ONLY).

Built on ``risk_fixtures`` (scenario E BUY confluence at bar 51 and its SELL mirror, real Dow /
Trendline / Entry / Risk engines). Three explicit **simulation** switches, never the repository
values, are needed to reach ``READY`` offline:

- ``ZERO_FEES`` (Risk): fees declared 0 by the test (the repository has ``fees: null``);
- ``SIM_SIGNAL``: ``quote_max_age_seconds = 30`` (the repository has ``null`` - Q-074);
- ``parity_passed(run)``: the Entry run marked ATR parity ``PASSED`` (SWING-017 is UNVERIFIED).

With the repository configuration nothing is deliverable (fail closed). Nothing here is a
live quote or a real market price.
"""

from __future__ import annotations

import dataclasses

import pandas as pd

from entry_fixtures import EntryRun
from gold_forecast.signals import SignalEngine, SignalSettings, load_signal_settings
from gold_forecast.strategy.entry import EntryRunResult
from gold_forecast.strategy.risk import RiskSettings, load_leverage_settings
from risk_fixtures import ZERO_FEES, engine

LEVERAGE = load_leverage_settings()
REPO_SIGNAL = load_signal_settings()  # quote.max_age_seconds 15 s (owner decision Q-074)
# quote age limit not set -> fail closed (the state before Q-074 was decided; TEST ONLY)
UNRESOLVED_SIGNAL = dataclasses.replace(REPO_SIGNAL, quote_max_age_seconds=None)
SIM_SIGNAL = SignalSettings(quote_max_age_seconds=30)  # simulated age limit (TEST ONLY)


def parity_passed(run: EntryRun) -> EntryRunResult:
    """The Entry run with ATR parity marked PASSED (simulation of a future live gate)."""
    return dataclasses.replace(run.res, atr_parity_status="PASSED")


def signal_engine(
    run: EntryRun,
    *,
    risk: RiskSettings = ZERO_FEES,
    signal: SignalSettings = SIM_SIGNAL,
    parity: bool = True,
    ledger=None,  # noqa: ANN001
) -> SignalEngine:
    """Signal engine on the layers of ``run`` (simulation switches on by default)."""
    res = parity_passed(run) if parity else run.res
    return SignalEngine(
        risk_engine=engine(run, risk, entry_run=res),
        entry_run=res,
        settings=signal,
        leverage_settings=LEVERAGE,
        ledger=ledger,
    )


def soon(touch, seconds: float = 2.0) -> pd.Timestamp:  # noqa: ANN001
    """Processing instant ``seconds`` after the touch was observed."""
    return touch.observed_at + pd.Timedelta(seconds=seconds)
