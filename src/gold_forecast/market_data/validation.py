"""Candle validation for the strategy-facing interface (fail closed, never repair).

``validate_candles`` returns a ``CandleValidationResult`` with explicit issue codes and
a status; it never modifies prices (ENG-24, SWING-020). Blocking issues make the data
``INVALID``; the service refuses to hand such data to the strategy engines.

Issue codes (blocking unless noted):
    missing_columns, invalid_index, naive_timestamp, non_utc_timezone, missing_values,
    duplicate_timestamp, non_increasing_timestamp, non_positive_price,
    high_below_open_close, low_above_open_close, high_below_low, negative_volume,
    off_grid (broker server-time grid, ENG-25), future_timestamp, unclosed_candle,
    insufficient_bars (status INSUFFICIENT), stale_data (status STALE, SWING-023),
    unclassified_gap / long_unclassified_gap / zero_tick_volume (warnings).

Gaps (ENG-23, SWING-011, SWING-023): a gap is the interval between the close of a bar
and the open of the next one. It is an expected closure only if **every hour** of that
interval is a known closure (weekend or daily break of ``GapRules``); otherwise it is
``unclassified``. Classifying the whole interval, not just the missing open times, keeps
H4 correct: a missing H4 bar that contains one tradeable hour is not a closure.
Unclassified gaps in history are accepted and reported (SWING-023); they are never filled.
"""

from __future__ import annotations

import logging
from datetime import datetime

import numpy as np
import pandas as pd

from gold_forecast.data.mt5_client import BrokerClock
from gold_forecast.data.quality import (
    GAP_COLUMNS,
    NON_NEGATIVE_COLUMNS,
    PRICE_COLUMNS,
    REQUIRED_COLUMNS,
    GapRules,
    misaligned_to_bar_grid,
)
from gold_forecast.market_data.models import (
    CandleValidationResult,
    DataStatus,
    MarketQuote,
    QualityIssue,
    QuoteStatus,
    RawTick,
    Timeframe,
    require_utc,
)
from gold_forecast.market_data.timeframes import latest_close_boundary

logger = logging.getLogger(__name__)

ONE_HOUR = pd.Timedelta(hours=1)
_MAX_EXAMPLES = 5


def _examples(index: pd.Index, mask: np.ndarray) -> tuple[str, ...]:
    picked = pd.DatetimeIndex(index[mask][:_MAX_EXAMPLES])
    return tuple(ts.strftime("%Y-%m-%dT%H:%M:%SZ") for ts in picked)


# ---------------------------------------------------------------------------
# Duplicates
# ---------------------------------------------------------------------------


