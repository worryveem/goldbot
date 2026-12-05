"""Market Data Engine of the signal bot (Context 02): closed H1/H4 candles, quotes, ATR.

Layering (ENG-10, ENG-13): ``binance`` (active, Q-108: Binance USDⓈ-M public data) /
``adapters`` (MT5 read-only for the research stage, replay) -> ``service`` (closed-candle
policy, validation, retries) -> strategy engines. ``models``, ``timeframes``,
``validation`` and ``atr`` are pure. Sources are read-only: no order, account or position
function exists.
"""

from gold_forecast.market_data.adapters import (
    MarketDataSource,
    MT5MarketDataSource,
    ReplayMarketDataSource,
    SymbolSpecificationError,
)
from gold_forecast.market_data.atr import (
    AtrCalculationError,
    AtrResult,
    calculate_atr,
    is_usable_atr,
    true_range,
    validate_native_atr,
)
from gold_forecast.market_data.binance import (
    BinanceClockError,
    BinanceConnectionError,
    BinanceDataError,
    BinanceError,
    BinanceFuturesMarketDataSource,
    BinanceRateLimitError,
    BinanceRequestError,
    BinanceSymbolError,
    HttpResponse,
)
from gold_forecast.market_data.manifest import (
    DEFAULT_WARMUP_BARS,
    AnalysisManifest,
    AtrParityStatus,
    ManifestExistsError,
    data_snapshot_id,
    load_manifest,
    new_manifest,
    save_manifest,
)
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
    SymbolSpecificationMismatchError,
    build_market_data_source,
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
    "BinanceClockError",
    "BinanceConnectionError",
    "BinanceDataError",
    "BinanceError",
    "BinanceFuturesMarketDataSource",
    "BinanceRateLimitError",
    "BinanceRequestError",
    "BinanceSymbolError",
    "HttpResponse",
    "build_market_data_source",
    "validate_native_atr",
    "DEFAULT_WARMUP_BARS",
    "AnalysisManifest",
    "AtrCalculationError",
    "AtrParityStatus",
    "AtrResult",
    "Candle",
    "CandleSeries",
    "CandleValidationResult",
    "DataStatus",
    "MT5MarketDataSource",
    "ManifestExistsError",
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
    "SymbolSpecificationMismatchError",
    "Timeframe",
    "calculate_atr",
    "closed_as_of",
    "data_snapshot_id",
    "evaluate_quote",
    "is_usable_atr",
    "latest_closed_h4_for_h1",
    "load_manifest",
    "new_manifest",
    "save_manifest",
    "split_closed",
    "synchronize",
    "true_range",
    "validate_candles",
]
