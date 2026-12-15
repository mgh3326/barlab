"""Incremental pi-to-local sync and local 1h/4h aggregation."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from .store import (
    ColumnInfo,
    connect,
    create_table,
    ensure_meta,
    qualified,
    quote,
    read_columns,
    store_path,
    upsert_rows,
)
from .tables import DERIVED_BARS, TableSpec, specs_for


class MirrorSource(Protocol):
    async def table_exists(self, table: str) -> bool: ...

    async def columns(self, table: str) -> list[ColumnInfo]: ...

    async def unique_key(self, table: str) -> tuple[str, ...] | None: ...

    def stream(
        self, sql: str, *params: Any, batch_size: int = 50_000
    ) -> AsyncIterator[list[Sequence[Any]]]: ...


@dataclass(frozen=True)
class TableSync:
    table: str
    market: str
    mode: str
    watermark_column: str | None
    watermark_before: str | None
    watermark_after: str | None
    rows_read: int
    rows_written: int
    rows_total: int
    since: Any = None


class PiSource:
    """asyncpg-backed source used by the real sync command."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn

    async def table_exists(self, table: str) -> bool:
        return bool(
            await self.conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = $1)",
                table,
            )
        )

    async def columns(self, table: str) -> list[ColumnInfo]:
        rows = await self.conn.fetch(
            "SELECT column_name, data_type, udt_name, numeric_precision, "
            "numeric_scale FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = $1 "
            "ORDER BY ordinal_position",
            table,
        )
        return [
            ColumnInfo(
                name=row["column_name"],
                data_type=row["data_type"],
                udt_name=row["udt_name"] or "",
                numeric_precision=row["numeric_precision"],
                numeric_scale=row["numeric_scale"],
            )
            for row in rows
        ]

    async def unique_key(self, table: str) -> tuple[str, ...] | None:
        rows = await self.conn.fetch(
            """
            SELECT a.attname
            FROM pg_index i
            JOIN LATERAL unnest(i.indkey::smallint[]) WITH ORDINALITY
              AS k(attnum, ord) ON true
            JOIN pg_attribute a
              ON a.attrelid = i.indrelid AND a.attnum = k.attnum
            WHERE i.indrelid = to_regclass(format('public.%I', $1))
              AND i.indisprimary
            ORDER BY k.ord
            """,
            table,
        )
        keys = tuple(row["attname"] for row in rows)
        return keys or None

    async def stream(
        self, sql: str, *params: Any, batch_size: int = 50_000
    ) -> AsyncIterator[list[Sequence[Any]]]:
        cursor = await self.conn.cursor(sql, *params)
        while batch := await cursor.fetch(batch_size):
            yield [tuple(row) for row in batch]


_KEY_CANDIDATES: dict[str, tuple[tuple[str, ...], ...]] = {
    "kr_candles_1m_evidence": (
        ("venue", "symbol", "time_utc", "source"),
        ("venue", "symbol", "time", "source"),
        ("exchange", "symbol", "time_utc", "source"),
        ("exchange", "symbol", "time", "source"),
        ("symbol", "time_utc", "source"),
        ("symbol", "time", "source"),
        ("symbol", "time_utc"),
        ("symbol", "time"),
    ),
    "us_candles_1m_evidence": (
        ("venue", "symbol", "time_utc", "source"),
        ("venue", "symbol", "time", "source"),
        ("exchange", "symbol", "time_utc", "source"),
        ("exchange", "symbol", "time", "source"),
        ("symbol", "time_utc", "source"),
        ("symbol", "time", "source"),
        ("symbol", "time_utc"),
        ("symbol", "time"),
    ),
    "crypto_candles_1m": (
        ("venue", "market", "symbol", "time_utc", "source"),
        ("venue", "market", "symbol", "time_utc"),
    ),
    "crypto_candles_1d": (
        ("instrument_id", "time"),
        ("instrument_id", "time", "is_closed"),
    ),
    "kr_symbol_universe": (("symbol",), ("symbol", "exchange")),
    "us_symbol_universe": (("symbol", "exchange"), ("symbol",)),
    "krx_official_daily": (
        ("symbol", "session_date", "market"),
        ("symbol", "session_date"),
    ),
    "crypto_instruments": (("id",),),
}


def _resolve_keys(
    source: MirrorSource,
    spec: TableSpec,
    available: set[str],
) -> tuple[str, ...]:
    candidates: list[tuple[str, ...]] = []
    if spec.keys:
        candidates.append(spec.keys)
    candidates.extend(_KEY_CANDIDATES.get(spec.name, ()))
    for candidate in candidates:
        if candidate and set(candidate) <= available:
            return candidate
    return ()


