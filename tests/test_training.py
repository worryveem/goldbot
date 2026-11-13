"""Training pipeline, tuning folds, test-set guards and model persistence (SYNTHETIC DATA)."""

from __future__ import annotations

import hashlib
import json
import shutil

import numpy as np
import pandas as pd
import pytest

from fakes import make_model_settings
from gold_forecast.data.dataset import read_frame
from gold_forecast.models import inputs as inputs_mod
from gold_forecast.models.inputs import (
    PREDICTION_COLUMNS,
    InputValidationError,
    TestDataAccessError,
    ensure_no_test_rows,
    feature_columns_for,
    load_schema,
    load_split,
    load_validated_split,
    prepare_horizon_data,
    schema_from_dict,
    validate_prediction_frame,
)
from gold_forecast.models.registry import (
    ArtifactPaths,
    load_forecaster,
    read_predictions,
    read_registry,
)
from gold_forecast.models.training import run_training
from gold_forecast.models.tuning import cross_validate_candidates, purged_walk_forward_folds
from gold_forecast.models.xgboost_model import ModelSpec, XGBoostForecaster

# --------------------------------------------------------------------------- specs


def test_direct_and_return_target_selection() -> None:
    direct, ret = ModelSpec("direct_close", 1), ModelSpec("future_return", 4)
    assert direct.target_column == "target_close_1h" and direct.name == "xgb_direct_1h"
    assert ret.target_column == "target_return_4h" and ret.name == "xgb_return_4h"
    assert direct.target_scale == 1.0 and ret.target_scale == 1e4
    with pytest.raises(ValueError):
        ModelSpec("classification", 1)


def test_return_prediction_to_close_conversion() -> None:
    ret = ModelSpec("future_return", 1)
    current = np.array([2000.0, 2500.0])
    np.testing.assert_allclose(ret.to_close(np.array([0.01, -0.002]), current), [2020.0, 2495.0])
    direct = ModelSpec("direct_close", 1)
    np.testing.assert_allclose(direct.to_return(np.array([2020.0]), np.array([2000.0])), [0.01])


# --------------------------------------------------------------------------- schema / inputs


def test_schema_fingerprint_is_verified(synthetic_project) -> None:
    settings = make_model_settings(synthetic_project)
    path = settings.dataset_paths()["schema"]
    data = json.loads(path.read_text(encoding="utf-8"))
    schema_from_dict(data)
    data["feature_columns"] = data["feature_columns"][::-1]
    with pytest.raises(InputValidationError):
        schema_from_dict(data)


def test_target_columns_never_in_feature_sets(synthetic_project) -> None:
    schema = load_schema(make_model_settings(synthetic_project))
    for set_name in ("all", "scale_free"):
        cols = feature_columns_for(schema, set_name)
        assert not set(cols) & set(schema.target_columns + schema.target_metadata_columns)
        assert not any(c.startswith(("target_", "use_")) for c in cols)
    assert "close" not in feature_columns_for(schema, "scale_free")
    with pytest.raises(InputValidationError):
        feature_columns_for(schema, "everything_numeric")


def test_split_validation_detects_broken_alignment(synthetic_project) -> None:
    settings = make_model_settings(synthetic_project)
    schema = load_schema(settings)
    frame = load_split(settings, "train")
    assert not inputs_mod.validate_split_frame(frame, schema, "train", (1, 4))
    broken = frame.copy()
    broken["target_time_4h"] = broken["target_time_4h"] + pd.Timedelta(hours=1)
    assert any(
        "target_time_4h" in e
        for e in inputs_mod.validate_split_frame(broken, schema, "train", (1, 4))
    )
    shuffled = frame.sample(frac=1.0, random_state=0)
    assert any(
        "sorted" in e for e in inputs_mod.validate_split_frame(shuffled, schema, "train", (1, 4))
    )


def test_model_refuses_missing_features_and_bad_targets(synthetic_project) -> None:
    settings = make_model_settings(synthetic_project)
    schema = load_schema(settings)
    data = prepare_horizon_data(load_split(settings, "train"), 1, "train")
    feats = feature_columns_for(schema, "scale_free")
    model = XGBoostForecaster(ModelSpec("future_return", 1), settings.default_params, feats)
    with pytest.raises(KeyError):
        model.fit(data.frame[feats[:-1]], data.target("target_return_1h"))
    y = data.target("target_return_1h").copy()
    y.iloc[0] = np.nan
    with pytest.raises(ValueError, match="NaN"):
        model.fit(data.X(feats), y)
    with pytest.raises(InputValidationError):
        data.target("target_close_4h")  # another horizon's target


def test_rows_without_label_are_counted(synthetic_project) -> None:
    settings = make_model_settings(synthetic_project)
    frame = load_split(settings, "train")
    data = prepare_horizon_data(frame, 4, "train")
    rep = data.row_report
    assert rep["rows_used"] + rep["rows_dropped"] == len(frame)
    assert rep["rows_dropped"] == int((~frame["use_4h"]).sum()) > 0
    assert data.frame["target_close_4h"].notna().all()


