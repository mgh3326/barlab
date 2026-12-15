"""Bulk input read and append-only persistence for indicator v2."""

import json
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from itertools import batched
from zoneinfo import ZoneInfo

import asyncpg
import polars as pl

from .metrics import NUMERIC_FIELDS
from .pipeline import BAR_SCHEMA, DEFINITION_VERSION, IDENTITY, KEY, BarKey, Row
from .sessions import ZONE, Market

_OFFICIAL = """
    CASE WHEN o.symbol IS NOT NULL THEN jsonb_build_object(
        'open_price', o.open_price::text, 'high_price', o.high_price::text,
        'low_price', o.low_price::text, 'close_price', o.close_price::text,
        'volume', o.volume::text, 'received_epoch', extract(epoch FROM o.first_received_at)
    ) END
"""
_KR_JOIN = """
    LEFT JOIN public.krx_official_daily o
      ON o.symbol = b.symbol AND o.session_date = (b.time AT TIME ZONE 'Asia/Seoul')::date
     AND o.session_date >= ($1::timestamptz AT TIME ZONE 'Asia/Seoul')::date
     AND o.session_date < ($2::timestamptz AT TIME ZONE 'Asia/Seoul')::date
"""
_FIELDS = (
    *KEY,
    "latest_ingested_at",
    "bars_used",
    "days_since_high52",
    "days_since_low52",
    "missing_reasons",
    "rsi_input_fingerprint",
    "atr_input_fingerprint",
    *NUMERIC_FIELDS,
)
_FILTER = (
    "WHERE market = $1 AND definition_version = $2 AND session_date = ANY($3::date[])"
)
_KEYS_SQL = f"SELECT {', '.join(KEY)} FROM public.daily_indicators {_FILTER}"
_STORED_COLUMNS = ", ".join(
    f"{f}_numeric AS {f}" if f in NUMERIC_FIELDS else f for f in _FIELDS
)
_LATEST_SQL = f"""
    SELECT DISTINCT ON ({", ".join(IDENTITY)}) {_STORED_COLUMNS}
    FROM public.daily_indicators
    {_FILTER}
    ORDER BY {", ".join(IDENTITY)}, computed_at DESC, input_fingerprint DESC
"""
_INSERT_COLUMNS = ", ".join(
    f"{f}_numeric" if f in NUMERIC_FIELDS else f for f in _FIELDS
)
_INSERT_PARAMS = ", ".join(
    f"${i}::text::numeric" if f in NUMERIC_FIELDS else f"${i}"
    for i, f in enumerate(_FIELDS, 1)
)
_INSERT_SQL = f"""
    INSERT INTO public.daily_indicators ({_INSERT_COLUMNS}) VALUES ({_INSERT_PARAMS})
    ON CONFLICT ({", ".join(KEY)}) DO NOTHING
    RETURNING 1
"""


def candle_query(market: Market) -> str:
    table, venue = (
        ("kr_candles_1d", "venue") if market == "kr" else ("us_candles_1d", "exchange")
    )
    official = _OFFICIAL if market == "kr" else "NULL::jsonb"
    join = _KR_JOIN if market == "kr" else ""
    venue_filter = "AND b.venue = 'KRX'" if market == "kr" else ""
    # Render each bar's exact JSONB fragment once. This keeps the PostgreSQL
    # numeric and object key rendering that AT hashes, even for official rows.
    return f"""
        SELECT b.symbol, b.{venue}, b.time, b.ingested_at, b.first_received_at,
               jsonb_build_array(extract(epoch FROM b.time), b.open, b.high, b.low,
                   b.close, b.volume, b.value, extract(epoch FROM b.ingested_at),
                   extract(epoch FROM b.first_received_at), {official})::text
        FROM public.{table} b
        {join}
        WHERE b.time >= $1 AND b.time < $2 {venue_filter}
    """


def _mirror_candle_query(market: Market) -> str:
    table, venue = (
        ("kr_candles_1d", "venue") if market == "kr" else ("us_candles_1d", "exchange")
    )
    join = _KR_JOIN if market == "kr" else ""
    venue_filter = "AND b.venue = 'KRX'" if market == "kr" else ""
    if market == "kr":
        official = (
            "o.symbol AS official_symbol, o.open_price, o.high_price, "
            "o.low_price, o.close_price, o.volume AS official_volume, "
            "o.first_received_at AS official_received_at"
        )
    else:
        official = (
            "NULL AS official_symbol, NULL AS open_price, NULL AS high_price, "
            "NULL AS low_price, NULL AS close_price, NULL AS official_volume, "
            "NULL AS official_received_at"
        )
    return f"""
        SELECT b.symbol, b.{venue}, b.time, b.open, b.high, b.low, b.close,
               b.volume, b.value, b.ingested_at, b.first_received_at, {official}
        FROM public.{table} b
        {join}
        WHERE b.time >= $1 AND b.time < $2 {venue_filter}
        ORDER BY b.symbol, b.{venue}, b.time
    """


