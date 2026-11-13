"""Trainer and pipeline: updates, early stopping, clipping, test isolation, reproducibility."""

from __future__ import annotations

import hashlib
import shutil

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")

from fakes import make_dl_settings  # noqa: E402
from gold_forecast.models.deep_learning.dataset import GoldSequenceDataset  # noqa: E402
from gold_forecast.models.deep_learning.lstm import GoldLSTM  # noqa: E402
from gold_forecast.models.deep_learning.settings import TrainConfig  # noqa: E402
from gold_forecast.models.deep_learning.trainer import (  # noqa: E402
    EarlyStopping,
    evaluate_loss,
    make_loader,
    make_loss,
    train_network,
)
from gold_forecast.models.deep_learning.tuning import (  # noqa: E402
    TrialConfig,
    stage_candidates,
    staged_search,
)
from gold_forecast.models.inputs import (  # noqa: E402
    PREDICTION_COLUMNS,
    TestDataAccessError,
    validate_prediction_frame,
)

CPU = torch.device("cpu")


def _toy(n: int = 200, length: int = 5, features: int = 3, seed: int = 0):
    rng = np.random.default_rng(seed)
    matrix = rng.normal(size=(n + length, features)).astype("float32")
    positions = np.arange(length - 1, n + length - 1)
    y = matrix[positions, 0] * 0.5 + rng.normal(scale=0.1, size=n)
    return GoldSequenceDataset(matrix, positions, length, y.astype("float32"))


def _params(model) -> list[torch.Tensor]:
    return [p.detach().clone() for p in model.parameters()]


# ---------------------------------------------------------------------------
# Trainer units
# ---------------------------------------------------------------------------


def test_training_updates_parameters_and_restores_best_epoch() -> None:
    torch.manual_seed(0)
    model = GoldLSTM(input_size=3, hidden_size=8, num_layers=1, dropout=0.0)
    before = _params(model)
    cfg = TrainConfig(epochs=4, batch_size=32, patience=10)
    res = train_network(model, _toy(), _toy(seed=1), cfg, CPU, seed=0)
    assert any(not torch.equal(a, b) for a, b in zip(before, model.parameters(), strict=True))
    assert res.epochs_run == 4 and 1 <= res.best_epoch <= 4
    assert res.history["monitor_loss"].min() == pytest.approx(res.best_monitor_loss)
    loss = evaluate_loss(
        model,
        make_loader(_toy(seed=1), 64, shuffle=False, seed=0, device=CPU),
        make_loss(cfg),
        CPU,
    )
    assert loss == pytest.approx(res.best_monitor_loss, rel=1e-5)  # best weights restored


def test_validation_does_not_update_parameters() -> None:
    model = GoldLSTM(input_size=3, hidden_size=8, num_layers=1)
    before = _params(model)
    loader = make_loader(_toy(), 16, shuffle=False, seed=0, device=CPU)
    evaluate_loss(model, loader, make_loss(TrainConfig()), CPU)
    assert all(torch.equal(a, b) for a, b in zip(before, model.parameters(), strict=True))
    assert not model.training


def test_early_stopping_logic_and_in_training() -> None:
    stopper = EarlyStopping(patience=2)
    assert stopper.step(1.0, 1) and not stopper.step(1.0, 2) and not stopper.should_stop
    assert not stopper.step(1.1, 3) and stopper.should_stop and stopper.best_epoch == 1
    torch.manual_seed(0)
    model = GoldLSTM(input_size=3, hidden_size=4, num_layers=1)
    # pure-noise target: the monitored loss cannot keep improving
    noise = _toy(seed=2)
    noise.targets = np.random.default_rng(3).normal(size=len(noise)).astype("float32")
    cfg = TrainConfig(epochs=50, batch_size=32, patience=2, learning_rate=0.05, scheduler=False)
    res = train_network(model, _toy(), noise, cfg, CPU, seed=0)
    assert res.stopped_early and res.epochs_run < 50
    assert res.epochs_run == res.best_epoch + 2


def test_gradient_clipping_is_applied(monkeypatch) -> None:
    calls = []
    original = torch.nn.utils.clip_grad_norm_

    def spy(params, max_norm, *a, **kw):
        calls.append(max_norm)
        return original(params, max_norm, *a, **kw)

    monkeypatch.setattr(torch.nn.utils, "clip_grad_norm_", spy)
    model = GoldLSTM(input_size=3, hidden_size=8, num_layers=1)
    cfg = TrainConfig(epochs=1, batch_size=50, max_norm=1e-4)
    res = train_network(model, _toy(), _toy(seed=1), cfg, CPU, seed=0)
    assert calls and set(calls) == {1e-4}
    assert res.history["clipped_share"].iloc[0] == 1.0  # every batch exceeded the tiny norm


