"""Checks that the project skeleton, configuration and package imports are valid."""

from __future__ import annotations

import ast
import importlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from gold_forecast import config as cfg

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_DIRS = [
    "configs",
    "data/raw",
    "data/interim",
    "data/processed",
    "data/signals",
    "notebooks",
    "src/gold_forecast",
    "scripts",
    "tests",
    "artifacts/models",
    "artifacts/metrics",
    "artifacts/figures",
    "artifacts/reports",
    "artifacts/predictions",
    "app",
    "docs",
]

REQUIRED_FILES = [
    "README.md",
    ".gitignore",
    ".env.example",
    "pyproject.toml",
    "configs/base.yaml",
    "configs/models.yaml",
    "configs/features.yaml",
    "configs/deep_learning.yaml",
    "configs/dashboard.yaml",
    "configs/walk_forward.yaml",
    "configs/market_data.yaml",
    "configs/strategy.yaml",
    "configs/notify.yaml",
    "docs/architecture.md",
    "docs/walk_forward_validation.md",
    "docs/dashboard.md",
    "app/streamlit_app.py",
]

# Modules that must be importable with only the core dependencies installed.
CORE_MODULES = [
    "gold_forecast",
    "gold_forecast.config",
    "gold_forecast.data.mt5_client",
    "gold_forecast.data.quality",
    "gold_forecast.data.storage",
    "gold_forecast.data.collect",
    "gold_forecast.data.cleaning",
    "gold_forecast.analysis.statistics",
    "gold_forecast.analysis.eda",
    "gold_forecast.analysis.visualization",
    "gold_forecast.data.targets",
    "gold_forecast.data.splits",
    "gold_forecast.data.dataset",
    "gold_forecast.data.preprocessing",
    "gold_forecast.features.base",
    "gold_forecast.features.price_action",
    "gold_forecast.features.indicators",
    "gold_forecast.features.lag_features",
    "gold_forecast.features.rolling_features",
    "gold_forecast.features.time_features",
    "gold_forecast.features.build_features",
    "gold_forecast.models.baseline",
    "gold_forecast.models.xgboost_model",
    "gold_forecast.models.inputs",
    "gold_forecast.models.registry",
    "gold_forecast.models.tuning",
    "gold_forecast.models.training",
    "gold_forecast.models.inference",
    "gold_forecast.models.deep_learning",
    "gold_forecast.models.deep_learning.settings",
    "gold_forecast.models.deep_learning.dataset",
    "gold_forecast.models.deep_learning.checkpoints",
    "gold_forecast.evaluation.metrics",
    "gold_forecast.evaluation.compare",
    "gold_forecast.evaluation.evaluate",
    "gold_forecast.evaluation.visualization",
    "gold_forecast.evaluation.compare_dl",
    "gold_forecast.utils.logger",
    "gold_forecast.dashboard",
    "gold_forecast.dashboard.settings",
    "gold_forecast.dashboard.data_service",
    "gold_forecast.dashboard.model_service",
    "gold_forecast.dashboard.prediction_service",
    "gold_forecast.dashboard.history_service",
    "gold_forecast.dashboard.comparison_service",
    "gold_forecast.dashboard.refresh_service",
    "gold_forecast.walk_forward",
    "gold_forecast.walk_forward.config",
    "gold_forecast.walk_forward.fold_generator",
    "gold_forecast.walk_forward.data_preparation",
    "gold_forecast.walk_forward.model_factory",
    "gold_forecast.walk_forward.metrics",
    "gold_forecast.walk_forward.statistical_tests",
    "gold_forecast.walk_forward.decision_rules",
    "gold_forecast.walk_forward.optimizer",
    "gold_forecast.walk_forward.runner",
    "gold_forecast.walk_forward.visualization",
    "gold_forecast.walk_forward.report",
    "gold_forecast.market_data",
    "gold_forecast.market_data.models",
    "gold_forecast.market_data.timeframes",
    "gold_forecast.market_data.validation",
    "gold_forecast.market_data.atr",
    "gold_forecast.market_data.adapters",
    "gold_forecast.market_data.settings",
    "gold_forecast.market_data.service",
    "gold_forecast.market_data.manifest",
    "gold_forecast.strategy",
    "gold_forecast.strategy.swing",
    "gold_forecast.strategy.swing.models",
    "gold_forecast.strategy.swing.settings",
    "gold_forecast.strategy.swing.zigzag",
    "gold_forecast.strategy.swing.equality",
    "gold_forecast.strategy.swing.snapshot",
    "gold_forecast.strategy.swing.engine",
    "gold_forecast.strategy.dow",
    "gold_forecast.strategy.dow.models",
    "gold_forecast.strategy.dow.settings",
    "gold_forecast.strategy.dow.classifier",
    "gold_forecast.strategy.dow.reaction",
    "gold_forecast.strategy.dow.fsm",
    "gold_forecast.strategy.dow.snapshot",
    "gold_forecast.strategy.dow.engine",
    "gold_forecast.strategy.trendline",
    "gold_forecast.strategy.trendline.models",
    "gold_forecast.strategy.trendline.settings",
    "gold_forecast.strategy.trendline.geometry",
    "gold_forecast.strategy.trendline.machine",
    "gold_forecast.strategy.trendline.snapshot",
    "gold_forecast.strategy.trendline.engine",
    "gold_forecast.strategy.trendline.filters",
    "gold_forecast.strategy.entry",
    "gold_forecast.strategy.entry.models",
    "gold_forecast.strategy.entry.settings",
    "gold_forecast.strategy.entry.zones",
    "gold_forecast.strategy.entry.eligibility",
    "gold_forecast.strategy.entry.sources",
    "gold_forecast.strategy.entry.machine",
    "gold_forecast.strategy.entry.engine",
    "gold_forecast.strategy.entry.touch",
    "gold_forecast.strategy.entry.snapshot",
    "gold_forecast.strategy.risk",
    "gold_forecast.strategy.risk.settings",
    "gold_forecast.strategy.risk.models",
    "gold_forecast.strategy.risk.pricing",
    "gold_forecast.strategy.risk.levels",
    "gold_forecast.strategy.risk.pre_entry",
    "gold_forecast.strategy.risk.engine",
    "gold_forecast.strategy.risk.leverage",
    "gold_forecast.signals",
    "gold_forecast.signals.settings",
    "gold_forecast.signals.models",
    "gold_forecast.signals.engine",
    "gold_forecast.signals.store",
    "gold_forecast.notify",
    "gold_forecast.notify.settings",
    "gold_forecast.notify.models",
    "gold_forecast.notify.eligibility",
    "gold_forecast.notify.formatter",
    "gold_forecast.notify.transport",
    "gold_forecast.notify.store",
    "gold_forecast.notify.service",
    "gold_forecast.backtest",
    "gold_forecast.backtest.settings",
    "gold_forecast.backtest.simulator",
    "gold_forecast.backtest.metrics",
    "gold_forecast.backtest.engine",
    "gold_forecast.runtime",
    "gold_forecast.runtime.files",
    "gold_forecast.runtime.registry",
    "gold_forecast.runtime.heartbeat",
    "gold_forecast.runtime.supervisor",
    "gold_forecast.runtime.provisioning",
    "gold_forecast.runtime.management_settings",
    "gold_forecast.management",
    "gold_forecast.management.status",
    "gold_forecast.management.validation",
    "gold_forecast.management.api",
    "gold_forecast.management.server",
]


