from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.patterns import consolidation

_CASES = [
    ("ascending_triangle", 0, 0.8, "bullish"),
    ("descending_triangle", -0.8, 0, "bearish"),
    ("symmetrical_triangle", -0.8, 0.8, None),
    ("rising_wedge", 0.8, 1.6, "bearish"),
    ("falling_wedge", -1.6, -0.8, "bullish"),
    ("rectangle", 0, 0, None),
]
_START = datetime(2024, 1, 1, tzinfo=UTC)


def _time(i):
    return _START + timedelta(days=i)


def _bars(upper_slope, lower_slope, sign=1, *, trend=0, break_at=6, third_high=0):
    def upper(i):
        return 120 + upper_slope * i

    def lower(i):
        return 100 + lower_slope * i

    prices = [(p + 1, p - 1, p) for p in (110 + trend * (i - 21) for i in range(22))]
    for i in range(break_at):
        midpoint = (upper(i) + lower(i)) / 2
        high = (
            upper(i) + (third_high if i == 4 else 0) if i in (0, 2, 4) else midpoint + 1
        )
        low = lower(i) if i in (1, 3) else midpoint - 1
        if i == 4:
            low = midpoint - 3
        prices.append((high, low, midpoint))

    close = upper(break_at) + 2 if sign > 0 else lower(break_at) - 2
    prices.append((close + 0.5, close - 0.5, close))
    target = close + sign * 20
    boundary = upper(break_at + 1) if sign > 0 else lower(break_at + 1)
    boundary -= sign * 0.25
    prices.append((max(target, boundary), min(target, boundary), target))
    prices.extend([(target + 1, target - 1, target)] * 19)
    return pl.DataFrame(
        [
            {
                "symbol": "TEST",
                "time": _time(i),
                "open": close,
                "high": high,
                "low": low,
                "close": close,
                "volume": 1.0,
                "value": 100.0,
            }
            for i, (high, low, close) in enumerate(prices)
        ]
    )


@pytest.mark.parametrize("kind,upper_slope,lower_slope,bias", _CASES)
@pytest.mark.parametrize("sign", [1, -1])
def test_pattern_geometry_and_both_breakout_directions(
    kind, upper_slope, lower_slope, bias, sign
):
    trend = (-1 if upper_slope < 0 else 1) if kind.endswith("_wedge") else 0
    bars = _bars(upper_slope, lower_slope, sign, trend=trend)
    forming = consolidation.detect_patterns(bars.head(28)).row(0, named=True)
    assert forming["kind"] == kind
    assert forming["state"] == "forming"
    assert forming["breakout_date"] is None

    patterns = consolidation.detect_patterns(bars)
    assert patterns.height == 1
    row = patterns.row(0, named=True)
    direction = "bullish" if sign > 0 else "bearish"
    close = (122 + 6 * upper_slope) if sign > 0 else (98 + 6 * lower_slope)
    line_stop = (100 + 6 * lower_slope) if sign > 0 else (120 + 6 * upper_slope)
    swing_stop = (100 + 3 * lower_slope) if sign > 0 else (120 + 4 * upper_slope)
    assert row["kind"] == kind
    assert row["state"] == "completed"
    assert row["start_date"] == _time(22)
    assert row["breakout_date"] == _time(28)
    assert row["direction"] == direction
    assert row["bias"] == bias
    assert row["with_bias"] is (direction == bias if bias else None)
    assert row["upper_at_start"] == pytest.approx(120)
    assert row["lower_at_start"] == pytest.approx(100)
    assert row["upper_slope"] == pytest.approx(upper_slope)
    assert row["lower_slope"] == pytest.approx(lower_slope)
    assert row["upper_at_decision"] == pytest.approx(120 + 6 * upper_slope)
    assert row["lower_at_decision"] == pytest.approx(100 + 6 * lower_slope)
    assert row["height"] == pytest.approx(20)
    assert row["target"] == pytest.approx(close + sign * 20)
    assert row["line_stop"] == pytest.approx(line_stop)
    assert row["swing_stop"] == pytest.approx(swing_stop)
    assert row["line_reward_risk"] == pytest.approx(20 / abs(close - line_stop))
    assert row["swing_reward_risk"] == pytest.approx(20 / abs(close - swing_stop))
    assert row["forward_return_20"] == pytest.approx(20 / close)
    assert row["pullback"] is True
    assert row["target_before_line_stop"] is True
    assert row["target_before_swing_stop"] is True
    assert row["bars_to_target"] == 1


