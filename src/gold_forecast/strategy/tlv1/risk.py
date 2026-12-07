"""Risk plans of Trendline V1 touches (DEC-STRAT-008, TLV1-003...008).

``TlV1RiskEngine`` reuses the TL2 risk wiring (``TlRiskEngine``: input checks, approach as
reference member, ATR14 frozen at arming, RISK-008 validity - ATR / spread / precision /
duplicate / band and spread <= 0.15 ATR - and the M30 Dow alignment TL2-016) and replaces only
the price step (owner decision 4 of DEC-STRAT-008):

- TLV1-003: the H1 Dow known at the state bar close must be in the trade direction;
- TLV1-004: ATR14 of the state bar >= the median ATR14 of the 30 days ending there (fewer
  than 10 days of ATR14 -> ``volatility_unavailable``);
- TLV1-005: SL = worst-case entry (RISK-003) -/+ 2.5 x ATR14 at arming, rounded away from the
  entry (RISK-016); no stop pivot, no buffer; RISK-008 4 ATR kept;
- TLV1-006: TP = the exact net-4R price of the cost model (RISK-007 / RISK-014: fees and
  slippage of ``configs/strategy.yaml`` ``risk``), rounded away from the entry so the net
  R:R stays >= 4.0; fees absent -> ``cost_model_incomplete`` (kept);
- TLV1-008: RISK-005 / 006 / 009 / 011 / 012 (obstacles, TP_2R, extension) and RISK-017
  (SL / TP reached before entry) do not apply.

A rejected touch is still decided (REJECTED) and consumes its approach (SIGNAL-002), as the
frozen research model skips the trade but not the touch.
"""

from __future__ import annotations

import math

from gold_forecast.market_data.models import CandleSeries, SymbolSpecification
from gold_forecast.strategy.entry.touch import TouchEvent
from gold_forecast.strategy.risk.models import (
    ATR_STOP_ALGORITHM,
    RejectReason,
    RiskPlan,
    TargetRule,
)
from gold_forecast.strategy.risk.pricing import (
    CostModel,
    PricePurpose,
    gross_rr,
    meets_ratio,
    round_for,
    strictly_below,
    worst_entry,
)
from gold_forecast.strategy.risk.settings import RiskSettings
from gold_forecast.strategy.tl.models import Approach, DowTrend
from gold_forecast.strategy.tl.risk import TlRiskEngine, _TlAssessment
from gold_forecast.strategy.tlv1.engine import TlV1RunResult
from gold_forecast.strategy.trendline.filters import Side

_WANT = {Side.BUY: DowTrend.UP, Side.SELL: DowTrend.DOWN}


class _V1Identity:
    """``config_hash`` the plan id / ``entry_config_hash`` carry (Trendline V1 parameters)."""

    def __init__(self, run: TlV1RunResult) -> None:
        self.config_hash = run.config_hash


class TlV1RiskEngine(TlRiskEngine):
    """Risk plans of Trendline V1 touches; same plan for the same inputs (ENG-31)."""

    def __init__(
        self,
        *,
        run: TlV1RunResult,
        series: CandleSeries,
        spec: SymbolSpecification,
        settings: RiskSettings,
    ) -> None:
        super().__init__(run=run.structure, series=series, spec=spec, settings=settings)
        self._v1 = run
        self._entry = _V1Identity(run)  # type: ignore[assignment]
        self.input_problems = self.input_problems + tuple(run.problems)

    def assess(self, touch: TouchEvent, *, alerted: frozenset[str] = frozenset()) -> RiskPlan:
        a = _V1Assessment(self, touch)
        a.run(alerted)
        return a.finish()


