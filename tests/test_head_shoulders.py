from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.patterns import head_shoulders

_START = datetime(2024, 1, 1, tzinfo=UTC)


def _time(index):
    return _START + timedelta(days=index)


def _bars(*, inverse=False, near_miss=False, trend=True):
    prior = range(70, 92) if trend else [91] * 22
    prices = [(close + 1, close - 1, close) for close in prior]
    prices += [
        (105, 97, 101),
        (100, 90, 95),
        (120, 99, 109),
        (102, 94, 97),
        (110 if near_miss else 106, 98, 103),
        (104, 93, 99),  # right shoulder confirmed, wick below neckline
        (101, 95, 97),  # first close below the projected neckline (100)
        (107, 68, 80),  # touches the neckline, target and shoulder stop
        *([(73, 71, 72)] * 19),
    ]
    if inverse:
        prices = [(200 - low, 200 - high, 200 - close) for high, low, close in prices]
    return pl.DataFrame(
        [
            {
                "symbol": "INVERSE" if inverse else "TOP",
                "time": _time(index),
                "open": close,
                "high": high,
                "low": low,
                "close": close,
                "volume": 0.0,
                "value": 0.0,
            }
            for index, (high, low, close) in enumerate(prices)
        ]
    )


@pytest.mark.parametrize(
    "inverse, kind, direction",
    [(False, "top", "bearish"), (True, "bottom", "bullish")],
)
def test_sloping_neckline_geometry_and_outcomes(inverse, kind, direction):
    bars = _bars(inverse=inverse)
    assert head_shoulders.detect_patterns(bars.head(27)).is_empty()
    forming = head_shoulders.detect_patterns(bars.head(28)).row(0, named=True)
    assert forming["state"] == "forming"
    assert forming["decision_date"] == _time(27)
    assert forming["breakout_date"] is None
    assert forming["target"] is None

    prefix = head_shoulders.detect_patterns(bars.head(29)).row(0, named=True)
    assert prefix["pullback"] is None
    assert prefix["target_before_head_stop"] is None
    assert prefix["forward_return_20"] is None

    run = head_shoulders.detect_patterns_detailed(bars)
    assert run.patterns.height == 1
    row = run.patterns.row(0, named=True)
    assert (row["kind"], row["direction"], row["state"]) == (
        kind,
        direction,
        "completed",
    )
    for name, index, price in (
        ("left_shoulder", 22, 105),
        ("left_neck", 23, 90),
        ("head", 24, 120),
        ("right_neck", 25, 94),
        ("right_shoulder", 26, 106),
    ):
        assert row[f"{name}_date"] == _time(index)
        assert row[f"{name}_price"] == (200 - price if inverse else price)
    assert row["breakout_date"] == _time(28)
    assert row["breakout_close"] == (103 if inverse else 97)
    assert row["neckline_at_decision"] == 100
    assert row["height"] == 28
    assert row["target"] == (131 if inverse else 69)
    assert row["head_stop"] == (80 if inverse else 120)
    assert row["shoulder_stop"] == (94 if inverse else 106)
    assert row["target_before_head_stop"] is True
    assert row["target_before_shoulder_stop"] is False
    assert row["pullback"] is True
    assert row["bars_to_target"] == 1
    forward = 25 / row["breakout_close"]
    assert row["forward_return_20"] == pytest.approx(forward)

    summary = head_shoulders.summarize_patterns(run, market="kr", timeframe="1d")
    stats = summary.filter(pl.col("kind") == kind).row(0, named=True)
    assert stats["completed_patterns"] == 1
    assert stats["positive_return_20_share"] == 1
    assert stats["median_return_20"] == pytest.approx(forward)
    assert stats["baseline_median_return_20"] == pytest.approx(forward)
    assert stats["excess_median_return_20"] == pytest.approx(0)
    assert stats["pullback_rate"] == 1
    assert stats["target_before_head_stop_rate"] == 1
    assert stats["target_before_shoulder_stop_rate"] == 0
    assert stats["median_bars_to_target"] == 1
    assert stats["median_head_reward_risk"] == pytest.approx(28 / 23)
    assert stats["median_shoulder_reward_risk"] == pytest.approx(28 / 9)
    assert summary.filter(pl.col("kind") != kind)["completed_patterns"].item() == 0


@pytest.mark.parametrize("inverse", [False, True])
def test_near_miss_and_missing_prior_trend(inverse):
    near_miss = _bars(inverse=inverse, near_miss=True)
    assert head_shoulders.detect_patterns(near_miss, include_rejected=True).is_empty()
    no_trend = _bars(inverse=inverse, trend=False)
    assert head_shoulders.detect_patterns(no_trend).is_empty()
    rejected = head_shoulders.detect_patterns(no_trend, include_rejected=True)
    assert rejected["state"].to_list() == ["rejected_no_prior_trend"]
    assert head_shoulders.detect_patterns(
        _bars(inverse=inverse), min_average_value=1
    ).is_empty()


def test_cli_selects_forming_and_emits_summary(monkeypatch, capsys):
    async def load_bars(market, timeframe, since):
        assert (market, timeframe, since) == ("kr", "1d", None)
        return pl.concat([_bars().head(28), _bars(inverse=True)])

    monkeypatch.setattr(head_shoulders, "load_bars", load_bars)
    assert (
        head_shoulders.main(
            ["--market", "kr", "--timeframe", "1d", "--state", "forming"]
        )
        == 0
    )
    output = capsys.readouterr()
    assert pl.read_csv(output.out.encode())["kind"].to_list() == ["top"]
    summary = pl.read_csv(output.err.encode())
    assert summary["completed_patterns"].to_list() == [0, 1]
