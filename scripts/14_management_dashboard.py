"""Bot management dashboard: real bot status + symbol management (DEC-OPS-002).

A separate process next to the paper run (scripts/12_paper_run.py): it reads the bot's OS lock,
heartbeat and log, edits the symbol registry (<paths.runtime_dir>/symbols.json) and provisions
manifests from Binance public market data. It never starts / stops the bot, never sends
Telegram, never touches orders and never loads .env. Loopback only (configs/management.yaml).

Usage:
    python scripts/14_management_dashboard.py               # http://127.0.0.1:8765
    python scripts/14_management_dashboard.py --port 8770
    python scripts/14_management_dashboard.py --check-only  # print the status once, no server
"""

from __future__ import annotations

import argparse
import json
import sys

from gold_forecast.config import load_config, load_market_data_config
from gold_forecast.management.server import build_management_api, make_server
from gold_forecast.runtime.management_settings import (
    ManagementConfigError,
    load_management_settings,
)
from gold_forecast.runtime.registry import RegistryError
from gold_forecast.utils.logger import get_logger


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=None, help="Port (default: config)")
    parser.add_argument("--check-only", action="store_true", help="Print the status, no server")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    base = load_config()
    level = base.get("logging", {}).get("level", "INFO")
    get_logger("gold_forecast", level)
    log = get_logger("management_dashboard", level)
    try:
        settings = load_management_settings()
        if args.port is not None:
            from dataclasses import replace

            settings = replace(settings, port=args.port)
        api = build_management_api(base, load_market_data_config(), settings)
    except (ManagementConfigError, ValueError, RegistryError) as exc:
        log.error("Configuration error: %s", exc)
        return 1
    if args.check_only:
        overview = api.overview()
        bot = overview["bot"]
        log.info("Bot %s (mode %s, lock %s)", bot["state"], bot["mode"], bot["lock"])
        print(json.dumps(overview, indent=2, default=str))
        return 0
    try:
        server = make_server(api)
    except OSError as exc:
        log.error(
            "Cannot listen on %s:%d (%s): another dashboard running?",
            settings.host,
            settings.port,
            exc,
        )
        return 1
    log.info("Management dashboard on http://%s:%d (Ctrl+C to stop)", settings.host, settings.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Dashboard stopped")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
