"""Management API: symbol CRUD, validation, provisioning, request safety (DEC-OPS-002)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

import test_market_data_binance as tmb
from gold_forecast.management.api import ManagementApi, ProvisioningUnavailableError
from gold_forecast.management.server import STATIC_DIR
from gold_forecast.management.status import BotStatusReader
from gold_forecast.management.validation import SymbolCheck, validate_symbol
from gold_forecast.market_data.binance import BinanceFuturesMarketDataSource
from gold_forecast.runtime.management_settings import ManagementSettings
from gold_forecast.runtime.registry import RegistryError, RegistryStore

pytestmark = pytest.mark.usefixtures("no_network")

T0 = pd.Timestamp("2026-12-05 04:00", tz="UTC")
HOST = {"Host": "127.0.0.1:8765"}
WRITE = {**HOST, "X-Goldbot-Request": "1", "Content-Type": "application/json"}


class Harness:
    def __init__(self, tmp_path: Path) -> None:
        self.valid = {"BTCUSDT", "SOLUSDT", "ETHUSDT"}
        self.transient = False
        self.manifests: dict[str, set[str]] = {"BTCUSDT": {"H1", "H4"}}
        self.provisioned: list[tuple] = []
        self.provision_error: Exception | None = None
        settings = ManagementSettings(max_symbols=4)
        self.registry = RegistryStore(tmp_path / "runtime", default_symbol="BTCUSDT", max_symbols=4)
        self.api = ManagementApi(
            settings=settings,
            registry=self.registry,
            status_reader=BotStatusReader(
                signals_dir=tmp_path / "signals",
                runtime_dir=tmp_path / "runtime",
                settings=settings,
                log_tracker=None,
                clock=lambda: T0,
            ),
            validator=self.validator,
            provisioner=self.provisioner,
            manifest_info=lambda s: {
                tf: {"exists": tf in self.manifests.get(s, set())} for tf in ("H1", "H4")
            },
            primary_symbol="BTCUSDT",
            clock=lambda: T0,
        )

    def validator(self, symbol: str) -> SymbolCheck:
        if self.transient:
            return SymbolCheck(symbol, False, "Binance unreachable", transient=True)
        if symbol not in self.valid:
            return SymbolCheck(symbol, False, f"Symbol {symbol!r} not found")
        return SymbolCheck(symbol, True, details={"tick_size": 0.01, "quote_asset": "USDT"})

    def provisioner(self, symbol: str, h1: pd.Timestamp, h4: pd.Timestamp) -> dict:
        if self.provision_error is not None:
            raise self.provision_error
        self.provisioned.append((symbol, h1, h4))
        self.manifests[symbol] = {"H1", "H4"}
        return {"H1": "created", "H4": "created"}

    def call(self, method: str, path: str, body: dict | None = None, headers=None):
        data = b"" if body is None else json.dumps(body).encode()
        return self.api.handle(method, path, headers=headers or WRITE, body=data)

    def rev(self) -> int:
        return self.call("GET", "/api/overview", headers=HOST).body["registry"]["revision"]


@pytest.fixture
def h(tmp_path) -> Harness:
    return Harness(tmp_path)


def test_overview_shows_stopped_bot_and_default_symbol(h):
    r = h.call("GET", "/api/overview", headers=HOST)
    assert r.status == 200
    assert r.body["bot"]["state"] == "STOPPED"
    [btc] = r.body["symbols"]
    assert btc["symbol"] == "BTCUSDT" and btc["primary"] and btc["effective_state"] == "STOPPED"
    assert r.body["registry"] == {
        "revision": 0,
        "updated_at": None,
        "stored": False,
        "applied_by_bot": False,
    }


def test_add_validates_registers_and_provisions_with_both_anchors(h):
    r = h.call(
        "POST",
        "/api/symbols",
        {
            "symbol": "solusdt",
            "note": "alt",
            "h1_anchor": "2026-10-01T00:00Z",
            "h4_anchor": "2026-06-01T00:00Z",
            "expected_revision": 0,
        },
    )
    assert r.status == 201, r.body
    assert r.body["revision"] == 1 and r.body["provision"]["ok"]
    assert h.provisioned == [
        ("SOLUSDT", pd.Timestamp("2026-10-01", tz="UTC"), pd.Timestamp("2026-06-01", tz="UTC"))
    ]
    entry = h.registry.read().get("SOLUSDT")
    assert entry.note == "alt" and entry.validation["quote_asset"] == "USDT"


def test_add_without_anchors_only_registers(h):
    r = h.call("POST", "/api/symbols", {"symbol": "ETHUSDT", "expected_revision": 0})
    assert r.status == 201 and "provision" not in r.body and not h.provisioned


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"symbol": "DOGEUSDT", "expected_revision": 0}, 422),  # not on Binance
        ({"symbol": "BTCUSDT", "expected_revision": 0}, 409),  # already registered
        ({"symbol": "bad symbol", "expected_revision": 0}, 400),
        ({"symbol": "SOLUSDT"}, 400),  # no revision
        ({"symbol": "SOLUSDT", "expected_revision": 7}, 409),  # stale editor
        ({"symbol": "SOLUSDT", "expected_revision": 0, "h1_anchor": "2026-10-01"}, 400),
        ({"symbol": "SOLUSDT", "expected_revision": 0, "paused": "yes"}, 400),
    ],
)
def test_add_refusals_change_nothing(h, body, status):
    r = h.call("POST", "/api/symbols", body)
    assert r.status == status, r.body
    assert h.registry.read().symbols == ("BTCUSDT",) and not h.registry.exists


def test_unreachable_binance_is_a_transient_502(h):
    h.transient = True
    r = h.call("POST", "/api/symbols", {"symbol": "SOLUSDT", "expected_revision": 0})
    assert r.status == 502 and r.body["check"]["transient"]


def test_pause_resume_note_and_remove(h):
    h.call("POST", "/api/symbols", {"symbol": "SOLUSDT", "expected_revision": 0})
    r = h.call(
        "PATCH", "/api/symbols/SOLUSDT", {"paused": True, "note": "x", "expected_revision": 1}
    )
    assert r.status == 200 and h.registry.read().get("SOLUSDT").paused
    assert (
        h.call("PATCH", "/api/symbols/SOLUSDT", {"paused": True, "expected_revision": 1}).status
        == 409
    )
    assert (
        h.call("PATCH", "/api/symbols/SOLUSDT", {"symbol": "X", "expected_revision": 2}).status
        == 400
    )
    assert h.call("PATCH", "/api/symbols/SOLUSDT", {"expected_revision": 2}).status == 400
    assert (
        h.call("PATCH", "/api/symbols/NOPEUSDT", {"paused": True, "expected_revision": 2}).status
        == 404
    )
    r = h.call("DELETE", "/api/symbols/SOLUSDT", {"expected_revision": 2})
    assert r.status == 200 and h.registry.read().symbols == ("BTCUSDT",)


def test_anchor_of_an_existing_manifest_is_never_changed(h):
    r = h.call(
        "PATCH", "/api/symbols/BTCUSDT", {"h1_anchor": "2026-11-01T00:00Z", "expected_revision": 0}
    )
    assert r.status == 409 and "DOW-20" in r.body["error"]


def test_provision_endpoint_stores_anchors_and_reports_failures(h):
    h.call("POST", "/api/symbols", {"symbol": "SOLUSDT", "expected_revision": 0})
    assert h.call("POST", "/api/symbols/SOLUSDT/provision", {"expected_revision": 1}).status == 400
    h.provision_error = ValueError("Only 12 bar(s) after anchor; 250 warm-up bars needed")
    r = h.call(
        "POST",
        "/api/symbols/SOLUSDT/provision",
        {
            "h1_anchor": "2026-12-01T00:00Z",
            "h4_anchor": "2026-12-01T00:00Z",
            "expected_revision": 1,
        },
    )
    assert (
        r.status == 200
        and not r.body["provision"]["ok"]
        and "warm-up" in r.body["provision"]["error"]
    )
    assert h.registry.read().get("SOLUSDT").h1_anchor == "2026-12-01T00:00:00Z"
    h.provision_error = ProvisioningUnavailableError("timeout")
    r = h.call("POST", "/api/symbols/SOLUSDT/provision", {"expected_revision": 2})
    assert r.body["provision"]["transient"]
    h.provision_error = None
    r = h.call("POST", "/api/symbols/SOLUSDT/provision", {"expected_revision": 2})
    assert r.body["provision"] == {"ok": True, "timeframes": {"H1": "created", "H4": "created"}}


def test_revalidate_stores_fresh_exchange_info(h):
    r = h.call("POST", "/api/symbols/BTCUSDT/revalidate", {"expected_revision": 0})
    assert r.status == 200 and r.body["check"]["ok"]
    assert h.registry.read().get("BTCUSDT").validation["tick_size"] == 0.01


# -- request safety -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "127.0.0.1:8765", "Content-Type": "application/json"},  # no CSRF header
        {**WRITE, "Origin": "http://evil.example"},
        {**WRITE, "Host": "evil.example:8765"},  # DNS rebinding
        {"Host": "127.0.0.1:8765", "X-Goldbot-Request": "1", "Content-Type": "text/plain"},
    ],
)
def test_unsafe_requests_are_refused(h, headers):
    r = h.call("POST", "/api/symbols", {"symbol": "SOLUSDT", "expected_revision": 0}, headers)
    assert r.status in (403, 415) and not h.registry.exists


def test_get_with_foreign_host_is_refused(h):
    assert h.call("GET", "/api/overview", headers={"Host": "attacker:8765"}).status == 403


def test_same_origin_request_is_accepted(h):
    headers = {**WRITE, "Origin": "http://127.0.0.1:8765"}
    r = h.call("POST", "/api/symbols", {"symbol": "SOLUSDT", "expected_revision": 0}, headers)
    assert r.status == 201


def test_bad_json_unknown_route_and_large_body(h):
    r = h.api.handle("POST", "/api/symbols", headers=WRITE, body=b"{nope")
    assert r.status == 400
    assert h.call("GET", "/api/nothing", headers=HOST).status == 404
    big = json.dumps({"note": "x" * 20000}).encode()
    assert h.api.handle("POST", "/api/symbols", headers=WRITE, body=big).status == 413


def test_internal_error_is_a_json_500_without_traceback(h, monkeypatch):
    def boom():
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(h.api.status_reader, "read", boom)
    r = h.call("GET", "/api/status", headers=HOST)
    assert r.status == 500 and "Traceback" not in json.dumps(r.body)


def test_responses_never_contain_secrets(h, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:SECRETTOKEN")
    h.call("POST", "/api/symbols", {"symbol": "SOLUSDT", "expected_revision": 0})
    text = json.dumps(h.call("GET", "/api/overview", headers=HOST).body)
    assert "SECRETTOKEN" not in text and "TELEGRAM" not in text


def test_ui_never_builds_html_from_data_and_has_no_inline_code():
    js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "eval(" not in js
    assert "<script>" not in html and "style=" not in html and "onclick=" not in html
    assert "tradingview" not in (js + html).lower()


# -- Binance exchangeInfo validation (public endpoints, fake transport) ------------------------


def validator_for(fake) -> callable:
    return lambda s: validate_symbol(
        s, source_factory=lambda: BinanceFuturesMarketDataSource(http_get=fake), now=T0
    )


@pytest.fixture
def fake():
    return tmb.FakeBinance({}, T0)


def test_valid_perpetual_usdt_symbol(fake):
    check = validator_for(fake)("btcusdt")
    assert check.ok and check.details["tick_size"] == 0.1 and check.details["step_size"] == 0.001
    assert check.details["contract_type"] == "PERPETUAL"
    assert all("/fapi/v1/" in url and "order" not in url for url in fake.calls)


def test_unknown_quarterly_halted_and_non_usdt_symbols_are_refused(fake):
    validate = validator_for(fake)
    assert not validate("DOGEUSDT").ok
    with pytest.raises(RegistryError):
        validate("BTCUSDT_261225")  # delivery contract names never pass the format check
    fake.info["symbols"][0]["contractType"] = "CURRENT_QUARTER"
    assert "expected 'PERPETUAL'" in validate("BTCUSDT").reason
    fake.info["symbols"][0].update(contractType="PERPETUAL", status="SETTLING")
    assert "not TRADING" in validate("BTCUSDT").reason
    fake.info["symbols"][0].update(status="TRADING", quoteAsset="USDC")
    check = validate("BTCUSDT")
    assert not check.ok and "USDC" in check.reason and not check.transient


def test_unreachable_binance_is_transient(fake):
    fake.failures = [503]
    check = validator_for(fake)("BTCUSDT")
    assert not check.ok and check.transient


def test_ip_ban_answer_is_reported_as_refused_and_transient(fake):
    fake.failures = [418]
    check = validator_for(fake)("BTCUSDT")
    assert not check.ok and check.transient and "refused" in check.reason