@pytest.mark.parametrize(
    "kind,upper,lower,third_high",
    [
        ("ascending_triangle", 0, -0.8, 0),
        ("descending_triangle", 0.8, 0, 0),
        ("symmetrical_triangle", 0.8, -0.8, 0),
        ("rising_wedge", 0.8, 1.6, 0),
        ("falling_wedge", -1.6, -0.8, 0),
        ("rectangle", 0, 0, 2),
    ],
)
def test_near_misses(kind, upper, lower, third_high):
    bars = _bars(upper, lower, third_high=third_high)
    assert consolidation.detect_patterns(bars).is_empty()
    if kind.endswith("_wedge"):
        rows = consolidation.detect_patterns(bars, include_rejected=True)
        assert rows.select("kind", "state").rows() == [
            (kind, "rejected_no_prior_trend")
        ]


@pytest.mark.parametrize(
    "break_at,state", [(9, "completed"), (10, "completed"), (11, "late"), (14, None)]
)
def test_apex_cutoff(break_at, state):
    # Height 20, contraction 1.5 per bar, so the cutoff is exactly bar 10.
    bars = _bars(-0.75, 0.75, break_at=break_at)
    rows = consolidation.detect_patterns(bars)
    assert rows["state"].to_list() == ([state] if state else [])


def test_cli_forming_and_grouped_statistics(monkeypatch, tmp_path, capsys):
    completed = _bars(0, 0).with_columns(pl.lit("BREAK").alias("symbol"))
    forming = _bars(0, 0.8).head(28)
    peer = completed.with_columns(
        pl.lit("PEER").alias("symbol"),
        *(pl.lit(110.0).alias(column) for column in ("open", "high", "low", "close")),
    )

    async def load_bars(market, timeframe, since):
        assert (market, timeframe, since) == ("kr", "1d", None)
        return pl.concat([completed, forming, peer])

    monkeypatch.setattr(consolidation, "load_bars", load_bars)
    out = tmp_path / "patterns.csv"
    assert (
        consolidation.main(
            [
                "--market",
                "kr",
                "--timeframe",
                "1d",
                "--state",
                "forming",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert pl.read_csv(out).select("kind", "state").rows() == [
        ("ascending_triangle", "forming")
    ]
    summary = pl.read_csv(capsys.readouterr().out.encode())
    assert summary.height == 12
    assert summary["completed_patterns"].sum() == 1
    row = summary.filter(pl.col("completed_patterns") == 1).row(0, named=True)
    assert (row["kind"], row["direction"]) == ("rectangle", "bullish")
    assert row["positive_return_20_share"] == 1
    assert row["median_return_20"] == pytest.approx(20 / 122)
    assert row["baseline_median_return_20"] == pytest.approx(10 / 122)
    assert row["excess_median_return_20"] == pytest.approx(10 / 122)
    assert row["pullback_rate"] == 1
    assert row["target_before_line_stop_rate"] == 1
    assert row["target_before_swing_stop_rate"] == 1
    assert row["median_bars_to_target"] == 1
    assert row["median_line_reward_risk"] == pytest.approx(20 / 22)
    assert row["median_swing_reward_risk"] == pytest.approx(20 / 22)


def test_flat_boundary_accepts_pivots_within_one_percent():
    bars = _bars(0, 0, third_high=1.1).with_columns(
        pl.when(pl.col("time") == _time(26))
        .then(121.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    row = consolidation.detect_patterns(bars).row(0, named=True)
    assert row["kind"] == "rectangle"
    assert row["upper_slope"] == 0
    assert row["upper_at_start"] == pytest.approx(121.1)
    assert row["height"] == pytest.approx(21.1)


def test_latest_interior_pivot_sets_swing_stop():
    bars = _bars(-0.8, 0).with_columns(
        pl.when(pl.col("time") == _time(27))
        .then(104.0)
        .otherwise(pl.col("low"))
        .alias("low")
    )
    row = consolidation.detect_patterns(bars).row(0, named=True)
    assert row["swing_stop"] == 104
    assert row["line_stop"] == 100


def test_outcomes_distinguish_stop_variants_and_allow_incomplete_followup():
    bars = (
        _bars(0, 0.8)
        .head(30)
        .with_columns(
            pl.when(pl.col("time") == _time(29))
            .then(104.0)
            .otherwise(pl.col("low"))
            .alias("low")
        )
    )
    row = consolidation.detect_patterns(bars).row(0, named=True)
    assert row["target_before_line_stop"] is False
    assert row["target_before_swing_stop"] is True
    assert row["bars_to_target"] == 1
    assert row["forward_return_20"] is None
    assert row["forward_return_20_reason"] == "only_1_bars_after_breakout"


@pytest.mark.parametrize("slope", [1, -1])
def test_parallel_sloped_boundaries_are_not_wedges(slope):
    bars = _bars(slope, slope, trend=slope)
    assert consolidation.detect_patterns(bars).is_empty()
