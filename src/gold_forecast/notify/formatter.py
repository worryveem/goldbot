"""Telegram message text of one trade signal (TG-02, TG-03, TG-10, TG-13...TG-16).

Pure functions (ENG-12): the text depends only on the ``TradeSignal``, the trusted tick size of
its symbol and the settings. Every number is read from the signal (Risk plan values copied by
the Signal Engine - ARC-07); nothing is recomputed. Display rounding only:

- prices use the decimals of ``trade_tick_size`` (TG-14); SL / TP are already on the tick grid
  (RISK-016) and must stay there; the executable Entry band is widened outward (``entry_low``
  down, ``entry_high`` up - TG-14, Q-111);
- R:R = ``rr`` (= ``rr_net``), 2 decimals rounded down (TG-15);
- leverage = ``leverage_theoretical`` rounded down to an integer, below 1 -> ``N/A``, no exchange
  cap (TG-15); labelled with the reference contract (TG-16);
- three extra lines: signal id, touch time in UTC, disclaimer with the price source (TG-13,
  TG-16). The header shows the execution timeframe (``BTCUSDT | M15 | BUY``, TG-03 as amended
  by DEC-M15-001); no entry method, source, status or reason (TG-03).

Plain text (``parse_mode`` none, D-020): Telegram does not parse entities, so no character needs
escaping and a symbol cannot inject formatting. Anything that would make the text wrong or
incomplete raises ``MessageFormatError`` instead of producing a message (fail closed).
"""

from __future__ import annotations

import math
import unicodedata
from decimal import Decimal

from gold_forecast.market_data.models import EXECUTION_TIMEFRAMES
from gold_forecast.notify.settings import TELEGRAM_MAX_MESSAGE_CHARS, TelegramSettings
from gold_forecast.signals.models import TradeSignal
from gold_forecast.strategy.risk.pricing import RoundDirection, round_to_tick
from gold_forecast.strategy.trendline.filters import Side

DISCLAIMER = "Tín hiệu tham khảo — không tự đặt lệnh."  # TG-13 (owner wording)
NOT_AVAILABLE = "N/A"  # TG-15
_SNAP = 1e-9  # float noise tolerance when flooring an already-exact value
_MAX_SYMBOL_CHARS = 32


class MessageFormatError(ValueError):
    """The signal cannot be shown completely and correctly (nothing must be sent)."""


def price_decimals(tick_size: float) -> int:
    """Number of decimals of the tick size (0.01 -> 2, 0.05 -> 2, 0.5 -> 1, 1 -> 0). TG-14."""
    if tick_size is None or not math.isfinite(tick_size) or tick_size <= 0:
        raise MessageFormatError(f"invalid trade_tick_size {tick_size!r}")
    exponent = Decimal(repr(float(tick_size))).normalize().as_tuple().exponent
    return max(0, -int(exponent))


def _on_grid(value: float, tick: float) -> bool:
    ticks = value / tick
    return abs(ticks - round(ticks)) <= 1e-6


def format_price(value: float, tick_size: float, direction: RoundDirection | None = None) -> str:
    """``value`` on the tick grid with the tick decimals. Implements TG-14.

    ``direction`` None: the value must already be on the grid (SL / TP, RISK-016) - otherwise
    ``MessageFormatError``. ``UP`` / ``DOWN``: conservative display rounding (Entry band).
    """
    if value is None or not math.isfinite(value) or value <= 0:
        raise MessageFormatError(f"price {value!r} is not a finite positive number")
    d = price_decimals(tick_size)
    if direction is None:
        if not _on_grid(value, tick_size):
            raise MessageFormatError(f"price {value!r} is not on the tick grid {tick_size!r}")
        ticks = round(value / tick_size)  # removes float noise only
    else:
        ticks = round(round_to_tick(value, tick_size, direction) / tick_size)
    shown = Decimal(ticks) * Decimal(repr(float(tick_size)))
    return f"{shown:.{d}f}"


def _floor(value: float, decimals: int) -> float:
    scale = 10**decimals
    scaled = value * scale
    nearest = round(scaled)
    n = nearest if abs(scaled - nearest) <= _SNAP * max(1.0, abs(scaled)) else math.floor(scaled)
    return n / scale


