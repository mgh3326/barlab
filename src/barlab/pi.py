"""Read-only transaction boundary for future pi data readers."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

AT_PI_READ_DSN = "AT_PI_READ_DSN"


@asynccontextmanager
async def pi_read_transaction() -> AsyncIterator[asyncpg.Connection]:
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
        async with connection.transaction(readonly=True):
            yield connection
    except asyncpg.PostgresError:
        raise RuntimeError("pi read transaction failed") from None
    finally:
        await connection.close()
