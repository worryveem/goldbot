"""EDA charts for XAUUSD H1 (Matplotlib / Seaborn for PNG, Plotly for interactive HTML).

Design rules:
    - Every function takes data and returns a figure; inputs are never modified and no
      global plotting state is touched (Matplotlib ``Figure`` objects, no ``pyplot``).
    - Plotting libraries are imported lazily so ``gold_forecast.analysis`` imports with the
      core dependencies only.
    - Time axes are UTC. Returns and volatility are shown in percent per hour; prices in
      USD per troy ounce.
    - Statistical charts use the full dataset. Only the candlestick chart shows a window
      (the most recent ``n_bars`` candles) because tens of thousands of candles are
      unreadable and slow.
    - One consistent palette: slot 1 (blue) for the main series, slot 2 (orange) for
      highlights such as outlier candidates; a one-hue blue ramp for magnitudes and a
      blue <-> red ramp with a gray midpoint for correlations.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

if TYPE_CHECKING:  # pragma: no cover - typing only
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

logger = logging.getLogger(__name__)

# --- Palette (validated reference palette, light mode) -----------------------
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
INK_MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
SERIES = ("#2a78d6", "#eb6834", "#1baf7a")  # blue, orange, aqua (all-pairs safe)
NEUTRAL = "#f0efec"
SEQUENTIAL = ("#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b")
DIVERGING_NEG = "#184f95"  # blue arm
DIVERGING_POS = "#b8302f"  # red arm
UP_COLOR, DOWN_COLOR = SERIES[0], SERIES[1]

PCT = 100.0
PRICE_LABEL = "Price (USD/oz)"
TIME_LABEL = "Time (UTC)"


# ---------------------------------------------------------------------------
# Figure helpers
# ---------------------------------------------------------------------------


def _figure(
    nrows: int = 1,
    width: float = 11.0,
    height: float = 4.8,
    sharex: bool = False,
    height_ratios: list[float] | None = None,
) -> tuple[Figure, Any]:
    from matplotlib.figure import Figure

    fig = Figure(figsize=(width, height), facecolor=SURFACE, layout="constrained")
    axes = fig.subplots(
        nrows,
        1,
        sharex=sharex,
        gridspec_kw={"height_ratios": height_ratios} if height_ratios else None,
    )
    for ax in np.atleast_1d(axes):
        _style_axes(ax)
    return fig, axes


def _style_axes(ax: Axes, grid_axis: str = "y") -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
        ax.spines[side].set_linewidth(0.8)
    ax.tick_params(colors=INK_MUTED, labelcolor=INK_SECONDARY, labelsize=8.5, length=3)
    if grid_axis:
        ax.grid(axis=grid_axis, color=GRID, linewidth=0.6, linestyle="-")
    ax.set_axisbelow(True)
    ax.xaxis.label.set_color(INK_SECONDARY)
    ax.yaxis.label.set_color(INK_SECONDARY)
    ax.xaxis.label.set_size(9)
    ax.yaxis.label.set_size(9)


def _titles(fig: Figure, ax: Axes, title: str, subtitle: str | None = None) -> None:
    fig.suptitle(title, x=0.01, ha="left", fontsize=13, color=INK, fontweight="bold")
    if subtitle:
        ax.set_title(subtitle, loc="left", fontsize=9, color=INK_SECONDARY, pad=8)


def _naive_utc(index: pd.Index) -> pd.DatetimeIndex:
    """UTC timestamps without tz info, for plotting libraries (axis labelled UTC)."""
    idx = pd.DatetimeIndex(index)
    return idx.tz_convert("UTC").tz_localize(None) if idx.tz is not None else idx


def _date_range_text(index: pd.Index) -> str:
    idx = _naive_utc(index)
    return f"{idx[0]:%Y-%m-%d %H:%M} to {idx[-1]:%Y-%m-%d %H:%M} UTC"


def _percent_axis(ax: Axes, axis: str = "y", decimals: int = 2) -> None:
    from matplotlib.ticker import FuncFormatter

    fmt = FuncFormatter(lambda v, _pos: f"{v:.{decimals}f}%")
    (ax.yaxis if axis == "y" else ax.xaxis).set_major_formatter(fmt)


def _label_point(ax: Axes, x: Any, y: float, text: str, dy: int = 8) -> None:
    ax.annotate(
        text,
        (x, y),
        xytext=(0, dy),
        textcoords="offset points",
        ha="center",
        fontsize=8,
        color=INK_SECONDARY,
    )


def save_figure(fig: Any, path: Path, dpi: int = 130) -> Path:
    """Save a Matplotlib figure as PNG or a Plotly figure as standalone HTML."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(fig, "write_html"):  # Plotly
        fig.write_html(path, include_plotlyjs=True, full_html=True)
    else:
        fig.savefig(path, dpi=dpi, facecolor=SURFACE)
    return path


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


