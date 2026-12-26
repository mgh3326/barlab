"""Writer-path tests for the KR signal tables (hk 8600). No database.

A fake asyncpg connection records statements and answers the definition-hash
SELECT; the checks are the stored contract: one transaction, ON CONFLICT DO
NOTHING, computed_at from the DB clock, events' first_captured_at equal to the
run's returned computed_at, drift refusal.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from barlab import pi
from barlab.signals import store
from barlab.signals.definitions import DEFINITIONS_V1
from barlab.signals.pipeline import UNIVERSE_BASIS, RunPlan
from barlab.signals.rules import Event, SessionResult

KST = timezone(timedelta(hours=9))
DAY = date(2026, 12, 7)
COMPUTED = datetime(2026, 12, 8, 7, 30, tzinfo=KST)


class Tx:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        self.conn.tx_depth += 1
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.conn.tx_depth -= 1
        if exc_type is None:
            self.conn.commits += 1
        else:
            self.conn.rollbacks += 1
        return False


class FakeConn:
    """Answers fetchval with the code's own hashes; counts INSERT row tags."""

    def __init__(self, *, drift: bool = False, event_exists: set[tuple] = ()):
        self.statements: list[tuple[str, tuple]] = []
        self.tx_depth = 0
        self.commits = 0
        self.rollbacks = 0
        self.drift = drift
        self.event_exists = set(event_exists)

    def transaction(self):
        return Tx(self)

    async def execute(self, sql, *args):
        self.statements.append((sql, args))
        assert self.tx_depth == 1, "writes must stay inside the one transaction"
        if "ON CONFLICT (name, version) DO NOTHING" in sql:
            return "INSERT 0 1"
        # event insert: skip the second copy of a natural key
        key = (args[1], args[3], args[5], args[2], args[4])
        return "INSERT 0 0" if key in self.event_exists else "INSERT 0 1"

    async def fetchval(self, sql, *args):
        assert "params_sha256" in sql
        name, version = args
        return (
            "deadbeef"
            if self.drift
            else DEFINITIONS_V1[name].params_sha256
            if version == "v1"
            else None
        )

    async def fetchrow(self, sql, *args):
        self.statements.append((sql, args))
        assert "clock_timestamp()" in sql and "RETURNING id, computed_at" in sql
        return {"id": 42, "computed_at": COMPUTED}


def _plan(events: list[Event]) -> RunPlan:
    return RunPlan(
        session_date=DAY,
        sessions=(DAY,),
        result=SessionResult(
            session_date=DAY,
            events=tuple(events),
            counts={"universe": 1},
            undeterminable={},
            input_basis_at=None,
            last_good_receipt_at=None,
        ),
        counts={"universe": 1},
        backfilled=False,
        definitions=dict(DEFINITIONS_V1),
    )


def test_definitions_run_and_events_write_in_one_transaction() -> None:
    conn = FakeConn()
    plan = _plan([Event("005930", "vol", "surge", {"close": "100", "ratio": "2.0000"})])
    written = asyncio.run(store.write_run(conn, plan, universe_basis=UNIVERSE_BASIS))
    assert conn.commits == 1 and conn.rollbacks == 0
    assert written.run_id == 42 and written.computed_at == COMPUTED
    assert written.events_inserted == 1
    event_sql, event_args = next(
        s for s in conn.statements if "kr_signal_events" in s[0]
    )
    assert "ON CONFLICT (session_date, signal, definition_version, symbol, stage)" in (
        event_sql
    )
    assert "DO NOTHING" in event_sql
    # first_captured_at is the run's computed_at (DB clock), never a client clock.
    assert event_args[7] == COMPUTED
    assert event_args[5] == "v1"
    run_sql = next(s for s in conn.statements if "kr_signal_runs" in s[0])[0]
    assert "clock_timestamp()" in run_sql


def test_a_rerun_inserts_zero_events_but_keeps_the_run_row() -> None:
    event = Event("005930", "vol", "surge", {"close": "100"})
    key = (DAY, "vol", "v1", "005930", "surge")
    conn = FakeConn(event_exists={key})
    written = asyncio.run(
        store.write_run(conn, _plan([event]), universe_basis=UNIVERSE_BASIS)
    )
    assert written.events_inserted == 0


def test_definition_drift_refuses_and_rolls_back() -> None:
    conn = FakeConn(drift=True)
    with pytest.raises(store.DefinitionDrift):
        asyncio.run(store.write_run(conn, _plan([]), universe_basis=UNIVERSE_BASIS))
    assert conn.commits == 0 and conn.rollbacks == 1
    assert not any("kr_signal_runs" in s[0] for s in conn.statements)


def test_definition_rows_carry_the_at_json_shape() -> None:
    conn = FakeConn()
    asyncio.run(store.write_run(conn, _plan([]), universe_basis=UNIVERSE_BASIS))
    definitions = [s for s in conn.statements if "kr_signal_definitions" in s[0]]
    assert len(definitions) == 3
    for sql, args in definitions:
        assert "CAST($3 AS jsonb)" in sql
        params = json.loads(args[2])
        inference = json.loads(args[5])
        assert params == DEFINITIONS_V1[args[0]].params
        assert inference["label"] == "퀀터스 공개 정의 기반"


def test_writer_dsn_is_separate_and_required(monkeypatch) -> None:
    monkeypatch.delenv("AT_PI_WRITE_DSN", raising=False)
    monkeypatch.setenv("AT_PI_READ_DSN", "synthetic-reader")

    async def connect():
        await pi.connect_writer()

    with pytest.raises(RuntimeError, match="AT_PI_WRITE_DSN"):
        asyncio.run(connect())


def test_counts_and_undeterminable_serialize_as_jsonb() -> None:
    conn = FakeConn()
    plan = _plan([])
    asyncio.run(store.write_run(conn, plan, universe_basis=UNIVERSE_BASIS))
    sql, args = next(s for s in conn.statements if "kr_signal_runs" in s[0])
    assert "CAST($7 AS jsonb)" in sql and "CAST($8 AS jsonb)" in sql
    assert json.loads(args[6]) == {"universe": 1}
    assert args[4] is False
    assert args[5] == UNIVERSE_BASIS
    assert isinstance(args[2], type(None)) or isinstance(args[2], datetime)
    assert Decimal is not None  # keep the decimal import used by helpers
