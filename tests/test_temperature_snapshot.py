"""Temperature inputs -> snapshot, store, compare and CLI (hk 8970). No database.

Ported from AT ``test_temperature.py`` (snapshot) and
``test_kr_market_temperature_cli.py`` (refusals, duplicate receipt).
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from barlab.temperature import cli, compare, pipeline, store

from .aio import aio
from .test_temperature_rules import DAY, SESSIONS

BASIS = datetime(2026, 12, 9, 2, tzinfo=UTC)


class FakeConn:
    """Answers the temperature SQL; records every statement."""

    def __init__(self, inputs=(), indicators=(), stored=None, exists=False):
        self.inputs, self.indicators = list(inputs), list(indicators)
        self.stored, self.exists = stored, exists
        self.statements: list[tuple[str, tuple]] = []
        self.inserted: list[tuple] = []
        self.closed = False

    async def fetch(self, sql, *args):
        self.statements.append((sql, args))
        return self.indicators if "daily_indicators" in sql else self.inputs

    async def fetchrow(self, sql, *args):
        self.statements.append((sql, args))
        return self.stored

    async def fetchval(self, sql, *args):
        self.statements.append((sql, args))
        if "INSERT" in sql:
            self.inserted.append(args)
            return None if self.exists else args[0]
        return self.exists

    @asynccontextmanager
    async def transaction(self):
        yield

    async def close(self):
        self.closed = True


def row(symbol, session=None, close=100, *, ingested=BASIS, **extra):
    base = dict.fromkeys(pipeline.INPUT_COLUMNS)
    base.update(
        symbol=symbol,
        input_basis_at=BASIS,
        both_complete=False,
        time=None
        if session is None
        else datetime.combine(session, datetime.min.time(), tzinfo=UTC),
        close=Decimal(close) if session else None,
        high=Decimal(close) if session else None,
        ingested_at=ingested if session else None,
    )
    base.update(extra)
    return base


async def snapshot(rows, *, require_complete=False, indicators=()):
    conn = FakeConn(rows, indicators)
    return await pipeline.snapshot_from_records(
        rows, SESSIONS, DAY, True, require_complete, conn
    ), conn


@aio
async def test_single_basis_timestamp_and_same_day_receipt_is_unsettled():
    prior = SESSIONS[-2]
    rows = [
        row("up", prior, 90),
        row("up", DAY, 100),
        # written on its own session day (08:00 KST on DAY): an after-hours print.
        row("unsettled", DAY, 100, ingested=datetime(2026, 12, 8, 2, tzinfo=UTC)),
        row("missing"),
    ]
    result, conn = await snapshot(rows)
    assert result is not None
    assert result.input_basis_at == BASIS and result.backfilled
    assert result.values["rising_share"] == 100
    assert result.counts["rising_share"] == {
        "checked": 1,
        "excluded": {"unsettled_bar": 1, "missing_session_bar": 1},
    }
    # the stored-RSI lookup covers exactly the settled symbols, at the basis time.
    sql, args = conn.statements[-1]
    assert "daily_indicators" in sql
    assert args == (["up"], DAY, pipeline.DAILY_INDICATORS_VERSION, BASIS)


def test_input_sql_keeps_the_at_snapshot_and_overlay_rules():
    sql = pipeline._INPUTS_SQL
    for fragment in (
        "c.venue = 'KRX'",
        "o.first_received_at <= statement_timestamp()",
        "COALESCE(o.close_price, c.close)",
        "c.open = o.open_price",
        "o.high_price > 0 AND o.low_price > 0 AND o.close_price > 0",
    ):
        assert fragment in sql
    assert "INSERT" not in sql.upper()


@aio
async def test_no_settled_bar_on_the_session_is_unavailable():
    result, _ = await snapshot([row("a", SESSIONS[-2], 100)])
    assert result is None
    result, _ = await snapshot([])
    assert result is None


@aio
async def test_commit_waits_for_all_symbols():
    result, _ = await snapshot([row("early", DAY), row("late")], require_complete=True)
    assert result is None


def official(symbol, volume, *, received=BASIS, delist=None, complete=True):
    return row(
        symbol,
        official_symbol=symbol if volume is not None else None,
        official_matches_market=True,
        official_volume=volume,
        official_received_at=received,
        delist_date=delist,
        both_complete=complete,
    )


@aio
async def test_commit_accepts_a_documented_missing_bar():
    # received after the session with zero official volume: documented non-trading.
    rows = [row("early", DAY), official("no-bar", Decimal(0))]
    result, _ = await snapshot(rows, require_complete=True)
    assert result is not None
    assert result.counts["rising_share"]["excluded"] == {
        "insufficient_history": 1,  # "early" has a single bar
        "missing_session_bar": 1,
    }
    # a symbol missing from the completed official list is documented as well.
    result, _ = await snapshot(
        [row("early", DAY), official("absent", None)], require_complete=True
    )
    assert result is not None


@aio
async def test_commit_refuses_a_missing_bar_for_an_officially_traded_stock():
    rows = [
        row("early", DAY),
        official("traded", Decimal(100), delist=DAY),  # delisted, but it traded
    ]
    result, _ = await snapshot(rows, require_complete=True)
    assert result is None
    # unknown official evidence (lists incomplete) is no documentation either.
    result, _ = await snapshot(
        [row("early", DAY), official("late", Decimal(0), complete=False)],
        require_complete=True,
    )
    assert result is None
    # delisted on or before the session without official volume is documented.
    result, _ = await snapshot(
        [row("early", DAY), official("gone", None, delist=DAY, complete=False)],
        require_complete=True,
    )
    assert result is not None


@aio
async def test_a_dry_run_does_not_need_documented_missing_bars():
    result, _ = await snapshot([row("early", DAY), row("late")])
    assert result is not None


@aio
async def test_build_snapshot_queries_the_schedule_window(monkeypatch):
    monkeypatch.setattr(
        pipeline.krx_calendar, "trading_sessions_in_range", lambda *_: SESSIONS
    )
    conn = FakeConn([row("up", DAY, 100)])
    result = await pipeline.build_snapshot(conn, DAY, backfilled=False)
    assert result is not None
    sql, args = conn.statements[0]
    assert sql is pipeline._INPUTS_SQL
    assert args[0] == DAY
    assert args[2] == datetime(2026, 12, 9, tzinfo=pipeline.KST_TZ)
    # window start = min(250th last session, session - 52 weeks) = 2025-12-09 here.
    assert args[1] == datetime(2025, 12, 9, tzinfo=pipeline.KST_TZ)


def test_prices_are_scaled_exactly_or_refused():
    (ints,), (valid,), scale = pipeline.scaled_prices(
        [[Decimal("100.50"), "NaN", Decimal(0), Decimal("-1"), None, "7"]]
    )
    assert scale == 2
    assert ints == [10050, 0, 0, 0, 0, 700]
    assert valid == [True, False, False, False, False, True]
    with pytest.raises(ValueError, match="exact scaling refused"):
        pipeline.scaled_prices([[Decimal("1.123456789")]])


# --- store ---------------------------------------------------------------------


def make_snapshot(**values):
    base = dict.fromkeys(pipeline.COMPONENTS, 50.0)
    base.update(values)
    return pipeline.Snapshot(
        session_date=DAY,
        values=base,
        counts={name: {"checked": 2, "excluded": {}} for name in base},
        composite=pipeline.composite(base),
        computed_at=datetime(2026, 12, 9, 3, tzinfo=UTC),
        input_basis_at=BASIS,
        backfilled=False,
    )


@aio
async def test_store_only_inserts_and_keeps_an_existing_row():
    conn = FakeConn()
    assert await store.insert_snapshot(conn, make_snapshot()) is True
    sql, args = conn.statements[0]
    assert "ON CONFLICT (session_date, definition_version) DO NOTHING" in sql
    assert not any(word in sql.upper() for word in ("UPDATE", "DELETE", "TRUNCATE"))
    assert json.loads(args[6])["long_trend"] == {"checked": 2, "excluded": {}}
    assert args[9] == pipeline.DEFINITION_VERSION
    assert await store.insert_snapshot(FakeConn(exists=True), make_snapshot()) is False


# --- compare -------------------------------------------------------------------


def stored_row(snapshot, **override):
    row_ = snapshot.as_row() | {"counts": json.dumps(snapshot.counts)}
    row_["backfilled"] = False
    return row_ | override


@aio
async def test_compare_reports_matched_differing_missing_and_extra():
    snap = make_snapshot()
    diff = await compare.compare_session(FakeConn(stored=stored_row(snap)), snap, DAY)
    assert diff["match"] and diff["rows"]["matched"] == 1
    assert diff["differing_fields"] == []

    changed = stored_row(snap, near_high=49.5, composite=None)
    diff = await compare.compare_session(FakeConn(stored=changed), snap, DAY)
    assert not diff["match"] and diff["rows"]["differing"] == 1
    assert diff["differing_fields"] == [
        {"field": "near_high", "stored": "49.5", "recomputed": "50.0"},
        {"field": "composite", "stored": None, "recomputed": "60.0"},
    ]

    diff = await compare.compare_session(FakeConn(stored=None), snap, DAY)
    assert not diff["match"]
    assert diff["rows"]["extra_in_recompute"] == 1 and diff["rows"]["stored"] == 0


@aio
async def test_compare_ignores_run_metadata():
    snap = make_snapshot()
    meta = stored_row(snap, backfilled=True, input_basis_at=BASIS - timedelta(days=2))
    diff = await compare.compare_session(FakeConn(stored=meta), snap, DAY)
    assert diff["match"]
    assert diff["run_fields"]["backfilled"] == {"stored": True, "recomputed": False}


# --- cli -----------------------------------------------------------------------


@pytest.fixture
def run(monkeypatch):
    conns = {"reader": FakeConn(), "writer": FakeConn()}
    monkeypatch.setattr(cli, "today_kst", lambda: date(2026, 12, 9))
    monkeypatch.setattr(cli.krx_calendar, "previous_trading_session", lambda *_: DAY)
    monkeypatch.setattr(cli.krx_calendar, "is_trading_session", lambda *_: True)

    @asynccontextmanager
    async def reader():
        yield conns["reader"]

    async def writer():
        return conns["writer"]

    monkeypatch.setattr(cli, "pi_read_transaction", reader)
    monkeypatch.setattr(cli, "connect_writer", writer)
    plan = SimpleNamespace(snapshot=make_snapshot(), seen=[])

    async def build(conn, day, **kwargs):
        plan.seen.append(kwargs)
        return plan.snapshot

    monkeypatch.setattr(cli, "build_snapshot", build)
    return SimpleNamespace(conns=conns, plan=plan)


@aio
async def test_refuses_an_unsettled_or_non_session_date(run, capsys):
    assert await cli.record(date(2026, 12, 10), commit=False) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "refused",
        "reason": "not_settled_session",
    }


@aio
async def test_dry_run_writes_nothing_and_prints_the_at_summary(run, capsys):
    assert await cli.record(DAY, commit=False) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "dry_run"
    assert set(out) == {
        "status",
        "session_date",
        *pipeline.COMPONENTS,
        "counts",
        "composite",
        "composite_basis",
        "definition_version",
        "computed_at",
        "input_basis_at",
        "backfilled",
    }
    assert run.conns["writer"].statements == []
    assert run.plan.seen == [{"backfilled": False, "require_complete": False}]


@aio
async def test_commit_inserts_one_row_and_requires_complete_inputs(run, capsys):
    assert await cli.record(DAY, commit=True) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "committed"
    assert len(run.conns["writer"].inserted) == 1
    assert run.conns["writer"].closed
    assert run.plan.seen == [{"backfilled": False, "require_complete": True}]
    assert all("INSERT" in s for s, _ in run.conns["writer"].statements)


@aio
async def test_commit_of_an_incomplete_collection_is_refused_before_writing(
    run, capsys
):
    run.plan.snapshot = None
    assert await cli.record(DAY, commit=True) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "collection_incomplete"
    assert run.conns["writer"].statements == []
    assert await cli.record(DAY, commit=False) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "settled_inputs_unavailable"


@aio
async def test_existing_record_skips_reading_the_inputs(run, capsys):
    run.conns["reader"].exists = True
    assert await cli.record(DAY, commit=True) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "already_recorded",
        "session_date": DAY.isoformat(),
        "definition_version": pipeline.DEFINITION_VERSION,
    }
    assert run.plan.seen == []
    assert run.conns["writer"].statements == []


@aio
async def test_duplicate_receipt_contains_only_persisted_identity(run, capsys):
    run.conns["writer"].exists = True  # ON CONFLICT DO NOTHING returned no row
    assert await cli.record(DAY, commit=True) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "already_recorded",
        "session_date": DAY.isoformat(),
        "definition_version": pipeline.DEFINITION_VERSION,
    }


@aio
async def test_compare_is_read_only_and_exits_one_on_a_difference(run, capsys):
    run.conns["reader"].stored = stored_row(run.plan.snapshot, near_high=1.0)
    assert await cli.record(DAY, commit=False, compare=True) == 1
    assert json.loads(capsys.readouterr().out)["differing_fields"][0]["field"] == (
        "near_high"
    )
    assert run.conns["writer"].statements == []
    run.conns["reader"].stored = stored_row(run.plan.snapshot)
    assert await cli.record(DAY, commit=False, compare=True) == 0


def test_cli_arguments():
    with pytest.raises(SystemExit):
        cli._parse(["--compare", "--commit", "--date", "2026-12-08"])
    with pytest.raises(SystemExit):
        cli._parse(["--compare"])
    assert cli._parse([]).date is None