def _parse_watermark(value: str | None, column: ColumnInfo | None) -> Any:
    if value is None or column is None:
        return None
    data_type = column.data_type.lower()
    if "int" in data_type or data_type in {"numeric", "decimal"}:
        try:
            return int(value)
        except ValueError:
            return value
    if "timestamp" in data_type:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    return value


def _format_watermark(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    return str(value)


def _lower_bound(previous: Any, overlap: timedelta | int | None) -> Any:
    if previous is None or overlap is None:
        return previous
    if isinstance(overlap, timedelta) and isinstance(previous, datetime):
        return previous - overlap
    if isinstance(overlap, int):
        return int(previous) - overlap
    return previous


def _next_run_id(conn: Any) -> int:
    row = conn.execute("SELECT nextval('mirror_meta.sync_run_id')").fetchone()
    return int(row[0])


def _record_run(
    conn: Any,
    *,
    table: str,
    market: str,
    mode: str,
    watermark_column: str | None,
    watermark_before: str | None,
    watermark_after: str | None,
    overlap_start: str | None,
    rows_read: int,
    rows_written: int,
    rows_total: int,
    started_at: datetime,
    error: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO mirror_meta.sync_runs VALUES "
        "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            _next_run_id(conn),
            table,
            market,
            mode,
            watermark_column,
            watermark_before,
            watermark_after,
            overlap_start,
            rows_read,
            rows_written,
            rows_total,
            started_at,
            datetime.now(UTC),
            error,
        ],
    )


def _read_state(conn: Any, table: str) -> tuple[str | None, str | None]:
    row = conn.execute(
        "SELECT watermark_column, watermark FROM mirror_meta.sync_state "
        "WHERE table_name = ?",
        [table],
    ).fetchone()
    return (row[0], row[1]) if row else (None, None)


def _write_state(
    conn: Any,
    table: str,
    market: str,
    watermark_column: str | None,
    watermark: str | None,
) -> None:
    conn.execute("DELETE FROM mirror_meta.sync_state WHERE table_name = ?", [table])
    conn.execute(
        "INSERT INTO mirror_meta.sync_state VALUES (?, ?, ?, ?, ?)",
        [table, market, watermark_column, watermark, datetime.now(UTC)],
    )


def _table_exists_local(conn: Any, table: str) -> bool:
    row = conn.execute(
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name = ?",
        [table],
    ).fetchone()
    return bool(row and row[0])


def _count(conn: Any, table: str) -> int:
    row = conn.execute(f"SELECT count(*) FROM {qualified('public', table)}").fetchone()
    return int(row[0])


