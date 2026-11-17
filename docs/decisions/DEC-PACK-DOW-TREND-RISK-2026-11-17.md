# Gold Trading Signal Bot — Decisions for Rounds 2, 3 and 4

**Decision pack:** `DEC-PACK-DOW-TREND-RISK-2026-11-17`  
**Decision authority:** User explicitly delegated decisions for Rounds 2, 3 and 4 on 2026-11-17.  
**Status:** APPROVED BY DELEGATION for V1.1 (subject to code/backtest validation; no profitability claim).  
**Scope:** Deterministic research/signal rules; Python analysis and Telegram alerts only. MT5 is **read-only**. No order placement, execution, modification, or cancellation.

## 0. Do not alter Swing V1.0

Two **independent** ZigZag ATR(14) engines: Minor `k=1.5`, Structural `k=3.0`; MT5-compatible ATR reference; candidate extrema from High/Low, confirmation using Close at reversal threshold; ATR frozen at candidate pivot and refreshed when candidate extremum changes; confirmed pivots immutable; high/low alternate per level; Equal classification tolerance `max(2*tick_size, 0.02*ATR)` and retain actual prices; ambiguous outside bars deferred, at most one pivot confirmation per bar per level; maintain pivot and confirmation timestamps; only confirmed Structural swings may alter Dow. Historical anchor handling fixed below.

## 1. Round 2 — Dow

