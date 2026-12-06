"""M15 backtest (DEC-M15-001 M15-005): same engines on M15 bars, archive data without API.

No network: archives are written in ``tmp_path`` and the download function is a fake.
"""

from __future__ import annotations

import dataclasses
import io
import zipfile

import pandas as pd
import pytest

from dow_fixtures import UPDATED
from entry_fixtures import SETTINGS as H1_ENTRY
from entry_fixtures import (
    SPREAD_POINTS,
    EntryRun,
    entry_run,
    h4_case,
    scenario_e,
    series_with_spread,
)
from gold_forecast.backtest import BacktestSettings, run_backtest, run_backtest_pipeline
from gold_forecast.backtest.vision import (
    VISION_BASE,
    LocalBinanceHttp,
    archive_files,
    fetch_archives,
    read_kline_rows,
)
from gold_forecast.config import load_config, load_market_data_config
from gold_forecast.market_data import MarketDataService, MarketDataSettings
from gold_forecast.market_data.binance import BinanceFuturesMarketDataSource
from gold_forecast.market_data.models import Timeframe
from gold_forecast.strategy.dow import analyze_dow
from gold_forecast.strategy.entry import analyze_entries
from gold_forecast.strategy.trendline import analyze_trendlines
from risk_fixtures import ZERO_FEES, buy_confluence
from signal_fixtures import LEVERAGE, REPO_SIGNAL
from swing_fixtures import make_spec
from trendline_fixtures import SETTINGS as TL_SETTINGS

pytestmark = pytest.mark.usefixtures("no_network")

SETTINGS = BacktestSettings()
M15_ENTRY = H1_ENTRY.for_timeframe(Timeframe.M15)


def run_on(timeframe: str) -> EntryRun:
    """Scenario E: on H1 bars with an aligned H4 UP run (the existing H1 fixture), on M15 bars
    with the M15 Dow itself as direction run (DEC-M15-001)."""
    if timeframe == "H1":
        return entry_run(scenario_e(), h4_case())
    case = scenario_e(timeframe="M15")
    series = series_with_spread(case, SPREAD_POINTS)
    swing = case.swing(series)
    dow = analyze_dow(series, swing, settings=UPDATED, swing_settings=case.swing_settings)
    tl = analyze_trendlines(series, swing, dow, settings=TL_SETTINGS)
    spec = make_spec(tick_size=case.tick, symbol=case.symbol)
    res = analyze_entries(series, swing, dow, tl, dow, spec, settings=M15_ENTRY)
    return EntryRun(case, series, swing, dow, tl, dow, spec, res)


def backtest(timeframe: str, quote_touch: bool):  # noqa: ANN201
    run = run_on(timeframe)
    touches = [buy_confluence(run)[1]] if quote_touch else None
    return run_backtest(
        entry_run=run.res,
        dow_run=run.dow,
        h1_series=run.series,
        spec=run.spec,
        risk_settings=ZERO_FEES,
        signal_settings=REPO_SIGNAL.for_timeframe(Timeframe(timeframe)),
        leverage_settings=LEVERAGE,
        settings=SETTINGS,
        touches=touches,
    )


def view(res):  # noqa: ANN001, ANN201
    return [
        (t.side.value, t.entry_bar_index, t.exit_bar_index, t.exit_reason, t.r_multiple)
        for t in res.trades
    ]


def test_m15_bar_model_replay_decides_like_h1_on_the_same_bar_shapes():
    m15, h1 = backtest("M15", False), backtest("H1", False)
    assert not m15.blocked and m15.touches_processed == h1.touches_processed > 0
    assert m15.decisions == h1.decisions and m15.risk_reasons == h1.risk_reasons
    assert view(m15) == view(h1)


def test_m15_trade_is_simulated_like_h1_and_known_at_the_m15_close():
    m15, h1 = backtest("M15", True), backtest("H1", True)
    assert not m15.blocked and len(m15.trades) == 1, m15.problems
    assert view(m15) == view(h1)  # same methodology, only the bar length differs
    (trade,) = m15.trades
    step = trade.exit_bar_time - trade.entry_bar_time
    assert step == pd.Timedelta(minutes=15) * (trade.exit_bar_index - trade.entry_bar_index)
    if trade.exit_reason.value in ("SL_GAP", "TP_GAP"):
        assert trade.exit_at == trade.exit_bar_time  # open beyond SL / TP: known at the open
    else:
        assert trade.exit_at - trade.exit_bar_time == pd.Timedelta(minutes=15)  # M15 close
    assert m15.metrics["ALL"].trades == h1.metrics["ALL"].trades == 1


