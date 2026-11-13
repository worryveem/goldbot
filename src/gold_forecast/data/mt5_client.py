"""MetaTrader 5 client for downloading historical candles (read-only, no trading).

Responsibilities:
    - Initialise / shut down the MT5 terminal connection (context manager supported).
      By default the API attaches to the terminal and account that are already logged in;
      ``MT5_*`` variables in ``.env`` are optional.
    - Resolve the broker symbol (``symbol_select`` if hidden, suggestions such as
      ``XAUUSDm`` when the name does not exist - never auto-picked).
    - Download rates with ``copy_rates_range`` in chunks and convert broker *server* time
      to UTC via ``BrokerClock``.

Time handling: MT5 stores bar times as "server wall-clock seconds since 1970" - the
broker's clock (often UTC+2/UTC+3), not true UTC. Requests are therefore expressed in
server time and results are converted back to UTC using the configured broker time zone.

The ``MetaTrader5`` package is optional (``pip install -e .[mt5]``, Windows only) and is
imported lazily so the rest of the project works without it. This module never calls
``order_send`` or any other trading function.
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd

from gold_forecast.data.quality import (
    REQUIRED_COLUMNS,
    TIME_COLUMN,
    TIMEFRAME_MINUTES,
    empty_candles,
    ensure_utc_index,
    normalize_columns,
)

logger = logging.getLogger(__name__)

# account_info().trade_mode values
_ACCOUNT_TYPES = {0: "demo", 1: "contest", 2: "real"}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class MT5Error(RuntimeError):
    """Base class for MetaTrader 5 related failures."""


class MT5NotInstalledError(MT5Error):
    """The ``MetaTrader5`` Python package cannot be imported."""


class MT5ConnectionError(MT5Error):
    """``initialize()`` failed or the client is not connected."""


class SymbolNotFoundError(MT5Error):
    """The requested symbol does not exist at this broker."""

    def __init__(self, symbol: str, suggestions: list[str]) -> None:
        hint = (
            f" Similar symbols at this broker: {', '.join(suggestions)}. "
            "Pass the exact name with --symbol (it is never picked automatically)."
            if suggestions
            else " No similar symbol found; check the name in MT5 Market Watch > Symbols."
        )
        super().__init__(f"Symbol {symbol!r} not found.{hint}")
        self.symbol = symbol
        self.suggestions = suggestions


class MT5DataError(MT5Error):
    """The API returned an error (``None``) or malformed data."""


class BrokerTimezoneError(MT5Error):
    """The broker server time zone is not configured or does not match the terminal."""


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MT5Credentials:
    """Connection settings read from environment variables (see ``.env.example``).

    All fields are optional: with no login the API attaches to the account that is
    already logged in in the terminal. Login and password are hidden from ``repr``.
    """

    login: int | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)
    server: str | None = None
    terminal_path: str | None = None
    timeout_ms: int = 60_000

    @classmethod
    def from_env(cls) -> MT5Credentials:
        """Build credentials from ``MT5_*`` environment variables. Empty values become None."""
        login = os.getenv("MT5_LOGIN") or None
        return cls(
            login=int(login) if login else None,
            password=os.getenv("MT5_PASSWORD") or None,
            server=os.getenv("MT5_SERVER") or None,
            terminal_path=os.getenv("MT5_TERMINAL_PATH") or None,
            timeout_ms=int(os.getenv("MT5_TIMEOUT_MS") or 60_000),
        )


@dataclass(frozen=True)
class BrokerClock:
    """Mapping between the broker server clock and UTC.

    ``server wall-clock = local time in `timezone` + `offset_hours```. Examples:
    ``BrokerClock("UTC")`` for a UTC server, ``BrokerClock("America/New_York", 7)`` for
    the common "New York close" server (UTC+2 in winter, UTC+3 in summer, following US DST).
    """

    timezone: str
    offset_hours: int = 0

    def __post_init__(self) -> None:
        try:
            pd.Timestamp("2020-01-01", tz=self.timezone)
        except Exception as exc:  # unknown zone name: pytz/zoneinfo raise different types
            raise BrokerTimezoneError(f"Unknown time zone {self.timezone!r}") from exc

    @classmethod
    def from_config(cls, data_cfg: dict[str, Any]) -> BrokerClock:
        """Build from the ``data`` config section; fail if the broker zone is not verified."""
        tz = data_cfg.get("broker_timezone")
        if not tz:
            raise BrokerTimezoneError(
                "data.broker_timezone is not set in configs/base.yaml. MT5 bar times are in the "
                "broker's server clock, not UTC. Run `python scripts/01_collect_data.py "
                "--check-only` to see the current server offset, then set broker_timezone and "
                "broker_time_offset_hours (see docs/data_collection.md)."
            )
        return cls(str(tz), int(data_cfg.get("broker_time_offset_hours") or 0))

    def utc_offset_at(self, when: datetime) -> timedelta:
        """Server clock minus UTC at the given instant."""
        local = pd.Timestamp(when).tz_convert(self.timezone)
        return local.utcoffset() + timedelta(hours=self.offset_hours)

    def utc_to_server(self, when: datetime) -> datetime:
        """Convert an aware datetime to the naive server wall-clock time."""
        if when.tzinfo is None:
            raise ValueError("Expected a timezone-aware datetime")
        return (when.astimezone(UTC) + self.utc_offset_at(when)).replace(tzinfo=None)

    def to_mt5_request(self, when: datetime) -> datetime:
        """Datetime to pass to ``copy_rates_range``: server wall-clock labelled as UTC.

        MT5 compares the argument's epoch seconds with its server-clock bar times, and
        an aware datetime avoids Python applying the local machine's time zone.
        """
        return self.utc_to_server(when).replace(tzinfo=UTC)

    def server_to_utc(self, server_times: pd.DatetimeIndex) -> pd.DatetimeIndex:
        """Convert naive server wall-clock timestamps to UTC.

        Ambiguous / non-existent local times (DST switches) raise instead of being guessed;
        for XAUUSD they fall on weekends, so hitting one means the zone is misconfigured.
        """
        local = pd.DatetimeIndex(server_times) - pd.Timedelta(hours=self.offset_hours)
        try:
            localized = local.tz_localize(self.timezone, ambiguous="raise", nonexistent="raise")
        except Exception as exc:  # pytz/zoneinfo AmbiguousTimeError, NonExistentTimeError
            raise BrokerTimezoneError(
                f"Bar time falls in a DST transition of {self.timezone}: {exc}. "
                "Check data.broker_timezone / broker_time_offset_hours."
            ) from exc
        return localized.tz_convert("UTC").as_unit("ns").rename(TIME_COLUMN)


@dataclass(frozen=True)
class BrokerInfo:
    """Non-sensitive description of the connected terminal / account (no login number)."""

    company: str | None
    server: str | None
    account_type: str | None
    terminal_build: int | None
    terminal_connected: bool | None
    max_bars: int | None


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested without MT5)
# ---------------------------------------------------------------------------


def iter_chunks(
    start: datetime, end: datetime, step: timedelta
) -> Iterator[tuple[datetime, datetime]]:
    """Yield consecutive half-open ``[chunk_start, chunk_end)`` windows over ``[start, end)``."""
    if step <= timedelta(0):
        raise ValueError("Chunk size must be positive")
    current = start
    while current < end:
        nxt = min(current + step, end)
        yield current, nxt
        current = nxt


def rates_to_frame(rates: Any, clock: BrokerClock) -> pd.DataFrame:
    """Convert the numpy structured array from ``copy_rates_*`` to canonical UTC candles."""
    frame = pd.DataFrame(rates)
    if frame.empty:
        return empty_candles()
    missing = [c for c in (TIME_COLUMN, *REQUIRED_COLUMNS) if c not in frame.columns]
    if missing:
        raise MT5DataError(f"MT5 rates are missing fields: {missing}")
    server_times = pd.DatetimeIndex(pd.to_datetime(frame[TIME_COLUMN].to_numpy(), unit="s"))
    frame.index = clock.server_to_utc(server_times)
    return normalize_columns(frame.drop(columns=TIME_COLUMN))


def _import_mt5() -> Any:
    try:
        import MetaTrader5 as mt5  # noqa: N813 - official package name
    except ImportError as exc:
        raise MT5NotInstalledError(
            "The 'MetaTrader5' package is not installed. Install it with "
            '`pip install -e ".[mt5]"` (Windows, 64-bit Python only).'
        ) from exc
    return mt5


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class MT5Client:
    """Read-only wrapper around the MetaTrader5 Python API.

    ``api`` can be injected (a mock in unit tests); by default the real package is
    imported on first use. Use as a context manager to guarantee ``shutdown()``.
    """

    def __init__(
        self, credentials: MT5Credentials | None = None, *, api: Any | None = None
    ) -> None:
        self.credentials = credentials or MT5Credentials()
        self._api = api
        self._connected = False
        self.broker: BrokerInfo | None = None

    # -- connection ---------------------------------------------------------

    @property
    def api(self) -> Any:
        """The MetaTrader5 module (imported lazily)."""
        if self._api is None:
            self._api = _import_mt5()
        return self._api

    @property
    def connected(self) -> bool:
        """True between a successful ``connect()`` and ``shutdown()``."""
        return self._connected

    def connect(self) -> BrokerInfo:
        """Initialise the terminal; on failure raise ``MT5ConnectionError`` with last_error()."""
        api = self.api
        creds = self.credentials
        kwargs: dict[str, Any] = {"timeout": creds.timeout_ms}
        if creds.login is not None:
            kwargs["login"] = creds.login
            if creds.password:
                kwargs["password"] = creds.password
            if creds.server:
                kwargs["server"] = creds.server
        args = (creds.terminal_path,) if creds.terminal_path else ()
        logger.info(
            "Connecting to MT5 terminal (%s; %s)",
            "custom terminal path" if creds.terminal_path else "default terminal",
            "account from .env" if creds.login is not None else "account already logged in",
        )
        if not api.initialize(*args, **kwargs):
            error = api.last_error()
            api.shutdown()  # release any partially initialised IPC state
            raise MT5ConnectionError(
                f"MetaTrader5.initialize() failed, last_error={error}. Check that MetaTrader 5 "
                "desktop is installed, running and logged in; set MT5_TERMINAL_PATH if several "
                "terminals are installed (see docs/data_collection.md)."
            )
        self._connected = True
        self.broker = self._broker_info()
        logger.info(
            "Connected: company=%s server=%s account=%s build=%s max_bars=%s",
            self.broker.company,
            self.broker.server,
            self.broker.account_type,
            self.broker.terminal_build,
            self.broker.max_bars,
        )
        if self.broker.server is None:
            logger.warning("No trading account is logged in; data may come only from local cache")
        if self.broker.terminal_connected is False:
            logger.warning("Terminal is not connected to the broker server; history may be stale")
        return self.broker

    def shutdown(self) -> None:
        """Close the connection (safe to call several times)."""
        if self._connected:
            self.api.shutdown()
            self._connected = False
            logger.info("MT5 connection closed")

    def __enter__(self) -> MT5Client:
        self.connect()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.shutdown()

    def _require_connection(self) -> Any:
        if not self._connected:
            raise MT5ConnectionError("Not connected to MT5; call connect() first")
        return self.api

    def _broker_info(self) -> BrokerInfo:
        api = self.api
        account = api.account_info()
        terminal = api.terminal_info()
        return BrokerInfo(
            company=getattr(account, "company", None) or getattr(terminal, "company", None),
            server=getattr(account, "server", None),
            account_type=_ACCOUNT_TYPES.get(getattr(account, "trade_mode", None)),
            terminal_build=getattr(terminal, "build", None),
            terminal_connected=getattr(terminal, "connected", None),
            max_bars=getattr(terminal, "maxbars", None),
        )

    # -- symbols ------------------------------------------------------------

    def find_similar_symbols(self, symbol: str) -> list[str]:
        """Return broker symbols that look like ``symbol`` (e.g. XAUUSDm, XAUUSD.a, GOLD)."""
        api = self._require_connection()
        base = re.sub(r"[^A-Za-z]", "", symbol)[:6]
        patterns = {f"*{symbol}*", f"*{base}*"}
        if base.upper().startswith("XAU"):
            patterns.add("*GOLD*")
        names: set[str] = set()
        for pattern in sorted(patterns):
            for info in api.symbols_get(group=pattern) or ():
                names.add(info.name)
        names.discard(symbol)
        return sorted(names)

    def resolve_symbol(self, symbol: str) -> str:
        """Check that ``symbol`` exists and is selected in Market Watch; return its name."""
        api = self._require_connection()
        info = api.symbol_info(symbol)
        if info is None:
            raise SymbolNotFoundError(symbol, self.find_similar_symbols(symbol))
        if not info.visible:
            logger.info("Symbol %s is not in Market Watch, selecting it", symbol)
            if not api.symbol_select(symbol, True):
                raise MT5Error(f"symbol_select({symbol!r}) failed, last_error={api.last_error()}")
        logger.info("Using broker symbol %s", info.name)
        return str(info.name)

    def estimate_server_utc_offset(
        self, symbol: str, now: datetime | None = None, wait_seconds: float = 3.0
    ) -> int | None:
        """Estimate the current server-minus-UTC offset in hours from the latest tick.

        Returns None when it cannot be trusted (no tick, or the last tick is old because
        the market is closed): the estimate is only valid while the symbol is trading.
        A symbol that was just added to Market Watch has no tick for a moment, so the
        tick is polled for up to ``wait_seconds``.
        """
        api = self._require_connection()
        deadline = time.monotonic() + wait_seconds
        while True:
            tick = api.symbol_info_tick(symbol)
            tick_time = getattr(tick, "time", 0) if tick is not None else 0
            if tick_time or time.monotonic() >= deadline:
                break
            time.sleep(0.25)
        if not tick_time:
            return None
        now = now or datetime.now(UTC)
        diff = float(tick_time) - now.timestamp()
        hours = round(diff / 3600)
        if abs(diff - hours * 3600) > 120 or not -12 <= hours <= 14:
            return None
        return int(hours)

    # -- rates --------------------------------------------------------------

    def fetch_rates(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        clock: BrokerClock,
        chunk_days: int = 30,
    ) -> pd.DataFrame:
        """Download candles with open time in ``[start, end)`` (aware datetimes, UTC).

        Each chunk requests ``[chunk_start, chunk_end - 1s]`` (``copy_rates_range`` is
        inclusive on both ends), so consecutive chunks neither overlap nor leave holes;
        a final de-duplication guards against DST edge cases. ``None`` from the API is an
        error; an empty array is a legitimate "no candles in this window" (weekend,
        holiday, or before the broker's history starts). Chunking does not bypass the
        terminal's "Max. bars in chart" / broker history limit.
        """
        api = self._require_connection()
        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError("start and end must be timezone-aware (UTC)")
        if start >= end:
            raise ValueError(f"start ({start}) must be before end ({end})")
        tf = timeframe.upper()
        if tf not in TIMEFRAME_MINUTES:
            raise ValueError(f"Unsupported timeframe {timeframe!r}")
        tf_constant = getattr(api, f"TIMEFRAME_{tf}")

        frames: list[pd.DataFrame] = []
        n_chunks = 0
        for chunk_start, chunk_end in iter_chunks(start, end, timedelta(days=chunk_days)):
            n_chunks += 1
            rates = api.copy_rates_range(
                symbol,
                tf_constant,
                clock.to_mt5_request(chunk_start),
                clock.to_mt5_request(chunk_end - timedelta(seconds=1)),
            )
            if rates is None:
                raise MT5DataError(
                    f"copy_rates_range({symbol}, {tf}, {chunk_start:%Y-%m-%d %H:%M}Z -> "
                    f"{chunk_end:%Y-%m-%d %H:%M}Z) returned None, last_error={api.last_error()}"
                )
            logger.debug("Chunk %s -> %s: %d candles", chunk_start, chunk_end, len(rates))
            if len(rates):
                frames.append(rates_to_frame(rates, clock))

        if not frames:
            logger.warning("MT5 returned no candles for %s %s in %s -> %s", symbol, tf, start, end)
            return empty_candles()
        df = ensure_utc_index(pd.concat(frames))
        df = df[(df.index >= start) & (df.index < end)]
        logger.info("Downloaded %d candles in %d chunk(s)", len(df), n_chunks)
        return df
