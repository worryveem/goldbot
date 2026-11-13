"""Unit tests for analysis.visualization (SYNTHETIC TEST DATA only).

Checks that every chart renders, has a title, never modifies its inputs, and that the
batch writer produces the expected files.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from fakes import make_random_walk_candles
from gold_forecast.analysis import visualization as viz
from gold_forecast.analysis.eda import EdaSettings, run_eda
from gold_forecast.data.cleaning import detect_return_outliers


@pytest.fixture(scope="module")
def eda_inputs() -> dict:
    df = make_random_walk_candles(days=28)
    result = run_eda(df, EdaSettings(rolling_windows=(24, 48), acf_max_lag_hours=12))
    return {"df": df, "eda": result, "outliers": detect_return_outliers(df)}


def chart_calls(inp: dict) -> dict:
    df, eda, out = inp["df"], inp["eda"], inp["outliers"]
    t = eda.tables
    return {
        "price_history": lambda: viz.plot_price_history(df),
        "candlestick_static": lambda: viz.plot_candlestick_static(df, 60),
        "price_distribution": lambda: viz.plot_price_distribution(df),
        "return_distribution": lambda: viz.plot_return_distribution(eda.features["return"]),
        "returns_over_time": lambda: viz.plot_returns_over_time(eda.features["return"]),
        "rolling_volatility": lambda: viz.plot_rolling_volatility(
            {24: t["rolling_volatility_24"], 48: t["rolling_volatility_48"]}
        ),
        "monthly_volatility": lambda: viz.plot_monthly_volatility(t["monthly_volatility"]),
        "heatmap": lambda: viz.plot_hour_weekday_heatmap(t["hour_weekday_abs_return"]),
        "correlation": lambda: viz.plot_correlation_heatmap(t["correlation_pearson"]),
        "outliers": lambda: viz.plot_outliers(df, out),
        "hourly_profile": lambda: viz.plot_hourly_profile(t["hourly_profile"]),
        "weekday_profile": lambda: viz.plot_weekday_profile(t["weekday_profile"]),
        "autocorrelation": lambda: viz.plot_autocorrelation(t["acf_return"], t["acf_abs_return"]),
        "yearly_range": lambda: viz.plot_yearly_range(t["yearly_summary"], df.index[-1]),
    }


CHARTS = [
    "price_history",
    "candlestick_static",
    "price_distribution",
    "return_distribution",
    "returns_over_time",
    "rolling_volatility",
    "monthly_volatility",
    "heatmap",
    "correlation",
    "outliers",
    "hourly_profile",
    "weekday_profile",
    "autocorrelation",
    "yearly_range",
]


def test_chart_list_matches_calls(eda_inputs: dict) -> None:
    assert list(chart_calls(eda_inputs)) == CHARTS


def snapshot(inp: dict) -> dict:
    t = inp["eda"].tables
    return {
        "df": inp["df"].copy(deep=True),
        "features": inp["eda"].features.copy(deep=True),
        "outliers": inp["outliers"].copy(deep=True),
        **{name: table.copy(deep=True) for name, table in t.items()},
    }


@pytest.mark.parametrize("name", CHARTS)
def test_chart_renders_with_title_and_keeps_inputs(eda_inputs: dict, name: str) -> None:
    from matplotlib.figure import Figure

    before = snapshot(eda_inputs)
    fig = chart_calls(eda_inputs)[name]()
    after = snapshot(eda_inputs)

    assert isinstance(fig, Figure)
    assert fig._suptitle is not None and fig._suptitle.get_text()
    for key, frame in before.items():
        pd.testing.assert_frame_equal(after[key], frame, obj=key)


def test_plotly_candlestick_window_and_rangebreaks(eda_inputs: dict) -> None:
    df = eda_inputs["df"]
    before = df.copy(deep=True)
    fig = viz.plot_candlestick(df, n_bars=50)
    pd.testing.assert_frame_equal(df, before)
    assert len(fig.data[0].x) == 50
    assert fig.layout.xaxis.rangebreaks  # missing hours collapsed, not invented
    assert "XAUUSD" in fig.layout.title.text


def test_generate_eda_figures_writes_all_files(eda_inputs: dict, tmp_path: Path) -> None:
    eda = eda_inputs["eda"]
    paths = viz.generate_eda_figures(
        eda_inputs["df"],
        eda.tables,
        eda.features,
        eda_inputs["outliers"],
        tmp_path,
        candlestick_bars=40,
        dpi=60,
    )
    pngs = [p for p in paths if p.suffix == ".png"]
    assert len(pngs) >= 10
    assert any(p.suffix == ".html" for p in paths)
    for p in paths:
        assert p.is_file() and p.stat().st_size > 1000
    assert pngs[0].read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
