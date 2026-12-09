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

from gold_forecast.market_data.binance import (
    BinanceError,
    BinanceFuturesMarketDataSource,
    klines_to_frame,
)
from gold_forecast.market_data.binance_stream import BinanceStreamHub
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
from gold_forecast.runtime.registry import RegistryError, RegistryStore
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


class SweepV1CandleCache:
    """Atomic per-symbol H4 closed-candle disk cache (Parquet) for fast restart warm-up.

    Avoids refetching 300 H4 bars for all symbols on restart; only missing recent bars are
    backfilled from REST (1 weight per symbol for 1-99 bars).
    """

    _COLS = ("open", "high", "low", "close", "volume")

    def __init__(self, root: Path, *, max_bars: int = 300) -> None:
        self.root = Path(root)
        self.max_bars = max_bars

    def path_for(self, symbol: str) -> Path:
        safe = "".join(ch for ch in symbol.upper() if ch.isalnum())
        return self.root / f"{safe}_H4.parquet"

    def load(self, symbol: str) -> pd.DataFrame | None:
        path = self.path_for(symbol)
        if not path.is_file():
            return None
        try:
            frame = pd.read_parquet(path)
        except Exception:  # noqa: BLE001 - corrupted cache falls back to REST warm-up
            return None
        if frame.empty or not isinstance(frame.index, pd.DatetimeIndex):
            return None
        if frame.index.tz is None:
            frame.index = frame.index.tz_localize("UTC")
        else:
            frame.index = frame.index.tz_convert("UTC")
        cols = [c for c in self._COLS if c in frame.columns]
        if len(cols) < len(self._COLS):
            return None
        out = frame[list(self._COLS)].astype("float64")
        out = out[~out.index.duplicated(keep="last")].sort_index()
        return out.tail(self.max_bars)

    def save(self, symbol: str, frame: pd.DataFrame) -> None:
        if frame.empty:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.path_for(symbol)
        tmp = path.with_suffix(".parquet.tmp")
        trimmed = frame[list(self._COLS)].tail(self.max_bars)
        trimmed.to_parquet(tmp, index=True)
        os.replace(tmp, path)


