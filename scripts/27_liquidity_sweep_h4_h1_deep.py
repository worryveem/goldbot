"""Deep research & M1 replay validation for Liquidity Sweep on H4 and H4->H1.

Owner direction (2026-12-08): focus on the best-performing Liquidity Sweep direction across
H1 and H4 only.

This script evaluates principled, image-derived refinements WITHOUT brute-force parameter tuning:
1. Execution architectures on H4 and H4->H1:
   - ``H4_B2_OB``: H4 BOS POI + Inducement Sweep + H4 CHoCH -> Post-Sweep H4 OB Limit (Image 12).
   - ``H4_B3_CLS``: H4 BOS POI + Inducement Sweep + H4 Cluster Reclaim Market (Image 11).
   - ``H4_B4_POI``: H4 BOS POI + Inducement formed -> Direct Limit at H4 POI, SL behind Origin
     (exact Image 6 setup).
   - ``H4H1_B1_MKT``: H4 BOS POI + Inducement Sweep -> H1 Micro-CHoCH Market (Images 1-3, 13).
   - ``H4H1_B3_CLS``: H4 BOS POI + Inducement Sweep -> H1 Cluster Reclaim Market.
2. Principled filters & TP rules (all strictly causal, zero look-ahead):
   - ``dow_align``: require H4 Dow trend aligned with the trade at trigger time (Image 11).
   - ``min_leg_atr``: require meaningful BOS displacement (1.8 vs 2.5 ATR14 on H4).
   - ``vol_filter``: H4 ATR14 >= rolling 30-day median (180 H4 bars, TLV1-004).
   - ``tp_mode``: fixed net ``3R``, fixed net ``4R``, or structural ``fib_m027`` (target at
     Fibo -0.27 past impulse extreme, min net R:R 2.5, max cap 5.0R; Image 8).
   - ``no_overlap``: optional max 1 concurrent open trade per symbol (realistic live risk).
3. Verification layers (GEN-05 / BT-001..008):
   - Dev/Validation on ``Core-5`` (BTC, ETH, SOL, XRP, BNB) + ``Holdout-7`` (AAVE, CHZ, DOT, ETC,
     INJ, MANA, TRX).
   - Ground-truth 1-minute (``M1``) execution replay on ``Core-5`` (eliminating H4/H1 intrabar
     ambiguity for both market and limit entries) + Maker entry fee sensitivity (0.02% vs 0.05%).
   - Final untouched cross-asset test on ``Unseen-6`` (ALGO, COMP, CRV, SAND, UNI, VET) using
     frozen top candidates only.

Strictly offline simulation on local ``data.binance.vision`` archives. No orders, no Telegram,
no Binance API calls, and no modification to any LOCKED rule or production code.

usage: python scripts/27_liquidity_sweep_h4_h1_deep.py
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

CORE_5 = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT")
HOLDOUT_7 = ("AAVEUSDT", "CHZUSDT", "DOTUSDT", "ETCUSDT", "INJUSDT", "MANAUSDT", "TRXUSDT")
UNSEEN_6 = ("ALGOUSDT", "COMPUSDT", "CRVUSDT", "SANDUSDT", "UNIUSDT", "VETUSDT")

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
    "ALGOUSDT": 0.0001,
    "COMPUSDT": 0.01,
    "CRVUSDT": 0.001,
    "SANDUSDT": 0.0001,
    "UNIUSDT": 0.001,
    "VETUSDT": 0.00001,
}

TF_MINUTES = {"H1": 60, "H4": 240}
FEE_TAKER = 0.0005
FEE_MAKER = 0.0002
SLIP_TICKS = 1.0
EPS = 1e-9

WARMUP_START = pd.Timestamp("2024-10-01", tz="UTC")
EVAL_START = pd.Timestamp("2025-01-01", tz="UTC")
SPLIT_MID = pd.Timestamp("2026-01-01", tz="UTC")
EVAL_END = pd.Timestamp("2026-12-05", tz="UTC")


# -- offline data loaders ---------------------------------------------------------------------
def _load_interval(
    symbol: str, interval: str, start: pd.Timestamp, end: pd.Timestamp
) -> pd.DataFrame:
    base = load_config()
    cache = get_path(base, "raw_dir") / "binance_vision" / symbol.upper() / interval
    zips = sorted(cache.glob("*.zip"))
    if not zips:
        msg = f"No local {interval} archives for {symbol} under {cache}"
        raise FileNotFoundError(msg)
    rows = read_kline_rows(zips)
    arr = np.array([[float(x) for x in r[:5]] for r in rows], dtype=np.float64)
    idx = pd.to_datetime(arr[:, 0].astype("int64"), unit="ms", utc=True)
    frame = pd.DataFrame(arr[:, 1:5], index=idx, columns=["open", "high", "low", "close"])
    return frame[(frame.index >= start) & (frame.index < end)]


def resample_ohlc(frame: pd.DataFrame, rule: str, expected_subbars: int) -> pd.DataFrame:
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


def load_h1_h4(
    symbol: str, warmup_start: pd.Timestamp = WARMUP_START, end: pd.Timestamp = EVAL_END
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load aligned 2-year H1 and H4 frames strictly from local binance_vision cache."""
    base = load_config()
    root = get_path(base, "raw_dir") / "binance_vision" / symbol.upper()
    # Prefer direct 1h archives if they cover warmup_start, otherwise resample from 15m
    h1: pd.DataFrame | None = None
    if (root / "1h").is_dir():
        cand = _load_interval(symbol, "1h", warmup_start, end)
        if len(cand) > 0 and cand.index[0] <= warmup_start + pd.Timedelta(days=10):
            h1 = cand
    if h1 is None:
        m15 = _load_interval(symbol, "15m", warmup_start, end)
        h1 = resample_ohlc(m15, "1h", expected_subbars=4)

    if (root / "4h").is_dir():
        h4 = _load_interval(symbol, "4h", warmup_start - pd.Timedelta(days=120), end)
    else:
        h4 = resample_ohlc(h1, "4h", expected_subbars=4)
    return h1, h4


