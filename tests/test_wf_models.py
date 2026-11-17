"""Frozen configurations, primary candidate and per-fold fit / predict (synthetic data)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from gold_forecast.config import load_config
from gold_forecast.data.quality import GapRules
from gold_forecast.walk_forward.data_preparation import build_fold_frames
from gold_forecast.walk_forward.fold_generator import generate_folds
from gold_forecast.walk_forward.model_factory import (
    FrozenConfigError,
    FrozenModelSpec,
    RecurrentContextCache,
    fit_predict_recurrent,
    fit_predict_xgboost,
    predict_naive,
    recurrent_spec,
    resolve_frozen_specs,
    select_primary_candidate,
    xgboost_spec,
)
from wf_fixtures import make_plan, small_settings, synthetic_data, tiny_xgb_params

HP = {"n_estimators": 400, "max_depth": 5, "learning_rate": 0.01, "subsample": 0.8}
TRAINING = {
    "epochs": 100,
    "batch_size": 64,
    "learning_rate": 0.001,
    "weight_decay": 0.0001,
    "loss": "mse",
    "huber_delta": 1.0,
    "early_stopping": True,
    "patience": 12,
    "min_delta": 0.0,
    "monitor": "validation",
    "train_tail_fraction": 0.15,
    "clip_grad": True,
    "max_norm": 1.0,
    "scheduler": True,
    "scheduler_factor": 0.5,
    "scheduler_patience": 4,
    "min_lr": 1e-05,
    "num_workers": 0,
    "deterministic": True,
}


def write_fake_registries(models: Path, gru_mae: float = 10.0, xgb_mae: float = 10.5) -> None:
    (models / "xgboost").mkdir(parents=True)
    (models / "gru").mkdir(parents=True)
    xgb = {
        "models": {
            f"xgb_return_{h}h": {
                "objective": "future_return",
                "hyperparameters": HP,
                "return_target_scale": 1e4,
                "feature_set": "scale_free",
            }
            for h in (1, 4)
        }
    }
    (models / "xgboost" / "model_registry.json").write_text(json.dumps(xgb))
    params = {
        "sequence_length": 48,
        "hidden_size": 64,
        "num_layers": 2,
        "dropout": 0.2,
        "bidirectional": False,
        "learning_rate": 0.001,
        "batch_size": 64,
    }
    dl = {
        "models": {f"gru_{h}h": {"params": params} for h in (1, 4)},
        "selection": {
            "4h": {
                "ranking": [
                    {"model_name": "gru_4h", "validation_mae": gru_mae},
                    {"model_name": "naive_4h", "validation_mae": 10.4},
                    {"model_name": "xgb_return_4h", "validation_mae": xgb_mae},
                ]
            }
        },
    }
    (models / "deep_learning_registry.json").write_text(json.dumps(dl))
    for h in (1, 4):
        meta = {
            "training": TRAINING,
            "target_type": "future_return",
            "feature_set": "scale_free",
            "allowed_gap_categories": ["daily_break", "weekend"],
        }
        (models / "gru" / f"gru_{h}h_best.meta.json").write_text(json.dumps(meta))


def test_frozen_specs_read_existing_selection(tmp_path: Path) -> None:
    write_fake_registries(tmp_path)
    x = xgboost_spec(tmp_path, 4)
    assert x.params["hyperparameters"] == HP and x.feature_set == "scale_free"
    assert len(x.source["sha256"]) == 64
    g = recurrent_spec(tmp_path, "gru", 4)
    assert g.params["sequence_length"] == 48 and g.params["arch"]["hidden_size"] == 64
    assert g.params["training"]["monitor"] == "validation"  # = internal validation
    specs = resolve_frozen_specs(
        small_settings(models=("naive", "xgboost_return", "gru")), tmp_path
    )
    assert set(specs) == {(k, h) for k in ("naive", "xgboost_return", "gru") for h in (1, 4)}


def test_missing_registry_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FrozenConfigError):
        xgboost_spec(tmp_path, 4)


def test_primary_candidate_from_existing_validation(tmp_path: Path) -> None:
    write_fake_registries(tmp_path, gru_mae=10.0, xgb_mae=10.5)
    p = select_primary_candidate(small_settings(), tmp_path)
    assert p["model_name"] == "gru_4h" and "validation" in p["reason"]


def test_primary_candidate_prefers_xgboost_when_better(tmp_path: Path) -> None:
    write_fake_registries(tmp_path, gru_mae=11.0, xgb_mae=10.5)
    assert select_primary_candidate(small_settings(), tmp_path)["model_name"] == "xgb_return_4h"


def test_primary_candidate_fallback_without_validation(tmp_path: Path) -> None:
    p = select_primary_candidate(small_settings(), tmp_path)
    assert p["model_name"] == "xgb_return_4h" and p["reason"].startswith("fallback")


@pytest.fixture(scope="module")
def fold_frames():
    data = synthetic_data()
    folds = generate_folds(small_settings())
    return data, [build_fold_frames(data.supervised, f, (1, 4)) for f in folds]


def test_naive_predicts_current_close(fold_frames) -> None:
    _, frames = fold_frames
    run = predict_naive(frames[0], 4)
    p = run.predictions
    np.testing.assert_array_equal(p["predicted_close"], p["current_close"])
    assert (p["predicted_return"] == 0).all()


def test_xgboost_fold_fit_uses_frozen_params_every_fold(fold_frames, tmp_path: Path) -> None:
    data, frames = fold_frames
    spec = FrozenModelSpec("xgboost_return", 4, tiny_xgb_params(), "scale_free")
    infos = []
    for fr in frames:
        run = fit_predict_xgboost(spec, fr, data, seed=42)
        infos.append(run.info)
        assert len(run.predictions) == run.info["n_test"] > 0
        assert pd.Timestamp(run.info["train_last_target_time"]) < fr.fold.test_start
        saved = run.save(tmp_path / fr.fold.fold_id / "models", tmp_path / "s")
        model = json.loads(saved[0].read_text())
        assert (
            model["learner"]["gradient_booster"]["model"]["gbtree_model_param"]["num_trees"] == "15"
        )
    assert infos[1]["n_train"] > infos[0]["n_train"]  # expanding
    assert spec.params == tiny_xgb_params()  # never modified


def test_plan_units_share_one_spec_per_model(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)
    per_fold = [
        [(s.name, json.dumps(s.params, sort_keys=True)) for s in plan.units(f)] for f in plan.folds
    ]
    assert per_fold[0] == per_fold[1]


def test_recurrent_fold_fit_scaler_on_train_only(fold_frames, tmp_path: Path) -> None:
    pytest.importorskip("torch")
    data, frames = fold_frames
    training = {**TRAINING, "epochs": 2, "patience": 1, "batch_size": 128}
    spec = FrozenModelSpec(
        "gru",
        4,
        {
            "sequence_length": 8,
            "arch": {"hidden_size": 8, "num_layers": 1, "dropout": 0.0, "bidirectional": False},
            "training": training,
            "target_type": "future_return",
            "allowed_gap_categories": ["daily_break", "weekend"],
        },
        "scale_free",
    )
    contexts = RecurrentContextCache(data, GapRules.from_config(load_config()["quality"]))
    fr = frames[0]
    run = fit_predict_recurrent(spec, fr, data, contexts, seed=42, device_preference="cpu")
    assert run.info["best_epoch"] >= 1 and run.info["n_test"] == len(run.predictions) > 0
    assert pd.Timestamp(run.info["train_last_origin"]) < fr.fold.gru_train_end
    assert pd.Timestamp(run.info["internal_validation_last_origin"]) < fr.fold.test_start
    paths = run.save(tmp_path / "models", tmp_path / "scalers")
    scalers = json.loads(paths[-1].read_text())
    fitted_last = pd.Timestamp(scalers["preprocessor"]["fitted_on"]["last_index"])
    assert fitted_last < fr.fold.internal_validation_start  # never internal val / test rows
    assert paths[0].parent == tmp_path / "models"
