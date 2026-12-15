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


def test_daily_dagu_runs_after_weekday_kr_signal_producer() -> None:
    config = Path(
        "deploy/dagu/barlab-chart-patterns/barlab-chart-patterns-1d.yaml"
    ).read_text()
    assert '"CRON_TZ=Asia/Seoul 50 7 * * 1-5"' in config
    assert "--wait-for-kr-signals" in config
    assert "retry_policy:\n      limit: 6\n      interval_sec: 600" in config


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


def _signal_bars(symbol, sign, volume_ratio):
    break_index = 252
    closes = (
        [100.0] * break_index
        + [
            100 + sign * 3,
            100 + sign * 2,
            100 + sign * 1.0,
            100 + sign * 0.5,
            100 - sign * 1,
            100 + sign * 1,
        ]
        + [100 - sign * 15] * 20
    )
    return _bars(len(closes)).with_columns(
        pl.lit(symbol).alias("symbol"),
        pl.Series("open", closes),
        pl.Series("close", closes),
        pl.Series("high", [close + 0.1 for close in closes]),
        pl.Series("low", [close - 0.1 for close in closes]),
        pl.Series("volume", [1.0] * break_index + [volume_ratio] + [200.0] * 25),
    )


def _consolidation_row(bars, symbol, sign):
    close = bars["close"][252]
    return {
        "symbol": symbol,
        "kind": "symmetric_triangle",
        "direction": "bullish" if sign > 0 else "bearish",
        "state": "completed",
        "start_date": bars["time"][240],
        "breakout_date": bars["time"][252],
        "breakout_close": close,
        "upper_at_decision": 100.0 if sign > 0 else 110.0,
        "lower_at_decision": 90.0 if sign > 0 else 100.0,
        "height": 20.0,
        "target": close + 20 * sign,
        "line_stop": 90.0 if sign > 0 else 110.0,
        "swing_stop": 95.0 if sign > 0 else 105.0,
    }


@pytest.mark.parametrize("sign", [1, -1])
def test_signal_transitions_use_actual_boundary_and_entry_bar(sign) -> None:
    bars = _signal_bars("ABC", sign, 1.8)
    row = _consolidation_row(bars, "ABC", sign)
    flags = {bars["time"][252].date(): {"ABC": {"vol", "rs"}}}
    detections = [{"module": "consolidation", "row": row}]
    events, stats = record._plan_signals(
        bars.head(258),
        detections,
        [],
        market="kr",
        timeframe="1d",
        flags=flags,
        captured=[],
    )

    assert [event["state"] for event in events] == [
        "broke_up" if sign > 0 else "broke_down",
        "retest",
        "failed",
    ]
    assert [record._signal_time(event) for event in events] == [
        bars["time"][252],
        bars["time"][254],
        bars["time"][256],
    ]
    breakout, retest, failed = events
    assert breakout["breakout_level"] == 100.0
    assert breakout["anchors"]["volume_ratio"] == pytest.approx(1.8)
    assert breakout["anchors"]["confluence"] == {
        "volume_ratio_gte_1_8": True,
        "kr_vol_surge": True,
        "kr_rs_gte_90": True,
        "near_52_week_high": sign > 0,
        "near_52_week_low": sign < 0,
    }
    assert retest["direction"] == breakout["direction"]
    assert failed["direction"] == ("down" if sign > 0 else "up")
    assert failed["breakout_at"] == breakout["breakout_at"]
    assert failed["target"] == 100 - sign * 21
    assert all(stat["median_return_20"] is None for stat in stats)

    _, mature = record._plan_signals(
        bars,
        detections,
        [],
        market="kr",
        timeframe="1d",
        flags={},
        captured=events,
    )
    by_signal = {stat["reasons"]["signal_kind"]: stat for stat in mature}
    for kind, index, direction in [
        ("breakout", 252, sign),
        ("retest", 254, sign),
        ("failed", 256, -sign),
    ]:
        stat = by_signal[kind]
        assert stat["sample_count"] == 1
        assert stat["reasons"]["has_confluence"] is True
        assert stat["median_return_20"] == pytest.approx(
            direction * (bars["close"][index + 20] / bars["close"][index] - 1)
        )
    assert by_signal["retest"]["median_planned_rr_tight"] == pytest.approx(22 / 6)
    assert by_signal["breakout"]["target_before_tight_stop_rate"] == 0.0
    assert by_signal["breakout"]["expectancy_r_tight"] < -1