def _normalize_h4_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize canonical Binance (``real_volume``) or research (``volume``) OHLCV columns."""
    out = pd.DataFrame(
        {
            "open": df["open"].astype("float64"),
            "high": df["high"].astype("float64"),
            "low": df["low"].astype("float64"),
            "close": df["close"].astype("float64"),
            "volume": (
                df["volume"].astype("float64")
                if "volume" in df.columns
                else df["real_volume"].astype("float64")
                if "real_volume" in df.columns
                else 0.0
            ),
        },
        index=df.index,
    )
    return out


def _merge_closed_h4(
    existing: pd.DataFrame | None,
    incoming: pd.DataFrame | None,
    *,
    now: pd.Timestamp,
    max_bars: int,
) -> pd.DataFrame:
    """Merge closed H4 bars, strictly dropping any forming bar (ENG-22)."""
    parts: list[pd.DataFrame] = []
    for df in (existing, incoming):
        if df is not None and not df.empty:
            closed = df[(df.index + _H4_DELTA) <= now]
            if not closed.empty:
                parts.append(_normalize_h4_frame(closed))
    if not parts:
        return pd.DataFrame(
            columns=["open", "high", "low", "close", "volume"],
            index=pd.DatetimeIndex([], tz="UTC"),
        )
    merged = parts[0] if len(parts) == 1 else pd.concat(parts)
    merged = merged[~merged.index.duplicated(keep="last")].sort_index()
    return merged.tail(max_bars)


class SweepV1BotRunner:
    """Signal-only H4 cycle runner for ``Sweep_Liquidity_v1`` (DEC-STRAT-009).

    Supports:
    - WebSocket ``kline_4h`` streaming (``hub``) + per-symbol H4 Parquet cache (``cache_dir``)
      with paced REST warm-up / gap backfill (scales to ~500 all-market symbols at ~0 REST
      weight/min in steady state).
    - Hot-reload of ``data/runtime/symbols.json`` (``registry_store``) so symbols added, paused
      or removed in the dashboard take effect immediately without restarting the bot.
    - Pure REST mode when ``hub=None`` (used by ``--rest-poll`` and unit tests).
    """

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
        hub: BinanceStreamHub | None = None,
        registry_store: RegistryStore | None = None,
        cache_dir: Path | None = None,
        fill_grace_seconds: float = 20.0,
        fill_retry_seconds: float = 30.0,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.source = source
        self.settings = settings
        self.risk_settings = risk_settings
        self.leverage_settings = leverage_settings
        self.store = store
        self.notifier = notifier
        self.clock = clock
        self.heartbeat_path = heartbeat_path
        self.hub = hub
        self.registry_store = registry_store
        self.cache = (
            SweepV1CandleCache(cache_dir, max_bars=settings.history_limit_bars)
            if cache_dir is not None
            else None
        )
        self._fill_grace_seconds = float(fill_grace_seconds)
        self._fill_retry_seconds = float(fill_retry_seconds)
        self._monotonic = monotonic
        self._specs: dict[str, SymbolSpecification] = {}
        self._bars: dict[str, pd.DataFrame] = {}
        self._last_fill: dict[str, float] = {}
        self._evaluated: dict[str, tuple[pd.Timestamp, CycleSymbolReport]] = {}
        self._registry_revision: int | None = None
        self._registry_error: str | None = None
        self._active_symbols: tuple[str, ...] = settings.symbols
        self._paused_symbols: tuple[str, ...] = ()
        self._cycle_count = 0
        self._started_at = require_utc(self.clock(), "started_at")
        self.rest_fetches = 0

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

    def _sync_registry(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Read ``symbols.json`` and sync WebSocket subscriptions on revision change."""
        assert self.registry_store is not None
        try:
            reg = self.registry_store.read()
        except (RegistryError, OSError) as exc:
            self._registry_error = str(exc)
            return self._active_symbols, self._paused_symbols
        self._registry_error = None
        active = reg.active_symbols
        paused = tuple(e.symbol for e in reg.entries if e.paused)
        changed = self._registry_revision != reg.revision or active != self._active_symbols
        if changed:
            self._registry_revision = reg.revision
            self._active_symbols = active
            self._paused_symbols = paused
            active_set = set(active)
            for sym in list(self._evaluated):
                if sym not in active_set:
                    self._evaluated.pop(sym, None)
            for sym in list(self._bars):
                if sym not in active_set:
                    self._bars.pop(sym, None)
            if self.hub is not None:
                self.hub.update_symbols(active)
        return self._active_symbols, self._paused_symbols

    def registry_changed_on_disk(self) -> bool:
        """Fast check used in the sleep loop to wake up right when the dashboard edits symbols."""
        if self.registry_store is None:
            return False
        try:
            reg = self.registry_store.read()
        except (RegistryError, OSError):
            return False
        return reg.revision != self._registry_revision

    def _fetch_closed_bars(self, symbol: str, now: pd.Timestamp) -> pd.DataFrame:
        """Obtain closed H4 bars from WS + disk cache (with paced REST warm-up / backfill)."""
        if self.hub is None:
            raw = self.source.fetch_latest(symbol, Timeframe.H4, self.settings.history_limit_bars)
            self.rest_fetches += 1
            return _merge_closed_h4(None, raw, now=now, max_bars=self.settings.history_limit_bars)

        bars = self._bars.get(symbol)
        dirty = False
        if bars is None and self.cache is not None:
            loaded = self.cache.load(symbol)
            if loaded is not None:
                bars = _merge_closed_h4(
                    None, loaded, now=now, max_bars=self.settings.history_limit_bars
                )

        # Drain closed H4 bars pushed by WebSocket
        ws_rows = self.hub.drain_closed(symbol)
        if ws_rows:
            ws_frame = klines_to_frame(ws_rows, Timeframe.H4)
            bars = _merge_closed_h4(
                bars, ws_frame, now=now, max_bars=self.settings.history_limit_bars
            )
            dirty = True

        expected_last_open = now.floor("4h") - _H4_DELTA
        min_needed = self.settings.warmup_bars + 2
        now_mono = self._monotonic()
        need_full = bars is None or len(bars) < min_needed

        if need_full:
            full_retry_s = max(self._fill_retry_seconds, 600.0)
            if (
                symbol not in self._last_fill
                or (now_mono - self._last_fill[symbol]) >= full_retry_s
            ):
                raw = self.source.fetch_latest(
                    symbol, Timeframe.H4, self.settings.history_limit_bars
                )
                self.rest_fetches += 1
                bars = _merge_closed_h4(
                    bars, raw, now=now, max_bars=self.settings.history_limit_bars
                )
                self._last_fill[symbol] = now_mono
                dirty = True
        elif not bars.empty and bars.index[-1] < expected_last_open:
            gap_bars = int((expected_last_open - bars.index[-1]) // _H4_DELTA)
            since_close_s = (now - (expected_last_open + _H4_DELTA)).total_seconds()
            ws_live = self.hub.kline_live_since() is not None
            in_grace = (
                gap_bars == 1 and ws_live and 0.0 <= since_close_s <= self._fill_grace_seconds
            )
            can_retry = now_mono - self._last_fill.get(symbol, -1e9) >= self._fill_retry_seconds
            if not in_grace and can_retry:
                fetch_n = (
                    self.settings.history_limit_bars
                    if gap_bars > 90
                    else min(self.settings.history_limit_bars, gap_bars + 2)
                )
                raw = self.source.fetch_latest(symbol, Timeframe.H4, fetch_n)
                self.rest_fetches += 1
                bars = _merge_closed_h4(
                    bars, raw, now=now, max_bars=self.settings.history_limit_bars
                )
                self._last_fill[symbol] = now_mono
                dirty = True

        if bars is None:
            bars = _merge_closed_h4(None, None, now=now, max_bars=self.settings.history_limit_bars)
        self._bars[symbol] = bars
        if dirty and self.cache is not None and not bars.empty:
            self.cache.save(symbol, bars)
        return bars

    def run_cycle(self, *, symbols: tuple[str, ...] | None = None) -> list[CycleSymbolReport]:
        """Run one full closed-H4 evaluation cycle across all active symbols."""
        now = require_utc(self.clock(), "now")
        self._cycle_count += 1
        state = self.store.load()
        if symbols is not None:
            target_symbols = symbols
            paused_symbols: tuple[str, ...] = ()
        elif self.registry_store is not None:
            target_symbols, paused_symbols = self._sync_registry()
        else:
            target_symbols = self.settings.symbols
            paused_symbols = ()

        reports: list[CycleSymbolReport] = []
        for sym in target_symbols:
            try:
                rep = self._run_symbol(sym, now, state)
            except (BinanceError, ConnectionError, TimeoutError, ValueError) as exc:
                self._evaluated.pop(sym, None)
                rep = CycleSymbolReport(symbol=sym, status="ERROR", detail=str(exc))
            reports.append(rep)

        for sym in paused_symbols:
            reports.append(CycleSymbolReport(symbol=sym, status="PAUSED", detail="paused"))

        self.store.save(state)
        if self.heartbeat_path is not None:
            self._write_heartbeat(now, reports)
        return reports

    def _run_symbol(
        self, symbol: str, now: pd.Timestamp, state: dict[str, Any]
    ) -> CycleSymbolReport:
        closed = self._fetch_closed_bars(symbol, now)
        if len(closed) < self.settings.warmup_bars + 2:
            self._evaluated.pop(symbol, None)
            return CycleSymbolReport(
                symbol=symbol,
                status="ERROR",
                detail=f"insufficient_closed_h4_bars={len(closed)}",
            )

        last_open = closed.index[-1]
        last_close = last_open + _H4_DELTA

        # WS mode: skip redundant re-analysis when no new H4 bar closed (500-symbol fast path)
        if self.hub is not None:
            cached = self._evaluated.get(symbol)
            if cached is not None and cached[0] == last_open:
                prev = cached[1]
                if prev.status in {"OK", "ACTIVE_SKIPPED", "SIGNAL_DUPLICATE", "SIGNAL_STALE"}:
                    return prev

        spec = self._get_spec(symbol, now)

        # Check whether previously active live signal on this symbol has finished (SLV1-007)
        active_map: dict[str, Any] = state.setdefault("active", {})
        if symbol in active_map:
            finished, _reason = _active_signal_closed(active_map[symbol], closed)
            if finished:
                del active_map[symbol]
            else:
                rep = CycleSymbolReport(
                    symbol=symbol,
                    status="ACTIVE_SKIPPED",
                    last_bar_close=last_close.isoformat(),
                    signal_id=str(active_map[symbol].get("signal_id")),
                    detail="open_signal_still_active",
                )
                self._evaluated[symbol] = (last_open, rep)
                return rep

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
            rep = CycleSymbolReport(
                symbol=symbol,
                status="OK",
                last_bar_close=last_close.isoformat(),
            )
            self._evaluated[symbol] = (last_open, rep)
            return rep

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
            rep = CycleSymbolReport(
                symbol=symbol,
                status="OK",
                last_bar_close=last_close.isoformat(),
                detail="rejected_on_live_quote_bounds",
            )
            self._evaluated[symbol] = (last_open, rep)
            return rep

        sig = candidates[-1]
        decided: dict[str, Any] = state.setdefault("decided", {})
        if sig.signal_id in decided:
            rep = CycleSymbolReport(
                symbol=symbol,
                status="SIGNAL_DUPLICATE",
                last_bar_close=last_close.isoformat(),
                signal_id=sig.signal_id,
            )
            self._evaluated[symbol] = (last_open, rep)
            return rep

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
            rep = CycleSymbolReport(
                symbol=symbol,
                status="SIGNAL_STALE",
                last_bar_close=last_close.isoformat(),
                signal_id=sig.signal_id,
                detail=f"age_seconds={age_seconds:.1f}",
            )
            self._evaluated[symbol] = (last_open, rep)
            return rep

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
            rep = CycleSymbolReport(
                symbol=symbol,
                status="SIGNAL_DRY_RUN",
                last_bar_close=last_close.isoformat(),
                signal_id=sig.signal_id,
                detail=(
                    f"{sig.side.value} entry={sig.entry_price} sl={sig.sl_price} tp={sig.tp_price}"
                ),
            )
            self._evaluated[symbol] = (last_open, rep)
            return rep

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
        rep = CycleSymbolReport(
            symbol=symbol,
            status="SIGNAL_SENT" if delivered else "ERROR",
            last_bar_close=last_close.isoformat(),
            signal_id=sig.signal_id,
            detail=f"{sig.side.value} {final_status}",
        )
        self._evaluated[symbol] = (last_open, rep)
        return rep

    def mark_stopped(self) -> None:
        """Mark the heartbeat as cleanly stopped on process shutdown."""
        if self.heartbeat_path is None:
            return
        now = require_utc(self.clock(), "now")
        self.heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "bot_id": "Sweep_Liquidity_v1",
            "rule_version": self.settings.rule_version,
            "params_hash": self.settings.params_hash,
            "timeframe": self.settings.timeframe.value,
            "pid": os.getpid(),
            "started_at": self._started_at.isoformat(),
            "cycle": self._cycle_count,
            "updated_at": now.isoformat(),
            "stopped": True,
            "telegram_enabled": self.notifier is not None,
            "feed_mode": "websocket" if self.hub is not None else "rest",
            "hot_reload_active": self.registry_store is not None,
            "registry_revision": self._registry_revision,
            "registry_error": self._registry_error,
            "ws_stats": self.hub.stats() if self.hub is not None else None,
            "symbols": [],
        }
        atomic_write_json(self.heartbeat_path, payload)

    def _write_heartbeat(self, now: pd.Timestamp, reports: list[CycleSymbolReport]) -> None:
        assert self.heartbeat_path is not None
        self.heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "bot_id": "Sweep_Liquidity_v1",
            "rule_version": self.settings.rule_version,
            "params_hash": self.settings.params_hash,
            "timeframe": self.settings.timeframe.value,
            "pid": os.getpid(),
            "started_at": self._started_at.isoformat(),
            "cycle": self._cycle_count,
            "updated_at": now.isoformat(),
            "stopped": False,
            "telegram_enabled": self.notifier is not None,
            "feed_mode": "websocket" if self.hub is not None else "rest",
            "hot_reload_active": self.registry_store is not None,
            "registry_revision": self._registry_revision,
            "registry_error": self._registry_error,
            "ws_stats": self.hub.stats() if self.hub is not None else None,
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