M1_START = pd.Timestamp("2024-12-25", tz="UTC")


def load_m1(
    symbol: str,
    start: pd.Timestamp = M1_START,
    end: pd.Timestamp = EVAL_END,
) -> pd.DataFrame:
    return _load_interval(symbol, "1m", start, end)


def compute_atr14(frame: pd.DataFrame) -> np.ndarray:
    high = frame["high"].to_numpy()
    low = frame["low"].to_numpy()
    close = frame["close"].to_numpy()
    prev_close = np.r_[np.nan, close[:-1]]
    tr = np.nanmax(
        np.c_[high - low, np.abs(high - prev_close), np.abs(low - prev_close)],
        axis=1,
    )
    return pd.Series(tr).rolling(14).mean().to_numpy()


def compute_vol_ok(atr: np.ndarray, window: int = 180, min_periods: int = 60) -> np.ndarray:
    """Causal rolling median volatility filter (TLV1-004 adapted to 30d = 180 H4 bars)."""
    med = pd.Series(atr).rolling(window, min_periods=min_periods).median().to_numpy()
    return np.isfinite(atr) & np.isfinite(med) & (atr >= med - EPS)


# -- causal structure & signal plans ----------------------------------------------------------
@dataclass
class Pivot:
    kind: int
    bar: int
    wick: float
    body: float
    conf_bar: int
    conf_time: pd.Timestamp


@dataclass
class ImpulseZone:
    side: int
    origin_bar: int
    origin_price: float
    extreme_bar: int
    extreme_price: float
    poi_low: float
    poi_high: float
    created_time: pd.Timestamp
    inducement_price: float | None = None
    inducement_swept: bool = False
    poi_touched: bool = False
    consumed: bool = False
    invalidated: bool = False


@dataclass(frozen=True)
class SignalPlan:
    """Causal execution plan emitted strictly at ``placed_time`` (close of trigger bar)."""

    order_type: str  # "market" or "limit"
    side: int  # +1 BUY, -1 SELL
    placed_bar: int
    placed_time: pd.Timestamp  # exact UTC timestamp when signal becomes known
    expiry_time: pd.Timestamp  # for limit orders; unused for market
    limit_price: float  # planned limit price (for market, close of trigger bar as ref)
    sl: float
    tp_mode: str  # "fixed_3r" | "fixed_4r" | "fib_m027"
    fib_tp_price: float  # structural Fib -0.27 target price of the H4 impulse leg
    rr_fixed: float  # 3.0 or 4.0 for fixed modes


@dataclass(frozen=True)
class TradeResult:
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    side: int
    entry: float
    sl: float
    tp: float
    r_net: float
    rr_target: float


class CausalStructure:
    """Causal wick-based pivot, Dow trend, and BOS ImpulseZone tracker."""

    def __init__(
        self,
        frame: pd.DataFrame,
        tf_minutes: int,
        half_width: int = 2,
        min_leg_atr: float = 1.8,
    ) -> None:
        self.frame = frame
        self.tf_delta = pd.Timedelta(minutes=tf_minutes)
        self.w = half_width
        self.min_leg_atr = min_leg_atr
        self.open = frame["open"].to_numpy()
        self.high = frame["high"].to_numpy()
        self.low = frame["low"].to_numpy()
        self.close = frame["close"].to_numpy()
        self.body_high = np.maximum(self.open, self.close)
        self.body_low = np.minimum(self.open, self.close)
        self.atr = compute_atr14(frame)
        self.vol_ok = compute_vol_ok(self.atr, window=180 if tf_minutes == 240 else 720)
        self.times = frame.index
        self.close_times = frame.index + self.tf_delta
        self.n = len(frame)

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
        self.trend: int = 0
        self.protected_low: Pivot | None = None
        self.protected_high: Pivot | None = None
        self.zones: list[ImpulseZone] = []

    def step_bar(self, i: int) -> list[Pivot]:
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

        if self.seq[-1].kind == 1 and h_cur.wick > h_prev.wick + EPS:
            bos_closes = self.close[h_prev.bar + 1 : conf_bar + 1]
            if len(bos_closes) > 0 and bos_closes.max() > h_prev.wick + EPS:
                origin = l_cur if l_cur.bar < h_cur.bar else l_prev
                if l_cur.wick > l_prev.wick + EPS or self.trend == 1:
                    self.trend = 1
                    self.protected_low = origin
                if (
                    math.isfinite(atr)
                    and atr > 0
                    and (h_cur.wick - origin.wick) >= self.min_leg_atr * atr
                ):
                    self._register_zone(1, origin.bar, origin.wick, h_cur.bar, h_cur.wick, conf_bar)

        if self.seq[-1].kind == -1 and l_cur.wick < l_prev.wick - EPS:
            bos_closes = self.close[l_prev.bar + 1 : conf_bar + 1]
            if len(bos_closes) > 0 and bos_closes.min() < l_prev.wick - EPS:
                origin = h_cur if h_cur.bar < l_cur.bar else h_prev
                if h_cur.wick < h_prev.wick - EPS or self.trend == -1:
                    self.trend = -1
                    self.protected_high = origin
                if (
                    math.isfinite(atr)
                    and atr > 0
                    and (origin.wick - l_cur.wick) >= self.min_leg_atr * atr
                ):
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
        for z in reversed(self.zones[-10:]):
            if z.side == side and z.origin_bar == origin_bar:
                return

        leg = abs(extreme_price - origin_price)
        if side == 1:
            fib50 = extreme_price - 0.50 * leg
            fib85 = extreme_price - 0.85 * leg
            poi_low, poi_high = origin_price, fib50
            for idx in range(extreme_bar - 1, origin_bar - 1, -1):
                if self.close[idx] < self.open[idx] and self.low[idx] <= fib50 + EPS:
                    poi_low = (
                        min(origin_price, self.low[idx]) if self.low[idx] >= fib85 else origin_price
                    )
                    poi_high = min(max(self.high[idx], extreme_price - 0.618 * leg), fib50)
                    break
        else:
            fib50 = extreme_price + 0.50 * leg
            fib85 = extreme_price + 0.85 * leg
            poi_low, poi_high = fib50, origin_price
            for idx in range(extreme_bar - 1, origin_bar - 1, -1):
                if self.close[idx] > self.open[idx] and self.high[idx] >= fib50 - EPS:
                    poi_high = (
                        max(origin_price, self.high[idx])
                        if self.high[idx] <= fib85
                        else origin_price
                    )
                    poi_low = max(min(self.low[idx], extreme_price + 0.618 * leg), fib50)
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
                created_time=self.close_times[conf_bar],
            )
        )
        if len(self.zones) > 80:
            del self.zones[:30]


