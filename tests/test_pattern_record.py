from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from barlab.patterns import record


def _bars(count: int = 6) -> pl.DataFrame:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return pl.DataFrame(
        {
            "symbol": ["ABC"] * count,
            "time": [start + timedelta(days=index) for index in range(count)],
            "open": [100.0] * count,
            "high": [101.0] * count,
            "low": [99.0] * count,
            "close": [100.0] * count,
            "volume": [1.0] * count,
            "value": [100.0] * count,
        }
    )


def _diamond_row(state: str, breakout: datetime | None) -> dict:
    return {
        "symbol": "ABC",
        "kind": "top",
        "state": state,
        "direction": "bearish",
        "decision_date": datetime(2026, 1, 6, tzinfo=UTC),
        "breakout_date": breakout,
        "breakout_close": 100.0 if breakout else None,
        "height": 20.0,
        "target": 80.0 if breakout else None,
        "apex_stop": 120.0,
        "swing_stop": 110.0,
        "upper_left_date": datetime(2026, 1, 1, tzinfo=UTC),
        "upper_left_price": 120.0,
        "target_before_apex_stop": False,
        "target_before_swing_stop": True,
        "forward_return_20": 0.1,
        "baseline_return_20": 0.02,
    }


def test_events_include_forming_and_breakouts_in_last_five_bars_only() -> None:
    bars = _bars()
    times = bars.get_column("time").to_list()
    forming = record._event(
        "diamond", _diamond_row("forming", None), bars, market="kr", timeframe="1d"
    )
    recent = record._event(
        "diamond",
        _diamond_row("completed", times[2]),
        bars,
        market="kr",
        timeframe="1d",
    )
    old = record._event(
        "diamond",
        _diamond_row("completed", times[0]),
        bars,
        market="kr",
        timeframe="1d",
    )

    assert forming is not None
    assert (forming["kind"], forming["direction"], forming["state"]) == (
        "diamond_top",
        "down",
        "forming",
    )
    assert forming["breakout_at"] is None
    assert recent is not None and recent["state"] == "broke_down"
    assert recent["start_at"] == times[0]
    assert old is None


def test_statistics_calculate_rr_cost_and_expectancy_in_r() -> None:
    rows = [
        {
            "module": "diamond",
            "row": _diamond_row("completed", datetime(2026, 1, 1, tzinfo=UTC)),
        }
    ]
    stat = next(
        row
        for row in record._stat_rows(rows, market="kr", timeframe="1d")
        if row["kind"] == "diamond_top" and row["direction"] == "down"
    )

    assert stat["sample_count"] == 1
    assert stat["target_before_tight_stop_rate"] == 1.0
    assert stat["target_before_wide_stop_rate"] == 0.0
    assert stat["median_planned_rr_tight"] == pytest.approx(2.0)
    assert stat["median_planned_rr_wide"] == pytest.approx(1.0)
    assert stat["cost_bps"] == 25
    assert stat["expectancy_r_tight"] == pytest.approx(1.975)
    assert stat["expectancy_r_wide"] == pytest.approx(-1.0125)


def test_market_round_trip_costs_are_bps() -> None:
    assert record.COST_BPS == {"kr": 25, "us": 10, "upbit": 15, "binance": 25}


def test_kind_and_direction_mapping_covers_each_detector() -> None:
    assert record.MODULES == (
        record.cup_handle,
        record.diamond,
        record.consolidation,
        record.head_shoulders,
        record.flag_pennant,
    )
    cases = (
        ("cup_handle", {"kind": None, "direction": None}, ("cup_handle", "up")),
        (
            "diamond",
            {"kind": "bottom", "direction": "bullish"},
            ("diamond_bottom", "up"),
        ),
        (
            "head_shoulders",
            {"kind": "top", "direction": "bearish"},
            ("head_shoulders", "down"),
        ),
        (
            "consolidation",
            {"kind": "symmetrical_triangle", "direction": "bullish"},
            ("symmetric_triangle", "up"),
        ),
        (
            "flag_pennant",
            {"kind": "pennant", "direction": "bearish"},
            ("bear_pennant", "down"),
        ),
    )
    for module, row, expected in cases:
        assert record._mapped_kind(module, row) == expected


