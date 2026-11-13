"""Pytest configuration: opt-in MT5 integration tests and shared fixtures.

Integration tests marked ``mt5_live`` need a running, logged-in MetaTrader 5 terminal and
are skipped unless pytest is called with ``--run-mt5``.
"""

from __future__ import annotations

import pytest

from fakes import FakeMT5, make_model_settings


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-mt5",
        action="store_true",
        default=False,
        help="Run integration tests that need a running, logged-in MetaTrader 5 terminal",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-mt5"):
        return
    skip = pytest.mark.skip(reason="needs a real MT5 terminal; run with --run-mt5")
    for item in items:
        if "mt5_live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def fake_mt5() -> FakeMT5:
    return FakeMT5()


# ---------------------------------------------------------------------------
# Model pipeline fixtures (SYNTHETIC TEST DATA only - never used for real reports)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def synthetic_project(tmp_path_factory):
    """A temporary project with a SYNTHETIC processed dataset (step 02b output)."""
    from fakes import make_random_walk_candles
    from gold_forecast.data.dataset import DatasetSettings, build_dataset, save_dataset

    root = tmp_path_factory.mktemp("project")
    candles = make_random_walk_candles(days=120, seed=11)
    built = build_dataset(candles, DatasetSettings(), lookahead=False)
    save_dataset(built, root / "data" / "processed", root / "artifacts" / "reports" / "features")
    return root


@pytest.fixture(scope="session")
def trained_project(synthetic_project, tmp_path_factory):
    """Copy of the synthetic project with the training pipeline already run (tuning on)."""
    import shutil

    from gold_forecast.models.training import run_training

    root = tmp_path_factory.mktemp("trained")
    shutil.copytree(synthetic_project / "data", root / "data")
    settings = make_model_settings(root)
    result = run_training(settings, tune=True)
    return root, settings, result