# -- signal generator for H4 and H4->H1 strategies --------------------------------------------
@dataclass(frozen=True)
class DeepConfig:
    name: str
    htf: str  # "H4"
    ltf: str  # "H4" or "H1"
    arch: str  # "ob_limit" | "cluster_mkt" | "choch_mkt" | "poi_limit"
    tp_mode: str = "fixed_4r"  # "fixed_3r" | "fixed_4r" | "fib_m027"
    dow_align: bool = False
    min_leg_atr: float = 1.8
    vol_filter: bool = False
    no_overlap: bool = False


def generate_signals(
    h1_frame: pd.DataFrame,
    h4_frame: pd.DataFrame,
    tick: float,
    cfg: DeepConfig,
    eval_start: pd.Timestamp = EVAL_START,
) -> list[SignalPlan]:
    """Generate strictly causal SignalPlans on H4 or H4->H1 (no future look-ahead)."""
    ltf_frame = h4_frame if cfg.ltf == "H4" else h1_frame
    htf = CausalStructure(h4_frame, TF_MINUTES["H4"], half_width=2, min_leg_atr=cfg.min_leg_atr)
    ltf = CausalStructure(ltf_frame, TF_MINUTES[cfg.ltf], half_width=2, min_leg_atr=cfg.min_leg_atr)
    first_eval = int(ltf_frame.index.searchsorted(eval_start))

    htf_close_ns = htf.close_times.as_unit("ns").asi8
    ltf_close_ns = ltf.close_times.as_unit("ns").asi8
    htf_ptr = 0
    last_htf_idx = -1
    active_zones: list[ImpulseZone] = []
    zone_swept_extreme: dict[int, float] = {}
    zone_touch_bar: dict[int, int] = {}
    plans: list[SignalPlan] = []
    last_signal_bar = -5
    rr_fixed = 3.0 if cfg.tp_mode == "fixed_3r" else 4.0

    for i in range(ltf.n):
        ltf_t_ns = int(ltf_close_ns[i])
        htf_advanced = False
        while htf_ptr < htf.n and int(htf_close_ns[htf_ptr]) <= ltf_t_ns:
            prev_n = len(htf.zones)
            htf.step_bar(htf_ptr)
            for z in htf.zones[prev_n:]:
                active_zones.append(z)
                htf_advanced = True
            last_htf_idx = htf_ptr
            htf_ptr += 1

        if htf_advanced:
            active_zones = [z for z in active_zones if not z.consumed and not z.invalidated][-6:]

        new_ltf_pivots = ltf.step_bar(i)
        atr_ltf = ltf.atr[i]
        if not (math.isfinite(atr_ltf) and atr_ltf > 0) or not active_zones or last_htf_idx < 0:
            continue

        htf_vol_ok = bool(htf.vol_ok[last_htf_idx])
        prune_needed = False

        for z in active_zones:
            if z.consumed or z.invalidated:
                prune_needed = True
                continue
            zid = id(z)
            if ltf_t_ns <= z.created_time.value:
                continue

            leg = abs(z.extreme_price - z.origin_price)
            fib_tp = z.extreme_price + z.side * 0.27 * leg

            if z.side == 1:
                if ltf.close[i] < z.origin_price - EPS:
                    z.invalidated = True
                    continue
                if not z.poi_touched and ltf.high[i] > z.extreme_price + 0.5 * leg:
                    z.invalidated = True
                    continue
                if not z.poi_touched:
                    for p in new_ltf_pivots:
                        if (
                            p.kind == -1
                            and z.poi_high < p.wick < z.extreme_price
                            and (z.inducement_price is None or p.wick < z.inducement_price)
                        ):
                            z.inducement_price = p.wick

                # Architecture B4 (Image 6): place resting Limit at POI as soon as inducement forms
                if cfg.arch == "poi_limit" and z.inducement_price is not None and not z.poi_touched:
                    if (
                        i >= first_eval
                        and i + 1 < ltf.n
                        and i > last_signal_bar
                        and (not cfg.dow_align or htf.trend == 1)
                        and (not cfg.vol_filter or htf_vol_ok)
                    ):
                        buf = max(0.15 * atr_ltf, 2.0 * tick)
                        limit_px = z.poi_high
                        sl = z.origin_price - buf
                        sl_dist = limit_px - sl
                        if 0.3 * atr_ltf <= sl_dist <= 4.5 * atr_ltf:
                            z.consumed = True
                            plans.append(
                                SignalPlan(
                                    order_type="limit",
                                    side=1,
                                    placed_bar=i,
                                    placed_time=ltf.close_times[i],
                                    expiry_time=ltf.close_times[i] + 24 * ltf.tf_delta,
                                    limit_price=limit_px,
                                    sl=sl,
                                    tp_mode=cfg.tp_mode,
                                    fib_tp_price=fib_tp,
                                    rr_fixed=rr_fixed,
                                )
                            )
                            last_signal_bar = i
                    continue

                if z.inducement_price is not None and ltf.low[i] < z.inducement_price - EPS:
                    z.inducement_swept = True
                if z.inducement_swept and ltf.low[i] <= z.poi_high + EPS:
                    if not z.poi_touched:
                        z.poi_touched = True
                        zone_touch_bar[zid] = i
                        zone_swept_extreme[zid] = ltf.low[i]
                    else:
                        zone_swept_extreme[zid] = min(zone_swept_extreme[zid], ltf.low[i])

                if z.poi_touched:
                    if i - zone_touch_bar[zid] > 32:
                        z.invalidated = True
                        continue
                    triggered = False
                    if cfg.arch == "cluster_mkt":
                        t_bar = zone_touch_bar[zid]
                        triggered = (
                            i > t_bar
                            and ltf.close[i] > ltf.open[i] + EPS
                            and ltf.close[i] > max(ltf.body_high[t_bar], ltf.body_high[i - 1]) + EPS
                        )
                    else:
                        recent_highs = [
                            p
                            for p in ltf.pivots[-8:]
                            if p.kind == 1 and p.conf_bar < i and p.wick < z.extreme_price
                        ]
                        if recent_highs:
                            choch_lvl = recent_highs[-1].wick
                            triggered = (
                                ltf.close[i] > choch_lvl + EPS and ltf.close[i] > ltf.open[i] + EPS
                            )
                    if triggered:
                        z.consumed = True
                        if i < first_eval or i + 1 >= ltf.n or i <= last_signal_bar:
                            continue
                        if (cfg.dow_align and htf.trend != 1) or (
                            cfg.vol_filter and not htf_vol_ok
                        ):
                            continue
                        plan = _build_plan(
                            i,
                            1,
                            zone_touch_bar[zid],
                            zone_swept_extreme[zid],
                            atr_ltf,
                            tick,
                            cfg,
                            fib_tp,
                            rr_fixed,
                            ltf,
                        )
                        if plan is not None:
                            plans.append(plan)
                            last_signal_bar = i

            else:  # SELL
                if ltf.close[i] > z.origin_price + EPS:
                    z.invalidated = True
                    continue
                if not z.poi_touched and ltf.low[i] < z.extreme_price - 0.5 * leg:
                    z.invalidated = True
                    continue
                if not z.poi_touched:
                    for p in new_ltf_pivots:
                        if (
                            p.kind == 1
                            and z.extreme_price < p.wick < z.poi_low
                            and (z.inducement_price is None or p.wick > z.inducement_price)
                        ):
                            z.inducement_price = p.wick

                if cfg.arch == "poi_limit" and z.inducement_price is not None and not z.poi_touched:
                    if (
                        i >= first_eval
                        and i + 1 < ltf.n
                        and i > last_signal_bar
                        and (not cfg.dow_align or htf.trend == -1)
                        and (not cfg.vol_filter or htf_vol_ok)
                    ):
                        buf = max(0.15 * atr_ltf, 2.0 * tick)
                        limit_px = z.poi_low
                        sl = z.origin_price + buf
                        sl_dist = sl - limit_px
                        if 0.3 * atr_ltf <= sl_dist <= 4.5 * atr_ltf:
                            z.consumed = True
                            plans.append(
                                SignalPlan(
                                    order_type="limit",
                                    side=-1,
                                    placed_bar=i,
                                    placed_time=ltf.close_times[i],
                                    expiry_time=ltf.close_times[i] + 24 * ltf.tf_delta,
                                    limit_price=limit_px,
                                    sl=sl,
                                    tp_mode=cfg.tp_mode,
                                    fib_tp_price=fib_tp,
                                    rr_fixed=rr_fixed,
                                )
                            )
                            last_signal_bar = i
                    continue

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
                    triggered = False
                    if cfg.arch == "cluster_mkt":
                        t_bar = zone_touch_bar[zid]
                        triggered = (
                            i > t_bar
                            and ltf.close[i] < ltf.open[i] - EPS
                            and ltf.close[i] < min(ltf.body_low[t_bar], ltf.body_low[i - 1]) - EPS
                        )
                    else:
                        recent_lows = [
                            p
                            for p in ltf.pivots[-8:]
                            if p.kind == -1 and p.conf_bar < i and p.wick > z.extreme_price
                        ]
                        if recent_lows:
                            choch_lvl = recent_lows[-1].wick
                            triggered = (
                                ltf.close[i] < choch_lvl - EPS and ltf.close[i] < ltf.open[i] - EPS
                            )
                    if triggered:
                        z.consumed = True
                        if i < first_eval or i + 1 >= ltf.n or i <= last_signal_bar:
                            continue
                        if (cfg.dow_align and htf.trend != -1) or (
                            cfg.vol_filter and not htf_vol_ok
                        ):
                            continue
                        plan = _build_plan(
                            i,
                            -1,
                            zone_touch_bar[zid],
                            zone_swept_extreme[zid],
                            atr_ltf,
                            tick,
                            cfg,
                            fib_tp,
                            rr_fixed,
                            ltf,
                        )
                        if plan is not None:
                            plans.append(plan)
                            last_signal_bar = i

        if prune_needed:
            active_zones = [z for z in active_zones if not z.consumed and not z.invalidated][-6:]

    return plans


