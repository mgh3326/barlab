import asyncio
import warnings
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import asyncpg
import polars as pl
import pytest

from barlab.confluence import events as confluence
from barlab.confluence.events import (
    DEFINITION_VERSION,
    EVENT_SCHEMA,
    EVIDENCE_TYPES,
    WARMUP_DAYS,
    _events_frame,
    _resample_all,
    _trend_states,
    add_higher_timeframe_context,
    build_events,
    detect_pattern_events,
    detect_timeframe_events,
    load_minute_bars,
    main,
)
from barlab.minute_store.loading import LoaderRefused
from barlab.minute_store.us_corpus import SEALED_START
from tests import (
    test_consolidation,
    test_cup_handle,
    test_diamond,
    test_double_top_bottom,
    test_flag_pennant,
    test_head_shoulders,
)

START = datetime(2024, 1, 1, tzinfo=UTC)
BAR_SCHEMA = {
    "symbol": pl.String,
    "time": pl.Datetime("us", "UTC"),
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "value": pl.Float64,
}


def canonical_frame(rows, *, symbol="X"):
    return pl.DataFrame(
        [
            {
                "symbol": symbol,
                "time": row[0],
                "open": row[1],
                "high": row[2],
                "low": row[3],
                "close": row[4],
                "volume": 1.0,
                "value": 1.0,
            }
            for row in rows
        ],
        schema=BAR_SCHEMA,
    )


def event_row(decision_at, *, symbol="X", tf="1h", zone_lo=95.0, zone_hi=105.0):
    return {
        "symbol": symbol,
        "market": "crypto",
        "tf": tf,
        "evidence_type": "fvg",
        "direction": "bull",
        "decision_at": decision_at,
        "available_at": decision_at,
        "zone_lo": zone_lo,
        "zone_hi": zone_hi,
        "invalidation": 90.0,
        "detector": "test",
    }


def test_pattern_detectors_are_adapted_without_outcome_fields(monkeypatch):
    from barlab.patterns import (
        consolidation,
        cup_handle,
        diamond,
        double_top_bottom,
        flag_pennant,
        head_shoulders,
    )

    def unexpected_outcome(*args, **kwargs):
        pytest.fail("event detection called a forward outcome function")

    for module, helper in (
        (cup_handle, "_forward_fields"),
        (diamond, "_outcomes"),
        (consolidation, "_outcomes"),
        (head_shoulders, "_outcomes"),
        (flag_pennant, "_forward_fields"),
        (double_top_bottom, "_entry_outcomes"),
    ):
        monkeypatch.setattr(module, helper, unexpected_outcome)

    frames = []
    closes, highs, lows = test_cup_handle._series()
    frames.append(
        test_cup_handle._frame(closes, highs, lows).with_columns(
            pl.lit("CUP").alias("symbol")
        )
    )
    frames.append(test_diamond._bars().with_columns(pl.lit("DIA").alias("symbol")))
    frames.append(
        test_head_shoulders._bars().with_columns(pl.lit("HS").alias("symbol"))
    )
    frames.append(
        test_flag_pennant._bars("flag").with_columns(pl.lit("FLAG").alias("symbol"))
    )
    frames.append(
        test_consolidation._bars(0, 0.8, 1).with_columns(pl.lit("CONS").alias("symbol"))
    )
    frames.append(
        test_double_top_bottom._bars().with_columns(pl.lit("DBL").alias("symbol"))
    )
    bars = pl.concat(frames, how="diagonal_relaxed")

    events, retest_sources = detect_pattern_events(bars, market="crypto", tf="1d")
    kinds = {event["evidence_type"] for event in events}
    assert {
        "pattern:cup_handle",
        "pattern:diamond_top",
        "pattern:head_shoulders",
        "pattern:ascending_triangle",
        "pattern:bull_flag",
        "pattern:double_bottom",
    } <= kinds
    assert retest_sources
    outcome_fields = {
        "forward_return_20",
        "baseline_return_20",
        "excess_return_20",
        "net_r",
        "expectancy_r",
        "target",
        "pullback",
    }
    for event in events:
        assert outcome_fields.isdisjoint(event)
        assert event["available_at"] >= event["decision_at"]