@pytest.mark.parametrize("rel_path", REQUIRED_DIRS)
def test_required_directory_exists(rel_path: str) -> None:
    assert (ROOT / rel_path).is_dir(), f"Missing directory: {rel_path}"


@pytest.mark.parametrize("rel_path", REQUIRED_FILES)
def test_required_file_exists(rel_path: str) -> None:
    assert (ROOT / rel_path).is_file(), f"Missing file: {rel_path}"


@pytest.mark.parametrize("module_name", CORE_MODULES)
def test_core_module_imports(module_name: str) -> None:
    importlib.import_module(module_name)


def test_every_python_file_has_module_docstring() -> None:
    py_files = [
        *ROOT.joinpath("src").rglob("*.py"),
        *ROOT.joinpath("scripts").glob("*.py"),
        *ROOT.joinpath("app").rglob("*.py"),
    ]
    assert py_files
    missing = [
        str(p.relative_to(ROOT))
        for p in py_files
        if not ast.get_docstring(ast.parse(p.read_text(encoding="utf-8")))
    ]
    assert not missing, f"Files without module docstring: {missing}"


def test_project_root_detection() -> None:
    assert cfg.PROJECT_ROOT == ROOT


def test_base_config_values() -> None:
    config = cfg.load_config()
    assert config["data"]["symbol"] == "XAUUSD"
    assert config["data"]["timeframe"] == "H1"
    assert config["data"]["timezone"] == "UTC"
    assert config["data"]["start_date"] == "2020-01-01"
    assert config["target"]["horizons_hours"] == [1, 4]
    assert config["project"]["random_seed"] == 42


