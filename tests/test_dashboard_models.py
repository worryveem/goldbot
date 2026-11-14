"""Dashboard model catalogue, statuses, validation selection and fair comparison.

Runs on the SYNTHETIC trained projects of ``conftest.py`` (tiny models, never real results).
"""

from __future__ import annotations

import json
import shutil

import pandas as pd
import pytest

from fakes import make_dashboard_settings, make_dl_settings
from gold_forecast.dashboard import comparison_service as cmp
from gold_forecast.dashboard import model_service as ms
from gold_forecast.models.inputs import load_schema


def _state(settings):
    registries = ms.read_registries(settings)
    try:
        schema = load_schema(settings.model)
    except FileNotFoundError:
        schema = None
    entries = ms.catalog(settings, registries)
    calls: list[str] = []

    def loader(entry):
        calls.append(entry.name)
        return ms.load_model(entry, settings, registries, getattr(schema, "fingerprint", None))

    checks = ms.check_all(entries, registries, schema, loader)
    return registries, entries, checks, calls


def _copy(src, tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(src, root)
    return root, make_dashboard_settings(root, make_dl_settings(root))


def test_all_models_available_after_loading(dl_trained_project) -> None:
    root, dl, _ = dl_trained_project
    settings = make_dashboard_settings(root, dl)
    _, entries, checks, calls = _state(settings)
    assert set(entries) == {f"{f}_{h}h" for f in ms.FAMILIES for h in (1, 4)}
    assert all(c.status is ms.ModelStatus.AVAILABLE for c in checks.values()), {
        n: (c.status, c.reason) for n, c in checks.items()
    }
    assert set(calls) == set(entries)  # "Available" only after an actual load
    assert checks["naive_1h"].version == "persistence"
    assert len(checks["xgb_return_1h"].version) == 12
    assert checks["gru_4h"].version == entries["gru_4h"].meta["weights_sha256"][:12]
    assert checks["lstm_1h"].sequence_length == entries["lstm_1h"].meta["params"]["sequence_length"]


def test_not_trained_when_deep_learning_registry_missing(trained_project) -> None:
    root, model_settings, _ = trained_project
    settings = make_dashboard_settings(root, make_dl_settings(root))
    _, _, checks, _ = _state(settings)
    assert checks["xgb_return_1h"].available
    assert checks["gru_1h"].status is ms.ModelStatus.NOT_TRAINED
    assert checks["lstm_4h"].status is ms.ModelStatus.NOT_TRAINED


def test_missing_artifact_is_reported(dl_trained_project, tmp_path) -> None:
    root, settings = _copy(dl_trained_project[0], tmp_path)
    (root / "artifacts" / "models" / "xgboost" / "xgb_return_1h.json").unlink()
    settings.dl.paths.checkpoint("gru", 4).unlink()
    _, _, checks, _ = _state(settings)
    assert checks["xgb_return_1h"].status is ms.ModelStatus.MISSING_ARTIFACT
    assert checks["gru_4h"].status is ms.ModelStatus.MISSING_ARTIFACT
    assert checks["xgb_return_4h"].available and checks["gru_1h"].available


def test_invalid_schema_is_reported(dl_trained_project, tmp_path) -> None:
    root, settings = _copy(dl_trained_project[0], tmp_path)
    meta_path = settings.dl.paths.checkpoint_meta("lstm", 1)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["schema_fingerprint"] = "deadbeefdeadbeef"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    reg_path = root / "artifacts" / "models" / "xgboost" / "model_registry.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    reg["models"]["xgb_direct_4h"]["feature_names"].append("feature_that_does_not_exist")
    reg_path.write_text(json.dumps(reg), encoding="utf-8")
    _, _, checks, _ = _state(settings)
    assert checks["lstm_1h"].status is ms.ModelStatus.INVALID_SCHEMA
    assert checks["xgb_direct_4h"].status is ms.ModelStatus.INVALID_SCHEMA
    assert checks["gru_1h"].available


def test_corrupt_checkpoint_is_unable_to_load(dl_trained_project, tmp_path) -> None:
    root, settings = _copy(dl_trained_project[0], tmp_path)
    path = settings.dl.paths.checkpoint("gru", 1)
    path.write_bytes(path.read_bytes()[:-16] + b"0" * 16)  # same name, wrong content
    (root / "artifacts" / "models" / "xgboost" / "xgb_return_4h.json").write_text("{broken")
    _, _, checks, _ = _state(settings)
    assert checks["gru_1h"].status is ms.ModelStatus.LOAD_ERROR
    assert "hash" in checks["gru_1h"].reason
    assert checks["xgb_return_4h"].status is ms.ModelStatus.LOAD_ERROR
    assert str(root) not in checks["gru_1h"].reason  # no absolute paths shown to users


def test_unreadable_registry_does_not_crash(dl_trained_project, tmp_path) -> None:
    root, settings = _copy(dl_trained_project[0], tmp_path)
    settings.dl.paths.registry.write_text("not json", encoding="utf-8")
    registries, _, checks, _ = _state(settings)
    assert "deep_learning" in registries.errors
    assert checks["gru_1h"].status is ms.ModelStatus.LOAD_ERROR
    assert checks["xgb_return_1h"].available


def test_best_validation_comes_from_validation_selection(dl_trained_project, tmp_path) -> None:
    root, settings = _copy(dl_trained_project[0], tmp_path)
    registries = ms.read_registries(settings)
    best = ms.best_validation(registries, settings.horizons)
    for h in settings.horizons:
        sel = registries.dl["selection"][f"{h}h"]
        assert best[h].model_name == sel["best_model"]
        assert best[h].source == "deep_learning_registry"
        assert best[h].validation_mae == min(r["validation_mae"] for r in sel["ranking"])
        assert ms.resolve_choice("best_validation", h, best) == sel["best_model"]
    # A test record naming other models changes nothing: selection never reads test.
    record = settings.dl.paths.test_record
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"selected_models": {"1h": "xgb_direct_1h"}}), encoding="utf-8")
    again = ms.best_validation(ms.read_registries(settings), settings.horizons)
    assert {h: b.model_name for h, b in again.items()} == {h: b.model_name for h, b in best.items()}
    # Without the DL registry the XGBoost selection is used.
    settings.dl.paths.registry.unlink()
    xgb_only = ms.best_validation(ms.read_registries(settings), settings.horizons)
    assert all(b.source == "xgboost_registry" for b in xgb_only.values())
    assert ms.resolve_choice("gru", 4, best) == "gru_4h"
    with pytest.raises(ValueError):
        ms.resolve_choice("random_forest", 1, best)


def test_comparison_uses_common_samples_only(dl_trained_project) -> None:
    root, dl, _ = dl_trained_project
    settings = make_dashboard_settings(root, dl)
    result = cmp.compare_split(settings, "validation")
    assert not result.empty
    for h in settings.horizons:
        rows = result.table[result.table["horizon"] == h]
        info = result.samples[h]
        assert set(rows["n"]) == {info["n_common"]}  # every model on the same samples
        assert info["n_own"][f"xgb_return_{h}h"] >= info["n_common"]
        frames = [f for n, f in result.predictions.items() if n.endswith(f"_{h}h")]
        origins = [pd.DatetimeIndex(f["prediction_origin"]) for f in frames]
        assert all(o.equals(origins[0]) for o in origins)
        targets = pd.DatetimeIndex(frames[0]["target_time"])
        assert (targets == origins[0] + pd.Timedelta(hours=h)).all()
    assert set(result.table["split"]) == {"validation"}


def test_comparison_without_prediction_files(tmp_path) -> None:
    settings = make_dashboard_settings(tmp_path)
    result = cmp.compare_split(settings, "test")
    assert result.empty and result.notes
    with pytest.raises(ValueError):
        cmp.load_split_predictions(settings, "train")
