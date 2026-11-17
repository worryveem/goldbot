"""Streamlit app smoke tests (AppTest) and safety checks of the dashboard code.

The app is started against temporary project roots (``gold_forecast.config.PROJECT_ROOT``
is patched, so every configured relative path resolves inside the temporary folder):
an empty project (no data, no models) and the SYNTHETIC trained project. Every page must
render without an exception; nothing here measures model quality.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app" / "streamlit_app.py"
PAGES = ["views/prediction.py", "views/comparison.py", "views/historical.py", "views/history.py"]


def _fresh_app(monkeypatch, root: Path):
    st = pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    from gold_forecast import config as cfg

    monkeypatch.setattr(cfg, "PROJECT_ROOT", root)
    st.cache_data.clear()
    st.cache_resource.clear()
    return AppTest.from_file(str(APP), default_timeout=240)


def _render_all_pages(at) -> None:
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    for page in PAGES:
        at.switch_page(page)
        at.run()
        assert not at.exception, (page, [e.value for e in at.exception])


def test_app_runs_without_data_or_models(monkeypatch, tmp_path) -> None:
    from gold_forecast.dashboard.refresh_service import mt5_environment

    at = _fresh_app(monkeypatch, tmp_path)
    _render_all_pages(at)
    at.switch_page("views/prediction.py")
    at.run()
    button = next(b for b in at.button if b.label == "Generate Prediction")
    assert button.disabled  # nothing to run: no data, no trained model
    if not mt5_environment()[0]:
        captions = " ".join(c.value for c in at.sidebar.caption)
        assert "Read-only mode" in captions


def test_app_with_synthetic_models_generates_forecast(monkeypatch, tmp_path, dl_trained_project):
    from fakes import make_random_walk_candles
    from gold_forecast.data.cleaning import cleaned_dataset_path
    from gold_forecast.data.storage import write_parquet

    root = tmp_path / "proj"
    shutil.copytree(dl_trained_project[0], root)
    write_parquet(
        make_random_walk_candles(days=120, seed=11),
        cleaned_dataset_path(root / "data" / "interim", "XAUUSD", "H1"),
    )
    at = _fresh_app(monkeypatch, root)
    _render_all_pages(at)
    at.switch_page("views/prediction.py")
    at.run()
    button = next(b for b in at.button if b.label == "Generate Prediction")
    assert not button.disabled
    button.click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    # 2024 synthetic data seen from today: historical forecasts, therefore not logged.
    assert not (root / "artifacts" / "predictions" / "live" / "prediction_history.csv").exists()


def test_dashboard_code_has_no_trading_functions() -> None:
    """No order / position calls and no BUY / SELL controls anywhere in the dashboard."""
    pattern = re.compile(
        r"order_send|order_check|order_calc|positions_get|positions_total|"
        r"TRADE_ACTION|\bBUY\b|\bSELL\b|Execute Trade",
    )
    files = [
        *ROOT.joinpath("app").rglob("*.py"),
        *ROOT.joinpath("src", "gold_forecast", "dashboard").rglob("*.py"),
    ]
    assert files
    hits = [
        f"{p.name}: {m.group(0)}" for p in files for m in pattern.finditer(p.read_text("utf-8"))
    ]
    assert not hits, hits


def test_dashboard_never_accepts_model_paths_from_users() -> None:
    """Models are resolved from the registries only: no file upload / path widgets."""
    pattern = re.compile(r"file_uploader|text_input\(")
    hits = [
        p.name for p in ROOT.joinpath("app").rglob("*.py") if pattern.search(p.read_text("utf-8"))
    ]
    assert not hits, hits


def test_xgboost_direct_is_not_offered_for_forecasting(tmp_path) -> None:
    """Direct close model fails by extrapolation: not a default, not on the prediction page."""
    from fakes import make_dashboard_settings

    with pytest.raises(ValueError, match="default_model"):
        make_dashboard_settings(tmp_path, default_model="xgb_direct")
    text = ROOT.joinpath("app", "views", "prediction.py").read_text("utf-8")
    assert '"xgb_direct"' not in text  # never a selectable family on the prediction page
