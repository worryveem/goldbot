"""Live forecast log: idempotent logging, exact actual matching, error metrics, corruption."""

from __future__ import annotations

import pandas as pd
import pytest

from fakes import make_candles
from gold_forecast.dashboard import history_service as hist
from gold_forecast.dashboard import prediction_service as ps

ONE_HOUR = pd.Timedelta(hours=1)
LAST_OPEN = pd.Timestamp("2026-11-11 10:00", tz="UTC")  # Wednesday
ORIGIN = LAST_OPEN + ONE_HOUR


def forecast(
    horizon: int = 1,
    *,
    predicted: float = 2001.0,
    current: float = 2000.0,
    status: str = ps.STATUS_OK,
    version: str = "abc123",
    model: str = "gru",
    generated: pd.Timestamp | None = None,
    origin: pd.Timestamp = ORIGIN,
    broker: str = "Test-Server",
) -> ps.ForecastResult:
    """A ForecastResult built by hand (SYNTHETIC values, test-only)."""
    return ps.ForecastResult(
        symbol="XAUUSD",
        timeframe="H1",
        broker_server=broker,
        model_family=model,
        model_name=f"{model}_{horizon}h",
        model_label=model.upper(),
        model_version=version,
        horizon_hours=horizon,
        last_candle_open=origin - ONE_HOUR,
        prediction_origin=origin,
        target_time=origin + horizon * ONE_HOUR,
        current_close=current,
        predicted_close=predicted,
        predicted_return=predicted / current - 1,
        status=status,
        note="",
        generated_at=generated if generated is not None else origin + pd.Timedelta(minutes=3),
        data_source="live",
        dataset_version="live:test",
        schema_fingerprint="401cc5b32489859d",
    )


def candles_through(last_open: str, *, drop: tuple[str, ...] = ()) -> pd.DataFrame:
    times = pd.date_range("2026-11-11 08:00", last_open, freq="h", tz="UTC")
    times = times[~times.isin(pd.DatetimeIndex(pd.to_datetime(list(drop), utc=True)))]
    return make_candles(times)


def test_save_and_read_roundtrip(tmp_path) -> None:
    path = tmp_path / "live" / "prediction_history.csv"
    res = hist.append_forecasts(path, [forecast(1), forecast(4)])
    assert len(res.added) == 2 and not res.rejected
    history = hist.read_history(path)
    assert list(history.columns) == list(hist.HISTORY_COLUMNS)
    assert (history["status"] == hist.PENDING).all()
    assert str(history["prediction_origin"].dt.tz) == "UTC"
    row = history.iloc[0]
    assert row["prediction_origin"] == ORIGIN and row["target_time"] == ORIGIN + ONE_HOUR
    assert row["predicted_close"] == pytest.approx(2001.0)
    assert row["model_version"] == "abc123" and row["broker_server"] == "Test-Server"
    assert pd.isna(row["actual_close"]) and pd.isna(row["absolute_error"])


def test_duplicate_prediction_is_logged_once(tmp_path) -> None:
    path = tmp_path / "h.csv"
    first = hist.append_forecasts(path, [forecast(1)])
    again = hist.append_forecasts(path, [forecast(1), forecast(1)])  # reruns / double click
    assert len(first.added) == 1 and not again.added and len(again.duplicates) == 2
    assert len(hist.read_history(path)) == 1
    other_version = hist.append_forecasts(path, [forecast(1, version="new999")])
    next_candle = hist.append_forecasts(path, [forecast(1, origin=ORIGIN + ONE_HOUR)])
    assert other_version.added and next_candle.added
    assert len(hist.read_history(path)) == 3


def test_only_live_finite_forecasts_are_logged(tmp_path) -> None:
    path = tmp_path / "h.csv"
    res = hist.append_forecasts(
        path,
        [
            forecast(status=ps.STATUS_TARGET_PASSED),
            forecast(status=ps.STATUS_MARKET_CLOSED, predicted=float("nan")),
            forecast(predicted=float("inf")),
            forecast(generated=ORIGIN + 2 * ONE_HOUR),  # made after its target time
        ],
    )
    assert not res.added and len(res.rejected) == 4
    assert not path.exists()  # nothing written


def test_actual_close_matches_exact_target_candle(tmp_path) -> None:
    path = tmp_path / "h.csv"
    hist.append_forecasts(path, [forecast(1, predicted=2001.0), forecast(4, predicted=1999.0)])
    candles = candles_through("2026-11-11 15:00")
    summary = hist.refresh_actuals(
        path, candles, symbol="XAUUSD", timeframe="H1", broker_server="Test-Server"
    )
    assert summary.evaluated == 2
    history = hist.read_history(path).set_index("model_name")
    for name, h, pred in (("gru_1h", 1, 2001.0), ("gru_4h", 4, 1999.0)):
        target_open = ORIGIN + (h - 1) * ONE_HOUR  # candle closing at the target time
        actual = float(candles.loc[target_open, "close"])
        row = history.loc[name]
        assert row["status"] == hist.EVALUATED
        assert row["actual_close"] == pytest.approx(actual)
        assert row["error"] == pytest.approx(pred - actual)
        assert row["absolute_error"] == pytest.approx(abs(pred - actual))


