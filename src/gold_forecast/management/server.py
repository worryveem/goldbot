"""HTTP server of the management dashboard (stdlib only, loopback only).

Serves the static UI (``management/static``) and routes ``/api/*`` to ``ManagementApi``.
``build_management_api`` wires the production components: the registry under
``paths.runtime_dir``, one status reader per bot (H1: lock under ``paths.signals_dir``,
heartbeat, log fallback; M15: ``<dir>/m15``), the bot controller (start / stop, DEC-OPS-003),
the Binance exchangeInfo validator and the manifest provisioner - all public market data, no
key. The server never loads ``.env`` (the bot it starts loads it itself).
"""

from __future__ import annotations

import json
import logging
import os
import socket
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.config import PROJECT_ROOT, get_path
from gold_forecast.management.api import ManagementApi, ProvisioningUnavailableError
from gold_forecast.management.control import (
    BotController,
    BotTarget,
    bot_targets,
    sweep_v1_target,
)
from gold_forecast.management.status import (
    BotStatusReader,
    LegacyLogTracker,
    SweepV1StatusReader,
)
from gold_forecast.management.validation import list_symbols, validate_symbol
from gold_forecast.market_data.binance import BinanceConnectionError, BinanceFuturesMarketDataSource
from gold_forecast.market_data.models import Timeframe
from gold_forecast.market_data.service import MarketDataService, build_market_data_source
from gold_forecast.market_data.settings import MarketDataSettings
from gold_forecast.notify import load_telegram_settings
from gold_forecast.runtime.management_settings import ManagementSettings
from gold_forecast.runtime.provisioning import manifest_path, manifest_summary, provision_symbol
from gold_forecast.runtime.registry import RegistryStore
from gold_forecast.strategy.tlv1 import load_tlv1_settings

_log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
}


def build_management_api(
    base: dict, market_config: dict, settings: ManagementSettings
) -> ManagementApi:
    """Production wiring (validator / provisioner use Binance public endpoints only)."""
    primary = MarketDataSettings.from_config(base, market_config)
    if not primary.is_binance:
        raise ValueError("symbol management needs market_data source binance_usdm (Q-108)")

    def source_factory() -> BinanceFuturesMarketDataSource:
        return BinanceFuturesMarketDataSource(
            base_url=primary.binance_base_url,
            timeout_seconds=primary.binance_timeout_seconds,
            contract_type=primary.binance_contract_type,
            max_clock_skew_seconds=primary.max_clock_skew_seconds,
            ip_guard=primary.binance_ip_guard_path,
        )

    def provisioner(symbol: str, h1: pd.Timestamp, h4: pd.Timestamp) -> dict[str, Any]:
        sym = MarketDataSettings.from_config(base, market_config, symbol=symbol)
        service = MarketDataService(build_market_data_source(sym), sym)
        try:
            service.connect()
            return provision_symbol(
                service, base, sym, h1_anchor=h1, h4_anchor=h4, now=pd.Timestamp.now(tz="UTC")
            )
        except (BinanceConnectionError, ConnectionError, TimeoutError) as exc:
            raise ProvisioningUnavailableError(str(exc)) from exc
        finally:
            service.disconnect()

    signals_dir = get_path(base, "signals_dir")
    runtime_dir = get_path(base, "runtime_dir")
    targets = {
        "SWEEP_V1": sweep_v1_target(signals_dir, runtime_dir),
        **bot_targets(signals_dir, runtime_dir),
    }
    readers: dict[str, Any] = {
        "SWEEP_V1": SweepV1StatusReader(
            signals_dir=targets["SWEEP_V1"].signals_dir,
            runtime_dir=targets["SWEEP_V1"].runtime_dir,
        ),
        **{
            name: BotStatusReader(
                signals_dir=target.signals_dir,
                runtime_dir=target.runtime_dir,
                settings=settings,
                # pre-heartbeat log fallback exists for H1 only (M15 / M30 logs are excluded)
                log_tracker=LegacyLogTracker(
                    settings.legacy_log_glob, root=PROJECT_ROOT, exclude=("m15", "m30")
                )
                if name == "H1"
                else None,
            )
            for name, target in targets.items()
            if name != "SWEEP_V1"
        },
    }

    def manifests_missing(target: BotTarget) -> list[str]:
        if target.name == "SWEEP_V1":
            return []
        if target.timeframe is Timeframe.M30:  # one manifest per V1 symbol (DEC-STRAT-008)
            return [
                f"M30 {symbol}"
                for symbol in load_tlv1_settings().symbols
                if not manifest_path(base, symbol, Timeframe.M30).is_file()
            ]
        return [
            tf.value
            for tf in target.needed
            if not manifest_path(base, primary.symbol, tf).is_file()
        ]

    controller = BotController(
        targets=targets,
        readers=readers,
        settings=settings,
        project_root=PROJECT_ROOT,
        manifests_missing=manifests_missing,
        telegram_enabled=lambda: load_telegram_settings().enabled,
    )
    return ManagementApi(
        settings=settings,
        registry=RegistryStore(
            runtime_dir,
            default_symbol=primary.symbol,
            max_symbols=settings.max_symbols,
            note_max_length=settings.note_max_length,
        ),
        status_reader=readers["H1"],
        controller=controller,
        catalog=lambda: list_symbols(source_factory=source_factory),
        validator=lambda symbol: validate_symbol(symbol, source_factory=source_factory),
        provisioner=provisioner,
        manifest_info=lambda symbol: manifest_summary(base, symbol),
        primary_symbol=primary.symbol,
    )


class _Handler(BaseHTTPRequestHandler):
    server_version = "goldbot-management"
    sys_version = ""
    api: ManagementApi  # set by make_server

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002, ANN401
        _log.debug("%s %s", self.address_string(), format % args)

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _api(self) -> None:
        length = self.headers.get("Content-Length") or "0"
        try:
            size = int(length)
        except ValueError:
            size = -1
        if size < 0 or size > self.api.settings.max_body_bytes:
            payload = {"error": "invalid or too large request body"}
            self._send(413, json.dumps(payload).encode(), "application/json")
            return
        body = self.rfile.read(size) if size else b""
        response = self.api.handle(self.command, self.path, headers=dict(self.headers), body=body)
        data = json.dumps(response.body, allow_nan=False, default=str).encode("utf-8")
        self._send(response.status, data, "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/"):
            self._api()
            return
        static = STATIC_FILES.get(path)
        if static is None:
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        name, content_type = static
        self._send(HTTPStatus.OK, (STATIC_DIR / name).read_bytes(), content_type)

    do_HEAD = do_GET  # noqa: N815

    def do_POST(self) -> None:  # noqa: N802
        self._api()

    def do_PATCH(self) -> None:  # noqa: N802
        self._api()

    def do_DELETE(self) -> None:  # noqa: N802
        self._api()


class _ExclusiveServer(ThreadingHTTPServer):
    """No address reuse: a second dashboard on the same port fails instead of sharing it
    (on Windows ``SO_REUSEADDR`` would let two processes bind the same port)."""

    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(api: ManagementApi) -> ThreadingHTTPServer:
    """Bound (not yet serving) server on ``settings.host:port``; ``OSError`` if in use."""
    handler = type("ManagementHandler", (_Handler,), {"api": api})
    return _ExclusiveServer((api.settings.host, api.settings.port), handler)