| Question | Decision |
|---|---|
| Q-017 | Structural HH/HL/LH/LL compare with previous confirmed same-type Structural pivot; equal pivots are EH/EL, not HH/HL/LH/LL. Use the agreed equal-tolerance rule. |
| Q-020 | Protected HL is a **confirmed Structural HL directly preceding and leading to the latest confirmed Structural HH**. Promote/update only after HH confirmation; never simply use the newest random low. |
| Q-021 | Protected LH is a **confirmed Structural LH directly preceding and leading to the latest confirmed Structural LL**. Update only after LL confirmation. |
| Q-025 | Strict Close > Protected LH causes DOWN → TRANSITION (upward structural break). Confirm UP only after the requisite confirmed HH and HL structure has formed subsequently. A crossing wick alone is not sufficient. |
| Q-022 | Strict Close < Protected HL causes UP → TRANSITION. Confirm DOWN only after a subsequent confirmed LL and LH structure. Do not equate a mere HL break with a confirmed downtrend. |
| Q-023 | Initial state UNDETERMINED until an unambiguous confirmed HH+HL (UP) or LL+LH (DOWN) pair is present and a corresponding protected pivot can be established. Until then, no trade signal. |
| Q-024 | Equality at the protected level is NOT a break. Compare closes strictly using normalized price precision; no extra ATR break buffer. |
| Q-027 | Structure uses OHLC close (the broker's candle basis). Executable BUY quotes use Ask, SELL quotes use Bid; SL/TP simulation uses the corresponding exit side of quote. |
| Q-028 | The Dow 1/3–2/3 retracement is a **reference**, never a mandatory minimum for continuation or for the validity of an existing trend. |
| Q-029 | On initial provisioning, choose and persist `analysis_start_utc` from available historical data, along with broker/symbol/timeframe/source metadata and warm-up policy. Never silently reseed from a sliding window at reboot. Backtest and live replay should use the same anchor/data snapshot; if absent, output UNDETERMINED and no signals. |

**Dow finite state machine:** `UNDETERMINED`, `UP`, `DOWN`, `TRANSITION`. Process events in increasing availability/confirmation timestamp, never pivot timestamp alone. A break of active protection enters TRANSITION. For transitions, require new post-break confirmed structural sequence (UP: HH and HL; DOWN: LL and LH) and an identifiable protected pivot before promoting the trend; otherwise remain TRANSITION. Transitional recovery without the needed confirmed pair does not automatically restore the prior trend. No countertrend alerts in UNDETERMINED/TRANSITION. For the transition from DOWN to UP, PLH break must be an independently logged trigger. Symmetric for UP to DOWN. Important: this conservative multi-swing transition condition is a new delegated V1.1 choice, not a retrospective claim about classic Dow.

**Dow vs trendline:** only Dow determines direction; break/contact of a trendline cannot change Dow state. Downside `Close < Protected HL` violates UP; upside `Close > Protected LH` violates DOWN.

## 2. Round 3 — Trendline and Entry

| Question | Decision |
|---|---|
| Q-030 | Preserve previously approved V1 construction: bull L1→H1→L2 with L2 > L1 and a **closed candle breaking above H1** before an active bullish line can be used; line through L1–L2. Bear symmetric H1→L1→H2, H2 < H1 and closed candle below L1; line through H1–H2. Anchors must be confirmed Structural swings. |
| Q-031 | Touch is wick/current quote entering a tolerance band, while last **closed** H1 candle must remain on the correct side. Break of trendline uses closed candle beyond line by price-comparison epsilon; a wick-only breach is not a break. TL break invalidates that active line as a setup filter; it does not reverse Dow. |
| Q-032 | Trendline slope/interpolation uses **real observed bar indices**, with no fabricated weekend bars, rather than wall-clock elapsed time. |
| Q-033 | Maintain one active trendline per symbol/timeframe/direction; version and archive prior lines. A changed confirmed anchor pair may replace the line. On Dow leaving the matching direction, deactivate the line until a new eligible line emerges. |
| Q-040 | For the most recent fully confirmed Structural impulse (UP: Low→High, DOWN: High→Low), construct the Dow correction corridor of **1/3 to 2/3** retracement and 3 narrow candidate zones centered on fractions **1/3, 1/2, 2/3** of impulse. A correction shallower than 1/3 is still compatible with Dow, but only triggers another valid entry type if applicable. |
| Q-041 | MVP third entry source: retest of a **confirmed Structural HL** (UP) or **confirmed Structural LH** (DOWN). Do not invent a generic S/R-zone detector yet. |
| Q-042 | At setup creation, freeze zone half-width `h=max(0.10*ATR14, 2*current_spread, 2*tick_size)`. For correction subzones clip to the 1/3–2/3 corridor; trendline zone follows line projected to *current bar* until the alert is triggered, then snapshot and freeze the reported entry range. Convert levels to executable BUY Ask / SELL Bid entry quotes using contemporaneous spread; no fixed-dollar band. |
| Q-043 | On overlapping valid zones for same symbol, H1 timeframe, direction and structural leg, use intersection for a confluence zone (never their union, which could spuriously widen risk). Maintain deterministic ordering of source IDs, one signal for same interaction. Non-overlapping zones remain separate candidates. |
| Q-045 | Cancel candidate if H1/H4 Dow alignment fails, protected structure breaks, active mandatory trendline filter becomes invalid, structural leg is replaced, theoretical SL/TP is reached before entry (as inferable without future knowledge), or after **12 closed H1 bars** from setup creation. No Telegram cancellation/status message in V1.1. |
| Q-046 | **H4 = primary direction filter, H1 = execution-analysis timeframe.** BUY only H4 UP and H1 UP; SELL only H4 DOWN and H1 DOWN. No alerts in any UNDETERMINED/TRANSITION or countertrend conditions. |
| Q-047 | Alert at **first live quote touch** of eligible entry zone; do not alert when candidate is far away, and no mandatory entry-confirmation candle. The setup and directional filter must be computed using information available at the latest completed H1/H4 bar. For historical bar-only backtests model the touch conservatively and document intrabar ambiguity. |

**V1 filter preserved:** BUY requires Dow UP and most recent completed H1 Close above the **active bullish trendline**; SELL requires Dow DOWN and completed H1 Close below the active bearish trendline. This does **not** require price to touch trendline—correction and HL/LH retest can be farther away from the line. Without an active valid trendline, no signal in V1.1. **No repaint:** a new line becomes available only once anchors and break prerequisite are confirmed; project from the historical pivot bar indices but never retroactively issue past signals.

**Entry zones:** `TRENDLINE_INTERACTION`, `CORRECTION_ZONE`, `HL_LH_RETEST`; always `entry_low <= entry_high`. For BUY, the advertised band is an executable Ask band; for SELL, a Bid band. Higher-timeframe Dow uses only completed H4 bars. Historical ticks if available are preferable for touch tests; bar OHLC cannot establish exact intrabar order. Snapshot structural anchor IDs, ATR/spread, line version, candidate origin, creation and expiry times.

## 3. Round 4 — SL / TP / Risk

| Question | Decision |
|---|---|
| Q-050 | BUY SL: under the nearest **confirmed Structural HL below `entry_low`**, with buffer. If missing, use valid Protected HL below zone; if none, reject. SELL analogous above zone with Structural LH/Protected LH. `buffer=max(0.25*ATR14, current_spread, 2*tick_size)`. The protected pivot and stop pivot need not be identical. |
| Q-051 | SELL rules strictly symmetric, with side-of-quote differences. |
| Q-060 | Use **worst-case executable entry**: BUY `entry_high`, SELL `entry_low`; add configured simulated slippage and broker fees to risk/reward estimate, never estimate R from zone midpoint. |
| Q-066 | Net R:R **must be at least 2.0**. If unavailable, reject setup; 2R is not merely decorative. |
| Q-061 | If a meaningful confirmed historical resistance (BUY) / support (SELL) lies before a net 2R target, reject rather than truncate target below 2R or ignore obstacle. |
| Q-062 | Default TP at net 2R; optionally extend up to 4R only when a known first opposing historical level allows at least 2.5R of net reward with a safety offset of `0.10*ATR`. Otherwise use 2R. Never target beyond a nearer obstacle. |
| Q-063 | Use live Bid/Ask and actual current spread; default modeled slippage **1 tick per side** (configurable). Do not silently assume zero spread, fee, or slippage; where fee data is absent, mark cost model incomplete rather than claim validated net R:R. |
| Q-064 | Reject signals when structural reference, ATR, precision, spread or quote is invalid/stale, stop lies inside/incorrect side of entry band, stop exceeds **4 ATR** distance from worst-case entry, spread exceeds **0.15 ATR**, there is a confirmed obstacle before 2R, candidate expired, or signal duplicates an already alerted setup. |
| Q-065 | Historical resistance/support derived from **confirmed Structural swing highs/lows** in last **300 completed H1 bars** as of setup creation; require level on the opposing side of entry and not beyond evidence available then. No future pivots. |

R:R calculation must identify explicit model for entry and exit quotation side, slippage and fees. Backtest touches on bid-based OHLC must adjust BUY entry to Ask and SELL stops/targets to the correct quote basis. TP, SL and price limits must be rounded conservatively to valid `trade_tick_size`; `point` is not always `tick_size`. No execution code.

## 4. Cross-cutting signal-only and notification decisions

- MT5 Python API is a **market-data source only**. Never create MT5 EA/trading scripts and never call `order_send`, `order_check`, any account/order modification API, or broker trade execution endpoint.
- Python owns all decision engines. Telegram sends one short alert: `{SYMBOL} — BUY/SELL`, `Xu hướng: UPTREND/DOWNTREND`, `Entry: low - high`, `SL: price`, `TP: price`. Do not include reason/status/timeframe.
- H1 alone emits a candidate alert; H4 is a direction filter. This avoids H1/H4 duplicate Telegram alerts.
- One alert per stable setup identity; internal state/storage may include status, source, and timeframe even though message does not.
- These are hypotheses and engineering defaults, not evidence that the system is profitable. Mandatory out-of-sample testing and review before relying on alerts.

## 5. Implementation boundaries and traceability

Write each decision with stable `DOW-*`, `TREND-*`, `ENTRY-*`, `RISK-*` IDs into `docs/STRATEGY_RULES.md`, add a dated entry in `docs/DECISIONS.md`, close the relevant `docs/OPEN_QUESTIONS.md` records (or retain technical verification tasks), update `docs/RULE_TRACEABILITY.md`, `docs/TECHNICAL_SPEC.md`, `docs/DATA_CONTRACTS.md`, `docs/ARCHITECTURE.md`, and `docs/AGENT_HANDOFF.md`. Do not silently overwrite earlier genuine LOCKED requirements. Flag conflicts for review; latest explicit user instruction prevails over older proposals.

**Data-source verification remains required:** H4 bars should be loaded directly from broker H4; MetaTrader5 `copy_rates_from_pos(..., 0, ...)` includes the *current incomplete bar* and must not be fed to close-based engines. MT5 Python binding does not directly expose the native MQL5 `iATR` function; implement and verify MT5-compatible ATR on closed OHLC rather than pretending to call `mt5.iATR()`. MT5 market timestamps are UTC. Handle absent terminal with mock-based tests, report genuine MT5 integration as UNVERIFIED when not executed.
