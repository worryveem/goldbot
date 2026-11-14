"""Model Comparison: saved validation / test predictions compared on common samples."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts, state
from components import formatting as fmt
from components.widgets import section_title
from gold_forecast.dashboard import comparison_service as cmp
from gold_forecast.dashboard.model_service import FAMILY_LABELS

app = state.app_state()
settings = app.settings

st.title("Model Comparison")
st.caption(
    "Metrics recomputed from the saved prediction files of steps 04 / 06 on the **common "
    "samples** of every model (same prediction origins and target times), per horizon. "
    "No model is run or retrained here."
)

c1, c2 = st.columns(2)
h_label = c1.segmented_control(
    "Horizon",
    [f"{h}H" for h in settings.horizons],
    default=f"{settings.horizons[0]}H",
    required=True,
    key="cmp_h",
)
horizon = int((h_label or f"{settings.horizons[0]}H").rstrip("H"))
split = (
    c2.segmented_control(
        "Evaluation split",
        list(cmp.SPLITS),
        default="validation",
        required=True,
        format_func=str.title,
        key="cmp_split",
    )
    or "validation"
)

result = state.comparison(settings, split)
for note in result.notes:
    st.caption(f"Note: {note}")

if split == "test":
    records = cmp.test_records(settings)
    when = ", ".join(
        f"{fam.replace('_', ' ')}: {rec.get('evaluated_at_utc')}"
        for fam, rec in records.items()
        if rec
    )
    st.warning(
        "**Final test results — research results recorded once"
        + (f" ({when})" if when else "")
        + ".** They are displayed for reporting only and are never used to choose a model "
        "(the best model is selected on validation). Holdout caveat: the test split was "
        "first used to report XGBoost (Prompt #5) before LSTM / GRU were developed, so it is "
        "not a fully unseen holdout for the project as a whole.",
        icon=":material/lock:",
    )
else:
    st.info(
        "Validation results: the basis of model selection (lowest validation MAE).",
        icon=":material/check_circle:",
    )

if result.empty:
    st.error("No comparison available for this split. " + " ".join(result.notes))
    st.stop()

table = result.table[result.table["horizon"] == horizon].copy()
samples = result.samples.get(horizon, {})
frames = {n: f for n, f in result.predictions.items() if int(f["horizon"].iloc[0]) == horizon}
try:
    model_state = state.models(settings)
    checks = model_state.checks
    best = {b.model_name for b in model_state.best.values()}
except Exception:  # noqa: BLE001
    checks, best = {}, set()

# --- Sample set ----------------------------------------------------------------------
with st.container(border=True):
    section_title(f"Common samples — {horizon}H, {split}")
    if samples:
        c1, c2, c3 = st.columns(3)
        c1.metric("Common samples", fmt.integer(samples.get("n_common")))
        c2.metric("First prediction origin", str(samples.get("first_origin", ""))[:16])
        c3.metric("Last prediction origin", str(samples.get("last_origin", ""))[:16])
        dropped = samples.get("dropped_from_own", {})
        if any(dropped.values()):
            st.caption(
                "Samples dropped from each model's own set to reach the intersection: "
                + ", ".join(f"{k}: {v:,}" for k, v in dropped.items())
                + " (LSTM / GRU need a valid window of past bars)."
            )

# --- Metrics table -------------------------------------------------------------------
rows = []
for r in table.itertuples():
    check = checks.get(r.model_name)
    rows.append(
        {
            "Model": r.model,
            "MAE (USD)": r.mae,
            "RMSE (USD)": r.rmse,
            "Directional accuracy": r.directional_accuracy,
            "Improvement vs naive (%)": r.improvement_vs_baseline_pct,
            "Samples": r.n,
            "Selected on validation": "✓" if r.model_name in best else "",
            "Training duration (s)": check.train_seconds if check else None,
            "Version": (check.version if check else None) or "—",
        }
    )
metrics = pd.DataFrame(rows)
st.dataframe(
    metrics,
    hide_index=True,
    width="stretch",
    column_config={
        "MAE (USD)": st.column_config.NumberColumn(format="%.4f"),
        "RMSE (USD)": st.column_config.NumberColumn(format="%.4f"),
        "Directional accuracy": st.column_config.NumberColumn(format="percent"),
        "Improvement vs naive (%)": st.column_config.NumberColumn(format="%+.3f"),
        "Training duration (s)": st.column_config.NumberColumn(format="%.1f"),
    },
)
st.caption(
    "Directional accuracy is N/A for the naive baseline (it never calls a direction) and "
    "counts only samples where both the actual and the predicted move are non-zero. "
    "Training duration is recorded for LSTM / GRU only. Improvement = MAE reduction vs naive "
    "on the same samples; differences of a few hundredths of a percent are not significant."
)

# --- Charts --------------------------------------------------------------------------
labels = {n: FAMILY_LABELS.get(n.rsplit("_", 1)[0], n) for n in frames}
default_models = [n for n in frames if not n.startswith("xgb_direct")]
selected = st.multiselect(
    "Models in charts",
    list(frames),
    default=default_models,
    format_func=labels.get,
    key=f"cmp_models_{horizon}",
    help="XGBoost Direct is off by default: its errors (≈ 500 USD) flatten every other curve.",
)
chosen = {n: frames[n] for n in selected}
tabs = st.tabs(
    [
        "MAE / RMSE",
        "Directional accuracy",
        "Actual vs predicted",
        "Error distribution",
        "Residuals",
        "Training curves",
    ]
)
sub = table[table["model_name"].isin(selected)]
with tabs[0]:
    if sub.empty:
        st.info("Select at least one model.")
    else:
        c1, c2 = st.columns(2)
        c1.plotly_chart(
            charts.metric_bars(sub, "mae", "MAE (USD)", fmt=".4f"), width="stretch", theme=None
        )
        c2.plotly_chart(
            charts.metric_bars(sub, "rmse", "RMSE (USD)", fmt=".4f"), width="stretch", theme=None
        )
with tabs[1]:
    da = sub.dropna(subset=["directional_accuracy"])
    if da.empty:
        st.info("No directional accuracy for the selected models.")
    else:
        st.plotly_chart(
            charts.metric_bars(da, "directional_accuracy", "Directional accuracy", fmt=".3f"),
            width="stretch",
            theme=None,
        )
with tabs[2]:
    if chosen:
        n_total = len(next(iter(chosen.values())))
        last_n = st.slider(
            "Last N samples",
            50,
            min(3000, n_total),
            min(400, n_total),
            step=50,
            key=f"cmp_last_{horizon}_{split}",
        )
        st.plotly_chart(
            charts.actual_vs_predicted({n: f.iloc[-last_n:] for n, f in chosen.items()}, labels),
            width="stretch",
            theme=None,
        )
with tabs[3]:
    if chosen:
        st.plotly_chart(charts.error_distribution(chosen, labels), width="stretch", theme=None)
with tabs[4]:
    if chosen:
        st.plotly_chart(
            charts.residuals(chosen, labels, settings.max_line_points), width="stretch", theme=None
        )
        st.caption("Points are thinned for display when there are many samples.")
with tabs[5]:
    histories = {
        n: h
        for n in (f"{t}_{horizon}h" for t in ("lstm", "gru"))
        if (h := cmp.training_history(settings, n)) is not None
    }
    if histories:
        st.plotly_chart(charts.loss_curves(histories), width="stretch", theme=None)
        st.caption(
            "Training and validation (early-stopping monitor) loss per epoch of the selected "
            "trial, on the scaled target. Training metrics are not comparable to validation "
            "or test metrics."
        )
    else:
        st.info("No LSTM / GRU training history found (artifacts/metrics/deep_learning/histories).")
