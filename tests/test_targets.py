"""Specification tests for target construction and chronological splitting.

Tests for functions that are not implemented yet are marked ``xfail(strict=True)``
with ``raises=NotImplementedError``: they document the expected behaviour and will
start FAILING (XPASS) once the function is implemented, forcing the marker to be
removed. They are not counted as passing tests.
"""

from __future__ import annotations

import pandas as pd
import pytest

from gold_forecast.data.targets import chronological_split, make_targets, target_column_name

not_implemented = pytest.mark.xfail(
    raises=NotImplementedError, strict=True, reason="Implemented in the dataset-building step"
)


def _candles(times: list[str], closes: list[float]) -> pd.DataFrame:
    """Small hand-written H1 frame indexed by UTC open time."""
    index = pd.DatetimeIndex(pd.to_datetime(times, utc=True), name="time")
    return pd.DataFrame({"close": closes}, index=index)


# --- Implemented -----------------------------------------------------------


def test_target_column_name_convention() -> None:
    assert target_column_name(1) == "target_close_1h"
    assert target_column_name(4) == "target_close_4h"
    assert target_column_name(4, "open") == "target_open_4h"


@pytest.mark.parametrize("bad", [0, -1])
def test_target_column_name_rejects_non_positive_horizon(bad: int) -> None:
    with pytest.raises(ValueError):
        target_column_name(bad)


# --- Specification (not implemented yet) -----------------------------------


@not_implemented
def test_make_targets_shifts_by_clock_time() -> None:
    df = _candles(
        [f"2024-01-02 {h:02d}:00" for h in range(6)],
        [100.0, 101.0, 102.0, 103.0, 104.0, 105.0],
    )
    out = make_targets(df, horizons_hours=[1, 4])
    assert out.loc["2024-01-02 00:00+00:00", "target_close_1h"] == 101.0
    assert out.loc["2024-01-02 00:00+00:00", "target_close_4h"] == 104.0
    # No future bar at t + 4h for the last rows -> NaN, never filled.
    assert out["target_close_4h"].iloc[-4:].isna().all()


@not_implemented
def test_make_targets_does_not_bridge_weekend_gap() -> None:
    # Friday 21:00 is the last bar; next bar is Sunday 22:00.
    df = _candles(
        ["2024-01-05 20:00", "2024-01-05 21:00", "2024-01-07 22:00", "2024-01-07 23:00"],
        [100.0, 101.0, 110.0, 111.0],
    )
    out = make_targets(df, horizons_hours=[1])
    assert out.loc["2024-01-05 20:00+00:00", "target_close_1h"] == 101.0
    # Friday 21:00 + 1h does not exist -> must be NaN, not Sunday's close.
    assert pd.isna(out.loc["2024-01-05 21:00+00:00", "target_close_1h"])


@not_implemented
def test_make_targets_does_not_modify_input() -> None:
    df = _candles(["2024-01-02 00:00", "2024-01-02 01:00"], [100.0, 101.0])
    original = df.copy()
    make_targets(df, horizons_hours=[1])
    pd.testing.assert_frame_equal(df, original)


@not_implemented
def test_chronological_split_is_ordered_with_purge_gap() -> None:
    times = pd.date_range("2024-01-01", periods=200, freq="1h", tz="UTC")
    df = pd.DataFrame({"close": range(200)}, index=times)
    train, valid, test = chronological_split(df, 0.7, 0.15, purge_gap_hours=4)
    assert train.index.max() < valid.index.min() < test.index.min()
    assert valid.index.min() - train.index.max() > pd.Timedelta(hours=4)
    assert test.index.min() - valid.index.max() > pd.Timedelta(hours=4)
