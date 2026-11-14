"""Historical Analysis: candlesticks with step-02b indicators, statistics, data quality."""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st

from components import charts, state
from components import formatting as fmt
from components.widgets import kv_table, section_title
from gold_forecast.dashboard import data_service as ds

RANGES = {"7 days": 24 * 7, "30 days": 24 * 30, "90 days": 24 * 90, "1 year": 24 * 365}
OVERLAYS = {"EMA 20": "ema_20", "EMA 50": "ema_50", "EMA 200": "ema_200", "SMA 20": "sma_20"}
PANELS = ["RSI 14", "MACD", "ATR 14"]

app = state.app_state()
settings = app.settings
tz = app.local_tz

st.title("Historical Analysis")
st.caption(
    "Indicators are read from the feature file built by step 02b (the same values the models "
    "use); nothing is recomputed in the dashboard. Statistics tables come from the step 02a "
    "EDA report."
)
if app.candles is None:
    st.error(app.data_error or "No data.")
    st.stop()

try:
    indicators = state.frame(app.files.features, state.INDICATOR_COLUMNS)
except ds.DataUnavailableError as exc:
    indicators = None
    st.warning(f"Indicators unavailable: {exc}")

# --- A/B. Price chart with indicators -----------------------------------------------
with st.container(border=True):
    c1, c2, c3 = st.columns([3, 3, 2])
    choice = c1.segmented_control("Range", [*RANGES, "Custom"], default="30 days", key="ha_range")
    overlays = c2.multiselect(
        "Overlays", list(OVERLAYS), default=["EMA 20", "EMA 50"], key="ha_overlays"
    )
    panels = c3.multiselect("Panels", PANELS, default=["RSI 14"], key="ha_panels")
    volume = st.toggle("Tick volume panel", value=False, key="ha_volume")
    end = app.candles.index[-1]
    if choice == "Custom":
        picked = st.date_input(
            "Date range (UTC)",
            value=(end.date() - pd.Timedelta(days=60), end.date()),
            min_value=app.candles.index[0].date(),
            max_value=end.date(),
            key="ha_custom",
        )
        if isinstance(picked, tuple) and len(picked) == 2:
            start_d, end_d = (pd.Timestamp(d, tz="UTC") for d in picked)
            view = app.candles.loc[start_d : end_d + pd.Timedelta(hours=23)]
        else:
            view = app.candles.iloc[0:0]
    else:
        view = ds.window(app.candles, end=end, hours=RANGES.get(choice or "30 days", 720))
    shown, agg = charts.aggregate_ohlc(view, settings.max_candles)
    if shown.empty:
        st.info("No candles in this range.")
    else:
        ind = None
        if indicators is not None:
            ind = indicators.loc[view.index.min() : view.index.max()]
            if agg:  # value at the last real bar of each aggregate (no averaging)
                ind = charts.aggregate_last(ind, agg).reindex(shown.index)
        overlay_series = {
            name: ind[col]
            for name, col in OVERLAYS.items()
            if name in overlays and ind is not None and col in ind
        }
        fig = charts.candlestick(
            shown, overlays=overlay_series, panels=panels, indicators=ind, volume=volume, height=480
        )
        st.plotly_chart(fig, width="stretch", theme=None)
        note = f"{len(view):,} real H1 candles, {fmt.ts(view.index.min(), tz)} → {fmt.ts(end, tz)}."
        if agg:
            note += f" Shown as {agg} OHLC aggregates; indicators at the last bar of each period."
        st.caption(note + " Gaps are market closures or missing bars (never filled).")

