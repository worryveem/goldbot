"""Backtest metrics of closed simulated trades (BT-005, BT-007, BT-008 - report only).

Units (BT-007): net R (``r_multiple``: net result / plan ``risk_net``), USDT
(``r_multiple * futures_leverage.target_loss_usdt``, display convention of LEV-001, no
account is modelled) and price per 1 unit. ``OPEN`` trades never enter the metrics (BT-005).

- win rate = wins / closed trades (win: net R > 0, loss: net R < 0, else breakeven);
- profit factor = sum of winning R / |sum of losing R| (``None`` without a losing trade);
- expectancy = mean net R per closed trade;
- max drawdown = largest peak-to-trough fall of the cumulative net R ordered by exit time
  (peak starts at 0), also in USDT;
- realized R:R = mean winning R / |mean losing R| (``None`` when one side is empty).

No PASS / FAIL threshold and no profitability claim (BT-008, GEN-05).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TradeOutcome:
    """Minimal view of one closed trade used by the metrics."""

    r_multiple: float
    pnl_price: float
    exit_order: tuple[str, str, str]  # (exit_at ISO, touched_at ISO, signal_id) - stable order
    reason: str
    intrabar_ambiguous: bool
    rr_planned: float


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 10)


@dataclass(frozen=True)
class SegmentMetrics:
    """Metrics of one segment (ALL / IN_SAMPLE / OUT_OF_SAMPLE)."""

    trades: int
    wins: int
    losses: int
    breakeven: int
    win_rate: float | None
    net_r: float
    net_usdt: float
    net_price: float
    gross_win_r: float
    gross_loss_r: float
    profit_factor: float | None
    expectancy_r: float | None
    expectancy_usdt: float | None
    max_drawdown_r: float
    max_drawdown_usdt: float
    avg_win_r: float | None
    avg_loss_r: float | None
    realized_rr: float | None
    avg_planned_rr: float | None
    exits: dict[str, int]
    intrabar_ambiguous: int

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe record (floats rounded to 10 decimals for stable output)."""
        out: dict[str, Any] = {}
        for key, value in self.__dict__.items():
            out[key] = _round(value) if isinstance(value, float) else value
        out["exits"] = dict(sorted(self.exits.items()))
        return out


def compute_metrics(outcomes: list[TradeOutcome], *, usdt_per_r: float) -> SegmentMetrics:
    """Metrics of closed trades. Implements BT-007 (win rate, net PnL, profit factor,
    expectancy, max drawdown, realized R:R)."""
    ordered = sorted(outcomes, key=lambda o: o.exit_order)
    rs = [o.r_multiple for o in ordered]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r < 0]
    n = len(rs)
    net_r = float(sum(rs))
    gross_win, gross_loss = float(sum(wins)), float(-sum(losses))
    equity = peak = drawdown = 0.0
    for r in rs:
        equity += r
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    avg_win = gross_win / len(wins) if wins else None
    avg_loss = sum(losses) / len(losses) if losses else None
    exits: dict[str, int] = {}
    for o in ordered:
        exits[o.reason] = exits.get(o.reason, 0) + 1
    return SegmentMetrics(
        trades=n,
        wins=len(wins),
        losses=len(losses),
        breakeven=n - len(wins) - len(losses),
        win_rate=len(wins) / n if n else None,
        net_r=net_r,
        net_usdt=net_r * usdt_per_r,
        net_price=float(sum(o.pnl_price for o in ordered)),
        gross_win_r=gross_win,
        gross_loss_r=gross_loss,
        profit_factor=gross_win / gross_loss if gross_loss > 0 else None,
        expectancy_r=net_r / n if n else None,
        expectancy_usdt=net_r * usdt_per_r / n if n else None,
        max_drawdown_r=drawdown,
        max_drawdown_usdt=drawdown * usdt_per_r,
        avg_win_r=avg_win,
        avg_loss_r=avg_loss,
        realized_rr=avg_win / -avg_loss if avg_win is not None and avg_loss else None,
        avg_planned_rr=sum(o.rr_planned for o in ordered) / n if n else None,
        exits=exits,
        intrabar_ambiguous=sum(1 for o in ordered if o.intrabar_ambiguous),
    )
