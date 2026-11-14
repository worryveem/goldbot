"""AI Price Prediction: choose a model and horizon, generate a T+1H / T+4H forecast."""

from __future__ import annotations

import json
import logging

import pandas as pd
import streamlit as st

from components import charts, state
from components import formatting as fmt
from components.widgets import freshness_badge, freshness_notice, kv_table, status_badge
from gold_forecast.dashboard import data_service as ds
from gold_forecast.dashboard import history_service as hist
from gold_forecast.dashboard import model_service as ms
from gold_forecast.dashboard import prediction_service as ps

logger = logging.getLogger("gold_forecast.dashboard.app")

UI_CHOICES = ["best_validation", "xgboost", "lstm", "gru", "naive"]
UI_LABELS = {
    "best_validation": "Best Validation Model",
    "xgboost": "XGBoost",
    "lstm": "LSTM",
    "gru": "GRU",
    "naive": "Naive Baseline",
}
XGB_VARIANTS = {"xgb_return": "Return model", "xgb_direct": "Direct close model"}
HORIZON_OPTIONS = {"1H": [1], "4H": [4], "Both": [1, 4]}

app = state.app_state()
settings = app.settings
tz = app.local_tz
dec = settings.price_decimals

st.title("AI Price Prediction")
st.caption(
    "Forecast of the XAUUSD H1 close at T+1H / T+4H from the latest **closed** candle, using "
    "the trained models as they are (no retraining). Research output, not a trading signal."
)

try:
    model_state = state.models(settings)
except Exception:  # noqa: BLE001
    logger.exception("Model catalogue failed")
    st.error("The model registries could not be read. Check the logs and artifacts/models/.")
    st.stop()

# --- A/B. Model and horizon ----------------------------------------------------------
default = settings.default_model
default_ui = "xgboost" if default.startswith("xgb_") else default
with st.container(border=True):
    c1, c2 = st.columns([3, 2], gap="medium")
    with c1:
        ui_choice = st.radio(
            "Model",
            UI_CHOICES,
            index=UI_CHOICES.index(default_ui),
            format_func=UI_LABELS.get,
            horizontal=True,
            key="pred_ui_choice",
        )
        choice = ui_choice
        if ui_choice == "xgboost":
            variant = st.segmented_control(
                "XGBoost variant",
                list(XGB_VARIANTS),
                default=default if default in XGB_VARIANTS else "xgb_return",
                format_func=XGB_VARIANTS.get,
                required=True,
                key="pred_xgb_variant",
            )
            choice = variant or "xgb_return"
            st.caption(
                "Return model: predicts the future return, close = current close × (1 + return). "
                "Direct model: predicts the close itself; it fails on validation by "
                "extrapolating outside the training price range (MAE ≈ 500 USD) and is shown "
                "for transparency only."
            )
    with c2:
        default_h = {"both": "Both", "1": "1H", "4": "4H"}.get(settings.default_horizon, "Both")
        h_label = st.segmented_control(
            "Forecast horizon",
            list(HORIZON_OPTIONS),
            default=default_h,
            required=True,
            key="pred_horizon",
        )
        horizons = [h for h in HORIZON_OPTIONS[h_label or "Both"] if h in settings.horizons]
    st.session_state["pred_choice"] = choice

    # Model resolved per horizon (each horizon has its own model / checkpoint).
    names: list[str] = []
    for h in horizons:
        name = ms.resolve_choice(choice, h, model_state.best)
        cols = st.columns([2, 2, 5])
        if name is None:
            cols[0].markdown(f"**{h}H** → no validation selection recorded")
            continue
        check = model_state.checks[name]
        cols[0].markdown(f"**{h}H** → {check.entry.label}")
        with cols[1]:
            status_badge(check.status)
        detail = check.reason if not check.available else f"version {check.version}"
        if choice == "best_validation" and h in model_state.best:
            b = model_state.best[h]
            detail += (
                f" · selected on validation ({b.criterion}; MAE {fmt.number(b.validation_mae)}"
                f" on {fmt.integer(b.n_common)} common samples, {b.source.replace('_', ' ')})"
            )
        cols[2].caption(detail)
        if check.available:
            names.append(name)

# --- Data validity -------------------------------------------------------------------
with st.container(border=True):
    c1, c2, c3 = st.columns(3)
    c1.markdown("**Latest closed candle (open)**")
    c1.write(fmt.ts(app.source.last_candle, tz))
    c2.markdown("**Prediction origin (candle close)**")
    c2.write(fmt.ts(app.freshness.last_candle_close, tz))
    with c3:
        st.markdown("**Data freshness**")
        freshness_badge(app.freshness)
    st.caption(
        f"Market state now: {ds.MARKET_STATE_LABELS.get(app.freshness.market_now, '?')} "
        "(configured schedule, not confirmed by the broker; holidays unknown)."
    )
    freshness_notice(
        app.freshness,
        context="Forecasts from this data are historical: shown, but never logged as live.",
    )

can_run = bool(names) and app.candles is not None
if not names:
    st.warning("No available model for this selection — see the status above.")
clicked = st.button(
    "Generate Prediction", type="primary", icon=":material/bolt:", disabled=not can_run
)