# --- C. Statistics -------------------------------------------------------------------
with st.container(border=True):
    section_title("Statistical analysis")
    tabs = st.tabs(
        ["Return distribution", "Rolling volatility", "Hourly volatility", "Day of week"]
    )
    with tabs[0]:
        if indicators is not None and "return_1h" in indicators:
            r = indicators["return_1h"].dropna() * 100
            st.plotly_chart(
                charts.histogram(
                    r.clip(r.quantile(0.001), r.quantile(0.999)), "1h return (%), central 99.8%"
                ),
                width="stretch",
                theme=None,
            )
            st.caption(
                f"{len(r):,} 1h returns between consecutive bars exactly 1 hour apart "
                f"(returns across closures are excluded). Mean {r.mean():+.4f}%, std "
                f"{r.std():.4f}%, skew {r.skew():.2f}, kurtosis {r.kurt():.1f}."
            )
        else:
            st.info("return_1h not available.")
    with tabs[1]:
        if indicators is not None and "return_std_24" in indicators:
            vol = charts.thin(indicators["return_std_24"].dropna() * 100, settings.max_line_points)
            st.plotly_chart(
                charts.series_line(vol, "Rolling std of 1h returns, 24 bars (%)"),
                width="stretch",
                theme=None,
            )
            st.caption("Feature `return_std_24` of step 02b (window counts bars); thinned.")
        else:
            st.info("return_std_24 not available.")
    with tabs[2]:
        hourly = state.eda(settings, "hourly_profile")
        if hourly is not None:
            st.plotly_chart(
                charts.bars(
                    hourly["hour_utc"],
                    hourly["return_std"] * 100,
                    "Std of 1h returns by hour (UTC, %)",
                ),
                width="stretch",
                theme=None,
            )
            st.caption("From artifacts/reports/eda/tables/hourly_profile.csv (research snapshot).")
        else:
            st.info("EDA table hourly_profile.csv not found (run scripts/02_eda.py).")
    with tabs[3]:
        weekday = state.eda(settings, "weekday_profile")
        if weekday is not None:
            c1, c2 = st.columns(2)
            c1.plotly_chart(
                charts.bars(
                    weekday["weekday_name"],
                    weekday["return_std"] * 100,
                    "Std of 1h returns by weekday (%)",
                ),
                width="stretch",
                theme=None,
            )
            c2.plotly_chart(
                charts.bars(
                    weekday["weekday_name"],
                    weekday["mean_range_usd"],
                    "Mean candle range by weekday (USD)",
                    charts.COLORS["gold"],
                ),
                width="stretch",
                theme=None,
            )
            st.caption("From artifacts/reports/eda/tables/weekday_profile.csv (research snapshot).")
        else:
            st.info("EDA table weekday_profile.csv not found (run scripts/02_eda.py).")

# --- D. Data quality -----------------------------------------------------------------
with st.container(border=True):
    section_title("Data quality")
    gaps = state.gaps(app.files, settings)
    counts = gaps["category"].value_counts() if not gaps.empty else pd.Series(dtype=int)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Candles", fmt.integer(len(app.candles)))
    c2.metric("Weekend gaps", fmt.integer(counts.get("weekend", 0)))
    c3.metric("Daily-break gaps", fmt.integer(counts.get("daily_break", 0)))
    c4.metric(
        "Unclassified gaps",
        fmt.integer(counts.get("unclassified", 0)),
        help="Holidays, broker outages or missing history; never filled.",
    )
    missing = int(app.candles.isna().sum().sum())
    non_finite = int((~np.isfinite(app.candles.select_dtypes("number"))).sum().sum())
    st.caption(f"Missing values in the active candles: {missing}; non-finite values: {non_finite}.")
    left, right = st.columns(2)
    with left:
        st.markdown("**Source metadata**")
        kv_table(
            [
                ("Data source", app.source.label),
                ("Broker company", app.source.broker_company or "unknown"),
                ("Broker server", app.source.broker_server or "unknown"),
                ("Account type", app.source.account_type or "unknown"),
                ("Downloaded (UTC)", fmt.ts(app.source.collected_at)),
                ("Dataset built (UTC)", fmt.ts(app.source.built_at)),
            ]
        )
    with right:
        st.markdown("**Warnings**")
        record = app.resolution.live_record if app.files.source == ds.SOURCE_LIVE else None
        report = ds.load_quality_report(settings)
        warnings = (record or {}).get("quality", {}).get("warnings") if record else None
        warnings = warnings if warnings is not None else (report or {}).get("warnings", [])
        if warnings:
            for w in warnings:
                st.caption(f"⚠ {w}")
        else:
            st.caption("No warnings recorded (this does not prove the data is perfect).")
    if not gaps.empty:
        with st.expander("Largest unclassified gaps"):
            unc = gaps[gaps["category"] == "unclassified"].nlargest(20, "gap_hours")
            st.dataframe(unc, hide_index=True, width="stretch")
