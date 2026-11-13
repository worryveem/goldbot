"""Pytest configuration: opt-in MT5 integration tests and shared fixtures.

Integration tests marked ``mt5_live`` need a running, logged-in MetaTrader 5 terminal and
are skipped unless pytest is called with ``--run-mt5``.
"""

from __future__ import annotations

import pytest

from fakes import FakeMT5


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
