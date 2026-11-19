"""Hand-built fixtures for the Entry Zone Engine tests (TEST DATA ONLY).

Built on the hand cases of ``dow_fixtures`` / ``trendline_fixtures``: bars written by hand
plus Structural pivots placed by hand, run through the real Dow and Trendline Engines, then
through the Entry Engine. The bar spread is set by hand (default 30 points x point 0.01 =
0.30) so that the frozen half-width is hand-computable:

    h = max(0.10 * ATR14, 2 * 0.30, 2 * 0.01) = 0.60   (ATR14 < 6 on every case bar)

Scenario E (= trendline scenario T padded by 40 flat warm-up bars; padded bar = case bar +
40), Dow H1 UP from bar 48, BULL line v2 ACTIVE from bar 51:

    value(i) = 97 + 0.125 * (i - 45)          (L1 bar 45 = 97, L2 bar 49 = 97.5)

At the close of bar 51 (first eligible bar, H4 UP):
    leg       = L1 97 (bar 45) -> H1 109 (bar 47)       span 12
    1/3, 1/2, 2/3 levels = 105, 103, 101; corridor [101, 105]
    CORRECTION 1/3 [104.4, 105]  1/2 [102.4, 103.6]  2/3 [101, 101.6]   (clipped)
    HL_LH_RETEST L2 97.5 -> [96.9, 98.1]
    TRENDLINE at bar 52: 97.875 -> [97.275, 98.475]
    confluence TRENDLINE n RETEST = [97.275, 98.1] (ENTRY-004)
At the close of bar 54 H2 (113) is confirmed: new leg L2 97.5 -> H2 113 (span 15.5),
levels 107.8333..., 105.25, 102.6666...; the old candidates end with ``leg_replaced``.
Bar 61 closes 101 < protected HL 103 -> Dow TRANSITION (protected structure broken).

The H4 series is the Dow ``up_case`` on H4 extended with closes that stay above its
protected HL (99), so H4 is UP from H4 bar 8 to the end; ``mirrored`` gives the DOWN cases.
Nothing is random and nothing imitates real market data.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import pandas as pd

from dow_fixtures import UP_CLOSES, UPDATED, Case, up_case
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification
from gold_forecast.market_data.validation import detect_candle_gaps
from gold_forecast.strategy.dow import DowRunResult, analyze_dow
from gold_forecast.strategy.entry import EntryRunResult, EntrySettings, analyze_entries
from gold_forecast.strategy.swing import SwingRunResult
from gold_forecast.strategy.swing.models import GapRecord
from gold_forecast.strategy.trendline import TrendlineRunResult, analyze_trendlines
from swing_fixtures import GAP_POLICY, make_series, make_spec
from trendline_fixtures import SETTINGS as TL_SETTINGS
from trendline_fixtures import padded, supersede_case, transition_case

SETTINGS = EntrySettings()
SPREAD_POINTS = 30  # x point 0.01 = 0.30 -> h = 0.60 (see module docstring)
H = 0.6
PAD = 40
H4_EXTRA = [102, 104, 103, 105, 106, 104, 105, 107, 106, 108, 107, 109, 108, 110, 109, 111]


@dataclass
class EntryRun:
    """All layers of one hand case (H1 pipeline + H4 Dow + entry run)."""

    case: Case
    series: CandleSeries
    swing: SwingRunResult
    dow: DowRunResult
    tl: TrendlineRunResult
    h4: DowRunResult
    spec: SymbolSpecification
    res: EntryRunResult

    def close_time(self, bar: int) -> pd.Timestamp:
        """Close time of H1 bar ``bar`` (padded index)."""
        return self.case.close_time(bar)


def series_with_spread(case: Case, spread_points: int | list[int]) -> CandleSeries:
    """``case.series()`` with the bar spread column set by hand (ENTRY-009 input)."""
    frame = case.series().frame.copy()
    if isinstance(spread_points, int):
        frame["spread"] = spread_points
    else:
        frame["spread"] = pd.Series(spread_points, index=frame.index, dtype="int64")
    return make_series(frame, case.timeframe, symbol=case.symbol)


def h4_case(*, mirrored: bool = False, extra: list[float] | None = None, **kwargs) -> Case:  # noqa: ANN003
    """H4 UP (or DOWN when ``mirrored``) over the whole H1 period of the scenarios."""
    case = up_case(extra_closes=H4_EXTRA if extra is None else extra, timeframe="H4", **kwargs)
    return case.mirrored() if mirrored else case


def h4_run(case: Case) -> DowRunResult:
    """Real Dow run of an H4 hand case."""
    return case.run()


def with_detected_gaps(series: CandleSeries, swing: SwingRunResult) -> SwingRunResult:
    """The hand Swing result with the unclassified gaps of ``series`` recorded, the way the
    Swing Engine records them (``detect_candle_gaps`` + ``max_unexpected_gap_hours``)."""
    table = detect_candle_gaps(series.frame, series.timeframe, GAP_POLICY.rules)
    records = tuple(
        GapRecord(
            gap_start=pd.Timestamp(row.gap_start),
            gap_end=pd.Timestamp(row.gap_end),
            gap_hours=float(row.gap_hours),
            missing_open_hours=0,
            category=str(row.category),
            is_long=float(row.gap_hours) > GAP_POLICY.max_unexpected_gap_hours,
        )
        for row in table[table["category"] == "unclassified"].itertuples(index=False)
    )
    return dataclasses.replace(swing, gaps=records)


def entry_run(
    case: Case,
    h4: DowRunResult | Case | None = None,
    *,
    spread_points: int | list[int] = SPREAD_POINTS,
    spec: SymbolSpecification | None = None,
    settings: EntrySettings = SETTINGS,
    detect_gaps: bool = False,
) -> EntryRun:
    """Hand H1 case -> real Dow -> real Trendline -> real Entry (H4 UP unless given)."""
    series = series_with_spread(case, spread_points)
    swing = case.swing(series)
    if detect_gaps:
        swing = with_detected_gaps(series, swing)
    dow = analyze_dow(series, swing, settings=UPDATED, swing_settings=case.swing_settings)
    tl = analyze_trendlines(series, swing, dow, settings=TL_SETTINGS)
    if h4 is None:
        h4 = h4_case()
    h4_result = h4.run() if isinstance(h4, Case) else h4
    spec = spec or make_spec(tick_size=case.tick, symbol=case.symbol)
    res = analyze_entries(series, swing, dow, tl, h4_result, spec, settings=settings)
    return EntryRun(case, series, swing, dow, tl, h4_result, spec, res)


def scenario_e(**kwargs) -> Case:  # noqa: ANN003
    """Scenario E (UP): trendline scenario T padded by 40 warm-up bars."""
    return padded(transition_case(**kwargs), PAD)


def scenario_s(**kwargs) -> Case:  # noqa: ANN003
    """Scenario S (UP, line v2 superseded by v3 on case bar 18) padded by 40 bars."""
    return padded(supersede_case(**kwargs), PAD)


# -- scenario W: shallow pullback (< 1/3) after H2 ------------------------------------------
# Dow up_case bars 0..11 (UP from bar 8, BULL line v2 through L1 (5, 97) and L2 (9, 99) born
# ACTIVE on bar 11), then H2 111 confirmed on bar 12 (close 107.5) and closes that never go
# below 107.4: leg L2 99 -> H2 111 (span 12), levels 107 / 105 / 103, zones
# 1/3 [106.4, 107], 1/2 [104.4, 105.6], 2/3 [103, 103.6]. Nothing reaches them.
W_CLOSES = UP_CLOSES[:12] + [107.5, 108.6, 110.0, 109.2, 109.8, 110.4, 109.6, 110.2, 110.8]
W_CLOSES += [109.9, 110.5, 110.9, 110.3, 110.7, 110.1]


def scenario_w(pad: int = PAD, **kwargs) -> Case:  # noqa: ANN003
    """Scenario W (shallow pullback) padded by ``pad`` flat bars."""
    return padded(up_case(closes=W_CLOSES, **kwargs), pad)


def up_run(**kwargs) -> EntryRun:  # noqa: ANN003
    """Scenario E with H4 UP."""
    return entry_run(scenario_e(), h4_case(), **kwargs)


def down_run(**kwargs) -> EntryRun:  # noqa: ANN003
    """Mirror of scenario E (DOWN, SELL) with H4 DOWN."""
    return entry_run(scenario_e().mirrored(), h4_case(mirrored=True), **kwargs)


def by_source(res: EntryRunResult, source: str, created: int | None = None) -> list:
    """Candidates of one source (optionally created on bar ``created``)."""
    return [
        c
        for c in res.candidates
        if c.source.value == source and (created is None or c.created_bar_index == created)
    ]