def test_diamond_breakout_direction_is_independent_from_prior_trend_kind() -> None:
    row = {"kind": "top", "direction": "bullish"}
    assert record._mapped_kind("diamond", row) == ("diamond_top", "up")


def test_consolidation_squeeze_requires_convergence_and_boundary_proximity() -> None:
    bars = _bars()
    decision = bars.get_column("time")[-1]
    row = {
        "symbol": "ABC",
        "kind": "rectangle",
        "state": "forming",
        "decision_date": decision,
        "start_date": bars.get_column("time")[0],
        "height": 10.0,
        "upper_at_start": 110.0,
        "lower_at_start": 100.0,
        "upper_at_decision": 110.0,
        "lower_at_decision": 100.0,
    }

    ordinary = record._event("consolidation", row, bars, market="kr", timeframe="1d")
    squeeze_row = row | {"upper_at_decision": 102.0, "lower_at_decision": 100.0}
    squeeze = record._event(
        "consolidation", squeeze_row, bars, market="kr", timeframe="1d"
    )

    assert ordinary is not None and ordinary["state"] == "forming"
    assert squeeze is not None and squeeze["state"] == "squeeze"


def test_cup_baseline_uses_same_date_market_average() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    times = [start + timedelta(days=index) for index in range(21)]
    bars = pl.DataFrame(
        {
            "symbol": ["UP"] * 21 + ["DOWN"] * 21,
            "time": times + times,
            "open": [100.0] * 42,
            "high": [111.0] * 21 + [101.0] * 21,
            "low": [99.0] * 42,
            "close": [100.0] * 20 + [110.0] + [100.0] * 20 + [90.0],
            "volume": [1.0] * 42,
            "value": [100.0] * 42,
        }
    )
    rows = [
        {
            "state": "completed",
            "breakout_date": start,
            "forward_return_20": 0.1,
        }
    ]

    record._add_cup_baselines(rows, bars)

    assert rows[0]["baseline_return_20"] == pytest.approx(0.0)


def test_wrong_side_consolidation_stop_is_excluded_from_risk_variants() -> None:
    row = {
        "direction": "bullish",
        "breakout_close": 100.0,
        "target": 110.0,
        "line_stop": 95.0,
        "swing_stop": 110.0,
        "line_reward_risk": 2.0,
        "swing_reward_risk": None,
        "target_before_line_stop": True,
        "target_before_swing_stop": False,
    }

    variants = record._stop_variants("consolidation", row)

    assert variants["tight"] == {"stop": 95.0, "risk": 5.0, "hit": 1.0, "rr": 2.0}
    assert variants["wide"] is None


def test_daily_dagu_runs_after_tuesday_to_saturday_settlement() -> None:
    config = Path(
        "deploy/dagu/barlab-chart-patterns/barlab-chart-patterns-1d.yaml"
    ).read_text()
    assert '"CRON_TZ=Asia/Seoul 20 7 * * 2-6"' in config


class _Transaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


class _Writer:
    def __init__(self) -> None:
        self.calls = []

    def transaction(self):
        return _Transaction()

    async def fetchrow(self, sql, *args):
        self.calls.append((sql, args))
        return {"id": 7, "computed_at": datetime(2026, 1, 7, tzinfo=UTC)}

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        return "INSERT 0 1"


def test_write_inserts_one_run_events_and_per_kind_stats_idempotently() -> None:
    import asyncio

    async def scenario():
        bars = _bars()
        detections = [
            {"module": "diamond", "row": _diamond_row("completed", bars["time"][5])}
        ]
        event = record._event(
            "diamond", detections[0]["row"], bars, market="kr", timeframe="1d"
        )
        writer = _Writer()
        result = await record.write(
            writer,
            market="kr",
            timeframe="1d",
            bars=bars,
            detections=detections,
            events=[event],
            counts={"diamond": 1},
        )
        return writer, result

    writer, result = asyncio.run(scenario())
    assert result["run_id"] == 7
    assert result["events_inserted"] == 1
    assert result["stats_inserted"] == len(record.KINDS) * 2
    assert len(writer.calls) == 1 + 1 + len(record.KINDS) * 2
    assert all("ON CONFLICT DO NOTHING" in sql for sql, _args in writer.calls)
    assert writer.calls[1][1][5:8] == ("diamond_top", "down", "broke_down")
