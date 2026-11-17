"""Isolation, manifest lock, resume, protected files and the optimization gate (end-to-end)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from gold_forecast.walk_forward import runner as runner_mod
from gold_forecast.walk_forward.optimizer import (
    HoldoutAccessError,
    OptimizationGateError,
    assert_no_holdout,
    build_optimization_plan,
    check_optimization_gate,
    run_optimization,
)
from gold_forecast.walk_forward.runner import (
    ArtifactIsolationError,
    ExperimentPaths,
    ExperimentStateError,
    ManifestMismatchError,
    check_isolation,
    compare_snapshots,
    lock_manifest,
    read_locked_manifest,
    run_experiment,
    snapshot_protected,
)
from wf_fixtures import make_plan, small_settings


@pytest.fixture
def protected(tmp_path: Path) -> tuple[Path, ...]:
    models = tmp_path / "artifacts" / "models"
    (models / "xgboost").mkdir(parents=True)
    (models / "xgboost" / "model_registry.json").write_text('{"selection": "naive_4h"}')
    (models / "gru").mkdir()
    (models / "gru" / "gru_4h_best.pt").write_bytes(b"weights")
    processed = tmp_path / "data" / "processed"
    processed.mkdir(parents=True)
    (processed / "x_supervised.parquet").write_bytes(b"data")
    dash = tmp_path / "configs" / "dashboard.yaml"
    dash.parent.mkdir()
    dash.write_text("best: registry\n")
    return (models, processed, dash)


@pytest.fixture
def finished(tmp_path: Path, protected: tuple[Path, ...]):
    plan = make_plan(tmp_path)
    outcome = run_experiment(plan, resume=False, skip_plots=False, protected_paths=protected)
    return plan, outcome


def test_guard_refuses_paths_outside_root(tmp_path: Path) -> None:
    paths = ExperimentPaths(tmp_path / "walk_forward", "wf")
    assert paths.guard(paths.fold_dir("fold_01") / "x.json")
    with pytest.raises(ArtifactIsolationError):
        paths.guard(tmp_path / "artifacts" / "models" / "xgboost" / "model_registry.json")
    with pytest.raises(ArtifactIsolationError):
        paths.guard(paths.root / ".." / "models" / "x.pt")


def test_output_root_must_not_overlap_protected(tmp_path: Path) -> None:
    assert check_isolation(tmp_path / "a" / "wf", (tmp_path / "a",))
    assert check_isolation(tmp_path / "a", (tmp_path / "a" / "models",))
    assert not check_isolation(tmp_path / "wf", (tmp_path / "models",))


def test_run_writes_only_inside_root_and_keeps_protected_files(
    tmp_path: Path, protected: tuple[Path, ...], finished
) -> None:
    plan, outcome = finished
    before = snapshot_protected(protected)
    assert compare_snapshots(before, snapshot_protected(protected)) == []
    assert outcome.integrity_changes == []
    root = plan.paths.root.resolve()
    outside = [
        p
        for p in tmp_path.rglob("*")
        if p.is_file()
        and root not in p.resolve().parents
        and not any(
            q.resolve() == p.resolve() or q.resolve() in p.resolve().parents for q in protected
        )
    ]
    assert outside == []
    assert (protected[0] / "xgboost" / "model_registry.json").read_text() == (
        '{"selection": "naive_4h"}'
    )


def test_fold_models_are_saved_per_fold(finished) -> None:
    plan, outcome = finished
    assert outcome.failed_units == []
    for fold in plan.folds:
        d = plan.paths.fold_dir(fold.fold_id)
        assert (d / "models" / "xgb_return_4h.json").is_file()
        assert (d / "predictions" / "naive_4h.parquet").is_file()
        status = json.loads((d / "status.json").read_text())
        assert status["manifest_sha256"] == plan.manifest_sha256


def test_outputs_and_decision_written(finished) -> None:
    plan, _ = finished
    p = plan.paths
    decision = json.loads(p.decision.read_text())
    assert decision["status"] in {"PASS", "FAIL", "INCONCLUSIVE"}
    assert decision["deployment"].startswith("none")
    assert (p.summary_dir / "fold_metrics.csv").is_file()
    assert (p.statistics_dir / "diebold_mariano.json").is_file()
    assert p.report.is_file() and "## E." in p.report.read_text(encoding="utf-8")
    assert len(list(p.figures_dir.glob("*.png"))) >= 9
    summary = pd.read_csv(p.summary_dir / "summary.csv")
    assert set(summary["model_name"]) == {"xgb_return_1h", "xgb_return_4h"}


def test_manifest_locked_and_mismatch_refused(finished, tmp_path: Path) -> None:
    plan, _ = finished
    stored = read_locked_manifest(plan.paths)
    assert stored["content_sha256"] == plan.manifest_sha256
    changed = make_plan(tmp_path, small_settings(purge_hours=5))
    with pytest.raises(ManifestMismatchError, match="NEW --experiment-id"):
        lock_manifest(changed.paths, changed.manifest_content)


def test_edited_manifest_is_detected(finished) -> None:
    plan, _ = finished
    data = json.loads(plan.paths.manifest.read_text())
    data["content"]["protocol"]["purge_hours"] = 1
    plan.paths.manifest.write_text(json.dumps(data))
    with pytest.raises(ManifestMismatchError, match="edited"):
        read_locked_manifest(plan.paths)


def test_run_twice_refused_and_resume_skips_completed(
    finished, protected, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan, _ = finished
    with pytest.raises(ExperimentStateError, match="--resume"):
        run_experiment(plan, resume=False, skip_plots=True, protected_paths=protected)
    calls = []
    monkeypatch.setattr(
        runner_mod,
        "fit_predict_xgboost",
        lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError),
    )
    outcome = run_experiment(plan, resume=True, skip_plots=True, protected_paths=protected)
    assert calls == [] and outcome.completed_units == 0
    assert outcome.skipped_units == 2 * len(plan.specs)


def test_resume_without_experiment_refused(tmp_path: Path, protected) -> None:
    with pytest.raises(ExperimentStateError, match="Nothing to resume"):
        run_experiment(make_plan(tmp_path), resume=True, protected_paths=protected)


def test_failed_unit_is_recorded_and_retried(
    tmp_path: Path, protected, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = make_plan(tmp_path)
    real = runner_mod.fit_predict_xgboost

    def boom(*a, **k):
        raise RuntimeError("CUDA out of memory (simulated)")

    monkeypatch.setattr(runner_mod, "fit_predict_xgboost", boom)
    out = run_experiment(plan, resume=False, skip_plots=True, protected_paths=protected)
    assert len(out.failed_units) == 4
    assert {f["error_type"] for f in out.failed_units} == {"cuda_out_of_memory"}
    assert json.loads(plan.paths.decision.read_text())["status"] == "INCONCLUSIVE"
    monkeypatch.setattr(runner_mod, "fit_predict_xgboost", real)
    again = run_experiment(plan, resume=True, skip_plots=True, protected_paths=protected)
    assert again.failed_units == [] and again.completed_units == 4


def test_optimization_refused_unless_pass(finished) -> None:
    plan, _ = finished
    decision = json.loads(plan.paths.decision.read_text())
    if decision["status"] != "PASS":
        with pytest.raises(OptimizationGateError, match="refused"):
            check_optimization_gate(plan.paths)
    decision["status"] = "FAIL"
    decision["optimization_allowed"] = False
    plan.paths.decision.write_text(json.dumps(decision))
    with pytest.raises(OptimizationGateError, match="FAIL"):
        check_optimization_gate(plan.paths)


def test_optimization_refused_for_foreign_decision_or_missing(finished, tmp_path: Path) -> None:
    plan, _ = finished
    decision = json.loads(plan.paths.decision.read_text())
    decision.update(status="PASS", optimization_allowed=True, manifest_sha256="0" * 64)
    plan.paths.decision.write_text(json.dumps(decision))
    with pytest.raises(OptimizationGateError, match="does not belong"):
        check_optimization_gate(plan.paths)
    with pytest.raises(OptimizationGateError, match="No decision"):
        check_optimization_gate(ExperimentPaths(tmp_path / "none", "x"))


def test_optimization_gate_opens_on_valid_pass_without_holdout(finished) -> None:
    plan, _ = finished
    decision = json.loads(plan.paths.decision.read_text())
    decision.update(status="PASS", optimization_allowed=True)
    plan.paths.decision.write_text(json.dumps(decision))
    assert check_optimization_gate(plan.paths)["status"] == "PASS"
    settings = small_settings(holdout_start=pd.Timestamp("2020-06-15", tz="UTC"))
    opt = build_optimization_plan(settings, decision)
    assert opt.development_end == pd.Timestamp("2020-06-15", tz="UTC")
    rows = opt.development_rows(plan.data.supervised)
    assert pd.DatetimeIndex(rows["target_time_4h"]).dropna().max() < opt.development_end
    with pytest.raises(HoldoutAccessError):
        assert_no_holdout(plan.data.supervised, opt.development_end)
    with pytest.raises(NotImplementedError):  # deliberately built only after a real PASS
        run_optimization(opt)


def test_plan_without_pass_cannot_build_optimization() -> None:
    with pytest.raises(OptimizationGateError):
        build_optimization_plan(small_settings(), {"status": "INCONCLUSIVE"})
