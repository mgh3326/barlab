from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from barlab.daily_indicators import store as di_store
from barlab.kr_screener import inputs as screener_inputs
from barlab.mirror.reader import MirrorConnection, source_context
from barlab.mirror.store import ColumnInfo, connect, translate_sql
from barlab.mirror.sync import sync_market
from barlab.patterns import cup_handle
from tests.aio import aio
from tests.test_daily_indicators import fragment

KST = UTC


def col(
    name: str,
    data_type: str = "text",
    precision: int | None = None,
    scale: int | None = None,
) -> ColumnInfo:
    udt = {
        "text": "text",
        "timestamptz": "timestamptz",
        "date": "date",
        "boolean": "bool",
        "bigint": "int8",
        "integer": "int4",
        "numeric": "numeric",
        "double precision": "float8",
    }[data_type]
    return ColumnInfo(name, data_type, udt, precision, scale)


class FakeSource:
    def __init__(self) -> None:
        self.tables: dict[str, dict] = {}
        self.streams: list[tuple[str, tuple]] = []

    def add(self, name: str, columns: list[ColumnInfo], rows: list[tuple], keys):
        self.tables[name] = {"columns": columns, "rows": list(rows), "keys": keys}

    async def table_exists(self, table: str) -> bool:
        return table in self.tables

    async def columns(self, table: str) -> list[ColumnInfo]:
        return list(self.tables[table]["columns"])

    async def unique_key(self, table: str) -> tuple[str, ...] | None:
        return self.tables[table]["keys"]

    async def stream(self, sql: str, *params, batch_size: int = 50_000):
        table = re.search(r'FROM public\."([^"]+)"', sql).group(1)
        self.streams.append((table, params))
        info = self.tables[table]
        names = [column.name for column in info["columns"]]
        rows = list(info["rows"])
        where = re.search(r'WHERE "([^"]+)" >= \$1', sql)
        if where:
            index = names.index(where.group(1))
            rows = [row for row in rows if row[index] >= params[0]]
        order = re.search(r'ORDER BY "([^"]+)"', sql)
        if order:
            index = names.index(order.group(1))
            rows.sort(key=lambda row: row[index])
        for offset in range(0, len(rows), batch_size):
            yield rows[offset : offset + batch_size]


