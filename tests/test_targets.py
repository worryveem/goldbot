"""Tests for clock-aligned target construction (SYNTHETIC TEST DATA only)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from gold_forecast.data.quality import GapRules
from gold_forecast.data.targets import (
    PREDICTION_ORIGIN,
    make_targets,
    target_available_column_name,
    target_column_name,
    target_metadata_columns,
    target_return_column_name,
    target_time_column_name,
    target_value_columns,
    unavailability_reasons,
)


def _candles(times: list[str], closes: list[float]) -> pd.DataFrame:
    """Small hand-written H1 frame indexed by UTC open time."""
    index = pd.DatetimeIndex(pd.to_datetime(times, utc=True), name="time")
    return pd.DataFrame({"close": closes}, index=index)


def at(ts: str) -> pd.Timestamp:
    return pd.Timestamp(ts, tz="UTC")


# --- Naming ------------------------------------------------------------------


def test_target_column_name_convention() -> None:
    assert target_column_name(1) == "target_close_1h"
    assert target_column_name(4) == "target_close_4h"
    assert target_column_name(4, "open") == "target_open_4h"
    assert target_return_column_name(4) == "target_return_4h"
    assert target_time_column_name(1) == "target_time_1h"
    assert target_available_column_name(1) == "target_available_1h"


@pytest.mark.parametrize("bad", [0, -1])
def test_target_column_name_rejects_non_positive_horizon(bad: int) -> None:
    with pytest.raises(ValueError):
        target_column_name(bad)


def test_column_groups() -> None:
    assert target_value_columns([1, 4]) == [
        "target_close_1h",
        "target_return_1h",
        "target_close_4h",
        "target_return_4h",
    ]
    assert target_metadata_columns([1])[0] == PREDICTION_ORIGIN


# --- Clock alignment ------------------------------------------------------------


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
    assert not out["target_available_4h"].iloc[-4:].any()


def test_prediction_origin_and_target_times() -> None:
    # Candle 09:00-10:00: origin 10:00; 1h target = close of 10:00-11:00 (time 11:00);
    # 4h target = close of 13:00-14:00 (time 14:00).
    df = _candles([f"2024-01-02 {h:02d}:00" for h in range(9, 15)], [1, 2, 3, 4, 5, 6])
    out = make_targets(df, horizons_hours=[1, 4])
    row = out.loc[at("2024-01-02 09:00")]
    assert row[PREDICTION_ORIGIN] == at("2024-01-02 10:00")
    assert row["target_time_1h"] == at("2024-01-02 11:00")
    assert row["target_time_4h"] == at("2024-01-02 14:00")
    assert row["target_close_1h"] == 2 and row["target_close_4h"] == 5


def test_target_return_calculation() -> None:
    df = _candles([f"2024-01-02 {h:02d}:00" for h in range(5)], [100.0, 110.0, 99.0, 88.0, 125.0])
    out = make_targets(df, horizons_hours=[1, 4])
    assert out["target_return_1h"].iloc[0] == pytest.approx(0.10)
    assert out["target_return_1h"].iloc[1] == pytest.approx(99.0 / 110.0 - 1)
    assert out["target_return_4h"].iloc[0] == pytest.approx(0.25)
    assert np.isnan(out["target_return_4h"].iloc[1])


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


def test_4h_target_needs_every_intermediate_candle() -> None:
    times = ["2024-01-02 00:00", "2024-01-02 01:00", "2024-01-02 03:00", "2024-01-02 04:00"]
    df = _candles(times, [100.0, 101.0, 103.0, 104.0])  # 02:00 missing
    strict = make_targets(df, horizons_hours=[4])
    assert not strict.loc[at("2024-01-02 00:00"), "target_available_4h"]
    assert np.isnan(strict.loc[at("2024-01-02 00:00"), "target_close_4h"])
    loose = make_targets(df, horizons_hours=[4], require_contiguous=False)
    assert loose.loc[at("2024-01-02 00:00"), "target_close_4h"] == 104.0  # t+4h exists


def test_not_equal_to_blind_shift_across_weekend() -> None:
    fri = [f"2024-01-05 {h:02d}:00" for h in range(18, 22)]
    sun = [f"2024-01-07 {h:02d}:00" for h in range(22, 24)] + ["2024-01-08 00:00"]
    df = _candles(fri + sun, [float(i) for i in range(7)])
    out = make_targets(df, horizons_hours=[4])
    blind = df["close"].shift(-4)
    assert blind.loc[at("2024-01-05 18:00")] == 4.0  # shift(-4) would give Sunday's price
    assert not out.loc[at("2024-01-05 18:00"), "target_available_4h"]
    assert out["target_available_4h"].sum() == 0  # no 4 contiguous hours anywhere


def test_as_of_cutoff_blocks_unclosed_targets() -> None:
    df = _candles([f"2024-01-02 {h:02d}:00" for h in range(4)], [1.0, 2.0, 3.0, 4.0])
    out = make_targets(df, horizons_hours=[1], as_of=at("2024-01-02 03:00"))
    # Target candle 02:00-03:00 closed exactly at as_of -> ok; 03:00-04:00 not closed yet.
    assert out.loc[at("2024-01-02 01:00"), "target_available_1h"]
    assert not out.loc[at("2024-01-02 02:00"), "target_available_1h"]


def test_make_targets_does_not_modify_input() -> None:
    df = _candles(["2024-01-02 00:00", "2024-01-02 01:00"], [100.0, 101.0])
    original = df.copy()
    make_targets(df, horizons_hours=[1])
    pd.testing.assert_frame_equal(df, original)


def test_make_targets_rejects_unsorted_or_naive_index() -> None:
    df = _candles(["2024-01-02 01:00", "2024-01-02 00:00"], [1.0, 2.0])
    with pytest.raises(ValueError):
        make_targets(df)
    naive = pd.DataFrame({"close": [1.0]}, index=pd.DatetimeIndex(["2024-01-02"]))
    with pytest.raises(ValueError):
        make_targets(naive)


# --- Unavailability reasons --------------------------------------------------------


def test_unavailability_reasons_classify_gaps() -> None:
    # Fri 12 Jan 2024 (NY = UTC-5): weekend from Fri 22:00 UTC; Tue daily break 22:00 UTC.
    times = (
        ["2024-01-09 20:00", "2024-01-09 21:00", "2024-01-09 23:00"]  # Tue, break at 22:00
        + ["2024-01-10 02:00", "2024-01-10 03:00", "2024-01-10 05:00"]  # 04:00 missing
        + ["2024-01-12 20:00", "2024-01-12 21:00", "2024-01-14 23:00"]  # weekend
    )
    df = _candles(times, [float(i) for i in range(len(times))])
    reasons = unavailability_reasons(df, 1, rules=GapRules())
    assert reasons.loc[at("2024-01-09 20:00")] == "available"
    assert reasons.loc[at("2024-01-09 21:00")] == "daily_break"
    assert reasons.loc[at("2024-01-10 03:00")] == "unclassified_gap"
    assert reasons.loc[at("2024-01-12 21:00")] == "weekend"
    assert reasons.loc[at("2024-01-14 23:00")] == "end_of_data"
