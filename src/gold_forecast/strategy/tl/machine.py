"""Closed-bar Protected/Candidate Dow and Trendline state machine.

Redesigned Dow Theory and Trendline lifecycle on closed candles (no look-ahead, no repaint):

1. **Data & 3-bar Body Swings**:
   - ``Body High = max(Open, Close)``, ``Body Low = min(Open, Close)``.
   - Structure uses body prices only; wicks are stored solely for Stop Loss placement.
   - 3-bar body swings detect Candidate pivots after the right neighbour closes; they NEVER
     auto-classify intermediate local pivots into HL / LH.

2. **Separate Protected and Candidate Swings**:
   - At most one ``Protected`` (Protected HL in UP / Protected LH in DOWN) and at most one
     ``Candidate`` (Candidate HL in UP / Candidate LH in DOWN) per cycle.
   - ``Protected`` is the official structural protection level; changes ONLY when a Candidate
     is confirmed by a closed candle breaking past the active extreme (HH / LL).
   - ``Candidate`` awaits breakout confirmation and is NEVER used for Dow invalidation.

3. **Cycle progression (owner A1)**:
   - After a breakout promotes ``Candidate -> Protected``, the machine enters
     ``seeking_extreme`` and waits for a new 3-bar Swing High strictly above the broken HH
     (UP) / Swing Low strictly below the broken LL (DOWN) before accepting the next Candidate.
   - Once the new extreme forms, higher Swing Highs (UP) / lower Swing Lows (DOWN) extend it
     until a pullback Candidate forms.
   - While tracking a Candidate HL in UP: higher or equal Swing Lows (e.g. ``C*``) are
     ignored; strictly lower Swing Lows update the Candidate. Symmetric in DOWN.
   - A closed candle breaking the active extreme promotes ``Candidate -> Protected``.

4. **Dow Invalidation (0.1 % close break, owner A3)**:
   - UP is invalidated ONLY when ``Close < Protected_HL * (1 - dow_break_pct)`` (strict at
     tick precision). DOWN is symmetric: ``Close > Protected_LH * (1 + dow_break_pct)``.
   - Breaking a Candidate without breaking Protected keeps Dow intact.
   - Wicks piercing Protected without a qualifying Close do not invalidate Dow.
   - Invalidation transitions to ``NEUTRAL`` (never directly UP <-> DOWN), clears old
     Protected/Candidate, invalidates live trendlines of the broken direction, and resets
     ``StructureBootstrap`` (seeding the opposite wave origin ``B`` if a post-protected
     extreme formed, so wave ``B -> C`` sets up the reversal without skipping NEUTRAL).

5. **Trendline lifecycle (owner A2, A5)**:
   - Initial bootstrap cycle ``A-B-C``: NO line while ``C`` is a bootstrap Candidate; draw
     ``A-C`` when Close breaks ``B`` (confirming ``C`` as Protected).
   - Subsequent cycles ``C-D-E``: draw ``C-E`` IMMEDIATELY when Candidate ``E`` forms
     (superseding ``A-C``) without waiting for Close > ``D``.
   - If a deeper Candidate ``E2`` forms before breaking ``D``: update endpoint to ``E2``
     (superseding ``C-E``). If ``E2 <= Protected`` (UP) / ``>= Protected`` (DOWN) without
     breaking Dow, keep ``E2`` as Candidate but draw NO flat/reverse-sloped line (A2).
   - When Close breaks ``D`` confirming ``E`` as Protected: keep ``C-E`` unchanged.
   - Existing ACTIVE lines (created on an earlier bar) become ``WEAKENED`` if a closed bar
     has its entire body beyond the line (wicks ignored; stops Entry, Dow unchanged).
   - Approach arming follows TL2-019 unchanged.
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
from gold_forecast.strategy.tl.bootstrap import BootstrapConfirmation, StructureBootstrap
from gold_forecast.strategy.tl.models import (
    Approach,
    BarState,
    BodySwing,
    CandidateLevel,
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
    """Bar-by-bar Dow + Trendline state machine on one closed-bar series."""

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

        # Dow structure state (Protected and Candidate kept strictly separate)
        self.trend = DowTrend.NEUTRAL
        self.trend_since: pd.Timestamp | None = None
        self.protected: ProtectedLevel | None = None
        self.candidate: CandidateLevel | None = None
        self.extreme: BodySwing | None = None
        self.break_target: BodySwing | None = None
        self.seeking_extreme: bool = False
        self.last_opposite_swing: BodySwing | None = None
        self.last_invalidation: int | None = None
        self.bootstrap = StructureBootstrap()

        # Audit / Risk / Trendline collections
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
        detected = self._detect_swings(i)
        self._existing_lines(i)
        self._update_structure(i, detected)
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
            candidate=self.candidate,
            extreme=self.extreme,
            seeking_extreme=self.seeking_extreme,
        )
        self.states.append(state)
        self.next_index = i + 1
        return state

    # -- 1. Dow invalidation (Protected Swing ONLY, 0.1 % close threshold) ----------------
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
        seed_down_a = self.last_opposite_swing if old is DowTrend.UP else None
        seed_up_a = self.last_opposite_swing if old is DowTrend.DOWN else None
        self._set_trend(DowTrend.NEUTRAL, i)
        self.last_invalidation = i
        self.protected = None
        self.candidate = None
        self.extreme = None
        self.break_target = None
        self.seeking_extreme = False
        self.last_opposite_swing = None
        self.bootstrap.reset(
            invalidation_bar=i,
            seed_down_a=seed_down_a,
            seed_up_a=seed_up_a,
        )
        self.events.append(
            {"bar_index": i, "event": f"DOW_{old.value}_INVALIDATED", "protected": p.to_dict()}
        )
        direction = LineDirection.BULLISH if old is DowTrend.UP else LineDirection.BEARISH
        for rec in self.lines.values():
            if rec.line.direction is direction and not rec.status.terminal:
                self._change(rec, LineStatus.INVALIDATED, i, "dow_protected_break")

    # -- 2. 3-bar body swing detection (Candidate input only) -----------------------------
    def _detect_swings(self, i: int) -> list[BodySwing]:
        j = i - 1
        if j < 1:
            return []
        found: list[BodySwing] = []
        t = self.tick
        bh, bl = self.body_high, self.body_low
        if above(bh[j], bh[j - 1], t) and above(bh[j], bh[i], t):
            found.append(self._swing(PivotKind.HIGH, j, i))
        if above(bl[j - 1], bl[j], t) and above(bl[i], bl[j], t):
            found.append(self._swing(PivotKind.LOW, j, i))
        if len(found) == 2 and self.trend is DowTrend.DOWN:
            found.reverse()  # deterministic order: LOW then HIGH in DOWN
        for s in found:
            self.swings.append(s)
        return found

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

    # -- 3. Existing trendlines (WEAKENED check on bars after creation) -------------------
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

    # -- 4. Protected / Candidate Dow structure and Trendline creation --------------------
    def _update_structure(self, i: int, detected: list[BodySwing]) -> None:
        if self.trend is DowTrend.NEUTRAL:
            for s in detected:
                self.bootstrap.on_swing(s, self.tick)
            confirmed = self.bootstrap.check_breakout(i, float(self.closes[i]), self.tick)
            if confirmed is not None:
                self._enter_trend(confirmed, i)
            return
        if self.trend is DowTrend.UP:
            self._step_up(i, detected)
        else:
            self._step_down(i, detected)

    def _enter_trend(self, conf: BootstrapConfirmation, i: int) -> None:
        """Transition NEUTRAL -> UP or DOWN on breakout past B; draw initial A-C line."""
        bull = conf.trend is DowTrend.UP
        self._set_trend(conf.trend, i)
        # Defensive: invalidate any lingering opposite-direction line
        opp_dir = LineDirection.BEARISH if bull else LineDirection.BULLISH
        for rec in self.lines.values():
            if rec.line.direction is opp_dir and not rec.status.terminal:
                self._change(rec, LineStatus.INVALIDATED, i, "dow_opposite_direction")

        role = "PROTECTED_HL" if bull else "PROTECTED_LH"
        self.protected = ProtectedLevel(
            swing=conf.protected_c,
            role=role,
            led_to_swing_id=conf.pivot_b.swing_id,
            designated_at=self.close_times[i],
            designated_index=i,
        )
        self.candidate = None
        self.extreme = None
        self.break_target = conf.pivot_b
        self.seeking_extreme = True
        self.last_opposite_swing = None
        self.bootstrap.clear()

        self._append_structural(conf.anchor_a)
        self._append_structural(conf.pivot_b)
        self._append_structural(conf.protected_c)

        direction = LineDirection.BULLISH if bull else LineDirection.BEARISH
        self._create_line(
            direction,
            a=conf.anchor_a,
            b=conf.pivot_b,
            c=conf.protected_c,
            i=i,
            reason="initial_candidate_confirmed",
        )
        self.events.append(
            {
                "bar_index": i,
                "event": f"DOW_{conf.trend.value}",
                "protected": self.protected.to_dict(),
            }
        )

    def _step_up(self, i: int, detected: list[BodySwing]) -> None:
        assert self.protected is not None
        t = self.tick
        for s in detected:
            if (
                s.kind is PivotKind.HIGH
                and s.bar_index > self.protected.swing.bar_index
                and (
                    self.last_opposite_swing is None
                    or above(s.body_price, self.last_opposite_swing.body_price, t)
                )
            ):
                self.last_opposite_swing = s

            if s.kind is PivotKind.HIGH:
                if self.seeking_extreme:
                    if (
                        self.break_target is not None
                        and s.bar_index > self.protected.swing.bar_index
                        and above(s.body_price, self.break_target.body_price, t)
                    ):
                        self.extreme = s
                        self.seeking_extreme = False
                        self._append_structural(s)
                        self.events.append(
                            {"bar_index": i, "event": "DOW_HH_FORMED", "swing": s.to_dict()}
                        )
                elif self.candidate is None and (
                    self.extreme is None or above(s.body_price, self.extreme.body_price, t)
                ):
                    self.extreme = s
                    self._append_structural(s, replace_same_kind=True)
                    self.events.append(
                        {"bar_index": i, "event": "DOW_HH_EXTENDED", "swing": s.to_dict()}
                    )
                # Else: intermediate Swing High while Candidate HL is active -> ignore.
            else:
                if (
                    not self.seeking_extreme
                    and self.extreme is not None
                    and s.bar_index > self.extreme.bar_index
                ):
                    if self.candidate is None:
                        self.candidate = CandidateLevel(
                            swing=s,
                            role="CANDIDATE_HL",
                            against_swing_id=self.extreme.swing_id,
                            formed_at=self.close_times[i],
                            formed_index=i,
                        )
                        self.events.append(
                            {
                                "bar_index": i,
                                "event": "CANDIDATE_HL_SET",
                                "candidate": self.candidate.to_dict(),
                            }
                        )
                        self._on_candidate_trendline(
                            LineDirection.BULLISH, i, reason="candidate_formed_line"
                        )
                    elif above(self.candidate.swing.body_price, s.body_price, t):
                        self.candidate = CandidateLevel(
                            swing=s,
                            role="CANDIDATE_HL",
                            against_swing_id=self.extreme.swing_id,
                            formed_at=self.close_times[i],
                            formed_index=i,
                        )
                        self.events.append(
                            {
                                "bar_index": i,
                                "event": "CANDIDATE_HL_UPDATED",
                                "candidate": self.candidate.to_dict(),
                            }
                        )
                        self._on_candidate_trendline(
                            LineDirection.BULLISH, i, reason="candidate_updated_line"
                        )
                    # Else: higher or equal Swing Low (e.g. C*) -> ignore, keep Candidate.

        # Breakout confirmation: Close > active HH promotes Candidate HL -> Protected HL.
        # Keep the existing C-E trendline untouched.
        if (
            self.candidate is not None
            and self.extreme is not None
            and above(float(self.closes[i]), self.extreme.body_price, t)
        ):
            promoted = self.candidate.swing
            broken_hh = self.extreme
            self.protected = ProtectedLevel(
                swing=promoted,
                role="PROTECTED_HL",
                led_to_swing_id=broken_hh.swing_id,
                designated_at=self.close_times[i],
                designated_index=i,
            )
            self.candidate = None
            self.break_target = broken_hh
            self.extreme = None
            self.seeking_extreme = True
            self.last_opposite_swing = None
            self._append_structural(promoted)
            self.events.append(
                {
                    "bar_index": i,
                    "event": "PROTECTED_HL_CONFIRMED",
                    "protected": self.protected.to_dict(),
                }
            )

    def _step_down(self, i: int, detected: list[BodySwing]) -> None:
        assert self.protected is not None
        t = self.tick
        for s in detected:
            if (
                s.kind is PivotKind.LOW
                and s.bar_index > self.protected.swing.bar_index
                and (
                    self.last_opposite_swing is None
                    or above(self.last_opposite_swing.body_price, s.body_price, t)
                )
            ):
                self.last_opposite_swing = s

            if s.kind is PivotKind.LOW:
                if self.seeking_extreme:
                    if (
                        self.break_target is not None
                        and s.bar_index > self.protected.swing.bar_index
                        and above(self.break_target.body_price, s.body_price, t)
                    ):
                        self.extreme = s
                        self.seeking_extreme = False
                        self._append_structural(s)
                        self.events.append(
                            {"bar_index": i, "event": "DOW_LL_FORMED", "swing": s.to_dict()}
                        )
                elif self.candidate is None and (
                    self.extreme is None or above(self.extreme.body_price, s.body_price, t)
                ):
                    self.extreme = s
                    self._append_structural(s, replace_same_kind=True)
                    self.events.append(
                        {"bar_index": i, "event": "DOW_LL_EXTENDED", "swing": s.to_dict()}
                    )
                # Else: intermediate Swing Low while Candidate LH is active -> ignore.
            else:
                if (
                    not self.seeking_extreme
                    and self.extreme is not None
                    and s.bar_index > self.extreme.bar_index
                ):
                    if self.candidate is None:
                        self.candidate = CandidateLevel(
                            swing=s,
                            role="CANDIDATE_LH",
                            against_swing_id=self.extreme.swing_id,
                            formed_at=self.close_times[i],
                            formed_index=i,
                        )
                        self.events.append(
                            {
                                "bar_index": i,
                                "event": "CANDIDATE_LH_SET",
                                "candidate": self.candidate.to_dict(),
                            }
                        )
                        self._on_candidate_trendline(
                            LineDirection.BEARISH, i, reason="candidate_formed_line"
                        )
                    elif above(s.body_price, self.candidate.swing.body_price, t):
                        self.candidate = CandidateLevel(
                            swing=s,
                            role="CANDIDATE_LH",
                            against_swing_id=self.extreme.swing_id,
                            formed_at=self.close_times[i],
                            formed_index=i,
                        )
                        self.events.append(
                            {
                                "bar_index": i,
                                "event": "CANDIDATE_LH_UPDATED",
                                "candidate": self.candidate.to_dict(),
                            }
                        )
                        self._on_candidate_trendline(
                            LineDirection.BEARISH, i, reason="candidate_updated_line"
                        )
                    # Else: lower or equal Swing High -> ignore, keep Candidate.

        # Breakout confirmation: Close < active LL promotes Candidate LH -> Protected LH.
        # Keep the existing C-E trendline untouched.
        if (
            self.candidate is not None
            and self.extreme is not None
            and above(self.extreme.body_price, float(self.closes[i]), t)
        ):
            promoted = self.candidate.swing
            broken_ll = self.extreme
            self.protected = ProtectedLevel(
                swing=promoted,
                role="PROTECTED_LH",
                led_to_swing_id=broken_ll.swing_id,
                designated_at=self.close_times[i],
                designated_index=i,
            )
            self.candidate = None
            self.break_target = broken_ll
            self.extreme = None
            self.seeking_extreme = True
            self.last_opposite_swing = None
            self._append_structural(promoted)
            self.events.append(
                {
                    "bar_index": i,
                    "event": "PROTECTED_LH_CONFIRMED",
                    "protected": self.protected.to_dict(),
                }
            )

    def _on_candidate_trendline(self, direction: LineDirection, i: int, *, reason: str) -> None:
        """Immediately draw/update Protected -> Candidate line (or deactivate if reverse slope)."""
        assert (
            self.protected is not None and self.extreme is not None and self.candidate is not None
        )
        a = self.protected.swing
        b = self.extreme
        c = self.candidate.swing
        bull = direction is LineDirection.BULLISH
        valid_slope = (
            above(c.body_price, a.body_price, self.tick)
            if bull
            else above(a.body_price, c.body_price, self.tick)
        )
        if not valid_slope:
            # Owner A2: Candidate at or beyond Protected without breaking Dow 0.1 % ->
            # keep Candidate, supersede prior line, do NOT draw a flat/reverse-sloped line.
            for rec in self.lines.values():
                if rec.line.direction is direction and not rec.status.terminal:
                    self._change(
                        rec, LineStatus.SUPERSEDED, i, "candidate_beyond_protected_no_line"
                    )
            return
        self._create_line(direction, a=a, b=b, c=c, i=i, reason=reason)

    def _create_line(
        self,
        direction: LineDirection,
        *,
        a: BodySwing,
        b: BodySwing,
        c: BodySwing,
        i: int,
        reason: str,
    ) -> None:
        if (a.swing_id, c.swing_id) in self.used_pairs:
            return
        if c.bar_index <= a.bar_index:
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
        born = StatusChange(LineStatus.ACTIVE, created, i, reason)
        self.lines[line.line_id] = _Line(line, [born])
        self.events.append(
            {"bar_index": i, "event": "LINE_CREATED", "line_id": line.line_id, "reason": reason}
        )

    # -- structural sequence (confirmed Dow swings only, for Risk opposing levels) --------
    def _label(self, s: BodySwing, previous: BodySwing | None) -> tuple[StructureLabel, str | None]:
        if previous is None:
            return StructureLabel.FIRST, None
        diff = normalized_difference(s.body_price, previous.body_price, self.tick)
        if diff > 0:
            return _HIGHER[s.kind], previous.swing_id
        if diff < 0:
            return _LOWER[s.kind], previous.swing_id
        return _EQUAL[s.kind], previous.swing_id

    def _append_structural(self, s: BodySwing, *, replace_same_kind: bool = False) -> None:
        seq = list(self.sequence)
        if any(x.swing.swing_id == s.swing_id for x in seq):
            return
        if replace_same_kind and seq and seq[-1].kind is s.kind:
            seq.pop()
        previous = next((x.swing for x in reversed(seq) if x.kind is s.kind), None)
        label, ref = self._label(s, previous)
        number = seq[-1].sequence + 1 if seq else 0
        seq.append(SequenceSwing(s, label, ref, number))
        self.sequence = tuple(seq)

    def _set_trend(self, trend: DowTrend, i: int) -> None:
        self.trend = trend
        self.trend_since = self.close_times[i]

    # -- 5. approaches (TL2-019 unchanged) ------------------------------------------------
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

    # -- helpers --------------------------------------------------------------------------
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
