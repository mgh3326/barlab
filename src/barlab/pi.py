"""Transaction boundaries for pi readers and writers."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

AT_PI_READ_DSN = "AT_PI_READ_DSN"
AT_PI_WRITE_DSN = "AT_PI_WRITE_DSN"


@asynccontextmanager
async def pi_read_transaction(
    *, isolation: str | None = None
) -> AsyncIterator[asyncpg.Connection]:
    dsn = os.environ.get(AT_PI_READ_DSN)
    if not dsn:
        raise RuntimeError(f"{AT_PI_READ_DSN} is not set")
    try:
        connection = await asyncpg.connect(
            dsn, server_settings={"default_transaction_read_only": "on"}
        )
    except Exception:
        raise ConnectionError("pi read database connection failed") from None
    try:
        async with connection.transaction(readonly=True, isolation=isolation):
            yield connection
    except asyncpg.PostgresError:
        raise RuntimeError("pi read transaction failed") from None
    finally:
        await connection.close()


@asynccontextmanager
async def pi_write_transaction() -> AsyncIterator[asyncpg.Connection]:
    dsn = os.environ.get(AT_PI_WRITE_DSN)
    if not dsn:
        raise RuntimeError(f"{AT_PI_WRITE_DSN} is not set")
    try:
        connection = await asyncpg.connect(dsn)
    except Exception:
        raise ConnectionError("pi write database connection failed") from None
    try:
        async with connection.transaction():
            yield connection
    except asyncpg.PostgresError:
        raise RuntimeError("pi write transaction failed") from None
    finally:
        await connection.close()
