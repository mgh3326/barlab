from datetime import UTC, datetime, timedelta

import polars as pl

from barlab.patterns import cup_handle


def _series(
    *,
    bottom_index: int = 15,
    bottom_low: float = 80.0,
    handle_low: float = 95.5,
    rows: int = 40,
) -> tuple[list[float], list[float], list[float]]:
    """A 25-bar cup: left at 5, right at 29, handle breakout at 34."""
    closes = [90.0, 91.0, 92.0, 93.0, 94.0, 99.0]
    bottom_close = bottom_low + 1.0
    for index in range(6, 30):
        if index <= bottom_index:
            fraction = (index - 5) / (bottom_index - 5)
            closes.append(99.0 - (99.0 - bottom_close) * fraction)
        else:
            fraction = (index - bottom_index) / (29 - bottom_index)
            closes.append(bottom_close + (98.0 - bottom_close) * fraction)
    closes.extend([97.0, 96.5, 97.0, 97.0, 100.0])
    closes.extend([101.0, 102.0, 103.0, 104.0, 105.0])
    closes = closes[:rows]
    highs = [close + 0.5 for close in closes]
    lows = [close - 0.5 for close in closes]
    highs[5] = 100.0
    lows[bottom_index] = bottom_low
    highs[29] = 99.0
    for index in range(30, min(len(closes), 34)):
        lows[index] = min(lows[index], handle_low)
    return closes, highs, lows


def _frame(
    closes: list[float], highs: list[float], lows: list[float], end: int | None = None
) -> pl.DataFrame:
    count = len(closes) if end is None else end
    start = datetime(2024, 1, 1, tzinfo=UTC)
    return pl.DataFrame(
        [
            {
                "symbol": "SYNTH",
                "time": start + timedelta(days=index),
                "open": closes[index],
                "high": highs[index],
                "low": lows[index],
                "close": closes[index],
                "volume": 1_000.0,
                "value": 100_000.0,
            }
            for index in range(count)
        ]
    )


def _detect(frame: pl.DataFrame, **kwargs) -> pl.DataFrame:
    return cup_handle.detect_patterns(frame, **kwargs)


def test_clean_cup_and_handle_is_forming_at_the_handle_end() -> None:
    closes, highs, lows = _series()
    result = _detect(_frame(closes, highs, lows, end=33))

    assert result.height == 1
    row = result.row(0, named=True)
    assert row["state"] == "forming"
    assert row["left_price"] == 100.0
    assert row["bottom_price"] == 80.0
    assert row["right_price"] == 99.0
    assert row["handle_price"] == 95.5
    assert row["depth"] == 0.2
    assert row["cup_bars"] == 25
    assert row["handle_bars"] == 3
    assert row["breakout_date"] is None
    assert row["forward_return_5_reason"] == "not_completed"


def test_clean_cup_and_handle_completes_on_first_close_above_right_lip() -> None:
    closes, highs, lows = _series()
    result = _detect(_frame(closes, highs, lows))

    assert result.height == 1
    row = result.row(0, named=True)
    assert row["state"] == "completed"
    assert row["breakout_close"] == 100.0
    assert row["handle_bars"] == 5
    assert row["forward_return_5"] == 0.050000000000000044
    assert row["forward_return_10"] is None
    assert row["forward_return_10_reason"] == "only_5_bars_after_breakout"
    assert row["max_drawdown_after_breakout"] == 0.0


def test_v_bottom_is_rejected_by_bottom_position() -> None:
    closes, highs, lows = _series(bottom_index=7)
    result = _detect(_frame(closes, highs, lows, end=33))
    assert result.is_empty()


def test_handle_below_cup_midpoint_is_rejected() -> None:
    closes, highs, lows = _series(handle_low=89.5)
    result = _detect(_frame(closes, highs, lows, end=33))
    assert result.is_empty()


def test_too_deep_cup_is_rejected() -> None:
    closes, highs, lows = _series(bottom_low=50.0)
    result = _detect(_frame(closes, highs, lows, end=33))
    assert result.is_empty()


def test_forward_returns_are_null_with_reasons_at_series_end() -> None:
    closes, highs, lows = _series()
    result = _detect(_frame(closes, highs, lows, end=35))

    assert result.height == 1
    row = result.row(0, named=True)
    assert row["state"] == "completed"
    assert row["forward_return_5"] is None
    assert row["forward_return_10"] is None
    assert row["forward_return_20"] is None
    assert row["forward_return_5_reason"] == "only_0_bars_after_breakout"
    assert row["forward_return_10_reason"] == "only_0_bars_after_breakout"
    assert row["forward_return_20_reason"] == "only_0_bars_after_breakout"
    assert row["max_drawdown_after_breakout"] is None
    assert row["max_drawdown_reason"] == "no_bars_after_breakout"


def test_forming_label_is_causal_when_the_future_breakout_is_added() -> None:
    """The prefix labels the same cup forming; only the later breakout completes it."""
    closes, highs, lows = _series()
    forming = _detect(_frame(closes, highs, lows, end=33)).row(0, named=True)
    completed = _detect(_frame(closes, highs, lows)).row(0, named=True)

    assert forming["state"] == "forming"
    assert completed["state"] == "completed"
    for key in (
        "left_date",
        "left_price",
        "bottom_date",
        "bottom_price",
        "right_date",
        "right_price",
    ):
        assert forming[key] == completed[key]
    assert forming["decision_date"] < completed["breakout_date"]


def test_liquidity_floor_uses_twenty_bar_average_traded_value() -> None:
    closes, highs, lows = _series()
    frame = _frame(closes, highs, lows, end=33)

    assert _detect(frame, min_average_value=100_000.0).height == 1
    assert _detect(frame, min_average_value=100_000.1).is_empty()


def test_minute_bars_resample_to_closed_utc_aligned_four_hour_bars() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    rows = []
    for minute in range(5 * 60):
        price = float(100 + minute)
        rows.append(
            {
                "symbol": "BTCUSDT",
                "time": start + timedelta(minutes=minute),
                "open": price,
                "high": price + 1,
                "low": price - 1,
                "close": price,
                "volume": 1.0,
                "value": price,
            }
        )
    result = cup_handle.resample_minute_bars(pl.DataFrame(rows), "4h")

    assert result.height == 1
    row = result.row(0, named=True)
    assert row["time"] == start
    assert row["open"] == 100.0
    assert row["close"] == float(100 + 4 * 60 - 1)
    assert row["volume"] == 240.0


def test_daily_sql_is_read_only_select() -> None:
    for sql in [*cup_handle._PI_DAILY_SQL.values(), cup_handle._RESEARCH_RESAMPLE_SQL]:
        words = sql.upper().split()
        assert "SELECT" in words
        assert "INSERT" not in words
        assert "UPDATE" not in words
        assert "DELETE" not in words
        assert "MERGE" not in words


def test_resample_drops_a_leading_partial_bucket() -> None:
    start = datetime(2024, 1, 1, 1, 37, tzinfo=UTC)
    rows = []
    for minute in range(4 * 60):
        price = float(100 + minute)
        rows.append(
            {
                "symbol": "BTCUSDT",
                "time": start + timedelta(minutes=minute),
                "open": price,
                "high": price + 1,
                "low": price - 1,
                "close": price,
                "volume": 1.0,
                "value": price,
            }
        )
    result = cup_handle.resample_minute_bars(pl.DataFrame(rows), "4h")
    assert result.is_empty()
