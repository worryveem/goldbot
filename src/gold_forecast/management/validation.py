"""Symbol validation against Binance USDⓈ-M ``exchangeInfo`` (public, read-only, no key).

Reuses ``BinanceFuturesMarketDataSource`` (only public market data paths exist there, Q-108):
the symbol must exist, be of the configured ``contract_type`` (PERPETUAL), have status
``TRADING`` and be quoted in USDT (the leverage display is in USDT, LEV-001...004). The
returned details (tick size, step size, assets) are stored in the registry for display only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from gold_forecast.market_data.adapters import SymbolSpecificationError
from gold_forecast.market_data.binance import (
    BinanceConnectionError,
    BinanceError,
    BinanceFuturesMarketDataSource,
    BinanceRateLimitError,
    BinanceRequestError,
    BinanceSymbolError,
)
from gold_forecast.runtime.registry import normalize_symbol, utc_iso

REQUIRED_QUOTE_ASSET = "USDT"

SourceFactory = Callable[[], BinanceFuturesMarketDataSource]


@dataclass(frozen=True)
class SymbolCheck:
    """Outcome of one validation (``ok`` False with a reason; ``transient`` = retry later)."""

    symbol: str
    ok: bool
    reason: str | None = None
    transient: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """JSON view."""
        return {
            "symbol": self.symbol,
            "ok": self.ok,
            "reason": self.reason,
            "transient": self.transient,
            "details": dict(self.details),
        }


def validate_symbol(
    symbol: str, *, source_factory: SourceFactory, now: pd.Timestamp | None = None
) -> SymbolCheck:
    """Check ``symbol`` on Binance USDⓈ-M; never raises for exchange answers."""
    name = normalize_symbol(symbol)
    now = now or pd.Timestamp.now(tz="UTC")
    source = source_factory()
    try:
        source.connect()
        spec = source.symbol_specification(name, now)
    except BinanceSymbolError as exc:
        return SymbolCheck(name, False, str(exc))
    except BinanceRateLimitError as exc:  # HTTP 429 / 418: no request until Retry-After
        return SymbolCheck(
            name, False, f"Binance refused the request (rate limit / IP ban): {exc}", transient=True
        )
    except BinanceConnectionError as exc:
        return SymbolCheck(
            name, False, f"Binance unreachable / rate limited: {exc}", transient=True
        )
    except BinanceRequestError as exc:  # e.g. HTTP 418 / 403: IP temporarily banned
        return SymbolCheck(
            name, False, f"Binance refused the request (IP ban?): {exc}", transient=True
        )
    except (BinanceError, SymbolSpecificationError) as exc:
        return SymbolCheck(name, False, f"unusable exchangeInfo: {exc}", transient=True)
    finally:
        source.disconnect()
    details = {
        "contract_type": spec.contract_type,
        "base_asset": spec.currency_base,
        "quote_asset": spec.currency_profit,
        "tick_size": spec.trade_tick_size,
        "step_size": spec.quantity_step,
        "price_digits": spec.digits,
        "validated_at": utc_iso(now),
    }
    if spec.currency_profit != REQUIRED_QUOTE_ASSET:
        return SymbolCheck(
            name,
            False,
            f"{name} is quoted in {spec.currency_profit!r}, only {REQUIRED_QUOTE_ASSET} "
            "contracts are supported (USDT leverage display, LEV-001)",
            details=details,
        )
    return SymbolCheck(name, True, None, details=details)


@dataclass(frozen=True)
class SymbolCatalog:
    """USDT perpetual symbols tradable now (``ok`` False with a reason on failure)."""

    ok: bool
    symbols: tuple[dict[str, str], ...] = ()
    reason: str | None = None
    transient: bool = False


def list_symbols(*, source_factory: SourceFactory) -> SymbolCatalog:
    """Every TRADING USDT contract of the configured type (exchangeInfo); never raises."""
    source = source_factory()
    try:
        source.connect()
        rows = source.tradable_symbols()
    except BinanceRateLimitError as exc:
        return SymbolCatalog(
            False,
            reason=f"Binance refused the request (rate limit / IP ban): {exc}",
            transient=True,
        )
    except (BinanceConnectionError, BinanceRequestError) as exc:
        return SymbolCatalog(False, reason=f"Binance unreachable / refused: {exc}", transient=True)
    except BinanceError as exc:
        return SymbolCatalog(False, reason=f"unusable exchangeInfo: {exc}", transient=True)
    finally:
        source.disconnect()
    usdt = sorted(
        (r for r in rows if r["quote_asset"] == REQUIRED_QUOTE_ASSET), key=lambda r: r["symbol"]
    )
    return SymbolCatalog(True, tuple(usdt))
