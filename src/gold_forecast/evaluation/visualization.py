"""Evaluation charts for the baseline / XGBoost comparison (Matplotlib PNG, one Plotly HTML).

Every function takes already computed predictions / tables and returns a figure; nothing
is trained or predicted here (charts never retrain a model). Same conventions as
``analysis/visualization.py``: ``Figure`` objects (no ``pyplot`` state), lazy imports,
UTC time axes, prices in USD/oz, the project's validated palette.

Fixed colour per model family (never per rank): actual = ink, naive = muted gray,
XGBoost Direct = blue, XGBoost Return = orange. Small multiples are used instead of
overlays when error scales differ by orders of magnitude (direct close models far outside
the train price range), and value labels always state the number, so a short bar is
never mistaken for "no error".

Charts:
    01/02  actual vs predicted close over time (1h / 4h), last ``last_n`` samples
    03     predicted vs actual scatter with the y = x line
    04     prediction error distribution
    05/06  MAE / RMSE per model and horizon
    07     directional accuracy (baseline shown as N/A)
    08     XGBoost feature importance (gain)
    09     prediction error over time
    10     MAE by volatility regime (thresholds from train)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from gold_forecast.analysis.visualization import (
    GRID,
    INK,
    INK_MUTED,
    INK_SECONDARY,
    PRICE_LABEL,
    SERIES,
    SURFACE,
    TIME_LABEL,
    _date_range_text,
    _figure,
    _naive_utc,
    _style_axes,
    _titles,
    save_figure,
)

if TYPE_CHECKING:  # pragma: no cover
    from matplotlib.figure import Figure

__all__ = [
    "plot_actual_vs_predicted",
    "plot_actual_vs_predicted_interactive",
    "plot_directional_accuracy",
    "plot_error_by_regime",
    "plot_error_distribution",
    "plot_feature_importance",
    "plot_metric_comparison",
    "plot_prediction_scatter",
    "plot_residuals_over_time",
    "save_figure",
]

COLORS: dict[str, str] = {
    "actual": INK,
    "persistence": INK_MUTED,
    "direct_close": SERIES[0],
    "future_return": SERIES[1],
}
LABELS: dict[str, str] = {
    "persistence": "Naive",
    "direct_close": "XGBoost Direct",
    "future_return": "XGBoost Return",
}
ORDER: tuple[str, ...] = ("persistence", "direct_close", "future_return")
USD = "USD/oz"


def _objective(frame: pd.DataFrame) -> str:
    return str(frame["objective"].iloc[0])


def _by_horizon(predictions: list[pd.DataFrame]) -> dict[int, dict[str, pd.DataFrame]]:
    out: dict[int, dict[str, pd.DataFrame]] = {}
    for f in predictions:
        out.setdefault(int(f["horizon"].iloc[0]), {})[_objective(f)] = f
    return dict(sorted(out.items()))


def _split_name(predictions: list[pd.DataFrame]) -> str:
    return str(predictions[0]["split"].iloc[0])


def _grid(nrows: int, ncols: int, width: float, height: float, **kw: Any) -> tuple[Figure, Any]:
    from matplotlib.figure import Figure

    fig = Figure(figsize=(width, height), facecolor=SURFACE, layout="constrained")
    axes = np.atleast_2d(fig.subplots(nrows, ncols, squeeze=False, **kw))
    for ax in axes.flat:
        _style_axes(ax)
    return fig, axes


def _legend(ax: Any, **kw: Any) -> None:
    ax.legend(frameon=False, fontsize=8.5, labelcolor=INK_SECONDARY, **kw)


def _bar_labels(ax: Any, bars: Any, values: list[float], fmt: str) -> None:
    for bar, value in zip(bars, values, strict=True):
        ax.annotate(
            fmt.format(value),
            (bar.get_width(), bar.get_y() + bar.get_height() / 2),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            fontsize=8,
            color=INK_SECONDARY,
        )


# ---------------------------------------------------------------------------
# 01 / 02 actual vs predicted
# ---------------------------------------------------------------------------


def plot_actual_vs_predicted(
    predictions: list[pd.DataFrame], horizon: int, last_n: int = 400
) -> Figure:
    """Actual target close vs. XGBoost predictions over the last ``last_n`` samples."""
    group = _by_horizon(predictions)[horizon]
    any_frame = next(iter(group.values()))
    tail = any_frame.tail(last_n)
    x = _naive_utc(tail["target_time"])
    fig, ax = _figure(height=5.0)
    ax.plot(x, tail["actual_close"], color=COLORS["actual"], lw=1.6, label="Actual close")
    for obj in ("direct_close", "future_return"):
        if obj in group:
            f = group[obj].tail(last_n)
            ax.plot(x, f["predicted_close"], color=COLORS[obj], lw=1.2, label=LABELS[obj])
    ax.set_xlabel("Target time (UTC, close of the target candle)")
    ax.set_ylabel(PRICE_LABEL)
    _legend(ax, loc="upper left")
    _titles(
        fig,
        ax,
        f"Actual vs predicted close, T+{horizon}H ({_split_name(predictions)})",
        f"Last {len(tail)} labelled samples, {_date_range_text(tail['target_time'])}. "
        "Lines that look close do not prove skill: compare MAE with the naive baseline.",
    )
    return fig


def plot_actual_vs_predicted_interactive(predictions: list[pd.DataFrame]) -> Any:
    """Plotly version of charts 01/02 (one row per horizon, full split, zoomable)."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    groups = _by_horizon(predictions)
    fig = make_subplots(
        rows=len(groups),
        cols=1,
        shared_xaxes=False,
        subplot_titles=[f"T+{h}H" for h in groups],
    )
    for row, (h, group) in enumerate(groups.items(), start=1):
        ref = next(iter(group.values()))
        x = _naive_utc(ref["target_time"])
        fig.add_trace(
            go.Scatter(
                x=x,
                y=ref["actual_close"],
                name=f"Actual {h}H",
                line={"color": COLORS["actual"], "width": 1.5},
            ),
            row=row,
            col=1,
        )
        for obj in ORDER:
            if obj in group:
                fig.add_trace(
                    go.Scatter(
                        x=x,
                        y=group[obj]["predicted_close"],
                        name=f"{LABELS[obj]} {h}H",
                        line={"color": COLORS[obj], "width": 1.1},
                    ),
                    row=row,
                    col=1,
                )
        fig.update_yaxes(title_text=PRICE_LABEL, row=row, col=1)
    fig.update_xaxes(title_text=TIME_LABEL)
    fig.update_layout(
        title=f"Actual vs predicted close ({_split_name(predictions)})",
        template="plotly_white",
        hovermode="x unified",
        height=420 * len(groups),
    )
    return fig