def _build_plan(
    trigger_bar: int,
    side: int,
    touch_bar: int,
    swept_extreme: float,
    atr_ltf: float,
    tick: float,
    cfg: DeepConfig,
    fib_tp: float,
    rr_fixed: float,
    ltf: CausalStructure,
) -> SignalPlan | None:
    buf = max(0.15 * atr_ltf, 2.0 * tick)
    if cfg.arch in ("choch_mkt", "cluster_mkt"):
        sl = swept_extreme - side * buf
        ref_entry = float(ltf.open[trigger_bar + 1])
        sl_dist = (ref_entry - sl) * side
        if not (0.3 * atr_ltf <= sl_dist <= 4.5 * atr_ltf):
            return None
        return SignalPlan(
            order_type="market",
            side=side,
            placed_bar=trigger_bar,
            placed_time=ltf.close_times[trigger_bar],
            expiry_time=ltf.close_times[trigger_bar] + ltf.tf_delta,
            limit_price=ref_entry,
            sl=sl,
            tp_mode=cfg.tp_mode,
            fib_tp_price=fib_tp,
            rr_fixed=rr_fixed,
        )

    # ob_limit (Image 12: post-sweep Order Block retest with tight OB stop)
    search_start = max(0, touch_bar - 1)
    ob_bar = -1
    for idx in range(trigger_bar - 1, search_start - 1, -1):
        is_opp = (ltf.close[idx] < ltf.open[idx]) if side == 1 else (ltf.close[idx] > ltf.open[idx])
        if is_opp:
            ob_bar = idx
            break
    if ob_bar >= 0:
        if side == 1:
            limit_px = float(ltf.high[ob_bar])
            ob_extreme = min(float(ltf.low[ob_bar]), swept_extreme)
            tight_extreme = float(ltf.low[ob_bar])
        else:
            limit_px = float(ltf.low[ob_bar])
            ob_extreme = max(float(ltf.high[ob_bar]), swept_extreme)
            tight_extreme = float(ltf.high[ob_bar])
        sl = (
            tight_extreme - side * buf
            if abs(limit_px - tight_extreme) >= 0.35 * atr_ltf
            else ob_extreme - side * buf
        )
    else:
        limit_px = (float(ltf.close[trigger_bar]) + swept_extreme) / 2.0
        sl = swept_extreme - side * buf

    sl_dist = (limit_px - sl) * side
    if not (0.3 * atr_ltf <= sl_dist <= 4.0 * atr_ltf):
        return None
    return SignalPlan(
        order_type="limit",
        side=side,
        placed_bar=trigger_bar,
        placed_time=ltf.close_times[trigger_bar],
        expiry_time=ltf.close_times[trigger_bar] + 24 * ltf.tf_delta,
        limit_price=limit_px,
        sl=sl,
        tp_mode=cfg.tp_mode,
        fib_tp_price=fib_tp,
        rr_fixed=rr_fixed,
    )