# --- C. Generate ---------------------------------------------------------------------
if clicked:
    with st.status("Generating prediction...", expanded=True) as status:
        try:
            st.write(f"1. Loading the inference-ready dataset ({app.files.label})")
            frame = state.frame(app.files.inference_ready)
            last = frame.index[-1]
            st.write(
                f"2. Latest feature-complete closed candle: {fmt.ts(last)} → prediction origin "
                f"{fmt.ts(last + pd.Timedelta(hours=1))}"
            )
            st.write(f"3. Data freshness: {app.freshness.label}")
            st.write(
                "4–9. Models are loaded from the registry (cached), then the feature schema, "
                "feature order, sequence window and train-fitted scalers are verified"
            )
            ctx = ps.ForecastContext(
                settings=settings,
                entries=model_state.entries,
                checks=model_state.checks,
                inference_frame=frame,
                loader=model_state.loader,
                data_source=app.files.source,
                broker_server=app.source.broker_server,
                schema_fingerprint=getattr(model_state.schema, "fingerprint", None),
                selected_on_validation=frozenset(b.model_name for b in model_state.best.values()),
            )
            results = ps.generate_forecasts(ctx, names)
            st.write("10–12. Inference done; returns converted to closes; values checked")
            log_msg = None
            if settings.save_history:
                try:
                    log = hist.append_forecasts(settings.history_path, results)
                    log_msg = (
                        f"Prediction log: {len(log.added)} added, {len(log.duplicates)} already "
                        f"logged, {len(log.rejected)} not logged"
                        + (f" ({log.rejected[0][1]})" if log.rejected else "")
                        + "."
                    )
                except hist.HistoryError as exc:
                    log_msg = f"Forecast NOT logged: {exc}"
            st.write(f"13. {log_msg or 'History logging disabled in configs/dashboard.yaml.'}")
            st.session_state["pred_results"] = results
            st.session_state["pred_log_msg"] = log_msg
            ok = any(r.has_value for r in results)
            status.update(
                label="Prediction generated" if ok else "No forecast could be stated",
                state="complete" if ok else "error",
                expanded=False,
            )
        except ds.DataUnavailableError as exc:
            status.update(label="No inference data", state="error")
            st.error(str(exc))
        except Exception as exc:  # noqa: BLE001 - shown as a failed run, logged with traceback
            logger.exception("Prediction run failed")
            status.update(label="Prediction failed", state="error")
            st.error(f"Prediction failed ({type(exc).__name__}). Details are in the server log.")

# --- D. Output -----------------------------------------------------------------------
results: list[ps.ForecastResult] = st.session_state.get("pred_results", [])
if results:
    st.subheader("Forecast")
    log_msg = st.session_state.get("pred_log_msg")
    if log_msg:
        st.caption(log_msg)
    cols = st.columns(len(results), gap="medium")
    for col, r in zip(cols, results, strict=True):
        with col, st.container(border=True):
            st.markdown(f"**{r.model_label} · {r.horizon_hours}H**")
            color = {"ok": "blue", "target_time_passed": "orange"}.get(r.status, "red")
            st.badge(r.status_label, color=color)
            if r.has_value:
                m1, m2 = st.columns(2)
                m1.metric(
                    "Predicted close",
                    fmt.price(r.predicted_close, dec),
                    delta=(
                        f"{fmt.signed(r.predicted_change, dec)} ({fmt.pct(r.predicted_change_pct)})"
                    ),
                    delta_color="off",
                    border=True,
                )
                m2.metric("Current close", fmt.price(r.current_close, dec), border=True)
            else:
                st.warning(r.note or "No forecast.")
            kv_table(
                [
                    ("Symbol / broker", f"{r.symbol} / {r.broker_server or 'unknown'}"),
                    ("Model / version", f"{r.model_name} / {r.model_version or '—'}"),
                    ("Selected on validation", "yes" if r.is_selected_on_validation else "no"),
                    ("Prediction origin", fmt.ts(r.prediction_origin, tz)),
                    ("Target time", fmt.ts(r.target_time, tz)),
                    ("Predicted change", fmt.signed(r.predicted_change, dec)),
                    ("Predicted change (%)", fmt.pct(r.predicted_change_pct)),
                    ("Predicted return", fmt.pct(r.predicted_return, 4, ratio=True)),
                    (
                        "Input window",
                        f"{r.sequence_length} bars"
                        if r.sequence_length
                        else "latest feature vector",
                    ),
                    ("Data source", r.dataset_version or "—"),
                    ("Generated at", fmt.ts(r.generated_at, tz)),
                ]
            )
            if r.has_value and r.note and not r.is_live:
                st.caption(r.note)
    st.info(ps.POINT_FORECAST_NOTE, icon=":material/info:")

    # --- F. Chart ----------------------------------------------------------------------
    if app.candles is not None:
        last_open = results[0].last_candle_open
        close = app.candles["close"]
        if last_open is not None:
            close = close.loc[:last_open]
        close = close.iloc[-settings.default_candles :]
        st.plotly_chart(charts.forecast_chart(close, results), width="stretch", theme=None)
        st.caption(
            "Gold line: actual closes plotted at candle close time. Markers: point forecasts at "
            "their target times (blue = live, gray = historical). The dashed lines only connect "
            "the last close to each forecast to show direction — the models do **not** "
            "predict the path between these points."
        )
    with st.expander("Forecast JSON"):
        st.code(json.dumps([r.to_dict() for r in results], indent=2), language="json")
