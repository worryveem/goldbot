"""Market Data Engine of the signal bot (Context 02): closed H1/H4 candles, quotes, ATR.

Layering (ENG-10, ENG-13): ``adapters`` (MT5 read-only / replay) -> ``service``
(closed-candle policy, validation, retries) -> strategy engines. ``models``,
``timeframes``, ``validation`` and ``atr`` are pure and need no MT5 terminal.
MetaTrader 5 is only a data source: no order or position function is ever called.
"""

from gold_forecast.market_data.adapters import (
    MarketDataSource,
    MT5MarketDataSource,
    ReplayMarketDataSource,
    SymbolSpecificationError,
)
from gold_forecast.market_data.atr import AtrCalculationError, AtrResult, calculate_atr, true_range
from gold_forecast.market_data.models import (
    Candle,
    CandleSeries,
    CandleValidationResult,
    DataStatus,
    MarketQuote,
    PriceSource,
    QualityIssue,
    QuoteStatus,
    RawTick,
    SymbolSpecification,
    Timeframe,
)
from gold_forecast.market_data.service import (
    MarketDataError,
    MarketDataQualityError,
    MarketDataService,
    MarketDataUnavailableError,
)
from gold_forecast.market_data.settings import MarketDataConfigError, MarketDataSettings
from gold_forecast.market_data.timeframes import (
    MultiTimeframeView,
    closed_as_of,
    latest_closed_h4_for_h1,
    split_closed,
    synchronize,
)
from gold_forecast.market_data.validation import evaluate_quote, validate_candles

__all__ = [
    "AtrCalculationError",
    "AtrResult",
    "Candle",
    "CandleSeries",
    "CandleValidationResult",
    "DataStatus",
    "MT5MarketDataSource",
    "MarketDataConfigError",
    "MarketDataError",
    "MarketDataQualityError",
    "MarketDataService",
    "MarketDataSettings",
    "MarketDataSource",
    "MarketDataUnavailableError",
    "MarketQuote",
    "MultiTimeframeView",
    "PriceSource",
    "QualityIssue",
    "QuoteStatus",
    "RawTick",
    "ReplayMarketDataSource",
    "SymbolSpecification",
    "SymbolSpecificationError",
    "Timeframe",
    "calculate_atr",
    "closed_as_of",
    "evaluate_quote",
    "latest_closed_h4_for_h1",
    "split_closed",
    "synchronize",
    "true_range",
    "validate_candles",
]