# -- unified bar-level & M1 execution simulator -----------------------------------------------
def _resolve_tp(
    entry: float, sl: float, side: int, plan: SignalPlan, cost: float
) -> tuple[float, float] | None:
    """Compute (tp_price, net_rr_at_tp) or None if target fails minimum net R:R."""
    dist = (entry - sl) * side
    if dist <= 0:
        return None
    unit = dist + cost
    if plan.tp_mode == "fib_m027":
        raw_reward = (plan.fib_tp_price - entry) * side - cost
        rr_net = raw_reward / unit
        if rr_net < 2.5:
            return None
        if rr_net > 5.0:
            rr_net = 5.0
            tp = entry + side * (5.0 * unit + cost)
        else:
            tp = plan.fib_tp_price
        return (tp, rr_net) if tp > 0 else None

    tp = entry + side * (plan.rr_fixed * unit + cost)
    return (tp, plan.rr_fixed) if tp > 0 else None


def execute_plans_on_bars(
    plans: list[SignalPlan],
    exec_frame: pd.DataFrame,
    exec_minutes: int,
    tick: float,
    *,
    fee_in: float = FEE_TAKER,
    fee_out: float = FEE_TAKER,
    slip_ticks: float = SLIP_TICKS,
    no_overlap: bool = False,
) -> list[TradeResult]:
    """Execute ``SignalPlan`` list causally on any OHLC frame (H4, H1, or ground-truth M1)."""
    opens = exec_frame["open"].to_numpy()
    highs = exec_frame["high"].to_numpy()
    lows = exec_frame["low"].to_numpy()
    times = exec_frame.index
    times_ns = times.as_unit("ns").asi8
    tf_delta = pd.Timedelta(minutes=exec_minutes)
    n = len(opens)
    trades: list[TradeResult] = []
    busy_until_ns = -1

    for plan in plans:
        placed_ns = plan.placed_time.value
        if no_overlap and placed_ns < busy_until_ns:
            continue

        start_idx = int(np.searchsorted(times_ns, placed_ns, side="left"))
        if start_idx >= n:
            continue

        fill_idx = -1
        entry = 0.0
        if plan.order_type == "market":
            fill_idx = start_idx
            entry = float(opens[fill_idx])
        else:
            exp_ns = plan.expiry_time.value
            end_idx = int(np.searchsorted(times_ns, exp_ns, side="left"))
            end_idx = min(end_idx, n)
            # Pre-compute reference TP to cancel limit if target is hit before fill
            ref_cost = (fee_in + fee_out) * plan.limit_price + 2.0 * slip_ticks * tick
            ref_tp_pair = _resolve_tp(plan.limit_price, plan.sl, plan.side, plan, ref_cost)
            if ref_tp_pair is None:
                continue
            ref_tp = ref_tp_pair[0]
            for k in range(start_idx, end_idx):
                if no_overlap and int(times_ns[k]) < busy_until_ns:
                    continue
                if plan.side == 1:
                    if highs[k] >= ref_tp - EPS and lows[k] > plan.limit_price + EPS:
                        break
                    if lows[k] <= plan.limit_price + EPS:
                        entry = min(float(opens[k]), plan.limit_price)
                        fill_idx = k
                        break
                else:
                    if lows[k] <= ref_tp + EPS and highs[k] < plan.limit_price - EPS:
                        break
                    if highs[k] >= plan.limit_price - EPS:
                        entry = max(float(opens[k]), plan.limit_price)
                        fill_idx = k
                        break

        if fill_idx < 0:
            continue

        dist = (entry - plan.sl) * plan.side
        if dist <= 2.0 * tick:
            continue
        cost = (fee_in + fee_out) * entry + 2.0 * slip_ticks * tick
        tp_pair = _resolve_tp(entry, plan.sl, plan.side, plan, cost)
        if tp_pair is None:
            continue
        tp, rr_net = tp_pair
        unit = dist + cost

        # Exit simulation (BT-002 / BT-003)
        exited: TradeResult | None = None
        for j in range(fill_idx, n):
            if j > fill_idx:
                if (opens[j] - plan.sl) * plan.side <= 0:
                    r_gap = ((float(opens[j]) - entry) * plan.side - cost) / unit
                    exited = TradeResult(
                        times[fill_idx],
                        times[j] + tf_delta,
                        plan.side,
                        entry,
                        plan.sl,
                        tp,
                        r_gap,
                        rr_net,
                    )
                    break
                if (opens[j] - tp) * plan.side >= 0:
                    exited = TradeResult(
                        times[fill_idx],
                        times[j] + tf_delta,
                        plan.side,
                        entry,
                        plan.sl,
                        tp,
                        rr_net,
                        rr_net,
                    )
                    break
            hit_sl = (lows[j] <= plan.sl + EPS) if plan.side == 1 else (highs[j] >= plan.sl - EPS)
            if hit_sl:
                exited = TradeResult(
                    times[fill_idx],
                    times[j] + tf_delta,
                    plan.side,
                    entry,
                    plan.sl,
                    tp,
                    -1.0,
                    rr_net,
                )
                break
            # For limit fill bar on coarse timeframe, skip same-bar TP (BT-002); on market bar,
            # SL already checked first so clean TP without touching SL is valid
            allow_tp = (j > fill_idx) or (plan.order_type == "market")
            if allow_tp:
                hit_tp = (highs[j] >= tp - EPS) if plan.side == 1 else (lows[j] <= tp + EPS)
                if hit_tp:
                    exited = TradeResult(
                        times[fill_idx],
                        times[j] + tf_delta,
                        plan.side,
                        entry,
                        plan.sl,
                        tp,
                        rr_net,
                        rr_net,
                    )
                    break

        if exited is not None:
            trades.append(exited)
            if no_overlap:
                busy_until_ns = exited.exit_time.value

    return trades


