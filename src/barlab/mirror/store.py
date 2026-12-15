"""DuckDB storage and PostgreSQL-to-DuckDB translation for the bar mirror.

One DuckDB file holds every mirrored table under the ``public`` schema with the
same names as pi, plus a ``mirror_meta`` schema for sync state and run history.
DuckDB is the chosen layout over Parquet partitions: it gives one atomic file,
in-place idempotent upserts on natural keys, and SQL execution over the stored
rows without rewriting each reader's query.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    data_type: str
    udt_name: str = ""
    numeric_precision: int | None = None
    numeric_scale: int | None = None


def default_data_dir() -> Path:
    configured = os.environ.get("BARLAB_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / "barlab-data"


def store_path(data_dir: str | Path | None = None) -> Path:
    return (
        Path(data_dir).expanduser() / "barlab.duckdb"
        if data_dir
        else (default_data_dir() / "barlab.duckdb")
    )


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def qualified(schema: str, table: str) -> str:
    return f"{quote(schema)}.{quote(table)}"


def connect(path: str | Path, *, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(str(path), read_only=read_only)
    conn.execute("SET TimeZone = 'UTC'")
    return conn


def is_synced(path: str | Path) -> bool:
    path = Path(path)
    if not path.is_file():
        return False
    try:
        conn = duckdb.connect(str(path), read_only=True)
    except Exception:
        return False
    try:
        rows = conn.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'mirror_meta' AND table_name = 'sync_state'"
        ).fetchall()
        if not rows or not rows[0][0]:
            return False
        return bool(
            conn.execute("SELECT count(*) FROM mirror_meta.sync_state").fetchone()[0]
        )
    except Exception:
        return False
    finally:
        conn.close()


def ensure_meta(conn: duckdb.DuckDBPyConnection) -> None:
    conn.execute("CREATE SCHEMA IF NOT EXISTS mirror_meta")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mirror_meta.sync_state (
            table_name VARCHAR PRIMARY KEY,
            market VARCHAR,
            watermark_column VARCHAR,
            watermark VARCHAR,
            updated_at TIMESTAMPTZ
        )
        """
    )
    conn.execute("CREATE SEQUENCE IF NOT EXISTS mirror_meta.sync_run_id START 1")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mirror_meta.sync_runs (
            run_id BIGINT PRIMARY KEY,
            table_name VARCHAR,
            market VARCHAR,
            mode VARCHAR,
            watermark_column VARCHAR,
            watermark_before VARCHAR,
            watermark_after VARCHAR,
            overlap_start VARCHAR,
            rows_read BIGINT,
            rows_written BIGINT,
            rows_total BIGINT,
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            error VARCHAR
        )
        """
    )


def duckdb_type(column: ColumnInfo) -> str:
    data_type = column.data_type.lower()
    udt = column.udt_name.lower()
    if data_type in {"bigint", "integer", "smallint", "tinyint"} or udt in {
        "int8",
        "int4",
        "int2",
    }:
        return "BIGINT"
    if data_type in {"numeric", "decimal"} or udt == "numeric":
        # PostgreSQL NUMERIC keeps each value's own scale and precision.
        # DuckDB DECIMAL normalises every value to the column scale, which
        # would change PIT JSON fragments and screener strings, so keep the
        # exact PostgreSQL lexeme as text and cast only where SQL compares or
        # divides the column.
        return "VARCHAR"
    if data_type in {"double precision", "float8"} or udt == "float8":
        return "DOUBLE"
    if data_type in {"real", "float4"} or udt == "float4":
        return "FLOAT"
    if data_type == "boolean" or udt == "bool":
        return "BOOLEAN"
    if data_type == "date" or udt == "date":
        return "DATE"
    if data_type.startswith("timestamp with time zone") or udt == "timestamptz":
        return "TIMESTAMPTZ"
    if data_type.startswith("timestamp") or udt == "timestamp":
        return "TIMESTAMP"
    if data_type == "bytea" or udt == "bytea":
        return "BLOB"
    return "VARCHAR"


def create_table(
    conn: duckdb.DuckDBPyConnection, table: str, columns: Sequence[ColumnInfo]
) -> None:
    definitions = ", ".join(
        f"{quote(column.name)} {duckdb_type(column)}" for column in columns
    )
    conn.execute(
        f"CREATE SCHEMA IF NOT EXISTS public; "
        f"CREATE TABLE IF NOT EXISTS {qualified('public', table)} ({definitions})"
    )
    existing = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = ?",
            [table],
        ).fetchall()
    }
    for column in columns:
        if column.name not in existing:
            conn.execute(
                f"ALTER TABLE {qualified('public', table)} "
                f"ADD COLUMN {quote(column.name)} {duckdb_type(column)}"
            )


def _normalize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dict | list):
        import json

        return json.dumps(value, sort_keys=True)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, str) or isinstance(value, (int, float, datetime, bool)):
        return value
    if isinstance(value, Decimal):
        return value
    if isinstance(value, datetime | date):
        return value
    return str(value)


def upsert_rows(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    columns: Sequence[ColumnInfo],
    rows: Iterable[Sequence[Any]],
    keys: Sequence[str],
    *,
    replace_all: bool = False,
) -> int:
    """Insert rows into a local table, replacing matching keys in one transaction."""
    materialized = [tuple(_normalize_value(v) for v in row) for row in rows]
    if not materialized and not replace_all:
        return 0
    create_table(conn, table, columns)
    target = qualified("public", table)
    temp = "_mirror_incoming"
    conn.execute(f"DROP TABLE IF EXISTS {temp}")
    conn.execute(f"CREATE TEMP TABLE {temp} AS SELECT * FROM {target} LIMIT 0")
    if materialized:
        placeholders = ", ".join("?" for _ in columns)
        conn.executemany(f"INSERT INTO {temp} VALUES ({placeholders})", materialized)
    if replace_all:
        conn.execute(f"DELETE FROM {target}")
    elif keys and materialized:
        predicate = " AND ".join(
            f"{target}.{quote(key)} = {temp}.{quote(key)}" for key in keys
        )
        conn.execute(f"DELETE FROM {target} USING {temp} WHERE {predicate}")
    if materialized:
        conn.execute(f"INSERT INTO {target} SELECT * FROM {temp}")
    conn.execute(f"DROP TABLE IF EXISTS {temp}")
    return len(materialized)


def read_columns(conn: duckdb.DuckDBPyConnection, table: str) -> list[str]:
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = ? ORDER BY ordinal_position",
        [table],
    ).fetchall()
    return [row[0] for row in rows]


class Row:
    """An asyncpg.Record-compatible row: mapping keys and sequence values."""

    __slots__ = ("_names", "_values", "_index")

    def __init__(self, names: Sequence[str], values: Sequence[Any]) -> None:
        self._names = tuple(names)
        self._values = tuple(values)
        self._index = {name: i for i, name in enumerate(self._names)}

    def __getitem__(self, key: int | slice | str) -> Any:
        if isinstance(key, (int, slice)):
            return self._values[key]
        try:
            return self._values[self._index[key]]
        except KeyError:
            raise KeyError(key) from None

    def __iter__(self):
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in self._index

    def keys(self):
        return self._names

    def values(self):
        return self._values

    def items(self):
        return tuple(zip(self._names, self._values, strict=True))

    def get(self, key: str, default: Any = None) -> Any:
        return self._values[self._index[key]] if key in self._index else default

    def __repr__(self) -> str:
        return f"Row({dict(self.items())!r})"


_CURRENT_SETTING = re.compile(r"\bstatement_timestamp\(\)", re.IGNORECASE)
_CLOCK = re.compile(r"\bclock_timestamp\(\)", re.IGNORECASE)
_EMPTY_SELECT = re.compile(r"\bSELECT\s+FROM\b", re.IGNORECASE)
_NUMERIC_COLUMN = (
    r"(?:[A-Za-z_][A-Za-z0-9_]*\.)?"
    r"(?:open_price|high_price|low_price|close_price|open|high|low|close|"
    r"volume|value|trade_value|market_cap|listed_shares|base_volume|"
    r"quote_volume)"
)
_POSITIVE = re.compile(rf"\b({_NUMERIC_COLUMN})\s*>\s*0\b", re.IGNORECASE)
_EQUAL = re.compile(
    rf"\b({_NUMERIC_COLUMN})\s*=\s*({_NUMERIC_COLUMN})\b", re.IGNORECASE
)
_TUPLE_EQUAL = re.compile(
    r"\((\s*c\.open\s*,\s*c\.high\s*,\s*c\.low\s*,\s*c\.close\s*)\)\s*=\s*"
    r"\((\s*o\.open_price\s*,\s*o\.high_price\s*,\s*o\.low_price\s*,\s*o\.close_price\s*)\)",
    re.IGNORECASE,
)


def _cast_list(columns: str) -> str:
    return (
        "("
        + ", ".join(
            f"TRY_CAST({part.strip()} AS DOUBLE)" for part in columns.split(",")
        )
        + ")"
    )


def translate_sql(sql: str) -> str:
    """Adapt the PostgreSQL SQL emitted by barlab readers to DuckDB."""
    translated = _CURRENT_SETTING.sub("now()", sql)
    translated = _CLOCK.sub("now()", translated)
    translated = _EMPTY_SELECT.sub("SELECT 1 FROM", translated)
    translated = translated.replace("::jsonb", "::VARCHAR")
    translated = translated.replace(
        "trade_value / 100000000",
        "TRY_CAST(trade_value AS DOUBLE) / 100000000",
    )
    translated = _POSITIVE.sub(
        lambda match: f"TRY_CAST({match.group(1)} AS DOUBLE) > 0", translated
    )
    translated = _EQUAL.sub(
        lambda match: (
            f"TRY_CAST({match.group(1)} AS DOUBLE) = "
            f"TRY_CAST({match.group(2)} AS DOUBLE)"
        ),
        translated,
    )
    translated = _TUPLE_EQUAL.sub(
        lambda match: f"{_cast_list(match.group(1))} = {_cast_list(match.group(2))}",
        translated,
    )
    return translated
