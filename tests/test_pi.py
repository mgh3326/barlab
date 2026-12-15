import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from barlab import pi


def test_pi_uses_only_read_dsn_and_readonly_transaction(monkeypatch):
    conn = MagicMock()
    conn.close = AsyncMock()
    connect = AsyncMock(return_value=conn)
    monkeypatch.setattr(pi.asyncpg, "connect", connect)
    monkeypatch.setenv("AT_PI_READ_DSN", "synthetic-reader")
    monkeypatch.setenv("RESEARCH_PG_DSN", "synthetic-writer")

    async def access():
        async with pi.pi_read_transaction() as reader:
            assert reader is conn
            conn.transaction.return_value.__aenter__.assert_awaited_once()

    asyncio.run(access())
    connect.assert_awaited_once_with(
        "synthetic-reader", server_settings={"default_transaction_read_only": "on"}
    )
    conn.transaction.assert_called_once_with(readonly=True, isolation=None)
    conn.transaction.return_value.__aexit__.assert_awaited_once()
    conn.close.assert_awaited_once()
    conn.execute.assert_not_called()
    conn.executemany.assert_not_called()


def test_pi_does_not_fall_back_to_research_dsn(monkeypatch):
    monkeypatch.delenv("AT_PI_READ_DSN", raising=False)
    monkeypatch.setenv("RESEARCH_PG_DSN", "synthetic-writer")

    async def access():
        async with pi.pi_read_transaction():
            pytest.fail("unexpected connection")

    with pytest.raises(RuntimeError, match="AT_PI_READ_DSN"):
        asyncio.run(access())


def test_pi_write_uses_writer_dsn_and_rolls_back_on_failure(monkeypatch):
    conn = MagicMock()
    conn.close = AsyncMock()
    connect = AsyncMock(return_value=conn)
    monkeypatch.setattr(pi.asyncpg, "connect", connect)
    monkeypatch.setenv("AT_PI_WRITE_DSN", "synthetic-writer")
    monkeypatch.setenv("AT_PI_READ_DSN", "synthetic-reader")

    async def access():
        async with pi.pi_write_transaction() as writer:
            assert writer is conn
            raise pi.asyncpg.PostgresError("private details")

    with pytest.raises(RuntimeError, match="^pi write transaction failed$"):
        asyncio.run(access())
    connect.assert_awaited_once_with("synthetic-writer")
    conn.transaction.assert_called_once_with()
    assert (
        conn.transaction.return_value.__aexit__.call_args.args[0]
        is pi.asyncpg.PostgresError
    )
    conn.close.assert_awaited_once()
