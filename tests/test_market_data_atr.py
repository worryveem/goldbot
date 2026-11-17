"""ATR per SWING-016 (SMA of True Range, MT5 iATR compatible) - hand-checked references."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from gold_forecast.market_data.atr import (
    AtrCalculationError,
    calculate_atr,
    is_usable_atr,
    true_range,
)
from gold_forecast.market_data.models import CandleSeries, Timeframe
from gold_forecast.market_data.validation import validate_candles
from md_fixtures import CLOCK, RULES, candles_from_server, h4_server_times, ohlc_frame, utc

# Six H1 bars, TR and ATR(3) computed by hand:
#   i  O      H      L     C      TR = max(H-L, |H-prevC|, |L-prevC|)
#   0  100    102    99    101    undefined (no previous close)
#   1  101    103    100   102    max(3, 2, 1)       = 3
#   2  102    102.5  98    99     max(4.5, 0.5, 4)   = 4.5
#   3  99     101    97    100    max(4, 2, 2)       = 4
#   4  105    106    104   105.5  max(2, 6, 4)       = 6     (gap up: |H - prevC| wins)
#   5  105    105.5  103   104    max(2.5, 0, 2.5)   = 2.5
#   ATR3[3] = (3 + 4.5 + 4) / 3 = 11.5/3, ATR3[4] = 14.5/3, ATR3[5] = 12.5/3
HAND = ohlc_frame(
    [
        ("2026-01-12 01:00", 100.0, 102.0, 99.0, 101.0),
        ("2026-01-12 02:00", 101.0, 103.0, 100.0, 102.0),
        ("2026-01-12 03:00", 102.0, 102.5, 98.0, 99.0),
        ("2026-01-12 04:00", 99.0, 101.0, 97.0, 100.0),
        ("2026-01-12 05:00", 105.0, 106.0, 104.0, 105.5),
        ("2026-01-12 06:00", 105.0, 105.5, 103.0, 104.0),
    ]
)


def formula_frame(n: int = 60) -> pd.DataFrame:
    """Deterministic bars (no randomness); a 49 h weekend-like hole after bar 30."""
    i = np.arange(n)
    close = 2000 + 10 * np.sin(i / 3) + 0.5 * i
    open_ = np.concatenate([[2000.0], close[:-1]])
    high = np.maximum(open_, close) + 1 + (i % 5) * 0.3
    low = np.minimum(open_, close) - 0.8 - (i % 7) * 0.2
    times = pd.date_range("2026-01-12 01:00", periods=n, freq="1h", tz="UTC")
    times = times.where(i <= 30, times + pd.Timedelta(hours=49))
    frame = ohlc_frame(
        [
            (str(t.tz_localize(None)), o, h, lo, c)
            for t, o, h, lo, c in zip(times, open_, high, low, close, strict=True)
        ]
    )
    return frame


def mt5_atr_reference(frame: pd.DataFrame, period: int) -> np.ndarray:
    """Independent port of MetaTrader 5's ATR.mq5 (incremental SMA of TR), for comparison."""
    h, lo, c = (frame[k].to_numpy() for k in ("high", "low", "close"))
    n = len(frame)
    tr = np.zeros(n)
    atr = np.full(n, np.nan)
    for i in range(1, n):
        tr[i] = max(h[i], c[i - 1]) - min(lo[i], c[i - 1])
    if n > period:
        atr[period] = sum(tr[1 : period + 1]) / period
        for i in range(period + 1, n):
            atr[i] = atr[i - 1] + (tr[i] - tr[i - period]) / period
    return atr


def test_true_range_hand_values() -> None:
    tr = true_range(HAND)
    assert math.isnan(tr.iloc[0])
    assert tr.iloc[1:].tolist() == [3.0, 4.5, 4.0, 6.0, 2.5]


def test_atr_matches_hand_computed_reference_swing_016() -> None:
    result = calculate_atr(HAND, 3, symbol="XAUUSD", timeframe="H1")
    assert result.values.iloc[:3].isna().all()  # warm-up: no invented value
    assert result.values.iloc[3:].tolist() == pytest.approx([11.5 / 3, 14.5 / 3, 12.5 / 3])
    assert result.first_valid_time == HAND.index[3]
    assert result.method == "sma_true_range"
    assert result.parity_status == "UNVERIFIED"  # SWING-017 not run
    assert result.latest() == pytest.approx(12.5 / 3)