def test_split_config_is_consistent() -> None:
    split = cfg.load_config()["split"]
    total = split["train_ratio"] + split["validation_ratio"] + split["test_ratio"]
    assert total == pytest.approx(1.0)
    max_horizon = max(cfg.load_config()["target"]["horizons_hours"])
    assert split["purge_gap_hours"] >= max_horizon


def test_model_config_sections() -> None:
    models = cfg.load_model_config()
    assert {"training", "baseline", "xgboost", "evaluation"} <= models.keys()
    assert not {"recurrent", "lstm", "gru"} & models.keys()  # single source: deep_learning.yaml


def test_deep_learning_config_sections() -> None:
    dl = cfg.load_dl_config()["deep_learning"]
    assert {"sequence", "scaling", "training", "lstm", "gru", "tuning"} <= dl.keys()
    assert "seed" not in dl and "horizons" not in dl  # come from base.yaml


# Torch-free modules must import even when torch is missing (optional `dl` extra).
TORCH_FREE_MODULES = [
    "gold_forecast.models.deep_learning.settings",
    "gold_forecast.models.deep_learning.dataset",
    "gold_forecast.models.deep_learning.checkpoints",
    "gold_forecast.evaluation.compare_dl",
    # Dashboard services: the app must start (XGBoost / data pages) without torch or streamlit.
    "gold_forecast.dashboard.settings",
    "gold_forecast.dashboard.data_service",
    "gold_forecast.dashboard.model_service",
    "gold_forecast.dashboard.prediction_service",
    "gold_forecast.dashboard.history_service",
    "gold_forecast.dashboard.comparison_service",
    "gold_forecast.dashboard.refresh_service",
    # Walk-forward: torch is imported only inside the recurrent fit function.
    "gold_forecast.walk_forward",
    "gold_forecast.walk_forward.config",
    "gold_forecast.walk_forward.fold_generator",
    "gold_forecast.walk_forward.data_preparation",
    "gold_forecast.walk_forward.model_factory",
    "gold_forecast.walk_forward.metrics",
    "gold_forecast.walk_forward.statistical_tests",
    "gold_forecast.walk_forward.decision_rules",
    "gold_forecast.walk_forward.optimizer",
    "gold_forecast.walk_forward.runner",
    "gold_forecast.walk_forward.visualization",
    "gold_forecast.walk_forward.report",
]


def test_torch_free_modules_import_without_torch() -> None:
    import subprocess
    import sys

    code = "; ".join(
        ["import sys", "sys.modules['torch'] = None", "sys.modules['streamlit'] = None"]
    )
    code += "".join(f"; import {m}" for m in TORCH_FREE_MODULES)
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_paths_resolve_inside_project() -> None:
    config = cfg.load_config()
    for key in config["paths"]:
        path = cfg.get_path(config, key)
        assert path.is_absolute()
        assert ROOT in path.parents


def test_resolve_date_range_open_end_uses_now_utc() -> None:
    config = cfg.load_config()
    now = datetime(2024, 6, 1, 12, 0, tzinfo=UTC)
    start, end = cfg.resolve_date_range(config, now=now)
    assert start == datetime(2020, 1, 1, tzinfo=UTC)
    assert end == now
    assert start.tzinfo is not None and end.tzinfo is not None


def test_resolve_date_range_rejects_inverted_range() -> None:
    config = {"data": {"start_date": "2024-01-01", "end_date": "2023-01-01"}}
    with pytest.raises(ValueError):
        cfg.resolve_date_range(config)


def test_env_example_contains_no_values_for_secrets() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    secrets = {"MT5_LOGIN", "MT5_PASSWORD", "MT5_SERVER"}
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key.strip() in secrets:
            assert value.strip() == "", f"{key} must be empty in .env.example"
