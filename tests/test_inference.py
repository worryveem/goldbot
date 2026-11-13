"""Inference from the latest candle on SYNTHETIC TEST DATA (no MT5, no future targets)."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from fakes import make_model_settings
from gold_forecast.data.dataset import read_frame
from gold_forecast.data.quality import GapRules
from gold_forecast.models.inference import predict_latest, target_window_status
from gold_forecast.models.inputs import InputValidationError
from gold_forecast.models.registry import ArtifactPaths, load_forecaster, read_registry

NOW = datetime(2030, 1, 1, tzinfo=UTC)


def _inference_frame(settings) -> pd.DataFrame:
    return read_frame(settings.dataset_paths()["inference_ready"])


def test_forecast_for_latest_candle_without_target(trained_project) -> None:
    _, settings, _ = trained_project
    frame = _inference_frame(settings)
    supervised = read_frame(settings.dataset_paths()["supervised"])
    last = frame.index[-1]
    assert not supervised.loc[last, "target_available_1h"]  # no future close exists
    assert not any(c.startswith("target_") for c in frame.columns)
    out = predict_latest(settings, now=NOW)
    assert out["data"]["latest_candle_open"] == f"{last:%Y-%m-%dT%H:%M:%SZ}"
    assert out["data"]["stale"] is True
    names = {f["model_name"] for f in out["forecasts"]}
    assert {"xgb_direct_1h", "xgb_return_1h", "xgb_direct_4h", "xgb_return_4h"} <= names
    origin = pd.Timestamp(out["data"]["prediction_origin"])
    for f in out["forecasts"]:
        assert pd.Timestamp(f["target_time"]) == origin + pd.Timedelta(hours=f["horizon_hours"])
        if f["status"] != "market_closed_in_horizon":
            assert np.isfinite(f["predicted_close"])
            cur = out["data"]["current_close"]
            assert f["predicted_close"] == pytest.approx(cur * (1 + f["predicted_return"]))
    assert sum(f["is_selected"] for f in out["forecasts"]) == 2  # one per horizon
    assert {f["objective"] for f in out["forecasts"]} >= {"direct_close", "future_return"}


def test_prediction_does_not_use_future_rows(trained_project) -> None:
    _, settings, _ = trained_project
    frame = _inference_frame(settings)
    cut = frame.iloc[: len(frame) - 30]
    tampered = frame.copy()
    later = tampered.index > cut.index[-1]
    tampered.loc[later, "rsi_14"] = 99.0  # changing future rows ...
    a = predict_latest(settings, now=NOW, inference_frame=cut)
    paths = ArtifactPaths.from_settings(settings)
    model = load_forecaster(paths, read_registry(paths), "xgb_return_1h")
    row = tampered.loc[[cut.index[-1]], model.feature_columns]  # ... cannot change this row
    expected = model.predict_close(row, cut["close"].iloc[[-1]].to_numpy())[0]
    got = next(f for f in a["forecasts"] if f["model_name"] == "xgb_return_1h")
    if got["status"] != "market_closed_in_horizon":
        assert got["predicted_close"] == pytest.approx(expected)


def test_market_closure_inside_horizon_is_not_forecast() -> None:
    rules = GapRules()
    friday = pd.Timestamp("2024-01-12 21:00", tz="UTC")  # 16:00 New York, weekend at 17:00
    assert target_window_status(friday, 1, rules)[0] == "ok"
    status, note = target_window_status(friday, 4, rules)
    assert status == "market_closed_in_horizon" and "weekend" in note
    tuesday = pd.Timestamp("2024-01-09 10:00", tz="UTC")
    assert target_window_status(tuesday, 4, rules)[0] == "ok"


def test_closed_horizon_returns_no_price(trained_project) -> None:
    _, settings, _ = trained_project
    frame = _inference_frame(settings)
    origins = pd.DatetimeIndex(frame["prediction_origin"])
    friday = np.flatnonzero((origins.day_of_week == 4) & (origins.hour == 21))
    assert len(friday)
    out = predict_latest(settings, now=NOW, inference_frame=frame.iloc[: friday[-1] + 1])
    four = [f for f in out["forecasts"] if f["horizon_hours"] == 4]
    assert all(f["status"] == "market_closed_in_horizon" for f in four)
    assert all(f["predicted_close"] is None for f in four)


def test_missing_feature_or_schema_mismatch_raises(trained_project) -> None:
    _, settings, _ = trained_project
    frame = _inference_frame(settings).drop(columns="rsi_14")
    with pytest.raises(InputValidationError):
        predict_latest(settings, now=NOW, inference_frame=frame)


def test_missing_model_file_raises(trained_project, tmp_path) -> None:
    root, _, _ = trained_project
    shutil.copytree(root, tmp_path / "p")
    settings = make_model_settings(tmp_path / "p")
    ArtifactPaths.from_settings(settings).model_file("xgb_return_4h").unlink()
    with pytest.raises(FileNotFoundError):
        predict_latest(settings, now=NOW)


def test_no_models_raises(synthetic_project, tmp_path) -> None:
    shutil.copytree(synthetic_project / "data", tmp_path / "data")
    with pytest.raises(FileNotFoundError):
        predict_latest(make_model_settings(tmp_path), now=NOW)