class _V1Assessment(_TlAssessment):
    """``_TlAssessment`` with the Trendline V1 filters, stop and target."""

    e: TlV1RiskEngine  # type: ignore[assignment]

    def _algorithm(self) -> tuple[str, str]:
        return self.e._v1.settings.rule_version, ATR_STOP_ALGORITHM

    def _prices(self, ap: Approach, idx: int) -> None:  # type: ignore[override]
        e, t, s, tick, f = self.e, self.t, self.s, self.tick, self.f
        v1 = e._v1
        cfg = v1.settings
        side = t.side
        h1 = v1.direction_at(t.state_as_of)
        if h1 is not _WANT[side]:  # TLV1-003
            self.reject(RejectReason.DOW_NOT_ALIGNED, f"h1_dow={h1.value}")
        atr_now, median = v1.volatility_at(idx)  # TLV1-004
        if not (math.isfinite(atr_now) and math.isfinite(median) and median > 0):
            self.reject(RejectReason.VOLATILITY_UNAVAILABLE)
        elif not atr_now >= cfg.min_ratio * median:
            self.reject(
                RejectReason.VOLATILITY_BELOW_MEDIAN, f"atr14_over_median={atr_now / median:.3f}"
            )
        atr = ap.atr14
        entry = worst_entry(side, t.entry_low, t.entry_high)  # RISK-003
        k = cfg.stop_atr_mult
        raw = entry - k * atr if side is Side.BUY else entry + k * atr  # TLV1-005
        sl = round_for(side, PricePurpose.STOP, raw, tick)  # RISK-016
        distance = abs(entry - sl)
        f.update(
            stop=None,
            sl_buffer=None,
            sl_price_raw=raw,
            sl_price=sl,
            sl_distance=distance,
            sl_distance_atr=distance / atr,
        )
        beyond = (
            strictly_below(sl, t.entry_low, tick)
            if side is Side.BUY
            else strictly_below(t.entry_high, sl, tick)
        )
        if not beyond:
            self.reject(RejectReason.SL_WRONG_SIDE)
            return
        if strictly_below(s.max_sl_atr * atr, distance, tick):
            self.reject(RejectReason.SL_TOO_FAR)
        fees = s.fees
        costs = CostModel(
            side,
            s.slippage_ticks_per_side * tick,
            None if fees is None else fees.entry_rate,
            None if fees is None else fees.exit_rate,
        )
        basis = costs if costs.complete else costs.without_fees()
        excl = costs.without_fees()
        f["risk_gross"] = entry - sl if side is Side.BUY else sl - entry
        if basis.risk(entry, sl) <= 0:
            self.reject(RejectReason.NON_POSITIVE_RISK)
            return
        rr = cfg.target_net_rr  # TLV1-006
        tp = round_for(side, PricePurpose.TARGET_MIN_R, basis.target_for_r(entry, sl, rr), tick)
        f.update(tp_4r_price=tp, tp_price=tp, tp_rule=TargetRule.TP_NET_FIXED)
        if not (math.isfinite(tp) and tp >= tick):
            # SELL with a 2.5 ATR stop when ATR is large against the price: net 4R lies at or
            # below zero (seen in the ZECUSDT backtest) - never a signal (fail closed)
            self.reject(RejectReason.TP_NOT_POSITIVE, f"tp={tp!r}")
            return
        on_side = (
            strictly_below(t.entry_high, tp, tick)
            if side is Side.BUY
            else strictly_below(tp, t.entry_low, tick)
        )
        if not on_side:
            self.reject(RejectReason.TP_WRONG_SIDE)
            return
        f["reward_gross"] = tp - entry if side is Side.BUY else entry - tp
        f["rr_gross"] = gross_rr(side, entry, sl, tp)
        risk_x, reward_x = excl.risk(entry, sl), excl.reward(entry, tp)
        f.update(
            risk_net_excl_fees=risk_x,
            reward_net_excl_fees=reward_x,
            rr_net_excl_fees=reward_x / risk_x,
        )
        if costs.complete:
            risk_n, reward_n = costs.risk(entry, sl), costs.reward(entry, tp)
            f.update(risk_net=risk_n, reward_net=reward_n, rr_net=reward_n / risk_n)
            if not meets_ratio(reward_n, risk_n, rr, tick):
                self.reject(RejectReason.RR_BELOW_MIN)
        else:
            self.reject(RejectReason.COST_MODEL_INCOMPLETE, "fees_not_configured")
