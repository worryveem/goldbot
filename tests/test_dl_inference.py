"""LSTM / GRU inference and checkpoints: save/load consistency, no target needed, statuses."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")

from fakes import make_dl_settings  # noqa: E402
from gold_forecast.data.dataset import read_frame  # noqa: E402
from gold_forecast.models.deep_learning.checkpoints import (  # noqa: E402
    CheckpointError,
    load_checkpoint,
)
from gold_forecast.models.deep_learning.inference import predict_latest_dl  # noqa: E402


def test_checkpoint_reload_reproduces_validation(dl_trained_project) -> None:
    from gold_forecast.models.deep_learning.pipeline import evaluate_dl

    _, settings, _ = dl_trained_project
    res = evaluate_dl(settings, "validation", make_figures=False)
    assert len(res.notes) >= 4
    assert all("reproduces validation" in n for n in res.notes if n.startswith(("lstm", "gru")))


def test_checkpoint_metadata_and_integrity(dl_trained_project, tmp_path) -> None:
    root, settings, result = dl_trained_project
    path = settings.paths.checkpoint("lstm", 1)
    ck = load_checkpoint(path, schema_fingerprint=result.registry["dataset"]["schema_fingerprint"])
    meta = ck.metadata
    for key in (
        "model_type",
        "horizon_hours",
        "sequence_length",
        "input_size",
        "feature_names",
        "input_columns",
        "params",
        "target_type",
        "preprocessor",
        "target_scaler",
        "schema_version",
        "dataset_fingerprint",
        "trained_at_utc",
        "best_epoch",
        "best_monitor_loss",
        "validation_metrics",
        "torch_version",
        "random_seed",
        "device",
    ):
        assert key in meta, key
    text = json.dumps(meta).lower()
    assert "password" not in text and "login" not in text
    with pytest.raises(CheckpointError):
        load_checkpoint(path, schema_fingerprint="0000000000000000")
    bad = tmp_path / path.name
    shutil.copy(path, bad)
    shutil.copy(path.with_suffix(".meta.json"), bad.with_suffix(".meta.json"))
    bad.write_bytes(bad.read_bytes()[:-8] + b"tampered")
    with pytest.raises(CheckpointError):
        load_checkpoint(bad)
    with pytest.raises(CheckpointError):
        load_checkpoint(tmp_path / "missing.pt")


def test_inference_without_targets(dl_trained_project) -> None:
    _, settings, _ = dl_trained_project
    frame = read_frame(settings.base.dataset_paths()["inference_ready"])
    assert not [c for c in frame.columns if c.startswith(("target_", "use_"))]
    origin = frame["prediction_origin"].iloc[-1]
    out = predict_latest_dl(settings, now=origin.to_pydatetime(), inference_frame=frame)
    assert len(out["forecasts"]) == 4
    for f in out["forecasts"]:
        assert f["prediction_origin"] == f"{origin:%Y-%m-%dT%H:%M:%SZ}"
        expected_target = origin + pd.Timedelta(hours=f["horizon_hours"])
        assert f["target_time"] == f"{expected_target:%Y-%m-%dT%H:%M:%SZ}"
        if f["status"] == "ok":
            assert f["predicted_close"] == pytest.approx(
                f["current_close"] * (1 + f["predicted_return"])
            )
        else:
            assert f["status"] in ("market_closed_in_horizon", "invalid_sequence")
    assert "Not a trading signal" in out["disclaimer"]


def test_stale_data_flagged_as_historical(dl_trained_project) -> None:
    _, settings, _ = dl_trained_project
    out = predict_latest_dl(settings, now=datetime(2100, 1, 1, tzinfo=UTC))
    assert out["data"]["stale"]
    assert {f["status"] for f in out["forecasts"]} <= {
        "target_time_passed",
        "market_closed_in_horizon",
        "invalid_sequence",
    }


def test_invalid_latest_window_gives_no_number(dl_trained_project) -> None:
    _, settings, _ = dl_trained_project
    frame = read_frame(settings.base.dataset_paths()["inference_ready"])
    # drop a mid-session bar 3 rows before the end: an unclassified gap inside every window
    idx = frame.index
    candidates = [
        i
        for i in range(len(idx) - 6, len(idx) - 2)
        if idx[i] - idx[i - 1] == pd.Timedelta(hours=1)
        and idx[i + 1] - idx[i] == pd.Timedelta(hours=1)
    ]
    damaged = frame.drop(index=idx[candidates[0]])
    out = predict_latest_dl(settings, inference_frame=damaged)
    for f in out["forecasts"]:
        assert f["status"] == "invalid_sequence" and f["predicted_close"] is None


def test_inference_refuses_missing_features(dl_trained_project) -> None:
    from gold_forecast.models.inputs import InputValidationError

    _, settings, _ = dl_trained_project
    frame = read_frame(settings.base.dataset_paths()["inference_ready"])
    with pytest.raises(InputValidationError):
        predict_latest_dl(settings, inference_frame=frame.drop(columns=["rsi_14"]))


def test_inference_requires_trained_models(tmp_path) -> None:
    settings = make_dl_settings(tmp_path)
    with pytest.raises(FileNotFoundError):
        predict_latest_dl(settings)


def test_save_load_predictions_identical(dl_trained_project) -> None:
    from gold_forecast.models.deep_learning.dataset import SequenceContext, select_samples
    from gold_forecast.models.deep_learning.pipeline import (
        feature_lists,
        load_context,
        predictions_frame,
    )
    from gold_forecast.models.inputs import load_schema, load_split
    from gold_forecast.models.registry import read_predictions

    _, settings, _ = dl_trained_project
    schema = load_schema(settings.base)
    features, nullable = feature_lists(settings, schema)
    valid = load_split(settings.base, "validation")
    ctx = SequenceContext.build(
        load_context(settings, schema),
        features,
        nullable,
        settings.base.gap_rules,
        settings.allowed_gap_categories,
    ).truncated(valid.index.max())
    ck = load_checkpoint(settings.paths.checkpoint("gru", 4))
    samples = select_samples(valid, 4, "validation", ctx, ck.sequence_length)
    pred = predictions_frame(
        ck.model,
        samples,
        ck.preprocessor.transform(ctx.frame),
        ck.target_scaler,
        "future_return",
        "gru_4h",
        torch.device("cpu"),
    )
    saved = read_predictions(settings.paths.predictions("gru_4h", "validation"))
    np.testing.assert_allclose(saved["predicted_close"], pred["predicted_close"], atol=1e-9)