def _kr_tables() -> FakeSource:
    source = FakeSource()
    source.add(
        "kr_candles_1d",
        [
            col("symbol"),
            col("venue"),
            col("time", "timestamptz"),
            col("open", "numeric", 20, 4),
            col("high", "numeric", 20, 4),
            col("low", "numeric", 20, 4),
            col("close", "numeric", 20, 4),
            col("volume", "numeric", 20, 4),
            col("value", "numeric", 20, 4),
            col("ingested_at", "timestamptz"),
            col("first_received_at", "timestamptz"),
        ],
        [
            (
                "005930",
                "KRX",
                datetime(2026, 12, 1, tzinfo=UTC),
                Decimal("1.0000"),
                Decimal("2.0000"),
                Decimal("0.5000"),
                Decimal("1.5000"),
                Decimal("10.0000"),
                Decimal("15.0000"),
                datetime(2026, 12, 2, tzinfo=UTC),
                datetime(2026, 12, 1, 23, tzinfo=UTC),
            ),
            (
                "005930",
                "KRX",
                datetime(2026, 12, 2, tzinfo=UTC),
                Decimal("1.1000"),
                Decimal("2.1000"),
                Decimal("0.6000"),
                Decimal("1.6000"),
                Decimal("11.0000"),
                Decimal("16.0000"),
                datetime(2026, 12, 3, tzinfo=UTC),
                datetime(2026, 12, 2, 23, tzinfo=UTC),
            ),
            (
                "005930",
                "KRX",
                datetime(2026, 12, 3, tzinfo=UTC),
                Decimal("1.2000"),
                Decimal("2.2000"),
                Decimal("0.7000"),
                Decimal("1.7000"),
                Decimal("12.0000"),
                Decimal("17.0000"),
                datetime(2026, 12, 4, tzinfo=UTC),
                datetime(2026, 12, 3, 23, tzinfo=UTC),
            ),
        ],
        ("symbol", "venue", "time"),
    )
    source.add(
        "kr_candles_1d_revisions",
        [
            col("id", "bigint"),
            col("symbol"),
            col("venue"),
            col("time", "timestamptz"),
            col("observed_at", "timestamptz"),
            col("prev_close", "numeric", 20, 4),
            col("prev_high", "numeric", 20, 4),
            col("prev_low", "numeric", 20, 4),
            col("prev_volume", "numeric", 20, 4),
            col("prev_ingested_at", "timestamptz"),
        ],
        [
            (
                1,
                "005930",
                "KRX",
                datetime(2026, 12, 3, tzinfo=UTC),
                datetime(2026, 12, 10, 3, tzinfo=UTC),
                Decimal("1.1000"),
                Decimal("2.0000"),
                Decimal("0.5000"),
                Decimal("10.0000"),
                datetime(2026, 12, 4, tzinfo=UTC),
            ),
            (
                2,
                "005930",
                "KRX",
                datetime(2026, 12, 2, tzinfo=UTC),
                datetime(2026, 12, 10, 2, tzinfo=UTC),
                Decimal("1.0000"),
                Decimal("2.0000"),
                Decimal("0.5000"),
                Decimal("9.0000"),
                datetime(2026, 12, 3, tzinfo=UTC),
            ),
        ],
        ("id",),
    )
    minutes = [
        (0, 1, 2, 0.8, 1.2, 10, 10),
        (30, 1.2, 1.5, 0.7, 1.4, 20, 20),
        (59, 1.4, 1.6, 1.1, 1.3, 30, 30),
        (60, 2, 3, 1, 2.5, 40, 40),
        (120, 3, 4, 2, 3.5, 50, 50),
        (239, 4, 5, 3, 4.5, 60, 60),
    ]
    source.add(
        "kr_candles_1m_evidence",
        [
            col("venue"),
            col("symbol"),
            col("time", "timestamptz"),
            col("open", "numeric", 20, 4),
            col("high", "numeric", 20, 4),
            col("low", "numeric", 20, 4),
            col("close", "numeric", 20, 4),
            col("volume", "numeric", 20, 4),
            col("value", "numeric", 20, 4),
            col("first_received_at", "timestamptz"),
            col("retrieved_at", "timestamptz"),
        ],
        [
            (
                "KRX",
                "005930",
                datetime(2026, 12, 1, 0, 0, tzinfo=UTC) + timedelta(minutes=minute),
                Decimal(str(open_)),
                Decimal(str(high)),
                Decimal(str(low)),
                Decimal(str(close)),
                Decimal(str(volume)),
                Decimal(str(value)),
                datetime(2026, 12, 1, 1, tzinfo=UTC) + timedelta(minutes=minute),
                datetime(2026, 12, 1, 1, 5, tzinfo=UTC) + timedelta(minutes=minute),
            )
            for minute, open_, high, low, close, volume, value in minutes
        ],
        ("venue", "symbol", "time", "retrieved_at"),
    )
    source.add(
        "kr_symbol_universe",
        [
            col("symbol"),
            col("exchange"),
            col("security_type"),
            col("is_active", "boolean"),
            col("updated_at", "timestamptz"),
        ],
        [
            (
                "005930",
                "KOSPI",
                "STOCK",
                True,
                datetime(2026, 12, 1, tzinfo=UTC),
            )
        ],
        ("symbol",),
    )
    source.add(
        "krx_official_daily",
        [
            col("symbol"),
            col("market"),
            col("session_date", "date"),
            col("open_price", "numeric", 20, 4),
            col("high_price", "numeric", 20, 4),
            col("low_price", "numeric", 20, 4),
            col("close_price", "numeric", 20, 4),
            col("volume", "numeric", 20, 4),
            col("first_received_at", "timestamptz"),
        ],
        [
            (
                "005930",
                "kospi",
                date(2026, 12, 1),
                Decimal("1.0000"),
                Decimal("2.0000"),
                Decimal("0.5000"),
                Decimal("1.5000"),
                Decimal("10.0000"),
                datetime(2026, 12, 2, tzinfo=UTC),
            )
        ],
        ("symbol", "session_date", "market"),
    )
    return source