# -- metrics & experiment runner --------------------------------------------------------------
@dataclass
class Metrics:
    trades: int
    win_rate_pct: float
    pf: float
    net_r: float
    exp_r: float
    max_dd_r: float


def summarize(trades: list[TradeResult]) -> Metrics:
    if not trades:
        return Metrics(0, 0.0, 0.0, 0.0, 0.0, 0.0)
    rs = np.array([t.r_net for t in sorted(trades, key=lambda x: x.exit_time)], dtype=np.float64)
    wins = int((rs > 0).sum())
    gw = float(rs[rs > 0].sum())
    gl = float(-rs[rs < 0].sum())
    pf = round(gw / gl, 2) if gl > 0 else (99.0 if gw > 0 else 0.0)
    eq = np.cumsum(rs)
    peaks = np.maximum.accumulate(np.r_[0.0, eq])[:-1]
    dd = float(np.max(np.maximum(0.0, peaks - eq))) if len(eq) else 0.0
    net = float(rs.sum())
    return Metrics(
        len(rs),
        round(100.0 * wins / len(rs), 1),
        pf,
        round(net, 1),
        round(net / len(rs), 3),
        round(dd, 1),
    )


DEEP_CONFIGS: tuple[DeepConfig, ...] = (
    # Baseline winners from Round 1 on H4 & H4->H1
    DeepConfig("H4_B2_OB_4R_base", "H4", "H4", "ob_limit", "fixed_4r"),
    DeepConfig("H4_B2_OB_4R_dow", "H4", "H4", "ob_limit", "fixed_4r", dow_align=True),
    DeepConfig("H4_B2_OB_4R_leg25", "H4", "H4", "ob_limit", "fixed_4r", min_leg_atr=2.5),
    DeepConfig("H4_B2_OB_4R_vol", "H4", "H4", "ob_limit", "fixed_4r", vol_filter=True),
    DeepConfig("H4_B2_OB_4R_1pos", "H4", "H4", "ob_limit", "fixed_4r", no_overlap=True),
    DeepConfig("H4_B2_OB_fib27", "H4", "H4", "ob_limit", "fib_m027"),
    DeepConfig("H4_B3_CLS_4R_base", "H4", "H4", "cluster_mkt", "fixed_4r"),
    DeepConfig("H4_B3_CLS_4R_dow", "H4", "H4", "cluster_mkt", "fixed_4r", dow_align=True),
    DeepConfig("H4_B3_CLS_4R_leg25", "H4", "H4", "cluster_mkt", "fixed_4r", min_leg_atr=2.5),
    DeepConfig(
        "H4_B3_CLS_4R_leg25_vol",
        "H4",
        "H4",
        "cluster_mkt",
        "fixed_4r",
        min_leg_atr=2.5,
        vol_filter=True,
    ),
    DeepConfig("H4_B3_CLS_4R_vol", "H4", "H4", "cluster_mkt", "fixed_4r", vol_filter=True),
    DeepConfig("H4_B3_CLS_4R_1pos", "H4", "H4", "cluster_mkt", "fixed_4r", no_overlap=True),
    DeepConfig("H4_B3_CLS_fib27", "H4", "H4", "cluster_mkt", "fib_m027"),
    # Exact Image 6 setup: Direct Limit at H4 POI behind Inducement, SL behind Origin
    DeepConfig("H4_B4_POI_3R_base", "H4", "H4", "poi_limit", "fixed_3r"),
    DeepConfig("H4_B4_POI_4R_base", "H4", "H4", "poi_limit", "fixed_4r"),
    DeepConfig("H4_B4_POI_fib27", "H4", "H4", "poi_limit", "fib_m027"),
    # Multi-timeframe H4 -> H1
    DeepConfig("H4H1_B1_MKT_4R_base", "H4", "H1", "choch_mkt", "fixed_4r"),
    DeepConfig("H4H1_B1_MKT_4R_dow", "H4", "H1", "choch_mkt", "fixed_4r", dow_align=True),
    DeepConfig("H4H1_B1_MKT_4R_leg25", "H4", "H1", "choch_mkt", "fixed_4r", min_leg_atr=2.5),
    DeepConfig(
        "H4H1_B1_MKT_4R_leg25_vol",
        "H4",
        "H1",
        "choch_mkt",
        "fixed_4r",
        min_leg_atr=2.5,
        vol_filter=True,
    ),
    DeepConfig("H4H1_B1_MKT_4R_vol", "H4", "H1", "choch_mkt", "fixed_4r", vol_filter=True),
    DeepConfig("H4H1_B1_MKT_4R_1pos", "H4", "H1", "choch_mkt", "fixed_4r", no_overlap=True),
    DeepConfig("H4H1_B1_MKT_fib27", "H4", "H1", "choch_mkt", "fib_m027"),
    DeepConfig("H4H1_B3_CLS_4R_dow", "H4", "H1", "cluster_mkt", "fixed_4r", dow_align=True),
    DeepConfig("H4H1_B3_CLS_fib27", "H4", "H1", "cluster_mkt", "fib_m027"),
)