async def _sync_table(
    conn: Any,
    source: MirrorSource,
    spec: TableSpec,
    *,
    full: bool,
) -> TableSync:
    started = datetime.now(UTC)
    if not await source.table_exists(spec.name):
        _record_run(
            conn,
            table=spec.name,
            market=spec.market,
            mode="skipped_missing",
            watermark_column=None,
            watermark_before=None,
            watermark_after=None,
            overlap_start=None,
            rows_read=0,
            rows_written=0,
            rows_total=0,
            started_at=started,
        )
        return TableSync(
            spec.name, spec.market, "skipped_missing", None, None, None, 0, 0, 0
        )

    columns = await source.columns(spec.name)
    by_name = {column.name: column for column in columns}
    available = set(by_name)
    watermark_column: str | None = None
    if spec.kind != "snapshot":
        for candidate in (spec.watermark, *spec.watermark_fallbacks):
            if candidate and candidate in available:
                watermark_column = candidate
                break
    keys = await source.unique_key(spec.name)
    if not keys or not set(keys) <= available:
        keys = _resolve_keys(source, spec, available)
    if not keys:
        raise RuntimeError(f"no unique key for mirrored table {spec.name}")

    previous_column, previous_raw = _read_state(conn, spec.name)
    if previous_column != watermark_column:
        previous_raw = None
    previous = _parse_watermark(previous_raw, by_name.get(watermark_column or ""))
    full_load = full or spec.kind == "snapshot" or watermark_column is None
    if not full_load and previous is None:
        full_load = True

    lower = None
    where = ""
    params: tuple[Any, ...] = ()
    if not full_load and watermark_column is not None:
        lower = _lower_bound(previous, spec.overlap)
        where = f"WHERE {quote(watermark_column)} >= $1"
        params = (lower,)
    ordering = (
        f" ORDER BY {quote(watermark_column)}" if watermark_column is not None else ""
    )
    sql = f"SELECT * FROM public.{quote(spec.name)}{(' ' + where) if where else ''}{ordering}"

    rows_read = 0
    latest = previous
    conn.execute("BEGIN TRANSACTION")
    try:
        if full_load:
            create_table(conn, spec.name, columns)
            conn.execute(f"DELETE FROM {qualified('public', spec.name)}")
        async for batch in source.stream(sql, *params):
            rows_read += len(batch)
            if watermark_column is not None and batch:
                index = [c.name for c in columns].index(watermark_column)
                for row in batch:
                    value = row[index]
                    if latest is None or value > latest:
                        latest = value
            if batch:
                upsert_rows(
                    conn,
                    spec.name,
                    columns,
                    batch,
                    keys,
                    replace_all=False,
                )
        rows_total = _count(conn, spec.name)
        watermark_after = None
        if watermark_column is not None:
            stored_latest = latest if rows_read else previous
            watermark_after = _format_watermark(stored_latest)
            _write_state(
                conn, spec.name, spec.market, watermark_column, watermark_after
            )
        else:
            watermark_after = None
            _write_state(conn, spec.name, spec.market, None, None)
        mode = (
            "snapshot"
            if spec.kind == "snapshot"
            else "full"
            if full_load
            else "incremental"
        )
        _record_run(
            conn,
            table=spec.name,
            market=spec.market,
            mode=mode,
            watermark_column=watermark_column,
            watermark_before=previous_raw,
            watermark_after=watermark_after,
            overlap_start=_format_watermark(lower),
            rows_read=rows_read,
            rows_written=rows_read,
            rows_total=rows_total,
            started_at=started,
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return TableSync(
        spec.name,
        spec.market,
        mode,
        watermark_column,
        previous_raw,
        watermark_after,
        rows_read,
        rows_read,
        rows_total,
        since=lower if not full_load else None,
    )


def _aggregate(
    conn: Any,
    minute_table: str,
    market: str,
    prefix: str,
    since: datetime | None,
) -> list[TableSync]:
    if not _table_exists_local(conn, minute_table):
        return []
    columns = read_columns(conn, minute_table)
    available = set(columns)
    time_column = "time_utc" if "time_utc" in available else "time"
    if time_column not in available or "symbol" not in available:
        return []
    required = {"open", "high", "low", "close", "volume"}
    if not required <= available:
        return []
    key_columns = (
        ["venue", "market", "symbol"] if market == "crypto" else ["venue", "symbol"]
    )
    venue_source = (
        "venue"
        if "venue" in available
        else "exchange"
        if "exchange" in available
        else None
    )
    key_expressions = {
        "venue": quote(venue_source) if venue_source else "NULL",
        "market": quote("market") if "market" in available else "NULL",
        "symbol": quote("symbol"),
    }
    value_expr = (
        "CAST(value AS DOUBLE)"
        if "value" in available
        else "CAST(quote_volume AS DOUBLE)"
        if "quote_volume" in available
        else "CAST(trade_value AS DOUBLE)"
        if "trade_value" in available
        else "NULL::DOUBLE"
    )
    results: list[TableSync] = []
    intervals = (("1h", 3600), ("4h", 14_400))
    for interval, seconds in intervals:
        out_table = f"{prefix}_{interval}"
        started = datetime.now(UTC)
        conn.execute(
            f"CREATE SCHEMA IF NOT EXISTS public; "
            f"CREATE TABLE IF NOT EXISTS {qualified('public', out_table)} ("
            + ", ".join(f"{quote(key)} VARCHAR" for key in key_columns)
            + ", time TIMESTAMPTZ, open DOUBLE, high DOUBLE, low DOUBLE, "
            "close DOUBLE, volume DOUBLE, value DOUBLE)"
        )
        if market == "kr":
            offset_expr = "32400"
        elif market == "us":
            offset_expr = "0"
        else:
            if venue_source:
                offset_expr = (
                    f"CASE WHEN {quote(venue_source)} = 'UPBIT' THEN 32400 ELSE 0 END"
                )
            else:
                offset_expr = "0"
        bucket_expr = (
            f"to_timestamp(floor((epoch(ts) + ({offset_expr})) "
            f"/ {seconds}) * {seconds} - ({offset_expr}))"
        )
        affected_start: datetime | None = None
        if since is not None:
            aware = since if since.tzinfo is not None else since.replace(tzinfo=UTC)
            affected_start = aware - timedelta(seconds=32_400 + seconds)
        conn.execute("BEGIN TRANSACTION")
        try:
            if affected_start is None:
                conn.execute(f"DELETE FROM {qualified('public', out_table)}")
                where_minutes = ""
                params: list[Any] = []
            else:
                conn.execute(
                    f"DELETE FROM {qualified('public', out_table)} WHERE time >= ?",
                    [affected_start],
                )
                where_minutes = f"WHERE {quote(time_column)} >= ?"
                params = [affected_start]
            keys_sql = ", ".join(quote(key) for key in key_columns)
            select_keys = ", ".join(
                f"CAST({key_expressions[key]} AS VARCHAR) AS {quote(key)}"
                for key in key_columns
            )
            sql = f"""
                WITH base AS (
                    SELECT {select_keys}, {quote(time_column)} AS ts,
                           CAST(open AS DOUBLE) AS open,
                           CAST(high AS DOUBLE) AS high,
                           CAST(low AS DOUBLE) AS low,
                           CAST(close AS DOUBLE) AS close,
                           CAST(volume AS DOUBLE) AS volume,
                           {value_expr} AS value
                    FROM {qualified("public", minute_table)}
                    {where_minutes}
                ), bucketed AS (
                    SELECT {keys_sql}, {bucket_expr} AS bucket, ts,
                           open, high, low, close, volume, value
                    FROM base
                ), agg AS (
                    SELECT {keys_sql}, bucket AS time,
                           CAST(arg_min(open, ts) AS DOUBLE) AS open,
                           CAST(max(high) AS DOUBLE) AS high,
                           CAST(min(low) AS DOUBLE) AS low,
                           CAST(arg_max(close, ts) AS DOUBLE) AS close,
                           CAST(sum(volume) AS DOUBLE) AS volume,
                           CAST(sum(value) AS DOUBLE) AS value
                    FROM bucketed
                    GROUP BY {keys_sql}, bucket
                ), bounds AS (
                    SELECT {keys_sql}, max(ts) AS latest
                    FROM base GROUP BY {keys_sql}
                )
                SELECT {", ".join("agg." + quote(key) for key in key_columns)},
                       agg.time, agg.open, agg.high, agg.low, agg.close,
                       agg.volume, agg.value
                FROM agg JOIN bounds USING ({keys_sql})
                WHERE agg.time + INTERVAL '{seconds} seconds'
                      <= bounds.latest + INTERVAL '1 minute'
            """
            incoming = conn.execute(sql, params).fetchall()
            out_columns = [
                *key_columns,
                "time",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "value",
            ]
            placeholders = ", ".join("?" for _ in out_columns)
            if incoming:
                conn.executemany(
                    f"INSERT INTO {qualified('public', out_table)} VALUES ({placeholders})",
                    [tuple(row) for row in incoming],
                )
            rows_total = _count(conn, out_table)
            max_row = conn.execute(
                f"SELECT max(time) FROM {qualified('public', out_table)}"
            ).fetchone()
            watermark_after = _format_watermark(max_row[0] if max_row else None)
            _record_run(
                conn,
                table=out_table,
                market=market,
                mode="derived_incremental" if affected_start else "derived_full",
                watermark_column="time",
                watermark_before=None,
                watermark_after=watermark_after,
                overlap_start=_format_watermark(affected_start),
                rows_read=len(incoming),
                rows_written=len(incoming),
                rows_total=rows_total,
                started_at=started,
            )
            _write_state(conn, out_table, market, "time", watermark_after)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        results.append(
            TableSync(
                out_table,
                market,
                "derived_incremental" if affected_start else "derived_full",
                "time",
                None,
                watermark_after,
                len(incoming),
                len(incoming),
                rows_total,
                since=affected_start,
            )
        )
    return results


async def sync_market(
    source: MirrorSource,
    *,
    market: str = "all",
    data_dir: str | Path | None = None,
    path: str | Path | None = None,
    full: bool = False,
) -> dict[str, Any]:
    target = Path(path) if path is not None else store_path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(target)
    ensure_meta(conn)
    conn.execute("CREATE SCHEMA IF NOT EXISTS public")
    results: list[TableSync] = []
    try:
        for spec in specs_for(market):
            results.append(await _sync_table(conn, source, spec, full=full))
        by_table = {item.table: item for item in results}
        for minute_table, (table_market, prefix) in DERIVED_BARS.items():
            if market not in {"all", table_market}:
                continue
            if not _table_exists_local(conn, minute_table):
                continue
            base = by_table.get(minute_table)
            since = base.since if base is not None else None
            if any(
                item.table == minute_table and item.mode == "skipped_missing"
                for item in results
            ):
                continue
            results.extend(_aggregate(conn, minute_table, table_market, prefix, since))
    finally:
        conn.close()
    return {
        "store": str(target),
        "market": market,
        "tables": [
            {
                "table": item.table,
                "market": item.market,
                "mode": item.mode,
                "watermark_column": item.watermark_column,
                "watermark_before": item.watermark_before,
                "watermark_after": item.watermark_after,
                "rows_read": item.rows_read,
                "rows_written": item.rows_written,
                "rows_total": item.rows_total,
            }
            for item in results
        ],
    }
