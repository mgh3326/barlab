"""Read-only KR swing compare behavior. No database."""

from __future__ import annotations

import json
from datetime import date, datetime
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
    result = diff_signal_rows([stored], _plan(), stored_group_counts=dict(_plan().counts))
    assert result["match"] is False
    assert result["signals"]["differing"] == 1
    change = result["signals"]["differing_examples"][0]["fields"][0]
    assert change == {"field": "close", "stored": "101", "recomputed": "100"}

    assert diff_signal_rows([], _plan(), stored_group_counts=dict(_plan().counts))[
        "signals"
    ]["extra_in_recompute"] == 1
    empty_plan = SessionPlan(session_date=DAY, records=(), counts=dict(_plan().counts))
    assert diff_signal_rows([_stored_record()], empty_plan, stored_group_counts=dict(_plan().counts))[
        "signals"
    ]["missing_in_recompute"] == 1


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


def test_cli_parse_rejects_compare_commit_and_refusal_shape(capsys) -> None:
    with pytest.raises(SystemExit):
        cli._parse(["record", "--compare", "--commit", "--date", "2026-12-04"])
    args = cli._parse(["label", "--compare", "--run-date", "2026-12-14"])
    assert args.compare and not args.commit
    assert cli._refusal("collection_incomplete", session_date=DAY) == 2
    out = capsys.readouterr().out
    assert '"reason": "collection_incomplete"' in out
    assert '"status": "refused"' in out
