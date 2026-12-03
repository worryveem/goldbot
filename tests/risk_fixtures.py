"""Hand-built fixtures for the SL / TP / Risk Engine tests (TEST DATA ONLY).

Built on ``entry_fixtures`` scenario E (UP) and its mirror (DOWN): bars and Structural pivots
written by hand, run through the real Dow, Trendline and Entry Engines; touches come from the
real Entry touch layer, either a hand-written quote or the closed-bar replay. Expected
prices are computed by hand below (tick 0.01, bar spread 0.30, slippage 1 tick = 0.01).

BUY confluence at the close of bar 51 (TRENDLINE n RETEST analysis [97.275, 98.1]),
quote Bid 97.8 / Ask 98.1 (spread 0.30) -> Ask band [97.575, 98.4]:

    ATR14 (candidate, bar 51)        3.914285...      (SWING-016 on the hand bars)
    worst entry E (RISK-003)         98.4
    stop pivot (RISK-015)            L2 HL 97.5 (confirmed bar 50) < 97.575
    buffer (RISK-001)                max(0.25*3.9143, 0.30, 0.02) = 0.978571...
    SL = floor(97.5 - 0.978571)      96.52            (RISK-016: away from entry)
    risk_net (fee 0)                 98.4 - 96.52 + 2*0.01 = 1.90
    TP_2R = 3E - 2SL + 6s            102.22           (on the grid)
    levels at creation (RISK-009)    H0 105 (bar 43), H1 109 (bar 47); obstacles: none
    L (RISK-012) = 105, TP_ext = floor(105 - 0.391429) = 104.60
    reward(104.60) = 6.18 -> 3.2526R >= 2.5R; TP_4R = floor(98.42 + 7.6) = 106.02
    TP = 104.60 (TP_EXTENDED), gross R:R = 6.2 / 1.88

SELL mirror (p -> 200 - p), Bid band [101.9, 102.725] (no spread shift for a SELL):

    E = 101.9; LH 102.5 is inside the band (102.5 < 102.725) -> stop pivot LH 103 (bar 45)
    SL = ceil(103 + 0.978571) = 103.98; risk_net = 2.08 + 0.02 = 2.10
    TP_2R = 101.9 - 0.02 - 4.20 = 97.68; L = 95 -> TP_ext = ceil(95.391429) = 95.40
    reward(95.40) = 6.48 -> 3.0857R; TP_4R = ceil(93.48) = 93.48; TP = 95.40

Nothing is random and nothing imitates real market data.
"""

from __future__ import annotations

import dataclasses

import pandas as pd

from entry_fixtures import EntryRun, down_run, up_run
from gold_forecast.market_data.models import MarketQuote, QuoteStatus
from gold_forecast.strategy.entry import TouchEvent, TouchObservation, detect_touches
from gold_forecast.strategy.entry.models import EntryState
from gold_forecast.strategy.risk import FeeModel, RiskEngine, RiskSettings, load_risk_settings

TICK = 0.01
SPREAD = 0.30
REPO_CONFIG = load_risk_settings()  # repository config (Q-108: taker 0.05 % per side)
# RISK-014 scenario: fee data absent -> cost model incomplete -> every setup REJECTED.
CONFIG = dataclasses.replace(REPO_CONFIG, fees=None)
ZERO_FEES = dataclasses.replace(CONFIG, fees=FeeModel(entry_rate=0.0, exit_rate=0.0))


def fees(rate: float) -> RiskSettings:
    """Config with an explicit fee rate per side (test value, not a real exchange fee)."""
    return dataclasses.replace(CONFIG, fees=FeeModel(entry_rate=rate, exit_rate=rate))


def quote(
    state: EntryState, bid: float, *, spread: float = SPREAD, minutes: int = 5
) -> MarketQuote:
    """A VALID hand quote ``minutes`` after the state close."""
    t = state.as_of + pd.Timedelta(minutes=minutes)
    return MarketQuote(
        symbol=state.symbol,
        status=QuoteStatus.VALID,
        received_at=t,
        bid=bid,
        ask=bid + spread,
        quote_time=t,
        point=0.01,
    )


def quote_touches(run: EntryRun, bar: int, bid: float, **kwargs) -> tuple[TouchEvent, ...]:  # noqa: ANN003
    """First touches of the state at the close of ``bar`` by one hand quote."""
    state = run.res.state_at(run.close_time(bar))
    return detect_touches(state, TouchObservation.from_quote(quote(state, bid, **kwargs))).events


def engine(run: EntryRun, settings: RiskSettings = ZERO_FEES, **overrides) -> RiskEngine:  # noqa: ANN003
    """Risk engine on the layers of ``run`` (``overrides`` replace inputs)."""
    inputs = {
        "entry_run": run.res,
        "dow_run": run.dow,
        "h1_series": run.series,
        "spec": run.spec,
        "settings": settings,
    }
    inputs.update(overrides)
    return RiskEngine(**inputs)


def buy_confluence(run: EntryRun | None = None, **kwargs) -> tuple[EntryRun, TouchEvent]:  # noqa: ANN003
    """Scenario E, BUY confluence touched by Bid 97.8 after the close of bar 51."""
    run = run or up_run()
    (touch,) = quote_touches(run, 51, kwargs.pop("bid", 97.8), **kwargs)
    return run, touch


def sell_confluence(run: EntryRun | None = None, **kwargs) -> tuple[EntryRun, TouchEvent]:  # noqa: ANN003
    """Mirror of ``buy_confluence``: SELL confluence touched by Bid 102.2."""
    run = run or down_run()
    (touch,) = quote_touches(run, 51, kwargs.pop("bid", 102.2), **kwargs)
    return run, touch
