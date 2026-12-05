"""Telegram message formatter (TG-02, TG-03, TG-10, TG-13...TG-16; owner decision DEC-TG-001).

Expected texts are written by hand from the scenario E fixture values (``risk_fixtures``):
BUY band [97.575, 98.39999999999999] -> ``97.57 - 98.40`` (outward), SL 96.52, TP 104.60,
rr_net 3.2526 -> ``3.25``, leverage 52.34 -> ``52x``; SELL band [101.9, 102.725] ->
``101.90 - 102.73``, SL 103.98, TP 95.40, 3.0857 -> ``3.08``, 48.99 -> ``48x``. Fixture values,
not live quotes.
"""

from __future__ import annotations

import dataclasses
import math

import pytest

from gold_forecast.notify import (
    DISCLAIMER,
    MessageFormatError,
    format_leverage,
    format_price,
    format_rr,
    format_signal_message,
    price_decimals,
)
from gold_forecast.notify import formatter as formatter_module
from gold_forecast.strategy.risk.pricing import RoundDirection
from notify_fixtures import LIVE_SIM, TICK, ready
from notify_fixtures import signal_variant as variant

pytestmark = pytest.mark.usefixtures("no_network")

BUY_TEXT = (
    "XAUUSD | H1 | BUY\n"
    "Xu hướng: UPTREND\n"
    "Entry: 97.57 - 98.40\n"
    "SL: 96.52\n"
    "TP: 104.60\n"
    "R:R: 3.25\n"
    "Leverage (Binance BTCUSDT, tham khảo): 52x\n"
    "ID: sig_964577aec85f070fb3187b64\n"
    "Time: 2026-01-14 07:05 UTC\n"
    "Tín hiệu tham khảo — không tự đặt lệnh. Giá theo nguồn dữ liệu Binance BTCUSDT Perpetual, "
    "có thể lệch giá sàn giao dịch."
)
SELL_TEXT = (
    "XAUUSD | H1 | SELL\n"
    "Xu hướng: DOWNTREND\n"
    "Entry: 101.90 - 102.73\n"
    "SL: 103.98\n"
    "TP: 95.40\n"
    "R:R: 3.08\n"
    "Leverage (Binance BTCUSDT, tham khảo): 48x\n"
    "ID: sig_d43773f7b2a9a4c5b0711524\n"
    "Time: 2026-01-14 07:05 UTC\n"
    "Tín hiệu tham khảo — không tự đặt lệnh. Giá theo nguồn dữ liệu Binance BTCUSDT Perpetual, "
    "có thể lệch giá sàn giao dịch."
)


def fmt(item, tick: float = TICK, settings=LIVE_SIM) -> str:  # noqa: ANN001
    signal = getattr(item, "signal", item)  # a SignalDecision or a TradeSignal
    return format_signal_message(signal, tick_size=tick, settings=settings)


def test_tg_02_tg_10_tg_13_buy_message_exact_text():
    assert fmt(ready("buy")) == BUY_TEXT


def test_tg_02_tg_10_tg_13_sell_message_exact_text():
    assert fmt(ready("sell")) == SELL_TEXT


@pytest.mark.parametrize("kind", ["buy", "sell"])
def test_tg_03_message_has_no_reason_status_or_internal_id(kind):
    """TG-03 as amended by DEC-M15-001: the execution timeframe is shown in the header only."""
    d = ready(kind)
    text = fmt(d)
    s = d.signal
    assert text.splitlines()[0] == f"XAUUSD | H1 | {s.side.value}"
    assert text.count("H1") == 1
    forbidden = [
        "H4",
        "M15",
        "timeframe",
        "Method",
        "CORRECTION",
        "TRENDLINE",
        "RETEST",
        "HL_LH",
        "READY",
        "CREATED",
        "BLOCKED",
        "quote",
        s.setup_identity,
        s.plan_id,
        s.touch_event_id,
        s.reference_candidate_id,
        *s.candidate_ids,
        *s.sources,
    ]
    for word in forbidden:
        assert word not in text, word
    assert len(text.splitlines()) == 10  # TG-02 + TG-10 + the three TG-13 lines, nothing else


