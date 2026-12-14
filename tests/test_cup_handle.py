from datetime import UTC, datetime, timedelta
from time import perf_counter

import polars as pl
import pytest

from barlab.patterns import cup_handle

PRIOR_BARS = 125
LEFT = PRIOR_BARS
RIGHT = LEFT + 24
BREAKOUT = RIGHT + 5
ROWS = BREAKOUT + 6


def _series(
    *,
    bottom_index: int = LEFT + 10,
    bottom_low: float = 80.0,
    handle_low: float = 95.5,
    prior_rise: bool = True,
    rows: int = ROWS,
) -> tuple[list[float], list[float], list[float]]:
    """A 25-bar cup after a prior rise: left 125, right 149, breakout 154."""
    if prior_rise:
        closes = [
            70.0 + (95.0 - 70.0) * index / (PRIOR_BARS - 1)
            for index in range(PRIOR_BARS)
        ]
    else:
        closes = [
            98.0 - (98.0 - 95.0) * index / (PRIOR_BARS - 1)
            for index in range(PRIOR_BARS)
        ]
    closes.append(99.0)
    bottom_close = bottom_low + 1.0
    for index in range(LEFT + 1, RIGHT + 1):
        if index <= bottom_index:
            fraction = (index - LEFT) / (bottom_index - LEFT)
            closes.append(99.0 - (99.0 - bottom_close) * fraction)
        else:
            fraction = (index - bottom_index) / (RIGHT - bottom_index)
            closes.append(bottom_close + (98.0 - bottom_close) * fraction)
    closes.extend([97.0, 96.5, 97.0, 97.0, 100.0])
    closes.extend([101.0, 102.0, 103.0, 104.0, 105.0])
    closes = closes[:rows]
    highs = [close + 0.5 for close in closes]
    lows = [close - 0.5 for close in closes]
    highs[LEFT] = 100.0
    lows[bottom_index] = bottom_low
    highs[RIGHT] = 99.0
    for index in range(RIGHT + 1, min(len(closes), BREAKOUT)):
        lows[index] = min(lows[index], handle_low)
    return closes, highs, lows


def _frame(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    end: int | None = None,
    values: list[float] | None = None,
) -> pl.DataFrame:
    count = len(closes) if end is None else end
    values = values or [100_000.0] * count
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
                "value": values[index],
            }
            for index in range(count)
        ]
    )


def _detect(frame: pl.DataFrame, **kwargs) -> pl.DataFrame:
    return cup_handle.detect_patterns(frame, **kwargs)


def test_clean_cup_and_handle_is_forming_at_the_handle_end() -> None:
    closes, highs, lows = _series()
    result = _detect(_frame(closes, highs, lows, end=153))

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
    closes, highs, lows = _series(bottom_index=LEFT + 2)
    result = _detect(_frame(closes, highs, lows, end=153))
    assert result.is_empty()


def test_handle_below_cup_midpoint_is_rejected() -> None:
    closes, highs, lows = _series(handle_low=89.5)
    result = _detect(_frame(closes, highs, lows, end=153))
    assert result.is_empty()


def test_too_deep_cup_is_rejected() -> None:
    closes, highs, lows = _series(bottom_low=50.0)
    result = _detect(_frame(closes, highs, lows, end=153))
    assert result.is_empty()


def test_forward_returns_are_null_with_reasons_at_series_end() -> None:
    closes, highs, lows = _series()
    result = _detect(_frame(closes, highs, lows, end=155))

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
    forming = _detect(_frame(closes, highs, lows, end=153)).row(0, named=True)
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
    frame = _frame(closes, highs, lows, end=153)

    assert _detect(frame, min_average_value=100_000.0).height == 1
    assert _detect(frame, min_average_value=100_000.1).is_empty()


def test_average_value_column_remains_twenty_bar_with_custom_filter_window() -> None:
    closes, highs, lows = _series()
    count = 153
    values = [100_000.0] * count
    values[-5:] = [200_000.0] * 5
    frame = _frame(closes, highs, lows, end=count, values=values)

    result = _detect(frame, liquidity_window=5, min_average_value=150_000.0)

    assert result.height == 1
    row = result.row(0, named=True)
    assert row["average_value_20"] == 125_000.0


def test_nan_filter_thresholds_are_rejected() -> None:
    closes, highs, lows = _series()
    frame = _frame(closes, highs, lows, end=153)

    with pytest.raises(ValueError, match="min_average_value"):
        _detect(frame, min_average_value=float("nan"))
    with pytest.raises(ValueError, match="prior_advance_min"):
        _detect(frame, prior_advance_min=float("nan"))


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


