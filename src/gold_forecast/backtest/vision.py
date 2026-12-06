"""Historical Binance USDⓈ-M klines from the public archive ``data.binance.vision``.

Used by the backtest only (DEC-M15-001 M15-005). The archive is a static file server, not the
``fapi`` REST API: downloading from it uses **no** IP request weight, so a backtest never
competes with the live bot for the Binance rate limit. Files are cached under
``<paths.raw_dir>/binance_vision/<SYMBOL>/<interval>/``.

``LocalBinanceHttp`` answers the four public ``fapi`` paths the market data layer needs
(``ping``, ``time``, ``exchangeInfo``, ``klines``) from those files and from the symbol
specification the paper run stored (``data/paper/manifests/<symbol>.symbol.json``), so the
backtest reads its candles through exactly the same ``BinanceFuturesMarketDataSource`` ->
``MarketDataService`` validation path as the bot - without any network call.
"""

from __future__ import annotations

import bisect
import csv
import io
import json
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.market_data.binance import INTERVALS, HttpResponse
from gold_forecast.market_data.models import Timeframe

VISION_BASE = "https://data.binance.vision/data/futures/um"
_USER_AGENT = "gold-forecast-backtest (public archive)"


def archive_files(
    symbol: str, timeframe: Timeframe, start: pd.Timestamp, end: pd.Timestamp
) -> list[str]:
    """Archive paths covering ``[start, end)``: monthly files for months before the month of
    ``end``, daily files for the days of that month before ``end``'s day."""
    interval = INTERVALS[timeframe]
    sym = symbol.upper()
    out: list[str] = []
    month = pd.Timestamp(year=start.year, month=start.month, day=1, tz="UTC")
    end_month = pd.Timestamp(year=end.year, month=end.month, day=1, tz="UTC")
    while month < end_month:
        out.append(f"monthly/klines/{sym}/{interval}/{sym}-{interval}-{month:%Y-%m}.zip")
        month += pd.offsets.MonthBegin(1)
    day = max(end_month, start.normalize())
    while day < end.normalize():
        out.append(f"daily/klines/{sym}/{interval}/{sym}-{interval}-{day:%Y-%m-%d}.zip")
        day += pd.Timedelta(days=1)
    return out


def _download(url: str, target: Path, timeout: float) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https
        data = response.read()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(target)


def fetch_archives(
    files: list[str],
    cache_dir: Path,
    *,
    timeout: float = 60.0,
    download: Callable[[str, Path, float], None] = _download,
) -> list[Path]:
    """Cached local copies of the archive files (downloaded once)."""
    paths = []
    for name in files:
        target = cache_dir / Path(name).name
        if not target.is_file():
            download(f"{VISION_BASE}/{name}", target, timeout)
        paths.append(target)
    return paths


def read_kline_rows(paths: list[Path]) -> list[list[str]]:
    """Kline rows (API column order, strings) of the archives, sorted, duplicates dropped.

    Header lines are skipped; microsecond open times (newer archives) become milliseconds."""
    rows: dict[int, list[str]] = {}
    for path in paths:
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                text = archive.read(member).decode("utf-8")
                for row in csv.reader(io.StringIO(text)):
                    if not row or not row[0].strip().isdigit():
                        continue  # header
                    open_t, close_t = int(row[0]), int(row[6])
                    if open_t > 10**14:  # microseconds
                        open_t, close_t = open_t // 1000, close_t // 1000
                    rows[open_t] = [str(open_t), *row[1:6], str(close_t), *row[7:]]
    return [rows[k] for k in sorted(rows)]


def exchange_info_entry(spec: Mapping[str, Any]) -> dict[str, Any]:
    """``exchangeInfo`` symbol entry rebuilt from a stored ``SymbolSpecification`` dict."""
    return {
        "symbol": spec["symbol"],
        "pair": spec["symbol"],
        "contractType": spec["contract_type"],
        "status": "TRADING",
        "baseAsset": spec.get("currency_base"),
        "quoteAsset": spec.get("currency_profit"),
        "pricePrecision": spec["digits"],
        "filters": [
            {"filterType": "PRICE_FILTER", "tickSize": repr(float(spec["trade_tick_size"]))},
            {"filterType": "LOT_SIZE", "stepSize": repr(float(spec["quantity_step"]))},
        ],
    }


class LocalBinanceHttp:
    """``HttpGet`` answering ``ping`` / ``time`` / ``exchangeInfo`` / ``klines`` locally."""

    def __init__(
        self, rows: list[list[str]], spec: Mapping[str, Any], *, server_time: pd.Timestamp
    ) -> None:
        self.rows = rows
        self.open_times = [int(r[0]) for r in rows]
        self.entry = exchange_info_entry(spec)
        self.server_ms = int(server_time.value // 1_000_000)
        self.calls: list[str] = []

    @staticmethod
    def _ok(payload: Any) -> HttpResponse:  # noqa: ANN401
        return HttpResponse(200, json.dumps(payload).encode("utf-8"))

    def __call__(self, url: str, timeout: float) -> HttpResponse:  # noqa: ARG002
        parsed = urllib.parse.urlparse(url)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        self.calls.append(parsed.path)
        if parsed.path == "/fapi/v1/ping":
            return self._ok({})
        if parsed.path == "/fapi/v1/time":
            return self._ok({"serverTime": self.server_ms})
        if parsed.path == "/fapi/v1/exchangeInfo":
            return self._ok({"symbols": [self.entry]})
        if parsed.path == "/fapi/v1/klines":
            if query.get("symbol") != self.entry["symbol"]:
                return HttpResponse(400, b'{"msg": "unknown symbol"}')
            start = int(query.get("startTime", 0))
            end = int(query.get("endTime", 2**62))
            limit = int(query.get("limit", 500))
            if "startTime" in query:
                lo = bisect.bisect_left(self.open_times, start)
                picked = [r for r in self.rows[lo:] if int(r[0]) <= end][:limit]
            else:
                hi = bisect.bisect_right(self.open_times, end)
                picked = self.rows[max(0, hi - limit) : hi]
            return self._ok(picked)
        return HttpResponse(404, b'{"msg": "not served locally"}')