def test_atr14_matches_independent_mt5_algorithm() -> None:
    frame = formula_frame()
    ours = calculate_atr(frame, 14, symbol="XAUUSD", timeframe="H1").values.to_numpy()
    ref = mt5_atr_reference(frame, 14)
    assert np.array_equal(np.isnan(ours), np.isnan(ref))
    assert np.nanmax(np.abs(ours - ref)) < 1e-9
    assert int(np.isfinite(ours).sum()) == 60 - 14  # first value on the 15th bar


def test_true_range_uses_previous_real_bar_across_gap_swing_023() -> None:
    frame = formula_frame()
    tr = true_range(frame)
    k = 31  # first bar after the 49 h hole
    h, lo, prev_c = frame["high"].iloc[k], frame["low"].iloc[k], frame["close"].iloc[k - 1]
    assert tr.iloc[k] == max(h - lo, abs(h - prev_c), abs(lo - prev_c))


def test_atr_insufficient_data_has_no_value() -> None:
    frame = formula_frame(14)
    result = calculate_atr(frame, 14, symbol="XAUUSD", timeframe="H1")
    assert result.values.isna().all()
    assert not result.is_sufficient and result.latest() is None
    assert result.first_valid_time is None
    assert calculate_atr(formula_frame(15), 14, symbol="XAUUSD", timeframe="H1").n_valid == 1


def test_atr_no_look_ahead_and_start_independent() -> None:
    frame = formula_frame()
    full = calculate_atr(frame, 14, symbol="XAUUSD", timeframe="H1").values
    cut = calculate_atr(frame.iloc[:40], 14, symbol="XAUUSD", timeframe="H1").values
    assert np.array_equal(full.iloc[:40].to_numpy(), cut.to_numpy(), equal_nan=True)
    later = calculate_atr(frame.iloc[10:], 14, symbol="XAUUSD", timeframe="H1").values
    common = later.index[14:]
    assert np.array_equal(full[common].to_numpy(), later[common].to_numpy())


def test_atr_reproducible() -> None:
    frame = formula_frame()
    a = calculate_atr(frame, 14, symbol="XAUUSD", timeframe="H1").values
    b = calculate_atr(frame.copy(), 14, symbol="XAUUSD", timeframe="H1").values
    pd.testing.assert_series_equal(a, b)


def test_wilder_method_refused() -> None:
    with pytest.raises(ValueError, match="SWING-016"):
        calculate_atr(HAND, 14, method="wilder", symbol="XAUUSD", timeframe="H1")


@pytest.mark.parametrize("period", [0, -3, 2.5, True])
def test_invalid_period_refused(period) -> None:
    with pytest.raises(ValueError):
        calculate_atr(HAND, period, symbol="XAUUSD", timeframe="H1")


def test_invalid_candles_refused_swing_020() -> None:
    bad = HAND.copy()
    bad.iloc[2, bad.columns.get_loc("high")] = 90.0
    with pytest.raises(AtrCalculationError, match="OHLC"):
        calculate_atr(bad, 3, symbol="XAUUSD", timeframe="H1")
    with pytest.raises(AtrCalculationError, match="increasing"):
        calculate_atr(HAND.iloc[::-1], 3, symbol="XAUUSD", timeframe="H1")
    nan = HAND.copy()
    nan.iloc[1, nan.columns.get_loc("close")] = np.nan
    with pytest.raises(AtrCalculationError, match="finite"):
        calculate_atr(nan, 3, symbol="XAUUSD", timeframe="H1")


def test_atr_keeps_timeframe_and_refuses_mismatch() -> None:
    frame = candles_from_server(h4_server_times(days=5))
    quality = validate_candles(
        frame,
        symbol="XAUUSD",
        timeframe="H4",
        clock=CLOCK,
        rules=RULES,
        max_unexpected_gap_hours=3,
    )
    h4 = CandleSeries("XAUUSD", Timeframe.H4, frame, utc("2026-01-17 00:00"), quality)
    result = calculate_atr(h4, 14)
    assert result.timeframe is Timeframe.H4 and result.n_valid == len(frame) - 14
    with pytest.raises(ValueError, match="H4"):
        calculate_atr(h4, 14, timeframe="H1")


def test_zero_atr_is_not_usable() -> None:
    assert not is_usable_atr(0.0)
    assert not is_usable_atr(None)
    assert not is_usable_atr(float("nan"))
    assert is_usable_atr(1.5)