@aio
async def test_sync_full_incremental_idempotent_records_watermarks_and_pit(tmp_path):
    source = _kr_tables()
    path = tmp_path / "barlab.duckdb"

    first = await sync_market(source, market="kr", path=path)
    modes = {item["table"]: item["mode"] for item in first["tables"]}
    assert modes["kr_candles_1d"] == "full"
    assert modes["kr_symbol_universe"] == "snapshot"
    assert modes["kr_candles_1h"] == "derived_full"
    assert all(params == () for _, params in source.streams)

    conn = connect(path)
    try:
        rows = conn.execute(
            "SELECT symbol, venue, time, close, ingested_at, first_received_at "
            "FROM public.kr_candles_1d ORDER BY time"
        ).fetchall()
        assert len(rows) == 3
        assert rows[0][4] == datetime(2026, 12, 2, tzinfo=UTC)
        assert rows[0][5] == datetime(2026, 12, 1, 23, tzinfo=UTC)

        revision = conn.execute(
            "SELECT id, observed_at FROM public.kr_candles_1d_revisions ORDER BY id"
        ).fetchall()
        assert revision == [
            (1, datetime(2026, 12, 10, 3, tzinfo=UTC)),
            (2, datetime(2026, 12, 10, 2, tzinfo=UTC)),
        ]

        hourly = conn.execute(
            "SELECT venue, symbol, time, open, high, low, close, volume, value "
            "FROM public.kr_candles_1h ORDER BY time"
        ).fetchall()
        bucket = hourly[0]
        assert bucket[0] == "KRX" and bucket[1] == "005930"
        assert bucket[2] == datetime(2026, 12, 1, 0, tzinfo=UTC)
        assert bucket[3:] == (1.0, 2.0, 0.7, 1.3, 60.0, 60.0)
        four_hour = conn.execute(
            "SELECT time, open, close FROM public.kr_candles_4h ORDER BY time"
        ).fetchall()
        assert four_hour == [(datetime(2026, 11, 30, 23, tzinfo=UTC), 1.0, 3.5)]

        state = dict(
            conn.execute(
                "SELECT table_name, watermark FROM mirror_meta.sync_state"
            ).fetchall()
        )
        assert state["kr_candles_1d"] == "2026-12-04T00:00:00+00:00"
        assert state["kr_candles_1d_revisions"] == "2"
        runs = conn.execute(
            "SELECT table_name, mode, watermark_before, watermark_after, rows_read "
            "FROM mirror_meta.sync_runs WHERE table_name = 'kr_candles_1d' "
            "ORDER BY run_id"
        ).fetchall()
        assert len(runs) == 1 and runs[0][1] == "full"
        assert runs[0][2] is None
        assert runs[0][3] == "2026-12-04T00:00:00+00:00"
        assert runs[0][4] == 3
    finally:
        conn.close()

    source.streams.clear()
    # Re-read overlap: change the 12-02 row inside the one-day overlap and add
    # a new 12-04 row; add revision 3 and a later minute.
    candles = source.tables["kr_candles_1d"]["rows"]
    candles[1] = (
        *candles[1][:6],
        Decimal("9.9900"),
        *candles[1][7:9],
        datetime(2026, 12, 3, 23, tzinfo=UTC),
        candles[1][10],
    )
    candles.append(
        (
            "005930",
            "KRX",
            datetime(2026, 12, 4, tzinfo=UTC),
            Decimal("1.3000"),
            Decimal("2.3000"),
            Decimal("0.8000"),
            Decimal("1.8000"),
            Decimal("13.0000"),
            Decimal("18.0000"),
            datetime(2026, 12, 5, tzinfo=UTC),
            datetime(2026, 12, 4, 23, tzinfo=UTC),
        )
    )
    source.tables["kr_candles_1d_revisions"]["rows"].append(
        (
            3,
            "005930",
            "KRX",
            datetime(2026, 12, 4, tzinfo=UTC),
            datetime(2026, 12, 11, tzinfo=UTC),
            Decimal("1.2000"),
            Decimal("2.2000"),
            Decimal("0.7000"),
            Decimal("12.0000"),
            datetime(2026, 12, 5, tzinfo=UTC),
        )
    )
    minute_rows = source.tables["kr_candles_1m_evidence"]["rows"]
    minute_rows.append(
        (
            "KRX",
            "005930",
            datetime(2026, 12, 1, 1, 59, tzinfo=UTC),
            Decimal("2.5000"),
            Decimal("3.0000"),
            Decimal("2.4000"),
            Decimal("2.8000"),
            Decimal("70.0000"),
            Decimal("70.0000"),
            datetime(2026, 12, 1, 6, tzinfo=UTC),
            datetime(2026, 12, 1, 6, tzinfo=UTC),
        )
    )

    second = await sync_market(source, market="kr", path=path)
    streams = dict(source.streams)
    assert streams["kr_candles_1d"] == (datetime(2026, 12, 3, tzinfo=UTC),)
    assert streams["kr_candles_1d_revisions"] == (-98,)
    assert streams["kr_candles_1m_evidence"] == (
        datetime(2026, 12, 1, 4, 4, tzinfo=UTC),
    )
    modes = {item["table"]: item["mode"] for item in second["tables"]}
    assert modes["kr_candles_1d"] == "incremental"
    assert modes["kr_candles_1h"] == "derived_incremental"

    conn = connect(path)
    try:
        rows = conn.execute(
            "SELECT time, close FROM public.kr_candles_1d ORDER BY time"
        ).fetchall()
        assert len(rows) == 4
        assert rows[1] == (datetime(2026, 12, 2, tzinfo=UTC), "9.9900")
        assert (
            conn.execute(
                "SELECT count(*) FROM public.kr_candles_1d_revisions"
            ).fetchone()[0]
            == 3
        )
        hourly = conn.execute(
            "SELECT time, close FROM public.kr_candles_1h ORDER BY time"
        ).fetchall()
        assert hourly[0] == (datetime(2026, 12, 1, 0, tzinfo=UTC), 1.3)
        assert (datetime(2026, 12, 1, 1, tzinfo=UTC), 2.8) in hourly
        assert (
            conn.execute(
                "SELECT watermark FROM mirror_meta.sync_state "
                "WHERE table_name = 'kr_candles_1d'"
            ).fetchone()[0]
            == "2026-12-05T00:00:00+00:00"
        )
    finally:
        conn.close()

    third = await sync_market(source, market="kr", path=path)
    assert len(third["tables"]) == len(second["tables"])
    conn = connect(path)
    try:
        assert (
            conn.execute("SELECT count(*) FROM public.kr_candles_1d").fetchone()[0] == 4
        )
    finally:
        conn.close()