# ---------------------------------------------------------------------------
# 03 scatter, 04 error distribution
# ---------------------------------------------------------------------------


def plot_prediction_scatter(predictions: list[pd.DataFrame]) -> Figure:
    """Predicted vs actual close, one panel per (horizon, XGBoost model), y = x line."""
    groups = _by_horizon(predictions)
    objs = [o for o in ("direct_close", "future_return") if any(o in g for g in groups.values())]
    fig, axes = _grid(len(groups), len(objs), 11, 4.6 * len(groups))
    for i, (h, group) in enumerate(groups.items()):
        for j, obj in enumerate(objs):
            ax = axes[i, j]
            if obj not in group:
                ax.set_visible(False)
                continue
            f = group[obj]
            ax.scatter(
                f["actual_close"],
                f["predicted_close"],
                s=4,
                alpha=0.35,
                color=COLORS[obj],
                linewidths=0,
            )
            lo = float(min(f["actual_close"].min(), f["predicted_close"].min()))
            hi = float(max(f["actual_close"].max(), f["predicted_close"].max()))
            ax.plot([lo, hi], [lo, hi], color=INK_SECONDARY, lw=1, ls="--", label="y = x")
            ax.set_title(f"{LABELS[obj]} T+{h}H", loc="left", fontsize=10, color=INK)
            ax.set_xlabel(f"Actual close ({USD})")
            ax.set_ylabel(f"Predicted close ({USD})")
            _legend(ax, loc="upper left")
    fig.suptitle(
        f"Predicted vs actual close ({_split_name(predictions)})",
        x=0.01,
        ha="left",
        fontsize=13,
        color=INK,
        fontweight="bold",
    )
    return fig


def plot_error_distribution(predictions: list[pd.DataFrame], bins: int = 80) -> Figure:
    """Histogram of ``error = predicted - actual`` (USD), per horizon and model."""
    groups = _by_horizon(predictions)
    fig, axes = _grid(len(groups), len(ORDER), 12, 3.6 * len(groups))
    for i, (h, group) in enumerate(groups.items()):
        for j, obj in enumerate(ORDER):
            ax = axes[i, j]
            if obj not in group:
                ax.set_visible(False)
                continue
            err = group[obj]["error"]
            ax.hist(err, bins=bins, color=COLORS[obj], alpha=0.85, edgecolor=SURFACE, linewidth=0.3)
            ax.axvline(0, color=INK_SECONDARY, lw=0.9)
            ax.set_title(
                f"{LABELS[obj]} T+{h}H  mean {err.mean():+.2f}, MAE {err.abs().mean():.2f}",
                loc="left",
                fontsize=9.5,
                color=INK,
            )
            ax.set_xlabel(f"Error = predicted - actual ({USD})")
            ax.set_ylabel("Samples")
    fig.suptitle(
        f"Prediction error distribution ({_split_name(predictions)}); x-axes differ per panel",
        x=0.01,
        ha="left",
        fontsize=13,
        color=INK,
        fontweight="bold",
    )
    return fig


