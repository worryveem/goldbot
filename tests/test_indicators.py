"""Indicator tests against independent loop implementations (SYNTHETIC TEST DATA only)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fakes import make_candles, make_random_walk_candles
from gold_forecast.features.indicators import (
    atr,
    ema,
    macd,
    roc,
    rsi,
    sma,
    true_range,
    wilder_smooth,
)

CLOSE = pd.Series(
    [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03,
     45.61, 46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64, 46.21, 46.25, 45.71, 46.45,
     45.78, 45.35, 44.03, 44.18, 44.22, 44.57, 43.42, 42.66, 43.13],
)  # fmt: skip  # small hand-checkable close series (test data, not market data)


def loop_seeded(values: list[float], period: int, alpha: float) -> list[float]:
    """Reference: SMA seed at index period-1, then y = alpha*x + (1-alpha)*y_prev."""
    out = [np.nan] * len(values)
    out[period - 1] = float(np.mean(values[:period]))
    for i in range(period, len(values)):
        out[i] = alpha * values[i] + (1 - alpha) * out[i - 1]
    return out


def loop_rsi(closes: list[float], period: int) -> list[float]:
    """Reference Wilder RSI written as an explicit loop."""
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    out = [np.nan] * len(closes)
    avg_g, avg_l = np.mean(gains[:period]), np.mean(losses[:period])
    out[period] = 100 - 100 / (1 + avg_g / avg_l)
    for i in range(period + 1, len(closes)):
        avg_g = (avg_g * (period - 1) + gains[i - 1]) / period
        avg_l = (avg_l * (period - 1) + losses[i - 1]) / period
        out[i] = 100 - 100 / (1 + avg_g / avg_l)
    return out


def test_sma_is_right_aligned() -> None:
    s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    out = sma(s, 3)
    assert out.iloc[:2].isna().all()
    assert out.tolist()[2:] == [2.0, 3.0, 4.0]


def test_ema_matches_loop_with_sma_seed() -> None:
    values = CLOSE.tolist()
    expected = loop_seeded(values, 10, 2 / 11)
    np.testing.assert_allclose(ema(CLOSE, 10).to_numpy(), expected, rtol=1e-12, equal_nan=True)
    assert ema(CLOSE, 10).iloc[:9].isna().all()


def test_wilder_smoothing_matches_loop() -> None:
    expected = loop_seeded(CLOSE.tolist(), 14, 1 / 14)
    np.testing.assert_allclose(wilder_smooth(CLOSE, 14), expected, rtol=1e-12, equal_nan=True)


def test_rsi_matches_reference_loop_and_known_value() -> None:
    out = rsi(CLOSE, 14)
    np.testing.assert_allclose(out, loop_rsi(CLOSE.tolist(), 14), rtol=1e-12, equal_nan=True)
    assert out.iloc[:14].isna().all()
    # Hand calculation for the first value: the 14 changes sum to gains 3.34, losses 1.40.
    assert out.iloc[14] == pytest.approx(100 - 100 / (1 + 3.34 / 1.40), rel=1e-12)
    assert ((out.dropna() >= 0) & (out.dropna() <= 100)).all()


def test_rsi_edge_cases() -> None:
    rising = pd.Series(np.arange(1.0, 31.0))
    flat = pd.Series(np.full(30, 5.0))
    assert (rsi(rising, 14).dropna() == 100.0).all()  # no losses
    assert (rsi(flat, 14).dropna() == 50.0).all()  # no movement
    assert rsi(pd.Series([1.0, 2.0, 3.0]), 14).isna().all()  # not enough data


def test_macd_line_signal_hist() -> None:
    line, signal, hist = macd(CLOSE, 3, 6, 4)
    np.testing.assert_allclose(line, ema(CLOSE, 3) - ema(CLOSE, 6), equal_nan=True)
    valid_line = line.dropna().tolist()
    expected_signal = loop_seeded(valid_line, 4, 2 / 5)
    np.testing.assert_allclose(signal.dropna().to_numpy(), [v for v in expected_signal if v == v])
    assert signal.first_valid_index() == 5 + 3  # slow-1 + signal-1
    np.testing.assert_allclose(hist, line - signal, equal_nan=True)


def test_macd_rejects_fast_not_below_slow() -> None:
    with pytest.raises(ValueError):
        macd(CLOSE, 26, 12, 9)


def test_roc_over_bars() -> None:
    s = pd.Series([100.0, 110.0, 121.0, 133.1])
    out = roc(s, 2)
    assert np.isnan(out.iloc[1])
    assert out.iloc[2] == pytest.approx(0.21)


def test_true_range_uses_previous_close_only_for_consecutive_bars() -> None:
    times = pd.DatetimeIndex(["2024-01-09 10:00", "2024-01-09 11:00", "2024-01-09 15:00"], tz="UTC")
    df = make_candles(times)
    df.loc[times[0], ["high", "low", "close"]] = [2010.0, 2000.0, 2005.0]
    df.loc[times[1], ["high", "low", "close"]] = [2030.0, 2020.0, 2025.0]  # gap up vs prev close
    df.loc[times[2], ["high", "low", "close"]] = [2100.0, 2095.0, 2098.0]  # after a 4h gap
    tr = true_range(df)
    assert tr.iloc[0] == 10.0  # no previous candle -> high - low
    assert tr.iloc[1] == 25.0  # |high - prev close| = 2030 - 2005
    assert tr.iloc[2] == 5.0  # previous candle 4h earlier -> high - low only


def test_atr_matches_loop_of_gap_aware_tr() -> None:
    df = make_random_walk_candles(days=5)
    tr = true_range(df).tolist()
    expected = loop_seeded(tr, 14, 1 / 14)
    np.testing.assert_allclose(atr(df, 14), expected, rtol=1e-12, equal_nan=True)


def test_recursion_rejects_interior_nan_and_bad_period() -> None:
    with pytest.raises(ValueError):
        ema(pd.Series([1.0, np.nan, 3.0, 4.0]), 2)
    with pytest.raises(ValueError):
        sma(CLOSE, 0)
    assert ema(pd.Series([np.nan, np.nan, 1.0, 2.0, 3.0]), 2).first_valid_index() == 3