def _two_lip_series(
    first_left: float = 100.0,
) -> tuple[list[float], list[float], list[float]]:
    """Two left lips (120, 140 @94.5) sharing the right-lip bar 165 @97.

    The flat 79-price prior history keeps every pre-120 high below the prior
    five-bar maximum, so no stray cup forms. Both cups complete on the close
    above 97 at bar 168. ``first_left`` sets the first lip's price; 98 makes
    its prior advance 98/78.5-1 < 0.25 so it is rejected while the 94.5 cup
    stays valid.
    """
    closes = (
        [79.0] * 120
        + [first_left - 2.0]
        + [90.0] * 19
        + [93.0]
        + [87.0] * 24
        + [96.0]
        + [91.0, 91.0]
        + [100.0]
        + [101.0, 102.0, 103.0, 104.0, 105.0, 106.0]
    )
    highs = (
        [79.5] * 120
        + [first_left]
        + [90.0] * 19
        + [94.5]
        + [88.0] * 24
        + [97.0]
        + [92.0, 92.0]
        + [100.5, 101.5, 102.5, 103.5, 104.5, 105.5, 106.5]
    )
    lows = (
        [78.5] * 120
        + [first_left - 3.0]
        + [85.0] * 11
        + [74.0]
        + [86.0] * 7
        + [93.0]
        + [86.0] * 9
        + [80.0]
        + [86.0] * 14
        + [95.0]
        + [91.0, 91.0]
        + [99.5, 100.5, 101.5, 102.5, 103.5, 104.5, 105.5]
    )
    return closes, highs, lows


def test_invalid_bars_are_dropped_and_counted_in_the_summary() -> None:
    closes, highs, lows = _series()
    closes[60] = float("nan")
    lows[70] = 0.0
    detection = cup_handle.detect_patterns_detailed(_frame(closes, highs, lows))

    assert detection.dropped_invalid_bars == 2
    assert detection.symbols_with_invalid_bars == 1
    assert detection.patterns.height == 1
    assert detection.patterns.row(0, named=True)["state"] == "completed"

    summary = cup_handle.summarize_patterns(
        detection.patterns, market="us", timeframe="1d", run=detection
    ).row(0, named=True)
    assert summary["dropped_invalid_bars"] == 2
    assert summary["symbols_with_invalid_bars"] == 1
    assert summary["symbols_skipped"] == 0
    assert summary["skip_reason"] is None
    assert summary["baseline_reason"] == "no_forward_return_20"


def test_relational_invalid_bars_are_dropped_and_counted() -> None:
    closes, highs, lows = _series()
    highs[60] = 70.0
    lows[61] = closes[61] + 1.0
    detection = cup_handle.detect_patterns_detailed(_frame(closes, highs, lows))

    assert detection.dropped_invalid_bars == 2
    assert detection.symbols_with_invalid_bars == 1
    assert detection.patterns.height == 1
    assert detection.patterns.row(0, named=True)["state"] == "completed"


def test_too_short_symbol_is_skipped_and_counted() -> None:
    closes, highs, lows = _series()
    start = datetime(2024, 1, 1, tzinfo=UTC)
    tiny = pl.DataFrame(
        [
            {
                "symbol": "TINY",
                "time": start + timedelta(days=index),
                "open": 50.0,
                "high": 50.5,
                "low": 49.5,
                "close": 50.0,
                "volume": 1.0,
                "value": 1_000.0,
            }
            for index in range(10)
        ]
    )
    frame = pl.concat([_frame(closes, highs, lows), tiny])
    detection = cup_handle.detect_patterns_detailed(frame)

    assert detection.symbols_skipped == 1
    assert detection.skip_reason == "too_short"
    assert detection.dropped_invalid_bars == 0
    assert detection.patterns.height == 1


def test_shared_right_lip_keeps_candidate_closest_to_parity() -> None:
    closes, highs, lows = _two_lip_series()
    result = _detect(_frame(closes, highs, lows))

    assert result.height == 1
    row = result.row(0, named=True)
    assert row["state"] == "completed"
    assert row["left_price"] == 94.5
    assert row["right_price"] == 97.0
    assert row["right_date"] == datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=165)
    assert row["left_date"] == datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=140)


def test_rejected_diagnostic_does_not_displace_completed_pattern() -> None:
    closes, highs, lows = _two_lip_series(first_left=98.0)
    result = _detect(_frame(closes, highs, lows), include_rejected=True)

    assert result.height == 1
    row = result.row(0, named=True)
    assert row["state"] == "completed"
    assert row["left_price"] == 94.5
    assert row["right_price"] == 97.0


