"""Causal strategy engine for Sweep_Liquidity_v1 (DEC-STRAT-009, SLV1-001...SLV1-010).

Single deterministic code path used identically for backtest, replay, and live H4 scanning
(SWG-01, ENG-31):
- Strict closed-candle causality (ENG-20): rolling N=60 prior high/low uses bars ``[i-60..i-1]``
  exclusively; no future candle is ever accessed.
- Exact SWING-016 ATR14 (simple mean of 14 True Ranges) and EMA200 on closed H4 closes.
- Conservative SL/TP tick rounding via ``CostModel`` and ``round_for`` (RISK-014, RISK-016).
- Theoretical Binance Futures leverage via ``compute_futures_leverage`` (LEV-002).
- Never places broker orders (ARCH-001...008).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from gold_forecast.market_data.models import SymbolSpecification, Timeframe, require_utc
from gold_forecast.strategy.risk.leverage import compute_futures_leverage
from gold_forecast.strategy.risk.pricing import (
    CostModel,
    PricePurpose,
    round_for,
    strictly_below,
)
from gold_forecast.strategy.risk.settings import LeverageSettings, RiskSettings
from gold_forecast.strategy.sweep_v1.models import (
    SweepV1RunResult,
    SweepV1Signal,
    SweepV1Trade,
    sweep_signal_id,
)
from gold_forecast.strategy.sweep_v1.settings import SweepV1Settings
from gold_forecast.strategy.trendline.filters import Side

_EPS = 1e-9
_H4_DELTA = pd.Timedelta(hours=4)


def compute_atr14_sma(
    high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14
) -> np.ndarray:
    """SWING-016 / SLV1-005: simple moving average of ``period`` True Ranges on closed bars."""
    prev_close = np.r_[np.nan, close[:-1]]
    tr = np.nanmax(
        np.c_[high - low, np.abs(high - prev_close), np.abs(low - prev_close)],
        axis=1,
    )
    return pd.Series(tr).rolling(period).mean().to_numpy(dtype=np.float64)


def compute_ema(close: np.ndarray, span: int = 200) -> np.ndarray:
    """SLV1-004: causal exponential moving average on closed H4 closes."""
    return pd.Series(close).ewm(span=span, adjust=False).mean().to_numpy(dtype=np.float64)


def _build_signal(
    *,
    symbol: str,
    side: Side,
    sweep_bar_time: pd.Timestamp,
    confirm_bar_time: pd.Timestamp,
    sweep_level: float,
    extreme_wick: float,
    entry_price: float,
    atr14: float,
    ema200: float,
    tick: float,
    settings: SweepV1Settings,
    risk_settings: RiskSettings,
    leverage_settings: LeverageSettings,
) -> SweepV1Signal | None:
    """Compute tick-rounded SL/TP and theoretical leverage for a confirmed sweep (SLV1-005/006)."""
    if risk_settings.fees is None:
        return None  # RISK-014 fail closed
    if not (math.isfinite(entry_price) and entry_price > 0 and math.isfinite(atr14) and atr14 > 0):
        return None
    if not (math.isfinite(tick) and tick > 0):
        return None

    s_dir = 1 if side is Side.BUY else -1
    buf = max(settings.sl_buffer_atr_mult * atr14, settings.sl_buffer_tick_mult * tick)
    raw_wick_sl = extreme_wick - s_dir * buf
    raw_dist = (entry_price - raw_wick_sl) * s_dir
    if raw_dist <= 2.0 * tick:
        return None

    # SLV1-005: clamp SL distance to [min_sl_atr * ATR14, max_sl_pct * entry]
    clamped_dist = min(
        max(raw_dist, settings.min_sl_atr * atr14), entry_price * settings.max_sl_pct
    )
    raw_sl = entry_price - s_dir * clamped_dist
    sl_price = round_for(side, PricePurpose.STOP, raw_sl, tick)  # RISK-016
    if not (math.isfinite(sl_price) and sl_price >= tick):
        return None
    if side is Side.BUY and not strictly_below(sl_price, entry_price, tick):
        return None
    if side is Side.SELL and not strictly_below(entry_price, sl_price, tick):
        return None

    # SLV1-006: exact net 4R target after fees & slippage, rounded away from entry (RISK-016)
    costs = CostModel(
        side,
        risk_settings.slippage_ticks_per_side * tick,
        risk_settings.fees.entry_rate,
        risk_settings.fees.exit_rate,
    )
    if costs.risk(entry_price, sl_price) <= 0:
        return None
    raw_tp = costs.target_for_r(entry_price, sl_price, settings.target_net_rr)
    tp_price = round_for(side, PricePurpose.TARGET_MIN_R, raw_tp, tick)
    if not (math.isfinite(tp_price) and tp_price >= tick):
        return None
    if side is Side.BUY and not strictly_below(entry_price, tp_price, tick):
        return None
    if side is Side.SELL and not strictly_below(tp_price, entry_price, tick):
        return None

    risk_net = costs.risk(entry_price, sl_price)
    reward_net = costs.reward(entry_price, tp_price)
    rr_net = reward_net / risk_net if risk_net > 0 else float("nan")
    if not math.isfinite(rr_net) or rr_net < settings.target_net_rr - 1e-6:
        return None

    confirm_close = confirm_bar_time + _H4_DELTA
    lev = compute_futures_leverage(
        side,
        entry_price,
        sl_price,
        settings=leverage_settings,
        computed_at=confirm_close,
    )
    return SweepV1Signal(
        signal_id=sweep_signal_id(symbol, confirm_close, side),
        symbol=symbol,
        timeframe=Timeframe.H4,
        side=side,
        sweep_bar_time=sweep_bar_time,
        confirm_bar_time=confirm_bar_time,
        confirm_close_time=confirm_close,
        sweep_level=sweep_level,
        extreme_wick=extreme_wick,
        entry_price=entry_price,
        sl_price=sl_price,
        tp_price=tp_price,
        rr_net=rr_net,
        atr14=atr14,
        ema200=ema200,
        tick_size=tick,
        leverage=lev,
        rule_version=settings.rule_version,
        params_hash=settings.params_hash,
    )


def _simulate_exit(
    sig: SweepV1Signal,
    entry_bar: int,
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    times: pd.DatetimeIndex,
    risk_settings: RiskSettings,
) -> SweepV1Trade | None:
    """Conservative closed-bar exit simulation (BT-002, BT-003, BT-005)."""
    assert risk_settings.fees is not None
    side = sig.side
    s_dir = 1 if side is Side.BUY else -1
    entry = sig.entry_price
    sl = sig.sl_price
    tp = sig.tp_price
    tick = sig.tick_size
    costs = CostModel(
        side,
        risk_settings.slippage_ticks_per_side * tick,
        risk_settings.fees.entry_rate,
        risk_settings.fees.exit_rate,
    )
    risk_unit = costs.risk(entry, sl)
    if risk_unit <= 0:
        return None

    n = len(opens)
    for j in range(entry_bar, n):
        if j > entry_bar:
            if (opens[j] - sl) * s_dir <= 0:
                exit_px = float(opens[j])
                rew = costs.reward(entry, exit_px)
                return SweepV1Trade(
                    signal=sig,
                    entry_time=times[entry_bar],
                    exit_time=times[j] + _H4_DELTA,
                    exit_price=exit_px,
                    outcome="SL_GAP",
                    r_net=rew / risk_unit,
                    pct_net=100.0 * rew / entry,
                )
            if (opens[j] - tp) * s_dir >= 0:
                rew = costs.reward(entry, tp)
                return SweepV1Trade(
                    signal=sig,
                    entry_time=times[entry_bar],
                    exit_time=times[j] + _H4_DELTA,
                    exit_price=tp,
                    outcome="TP_GAP",
                    r_net=rew / risk_unit,
                    pct_net=100.0 * rew / entry,
                )
        hit_sl = (lows[j] <= sl + _EPS) if side is Side.BUY else (highs[j] >= sl - _EPS)
        if hit_sl:
            rew = costs.reward(entry, sl)
            return SweepV1Trade(
                signal=sig,
                entry_time=times[entry_bar],
                exit_time=times[j] + _H4_DELTA,
                exit_price=sl,
                outcome="SL",
                r_net=-1.0,
                pct_net=100.0 * rew / entry,
            )
        hit_tp = (highs[j] >= tp - _EPS) if side is Side.BUY else (lows[j] <= tp + _EPS)
        if hit_tp:
            rew = costs.reward(entry, tp)
            return SweepV1Trade(
                signal=sig,
                entry_time=times[entry_bar],
                exit_time=times[j] + _H4_DELTA,
                exit_price=tp,
                outcome="TP",
                r_net=rew / risk_unit,
                pct_net=100.0 * rew / entry,
            )
    return None


def analyze_sweep_v1(
    frame: pd.DataFrame,
    spec: SymbolSpecification,
    *,
    settings: SweepV1Settings,
    risk_settings: RiskSettings,
    leverage_settings: LeverageSettings,
    eval_start: pd.Timestamp | None = None,
    live_entry_prices: dict[Side, float] | None = None,
) -> SweepV1RunResult:
    """Run Sweep_Liquidity_v1 causally on closed H4 OHLC(V) bars.

    Implements SLV1-001 through SLV1-007. On historical bars ``i < n - 1``, entry is simulated
    at ``open[i + 1]`` (zero look-ahead). On the latest closed bar ``i == n - 1`` (live edge),
    ``live_entry_prices[side]`` (e.g. live best Ask for BUY, Bid for SELL) or ``close[i]`` is
    used as entry so the signal is immediately emitted right at H4 bar close.
    """
    if frame.empty:
        return SweepV1RunResult(
            symbol=spec.symbol,
            bars_analyzed=0,
            last_bar_open=None,
            last_bar_close=None,
            signals=(),
            trades=(),
            active_signal=None,
            params_hash=settings.params_hash,
        )

    times = pd.DatetimeIndex(frame.index)
    if times.tz is None:
        raise ValueError("H4 frame index must be timezone-aware UTC (ENG-20)")
    times = times.tz_convert("UTC")

    opens = frame["open"].to_numpy(dtype=np.float64)
    highs = frame["high"].to_numpy(dtype=np.float64)
    lows = frame["low"].to_numpy(dtype=np.float64)
    closes = frame["close"].to_numpy(dtype=np.float64)
    if "volume" in frame.columns:
        vols = frame["volume"].to_numpy(dtype=np.float64)
    elif "real_volume" in frame.columns:
        vols = frame["real_volume"].to_numpy(dtype=np.float64)
    else:
        vols = np.zeros(len(frame), dtype=np.float64)

    n = len(frame)
    atr14 = compute_atr14_sma(highs, lows, closes, period=settings.atr_period)
    ema200 = compute_ema(closes, span=settings.ema_period)
    vma20 = pd.Series(vols).rolling(20).mean().to_numpy(dtype=np.float64)
    vol_ratio = np.divide(
        vols, vma20, out=np.zeros_like(vols), where=np.isfinite(vma20) & (vma20 > 0)
    )

    # SLV1-002: strictly prior N=60 closed H4 bars [i-60 .. i-1]
    lb = settings.lookback_bars
    prev_hi = pd.Series(highs).shift(1).rolling(lb).max().to_numpy(dtype=np.float64)
    prev_lo = pd.Series(lows).shift(1).rolling(lb).min().to_numpy(dtype=np.float64)

    first_eval = (
        int(times.searchsorted(require_utc(eval_start, "eval_start")))
        if eval_start is not None
        else settings.warmup_bars
    )
    start_idx = max(settings.warmup_bars, lb + 2)
    tick = spec.trade_tick_size

    signals: list[SweepV1Signal] = []
    trades: list[SweepV1Trade] = []
    active_signal: SweepV1Signal | None = None
    cooldown_ns = -1
    # side -> (sweep_bar_idx, sweep_level, extreme_wick, extreme_body_edge, max_vol_ratio)
    pending: dict[Side, tuple[int, float, float, float, float]] = {}

    for i in range(start_idx, n):
        atr_i = float(atr14[i])
        if not (math.isfinite(atr_i) and atr_i > 0):
            continue
        bar_close_ns = (times[i] + _H4_DELTA).value

        # 1) Check pending cluster confirmations (SLV1-003)
        for side, (s_bar, lvl, ext_w, b_edge, max_vr) in list(pending.items()):
            if i - s_bar > settings.cluster_window_bars:
                del pending[side]
                continue
            cur_vr = max(max_vr, float(vol_ratio[i]))
            if side is Side.BUY:
                if lows[i] < ext_w:
                    pending[side] = (
                        s_bar,
                        lvl,
                        float(lows[i]),
                        float(max(opens[i], closes[i])),
                        cur_vr,
                    )
                    continue
                confirmed = (
                    closes[i] > lvl + _EPS
                    and closes[i] > b_edge + _EPS
                    and closes[i] > opens[i] + _EPS
                )
            else:
                if highs[i] > ext_w:
                    pending[side] = (
                        s_bar,
                        lvl,
                        float(highs[i]),
                        float(min(opens[i], closes[i])),
                        cur_vr,
                    )
                    continue
                confirmed = (
                    closes[i] < lvl - _EPS
                    and closes[i] < b_edge - _EPS
                    and closes[i] < opens[i] - _EPS
                )

            if confirmed:
                del pending[side]
                if (
                    i < first_eval
                    or bar_close_ns < cooldown_ns
                    or cur_vr < settings.min_volume_ratio
                ):
                    continue
                # SLV1-004: SELL strictly requires close < EMA200
                if side is Side.SELL and settings.short_below_ema_only and closes[i] >= ema200[i]:
                    continue

                if i + 1 < n:
                    entry_px = float(opens[i + 1])
                elif live_entry_prices is not None and side in live_entry_prices:
                    entry_px = float(live_entry_prices[side])
                else:
                    entry_px = float(closes[i])

                sig = _build_signal(
                    symbol=spec.symbol,
                    side=side,
                    sweep_bar_time=times[s_bar],
                    confirm_bar_time=times[i],
                    sweep_level=lvl,
                    extreme_wick=ext_w,
                    entry_price=entry_px,
                    atr14=atr_i,
                    ema200=float(ema200[i]),
                    tick=tick,
                    settings=settings,
                    risk_settings=risk_settings,
                    leverage_settings=leverage_settings,
                )
                if sig is None:
                    continue
                signals.append(sig)
                if i + 1 < n:
                    tr = _simulate_exit(sig, i + 1, opens, highs, lows, times, risk_settings)
                    if tr is not None:
                        trades.append(tr)
                        cooldown_ns = tr.exit_time.value
                    else:
                        active_signal = sig
                        cooldown_ns = (times[-1] + _H4_DELTA).value + 1
                else:
                    active_signal = sig
                    cooldown_ns = bar_close_ns + 1

        # 2) Do not arm new sweeps while an open position is active (SLV1-007)
        if bar_close_ns < cooldown_ns:
            continue

        if math.isfinite(prev_lo[i]) and lows[i] < prev_lo[i] - _EPS and Side.BUY not in pending:
            pending[Side.BUY] = (
                i,
                float(prev_lo[i]),
                float(lows[i]),
                float(max(opens[i], closes[i])),
                float(vol_ratio[i]),
            )

        if math.isfinite(prev_hi[i]) and highs[i] > prev_hi[i] + _EPS and Side.SELL not in pending:
            pending[Side.SELL] = (
                i,
                float(prev_hi[i]),
                float(highs[i]),
                float(min(opens[i], closes[i])),
                float(vol_ratio[i]),
            )

    return SweepV1RunResult(
        symbol=spec.symbol,
        bars_analyzed=n,
        last_bar_open=times[-1],
        last_bar_close=times[-1] + _H4_DELTA,
        signals=tuple(signals),
        trades=tuple(trades),
        active_signal=active_signal,
        params_hash=settings.params_hash,
    )
