"""Research only: M15 entry comparison - trendline touch vs Dow pullback 0.382 (same trade rules).

Owner request 2026-12-06: compare the Trendline Strategy V2 entry (TL2-019, touch of the A-C
line) with an entry without trendline that uses only the Dow structure, entering at the
0.382 retracement of the current leg. **Only the entry differs**; everything else is the
production code unchanged: Dow structure (TL2-004...008, DEC-STRAT-005), touch band
``h = max(0.10 ATR14, 2 spread, 2 tick)`` frozen at the setup, Risk Engine (``TlRiskEngine``:
worst-case entry, SL below the wick of the latest confirmed HL / LH + buffer, 4 ATR limit,
zone take profit capped at net 4R, net R:R >= 3, fees - DEC-STRAT-004, TL2-025...028), Signal
Engine (one signal per setup) and the BT-001...BT-008 exit simulation (``run_touches``).

Dow pullback setup (agent interpretation, research only, not a rule):
* Dow UP, Z = the Protected HL (TL2-006), E = the latest high of the alternating sequence
  after Z (the HH of the current leg, TL2-004).
* Level = E_body - 0.382 x (E_body - Z_body) (body prices, like TL2-022). DOWN symmetric.
* The setup is armed at the close of a bar whose body lies wholly beyond the band
  ``[level - h, level + h]`` on the trading side (the TL2 arming rule); a bar touches when
  its Ask low (BUY) / Bid high (SELL) reaches the executable band, state read at the close of
  the previous bar (the conservative bar model of ``replay_tl_bar_touches``).
* One signal per (Z, E): a new extreme, a new confirmed pivot or a Dow change replaces /
  cancels the setup; a consumed setup is never re-armed.

Candles: data.binance.vision archives only (no Binance API request). Nothing is stored in the
signal ledger, nothing is sent to Telegram, no order exists (ARCH-007).

Usage:
    python scripts/17_m15_entry_compare.py [--end 2026-12-05] [--days 365] [--symbol BTCUSDT]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pandas as pd

from gold_forecast.backtest import load_backtest_settings
from gold_forecast.backtest.engine import run_touches
from gold_forecast.backtest.trendline import run_tl_backtest
from gold_forecast.config import get_path, load_config, load_market_data_config
from gold_forecast.market_data import MarketDataSettings
from gold_forecast.market_data.models import CandleSeries, SymbolSpecification, Timeframe
from gold_forecast.signals import load_signal_settings
from gold_forecast.strategy.entry.models import EntrySource
from gold_forecast.strategy.entry.touch import ObservationKind, TouchEvent
from gold_forecast.strategy.entry.zones import executable_band
from gold_forecast.strategy.risk import load_leverage_settings, load_risk_settings
from gold_forecast.strategy.swing.models import PivotKind
from gold_forecast.strategy.tl import load_tl_settings
from gold_forecast.strategy.tl.engine import TlReplay, _machine, _result, at_or_below
from gold_forecast.strategy.tl.machine import TlMachine, above, touch_half_width
from gold_forecast.strategy.tl.models import Approach, DowTrend, short_hash
from gold_forecast.strategy.tl.risk import TlRiskEngine
from gold_forecast.strategy.tl.settings import TlStrategySettings
from gold_forecast.strategy.trendline.filters import Side
from gold_forecast.utils.logger import get_logger

TIMEFRAME = Timeframe.M15
RATIO = 0.382
WARMUP_DAYS = 7  # ATR14 warm-up before the analysis start (same data for both methods)


def _load_backtest_script():  # noqa: ANN202
    """``load_series`` / ``statistics`` of scripts/15_backtest.py (one data path for both)."""
    path = Path(__file__).with_name("15_backtest.py")
    spec = importlib.util.spec_from_file_location("backtest15", path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def _setup(m: TlMachine) -> tuple[tuple[str, str], Side, float] | None:
    """Current Dow pullback setup of the machine: ``((Z id, E id), side, level)`` or None.

    Z = the Protected HL (UP) / LH (DOWN), E = the latest high (UP) / low (DOWN) of the
    alternating sequence after Z (the HH / LL of the current leg, TL2-004...006)."""
    p = m.protected
    if m.trend is DowTrend.NEUTRAL or p is None:
        return None
    side = Side.BUY if m.trend is DowTrend.UP else Side.SELL
    kind = PivotKind.HIGH if side is Side.BUY else PivotKind.LOW
    z = p.swing
    e = next((x.swing for x in reversed(m.sequence) if x.kind is kind), None)
    if e is None or e.bar_index <= z.bar_index:
        return None
    ze, eb = z.body_price, e.body_price
    if (side is Side.BUY and eb <= ze) or (side is Side.SELL and eb >= ze):
        return None
    return (z.swing_id, e.swing_id), side, eb - RATIO * (eb - ze)


def _touch(
    m: TlMachine,
    k: int,
    ap: Approach,
    level: float,
    as_of: pd.Timestamp,
    basis: str,
    series: CandleSeries,
) -> TouchEvent | None:
    """Bar ``k`` reaches the executable band around ``level`` (same model as ``_bar_touch``)."""
    spread, h, tick = float(m.spreads[k]), ap.half_width, m.tick
    low, high = level - h, level + h
    ex_low, ex_high = executable_band(low, high, ap.side, spread, basis)
    if ap.side is Side.BUY:
        price = float(m.lows[k]) + (spread if basis == "BID" else 0.0)
        if not at_or_below(price, ex_high, tick):
            return None
    else:
        price = float(m.highs[k])
        if not at_or_below(ex_low, price, tick):
            return None
    close_k = m.close_times[k]
    return TouchEvent(
        touch_event_id=f"tch_{short_hash(ap.approach_id, close_k, price, 'BAR')}",
        symbol=series.symbol,
        timeframe=series.timeframe,
        side=ap.side,
        zone_id=ap.approach_id,
        candidate_ids=(ap.approach_id,),
        sources=(EntrySource.CORRECTION_ZONE,),
        source_refs=((ap.line_id, tuple(ap.line_id.split("|")[1:])),),
        leg_id=ap.line_id,
        analysis_low=low,
        analysis_high=high,
        entry_low=ex_low,
        entry_high=ex_high,
        spread_used=spread,
        half_widths=(h,),
        line_value=level,
        bar_index=k,
        observed_at=close_k,
        observation_kind=ObservationKind.CLOSED_BAR,
        intrabar_order_unknown=True,
        state_as_of=as_of,
        window_start=m.open_times[k],
        window_end=close_k,
        price_basis=basis,
    )


def replay_dow_pullback(
    series: CandleSeries,
    spec: SymbolSpecification,
    *,
    settings: TlStrategySettings,
    analysis_start_utc: pd.Timestamp,
) -> TlReplay:
    """Closed-bar replay of the Dow pullback entry on the unchanged structure machine. The
    returned run carries the Dow setups as approaches so ``TlRiskEngine`` reads them as is."""
    machine, problems = _machine(series, spec, settings, analysis_start_utc, None)
    if machine is None:
        raise RuntimeError(f"replay blocked: {problems}")
    basis, tick = spec.price_source.value, machine.tick
    events: list[TouchEvent] = []
    final: dict[str, Approach] = {}
    final_keys: set[tuple[str, str]] = set()
    live_at: list[Approach | None] = []
    key = level = None
    live: Approach | None = None
    armed = False
    for k in range(machine.n):
        if k >= 1 and live is not None:
            prev = machine.states[k - 1]
            want = DowTrend.UP if live.side is Side.BUY else DowTrend.DOWN
            if prev.trend is want:
                ev = _touch(machine, k, live, level, prev.as_of, basis, series)
                if ev is not None:
                    events.append(ev)
                    final[live.approach_id] = replace(live, consumed_at=ev.observed_at)
                    live = None
        machine.step()
        setup = _setup(machine)
        new_key = setup[0] if setup else None
        if new_key != key:  # a (Z, E) pair already armed once is never armed again
            key, live, armed = new_key, None, new_key in final_keys
            level = setup[2] if setup else None
        if setup is not None and not armed:
            side = setup[1]
            atr, spread = float(machine.atr[k]), float(machine.spreads[k])
            if atr > 0 and spread >= 0:
                h = touch_half_width(atr, spread, tick, settings)
                if side is Side.BUY:
                    outside = above(machine.body_low[k], level + h, tick)
                else:
                    outside = above(level - h, machine.body_high[k], tick)
                if outside:
                    leg = f"dow|{key[0]}|{key[1]}"
                    live = Approach(
                        approach_id=f"{leg}_a1",
                        line_id=leg,
                        number=1,
                        side=side,
                        armed_index=k,
                        armed_at=machine.close_times[k],
                        atr14=atr,
                        half_width=h,
                        spread_at_arm=spread,
                        tick_size=tick,
                    )
                    final[live.approach_id] = live
                    final_keys.add(key)
                    armed = True
        live_at.append(live)
    run = _result(series, spec, settings, analysis_start_utc, "UNVERIFIED", machine, problems)
    states = tuple(
        replace(s, approaches=() if ap is None else (ap,))
        for s, ap in zip(run.states, live_at, strict=True)
    )
    run = replace(run, states=states, approaches_by_id=final, trendlines=())
    return TlReplay(run, tuple(events))


def _tp_rules(risk: TlRiskEngine, replay: TlReplay, result) -> dict:  # noqa: ANN001
    """Take-profit rule of every traded plan (plans are deterministic, ENG-31)."""
    by_zone = {e.zone_id: e for e in replay.events}
    return dict(Counter(risk.assess(by_zone[t.zone_id]).tp_rule.value for t in result.trades))


def _exits(result) -> dict:  # noqa: ANN001
    return dict(Counter(t.exit_reason.value if t.exit_reason else "OPEN" for t in result.trades))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--end", default="2026-12-05", help="End, UTC date (exclusive)")
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--symbol", default="BTCUSDT")
    args = parser.parse_args()
    bt15 = _load_backtest_script()
    base = load_config()
    get_logger("gold_forecast", "WARNING")
    end = bt15.utc_day(args.end)
    start = end - pd.Timedelta(days=args.days)
    symbol = args.symbol.upper()
    settings = MarketDataSettings.from_config(base, load_market_data_config(), symbol=symbol)
    t0 = time.perf_counter()
    spec, series = bt15.load_series(
        base, settings, symbol, start - pd.Timedelta(days=WARMUP_DAYS), end
    )
    strategy = load_tl_settings().for_timeframe(TIMEFRAME)
    risk_s, sig_s = load_risk_settings(), load_signal_settings().for_timeframe(TIMEFRAME)
    lev_s, bt_s = load_leverage_settings(), load_backtest_settings()
    out: dict = {
        "symbol": symbol,
        "timeframe": TIMEFRAME.value,
        "period_utc": [str(start), str(end)],
        "source": "data.binance.vision (no API request)",
        "fees": None if risk_s.fees is None else risk_s.fees.identity(),
        "seconds_data": round(time.perf_counter() - t0, 1),
    }
    # 1. trendline entry (production backtest)
    result, replay = run_tl_backtest(
        series,
        spec=spec,
        analysis_start_utc=start,
        strategy_settings=strategy,
        risk_settings=risk_s,
        signal_settings=sig_s,
        leverage_settings=lev_s,
        settings=bt_s,
    )
    risk = TlRiskEngine(run=replay.run, series=series, spec=spec, settings=risk_s)
    stats = bt15.statistics(result, replay, start, end)
    stats.update(tp_rules=_tp_rules(risk, replay, result), exits=_exits(result))
    out["trendline"] = stats
    # 2. Dow pullback 0.382 entry, same risk / signal / exit code
    replay2 = replay_dow_pullback(series, spec, settings=strategy, analysis_start_utc=start)
    risk2 = TlRiskEngine(run=replay2.run, series=series, spec=spec, settings=risk_s)
    if risk2.is_blocked:
        raise RuntimeError(f"risk blocked: {risk2.input_problems}")
    result2 = run_touches(
        risk=risk2,
        entry_run=replay2.run,
        series=series,
        spec=spec,
        touches=replay2.events,
        risk_settings=risk_s,
        signal_settings=sig_s,
        leverage_settings=lev_s,
        settings=bt_s,
    )
    stats2 = bt15.statistics(result2, replay2, start, end)
    stats2.update(
        setups_armed=len(replay2.run.approaches_by_id),
        tp_rules=_tp_rules(risk2, replay2, result2),
        exits=_exits(result2),
    )
    out["dow_pullback_0382"] = stats2
    out["seconds_total"] = round(time.perf_counter() - t0, 1)
    report = get_path(base, "reports_dir") / "backtest"
    report.mkdir(parents=True, exist_ok=True)
    path = report / f"{symbol.lower()}_m15_entry_compare_{start:%Y%m%d}_{end:%Y%m%d}.json"
    trades = {
        "trendline": [t.to_dict() for t in result.trades],
        "dow_pullback_0382": [t.to_dict() for t in result2.trades],
    }
    path.write_text(json.dumps({**out, "trades": trades}, indent=2, default=str), "utf-8")
    out["report"] = str(path)
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