def structure_fixture_frame():
    count = 30
    lows = [99.0] * count
    highs = [101.0] * count
    closes = [100.0] * count
    lows[16], highs[16], closes[16] = 90.0, 101.0, 99.0
    lows[20], highs[20], closes[20] = 94.0, 95.0, 94.5
    lows[21], highs[21], closes[21] = 88.0, 97.0, 96.0
    lows[22], highs[22], closes[22] = 100.0, 102.0, 101.0
    return canonical_frame(
        [
            (
                START + timedelta(hours=index),
                closes[index],
                highs[index],
                lows[index],
                closes[index],
            )
            for index in range(count)
        ]
    )


def test_schema_directions_causal_timestamps_and_no_outcome_columns():
    bars = structure_fixture_frame()
    out = build_events(
        {"1h": bars, "4h": bars, "1d": bars, "1w": bars},
        market="crypto",
        output_tfs=("1h",),
    )
    assert out.height > 0
    assert out.columns == list(EVENT_SCHEMA)
    assert not any(
        token in column
        for column in out.columns
        for token in ("outcome", "forward", "return", "expectancy", "net_r")
    )
    assert set(out["evidence_type"]).issubset(
        EVIDENCE_TYPES
        | {
            f"pattern:{name}"
            for name in [
                "cup_handle",
                "inverse_cup_handle",
                "diamond_top",
                "diamond_bottom",
                "head_shoulders",
                "inverse_head_shoulders",
                "ascending_triangle",
                "descending_triangle",
                "symmetric_triangle",
                "rising_wedge",
                "falling_wedge",
                "rectangle",
                "bull_flag",
                "bear_flag",
                "bull_pennant",
                "bear_pennant",
                "double_top",
                "double_bottom",
            ]
        }
    )
    assert set(out["direction"]) <= {"bull", "bear"}
    assert (out["available_at"] >= out["decision_at"]).all()
    assert (out["zone_hi"] >= out["zone_lo"]).all()
    assert set(out["definition_version"]) == {DEFINITION_VERSION}


def test_higher_timeframe_join_uses_only_closed_bars_at_exact_close():
    day1 = START
    daily = canonical_frame([(day1, 100.0, 101.0, 99.0, 100.0)])
    weekly = pl.DataFrame(schema=BAR_SCHEMA)
    before_close = _events_frame([event_row(day1 + timedelta(hours=12))])
    at_close = _events_frame([event_row(day1 + timedelta(days=1))])
    events = pl.concat([before_close, at_close])

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = add_higher_timeframe_context(
            events,
            bars_by_tf={"1d": daily, "1w": weekly},
            zones=[],
        )
    assert not caught
    assert out["trend_structure_1d"].to_list() == [None, "range"]
    assert out["trend_structure_1w"].to_list() == [None, None]


def test_trend_sma_is_separate_and_warmup_is_null_until_fifty_bars():
    rows = []
    for index in range(60):
        close = 100.0 + index
        rows.append((START + timedelta(days=index), close, close + 1, close - 1, close))
    daily = canonical_frame(rows)
    weekly = pl.DataFrame(schema=BAR_SCHEMA)
    first_sma_close = START + timedelta(days=50)
    events = _events_frame(
        [
            event_row(first_sma_close - timedelta(minutes=1)),
            event_row(first_sma_close),
        ]
    )
    out = add_higher_timeframe_context(
        events,
        bars_by_tf={"1d": daily, "1w": weekly},
        zones=[],
    )
    assert "trend_structure_1d" in out.columns
    assert "trend_sma_1d" in out.columns
    assert out["trend_sma_1d"].to_list() == [None, "up"]