# ---------------------------------------------------------------------------
# 05 / 06 / 07 metric comparison
# ---------------------------------------------------------------------------


def _ordered(group: pd.DataFrame) -> pd.DataFrame:
    rank = group["objective"].map({o: i for i, o in enumerate(ORDER)})
    return group.assign(_r=rank).sort_values("_r", ascending=False)


def plot_metric_comparison(comparison: pd.DataFrame, metric: str = "mae") -> Figure:
    """Horizontal bars of ``mae`` or ``rmse`` (USD), one panel per horizon."""
    horizons = sorted(comparison["horizon"].unique())
    fig, axes = _grid(1, len(horizons), 11, 3.4)
    for ax, h in zip(axes[0], horizons, strict=True):
        g = _ordered(comparison[comparison["horizon"] == h])
        values = g[metric].astype(float).tolist()
        bars = ax.barh(
            [LABELS[o] for o in g["objective"]],
            values,
            color=[COLORS[o] for o in g["objective"]],
            height=0.6,
        )
        _bar_labels(ax, bars, values, "{:,.2f}")
        ax.set_xlim(0, max(values) * 1.25)
        ax.grid(axis="y", visible=False)
        ax.grid(axis="x", color=GRID, linewidth=0.6)
        ax.set_title(f"T+{h}H", loc="left", fontsize=10, color=INK)
        ax.set_xlabel(f"{metric.upper()} ({USD})")
    fig.suptitle(
        f"{metric.upper()} of the predicted close, by model ({comparison['split'].iloc[0]})",
        x=0.01,
        ha="left",
        fontsize=13,
        color=INK,
        fontweight="bold",
    )
    return fig


def plot_directional_accuracy(comparison: pd.DataFrame) -> Figure:
    """Directional accuracy per model; the baseline makes no call and is shown as N/A."""
    horizons = sorted(comparison["horizon"].unique())
    fig, axes = _grid(1, len(horizons), 11, 3.4)
    for ax, h in zip(axes[0], horizons, strict=True):
        g = _ordered(comparison[comparison["horizon"] == h])
        names = [LABELS[o] for o in g["objective"]]
        for k, r in enumerate(g.itertuples()):
            da = r.directional_accuracy
            if da is None or not np.isfinite(da):
                ax.annotate(
                    "N/A (predicts no change)",
                    (0.01, k),
                    va="center",
                    fontsize=8.5,
                    color=INK_MUTED,
                    xycoords=("axes fraction", "data"),
                )
                continue
            bar = ax.barh(k, da * 100, color=COLORS[r.objective], height=0.6)
            _bar_labels(ax, bar, [da * 100], f"{{:.1f}}% (n={r.da_n_evaluated:,})")
        ax.set_yticks(range(len(names)), names)
        ax.axvline(50, color=INK_SECONDARY, lw=0.9, ls="--")
        ax.annotate("50%", (50, len(names) - 0.45), fontsize=8, color=INK_SECONDARY, ha="center")
        ax.set_xlim(0, 100)
        ax.grid(axis="y", visible=False)
        ax.grid(axis="x", color=GRID, linewidth=0.6)
        ax.set_title(f"T+{h}H", loc="left", fontsize=10, color=INK)
        ax.set_xlabel("Directional accuracy (%) on rows with a move and a call")
    fig.suptitle(
        f"Directional accuracy vs current close ({comparison['split'].iloc[0]})",
        x=0.01,
        ha="left",
        fontsize=13,
        color=INK,
        fontweight="bold",
    )
    return fig


# ---------------------------------------------------------------------------
# 08 feature importance
# ---------------------------------------------------------------------------


