from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from barlab.screener_snapshots import pipeline, store
from barlab.screener_snapshots.cli import _expected_baseline_date, run
from tests.aio import aio

DAY = date(2026, 5, 12)


def bars(symbol: str, closes: list[int], *, market: str, volume: int) -> list[dict]:
    timezone = ZoneInfo("Asia/Seoul" if market == "kr" else "UTC")
    return [
        {
            "symbol": symbol,
            "time": datetime.combine(
                DAY - timedelta(days=len(closes) - index - 1),
                time(15) if market == "kr" else time.min,
                tzinfo=timezone,
            ).astimezone(UTC),
            "close": Decimal(value),
            "volume": Decimal(volume),
        }
        for index, value in enumerate(closes)
    ]


@pytest.mark.parametrize(
    ("market", "symbol", "closes", "volume", "golden"),
    [
        (
            "kr",
            "005930",
            [100, 101, 99, 100, 101, 102],
            1000,
            {
                "snapshot_date": DAY,
                "latest_close": Decimal("102"),
                "prev_close": Decimal("101"),
                "change_amount": Decimal("1"),
                "change_rate": Decimal("0.9900990099009900990099009901"),
                "consecutive_up_days": 3,
                "week_change_rate": Decimal("0.9900990099009900990099009901"),
                "closes_window": [100.0, 101.0, 99.0, 100.0, 101.0, 102.0],
                "daily_volume": 1000,
                "daily_turnover": Decimal("102000"),
                "source": "kis",
            },
        ),
        (
            "us",
            "AAPL",
            [10, 11, 12, 13, 14],
            200,
            {
                "snapshot_date": DAY,
                "latest_close": Decimal("14"),
                "prev_close": Decimal("13"),
                "change_amount": Decimal("1"),
                "change_rate": Decimal("7.692307692307692307692307692"),
                "consecutive_up_days": None,
                "week_change_rate": Decimal("40"),
                "closes_window": [10.0, 11.0, 12.0, 13.0, 14.0],
                "daily_volume": 200,
                "daily_turnover": Decimal("2800"),
                "source": "yahoo",
            },
        ),
        (
            "kr",
            "000001",
            [5, 4],
            9,
            {
                "snapshot_date": DAY,
                "latest_close": Decimal("4"),
                "prev_close": Decimal("5"),
                "change_amount": Decimal("-1"),
                "change_rate": Decimal("-20"),
                "consecutive_up_days": None,
                "week_change_rate": None,
                "closes_window": [5.0, 4.0],
                "daily_volume": 9,
                "daily_turnover": Decimal("36"),
                "source": "kis",
            },
        ),
    ],
)
def test_golden_parity_with_at_builder_afae3b151(
    market, symbol, closes, volume, golden
) -> None:
    """Golden fields are from the pinned AT derive_metrics/builder contract."""
    planned, _ = pipeline.build_snapshots(
        market, bars(symbol, closes, market=market, volume=volume), today=DAY
    )
    assert len(planned) == 1
    for key, expected in golden.items():
        assert planned[0][key] == expected


class FakeConn:
    def __init__(self, bars_rows=(), stored_rows=()):
        self.bars_rows = list(bars_rows)
        self.stored_rows = list(stored_rows)
        self.calls: list[str] = []
        self.executions = []

    async def fetch(self, sql, *args):
        self.calls.append(sql)
        if "invest_screener_snapshots" in sql:
            return self.stored_rows
        if "kr_candles_1d" in sql or "us_candles_1d" in sql:
            return self.bars_rows
        raise AssertionError(sql)

    async def executemany(self, sql, args):
        self.executions.append((sql, args))

    class Transaction:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    def transaction(self):
        return self.Transaction()


@pytest.mark.parametrize("market", ["kr", "us"])
@aio
async def test_one_set_based_bars_query_and_unchanged_rerun_writes_nothing(market):
    symbol = "005930" if market == "kr" else "AAPL"
    raw = bars(symbol, [100, 101, 102, 103, 104, 105], market=market, volume=10)
    plan, _ = pipeline.build_snapshots(market, raw, today=DAY)
    stored = dict(plan[0])
    reader = FakeConn(
        bars_rows=[{"symbol": symbol, **row} for row in raw], stored_rows=[stored]
    )
    writer = FakeConn(stored_rows=[stored])

    result = await run(market, DAY, commit=True, reader=reader, writer=writer)

    assert result["changed"] == 0
    assert result["written"] == 0
    assert writer.executions == []
    assert sum("candles_1d" in sql for sql in reader.calls) == 1
    assert "row_number() OVER" in reader.calls[0]
    if market == "us":
        assert "exchange AS bar_partition" in reader.calls[0]
        assert "u.bar_partition = c.exchange" in reader.calls[0]


@aio
async def test_missing_bars_use_at_unavailable_ohlcv_reason():
    reader = FakeConn(bars_rows=[{"symbol": "EMPTY", "time": None}])
    result = await run("us", DAY, reader=reader)
    assert result["built"] == 0
    assert result["missing_reasons"] == {"unavailable OHLCV data": 1}