def test_no_nearest_neighbour_match(tmp_path) -> None:
    path = tmp_path / "h.csv"
    hist.append_forecasts(path, [forecast(1), forecast(4, model="lstm")])
    # Target candle of the 1h forecast (11:00) missing although later candles exist.
    candles = candles_through("2026-11-11 16:00", drop=("2026-11-11 11:00",))
    hist.refresh_actuals(
        path, candles, symbol="XAUUSD", timeframe="H1", broker_server="Test-Server"
    )
    history = hist.read_history(path).set_index("model_name")
    assert history.loc["gru_1h", "status"] == hist.UNAVAILABLE
    assert pd.isna(history.loc["gru_1h", "actual_close"])
    # 4h target exists (14:00) but a candle inside the horizon is missing -> unavailable.
    assert history.loc["lstm_4h", "status"] == hist.UNAVAILABLE
    assert "inside the horizon" in history.loc["lstm_4h", "status_reason"]


def test_pending_until_target_candle_exists(tmp_path) -> None:
    path = tmp_path / "h.csv"
    hist.append_forecasts(path, [forecast(4)])
    summary = hist.refresh_actuals(
        path,
        candles_through("2026-11-11 12:00"),
        symbol="XAUUSD",
        timeframe="H1",
        broker_server="Test-Server",
    )
    assert summary.still_pending == 1 and summary.changed == 0
    assert hist.read_history(path)["status"].iloc[0] == hist.PENDING


def test_other_broker_prices_are_never_used(tmp_path) -> None:
    path = tmp_path / "h.csv"
    hist.append_forecasts(path, [forecast(1)])
    summary = hist.refresh_actuals(
        path,
        candles_through("2026-11-11 15:00"),
        symbol="XAUUSD",
        timeframe="H1",
        broker_server="Another-Broker",
    )
    assert summary.source_mismatch == 1 and summary.evaluated == 0
    assert hist.read_history(path)["status"].iloc[0] == hist.PENDING


def test_logged_forecast_fields_never_change(tmp_path) -> None:
    path = tmp_path / "h.csv"
    hist.append_forecasts(path, [forecast(1), forecast(4)])
    before = hist.read_history(path)[list(hist.FORECAST_COLUMNS)]
    hist.refresh_actuals(
        path,
        candles_through("2026-11-11 15:00"),
        symbol="XAUUSD",
        timeframe="H1",
        broker_server="Test-Server",
    )
    after = hist.read_history(path)[list(hist.FORECAST_COLUMNS)]
    pd.testing.assert_frame_equal(before, after)


def test_inconsistent_record_is_invalidated() -> None:
    row = hist.record_from_forecast(forecast(1))
    row["target_time"] = ORIGIN + 3 * ONE_HOUR  # not origin + 1h
    history = hist._coerce(pd.DataFrame([row], columns=list(hist.HISTORY_COLUMNS)))
    out, summary = hist.update_actuals(
        history,
        candles_through("2026-11-11 15:00"),
        symbol="XAUUSD",
        timeframe="H1",
        broker_server="Test-Server",
    )
    assert summary.invalidated == 1 and out["status"].iloc[0] == hist.INVALIDATED


def test_corrupted_history_is_reported_and_not_overwritten(tmp_path) -> None:
    path = tmp_path / "h.csv"
    path.write_text("this,is\nnot,a history file\n", encoding="utf-8")
    original = path.read_bytes()
    with pytest.raises(hist.HistoryCorruptedError):
        hist.read_history(path)
    with pytest.raises(hist.HistoryCorruptedError):
        hist.append_forecasts(path, [forecast(1)])
    assert path.read_bytes() == original
    # Valid header but a broken number -> also corrupted.
    hist.append_forecasts(tmp_path / "ok.csv", [forecast(1)])
    text = (tmp_path / "ok.csv").read_text(encoding="utf-8").replace("2001.0", "abc")
    (tmp_path / "bad.csv").write_text(text, encoding="utf-8")
    with pytest.raises(hist.HistoryCorruptedError):
        hist.read_history(tmp_path / "bad.csv")


def test_history_metrics(tmp_path) -> None:
    path = tmp_path / "h.csv"
    hist.append_forecasts(
        path,
        [
            forecast(1, predicted=2010.0, model="gru"),
            forecast(1, predicted=1990.0, model="lstm"),
            forecast(4, predicted=2005.0, model="gru"),
        ],
    )
    candles = candles_through("2026-11-11 12:00")  # 4h target (14:00) not available yet
    hist.refresh_actuals(
        path, candles, symbol="XAUUSD", timeframe="H1", broker_server="Test-Server"
    )
    history = hist.read_history(path)
    m = hist.history_metrics(history)
    actual = float(candles.loc[ORIGIN, "close"])
    errors = [2010.0 - actual, 1990.0 - actual]
    assert (m["total"], m["evaluated"], m["pending"]) == (3, 2, 1)
    assert m["mae"] == pytest.approx(sum(abs(e) for e in errors) / 2)
    assert m["rmse"] == pytest.approx((sum(e * e for e in errors) / 2) ** 0.5)
    # Actual move vs current 2000: exactly one of the two directions is right.
    assert m["directional_accuracy"] == pytest.approx(0.5)
    by_model = hist.metrics_by(history, ["model_name"]).set_index("model_name")
    assert by_model.loc["gru_4h", "evaluated"] == 0 and pd.isna(by_model.loc["gru_4h", "mae"])
    by_h = hist.metrics_by(history, ["horizon_hours"]).set_index("horizon_hours")
    assert by_h.loc[1, "evaluated"] == 2


def test_empty_history(tmp_path) -> None:
    history = hist.read_history(tmp_path / "missing.csv")
    assert history.empty and list(history.columns) == list(hist.HISTORY_COLUMNS)
    m = hist.history_metrics(history)
    assert m["total"] == 0 and m["mae"] is None
