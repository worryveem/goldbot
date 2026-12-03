"""Signal bot - Telegram Notification Engine: offline configuration check and message preview.

Flow (OFFLINE - this script never sends a message and never opens a network connection):
    configs/notify.yaml + .env -> validated settings, secrets present / well-formed (values are
    never printed) -> optional preview: READY decisions of the Signal ledger (paths.signals_dir)
    formatted with the stored symbol specification (data/raw/<symbol>_h1.symbol.json) and their
    delivery eligibility at the current time.

Sending is done by ``gold_forecast.notify.NotificationService`` inside the runtime (Context 11)
and stays disabled until the owner enables it (telegram.enabled, delivery.max_delay_seconds,
TG-11) and every upstream live gate is verified. A live smoke test is a separate, explicitly
approved step (Prompt #18 checklist).

Usage:
    python scripts/11_telegram.py                 # configuration + secrets check
    python scripts/11_telegram.py --preview       # + preview of stored READY decisions
"""

from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from gold_forecast.config import (
    get_path,
    load_config,
    load_env,
    load_market_data_config,
)
from gold_forecast.market_data.models import PriceSource, SymbolSpecification
from gold_forecast.notify import (
    MessageFormatError,
    TelegramConfigError,
    TelegramCredentials,
    assess_eligibility,
    format_signal_message,
    load_telegram_settings,
)
from gold_forecast.signals import SignalStore, SignalStoreError, load_signal_settings
from gold_forecast.utils.logger import get_logger


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--preview", action="store_true", help="Preview stored READY decisions")
    return parser.parse_args()


def load_spec(base: dict, symbol: str) -> SymbolSpecification:
    """Symbol specification saved by the paper run provisioning (Binance, Q-108), else the
    legacy one stored next to the raw MT5 H1 data."""
    path = get_path(base, "paper_dir") / "manifests" / f"{symbol.lower()}.symbol.json"
    if not path.exists():
        path = get_path(base, "raw_dir") / f"{symbol.lower()}_h1.symbol.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    spec = SymbolSpecification(
        symbol=data["symbol"],
        broker_server=data["broker_server"],
        digits=int(data["digits"]),
        point=float(data["point"]),
        trade_tick_size=float(data["trade_tick_size"]),
        price_source=PriceSource(data["price_source"]),
        retrieved_at=pd.Timestamp(data["retrieved_at"]),
    )
    if data.get("spec_hash") != spec.spec_hash:
        raise ValueError(f"{path.name}: spec_hash does not match its content")
    return spec


def main() -> int:
    args = parse_args()
    log = get_logger("11_telegram")
    load_env()
    try:
        settings = load_telegram_settings()
    except TelegramConfigError as exc:
        log.error("configs/notify.yaml: %s", exc)
        return 2
    log.info(
        "telegram.enabled=%s | deadline (max_delay_seconds)=%s | attempts=%d | backoff %.0fs x%.0f",
        settings.enabled,
        settings.max_delay_seconds,
        settings.max_attempts,
        settings.backoff_base_seconds,
        settings.backoff_factor,
    )
    try:
        creds = TelegramCredentials.from_env(settings)
        log.info("secrets: token set, %d destination(s) configured", len(creds.chat_ids))
    except TelegramConfigError as exc:
        log.warning("secrets: %s", exc)  # names the variable, never its value
    if not settings.enabled or not settings.deadline_resolved:
        log.warning("LIVE BLOCKED: nothing will be sent (enabled=false or deadline null - TG-11)")
    if not args.preview:
        return 0

    base = load_config()
    symbol = load_market_data_config().get("symbol") or base["data"]["symbol"]
    signal_settings = load_signal_settings()
    store = SignalStore(get_path(base, "signals_dir"))
    try:
        ledger = store.load(symbol, signal_settings.ledger_hash)
        spec = load_spec(base, symbol)
    except (SignalStoreError, OSError, ValueError, KeyError) as exc:
        log.error("preview unavailable: %s", exc)
        return 1
    ready = ledger.ready()
    log.info("%s: %d decision(s), %d READY", symbol, len(ledger.decisions), len(ready))
    now = pd.Timestamp.now(tz="UTC")
    for decision in ready:
        elig = assess_eligibility(decision, now=now, settings=settings, symbol=spec.symbol)
        reasons = ",".join(r.value for r in elig.reasons) or "eligible"
        try:
            text = format_signal_message(
                decision.signal, tick_size=spec.trade_tick_size, settings=settings
            )
        except MessageFormatError as exc:
            text = f"<format error: {exc}>"
        sys.stdout.write(f"--- {decision.decision_id} [{reasons}] (preview, not sent)\n{text}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