@aio
async def test_compare_detects_stored_rows_when_no_symbols_have_bars():
    stored = {
        "market": "us",
        "symbol": "AAPL",
        "snapshot_date": DAY,
        **{column: None for column in pipeline.VALUE_COLUMNS},
    }
    reader = FakeConn(
        bars_rows=[{"symbol": "EMPTY", "time": None}], stored_rows=[stored]
    )

    result = await run("us", DAY, compare=True, reader=reader)

    assert result["match"] is False
    assert result["missing_in_recompute"] == 1
    assert any("snapshot_date = ANY" in sql for sql in reader.calls)
    assert not any("symbol = ANY" in sql for sql in reader.calls)


def test_us_daily_midnight_is_the_same_session_date_and_cutoff_is_utc():
    raw = bars("AAPL", [10, 11, 12, 13, 14], market="us", volume=10)
    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)
    assert planned[0]["snapshot_date"] == DAY
    assert store.cutoff_timestamp("us", DAY) == datetime.combine(
        DAY + timedelta(days=1), time.min, tzinfo=UTC
    )
    assert "AT TIME ZONE 'UTC'" in store.bars_sql("us")


def test_kr_default_date_uses_sessions_on_weekends_and_holidays():
    from barlab.signals import krx_calendar

    saturday_morning = datetime(2026, 12, 12, 10, tzinfo=ZoneInfo("Asia/Seoul"))
    assert _expected_baseline_date("kr", saturday_morning) == date(2026, 12, 11)
    holiday_evening = datetime(2026, 6, 3, 17, tzinfo=ZoneInfo("Asia/Seoul"))
    expected = krx_calendar.previous_trading_session(date(2026, 6, 3))
    assert _expected_baseline_date("kr", holiday_evening) == expected
    monday_before_close = datetime(2026, 12, 14, 10, tzinfo=ZoneInfo("Asia/Seoul"))
    assert _expected_baseline_date("kr", monday_before_close) == date(2026, 12, 11)


@aio
async def test_compare_is_read_only_and_reports_payload_differences():
    raw = bars("AAPL", [100, 101, 102, 103, 104, 105], market="us", volume=10)
    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)
    stored = dict(planned[0], latest_close=Decimal("999"))
    reader = FakeConn(
        bars_rows=[{"symbol": "AAPL", **row} for row in raw], stored_rows=[stored]
    )
    writer = FakeConn()

    result = await run("us", DAY, compare=True, reader=reader, writer=writer)

    assert result["match"] is False
    assert result["differing"] == 1
    assert result["differing_examples"][0]["fields"][0]["field"] == "latest_close"
    assert writer.executions == []
    assert sum("candles_1d" in sql for sql in reader.calls) == 1


def test_upsert_column_set_matches_at_repository():
    sql = store.upsert_sql()
    for column in pipeline.VALUE_COLUMNS:
        assert f"{column} = EXCLUDED.{column}" in sql
    for column in (
        "market = EXCLUDED.market",
        "symbol = EXCLUDED.symbol",
        "snapshot_date = EXCLUDED.snapshot_date",
    ):
        assert column not in sql
    assert "computed_at = clock_timestamp()" in sql
    assert "updated_at = clock_timestamp()" in sql


def test_bars_sql_casts_cutoff_to_timestamptz():
    for market in ("kr", "us"):
        sql = store.bars_sql(market)
        assert "$1::timestamptz - interval '90 days'" in sql
        assert "c.time < $1::timestamptz" in sql


def test_quantize_value_matches_at_column_scales():
    assert pipeline.quantize_value(
        "change_rate", Decimal("0.9900990099009900990099009901")
    ) == Decimal("0.9901")
    assert pipeline.quantize_value("week_change_rate", Decimal("0.1461988")) == Decimal(
        "0.1462"
    )
    assert pipeline.quantize_value("latest_close", Decimal("102")) == Decimal(
        "102.000000"
    )
    assert pipeline.quantize_value("daily_turnover", Decimal("102000")) == Decimal(
        "102000.00"
    )
    assert pipeline.quantize_value("market_cap", Decimal("123.456")) == Decimal(
        "123.46"
    )
    # Half away from zero, like PostgreSQL numeric assignment.
    assert pipeline.quantize_value("change_rate", Decimal("-47.77775")) == Decimal(
        "-47.7778"
    )
    assert pipeline.quantize_value("consecutive_up_days", 3) == 3
    assert pipeline.quantize_value("closes_window", [1.0]) == [1.0]
    assert pipeline.quantize_value("change_rate", None) is None


@aio
async def test_compare_ignores_sub_scale_precision_differences():
    raw = bars("AAPL", [100, 101, 102, 103, 104, 105], market="us", volume=10)
    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)
    assert planned[0]["change_rate"] != Decimal("0.9615")
    stored = dict(
        planned[0],
        latest_close=Decimal("105.000000"),
        change_rate=Decimal("0.9615"),
        week_change_rate=Decimal("3.9604"),
        daily_turnover=Decimal("1050.00"),
    )
    reader = FakeConn(
        bars_rows=[{"symbol": "AAPL", **row} for row in raw], stored_rows=[stored]
    )

    result = await run("us", DAY, compare=True, reader=reader)

    assert result["match"] is True
    assert result["differing"] == 0


