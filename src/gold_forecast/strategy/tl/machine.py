"""Closed-bar state machine of the Trendline Strategy V2 (DEC-STRAT-002).

One ``step`` = the close of one bar ``i``, in this fixed order (TL2-017):

1. Dow invalidation (TL2-007): UP and ``Close_i < Protected_HL * (1 - pct)`` (DOWN:
   ``Close_i > Protected_LH * (1 + pct)``) -> NEUTRAL, the same-direction lines INVALIDATED
   (processed first: a bar that both pierces the line and breaks the protection gives
   INVALIDATED, never WEAKENED - TL2-014);
2. body swings confirmed by this close (pivot ``i - 1``, TL2-001...003) -> confirmed
   structure (TL2-021...024, DEC-STRAT-003): from the latest confirmed pivot ``Z`` the leg
   extreme ``E`` (most extreme opposite swing after ``Z``) and the pullback ``R`` (most extreme
   ``Z``-kind swing after ``E``) are tracked; a close strictly beyond the **body** of ``E``
   confirms ``E`` and ``R`` when ``R`` is beyond ``Z``, the pullback ``E -> R`` is at least
   0.382 of the leg ``Z -> E`` and ``E`` is beyond the previous confirmed extreme; otherwise
   the pullback does not count and ``Z`` stays (owner: "HL cũ vẫn ở A"); a close beyond ``Z``
   by ``dow_break_pct`` confirms ``E`` alone (the turn) -> labels, Dow state and Protected
   level from the confirmed pivots only (TL2-005/006 as amended by TL2-024);
3. existing lines: Dow turned to the opposite direction -> INVALIDATED; ACTIVE line with the
   whole body of bar ``i`` beyond it -> WEAKENED (TL2-013);
4. new line: born from a confirmed pair, ``A`` = the previous confirmed pivot ``Z``, ``B`` =
   ``E``, ``C`` = ``R``, ``D`` = this bar (owner: "chỉ cần xác định được 2 HL là nối",
   "chỉ kẻ trend AC khi xác nhận D") -> the previous live line of that direction SUPERSEDED
   (TL2-009...011);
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
        self.sequence: tuple[SequenceSwing, ...] = ()  # confirmed structure (TL2-021...024)
        self.swings: list[BodySwing] = []  # every 3-bar body swing (TL2-001...003)
        self.anchor: SequenceSwing | None = None  # Z: latest confirmed pivot
        self.prior: SequenceSwing | None = None  # Y: confirmed pivot before Z
        self.extreme: BodySwing | None = None  # E: leg extreme after Z
        self.pullback: BodySwing | None = None  # R: pullback after E
        self.extreme_broken = False  # E closed beyond without a valid pullback
        self.pending_lines: list[tuple[SequenceSwing, SequenceSwing, SequenceSwing]] = []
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
        self._structure(i)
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
            found.reverse()  # outside bar: LOW after a HIGH (same pivot bar, order neutral)
        for s in found:
            self.swings.append(s)
            self._track(s, i)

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

    def _further(self, kind: PivotKind, a: float, b: float) -> bool:
        """``a`` strictly beyond ``b`` in the direction of ``kind`` (HIGH: higher, LOW: lower)."""
        return above(a, b, self.tick) if kind is PivotKind.HIGH else above(b, a, self.tick)

    def _label(self, price: float, kind: PivotKind) -> tuple[StructureLabel, str | None]:
        """HH / HL / LH / LL / EH / EL vs the previous **confirmed** pivot of the same kind."""
        previous = next((x.swing for x in reversed(self.sequence) if x.kind is kind), None)
        if previous is None:
            return StructureLabel.FIRST, None
        diff = normalized_difference(price, previous.body_price, self.tick)
        if diff > 0:
            return _HIGHER[kind], previous.swing_id
        if diff < 0:
            return _LOWER[kind], previous.swing_id
        return _EQUAL[kind], previous.swing_id

    def _confirm(self, s: BodySwing, i: int) -> SequenceSwing:
        label, ref = self._label(s.body_price, s.kind)
        x = SequenceSwing(
            swing=s,
            label=label,
            compared_to=ref,
            sequence=len(self.sequence),
            confirmed_index=i,
            confirmed_at=self.close_times[i],
        )
        self.sequence = (*self.sequence, x)
        return x

    def _track(self, s: BodySwing, i: int) -> None:
        """Fold one body swing into the leg of the anchor ``Z`` (TL2-021...023).

        ``E`` = the most extreme opposite-kind swing after ``Z`` (a strictly further one
        replaces it and restarts the pullback); ``R`` = the most extreme ``Z``-kind swing after
        ``E`` (the later one on a tie). The very first swing seeds ``Z`` (label FIRST).
        """
        z = self.anchor
        if z is None:
            self.anchor = self._confirm(s, i)
            return
        if s.bar_index <= z.swing.bar_index:
            return
        if s.kind is not z.kind:
            e = self.extreme
            if e is None or self._further(s.kind, s.body_price, e.body_price):
                self.extreme, self.pullback, self.extreme_broken = s, None, False
            return
        e, r = self.extreme, self.pullback
        if e is None or self.extreme_broken or s.bar_index <= e.bar_index:
            return
        if r is None or not self._further(e.kind, s.body_price, r.body_price):
            self.pullback = s

    def _reanchor(self, z: SequenceSwing, i: int) -> None:
        """New anchor ``Z``: rebuild ``E`` / ``R`` from the swings already confirmed after it."""
        self.prior, self.anchor = self.anchor, z
        self.extreme = self.pullback = None
        self.extreme_broken = False
        k = len(self.swings)
        while k > 0 and self.swings[k - 1].bar_index > z.swing.bar_index:
            k -= 1
        for s in self.swings[k:]:
            self._track(s, i)

    def _structure(self, i: int) -> None:
        """Confirmation events of the close of bar ``i`` (TL2-021...024).

        Turn: a close beyond ``Z`` by ``dow_break_pct`` (the TL2-007 formula, so in a trend it
        is the Dow break itself) confirms ``E``. Continuation (owner: "1 điểm chỉ xác nhận là
        HL khi từ điểm đó là chân sóng phá HH cũ", close beyond the **body**): a close strictly
        beyond ``E`` confirms ``E`` + ``R`` when ``E`` is beyond the previous confirmed extreme
        ``Y``, ``R`` beyond ``Z`` and ``|E - R| >= pullback_min_ratio * |E - Z|``; else ``E`` is
        absorbed (owner: "nếu không hồi đủ thì không tính là hồi và HL cũ vẫn ở A").
        """
        close, pct = float(self.closes[i]), self.settings.dow_break_pct
        ratio = self.settings.pullback_min_ratio
        for _ in range(4):  # each event re-anchors; a few events per close at most
            z, e = self.anchor, self.extreme
            if z is None or e is None:
                return
            if z.kind is PivotKind.LOW:
                turn = above(z.swing.body_price * (1.0 - pct), close, self.tick)
            else:
                turn = above(close, z.swing.body_price * (1.0 + pct), self.tick)
            if turn:  # a turn never starts a trend: only a confirmed pair does (TL2-024)
                self._reanchor(self._confirm(e, i), i)
                continue
            if self.extreme_broken or not self._further(e.kind, close, e.body_price):
                return
            y = self.prior
            if y is not None and not self._further(e.kind, e.body_price, y.swing.body_price):
                return  # the leg has not passed the previous extreme yet
            r = self.pullback
            valid = (
                r is not None
                and self._further(e.kind, r.body_price, z.swing.body_price)
                and not above(
                    ratio * abs(e.body_price - z.swing.body_price),
                    abs(e.body_price - r.body_price),
                    self.tick,
                )
            )
            if not valid:
                self.extreme_broken, self.pullback = True, None
                return
            confirmed_e = self._confirm(e, i)
            confirmed_r = self._confirm(r, i)
            self.prior, self.anchor = z, confirmed_e
            self._reanchor(confirmed_r, i)
            self._evaluate_trend(i)
            self.pending_lines.append((z, confirmed_e, confirmed_r))

    def _evaluate_trend(self, i: int) -> None:
        """Dow state after a confirmed pair, from the confirmed pivots only (TL2-005 / TL2-008 /
        TL2-024): a bull pair gives HH + HL -> UP, a bear pair LL + LH -> DOWN."""
        high = next((x for x in reversed(self.sequence) if x.kind is PivotKind.HIGH), None)
        low = next((x for x in reversed(self.sequence) if x.kind is PivotKind.LOW), None)
        if high is None or low is None:
            return
        if self.trend is DowTrend.NEUTRAL:
            if self.last_invalidation is not None and i <= self.last_invalidation:
                return  # TL2-008: a new trend needs structure confirmed after the break
            if high.label is StructureLabel.HH and low.label is StructureLabel.HL:
                self._set_trend(DowTrend.UP, i)
            elif high.label is StructureLabel.LH and low.label is StructureLabel.LL:
                self._set_trend(DowTrend.DOWN, i)
            else:
                return
            self.events.append({"bar_index": i, "event": f"DOW_{self.trend.value}"})
        self._protect(i)

    def _protect(self, i: int) -> None:
        """Protected HL (UP) / LH (DOWN) = the anchor ``Z``, the confirmed pivot whose wave
        closed beyond the previous extreme ``Y`` (TL2-006 as amended by TL2-024)."""
        if self.trend is DowTrend.NEUTRAL:
            return
        z, y = self.anchor, self.prior
        want = PivotKind.LOW if self.trend is DowTrend.UP else PivotKind.HIGH
        if z is None or y is None or z.kind is not want:
            return
        if self.protected is not None and self.protected.swing.swing_id == z.swing.swing_id:
            return
        self.protected = ProtectedLevel(
            swing=z.swing,
            role="PROTECTED_HL" if self.trend is DowTrend.UP else "PROTECTED_LH",
            led_to_swing_id=y.swing.swing_id,
            designated_at=self.close_times[i],
            designated_index=i,
        )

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
        """Lines of the pairs confirmed at this close: A = previous ``Z``, B = ``E``, C = ``R``,
        D = bar ``i`` (TL2-009...011; never against the Dow - TL2-016)."""
        pending, self.pending_lines = self.pending_lines, []
        for a, b, c in pending:
            self._create_line(a.swing, b.swing, c.swing, i)

    def _create_line(self, a: BodySwing, b: BodySwing, c: BodySwing, i: int) -> None:
        bull = c.kind is PivotKind.LOW
        direction = LineDirection.BULLISH if bull else LineDirection.BEARISH
        if self.trend is (DowTrend.DOWN if bull else DowTrend.UP):
            return  # a line against the Dow is never born (TL2-016)
        if a.kind is not c.kind or (a.swing_id, c.swing_id) in self.used_pairs:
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