def test_confirmed_structure_pivot_cannot_affect_prior_closes():
    closes = [100, 101, 102, 101, 100, 101, 104, 103, 102, 103, 106, 105, 104, 105, 108]
    frame = canonical_frame(
        [
            (
                START + timedelta(days=index),
                close,
                close + 0.2,
                close - 0.2,
                close,
            )
            for index, close in enumerate(closes)
        ]
    )
    states = _trend_states(frame, "1d")
    values = states["trend_structure_1d"].to_list()
    assert values[9] == "range"
    assert values[10] == "up"


def test_in_htf_zone_respects_zone_activation_and_invalidation_close():
    daily = canonical_frame(
        [
            (START, 100.0, 101.0, 99.0, 100.0),
            (START + timedelta(days=1), 89.0, 100.0, 88.0, 89.0),
        ]
    )
    weekly = pl.DataFrame(schema=BAR_SCHEMA)
    active_time = START + timedelta(days=1)
    invalidated_time = START + timedelta(days=2)
    decisions = [
        active_time - timedelta(hours=1),
        active_time + timedelta(hours=12),
        active_time + timedelta(hours=13),
        invalidated_time,
    ]
    events = _events_frame([event_row(decision) for decision in decisions])
    hourly = canonical_frame(
        [
            (decision - timedelta(hours=1), close, close, close, close)
            for decision, close in zip(
                decisions, (100.0, 100.0, 106.0, 100.0), strict=True
            )
        ]
    )
    zone = {
        "symbol": "X",
        "tf": "1d",
        "zone_kind": "order_block",
        "direction": "bull",
        "available_at": active_time,
        "zone_lo": 95.0,
        "zone_hi": 105.0,
        "invalidation": 90.0,
    }
    out = add_higher_timeframe_context(
        events,
        bars_by_tf={"1h": hourly, "1d": daily, "1w": weekly},
        zones=[zone],
    )
    assert out["in_htf_zone"].to_list() == [False, True, False, False]


def minute_fixture():
    rows = []
    for minute in range(4 * 24 * 60):
        moment = START + timedelta(minutes=minute)
        hour = minute // 60
        if hour == 0:
            low, high = 90.0, 95.0
        elif hour == 1:
            low, high = 93.0, 97.0
        elif hour == 2:
            low, high = 100.0, 102.0
        else:
            low, high = 99.0, 101.0
        close = (low + high) / 2
        rows.append(
            {
                "symbol": "BTCUSDT",
                "time": moment,
                "open": close,
                "high": high,
                "low": low,
                "close": close,
                "volume": 1.0,
                "value": 1.0,
            }
        )
    return pl.DataFrame(rows, schema=BAR_SCHEMA)


def test_cli_smoke_writes_nonempty_parquet_and_requests_warmup(tmp_path):
    calls = []

    async def fake_loader(market, symbols, start, end):
        calls.append((market, symbols, start, end))
        return minute_fixture()

    out = tmp_path / "events.parquet"
    rc = main(
        [
            "--market",
            "crypto",
            "--symbols",
            "BTCUSDT",
            "--tf",
            "1h",
            "--from",
            "2024-01-01",
            "--to",
            "2024-01-01",
            "--out",
            str(out),
        ],
        minute_loader=fake_loader,
    )
    assert rc == 0
    assert calls == [
        (
            "crypto",
            ("BTCUSDT",),
            START - timedelta(days=WARMUP_DAYS),
            START + timedelta(days=1),
        )
    ]
    frame = pl.read_parquet(out)
    assert frame.height > 0
    assert frame.columns == list(EVENT_SCHEMA)
    assert "fvg" in set(frame["evidence_type"])


def test_us_sealed_window_aborts_before_any_loader_or_db_call(tmp_path):
    async def fake_loader(market, symbols, start, end):
        raise AssertionError("loader must not run")

    rc = main(
        [
            "--market",
            "us",
            "--symbols",
            "AAPL",
            "--tf",
            "1h",
            "--from",
            SEALED_START.isoformat(),
            "--to",
            SEALED_START.isoformat(),
            "--out",
            str(tmp_path / "events.parquet"),
        ],
        minute_loader=fake_loader,
    )
    assert rc == 2
    with pytest.raises(LoaderRefused):
        asyncio.run(
            load_minute_bars(
                "us",
                ("AAPL",),
                datetime.combine(SEALED_START, datetime.min.time(), UTC),
                datetime.combine(SEALED_START, datetime.min.time(), UTC)
                + timedelta(days=1),
            )
        )