@aio
async def test_point_in_time_revision_query_matches_observed_at(tmp_path):
    source = _kr_tables()
    # Keep only the candle and its observed revision.
    source.tables = {
        name: source.tables[name]
        for name in ("kr_candles_1d", "kr_candles_1d_revisions")
    }
    path = tmp_path / "barlab.duckdb"
    await sync_market(source, market="kr", path=path)

    cutoff = datetime(2026, 12, 10, 2, tzinfo=UTC)
    mirror = MirrorConnection(path)
    try:
        rows = await mirror.fetch(
            screener_inputs._BARS,
            datetime(2026, 11, 1, tzinfo=UTC),
            datetime(2026, 12, 11, tzinfo=UTC),
            cutoff,
            ["005930"],
        )
    finally:
        await mirror.close()
    by_time = {row["time"]: row for row in rows}
    latest = by_time[datetime(2026, 12, 3, tzinfo=UTC)]
    # The current row was written at 12-04 (before the cutoff) and revision 1
    # was observed after the cutoff, so the PIT answer is the current close.
    assert latest["close"] == "1.7000"
    assert latest["ingested_at"] == datetime(2026, 12, 4, tzinfo=UTC)

    later = datetime(2026, 12, 4, tzinfo=UTC)
    mirror = MirrorConnection(path)
    try:
        rows = await mirror.fetch(
            screener_inputs._BARS,
            datetime(2026, 12, 3, tzinfo=UTC),
            datetime(2026, 12, 4, tzinfo=UTC),
            later,
            ["005930"],
        )
    finally:
        await mirror.close()
    latest = rows[0]
    # With the cutoff at the current row's write time and before the revision
    # observation, the PIT answer is the revision's previous close.
    assert latest["close"] == "1.1000"
    assert latest["first_received_at"] == datetime(2026, 12, 3, 23, tzinfo=UTC)


@aio
async def test_daily_indicator_fragments_match_postgres_jsonb_text(tmp_path):
    source = FakeSource()
    bar_time = datetime(2026, 11, 27, tzinfo=UTC)
    ingested = bar_time + timedelta(hours=6)
    received = bar_time + timedelta(hours=5)
    prices = [
        Decimal("100.01000000000000000003"),
        Decimal("102.01000000000000000003"),
        Decimal("98.01000000000000000003"),
        Decimal("100.26000000000000000003"),
        Decimal("1000"),
        Decimal("100260"),
    ]
    payload = fragment(bar_time, prices, ingested, received, None)
    source.add(
        "us_candles_1d",
        [
            col("symbol"),
            col("exchange"),
            col("time", "timestamptz"),
            col("open", "numeric", 38, 20),
            col("high", "numeric", 38, 20),
            col("low", "numeric", 38, 20),
            col("close", "numeric", 38, 20),
            col("volume", "numeric", 38, 20),
            col("value", "numeric", 38, 20),
            col("ingested_at", "timestamptz"),
            col("first_received_at", "timestamptz"),
        ],
        [
            (
                "AAPL",
                "NASD",
                bar_time,
                *prices,
                ingested,
                received,
            )
        ],
        ("symbol", "exchange", "time"),
    )
    path = tmp_path / "barlab.duckdb"
    await sync_market(source, market="us", path=path)

    mirror = MirrorConnection(path)
    try:
        mirror_frame = await di_store.read_bars(
            mirror, "us", date(2026, 11, 27), date(2026, 11, 27)
        )
    finally:
        await mirror.close()
    assert mirror_frame["fragment"].to_list() == [payload]


