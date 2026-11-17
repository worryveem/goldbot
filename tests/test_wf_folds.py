"""Walk-forward fold schedule: expanding order, config fidelity, no overlap, config guards."""

from __future__ import annotations

import copy

import pandas as pd
import pytest

from gold_forecast.config import load_walk_forward_config
from gold_forecast.walk_forward.config import WalkForwardConfigError, WalkForwardSettings
from gold_forecast.walk_forward.fold_generator import (
    FoldSpec,
    generate_folds,
    month_start,
    validate_folds,
)
from wf_fixtures import small_settings

UTC = "UTC"


@pytest.fixture(scope="module")
def project_settings() -> WalkForwardSettings:
    return WalkForwardSettings.from_config(load_walk_forward_config())


def test_project_schedule_matches_config(project_settings: WalkForwardSettings) -> None:
    folds = generate_folds(project_settings)
    cfg = load_walk_forward_config()["walk_forward"]
    assert len(folds) == len(cfg["test_start_months"]) == 14
    for fold, month in zip(folds, cfg["test_start_months"], strict=True):
        assert fold.test_start == pd.Timestamp(f"{month}-01", tz=UTC)
        assert fold.test_end == fold.test_start + pd.DateOffset(months=2)
    assert folds[0].label == "2022 Jan-Feb"
    assert folds[-1].test_end <= project_settings.evaluation_end


def test_expanding_window_order(project_settings: WalkForwardSettings) -> None:
    folds = generate_folds(project_settings)
    assert {f.train_start for f in folds} == {pd.Timestamp("2020-01-01", tz=UTC)}
    ends = [f.history_end for f in folds]
    assert ends == sorted(ends) and len(set(ends)) == len(ends)
    starts = [f.test_start for f in folds]
    assert starts == sorted(starts)


def test_no_overlap_between_history_and_test(project_settings: WalkForwardSettings) -> None:
    for f in generate_folds(project_settings):
        assert f.history_end < f.test_start
        assert f.gru_train_end < f.internal_validation_start < f.internal_validation_end
        assert f.internal_validation_end <= f.test_start - pd.Timedelta(hours=4)
        assert f.test_start - f.history_end >= pd.Timedelta(hours=4)


def test_validate_folds_reports_problems() -> None:
    purge = pd.Timedelta(hours=4)
    t = lambda s: pd.Timestamp(s, tz=UTC)  # noqa: E731
    a = FoldSpec(1, t("2020-01-01"), t("2021-01-01"), t("2021-03-01"), t("2021-05-01"), purge)
    overlapping = FoldSpec(
        2, t("2020-01-01"), t("2021-02-01"), t("2021-04-01"), t("2021-06-01"), purge
    )
    errors = validate_folds([a, overlapping], t("2021-01-01"), t("2022-01-01"))
    assert any("overlaps" in e for e in errors)
    late = FoldSpec(1, t("2020-01-01"), t("2021-09-01"), t("2021-11-01"), t("2022-01-02"), purge)
    assert any(
        "evaluation_end" in e for e in validate_folds([late], t("2021-01-01"), t("2022-01-01"))
    )


def test_month_start_refuses_mid_month() -> None:
    assert month_start("2022-05") == pd.Timestamp("2022-05-01", tz=UTC)
    with pytest.raises(ValueError):
        month_start("2022-05-15")


def test_schedule_is_not_reordered_or_replaced() -> None:
    with pytest.raises(ValueError, match="Invalid fold schedule"):
        generate_folds(small_settings(test_start_months=("2020-07", "2020-05")))


def _cfg() -> dict:
    return copy.deepcopy(load_walk_forward_config())


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("hyperparameters", "allow_tuning_during_wf"), True),
        (("output", "overwrite_existing_models"), True),
        (("output", "update_dashboard_registry"), True),
        (("type",), "rolling"),
        (("purge_hours",), 2),
        (("primary_candidate", "fallback"), "lstm"),
        (("statistical_test", "hac_lags"), 1),
        (("decision_rules", "lock_rules_before_run"), False),
        (("optimization", "use_final_holdout"), True),
        (("random_seed",), 7),
    ],
)
def test_config_guards_refuse_protocol_violations(path: tuple[str, ...], value: object) -> None:
    cfg = _cfg()
    node = cfg["walk_forward"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(WalkForwardConfigError):
        WalkForwardSettings.from_config(cfg)


def test_protocol_dict_excludes_runtime_options(project_settings: WalkForwardSettings) -> None:
    proto = project_settings.protocol_dict()
    assert "gru_device" not in proto and "output_root" not in proto
    assert proto["hyperparameter_mode"] == "fixed"