# --------------------------------------------------------------------------- test guards


def test_test_split_cannot_be_loaded_for_training(synthetic_project) -> None:
    settings = make_model_settings(synthetic_project)
    with pytest.raises(TestDataAccessError):
        load_split(settings, "test")
    frame = load_split(settings, "test", purpose="final_evaluation")
    with pytest.raises(TestDataAccessError):
        ensure_no_test_rows(frame, "tuning")


def test_cv_refuses_test_rows(synthetic_project) -> None:
    settings = make_model_settings(synthetic_project)
    schema = load_schema(settings)
    test = load_split(settings, "test", purpose="final_evaluation")
    data = prepare_horizon_data(test, 1, "test")
    with pytest.raises(TestDataAccessError):
        cross_validate_candidates(
            ModelSpec("future_return", 1),
            [settings.default_params],
            feature_columns_for(schema, "scale_free"),
            data,
            settings.tuning,
            42,
        )


def test_training_never_reads_the_test_file(trained_project, monkeypatch, tmp_path) -> None:
    root, _, _ = trained_project
    shutil.copytree(root / "data", tmp_path / "data")
    settings = make_model_settings(tmp_path, tuning=make_model_settings(tmp_path).tuning)
    read_paths = []
    original = inputs_mod.read_frame

    def spy(path):
        read_paths.append(path.name)
        return original(path)

    monkeypatch.setattr(inputs_mod, "read_frame", spy)
    run_training(settings, horizons=(1,), tune=False)
    assert read_paths and "test.parquet" not in read_paths


# --------------------------------------------------------------------------- folds


def test_purged_folds_have_no_overlapping_labels() -> None:
    origins = pd.date_range("2024-01-01 01:00", periods=300, freq="1h", tz="UTC")
    target_times = origins + pd.Timedelta(hours=4)
    folds = purged_walk_forward_folds(origins, target_times, n_splits=3, min_train_fraction=0.5)
    assert len(folds) == 3
    for f in folds:
        assert target_times[f.train_idx].max() < origins[f.valid_idx].min()
        assert f.train_idx.max() < f.valid_idx.min()  # past only, expanding window
        assert f.n_purged == 4  # the 4 rows whose 4h label lands in the validation block
    assert folds[0].valid_idx.min() == 150
    with pytest.raises(ValueError):
        purged_walk_forward_folds(origins[::-1], target_times[::-1])


# --------------------------------------------------------------------------- full pipeline


def test_registry_metadata_and_selection(trained_project) -> None:
    _, settings, result = trained_project
    reg = result.registry
    assert set(reg["models"]) == {
        "naive_1h",
        "naive_4h",
        "xgb_direct_1h",
        "xgb_direct_4h",
        "xgb_return_1h",
        "xgb_return_4h",
    }
    for h in (1, 4):
        sel = reg["selection"][f"{h}h"]
        assert sel["status"] == "completed"
        best = min(sel["ranking"], key=lambda r: r["validation_mae"])["model_name"]
        assert sel["best_model"] == best
        selected = [
            n
            for n, m in reg["models"].items()
            if m["horizon_hours"] == h and m["selection_status"] == "selected"
        ]
        assert selected == [best]
    meta = reg["models"]["xgb_return_1h"]
    for key in (
        "feature_names",
        "schema_fingerprint",
        "hyperparameters",
        "xgboost_version",
        "training_period",
        "validation_period",
        "validation_metrics",
        "model_file",
        "random_seed",
        "trained_at_utc",
    ):
        assert key in meta
    assert meta["feature_set"] == "scale_free" and "close" not in meta["feature_names"]
    assert meta["tuning"]["n_validation_evaluations"] == 2
    assert "selection_fingerprint" in reg
    assert "password" not in json.dumps(reg).lower()


def test_baseline_and_models_scored_on_same_samples(trained_project) -> None:
    _, settings, result = trained_project
    paths = ArtifactPaths.from_settings(settings)
    for h in (1, 4):
        frames = [
            read_predictions(paths.predictions(n, "validation"))
            for n in (f"naive_{h}h", f"xgb_direct_{h}h", f"xgb_return_{h}h")
        ]
        ref = pd.DatetimeIndex(frames[0]["prediction_origin"])
        for f in frames[1:]:
            assert pd.DatetimeIndex(f["prediction_origin"]).equals(ref)


