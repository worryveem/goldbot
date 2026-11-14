"""Small reusable UI blocks (key/value tables, status badges, freshness notice)."""

from __future__ import annotations

import html

import streamlit as st

from gold_forecast.dashboard import data_service as ds
from gold_forecast.dashboard.model_service import ModelStatus

STATUS_COLORS = {
    ModelStatus.AVAILABLE: "green",
    ModelStatus.MISSING_ARTIFACT: "orange",
    ModelStatus.INVALID_SCHEMA: "red",
    ModelStatus.LOAD_ERROR: "red",
    ModelStatus.NOT_TRAINED: "gray",
}
FRESHNESS_COLORS = {
    ds.FRESH: "green",
    ds.DELAYED: "orange",
    ds.STALE: "red",
    ds.NO_DATA: "gray",
    ds.CLOCK_MISMATCH: "red",
}

CSS = """
<style>
.gp-kv { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
.gp-kv td { padding: 0.28rem 0.4rem; border-bottom: 1px solid rgba(138,148,166,0.18);
            vertical-align: top; }
.gp-kv td.gp-k { color: #8A94A6; white-space: nowrap; width: 40%; }
.gp-muted { color: #8A94A6; font-size: 0.85rem; }
.gp-title { font-size: 1.05rem; font-weight: 600; margin: 0 0 0.4rem 0; }
</style>
"""


def inject_css() -> None:
    """Minimal CSS for our own classes only (no Streamlit-internal selectors)."""
    st.html(CSS)


def kv_table(rows: list[tuple[str, str]]) -> None:
    """Two-column key / value table (values are escaped)."""
    body = "".join(
        f"<tr><td class='gp-k'>{html.escape(k)}</td><td>{html.escape(str(v))}</td></tr>"
        for k, v in rows
    )
    st.html(f"<table class='gp-kv'>{body}</table>")


def section_title(text: str) -> None:
    """Small bold title inside a card."""
    st.html(f"<p class='gp-title'>{html.escape(text)}</p>")


def freshness_badge(freshness: ds.Freshness) -> None:
    """Coloured badge with the freshness label."""
    st.badge(freshness.label, color=FRESHNESS_COLORS[freshness.status])


def freshness_notice(freshness: ds.Freshness, *, context: str = "") -> None:
    """Warning box when the data is not current (``Stale Data`` etc.)."""
    if freshness.status == ds.FRESH:
        return
    text = f"**{freshness.label}** — {freshness.message}"
    if context:
        text += f" {context}"
    if freshness.status == ds.DELAYED:
        st.info(text, icon=":material/schedule:")
    else:
        st.warning(text, icon=":material/warning:")


def status_badge(status: ModelStatus) -> None:
    """Coloured model status badge."""
    st.badge(str(status), color=STATUS_COLORS[status])
