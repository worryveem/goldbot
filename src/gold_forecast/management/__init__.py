"""Bot management dashboard (DEC-OPS-002): real bot status + symbol registry, signal-only.

The dashboard is a separate process: it reads the bot's lock, heartbeat and log, edits the
symbol registry and provisions manifests from Binance public market data. It never starts,
stops or signals the bot, never places / modifies / cancels orders and never sends Telegram.
"""

from gold_forecast.management.api import ApiResponse, ManagementApi
from gold_forecast.management.status import BotStatusReader, LegacyLogTracker, pid_alive
from gold_forecast.management.validation import SymbolCheck, validate_symbol

__all__ = [
    "ApiResponse",
    "BotStatusReader",
    "LegacyLogTracker",
    "ManagementApi",
    "SymbolCheck",
    "pid_alive",
    "validate_symbol",
]
