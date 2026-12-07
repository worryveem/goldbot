"""Binance USDⓈ-M Futures public market data source (Q-108): read-only, no API key.

``BinanceFuturesMarketDataSource`` implements the ``MarketDataSource`` boundary over the
public REST endpoints of ``https://fapi.binance.com`` and nothing else:

- ``/fapi/v1/ping``, ``/fapi/v1/time`` (connectivity, clock skew),
- ``/fapi/v1/exchangeInfo`` (symbol, contract type, ``PRICE_FILTER.tickSize``,
  ``LOT_SIZE.stepSize``, ``pricePrecision`` for display digits only),
- ``/fapi/v1/klines`` (last-trade OHLC, ``PriceSource.LAST``),
- ``/fapi/v1/ticker/bookTicker`` (best Bid / Ask for the live touch).

Every request goes through ``_get``, which refuses any other path: no order, account,
position, listen-key or private endpoint exists here (ARCH-001...008, Q-108), no API key is
ever sent and no request is signed. Redirects are refused. Timestamps are epoch
milliseconds in UTC and are used as they are (no broker clock). Klines carry no spread:
the canonical ``spread`` column is 0 and is never read for the LAST basis
(``SymbolSpecification.bar_spreads``).
``tick_volume`` is the number of trades and ``real_volume`` the base-asset volume rounded to
an integer (informational, unused by the strategy). Prices are never altered.

Errors: network failures, timeouts and 5xx raise ``BinanceConnectionError``; malformed
answers raise ``BinanceDataError`` (both retried by the service, bounded); other 4xx raise
``BinanceRequestError`` (not retried).

Rate limits (live incident 2026-12-05: a 429 retried after 2 s turned into an automatic IP
ban, HTTP 418): HTTP 429 / 418 raise ``BinanceRateLimitError`` (never retried) and start a
cool-down of ``Retry-After`` seconds during which every request is refused locally, without
any network call. The IP-wide ``X-MBX-USED-WEIGHT-1M`` header (other programs on the same IP
included) at or above ``weight_soft_limit`` starts a 60 s cool-down before Binance answers
429. The forming kline is returned like MT5's
forming bar; the service drops it (closed candles only).

Bulk use (many symbols, WebSocket live mode): ``weight_budget_per_minute`` paces this
client's own requests (``request_weight`` of each one, sliding 60 s window) by sleeping
before a request that would exceed the budget, and waits out a weight cool-down instead of
refusing; HTTP 429 / 418 are still never retried. ``exchange_info_ttl_seconds`` reuses one
``exchangeInfo`` answer (several MB) for every symbol instead of one read per symbol.

Restarts and other local processes: ``ip_guard`` (``BinanceIpGuard``, the file
``paths.runtime_dir/binance_ip_guard.json`` in production) records every 429 / 418 ban on disk;
every client built from the settings reads it before each request, so a restarted bot, the
dashboard or a provisioning run never sends a request during a ban another process received.
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.data.quality import COLUMN_DTYPES, TIME_COLUMN, empty_candles
from gold_forecast.market_data.adapters import SymbolSpecificationError
from gold_forecast.market_data.models import (
    PriceSource,
    RawTick,
    SymbolSpecification,
    Timeframe,
    require_utc,
)

logger = logging.getLogger(__name__)

BINANCE_USDM_SERVER = "binance-usdm"
KLINE_LIMIT = 1500  # maximum of /fapi/v1/klines
IP_WEIGHT_LIMIT_1M = 2400  # Binance USDⓈ-M REQUEST_WEIGHT per minute and IP
WEIGHT_HEADER = "x-mbx-used-weight-1m"
RATE_LIMIT_STATUSES = frozenset({418, 429})
# cool-down when Retry-After is missing or unreadable (418 = ban: longer); 3 days = longest ban
DEFAULT_RETRY_AFTER_SECONDS = {429: 60.0, 418: 600.0}
MAX_RETRY_AFTER_SECONDS = 3 * 24 * 3600.0
WEIGHT_COOLDOWN_SECONDS = 60.0
PUBLIC_PATHS = frozenset(
    {
        "/fapi/v1/ping",
        "/fapi/v1/time",
        "/fapi/v1/exchangeInfo",
        "/fapi/v1/klines",
        "/fapi/v1/ticker/bookTicker",
    }
)
INTERVALS = {
    Timeframe.H1: "1h",
    Timeframe.H4: "4h",
    Timeframe.M15: "15m",
    Timeframe.M30: "30m",
}
_USER_AGENT = "gold-forecast-signal-bot (read-only market data)"
_FIXED_WEIGHTS = {
    "/fapi/v1/ping": 1,
    "/fapi/v1/time": 1,
    "/fapi/v1/exchangeInfo": 1,
    "/fapi/v1/ticker/bookTicker": 2,  # one symbol (5 without)
}


def request_weight(path: str, params: Mapping[str, Any] | None = None) -> int:
    """REQUEST_WEIGHT Binance charges for one public request (USDⓈ-M documentation)."""
    if path == "/fapi/v1/klines":
        limit = int((params or {}).get("limit") or 500)
        if limit < 100:
            return 1
        if limit < 500:
            return 2
        return 5 if limit <= 1000 else 10
    if path == "/fapi/v1/ticker/bookTicker" and not (params or {}).get("symbol"):
        return 5
    return _FIXED_WEIGHTS.get(path, 1)


class BinanceError(RuntimeError):
    """Base class of Binance market data failures."""


class BinanceConnectionError(BinanceError):
    """Network failure, timeout or server error (5xx): transient."""


class BinanceRateLimitError(BinanceError):
    """HTTP 429 / 418 or an active cool-down: never retried, no request until it ends."""


class BinanceDataError(BinanceError):
    """The answer is not the documented JSON (retried, bounded)."""


class BinanceRequestError(BinanceError):
    """Refused request (4xx other than 418 / 429, e.g. unknown symbol): not retried."""


class BinanceSymbolError(BinanceError):
    """The symbol does not exist, is not trading or is not the configured contract type."""


class BinanceClockError(BinanceError):
    """The local clock differs from the Binance server time by more than the tolerance."""


@dataclass(frozen=True)
class HttpResponse:
    """Status, body and headers of one HTTP answer."""

    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)


HttpGet = Callable[[str, float], HttpResponse]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_http_get(url: str, timeout: float) -> HttpResponse:
    """GET ``url`` with the standard library (no redirect, no credentials)."""
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept": "application/json"}, method="GET"
    )
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return HttpResponse(int(response.status), response.read(), dict(response.headers))
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp is not None else b""
        return HttpResponse(int(exc.code), body or b"", dict(exc.headers or {}))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise BinanceConnectionError(f"Binance unreachable: {type(exc).__name__}: {exc}") from exc


def _ms(ts: pd.Timestamp) -> int:
    return int(ts.value // 1_000_000)


def _decimal(value: Any, name: str) -> float:  # noqa: ANN401
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise BinanceDataError(f"{name} is not a number: {value!r}") from exc
    result = float(number)
    if not math.isfinite(result):
        raise BinanceDataError(f"{name} is not finite: {value!r}")
    return result


def _filter(entry: Mapping[str, Any], kind: str, key: str) -> float:
    for item in entry.get("filters") or ():
        if isinstance(item, Mapping) and item.get("filterType") == kind and key in item:
            value = _decimal(item[key], f"{kind}.{key}")
            if value <= 0:
                raise SymbolSpecificationError(f"{kind}.{key} must be > 0, got {item[key]!r}")
            return value
    raise SymbolSpecificationError(f"exchangeInfo of {entry.get('symbol')!r} has no {kind}.{key}")


def klines_to_frame(rows: list[Any], timeframe: Timeframe) -> pd.DataFrame:
    """Canonical candles from ``/fapi/v1/klines`` rows (UTC open time, nothing altered)."""
    if not rows:
        return empty_candles()
    bar_ms = int(timeframe.duration.total_seconds() * 1000)
    records = []
    for row in rows:
        if not isinstance(row, list | tuple) or len(row) < 9:
            raise BinanceDataError(f"Malformed kline: {row!r}")
        try:
            open_ms, close_ms, trades = int(row[0]), int(row[6]), int(row[8])
        except (TypeError, ValueError) as exc:
            raise BinanceDataError(f"Malformed kline times: {row!r}") from exc
        if open_ms % bar_ms or close_ms != open_ms + bar_ms - 1:
            raise BinanceDataError(f"Kline {open_ms} is not a UTC {timeframe.value} bar")
        volume = _decimal(row[5], "volume")
        records.append(
            {
                TIME_COLUMN: open_ms,
                "open": _decimal(row[1], "open"),
                "high": _decimal(row[2], "high"),
                "low": _decimal(row[3], "low"),
                "close": _decimal(row[4], "close"),
                "tick_volume": trades,
                "spread": 0,  # not provided by Binance; never read for the LAST basis
                "real_volume": round(volume),
            }
        )
    frame = pd.DataFrame.from_records(records)
    index = pd.DatetimeIndex(pd.to_datetime(frame.pop(TIME_COLUMN), unit="ms", utc=True))
    frame.index = index.as_unit("ns").rename(TIME_COLUMN)
    return frame.astype(COLUMN_DTYPES)[list(COLUMN_DTYPES)]


def _header(response: HttpResponse, name: str) -> str | None:
    for key, value in (response.headers or {}).items():
        if str(key).lower() == name:
            return str(value)
    return None


def _retry_after_seconds(response: HttpResponse) -> float:
    """``Retry-After`` in seconds (bounded), else the default of the status."""
    default = DEFAULT_RETRY_AFTER_SECONDS.get(response.status, 60.0)
    raw = _header(response, "retry-after")
    try:
        value = float(raw) if raw is not None else default
    except ValueError:
        value = default
    if not math.isfinite(value) or value <= 0:
        value = default
    return min(value, MAX_RETRY_AFTER_SECONDS)


def _used_weight(response: HttpResponse) -> int | None:
    raw = _header(response, WEIGHT_HEADER)
    try:
        return int(raw) if raw is not None else None
    except ValueError:
        return None


class BinanceIpGuard:
    """IP-wide REST ban shared by every process of this machine through one JSON file.

    The in-memory cool-down of one client dies with its process: a bot restarted by the
    dashboard / Docker, a provisioning run or the dashboard symbol checks would send their first
    request in the middle of a 429 / 418 ban, and Binance lengthens bans of IPs that do not back
    off (2 min ... 3 days). Every client given the same path reads it before each request
    (local refusal while active) and extends it on 429 / 418. Wall-clock epoch seconds, written
    atomically (temporary file + replace); an unreadable file blocks (fail closed) until an
    operator checks and deletes it.
    """

    def __init__(self, path: Path, *, wall: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._wall = wall

    def _read(self) -> dict[str, Any] | None:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise BinanceRateLimitError(f"IP guard {self.path} unreadable: {exc}") from exc
        try:
            data = json.loads(text)
            until = float(data["until_epoch"])
        except (ValueError, KeyError, TypeError) as exc:
            raise BinanceRateLimitError(
                f"IP guard {self.path} is malformed: check it, then delete it"
            ) from exc
        if not math.isfinite(until):
            raise BinanceRateLimitError(f"IP guard {self.path}: until_epoch is not finite")
        data["until_epoch"] = until
        return data

    def remaining(self) -> float:
        """Seconds left of the shared ban (0 when none)."""
        data = self._read()
        if data is None:
            return 0.0
        return max(0.0, min(data["until_epoch"] - self._wall(), MAX_RETRY_AFTER_SECONDS))

    def record(self, seconds: float, status: int, path: str) -> None:
        """Extend the shared ban to ``now + seconds`` (never shortens an active one)."""
        now = self._wall()
        until = now + min(max(float(seconds), 0.0), MAX_RETRY_AFTER_SECONDS)
        try:
            current = self._read()
        except BinanceRateLimitError:
            current = None  # a malformed file is replaced by a valid, at least as long, ban
        if current is not None and current["until_epoch"] >= until:
            return
        payload = {
            "until_epoch": until,
            "until_utc": pd.Timestamp(until, unit="s", tz="UTC").isoformat(),
            "recorded_utc": pd.Timestamp(now, unit="s", tz="UTC").isoformat(),
            "http_status": int(status),
            "endpoint": path,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


class BinanceFuturesMarketDataSource:
    """``MarketDataSource`` over Binance USDⓈ-M public REST market data (read-only)."""

    def __init__(
        self,
        *,
        base_url: str = "https://fapi.binance.com",
        timeout_seconds: float = 10.0,
        contract_type: str = "PERPETUAL",
        max_clock_skew_seconds: float = 5.0,
        http_get: HttpGet = urllib_http_get,
        weight_soft_limit: int = IP_WEIGHT_LIMIT_1M // 2,
        monotonic: Callable[[], float] = time.monotonic,
        weight_budget_per_minute: int | None = None,
        exchange_info_ttl_seconds: float = 0.0,
        sleep: Callable[[float], None] = time.sleep,
        ip_guard: BinanceIpGuard | Path | None = None,
    ) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("base_url must be https://")
        if (
            isinstance(weight_soft_limit, bool)
            or not isinstance(weight_soft_limit, int)
            or not 0 < weight_soft_limit < IP_WEIGHT_LIMIT_1M
        ):
            raise ValueError(f"weight_soft_limit must be an integer in (0, {IP_WEIGHT_LIMIT_1M})")
        if weight_budget_per_minute is not None and (
            isinstance(weight_budget_per_minute, bool)
            or not isinstance(weight_budget_per_minute, int)
            or not 0 < weight_budget_per_minute <= weight_soft_limit
        ):
            raise ValueError("weight_budget_per_minute must be in (0, weight_soft_limit]")
        if not (math.isfinite(exchange_info_ttl_seconds) and exchange_info_ttl_seconds >= 0):
            raise ValueError("exchange_info_ttl_seconds must be >= 0")
        self.weight_soft_limit = weight_soft_limit
        self.weight_budget_per_minute = weight_budget_per_minute
        self.exchange_info_ttl_seconds = float(exchange_info_ttl_seconds)
        self._monotonic = monotonic
        self._sleep = sleep
        self._blocked_until: float | None = None  # monotonic seconds
        self._blocked_by_weight = False  # cool-down started by the soft limit, not 429 / 418
        self._spent: deque[tuple[float, int]] = deque()  # (monotonic, weight), last 60 s
        self._exchange_info: tuple[float, Any] | None = None  # (monotonic, answer)
        self.weight_sent = 0  # total REQUEST_WEIGHT of the requests sent (statistics)
        self.last_used_weight: int | None = None  # last X-MBX-USED-WEIGHT-1M (whole IP)
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.contract_type = contract_type
        self.max_clock_skew_seconds = max_clock_skew_seconds
        self._http_get = http_get
        self._connected = False
        self._symbols: dict[str, Mapping[str, Any]] = {}
        if ip_guard is not None and not isinstance(ip_guard, BinanceIpGuard):
            ip_guard = BinanceIpGuard(ip_guard)
        self.ip_guard: BinanceIpGuard | None = ip_guard  # ban shared by every local process

    # -- transport ------------------------------------------------------------

    def _get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:  # noqa: ANN401
        if path not in PUBLIC_PATHS:
            raise ValueError(f"{path} is not a public market data endpoint (read-only, Q-108)")
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f"{self.base_url}{path}" + (f"?{query}" if query else "")
        remaining = self.cooldown_remaining()
        if remaining > 0 and self.weight_budget_per_minute is not None and self._blocked_by_weight:
            logger.info("%s: waiting %.0f s for the IP weight cool-down", path, remaining)
            self._sleep(remaining)
            remaining = self.cooldown_remaining()
        if remaining > 0:
            raise BinanceRateLimitError(
                f"{path}: rate limit cool-down, {remaining:.0f} s left (request not sent)"
            )
        if self.ip_guard is not None:
            shared = self.ip_guard.remaining()
            if shared > 0:
                self._cool_down(shared)
                self._blocked_by_weight = False
                raise BinanceRateLimitError(
                    f"{path}: IP ban recorded in {self.ip_guard.path}, {shared:.0f} s left "
                    "(request not sent)"
                )
        weight = request_weight(path, params)
        self._pace(weight)
        response = self._http_get(url, self.timeout_seconds)
        self._spent.append((self._monotonic(), weight))
        self.weight_sent += weight
        if response.status in RATE_LIMIT_STATUSES:
            wait = _retry_after_seconds(response)
            self._cool_down(wait)
            self._blocked_by_weight = False
            if self.ip_guard is not None:
                try:
                    self.ip_guard.record(wait, response.status, path)
                except OSError as exc:  # the in-memory cool-down still holds this process
                    logger.error("IP guard %s not written: %s", self.ip_guard.path, exc)
            logger.warning(
                "Binance HTTP %d on %s: no request for %.0f s (Retry-After)",
                response.status,
                path,
                wait,
            )
            raise BinanceRateLimitError(
                f"{path}: HTTP {response.status}, no request for {wait:.0f} s (Retry-After)"
            )
        used = _used_weight(response)
        if used is not None:
            self.last_used_weight = used
        if used is not None and used >= self.weight_soft_limit:
            if self.cooldown_remaining() <= 0:
                self._blocked_by_weight = True
            self._cool_down(WEIGHT_COOLDOWN_SECONDS)
            logger.warning(
                "Binance IP weight %d/%d in the last minute (soft limit %d): pausing %.0f s",
                used,
                IP_WEIGHT_LIMIT_1M,
                self.weight_soft_limit,
                WEIGHT_COOLDOWN_SECONDS,
            )
        if response.status >= 500:
            raise BinanceConnectionError(f"{path}: HTTP {response.status}")
        if response.status != 200:
            raise BinanceRequestError(f"{path}: HTTP {response.status} {response.body[:200]!r}")
        try:
            return json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise BinanceDataError(f"{path}: answer is not JSON") from exc

    def _pace(self, weight: int) -> None:
        """Sleep until ``weight`` fits in the per-minute budget of this client (bulk use)."""
        budget = self.weight_budget_per_minute
        if budget is None:
            return
        while True:
            now = self._monotonic()
            while self._spent and self._spent[0][0] <= now - 60.0:
                self._spent.popleft()
            used = sum(w for _, w in self._spent)
            if not self._spent or used + weight <= budget:
                return
            self._sleep(max(0.05, self._spent[0][0] + 60.0 - now))

    def cooldown_remaining(self) -> float:
        """Seconds left before a request may be sent again (0 when none is pending)."""
        if self._blocked_until is None:
            return 0.0
        return max(0.0, self._blocked_until - self._monotonic())

    def _cool_down(self, seconds: float) -> None:
        until = self._monotonic() + seconds
        if self._blocked_until is None or until > self._blocked_until:
            self._blocked_until = until

    def _require(self) -> None:
        if not self._connected:
            raise BinanceConnectionError("Binance source is not connected; call connect() first")

    # -- MarketDataSource -----------------------------------------------------

    @property
    def broker_server(self) -> str | None:
        """Constant identity of the venue (stored in specs and manifests)."""
        return BINANCE_USDM_SERVER

    def connect(self) -> None:
        """Check connectivity (``/fapi/v1/ping``); no session or key exists."""
        self._get("/fapi/v1/ping")
        self._connected = True

    def disconnect(self) -> None:
        """Forget the connected flag (idempotent)."""
        self._connected = False

    def is_alive(self) -> bool:
        """True when connected and the ping answers."""
        if not self._connected:
            return False
        try:
            self._get("/fapi/v1/ping")
        except BinanceError:
            return False
        return True

    def _exchange_info_answer(self) -> Any:  # noqa: ANN401
        """``exchangeInfo``, reused for ``exchange_info_ttl_seconds`` (0 = fresh read)."""
        ttl = self.exchange_info_ttl_seconds
        cached = self._exchange_info
        if ttl > 0 and cached is not None and self._monotonic() - cached[0] < ttl:
            return cached[1]
        info = self._get("/fapi/v1/exchangeInfo")
        if ttl > 0:
            self._exchange_info = (self._monotonic(), info)
        return info

    def _symbol_entry(self, symbol: str) -> Mapping[str, Any]:
        info = self._exchange_info_answer()
        symbols = info.get("symbols") if isinstance(info, Mapping) else None
        if not isinstance(symbols, list):
            raise BinanceDataError("exchangeInfo without a symbols list")
        by_name = {s.get("symbol"): s for s in symbols if isinstance(s, Mapping)}
        entry = by_name.get(symbol)
        if entry is None:
            close = sorted(n for n in by_name if isinstance(n, str) and symbol[:3] in n)[:5]
            raise BinanceSymbolError(f"Symbol {symbol!r} not found on Binance USDⓈ-M; e.g. {close}")
        if entry.get("contractType") != self.contract_type:
            raise BinanceSymbolError(
                f"{symbol} is {entry.get('contractType')!r}, expected {self.contract_type!r}"
            )
        if entry.get("status") != "TRADING":
            raise BinanceSymbolError(f"{symbol} status is {entry.get('status')!r}, not TRADING")
        self._symbols[symbol] = entry
        return entry

    def tradable_symbols(self) -> list[dict[str, str]]:
        """Symbols of the configured contract type with status TRADING (one exchangeInfo read;
        used by the management dashboard symbol picker, DEC-OPS-003)."""
        info = self._exchange_info_answer()
        symbols = info.get("symbols") if isinstance(info, Mapping) else None
        if not isinstance(symbols, list):
            raise BinanceDataError("exchangeInfo without a symbols list")
        return [
            {
                "symbol": str(s.get("symbol")),
                "base_asset": str(s.get("baseAsset") or ""),
                "quote_asset": str(s.get("quoteAsset") or ""),
            }
            for s in symbols
            if isinstance(s, Mapping)
            and isinstance(s.get("symbol"), str)
            and s.get("contractType") == self.contract_type
            and s.get("status") == "TRADING"
        ]

    def resolve_symbol(self, symbol: str) -> str:
        """Exact symbol of the configured contract type (never auto-picked)."""
        self._require()
        return str(self._symbol_entry(symbol)["symbol"])

    def verify_clock(self, symbol: str, now: datetime) -> None:
        """Compare ``now`` (the bot's UTC clock) with ``/fapi/v1/time`` (closed-bar timing)."""
        answer = self._get("/fapi/v1/time")
        try:
            server = pd.Timestamp(int(answer["serverTime"]), unit="ms", tz="UTC")
        except (KeyError, TypeError, ValueError) as exc:
            raise BinanceDataError("time answer without serverTime") from exc
        skew = abs((require_utc(now, "now") - server).total_seconds())
        if skew > self.max_clock_skew_seconds:
            raise BinanceClockError(
                f"Local UTC clock differs from Binance by {skew:.1f} s "
                f"(limit {self.max_clock_skew_seconds} s): fix the system clock"
            )

    def symbol_specification(self, symbol: str, now: datetime) -> SymbolSpecification:
        """Tick size, step size and contract type from ``exchangeInfo`` (fresh read unless
        ``exchange_info_ttl_seconds``)."""
        self._require()
        entry = self._symbol_entry(symbol)
        try:
            digits = int(entry["pricePrecision"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SymbolSpecificationError(f"{symbol}: no pricePrecision") from exc
        tick = _filter(entry, "PRICE_FILTER", "tickSize")
        try:
            return SymbolSpecification(
                symbol=str(entry["symbol"]),
                broker_server=BINANCE_USDM_SERVER,
                digits=digits,
                point=tick,
                trade_tick_size=tick,
                price_source=PriceSource.LAST,
                retrieved_at=require_utc(now, "now"),
                currency_base=entry.get("baseAsset") or None,
                currency_profit=entry.get("quoteAsset") or None,
                quantity_step=_filter(entry, "LOT_SIZE", "stepSize"),
                contract_type=str(entry.get("contractType")),
            )
        except (TypeError, ValueError) as exc:
            raise SymbolSpecificationError(f"Unusable exchangeInfo for {symbol!r}: {exc}") from exc

    def _klines(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        limit: int,
        start_ms: int | None = None,
        end_ms: int | None = None,
    ) -> list[Any]:
        rows = self._get(
            "/fapi/v1/klines",
            {
                "symbol": symbol,
                "interval": INTERVALS[timeframe],
                "startTime": start_ms,
                "endTime": end_ms,
                "limit": limit,
            },
        )
        if not isinstance(rows, list):
            raise BinanceDataError("klines answer is not a list")
        return rows

    def fetch_range(
        self, symbol: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> pd.DataFrame:
        """Klines with open time in ``[start, end)``, paginated (may include the forming bar)."""
        self._require()
        tf = Timeframe.parse(timeframe)
        cursor, stop = require_utc(start, "start"), require_utc(end, "end")
        rows: list[Any] = []
        pages = int((stop - cursor) / tf.duration) // KLINE_LIMIT + 2
        for _ in range(max(pages, 1)):
            if cursor >= stop:
                break
            # ask only for the bars the range can hold (+1): the weight falls with the limit
            expected = math.ceil((stop - cursor) / tf.duration) + 1
            limit = max(1, min(KLINE_LIMIT, expected))
            batch = self._klines(
                symbol, tf, limit=limit, start_ms=_ms(cursor), end_ms=_ms(stop) - 1
            )
            if not batch:
                break
            rows.extend(batch)
            if len(batch) < limit:
                break
            cursor = pd.Timestamp(int(batch[-1][0]), unit="ms", tz="UTC") + tf.duration
        else:
            if cursor < stop:
                raise BinanceDataError("klines pagination did not reach the end of the range")
        frame = klines_to_frame(rows, tf)
        first = require_utc(start, "start")
        return frame[(frame.index >= first) & (frame.index < stop)]

    def fetch_latest(self, symbol: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        """The ``count`` most recent klines (the last one may still be forming)."""
        self._require()
        tf = Timeframe.parse(timeframe)
        rows: list[Any] = []
        end_ms: int | None = None
        for _ in range(count // KLINE_LIMIT + 2):
            need = count - len(rows)
            if need <= 0:
                break
            batch = self._klines(symbol, tf, limit=min(need, KLINE_LIMIT), end_ms=end_ms)
            if not batch:
                break
            rows = batch + rows
            end_ms = int(batch[0][0]) - 1
            if len(batch) < min(need, KLINE_LIMIT):
                break
        return klines_to_frame(rows, tf)

    def latest_tick(self, symbol: str) -> RawTick | None:
        """Best Bid / Ask (``bookTicker``) with its UTC transaction time."""
        self._require()
        answer = self._get("/fapi/v1/ticker/bookTicker", {"symbol": symbol})
        if not isinstance(answer, Mapping) or answer.get("symbol") != symbol:
            raise BinanceDataError("bookTicker answer is not for the requested symbol")
        bid = answer.get("bidPrice")
        ask = answer.get("askPrice")
        when = answer.get("time")
        return RawTick(
            bid=None if bid is None else _decimal(bid, "bidPrice"),
            ask=None if ask is None else _decimal(ask, "askPrice"),
            time_utc=None if when is None else pd.Timestamp(int(when), unit="ms", tz="UTC"),
            source="binance_book_ticker",
        )
