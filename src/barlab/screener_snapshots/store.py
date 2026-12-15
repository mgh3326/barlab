"""PI reads and the changed-only writer for invest_screener_snapshots."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from barlab.screener_snapshots.pipeline import VALUE_COLUMNS, quantize_row

AT_PI_WRITE_DSN = "AT_PI_WRITE_DSN"

_TABLES = {
    "kr": ("kr_symbol_universe", "kr_candles_1d", "venue", "KRX", "Asia/Seoul"),
    "us": ("us_symbol_universe", "us_candles_1d", "exchange", None, "UTC"),
}
_SNAPSHOT_VALUE_SELECT = ", ".join(VALUE_COLUMNS)


def bars_sql(market: str) -> str:
    """One active-universe + bounded daily-bars query for a market."""
    universe, candles, partition, partition_value, timezone = _TABLES[market]
    if market == "us":
        universe_query = f"SELECT symbol, exchange AS bar_partition FROM public.{universe} WHERE is_active"
        partition_join = f"u.symbol = c.symbol AND u.bar_partition = c.{partition}"
    else:
        universe_query = f"SELECT symbol, '{partition_value}'::text AS bar_partition FROM public.{universe} WHERE is_active"
        partition_join = f"u.symbol = c.symbol AND u.bar_partition = c.{partition}"
    return f"""
        WITH universe AS (
            {universe_query}
        ), ranked AS (
            SELECT c.symbol, c.time, c.open, c.high, c.low, c.close,
                   c.volume, c.value,
                   (c.time AT TIME ZONE '{timezone}')::date AS session_date,
                   row_number() OVER (
                       PARTITION BY c.symbol,
                           (c.time AT TIME ZONE '{timezone}')::date
                       ORDER BY c.time DESC
                   ) AS same_session_rank
            FROM public.{candles} AS c
            JOIN universe AS u ON {partition_join}
            WHERE c.time >= $1::timestamptz - interval '90 days'
              AND c.time < $1::timestamptz
        ), daily AS (
            SELECT *, row_number() OVER (
                PARTITION BY symbol ORDER BY session_date DESC
            ) AS session_rank
            FROM ranked WHERE same_session_rank = 1
        )
        SELECT u.symbol, d.time, d.open, d.high, d.low, d.close, d.volume,
               d.value, d.session_date
        FROM universe AS u
        LEFT JOIN daily AS d ON d.symbol = u.symbol AND d.session_rank <= 30
        ORDER BY u.symbol, d.session_date
    """


def cutoff_timestamp(market: str, day: date) -> datetime:
    timezone = ZoneInfo(_TABLES[market][4])
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=timezone)


async def load_bars(
    conn: Any, market: str, day: date
) -> tuple[list[str], list[dict[str, Any]]]:
    rows = await conn.fetch(bars_sql(market), cutoff_timestamp(market, day))
    symbols = sorted({row["symbol"] for row in rows})
    bars = [dict(row) for row in rows if row["time"] is not None]
    return symbols, bars


async def load_stored(
    conn: Any,
    market: str,
    snapshots: list[dict[str, Any]],
    requested_date: date,
) -> dict[tuple[str, date], dict[str, Any]]:
    dates = sorted({requested_date, *(row["snapshot_date"] for row in snapshots)})
    rows = await conn.fetch(
        f"SELECT market, symbol, snapshot_date, {_SNAPSHOT_VALUE_SELECT} "
        "FROM public.invest_screener_snapshots "
        "WHERE market = $1 AND snapshot_date = ANY($2::date[])",
        market,
        dates,
    )
    return {(row["symbol"], row["snapshot_date"]): dict(row) for row in rows}


async def connect_writer() -> Any:
    dsn = os.environ.get(AT_PI_WRITE_DSN)
    if not dsn:
        raise RuntimeError(f"{AT_PI_WRITE_DSN} is not set")
    import asyncpg

    try:
        return await asyncpg.connect(dsn)
    except Exception:
        raise ConnectionError("pi write database connection failed") from None


def changed_rows(
    snapshots: list[dict[str, Any]],
    stored: dict[tuple[str, date], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Rows that differ from storage, quantized to the stored AT column scale.

    Both sides compare quantized so sub-scale digits neither report as changes
    nor churn writes; returned rows carry at-scale values for the upsert.
    """

    def normalized(value: Any) -> Any:
        if isinstance(value, list):
            return value
        if isinstance(value, str) and value[:1] == "[":
            return json.loads(value)
        return value

    changed = []
    for row in snapshots:
        rounded = quantize_row(row)
        prior = stored.get((row["symbol"], row["snapshot_date"]))
        if prior is None or any(
            normalized(quantize_row(prior).get(column))
            != normalized(rounded.get(column))
            for column in VALUE_COLUMNS
        ):
            changed.append(rounded)
    return changed


def _args(row: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(
        json.dumps(row[column], sort_keys=True)
        if column == "closes_window"
        else row[column]
        for column in ("market", "symbol", "snapshot_date", *VALUE_COLUMNS)
    )


def upsert_sql() -> str:
    columns = ("market", "symbol", "snapshot_date", *VALUE_COLUMNS)
    placeholders = ", ".join(f"${index}" for index in range(1, len(columns) + 1))
    updates = ", ".join(f"{column} = EXCLUDED.{column}" for column in VALUE_COLUMNS)
    return (
        f"INSERT INTO public.invest_screener_snapshots ({', '.join(columns)}) "
        f"VALUES ({placeholders}) "
        "ON CONFLICT (market, symbol, snapshot_date) DO UPDATE SET "
        f"{updates}, computed_at = clock_timestamp(), updated_at = clock_timestamp()"
    )


async def write_changed(conn: Any, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    async with conn.transaction():
        await conn.executemany(upsert_sql(), [_args(row) for row in rows])
    return len(rows)