def test_signal_statistics_split_same_pattern_and_direction_by_confluence() -> None:
    strong = _signal_bars("STRONG", 1, 2.0)
    weak = _signal_bars("WEAK", 1, 1.7).with_columns(
        pl.when(pl.int_range(pl.len()) < 252)
        .then(125.0)
        .otherwise(pl.col("high"))
        .alias("high")
    )
    detections = [
        {"module": "consolidation", "row": _consolidation_row(frame, symbol, 1)}
        for frame, symbol in [(strong, "STRONG"), (weak, "WEAK")]
    ]
    _, stats = record._plan_signals(
        pl.concat([strong, weak]),
        detections,
        [],
        market="us",
        timeframe="1d",
        flags={},
        captured=[],
    )

    assert {
        (s["reasons"]["signal_kind"], s["reasons"]["has_confluence"], s["sample_count"])
        for s in stats
    } == {
        (kind, flag, 1)
        for kind in ("breakout", "retest", "failed")
        for flag in (False, True)
    }


def test_squeeze_is_a_separate_first_capture_and_matures_without_detection() -> None:
    bars = _bars(24)
    row = {
        "symbol": "ABC",
        "kind": "ascending_triangle",
        "state": "forming",
        "start_date": bars["time"][0],
        "decision_date": bars["time"][3],
        "height": 10.0,
        "upper_at_decision": 102.0,
        "lower_at_decision": 99.5,
    }
    detections = [{"module": "consolidation", "row": row}]

    def plan(frame, rows, captured=()):
        events = [
            record._event("consolidation", i["row"], frame, market="kr", timeframe="1d")
            for i in rows
        ]
        return record._plan_signals(
            frame,
            rows,
            events,
            market="kr",
            timeframe="1d",
            flags={},
            captured=captured,
        )

    events, _ = plan(bars.head(4), detections)
    assert [event["state"] for event in events] == ["forming"]
    row.update(upper_at_decision=101.9, lower_at_decision=99.5)
    events, stats = plan(bars.head(4), detections)
    assert {event["state"] for event in events} == {"forming", "squeeze"}
    squeeze = next(event for event in events if event["state"] == "squeeze")
    assert squeeze["breakout_at"] is None
    assert record._signal_time(squeeze) == bars["time"][3]
    assert stats[0]["median_return_20"] is None

    row.update(decision_date=bars["time"][4])
    repeat, _ = plan(bars.head(5), detections, [squeeze])
    assert next(event for event in repeat if event["state"] == "squeeze") == squeeze
    _, mature = plan(bars, [], [squeeze])
    assert mature[0]["median_return_20"] == 0.0
    assert mature[0]["reasons"]["signal_kind"] == "squeeze"
    assert mature[0]["target_before_tight_stop_rate"] == 0.0


