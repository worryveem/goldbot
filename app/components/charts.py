"""Plotly figures of the dashboard (pure functions: data in, ``go.Figure`` out).

Conventions: actual prices in gold, forecasts in blue with distinct markers, up / down
candles in green / red (price direction only - never a statement about model quality).
Only real candles are drawn: long ranges are shown as OHLC *aggregates* of real candles
(clearly labelled), never interpolated or filled.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

COLORS = {
    "gold": "#D4AF37",
    "blue": "#4C9BE8",
    "up": "#26A69A",
    "down": "#EF5350",
    "gray": "#8A94A6",
    "grid": "rgba(138,148,166,0.15)",
    "text": "#E6E9EF",
}
SERIES = ["#D4AF37", "#4C9BE8", "#B48EF0", "#4DD0A1", "#F0A35E", "#8A94A6", "#E57373"]
MODEL_COLORS = {
    "naive": "#8A94A6",
    "xgb_direct": "#F0A35E",
    "xgb_return": "#B48EF0",
    "lstm": "#4DD0A1",
    "gru": "#4C9BE8",
}
AGGREGATION_RULES: tuple[tuple[str, str], ...] = (
    ("4h", "4-hour"),
    ("1D", "daily"),
    ("1W", "weekly"),
)


def style(fig: go.Figure, height: int = 420, *, legend: bool = True) -> go.Figure:
    """Shared dark layout."""
    fig.update_layout(
        height=height,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": COLORS["text"], "size": 12},
        margin={"l": 10, "r": 10, "t": 36, "b": 10},
        hovermode="x unified",
        showlegend=legend,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
    )
    fig.update_xaxes(gridcolor=COLORS["grid"], zeroline=False)
    fig.update_yaxes(gridcolor=COLORS["grid"], zeroline=False)
    return fig


def thin(frame: pd.DataFrame | pd.Series, max_points: int):
    """Every k-th row so that at most ``max_points`` remain (display only)."""
    if len(frame) <= max_points:
        return frame
    step = int(np.ceil(len(frame) / max_points))
    return frame.iloc[::step]


def aggregate_ohlc(candles: pd.DataFrame, max_bars: int) -> tuple[pd.DataFrame, str | None]:
    """Real H1 candles, or OHLC aggregates of them when there are more than ``max_bars``."""
    if len(candles) <= max_bars:
        return candles, None
    for rule, label in AGGREGATION_RULES:
        agg = (
            candles.resample(rule, label="left", closed="left")
            .agg(
                {
                    "open": "first",
                    "high": "max",
                    "low": "min",
                    "close": "last",
                    "tick_volume": "sum",
                }
            )
            .dropna(subset=["open", "close"])
        )
        if len(agg) <= max_bars:
            return agg, label
    return agg, AGGREGATION_RULES[-1][1]


def aggregate_last(frame: pd.DataFrame, label: str) -> pd.DataFrame:
    """Last real value per aggregation period (same bins as ``aggregate_ohlc``)."""
    rule = dict((lbl, r) for r, lbl in AGGREGATION_RULES)[label]
    return frame.resample(rule, label="left", closed="left").last()


def candlestick(
    candles: pd.DataFrame,
    *,
    overlays: dict[str, pd.Series] | None = None,
    panels: Sequence[str] = (),
    indicators: pd.DataFrame | None = None,
    volume: bool = False,
    height: int = 520,
) -> go.Figure:
    """Candlestick + optional overlays (EMA / SMA) and indicator panels (RSI / MACD / ATR)."""
    rows = 1 + int(volume) + len(panels)
    heights = [0.58] + [0.42 / (rows - 1)] * (rows - 1) if rows > 1 else [1.0]
    titles = [""] + (["Tick volume"] if volume else []) + list(panels)
    fig = make_subplots(
        rows=rows,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=heights,
        subplot_titles=titles,
    )
    fig.add_trace(
        go.Candlestick(
            x=candles.index,
            open=candles["open"],
            high=candles["high"],
            low=candles["low"],
            close=candles["close"],
            name="XAUUSD",
            increasing_line_color=COLORS["up"],
            decreasing_line_color=COLORS["down"],
        ),
        row=1,
        col=1,
    )
    for i, (name, series) in enumerate((overlays or {}).items()):
        fig.add_trace(
            go.Scatter(
                x=series.index,
                y=series,
                name=name,
                mode="lines",
                line={"width": 1.3, "color": SERIES[(i + 1) % len(SERIES)]},
            ),
            row=1,
            col=1,
        )
    row = 2
    if volume:
        colors = np.where(candles["close"] >= candles["open"], COLORS["up"], COLORS["down"])
        fig.add_trace(
            go.Bar(
                x=candles.index,
                y=candles["tick_volume"],
                name="Tick volume",
                marker_color=colors,
                opacity=0.6,
            ),
            row=row,
            col=1,
        )
        row += 1
    ind = indicators if indicators is not None else pd.DataFrame(index=candles.index)
    for panel in panels:
        if panel == "RSI 14" and "rsi_14" in ind:
            fig.add_trace(_line(ind["rsi_14"], "RSI 14", COLORS["gold"]), row=row, col=1)
            for level in (30, 70):
                fig.add_hline(y=level, line_dash="dot", line_color=COLORS["gray"], row=row, col=1)
        elif panel == "MACD" and {"macd_line", "macd_signal", "macd_hist"} <= set(ind.columns):
            fig.add_trace(
                go.Bar(
                    x=ind.index,
                    y=ind["macd_hist"],
                    name="MACD hist",
                    marker_color=COLORS["gray"],
                ),
                row=row,
                col=1,
            )
            fig.add_trace(_line(ind["macd_line"], "MACD", COLORS["blue"]), row=row, col=1)
            fig.add_trace(_line(ind["macd_signal"], "Signal", COLORS["gold"]), row=row, col=1)
        elif panel == "ATR 14" and "atr_14" in ind:
            fig.add_trace(_line(ind["atr_14"], "ATR 14 (USD)", COLORS["blue"]), row=row, col=1)
        row += 1
    fig.update_layout(xaxis_rangeslider_visible=False)
    return style(fig, height + 140 * (rows - 1))


def _line(series: pd.Series, name: str, color: str, dash: str | None = None) -> go.Scatter:
    return go.Scatter(
        x=series.index,
        y=series,
        name=name,
        mode="lines",
        line={"width": 1.4, "color": color, "dash": dash},
    )


def forecast_chart(close: pd.Series, forecasts: Iterable, *, height: int = 460) -> go.Figure:
    """Historical close + last closed candle + forecast points at their target times.

    The x position of a price is the candle's *close* time (open + 1h), so the last actual
    point sits at the prediction origin and a forecast at its target time. Forecasts are
    separate markers; the dashed connector only shows direction, not a predicted path.
    """
    fig = go.Figure()
    x = close.index + pd.Timedelta(hours=1)
    fig.add_trace(
        go.Scatter(
            x=x,
            y=close,
            name="Actual close (H1)",
            mode="lines",
            line={"color": COLORS["gold"]},
        )
    )
    if len(close):
        fig.add_trace(
            go.Scatter(
                x=[x[-1]],
                y=[close.iloc[-1]],
                name="Last closed candle",
                mode="markers",
                marker={
                    "color": COLORS["gold"],
                    "size": 11,
                    "line": {"width": 2, "color": "white"},
                },
            )
        )
        fig.add_vline(x=x[-1], line_dash="dot", line_color=COLORS["gray"])
        fig.add_annotation(
            x=x[-1],
            y=1,
            yref="paper",
            text="Prediction origin",
            showarrow=False,
            xanchor="right",
            font={"color": COLORS["gray"], "size": 11},
        )
    symbols = {1: "diamond", 4: "star"}
    for f in forecasts:
        if not f.has_value:
            continue
        fig.add_trace(
            go.Scatter(
                x=[f.prediction_origin, f.target_time],
                y=[f.current_close, f.predicted_close],
                mode="lines",
                line={"color": COLORS["blue"], "dash": "dash", "width": 1},
                hoverinfo="skip",
                showlegend=False,
            )
        )
        fig.add_trace(
            go.Scatter(
                x=[f.target_time],
                y=[f.predicted_close],
                mode="markers",
                name=f"Forecast {f.horizon_hours}H ({f.model_label})",
                marker={
                    "symbol": symbols.get(f.horizon_hours, "circle"),
                    "size": 14,
                    "color": COLORS["blue"] if f.is_live else COLORS["gray"],
                    "line": {"width": 1, "color": "white"},
                },
                hovertemplate=(
                    f"{f.horizon_hours}H forecast: %{{y:,.2f}}<br>target %{{x}}<extra></extra>"
                ),
            )
        )
    if len(close):
        last_target = max([f.target_time for f in forecasts if f.has_value], default=x[-1])
        fig.add_vrect(
            x0=x[-1],
            x1=last_target,
            fillcolor="rgba(76,155,232,0.06)",
            line_width=0,
            annotation_text="no actual data yet",
            annotation_position="bottom right",
            annotation_font={"color": COLORS["gray"], "size": 10},
        )
    fig.update_yaxes(title="USD")
    return style(fig, height)


def metric_bars(table: pd.DataFrame, metric: str, title: str, *, fmt: str = ".3f") -> go.Figure:
    """Bar per model for one metric of a comparison table."""
    colors = [MODEL_COLORS.get(k, COLORS["gray"]) for k in table["model_key"]]
    fig = go.Figure(
        go.Bar(
            x=table["model"],
            y=table[metric],
            marker_color=colors,
            text=[f"{v:{fmt}}" if pd.notna(v) else "N/A" for v in table[metric]],
            textposition="outside",
        )
    )
    fig.update_layout(title=title)
    return style(fig, 340, legend=False)


def actual_vs_predicted(frames: dict[str, pd.DataFrame], labels: dict[str, str]) -> go.Figure:
    """Actual close and each model's predicted close at the target time."""
    fig = go.Figure()
    first = next(iter(frames.values()))
    fig.add_trace(
        go.Scatter(
            x=first["target_time"],
            y=first["actual_close"],
            name="Actual",
            mode="lines",
            line={"color": COLORS["gold"], "width": 2},
        )
    )
    for name, f in frames.items():
        key = name.rsplit("_", 1)[0]
        fig.add_trace(
            go.Scatter(
                x=f["target_time"],
                y=f["predicted_close"],
                name=labels.get(name, name),
                mode="lines",
                line={"width": 1.2, "color": MODEL_COLORS.get(key), "dash": "dot"},
            )
        )
    fig.update_yaxes(title="USD")
    return style(fig, 420)


