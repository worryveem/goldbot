"""Number / timestamp formatting for the UI (UTC first, optional local display zone)."""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

NA = "N/A"


def is_missing(value: Any) -> bool:
    """None, NaN or NaT."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def price(value: Any, decimals: int = 2) -> str:
    """``3,904.34``."""
    return NA if is_missing(value) else f"{float(value):,.{decimals}f}"


def signed(value: Any, decimals: int = 2) -> str:
    """``+1.23`` / ``-0.50``."""
    return NA if is_missing(value) else f"{float(value):+,.{decimals}f}"


def pct(value: Any, decimals: int = 3, *, ratio: bool = False, sign: bool = True) -> str:
    """Percent; ``ratio=True`` multiplies by 100 first."""
    if is_missing(value):
        return NA
    v = float(value) * (100 if ratio else 1)
    return f"{v:+.{decimals}f}%" if sign else f"{v:.{decimals}f}%"


def number(value: Any, decimals: int = 4) -> str:
    """Plain number."""
    if is_missing(value):
        return NA
    v = float(value)
    return NA if not math.isfinite(v) else f"{v:,.{decimals}f}"


def integer(value: Any) -> str:
    """``40,438``."""
    return NA if is_missing(value) else f"{int(value):,}"


def ts(value: Any, local_tz: str | None = None) -> str:
    """``2026-11-13 05:00 UTC`` (+ local time in parentheses when ``local_tz`` is given)."""
    if is_missing(value):
        return NA
    t = pd.Timestamp(value)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    text = f"{t:%Y-%m-%d %H:%M} UTC"
    if local_tz:
        local = t.tz_convert(local_tz)
        text += f" ({local:%Y-%m-%d %H:%M} {local_tz.split('/')[-1].replace('_', ' ')})"
    return text


def hours(value: Any) -> str:
    """``20.7 h``."""
    return NA if is_missing(value) else f"{float(value):,.1f} h"