def format_rr(rr: float) -> str:
    """Net R:R with 2 decimals rounded down (3.2526 -> ``3.25``). Implements TG-15."""
    if rr is None or not math.isfinite(rr) or rr <= 0:
        raise MessageFormatError(f"R:R {rr!r} is not a finite positive number")
    return f"{_floor(rr, 2):.2f}"


def format_leverage(leverage_theoretical: float | None) -> str:
    """Theoretical leverage rounded down to an integer (``52x``); below 1 or unusable -> ``N/A``.

    Implements TG-15 (Q-100): no exchange maximum is applied (no data, no API call); never an
    invented number (LEV-004).
    """
    v = leverage_theoretical
    if v is None or isinstance(v, bool) or not math.isfinite(v) or v <= 0:
        return NOT_AVAILABLE
    n = int(_floor(v, 0))
    return NOT_AVAILABLE if n < 1 else f"{n}x"


def _plain(value: str, name: str, limit: int) -> str:
    """A one-line printable label (no control / format characters, bounded length)."""
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise MessageFormatError(f"{name} must be a non-empty label of at most {limit} chars")
    # review R2 (Prompt #18): line / paragraph separators (Zl, Zp) would add message lines
    if any(
        unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp")
        for ch in value
    ):
        raise MessageFormatError(f"{name} contains control or line separator characters")
    if value != value.strip():
        raise MessageFormatError(f"{name} has leading or trailing whitespace")
    return value


def format_signal_message(
    signal: TradeSignal, *, tick_size: float, settings: TelegramSettings
) -> str:
    """Plain-text Telegram message of ``signal``. Implements TG-02, TG-03, TG-10, TG-13...TG-16.

    Lines: ``{symbol} | {timeframe} | {side}`` (DEC-M15-001), ``Xu hướng``, ``Entry`` (band),
    ``SL``, ``TP``, ``R:R``, ``Leverage (<exchange> <contract>, tham khảo)``, ``ID``,
    ``Time`` (touch, UTC), disclaimer.
    """
    if not isinstance(signal, TradeSignal):
        raise MessageFormatError("only a TradeSignal can be formatted")
    symbol = _plain(signal.symbol, "symbol", _MAX_SYMBOL_CHARS)
    contract = _plain(signal.leverage.contract, "leverage contract", _MAX_SYMBOL_CHARS)
    side = signal.side
    if side not in (Side.BUY, Side.SELL):
        raise MessageFormatError(f"unknown side {side!r}")
    expected_label = "UPTREND" if side is Side.BUY else "DOWNTREND"
    if signal.trend_label != expected_label:
        raise MessageFormatError("trend label does not match the side")
    entry_low = format_price(signal.entry_low, tick_size, RoundDirection.DOWN)
    entry_high = format_price(signal.entry_high, tick_size, RoundDirection.UP)
    sl = format_price(signal.sl_price, tick_size)
    tp = format_price(signal.tp_price, tick_size)
    lo, hi, slv, tpv = (float(x) for x in (entry_low, entry_high, sl, tp))
    ordered = (slv < lo <= hi < tpv) if side is Side.BUY else (tpv < lo <= hi < slv)
    if not ordered:
        raise MessageFormatError("displayed SL / Entry / TP are not in order for the side")
    if signal.timeframe not in EXECUTION_TIMEFRAMES:
        raise MessageFormatError(f"{signal.timeframe!r} is not an execution timeframe")
    if signal.leverage.side is not side:
        raise MessageFormatError("leverage side differs from the signal side")
    when = signal.touched_at.tz_convert("UTC").strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"{symbol} | {signal.timeframe.value} | {side.value}",  # TG-03 / DEC-M15-001
        f"Xu hướng: {signal.trend_label}",
        f"Entry: {entry_low} - {entry_high}",
        f"SL: {sl}",
        f"TP: {tp}",
        f"R:R: {format_rr(signal.rr)}",
        f"Leverage ({settings.leverage_exchange_label} {contract}, tham khảo): "
        f"{format_leverage(signal.leverage.leverage_theoretical)}",
        f"ID: {signal.signal_id}",
        f"Time: {when}",
        f"{DISCLAIMER} Giá theo nguồn dữ liệu {settings.price_source_label}, "
        "có thể lệch giá sàn giao dịch.",
    ]
    text = "\n".join(lines)
    if len(text) > TELEGRAM_MAX_MESSAGE_CHARS:
        raise MessageFormatError("message exceeds the Telegram length limit")
    return text
