"""Live signal-only runner and durable store for Sweep_Liquidity_v1 (DEC-STRAT-009).

Implements SLV1-007...SLV1-010, ARCH-001...008, SIGNAL-001/004, TG-11/12/17:
- Read-only public Binance USD-M market data via ``BinanceFuturesMarketDataSource`` (with
  ``BinanceIpGuard`` and paced weight budget; no API key, no order endpoint).
- Closed-candle policy (ENG-22): only H4 bars whose ``open_time + 4h <= now`` are evaluated.
- No retroactive/late alerts (SLV1-009 / SIGNAL-004): a signal is delivered only if its H4
  confirmation bar closed within ``max_signal_age_seconds`` of ``now``.
- Durable atomic state under ``data/signals/sweep_v1/`` (``ledger.json`` + ``deliveries.jsonl``)
  prevents duplicate alerts across restarts and tracks open signal lifecycle per symbol.
- Telegram delivery is strictly gated behind ``send=True`` AND ``telegram.enabled=True``.
"""

from __future__ import annotations

import json
import math
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from gold_forecast.market_data.binance import BinanceError, BinanceFuturesMarketDataSource
from gold_forecast.market_data.models import SymbolSpecification, Timeframe, require_utc
from gold_forecast.notify.formatter import (
    MessageFormatError,
    _format_rr_ratio,
    _plain,
    format_leverage,
    format_price,
)
from gold_forecast.notify.models import SendOutcome, SendResult
from gold_forecast.notify.settings import (
    TELEGRAM_MAX_MESSAGE_CHARS,
    TelegramCredentials,
    TelegramSettings,
)
from gold_forecast.notify.transport import BotApiTransport, TelegramTransport
from gold_forecast.runtime.files import atomic_write_json, read_json_file
from gold_forecast.strategy.risk.pricing import RoundDirection
from gold_forecast.strategy.risk.settings import LeverageSettings, RiskSettings
from gold_forecast.strategy.sweep_v1.engine import analyze_sweep_v1
from gold_forecast.strategy.sweep_v1.models import SweepV1Signal
from gold_forecast.strategy.sweep_v1.settings import SweepV1Settings
from gold_forecast.strategy.trendline.filters import Side

_H4_DELTA = pd.Timedelta(hours=4)
_EPS = 1e-9

Clock = Callable[[], datetime]


def _utc_now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


class SweepV1StoreError(RuntimeError):
    """Raised when the durable Sweep_Liquidity_v1 ledger is corrupted or unreadable."""


@dataclass(frozen=True)
class CycleSymbolReport:
    """Outcome of one symbol in a live H4 cycle."""

    symbol: str
    status: str
    last_bar_close: str | None = None
    signal_id: str | None = None
    detail: str | None = None


def format_sweep_v1_message(signal: SweepV1Signal) -> str:
    """Format a ``SweepV1Signal`` using the owner compact Telegram icon template (SLV1-008).

    Lives in the runtime/delivery layer (ENG-13: strategy packages never import ``notify``).
    """
    symbol = _plain(signal.symbol, "symbol", 32)
    tick = signal.tick_size
    if not (math.isfinite(tick) and tick > 0):
        raise MessageFormatError(f"invalid tick_size {tick!r}")
    side = signal.side
    if side not in (Side.BUY, Side.SELL):
        raise MessageFormatError(f"unknown side {side!r}")

    entry_low = format_price(signal.entry_price, tick, RoundDirection.DOWN)
    entry_high = format_price(signal.entry_price, tick, RoundDirection.UP)
    sl = format_price(signal.sl_price, tick)
    tp = format_price(signal.tp_price, tick)
    lo, hi, slv, tpv = (float(x) for x in (entry_low, entry_high, sl, tp))
    ordered = (slv < lo <= hi < tpv) if side is Side.BUY else (tpv < lo <= hi < slv)
    if not ordered:
        raise MessageFormatError("displayed SL / Entry / TP are not in order for the side")
    if signal.leverage.side is not side:
        raise MessageFormatError("leverage side differs from signal side")

    side_line = "🟢 BUY ▲" if side is Side.BUY else "🔴 SELL ▼"
    entry_str = entry_low if entry_low == entry_high else f"{entry_low} - {entry_high}"
    lines = [
        f"#{symbol} | H4",
        side_line,
        f"📊 Entry: {entry_str}",
        f"❌ SL: {sl}",
        f"🎯TP: {tp}",
        f"⚖️R:R: {_format_rr_ratio(signal.rr_net)}",
        f"⚡Đòn bẩy: {format_leverage(signal.leverage.leverage_theoretical)}",
    ]
    text = "\n\n".join(lines)
    if len(text) > TELEGRAM_MAX_MESSAGE_CHARS:
        raise MessageFormatError("message exceeds Telegram length limit")
    return text


