"""HTTP adapter of the management dashboard on a real loopback socket (no external network)."""

from __future__ import annotations

import http.client
import json
import socket
import threading

import pandas as pd
import pytest

from gold_forecast.management.api import ManagementApi
from gold_forecast.management.server import make_server
from gold_forecast.management.status import BotStatusReader
from gold_forecast.management.validation import SymbolCheck
from gold_forecast.runtime.management_settings import ManagementSettings
from gold_forecast.runtime.registry import RegistryStore


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path):
    settings = ManagementSettings(port=free_port())
    api = ManagementApi(
        settings=settings,
        registry=RegistryStore(tmp_path / "runtime", default_symbol="BTCUSDT"),
        status_reader=BotStatusReader(
            signals_dir=tmp_path / "signals",
            runtime_dir=tmp_path / "runtime",
            settings=settings,
            log_tracker=None,
        ),
        validator=lambda s: SymbolCheck(s, True, details={"quote_asset": "USDT"}),
        provisioner=lambda s, h1, h4: {},
        manifest_info=lambda s: {"H1": {"exists": False}, "H4": {"exists": False}},
        primary_symbol="BTCUSDT",
        clock=lambda: pd.Timestamp("2026-12-05", tz="UTC"),
    )
    srv = make_server(api)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield settings.port
    srv.shutdown()
    srv.server_close()


def request(port: int, method: str, path: str, body: dict | None = None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    data = None if body is None else json.dumps(body)
    conn.request(method, path, body=data, headers=headers or {})
    response = conn.getresponse()
    payload = response.read()
    conn.close()
    return response, payload


def test_static_ui_with_security_headers(server):
    response, payload = request(server, "GET", "/")
    assert response.status == 200 and b"/static/app.js" in payload
    assert "script-src 'self'" in response.getheader("Content-Security-Policy")
    assert response.getheader("X-Frame-Options") == "DENY"
    response, _ = request(server, "GET", "/static/app.js")
    assert response.status == 200 and "javascript" in response.getheader("Content-Type")
    assert request(server, "GET", "/static/../../configs/notify.yaml")[0].status == 404
    assert request(server, "GET", "/.env")[0].status == 404


def test_api_round_trip_over_http(server):
    response, payload = request(server, "GET", "/api/overview")
    assert response.status == 200 and json.loads(payload)["bot"]["state"] == "STOPPED"
    headers = {"Content-Type": "application/json", "X-Goldbot-Request": "1"}
    response, payload = request(
        server, "POST", "/api/symbols", {"symbol": "SOLUSDT", "expected_revision": 0}, headers
    )
    assert response.status == 201, payload
    response, _ = request(server, "POST", "/api/symbols", {"symbol": "ETHUSDT"}, {})
    assert response.status == 403  # no CSRF header


def test_port_in_use_is_reported(server, tmp_path):
    settings = ManagementSettings(port=server)
    api = ManagementApi(
        settings=settings,
        registry=RegistryStore(tmp_path, default_symbol="BTCUSDT"),
        status_reader=None,  # type: ignore[arg-type]
        validator=lambda s: SymbolCheck(s, True),
        provisioner=lambda s, h1, h4: {},
        manifest_info=lambda s: {},
        primary_symbol="BTCUSDT",
    )
    with pytest.raises(OSError):
        make_server(api)
