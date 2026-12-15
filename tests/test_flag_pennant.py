from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.patterns import flag_pennant

_START = datetime(2024, 1, 1, tzinfo=UTC)


def _time(index):
    return _START + timedelta(days=index)


def _bars(kind, direction="bullish", *, near_miss=False, follow=20):
    closes = [101] * 21 + [100, 102, 104, 106, 108, 110, 112, 114, 116, 118]
    prices = [(close + 1, close - 1, close) for close in closes]
    prices += [(118, 111, 115)]
    if kind == "flag":
        prices += [(117, 110 if not near_miss else 108, 114)]
    else:
        prices += [(117, 112 if not near_miss else 111, 115)]
    prices += [(120, 115, 120)]
    # Pullback reaches the midpoint stop on the same bar as target, while
    # staying above the opposite boundary for both geometries.
    prices += ([(139, 112 if kind == "flag" else 114, 131)] + [(136, 133, 135)] * 19)[
        :follow
    ]
    if direction == "bearish":
        prices = [(250 - low, 250 - high, 250 - close) for high, low, close in prices]
    return pl.DataFrame(
        [
            {
                "symbol": f"{kind}-{direction}",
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


@pytest.mark.parametrize(
    "kind, lower_right, lower_break",
    [
        ("flag", 110, 109),
        ("pennant", 112, 113),
    ],
)
@pytest.mark.parametrize("direction", ["bullish", "bearish"])
def test_geometry_and_outcomes(kind, lower_right, lower_break, direction):
    bars = _bars(kind, direction)
    forming = flag_pennant.detect_patterns(bars.head(33)).row(0, named=True)
    assert forming["state"] == "forming"
    assert forming["decision_date"] == _time(32)
    assert forming["breakout_date"] is None
    assert forming["target"] is None

    entry = flag_pennant.detect_patterns(bars.head(34)).row(0, named=True)
    assert entry["forward_return_20_reason"] == "only_0_bars_after_breakout"
    assert entry["pullback"] is None
    assert entry["target_before_opposite_stop"] is None

    patterns = flag_pennant.detect_patterns(bars)
    assert patterns.height == 1
    row = patterns.row(0, named=True)
    assert row["state"] == "completed"
    assert row["kind"] == kind
    assert row["direction"] == direction
    assert row["pole_start_date"] == _time(21)
    assert row["pole_end_date"] == _time(30)
    assert row["pole_bars"] == 9
    assert row["pole_length"] == 18
    assert row["pole_atr_20"] == 2
    assert row["consolidation_bars"] == 2
    assert row["breakout_date"] == _time(33)
    assert row["bars_to_target"] == 1
    assert row["pullback"] is True
    assert row["target_before_opposite_stop"] is True
    assert row["target_before_midpoint_stop"] is False

    upper, lower = [118, 117, 116], [111, lower_right, lower_break]
    close, target, opposite, pole_start, pole_end = 120, 138, lower_break, 100, 118
    midpoint = (116 + lower_break) / 2
    if direction == "bearish":
        upper, lower = [250 - p for p in lower], [250 - p for p in upper]
        close, target, opposite, midpoint, pole_start, pole_end = (
            250 - p for p in (close, target, opposite, midpoint, pole_start, pole_end)
        )

    for side, (left, right, projected) in (("upper", upper), ("lower", lower)):
        assert row[f"{side}_left_date"] == _time(31)
        assert row[f"{side}_right_date"] == _time(32)
        assert row[f"{side}_left_price"] == left
        assert row[f"{side}_right_price"] == right
        assert row[f"{side}_boundary"] == projected

    assert row["pole_start_price"] == pole_start
    assert row["pole_end_price"] == pole_end
    assert row["breakout_close"] == close
    assert row["target"] == target
    assert row["opposite_stop"] == opposite
    assert row["midpoint_stop"] == midpoint
    assert row["reward_risk_opposite"] == pytest.approx(18 / abs(close - opposite))
    assert row["reward_risk_midpoint"] == pytest.approx(18 / abs(close - midpoint))
    assert row["forward_return_20"] == pytest.approx(15 / close)


@pytest.mark.parametrize("kind", ["flag", "pennant"])
def test_near_miss_boundaries_are_rejected(kind):
    assert flag_pennant.detect_patterns(_bars(kind, near_miss=True)).is_empty()


def test_cli_outputs_forming_and_completed_summary(monkeypatch, tmp_path, capsys):
    completed = _bars("flag")
    forming = _bars("pennant", "bearish").head(33)
    peer = completed.with_columns(
        pl.lit("PEER").alias("symbol"),
        *(
            pl.lit(100, dtype=pl.Int64).alias(col)
            for col in ("open", "high", "low", "close")
        ),
    )

    async def load_bars(market, timeframe, since):
        assert (market, timeframe, since) == ("kr", "1d", None)
        return pl.concat([completed, forming, peer])

    monkeypatch.setattr(flag_pennant, "load_bars", load_bars)
    path = tmp_path / "patterns.csv"
    assert (
        flag_pennant.main(
            [
                "--market",
                "kr",
                "--timeframe",
                "1d",
                "--state",
                "forming",
                "--out",
                str(path),
            ]
        )
        == 0
    )

    patterns = pl.read_csv(path)
    assert patterns["kind"].to_list() == ["pennant"]
    assert patterns["direction"].to_list() == ["bearish"]
    assert patterns["state"].to_list() == ["forming"]

    output = capsys.readouterr()
    assert output.err == ""
    stats = pl.read_csv(output.out.encode())
    assert stats.height == 4
    row = stats.filter(pl.col("completed_patterns") == 1).row(0, named=True)
    assert (row["kind"], row["direction"]) == ("flag", "bullish")
    assert row["positive_return_20_share"] == 1
    assert row["median_return_20"] == pytest.approx(15 / 120)
    assert row["baseline_median_return_20"] == pytest.approx(7.5 / 120)
    assert row["excess_median_return_20"] == pytest.approx(7.5 / 120)
    assert row["pullback_rate"] == 1
    assert row["target_before_opposite_stop_rate"] == 1
    assert row["target_before_midpoint_stop_rate"] == 0
    assert row["median_bars_to_target"] == 1
    assert row["median_reward_risk_opposite"] == pytest.approx(18 / 11)
    assert row["median_reward_risk_midpoint"] == pytest.approx(18 / 7.5)


def test_pole_threshold_retracement_and_consolidation_deadline():
    bars = _bars("flag", follow=0).with_row_index("i")
    noisy_history = bars.with_columns(
        pl.when(pl.col("i") <= 21)
        .then(pl.col("close") + 4)
        .otherwise(pl.col("high"))
        .alias("high"),
        pl.when(pl.col("i") <= 21)
        .then(pl.col("close") - 4)
        .otherwise(pl.col("low"))
        .alias("low"),
    )
    assert flag_pennant.detect_patterns(noisy_history).is_empty()
    rejected = flag_pennant.detect_patterns(noisy_history, include_rejected=True)
    assert rejected["state"].to_list() == ["rejected_weak_pole"]

    too_deep = bars.with_columns(
        pl.when(pl.col("i") == 31)
        .then(109)
        .when(pl.col("i") == 32)
        .then(108)
        .otherwise(pl.col("low"))
        .alias("low"),
    )
    assert flag_pennant.detect_patterns(too_deep).is_empty()

    inside = bars.slice(32, 1).with_columns(
        pl.lit(_time(33)).alias("time"),
        pl.lit(117, dtype=pl.Int64).alias("high"),
        pl.lit(109, dtype=pl.Int64).alias("low"),
    )
    breakout = bars.tail(1)
    delayed = pl.concat(
        [
            bars.head(33),
            inside,
            breakout.with_columns(pl.lit(_time(34)).alias("time")),
        ]
    )
    assert flag_pennant.detect_patterns(delayed)["consolidation_bars"].to_list() == [3]
    expired = pl.concat(
        [
            delayed.head(34),
            inside.with_columns(pl.lit(_time(34)).alias("time")),
            breakout.with_columns(pl.lit(_time(35)).alias("time")),
        ]
    )
    assert flag_pennant.detect_patterns(expired).is_empty()
