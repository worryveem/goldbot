"""Bot management dashboard: real bot status, start / stop, symbol management (DEC-OPS-002/003).

A separate process next to the paper run (scripts/12_paper_run.py): it reads the bots' OS locks,
heartbeats and logs (H1 and M15), starts / stops them on request (DEC-OPS-003: one bot at a time
by default, management.bot.max_running_bots), edits the symbol registry
(<paths.runtime_dir>/symbols.json) and provisions manifests from Binance public market data. It
never sends Telegram itself, never touches orders and never loads .env (a bot it starts loads
.env itself). Loopback only (configs/management.yaml).

Container (docker-compose service bot_trade, docs/docker.md): with GOLDBOT_CONTAINER=1 the
server may bind GOLDBOT_DASHBOARD_HOST (0.0.0.0 inside the container; compose publishes the
port on the host loopback only), GOLDBOT_AUTOSTART=H1|M15[:send] starts that bot when the
dashboard starts, and SIGTERM (docker stop) stops the bots started here cleanly.

Usage:
    python scripts/14_management_dashboard.py               # http://127.0.0.1:3001
    python scripts/14_management_dashboard.py --port 8770
    python scripts/14_management_dashboard.py --check-only  # print the status once, no server
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from dataclasses import replace

from gold_forecast.config import load_config, load_market_data_config
from gold_forecast.management.control import BotControlError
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


def in_container() -> bool:
    return os.environ.get("GOLDBOT_CONTAINER") == "1"


def parse_autostart(text: str | None) -> tuple[str, bool] | None:
    """``"SWEEP_V1:send"`` / ``"M30:send"`` / ``"M15"`` / ``"H1:send"`` -> (bot, send)."""
    value = (text or "").strip()
    if not value:
        return None
    name, _, flag = value.partition(":")
    name = name.strip().upper()
    if name not in {"H1", "M15", "M30", "SWEEP_V1"} or flag.strip().lower() not in {"", "send"}:
        raise ValueError(
            "GOLDBOT_AUTOSTART must be SWEEP_V1, H1, M15 or M30, optionally with :send, "
            f"got {value!r}"
        )
    return name, flag.strip().lower() == "send"


def _terminate(signum, frame) -> None:  # noqa: ANN001, ARG001
    raise KeyboardInterrupt


def main() -> int:
    args = parse_args()
    base = load_config()
    level = base.get("logging", {}).get("level", "INFO")
    get_logger("gold_forecast", level)
    log = get_logger("management_dashboard", level)
    container = in_container()
    try:
        settings = load_management_settings()
        if args.port is not None:
            settings = replace(settings, port=args.port)
        host = os.environ.get("GOLDBOT_DASHBOARD_HOST")
        if host:
            if not container:
                raise ManagementConfigError(
                    "GOLDBOT_DASHBOARD_HOST is only honoured inside the bot_trade container "
                    "(GOLDBOT_CONTAINER=1)"
                )
            settings = replace(settings, host=host, container=True)
        autostart = parse_autostart(os.environ.get("GOLDBOT_AUTOSTART"))
        api = build_management_api(base, load_market_data_config(), settings)
    except (ManagementConfigError, ValueError, RegistryError) as exc:
        log.error("Configuration error: %s", exc)
        return 1
    if args.check_only:
        overview = api.overview()
        for bot in overview["bots"]:
            log.info("Bot %s: %s (lock %s)", bot["bot"], bot["state"], bot["lock"])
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
    signal.signal(signal.SIGTERM, _terminate)
    if autostart is not None and api.controller is not None:
        name, send = autostart
        try:
            result = api.controller.start(name, send=send)
            log.info("Autostart %s: pid %s, Telegram %s", name, result["pid"], send)
        except BotControlError as exc:
            log.warning("Autostart %s refused: %s", name, exc.message)
    log.info("Management dashboard on http://%s:%d (Ctrl+C to stop)", settings.host, settings.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Dashboard stopped")
    finally:
        server.server_close()
        if container and api.controller is not None:
            # docker stop: bots started here stop cleanly; on the host they keep running
            api.controller.shutdown(timeout=20)
    return 0


if __name__ == "__main__":
    sys.exit(main())