def plot_price_history(df: pd.DataFrame) -> Figure:
    """Chart 01 - Close price of every H1 candle over time."""
    fig, ax = _figure()
    t = _naive_utc(df.index)
    close = df["close"].to_numpy(dtype="float64")
    ax.plot(t, close, color=SERIES[0], linewidth=0.8)
    i_max, i_min = int(np.argmax(close)), int(np.argmin(close))
    ax.scatter(
        [t[i_max], t[i_min], t[-1]],
        close[[i_max, i_min, -1]],
        s=18,
        color=SERIES[0],
        edgecolor=SURFACE,
        linewidth=1.5,
        zorder=3,
    )
    _label_point(ax, t[i_max], close[i_max], f"max {close[i_max]:,.2f}")
    _label_point(ax, t[i_min], close[i_min], f"min {close[i_min]:,.2f}", dy=-14)
    ax.annotate(
        f"last {close[-1]:,.2f}",
        (t[-1], close[-1]),
        xytext=(-6, -14),
        textcoords="offset points",
        ha="right",
        fontsize=8,
        color=INK_SECONDARY,
    )
    ax.margins(y=0.08)
    ax.set_xlabel(TIME_LABEL)
    ax.set_ylabel(PRICE_LABEL)
    _titles(
        fig,
        ax,
        "XAUUSD H1 close price",
        f"{len(df):,} closed H1 candles, {_date_range_text(df.index)}",
    )
    return fig


def plot_candlestick(df: pd.DataFrame, n_bars: int = 120) -> Any:
    """Chart 02 (interactive) - Plotly candlestick of the most recent ``n_bars`` candles.

    Missing hours inside the window (breaks, weekends) are removed from the x axis with
    range breaks instead of being drawn as empty space; no candle is invented.
    """
    import plotly.graph_objects as go

    window = df.iloc[-n_bars:]
    t = _naive_utc(window.index)
    full = pd.date_range(t[0], t[-1], freq="1h")
    missing = full.difference(t)
    fig = go.Figure(
        go.Candlestick(
            x=t,
            open=window["open"],
            high=window["high"],
            low=window["low"],
            close=window["close"],
            increasing={"line": {"color": UP_COLOR, "width": 1}, "fillcolor": UP_COLOR},
            decreasing={"line": {"color": DOWN_COLOR, "width": 1}, "fillcolor": DOWN_COLOR},
            name="XAUUSD H1",
        )
    )
    fig.update_layout(
        title={
            "text": f"XAUUSD H1 candlestick - last {len(window)} candles"
            f"<br><sup>{_date_range_text(window.index)}; market breaks removed from the axis"
            "</sup>",
            "x": 0.01,
        },
        xaxis_title=TIME_LABEL,
        yaxis_title=PRICE_LABEL,
        xaxis_rangeslider_visible=False,
        plot_bgcolor=SURFACE,
        paper_bgcolor=SURFACE,
        font={"color": INK_SECONDARY, "size": 12},
        hovermode="x unified",
        margin={"l": 60, "r": 20, "t": 70, "b": 50},
    )
    fig.update_xaxes(
        rangebreaks=[
            {"values": [ts.strftime("%Y-%m-%d %H:%M:%S") for ts in missing], "dvalue": 3_600_000}
        ]
        if len(missing)
        else [],
        gridcolor=GRID,
        linecolor=AXIS,
    )
    fig.update_yaxes(gridcolor=GRID, linecolor=AXIS)
    return fig