def _universe_bars() -> pl.DataFrame:
    """Four daily symbols with close = 100 + slope * index."""
    start = datetime(2024, 1, 1, tzinfo=UTC)
    slopes = {"PAT": 1.5, "AAA": 1.0, "BBB": 2.0, "CCC": 3.0}
    rows = []
    for symbol, slope in slopes.items():
        first_day = 10 if symbol == "CCC" else 0
        for index in range(first_day, first_day + 30):
            close = 100.0 + slope * index
            rows.append(
                {
                    "symbol": symbol,
                    "time": start + timedelta(days=index),
                    "open": close,
                    "high": close + 0.5,
                    "low": close - 0.5,
                    "close": close,
                    "volume": 1.0,
                    "value": 100_000.0,
                }
            )
    return pl.DataFrame(rows)


def _completed_pattern(breakout_date: datetime) -> pl.DataFrame:
    record = {name: None for name in cup_handle.PATTERN_COLUMNS}
    record.update(
        {
            "symbol": "PAT",
            "timeframe": "1d",
            "left_date": breakout_date - timedelta(days=20),
            "left_price": 100.0,
            "bottom_date": breakout_date - timedelta(days=10),
            "bottom_price": 80.0,
            "right_date": breakout_date - timedelta(days=5),
            "right_price": 99.0,
            "handle_date": breakout_date - timedelta(days=2),
            "handle_price": 95.0,
            "state": "completed",
            "decision_date": breakout_date,
            "breakout_date": breakout_date,
            "breakout_close": 100.0,
            "forward_return_20": 0.5,
        }
    )
    return pl.DataFrame([record], schema=cup_handle.PATTERN_SCHEMA)


def test_summary_reports_baseline_and_excess_median() -> None:
    bars = _universe_bars()
    breakout = datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=5)
    patterns = _completed_pattern(breakout)
    run = cup_handle.DetectionRun(
        patterns=patterns,
        bars=cup_handle.canonical_bars(bars),
        dropped_invalid_bars=0,
        symbols_with_invalid_bars=0,
        symbols_skipped=0,
        skip_reason=None,
    )

    row = cup_handle.summarize_patterns(
        patterns, market="us", timeframe="1d", run=run
    ).row(0, named=True)

    # CCC has no bar at the breakout date, so the baseline is the equal-weight
    # mean of PAT, AAA and BBB 20-bar returns anchored at day 5.
    expected = (30.0 / 107.5 + 20.0 / 105.0 + 40.0 / 110.0) / 3
    assert row["baseline_median_return_20"] == pytest.approx(expected)
    assert row["excess_median_return_20"] == pytest.approx(0.5 - expected)
    assert row["baseline_reason"] is None


def test_summary_baseline_reason_when_not_computable() -> None:
    run = cup_handle.DetectionRun(
        patterns=pl.DataFrame(schema=cup_handle.PATTERN_SCHEMA),
        bars=_universe_bars(),
        dropped_invalid_bars=0,
        symbols_with_invalid_bars=0,
        symbols_skipped=0,
        skip_reason=None,
    )
    row = cup_handle.summarize_patterns(
        run.patterns, market="us", timeframe="1d", run=run
    ).row(0, named=True)

    assert row["baseline_median_return_20"] is None
    assert row["excess_median_return_20"] is None
    assert row["baseline_reason"] == "no_completed_patterns"


def test_prior_downtrend_is_reported_only_when_rejected_rows_are_included() -> None:
    closes, highs, lows = _series(prior_rise=False)
    frame = _frame(closes, highs, lows, end=153)

    assert _detect(frame).is_empty()
    result = _detect(frame, include_rejected=True)
    assert result.height == 1
    row = result.row(0, named=True)
    assert row["state"] == "rejected_prior_downtrend"
    assert row["prior_advance"] < 0.25
    assert row["depth"] == 0.2


def test_repeated_shallow_highs_do_not_rescan_every_candidate() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    rows = []
    for index in range(6_000):
        high = 100.0 if index % 6 == 0 else 99.0
        close = high - 0.5
        rows.append(
            {
                "symbol": "FLAT",
                "time": start + timedelta(hours=index),
                "open": close,
                "high": high,
                "low": 98.5,
                "close": close,
                "volume": 1.0,
                "value": 1.0,
            }
        )

    started = perf_counter()
    result = _detect(pl.DataFrame(rows))
    elapsed = perf_counter() - started

    assert result.is_empty()
    assert elapsed < 0.35
