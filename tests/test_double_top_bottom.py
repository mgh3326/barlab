import argparse
import asyncio
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.patterns.double_top_bottom import (
    detect_patterns,
    detect_patterns_detailed,
    summarize_patterns,
)

_SWINGS = {
    "adam": [
        109,
        108,
        107,
        106,
        105,
        104,
        103,
        101,
        100,
        101,
        103,
        104,
        105,
        106,
        107,
        108,
        109,
    ],
    "eve": [
        109,
        107,
        105,
        103,
        102,
        101,
        100.5,
        100,
        100.5,
        101,
        102,
        103,
        105,
        107,
        109,
    ],
    "ambiguous": [109, 107, 105, 103, 102, 101, 100, 101, 102, 103, 105, 107, 109],
}


def _ohlc(lows):
    return [(low + 0.5, low + 1, low, low + 0.5) for low in lows]


def _bars(
    left="adam",
    right="eve",
    *,
    top=False,
    prior=True,
    right_offset=0,
    breakout=True,
    followup=None,
):
    before = [150 - 1.6 * n for n in range(24)]
    if not prior:
        before = [113] * len(before)
    values = _ohlc(
        before + _SWINGS[left] + [110] + [low + right_offset for low in _SWINGS[right]]
    )
    if breakout:
        values += [(110, 113, 109, 112)]
        values += (
            followup
            if followup is not None
            else [
                (112, 114, 110, 113),
                (113, 118, 112, 117),
                (117, 123, 116, 122),
                *_ohlc([122] * 22),
            ]
        )
    if top:
        values = [
            (240 - opening, 240 - low, 240 - high, 240 - close)
            for opening, high, low, close in values
        ]
    start = datetime(2024, 1, 1, tzinfo=UTC)
    return pl.DataFrame(
        [
            ("X", start + timedelta(days=i), opening, high, low, close, 1, 1000)
            for i, (opening, high, low, close) in enumerate(values)
        ],
        schema=["symbol", "time", "open", "high", "low", "close", "volume", "value"],
        orient="row",
    )


@pytest.mark.parametrize("top", [False, True])
@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("adam", "adam"),
        ("adam", "eve"),
        ("eve", "adam"),
        ("eve", "eve"),
        ("adam", "ambiguous"),
    ],
)
def test_combinations_and_entries(top, left, right):
    bars = _bars(left, right, top=top)
    run = detect_patterns_detailed(bars, round_trip_cost=0.004)
    a, b = run.patterns.filter(pl.col("state") == "completed").to_dicts()
    for row in a, b:
        mirror = (lambda price: 240 - price) if top else (lambda price: price)
        assert row["kind"] == ("top" if top else "bottom")
        assert row["left_shape"] == left
        assert row["right_shape"] == right
        assert row["combination"] == (
            "ambiguous" if right == "ambiguous" else f"{left}_{right}"
        )
        assert row["height"] == 11
        assert row["neckline"] == mirror(111)
        assert row["minimum_target"] == mirror(116.5)
        assert row["maximum_target"] == mirror(122)
        assert (
            (row["stop"] > row["right_price"])
            if top
            else (row["stop"] < row["right_price"])
        )
        assert row["breakout_close"] == mirror(112)
        assert row["filled"] is True
        assert row["entry_date"] == row["breakout_date"] + timedelta(days=1)
        assert row["entry_price"] == mirror(112 if row["entry_style"] == "a" else 111)
        assert row["minimum_before_stop"] is True
        assert row["maximum_before_stop"] is True
        assert row["pullback"] is True
        sign = -1 if top else 1
        risk = sign * (row["entry_price"] - row["stop"])
        gross = sign * (mirror(119.25) - row["entry_price"])
        assert row["net_r"] == pytest.approx(
            (gross - 0.004 * row["entry_price"]) / risk
        )
        assert row["forward_return_20"] == pytest.approx(
            sign * (mirror(122.5) / row["entry_price"] - 1)
        )
        assert row["baseline_return_20"] == pytest.approx(
            sign * (mirror(122.5) / mirror(113) - 1)
        )
        assert row["excess_return_20"] == pytest.approx(
            row["forward_return_20"] - row["baseline_return_20"]
        )
    assert (a["entry_style"], b["entry_style"]) == ("a", "b")
    summary = summarize_patterns(run, market="kr", timeframe="1d")
    assert summary.height == 10
    group = summary.filter(pl.col("combination") == b["combination"]).sort(
        "entry_style"
    )
    assert group["completed_patterns"].to_list() == [1, 1]
    assert group["fill_rate"].to_list() == [1, 1]
    assert group["minimum_before_stop_rate"].to_list() == [1, 1]
    assert group["maximum_before_stop_rate"].to_list() == [1, 1]
    assert group["pullback_rate"].to_list() == [1, 1]
    assert group["expectancy_r"].to_list() == [a["net_r"], b["net_r"]]


