"""Naive persistence baseline on SYNTHETIC TEST DATA."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from gold_forecast.evaluation.metrics import directional_metrics, mae
from gold_forecast.models.baseline import PersistenceBaseline


@pytest.fixture
def frame() -> pd.DataFrame:
    idx = pd.date_range("2024-01-08 00:00", periods=5, freq="1h", tz="UTC", name="time")
    return pd.DataFrame(
        {"close": [2000.0, 2001.5, 1999.0, 2003.0, 2002.0], "rsi_14": np.arange(5.0)}, index=idx
    )


def test_predicts_current_close_with_same_index(frame: pd.DataFrame) -> None:
    pred = PersistenceBaseline().fit(frame).predict(frame)
    assert pred.index.equals(frame.index)
    np.testing.assert_array_equal(pred.to_numpy(), frame["close"].to_numpy())
    assert (PersistenceBaseline().predict_return(frame) == 0.0).all()


def test_does_not_modify_input(frame: pd.DataFrame) -> None:
    before = frame.copy()
    pred = PersistenceBaseline().predict(frame)
    pred.iloc[0] = -1.0
    pd.testing.assert_frame_equal(frame, before)


def test_refuses_missing_or_nan_close(frame: pd.DataFrame) -> None:
    with pytest.raises(KeyError):
        PersistenceBaseline().predict(frame.drop(columns="close"))
    bad = frame.copy()
    bad.iloc[2, 0] = np.nan
    with pytest.raises(ValueError):
        PersistenceBaseline().predict(bad)


def test_unknown_strategy_rejected() -> None:
    assert isinstance(
        PersistenceBaseline.from_config({"strategy": "persistence"}), PersistenceBaseline
    )
    with pytest.raises(ValueError):
        PersistenceBaseline.from_config({"strategy": "drift"})


def test_baseline_mae_is_mean_absolute_move_and_direction_is_na(frame: pd.DataFrame) -> None:
    future = frame["close"].to_numpy() + np.array([1.0, -2.0, 0.0, 3.0, -1.0])
    pred = PersistenceBaseline().predict(frame).to_numpy()
    assert mae(future, pred) == pytest.approx(np.mean([1, 2, 0, 3, 1]))
    da = directional_metrics(frame["close"], future, pred)
    assert da["directional_accuracy"] is None  # never a call: N/A, not 0% or 50%
    assert da["n_evaluated"] == 0
    assert da["n_no_call"] == 4 and da["n_flat_actual"] == 1
    assert da["coverage"] == 0.0
