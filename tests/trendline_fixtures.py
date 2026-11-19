"""Hand-built fixtures for the Trendline Engine tests (TEST DATA ONLY).

Built on ``dow_fixtures.Case``: bars written by hand plus Structural pivots placed by hand,
run through the real Dow Engine, then through the Trendline Engine. Expected lines, break
bars and statuses are computed by hand in the comments below and in each test (ENG-60).
Nothing is random and nothing imitates real market data.
"""

from __future__ import annotations

from dataclasses import dataclass

from dow_fixtures import Case, PivotSpec, rows_from_closes
from gold_forecast.market_data.models import CandleSeries
from gold_forecast.strategy.dow import DowRunResult
from gold_forecast.strategy.swing import SwingRunResult
from gold_forecast.strategy.trendline import (
    TrendlineEngine,
    TrendlineRunResult,
    TrendlineSettings,
    analyze_trendlines,
)

SETTINGS = TrendlineSettings()


@dataclass
class Run:
    """All layers of one hand case."""

    case: Case
    series: CandleSeries
    swing: SwingRunResult
    dow: DowRunResult
    tl: TrendlineRunResult


def run(case: Case, engine: TrendlineEngine | None = None) -> Run:
    """Swing (hand) -> Dow (real) -> Trendline (real, batch unless ``engine`` is given)."""
    series = case.series()
    swing = case.swing(series)
    dow = case.run()
    tl = (
        engine.update(series, swing, dow)
        if engine is not None
        else analyze_trendlines(series, swing, dow, settings=SETTINGS)
    )
    return Run(case, series, swing, dow, tl)


# -- scenario T: active BULL line deactivated by Dow, then a BEAR line born in TRANSITION ---
#
# bar : close  pivot (price)               conf  Dow label  trendline
#   1 :  96    L0 low 95                   2     FIRST
#   3 : 104    H0 high 105                 4     FIRST
#   5 :  98    L1 low 97                   6     HL        candidate (L0, H0, L1)
#   7 : 108    (close 108 > 105)                           v1 born, Dow UNDETERMINED -> INACTIVE
#   7 :        H1 high 109                 8     HH -> UP
#   9 : 100    L2 low 97.5                 10    HL        candidate (L1, H1, L2)
#  11 : 110    (close 110 > 109)                           v2 born ACTIVE, line 97 + 0.125*(i-5)
#  12 : 112    H2 high 113                 14    HH        protected HL := L2 97.5
#  15 : 104    L3 low 103                  17    HL        candidate (L2, H2, L3)
#  18 : 112    H3 high 114 (close < 113)   20    HH        candidate EXPIRED; protected := L3
#  21 : 101    close 101 < 103 -> Dow TRANSITION; line(21) = 99 < 101 -> v2 INACTIVE_DOW
#  22 : 100    L4 low 99.5                 24    LL        BULL anchor rejected (LL)
#  25 : 108    H4 high 109                 27    LH        BEAR candidate (H3, L4, H4)
#  28 :  99    close 99 < 99.5 -> BEAR v1 born while TRANSITION -> INACTIVE_DOW

T_CLOSES = [100, 96, 100, 104, 101, 98, 103, 108, 104, 100, 105, 110, 112, 108, 106, 104, 107]
T_CLOSES += [109, 112, 110, 107, 101, 100, 103, 105, 108, 105, 102, 99]
T_HIGHS = {3: 105.0, 7: 109.0, 12: 113.0, 18: 114.0, 25: 109.0}
T_LOWS = {1: 95.0, 5: 97.0, 9: 97.5, 15: 103.0, 22: 99.5}
T_SPECS: list[PivotSpec] = [
    ("L", 1, 2),
    ("H", 3, 4),
    ("L", 5, 6),
    ("H", 7, 8),
    ("L", 9, 10),
    ("H", 12, 14),
    ("L", 15, 17),
    ("H", 18, 20),
    ("L", 22, 24),
    ("H", 25, 27),
]


def transition_case(**kwargs) -> Case:  # noqa: ANN003
    """Scenario T (see table above)."""
    return Case(rows=rows_from_closes(T_CLOSES, T_HIGHS, T_LOWS), specs=list(T_SPECS), **kwargs)


# -- scenario S: v2 superseded by v3 ---------------------------------------------------------
# Scenario T up to bar 17, then bar 18 closes 114 > H2 113 -> v3 through L2 (9, 97.5) and
# L3 (15, 103) born ACTIVE on bar 18 (Dow UP) and supersedes v2; bar 19 closes 112.

S_CLOSES = T_CLOSES[:18] + [114, 112]
S_HIGHS = {3: 105.0, 7: 109.0, 12: 113.0}
S_SPECS = T_SPECS[:7]


def supersede_case(**kwargs) -> Case:  # noqa: ANN003
    """Scenario S (see comment above)."""
    return Case(rows=rows_from_closes(S_CLOSES, S_HIGHS, T_LOWS), specs=list(S_SPECS), **kwargs)


def padded(case: Case, pad: int, price: float = 100.0) -> Case:
    """``case`` shifted right by ``pad`` flat bars (no pivot on them)."""
    flat = [(price, price + 0.1, price - 0.1, price)] * pad
    first_open = case.rows[0][0]
    if first_open != price:
        raise ValueError("pad price must equal the first open of the case")
    return Case(
        rows=flat + list(case.rows),
        specs=[(k, p + pad, c + pad) for k, p, c in case.specs],
        timeframe=case.timeframe,
        atr=case.atr,
        warmup=case.warmup,
        tick=case.tick,
        symbol=case.symbol,
    )