@pytest.mark.parametrize("market,offset", [("crypto", 0), ("kr", -9)])
def test_resample_drops_open_week_and_aligns_to_market_midnight(market, offset):
    start = START + timedelta(hours=offset)
    minute_bars = canonical_frame(
        [
            (start, 100, 101, 99, 100),
            (start + timedelta(days=7), 100, 151, 99, 150),
        ]
    )
    weekly = _resample_all(minute_bars, market=market, output_tfs=("4h",))["1w"]
    assert weekly.select("time", "close").rows() == [(start, 100.0)]


def test_last_closed_bar_is_included_in_requested_date(tmp_path):
    async def fixture_loader(market, symbols, start, end):
        rows = []
        for minute in range(24 * 60):
            hour = minute // 60
            low, high = (110, 112) if hour == 23 else (98, 100)
            rows.append((START + timedelta(minutes=minute), low, high, low, high))
        return canonical_frame(rows)

    out = tmp_path / "events.parquet"
    assert (
        main(
            [
                "--market",
                "crypto",
                "--symbols",
                "X",
                "--tf",
                "1h,4h",
                "--from",
                "2024-01-01",
                "--to",
                "2024-01-01",
                "--out",
                str(out),
            ],
            minute_loader=fixture_loader,
        )
        == 0
    )
    events = pl.read_parquet(out).filter(pl.col("evidence_type") == "fvg")
    assert events["decision_at"].to_list() == [START + timedelta(days=1)]


@pytest.mark.parametrize("later_low", [101.0, 100.25])
def test_double_bottom_waits_for_the_right_pivot_bars(later_low):
    from barlab.patterns.double_top_bottom import detect_patterns_detailed

    swings = test_double_top_bottom._SWINGS
    base = test_double_top_bottom._bars(breakout=False)
    right = base.height - len(swings["eve"]) + swings["eve"].index(100)
    first_break = right + 1
    confirmation = right + 5
    bars = (
        base.with_row_index("index")
        .with_columns(
            pl.when(pl.col("index") == right + 2)
            .then(later_low)
            .otherwise(pl.col("low"))
            .alias("low")
        )
        .with_columns(
            pl.when(pl.col("index") >= first_break)
            .then(115)
            .otherwise(pl.col(column))
            .alias(column)
            for column in ("open", "high", "close")
        )
        .drop("index")
    )

    def detections(length):
        return detect_patterns_detailed(
            bars.head(length), pivot_order=5, include_outcomes=False
        ).patterns.filter(pl.col("state") == "completed")

    assert detections(confirmation).is_empty()
    assert detections(confirmation + 1)["breakout_date"].to_list() == [
        bars["time"][confirmation]
    ]
    assert detections(bars.height)["breakout_date"].to_list() == [
        bars["time"][confirmation]
    ]


def test_structure_evidence_is_reproducible_from_each_closed_prefix():
    bars = structure_fixture_frame()
    full = detect_timeframe_events(bars, market="crypto", tf="1h").events
    assert full
    for index, moment in enumerate(bars["time"], 1):
        bar_close = moment + timedelta(hours=1)
        actual = detect_timeframe_events(
            bars.head(index), market="crypto", tf="1h"
        ).events
        assert actual == [event for event in full if event["available_at"] <= bar_close]


def test_weekly_trend_appears_at_the_close_for_4h_events():
    week_end = START + timedelta(days=7)
    weekly = canonical_frame([(START, 100, 101, 99, 100)])
    daily = pl.DataFrame(schema=BAR_SCHEMA)
    events = _events_frame(
        [
            event_row(week_end - timedelta(hours=4), tf="4h"),
            event_row(week_end, tf="4h"),
        ]
    )
    joined = add_higher_timeframe_context(
        events, bars_by_tf={"1d": daily, "1w": weekly}, zones=[]
    )
    assert joined["trend_structure_1w"].to_list() == [None, "range"]


