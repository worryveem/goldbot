"""Walk-forward charts (Matplotlib ``Figure`` objects, no ``pyplot`` state).

Same conventions as ``evaluation/visualization.py``: the project's validated palette with a
fixed colour per model family (naive = muted gray, XGBoost Return = orange, GRU = yellow,
LSTM = aqua), one y-axis per panel (1H and 4H are always separate panels, never mixed),
legends for every multi-series panel, UTC time axes, no smoothing. Every fold is shown,
including bad and invalid ones (invalid folds are marked, never dropped).

    01 expanding-window timeline        06 return correlation by fold
    02 MAE by fold - XGBoost vs naive   07 cumulative out-of-sample loss difference
    03 MAE by fold - GRU vs naive       08 performance by calendar year
    04 MAE improvement % by fold        09 performance by volatility regime
    05 fold win rate                    10 walk-forward summary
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
    NEUTRAL,
    SERIES,
    TIME_LABEL,
    _naive_utc,
)
from gold_forecast.evaluation.visualization import COLORS, _grid, _legend

if TYPE_CHECKING:  # pragma: no cover
    from matplotlib.figure import Figure

FAMILY = {"xgboost_return": "xgb_return", "gru": "gru", "lstm": "lstm", "naive": "naive"}
LABEL = {"xgboost_return": "XGBoost Return", "gru": "GRU", "lstm": "LSTM", "naive": "Naive"}
USD = "MAE (USD/oz)"
PCT = "MAE improvement vs naive (%)"
SCOPE = "Walk-forward out-of-sample (historical; not a final holdout)"


def color(key: str) -> str:
    """Fixed colour of a model family."""
    return COLORS[FAMILY.get(key, key)]


def _title(fig: Figure, title: str, subtitle: str) -> None:
    fig.suptitle(title, x=0.01, ha="left", fontsize=13, color=INK, fontweight="bold")
    # subtitle as the top axes' title so constrained layout reserves space for it
    fig.axes[0].set_title(subtitle, loc="left", fontsize=9, color=INK_SECONDARY, pad=10)


def _p_text(p: float | None) -> str:
    if p is None or not np.isfinite(p):
        return "DM invalid"
    return "DM p > 0.999" if p >= 0.9995 else f"DM p = {p:.3f}"


def _horizons(table: pd.DataFrame) -> list[int]:
    return sorted(int(h) for h in table["horizon"].unique())


def _zero(ax: Any) -> None:
    ax.axhline(0, color=INK_MUTED, linewidth=0.9, zorder=1)


def _fold_axis(ax: Any, labels: list[str]) -> None:
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=8)


# ---------------------------------------------------------------------------
# 01 timeline
# ---------------------------------------------------------------------------


def plot_timeline(folds: list[Any], periods: dict[str, Any] | None) -> Figure:
    """Chart 01 - expanding training history, internal validation and test per fold."""
    fig, axes = _grid(1, 1, 11.5, 0.42 * len(folds) + 2.4)
    ax = axes[0, 0]
    t = lambda ts: _naive_utc(pd.DatetimeIndex([ts]))[0]  # noqa: E731
    if periods:
        v0, v1 = periods.get("validation_first_time"), periods.get("validation_last_time")
        if v0 is not None and v1 is not None:
            ax.axvspan(t(v0), t(v1), color=NEUTRAL, zorder=0, label="Prompt #4 validation")
            ax.axvline(t(v1), color=INK_MUTED, linestyle="--", linewidth=0.9)
            ax.text(
                t(v1),
                len(folds) - 0.4,
                " Prompt #4 test (already evaluated) ->",
                fontsize=8,
                color=INK_SECONDARY,
                va="bottom",
            )
    for i, f in enumerate(reversed(folds)):
        y = i
        ax.barh(
            y,
            t(f.gru_train_end) - t(f.train_start),
            left=t(f.train_start),
            height=0.55,
            color=SERIES[0],
            alpha=0.35,
            label="GRU train" if i == 0 else None,
        )
        ax.barh(
            y,
            t(f.internal_validation_end) - t(f.internal_validation_start),
            left=t(f.internal_validation_start),
            height=0.55,
            color=SERIES[0],
            label="Internal validation (GRU early stopping)" if i == 0 else None,
        )
        ax.barh(
            y,
            t(f.test_end) - t(f.test_start),
            left=t(f.test_start),
            height=0.55,
            color=SERIES[1],
            label="Fold test (out-of-sample)" if i == 0 else None,
        )
    ax.set_yticks(range(len(folds)))
    ax.set_yticklabels([f"{f.fold_id}  {f.label}" for f in reversed(folds)], fontsize=8)
    ax.set_xlabel(TIME_LABEL)
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.grid(axis="y", visible=False)
    _legend(ax, loc="lower left", ncol=2)
    purge = folds[0].purge / pd.Timedelta(hours=1)
    _title(
        fig,
        "Expanding-window walk-forward schedule",
        f"XGBoost fits on GRU train + internal validation; purge {purge:.0f} h before every "
        "window (too short to see at this scale). Times = prediction origin, UTC.",
    )
    return fig


# ---------------------------------------------------------------------------
# 02-04, 06 fold charts
# ---------------------------------------------------------------------------


def plot_mae_by_fold(fold_metrics: pd.DataFrame, model_key: str) -> Figure:
    """Charts 02 / 03 - MAE of one model family vs naive per fold (same samples)."""
    rows = fold_metrics[fold_metrics["model_key"] == model_key]
    hs = _horizons(rows) if not rows.empty else []
    fig, axes = _grid(len(hs) or 1, 1, 11, 3.4 * max(len(hs), 1), sharex=True)
    for ax, h in zip(axes[:, 0], hs, strict=False):
        g = rows[rows["horizon"] == h].reset_index(drop=True)
        x = np.arange(len(g))
        ax.plot(
            x,
            g["naive_mae"],
            color=color("naive"),
            marker="o",
            markersize=5,
            linewidth=1.6,
            label="Naive (same samples)",
        )
        ax.plot(
            x,
            g["mae"],
            color=color(model_key),
            marker="o",
            markersize=5,
            linewidth=1.6,
            label=LABEL[model_key],
        )
        for xi, ok in zip(x, g["valid"], strict=True):
            if not ok:
                ax.annotate(
                    "invalid",
                    (xi, ax.get_ylim()[0]),
                    fontsize=7,
                    color=INK_MUTED,
                    ha="center",
                    va="bottom",
                )
        ax.set_ylabel(f"{h}H  {USD}")
        _legend(ax, loc="upper left")
        _fold_axis(ax, list(g["fold_label"]))
    _title(
        fig,
        f"MAE by fold - {LABEL[model_key]} vs naive",
        f"{SCOPE}. Each fold compares both forecasts on identical prediction origins.",
    )
    return fig


def _grouped_bars(ax: Any, table: pd.DataFrame, x_col: str, value: str, keys: list[str]) -> None:
    cats = list(dict.fromkeys(table[x_col]))
    width = 0.8 / max(len(keys), 1)
    for j, key in enumerate(keys):
        g = table[table["model_key"] == key].set_index(x_col).reindex(cats)
        pos = np.arange(len(cats)) + (j - (len(keys) - 1) / 2) * width
        vals = g[value].astype("float64").to_numpy()
        ax.bar(
            pos,
            np.nan_to_num(vals),
            width=width * 0.92,
            color=color(key),
            label=LABEL[key],
            zorder=2,
        )
        for p, v in zip(pos, vals, strict=True):
            if not np.isfinite(v):
                ax.annotate("n/a", (p, 0), fontsize=7, color=INK_MUTED, ha="center", va="bottom")
    _fold_axis(ax, [str(c) for c in cats])


def plot_improvement_by_fold(fold_metrics: pd.DataFrame) -> Figure:
    """Chart 04 - MAE improvement (%) vs naive per fold, every model, 1H / 4H panels."""
    hs = _horizons(fold_metrics)
    fig, axes = _grid(len(hs), 1, 11, 3.4 * len(hs), sharex=True)
    for ax, h in zip(axes[:, 0], hs, strict=True):
        g = fold_metrics[fold_metrics["horizon"] == h].copy()
        g.loc[~g["valid"], "improvement_pct"] = np.nan
        keys = [k for k in ("xgboost_return", "gru", "lstm") if k in set(g["model_key"])]
        _grouped_bars(ax, g, "fold_label", "improvement_pct", keys)
        _zero(ax)
        ax.set_ylabel(f"{h}H  improvement (%)")
        _legend(ax, loc="upper left", ncol=len(keys))
    _title(
        fig,
        "MAE improvement vs naive by fold",
        f"{SCOPE}. > 0 = lower MAE than naive; n/a = fold not valid for that model.",
    )
    return fig


def plot_correlation_by_fold(fold_metrics: pd.DataFrame) -> Figure:
    """Chart 06 - Pearson correlation of predicted vs actual return per fold."""
    hs = _horizons(fold_metrics)
    fig, axes = _grid(len(hs), 1, 11, 3.2 * len(hs), sharex=True)
    for ax, h in zip(axes[:, 0], hs, strict=True):
        g = fold_metrics[fold_metrics["horizon"] == h]
        keys = [k for k in ("xgboost_return", "gru", "lstm") if k in set(g["model_key"])]
        labels = list(dict.fromkeys(g["fold_label"]))
        for key in keys:
            s = g[g["model_key"] == key].set_index("fold_label").reindex(labels)
            ax.plot(
                np.arange(len(labels)),
                s["return_corr_pearson"].astype(float),
                color=color(key),
                marker="o",
                markersize=5,
                linewidth=1.4,
                label=LABEL[key],
            )
        _zero(ax)
        ax.set_ylabel(f"{h}H  Pearson r")
        _fold_axis(ax, labels)
        _legend(ax, loc="upper left", ncol=len(keys))
    _title(
        fig,
        "Return correlation by fold (predicted vs actual return)",
        f"{SCOPE}. A positive correlation is not a trading edge (costs and magnitude ignored).",
    )
    return fig


def plot_win_rate(summary: pd.DataFrame, threshold: float) -> Figure:
    """Chart 05 - share of valid folds where the model beats naive, with the 70% rule."""
    s = summary.sort_values(["horizon", "model_key"]).reset_index(drop=True)
    fig, axes = _grid(1, 1, 9, 0.55 * len(s) + 2.2)
    ax = axes[0, 0]
    y = np.arange(len(s))
    rates = s["win_rate"].astype(float).fillna(0) * 100
    ax.barh(y, rates, color=[color(k) for k in s["model_key"]], height=0.6, zorder=2)
    for yi, r, frac in zip(y, rates, s["win_rate_fraction"], strict=True):
        ax.annotate(
            f"{r:.0f}%  ({frac})",
            (r, yi),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            fontsize=8.5,
            color=INK_SECONDARY,
        )
    ax.axvline(threshold * 100, color=INK, linestyle="--", linewidth=1)
    ax.text(
        threshold * 100,
        len(s) - 0.4,
        f" pre-registered threshold {threshold:.0%}",
        fontsize=8,
        color=INK_SECONDARY,
        va="bottom",
    )
    ax.set_yticks(y)
    ax.set_yticklabels(
        [f"{LABEL[k]} {h}H" for k, h in zip(s["model_key"], s["horizon"], strict=True)]
    )
    ax.set_xlim(0, 105)
    ax.set_xlabel("Fold win rate (% of valid folds with MAE < naive MAE)")
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.grid(axis="y", visible=False)
    _title(fig, "Fold win rate vs naive", f"{SCOPE}. Ties are not wins.")
    return fig


# ---------------------------------------------------------------------------
# 07 cumulative loss difference
# ---------------------------------------------------------------------------


def plot_cumulative_loss_difference(aligned: pd.DataFrame) -> Figure:
    """Chart 07 - running sum of d_t = |e_naive| - |e_model| (USD) over the pooled samples."""
    hs = _horizons(aligned)
    fig, axes = _grid(len(hs), 1, 11, 3.4 * len(hs))
    for ax, h in zip(axes[:, 0], hs, strict=True):
        g = aligned[aligned["horizon"] == h]
        for key in ("xgboost_return", "gru", "lstm"):
            s = g[g["model_key"] == key].sort_values("prediction_origin")
            if s.empty:
                continue
            cum = s["loss_differential"].cumsum().to_numpy()
            t = _naive_utc(pd.DatetimeIndex(s["prediction_origin"]))
            # break the line between folds (months without samples are not "flat")
            new_fold = s["fold_id"].to_numpy()
            xs, ys = [], []
            for i in range(len(s)):
                if i and new_fold[i] != new_fold[i - 1]:
                    xs.append(np.datetime64("NaT", "ns"))
                    ys.append(np.nan)
                xs.append(np.datetime64(t[i]))
                ys.append(cum[i])
            ax.plot(xs, ys, color=color(key), linewidth=1.6, label=LABEL[key])
        _zero(ax)
        ax.set_ylabel(f"{h}H  cumulative d_t (USD/oz)")
        ax.set_xlabel(TIME_LABEL)
        _legend(ax, loc="lower left")
    _title(
        fig,
        "Cumulative out-of-sample absolute-loss difference vs naive",
        f"{SCOPE}. Rising = model more accurate than naive; gaps = months between folds.",
    )
    return fig


# ---------------------------------------------------------------------------
# 08 / 09 grouped performance, 10 summary
# ---------------------------------------------------------------------------


def _grouped_panels(table: pd.DataFrame, group_col: str, title: str, subtitle: str) -> Figure:
    hs = _horizons(table)
    fig, axes = _grid(len(hs), 1, 10, 3.2 * len(hs))
    for ax, h in zip(axes[:, 0], hs, strict=True):
        g = table[table["horizon"] == h]
        keys = [k for k in ("xgboost_return", "gru", "lstm") if k in set(g["model_key"])]
        _grouped_bars(ax, g, group_col, "improvement_pct", keys)
        ax.tick_params(axis="x", rotation=0)
        _zero(ax)
        ax.set_ylabel(f"{h}H  improvement (%)")
        _legend(ax, loc="upper left", ncol=len(keys))
    _title(fig, title, subtitle)
    return fig


def plot_by_year(by_year: pd.DataFrame) -> Figure:
    """Chart 08 - pooled MAE improvement per calendar year of the prediction origin."""
    return _grouped_panels(
        by_year,
        "year",
        "Model performance by year",
        f"{SCOPE}. Pooled over the fold-test samples of each year.",
    )


def plot_by_regime(by_regime: pd.DataFrame) -> Figure:
    """Chart 09 - pooled MAE improvement per volatility regime (fold-history thresholds)."""
    order = {"low": 0, "medium": 1, "high": 2, "unknown": 3}
    t = by_regime.sort_values("regime", key=lambda s: s.map(order))
    return _grouped_panels(
        t,
        "regime",
        "Model performance by volatility regime",
        f"{SCOPE}. Regime = ATR(14)% terciles fitted on each fold's history.",
    )


def plot_summary(summary: pd.DataFrame, alpha: float) -> Figure:
    """Chart 10 - pooled MAE improvement per model and horizon with DM p and win rate."""
    s = summary.sort_values(["horizon", "model_key"]).reset_index(drop=True)
    fig, axes = _grid(1, 1, 10, 0.6 * len(s) + 2.3)
    ax = axes[0, 0]
    y = np.arange(len(s))
    vals = s["pooled_improvement_pct"].astype(float).fillna(0).to_numpy()
    ax.barh(y, vals, color=[color(k) for k in s["model_key"]], height=0.6, zorder=2)
    for yi, v, row in zip(y, vals, s.itertuples(), strict=True):
        p = row.dm_p_value
        ptxt = _p_text(p)
        ax.annotate(
            f"{v:+.3f}%  |  {ptxt}  |  wins {row.win_rate_fraction}",
            (max(v, 0), yi),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            fontsize=8.5,
            color=INK_SECONDARY,
        )
    ax.axvline(0, color=INK_MUTED, linewidth=0.9)
    ax.set_yticks(y)
    ax.set_yticklabels(
        [
            f"{LABEL[k]} {h}H{'  (primary)' if prim else ''}"
            for k, h, prim in zip(s["model_key"], s["horizon"], s["is_primary"], strict=True)
        ]
    )
    lo, hi = min(vals.min(), 0), max(vals.max(), 0)
    span = max(hi - lo, 0.05)
    ax.set_xlim(lo - 0.1 * span, hi + 1.6 * span)
    ax.set_xlabel("Pooled MAE improvement vs naive (%)")
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.grid(axis="y", visible=False)
    _title(
        fig,
        "Walk-forward summary vs naive",
        f"{SCOPE}. One-sided Diebold-Mariano (HAC), alpha = {alpha}; only the primary "
        "candidate is confirmatory.",
    )
    return fig
