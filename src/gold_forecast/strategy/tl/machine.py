"""Closed-bar state machine of the Trendline Strategy V2 (DEC-STRAT-002).

One ``step`` = the close of one bar ``i``, in this fixed order (TL2-017):

1. Dow invalidation (TL2-007): UP and ``Close_i < Protected_HL * (1 - pct)`` (DOWN:
   ``Close_i > Protected_LH * (1 + pct)``) -> NEUTRAL, the same-direction lines INVALIDATED
   (processed first: a bar that both pierces the line and breaks the protection gives
   INVALIDATED, never WEAKENED - TL2-014);
2. body swings confirmed by this close (pivot ``i - 1``, TL2-001...003) -> alternating
   sequence and labels (TL2-004, TL2-005) -> Dow state and Protected level (TL2-005/006);
3. existing lines: Dow turned to the opposite direction -> INVALIDATED; ACTIVE line with the
   whole body of bar ``i`` beyond it -> WEAKENED (TL2-013);
4. new line: last two same-kind swings ``A``, ``C`` of the sequence with ``C`` beyond ``A``
   and the first close beyond the swing ``B`` between them (owner: "phá được đỉnh là nối luôn
   2 HL") -> line A-C, the previous live line of that direction SUPERSEDED (TL2-009...011);
5. approaches: an ACTIVE line without a live approach is armed by a bar whose body lies
   wholly outside the band on the trading side, opened after the last touch (TL2-019).

Only bars closed at or before ``i`` are read; nothing published at bar ``i`` ever changes
afterwards (no repaint, TL2-018). The machine knows touches only through ``consume`` (live:
replayed from the Signal ledger; backtest: the bar model), so replaying the same bars with
the same consumptions always gives the same states and ids.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from gold_forecast.strategy.dow.models import StructureLabel
from gold_forecast.strategy.swing.equality import normalized_difference
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.tl.models import (
    Approach,
    BarState,
    BodySwing,
    DowTrend,
    LineDirection,
    LineStatus,
    ProtectedLevel,
    SequenceSwing,
    StatusChange,
    Trendline,
    short_hash,
)
from gold_forecast.strategy.tl.settings import TlStrategySettings

_HIGHER = {PivotKind.HIGH: StructureLabel.HH, PivotKind.LOW: StructureLabel.HL}
_LOWER = {PivotKind.HIGH: StructureLabel.LH, PivotKind.LOW: StructureLabel.LL}
_EQUAL = {PivotKind.HIGH: StructureLabel.EH, PivotKind.LOW: StructureLabel.EL}


def above(a: float, b: float, tick: float) -> bool:
    """``a > b`` strictly at normalized tick precision (equality never counts)."""
    return normalized_difference(a, b, tick) > 0.0


def touch_half_width(atr14: float, spread: float, tick: float, s: TlStrategySettings) -> float:
    """``h = max(0.10*ATR14, 2*spread, 2*tick)`` (TREND-011 / ENTRY-003)."""
    return max(s.touch_atr_mult * atr14, s.touch_spread_mult * spread, s.touch_tick_mult * tick)


@dataclass
class _Line:
    line: Trendline
    history: list[StatusChange]
    approaches: list[Approach] = field(default_factory=list)
    last_touch_at: pd.Timestamp | None = None

    @property
    def status(self) -> LineStatus:
        return self.history[-1].status

    def freeze(self) -> Trendline:
        return replace(self.line, history=tuple(self.history))


class TlMachine:
    """Bar-by-bar strategy state of one closed-bar series (see module docstring).

    ``frame``: closed bars from the analysis anchor (index = open time, UTC). ``atr`` /
    ``spreads``: ATR14 (SWING-016, may use bars before the anchor) and the bar spread in price
    units, aligned with ``frame``. ``consumed``: approach id -> touch time (Signal ledger).
    """

    def __init__(
        self,
        frame: pd.DataFrame,
        *,
        bar: pd.Timedelta,
        atr: np.ndarray,
        spreads: np.ndarray,
        tick_size: float,
        settings: TlStrategySettings,
        consumed: Mapping[str, pd.Timestamp] | None = None,
    ) -> None:
        if not (math.isfinite(tick_size) and tick_size > 0):
            raise ValueError("tick_size must be > 0")
        n = len(frame)
        if len(atr) != n or len(spreads) != n:
            raise ValueError("atr / spreads must align with the frame")
        self.settings = settings
        self.tick = float(tick_size)
        self.bar = bar
        self.open_times = pd.DatetimeIndex(frame.index)
        self.close_times = self.open_times + bar
        o = frame["open"].to_numpy(dtype="float64")
        c = frame["close"].to_numpy(dtype="float64")
        self.closes = c
        self.highs = frame["high"].to_numpy(dtype="float64")
        self.lows = frame["low"].to_numpy(dtype="float64")
        self.body_high = np.maximum(o, c)
        self.body_low = np.minimum(o, c)
        self.atr = np.asarray(atr, dtype="float64")
        self.spreads = np.asarray(spreads, dtype="float64")
        self.consumed: dict[str, pd.Timestamp] = dict(consumed or {})
        self.n = n
        self.next_index = 0
        self.trend = DowTrend.NEUTRAL
        self.trend_since: pd.Timestamp | None = None
        self.protected: ProtectedLevel | None = None
        self.last_invalidation: int | None = None
        self.sequence: tuple[SequenceSwing, ...] = ()
        self.swings: list[BodySwing] = []
        self.lines: dict[str, _Line] = {}
        self.used_pairs: set[tuple[str, str]] = set()
        self.states: list[BarState] = []
        self.events: list[dict] = []

    # -- public ---------------------------------------------------------------------------
    def run(self) -> TlMachine:
        while self.next_index < self.n:
            self.step()
        return self

    def consume(self, approach_id: str, at: pd.Timestamp) -> None:
        """A first touch of ``approach_id`` at ``at`` (it is never touchable again)."""
        self.consumed.setdefault(approach_id, at)
        for rec in self.lines.values():
            for k, ap in enumerate(rec.approaches):
                if ap.approach_id == approach_id and ap.consumed_at is None:
                    rec.approaches[k] = replace(ap, consumed_at=at)
                    rec.last_touch_at = at

    def trendlines(self) -> tuple[Trendline, ...]:
        return tuple(rec.freeze() for rec in self.lines.values())

    def approaches(self) -> tuple[Approach, ...]:
        return tuple(ap for rec in self.lines.values() for ap in rec.approaches)

    def step(self) -> BarState:
        i = self.next_index
        if i >= self.n:
            raise IndexError("no bar left")
        self._invalidation(i)
        self._swings(i)
        self._existing_lines(i)
        self._new_lines(i)
        self._arm(i)
        state = BarState(
            index=i,
            as_of=self.close_times[i],
            trend=self.trend,
            trend_since=self.trend_since,
            protected=self.protected,
            last_invalidation_index=self.last_invalidation,
            sequence=self.sequence,
            live_lines=tuple(
                (lid, rec.status) for lid, rec in self.lines.items() if not rec.status.terminal
            ),
            approaches=tuple(
                ap
                for rec in self.lines.values()
                if rec.status is LineStatus.ACTIVE
                for ap in rec.approaches
                if ap.live_at(self.close_times[i])
            ),
        )
        self.states.append(state)
        self.next_index = i + 1
        return state

    # -- 1. Dow invalidation ----------------------------------------------------------------
    def _invalidation(self, i: int) -> None:
        p, pct, close = self.protected, self.settings.dow_break_pct, float(self.closes[i])
        if p is None or self.trend is DowTrend.NEUTRAL:
            return
        level = p.swing.body_price
        if self.trend is DowTrend.UP:
            broken = above(level * (1.0 - pct), close, self.tick)
        else:
            broken = above(close, level * (1.0 + pct), self.tick)
        if not broken:
            return
        old = self.trend
        self._set_trend(DowTrend.NEUTRAL, i)
        self.last_invalidation = i
        self.protected = None
        self.events.append(
            {"bar_index": i, "event": f"DOW_{old.value}_INVALIDATED", "protected": p.to_dict()}
        )
        direction = LineDirection.BULLISH if old is DowTrend.UP else LineDirection.BEARISH
        for rec in self.lines.values():
            if rec.line.direction is direction and not rec.status.terminal:
                self._change(rec, LineStatus.INVALIDATED, i, "dow_protected_break")

    # -- 2. swings, sequence, Dow ---------------------------------------------------------------
    def _swings(self, i: int) -> None:
        j = i - 1
        if j < 1:
            return
        found: list[BodySwing] = []
        t = self.tick
        bh, bl = self.body_high, self.body_low
        if above(bh[j], bh[j - 1], t) and above(bh[j], bh[i], t):
            found.append(self._swing(PivotKind.HIGH, j, i))
        if above(bl[j - 1], bl[j], t) and above(bl[i], bl[j], t):
            found.append(self._swing(PivotKind.LOW, j, i))
        if len(found) == 2 and self.sequence and self.sequence[-1].kind is PivotKind.HIGH:
            found.reverse()  # outside bar: continue the alternation (LOW after a HIGH)
        for s in found:
            self.swings.append(s)
            self._add_to_sequence(s)
            self._evaluate_trend(i)

    def _swing(self, kind: PivotKind, j: int, i: int) -> BodySwing:
        high = kind is PivotKind.HIGH
        t = self.open_times[j]
        return BodySwing(
            swing_id=f"{kind.value[0]}-{t.strftime('%Y%m%dT%H%M')}",
            kind=kind,
            bar_index=j,
            pivot_time=t,
            body_price=float(self.body_high[j] if high else self.body_low[j]),
            wick_price=float(self.highs[j] if high else self.lows[j]),
            confirmed_index=i,
            confirmed_at=self.close_times[i],
        )

    def _label(self, s: BodySwing, previous: BodySwing | None) -> tuple[StructureLabel, str | None]:
        if previous is None:
            return StructureLabel.FIRST, None
        diff = normalized_difference(s.body_price, previous.body_price, self.tick)
        if diff > 0:
            return _HIGHER[s.kind], previous.swing_id
        if diff < 0:
            return _LOWER[s.kind], previous.swing_id
        return _EQUAL[s.kind], previous.swing_id

    def _add_to_sequence(self, s: BodySwing) -> None:
        seq = list(self.sequence)
        if seq and seq[-1].kind is s.kind:
            last = seq[-1].swing
            diff = normalized_difference(s.body_price, last.body_price, self.tick)
            more_extreme = diff >= 0 if s.kind is PivotKind.HIGH else diff <= 0
            if not more_extreme:
                return  # a less extreme same-kind swing does not enter the sequence
            seq.pop()  # TL2-004: keep the more extreme, the later one on a tie
        previous = next((x.swing for x in reversed(seq) if x.kind is s.kind), None)
        label, ref = self._label(s, previous)
        number = seq[-1].sequence + 1 if seq else 0
        seq.append(SequenceSwing(s, label, ref, number, s.confirmed_index, s.confirmed_at))
        self.sequence = tuple(seq)

    def _latest(self, kind: PivotKind) -> tuple[int, SequenceSwing] | None:
        for k in range(len(self.sequence) - 1, -1, -1):
            if self.sequence[k].kind is kind:
                return k, self.sequence[k]
        return None

    def _protection_for(self, trend: DowTrend, i: int) -> ProtectedLevel | None:
        """UP: swing low directly preceding the latest HH; DOWN: high before the latest LL."""
        kind = PivotKind.HIGH if trend is DowTrend.UP else PivotKind.LOW
        found = self._latest(kind)
        if found is None or found[0] == 0:
            return None
        k, extreme = found
        before = self.sequence[k - 1].swing
        return ProtectedLevel(
            swing=before,
            role="PROTECTED_HL" if trend is DowTrend.UP else "PROTECTED_LH",
            led_to_swing_id=extreme.swing.swing_id,
            designated_at=self.close_times[i],
            designated_index=i,
        )

    def _evaluate_trend(self, i: int) -> None:
        high, low = self._latest(PivotKind.HIGH), self._latest(PivotKind.LOW)
        if high is None or low is None:
            return
        h, lo = high[1], low[1]
        if self.trend is DowTrend.NEUTRAL:
            completing = max(h.swing.confirmed_index, lo.swing.confirmed_index)
            fresh = self.last_invalidation is None or completing > self.last_invalidation
            if not fresh:
                return  # TL2-008: a new trend needs structure confirmed after the break
            if h.label is StructureLabel.HH and lo.label is StructureLabel.HL:
                self._set_trend(DowTrend.UP, i)
            elif h.label is StructureLabel.LH and lo.label is StructureLabel.LL:
                self._set_trend(DowTrend.DOWN, i)
            else:
                return
            self.protected = self._protection_for(self.trend, i)
            self.events.append({"bar_index": i, "event": f"DOW_{self.trend.value}"})
            return
        extreme = h if self.trend is DowTrend.UP else lo
        wanted = StructureLabel.HH if self.trend is DowTrend.UP else StructureLabel.LL
        if extreme.label is wanted:
            new = self._protection_for(self.trend, i)
            if new is not None and (
                self.protected is None
                or new.swing.swing_id != self.protected.swing.swing_id
                or new.led_to_swing_id != self.protected.led_to_swing_id
            ):
                self.protected = new

    def _set_trend(self, trend: DowTrend, i: int) -> None:
        self.trend = trend
        self.trend_since = self.close_times[i]

    # -- 3. existing lines ----------------------------------------------------------------------
    def _existing_lines(self, i: int) -> None:
        t = self.tick
        for rec in self.lines.values():
            if rec.status.terminal:
                continue
            opposite = DowTrend.DOWN if rec.line.direction is LineDirection.BULLISH else DowTrend.UP
            if self.trend is opposite:
                self._change(rec, LineStatus.INVALIDATED, i, "dow_opposite_direction")
                continue
            if rec.status is not LineStatus.ACTIVE:
                continue
            value = rec.line.value_at(i)
            if rec.line.direction is LineDirection.BULLISH:
                pierced = above(value, self.body_high[i], t)  # whole body below the line
            else:
                pierced = above(self.body_low[i], value, t)  # whole body above the line
            if pierced:
                self._change(rec, LineStatus.WEAKENED, i, "close_body_beyond_line")

    # -- 4. new lines ---------------------------------------------------------------------------
    def _new_lines(self, i: int) -> None:
        self._try_line(LineDirection.BULLISH, i)
        self._try_line(LineDirection.BEARISH, i)

    def _try_line(self, direction: LineDirection, i: int) -> None:
        bull = direction is LineDirection.BULLISH
        if self.trend is (DowTrend.DOWN if bull else DowTrend.UP):
            return  # a line against the Dow is never born (TL2-016)
        kind = PivotKind.LOW if bull else PivotKind.HIGH
        idx = [k for k, x in enumerate(self.sequence) if x.kind is kind]
        if len(idx) < 2:
            return
        ka, kc = idx[-2], idx[-1]
        if kc - ka != 2:
            return
        a, b, c = (self.sequence[k].swing for k in (ka, ka + 1, kc))
        if (a.swing_id, c.swing_id) in self.used_pairs or c.confirmed_index > i:
            return
        t, close = self.tick, float(self.closes[i])
        if bull and not (above(c.body_price, a.body_price, t) and above(close, b.body_price, t)):
            return
        if not bull and not (
            above(a.body_price, c.body_price, t) and above(b.body_price, close, t)
        ):
            return
        self.used_pairs.add((a.swing_id, c.swing_id))
        created = self.close_times[i]
        for rec in self.lines.values():
            if rec.line.direction is direction and not rec.status.terminal:
                self._change(rec, LineStatus.SUPERSEDED, i, "newer_line_same_direction")
        line = Trendline(
            line_id=f"tl_{short_hash(direction.value, a.swing_id, c.swing_id, self.open_times[i])}",
            direction=direction,
            a=a,
            b=b,
            c=c,
            d_bar_index=i,
            d_time=self.open_times[i],
            created_at=created,
        )
        born = StatusChange(LineStatus.ACTIVE, created, i, "abcd_break_of_b")
        self.lines[line.line_id] = _Line(line, [born])
        self.events.append({"bar_index": i, "event": "LINE_CREATED", "line_id": line.line_id})

    # -- 5. approaches --------------------------------------------------------------------------
    def _arm(self, i: int) -> None:
        t, s = self.tick, self.settings
        for rec in self.lines.values():
            if rec.status is not LineStatus.ACTIVE:
                continue
            close_i = self.close_times[i]
            if any(ap.live_at(close_i) for ap in rec.approaches):
                continue
            if any(ap.consumed_at is None and ap.armed_at <= close_i for ap in rec.approaches):
                continue
            if rec.last_touch_at is not None and self.open_times[i] < rec.last_touch_at:
                continue  # the reset bar opens after the previous touch
            atr = float(self.atr[i])
            spread = float(self.spreads[i])
            if not (math.isfinite(atr) and atr > 0 and math.isfinite(spread) and spread >= 0):
                continue
            h = touch_half_width(atr, spread, t, s)
            value = rec.line.value_at(i)
            if rec.line.direction is LineDirection.BULLISH:
                outside = above(self.body_low[i], value + h, t)
            else:
                outside = above(value - h, self.body_high[i], t)
            if not outside:
                continue
            number = len(rec.approaches) + 1
            aid = f"{rec.line.line_id}_a{number}"
            ap = Approach(
                approach_id=aid,
                line_id=rec.line.line_id,
                number=number,
                side=rec.line.direction.side,
                armed_index=i,
                armed_at=close_i,
                atr14=atr,
                half_width=h,
                spread_at_arm=spread,
                tick_size=t,
                consumed_at=self.consumed.get(aid),
            )
            rec.approaches.append(ap)
            if ap.consumed_at is not None:
                rec.last_touch_at = ap.consumed_at

    # -- helpers --------------------------------------------------------------------------------
    def _change(self, rec: _Line, status: LineStatus, i: int, reason: str) -> None:
        if rec.status.terminal or rec.status is status:
            return
        rec.history.append(StatusChange(status, self.close_times[i], i, reason))
        self.events.append(
            {
                "bar_index": i,
                "event": f"LINE_{status.value}",
                "line_id": rec.line.line_id,
                "reason": reason,
            }
        )