def test_kr_minute_query_selects_pure_krx_kis_without_padding(monkeypatch):
    monkeypatch.setattr(
        confluence, "os", SimpleNamespace(environ={confluence.DSN_ENV: "fixture"})
    )
    connection = MagicMock()
    connection.fetch = AsyncMock(return_value=[])
    connection.close = AsyncMock()
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(return_value=connection))

    result = asyncio.run(
        load_minute_bars("kr", ("X",), START, START + timedelta(days=1))
    )

    assert result.is_empty()
    query = connection.fetch.await_args.args[0]
    for predicate in (
        "venue = 'KRX'",
        "source = 'KIS'",
        "venue_pure IS TRUE",
        "COALESCE(is_padding, FALSE) = FALSE",
    ):
        assert predicate in query
    connection.transaction.assert_called_once_with(readonly=True)


def test_us_buckets_keep_postmarket_on_the_et_session_date_across_dst():
    et = ZoneInfo("America/New_York")
    before = datetime(2024, 3, 8, tzinfo=et)
    after = datetime(2024, 3, 11, tzinfo=et)
    stamps = [
        before,
        before.replace(hour=19, minute=59),
        after.replace(hour=4),
        after.replace(hour=19, minute=59),
        after + timedelta(days=1),
    ]
    bars = canonical_frame(
        [
            (stamp.astimezone(UTC), price, price, price, price)
            for stamp, price in zip(stamps, [100, 108, 120, 128, 130], strict=True)
        ]
    )
    resampled = _resample_all(bars, market="us", output_tfs=("4h",))
    assert resampled["1d"].select("time", "open", "close").rows() == [
        (before.astimezone(UTC), 100.0, 108.0),
        (after.astimezone(UTC), 120.0, 128.0),
    ]
    assert resampled["4h"].select("time", "close").rows() == [
        (before.astimezone(UTC), 100.0),
        (before.replace(hour=16).astimezone(UTC), 108.0),
        (after.replace(hour=4).astimezone(UTC), 120.0),
        (after.replace(hour=16).astimezone(UTC), 128.0),
    ]


def test_us_weekly_join_waits_for_et_close_across_fall_back():
    et = ZoneInfo("America/New_York")
    week_start = datetime(2024, 10, 28, tzinfo=et).astimezone(UTC)
    week_end = datetime(2024, 11, 4, tzinfo=et).astimezone(UTC)
    weekly = canonical_frame([(week_start, 100, 101, 99, 100)])
    events = _events_frame(
        [
            {**event_row(week_end - timedelta(hours=1)), "market": "us"},
            {**event_row(week_end), "market": "us"},
        ]
    )
    joined = add_higher_timeframe_context(
        events,
        bars_by_tf={"1d": pl.DataFrame(schema=BAR_SCHEMA), "1w": weekly},
        zones=[],
    )
    assert joined["trend_structure_1w"].to_list() == [None, "range"]


def test_sloped_neckline_retest_projects_to_each_bar():
    fixture = test_head_shoulders._bars()
    patterns, sources = detect_pattern_events(fixture, market="crypto", tf="1d")
    assert any(event["evidence_type"] == "pattern:head_shoulders" for event in patterns)
    start = sources[0].breakout_time
    bars = fixture.filter(pl.col("time") <= start)
    extension = canonical_frame(
        [
            (start + timedelta(days=1), 98, 99, 97, 98),
            (start + timedelta(days=2), 100, 103, 99, 100),
        ],
        symbol=sources[0].symbol,
    )
    result = confluence.detect_neckline_retests(
        pl.concat([bars, extension], how="diagonal_relaxed"),
        sources,
        market="crypto",
        tf="1d",
    )
    (retest,) = result
    assert retest["decision_at"] == start + timedelta(days=3)
    assert retest["zone_hi"] == pytest.approx(104)


