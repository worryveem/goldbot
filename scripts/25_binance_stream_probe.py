"""Binance USDⓈ-M WebSocket probe: top symbols by volume and stream load (no REST request).

Two read-only uses of the public market streams, neither costs REST request weight:

- ``--top N --write FILE``: the ``!miniTicker@arr`` messages (``/market`` route) of
  ``--collect`` seconds give the 24 h quote volume of every symbol (each message carries only
  the symbols that changed, so they are merged); the N largest USDT perpetuals (no ``_`` delivery
  suffix) are written one per line, the file ``12_paper_run.py --symbols-file`` reads;
- ``--measure SECONDS --symbols-file FILE``: runs the bot's ``BinanceStreamHub``
  (``bookTicker`` + ``kline_30m``) for those symbols and reports messages per second, CPU
  time, reconnects, unusable messages and how many symbols have a quote. Nothing is
  analysed, stored or sent.

Usage::

    python scripts/25_binance_stream_probe.py --top 200 --write data/runtime/m30/top200.txt
    python scripts/25_binance_stream_probe.py --measure 180 --symbols-file FILE
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from gold_forecast.config import load_market_data_config
from gold_forecast.market_data.binance_stream import (
    MARKET_STREAM_URL,
    BinanceStreamHub,
    default_ws_connect,
)
from gold_forecast.market_data.models import Timeframe


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--top", type=int, default=None, help="Rank N USDT perpetuals")
    parser.add_argument("--write", default=None, help="File for --top (one symbol per line)")
    parser.add_argument("--collect", type=float, default=8.0, help="Seconds of miniTicker")
    parser.add_argument("--measure", type=float, default=None, help="Seconds of stream load")
    parser.add_argument("--symbols-file", default=None, help="Symbols for --measure")
    return parser.parse_args()


def market_url() -> str:
    stream = (load_market_data_config().get("binance") or {}).get("stream") or {}
    return stream.get("market_url", MARKET_STREAM_URL)


async def _mini_tickers(url: str, collect: float) -> list[dict]:
    """Latest miniTicker of every symbol seen during ``collect`` seconds."""
    seen: dict[str, dict] = {}
    async with default_ws_connect(url) as ws:
        await ws.send(json.dumps({"method": "SUBSCRIBE", "params": ["!miniTicker@arr"], "id": 1}))
        deadline = time.monotonic() + collect
        while time.monotonic() < deadline:
            message = json.loads(await asyncio.wait_for(ws.recv(), timeout=30.0))
            data = message.get("data") if isinstance(message, dict) else None
            for item in data if isinstance(data, list) else ():
                if isinstance(item, dict) and isinstance(item.get("s"), str):
                    seen[item["s"]] = item
    if not seen:
        raise TimeoutError("no !miniTicker@arr message")
    return list(seen.values())


def top_symbols(n: int, collect: float) -> list[tuple[str, float]]:
    """N largest USDT perpetuals by 24 h quote volume."""
    tickers = asyncio.run(_mini_tickers(market_url(), collect))
    print(f"{len(tickers)} symbols seen in {collect:.0f} s")
    ranked = []
    for t in tickers:
        symbol = str(t.get("s", ""))
        if symbol.endswith("USDT") and "_" not in symbol and symbol.isalnum():
            try:
                ranked.append((symbol, float(t.get("q", 0.0))))
            except (TypeError, ValueError):
                continue
    ranked.sort(key=lambda item: item[1], reverse=True)
    return ranked[:n]


def measure(symbols: list[str], seconds: float) -> dict:
    """Run the hub for ``seconds`` and report the load."""
    stream = (load_market_data_config().get("binance") or {}).get("stream") or {}
    kwargs = {k: stream[k] for k in ("public_url", "market_url") if k in stream}
    hub = BinanceStreamHub(symbols, Timeframe.M30, **kwargs)
    cpu0, wall0 = time.process_time(), time.monotonic()
    hub.start()
    live = hub.wait_live(60.0)
    t_live = time.monotonic() - wall0
    s0 = hub.stats()
    cpu1, wall1 = time.process_time(), time.monotonic()
    time.sleep(seconds)
    s1 = hub.stats()
    cpu2, wall2 = time.process_time(), time.monotonic()
    forming = sum(1 for s in symbols if hub.forming(s) is not None)
    hub.stop()
    span = wall2 - wall1
    return {
        "symbols": len(symbols),
        "live": live,
        "seconds_to_live": round(t_live, 1),
        "measured_seconds": round(span, 1),
        "public_msgs_per_s": round((s1["public"]["messages"] - s0["public"]["messages"]) / span, 1),
        "market_msgs_per_s": round((s1["market"]["messages"] - s0["market"]["messages"]) / span, 1),
        "cpu_percent_of_one_core": round(100 * (cpu2 - cpu1) / span, 1),
        "cpu_seconds_total": round(cpu2 - cpu0, 1),
        "symbols_with_quote": s1["quotes"],
        "symbols_with_forming_bar": forming,
        "stats": s1,
    }


def main() -> int:
    args = parse_args()
    if args.top:
        ranked = top_symbols(args.top, args.collect)
        for symbol, volume in ranked[:10]:
            print(f"{symbol:<16} {volume / 1e6:>12,.1f} M USDT")
        print(f"... {len(ranked)} symbols (smallest {ranked[-1][1] / 1e6:,.1f} M USDT)")
        if args.write:
            path = Path(args.write)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(s for s, _ in ranked) + "\n", encoding="utf-8")
            print(f"written: {path}")
    if args.measure:
        if not args.symbols_file:
            print("--measure needs --symbols-file", file=sys.stderr)
            return 1
        lines = Path(args.symbols_file).read_text(encoding="utf-8").splitlines()
        symbols = [s.strip().upper() for s in lines if s.strip() and not s.startswith("#")]
        print(json.dumps(measure(symbols, args.measure), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
