"""Streamlit dashboard for exploring data, forecasts and model metrics.

Planned pages:
    - Historical XAUUSD H1 price chart (Plotly).
    - Actual vs. predicted close for T+1H and T+4H per model.
    - Metrics table (MAE, RMSE, ...) comparing models against the baseline.

This dashboard is for research visualisation only - it does NOT produce trading signals.

STATUS: PLACEHOLDER - shows the active configuration and a "not implemented" notice.

Run:
    streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import streamlit as st

from gold_forecast.config import load_config


def main() -> None:
    st.set_page_config(page_title="Gold Price Prediction", layout="wide")
    st.title("Gold Price Prediction - XAUUSD H1")

    config = load_config()
    st.subheader("Active configuration")
    st.json({"data": config["data"], "target": config["target"], "split": config["split"]})

    st.info(
        "No data or model results yet. Charts and metrics will appear here once the "
        "data collection, training and evaluation steps are implemented."
    )


main()