@pytest.mark.parametrize("first_close,active", [(8.0, False), (10.0, True)])
def test_htf_zone_invalidation_includes_confirming_close(first_close, active):
    activated = START + timedelta(days=1)
    decision = activated + timedelta(hours=2)
    daily = canonical_frame([(START, first_close, 13, 7, first_close)])
    hourly = canonical_frame([(decision - timedelta(hours=1), 12, 13, 11, 12)])
    zones = [
        {
            "symbol": "X",
            "tf": "1d",
            "zone_kind": "fvg",
            "direction": "bull",
            "available_at": activated,
            "zone_lo": 12.0,
            "zone_hi": 13.0,
            "invalidation": 10.0,
        }
    ]
    events = add_higher_timeframe_context(
        _events_frame([event_row(decision)]),
        bars_by_tf={"1h": hourly, "1d": daily, "1w": pl.DataFrame(schema=BAR_SCHEMA)},
        zones=zones,
    )
    assert events["in_htf_zone"].to_list() == [active]


def test_us_cli_includes_last_session_without_reading_future_minutes(tmp_path):
    et = ZoneInfo("America/New_York")
    calls = []

    async def fixture_loader(market, symbols, start, end):
        calls.append((market, symbols, end))
        last = datetime(2024, 1, 3, 19, 59, tzinfo=et)
        stamps = [
            datetime(2024, 1, 1, tzinfo=et),
            datetime(2024, 1, 2, 4, tzinfo=et),
            last,
        ]
        return canonical_frame(
            [
                (stamp.astimezone(UTC), price, price + 1, price - 1, price)
                for stamp, price in zip(stamps, [100.0, 100.0, 110.0], strict=True)
            ]
        )

    out = tmp_path / "events.parquet"
    assert (
        main(
            [
                "--market",
                "us",
                "--symbols",
                "X",
                "--tf",
                "1d",
                "--from",
                "2024-01-01",
                "--to",
                "2024-01-03",
                "--out",
                str(out),
            ],
            minute_loader=fixture_loader,
        )
        == 0
    )
    end = datetime(2024, 1, 4, tzinfo=et).astimezone(UTC)
    assert calls == [("us", ("X",), end)]
    daily_gap = pl.read_parquet(out).filter(pl.col("evidence_type") == "fvg")
    assert daily_gap["decision_at"].to_list() == [end]


def test_kr_cli_includes_closed_final_session_without_next_session_minutes(tmp_path):
    kst = ZoneInfo("Asia/Seoul")
    calls = []

    async def fixture_loader(market, symbols, start, end):
        calls.append((market, symbols, end))
        stamps = [
            (datetime(2023, 12, 29, 9, tzinfo=kst), 100.0),
            (datetime(2024, 1, 1, 9, tzinfo=kst), 100.0),
            (datetime(2024, 1, 2, 9, tzinfo=kst), 100.0),
            (datetime(2024, 1, 2, 15, 29, tzinfo=kst), 100.0),
            (datetime(2024, 1, 3, 9, tzinfo=kst), 110.0),
            (datetime(2024, 1, 3, 15, 29, tzinfo=kst), 110.0),
        ]
        return canonical_frame(
            [
                (stamp.astimezone(UTC), price, price + 1, price - 1, price)
                for stamp, price in stamps
            ]
        )

    out = tmp_path / "events.parquet"
    assert (
        main(
            [
                "--market",
                "kr",
                "--symbols",
                "X",
                "--tf",
                "1d,4h",
                "--from",
                "2024-01-01",
                "--to",
                "2024-01-03",
                "--out",
                str(out),
            ],
            minute_loader=fixture_loader,
        )
        == 0
    )

    daily_end = datetime(2024, 1, 4, tzinfo=kst).astimezone(UTC)
    afternoon_end = datetime(2024, 1, 3, 16, tzinfo=kst).astimezone(UTC)
    gaps = pl.read_parquet(out).filter(pl.col("evidence_type") == "fvg")
    assert ("1d", daily_end) in gaps.select("tf", "decision_at").rows()
    assert ("4h", afternoon_end) in gaps.select("tf", "decision_at").rows()
    assert calls == [("kr", ("X",), daily_end)]
