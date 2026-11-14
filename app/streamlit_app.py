"""Streamlit dashboard: XAUUSD H1 data, model forecasts (T+1H / T+4H) and model evaluation.

Entry point and navigation only. Pages live in ``app/views/``, presentation helpers in
``app/components/``, and all business logic in ``gold_forecast.dashboard`` (data
sources, model catalogue, forecasting, forecast log, comparison, data refresh).

The dashboard reads ``data/`` and ``artifacts/``; it writes only the forecast log
(``artifacts/predictions/live/``) and, on a manual refresh, ``data/raw`` (step 01,
incremental) and ``data/live``. It never trains a model and never sends a trading order.

Run from the project root (after ``python -m pip install -e ".[dashboard,dl]"``):
    python -m streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import logging

import streamlit as st

from components import sidebar
from components.widgets import inject_css
from gold_forecast.utils.logger import get_logger


def main() -> None:
    """Configure the page, draw the sidebar and run the selected page."""
    st.set_page_config(
        page_title="Gold Price Prediction",
        page_icon=":material/insights:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    get_logger("gold_forecast", logging.INFO)
    inject_css()
    icon = ":material/{}:".format
    pages = [
        st.Page("views/overview.py", title="Overview", icon=icon("dashboard"), default=True),
        st.Page("views/prediction.py", title="Price Prediction", icon=icon("online_prediction")),
        st.Page("views/comparison.py", title="Model Comparison", icon=icon("leaderboard")),
        st.Page("views/historical.py", title="Historical Analysis", icon=icon("candlestick_chart")),
        st.Page("views/history.py", title="Prediction History", icon=icon("history")),
    ]
    page = st.navigation(pages, position="sidebar")
    sidebar.render()
    page.run()


main()