@pytest.mark.parametrize("top", [False, True])
def test_no_prior_trend_is_rejected(top):
    bars = _bars(prior=False, top=top)
    assert detect_patterns(bars).is_empty()
    row = detect_patterns(bars, include_rejected=True).row(0, named=True)
    assert row["state"] == "rejected_no_prior_trend"
    assert row["entry_style"] is None


@pytest.mark.parametrize("offset", [-2, 1])
def test_unequal_lows_use_deeper_low_for_height_and_right_low_for_stop(offset):
    row = detect_patterns(_bars(right_offset=offset)).row(0, named=True)
    assert row["left_price"] == 100
    assert row["right_price"] == 100 + offset
    assert row["height"] == 111 - min(100, 100 + offset)
    assert row["stop"] == pytest.approx(100 + offset)
    assert row["stop"] < row["right_price"]


def test_outside_rim_tolerance_is_not_a_pair():
    assert detect_patterns(_bars(right_offset=-6)).is_empty()


def test_candidate_requires_close_beyond_neckline():
    bars = _bars(breakout=False)
    for close in (110.5, 111):
        wick = bars.tail(1).with_columns(
            pl.col("time") + timedelta(days=1),
            pl.lit(114.0).alias("high"),
            pl.lit(float(close)).alias("close"),
        )
        row = detect_patterns(pl.concat([bars, wick])).row(0, named=True)
        assert row["state"] == "forming"
        assert row["breakout_date"] is None
        assert row["filled"] is None


@pytest.mark.parametrize(("delay", "filled"), [(9, True), (10, False)])
def test_retest_requires_trade_through_within_ten_bars(delay, filled):
    touch = (113, 114, 111, 113)
    cross = (113, 114, 110, 113)
    bars = _bars(followup=[touch] * delay + [cross] + [touch] * 22)
    run = detect_patterns_detailed(bars)
    row = run.patterns.filter(pl.col("entry_style") == "b").row(0, named=True)
    assert row["filled"] is filled
    assert row["pullback"] is True
    if filled:
        assert row["entry_date"] - row["breakout_date"] == timedelta(days=10)
    else:
        assert row["entry_date"] is None
        assert row["net_r"] is None
    summary = summarize_patterns(run, market="kr", timeframe="1d")
    assert summary.filter(
        (pl.col("entry_style") == "b") & (pl.col("combination") == "adam_eve")
    )["fill_rate"].item() == float(filled)


def test_managed_stop_moves_to_entry_after_minimum():
    bars = _bars(
        followup=[
            (112, 114, 110, 113),
            (113, 118, 112, 117),
            (117, 119, 111, 116),
            (116, 123, 115, 122),
        ]
    )
    a, b = detect_patterns(bars, round_trip_cost=0).to_dicts()
    assert a["net_r"] == pytest.approx(0.5 * (116.5 - 112) / 12)
    assert b["net_r"] == pytest.approx(0.5 * (116.5 - 111) / 11)
    assert a["maximum_before_stop"] is True
    assert b["forward_return_20"] is None