def plot_candlestick_static(df: pd.DataFrame, n_bars: int = 120) -> Figure:
    """Chart 02 (PNG) - candlestick of the most recent ``n_bars`` candles, gaps collapsed.

    Candles are drawn at consecutive positions; tick labels show their real UTC time, and
    a thin vertical line marks every place where hours are missing (break / weekend).
    """
    window = df.iloc[-n_bars:]
    t = _naive_utc(window.index)
    o, h, lo, c = (
        window[col].to_numpy(dtype="float64") for col in ("open", "high", "low", "close")
    )
    x = np.arange(len(window))
    up = c >= o
    colors = np.where(up, UP_COLOR, DOWN_COLOR)
    fig, ax = _figure()
    ax.vlines(x, lo, h, colors=colors, linewidth=0.8)
    body_low = np.minimum(o, c)
    body_height = np.maximum(np.abs(c - o), (h.max() - lo.min()) * 0.0008)
    ax.bar(x, body_height, bottom=body_low, width=0.65, color=colors, linewidth=0)
    breaks = np.flatnonzero(np.diff(t.asi8) > pd.Timedelta(hours=1).value)
    for b in breaks:
        ax.axvline(b + 0.5, color=AXIS, linewidth=0.8, zorder=0)
    step = max(1, len(window) // 10)
    ax.set_xticks(x[::step], [f"{ts:%m-%d %H:%M}" for ts in t[::step]], rotation=0)
    ax.set_xlim(-1, len(window))
    ax.set_xlabel(f"{TIME_LABEL}, candle open time (gray line = missing hours)")
    ax.set_ylabel(PRICE_LABEL)
    from matplotlib.patches import Patch

    ax.legend(
        handles=[
            Patch(color=UP_COLOR, label="close >= open"),
            Patch(color=DOWN_COLOR, label="close < open"),
        ],
        loc="upper left",
        frameon=False,
        fontsize=8,
    )
    _titles(
        fig,
        ax,
        f"XAUUSD H1 candlestick - last {len(window)} candles",
        _date_range_text(window.index),
    )
    return fig


def plot_price_distribution(df: pd.DataFrame, bins: int = 80) -> Figure:
    """Chart 03 - histogram of Close prices (all candles)."""
    close = df["close"].astype("float64")
    fig, ax = _figure()
    ax.hist(close, bins=bins, color=SERIES[0], edgecolor=SURFACE, linewidth=0.5)
    for value, name in ((close.mean(), "mean"), (close.median(), "median")):
        ax.axvline(value, color=INK_SECONDARY, linewidth=1)
        ax.annotate(
            f"{name} {value:,.0f}",
            (value, ax.get_ylim()[1]),
            xytext=(4, -12),
            textcoords="offset points",
            fontsize=8,
            color=INK_SECONDARY,
        )
    ax.set_xlabel("Close (USD/oz)")
    ax.set_ylabel("Number of H1 candles")
    _titles(
        fig,
        ax,
        "Distribution of XAUUSD H1 close prices",
        f"{len(close):,} candles; a multi-modal shape reflects the price trend over time, "
        "not a stable distribution",
    )
    return fig


def plot_return_distribution(returns: pd.Series, bins: int = 200) -> Figure:
    """Chart 04 - histogram + KDE of valid 1h returns, with a normal curve for reference."""
    import seaborn as sns
    from scipy import stats

    r = pd.Series(returns, dtype="float64").dropna() * PCT
    lo, hi = r.quantile(0.0005), r.quantile(0.9995)
    outside = int(((r < lo) | (r > hi)).sum())
    fig, ax = _figure()
    ax.hist(
        r,
        bins=np.linspace(lo, hi, bins),
        density=True,
        color=SERIES[0],
        alpha=0.35,
        edgecolor="none",
        label="histogram (density)",
    )
    sns.kdeplot(x=r, ax=ax, color=SERIES[0], linewidth=2, label="KDE", clip=(lo, hi))
    grid = np.linspace(lo, hi, 400)
    ax.plot(
        grid,
        stats.norm.pdf(grid, r.mean(), r.std()),
        color=SERIES[1],
        linewidth=1.5,
        label="normal, same mean/std",
    )
    ax.set_xlim(lo, hi)
    _percent_axis(ax, "x")
    ax.set_xlabel("Hourly return (%)")
    ax.set_ylabel("Density (1 / %)")
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    _titles(
        fig,
        ax,
        "Distribution of hourly returns",
        f"{len(r):,} valid 1h returns (consecutive candles only); x axis shows the "
        f"0.05-99.95% quantiles, {outside} returns lie outside",
    )
    return fig


def plot_returns_over_time(returns: pd.Series) -> Figure:
    """Chart 05 - valid 1h returns over time."""
    r = pd.Series(returns, dtype="float64").dropna()
    fig, ax = _figure()
    ax.plot(_naive_utc(r.index), r.to_numpy() * PCT, color=SERIES[0], linewidth=0.4)
    ax.axhline(0, color=AXIS, linewidth=0.8)
    _percent_axis(ax, "y", 1)
    ax.set_xlabel(TIME_LABEL)
    ax.set_ylabel("Hourly return (%)")
    _titles(
        fig,
        ax,
        "Hourly returns over time",
        f"{len(r):,} valid 1h returns; returns across gaps (weekends, breaks) excluded",
    )
    return fig


def plot_rolling_volatility(rolling: dict[int, pd.DataFrame]) -> Figure:
    """Chart 06 - rolling std of valid 1h returns for each window (percent per hour)."""
    fig, ax = _figure()
    notes = []
    for i, (window, table) in enumerate(sorted(rolling.items())):
        ax.plot(
            _naive_utc(table.index),
            table["volatility"].to_numpy() * PCT,
            color=SERIES[i % len(SERIES)],
            linewidth=0.7 if i == 0 else 1.4,
            label=f"{window} valid 1h returns",
        )
        notes.append(f"{window}: {table['crosses_closure'].mean():.0%}")
    _percent_axis(ax, "y", 2)
    ax.set_xlabel(TIME_LABEL)
    ax.set_ylabel("Std of hourly returns (% per hour)")
    ax.legend(frameon=False, fontsize=8, loc="upper left", title="window", title_fontsize=8)
    _titles(
        fig,
        ax,
        "Rolling volatility of hourly returns",
        "Windows count valid returns, not clock hours; share of windows spanning a "
        f"market closure > 3 h: {', '.join(notes)}. Not annualised.",
    )
    return fig


def plot_monthly_volatility(monthly: pd.DataFrame) -> Figure:
    """Chart 07 - std of valid 1h returns per calendar month (UTC)."""
    fig, ax = _figure()
    t = _naive_utc(monthly.index)
    vol = monthly["volatility"].to_numpy() * PCT
    ax.bar(t, vol, width=24, color=SERIES[0], linewidth=0)
    i_max = int(np.argmax(vol))
    _label_point(ax, t[i_max], vol[i_max], f"{t[i_max]:%Y-%m}: {vol[i_max]:.2f}%", dy=4)
    median = float(np.median(vol))
    ax.axhline(median, color=INK_SECONDARY, linewidth=1)
    ax.annotate(
        f"median month {median:.2f}%",
        (1.0, median),
        xycoords=("axes fraction", "data"),
        xytext=(-2, 4),
        textcoords="offset points",
        ha="right",
        fontsize=8,
        color=INK_SECONDARY,
        bbox={"facecolor": SURFACE, "edgecolor": "none", "pad": 1},
    )
    _percent_axis(ax, "y", 2)
    ax.set_xlabel("Month (UTC)")
    ax.set_ylabel("Std of hourly returns (% per hour)")
    _titles(
        fig,
        ax,
        "Monthly volatility of hourly returns",
        f"{len(monthly)} months; each bar = std of that month's valid 1h returns",
    )
    return fig


def plot_hour_weekday_heatmap(table: pd.DataFrame) -> Figure:
    """Chart 08 - mean absolute 1h return by weekday x UTC hour (blank = no candles)."""
    import seaborn as sns
    from matplotlib.colors import LinearSegmentedColormap

    data = table.dropna(how="all") * PCT
    cmap = LinearSegmentedColormap.from_list("seq_blue", SEQUENTIAL).with_extremes(bad=SURFACE)
    fig, ax = _figure(height=4.2)
    _style_axes(ax, grid_axis="")
    sns.heatmap(
        data,
        ax=ax,
        cmap=cmap,
        linewidths=1,
        linecolor=SURFACE,
        cbar_kws={"label": "Mean |hourly return| (%)", "shrink": 0.85},
    )
    ax.set_xlabel("Candle open hour (UTC)")
    ax.set_ylabel("Weekday (UTC)")
    ax.tick_params(axis="y", rotation=0)
    _titles(
        fig,
        ax,
        "Hourly volatility by weekday and hour",
        "Mean absolute valid 1h return per cell; blank = no valid 1h return (market "
        "closed, or the first candle after a break, whose change is a gap return)",
    )
    return fig


def plot_correlation_heatmap(
    corr: pd.DataFrame,
    method: str = "Pearson",
    title: str = "Correlation of candle variables",
    subtitle: str = "Same-candle variables only (no future data); *_pct = fraction of open",
) -> Figure:
    """Chart 09 - correlation matrix (values annotated when the matrix is small)."""
    import seaborn as sns
    from matplotlib.colors import LinearSegmentedColormap

    cmap = LinearSegmentedColormap.from_list("div", [DIVERGING_NEG, NEUTRAL, DIVERGING_POS])
    n = len(corr)
    size = max(7.0, min(16.0, 0.45 * n + 3))
    fig, ax = _figure(width=size + 1.5, height=size)
    _style_axes(ax, grid_axis="")
    mask = np.triu(np.ones(corr.shape, dtype=bool), k=1)
    sns.heatmap(
        corr,
        ax=ax,
        mask=mask,
        cmap=cmap,
        vmin=-1,
        vmax=1,
        center=0,
        annot=n <= 12,
        fmt=".2f",
        annot_kws={"fontsize": 8},
        linewidths=1 if n <= 12 else 0.5,
        linecolor=SURFACE,
        square=True,
        cbar_kws={"label": f"{method} correlation", "shrink": 0.75},
    )
    ax.tick_params(axis="x", rotation=45 if n <= 12 else 90, labelsize=8 if n <= 12 else 7)
    ax.tick_params(axis="y", rotation=0, labelsize=8 if n <= 12 else 7)
    _titles(fig, ax, title, subtitle)
    return fig


def plot_outliers(df: pd.DataFrame, outliers: pd.DataFrame) -> Figure:
    """Chart 10 - close price and 1h returns with statistical outlier candidates marked."""
    cand = outliers[outliers["is_candidate"]]
    fig, (ax_p, ax_r) = _figure(nrows=2, height=6.4, sharex=True, height_ratios=[1.3, 1])
    t = _naive_utc(df.index)
    ax_p.plot(t, df["close"].to_numpy(), color=SERIES[0], linewidth=0.7, label="close")
    ax_p.scatter(
        _naive_utc(cand.index),
        cand["close"],
        s=14,
        color=SERIES[1],
        edgecolor=SURFACE,
        linewidth=0.8,
        zorder=3,
        label="outlier candidate",
    )
    ax_p.set_ylabel(PRICE_LABEL)
    ax_p.legend(frameon=False, fontsize=8, loc="upper left")
    tr = _naive_utc(outliers.index)
    ax_r.scatter(
        tr,
        outliers["return"] * PCT,
        s=2,
        color=SERIES[0],
        alpha=0.35,
        linewidth=0,
        label="valid 1h return",
    )
    ax_r.scatter(
        _naive_utc(cand.index),
        cand["return"] * PCT,
        s=14,
        color=SERIES[1],
        edgecolor=SURFACE,
        linewidth=0.8,
        zorder=3,
        label="outlier candidate",
    )
    lower, upper = outliers.attrs.get("iqr_bounds", (None, None))
    if lower is not None:
        for b in (lower, upper):
            ax_r.axhline(b * PCT, color=INK_SECONDARY, linewidth=0.8)
        ax_r.annotate(
            "IQR fences",
            (tr[0], upper * PCT),
            xytext=(0, 3),
            textcoords="offset points",
            fontsize=8,
            color=INK_SECONDARY,
        )
    _percent_axis(ax_r, "y", 1)
    ax_r.set_ylabel("Hourly return (%)")
    ax_r.set_xlabel(TIME_LABEL)
    k = outliers.attrs.get("min_methods")
    rule = f">= {k} of 3 methods" if k else "the screening rule"
    _titles(
        fig,
        ax_p,
        "Statistical outlier candidates in hourly returns",
        f"{len(cand):,} of {len(outliers):,} returns flagged by {rule} (IQR, robust z, rolling "
        "robust z). Flagged only - large moves are usually real market events",
    )
    return fig


def plot_hourly_profile(profile: pd.DataFrame) -> Figure:
    """Chart 11 - mean and median absolute 1h return by UTC hour."""
    fig, ax = _figure()
    x = profile.index.to_numpy()
    ax.bar(x, profile["mean_abs_return"] * PCT, color=SERIES[0], width=0.7, label="mean")
    ax.scatter(
        x,
        profile["median_abs_return"] * PCT,
        color=SERIES[1],
        s=22,
        zorder=3,
        edgecolor=SURFACE,
        linewidth=1,
        label="median",
    )
    ax.set_xticks(range(24))
    _percent_axis(ax, "y", 2)
    ax.set_xlabel("Candle open hour (UTC)")
    ax.set_ylabel("|Hourly return| (%)")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    _titles(
        fig,
        ax,
        "Absolute hourly return by hour of day",
        "Valid 1h returns grouped by the open hour of the candle (UTC)",
    )
    return fig


def plot_weekday_profile(profile: pd.DataFrame) -> Figure:
    """Chart 12 - mean and median absolute 1h return by weekday (UTC)."""
    fig, ax = _figure(width=8, height=4.4)
    names = profile["weekday_name"].tolist()
    x = np.arange(len(names))
    ax.bar(x, profile["mean_abs_return"] * PCT, color=SERIES[0], width=0.6, label="mean")
    ax.scatter(
        x,
        profile["median_abs_return"] * PCT,
        color=SERIES[1],
        s=26,
        zorder=3,
        edgecolor=SURFACE,
        linewidth=1,
        label="median",
    )
    for xi, n in zip(x, profile["n_candles"], strict=True):
        ax.annotate(
            f"n={n:,}",
            (xi, 0),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            fontsize=7.5,
            color=SURFACE,
        )
    ax.set_xticks(x, names)
    _percent_axis(ax, "y", 2)
    ax.set_xlabel("Weekday of candle open time (UTC)")
    ax.set_ylabel("|Hourly return| (%)")
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    _titles(
        fig,
        ax,
        "Absolute hourly return by weekday",
        "Sunday holds only the first hours after the weekly open",
    )
    return fig


def plot_autocorrelation(acf_return: pd.DataFrame, acf_abs: pd.DataFrame) -> Figure:
    """Chart 13 - clock-lag autocorrelation of returns and absolute returns."""
    fig, axes = _figure(nrows=2, height=6, sharex=True)
    for ax, table, name in ((axes[0], acf_return, "return"), (axes[1], acf_abs, "|return|")):
        lags = table["lag_hours"].to_numpy()
        ax.vlines(lags, 0, table["acf"], color=SERIES[0], linewidth=2)
        ax.scatter(lags, table["acf"], color=SERIES[0], s=10, zorder=3)
        ax.fill_between(
            lags,
            -table["ci95"],
            table["ci95"],
            color=GRID,
            linewidth=0,
            label="approx. 95% white-noise band",
        )
        ax.axhline(0, color=AXIS, linewidth=0.8)
        ax.set_ylabel(f"ACF of {name}")
        ax.legend(frameon=False, fontsize=8, loc="upper right")
    axes[1].set_xlabel("Lag (hours, clock time)")
    _titles(
        fig,
        axes[0],
        "Autocorrelation of hourly returns",
        "Pairs exactly k hours apart only; |return| shows volatility clustering",
    )
    return fig


def plot_yearly_range(yearly: pd.DataFrame, data_end: pd.Timestamp | None = None) -> Figure:
    """Chart 14 - yearly low-high range with mean close per year.

    ``data_end`` (last candle time) is only used to mark the last year as partial.
    """
    fig, ax = _figure(width=9, height=4.6)
    years = yearly.index.astype(str).tolist()
    x = np.arange(len(years))
    ax.bar(
        x,
        yearly["high"] - yearly["low"],
        bottom=yearly["low"],
        width=0.55,
        color=SEQUENTIAL[1],
        linewidth=0,
        label="low-high range",
    )
    ax.scatter(
        x,
        yearly["mean_close"],
        color=SERIES[0],
        s=30,
        zorder=3,
        edgecolor=SURFACE,
        linewidth=1,
        label="mean close",
    )
    for xi, row in zip(x, yearly.itertuples(), strict=True):
        ax.annotate(
            f"{row.range_pct_of_low:.0%}",
            (xi, row.high),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            fontsize=8,
            color=INK_SECONDARY,
        )
    ax.set_xticks(x, years)
    ax.set_xlabel("Year (UTC)")
    ax.set_ylabel(PRICE_LABEL)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    subtitle = "Label = (high - low) / low of each calendar year (UTC)"
    if data_end is not None:
        end = pd.Timestamp(data_end).tz_convert("UTC")
        if (end.month, end.day) != (12, 31):
            subtitle += f"; {years[-1]} is partial (data ends {end:%Y-%m-%d})"
    _titles(fig, ax, "Yearly price range of XAUUSD", subtitle)
    return fig


# ---------------------------------------------------------------------------
# Feature engineering charts (step 02b)
# ---------------------------------------------------------------------------


def _tail(frame: pd.DataFrame, last_bars: int | None) -> pd.DataFrame:
    return frame.iloc[-last_bars:] if last_bars else frame


def plot_price_with_emas(
    features: pd.DataFrame, periods: tuple[int, ...] = (20, 50, 200), last_bars: int | None = 720
) -> Figure:
    """Close with EMA lines (one axis, same unit) for the most recent ``last_bars`` candles."""
    data = _tail(features, last_bars)
    t = _naive_utc(data.index)
    fig, ax = _figure()
    ax.plot(t, data["close"], color=INK_MUTED, linewidth=0.8, label="close")
    for i, n in enumerate(periods):
        col = f"ema_{n}"
        if col in data:
            ax.plot(t, data[col], color=SERIES[i % len(SERIES)], linewidth=1.4, label=f"EMA {n}")
    ax.set_xlabel(TIME_LABEL)
    ax.set_ylabel(PRICE_LABEL)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    _titles(
        fig,
        ax,
        "XAUUSD close and exponential moving averages",
        f"Last {len(data):,} H1 candles, {_date_range_text(data.index)}; EMAs use past bars only",
    )
    return fig


def plot_indicator(
    features: pd.DataFrame,
    column: str,
    label: str,
    last_bars: int | None = None,
    levels: tuple[float, ...] = (),
    percent: bool = False,
) -> Figure:
    """One indicator over time, with optional reference levels (e.g. RSI 30 / 70)."""
    data = _tail(features, last_bars)[column].dropna()
    fig, ax = _figure(height=4.0)
    scale = PCT if percent else 1.0
    ax.plot(_naive_utc(data.index), data.to_numpy() * scale, color=SERIES[0], linewidth=0.8)
    for level in levels:
        ax.axhline(level, color=INK_SECONDARY, linewidth=0.8)
        ax.annotate(
            f"{level:g}",
            (1.0, level),
            xycoords=("axes fraction", "data"),
            xytext=(-2, 3),
            textcoords="offset points",
            ha="right",
            fontsize=8,
            color=INK_SECONDARY,
        )
    if percent:
        _percent_axis(ax, "y", 2)
    ax.set_xlabel(TIME_LABEL)
    ax.set_ylabel(label + (" (%)" if percent else ""))
    _titles(fig, ax, label, f"{len(data):,} candles, {_date_range_text(data.index)}")
    return fig


def plot_macd(features: pd.DataFrame, last_bars: int | None = 720) -> Figure:
    """MACD line, signal and histogram (USD) for the most recent candles."""
    data = _tail(features, last_bars).dropna(subset=["macd_line", "macd_signal"])
    t = _naive_utc(data.index)
    fig, ax = _figure(height=4.2)
    hist = data["macd_hist"].to_numpy()
    ax.bar(
        t,
        hist,
        width=1 / 24 * 0.8,
        color=np.where(hist >= 0, SERIES[0], SERIES[1]),
        alpha=0.45,
        linewidth=0,
        label="histogram",
    )
    ax.plot(t, data["macd_line"], color=SERIES[0], linewidth=1.2, label="MACD line")
    ax.plot(t, data["macd_signal"], color=SERIES[1], linewidth=1.2, label="signal")
    ax.axhline(0, color=AXIS, linewidth=0.8)
    ax.set_xlabel(TIME_LABEL)
    ax.set_ylabel("MACD (USD)")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    _titles(fig, ax, "MACD (12, 26, 9)", f"Last {len(data):,} candles")
    return fig


def plot_target_returns(supervised: pd.DataFrame, horizons: tuple[int, ...] = (1, 4)) -> Figure:
    """Distribution of available target returns per horizon (percent)."""
    fig, ax = _figure()
    notes = []
    for i, h in enumerate(horizons):
        r = supervised[f"target_return_{h}h"].dropna() * PCT
        lo, hi = r.quantile(0.001), r.quantile(0.999)
        ax.hist(
            r.clip(lo, hi),
            bins=160,
            density=True,
            histtype="step",
            linewidth=1.6,
            color=SERIES[i % len(SERIES)],
            label=f"{h}h (n={len(r):,}, std {r.std():.3f}%)",
        )
        notes.append(f"{h}h clipped to [{lo:.2f}%, {hi:.2f}%]")
    _percent_axis(ax, "x", 1)
    ax.set_xlabel("Target return (%)")
    ax.set_ylabel("Density (1 / %)")
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    _titles(fig, ax, "Distribution of target returns", "; ".join(notes) + " for display only")
    return fig


def plot_split_timeline(candles: pd.DataFrame, split: Any) -> Figure:
    """Close price coloured by split, with the boundaries marked."""
    fig, ax = _figure()
    t = _naive_utc(candles.index)
    ax.plot(t, candles["close"], color=GRID, linewidth=0.8, label="not in a split")
    for i, (name, frame) in enumerate(split.frames().items()):
        ax.plot(
            _naive_utc(frame.index),
            frame["close"],
            linewidth=0.9,
            color=SERIES[i % len(SERIES)],
            label=f"{name} ({len(frame):,})",
        )
    for boundary in (split.boundaries.validation_start, split.boundaries.test_start):
        b = _naive_utc(pd.DatetimeIndex([boundary]))[0]
        ax.axvline(b, color=INK_SECONDARY, linewidth=1)
        ax.annotate(
            f"{b:%Y-%m-%d %H:%M}",
            (b, 1.0),
            xycoords=("data", "axes fraction"),
            xytext=(3, -12),
            textcoords="offset points",
            fontsize=8,
            color=INK_SECONDARY,
        )
    ax.set_xlabel(TIME_LABEL)
    ax.set_ylabel(PRICE_LABEL)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    _titles(
        fig,
        ax,
        "Chronological train / validation / test split",
        "Boundaries on prediction_origin; samples whose horizon crosses a boundary are purged",
    )
    return fig


def plot_missing_by_reason(feature_summary: dict[str, Any], top: int = 25) -> Figure:
    """Horizontal stacked bars: NaN count per feature split by reason (top features)."""
    rows = {
        f["name"]: f["missing_by_reason"] for f in feature_summary["features"] if f["missing_total"]
    }
    table = pd.DataFrame(rows).T
    table = table.loc[table.sum(axis=1).sort_values(ascending=False).index[:top]].iloc[::-1]
    fig, ax = _figure(height=max(4.0, 0.28 * len(table) + 1.5))
    _style_axes(ax, grid_axis="x")
    left = np.zeros(len(table))
    colors = {
        "warmup": SEQUENTIAL[2],
        "time_gap": SERIES[1],
        "undefined_division": SERIES[2],
        "unexplained": "#e34948",
    }
    for reason, color in colors.items():
        if reason in table and table[reason].sum():
            ax.barh(table.index, table[reason], left=left, color=color, label=reason, height=0.7)
            left += table[reason].to_numpy()
    ax.set_xlabel("Number of rows with NaN")
    ax.tick_params(axis="y", labelsize=7.5)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    _titles(
        fig,
        ax,
        "Missing feature values by reason",
        f"Top {len(table)} features by NaN count, all {feature_summary['rows_total']:,} candles",
    )
    return fig


# ---------------------------------------------------------------------------
# Batch generation
# ---------------------------------------------------------------------------


def generate_eda_figures(
    df: pd.DataFrame,
    tables: dict[str, pd.DataFrame],
    features: pd.DataFrame,
    outliers: pd.DataFrame,
    out_dir: Path,
    candlestick_bars: int = 120,
    dpi: int = 130,
) -> list[Path]:
    """Render every EDA chart into ``out_dir`` (PNG + one interactive HTML)."""
    rolling = {
        int(name.rsplit("_", 1)[1]): table
        for name, table in tables.items()
        if name.startswith("rolling_volatility_")
    }
    jobs: list[tuple[str, Callable[[], Any]]] = [
        ("01_price_history.png", lambda: plot_price_history(df)),
        ("02_candlestick_recent.png", lambda: plot_candlestick_static(df, candlestick_bars)),
        ("02_candlestick_recent.html", lambda: plot_candlestick(df, candlestick_bars)),
        ("03_price_distribution.png", lambda: plot_price_distribution(df)),
        ("04_return_distribution.png", lambda: plot_return_distribution(features["return"])),
        ("05_returns_over_time.png", lambda: plot_returns_over_time(features["return"])),
        ("06_rolling_volatility.png", lambda: plot_rolling_volatility(rolling)),
        (
            "07_monthly_volatility.png",
            lambda: plot_monthly_volatility(tables["monthly_volatility"]),
        ),
        (
            "08_hour_weekday_heatmap.png",
            lambda: plot_hour_weekday_heatmap(tables["hour_weekday_abs_return"]),
        ),
        (
            "09_correlation_heatmap.png",
            lambda: plot_correlation_heatmap(tables["correlation_pearson"]),
        ),
        ("10_outliers.png", lambda: plot_outliers(df, outliers)),
        ("11_hourly_profile.png", lambda: plot_hourly_profile(tables["hourly_profile"])),
        ("12_weekday_profile.png", lambda: plot_weekday_profile(tables["weekday_profile"])),
        (
            "13_autocorrelation.png",
            lambda: plot_autocorrelation(tables["acf_return"], tables["acf_abs_return"]),
        ),
        ("14_yearly_range.png", lambda: plot_yearly_range(tables["yearly_summary"], df.index[-1])),
    ]
    written = []
    for name, make in jobs:
        fig = make()
        written.append(save_figure(fig, out_dir / name, dpi=dpi))
        logger.info("Saved figure %s", out_dir / name)
    return written
