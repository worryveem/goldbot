"""Hand-built fixtures for the Dow Engine tests (TEST DATA ONLY).

Two kinds of input:

- **Hand cases** (``Case``): bars written by hand (closes, plus explicit wick prices on the
  pivot / test bars) and Structural pivots placed by hand on those bars. The Swing result
  that carries them is assembled directly, so the Dow logic is tested in isolation with
  expected outcomes computed by hand in each test. Pivot prices are always the real High /
  Low of their bar (the engine checks that, SWING-004).
- **Real Swing output** on the closed-form ``formula_rows`` series (swing_fixtures), for
  properties that must hold for any data (batch = replay, truncation, restart).

Nothing is random and nothing imitates real market data. Bar times follow the broker model
of ``md_fixtures`` (H1 server hours 01..22, H4 server 00/04/.../20).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import pandas as pd

from gold_forecast.market_data.models import CandleSeries, Timeframe
from gold_forecast.strategy.dow import DowRunResult, DowSettings, SameBarOrder, analyze_dow
from gold_forecast.strategy.swing import (
    InputMode,
    LevelResult,
    PivotKind,
    SwingLevel,
    SwingPivot,
    SwingRunResult,
    SwingSettings,
    SwingStatus,
)
from gold_forecast.strategy.swing.models import pivot_swing_id
from swing_fixtures import SYMBOL, frame_from_rows, h1_weeks, h4_weeks, make_series

UPDATED = DowSettings(same_bar_order=SameBarOrder.UPDATED_PROTECTION)
PRIOR = DowSettings(same_bar_order=SameBarOrder.PRIOR_PROTECTION)
PAD = 0.1  # wick added above/below the body of bars without an explicit wick
MIRROR = 200.0  # price mirror for the DOWN versions of the UP scenarios

Row = tuple[float, float, float, float]
PivotSpec = tuple[str, int, int]  # ("H" | "L", pivot bar, confirmation bar)


def rows_from_closes(
    closes: Sequence[float],
    highs: Mapping[int, float] | None = None,
    lows: Mapping[int, float] | None = None,
) -> list[Row]:
    """Bars with open = previous close; wicks = body +/- PAD unless given explicitly."""
    highs, lows = dict(highs or {}), dict(lows or {})
    rows: list[Row] = []
    for i, close in enumerate(closes):
        open_ = closes[i - 1] if i else close
        high = highs.get(i, max(open_, close) + PAD)
        low = lows.get(i, min(open_, close) - PAD)
        if high < max(open_, close) or low > min(open_, close):
            raise ValueError(f"bar {i}: wick inside the body ({open_}, {high}, {low}, {close})")
        rows.append((open_, high, low, close))
    return rows


def mirror_rows(rows: Sequence[Row]) -> list[Row]:
    """Price mirror ``p -> MIRROR - p`` (High and Low swap)."""
    return [(MIRROR - o, MIRROR - lo, MIRROR - h, MIRROR - c) for o, h, lo, c in rows]


def mirror_specs(specs: Sequence[PivotSpec]) -> list[PivotSpec]:
    """Pivot kinds swap under the price mirror."""
    return [("L" if k == "H" else "H", p, c) for k, p, c in specs]


@dataclass
class Case:
    """A hand case: bars + hand-placed pivots, wrapped as a Swing result."""

    rows: list[Row]
    specs: list[PivotSpec]
    timeframe: str = "H1"
    atr: float = 1.0
    warmup: int = 1
    status: SwingStatus | None = None
    minor_specs: list[PivotSpec] = field(default_factory=list)
    tick: float = 0.01
    skip: tuple[int, ...] = ()  # slots of the broker time grid with no bar (missing data)
    symbol: str = SYMBOL  # GEN-02: nothing in the engine depends on XAUUSD

    @property
    def tf(self) -> Timeframe:
        return Timeframe.parse(self.timeframe)

    @property
    def swing_settings(self) -> SwingSettings:
        return SwingSettings(warmup_bars=self.warmup)

    def times(self) -> pd.DatetimeIndex:
        n = len(self.rows) + len(self.skip)
        if self.tf is Timeframe.M15:  # four quarters of each trading hour (DEC-M15-001)
            hours = h1_weeks(n // 440 + 1)
            quarters = pd.DatetimeIndex(
                [t + pd.Timedelta(minutes=15 * q) for t in hours for q in range(4)]
            )
            return quarters[:n].delete(list(self.skip))
        per_week = 110 if self.tf is Timeframe.H1 else 30
        weeks = n // per_week + 1
        times = h1_weeks(weeks) if self.tf is Timeframe.H1 else h4_weeks(weeks)
        return times[:n].delete(list(self.skip))

    def series(self) -> CandleSeries:
        return make_series(
            frame_from_rows(self.times(), self.rows), self.timeframe, symbol=self.symbol
        )

    def close_time(self, bar: int) -> pd.Timestamp:
        """Close time of bar ``bar`` (when everything about it becomes known)."""
        return self.times()[bar] + self.tf.duration

    def _pivots(self, specs: Sequence[PivotSpec], level: SwingLevel) -> tuple[SwingPivot, ...]:
        times, settings = self.times(), self.swing_settings
        k = settings.k(level)
        out = []
        for seq, (kind_code, bar, conf) in enumerate(specs):
            kind = PivotKind.HIGH if kind_code == "H" else PivotKind.LOW
            price = self.rows[bar][1] if kind is PivotKind.HIGH else self.rows[bar][2]
            threshold = price - k * self.atr if kind is PivotKind.HIGH else price + k * self.atr
            out.append(
                SwingPivot(
                    swing_id=pivot_swing_id(
                        self.symbol, self.tf, level, kind, times[bar], settings.algorithm_id
                    ),
                    symbol=self.symbol,
                    timeframe=self.tf,
                    level=level,
                    kind=kind,
                    price=price,
                    pivot_time=times[bar],
                    pivot_bar_index=bar,
                    confirmed_time=times[conf] + self.tf.duration,
                    confirmation_bar_time=times[conf],
                    confirmation_bar_index=conf,
                    confirmation_close=self.rows[conf][3],
                    threshold=threshold,
                    atr_at_pivot=self.atr,
                    k=k,
                    sequence=seq,
                    bootstrap=seq == 0,
                    in_warmup=conf < self.warmup,
                    crosses_long_unclassified_gap=False,
                    algorithm_id=settings.algorithm_id,
                    params_hash=settings.params_hash,
                    atr_source="hand",
                    atr_parity_status="UNVERIFIED",
                )
            )
        return tuple(out)

    def swing(self, series: CandleSeries | None = None) -> SwingRunResult:
        series = series or self.series()
        n = len(series.frame)
        if self.status is not None:
            status = self.status
        else:
            status = SwingStatus.READY if n >= self.warmup else SwingStatus.WARMING_UP
        structural = tuple(p for p in self._pivots(self.specs, SwingLevel.STRUCTURAL))
        minor = self._pivots(self.minor_specs, SwingLevel.MINOR)
        return SwingRunResult(
            symbol=self.symbol,
            timeframe=self.tf,
            mode=InputMode.HISTORICAL,
            status=status,
            reasons=(),
            notes=(),
            as_of=series.as_of,
            analysis_start_utc=series.frame.index[0],
            warmup_bars=self.warmup,
            bars_processed=n,
            last_bar_time=series.frame.index[-1],
            minor=LevelResult(self.symbol, self.tf, SwingLevel.MINOR, 1.5, pivots=minor),
            structural=LevelResult(self.symbol, self.tf, SwingLevel.STRUCTURAL, 3.0, structural),
            gaps=(),
            tick_size=self.tick,
            atr_parity_status="UNVERIFIED",
            snapshot=None,
        )

    def truncated(self, bars: int) -> Case:
        """The case as observed after ``bars`` closed bars (pivots confirmed by then only)."""
        return Case(
            rows=self.rows[:bars],
            specs=[s for s in self.specs if s[2] < bars],
            timeframe=self.timeframe,
            atr=self.atr,
            warmup=self.warmup,
            status=self.status,
            minor_specs=[s for s in self.minor_specs if s[2] < bars],
            tick=self.tick,
            skip=tuple(i for i in self.skip if i < bars + len(self.skip)),
            symbol=self.symbol,
        )

    def mirrored(self) -> Case:
        """DOWN version of an UP case (and vice versa)."""
        return Case(
            rows=mirror_rows(self.rows),
            specs=mirror_specs(self.specs),
            timeframe=self.timeframe,
            atr=self.atr,
            warmup=self.warmup,
            status=self.status,
            minor_specs=mirror_specs(self.minor_specs),
            tick=self.tick,
            skip=self.skip,
            symbol=self.symbol,
        )

    def run(self, settings: DowSettings = UPDATED) -> DowRunResult:
        series = self.series()
        return analyze_dow(
            series, self.swing(series), settings=settings, swing_settings=self.swing_settings
        )


# -- the base UP scenario ---------------------------------------------------------------
#
# bar : close   pivot (bar price)                   confirmed on   label  -> Dow (UPDATED)
#   1 :  96     L0 low  95                          bar 2          FIRST
#   3 : 104     H0 high 105                         bar 4          FIRST
#   5 :  98     L1 low  97                          bar 6          HL (97 > 95)
#   7 : 108     H1 high 109                         bar 8          HH -> UP, protected HL = L1 97
#   9 : 100     L2 low  99                          bar 10         HL (no change: no new HH yet)
#  11 : 110     H2 high 111                         bar 12         HH -> protected HL := L2 99
# Bars 13, 14 close 103, 101 (lows 102.9, 100.9): a deep correction, still above 99.

UP_CLOSES = [100, 96, 100, 104, 101, 98, 103, 108, 104, 100, 105, 110, 106, 103, 101]
UP_HIGHS = {3: 105.0, 7: 109.0, 11: 111.0}
UP_LOWS = {1: 95.0, 5: 97.0, 9: 99.0}
UP_SPECS: list[PivotSpec] = [
    ("L", 1, 2),
    ("H", 3, 4),
    ("L", 5, 6),
    ("H", 7, 8),
    ("L", 9, 10),
    ("H", 11, 12),
]


def up_case(
    extra_closes: Sequence[float] = (),
    *,
    highs: Mapping[int, float] | None = None,
    lows: Mapping[int, float] | None = None,
    extra_specs: Sequence[PivotSpec] = (),
    closes: Sequence[float] | None = None,
    **kwargs,  # noqa: ANN003
) -> Case:
    """The base UP scenario, optionally extended by more bars / pivots / wick overrides."""
    base = list(closes) if closes is not None else list(UP_CLOSES)
    return Case(
        rows=rows_from_closes(
            base + list(extra_closes), {**UP_HIGHS, **(highs or {})}, {**UP_LOWS, **(lows or {})}
        ),
        specs=UP_SPECS + list(extra_specs),
        **kwargs,
    )