@aio
async def test_compare_still_reports_value_differences_at_scale():
    raw = bars("AAPL", [100, 101, 102, 103, 104, 105], market="us", volume=10)
    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)
    stored = dict(pipeline.quantize_row(planned[0]), latest_close=Decimal("104.000000"))
    reader = FakeConn(
        bars_rows=[{"symbol": "AAPL", **row} for row in raw], stored_rows=[stored]
    )

    result = await run("us", DAY, compare=True, reader=reader)

    assert result["match"] is False
    assert result["differing"] == 1
    assert result["differing_examples"][0]["fields"] == [
        {
            "field": "latest_close",
            "stored": "104.000000",
            "recomputed": "105.000000",
        }
    ]


def test_changed_rows_ignores_sub_scale_and_returns_at_scale_rows():
    raw = bars("AAPL", [100, 101, 102, 103, 104, 105], market="us", volume=10)
    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)
    stored_row = dict(
        planned[0],
        latest_close=Decimal("105.000000"),
        change_rate=Decimal("0.9615"),
        week_change_rate=Decimal("3.9604"),
        daily_turnover=Decimal("1050.00"),
    )
    stored = {("AAPL", DAY): stored_row}

    assert store.changed_rows(planned, stored) == []

    (changed,) = store.changed_rows(
        planned, {("AAPL", DAY): dict(stored_row, latest_close=Decimal("104"))}
    )
    assert changed["latest_close"] == Decimal("105.000000")
    assert changed["change_rate"] == Decimal("0.9615")
    assert changed["daily_turnover"] == Decimal("1050.00")


def test_us_wide_numeric_close_builds_exactly():
    big = Decimal("123456789012345678901234567890.123456789012345")
    raw = bars("AAPL", [10, 11, 12, 13, 14], market="us", volume=10)
    raw[-1] = {**raw[-1], "close": big}

    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)

    assert len(planned) == 1
    assert planned[0]["latest_close"] == big
    assert planned[0]["change_amount"] == big - Decimal(14)


def test_us_wide_numeric_volume_and_value_build_exactly():
    big_price = Decimal("123456789012345678901234567890.123456789012345")
    big_volume = Decimal("123456789012345678901234567890")
    raw = bars("AAPL", [10, 11, 12, 13, 14], market="us", volume=10)
    for row in raw:
        row.update(
            {
                "open": Decimal(10),
                "high": Decimal(11),
                "low": Decimal(9),
                "value": Decimal(100),
            }
        )
    raw[-1] = {
        **raw[-1],
        "open": big_price,
        "high": big_price,
        "low": big_price,
        "close": big_price,
        "volume": big_volume,
        "value": big_price,
    }

    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)

    assert len(planned) == 1
    assert planned[0]["latest_close"] == big_price
    assert planned[0]["daily_volume"] == int(big_volume)
    assert planned[0]["daily_turnover"] == big_price * big_volume


@aio
async def test_compare_and_changed_rows_handle_wide_us_volume_and_value():
    big_price = Decimal("123456789012345678901234567890.123456789012345")
    big_volume = Decimal("123456789012345678901234567890")
    raw = bars("AAPL", [10, 11, 12, 13, 14], market="us", volume=10)
    for row in raw:
        row.update(
            {
                "open": Decimal(10),
                "high": Decimal(11),
                "low": Decimal(9),
                "value": Decimal(100),
            }
        )
    raw[-1] = {
        **raw[-1],
        "open": big_price,
        "high": big_price,
        "low": big_price,
        "close": big_price,
        "volume": big_volume,
        "value": big_price,
    }
    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)
    stored = pipeline.quantize_row(planned[0])
    reader = FakeConn(
        bars_rows=[{"symbol": "AAPL", **row} for row in raw], stored_rows=[stored]
    )

    result = await run("us", DAY, compare=True, reader=reader)

    assert result["match"] is True
    assert result["differing"] == 0
    assert store.changed_rows(planned, {("AAPL", DAY): stored}) == []


def test_quantize_value_handles_wide_values_beyond_default_context():
    big = Decimal("123456789012345678901234567890.12345678901")

    assert pipeline.quantize_value("latest_close", big) == Decimal(
        "123456789012345678901234567890.123457"
    )


@aio
async def test_compare_and_changed_rows_handle_wide_us_close():
    big = Decimal("123456789012345678901234567890.123456789012345")
    raw = bars("AAPL", [10, 11, 12, 13, 14], market="us", volume=10)
    raw[-1] = {**raw[-1], "close": big}
    planned, _ = pipeline.build_snapshots("us", raw, today=DAY)
    stored = pipeline.quantize_row(planned[0])
    reader = FakeConn(
        bars_rows=[{"symbol": "AAPL", **row} for row in raw], stored_rows=[stored]
    )

    result = await run("us", DAY, compare=True, reader=reader)

    assert result["match"] is True
    assert result["differing"] == 0
    assert store.changed_rows(planned, {("AAPL", DAY): stored}) == []
