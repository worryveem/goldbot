"""Overview: system information, market snapshot (closed candles), model status, chart."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts, state
from components import formatting as fmt
from components.widgets import freshness_badge, freshness_notice, kv_table, section_title
from gold_forecast.dashboard import data_service as ds

RANGES = {"24 hours": 24, "7 days": 24 * 7, "30 days": 24 * 30, "90 days": 24 * 90}

app = state.app_state()
settings = app.settings
tz = app.local_tz
dec = settings.price_decimals

st.title("Overview")
st.caption(
    f"{settings.symbol} {settings.timeframe} forecasting research dashboard. Prices are closes "
    "of **closed** H1 candles from the stored dataset, not a live quote."
)
for note in app.source.notes:
    st.info(note, icon=":material/info:")
freshness_notice(app.freshness)

# --- A. System information + B. Market snapshot --------------------------------------
left, right = st.columns([5, 7], gap="medium")
with left, st.container(border=True):
    section_title("System information")
    quality = ds.load_quality_report(settings)
    record = app.resolution.live_record if app.files.source == ds.SOURCE_LIVE else None
    if record:
        q_status = "PASS" if record.get("quality", {}).get("passed") else "FAIL"
        q_warn = len(record.get("quality", {}).get("warnings", []))
    elif quality:
        q_status = "PASS" if quality.get("passed") else "FAIL"
        q_warn = len(quality.get("warnings", []))
    else:
        q_status, q_warn = "No report", 0
    kv_table(
        [
            ("Project", settings.project_name),
            ("Symbol / timeframe", f"{settings.symbol} / {settings.timeframe}"),
            ("Broker / server", app.source.broker_server or "unknown (no metadata)"),
            ("Data source", app.source.label),
            ("Last closed candle (open time)", fmt.ts(app.source.last_candle, tz)),
            ("Last data update (MT5 download)", fmt.ts(app.source.collected_at, tz)),
            ("Dataset start", fmt.ts(app.source.first_candle, tz)),
            ("Dataset end", fmt.ts(app.source.last_candle, tz)),
            ("Total candles", fmt.integer(app.source.n_candles)),
            ("Data quality", f"{q_status} ({q_warn} warning(s)) — see Historical Analysis"),
        ]
    )
    freshness_badge(app.freshness)

with right, st.container(border=True):
    section_title("Market snapshot — latest closed H1 candle")
    if app.candles is None or len(app.candles) < 2:
        st.warning(app.data_error or "Not enough candles for a snapshot.")
    else:
        last, prev = app.candles.iloc[-1], app.candles.iloc[-2]
        change = float(last["close"] - prev["close"])
        c1, c2, c3 = st.columns(3)
        c1.metric(
            "Last closed price",
            fmt.price(last["close"], dec),
            delta=f"{change:+.{dec}f} ({100 * change / prev['close']:+.3f}%)",
            border=True,
        )
        c2.metric("Previous closed price", fmt.price(prev["close"], dec), border=True)
        c3.metric("Tick volume", fmt.integer(last["tick_volume"]), border=True)
        c4, c5, c6 = st.columns(3)
        c4.metric("Candle high", fmt.price(last["high"], dec), border=True)
        c5.metric("Candle low", fmt.price(last["low"], dec), border=True)
        c6.metric("Candle open", fmt.price(last["open"], dec), border=True)
        st.caption(
            f"Candle opened {fmt.ts(app.candles.index[-1], tz)}, closed "
            f"{fmt.ts(app.candles.index[-1] + pd.Timedelta(hours=1), tz)}. Change vs the previous "
            "stored candle (which may be before a market closure)."
        )

# --- C. Model status -----------------------------------------------------------------
with st.container(border=True):
    section_title("Model status")
    try:
        model_state = state.models(settings)
        best = {b.model_name for b in model_state.best.values()}
        rows = []
        for name, check in model_state.checks.items():
            rows.append(
                {
                    "Model": check.entry.label,
                    "Status": str(check.status),
                    "Selected on validation": "✓" if name in best else "",
                    "Version": check.version or "—",
                    "Trained (UTC)": check.trained_at or "—",
                    "Detail": check.reason,
                }
            )
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption(
            "Available = model file loaded and verified (hash, feature schema, architecture). "
            "Version = content hash of the artifact. Selection uses validation MAE only."
        )
    except Exception as exc:  # noqa: BLE001 - keep the page usable
        st.error(f"Model status could not be computed ({type(exc).__name__}).")

# --- D. Price chart ------------------------------------------------------------------
with st.container(border=True):
    section_title("XAUUSD H1 price")
    if app.candles is None:
        st.info(app.data_error or "No data.")
    else:
        choice = st.segmented_control(
            "Range",
            [*RANGES, "Custom"],
            default="7 days",
            key="ov_range",
            label_visibility="collapsed",
        )
        end = app.candles.index[-1]
        if choice == "Custom":
            first = app.candles.index[0].date()
            picked = st.date_input(
                "Date range (UTC)",
                value=(end.date() - pd.Timedelta(days=14), end.date()),
                min_value=first,
                max_value=end.date(),
                key="ov_custom",
            )
            if isinstance(picked, tuple) and len(picked) == 2:
                start_d, end_d = (pd.Timestamp(d, tz="UTC") for d in picked)
                view = app.candles.loc[start_d : end_d + pd.Timedelta(hours=23)]
            else:
                view = app.candles.iloc[0:0]
        else:
            view = ds.window(app.candles, end=end, hours=RANGES.get(choice or "7 days", 168))
        shown, agg = charts.aggregate_ohlc(view, settings.max_candles)
        if shown.empty:
            st.info("No candles in this range.")
        else:
            st.plotly_chart(charts.candlestick(shown, height=460), width="stretch", theme=None)
            note = f"{len(view):,} real H1 candles in range (UTC axis); closures appear as gaps."
            if agg:
                note += f" Displayed as {agg} OHLC aggregates of those candles."
            st.caption(note)
