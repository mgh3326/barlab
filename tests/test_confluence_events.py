import asyncio
import warnings
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.confluence.events import (
    DEFINITION_VERSION,
    EVENT_SCHEMA,
    EVIDENCE_TYPES,
    WARMUP_DAYS,
    _events_frame,
    _trend_states,
    add_higher_timeframe_context,
    build_events,
    detect_pattern_events,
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


def test_pattern_detectors_are_adapted_without_outcome_fields():
    frames = []
    closes, highs, lows = test_cup_handle._series()
    frames.append(test_cup_handle._frame(closes, highs, lows).with_columns(pl.lit("CUP").alias("symbol")))
    frames.append(test_diamond._bars().with_columns(pl.lit("DIA").alias("symbol")))
    frames.append(test_head_shoulders._bars().with_columns(pl.lit("HS").alias("symbol")))
    frames.append(test_flag_pennant._bars("flag").with_columns(pl.lit("FLAG").alias("symbol")))
    frames.append(test_consolidation._bars(0, 0.8, 1).with_columns(pl.lit("CONS").alias("symbol")))
    frames.append(test_double_top_bottom._bars().with_columns(pl.lit("DBL").alias("symbol")))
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
        EVIDENCE_TYPES | {f"pattern:{name}" for name in [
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
        ]}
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
    events = _events_frame(
        [
            event_row(active_time + timedelta(hours=12)),
            event_row(invalidated_time),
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
        bars_by_tf={"1d": daily, "1w": weekly},
        zones=[zone],
    )
    assert out["in_htf_zone"].to_list() == [True, False]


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
                datetime.combine(SEALED_START, datetime.min.time(), UTC) + timedelta(days=1),
            )
        )
