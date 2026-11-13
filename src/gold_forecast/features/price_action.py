"""Price action features: the shape of the current, closed candle.

All values use only the candle itself (open, high, low, close of bar T), so they are
known at prediction_origin = T + 1h.

Financial meaning:
    candle_body        close - open: net move inside the hour (sign = direction).
    candle_body_abs    |close - open|: size of the net move.
    candle_range       high - low: full price excursion inside the hour (volatility).
    upper_wick         high - max(open, close): price tested higher but was rejected
                       (selling pressure near the high).
    lower_wick         min(open, close) - low: price tested lower but was bought back.
    body_to_range      body_abs / range: 1 = strong directional candle, ~0 = indecision.
    upper/lower_wick_ratio  wick / range: where the rejection happened.
    close_position     (close - low) / range: 1 = closed at the high, 0 = at the low.
    candle_direction   +1 close > open, -1 close < open, 0 unchanged.
    candle_body_pct    (close - open) / open: intrabar return, comparable across years.
    candle_range_pct   (high - low) / open: intrabar range relative to price.

Flat candles (high == low) make the ratios 0/0: they are left as NaN (documented as
``undefined_division``), never replaced by an arbitrary number.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from gold_forecast.features.base import BlockBuilder, FeatureBlock


def price_action_features(df: pd.DataFrame) -> FeatureBlock:
    """Candle-shape features of canonical candles (``open/high/low/close`` columns)."""
    o, h, lo, c = (df[col].astype("float64") for col in ("open", "high", "low", "close"))
    body = c - o
    body_abs = body.abs()
    rng = h - lo
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - lo
    safe_range = rng.where(rng > 0)  # NaN for flat candles -> ratios undefined

    b = BlockBuilder(df.index, "price_action")
    usd = "price_level"
    undefined = {"nullable": True, "nan_reason": "undefined_division"}
    b.add("candle_body", body, usd, "close - open (USD)")
    b.add("candle_body_abs", body_abs, usd, "|close - open| (USD)")
    b.add("candle_range", rng, usd, "high - low (USD)")
    b.add("upper_wick", upper, usd, "high - max(open, close) (USD)")
    b.add("lower_wick", lower, usd, "min(open, close) - low (USD)")
    b.add("body_to_range", body_abs / safe_range, "relative", "|body| / range", **undefined)
    b.add("upper_wick_ratio", upper / safe_range, "relative", "upper wick / range", **undefined)
    b.add("lower_wick_ratio", lower / safe_range, "relative", "lower wick / range", **undefined)
    b.add(
        "close_position",
        (c - lo) / safe_range,
        "relative",
        "(close - low) / range: 0 = closed at low, 1 = at high",
        **undefined,
    )
    b.add("candle_direction", np.sign(body), "relative", "+1 up, -1 down, 0 unchanged")
    b.add("candle_body_pct", body / o, "relative", "(close - open) / open")
    b.add("candle_range_pct", rng / o, "relative", "(high - low) / open")
    return b.build()