def plot_feature_importance(importances: dict[str, pd.Series], top: int = 15) -> Figure:
    """Top features by gain, one panel per XGBoost model (fixed colour per objective)."""
    names = sorted(importances)
    ncols = 2
    nrows = int(np.ceil(len(names) / ncols))
    fig, axes = _grid(nrows, ncols, 12, 4.2 * nrows)
    for ax, name in zip(axes.flat, names, strict=False):
        s = importances[name].sort_values(ascending=False).head(top)[::-1]
        share = s / importances[name].sum() * 100 if importances[name].sum() else s * 0
        obj = "direct_close" if "_direct_" in name else "future_return"
        ax.barh(s.index, share, color=COLORS[obj], height=0.65)
        ax.grid(axis="y", visible=False)
        ax.grid(axis="x", color=GRID, linewidth=0.6)
        ax.tick_params(axis="y", labelsize=8)
        ax.set_title(name, loc="left", fontsize=10, color=INK)
        ax.set_xlabel("Share of total gain (%)")
    for ax in list(axes.flat)[len(names) :]:
        ax.set_visible(False)
    fig.suptitle(
        f"XGBoost feature importance (gain), top {top} per model",
        x=0.01,
        ha="left",
        fontsize=13,
        color=INK,
        fontweight="bold",
    )
    return fig


# ---------------------------------------------------------------------------
# 09 residuals over time, 10 error by regime
# ---------------------------------------------------------------------------


def plot_residuals_over_time(predictions: list[pd.DataFrame]) -> Figure:
    """Error (predicted - actual, USD) over time, one row per (horizon, model)."""
    groups = _by_horizon(predictions)
    rows = [(h, o) for h, g in groups.items() for o in ORDER if o in g]
    fig, axes = _grid(len(rows), 1, 11, 2.2 * len(rows), sharex=True)
    for ax, (h, obj) in zip(axes[:, 0], rows, strict=True):
        f = groups[h][obj]
        x = _naive_utc(f["target_time"])
        ax.plot(x, f["error"], color=COLORS[obj], lw=0.6)
        ax.axhline(0, color=INK_SECONDARY, lw=0.8)
        ax.set_title(f"{LABELS[obj]} T+{h}H", loc="left", fontsize=9.5, color=INK)
        ax.set_ylabel(USD)
    axes[-1, 0].set_xlabel("Target time (UTC)")
    fig.suptitle(
        f"Prediction error over time ({_split_name(predictions)}); y-axes differ per row",
        x=0.01,
        ha="left",
        fontsize=13,
        color=INK,
        fontweight="bold",
    )
    return fig


def plot_error_by_regime(regime_table: pd.DataFrame, thresholds: list[float]) -> Figure:
    """MAE per volatility regime (low / medium / high, thresholds from train)."""
    horizons = sorted(regime_table["horizon"].unique())
    regimes = [r for r in ("low", "medium", "high") if r in set(regime_table["regime"])]
    objs = [o for o in ORDER if o in set(regime_table["objective"])]
    fig, axes = _grid(1, len(horizons), 12, 4.0)
    width = 0.8 / max(len(objs), 1)
    for ax, h in zip(axes[0], horizons, strict=True):
        g = regime_table[regime_table["horizon"] == h]
        for k, obj in enumerate(objs):
            vals = [
                float(g[(g["objective"] == obj) & (g["regime"] == r)]["mae"].iloc[0])
                if len(g[(g["objective"] == obj) & (g["regime"] == r)])
                else np.nan
                for r in regimes
            ]
            pos = np.arange(len(regimes)) + (k - (len(objs) - 1) / 2) * width
            bars = ax.bar(pos, vals, width=width * 0.92, color=COLORS[obj], label=LABELS[obj])
            for b, v in zip(bars, vals, strict=True):
                if np.isfinite(v):
                    ax.annotate(
                        f"{v:,.1f}",
                        (b.get_x() + b.get_width() / 2, v),
                        xytext=(0, 2),
                        textcoords="offset points",
                        ha="center",
                        fontsize=7,
                        color=INK_SECONDARY,
                    )
        counts = [int(g[g["regime"] == r]["n"].iloc[0]) for r in regimes]
        ax.set_xticks(
            range(len(regimes)), [f"{r}\n(n={c:,})" for r, c in zip(regimes, counts, strict=True)]
        )
        ax.set_ylabel(f"MAE ({USD})")
        ax.set_title(f"T+{h}H", loc="left", fontsize=10, color=INK)
        _legend(ax, loc="upper left")
    t1, t2 = thresholds
    fig.suptitle(
        f"MAE by volatility regime ({regime_table['split'].iloc[0]}): ATR14/close "
        f"low <= {t1:.3%} < medium <= {t2:.3%} < high (thresholds from train)",
        x=0.01,
        ha="left",
        fontsize=12,
        color=INK,
        fontweight="bold",
    )
    return fig
