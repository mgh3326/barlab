"""Read-only KR swing compare behavior. No database."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from decimal import Decimal

import pytest

from barlab.kr_swing import cli, rules
from barlab.kr_swing.compare import _diff_rows, diff_signal_rows
from barlab.kr_swing.pipeline import SessionPlan
from barlab.kr_swing.store import SignalRecord
from barlab.signals.pipeline import KST_TZ

DAY = date(2026, 12, 4)
AT = datetime(2026, 12, 5, 8, tzinfo=KST_TZ)


def _record() -> SignalRecord:
    return SignalRecord(
        rule_version=rules.RULE_VERSION,
        session_date=DAY,
        symbol="000001",
        grp="A",
        display_only=False,
        close=Decimal("100"),
        conditions={"close": "100", "breakout": True},
        capture_time=AT,
        capture_source="kr_candles_1d",
        first_enterable_at=datetime(2026, 12, 7, 9, tzinfo=KST_TZ),
        universe_basis="kr_symbol_universe:current_row_at_record",
    )


def _plan() -> SessionPlan:
    return SessionPlan(
        session_date=DAY,
        records=(_record(),),
        counts={"universe": 1, "group_a": 1, "group_b": 1, "group_c": 0},
    )


def _stored_record() -> dict:
    record = _record()
    return {
        "id": 11,
        "rule_version": record.rule_version,
        "session_date": DAY,
        "symbol": record.symbol,
        "grp": record.grp,
        "display_only": record.display_only,
        "close": record.close,
        "conditions": json.dumps(record.conditions, sort_keys=True),
        "capture_time": record.capture_time,
        "capture_source": record.capture_source,
        "first_enterable_at": record.first_enterable_at,
        "universe_basis": record.universe_basis,
    }


def test_record_diff_matches_a_stored_at_row_and_counts() -> None:
    result = diff_signal_rows(
        [_stored_record()], _plan(), stored_group_counts=dict(_plan().counts)
    )
    assert result["match"] is True
    assert result["signals"]["matched"] == 1
    assert result["signals"]["differing"] == 0
    assert result["groups"]["A"] == {"stored": 1, "recomputed": 1}


def test_record_diff_reports_differing_missing_and_extra_rows() -> None:
    stored = _stored_record()
    stored["close"] = Decimal("101")
    result = diff_signal_rows(
        [stored], _plan(), stored_group_counts=dict(_plan().counts)
    )
    assert result["match"] is False
    assert result["signals"]["differing"] == 1
    change = result["signals"]["differing_examples"][0]["fields"][0]
    assert change == {"field": "close", "stored": "101", "recomputed": "100"}

    assert (
        diff_signal_rows([], _plan(), stored_group_counts=dict(_plan().counts))[
            "signals"
        ]["extra_in_recompute"]
        == 1
    )
    empty_plan = SessionPlan(session_date=DAY, records=(), counts=dict(_plan().counts))
    assert (
        diff_signal_rows(
            [_stored_record()], empty_plan, stored_group_counts=dict(_plan().counts)
        )["signals"]["missing_in_recompute"]
        == 1
    )


def test_row_diff_normalizes_decimal_time_and_jsonb_values() -> None:
    fields = ("entry_price", "evidence_at")
    stored = {
        7: {
            "entry_price": Decimal("101.0"),
            "evidence_at": datetime(2026, 12, 8, 8, tzinfo=KST_TZ),
        }
    }
    planned = {
        7: {
            "entry_price": Decimal("101.00"),
            "evidence_at": datetime(2026, 12, 7, 23, tzinfo=None),
        }
    }
    assert _diff_rows(stored, planned, fields)["matched"] == 1


def test_record_dry_run_never_opens_the_writer(monkeypatch, capsys) -> None:
    """Acceptance proof: dry-run plans and prints, but no write connection exists."""
    plan = SessionPlan(session_date=DAY, records=(), counts={"universe": 0})

    @asynccontextmanager
    async def fake_reader():
        yield object()

    async def fake_plan(conn, day, *, run_day=None):
        assert day == DAY
        return plan

    async def forbidden_writer():
        raise AssertionError("dry-run opened the writer")

    monkeypatch.setattr(cli, "pi_read_transaction", fake_reader)
    monkeypatch.setattr(cli, "plan_session", fake_plan)
    monkeypatch.setattr(cli, "connect_writer", forbidden_writer)
    import asyncio

    assert asyncio.run(cli._record(DAY, commit=False, compare=False)) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "dry_run"
    assert out["inserted"] == 0


def test_cli_parse_rejects_compare_commit_and_refusal_shape(capsys) -> None:
    with pytest.raises(SystemExit):
        cli._parse(["record", "--compare", "--commit", "--date", "2026-12-04"])
    args = cli._parse(["label", "--compare", "--run-date", "2026-12-14"])
    assert args.compare and not args.commit
    assert cli._refusal("collection_incomplete", session_date=DAY) == 2
    out = capsys.readouterr().out
    assert '"reason": "collection_incomplete"' in out
    assert '"status": "refused"' in out


def _loaded_for_compare(day: date, price: str) -> tuple[dict, object]:
    from datetime import timedelta

    from barlab.kr_swing.pipeline import Loaded
    from barlab.kr_swing.rules import Bar

    value = Decimal(price)
    bar = Bar(day, value, value, value, value, Decimal("5000000000"))
    ingested = datetime.combine(day + timedelta(days=1), time(8), tzinfo=KST_TZ)
    item = Loaded(day, bar, ingested, ingested)
    row = {
        "symbol": "000001",
        "time": datetime.combine(day, time(0), tzinfo=KST_TZ),
        "open": value,
        "high": value,
        "low": value,
        "close": value,
        "value": Decimal("5000000000"),
        "first_received_at": ingested,
        "ingested_at": ingested,
    }
    return row, item


class LabelCompareReader:
    def __init__(self, rows):
        self.rows = rows

    async def fetch(self, sql, *args):
        if sql.startswith(
            "SELECT signal_id, kind, horizon FROM public.kr_swing_outcomes"
        ):
            return [
                {
                    "signal_id": r["signal_id"],
                    "kind": r["kind"],
                    "horizon": r["horizon"],
                }
                for r in self.rows["outcomes"]
            ]
        if "FROM public.kr_swing_entries" in sql:
            return self.rows["entries"]
        if "FROM public.kr_swing_outcomes" in sql:
            return self.rows["outcomes"]
        if "FROM public.kr_candles_1d" in sql:
            return self.rows["bars"]
        if sql.startswith("SELECT id FROM public.kr_swing_signals"):
            return [{"id": row["id"]} for row in self.rows["signals"]]
        if "FROM public.kr_swing_signals" in sql:
            return self.rows["signals"]
        raise AssertionError(sql[:100])


def _label_fixture():
    from barlab.signals import krx_calendar

    signal_day = date(2026, 12, 4)
    bars = []
    items = []
    day = signal_day
    prices = ["100", "101", "101", "101", "101", "101"]
    for price in prices:
        row, item = _loaded_for_compare(day, price)
        bars.append(row)
        items.append(item)
        nxt = krx_calendar.next_trading_session(day)
        assert nxt is not None
        day = nxt
    entry_time = datetime.combine(date(2026, 12, 7), time(9), tzinfo=KST_TZ)
    capture = datetime(2026, 12, 5, 8, tzinfo=KST_TZ)
    decision = ("filled", Decimal("101"))
    stored_outcomes = []
    from barlab.kr_swing.pipeline import LabelPlan, outcome_items

    plan = LabelPlan(
        7, Decimal("100"), items[0], tuple(items[1:]), decision, None, frozenset()
    )
    for row, evidence in outcome_items(plan, decision):
        stored = {
            "signal_id": 7,
            "kind": row.kind,
            "horizon": row.horizon,
            "fill_status": row.fill_status,
            "entry_session": row.entry_session,
            "entry_price": row.entry_price,
            "exit_session": row.exit_session,
            "net_return": row.net_return,
            "mfe": row.mfe,
            "mae": row.mae,
            "touch_result": row.touch_result,
            "touch_session": row.touch_session,
            "evidence_at": evidence,
        }
        stored_outcomes.append(stored)
    return {
        "signals": [
            {
                "id": 7,
                "session_date": signal_day,
                "symbol": "000001",
                "close": Decimal("100"),
                "capture_time": capture,
            }
        ],
        "entries": [
            {
                "signal_id": 7,
                "fill_status": "filled",
                "entry_session": date(2026, 12, 7),
                "entry_price": Decimal("101"),
                "evidence_at": items[1].ingested,
            }
        ],
        "outcomes": stored_outcomes,
        "bars": bars,
        "entry_time": entry_time,
    }


def test_label_compare_matches_stored_entries_and_horizon_rows() -> None:
    import asyncio

    from barlab.kr_swing.compare import compare_labels

    rows = _label_fixture()
    result = asyncio.run(compare_labels(LabelCompareReader(rows), date(2026, 12, 14)))
    assert result["entries"]["matched"] == 1
    assert result["outcomes"]["stored"] == 2
    assert result["outcomes"]["recomputed"] == 2
    assert result["outcomes"]["matched"] == 2
    assert result["match"] is True


def test_label_compare_reports_a_differing_stored_outcome() -> None:
    import asyncio

    from barlab.kr_swing.compare import compare_labels

    rows = _label_fixture()
    rows["outcomes"][0]["net_return"] = Decimal("0")
    result = asyncio.run(compare_labels(LabelCompareReader(rows), date(2026, 12, 14)))
    assert result["match"] is False
    assert result["outcomes"]["differing"] == 1
    field = result["outcomes"]["differing_examples"][0]["fields"][0]
    assert field["field"] == "net_return"
    assert field["recomputed"] == "-0.0025"