def test_stop_wins_when_bar_also_hits_both_targets():
    bars = _bars(followup=[(112, 123, 99, 113)])
    a, b = detect_patterns(bars, round_trip_cost=0).to_dicts()
    for row in a, b:
        assert row["filled"] is True
        assert row["minimum_before_stop"] is False
        assert row["maximum_before_stop"] is False
        assert row["net_r"] == pytest.approx(-1)


def test_incomplete_retest_window_is_excluded_from_fill_rate():
    run = detect_patterns_detailed(_bars(followup=_ohlc([112] * 3)))
    row = run.patterns.filter(pl.col("entry_style") == "b").row(0, named=True)
    assert row["filled"] is None
    assert row["forward_return_20_reason"] == "incomplete_fill_window"


def test_cli_writes_completed_patterns_and_grouped_summary(
    monkeypatch, tmp_path, capsys
):
    from barlab.patterns import double_top_bottom

    async def load(market, timeframe, since):
        assert (market, timeframe, since) == ("kr", "1d", None)
        return _bars()

    monkeypatch.setattr(double_top_bottom, "load_bars", load)
    output = tmp_path / "patterns.csv"
    assert (
        double_top_bottom.main(
            [
                "--market",
                "kr",
                "--timeframe",
                "1d",
                "--state",
                "completed",
                "--out",
                str(output),
            ]
        )
        == 0
    )
    assert pl.read_csv(output)["entry_style"].to_list() == ["a", "b"]
    from io import StringIO

    summary = pl.read_csv(StringIO(capsys.readouterr().out))
    assert summary.height == 10
    assert summary["completed_patterns"].sum() == 2


def test_intraday_cli_routes_through_shared_chart_loader(monkeypatch):
    from types import SimpleNamespace

    from barlab.patterns import double_top_bottom

    calls = []

    async def load_pattern_bars(
        market, timeframe, since, *, symbols, top_n, daily_loader
    ):
        calls.append((market, timeframe, since, symbols, top_n, daily_loader))
        return pl.DataFrame()

    monkeypatch.setattr(double_top_bottom, "load_pattern_bars", load_pattern_bars)
    monkeypatch.setattr(
        double_top_bottom,
        "detect_patterns_detailed",
        lambda *_args, **_kwargs: SimpleNamespace(patterns=pl.DataFrame()),
    )
    monkeypatch.setattr(
        double_top_bottom,
        "summarize_patterns",
        lambda *_args, **_kwargs: pl.DataFrame(),
    )
    monkeypatch.setattr(double_top_bottom, "_write_csv", lambda *_args: None)
    args = argparse.Namespace(
        market="upbit",
        timeframe="4h",
        since=None,
        symbols=("KRW-BTC",),
        top_n=None,
        liquidity_floor=0,
        include_rejected=False,
        round_trip_cost=0.0,
        state="all",
        out=None,
    )

    assert asyncio.run(double_top_bottom.run(args)) == 0
    assert len(calls) == 1
    assert calls[0][0:5] == ("upbit", "4h", None, ("KRW-BTC",), None)


def test_next_open_beyond_maximum_exits_at_entry():
    bars = _bars(followup=[(125, 126, 99, 113)])
    a = detect_patterns(bars, round_trip_cost=0).filter(pl.col("entry_style") == "a")
    assert a["entry_price"].item() == 125
    assert a["minimum_before_stop"].item() is True
    assert a["maximum_before_stop"].item() is True
    assert a["net_r"].item() == 0