def test_staged_search_respects_budget_and_skips_duplicates() -> None:
    from gold_forecast.models.deep_learning.settings import ArchConfig

    default = TrialConfig("lstm", 1, 48, ArchConfig(), TrainConfig())
    stages = {
        "sequence_length": {"sequence_length": [24, 48, 72]},
        "architecture": {"hidden_size": [32, 64], "num_layers": [1, 2]},
    }
    assert len(stage_candidates(default, "regularization", {"dropout": [0.0, 0.3]})) == 2
    seen = []

    class Outcome:
        def __init__(self, cfg, i):
            self.config, self.trial_id = cfg, i
            self.score = abs(cfg.sequence_length - 72) + cfg.arch.hidden_size / 100

    outcomes, best = staged_search(
        default, stages, 5, lambda c, i: seen.append(c.key()) or Outcome(c, i), lambda o: o.score
    )
    assert len(outcomes) == 5 and len(set(seen)) == 5  # 48 not retrained, budget honoured
    assert best.config.sequence_length == 72


# ---------------------------------------------------------------------------
# Pipeline (synthetic project)
# ---------------------------------------------------------------------------


def test_pipeline_outputs_and_selection(dl_trained_project) -> None:
    root, settings, result = dl_trained_project
    reg = result.registry
    assert set(reg["models"]) == {"lstm_1h", "gru_1h", "lstm_4h", "gru_4h"}
    for h in ("1h", "4h"):
        sel = reg["selection"][h]
        assert sel["status"] == "completed" and "lowest validation MAE" in sel["criterion"]
        names = {r["model_name"] for r in sel["ranking"]}
        assert {f"naive_{h}", f"lstm_{h}", f"gru_{h}"} <= names
        assert {f"xgb_direct_{h}", f"xgb_return_{h}"} <= names  # saved XGBoost predictions
    assert set(result.validation_comparison["split"]) == {"validation"}
    for name in reg["models"]:
        assert settings.paths.checkpoint(name.split("_")[0], int(name[-2])).is_file()
        pred = pd.read_parquet(settings.paths.predictions(name, "validation"))
        assert list(pred.columns) == list(PREDICTION_COLUMNS)


def test_comparison_uses_identical_samples_per_horizon(dl_trained_project) -> None:
    _, _, result = dl_trained_project
    for _, g in result.validation_comparison.groupby("horizon"):
        assert g["n"].nunique() == 1


def test_test_split_never_read_and_context_truncated(trained_project, tmp_path) -> None:
    from gold_forecast.models.deep_learning.pipeline import run_dl_training

    src, _, _ = trained_project
    shutil.copytree(src, tmp_path, dirs_exist_ok=True)
    (tmp_path / "data" / "processed" / "splits" / "test.parquet").unlink()
    settings = make_dl_settings(tmp_path, models=("gru",))
    res = run_dl_training(settings, horizons=(1,), tune=False)
    ds = res.registry["dataset"]
    assert ds["context_last_time"] == ds["validation_last_time"]
    assert res.outcomes[0].validation_predictions["split"].eq("validation").all()


def test_reproducible_with_same_seed(trained_project, tmp_path) -> None:
    from gold_forecast.models.deep_learning.pipeline import run_dl_training

    src, _, _ = trained_project
    preds = []
    for k in (1, 2):
        root = tmp_path / f"run{k}"
        shutil.copytree(src, root)
        res = run_dl_training(make_dl_settings(root, models=("lstm",)), horizons=(4,), tune=False)
        preds.append(res.outcomes[0].validation_predictions["predicted_close"].to_numpy())
    np.testing.assert_allclose(preds[0], preds[1], rtol=0, atol=1e-9)


def test_tuning_records_every_trial(trained_project, tmp_path) -> None:
    from gold_forecast.models.deep_learning.pipeline import run_dl_training

    src, _, _ = trained_project
    shutil.copytree(src, tmp_path, dirs_exist_ok=True)
    res = run_dl_training(make_dl_settings(tmp_path, models=("gru",)), horizons=(1,), tune=True)
    trials = res.trials
    assert len(trials) == 2 and set(trials["sequence_length"]) == {6, 8}
    best = trials.loc[trials["validation_relative_mae"].idxmin()]
    assert res.registry["models"]["gru_1h"]["trial_id"] == best["trial_id"]
    assert (tmp_path / "artifacts/metrics/deep_learning/histories/gru_1h_trial01.csv").is_file()


def test_processed_data_not_modified(trained_project, tmp_path) -> None:
    from gold_forecast.models.deep_learning.pipeline import run_dl_training

    src, _, _ = trained_project
    shutil.copytree(src, tmp_path, dirs_exist_ok=True)

    def digest() -> dict[str, str]:
        return {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((tmp_path / "data").rglob("*"))
            if p.is_file()
        }

    before = digest()
    run_dl_training(make_dl_settings(tmp_path, models=("gru",)), horizons=(4,), tune=False)
    assert digest() == before


def test_retrain_refused_after_test_evaluation(dl_trained_project, tmp_path) -> None:
    from gold_forecast.models.deep_learning.pipeline import evaluate_dl, run_dl_training

    root, _, _ = dl_trained_project
    shutil.copytree(root, tmp_path, dirs_exist_ok=True)
    settings = make_dl_settings(tmp_path)
    res = evaluate_dl(settings, "test", make_figures=False)
    assert set(res.comparison["split"]) == {"test"}
    assert settings.paths.test_record.is_file()
    for f in res.predictions:
        assert not validate_prediction_frame(f)
    with pytest.raises(TestDataAccessError):
        run_dl_training(settings, tune=False)
