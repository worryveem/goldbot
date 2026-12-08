"""Standalone Dow structure bootstrap module (Protected/Candidate state machine).

Implements the explicit NEUTRAL -> UP / DOWN initialization rules from closed 3-bar body
swings only (no look-ahead, no repaint, no reuse of invalidated Protected/Candidate pivots):

Bootstrap rules (symmetric for UP and DOWN):
- Starts in NEUTRAL with empty UP and DOWN seeds.
- Only confirmed 3-bar body swings (``confirmed_index > min_confirmed_index``) advance the
  seeds. After a Dow invalidation on bar ``i_break``, ``min_confirmed_index = i_break`` so
  nothing confirmed on or before the invalidation bar can trigger a same-bar reversal.
- UP seed tracks:
    * ``up_a``: lowest Swing Low base; any Swing Low with ``body_price <= up_a`` resets
      ``up_a`` to that low and clears ``up_b`` / ``up_c`` (while the prior high ``B`` to
      that lower low is tracked by the DOWN seed as the bearish wave ``B -> C``).
    * ``up_b``: highest Swing High strictly after ``up_a`` while ``up_c`` is unset.
    * ``up_c``: Candidate HL strictly after ``up_b`` with ``body_price > up_a``.
      Subsequent higher or equal Swing Lows are ignored; a strictly lower Swing Low still
      strictly above ``up_a`` updates ``up_c``.
    * Breakout: on closed bar ``i > min_confirmed_index`` with ``up_c`` confirmed at or
      before ``i`` and ``Close[i] > up_b.body_price`` (strict at tick precision) ->
      confirms UP with ``Protected HL = up_c`` and initial Trendline ``up_a -> up_c``.
- DOWN seed is the exact symmetric mirror (``down_a`` High -> ``down_b`` Low ->
  ``down_c`` Candidate LH ``< down_a`` -> ``Close[i] < down_b.body_price``).
- Post-invalidation reversal wave (owner A3): when UP is invalidated by a close breaking
  ``Protected HL * (1 - pct)``, the old Protected HL and Candidate HL are discarded and
  the highest confirmed Swing High strictly after the broken Protected HL (if any) may
  seed ``down_a`` so wave ``B -> C`` sets up the bearish bootstrap after NEUTRAL (still
  requiring a post-break Swing Low ``C``, pullback ``D < B``, and close ``< C``).
  Symmetric for DOWN invalidation seeding ``up_a``.
"""

from __future__ import annotations

from dataclasses import dataclass

from gold_forecast.strategy.swing.equality import normalized_difference
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.tl.models import BodySwing, DowTrend


def _strictly_above(a: float, b: float, tick: float) -> bool:
    """``a > b`` strictly at normalized tick precision."""
    return normalized_difference(a, b, tick) > 0.0


@dataclass(frozen=True)
class BootstrapConfirmation:
    """Confirmed initial structure transitioning NEUTRAL -> UP or DOWN."""

    trend: DowTrend
    anchor_a: BodySwing
    pivot_b: BodySwing
    protected_c: BodySwing