def test_tg_02_side_and_trend_label_follow_the_signal():
    assert fmt(ready("buy")).splitlines()[:2] == ["XAUUSD | H1 | BUY", "Xu hướng: UPTREND"]
    assert fmt(ready("sell")).splitlines()[:2] == ["XAUUSD | H1 | SELL", "Xu hướng: DOWNTREND"]


def test_formatter_reads_values_and_does_not_modify_the_signal():
    d = ready("buy")
    before = d.signal.to_dict()
    assert fmt(d) == fmt(d)  # pure, deterministic
    assert d.signal.to_dict() == before


@pytest.mark.parametrize(
    ("tick", "decimals"),
    [(0.01, 2), (0.05, 2), (0.1, 1), (0.25, 2), (0.5, 1), (1.0, 0), (5.0, 0), (1e-5, 5)],
)
def test_tg_14_price_decimals_come_from_the_tick_size(tick, decimals):
    assert price_decimals(tick) == decimals


@pytest.mark.parametrize("bad", [0.0, -0.01, math.nan, math.inf, None])
def test_tg_14_invalid_tick_size_is_refused(bad):
    with pytest.raises(MessageFormatError):
        price_decimals(bad)


@pytest.mark.parametrize(
    ("value", "tick", "direction", "shown"),
    [
        (96.52000000000001, 0.01, None, "96.52"),  # on the grid up to float noise
        (104.6, 0.01, None, "104.60"),
        (97.575, 0.01, RoundDirection.DOWN, "97.57"),  # TG-14 entry_low down
        (98.39999999999999, 0.01, RoundDirection.UP, "98.40"),  # noise, not a new tick
        (98.40000000000001, 0.01, RoundDirection.UP, "98.40"),
        (102.725, 0.01, RoundDirection.UP, "102.73"),  # TG-14 entry_high up
        (100.03, 0.05, RoundDirection.DOWN, "100.00"),
        (100.03, 0.05, RoundDirection.UP, "100.05"),
        (3000.4, 1.0, RoundDirection.DOWN, "3000"),
        (1.234567, 1e-5, RoundDirection.UP, "1.23457"),
    ],
)
def test_tg_14_price_display(value, tick, direction, shown):
    assert format_price(value, tick, direction) == shown


@pytest.mark.parametrize("bad", [96.525, math.nan, math.inf, 0.0, -1.0, None])
def test_tg_14_sl_tp_must_be_finite_and_on_the_grid(bad):
    with pytest.raises(MessageFormatError):
        format_price(bad, 0.01)


@pytest.mark.parametrize(
    ("rr", "shown"),
    [
        (3.252631578947355, "3.25"),
        (3.0857142857142685, "3.08"),
        (2.0, "2.00"),
        (2.019, "2.01"),
        (2.9999999999996, "3.00"),  # float noise of an exact 3.00
        (12.3456, "12.34"),
    ],
)
def test_tg_15_rr_two_decimals_rounded_down(rr, shown):
    assert format_rr(rr) == shown


@pytest.mark.parametrize("bad", [math.nan, math.inf, 0.0, -2.0, None])
def test_tg_15_invalid_rr_is_refused(bad):
    with pytest.raises(MessageFormatError):
        format_rr(bad)


@pytest.mark.parametrize(
    ("lev", "shown"),
    [
        (52.34042553191501, "52x"),
        (52.99, "52x"),
        (53.00000000000001, "53x"),
        (1.0, "1x"),
        (0.99, "N/A"),
        (0.0, "N/A"),
        (-3.0, "N/A"),
        (math.nan, "N/A"),
        (math.inf, "N/A"),
        (None, "N/A"),
    ],
)
def test_tg_15_leverage_floor_integer_or_not_available(lev, shown):
    assert format_leverage(lev) == shown