def test_cli_calibrates_once_per_completed_pair(monkeypatch, tmp_path, capsys):
    from io import StringIO

    from barlab.patterns import double_top_bottom

    bars = pl.concat(
        [
            _bars("adam", "adam"),
            _bars("adam", "ambiguous").with_columns(pl.lit("Y").alias("symbol")),
            _bars("eve", "adam", top=True).with_columns(pl.lit("Z").alias("symbol")),
            _bars("eve", "eve", breakout=False).with_columns(
                pl.lit("forming").alias("symbol")
            ),
        ]
    )

    async def load(market, timeframe, since, *, symbols, top_n, daily_loader):
        assert (market, timeframe, since) == ("upbit", "4h", None)
        assert symbols == ("X", "Y", "Z", "forming")
        assert top_n is None
        return bars

    monkeypatch.setattr(double_top_bottom, "load_pattern_bars", load)
    output = tmp_path / "patterns.csv"
    assert (
        double_top_bottom.main(
            [
                "--market",
                "upbit",
                "--timeframe",
                "4h",
                "--symbols",
                "X,Y,Z,forming",
                "--out",
                str(output),
            ]
        )
        == 0
    )
    all_patterns = pl.read_csv(output)
    assert all_patterns.filter(pl.col("state") == "forming").height == 1
    patterns = all_patterns.filter(pl.col("state") == "completed")
    assert patterns["symbol"].to_list() == ["X", "X", "Y", "Y", "Z", "Z"]
    assert patterns["combination"].to_list() == [
        "adam_adam",
        "adam_adam",
        "adam_eve",
        "adam_eve",
        "eve_adam",
        "eve_adam",
    ]
    assert patterns["right_near_count"].to_list() == [3, 3, 5, 5, 3, 3]
    assert patterns["right_near_share"].to_list() == pytest.approx(
        [3 / 17, 3 / 17, 5 / 13, 5 / 13, 3 / 17, 3 / 17]
    )
    summary = pl.read_csv(StringIO(capsys.readouterr().out))
    assert summary["market"].unique().item() == "upbit"
    assert summary["timeframe"].unique().item() == "4h"
    assert summary["adam_share_cut"].to_list() == pytest.approx([3 / 17] * 10)
    assert summary["eve_share_cut"].to_list() == pytest.approx(
        [(2 * 3 / 17 + 5 / 13) / 3] * 10
    )


@pytest.mark.parametrize("top", [False, True])
@pytest.mark.parametrize(("opening", "shift"), [(100, 0), (100.25, 40)])
def test_tiny_risk_is_excluded_per_entry_style(top, opening, shift):
    bars = _bars(
        top=top,
        followup=[(opening, 114, 99, 113), *_ohlc([112] * 22)],
    ).with_columns(pl.col("open", "high", "low", "close") + shift)
    run = detect_patterns_detailed(bars)
    a, b = run.patterns.to_dicts()
    assert a["filled"] and b["filled"]
    assert a["forward_return_20"] is not None
    assert a["excluded_tiny_risk"] is True
    assert a["net_r"] is None
    assert b["excluded_tiny_risk"] is False
    assert b["net_r"] is not None

    summary = summarize_patterns(run, market="kr", timeframe="1d")
    group = summary.filter(pl.col("combination") == "adam_eve")
    assert group["entry_style"].to_list() == ["a", "b"]
    assert group["completed_patterns"].to_list() == [1, 1]
    assert group["r_samples"].to_list() == [0, 1]
    assert group["excluded_tiny_risk"].to_list() == [1, 0]
    assert group["expectancy_r"].to_list() == [None, b["net_r"]]
    assert summary["excluded_tiny_risk"].sum() == 1


def test_middle_tercile_keeps_swing_ambiguous():
    bars = pl.concat(
        [
            _bars("adam", "adam"),
            _bars("ambiguous", "eve").with_columns(pl.lit("Y").alias("symbol")),
            _bars("eve", "ambiguous", top=True).with_columns(
                pl.lit("Z").alias("symbol")
            ),
        ]
    )
    patterns = detect_patterns(bars).filter(pl.col("entry_style") == "a")
    assert patterns["left_shape"].to_list() == ["adam", "ambiguous", "eve"]
    assert patterns["right_shape"].to_list() == ["adam", "eve", "ambiguous"]
    assert patterns["combination"].to_list() == [
        "adam_adam",
        "ambiguous",
        "ambiguous",
    ]