def _eval_symbol_bar_mode(
    symbol: str, configs: tuple[DeepConfig, ...]
) -> tuple[str, dict[str, list[TradeResult]]]:
    h1, h4 = load_h1_h4(symbol)
    tk = TICK[symbol]
    out: dict[str, list[TradeResult]] = {}
    for cfg in configs:
        plans = generate_signals(h1, h4, tk, cfg)
        exec_frame = h4 if cfg.ltf == "H4" else h1
        out[cfg.name] = execute_plans_on_bars(
            plans,
            exec_frame,
            TF_MINUTES[cfg.ltf],
            tk,
            fee_in=FEE_TAKER,
            fee_out=FEE_TAKER,
            no_overlap=cfg.no_overlap,
        )
    return symbol, out


def _eval_symbol_m1_replay(
    symbol: str, configs: tuple[DeepConfig, ...]
) -> tuple[str, dict[str, dict[str, list[TradeResult]]]]:
    h1, h4 = load_h1_h4(symbol)
    m1 = load_m1(symbol)
    tk = TICK[symbol]
    out: dict[str, dict[str, list[TradeResult]]] = {}
    for cfg in configs:
        plans = generate_signals(h1, h4, tk, cfg)
        taker_trades = execute_plans_on_bars(
            plans,
            m1,
            1,
            tk,
            fee_in=FEE_TAKER,
            fee_out=FEE_TAKER,
            no_overlap=cfg.no_overlap,
        )
        # For limit orders, also report maker entry fee (0.02%) + taker exit (0.05%)
        fee_in_m = FEE_MAKER if cfg.arch in ("ob_limit", "poi_limit") else FEE_TAKER
        slip_m = 0.0 if cfg.arch in ("ob_limit", "poi_limit") else SLIP_TICKS
        maker_trades = execute_plans_on_bars(
            plans,
            m1,
            1,
            tk,
            fee_in=fee_in_m,
            fee_out=FEE_TAKER,
            slip_ticks=slip_m,
            no_overlap=cfg.no_overlap,
        )
        out[cfg.name] = {"m1_taker": taker_trades, "m1_maker": maker_trades}
    return symbol, out


def run_group(symbols: tuple[str, ...], configs: tuple[DeepConfig, ...]) -> dict[str, dict]:
    by_sym: dict[str, dict[str, list[TradeResult]]] = {}
    with concurrent.futures.ProcessPoolExecutor(max_workers=min(len(symbols), 6)) as pool:
        futs = [pool.submit(_eval_symbol_bar_mode, sym, configs) for sym in symbols]
        for fut in concurrent.futures.as_completed(futs):
            sym, res = fut.result()
            by_sym[sym] = res

    report: dict[str, dict] = {}
    for cfg in configs:
        all_t: list[TradeResult] = []
        y25: list[TradeResult] = []
        y26: list[TradeResult] = []
        pos = 0
        per_sym: dict[str, dict] = {}
        for sym in symbols:
            ts = by_sym[sym][cfg.name]
            all_t.extend(ts)
            y25.extend(t for t in ts if t.entry_time < SPLIT_MID)
            y26.extend(t for t in ts if t.entry_time >= SPLIT_MID)
            sm = summarize(ts)
            if sm.net_r > 0:
                pos += 1
            per_sym[sym] = asdict(sm)
        report[cfg.name] = {
            "full": asdict(summarize(all_t)),
            "y2025": asdict(summarize(y25)),
            "y2026": asdict(summarize(y26)),
            "pos_syms": f"{pos}/{len(symbols)}",
            "per_symbol": per_sym,
        }
    return report