class SweepV1Store:
    """Atomic JSON snapshot + JSONL delivery audit log for ``Sweep_Liquidity_v1`` (SLV1-009)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.ledger_path = self.root / "ledger.json"
        self.deliveries_path = self.root / "deliveries.jsonl"

    def load(self) -> dict[str, Any]:
        if not self.ledger_path.is_file():
            return {"version": 1, "decided": {}, "active": {}}
        try:
            data = read_json_file(self.ledger_path)
        except Exception as exc:
            raise SweepV1StoreError(f"Unreadable sweep_v1 ledger: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("decided"), dict):
            raise SweepV1StoreError("Malformed sweep_v1 ledger schema")
        data.setdefault("active", {})
        return data

    def save(self, state: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.ledger_path, state)

    def append_delivery(self, record: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n"
        with self.deliveries_path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())


class SweepV1Notifier:
    """Delivers plain-text ``Sweep_Liquidity_v1`` messages via ``TelegramTransport`` (SLV1-008)."""

    def __init__(
        self,
        *,
        settings: TelegramSettings,
        credentials: TelegramCredentials,
        transport: TelegramTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.credentials = credentials
        self.transport: TelegramTransport = (
            transport
            if transport is not None
            else BotApiTransport(
                token=credentials.token,
                api_base_url=settings.api_base_url,
                timeout_seconds=settings.request_timeout_seconds,
                secrets=credentials.secrets,
            )
        )
        self._sleep = sleep_fn

    def send_signal(self, signal: SweepV1Signal) -> list[dict[str, Any]]:
        """Send formatted signal to every configured chat with TG-17 retry rules."""
        text = format_sweep_v1_message(signal)
        results: list[dict[str, Any]] = []
        max_attempts = max(1, int(self.settings.max_attempts))
        base_delay = float(self.settings.backoff_base_seconds)
        factor = float(self.settings.backoff_factor)
        for idx, chat_id in enumerate(self.credentials.chat_ids):
            last_res: SendResult | None = None
            for attempt in range(1, max_attempts + 1):
                res = self.transport.send_message(chat_id, text)
                last_res = res
                if res.outcome in (
                    SendOutcome.DELIVERED,
                    SendOutcome.PERMANENT,
                    SendOutcome.UNKNOWN,
                ):
                    break
                if attempt < max_attempts:
                    delay = (
                        float(res.retry_after_seconds)
                        if res.outcome is SendOutcome.RATE_LIMITED and res.retry_after_seconds
                        else base_delay * (factor ** (attempt - 1))
                    )
                    self._sleep(min(delay, 30.0))
            assert last_res is not None
            results.append(
                {
                    "destination_index": idx,
                    "outcome": last_res.outcome.value,
                    "message_id": last_res.message_id,
                    "http_status": last_res.http_status,
                    "error": last_res.error,
                }
            )
        return results


def _active_signal_closed(
    active_rec: dict[str, Any], closed_h4: pd.DataFrame
) -> tuple[bool, str | None]:
    """Return ``(True, reason)`` if any closed H4 bar after signal creation touched SL or TP."""
    try:
        since = pd.Timestamp(active_rec["confirm_close_time"]).tz_convert("UTC")
        sl = float(active_rec["sl_price"])
        tp = float(active_rec["tp_price"])
        side = Side(active_rec["side"])
    except (KeyError, ValueError, TypeError):
        return True, "malformed_active_record"

    sub = closed_h4[closed_h4.index >= since]
    if sub.empty:
        return False, None
    highs = sub["high"].to_numpy(dtype=float)
    lows = sub["low"].to_numpy(dtype=float)
    for j in range(len(sub)):
        if side is Side.BUY:
            if lows[j] <= sl + _EPS:
                return True, "SL"
            if highs[j] >= tp - _EPS:
                return True, "TP"
        else:
            if highs[j] >= sl - _EPS:
                return True, "SL"
            if lows[j] <= tp + _EPS:
                return True, "TP"
    return False, None


class SweepV1BotRunner:
    """Signal-only H4 cycle runner for ``Sweep_Liquidity_v1`` (DEC-STRAT-009)."""

    def __init__(
        self,
        *,
        source: BinanceFuturesMarketDataSource,
        settings: SweepV1Settings,
        risk_settings: RiskSettings,
        leverage_settings: LeverageSettings,
        store: SweepV1Store,
        notifier: SweepV1Notifier | None = None,
        clock: Clock = _utc_now,
        heartbeat_path: Path | None = None,
    ) -> None:
        self.source = source
        self.settings = settings
        self.risk_settings = risk_settings
        self.leverage_settings = leverage_settings
        self.store = store
        self.notifier = notifier
        self.clock = clock
        self.heartbeat_path = heartbeat_path
        self._specs: dict[str, SymbolSpecification] = {}
        self._cycle_count = 0

    def _get_spec(self, symbol: str, now: pd.Timestamp) -> SymbolSpecification:
        spec = self._specs.get(symbol)
        if spec is None:
            spec = self.source.symbol_specification(symbol, now)
            self._specs[symbol] = spec
        return spec

    def _live_entry_map(self, symbol: str) -> dict[Side, float] | None:
        tick = self.source.latest_tick(symbol)
        if tick is None:
            return None
        out: dict[Side, float] = {}
        if tick.ask is not None and math.isfinite(tick.ask) and tick.ask > 0:
            out[Side.BUY] = float(tick.ask)
        if tick.bid is not None and math.isfinite(tick.bid) and tick.bid > 0:
            out[Side.SELL] = float(tick.bid)
        return out or None

    def run_cycle(self, *, symbols: tuple[str, ...] | None = None) -> list[CycleSymbolReport]:
        """Run one full closed-H4 evaluation cycle across all configured symbols."""
        now = require_utc(self.clock(), "now")
        self._cycle_count += 1
        state = self.store.load()
        target_symbols = symbols if symbols is not None else self.settings.symbols
        reports: list[CycleSymbolReport] = []

        for sym in target_symbols:
            try:
                rep = self._run_symbol(sym, now, state)
            except (BinanceError, ConnectionError, TimeoutError, ValueError) as exc:
                rep = CycleSymbolReport(symbol=sym, status="ERROR", detail=str(exc))
            reports.append(rep)

        self.store.save(state)
        if self.heartbeat_path is not None:
            self._write_heartbeat(now, reports)
        return reports

    def _run_symbol(
        self, symbol: str, now: pd.Timestamp, state: dict[str, Any]
    ) -> CycleSymbolReport:
        spec = self._get_spec(symbol, now)
        raw = self.source.fetch_latest(symbol, Timeframe.H4, self.settings.history_limit_bars)
        # Strict closed-candle policy (ENG-22): drop any forming H4 bar
        closed = raw[(raw.index + _H4_DELTA) <= now]
        if len(closed) < self.settings.warmup_bars + 2:
            return CycleSymbolReport(
                symbol=symbol,
                status="ERROR",
                detail=f"insufficient_closed_h4_bars={len(closed)}",
            )

        last_open = closed.index[-1]
        last_close = last_open + _H4_DELTA

        # Check whether previously active live signal on this symbol has finished (SLV1-007)
        active_map: dict[str, Any] = state.setdefault("active", {})
        if symbol in active_map:
            finished, reason = _active_signal_closed(active_map[symbol], closed)
            if finished:
                del active_map[symbol]
            else:
                return CycleSymbolReport(
                    symbol=symbol,
                    status="ACTIVE_SKIPPED",
                    last_bar_close=last_close.isoformat(),
                    signal_id=str(active_map[symbol].get("signal_id")),
                    detail="open_signal_still_active",
                )

        # Evaluate closed H4 bars; first pass uses close[n-1] to detect if latest closed bar fired
        probe = analyze_sweep_v1(
            closed,
            spec,
            settings=self.settings,
            risk_settings=self.risk_settings,
            leverage_settings=self.leverage_settings,
        )
        fresh = [s for s in probe.signals if s.confirm_close_time == last_close]
        if not fresh:
            return CycleSymbolReport(
                symbol=symbol,
                status="OK",
                last_bar_close=last_close.isoformat(),
            )

        # Re-price using live best Ask/Bid quote for executable entry accuracy (DOW-18 / SLV1-005)
        live_prices = self._live_entry_map(symbol)
        final_run = (
            analyze_sweep_v1(
                closed,
                spec,
                settings=self.settings,
                risk_settings=self.risk_settings,
                leverage_settings=self.leverage_settings,
                live_entry_prices=live_prices,
            )
            if live_prices
            else probe
        )
        candidates = [s for s in final_run.signals if s.confirm_close_time == last_close]
        if not candidates:
            return CycleSymbolReport(
                symbol=symbol,
                status="OK",
                last_bar_close=last_close.isoformat(),
                detail="rejected_on_live_quote_bounds",
            )

        sig = candidates[-1]
        decided: dict[str, Any] = state.setdefault("decided", {})
        if sig.signal_id in decided:
            return CycleSymbolReport(
                symbol=symbol,
                status="SIGNAL_DUPLICATE",
                last_bar_close=last_close.isoformat(),
                signal_id=sig.signal_id,
            )

        age_seconds = (now - sig.confirm_close_time).total_seconds()
        if age_seconds > self.settings.max_signal_age_seconds or age_seconds < -5.0:
            decided[sig.signal_id] = {
                "status": "EXPIRED_STALE",
                "recorded_at": now.isoformat(),
                "age_seconds": round(age_seconds, 2),
                "signal": sig.to_dict(),
            }
            self.store.append_delivery(
                {
                    "signal_id": sig.signal_id,
                    "symbol": symbol,
                    "status": "EXPIRED_STALE",
                    "age_seconds": round(age_seconds, 2),
                    "recorded_at": now.isoformat(),
                }
            )
            return CycleSymbolReport(
                symbol=symbol,
                status="SIGNAL_STALE",
                last_bar_close=last_close.isoformat(),
                signal_id=sig.signal_id,
                detail=f"age_seconds={age_seconds:.1f}",
            )

        # Record decision atomically before delivering (D-019 R3: persist before adopt)
        message_text = format_sweep_v1_message(sig)
        if self.notifier is None:
            decided[sig.signal_id] = {
                "status": "DRY_RUN",
                "recorded_at": now.isoformat(),
                "signal": sig.to_dict(),
            }
            active_map[symbol] = sig.to_dict()
            self.store.save(state)
            self.store.append_delivery(
                {
                    "signal_id": sig.signal_id,
                    "symbol": symbol,
                    "status": "DRY_RUN",
                    "recorded_at": now.isoformat(),
                    "message": message_text,
                }
            )
            return CycleSymbolReport(
                symbol=symbol,
                status="SIGNAL_DRY_RUN",
                last_bar_close=last_close.isoformat(),
                signal_id=sig.signal_id,
                detail=(
                    f"{sig.side.value} entry={sig.entry_price} sl={sig.sl_price} tp={sig.tp_price}"
                ),
            )

        decided[sig.signal_id] = {
            "status": "SENDING",
            "recorded_at": now.isoformat(),
            "signal": sig.to_dict(),
        }
        active_map[symbol] = sig.to_dict()
        self.store.save(state)

        outcomes = self.notifier.send_signal(sig)
        delivered = any(o["outcome"] == SendOutcome.DELIVERED.value for o in outcomes)
        final_status = "DELIVERED" if delivered else "FAILED"
        decided[sig.signal_id]["status"] = final_status
        decided[sig.signal_id]["outcomes"] = outcomes
        self.store.save(state)
        self.store.append_delivery(
            {
                "signal_id": sig.signal_id,
                "symbol": symbol,
                "status": final_status,
                "recorded_at": now.isoformat(),
                "outcomes": outcomes,
            }
        )
        return CycleSymbolReport(
            symbol=symbol,
            status="SIGNAL_SENT" if delivered else "ERROR",
            last_bar_close=last_close.isoformat(),
            signal_id=sig.signal_id,
            detail=f"{sig.side.value} {final_status}",
        )

    def _write_heartbeat(self, now: pd.Timestamp, reports: list[CycleSymbolReport]) -> None:
        assert self.heartbeat_path is not None
        self.heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "bot_id": "Sweep_Liquidity_v1",
            "rule_version": self.settings.rule_version,
            "timeframe": self.settings.timeframe.value,
            "pid": os.getpid(),
            "cycle": self._cycle_count,
            "updated_at": now.isoformat(),
            "telegram_enabled": self.notifier is not None,
            "symbols": [
                {
                    "symbol": r.symbol,
                    "status": r.status,
                    "last_bar_close": r.last_bar_close,
                    "signal_id": r.signal_id,
                    "detail": r.detail,
                }
                for r in reports
            ],
        }
        atomic_write_json(self.heartbeat_path, payload)
