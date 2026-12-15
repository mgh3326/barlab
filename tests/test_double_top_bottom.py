import argparse
import asyncio
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.patterns.double_top_bottom import (
    REJECTION_REASONS,
    detect_patterns,
    detect_patterns_detailed,
    summarize_patterns,
    sweep_patterns,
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


def _custom_bars(lows, *, highs=None):
    highs = [low + 1 for low in lows] if highs is None else highs
    values = [(low + 0.5, high, low, low + 0.5) for low, high in zip(lows, highs)]
    start = datetime(2024, 1, 1, tzinfo=UTC)
    return pl.DataFrame(
        [
            ("X", start + timedelta(days=i), opening, high, low, close, 1, 1000)
            for i, (opening, high, low, close) in enumerate(values)
        ],
        schema=["symbol", "time", "open", "high", "low", "close", "volume", "value"],
        orient="row",
    )


_DECLINE = [150 - 1.6 * n for n in range(24)]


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
    assert detect_patterns(_bars(right_offset=-11)).is_empty()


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
        [1 / 3, 1 / 3, 5 / 9, 5 / 9, 1 / 3, 1 / 3]
    )
    summary = pl.read_csv(StringIO(capsys.readouterr().out))
    assert summary["market"].unique().item() == "upbit"
    assert summary["timeframe"].unique().item() == "4h"
    for reason in REJECTION_REASONS:
        expected = [1 if reason == "no_breakout" else 0] * 10
        assert summary[f"rejected_{reason}"].to_list() == expected
    assert summary["adam_share_cut"].to_list() == pytest.approx([1 / 3] * 10)
    assert summary["eve_share_cut"].to_list() == pytest.approx(
        [(2 * 1 / 3 + 5 / 9) / 3] * 10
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


def test_micro_w_is_rejected_too_small_and_not_summarized(
    monkeypatch, tmp_path, capsys
):
    from io import StringIO

    from barlab.patterns import double_top_bottom

    bars = _custom_bars(_DECLINE + [100, 101, 100, 102, 104, 106, 108, 110, 112])
    assert detect_patterns(bars).is_empty()
    rejected = detect_patterns(bars, include_rejected=True)
    assert rejected["state"].to_list() == ["rejected_too_small"]
    run = detect_patterns_detailed(bars)
    expected = dict.fromkeys(REJECTION_REASONS, 0)
    expected["too_close"] = 1
    assert run.rejection_counts == expected
    summary = summarize_patterns(run, market="kr", timeframe="1d")
    assert summary["completed_patterns"].sum() == 0
    assert summary["rejected_too_close"].to_list() == [1] * 10
    for reason in REJECTION_REASONS:
        if reason != "too_close":
            assert summary[f"rejected_{reason}"].to_list() == [0] * 10

    async def load(market, timeframe, since):
        assert (market, timeframe, since) == ("kr", "1d", None)
        return bars

    monkeypatch.setattr(double_top_bottom, "load_bars", load)
    output = tmp_path / "patterns.csv"
    assert (
        double_top_bottom.main(
            [
                "--market",
                "kr",
                "--timeframe",
                "1d",
                "--out",
                str(output),
            ]
        )
        == 0
    )
    printed = pl.read_csv(StringIO(capsys.readouterr().out))
    assert printed["completed_patterns"].sum() == 0
    assert printed["rejected_too_close"].to_list() == [1] * 10


def test_low_must_be_pivot_within_five_bars():
    lows = _DECLINE + [
        101,
        99,
        102,
        103,
        100,
        102,
        104,
        106,
        108,
        110,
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
        105,
        107,
        109,
    ]
    highs = [low + 1 for low in lows]
    highs[26] = 120
    bars = _custom_bars(lows, highs=highs)
    rejected = detect_patterns(
        bars,
        include_rejected=True,
        min_low_separation=10,
        min_height_atr=2.0,
        rim_tolerance=0.05,
    )
    assert rejected["state"].to_list() == ["rejected_too_small"]
    accepted = detect_patterns(
        bars,
        include_rejected=True,
        pivot_order=2,
        min_low_separation=10,
        min_height_atr=2.0,
        rim_tolerance=0.05,
    )
    assert accepted["state"].to_list() == ["forming"]


def test_lows_must_be_at_least_minimum_separation_bars_apart():
    lows = _DECLINE + [
        100,
        101,
        102,
        103,
        104,
        106,
        104,
        103,
        102,
        101,
        100,
        101,
        103,
        105,
    ]
    bars = _custom_bars(lows)
    assert detect_patterns(bars)["state"].to_list() == ["forming"]
    rejected = detect_patterns(bars, include_rejected=True, min_low_separation=11)
    assert rejected["state"].to_list() == ["rejected_too_small"]


def test_height_must_reach_configured_atr_at_the_right_low():
    lows = _DECLINE + [
        100,
        101,
        102,
        103,
        104,
        106,
        104,
        103,
        102,
        101,
        100,
        101,
        103,
        105,
    ]
    assert detect_patterns(_custom_bars(lows))["state"].to_list() == ["forming"]
    highs = [low + 1 for low in lows]
    highs[22] = 140
    highs[23] = 140
    bars = _custom_bars(lows, highs=highs)
    assert detect_patterns(bars)["state"].to_list() == ["forming"]
    rejected = detect_patterns(
        bars, include_rejected=True, min_height_atr=2.0, rim_tolerance=0.05
    )
    assert rejected["state"].to_list() == ["rejected_too_small"]
    accepted = detect_patterns(
        bars, include_rejected=True, min_height_atr=0.5, rim_tolerance=0.05
    )
    assert accepted["state"].to_list() == ["forming"]


def test_wide_sharp_v_and_rounded_u_land_in_different_terciles():
    bars = pl.concat(
        [
            _bars("adam", "adam"),
            _bars("eve", "eve").with_columns(pl.lit("Y").alias("symbol")),
        ]
    )
    run = detect_patterns_detailed(bars)
    assert sum(run.rejection_counts.values()) == 0
    assert run.adam_share_cut is not None
    assert run.eve_share_cut is not None
    assert run.adam_share_cut < run.eve_share_cut
    completed = run.patterns.filter(pl.col("state") == "completed")
    sharp = completed.filter(pl.col("symbol") == "X").row(0, named=True)
    rounded = completed.filter(pl.col("symbol") == "Y").row(0, named=True)
    assert (sharp["right_date"] - sharp["left_date"]).days >= 10
    assert (rounded["right_date"] - rounded["left_date"]).days >= 10
    assert sharp["left_shape"] == sharp["right_shape"] == "adam"
    assert rounded["left_shape"] == rounded["right_shape"] == "eve"
    assert sharp["left_near_share"] <= run.adam_share_cut
    assert rounded["left_near_share"] >= run.eve_share_cut


@pytest.mark.parametrize(
    ("bars_factory", "kwargs", "reason"),
    [
        (lambda: _bars(right_offset=-2), {"pivot_order": 18}, "no_pivot"),
        (lambda: _bars(), {"min_low_separation": 19}, "too_close"),
        (lambda: _bars(), {"min_height_atr": 10.0}, "too_shallow_atr"),
        (lambda: _bars(right_offset=-6), {"rim_tolerance": 0.05}, "rim_mismatch"),
        (lambda: _bars(prior=False), {}, "no_prior_trend"),
        (lambda: _bars(breakout=False), {}, "no_breakout"),
        (
            lambda: _bars(prior=False, right_offset=-6),
            {"rim_tolerance": 0.05},
            "rim_mismatch",
        ),
    ],
)
def test_rejection_counts_use_first_failed_rule(bars_factory, kwargs, reason):
    run = detect_patterns_detailed(bars_factory(), **kwargs)
    expected = dict.fromkeys(REJECTION_REASONS, 0)
    expected[reason] = 1
    assert run.rejection_counts == expected


def test_sweep_reports_grid_counts_and_style_a_expectancy():
    bars = _bars()
    table = sweep_patterns(bars, market="kr", timeframe="1d")
    assert table.height == 24
    assert table.columns == [
        "market",
        "timeframe",
        "pivot_order",
        "min_low_separation",
        "min_height_atr",
        "rim_tolerance",
        "completed",
        "adam_adam",
        "adam_eve",
        "eve_adam",
        "eve_eve",
        "expectancy_a",
    ]
    row = table.filter(
        (pl.col("pivot_order") == 5)
        & (pl.col("min_low_separation") == 10)
        & (pl.col("min_height_atr") == 2.0)
        & (pl.col("rim_tolerance") == 0.05)
    ).row(0, named=True)
    style_a = (
        detect_patterns(bars).filter(pl.col("entry_style") == "a").row(0, named=True)
    )
    assert row["completed"] == 1
    assert row["adam_adam"] == 0
    assert row["adam_eve"] == 1
    assert row["eve_adam"] == 0
    assert row["eve_eve"] == 0
    assert row["expectancy_a"] == pytest.approx(style_a["net_r"])


def test_cli_sweep_prints_market_timeframe_grid(monkeypatch, capsys):
    from io import StringIO

    from barlab.patterns import double_top_bottom

    async def load(market, timeframe, since):
        assert (market, timeframe, since) == ("kr", "1d", None)
        return _bars()

    monkeypatch.setattr(double_top_bottom, "load_bars", load)
    assert (
        double_top_bottom.main(["--market", "kr", "--timeframe", "1d", "--sweep"]) == 0
    )
    table = pl.read_csv(StringIO(capsys.readouterr().out))
    assert table.height == 24
    assert table["market"].unique().to_list() == ["kr"]
    assert table["timeframe"].unique().to_list() == ["1d"]
    assert table["pivot_order"].unique().sort().to_list() == [3, 5]
    assert table["min_low_separation"].unique().sort().to_list() == [5, 10]
    assert table["min_height_atr"].unique().sort().to_list() == [1.0, 1.5, 2.0]
    assert table["rim_tolerance"].unique().sort().to_list() == [0.05, 0.1]
    assert table["completed"].to_list() == [1] * 24
