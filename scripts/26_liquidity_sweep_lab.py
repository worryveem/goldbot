"""Research lab: parallel comparison of Liquidity Sweep Mode A vs Mode B on M15, H1, H4.

Owner request (2026-12-08):
1. Compare Mode A (Direct Structural Sweep & Reclaim Cluster) and Mode B (Inducement Sweep ->
   Order Block / Fibo 0.5-0.786 POI + Micro-CHoCH) in parallel.
2. Test ONLY on M15, H1, H4 (no M5, no M30).
3. Strictly offline research on cached ``data.binance.vision`` archives: no orders, no Telegram,
   no Binance REST calls, and no modification to any LOCKED production rule or engine.

Variants compared:
- Mode A1 (1-bar baseline): single-candle wick sweep beyond confirmed swing + immediate close back
  inside with reversal body (tests Image 11 warning against single-pinbar entries).
- Mode A2 (Cluster Reclaim): wick sweep beyond confirmed swing + 2-to-3 bar cluster reclaim closing
  back inside structure and breaking the extreme sweep candle's body (Image 11 rule).
  Tested both with Dow trend alignment (``dow=True``) and structural-only (``dow=False``).
- Mode B1 (POI + Micro-CHoCH Market): HTF confirmed BOS impulse leaves an Order Block / deep Fibo
  (0.50-0.85) POI; price forms an internal inducement swing, sweeps past inducement into the POI
  without closing beyond the impulse origin, then confirms via Micro-CHoCH close on the trigger
  timeframe (tested on H4->H1, H4->M15, H1->M15, and single-TF H4, H1, M15).
- Mode B2 (POI + Micro-CHoCH -> Post-Sweep OB Limit): same sweep + Micro-CHoCH confirmation as B1,
  then places a limit order at the post-sweep OB boundary with tight SL behind the OB / sweep wick
  (Image 12 rule: "bop SL ve tren OB, khong can tren dinh").

Execution & cost model (aligned with BT-001..BT-007 & ``scripts/18_m15_lab.py``):
- Taker fee 0.05 % per side + 1 tick slippage per side on all default runs.
- Same-bar SL & TP resolves to SL; gap open beyond SL exits at open; open trades at series end are
  excluded; strict causal timestamps (HTF state visible only after HTF candle close).

usage: python scripts/26_liquidity_sweep_lab.py [--symbols BTCUSDT,ETHUSDT,SOLUSDT,XRPUSDT,BNBUSDT]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from gold_forecast.backtest.vision import read_kline_rows
from gold_forecast.config import get_path, load_config

SYMBOLS_DEFAULT = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT")
TICK = {
    "BTCUSDT": 0.1,
    "ETHUSDT": 0.01,
    "SOLUSDT": 0.01,
    "XRPUSDT": 0.0001,
    "BNBUSDT": 0.01,
    "AAVEUSDT": 0.01,
    "CHZUSDT": 0.00001,
    "DOTUSDT": 0.001,
    "ETCUSDT": 0.001,
    "INJUSDT": 0.001,
    "MANAUSDT": 0.0001,
    "TRXUSDT": 0.00001,
}
TF_MINUTES = {"M15": 15, "H1": 60, "H4": 240}
FEE = 0.0005
SLIP_TICKS = 1.0
EPS = 1e-9


# -- offline archive loading (zero network calls) ---------------------------------------------
def load_cached_klines(
    symbol: str, interval: str, start: pd.Timestamp, end: pd.Timestamp
) -> pd.DataFrame:
    """Load OHLC candles strictly from local ``data/raw/binance_vision`` zip files."""
    base = load_config()
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol.upper() / interval
    zips = sorted(cache.glob("*.zip"))
    if not zips:
        msg = f"No local archives found under {cache}"
        raise FileNotFoundError(msg)
    rows = read_kline_rows(zips)
    arr = np.array([[float(x) for x in r[:5]] for r in rows], dtype=np.float64)
    idx = pd.to_datetime(arr[:, 0].astype("int64"), unit="ms", utc=True)
    frame = pd.DataFrame(arr[:, 1:5], index=idx, columns=["open", "high", "low", "close"])
    return frame[(frame.index >= start) & (frame.index < end)]


def resample_ohlc(frame: pd.DataFrame, rule: str, expected_subbars: int = 1) -> pd.DataFrame:
    """Causal UTC left-labeled resample; incomplete trailing buckets are dropped."""
    grouped = frame.resample(rule, label="left", closed="left")
    counts = grouped.close.count()
    out = pd.DataFrame(
        {
            "open": grouped.open.first(),
            "high": grouped.high.max(),
            "low": grouped.low.min(),
            "close": grouped.close.last(),
        }
    )
    return out[counts >= expected_subbars].dropna()


def load_tf_frames(
    symbol: str, warmup_start: pd.Timestamp, end: pd.Timestamp
) -> dict[str, pd.DataFrame]:
    """Return aligned ``M15``, ``H1``, ``H4`` frames from local cache without network access."""
    m15 = load_cached_klines(symbol, "15m", warmup_start, end)
    h1 = resample_ohlc(m15, "1h", expected_subbars=4)
    try:
        h4 = load_cached_klines(symbol, "4h", warmup_start - pd.Timedelta(days=120), end)
    except FileNotFoundError:
        h4 = resample_ohlc(m15, "4h", expected_subbars=16)
    return {"M15": m15, "H1": h1, "H4": h4}


def compute_atr14(frame: pd.DataFrame) -> np.ndarray:
    """SWING-016 simple moving average of 14 True Ranges on closed bars."""
    high = frame["high"].to_numpy()
    low = frame["low"].to_numpy()
    close = frame["close"].to_numpy()
    prev_close = np.r_[np.nan, close[:-1]]
    tr = np.nanmax(
        np.c_[high - low, np.abs(high - prev_close), np.abs(low - prev_close)],
        axis=1,
    )
    return pd.Series(tr).rolling(14).mean().to_numpy()


# -- causal swing & Dow tracker ---------------------------------------------------------------
@dataclass
class Pivot:
    kind: int  # +1 swing high, -1 swing low
    bar: int
    wick: float
    body: float
    conf_bar: int
    conf_time: pd.Timestamp
    swept: bool = False


@dataclass
class ImpulseZone:
    """Causal HTF BOS impulse leg and its unmitigated POI (Order Block / Fibo 0.50-0.85)."""

    side: int  # +1 BUY (bullish BOS), -1 SELL (bearish BOS)
    origin_bar: int
    origin_price: float  # invalidation extreme (Fib 1.0)
    extreme_bar: int
    extreme_price: float  # BOS impulse extreme (Fib 0.0)
    poi_low: float
    poi_high: float
    created_time: pd.Timestamp  # close timestamp of the HTF bar confirming BOS
    inducement_price: float | None = None
    inducement_swept: bool = False
    poi_touched: bool = False
    consumed: bool = False
    invalidated: bool = False


@dataclass
class TradeResult:
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    side: int
    entry: float
    sl: float
    tp: float
    r_net: float


class CausalStructure:
    """Causal wick-based N-bar pivot & Dow structure tracker (no future look-ahead)."""

    def __init__(self, frame: pd.DataFrame, tf_minutes: int, half_width: int = 2) -> None:
        self.frame = frame
        self.tf_delta = pd.Timedelta(minutes=tf_minutes)
        self.w = half_width
        self.open = frame["open"].to_numpy()
        self.high = frame["high"].to_numpy()
        self.low = frame["low"].to_numpy()
        self.close = frame["close"].to_numpy()
        self.body_high = np.maximum(self.open, self.close)
        self.body_low = np.minimum(self.open, self.close)
        self.atr = compute_atr14(frame)
        self.times = frame.index
        self.close_times = frame.index + self.tf_delta
        self.n = len(frame)

        # Precompute causal confirmation flags indexed by confirmation bar i = j + w
        self._conf_high = np.zeros(self.n, dtype=bool)
        self._conf_low = np.zeros(self.n, dtype=bool)
        w = half_width
        if self.n > 2 * w:
            mid_h = self.high[w : self.n - w]
            left_h = np.maximum.reduce([self.high[w - k : self.n - w - k] for k in range(1, w + 1)])
            right_h = np.maximum.reduce(
                [self.high[w + k : self.n - w + k] for k in range(1, w + 1)]
            )
            self._conf_high[2 * w :] = (mid_h >= left_h - EPS) & (mid_h > right_h + EPS)

            mid_l = self.low[w : self.n - w]
            left_l = np.minimum.reduce([self.low[w - k : self.n - w - k] for k in range(1, w + 1)])
            right_l = np.minimum.reduce([self.low[w + k : self.n - w + k] for k in range(1, w + 1)])
            self._conf_low[2 * w :] = (mid_l <= left_l + EPS) & (mid_l < right_l - EPS)

        self.pivots: list[Pivot] = []
        self.seq: list[Pivot] = []
        self.trend: int = 0  # +1 UP, -1 DOWN, 0 NEUTRAL
        self.protected_low: Pivot | None = None
        self.protected_high: Pivot | None = None
        self.zones: list[ImpulseZone] = []

    def close_time(self, idx: int) -> pd.Timestamp:
        return self.close_times[idx]

    def step_bar(self, i: int) -> list[Pivot]:
        """Advance causal state to the close of bar ``i``; return newly confirmed pivots."""
        # 1) Check Dow protection invalidation on close of bar i
        if (
            self.trend == 1
            and self.protected_low is not None
            and self.close[i] < self.protected_low.wick - EPS
        ):
            self.trend = 0
            self.protected_low = None
        elif (
            self.trend == -1
            and self.protected_high is not None
            and self.close[i] > self.protected_high.wick + EPS
        ):
            self.trend = 0
            self.protected_high = None

        # 2) Confirm pivots at j = i - w using only bars [j - w .. i]
        if not (self._conf_high[i] or self._conf_low[i]):
            return []
        new_pivots: list[Pivot] = []
        j = i - self.w
        if self._conf_high[i]:
            p = Pivot(1, j, float(self.high[j]), float(self.body_high[j]), i, self.close_times[i])
            self.pivots.append(p)
            new_pivots.append(p)
            self._push_seq(p, i)
        if self._conf_low[i]:
            p = Pivot(-1, j, float(self.low[j]), float(self.body_low[j]), i, self.close_times[i])
            self.pivots.append(p)
            new_pivots.append(p)
            self._push_seq(p, i)
        return new_pivots

    def _push_seq(self, p: Pivot, conf_bar: int) -> None:
        if self.seq and self.seq[-1].kind == p.kind:
            prev = self.seq[-1]
            more_extreme = p.wick > prev.wick + EPS if p.kind == 1 else p.wick < prev.wick - EPS
            if not more_extreme:
                return
            self.seq.pop()
        self.seq.append(p)
        if len(self.seq) > 300:
            del self.seq[:100]
        self._update_dow_and_zones(conf_bar)

    def _update_dow_and_zones(self, conf_bar: int) -> None:
        highs = [s for s in self.seq if s.kind == 1]
        lows = [s for s in self.seq if s.kind == -1]
        if len(highs) < 2 or len(lows) < 2:
            return

        h_prev, h_cur = highs[-2], highs[-1]
        l_prev, l_cur = lows[-2], lows[-1]
        atr = self.atr[conf_bar]

        # Bullish structure: HH + HL
        if self.seq[-1].kind == 1 and h_cur.wick > h_prev.wick + EPS:
            # Did a bar between h_prev and h_cur close strictly above h_prev.wick (BOS)?
            bos_closes = self.close[h_prev.bar + 1 : conf_bar + 1]
            if len(bos_closes) > 0 and bos_closes.max() > h_prev.wick + EPS:
                origin = l_cur if l_cur.bar < h_cur.bar else l_prev
                if l_cur.wick > l_prev.wick + EPS or self.trend == 1:
                    self.trend = 1
                    self.protected_low = origin
                if math.isfinite(atr) and atr > 0 and (h_cur.wick - origin.wick) >= 1.8 * atr:
                    self._register_zone(1, origin.bar, origin.wick, h_cur.bar, h_cur.wick, conf_bar)

        # Bearish structure: LL + LH
        if self.seq[-1].kind == -1 and l_cur.wick < l_prev.wick - EPS:
            bos_closes = self.close[l_prev.bar + 1 : conf_bar + 1]
            if len(bos_closes) > 0 and bos_closes.min() < l_prev.wick - EPS:
                origin = h_cur if h_cur.bar < l_cur.bar else h_prev
                if h_cur.wick < h_prev.wick - EPS or self.trend == -1:
                    self.trend = -1
                    self.protected_high = origin
                if math.isfinite(atr) and atr > 0 and (origin.wick - l_cur.wick) >= 1.8 * atr:
                    self._register_zone(
                        -1, origin.bar, origin.wick, l_cur.bar, l_cur.wick, conf_bar
                    )

    def _register_zone(
        self,
        side: int,
        origin_bar: int,
        origin_price: float,
        extreme_bar: int,
        extreme_price: float,
        conf_bar: int,
    ) -> None:
        if extreme_bar <= origin_bar:
            return
        # Deduplicate same origin
        for z in reversed(self.zones[-10:]):
            if z.side == side and z.origin_bar == origin_bar:
                return

        leg = abs(extreme_price - origin_price)
        if side == 1:
            fib50 = extreme_price - 0.50 * leg
            fib85 = extreme_price - 0.85 * leg
            poi_low, poi_high = origin_price, fib50
            # Locate last bearish candle (Order Block) inside discount zone [origin, fib50]
            for idx in range(extreme_bar - 1, origin_bar - 1, -1):
                if self.close[idx] < self.open[idx] and self.low[idx] <= fib50 + EPS:
                    poi_low = (
                        min(origin_price, self.low[idx]) if self.low[idx] >= fib85 else origin_price
                    )
                    poi_high = max(self.high[idx], extreme_price - 0.618 * leg)
                    poi_high = min(poi_high, fib50)
                    break
        else:
            fib50 = extreme_price + 0.50 * leg
            fib85 = extreme_price + 0.85 * leg
            poi_low, poi_high = fib50, origin_price
            # Locate last bullish candle (Order Block) inside premium zone [fib50, origin]
            for idx in range(extreme_bar - 1, origin_bar - 1, -1):
                if self.close[idx] > self.open[idx] and self.high[idx] >= fib50 - EPS:
                    poi_high = (
                        max(origin_price, self.high[idx])
                        if self.high[idx] <= fib85
                        else origin_price
                    )
                    poi_low = min(self.low[idx], extreme_price + 0.618 * leg)
                    poi_low = max(poi_low, fib50)
                    break

        self.zones.append(
            ImpulseZone(
                side=side,
                origin_bar=origin_bar,
                origin_price=origin_price,
                extreme_bar=extreme_bar,
                extreme_price=extreme_price,
                poi_low=poi_low,
                poi_high=poi_high,
                created_time=self.close_time(conf_bar),
            )
        )
        if len(self.zones) > 80:
            del self.zones[:30]


# -- conservative trade exit simulator (BT-001..BT-005) ---------------------------------------
def simulate_market_trade(
    entry_bar: int,
    side: int,
    sl: float,
    rr: float,
    tick: float,
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    times: pd.DatetimeIndex,
    tf_delta: pd.Timedelta,
    fee: float = FEE,
    slip_ticks: float = SLIP_TICKS,
) -> TradeResult | None:
    """Simulate a market order filled at ``opens[entry_bar]`` with conservative intrabar rules."""
    n = len(opens)
    if entry_bar >= n:
        return None
    entry = opens[entry_bar]
    dist = (entry - sl) * side
    if dist <= 2 * tick:
        return None
    cost = 2.0 * fee * entry + 2.0 * slip_ticks * tick
    unit = dist + cost
    tp = entry + side * (rr * unit + cost)
    if tp <= 0:
        return None

    for j in range(entry_bar, n):
        if j > entry_bar:
            if (opens[j] - sl) * side <= 0:
                r_gap = ((opens[j] - entry) * side - cost) / unit
                return TradeResult(
                    times[entry_bar], times[j] + tf_delta, side, entry, sl, tp, r_gap
                )
            if (opens[j] - tp) * side >= 0:
                return TradeResult(times[entry_bar], times[j] + tf_delta, side, entry, sl, tp, rr)
        hit_sl = (lows[j] <= sl + EPS) if side == 1 else (highs[j] >= sl - EPS)
        hit_tp = (highs[j] >= tp - EPS) if side == 1 else (lows[j] <= tp + EPS)
        if hit_sl:
            return TradeResult(times[entry_bar], times[j] + tf_delta, side, entry, sl, tp, -1.0)
        if hit_tp:
            return TradeResult(times[entry_bar], times[j] + tf_delta, side, entry, sl, tp, rr)
    return None


def simulate_limit_order(
    placed_bar: int,
    expiry_bars: int,
    side: int,
    limit_price: float,
    sl: float,
    rr: float,
    tick: float,
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    times: pd.DatetimeIndex,
    tf_delta: pd.Timedelta,
    fee: float = FEE,
    slip_ticks: float = SLIP_TICKS,
) -> TradeResult | None:
    """Simulate a resting limit order active on ``[placed_bar + 1 .. placed_bar + expiry_bars]``."""
    n = len(opens)
    dist_plan = (limit_price - sl) * side
    if dist_plan <= 2 * tick:
        return None
    cost_plan = 2.0 * fee * limit_price + 2.0 * slip_ticks * tick
    tp_plan = limit_price + side * (rr * (dist_plan + cost_plan) + cost_plan)
    if tp_plan <= 0:
        return None

    end_wait = min(n, placed_bar + 1 + expiry_bars)
    fill_bar = -1
    entry = limit_price
    for k in range(placed_bar + 1, end_wait):
        # Cancel if target or SL extreme already reached before fill
        if side == 1 and highs[k] >= tp_plan - EPS and lows[k] > limit_price + EPS:
            return None
        if side == -1 and lows[k] <= tp_plan + EPS and highs[k] < limit_price - EPS:
            return None
        touched = (lows[k] <= limit_price + EPS) if side == 1 else (highs[k] >= limit_price - EPS)
        if touched:
            entry = min(opens[k], limit_price) if side == 1 else max(opens[k], limit_price)
            fill_bar = k
            break

    if fill_bar < 0:
        return None

    dist = (entry - sl) * side
    if dist <= 2 * tick:
        return None
    cost = 2.0 * fee * entry + 2.0 * slip_ticks * tick
    unit = dist + cost
    tp = entry + side * (rr * unit + cost)
    if tp <= 0:
        return None

    for j in range(fill_bar, n):
        if j > fill_bar:
            if (opens[j] - sl) * side <= 0:
                r_gap = ((opens[j] - entry) * side - cost) / unit
                return TradeResult(times[fill_bar], times[j] + tf_delta, side, entry, sl, tp, r_gap)
            if (opens[j] - tp) * side >= 0:
                return TradeResult(times[fill_bar], times[j] + tf_delta, side, entry, sl, tp, rr)
        hit_sl = (lows[j] <= sl + EPS) if side == 1 else (highs[j] >= sl - EPS)
        if hit_sl:
            return TradeResult(times[fill_bar], times[j] + tf_delta, side, entry, sl, tp, -1.0)
        # BT-002: no TP counted on the limit fill bar itself (intrabar order unknown)
        if j > fill_bar:
            hit_tp = (highs[j] >= tp - EPS) if side == 1 else (lows[j] <= tp + EPS)
            if hit_tp:
                return TradeResult(times[fill_bar], times[j] + tf_delta, side, entry, sl, tp, rr)
    return None


# -- MODE A: Direct Structural Sweep & Reclaim (A1 single-bar vs A2 multi-bar cluster) --------
@dataclass
class PendingSweepA:
    side: int
    level: float
    start_bar: int
    extreme_price: float
    extreme_body_edge: float  # body_high of lowest bar for BUY; body_low of highest bar for SELL


def run_mode_a(
    frame: pd.DataFrame,
    tf_name: str,
    tick: float,
    eval_start: pd.Timestamp,
    *,
    cluster_confirm: bool = True,
    dow_filter: bool = True,
    rr: float = 3.0,
    pivot_width: int = 3,
    max_sweep_bars: int = 3,
) -> list[TradeResult]:
    """Run Mode A (Sweep & Reclaim) on a single timeframe (``M15``, ``H1``, or ``H4``)."""
    st = CausalStructure(frame, TF_MINUTES[tf_name], half_width=pivot_width)
    first_eval = int(frame.index.searchsorted(eval_start))
    pending: dict[int, PendingSweepA] = {}
    trades: list[TradeResult] = []
    last_signal_bar = -10

    for i in range(st.n):
        atr = st.atr[i]
        has_atr = math.isfinite(atr) and atr > 0

        # 1) Evaluate active pending cluster sweeps (Mode A2) on bar i
        if cluster_confirm and has_atr:
            for side, sw in list(pending.items()):
                age = i - sw.start_bar
                if age > max_sweep_bars or (dow_filter and st.trend != side):
                    del pending[side]
                    continue

                if side == 1:
                    if st.low[i] < sw.extreme_price - EPS:
                        sw.extreme_price = st.low[i]
                        sw.extreme_body_edge = st.body_high[i]
                    # Invalidate if sweep goes too deep (> 1.5 ATR below level)
                    if sw.level - sw.extreme_price > 1.5 * atr:
                        del pending[side]
                        continue
                    reclaimed = (
                        st.close[i] > sw.level + EPS
                        and st.close[i] > sw.extreme_body_edge + EPS
                        and st.close[i] > st.open[i] + EPS
                    )
                else:
                    if st.high[i] > sw.extreme_price + EPS:
                        sw.extreme_price = st.high[i]
                        sw.extreme_body_edge = st.body_low[i]
                    if sw.extreme_price - sw.level > 1.5 * atr:
                        del pending[side]
                        continue
                    reclaimed = (
                        st.close[i] < sw.level - EPS
                        and st.close[i] < sw.extreme_body_edge - EPS
                        and st.close[i] < st.open[i] - EPS
                    )

                if reclaimed:
                    del pending[side]
                    if i >= first_eval and i + 1 < st.n and i > last_signal_bar:
                        buf = max(0.15 * atr, 2.0 * tick)
                        sl = sw.extreme_price - side * buf
                        sl_dist = (st.open[i + 1] - sl) * side
                        if 0.3 * atr <= sl_dist <= 3.5 * atr:
                            tr = simulate_market_trade(
                                i + 1,
                                side,
                                sl,
                                rr,
                                tick,
                                st.open,
                                st.high,
                                st.low,
                                st.times,
                                st.tf_delta,
                            )
                            if tr is not None:
                                trades.append(tr)
                                last_signal_bar = i

        # 2) Detect new sweeps of unswept confirmed pivots on bar i
        if has_atr:
            min_pierce = max(2.0 * tick, 0.03 * atr)
            # Only consider recent unswept pivots (within last 120 bars)
            for p in reversed(st.pivots):
                if i - p.bar > 120:
                    break
                if p.swept:
                    continue
                if p.kind == -1 and st.low[i] < p.wick - EPS:
                    p.swept = True
                    pierce = p.wick - st.low[i]
                    if pierce < min_pierce or pierce > 1.5 * atr:
                        continue
                    if dow_filter and st.trend != 1:
                        continue
                    if not cluster_confirm:
                        # Mode A1: 1-bar immediate close back inside
                        if (
                            st.close[i] > p.wick + EPS
                            and st.close[i] > st.open[i] + EPS
                            and i >= first_eval
                            and i + 1 < st.n
                            and i > last_signal_bar
                        ):
                            buf = max(0.15 * atr, 2.0 * tick)
                            sl = st.low[i] - buf
                            sl_dist = st.open[i + 1] - sl
                            if 0.3 * atr <= sl_dist <= 3.5 * atr:
                                tr = simulate_market_trade(
                                    i + 1,
                                    1,
                                    sl,
                                    rr,
                                    tick,
                                    st.open,
                                    st.high,
                                    st.low,
                                    st.times,
                                    st.tf_delta,
                                )
                                if tr is not None:
                                    trades.append(tr)
                                    last_signal_bar = i
                    elif 1 not in pending:
                        pending[1] = PendingSweepA(1, p.wick, i, st.low[i], st.body_high[i])

                elif p.kind == 1 and st.high[i] > p.wick + EPS:
                    p.swept = True
                    pierce = st.high[i] - p.wick
                    if pierce < min_pierce or pierce > 1.5 * atr:
                        continue
                    if dow_filter and st.trend != -1:
                        continue
                    if not cluster_confirm:
                        if (
                            st.close[i] < p.wick - EPS
                            and st.close[i] < st.open[i] - EPS
                            and i >= first_eval
                            and i + 1 < st.n
                            and i > last_signal_bar
                        ):
                            buf = max(0.15 * atr, 2.0 * tick)
                            sl = st.high[i] + buf
                            sl_dist = sl - st.open[i + 1]
                            if 0.3 * atr <= sl_dist <= 3.5 * atr:
                                tr = simulate_market_trade(
                                    i + 1,
                                    -1,
                                    sl,
                                    rr,
                                    tick,
                                    st.open,
                                    st.high,
                                    st.low,
                                    st.times,
                                    st.tf_delta,
                                )
                                if tr is not None:
                                    trades.append(tr)
                                    last_signal_bar = i
                    elif -1 not in pending:
                        pending[-1] = PendingSweepA(-1, p.wick, i, st.high[i], st.body_low[i])

        # 3) Advance causal structure at close of bar i
        st.step_bar(i)

    return trades


# -- MODE B: HTF Inducement Sweep -> OB/Fibo POI + Trigger TF Micro-CHoCH ---------------------
def run_mode_b(
    htf_frame: pd.DataFrame,
    htf_name: str,
    ltf_frame: pd.DataFrame,
    ltf_name: str,
    tick: float,
    eval_start: pd.Timestamp,
    *,
    entry_style: str = "market",  # "market" (B1: Image 13) or "ob_limit" (B2: Image 12)
    rr: float = 3.0,
) -> list[TradeResult]:
    """Run Mode B with causal HTF POI / Inducement mapping and LTF Micro-CHoCH execution."""
    htf = CausalStructure(htf_frame, TF_MINUTES[htf_name], half_width=2)
    ltf = CausalStructure(ltf_frame, TF_MINUTES[ltf_name], half_width=2)
    first_eval = int(ltf_frame.index.searchsorted(eval_start))

    htf_close_ns = htf.close_times.as_unit("ns").asi8
    ltf_close_ns = ltf.close_times.as_unit("ns").asi8
    htf_ptr = 0
    active_zones: list[ImpulseZone] = []
    zone_swept_extreme: dict[int, float] = {}
    zone_touch_bar: dict[int, int] = {}
    trades: list[TradeResult] = []
    last_signal_bar = -5

    for i in range(ltf.n):
        ltf_t_ns = int(ltf_close_ns[i])

        # 1) Advance HTF strictly up to HTF bars closed at or before ltf_close_t (zero look-ahead)
        htf_advanced = False
        while htf_ptr < htf.n and int(htf_close_ns[htf_ptr]) <= ltf_t_ns:
            prev_zone_count = len(htf.zones)
            htf.step_bar(htf_ptr)
            for z in htf.zones[prev_zone_count:]:
                active_zones.append(z)
                htf_advanced = True
            htf_ptr += 1

        if htf_advanced:
            active_zones = [z for z in active_zones if not z.consumed and not z.invalidated][-6:]
        atr_ltf = ltf.atr[i]
        has_atr = math.isfinite(atr_ltf) and atr_ltf > 0

        # 2) Update LTF causal swings up to bar i
        new_ltf_pivots = ltf.step_bar(i)

        if not has_atr or not active_zones:
            continue

        # 3) Update inducement, POI tap, invalidation, and Micro-CHoCH per active HTF zone
        prune_needed = False
        for z in active_zones:
            if z.consumed or z.invalidated:
                prune_needed = True
                continue
            zid = id(z)
            # Only process LTF bars strictly after zone creation
            if ltf_t_ns <= z.created_time.value:
                continue

            if z.side == 1:
                # Invalidate if price closes below impulse origin
                if ltf.close[i] < z.origin_price - EPS:
                    z.invalidated = True
                    continue
                # Cancel if price makes a major new impulse high before tapping POI
                if not z.poi_touched and ltf.high[i] > z.extreme_price + 0.5 * (
                    z.extreme_price - z.origin_price
                ):
                    z.invalidated = True
                    continue

                # Register internal inducement low formed ABOVE the POI during pullback
                if not z.poi_touched:
                    for p in new_ltf_pivots:
                        if (
                            p.kind == -1
                            and z.poi_high < p.wick < z.extreme_price
                            and (z.inducement_price is None or p.wick < z.inducement_price)
                        ):
                            z.inducement_price = p.wick

                # Check if inducement is swept
                if z.inducement_price is not None and ltf.low[i] < z.inducement_price - EPS:
                    z.inducement_swept = True

                # Check POI tap (requires inducement to have formed and been swept!)
                if z.inducement_swept and ltf.low[i] <= z.poi_high + EPS:
                    if not z.poi_touched:
                        z.poi_touched = True
                        zone_touch_bar[zid] = i
                        zone_swept_extreme[zid] = ltf.low[i]
                    else:
                        zone_swept_extreme[zid] = min(zone_swept_extreme[zid], ltf.low[i])

                # Once inside/after POI tap, trigger via Cluster Reclaim (B3) or Micro-CHoCH (B1/B2)
                if z.poi_touched:
                    if i - zone_touch_bar[zid] > 32:
                        z.invalidated = True
                        continue
                    if entry_style == "poi_cluster":
                        t_bar = zone_touch_bar[zid]
                        if (
                            i > t_bar
                            and ltf.close[i] > ltf.open[i] + EPS
                            and ltf.close[i] > max(ltf.body_high[t_bar], ltf.body_high[i - 1]) + EPS
                        ):
                            z.consumed = True
                            if i < first_eval or i + 1 >= ltf.n or i <= last_signal_bar:
                                continue
                            tr = _execute_mode_b_signal(
                                i,
                                1,
                                t_bar,
                                zone_swept_extreme[zid],
                                atr_ltf,
                                tick,
                                rr,
                                "market",
                                ltf,
                            )
                            if tr is not None:
                                trades.append(tr)
                                last_signal_bar = i
                        continue
                    recent_highs = [
                        p
                        for p in ltf.pivots[-8:]
                        if p.kind == 1 and p.conf_bar < i and p.wick < z.extreme_price
                    ]
                    if not recent_highs:
                        continue
                    choch_level = recent_highs[-1].wick
                    if ltf.close[i] > choch_level + EPS and ltf.close[i] > ltf.open[i] + EPS:
                        z.consumed = True
                        if i < first_eval or i + 1 >= ltf.n or i <= last_signal_bar:
                            continue
                        tr = _execute_mode_b_signal(
                            i,
                            1,
                            zone_touch_bar[zid],
                            zone_swept_extreme[zid],
                            atr_ltf,
                            tick,
                            rr,
                            entry_style,
                            ltf,
                        )
                        if tr is not None:
                            trades.append(tr)
                            last_signal_bar = i

            else:  # SELL setup (like BTC 65,800 Short & TRU 0.23451 Short)
                if ltf.close[i] > z.origin_price + EPS:
                    z.invalidated = True
                    continue
                if not z.poi_touched and ltf.low[i] < z.extreme_price - 0.5 * (
                    z.origin_price - z.extreme_price
                ):
                    z.invalidated = True
                    continue

                # Internal inducement high ("Short Liquidity") formed BELOW the POI
                if not z.poi_touched:
                    for p in new_ltf_pivots:
                        if (
                            p.kind == 1
                            and z.extreme_price < p.wick < z.poi_low
                            and (z.inducement_price is None or p.wick > z.inducement_price)
                        ):
                            z.inducement_price = p.wick

                if z.inducement_price is not None and ltf.high[i] > z.inducement_price + EPS:
                    z.inducement_swept = True

                if z.inducement_swept and ltf.high[i] >= z.poi_low - EPS:
                    if not z.poi_touched:
                        z.poi_touched = True
                        zone_touch_bar[zid] = i
                        zone_swept_extreme[zid] = ltf.high[i]
                    else:
                        zone_swept_extreme[zid] = max(zone_swept_extreme[zid], ltf.high[i])

                if z.poi_touched:
                    if i - zone_touch_bar[zid] > 32:
                        z.invalidated = True
                        continue
                    if entry_style == "poi_cluster":
                        t_bar = zone_touch_bar[zid]
                        if (
                            i > t_bar
                            and ltf.close[i] < ltf.open[i] - EPS
                            and ltf.close[i] < min(ltf.body_low[t_bar], ltf.body_low[i - 1]) - EPS
                        ):
                            z.consumed = True
                            if i < first_eval or i + 1 >= ltf.n or i <= last_signal_bar:
                                continue
                            tr = _execute_mode_b_signal(
                                i,
                                -1,
                                t_bar,
                                zone_swept_extreme[zid],
                                atr_ltf,
                                tick,
                                rr,
                                "market",
                                ltf,
                            )
                            if tr is not None:
                                trades.append(tr)
                                last_signal_bar = i
                        continue
                    recent_lows = [
                        p
                        for p in ltf.pivots[-8:]
                        if p.kind == -1 and p.conf_bar < i and p.wick > z.extreme_price
                    ]
                    if not recent_lows:
                        continue
                    choch_level = recent_lows[-1].wick
                    if ltf.close[i] < choch_level - EPS and ltf.close[i] < ltf.open[i] - EPS:
                        z.consumed = True
                        if i < first_eval or i + 1 >= ltf.n or i <= last_signal_bar:
                            continue
                        tr = _execute_mode_b_signal(
                            i,
                            -1,
                            zone_touch_bar[zid],
                            zone_swept_extreme[zid],
                            atr_ltf,
                            tick,
                            rr,
                            entry_style,
                            ltf,
                        )
                        if tr is not None:
                            trades.append(tr)
                            last_signal_bar = i

        if prune_needed:
            active_zones = [z for z in active_zones if not z.consumed and not z.invalidated][-6:]

    return trades


def _execute_mode_b_signal(
    choch_bar: int,
    side: int,
    touch_bar: int,
    swept_extreme: float,
    atr_ltf: float,
    tick: float,
    rr: float,
    entry_style: str,
    ltf: CausalStructure,
) -> TradeResult | None:
    buf = max(0.15 * atr_ltf, 2.0 * tick)
    if entry_style == "market":
        sl = swept_extreme - side * buf
        sl_dist = (ltf.open[choch_bar + 1] - sl) * side
        if not (0.3 * atr_ltf <= sl_dist <= 4.5 * atr_ltf):
            return None
        return simulate_market_trade(
            choch_bar + 1,
            side,
            sl,
            rr,
            tick,
            ltf.open,
            ltf.high,
            ltf.low,
            ltf.times,
            ltf.tf_delta,
        )

    # entry_style == "ob_limit" (Image 12: post-sweep Order Block retest with tight OB stop)
    search_start = max(0, touch_bar - 1)
    ob_bar = -1
    for idx in range(choch_bar - 1, search_start - 1, -1):
        is_opp = (ltf.close[idx] < ltf.open[idx]) if side == 1 else (ltf.close[idx] > ltf.open[idx])
        if is_opp:
            ob_bar = idx
            break

    if ob_bar >= 0:
        if side == 1:
            limit_price = ltf.high[ob_bar]
            ob_extreme = min(ltf.low[ob_bar], swept_extreme)
        else:
            limit_price = ltf.low[ob_bar]
            ob_extreme = max(ltf.high[ob_bar], swept_extreme)
        # Image 12 rule: tighten SL to OB extreme if sweep wick was huge, else swept_extreme
        tight_extreme = ltf.low[ob_bar] if side == 1 else ltf.high[ob_bar]
        if abs(limit_price - tight_extreme) >= 0.35 * atr_ltf:
            sl = tight_extreme - side * buf
        else:
            sl = ob_extreme - side * buf
    else:
        limit_price = (ltf.close[choch_bar] + swept_extreme) / 2.0
        sl = swept_extreme - side * buf

    sl_dist = (limit_price - sl) * side
    if not (0.3 * atr_ltf <= sl_dist <= 4.0 * atr_ltf):
        return None
    return simulate_limit_order(
        choch_bar,
        24,
        side,
        limit_price,
        sl,
        rr,
        tick,
        ltf.open,
        ltf.high,
        ltf.low,
        ltf.times,
        ltf.tf_delta,
    )


# -- metrics & IS/OOS summary -----------------------------------------------------------------
@dataclass
class SummaryMetrics:
    trades: int
    win_rate_pct: float
    pf: float
    net_r: float
    exp_r: float
    max_dd_r: float


def summarize_trades(trades: list[TradeResult]) -> SummaryMetrics:
    if not trades:
        return SummaryMetrics(0, 0.0, 0.0, 0.0, 0.0, 0.0)
    rs = np.array([t.r_net for t in sorted(trades, key=lambda x: x.exit_time)], dtype=np.float64)
    wins = int((rs > 0).sum())
    gross_win = float(rs[rs > 0].sum())
    gross_loss = float(-rs[rs < 0].sum())
    pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)
    equity = np.cumsum(rs)
    peaks = np.maximum.accumulate(np.r_[0.0, equity])[:-1]
    dd = float(np.max(np.maximum(0.0, peaks - equity))) if len(equity) else 0.0
    net_r = float(rs.sum())
    return SummaryMetrics(
        trades=len(rs),
        win_rate_pct=round(100.0 * wins / len(rs), 1),
        pf=pf,
        net_r=round(net_r, 1),
        exp_r=round(net_r / len(rs), 3),
        max_dd_r=round(dd, 1),
    )


def _evaluate_symbol_all_configs(
    sym: str,
    warmup_start: pd.Timestamp,
    eval_start: pd.Timestamp,
    eval_end: pd.Timestamp,
) -> tuple[str, dict[str, list[TradeResult]]]:
    """Worker: load frames once for ``sym`` and run all Mode A & Mode B configurations."""
    frames = load_tf_frames(sym, warmup_start, eval_end)
    tk = TICK.get(sym, 0.01)
    out: dict[str, list[TradeResult]] = {}

    for tf in ("M15", "H1", "H4"):
        for rr in (2.0, 3.0, 4.0):
            r_tag = f"RR{int(rr)}"
            out[f"A1_1bar_dow_{tf}_{r_tag}"] = run_mode_a(
                frames[tf], tf, tk, eval_start, cluster_confirm=False, dow_filter=True, rr=rr
            )
            out[f"A2_cluster_dow_{tf}_{r_tag}"] = run_mode_a(
                frames[tf], tf, tk, eval_start, cluster_confirm=True, dow_filter=True, rr=rr
            )
            out[f"A2_cluster_all_{tf}_{r_tag}"] = run_mode_a(
                frames[tf], tf, tk, eval_start, cluster_confirm=True, dow_filter=False, rr=rr
            )

    b_pairs = (
        ("H4", "H1"),
        ("H4", "M15"),
        ("H1", "M15"),
        ("H4", "H4"),
        ("H1", "H1"),
        ("M15", "M15"),
    )
    for htf_name, ltf_name in b_pairs:
        pair_label = f"{htf_name}->{ltf_name}" if htf_name != ltf_name else htf_name
        for rr in (2.0, 3.0, 4.0):
            r_tag = f"RR{int(rr)}"
            out[f"B1_mkt_{pair_label}_{r_tag}"] = run_mode_b(
                frames[htf_name],
                htf_name,
                frames[ltf_name],
                ltf_name,
                tk,
                eval_start,
                entry_style="market",
                rr=rr,
            )
            out[f"B2_ob_{pair_label}_{r_tag}"] = run_mode_b(
                frames[htf_name],
                htf_name,
                frames[ltf_name],
                ltf_name,
                tk,
                eval_start,
                entry_style="ob_limit",
                rr=rr,
            )
            out[f"B3_cls_{pair_label}_{r_tag}"] = run_mode_b(
                frames[htf_name],
                htf_name,
                frames[ltf_name],
                ltf_name,
                tk,
                eval_start,
                entry_style="poi_cluster",
                rr=rr,
            )
    return sym, out


def _config_descriptions() -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for tf in ("M15", "H1", "H4"):
        for rr in (2, 3, 4):
            items.append(
                (f"A1_1bar_dow_{tf}_RR{rr}", f"Mode A1 (1-bar pinbar, Dow) | {tf} | RR 1:{rr}")
            )
            items.append(
                (
                    f"A2_cluster_dow_{tf}_RR{rr}",
                    f"Mode A2 (Cluster Reclaim, Dow) | {tf} | RR 1:{rr}",
                )
            )
            items.append(
                (
                    f"A2_cluster_all_{tf}_RR{rr}",
                    f"Mode A2 (Cluster Reclaim, All) | {tf} | RR 1:{rr}",
                )
            )
    for htf_name, ltf_name in (
        ("H4", "H1"),
        ("H4", "M15"),
        ("H1", "M15"),
        ("H4", "H4"),
        ("H1", "H1"),
        ("M15", "M15"),
    ):
        pair_label = f"{htf_name}->{ltf_name}" if htf_name != ltf_name else htf_name
        for rr in (2, 3, 4):
            items.append(
                (
                    f"B1_mkt_{pair_label}_RR{rr}",
                    f"Mode B1 (POI+IDM+CHoCH Mkt) | {pair_label} | RR 1:{rr}",
                )
            )
            items.append(
                (
                    f"B2_ob_{pair_label}_RR{rr}",
                    f"Mode B2 (POI+IDM+CHoCH OB Limit) | {pair_label} | RR 1:{rr}",
                )
            )
            items.append(
                (
                    f"B3_cls_{pair_label}_RR{rr}",
                    f"Mode B3 (POI+IDM+Cluster Reclaim) | {pair_label} | RR 1:{rr}",
                )
            )
    return items


_DEFAULT_WARMUP = pd.Timestamp("2024-10-01", tz="UTC")
_DEFAULT_EVAL_START = pd.Timestamp("2025-01-01", tz="UTC")
_DEFAULT_SPLIT_MID = pd.Timestamp("2026-01-01", tz="UTC")
_DEFAULT_EVAL_END = pd.Timestamp("2026-12-05", tz="UTC")


def run_comparison_suite(
    symbols: tuple[str, ...] = SYMBOLS_DEFAULT,
    warmup_start: pd.Timestamp = _DEFAULT_WARMUP,
    eval_start: pd.Timestamp = _DEFAULT_EVAL_START,
    split_mid: pd.Timestamp = _DEFAULT_SPLIT_MID,
    eval_end: pd.Timestamp = _DEFAULT_EVAL_END,
) -> dict[str, dict]:
    """Run all Mode A and Mode B configurations across M15, H1, H4 in parallel across symbols."""
    results_by_sym: dict[str, dict[str, list[TradeResult]]] = {}
    max_workers = min(len(symbols), 5)
    if max_workers <= 1:
        for sym in symbols:
            _, res = _evaluate_symbol_all_configs(sym, warmup_start, eval_start, eval_end)
            results_by_sym[sym] = res
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                pool.submit(_evaluate_symbol_all_configs, sym, warmup_start, eval_start, eval_end)
                for sym in symbols
            ]
            for fut in concurrent.futures.as_completed(futures):
                sym, res = fut.result()
                results_by_sym[sym] = res

    report: dict[str, dict] = {}
    for key, desc in _config_descriptions():
        all_trades: list[TradeResult] = []
        y2025_trades: list[TradeResult] = []
        y2026_trades: list[TradeResult] = []
        per_symbol: dict[str, dict] = {}
        pos_symbols = 0

        for sym in symbols:
            sym_trades = results_by_sym[sym][key]
            all_trades.extend(sym_trades)
            y25 = [t for t in sym_trades if t.entry_time < split_mid]
            y26 = [t for t in sym_trades if t.entry_time >= split_mid]
            y2025_trades.extend(y25)
            y2026_trades.extend(y26)
            sm = summarize_trades(sym_trades)
            if sm.net_r > 0:
                pos_symbols += 1
            per_symbol[sym] = asdict(sm)

        report[key] = {
            "description": desc,
            "full_2y": asdict(summarize_trades(all_trades)),
            "y2025_is": asdict(summarize_trades(y2025_trades)),
            "y2026_oos": asdict(summarize_trades(y2026_trades)),
            "positive_symbols": f"{pos_symbols}/{len(symbols)}",
            "per_symbol": per_symbol,
        }

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--symbols",
        default=",".join(SYMBOLS_DEFAULT),
        help="Comma-separated symbols cached in data/raw/binance_vision",
    )
    parser.add_argument(
        "--out",
        default="artifacts/reports/backtest/liquidity_sweep_m15_h1_h4_2025_2026.json",
        help="Output JSON report path",
    )
    args = parser.parse_args()
    symbols = tuple(s.strip().upper() for s in args.symbols.split(",") if s.strip())

    report = run_comparison_suite(symbols=symbols)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    header = (
        f"{'Variant':<34} | {'Trd':>5} | {'WR%':>5} | {'PF':>5} | "
        f"{'NetR':>7} | {'DD_R':>6} | {'2025R':>7} | {'2026R':>7} | {'Sym+'}"
    )
    print(header)
    print("-" * len(header))
    for key, row in report.items():
        f2 = row["full_2y"]
        y1 = row["y2025_is"]
        y2 = row["y2026_oos"]
        print(
            f"{key:<34} | {f2['trades']:>5} | {f2['win_rate_pct']:>5.1f} | {f2['pf']:>5.2f} | "
            f"{f2['net_r']:>+7.1f} | {f2['max_dd_r']:>6.1f} | {y1['net_r']:>+7.1f} | "
            f"{y2['net_r']:>+7.1f} | {row['positive_symbols']}"
        )
    print(f"\nSaved JSON report -> {out_path}")


if __name__ == "__main__":
    main()