class _FakePi:
    def __init__(self, rows):
        self.rows = rows

    async def fetch(self, sql, *args):
        return [
            {
                "symbol": row[0],
                "time": row[2],
                "open": float(row[3]),
                "high": float(row[4]),
                "low": float(row[5]),
                "close": float(row[6]),
                "volume": float(row[7]),
                "value": float(row[8]),
            }
            for row in self.rows
        ]


def test_compare_source_patterns_cli_matches_and_reports_differences(
    tmp_path, monkeypatch, capsys
):
    source = _kr_tables()
    # Keep just candles so the pattern read covers the mirrored table.
    source.tables = {"kr_candles_1d": source.tables["kr_candles_1d"]}
    path = tmp_path / "barlab-data" / "barlab.duckdb"
    path.parent.mkdir(parents=True)
    asyncio.run(sync_market(source, market="kr", path=path))
    monkeypatch.setenv("BARLAB_DATA_DIR", str(path.parent))

    fake_pi = _FakePi(source.tables["kr_candles_1d"]["rows"])

    @asynccontextmanager
    async def reader():
        yield fake_pi

    monkeypatch.setattr(cup_handle, "pi_read_transaction", reader)
    with source_context(None):
        code = cup_handle.main(
            ["--market", "kr", "--timeframe", "1d", "--compare-source"]
        )
    out = capsys.readouterr().out.strip().splitlines()
    summary = json.loads(out[-1])
    assert code == 0 and summary["match"] is True

    async def shifted_fetch(sql, *args):
        rows = await _FakePi.fetch(fake_pi, sql, *args)
        rows[0]["close"] = 99.0
        return rows

    fake_pi.fetch = shifted_fetch
    with source_context(None):
        code = cup_handle.main(
            ["--market", "kr", "--timeframe", "1d", "--compare-source"]
        )
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and summary["match"] is False


@aio
async def test_crypto_minutes_aggregate_with_venue_market_and_quote_value(tmp_path):
    source = FakeSource()
    source.add(
        "crypto_candles_1m",
        [
            col("venue"),
            col("market"),
            col("symbol"),
            col("time_utc", "timestamptz"),
            col("open", "numeric", 30, 8),
            col("high", "numeric", 30, 8),
            col("low", "numeric", 30, 8),
            col("close", "numeric", 30, 8),
            col("volume", "numeric", 30, 8),
            col("quote_volume", "numeric", 30, 8),
            col("source"),
            col("first_received_at", "timestamptz"),
        ],
        [
            (
                "BINANCE_SPOT",
                "USDT",
                "BTCUSDT",
                datetime(2026, 12, 1, 0, minute, tzinfo=UTC),
                *[Decimal(value) for value in ("100", "110", "99", "105", "2", "210")],
                "BINANCE_ARCHIVE",
                datetime(2026, 12, 1, 0, tzinfo=UTC) + timedelta(minutes=minute + 1),
            )
            for minute in (0, 30, 59)
        ],
        ("venue", "market", "symbol", "time_utc", "source"),
    )
    path = tmp_path / "barlab.duckdb"
    result = await sync_market(source, market="crypto", path=path)
    table_names = {item["table"] for item in result["tables"]}
    assert "crypto_candles_1h" in table_names
    conn = connect(path)
    try:
        rows = conn.execute(
            "SELECT venue, market, symbol, time, open, high, low, close, "
            "volume, value FROM public.crypto_candles_1h"
        ).fetchall()
    finally:
        conn.close()
    assert rows == [
        (
            "BINANCE_SPOT",
            "USDT",
            "BTCUSDT",
            datetime(2026, 12, 1, 0, tzinfo=UTC),
            100.0,
            110.0,
            99.0,
            105.0,
            6.0,
            630.0,
        )
    ]


def test_translate_sql_adapts_postgres_timestamp_and_empty_select():
    sql = "SELECT FROM public.t WHERE a >= statement_timestamp()"
    assert translate_sql(sql) == "SELECT 1 FROM public.t WHERE a >= now()"


def test_sync_cli_parses_market_and_data_dir(tmp_path):
    from barlab.mirror.__main__ import _parser

    args = _parser().parse_args(
        ["sync", "--market", "crypto", "--data-dir", str(tmp_path)]
    )
    assert args.market == "crypto" and args.data_dir == tmp_path
    assert args.full is False
