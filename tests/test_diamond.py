from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.patterns import diamond

_START = datetime(2024, 1, 1, tzinfo=UTC)


def _time(index):
    return _START + timedelta(days=index)


def _bars(
    symbol="TOP",
    *,
    bottom=False,
    trend=True,
    contract=True,
    follow=20,
):
    prior = [70 + index for index in range(22)] if trend else [91] * 22
    prices = [(close + 1, close - 1, close) for close in prior]
    prices += [
        (104, 96, 100),  # upper-left
        (102, 92, 97),  # lower-left
        (120, 96, 104),  # upper apex
        (105, 80, 92),  # lower apex
        (116 if contract else 124, 96, 102),  # upper-right
        (106, 84 if contract else 76, 94),  # lower-right
        (107, 85, 94),  # wick crosses the lower-right line
        (92, 83, 86),  # close crosses at 88
    ]
    # This bar touches the projected boundary and reaches the target and
    # swing stop. It stays clear of the apex stop.
    prices += ([(107, 45, 65)] + [(61, 59, 60)] * 19)[:follow]
    if bottom:
        prices = [(200 - low, 200 - high, 200 - close) for high, low, close in prices]
    return pl.DataFrame(
        [
            {
                "symbol": symbol,
                "time": _time(i),
                "open": close,
                "high": high,
                "low": low,
                "close": close,
                "volume": 0.0,
                "value": 0.0,
            }
            for i, (high, low, close) in enumerate(prices)
        ]
    )


@pytest.mark.parametrize(
    "bottom, kind, direction, close, target, apex_stop, swing_stop, forward",
    [
        (False, "top", "bearish", 86, 46, 120, 107, 26 / 86),
        (True, "bottom", "bullish", 114, 154, 80, 93, 26 / 114),
    ],
)
def test_diamond_geometry_and_outcomes(
    bottom,
    kind,
    direction,
    close,
    target,
    apex_stop,
    swing_stop,
    forward,
):
    bars = _bars(bottom=bottom)
    assert diamond.detect_patterns(bars.head(29)).is_empty()
    prefix = diamond.detect_patterns(bars.head(30)).row(0, named=True)
    assert prefix["forward_return_20"] is None
    assert prefix["pullback"] is None
    assert prefix["target_before_apex_stop"] is None
    assert prefix["target_before_swing_stop"] is None

    patterns = diamond.detect_patterns(bars)
    assert patterns.height == 1
    row = patterns.row(0, named=True)
    upper = [(22, 104), (24, 120), (26, 116)]
    lower = [(23, 92), (25, 80), (27, 84)]
    if bottom:
        upper, lower = (
            [(i, 200 - price) for i, price in lower],
            [(i, 200 - price) for i, price in upper],
        )
    for side, anchors in (("upper", upper), ("lower", lower)):
        for label, (index, price) in zip(
            ("left", "apex", "right"), anchors, strict=True
        ):
            assert row[f"{side}_{label}_date"] == _time(index)
            assert row[f"{side}_{label}_price"] == price
    assert row["kind"] == kind
    assert row["direction"] == direction
    assert row["breakout_date"] == _time(29)
    assert row["breakout_close"] == close
    assert row["height"] == 40
    assert row["height_pct"] == pytest.approx(4000 / close)
    assert row["target"] == target
    assert row["apex_stop"] == apex_stop
    assert row["swing_stop"] == swing_stop
    assert row["forward_return_20"] == pytest.approx(forward)
    assert row["target_before_apex_stop"] is True
    assert row["target_before_swing_stop"] is False
    assert row["pullback"] is True


def test_only_contracted_geometry_with_prior_trend_is_a_diamond():
    assert diamond.detect_patterns(_bars(trend=False, contract=False)).is_empty()
    assert diamond.detect_patterns(_bars(contract=False)).is_empty()
    assert diamond.detect_patterns(_bars(trend=False)).is_empty()
    rejected = diamond.detect_patterns(_bars(trend=False), include_rejected=True)
    assert rejected["state"].to_list() == ["rejected_no_prior_trend"]
    assert diamond.detect_patterns(_bars(), min_average_value=1).is_empty()


def test_cli_reports_same_period_baseline_and_market_summary(
    monkeypatch, tmp_path, capsys
):
    top = _bars()
    peer = top.with_columns(
        pl.lit("PEER").alias("symbol"),
        *(
            pl.lit(100, dtype=pl.Int64).alias(column)
            for column in ("open", "high", "low", "close")
        ),
    )

    async def load_bars(market, timeframe, since):
        assert (market, timeframe, since) == ("kr", "1d", None)
        return pl.concat([top, peer])

    monkeypatch.setattr(diamond, "load_bars", load_bars)
    path = tmp_path / "diamonds.csv"
    assert (
        diamond.main(
            [
                "--market",
                "kr",
                "--timeframe",
                "1d",
                "--state",
                "completed",
                "--out",
                str(path),
            ]
        )
        == 0
    )
    pattern = pl.read_csv(path).row(0, named=True)
    output = capsys.readouterr()
    summary = pl.read_csv(output.out.encode()).row(0, named=True)
    assert pattern["baseline_return_20"] == pytest.approx(13 / 86)
    assert pattern["excess_return_20"] == pytest.approx(13 / 86)
    assert summary["market"] == "kr"
    assert summary["completed_patterns"] == 1
    assert summary["pullback_rate"] == 1
    assert summary["target_before_apex_stop_rate"] == 1
    assert summary["target_before_swing_stop_rate"] == 0
    assert summary["median_return_20"] == pytest.approx(26 / 86)
    assert summary["excess_median_return_20"] == pytest.approx(13 / 86)
    assert output.err == ""
