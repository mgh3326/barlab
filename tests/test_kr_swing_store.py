"""Writer-path tests for the KR swing tables. No database.

The fake asyncpg connection records statements and applies the natural-key
semantics needed by each test. Assertions are behavioral contract checks: one
transaction, insert-only ON CONFLICT statements, a claimed empty/non-empty
cohort, one stored entry decision per signal, and zero inserted rows on replay.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from barlab.kr_swing import rules, store
from barlab.kr_swing.pipeline import LabelPlan, Loaded, publish_items
from barlab.kr_swing.rules import Bar
from barlab.kr_swing.store import SignalRecord
from barlab.signals.pipeline import KST_TZ

DAY = date(2026, 12, 4)
ENTRY_DAY = date(2026, 12, 7)
AT = datetime.combine(ENTRY_DAY, time(8), tzinfo=KST_TZ)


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
    def __init__(self, *, claim_available: bool = True, outcome_exists: bool = False):
        self.statements: list[tuple[str, tuple]] = []
        self.tx_depth = 0
        self.commits = 0
        self.rollbacks = 0
        self.claim_available = claim_available
        self.outcome_exists = outcome_exists

    def transaction(self):
        return Tx(self)

    async def execute(self, sql, *args):
        self.statements.append((sql, args))
        assert self.tx_depth == 1, "writes must stay inside the one transaction"
        if self.outcome_exists and "kr_swing_outcomes" in sql:
            return "INSERT 0 0"
        return "INSERT 0 1"

    async def fetchrow(self, sql, *args):
        self.statements.append((sql, args))
        if "kr_swing_sessions" in sql:
            return {"session_date": args[1]} if self.claim_available else None
        if "kr_swing_entries" in sql:
            return {"fill_status": "filled", "entry_price": Decimal("101")}
        raise AssertionError(sql)


def _record(symbol="000001", grp="A") -> SignalRecord:
    return SignalRecord(
        rule_version=rules.RULE_VERSION,
        session_date=DAY,
        symbol=symbol,
        grp=grp,
        display_only=False,
        close=Decimal("100"),
        conditions={"close": "100", "breakout": True},
        capture_time=AT,
        capture_source="kr_candles_1d",
        first_enterable_at=datetime.combine(ENTRY_DAY, time(9), tzinfo=KST_TZ),
        universe_basis="kr_symbol_universe:current_row_at_record",
    )


class Plan:
    session_date = DAY
    records = (_record(),)
    counts = {"universe": 1, "group_a": 1, "group_b": 1, "group_c": 0}


def test_record_claim_and_signals_write_insert_only_in_one_transaction() -> None:
    conn = FakeConn()
    written = asyncio.run(store.write_record(conn, rules.RULE_VERSION, Plan()))
    assert written.claimed and written.inserted == 1
    assert conn.commits == 1 and conn.rollbacks == 0
    session_sql = next(s for s in conn.statements if "kr_swing_sessions" in s[0])[0]
    assert "ON CONFLICT (rule_version, session_date) DO NOTHING" in session_sql
    signal_sql, signal_args = next(
        s for s in conn.statements if "kr_swing_signals" in s[0]
    )
    assert (
        "ON CONFLICT (rule_version, session_date, symbol, grp) DO NOTHING" in signal_sql
    )
    assert json.loads(signal_args[6]) == {"close": "100", "breakout": True}


def test_an_already_claimed_session_inserts_no_signal_rows() -> None:
    conn = FakeConn(claim_available=False)
    written = asyncio.run(store.write_record(conn, rules.RULE_VERSION, Plan()))
    assert not written.claimed and written.inserted == 0
    assert not any(
        "INSERT INTO public.kr_swing_signals" in s[0] for s in conn.statements
    )


def _loaded(day: date, open_: str) -> Loaded:
    price = Decimal(open_)
    bar = Bar(day, price, price, price, price, Decimal("5000000000"))
    ingested = datetime.combine(day + timedelta(days=1), time(8), tzinfo=KST_TZ)
    return Loaded(day, bar, ingested, ingested)


def _label_plan() -> LabelPlan:
    return LabelPlan(
        signal_id=7,
        close=Decimal("100"),
        signal_item=_loaded(DAY, "100"),
        forward=(_loaded(ENTRY_DAY, "101"),),
        stored=None,
        planned=("filled", Decimal("101")),
        written=frozenset(),
    )


def test_label_write_stores_one_entry_and_insert_only_outcome() -> None:
    conn = FakeConn()
    inserted = asyncio.run(
        store.write_label_plans(conn, [_label_plan()], publish_items)
    )
    assert inserted == 1
    entry_sql, entry_args = next(
        s for s in conn.statements if "INSERT INTO public.kr_swing_entries" in s[0]
    )
    assert "ON CONFLICT (signal_id) DO NOTHING" in entry_sql
    assert entry_args[:2] == (7, "filled")
    outcome_sql, outcome_args = next(
        s for s in conn.statements if "kr_swing_outcomes" in s[0]
    )
    assert "ON CONFLICT (signal_id, kind, horizon) DO NOTHING" in outcome_sql
    assert outcome_args[:4] == (7, "horizon", 1, "filled")
    assert outcome_args[7] == Decimal("-0.0025")
    assert conn.commits == 1 and conn.rollbacks == 0


def test_label_replay_reports_zero_inserted_rows() -> None:
    conn = FakeConn(outcome_exists=True)
    inserted = asyncio.run(
        store.write_label_plans(conn, [_label_plan()], publish_items)
    )
    assert inserted == 0
