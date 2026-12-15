"""Transaction boundaries for pi readers and writers."""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

logger = logging.getLogger(__name__)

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
    except asyncpg.PostgresError as exc:
        logger.error(
            "pi 읽기 트랜잭션 실패: error=%s sqlstate=%s",
            type(exc).__name__,
            getattr(exc, "sqlstate", None),
        )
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