@pytest.mark.parametrize("unresolved_signal", ["vol", "rs"])
def test_recorder_run_persists_signal_metadata_and_stock_session_inputs(
    monkeypatch, capsys, unresolved_signal
):
    import json
    from contextlib import asynccontextmanager

    import asyncpg

    bars = _signal_bars("ABC", 1, 1.7).head(258)
    prices = [
        (110, 104, 105),
        (106, 90, 105),
        (110, 104, 105),
        (106, 90, 105),
        (110, 102, 105),
        (106, 104, 105),
        (114, 112, 113),
        (113, 112, 112.5),
        (112, 111, 111.25),
        (112, 111, 111.5),
        (110, 108, 109),
        (112, 110, 111),
    ]
    high, low, close = zip(*prices, strict=True)
    bars = bars.with_columns(
        pl.col("time") + timedelta(hours=16),
        pl.Series("high", bars["high"].head(246).to_list() + list(high)),
        pl.Series("low", bars["low"].head(246).to_list() + list(low)),
        pl.Series("close", bars["close"].head(246).to_list() + list(close)),
    ).with_columns(pl.col("close").alias("open"))
    session = bars["time"][252].date() + timedelta(days=1)

    assert session.weekday() == 4
    signal_run_committed = False
    unresolved = {}

    class Reader:
        async def fetch(self, query, *args):
            if query == record._SELECT_CAPTURED_SIGNALS:
                return []
            assert query == record._SELECT_KR_SIGNALS
            assert session in args[0]
            assert args[1] == "v1"
            if not signal_run_committed:
                return []
            if unresolved:
                return [
                    {
                        "symbol": None,
                        "session_date": session,
                        "signal": None,
                        "signal_values": None,
                        "undeterminable": json.dumps(unresolved),
                    }
                ]
            return [
                {
                    "undeterminable": "{}",
                    "symbol": "ABC",
                    "session_date": session,
                    "signal": "vol",
                    "stage": "breakout",
                    "signal_values": "{}",
                },
                {
                    "symbol": "ABC",
                    "session_date": session,
                    "signal": "rs",
                    "stage": "leader",
                    "undeterminable": "{}",
                    "signal_values": '{"percentile": 89}',
                },
            ]

    @asynccontextmanager
    async def reader():
        yield Reader()

    class Writer(_Writer):
        async def close(self):
            pass

    writer = Writer()

    async def load(*_args):
        return bars

    async def connect(_dsn):
        return writer

    monkeypatch.setattr(record, "load_bars", load)
    monkeypatch.setattr(record, "pi_read_transaction", reader)
    monkeypatch.setattr(asyncpg, "connect", connect)
    monkeypatch.setenv(record.AT_PI_WRITE_DSN, "synthetic")
    args = ["--market", "kr", "--timeframe", "1d", "--commit"]
    scheduled_args = [*args, "--wait-for-kr-signals"]
    monkeypatch.setattr(record, "today_kst", lambda: session + timedelta(days=3))
    assert record.main(scheduled_args) == 2
    assert writer.calls == []
    assert session.isoformat() in capsys.readouterr().err
    assert record.main(args) == 0
    assert not any(
        sql == record._INSERT_EVENT
        and params[5] == "rectangle"
        and params[7].startswith("broke_")
        for sql, params in writer.calls
    )
    writer.calls.clear()
    capsys.readouterr()

    signal_run_committed = True
    unresolved = {unresolved_signal: {"unsettled_bar": ["ABC"]}}
    assert record.main(args) == 0
    assert not any(
        sql == record._INSERT_EVENT
        and params[5] == "rectangle"
        and params[7].startswith("broke_")
        for sql, params in writer.calls
    )
    writer.calls.clear()
    capsys.readouterr()

    unresolved = {}
    assert record.main(scheduled_args) == 0

    written = [(sql, args) for sql, args in writer.calls if sql == record._INSERT_EVENT]
    rectangle = [args for _, args in written if args[5] == "rectangle"]
    assert [args[7] for args in rectangle] == ["broke_up", "retest", "failed"]
    assert all("clock_timestamp()" in sql for sql, _ in written)
    flags = json.loads(rectangle[0][15])["confluence"]
    assert flags["kr_vol_surge"] is True
    assert flags["kr_rs_gte_90"] is False
    stats = [
        json.loads(args[-1]) for sql, args in writer.calls if sql == record._INSERT_STAT
    ]
    assert {r["signal_kind"] for r in stats if "signal_kind" in r} == {
        "breakout",
        "retest",
        "failed",
    }
    assert json.loads(capsys.readouterr().out)["events_inserted"] == len(written)