def error_distribution(frames: dict[str, pd.DataFrame], labels: dict[str, str]) -> go.Figure:
    """Histogram of errors (predicted - actual), central 99% shown."""
    fig = go.Figure()
    all_errors = pd.concat([f["error"] for f in frames.values()])
    lo, hi = np.nanpercentile(all_errors, [0.5, 99.5]) if len(all_errors) else (-1, 1)
    for name, f in frames.items():
        key = name.rsplit("_", 1)[0]
        e = f["error"][(f["error"] >= lo) & (f["error"] <= hi)]
        fig.add_trace(
            go.Histogram(
                x=e,
                name=labels.get(name, name),
                opacity=0.55,
                nbinsx=80,
                marker_color=MODEL_COLORS.get(key),
            )
        )
    fig.update_layout(barmode="overlay")
    fig.update_xaxes(title="Error = predicted - actual (USD), central 99%")
    return style(fig, 380)


def residuals(
    frames: dict[str, pd.DataFrame], labels: dict[str, str], max_points: int
) -> go.Figure:
    """Errors over time (thinned for display)."""
    fig = go.Figure()
    for name, f in frames.items():
        key = name.rsplit("_", 1)[0]
        t = thin(f[["target_time", "error"]], max_points)
        fig.add_trace(
            go.Scattergl(
                x=t["target_time"],
                y=t["error"],
                name=labels.get(name, name),
                mode="markers",
                marker={"size": 3, "color": MODEL_COLORS.get(key)},
            )
        )
    fig.add_hline(y=0, line_color=COLORS["gray"])
    fig.update_yaxes(title="Error (USD)")
    return style(fig, 380)


