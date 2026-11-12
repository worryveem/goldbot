"""MetaTrader 5 client for downloading historical XAUUSD candles.

Responsibilities (to be implemented in the next step):
    - Initialise / shut down the MT5 terminal connection using credentials from ``.env``.
    - Download H1 rates (time, open, high, low, close, tick_volume, spread, real_volume)
      for a UTC date range.
    - Convert broker server time to UTC and drop the still-forming last candle.

The ``MetaTrader5`` package is an optional dependency (``pip install -e .[mt5]``)
and is imported lazily so the rest of the project works without it.

STATUS: PLACEHOLDER - no logic implemented yet.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime

import pandas as pd


@dataclass(frozen=True)
class MT5Credentials:
    """Connection settings read from environment variables (see ``.env.example``)."""

    login: int | None
    password: str | None
    server: str | None
    terminal_path: str | None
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


class MT5Client:
    """Thin wrapper around the MetaTrader5 Python API (not implemented yet)."""

    def __init__(self, credentials: MT5Credentials) -> None:
        self.credentials = credentials

    def connect(self) -> None:
        """Initialise the MT5 terminal and log in."""
        raise NotImplementedError("MT5Client.connect is planned for step 2 (data collection).")

    def shutdown(self) -> None:
        """Close the MT5 connection."""
        raise NotImplementedError("MT5Client.shutdown is planned for step 2 (data collection).")

    def fetch_rates(
        self, symbol: str, timeframe: str, start: datetime, end: datetime
    ) -> pd.DataFrame:
        """Download closed candles for ``symbol`` in ``[start, end)`` (UTC).

        Expected output: DataFrame indexed by UTC ``time`` with columns
        open, high, low, close, tick_volume, spread, real_volume.
        """
        raise NotImplementedError("MT5Client.fetch_rates is planned for step 2 (data collection).")
