"""Prediction History: forward forecasts logged by the dashboard and their evaluation."""

from __future__ import annotations

from datetime import UTC, datetime

import streamlit as st

from components import charts, state
from components import formatting as fmt
from gold_forecast.dashboard import history_service as hist

app = state.app_state()
settings = app.settings

st.title("Prediction History")
st.caption(
    "Only **live** forecasts logged by this dashboard *before* their target time "
    "(artifacts/predictions/live). Backtest predictions of the validation / test splits are "
    "never mixed in — see Model Comparison for those."
)

try:
    history = state.history(settings)
except hist.HistoryCorruptedError as exc:
    st.error(
        f"The prediction history file cannot be read and was left untouched: {exc}. "
        "Fix or move artifacts/predictions/live/prediction_history.csv, then reload."
    )
    st.stop()

c1, c2 = st.columns([3, 2])
with c1:
    st.caption(
        "Evaluation matches each forecast to the candle opening at target time − 1h of the "
        "same symbol, timeframe and broker server (exact timestamp only)."
    )
with c2:
    update = st.button(
        "Update actual prices",
        icon=":material/fact_check:",
        disabled=app.candles is None or history.empty,
        help="Fill actual closes from the active dataset for pending forecasts.",
    )
if update and app.candles is not None:
    try:
        summary = hist.refresh_actuals(
            settings.history_path,
            app.candles,
            symbol=settings.symbol,
            timeframe=settings.timeframe,
            broker_server=app.source.broker_server,
            now=datetime.now(UTC),
        )
        msg = (
            f"{summary.evaluated} evaluated, {summary.unavailable} unavailable, "
            f"{summary.invalidated} invalidated, {summary.still_pending} still pending"
        )
        if summary.source_mismatch:
            msg += f", {summary.source_mismatch} skipped (different broker / symbol)"
        st.session_state["hist_msg"] = msg + "."
        st.rerun()
    except hist.HistoryError as exc:
        st.error(str(exc))
if st.session_state.get("hist_msg"):
    st.success(st.session_state["hist_msg"])

if history.empty:
    st.info(
        "No live forecast logged yet. Forecasts are logged from the Price Prediction page when "
        "the data is current and the target time is still in the future."
    )
    st.stop()

metrics = hist.history_metrics(history, settings.zero_tolerance)
cols = st.columns(7)
cols[0].metric("Total", fmt.integer(metrics["total"]))
cols[1].metric("Evaluated", fmt.integer(metrics["evaluated"]))
cols[2].metric("Pending", fmt.integer(metrics["pending"]))
cols[3].metric("Unavailable", fmt.integer(metrics["unavailable"]))
cols[4].metric("MAE (USD)", fmt.number(metrics["mae"], 3))
cols[5].metric("RMSE (USD)", fmt.number(metrics["rmse"], 3))
cols[6].metric(
    "Directional acc.",
    fmt.pct(metrics["directional_accuracy"], 1, ratio=True, sign=False),
    help=f"On {metrics['da_evaluated']} evaluated forecasts with a non-zero move.",
)
if 0 < metrics["evaluated"] < 30:
    st.caption(
        f"Only {metrics['evaluated']} evaluated forecast(s): far too few for a reliable estimate."
    )

c1, c2 = st.columns(2)
with c1:
    st.markdown("**By model**")
    st.dataframe(
        hist.metrics_by(history, ["model_name"], settings.zero_tolerance),
        hide_index=True,
        width="stretch",
    )
with c2:
    st.markdown("**By horizon**")
    st.dataframe(
        hist.metrics_by(history, ["horizon_hours"], settings.zero_tolerance),
        hide_index=True,
        width="stretch",
    )

if metrics["evaluated"]:
    st.plotly_chart(charts.logged_forecasts(history), width="stretch", theme=None)

st.markdown("**All logged forecasts**")
f1, f2 = st.columns(2)
statuses = f1.multiselect(
    "Status", list(hist.STATUSES), default=list(hist.STATUSES), key="hist_status"
)
model_names = sorted(history["model_name"].dropna().unique())
chosen = f2.multiselect("Model", model_names, default=model_names, key="hist_models")
view = history[history["status"].isin(statuses) & history["model_name"].isin(chosen)]
view = view.sort_values("generated_at", ascending=False)
st.dataframe(
    view,
    hide_index=True,
    width="stretch",
    column_order=[
        "status",
        "model_name",
        "horizon_hours",
        "prediction_origin",
        "target_time",
        "current_close",
        "predicted_close",
        "actual_close",
        "error",
        "absolute_error",
        "predicted_return",
        "model_version",
        "broker_server",
        "generated_at",
        "evaluated_at",
        "status_reason",
        "data_source",
        "dataset_version",
        "schema_fingerprint",
        "prediction_id",
    ],
)
st.caption(f"Times are UTC. File: {settings.history_path.name}.")
