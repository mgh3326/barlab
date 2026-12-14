"""Technical rating settlement, store, compare and CLI (hk 8970). No database.

Settlement cases are ported from auto_trader
``tests/services/technical_rating/test_store_and_api.py``.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import polars as pl
import pytest

from barlab.technical_rating import cli, compare, pipeline, sessions, store
from barlab.technical_rating.votes import DEFINITION_VERSION

from .aio import aio

DAY = date(2026, 12, 9)
SETTLED = datetime(2026, 12, 9, 21, tzinfo=UTC)  # XNYS close of DAY
BASIS = SETTLED + timedelta(hours=1)


def us_row(session, *, symbol="BRK.B", listing="NYSE", delay=1, **extra):
    """A US daily row for ``session`` written ``delay`` minutes after its close."""
    close_at = datetime.combine(session, datetime.min.time(), UTC) + timedelta(hours=21)
    row = {
        "symbol": symbol,
        "listing": listing,
        "time": datetime.combine(session, datetime.min.time(), UTC),
        "high": 510.0,
        "low": 490.0,
        "close": 500.0,
        "volume": 100.0,
        "ingested_at": close_at + timedelta(minutes=delay),
        "input_basis_at": BASIS,
        "official_match": False,
    }
    return row | extra


def deadlines_for(days):
    return {
        d: datetime.combine(d, datetime.min.time(), UTC) + timedelta(hours=21)
        for d in days
    }


def histories(rows, days, *, market="us", day=DAY):
    frame = pipeline.rows_frame(rows)
    return pipeline.settled_histories(frame, market, day, deadlines_for(days))


def window(n, end=DAY):
    return [end - timedelta(days=offset) for offset in range(n - 1, -1, -1)]


def test_no_history_for_an_unsettled_or_absent_target():
    days = window(1)
    # written one minute before the close: not settled
    early = histories([us_row(DAY, delay=-1)], days)
    assert early.is_empty() or early.height == 0
    assert histories([], days).is_empty()
    # the session before the target alone is no history for the target
    assert histories([us_row(DAY - timedelta(days=1))], window(2)).height == 0


def test_the_deadline_is_inclusive_and_the_basis_is_an_upper_bound():
    days = window(1)
    assert histories([us_row(DAY, delay=0)], days).height == 1  # deadline <= ingested
    late = us_row(DAY, delay=61)  # ingested after the basis (close + 60 min)
    assert histories([late], days).height == 0


def test_a_gap_stops_the_observation_window():
    days = window(13)
    rows = [us_row(d) for d in days[:-5] + days[-4:]]  # sessions -5 is absent
    result = histories(rows, days)
    assert result.height == 1
    assert result["close"][0].to_list() == [500.0] * 4  # only the 4 after the gap
    assert result["input_basis_at"][0] == BASIS
    snap = pipeline.snapshots_from_histories(result, "us", DAY)[0]
    assert snap["session_date"] == DAY and snap["rating_all"] is None
    assert snap["missing_reasons"]["SMA10"] == "insufficient_history"
    assert snap["missing_reasons"]["Mom"] == "insufficient_history"


def test_an_unsettled_bar_ends_the_window_at_the_newer_side():
    days = window(5)
    rows = [us_row(d) for d in days]
    rows[1] = us_row(days[1], delay=-30)  # unsettled third-from-oldest
    result = histories(rows, days)
    assert result["close"][0].to_list() == [500.0] * 3  # days[2:]


def test_history_is_oldest_first_with_one_row_per_session_last_wins():
    days = window(3)
    rows = [
        us_row(days[0], close=1.0),
        us_row(days[1], close=2.0),
        us_row(days[2], close=3.0),
        us_row(days[2], close=4.0),  # same session again: the later row wins
    ]
    assert histories(rows, days)["close"][0].to_list() == [1.0, 2.0, 4.0]


def test_listings_of_one_symbol_rate_separately():
    days = window(2)
    rows = [us_row(d, listing=x) for x in ("NASDAQ", "NYSE") for d in days]
    out = histories(rows, days)
    assert sorted(out["listing"].to_list()) == ["NASDAQ", "NYSE"]


@pytest.mark.parametrize("official_match", [False, True])
def test_kr_requires_an_official_ohlc_match_on_the_target(official_match):
    day = date(2026, 12, 8)
    deadline = datetime(2026, 12, 9, tzinfo=sessions.KST_TZ)
    row = us_row(day, symbol="005930", listing="KRX", official_match=official_match)
    row["time"] = datetime.combine(
        day, datetime.min.time(), sessions.KST_TZ
    ).astimezone(UTC)
    row["ingested_at"] = deadline + timedelta(hours=7)
    row["input_basis_at"] = deadline + timedelta(days=1)
    frame = pipeline.rows_frame([row])
    out = pipeline.settled_histories(frame, "kr", day, {day: deadline})
    assert (out.height == 1) is official_match


def test_kr_sessions_are_keyed_by_the_kst_date():
    # 2026-12-08 00:00 KST is 2026-12-07 15:00 UTC; the KST date is the session.
    day = date(2026, 12, 8)
    row = us_row(day, symbol="005930", listing="KRX", official_match=True)
    row["time"] = datetime(2026, 12, 7, 15, tzinfo=UTC)
    deadline = datetime(2026, 12, 9, tzinfo=sessions.KST_TZ)
    row["ingested_at"], row["input_basis_at"] = deadline, deadline + timedelta(hours=1)
    out = pipeline.settled_histories(
        pipeline.rows_frame([row]), "kr", day, {day: deadline}
    )
    assert out.height == 1


# --- session deadlines ---------------------------------------------------------


def test_kr_deadline_is_the_next_kst_midnight_and_us_is_the_regular_close():
    kr = sessions.session_bounds("kr", date(2026, 12, 10))
    assert len(kr) == 400
    assert kr[date(2026, 12, 10)] == datetime(2026, 12, 11, tzinfo=sessions.KST_TZ)
    us = sessions.session_bounds("us", date(2026, 12, 10))
    assert us[date(2026, 12, 10)] == datetime(2026, 12, 10, 21, tzinfo=UTC)  # 16:00 EST
    # the day after Thanksgiving closes at 13:00 EST (early close)
    early = sessions.session_bounds("us", date(2026, 11, 27))[date(2026, 11, 27)]
    assert early == datetime(2026, 11, 27, 18, tzinfo=UTC)
    # not a session (a Saturday): nothing to rate
    assert sessions.session_bounds("us", date(2026, 12, 12)) == {}
    assert sessions.session_bounds("kr", date(2026, 12, 13)) == {}


def test_the_default_session_is_the_latest_one_past_its_deadline():
    # Monday 2026-12-14 09:00 UTC: the US Friday close and the KR Friday have passed.
    now = datetime(2026, 12, 14, 9, tzinfo=UTC)
    assert sessions.default_session("us", now) == date(2026, 12, 11)
    assert sessions.default_session("kr", now) == date(2026, 12, 11)
    # Monday 2026-12-14 00:30 KST: Monday's KR deadline is tomorrow
    assert sessions.default_session(
        "kr", datetime(2026, 12, 13, 15, 30, tzinfo=UTC)
    ) == date(2026, 12, 11)


# --- build_session ---------------------------------------------------------------


class FakeConn:
    def __init__(self, records=(), stored=()):
        self.records, self.stored = list(records), list(stored)
        self.statements: list[tuple] = []
        self.batches: list[list[tuple]] = []
        self.closed = False

    async def fetch(self, sql, *args):
        self.statements.append((sql, args))
        return self.stored if "technical_rating" in sql else self.records

    async def executemany(self, sql, args):
        self.statements.append((sql, None))
        self.batches.append(list(args))

    @asynccontextmanager
    async def transaction(self):
        yield

    async def close(self):
        self.closed = True


def patch_bounds(monkeypatch, days):
    monkeypatch.setattr(pipeline, "session_bounds", lambda m, d: deadlines_for(days))


@aio
async def test_a_session_before_its_deadline_reads_nothing(monkeypatch):
    patch_bounds(monkeypatch, window(2))
    conn = FakeConn([us_row(DAY)])
    now = SETTLED - timedelta(seconds=1)
    assert await pipeline.build_session(conn, "us", DAY, now=now) == []
    assert conn.statements == []


@aio
async def test_build_session_rates_each_symbol_listing(monkeypatch):
    days = window(3)
    patch_bounds(monkeypatch, days)
    rows = [us_row(d, symbol=s) for s in ("AAA", "BBB") for d in days]
    conn = FakeConn(rows)
    out = await pipeline.build_session(conn, "us", DAY, now=BASIS)
    assert [s["symbol"] for s in out] == ["AAA", "BBB"]
    snap = out[0]
    assert snap["market"] == "us" and snap["definition_version"] == DEFINITION_VERSION
    assert snap["input_basis_at"] == BASIS and snap["rating_all"] is None
    sql, args = conn.statements[0]
    assert "public.us_candles_1d" in sql and "INSERT" not in sql.upper()
    assert args == (
        datetime.combine(days[0], datetime.min.time(), UTC),
        datetime.combine(DAY + timedelta(days=1), datetime.min.time(), UTC),
    )


def test_the_kr_query_keeps_the_official_ohlc_match_and_the_krx_venue():
    sql = pipeline.DAILY_SQL["kr"]
    assert "c.venue = 'KRX'" in sql
    assert "(c.open, c.high, c.low, c.close) =" in sql
    assert "(o.open_price, o.high_price, o.low_price, o.close_price)" in sql
    assert "ORDER BY c.symbol, listing, c.time" in sql


# --- store ---------------------------------------------------------------------------


def snapshot(symbol="AAA", **override):
    return {
        "market": "us",
        "symbol": symbol,
        "listing": "NYSE",
        "session_date": DAY,
        "definition_version": DEFINITION_VERSION,
        "input_basis_at": BASIS,
        "rating_all": 0.5,
        "rating_ma": 1.0,
        "rating_other": 0.0,
        "votes": {"SMA10": 1},
        "missing_reasons": {"SMA20": "insufficient_history"},
    } | override


@aio
async def test_store_inserts_the_session_in_one_transaction_without_rewrites():
    conn = FakeConn()
    await store.insert_session(
        conn, [snapshot("AAA"), snapshot("BBB", rating_all=None)]
    )
    sql, _ = conn.statements[0]
    assert (
        "ON CONFLICT (market, symbol, listing, session_date, definition_version)" in sql
    )
    assert "DO NOTHING" in sql and "GREATEST(clock_timestamp(), $6)" in sql
    assert not any(w in sql.upper() for w in ("UPDATE", "DELETE", "TRUNCATE"))
    first, second = conn.batches[0]
    assert first[1] == "AAA" and second[6] is None
    assert json.loads(first[9]) == {"SMA10": 1}
    assert len(first) == 11  # computed_at is the database clock, not a parameter


# --- compare -------------------------------------------------------------------------


def stored(planned, **override):
    return {
        **planned,
        "votes": json.dumps(planned["votes"]),
        "missing_reasons": json.dumps(planned["missing_reasons"]),
    } | override


@aio
async def test_compare_reports_matched_differing_missing_and_extra():
    a, b, c = snapshot("AAA"), snapshot("BBB"), snapshot("CCC")
    rows = [stored(a), stored(b, rating_ma=0.5), stored(snapshot("OLD"))]
    diff = await compare.compare_session(FakeConn(stored=rows), [a, b, c], "us", DAY)
    assert diff["rows"] == {
        "stored": 3,
        "recomputed": 3,
        "matched": 1,
        "differing": 1,
        "missing_in_recompute": 1,
        "extra_in_recompute": 1,
    }
    assert diff["differing"] == [
        {
            "symbol": "BBB",
            "listing": "NYSE",
            "fields": [{"field": "rating_ma", "stored": "0.5", "recomputed": "1.0"}],
        }
    ]
    assert diff["missing_in_recompute"] == [["OLD", "NYSE"]]
    assert diff["extra_in_recompute"] == [["CCC", "NYSE"]]
    assert not diff["match"]


@aio
async def test_compare_matches_identical_rows_and_empty_store_is_no_match():
    a = snapshot("AAA")
    diff = await compare.compare_session(FakeConn(stored=[stored(a)]), [a], "us", DAY)
    assert diff["match"] and diff["rows"]["matched"] == 1
    diff = await compare.compare_session(FakeConn(stored=[]), [a], "us", DAY)
    assert not diff["match"] and diff["rows"]["extra_in_recompute"] == 1


# --- cli -----------------------------------------------------------------------------


@pytest.fixture
def harness(monkeypatch):
    conns = {"reader": FakeConn(), "writer": FakeConn()}
    plan = SimpleNamespace(snapshots=[snapshot("AAA"), snapshot("BBB")])

    @asynccontextmanager
    async def reader():
        yield conns["reader"]

    async def writer():
        return conns["writer"]

    async def build(conn, market, day):
        return plan.snapshots

    monkeypatch.setattr(cli, "pi_read_transaction", reader)
    monkeypatch.setattr(cli, "connect_writer", writer)
    monkeypatch.setattr(cli, "build_session", build)
    return SimpleNamespace(conns=conns, plan=plan)


@aio
async def test_preview_writes_nothing_and_prints_the_at_summary(harness, capsys):
    assert await cli.run("us", DAY, commit=False) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "preview",
        "market": "us",
        "session_date": "2026-12-09",
        "eligible": 2,
    }
    assert harness.conns["writer"].statements == []


@aio
async def test_commit_only_inserts(harness, capsys):
    assert await cli.run("us", DAY, commit=True) == 0
    assert (
        json.loads(capsys.readouterr().out)["status"] == "recorded_or_already_present"
    )
    writer = harness.conns["writer"]
    assert len(writer.batches[0]) == 2 and writer.closed
    assert all("INSERT INTO public.technical_rating" in s for s, _ in writer.statements)


@aio
async def test_an_unsettled_session_exits_two_and_never_connects_the_writer(
    harness, capsys
):
    harness.plan.snapshots = []
    assert await cli.run("kr", DAY, commit=True) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "settled_inputs_unavailable",
        "market": "kr",
        "session_date": "2026-12-09",
        "eligible": 0,
    }
    assert harness.conns["writer"].statements == []
    assert not harness.conns["writer"].closed


@aio
async def test_compare_is_read_only_and_exits_one_on_a_difference(harness, capsys):
    reader = harness.conns["reader"]
    reader.stored = [stored(s) for s in harness.plan.snapshots]
    assert await cli.run("us", DAY, commit=False, compare=True) == 0
    capsys.readouterr()
    reader.stored = [stored(harness.plan.snapshots[0])]
    assert await cli.run("us", DAY, commit=False, compare=True) == 1
    assert json.loads(capsys.readouterr().out)["rows"]["extra_in_recompute"] == 1
    assert harness.conns["writer"].statements == []


def test_cli_arguments():
    with pytest.raises(SystemExit):
        cli._parse(["--market", "us", "--compare", "--commit", "--date", "2026-12-09"])
    with pytest.raises(SystemExit):
        cli._parse(["--market", "us", "--compare"])
    with pytest.raises(SystemExit):
        cli._parse([])
    with pytest.raises(SystemExit):
        cli._parse(["--market", "jp"])
    args = cli._parse(["--market", "kr"])
    assert args.date is None and not args.commit


def test_empty_frame_has_no_histories():
    empty = pipeline.rows_frame([])
    assert empty.height == 0 and isinstance(empty, pl.DataFrame)