def loss_curves(histories: dict[str, pd.DataFrame]) -> go.Figure:
    """Train / validation (monitor) loss per epoch of the selected LSTM / GRU trials."""
    fig = go.Figure()
    for i, (name, h) in enumerate(histories.items()):
        color = SERIES[(i + 1) % len(SERIES)]
        fig.add_trace(
            go.Scatter(
                x=h["epoch"],
                y=h["train_loss"],
                name=f"{name} train",
                mode="lines+markers",
                line={"color": color},
            )
        )
        if "monitor_loss" in h:
            fig.add_trace(
                go.Scatter(
                    x=h["epoch"],
                    y=h["monitor_loss"],
                    name=f"{name} validation",
                    mode="lines+markers",
                    line={"color": color, "dash": "dash"},
                )
            )
    fig.update_xaxes(title="Epoch")
    fig.update_yaxes(title="Loss (scaled target)")
    return style(fig, 380)


def series_line(series: pd.Series, title: str, color: str = COLORS["blue"], height: int = 320):
    """Simple line chart."""
    fig = go.Figure(_line(series, title, color))
    fig.update_layout(title=title)
    return style(fig, height, legend=False)


def bars(x: Sequence, y: Sequence, title: str, color: str = COLORS["blue"], height: int = 320):
    """Simple bar chart."""
    fig = go.Figure(go.Bar(x=list(x), y=list(y), marker_color=color))
    fig.update_layout(title=title)
    return style(fig, height, legend=False)


def histogram(values: pd.Series, title: str, nbins: int = 120, height: int = 320) -> go.Figure:
    """Histogram of a series."""
    fig = go.Figure(go.Histogram(x=values.dropna(), nbinsx=nbins, marker_color=COLORS["gold"]))
    fig.update_layout(title=title)
    return style(fig, height, legend=False)


def logged_forecasts(history: pd.DataFrame) -> go.Figure:
    """Predicted vs actual close of the evaluated live forecasts."""
    fig = go.Figure()
    ev = history[history["status"] == "Evaluated"].sort_values("target_time")
    fig.add_trace(
        go.Scatter(
            x=ev["target_time"],
            y=ev["actual_close"],
            name="Actual close",
            mode="markers",
            marker={"color": COLORS["gold"], "size": 8},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=ev["target_time"],
            y=ev["predicted_close"],
            name="Predicted close",
            mode="markers",
            marker={"color": COLORS["blue"], "symbol": "diamond", "size": 8},
        )
    )
    fig.update_yaxes(title="USD")
    return style(fig, 360)