def test_pipeline_needs_matching_series_and_settings():
    run = run_on("M15")
    series, spec = run.series, run.spec
    case = scenario_e(timeframe="M15")
    kwargs = {
        "spec": spec,
        "h1_manifest": None,
        "h4_manifest": None,
        "h1_swing_settings": case.swing_settings,
        "h4_swing_settings": case.swing_settings,
        "gap_policy": None,
        "dow_settings": UPDATED,
        "trendline_settings": TL_SETTINGS,
        "entry_settings": H1_ENTRY,  # H1 settings on an M15 run
        "risk_settings": ZERO_FEES,
        "signal_settings": REPO_SIGNAL.for_timeframe(Timeframe.M15),
        "leverage_settings": LEVERAGE,
        "settings": SETTINGS,
    }
    with pytest.raises(ValueError, match="M15 timeframe"):
        run_backtest_pipeline(series, series, **kwargs)
    other = dataclasses.replace(series)
    kwargs["entry_settings"] = M15_ENTRY
    with pytest.raises(ValueError, match="one series"):
        run_backtest_pipeline(series, other, **kwargs)


# -- data.binance.vision -------------------------------------------------------------------------


def test_archive_files_monthly_then_daily():
    files = archive_files(
        "btcusdt",
        Timeframe.M15,
        pd.Timestamp("2026-10-15", tz="UTC"),
        pd.Timestamp("2026-12-03 06:00", tz="UTC"),
    )
    assert files == [
        "monthly/klines/BTCUSDT/15m/BTCUSDT-15m-2026-10.zip",
        "monthly/klines/BTCUSDT/15m/BTCUSDT-15m-2026-11.zip",
        "daily/klines/BTCUSDT/15m/BTCUSDT-15m-2026-12-01.zip",
        "daily/klines/BTCUSDT/15m/BTCUSDT-15m-2026-12-02.zip",
    ]


def _zip(path, rows: list[list], header: bool) -> None:  # noqa: ANN001
    text = io.StringIO()
    if header:
        text.write("open_time,open,high,low,close,volume,close_time,quote_volume,count,a,b,c\n")
    for r in rows:
        text.write(",".join(str(v) for v in r) + "\n")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(path.stem + ".csv", text.getvalue())


def _row(open_ms: int, price: float, scale: int = 1) -> list:
    close_ms = open_ms + 15 * 60 * 1000 - 1
    return [open_ms * scale, price, price + 5, price - 5, price + 1, 10.5, close_ms * scale,
            1000, 42, 5, 500, 0]  # fmt: skip


T0 = pd.Timestamp("2026-11-30 00:00", tz="UTC")
MS = int(T0.value // 1_000_000)
STEP = 15 * 60 * 1000


def make_archives(tmp_path):  # noqa: ANN001, ANN201
    a = tmp_path / "BTCUSDT-15m-2026-11.zip"
    b = tmp_path / "BTCUSDT-15m-2026-12-01.zip"
    _zip(a, [_row(MS + i * STEP, 60000 + i) for i in range(96)], header=True)
    # newer archives: microseconds, and one bar repeated from the previous file
    _zip(b, [_row(MS + i * STEP, 60000 + i, scale=1000) for i in range(95, 192)], header=False)
    return [a, b]


def test_read_kline_rows_skips_headers_dedups_and_normalises_microseconds(tmp_path):
    rows = read_kline_rows(make_archives(tmp_path))
    assert len(rows) == 192
    assert [int(r[0]) for r in rows] == [MS + i * STEP for i in range(192)]
    assert int(rows[-1][6]) == MS + 192 * STEP - 1


def test_fetch_archives_downloads_once(tmp_path):
    calls = []

    def fake(url, target, timeout):  # noqa: ANN001, ANN202
        calls.append(url)
        target.write_bytes(b"x")

    files = ["monthly/klines/BTCUSDT/15m/BTCUSDT-15m-2026-11.zip"]
    fetch_archives(files, tmp_path, download=fake)
    fetch_archives(files, tmp_path, download=fake)
    assert calls == [f"{VISION_BASE}/{files[0]}"]


SPEC = {
    "symbol": "BTCUSDT",
    "digits": 2,
    "trade_tick_size": 0.1,
    "quantity_step": 0.001,
    "contract_type": "PERPETUAL",
    "currency_base": "BTC",
    "currency_profit": "USDT",
}


def test_local_archive_goes_through_the_bot_market_data_path(tmp_path):
    rows = read_kline_rows(make_archives(tmp_path))
    end = T0 + pd.Timedelta(days=2)
    http = LocalBinanceHttp(rows, SPEC, server_time=end)
    base = load_config()
    settings = MarketDataSettings.from_config(base, load_market_data_config(), symbol="BTCUSDT")
    source = BinanceFuturesMarketDataSource(http_get=http)
    service = MarketDataService(source, settings, now=lambda: end, sleep=lambda s: None)
    service.connect()
    spec = service.get_symbol_info()
    series = service.get_historical_candles(Timeframe.M15, T0, end, now=end)
    assert spec.trade_tick_size == 0.1 and spec.contract_type == "PERPETUAL"
    assert len(series.frame) == 192 and series.frame.index[0] == T0
    assert series.frame["close"].iloc[-1] == 60000 + 191 + 1
    assert set(http.calls) <= {"/fapi/v1/ping", "/fapi/v1/time", "/fapi/v1/exchangeInfo",
                               "/fapi/v1/klines"}  # fmt: skip
    assert http("https://x/fapi/v1/klines?symbol=ETHUSDT&limit=5", 1).status == 400
    assert http("https://x/fapi/v1/ticker/bookTicker", 1).status == 404