def drop_identical_duplicates(frame: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Remove rows that repeat an earlier row exactly (same time and values), ENG-24.

    Conflicting duplicates (same time, different values) are kept so that validation
    reports them (``duplicate_timestamp``); a version is never picked silently.
    """
    if frame.empty:
        return frame, 0
    keyed = frame.reset_index()
    identical = keyed.duplicated(keep="first").to_numpy()
    n = int(identical.sum())
    if n:
        logger.warning("Dropping %d exact duplicate candle(s) (same time and values)", n)
    return frame[~identical], n


# ---------------------------------------------------------------------------
# Gaps
# ---------------------------------------------------------------------------


def classify_interval(start: pd.Timestamp, end: pd.Timestamp, rules: GapRules) -> str:
    """Category of the market time ``[start, end)``: weekend, daily_break or unclassified.

    Hour slots are checked one by one against the broker schedule (``GapRules``); the
    interval is a closure only if every slot is one.
    """
    slots = pd.date_range(start, end, freq=ONE_HOUR, inclusive="left")
    if not len(slots):
        return "unclassified"
    categories = rules.categorize(slots)
    if bool(np.any(categories == "unclassified")):
        return "unclassified"
    return "weekend" if bool(np.any(categories == "weekend")) else "daily_break"


def open_market_hours(start: pd.Timestamp, end: pd.Timestamp, rules: GapRules) -> int:
    """Number of hour slots in ``[start, end)`` when the market is expected to be open."""
    if end <= start:
        return 0
    slots = pd.date_range(start, end, freq=ONE_HOUR, inclusive="left")
    return int(np.sum(rules.categorize(slots) == "unclassified"))


def detect_candle_gaps(frame: pd.DataFrame, timeframe: Timeframe, rules: GapRules) -> pd.DataFrame:
    """One row per gap between consecutive bars (columns ``quality.GAP_COLUMNS``).

    ``gap_start`` / ``gap_end`` are the open times of the bars around the gap;
    ``missing_bars`` is ``floor(distance / bar) - 1`` (approximate across a DST change of
    the broker clock, which only happens on weekends). ``frame`` must be sorted, unique.
    """
    bar = timeframe.duration
    idx = pd.DatetimeIndex(frame.index)
    if len(idx) < 2:
        return pd.DataFrame(columns=GAP_COLUMNS)
    deltas = idx[1:] - idx[:-1]
    rows = []
    for pos in np.flatnonzero(deltas > bar):
        start, end = idx[pos], idx[pos + 1]
        rows.append(
            {
                "gap_start": start,
                "gap_end": end,
                "gap_hours": (end - start) / ONE_HOUR,
                "missing_bars": int((end - start) // bar) - 1,
                "category": classify_interval(start + bar, end, rules),
            }
        )
    return pd.DataFrame(rows, columns=GAP_COLUMNS)


def unexpected_open_hours(
    last_open: pd.Timestamp,
    timeframe: Timeframe,
    as_of: datetime,
    clock: BrokerClock,
    rules: GapRules,
) -> int:
    """Open-market hours covered by bars that should be closed at ``as_of`` but are missing.

    The interval runs from the close of the last stored bar to the open of the bar that
    is forming at ``as_of`` on the broker grid (the forming bar itself is not expected).
    """
    start = last_open + timeframe.duration
    end = latest_close_boundary(as_of, timeframe, clock)
    return open_market_hours(start, end, rules)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_candles(
    frame: pd.DataFrame,
    *,
    symbol: str,
    timeframe: Timeframe | str,
    clock: BrokerClock,
    rules: GapRules,
    max_unexpected_gap_hours: float,
    as_of: datetime | None = None,
    min_bars: int = 1,
    check_freshness: bool = False,
) -> CandleValidationResult:
    """Validate canonical candles without modifying them. Implements ENG-22…ENG-25, SWING-020.

    ``as_of`` enables the closed-candle checks (``unclosed_candle``, ``future_timestamp``)
    and, with ``check_freshness=True``, the live staleness check of SWING-023: if the
    market was expected to be open for more than ``max_unexpected_gap_hours`` after the
    last stored bar without a new closed bar, the status is ``STALE`` (fail closed).
    """
    tf = Timeframe.parse(timeframe)
    as_of_ts = require_utc(as_of, "as_of") if as_of is not None else None
    if check_freshness and as_of_ts is None:
        raise ValueError("check_freshness=True needs as_of")
    issues: list[QualityIssue] = []

    def result(
        status: DataStatus, gap_counts: dict[str, int] | None = None
    ) -> CandleValidationResult:
        idx = frame.index if isinstance(frame.index, pd.DatetimeIndex) else None
        has_rows = idx is not None and len(idx) > 0
        out = CandleValidationResult(
            symbol=symbol,
            timeframe=tf,
            status=status,
            n_rows=len(frame),
            issues=tuple(issues),
            gap_counts=gap_counts or {},
            first_open_time=idx.min() if has_rows and idx.tz is not None else None,
            last_open_time=idx.max() if has_rows and idx.tz is not None else None,
            as_of=as_of_ts,
        )
        log = logger.info if out.is_usable else logger.warning
        log("Candle validation | %s", out.summary())
        return out

    def block(code: str, message: str, mask: np.ndarray | None = None) -> None:
        count = int(mask.sum()) if mask is not None else 1
        examples = _examples(frame.index, mask) if mask is not None else ()
        issues.append(QualityIssue(code, message, True, count, examples))

    # -- structure ------------------------------------------------------------
    missing = [c for c in REQUIRED_COLUMNS if c not in frame.columns]
    if missing:
        block("missing_columns", f"Missing required columns: {missing}")
        return result(DataStatus.INVALID)
    if not isinstance(frame.index, pd.DatetimeIndex):
        block("invalid_index", "Index is not a DatetimeIndex of candle open times")
        return result(DataStatus.INVALID)
    if frame.index.tz is None:
        block("naive_timestamp", "Timestamps are timezone-naive; refusing to guess (ENG-20)")
        return result(DataStatus.INVALID)
    if frame.empty:
        issues.append(QualityIssue("empty", "No candles", True))
        return result(DataStatus.EMPTY)
    if str(frame.index.tz) != "UTC":
        block("non_utc_timezone", f"Timestamps are in {frame.index.tz}, not UTC (ENG-20)")

    idx = frame.index.tz_convert("UTC")
    values = frame[list(REQUIRED_COLUMNS)].apply(pd.to_numeric, errors="coerce").astype("float64")

    # -- timestamps -----------------------------------------------------------
    dup = np.asarray(idx.duplicated(keep=False))
    if dup.any():
        block(
            "duplicate_timestamp",
            "Same open time appears more than once (exact repeats must be removed with "
            "drop_identical_duplicates first; conflicting versions block, ENG-24)",
            dup,
        )
    increasing = np.concatenate([[True], np.asarray(idx[1:] > idx[:-1])])
    if not increasing.all():
        block("non_increasing_timestamp", "Open times are not strictly increasing", ~increasing)
    off_grid = misaligned_to_bar_grid(idx, tf.duration, clock)
    if off_grid.any():
        block(
            "off_grid",
            f"Open times not on the broker server-time {tf.value} grid (wrong broker clock?)",
            off_grid,
        )
    if as_of_ts is not None:
        future = np.asarray(idx > as_of_ts)
        if future.any():
            block("future_timestamp", f"Bars open after {as_of_ts} (clock mismatch)", future)
        unclosed = np.asarray((idx + tf.duration) > as_of_ts) & ~future
        if unclosed.any():
            block(
                "unclosed_candle",
                f"Bars not closed at {as_of_ts}; only closed bars may be analysed (ENG-22)",
                unclosed,
            )

    # -- prices / volumes -----------------------------------------------------
    not_finite = ~np.isfinite(values.to_numpy())
    if not_finite.any():
        block("missing_values", "NaN / Inf / non-numeric values", not_finite.any(axis=1))
    o, h, lo, c = (values[col].to_numpy() for col in PRICE_COLUMNS)
    with np.errstate(invalid="ignore"):
        non_positive = (values[list(PRICE_COLUMNS)].to_numpy() <= 0).any(axis=1)
        high_bad = h < np.maximum(o, c)
        low_bad = lo > np.minimum(o, c)
        high_low = h < lo
        negative = (values[list(NON_NEGATIVE_COLUMNS)].to_numpy() < 0).any(axis=1)
    if non_positive.any():
        block("non_positive_price", "Price <= 0", non_positive)
    if high_bad.any():
        block("high_below_open_close", "High below Open or Close", high_bad)
    if low_bad.any():
        block("low_above_open_close", "Low above Open or Close", low_bad)
    if high_low.any():
        block("high_below_low", "High below Low", high_low)
    if negative.any():
        block("negative_volume", "Negative tick_volume / spread / real_volume", negative)

    if any(i.blocking for i in issues):
        return result(DataStatus.INVALID)

    # -- gaps (reported, never filled) ----------------------------------------
    gaps = detect_candle_gaps(frame.set_axis(idx), tf, rules)
    gap_counts = {k: int(v) for k, v in gaps["category"].value_counts().items()}
    unclassified = gaps[gaps["category"] == "unclassified"]
    if len(unclassified):
        mask = np.asarray(idx.isin(pd.DatetimeIndex(unclassified["gap_end"])))
        issues.append(
            QualityIssue(
                "unclassified_gap",
                "Gap not explained by the broker schedule (holiday, outage or missing "
                "history); accepted in history and reported, not filled (SWING-023)",
                False,
                len(unclassified),
                _examples(idx, mask),
            )
        )
        long_gaps = unclassified[unclassified["gap_hours"] > max_unexpected_gap_hours]
        if len(long_gaps):
            issues.append(
                QualityIssue(
                    "long_unclassified_gap",
                    f"Unclassified gap longer than {max_unexpected_gap_hours} h",
                    False,
                    len(long_gaps),
                )
            )
    zero_tick = values["tick_volume"].to_numpy() == 0
    if zero_tick.any():
        issues.append(
            QualityIssue(
                "zero_tick_volume", "Bars with tick_volume == 0", False, int(zero_tick.sum())
            )
        )

    # -- freshness (live) and length ------------------------------------------
    status = DataStatus.WARNING if issues else DataStatus.OK
    if check_freshness and as_of_ts is not None:
        hours = unexpected_open_hours(idx[-1], tf, as_of_ts, clock, rules)
        if hours > max_unexpected_gap_hours:
            issues.append(
                QualityIssue(
                    "stale_data",
                    f"No new closed {tf.value} bar for {hours} open-market hour(s) after "
                    f"{idx[-1]} (limit {max_unexpected_gap_hours} h): fail closed (SWING-023)",
                    True,
                )
            )
            return result(DataStatus.STALE, gap_counts)
    if len(frame) < min_bars:
        issues.append(
            QualityIssue(
                "insufficient_bars",
                f"{len(frame)} bar(s) available, {min_bars} required",
                True,
            )
        )
        return result(DataStatus.INSUFFICIENT, gap_counts)
    return result(status, gap_counts)


# ---------------------------------------------------------------------------
# Quotes
# ---------------------------------------------------------------------------


def evaluate_quote(
    symbol: str,
    tick: RawTick | None,
    *,
    received_at: datetime,
    max_age_seconds: float | None,
    point: float | None = None,
) -> MarketQuote:
    """Turn a raw tick into a ``MarketQuote`` with an explicit status (RISK-007, RISK-008).

    Never invents prices: a missing tick is ``MISSING``; non-finite / non-positive prices
    or ``ask < bid`` are ``INVALID_PRICES`` (a zero spread is not substituted for a missing
    one). Freshness needs ``max_age_seconds`` (UNRESOLVED, Q-074): when it is None the
    quote is ``FRESHNESS_UNKNOWN`` and not valid (ENG-15, fail closed).
    """
    received = require_utc(received_at, "received_at")
    if tick is None:
        return MarketQuote(symbol, QuoteStatus.MISSING, received, point=point, reasons=("no tick",))

    def finite_positive(value: float | None) -> bool:
        return value is not None and bool(np.isfinite(value)) and value > 0

    bid, ask = tick.bid, tick.ask
    base = {
        "bid": bid,
        "ask": ask,
        "quote_time": tick.time_utc,
        "point": point,
        "source": tick.source,
    }
    reasons: list[str] = []
    if not finite_positive(bid):
        reasons.append(f"invalid bid {bid!r}")
    if not finite_positive(ask):
        reasons.append(f"invalid ask {ask!r}")
    if not reasons and ask < bid:
        reasons.append(f"ask {ask} < bid {bid}")
    if reasons:
        return MarketQuote(
            symbol, QuoteStatus.INVALID_PRICES, received, reasons=tuple(reasons), **base
        )
    if tick.time_utc is None:
        return MarketQuote(
            symbol, QuoteStatus.INVALID_PRICES, received, reasons=("tick without time",), **base
        )
    if max_age_seconds is None:
        return MarketQuote(
            symbol,
            QuoteStatus.FRESHNESS_UNKNOWN,
            received,
            reasons=("quote.max_age_seconds not configured (Q-074)",),
            **base,
        )
    age = (received - tick.time_utc).total_seconds()
    if age > max_age_seconds:
        return MarketQuote(
            symbol, QuoteStatus.STALE, received, reasons=(f"quote is {age:.1f} s old",), **base
        )
    if age < -max_age_seconds:
        return MarketQuote(
            symbol,
            QuoteStatus.CLOCK_SKEW,
            received,
            reasons=(f"quote time is {-age:.1f} s ahead of the local clock",),
            **base,
        )
    return MarketQuote(symbol, QuoteStatus.VALID, received, **base)