def _epoch_text(moment: datetime | None) -> str:
    if moment is None:
        return "null"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    delta = moment.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    value = Decimal(delta.days * 86400 + delta.seconds) + Decimal(
        delta.microseconds
    ).scaleb(-6)
    return format(value, ".6f")


def _numeric_text(value: object) -> str:
    if value is None:
        return "null"
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    if number.is_finite():
        return format(number, "f")
    return json.dumps(str(number))


def _mirror_fragment(row: dict) -> str:
    official = None
    if row["official_symbol"] is not None:
        payload = {
            "open_price": row["open_price"],
            "high_price": row["high_price"],
            "low_price": row["low_price"],
            "close_price": row["close_price"],
            "volume": row["official_volume"],
            "received_epoch": row["official_received_at"],
        }
        fields = []
        for key in sorted(payload, key=lambda name: (len(name), name)):
            value = payload[key]
            if key == "received_epoch":
                encoded = _epoch_text(value)
            elif value is None:
                encoded = "null"
            else:
                encoded = json.dumps(str(value))
            fields.append(f"{json.dumps(key)}: {encoded}")
        official = "{" + ", ".join(fields) + "}"
    parts = [
        _epoch_text(row["time"]),
        _numeric_text(row["open"]),
        _numeric_text(row["high"]),
        _numeric_text(row["low"]),
        _numeric_text(row["close"]),
        _numeric_text(row["volume"]),
        _numeric_text(row["value"]),
        _epoch_text(row["ingested_at"]),
        _epoch_text(row["first_received_at"]),
        official if official is not None else "null",
    ]
    return "[" + ", ".join(parts) + "]"


async def read_bars(
    conn: asyncpg.Connection, market: Market, start: date, end: date
) -> pl.DataFrame:
    zone = ZoneInfo(ZONE[market])
    lower = datetime.combine(start, time.min, zone)
    upper = datetime.combine(end + timedelta(days=1), time.min, zone)
    if getattr(conn, "mirror_enabled", False):
        records = await conn.fetch(_mirror_candle_query(market), lower, upper)
        rows = [
            (
                row["symbol"],
                row["venue" if market == "kr" else "exchange"],
                row["time"],
                row["ingested_at"],
                row["first_received_at"],
                _mirror_fragment(dict(row)).encode(),
            )
            for row in records
        ]
        return pl.DataFrame(rows, schema=BAR_SCHEMA, orient="row")
    cursor = await conn.cursor(candle_query(market), lower, upper)
    chunks = []
    while batch := await cursor.fetch(8192):
        rows = [(*row[:-1], row[-1].encode()) for row in batch]
        chunks.append(pl.DataFrame(rows, schema=BAR_SCHEMA, orient="row"))
    return pl.concat(chunks) if chunks else pl.DataFrame(schema=BAR_SCHEMA)


async def lock_market(conn: asyncpg.Connection, market: Market) -> None:
    # Share the AT transaction lock while both producers can still run.
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtext($1))", f"daily_indicators:{market}"
    )


async def stored_keys(
    conn: asyncpg.Connection, market: Market, days: list[date]
) -> set[BarKey]:
    return {
        tuple(row)
        for row in await conn.fetch(_KEYS_SQL, market, DEFINITION_VERSION, days)
    }


async def latest_rows(
    conn: asyncpg.Connection, market: Market, days: list[date]
) -> list[Row]:
    return [
        dict(row)
        for row in await conn.fetch(_LATEST_SQL, market, DEFINITION_VERSION, days)
    ]


def _insert_args(row: Row) -> tuple:
    serialized = {f: str(row[f]) for f in NUMERIC_FIELDS if row[f] is not None}
    serialized["missing_reasons"] = json.dumps(row["missing_reasons"])
    return tuple(serialized.get(field, row[field]) for field in _FIELDS)


async def insert_rows(conn: asyncpg.Connection, rows: Iterable[Row]) -> int:
    inserted = 0
    for batch in batched(rows, 250):
        inserted += len(
            await conn.fetchmany(_INSERT_SQL, [_insert_args(row) for row in batch])
        )
    return inserted
