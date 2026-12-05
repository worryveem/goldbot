"""Per-symbol files of the paper run, shared by the bot and the management dashboard.

- manifests: ``<paths.paper_dir>/manifests/<symbol>_h1.json`` / ``_h4.json`` (same layout as
  ``scripts/12_paper_run.py --provision-h1/--provision-h4``) and ``<symbol>.symbol.json``;
- signal store: the configured (primary) symbol keeps ``paths.signals_dir`` itself (its
  existing ledger is untouched); any other symbol uses ``paths.signals_dir/<SYMBOL>/``, so
  every ``SignalStore`` / ``DeliveryStore`` holds one symbol (SIGNAL-005).

``provision_symbol`` creates the missing manifests from operator-chosen anchors (DOW-20,
SWING-015); an existing manifest is never overwritten.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.config import get_path
from gold_forecast.market_data.manifest import load_manifest
from gold_forecast.market_data.models import Timeframe
from gold_forecast.market_data.service import MarketDataService
from gold_forecast.market_data.settings import MarketDataSettings
from gold_forecast.strategy.swing import load_swing_settings, provision_swing_manifest


def manifest_path(base: dict, symbol: str, tf: Timeframe) -> Path:
    """Manifest file of (symbol, timeframe) - the layout of ``12_paper_run.py``."""
    return get_path(base, "paper_dir") / "manifests" / f"{symbol.lower()}_{tf.value.lower()}.json"


def symbol_spec_path(base: dict, symbol: str) -> Path:
    """Stored exchangeInfo specification of ``symbol`` (read by ``11_telegram --preview``)."""
    return get_path(base, "paper_dir") / "manifests" / f"{symbol.lower()}.symbol.json"


def manifests_ready(base: dict, symbol: str) -> bool:
    """True when both the H1 and the H4 manifest files exist."""
    return all(manifest_path(base, symbol, tf).is_file() for tf in (Timeframe.H1, Timeframe.H4))


def manifest_summary(base: dict, symbol: str) -> dict[str, Any]:
    """Per timeframe: exists, anchor, ATR validation status (no price data)."""
    out: dict[str, Any] = {}
    for tf in (Timeframe.H1, Timeframe.H4, Timeframe.M15):  # M15: DEC-M15-001
        path = manifest_path(base, symbol, tf)
        item: dict[str, Any] = {"exists": path.is_file()}
        if item["exists"]:
            try:
                manifest = load_manifest(path)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                item["error"] = type(exc).__name__
            else:
                if manifest is not None:
                    item["analysis_start_utc"] = manifest.analysis_start_utc.isoformat()
                    item["atr_status"] = str(manifest.atr_parity_status.value)
                    item["live_alerts_allowed"] = bool(manifest.live_alerts_allowed)
        out[tf.value] = item
    return out


def symbol_signals_dir(base: dict, symbol: str, primary_symbol: str) -> Path:
    """Signal / delivery store directory of ``symbol`` (one symbol per store)."""
    root = get_path(base, "signals_dir")
    return root if symbol == primary_symbol else root / symbol.upper()


def provision_symbol(
    service: MarketDataService,
    base: dict,
    settings: MarketDataSettings,
    *,
    h1_anchor: pd.Timestamp,
    h4_anchor: pd.Timestamp,
    now: pd.Timestamp,
) -> dict[str, Any]:
    """Write the symbol specification and the missing H1 / H4 manifests (DOW-20).

    ``service`` is connected to ``settings.symbol``. The anchors are the operator's (never
    derived here) and must be bar open times with enough warm-up bars after them
    (``SwingProvisioningError`` otherwise). Returns, per timeframe, ``created`` or ``exists``.
    """
    swing = load_swing_settings()
    spec = service.get_symbol_info()
    spec_path = symbol_spec_path(base, settings.symbol)
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    if not spec_path.exists():
        spec_path.write_text(json.dumps(spec.to_dict(), indent=2), encoding="utf-8")
    result: dict[str, Any] = {}
    for tf, anchor in ((Timeframe.H1, h1_anchor), (Timeframe.H4, h4_anchor)):
        path = manifest_path(base, settings.symbol, tf)
        if path.exists():
            result[tf.value] = "exists"  # never overwritten (DOW-20)
            continue
        series = service.get_historical_candles(tf, anchor, now=now)
        provision_swing_manifest(
            series,
            analysis_start_utc=anchor,
            settings=swing,
            spec=spec,
            broker_timezone=str(settings.broker_timezone),
            broker_time_offset_hours=settings.broker_time_offset_hours,
            created_at=now,
            path=path,
        )
        result[tf.value] = "created"
    return result
