"""One read-only connection interface for the mirror and pi sources.

A reader (the mirror connection or the composite that falls back to pi for
tables that are not mirrored) exposes the asyncpg connection surface the
existing modules already call: ``fetch``, ``fetchval``, ``fetchrow``,
``execute`` and ``cursor``. ``--source mirror|pi`` chooses the backend; when no
flag is given the mirror is used once it has been synced, otherwise pi.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from .store import (
    Row,
    connect,
    is_synced,
    store_path,
    translate_sql,
)
from .tables import MIRRORED_TABLES

SOURCE_VAR: ContextVar[str | None] = ContextVar("barlab_read_source", default=None)
_PUBLIC_TABLE = re.compile(r"\bpublic\.([a-z_][a-z0-9_]*)", re.IGNORECASE)


def current_source() -> str | None:
    return SOURCE_VAR.get()


@contextmanager
def source_context(source: str | None):
    token = SOURCE_VAR.set(source)
    try:
        yield
    finally:
        SOURCE_VAR.reset(token)


def resolve_source(
    source: str | None = None, *, data_dir: str | Path | None = None
) -> str:
    chosen = source or current_source()
    if chosen in {"mirror", "pi"}:
        return chosen
    if chosen not in {None, "auto"}:
        raise ValueError(f"unknown source {chosen!r}")
    return "mirror" if is_synced(store_path(data_dir)) else "pi"


def tables_in_sql(sql: str) -> set[str]:
    return {match.lower() for match in _PUBLIC_TABLE.findall(sql)}


def uses_mirror_only(sql: str, *, mirrored: frozenset[str] = MIRRORED_TABLES) -> bool:
    tables = tables_in_sql(sql)
    return bool(tables) and tables <= mirrored


class MirrorCursor:
    def __init__(self, rows: list[Row]) -> None:
        self._rows = rows
        self._offset = 0

    async def fetch(self, count: int = 0) -> list[Row]:
        if count <= 0:
            batch = self._rows[self._offset :]
            self._offset = len(self._rows)
        else:
            batch = self._rows[self._offset : self._offset + count]
            self._offset += len(batch)
        return batch

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False


class MirrorConnection:
    """DuckDB-backed asyncpg-like read connection."""

    source = "mirror"
    mirror_enabled = True

    def __init__(self, path: str | Path, *, connection=None) -> None:
        self.path = Path(path)
        self._conn = (
            connection if connection is not None else connect(self.path, read_only=True)
        )
        self._closed = False

    def _rows(self, sql: str, args: Sequence[Any]) -> list[Row]:
        translated = translate_sql(sql)
        if args:
            cursor = self._conn.execute(translated, list(args))
        else:
            cursor = self._conn.execute(translated)
        names = [column[0] for column in (cursor.description or ())]
        return [Row(names, values) for values in cursor.fetchall()]

    async def fetch(self, sql: str, *args: Any) -> list[Row]:
        return self._rows(sql, args)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        rows = self._rows(sql, args)
        if not rows:
            return None
        row = rows[0]
        return row[0]

    async def fetchrow(self, sql: str, *args: Any) -> Row | None:
        rows = self._rows(sql, args)
        return rows[0] if rows else None

    async def execute(self, sql: str, *args: Any) -> str:
        if sql.lstrip().upper().startswith("SET TRANSACTION"):
            return "SET"
        self._rows(sql, args)
        return "OK"

    async def cursor(self, sql: str, *args: Any) -> MirrorCursor:
        return MirrorCursor(self._rows(sql, args))

    @asynccontextmanager
    async def transaction(self):
        yield self

    async def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._conn.close()


class CompositeConnection:
    """Routes each statement to the mirror or lazily to pi."""

    source = "mirror"
    mirror_enabled = True

    def __init__(
        self,
        mirror: MirrorConnection,
        pi_transaction: Callable[..., Any],
        isolation: str | None,
    ) -> None:
        self.mirror = mirror
        self._pi_transaction = pi_transaction
        self._isolation = isolation
        self._pi_cm: Any | None = None
        self._pi_conn: Any | None = None

    async def _pi(self):
        if self._pi_conn is None:
            if self._isolation is not None:
                self._pi_cm = self._pi_transaction(isolation=self._isolation)
            else:
                self._pi_cm = self._pi_transaction()
            self._pi_conn = await self._pi_cm.__aenter__()
        return self._pi_conn

    def _route(self, sql: str) -> str:
        if sql.lstrip().upper().startswith("SET TRANSACTION"):
            return "noop"
        return "mirror" if uses_mirror_only(sql) else "pi"

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        route = self._route(sql)
        if route == "mirror":
            return await self.mirror.fetch(sql, *args)
        if route == "noop":
            return []
        return await (await self._pi()).fetch(sql, *args)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        route = self._route(sql)
        if route == "mirror":
            return await self.mirror.fetchval(sql, *args)
        if route == "noop":
            return None
        return await (await self._pi()).fetchval(sql, *args)

    async def fetchrow(self, sql: str, *args: Any) -> Any:
        route = self._route(sql)
        if route == "mirror":
            return await self.mirror.fetchrow(sql, *args)
        if route == "noop":
            return None
        return await (await self._pi()).fetchrow(sql, *args)

    async def execute(self, sql: str, *args: Any) -> Any:
        route = self._route(sql)
        if route == "mirror":
            return await self.mirror.execute(sql, *args)
        if route == "noop":
            return "SET"
        return await (await self._pi()).execute(sql, *args)

    async def cursor(self, sql: str, *args: Any) -> Any:
        route = self._route(sql)
        if route == "mirror":
            return await self.mirror.cursor(sql, *args)
        if route == "noop":
            return MirrorCursor([])
        return await (await self._pi()).cursor(sql, *args)

    @asynccontextmanager
    async def transaction(self):
        yield self

    async def close(self) -> None:
        try:
            await self.mirror.close()
        finally:
            if self._pi_cm is not None:
                await self._pi_cm.__aexit__(None, None, None)


@asynccontextmanager
async def open_read_transaction(
    pi_transaction: Callable[..., Any],
    *,
    isolation: str | None = None,
    source: str | None = None,
    data_dir: str | Path | None = None,
) -> AsyncIterator[Any]:
    """Open a read connection for ``source``; ``pi_transaction`` is local to the caller."""
    chosen = resolve_source(source, data_dir=data_dir)
    if chosen == "pi":
        if isolation is not None:
            cm = pi_transaction(isolation=isolation)
        else:
            cm = pi_transaction()
        async with cm as connection:
            yield connection
        return
    path = store_path(data_dir)
    if not is_synced(path):
        raise RuntimeError(
            "mirror store is not synced; run python -m barlab.mirror sync"
        )
    mirror = MirrorConnection(path)
    composite = CompositeConnection(mirror, pi_transaction, isolation)
    try:
        yield composite
    finally:
        await composite.close()
