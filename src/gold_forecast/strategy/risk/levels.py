"""Structural references of the Risk Engine: stop pivot, opposing levels, obstacles, targets.

- ``resolve_stop_reference``: RISK-001 / RISK-002 / RISK-015 / SL-04 - the latest confirmed
  Structural HL (BUY) / LH (SELL) strictly beyond the entry band, else the active Protected
  HL / LH beyond it, else nothing (reject).
- ``opposing_levels``: RISK-009 - confirmed Structural HIGH (BUY) / LOW (SELL) pivots of the
  last 300 completed H1 bars as of setup creation, on the opposing side of the entry.
- ``find_obstacles``: RISK-005 / RISK-011 - every such level up to and including ``TP_2R``.
- ``extension_level`` / ``plan_targets``: RISK-006 / RISK-012 / RISK-016 - TP_2R, the
  optional extension to ``L -/+ 0.10*ATR`` (>= 2.5R net, capped at 4R) and rounding.

Only Dow ``labeled_swings`` are read: they are Structural pivots by construction (SWING-013),
each available from its ``labeled_at`` (= confirmation, SWING-012); MINOR pivots never enter.
Nothing here recomputes a swing, a label or a protected level.
"""

from __future__ import annotations

from dataclasses import dataclass

from gold_forecast.strategy.dow.models import (
    LabeledSwing,
    MarketStructure,
    ProtectedStatus,
    StructureLabel,
)
from gold_forecast.strategy.risk.models import OpposingLevel, StopReference, StopSource, TargetRule
from gold_forecast.strategy.risk.pricing import (
    CostModel,
    PricePurpose,
    at_most,
    meets_ratio,
    round_for,
    strictly_below,
)
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.trendline.filters import Side

_STOP_LABEL = {Side.BUY: StructureLabel.HL, Side.SELL: StructureLabel.LH}
_OPPOSING_KIND = {Side.BUY: PivotKind.HIGH, Side.SELL: PivotKind.LOW}


def _beyond_zone(
    side: Side, price: float, entry_low: float, entry_high: float, tick: float
) -> bool:
    """BUY: strictly below ``entry_low``; SELL: strictly above ``entry_high`` (tick precision)."""
    if side is Side.BUY:
        return strictly_below(price, entry_low, tick)
    return strictly_below(entry_high, price, tick)


def resolve_stop_reference(
    side: Side,
    entry_low: float,
    entry_high: float,
    structure: MarketStructure,
    tick_size: float,
) -> StopReference | None:
    """Pivot the stop goes beyond. Implements RISK-001, RISK-002, RISK-015 and SL-04.

    BUY: among the confirmed Structural pivots labeled ``HL`` (DOW-11) known at
    ``structure.as_of``, the one confirmed **latest** whose price is strictly below
    ``entry_low`` (RISK-015, owner decision DEC-RISK-001: "nearest" = most recent; no window).
    If none, the Protected HL when it is ``ACTIVE`` at ``as_of`` and strictly below
    ``entry_low`` (RISK-001 fallback). Otherwise ``None`` -> the setup is rejected.
    SELL is strictly symmetric (``LH``, strictly above ``entry_high``; RISK-002).
    The stop pivot may differ from the candidate's protection (SL-04).
    """
    label = _STOP_LABEL[side]
    as_of = structure.as_of
    candidates = [
        s
        for s in structure.labeled_swings
        if s.label is label
        and s.labeled_at <= as_of
        and _beyond_zone(side, s.price, entry_low, entry_high, tick_size)
    ]
    if candidates:
        best: LabeledSwing = max(candidates, key=lambda s: (s.labeled_at, s.sequence))
        return StopReference(
            source=StopSource.STRUCTURAL,
            swing_id=best.swing_id,
            kind=best.kind,
            label=best.label,
            price=best.price,
            pivot_time=best.pivot_time,
            pivot_bar_index=best.pivot_bar_index,
            confirmed_at=best.labeled_at,
        )
    protected = structure.protected_hl if side is Side.BUY else structure.protected_lh
    if protected is None:
        return None
    version = protected.at(as_of)
    if version is None or version.status is not ProtectedStatus.ACTIVE:
        return None
    if not _beyond_zone(side, version.price, entry_low, entry_high, tick_size):
        return None
    return StopReference(
        source=StopSource.PROTECTED_FALLBACK,
        swing_id=version.swing_id,
        kind=version.kind,
        label=label,
        price=version.price,
        pivot_time=version.pivot_time,
        pivot_bar_index=_pivot_bar_index(structure, version.swing_id),
        confirmed_at=version.swing_confirmed_at,
        protected_id=version.protected_id,
    )


def _pivot_bar_index(structure: MarketStructure, swing_id: str) -> int:
    for s in structure.labeled_swings:
        if s.swing_id == swing_id:
            return s.pivot_bar_index
    raise ValueError(f"protected pivot {swing_id} is not a labeled swing of the structure")


