"""Sidebar: project, data source, freshness, model availability, refresh button."""

from __future__ import annotations

import logging

import streamlit as st

from components import formatting as fmt
from components import state
from components.widgets import freshness_badge
from gold_forecast.dashboard import refresh_service
from gold_forecast.dashboard.model_service import FAMILY_LABELS

logger = logging.getLogger("gold_forecast.dashboard.app")


def render() -> None:
    """Draw the sidebar (called once per rerun from ``streamlit_app.py``)."""
    app = state.app_state()
    settings = app.settings
    with st.sidebar:
        st.markdown(f"### {settings.title}")
        st.caption(f"{settings.symbol} · {settings.timeframe} · research forecasts only")

        st.toggle(
            f"Show {settings.display_timezone} time",
            value=settings.show_local_time,
            key="show_local_time",
            help="Display only: stored timestamps are always UTC.",
        )
        tz = app.local_tz

        st.markdown("**Data**")
        st.caption(app.source.label)
        if app.source.broker_server:
            st.caption(f"Broker server: {app.source.broker_server}")
        st.caption(f"Last closed candle (open): {fmt.ts(app.source.last_candle, tz)}")
        st.caption(f"Last data update: {fmt.ts(app.source.collected_at, tz)}")
        freshness_badge(app.freshness)

        st.markdown("**Models**")
        try:
            model_state = state.models(settings)
            total = len(model_state.checks)
            st.caption(f"{model_state.n_available}/{total} models available")
            choice = st.session_state.get("pred_choice", settings.default_model)
            label = (
                "Best Validation Model"
                if choice == "best_validation"
                else FAMILY_LABELS.get(choice, choice)
            )
            st.caption(f"Selected: {label}")
        except Exception:  # noqa: BLE001 - the sidebar must never take the app down
            logger.exception("Model status failed")
            st.caption("Model status unavailable (see log).")

        st.markdown("**Application**")
        mt5_ok, mt5_msg = refresh_service.mt5_environment()
        st.caption(("MT5: " if mt5_ok else "Read-only mode: ") + mt5_msg)
        if settings.allow_manual_refresh:
            _refresh_button(mt5_ok)
        st.divider()
        st.caption(
            "Research prototype. Forecasts are point estimates of the next H1 closes, "
            "not trading signals or investment advice. No orders are ever sent."
        )


def _refresh_button(mt5_ok: bool) -> None:
    clicked = st.button(
        "Refresh XAUUSD Data",
        icon=":material/sync:",
        width="stretch",
        disabled=not mt5_ok,
        help="Incremental download from MT5, then cleaning and features. Never retrains models.",
    )
    if clicked:
        settings = state.get_settings()
        with st.status("Refreshing XAUUSD data...", expanded=True) as status:
            result = refresh_service.refresh_data(settings, progress=st.write)
            for step in result.steps:
                icon = {"ok": "✅", "failed": "❌"}.get(step.status, "•")
                st.write(f"{icon} **{step.name}** — {step.detail}")
            if result.success:
                state.clear_data_caches()  # only after the new files are committed
                status.update(label=result.message, state="complete", expanded=False)
            else:
                status.update(label=result.message, state="error", expanded=True)
        st.session_state["refresh_message"] = (result.success, result.message)
        if result.success:
            st.rerun()
    message = st.session_state.get("refresh_message")
    if message:
        (st.success if message[0] else st.error)(message[1])