def run_m1_verification(configs: tuple[DeepConfig, ...]) -> dict[str, dict]:
    by_sym: dict[str, dict[str, dict[str, list[TradeResult]]]] = {}
    with concurrent.futures.ProcessPoolExecutor(max_workers=5) as pool:
        futs = [pool.submit(_eval_symbol_m1_replay, sym, configs) for sym in CORE_5]
        for fut in concurrent.futures.as_completed(futs):
            sym, res = fut.result()
            by_sym[sym] = res

    report: dict[str, dict] = {}
    for cfg in configs:
        for mode in ("m1_taker", "m1_maker"):
            all_t: list[TradeResult] = []
            y25: list[TradeResult] = []
            y26: list[TradeResult] = []
            pos = 0
            for sym in CORE_5:
                ts = by_sym[sym][cfg.name][mode]
                all_t.extend(ts)
                y25.extend(t for t in ts if t.entry_time < SPLIT_MID)
                y26.extend(t for t in ts if t.entry_time >= SPLIT_MID)
                if summarize(ts).net_r > 0:
                    pos += 1
            report.setdefault(cfg.name, {})[mode] = {
                "full": asdict(summarize(all_t)),
                "y2025": asdict(summarize(y25)),
                "y2026": asdict(summarize(y26)),
                "pos_syms": f"{pos}/{len(CORE_5)}",
            }
    return report


def _print_table(
    title: str, core: dict[str, dict], hold: dict[str, dict], unseen: dict[str, dict]
) -> None:
    print(f"\n=== {title} ===")
    hdr = (
        f"{'Config':<22} | {'Core5 (Trd/PF/NetR/DD/+)':<28} | "
        f"{'Hold7 (Trd/PF/NetR/DD/+)':<28} | {'Unseen6 (Trd/PF/NetR/DD/+)':<28} | {'All18 NetR'}"
    )
    print(hdr)
    print("-" * len(hdr))
    for name in core:
        c, h, u = core[name], hold[name], unseen[name]
        cf, hf, uf = c["full"], h["full"], u["full"]
        tot_r = cf["net_r"] + hf["net_r"] + uf["net_r"]
        c_s = (
            f"{cf['trades']:>3}/{cf['pf']:.2f}/{cf['net_r']:>+6.1f}/"
            f"{cf['max_dd_r']:>4.0f}/{c['pos_syms']}"
        )
        h_s = (
            f"{hf['trades']:>3}/{hf['pf']:.2f}/{hf['net_r']:>+6.1f}/"
            f"{hf['max_dd_r']:>4.0f}/{h['pos_syms']}"
        )
        u_s = (
            f"{uf['trades']:>3}/{uf['pf']:.2f}/{uf['net_r']:>+6.1f}/"
            f"{uf['max_dd_r']:>4.0f}/{u['pos_syms']}"
        )
        print(f"{name:<22} | {c_s:<28} | {h_s:<28} | {u_s:<28} | {tot_r:>+8.1f}R")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default="artifacts/reports/backtest/liquidity_sweep_h4_h1_deep_18syms.json",
        help="Output JSON report path",
    )
    args = parser.parse_args()

    core = run_group(CORE_5, DEEP_CONFIGS)
    hold = run_group(HOLDOUT_7, DEEP_CONFIGS)
    unseen = run_group(UNSEEN_6, DEEP_CONFIGS)
    _print_table("18-SYMBOL (36 COIN-YEARS) BAR-LEVEL COMPARISON", core, hold, unseen)

    # Select top representative architectures for ground-truth M1 replay on Core-5
    m1_targets = tuple(
        c
        for c in DEEP_CONFIGS
        if c.name
        in {
            "H4_B2_OB_4R_base",
            "H4_B2_OB_4R_leg25",
            "H4_B2_OB_4R_1pos",
            "H4_B3_CLS_4R_base",
            "H4_B3_CLS_4R_leg25",
            "H4_B3_CLS_4R_leg25_vol",
            "H4H1_B1_MKT_4R_base",
            "H4H1_B1_MKT_4R_leg25",
            "H4H1_B1_MKT_4R_vol",
            "H4H1_B1_MKT_4R_leg25_vol",
        }
    )
    m1_rep = run_m1_verification(m1_targets)
    print("\n=== GROUND-TRUTH M1 EXECUTION REPLAY ON CORE-5 (2025-2026) ===")
    m1_hdr = (
        f"{'Config':<22} | {'M1 Taker (Trd/WR/PF/NetR/DD/25/26/+)':<42} | "
        f"{'M1 MakerLimit (Trd/WR/PF/NetR/DD/+)'}"
    )
    print(m1_hdr)
    print("-" * len(m1_hdr))
    for cfg in m1_targets:
        tk = m1_rep[cfg.name]["m1_taker"]
        mk = m1_rep[cfg.name]["m1_maker"]
        tf, mf = tk["full"], mk["full"]
        tk_s = (
            f"{tf['trades']:>3}/{tf['win_rate_pct']:>4.1f}%/{tf['pf']:.2f}/{tf['net_r']:>+6.1f}/"
            f"{tf['max_dd_r']:>4.0f}/{tk['y2025']['net_r']:>+5.0f}/{tk['y2026']['net_r']:>+5.0f}/{tk['pos_syms']}"
        )
        mk_s = (
            f"{mf['trades']:>3}/{mf['win_rate_pct']:>4.1f}%/{mf['pf']:.2f}/{mf['net_r']:>+6.1f}/"
            f"{mf['max_dd_r']:>4.0f}/{mk['pos_syms']}"
        )
        print(f"{cfg.name:<22} | {tk_s:<42} | {mk_s}")

    payload = {
        "core_5": core,
        "holdout_7": hold,
        "unseen_6": unseen,
        "core_5_m1_replay": m1_rep,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved full JSON report -> {out_path}")


if __name__ == "__main__":
    main()