def test_tg_15_unusable_leverage_shows_na_and_keeps_every_risk_line():
    d = variant(ready("buy"), leverage_changes={"leverage_theoretical": math.nan})
    lines = fmt(d).splitlines()
    assert lines[6] == "Leverage (Binance BTCUSDT, tham khảo): N/A"
    assert lines[3:6] == ["SL: 96.52", "TP: 104.60", "R:R: 3.25"]


def test_tg_15_leverage_below_one_is_not_available():
    d = variant(ready("sell"), leverage_changes={"leverage_theoretical": 0.4})
    assert fmt(d).splitlines()[6].endswith(": N/A")


def test_tg_16_labels_come_from_config_and_signal_not_from_code():
    d = variant(ready("buy"), symbol="BTCUSDT", leverage_changes={"contract": "BTCUSDT"})
    settings = dataclasses.replace(
        LIVE_SIM, price_source_label="Binance Futures", leverage_exchange_label="Binance"
    )
    text = fmt(d, settings=settings)
    assert text.startswith("BTCUSDT | H1 | BUY\n")
    assert "Leverage (Binance BTCUSDT, tham khảo): 52x" in text
    assert "nguồn dữ liệu Binance Futures," in text
    assert "XAUUSD" not in text and "MT5" not in text


def test_tg_14_sl_off_the_configured_tick_grid_fails_closed():
    # tick 0.05 (another instrument spec): SL 96.52 is not a valid price -> no message
    with pytest.raises(MessageFormatError, match="tick grid"):
        fmt(ready("buy"), tick=0.05)


def test_tg_14_outward_band_touching_the_stop_fails_closed():
    d = variant(ready("buy"), entry_low=96.525)  # SL 96.52 one half tick below
    with pytest.raises(MessageFormatError, match="order"):
        fmt(d)


def test_tg_14_band_widened_outward_never_inward():
    d = variant(ready("buy"), entry_low=97.571, entry_high=98.391)
    assert "Entry: 97.57 - 98.40" in fmt(d)
    d = variant(ready("sell"), entry_low=101.909, entry_high=102.701)
    assert "Entry: 101.90 - 102.71" in fmt(d)


@pytest.mark.parametrize(
    "symbol",
    ["XAU<b>USD</b>", "XAU*USD_[x]", "VÀNG🙂", "A&B 'q' \"r\""],
)
def test_plain_text_keeps_special_characters_verbatim(symbol):
    # parse_mode none (D-020): Telegram parses no entity, so nothing needs escaping
    text = fmt(variant(ready("buy"), symbol=symbol))
    assert text.splitlines()[0] == f"{symbol} | H1 | BUY"
    assert DISCLAIMER in text and "Xu hướng" in text


@pytest.mark.parametrize("symbol", ["X" * 33, "XAU\nUSD", "XAU‮USD", "", "   "])
def test_malformed_or_overlong_symbol_is_refused(symbol):
    with pytest.raises(MessageFormatError):
        fmt(variant(ready("buy"), symbol=symbol))


def test_overlong_contract_label_is_refused():
    d = variant(ready("buy"), leverage_changes={"contract": "C" * 40})
    with pytest.raises(MessageFormatError):
        fmt(d)


def test_message_longer_than_the_telegram_limit_is_refused(monkeypatch):
    monkeypatch.setattr(formatter_module, "TELEGRAM_MAX_MESSAGE_CHARS", 100)
    with pytest.raises(MessageFormatError, match="length"):
        fmt(ready("buy"))


def test_only_trade_signals_are_formatted():
    for bad in (None, ready("buy"), ready("buy").to_dict()):
        with pytest.raises(MessageFormatError):
            format_signal_message(bad, tick_size=TICK, settings=LIVE_SIM)  # type: ignore[arg-type]


def test_time_line_is_the_touch_time_in_utc():
    d = ready("buy")
    assert d.signal.touched_at.isoformat() == "2026-01-14T07:05:00+00:00"
    assert fmt(d).splitlines()[8] == "Time: 2026-01-14 07:05 UTC"
