"""Dashboard forecasting service on the SYNTHETIC trained project (tiny CPU models).

These tests check plumbing (inputs, alignment, statuses, numeric gates), never accuracy.
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from fakes import make_dashboard_settings
from gold_forecast.dashboard import model_service as ms
from gold_forecast.dashboard import prediction_service as ps
from gold_forecast.data.dataset import read_frame
from gold_forecast.models.inputs import load_schema

ONE_HOUR = pd.Timedelta(hours=1)
FAR_FUTURE = datetime(2035, 1, 1, tzinfo=UTC)


@pytest.fixture(scope="module")
def env(dl_trained_project):
    pytest.importorskip("torch")
    root, dl, _ = dl_trained_project
    settings = make_dashboard_settings(root, dl)
    registries = ms.read_registries(settings)
    schema = load_schema(settings.model)
    entries = ms.catalog(settings, registries)
    cache: dict = {}

    def loader(entry):
        if entry.name not in cache:
            cache[entry.name] = ms.load_model(entry, settings, registries, schema.fingerprint)
        return cache[entry.name]

    checks = ms.check_all(entries, registries, schema, loader)
    frame = read_frame(settings.model.dataset_paths()["inference_ready"])
    return settings, entries, checks, loader, frame, schema


def make_ctx(env, frame=None, checks=None, loader=None) -> ps.ForecastContext:
    settings, entries, base_checks, base_loader, base_frame, schema = env
    return ps.ForecastContext(
        settings=settings,
        entries=entries,
        checks=checks or base_checks,
        inference_frame=base_frame if frame is None else frame,
        loader=loader or base_loader,
        data_source="research",
        broker_server="Test-Server",
        schema_fingerprint=schema.fingerprint,
        selected_on_validation=frozenset({"gru_1h"}),
    )


def live_now(frame: pd.DataFrame) -> datetime:
    """Just after the latest candle closed: the target is in the future."""
    return (frame.index[-1] + ONE_HOUR + pd.Timedelta(minutes=5)).to_pydatetime()


def test_xgboost_forecast_and_return_to_price_conversion(env) -> None:
    frame = env[4]
    out = ps.generate_forecasts(make_ctx(env), ["xgb_return_1h", "xgb_return_4h"], live_now(frame))
    for r in out:
        assert r.status == ps.STATUS_OK and r.is_live, r.note
        assert np.isfinite(r.predicted_close) and r.predicted_close > 0
        assert r.current_close == pytest.approx(float(frame["close"].iloc[-1]))
        assert r.predicted_close == pytest.approx(r.current_close * (1 + r.predicted_return))
        assert r.predicted_change == pytest.approx(r.predicted_close - r.current_close)
        assert r.predicted_change_pct == pytest.approx(100 * r.predicted_change / r.current_close)
    direct = ps.forecast_one(make_ctx(env), "xgb_direct_1h", live_now(frame))
    assert direct.status == ps.STATUS_OK and np.isfinite(direct.predicted_close)


@pytest.mark.parametrize("family", ["lstm", "gru"])
def test_recurrent_forecasts_use_checkpoint_sequence_length(env, family) -> None:
    settings, entries, checks, loader, frame, _ = env
    for h in settings.horizons:
        name = f"{family}_{h}h"
        r = ps.forecast_one(make_ctx(env), name, live_now(frame))
        assert r.status == ps.STATUS_OK, r.note
        assert r.sequence_length == loader(entries[name]).sequence_length
        assert r.predicted_close == pytest.approx(r.current_close * (1 + r.predicted_return))


def test_dl_context_tail_gives_identical_forecast(env) -> None:
    from gold_forecast.models.deep_learning.inference import predict_latest_dl

    settings, entries, _, loader, frame, _ = env
    now = live_now(frame)
    for name in ("lstm_4h", "gru_1h"):
        ck = loader(entries[name])
        full = predict_latest_dl(settings.dl, now=now, inference_frame=frame, models={name})
        tail = ps.dl_context_frame(frame, ck)
        assert len(tail) < len(frame)
        cut = predict_latest_dl(settings.dl, now=now, inference_frame=tail, models={name})
        assert cut["forecasts"][0]["predicted_close"] == pytest.approx(
            full["forecasts"][0]["predicted_close"], rel=0, abs=1e-9
        )


def test_target_timestamps_are_clock_aligned(env) -> None:
    frame = env[4]
    out = ps.generate_forecasts(make_ctx(env), ["gru_1h", "gru_4h", "naive_4h"], live_now(frame))
    last = frame.index[-1]
    for r in out:
        assert r.last_candle_open == last
        assert r.prediction_origin == last + ONE_HOUR
        assert r.target_time == r.prediction_origin + r.horizon_hours * ONE_HOUR
    assert out[0].is_selected_on_validation and not out[1].is_selected_on_validation


def test_stale_data_gives_historical_forecast(env) -> None:
    r = ps.forecast_one(make_ctx(env), "gru_1h", FAR_FUTURE)
    assert r.status == ps.STATUS_TARGET_PASSED
    assert r.has_value and not r.is_live  # shown, but marked as historical


def test_no_forecast_when_horizon_crosses_known_closure(env) -> None:
    settings, *_, frame, _ = env
    rules = settings.gap_rules
    # Latest row whose 1h target candle falls in a known closure (daily break / weekend).
    origins = frame.index + ONE_HOUR
    closed = np.flatnonzero(rules.categorize(pd.DatetimeIndex(origins)) != "unclassified")
    cut = frame.iloc[: closed[-1] + 1]
    for name in ("xgb_return_1h", "lstm_1h", "naive_1h"):
        r = ps.forecast_one(make_ctx(env, frame=cut), name, live_now(cut))
        assert r.status == ps.STATUS_MARKET_CLOSED, (name, r.note)
        assert r.predicted_close is None and r.predicted_return is None


def test_insufficient_sequence_length(env) -> None:
    frame = env[4]
    short = frame.iloc[-3:]
    r = ps.forecast_one(make_ctx(env, frame=short), "lstm_1h", live_now(short))
    assert r.status == ps.STATUS_INVALID_SEQUENCE and not r.has_value
    assert "insufficient_history" in r.note
    assert ps.forecast_one(make_ctx(env, frame=short), "xgb_return_1h", live_now(short)).has_value


def test_feature_schema_mismatch_is_an_error(env) -> None:
    frame = env[4].drop(columns=["rsi_14"])
    for name in ("xgb_return_1h", "gru_1h"):
        r = ps.forecast_one(make_ctx(env, frame=frame), name, live_now(frame))
        assert r.status == ps.STATUS_ERROR and not r.has_value
        assert "rsi_14" in r.note or "schema" in r.note.lower()


def test_non_finite_prediction_is_never_a_forecast(env) -> None:
    class NaNModel:
        def predict(self, x):
            return pd.Series([np.nan], index=x.index)

    frame = env[4]
    r = ps.forecast_one(make_ctx(env, loader=lambda e: NaNModel()), "naive_1h", live_now(frame))
    assert r.status == ps.STATUS_ERROR
    assert r.predicted_close is None and "non-finite" in r.note


def test_unavailable_model_is_not_run(env) -> None:
    settings, entries, checks, *_ = env
    blocked = dict(checks)
    blocked["gru_1h"] = ms.ModelCheck(entries["gru_1h"], ms.ModelStatus.MISSING_ARTIFACT, "gone")
    calls: list[str] = []

    def loader(entry):
        calls.append(entry.name)
        raise AssertionError("must not load an unavailable model")

    r = ps.forecast_one(make_ctx(env, checks=blocked, loader=loader), "gru_1h", FAR_FUTURE)
    assert r.status == ps.STATUS_UNAVAILABLE and "Missing Artifact" in r.note
    assert not calls and not r.has_value


def test_empty_inference_frame(env) -> None:
    r = ps.forecast_one(make_ctx(env, frame=env[4].iloc[0:0]), "xgb_return_1h", FAR_FUTURE)
    assert r.status == ps.STATUS_ERROR and not r.has_value


def test_result_schema(env) -> None:
    frame = env[4]
    d = ps.forecast_one(make_ctx(env), "gru_4h", live_now(frame)).to_dict()
    for key in (
        "symbol",
        "timeframe",
        "broker_server",
        "model",
        "model_name",
        "model_version",
        "horizon_hours",
        "prediction_origin",
        "target_time",
        "current_close",
        "predicted_close",
        "predicted_return",
        "predicted_change",
        "predicted_change_percent",
        "status",
        "generated_at",
        "dataset_version",
        "schema_fingerprint",
        "uncertainty",
    ):
        assert key in d, key
    assert d["symbol"] == "XAUUSD" and d["timeframe"] == "H1" and d["horizon_hours"] == 4
    assert d["prediction_origin"].endswith("Z") and d["target_time"].endswith("Z")
    assert d["forecast_type"] == "point" and "No calibrated" in d["uncertainty"]
    assert d["dataset_version"].startswith("research:")