def opposing_levels(
    side: Side,
    structure_at_creation: MarketStructure,
    creation_bar_index: int,
    worst_entry: float,
    *,
    lookback_bars: int,
    tick_size: float,
) -> tuple[OpposingLevel, ...]:
    """Historical resistance (BUY) / support (SELL). Implements RISK-009 (TP-03).

    Confirmed Structural HIGH (BUY) / LOW (SELL) pivots with ``labeled_at`` at or before the
    setup creation (``structure_at_creation.as_of``) whose pivot bar lies in the last
    ``lookback_bars`` (300) completed H1 bars ending with the creation bar, strictly on the
    opposing side of ``worst_entry``. Ordered from the nearest to the farthest price.
    """
    kind = _OPPOSING_KIND[side]
    first_bar = creation_bar_index - lookback_bars + 1
    as_of = structure_at_creation.as_of
    out = []
    for s in structure_at_creation.labeled_swings:
        if s.kind is not kind or s.labeled_at > as_of:
            continue
        if not first_bar <= s.pivot_bar_index <= creation_bar_index:
            continue
        opposing = (
            strictly_below(worst_entry, s.price, tick_size)
            if side is Side.BUY
            else strictly_below(s.price, worst_entry, tick_size)
        )
        if opposing:
            out.append(
                OpposingLevel(
                    swing_id=s.swing_id,
                    kind=s.kind,
                    label=s.label,
                    price=s.price,
                    pivot_bar_index=s.pivot_bar_index,
                    confirmed_at=s.labeled_at,
                )
            )
    reverse = side is Side.SELL
    return tuple(sorted(out, key=lambda lv: (lv.price, lv.swing_id), reverse=reverse))


def find_obstacles(
    side: Side, levels: tuple[OpposingLevel, ...], tp_2r: float, tick_size: float
) -> tuple[OpposingLevel, ...]:
    """Levels before the 2R target. Implements RISK-005 / RISK-011.

    BUY: ``worst_entry < level <= TP_2R``; SELL: ``TP_2R <= level < worst_entry`` (the
    ``worst_entry`` side is already guaranteed by ``opposing_levels``). A level exactly at
    ``TP_2R`` counts (RISK-011). Any obstacle rejects the setup; the target is never
    truncated below 2R and the obstacle is never ignored (RISK-005).
    """
    if side is Side.BUY:
        return tuple(lv for lv in levels if at_most(lv.price, tp_2r, tick_size))
    return tuple(lv for lv in levels if at_most(tp_2r, lv.price, tick_size))


def extension_level(
    side: Side, levels: tuple[OpposingLevel, ...], tp_2r: float, tick_size: float
) -> OpposingLevel | None:
    """``L`` = first opposing level beyond ``TP_2R``. Implements RISK-012.

    BUY: the lowest HIGH strictly above ``TP_2R``; SELL: the highest LOW strictly below.
    """
    if side is Side.BUY:
        beyond = [lv for lv in levels if strictly_below(tp_2r, lv.price, tick_size)]
        return min(beyond, key=lambda lv: (lv.price, lv.swing_id)) if beyond else None
    beyond = [lv for lv in levels if strictly_below(lv.price, tp_2r, tick_size)]
    return max(beyond, key=lambda lv: (lv.price, lv.swing_id)) if beyond else None


@dataclass(frozen=True)
class TargetPlan:
    """Result of ``plan_targets`` (all prices on the tick grid)."""

    tp_2r: float
    tp_4r: float
    extension: OpposingLevel | None
    tp_ext: float | None
    tp: float
    rule: TargetRule


def tp_2r_price(
    side: Side, entry: float, stop: float, costs: CostModel, *, k: float, tick_size: float
) -> float:
    """``TP_2R`` = price of net ``k`` R (``k`` = 2.0), rounded away from entry (RISK-006/016)."""
    return round_for(side, PricePurpose.TARGET_MIN_R, costs.target_for_r(entry, stop, k), tick_size)


def plan_targets(
    side: Side,
    entry: float,
    stop: float,
    costs: CostModel,
    levels: tuple[OpposingLevel, ...],
    atr14: float,
    *,
    default_r: float,
    max_r: float,
    extension_min_r: float,
    offset_atr_mult: float,
    tick_size: float,
) -> TargetPlan:
    """Choose the take profit. Implements RISK-006, RISK-012, RISK-016 (TP-01, TP-02).

    1. ``TP_2R`` = net 2R price rounded away from entry (keeps net >= 2.0, RISK-016).
    2. ``L`` = first opposing level beyond ``TP_2R`` (RISK-012); none -> ``TP = TP_2R``.
    3. ``TP_ext = L - 0.10*ATR14`` (BUY) / ``L + 0.10*ATR14`` (SELL), rounded toward entry.
    4. Net reward at ``TP_ext`` >= 2.5R -> ``TP = TP_ext`` capped at ``TP_4R`` (net 4R,
       rounded toward entry); otherwise ``TP = TP_2R``. The target never passes ``L``.
    Obstacles before ``TP_2R`` are checked separately (``find_obstacles``, RISK-005).
    """
    tp2 = tp_2r_price(side, entry, stop, costs, k=default_r, tick_size=tick_size)
    tp4 = round_for(
        side, PricePurpose.TARGET_CAP, costs.target_for_r(entry, stop, max_r), tick_size
    )
    level = extension_level(side, levels, tp2, tick_size)
    if level is None:
        return TargetPlan(tp2, tp4, None, None, tp2, TargetRule.TP_2R)
    offset = offset_atr_mult * atr14
    raw = level.price - offset if side is Side.BUY else level.price + offset
    tp_ext = round_for(side, PricePurpose.TARGET_CAP, raw, tick_size)
    risk = costs.risk(entry, stop)
    if not meets_ratio(costs.reward(entry, tp_ext), risk, extension_min_r, tick_size):
        return TargetPlan(tp2, tp4, level, tp_ext, tp2, TargetRule.TP_2R)
    if side is Side.BUY:
        capped = strictly_below(tp4, tp_ext, tick_size)
    else:
        capped = strictly_below(tp_ext, tp4, tick_size)
    if capped:
        return TargetPlan(tp2, tp4, level, tp_ext, tp4, TargetRule.TP_4R_CAP)
    return TargetPlan(tp2, tp4, level, tp_ext, tp_ext, TargetRule.TP_EXTENDED)