def test_prediction_output_schema_and_alignment(trained_project) -> None:
    root, settings, _ = trained_project
    paths = ArtifactPaths.from_settings(settings)
    valid = read_frame(settings.dataset_paths()["validation"])
    for h in (1, 4):
        pred = read_predictions(paths.predictions(f"xgb_return_{h}h", "validation"))
        assert list(pred.columns) == list(PREDICTION_COLUMNS)
        assert not validate_prediction_frame(pred)
        assert (pred["split"] == "validation").all()
        rows = valid[valid[f"use_{h}h"]]
        np.testing.assert_array_equal(pred["actual_close"], rows[f"target_close_{h}h"])
        np.testing.assert_array_equal(pred["current_close"], rows["close"])
        assert (
            pd.DatetimeIndex(pred["target_time"])
            == pd.DatetimeIndex(rows["prediction_origin"]) + pd.Timedelta(hours=h)
        ).all()


def test_save_load_reproduces_predictions(trained_project) -> None:
    _, settings, result = trained_project
    paths = ArtifactPaths.from_settings(settings)
    reg = read_registry(paths)
    valid = load_validated_split(settings, load_schema(settings), "validation")
    data = prepare_horizon_data(valid, 4, "validation")
    model = load_forecaster(paths, reg, "xgb_direct_4h", which="validation")
    pred = model.predict_close(data.X(model.feature_columns), data.current_close.to_numpy())
    saved = result.validation_predictions["xgb_direct_4h"]["predicted_close"].to_numpy()
    np.testing.assert_allclose(pred, saved, rtol=0, atol=1e-9)
    assert paths.model_file("xgb_direct_4h").suffix == ".json"


def test_same_seed_same_model(synthetic_project) -> None:
    settings = make_model_settings(synthetic_project)
    schema = load_schema(settings)
    data = prepare_horizon_data(load_split(settings, "train"), 1, "train")
    feats = feature_columns_for(schema, "scale_free")
    preds = []
    for _ in range(2):
        m = XGBoostForecaster(ModelSpec("future_return", 1), settings.default_params, feats, 42)
        m.fit(data.X(feats), data.target("target_return_1h"))
        preds.append(m.predict_target(data.X(feats)))
    np.testing.assert_array_equal(preds[0], preds[1])


def test_source_splits_are_not_modified(synthetic_project, tmp_path) -> None:
    shutil.copytree(synthetic_project / "data", tmp_path / "data")
    settings = make_model_settings(tmp_path)

    def digest() -> dict[str, str]:
        return {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((tmp_path / "data" / "processed").rglob("*"))
            if p.is_file()
        }

    before = digest()
    run_training(settings, horizons=(4,), tune=False)
    assert digest() == before


def test_retrain_refused_after_test_evaluation(trained_project, tmp_path) -> None:
    from gold_forecast.evaluation.evaluate import evaluate_split

    root, _, _ = trained_project
    shutil.copytree(root, tmp_path / "p")
    settings = make_model_settings(tmp_path / "p")
    result = evaluate_split(settings, "test", make_figures=False)
    assert set(result.comparison["split"]) == {"test"}
    assert ArtifactPaths.from_settings(settings).test_record.is_file()
    with pytest.raises(TestDataAccessError):
        run_training(settings, tune=False)
    out = run_training(settings, horizons=(1,), tune=False, allow_retrain_after_test=True)
    assert out.registry["history"][-1]["after_test_evaluation"] is True


def test_test_evaluation_requires_completed_selection(synthetic_project, tmp_path) -> None:
    from gold_forecast.evaluation.evaluate import SelectionNotCompletedError, evaluate_split

    shutil.copytree(synthetic_project / "data", tmp_path / "data")
    settings = make_model_settings(tmp_path)
    with pytest.raises(FileNotFoundError):
        evaluate_split(settings, "test")
    run_training(settings, horizons=(1,), tune=False)  # 4h never selected
    with pytest.raises(SelectionNotCompletedError):
        evaluate_split(settings, "test")


def test_validation_report_renders_all_figures(trained_project, tmp_path) -> None:
    from gold_forecast.evaluation.evaluate import evaluate_split

    root, _, _ = trained_project
    shutil.copytree(root, tmp_path / "p")
    settings = make_model_settings(tmp_path / "p")
    result = evaluate_split(settings, "validation", make_figures=True)
    assert all("reproduces validation predictions" in n for n in result.notes)
    out = ArtifactPaths.from_settings(settings).figures / "validation"
    pngs = sorted(p.name for p in out.glob("*.png"))
    assert len(pngs) == 10 and pngs[0].startswith("01_") and pngs[-1].startswith("10_")
    assert (out / "actual_vs_predicted.html").is_file()
    assert not ArtifactPaths.from_settings(settings).test_record.exists()
    # The evaluation report must not overwrite the training summary (train_in_sample,
    # row_reports are only produced at training time).
    metrics = ArtifactPaths.from_settings(settings).metrics
    summary = json.loads((metrics / "training_summary.json").read_text(encoding="utf-8"))
    assert {"validation", "train_in_sample", "row_reports"} <= set(summary)
    assert (metrics / "validation_metrics.json").is_file()