class StructureBootstrap:
    """NEUTRAL-phase bootstrap tracker from confirmed 3-bar body swings."""

    def __init__(self) -> None:
        self.up_a: BodySwing | None = None
        self.up_b: BodySwing | None = None
        self.up_c: BodySwing | None = None
        self.down_a: BodySwing | None = None
        self.down_b: BodySwing | None = None
        self.down_c: BodySwing | None = None
        self.min_confirmed_index: int = -1

    def clear(self) -> None:
        """Clear all bootstrap seeds once a trend is active."""
        self.up_a = self.up_b = self.up_c = None
        self.down_a = self.down_b = self.down_c = None

    def reset(
        self,
        *,
        invalidation_bar: int,
        seed_down_a: BodySwing | None = None,
        seed_up_a: BodySwing | None = None,
    ) -> None:
        """Reset after Dow invalidation on ``invalidation_bar`` (discarding old trend).

        ``seed_down_a`` / ``seed_up_a`` optionally carry the wave extreme ``B`` that led
        into the break of the prior Protected Swing (owner A3) — never the old Protected
        or Candidate swing itself.
        """
        self.clear()
        self.min_confirmed_index = invalidation_bar
        self.down_a = seed_down_a
        self.up_a = seed_up_a

    def on_swing(self, swing: BodySwing, tick: float) -> None:
        """Ingest one confirmed 3-bar body swing while Dow is NEUTRAL."""
        if swing.confirmed_index <= self.min_confirmed_index:
            return
        self._update_up(swing, tick)
        self._update_down(swing, tick)

    def _update_up(self, s: BodySwing, tick: float) -> None:
        if s.kind is PivotKind.LOW:
            if self.up_a is None:
                self.up_a = s
                return
            if not _strictly_above(s.body_price, self.up_a.body_price, tick):
                # New low at or below A invalidates the pending UP seed; restart from s.
                self.up_a = s
                self.up_b = None
                self.up_c = None
                return
            if self.up_b is not None and s.bar_index > self.up_b.bar_index:
                if self.up_c is None:
                    self.up_c = s
                elif _strictly_above(self.up_c.body_price, s.body_price, tick):
                    # Deeper valid pullback (> A, < previous Candidate) updates Candidate C.
                    self.up_c = s
                # Higher or equal Swing Low (e.g. C*) is ignored; keep existing Candidate C.
        else:
            if (
                self.up_a is not None
                and s.bar_index > self.up_a.bar_index
                and self.up_c is None
                and (self.up_b is None or _strictly_above(s.body_price, self.up_b.body_price, tick))
            ):
                self.up_b = s

    def _update_down(self, s: BodySwing, tick: float) -> None:
        if s.kind is PivotKind.HIGH:
            if self.down_a is None:
                self.down_a = s
                return
            if not _strictly_above(self.down_a.body_price, s.body_price, tick):
                # New high at or above A invalidates the pending DOWN seed; restart from s.
                self.down_a = s
                self.down_b = None
                self.down_c = None
                return
            if self.down_b is not None and s.bar_index > self.down_b.bar_index:
                if self.down_c is None:
                    self.down_c = s
                elif _strictly_above(s.body_price, self.down_c.body_price, tick):
                    # Higher valid pullback (< A, > previous Candidate) updates Candidate C.
                    self.down_c = s
                # Lower or equal Swing High (e.g. C*) is ignored; keep existing Candidate C.
        else:
            if (
                self.down_a is not None
                and s.bar_index > self.down_a.bar_index
                and self.down_c is None
                and (
                    self.down_b is None
                    or _strictly_above(self.down_b.body_price, s.body_price, tick)
                )
            ):
                self.down_b = s

    def check_breakout(
        self, bar_index: int, close: float, tick: float
    ) -> BootstrapConfirmation | None:
        """Check whether bar ``bar_index`` closes past ``B`` to confirm UP or DOWN."""
        if bar_index <= self.min_confirmed_index:
            return None
        up_ok = (
            self.up_a is not None
            and self.up_b is not None
            and self.up_c is not None
            and self.up_c.confirmed_index <= bar_index
            and _strictly_above(close, self.up_b.body_price, tick)
        )
        down_ok = (
            self.down_a is not None
            and self.down_b is not None
            and self.down_c is not None
            and self.down_c.confirmed_index <= bar_index
            and _strictly_above(self.down_b.body_price, close, tick)
        )
        if up_ok and down_ok:
            return None  # Ambiguous simultaneous confirmation: fail closed / defer.
        if up_ok:
            assert self.up_a is not None and self.up_b is not None and self.up_c is not None
            return BootstrapConfirmation(
                trend=DowTrend.UP,
                anchor_a=self.up_a,
                pivot_b=self.up_b,
                protected_c=self.up_c,
            )
        if down_ok:
            assert self.down_a is not None and self.down_b is not None and self.down_c is not None
            return BootstrapConfirmation(
                trend=DowTrend.DOWN,
                anchor_a=self.down_a,
                pivot_b=self.down_b,
                protected_c=self.down_c,
            )
        return None
