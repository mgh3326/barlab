from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.confluence.outcomes import label_outcomes

START = datetime(2024, 1, 1, tzinfo=UTC)


def bars(rows):
    return pl.DataFrame(
        [
            {
                "symbol": "X",
                "time": START + timedelta(hours=i),
                "open": o,
                "high": h,
                "low": low,
                "close": c,
            }
            for i, (o, h, low, c) in enumerate(rows)
        ],
        schema={
            "symbol": pl.String,
            "time": pl.Datetime("us", "UTC"),
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
        },
    )


def event(direction="bull", invalidation=90.0, available_at=START):
    return pl.DataFrame(
        [
            {
                "symbol": "X",
                "tf": "1h",
                "direction": direction,
                "invalidation": invalidation,
                "available_at": available_at,
            }
        ]
    )


@pytest.mark.parametrize(
    "direction,stop,rows,reason,net,t1,t2",
    [
        ("bull", 90, [(100, 120, 90, 110)], "stop", -1.025, False, False),
        ("bear", 110, [(100, 110, 80, 90)], "stop", -1.025, False, False),
        (
            "bull",
            90,
            [(100, 105, 95, 100), (85, 95, 80, 90)],
            "stop",
            -1.525,
            False,
            False,
        ),
        (
            "bear",
            110,
            [(100, 105, 95, 100), (115, 120, 105, 110)],
            "stop",
            -1.525,
            False,
            False,
        ),
        (
            "bull",
            90,
            [(100, 110, 95, 108), (100, 120, 99, 115)],
            "break_even",
            0.475,
            True,
            False,
        ),
        (
            "bear",
            110,
            [(100, 105, 90, 92), (100, 101, 80, 85)],
            "break_even",
            0.475,
            True,
            False,
        ),
        (
            "bull",
            90,
            [(100, 110, 95, 108), (95, 105, 94, 100)],
            "break_even",
            0.225,
            True,
            False,
        ),
        (
            "bear",
            110,
            [(100, 105, 90, 92), (105, 106, 95, 100)],
            "break_even",
            0.225,
            True,
            False,
        ),
        ("bull", 90, [(100, 120, 95, 115)], "target2", 1.475, True, True),
        ("bull", 90, [(100, 105, 95, 101)] * 48, "deadline", 0.075, False, False),
    ],
)
def test_trade_outcomes(direction, stop, rows, reason, net, t1, t2):
    result = label_outcomes(event(direction, stop), {"1h": bars(rows)}).row(
        0, named=True
    )
    assert result["outcome_status"] == "closed"
    assert result["exit_reason"] == reason
    assert result["net_r"] == pytest.approx(net)
    assert result["t1_hit"] is t1
    assert result["t2_hit"] is t2


@pytest.mark.parametrize("stop,status", [(100, "invalid_risk"), (99.95, "tiny_risk")])
def test_risk_skips(stop, status):
    result = label_outcomes(
        event(invalidation=stop), {"1h": bars([(100, 101, 99, 100)])}
    )
    assert result["outcome_status"].to_list() == [status]
    assert result["net_r"].to_list() == [None]


def test_entry_never_precedes_availability_and_missing_bars_are_unknown():
    data = bars([(100, 101, 99, 100)] * 3)
    result = label_outcomes(
        event(available_at=START + timedelta(minutes=1)), {"1h": data}
    )
    assert result["entry_at"][0] == START + timedelta(hours=1)
    assert result["entry_at"][0] >= result["available_at"][0]
    assert result["outcome_status"][0] == "incomplete_window"
    data = bars([(100, 101, 99, 100)] * 3).filter(
        pl.col("time") != START + timedelta(hours=1)
    )
    result = label_outcomes(event(), {"1h": data})
    assert result["outcome_status"][0] == "missing_bar"
    assert result["net_r"][0] is None


def test_risk_exactly_at_minimum_is_not_skipped():
    result = label_outcomes(
        event(invalidation=99.9), {"1h": bars([(100, 100.21, 99.95, 100.2)])}
    )
    assert result["outcome_status"][0] == "closed"


@pytest.mark.parametrize(
    "tf,available,offset", [("1h", START, 1), ("4h", START + timedelta(hours=1), 8)]
)
def test_missing_scheduled_entry_bar_is_not_delayed_to_a_later_bar(
    tf, available, offset
):
    data = bars([(100, 120, 95, 110)]).with_columns(
        pl.col("time") + timedelta(hours=offset)
    )
    selected = event(available_at=available).with_columns(pl.lit(tf).alias("tf"))
    result = label_outcomes(selected, {tf: data}).row(0, named=True)
    assert result["outcome_status"] == "missing_bar"
    assert result["entry_at"] is None
    assert result["net_r"] is None