@pytest.mark.parametrize("fresh_detection", [False, True])
def test_captured_breakout_drives_followups_after_detector_changes(fresh_detection):
    bars = _signal_bars("ABC", 1, 1.8)
    row = _consolidation_row(bars, "ABC", 1)

    def plan(frame, rows, captured):
        return record._plan_signals(
            frame,
            [{"module": "consolidation", "row": r} for r in rows],
            [],
            market="kr",
            timeframe="1d",
            flags={row["breakout_date"].date(): {}},
            captured=captured,
        )[0]

    captured = plan(bars.head(253), [row], [])
    assert [event["state"] for event in captured] == ["broke_up"]
    revised = row | {
        "breakout_date": bars["time"][253],
        "breakout_close": bars["close"][253],
        "upper_at_decision": 101.5,
        "target": 150.0,
        "line_stop": 80.0,
        "swing_stop": 85.0,
    }
    followups = plan(bars.head(258), [revised] if fresh_detection else [], captured)
    assert [event["state"] for event in followups] == ["retest", "failed"]
    assert all(event["breakout_at"] == row["breakout_date"] for event in followups)
    assert all(event["breakout_level"] == 100.0 for event in followups)
    assert record._signal_time(followups[0]) == bars["time"][254]
    assert followups[0]["target"] == row["target"]
    assert followups[0]["stop_tight"] == row["swing_stop"]


@pytest.mark.parametrize("sign", [1, -1])
def test_gap_through_opposite_boundary_ends_breakout_episode(sign):
    bars = _signal_bars("ABC", sign, 1.8).head(257)
    gap = 100 - sign * 15
    bars = bars.with_columns(
        pl.when(pl.int_range(pl.len()) == 253)
        .then(value)
        .otherwise(pl.col(column))
        .alias(column)
        for column, value in [
            ("open", gap),
            ("close", gap),
            ("high", gap + 1),
            ("low", gap - 1),
        ]
    )
    row = _consolidation_row(bars, "ABC", sign)
    events, _ = record._plan_signals(
        bars,
        [{"module": "consolidation", "row": row}],
        [],
        market="kr",
        timeframe="1d",
        flags={row["breakout_date"].date(): {}},
        captured=[],
    )
    assert [event["state"] for event in events] == [
        "broke_up" if sign > 0 else "broke_down"
    ]


def test_squeeze_rejects_proximity_only_to_boundary_opposite_its_bias():
    bars = _bars()
    row = {
        "symbol": "ABC",
        "kind": "ascending_triangle",
        "state": "forming",
        "bias": "bullish",
        "start_date": bars["time"][0],
        "decision_date": bars["time"][-1],
        "height": 50.0,
        "upper_at_decision": 110.0,
        "lower_at_decision": 99.0,
    }
    event = record._event("consolidation", row, bars, market="kr", timeframe="1d")
    events, _ = record._plan_signals(
        bars,
        [{"module": "consolidation", "row": row}],
        [event],
        market="kr",
        timeframe="1d",
        flags={},
        captured=[],
    )
    assert [event["state"] for event in events] == ["forming"]


def test_kr_breakout_can_first_publish_after_the_five_bar_window():
    bars = _signal_bars("ABC", 1, 1.8)
    row = _consolidation_row(bars, "ABC", 1)
    detections = [{"module": "consolidation", "row": row}]

    def plan(flags):
        return record._plan_signals(
            bars, detections, [], market="kr", timeframe="1d", flags=flags, captured=[]
        )[0]

    assert plan({}) == []
    events = plan({row["breakout_date"].date(): {"ABC": {"vol"}}})
    assert [event["state"] for event in events] == ["broke_up", "retest", "failed"]
    assert events[0]["breakout_at"] == row["breakout_date"]
    assert events[0]["anchors"]["confluence"]["kr_vol_surge"] is True


def test_unbiased_squeeze_uses_the_near_lower_boundary():
    bars = _bars()
    row = {
        "symbol": "ABC",
        "kind": "symmetrical_triangle",
        "state": "forming",
        "start_date": bars["time"][0],
        "decision_date": bars["time"][-1],
        "height": 50.0,
        "upper_at_decision": 110.0,
        "lower_at_decision": 99.0,
    }
    initial = record._event("consolidation", row, bars, market="kr", timeframe="1d")
    events, _ = record._plan_signals(
        bars,
        [{"module": "consolidation", "row": row}],
        [initial],
        market="kr",
        timeframe="1d",
        flags={},
        captured=[],
    )
    squeeze = next((event for event in events if event["state"] == "squeeze"), None)
    assert squeeze is not None
    assert squeeze["direction"] == "down"
    assert squeeze["breakout_level"] == 99.0
    assert squeeze["target"] == 50.0
    assert squeeze["stop_tight"] == 110.0
