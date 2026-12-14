"""Read-only comparison of KR swing recomputation against stored AT rows.

``record --compare`` diffs the planned signal cohort for one session against
``public.kr_swing_signals`` and the session claim counts. ``label --compare``
recomputes entries and outcomes from the stored entry decision (or, when absent,
the next-open evidence) and diffs them against ``public.kr_swing_entries`` and
``public.kr_swing_outcomes``. Nothing in this module writes.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from . import rules
from .pipeline import ExpectedLabel, SessionPlan, expected_labels
from .store import SignalRecord

EXAMPLES = 20

_STORED_SIGNALS = """
    SELECT id, rule_version, session_date, symbol, grp, display_only, close,
           conditions, capture_time, capture_source, first_enterable_at,
           universe_basis
    FROM public.kr_swing_signals
    WHERE rule_version = $1 AND session_date = $2
    ORDER BY grp, symbol, id
"""

_STORED_SESSION = """
    SELECT group_counts FROM public.kr_swing_sessions
    WHERE rule_version = $1 AND session_date = $2
"""

_STORED_SIGNAL_IDS = """
    SELECT id FROM public.kr_swing_signals
    WHERE session_date < $1
    ORDER BY id
"""

_STORED_ENTRIES = """
    SELECT signal_id, fill_status, entry_session, entry_price, evidence_at
    FROM public.kr_swing_entries
    ORDER BY signal_id
"""

_STORED_OUTCOMES = """
    SELECT signal_id, kind, horizon, fill_status, entry_session, entry_price,
           exit_session, net_return, mfe, mae, touch_result, touch_session,
           evidence_at
    FROM public.kr_swing_outcomes
    ORDER BY signal_id, kind, horizon
"""

SIGNAL_FIELDS = (
    "display_only",
    "close",
    "conditions",
    "capture_time",
    "capture_source",
    "first_enterable_at",
    "universe_basis",
)
ENTRY_FIELDS = ("fill_status", "entry_session", "entry_price", "evidence_at")
OUTCOME_FIELDS = (
    "fill_status",
    "entry_session",
    "entry_price",
    "exit_session",
    "net_return",
    "mfe",
    "mae",
    "touch_result",
    "touch_session",
    "evidence_at",
)


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) and value[:1] in "[{" else value


def _moment(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _canon(value: Any) -> Any:
    value = _json(value)
    if isinstance(value, Decimal):
        return value
    if isinstance(value, datetime):
        return _moment(value)
    return value


def _decimal_or_none(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _present(value: Any) -> Any:
    value = _canon(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def _canon_row(row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    out = dict(row)
    for field in fields:
        if field in {"close", "entry_price", "net_return", "mfe", "mae"}:
            out[field] = _decimal_or_none(out.get(field))
        elif field in {"capture_time", "first_enterable_at", "evidence_at"}:
            out[field] = _moment(out.get(field))
        elif field == "conditions":
            out[field] = _json(out.get(field))
    return out


def _diff_rows(
    stored: dict[Any, dict[str, Any]],
    planned: dict[Any, dict[str, Any]],
    fields: tuple[str, ...],
) -> dict[str, Any]:
    missing = sorted(set(stored) - set(planned))
    extra = sorted(set(planned) - set(stored))
    differing: list[dict[str, Any]] = []
    matched = 0
    for key in sorted(set(stored) & set(planned)):
        left = _canon_row(stored[key], fields)
        right = _canon_row(planned[key], fields)
        changes = [
            {
                "field": field,
                "stored": _present(left[field]),
                "recomputed": _present(right[field]),
            }
            for field in fields
            if left.get(field) != right.get(field)
        ]
        if changes:
            differing.append(
                {"key": list(key) if isinstance(key, tuple) else key, "fields": changes}
            )
        else:
            matched += 1
    return {
        "stored": len(stored),
        "recomputed": len(planned),
        "matched": matched,
        "differing": len(differing),
        "missing_in_recompute": len(missing),
        "extra_in_recompute": len(extra),
        "differing_examples": differing[:EXAMPLES],
        "missing_examples": [
            list(k) if isinstance(k, tuple) else k for k in missing[:EXAMPLES]
        ],
        "extra_examples": [
            list(k) if isinstance(k, tuple) else k for k in extra[:EXAMPLES]
        ],
    }


def _planned_signal_row(record: SignalRecord) -> dict[str, Any]:
    return {
        "display_only": record.display_only,
        "close": record.close,
        "conditions": record.conditions,
        "capture_time": record.capture_time,
        "capture_source": record.capture_source,
        "first_enterable_at": record.first_enterable_at,
        "universe_basis": record.universe_basis,
    }


def diff_signal_rows(
    stored_rows: list[dict[str, Any]],
    plan: SessionPlan,
    *,
    stored_group_counts: dict[str, Any] | None,
) -> dict[str, Any]:
    """Pure record-session diff, separated so fixture tests need no database."""
    stored = {(row["grp"], row["symbol"]): row for row in stored_rows}
    planned = {
        (record.grp, record.symbol): _planned_signal_row(record)
        for record in plan.records
    }
    rows = _diff_rows(stored, planned, SIGNAL_FIELDS)
    planned_counts = {k: int(v) for k, v in plan.counts.items()}
    stored_counts = {k: int(v) for k, v in (stored_group_counts or {}).items()}
    count_diffs = {
        key: {"stored": stored_counts.get(key), "recomputed": planned_counts.get(key)}
        for key in sorted(set(stored_counts) | set(planned_counts))
        if stored_counts.get(key) != planned_counts.get(key)
    }
    groups = {
        grp: {
            "stored": sum(1 for key in stored if key[0] == grp),
            "recomputed": sum(1 for key in planned if key[0] == grp),
        }
        for grp in (rules.GROUP_A, rules.GROUP_B, rules.GROUP_C)
    }
    return {
        "rule_version": rules.RULE_VERSION,
        "session_date": plan.session_date.isoformat(),
        "groups": groups,
        "signals": rows,
        "count_diffs": count_diffs,
        "stored_session_claim": stored_group_counts is not None,
        "match": stored_group_counts is not None
        and not count_diffs
        and not (
            rows["differing"]
            or rows["missing_in_recompute"]
            or rows["extra_in_recompute"]
        ),
    }


async def compare_record(conn: Any, plan: SessionPlan, day: date) -> dict[str, Any]:
    rows = [
        dict(row) for row in await conn.fetch(_STORED_SIGNALS, rules.RULE_VERSION, day)
    ]
    session_row = await conn.fetchrow(_STORED_SESSION, rules.RULE_VERSION, day)
    counts = None if session_row is None else _json(session_row["group_counts"])
    return diff_signal_rows(rows, plan, stored_group_counts=counts)


def _entry_planned(expected: ExpectedLabel) -> dict[str, Any]:
    fill_status, price = expected.decision
    return {
        "fill_status": fill_status,
        "entry_session": expected.entry_session if price is not None else None,
        "entry_price": price,
        "evidence_at": expected.entry_evidence_at,
    }


def _outcome_planned(
    expected: ExpectedLabel,
) -> dict[tuple[int, str, int], dict[str, Any]]:
    rows: dict[tuple[int, str, int], dict[str, Any]] = {}
    for row, evidence_at in expected.outcomes:
        rows[(expected.signal_id, row.kind, row.horizon)] = {
            "fill_status": row.fill_status,
            "entry_session": row.entry_session,
            "entry_price": row.entry_price,
            "exit_session": row.exit_session,
            "net_return": row.net_return,
            "mfe": row.mfe,
            "mae": row.mae,
            "touch_result": row.touch_result,
            "touch_session": row.touch_session,
            "evidence_at": evidence_at,
        }
    return rows


async def compare_labels(conn: Any, run_day: date) -> dict[str, Any]:
    """Diff all entries/outcomes expected as of ``run_day`` against stored rows."""
    expected = await expected_labels(conn, run_day=run_day)
    signal_ids = {
        int(row["id"]) for row in await conn.fetch(_STORED_SIGNAL_IDS, run_day)
    }
    stored_entries = {
        int(row["signal_id"]): dict(row)
        for row in await conn.fetch(_STORED_ENTRIES)
        if int(row["signal_id"]) in signal_ids
    }
    stored_outcomes = {
        (int(row["signal_id"]), row["kind"], int(row["horizon"])): dict(row)
        for row in await conn.fetch(_STORED_OUTCOMES)
        if int(row["signal_id"]) in signal_ids
    }
    planned_entries = {item.signal_id: _entry_planned(item) for item in expected}
    planned_outcomes: dict[tuple[int, str, int], dict[str, Any]] = {}
    for item in expected:
        planned_outcomes.update(_outcome_planned(item))

    entries = _diff_rows(stored_entries, planned_entries, ENTRY_FIELDS)
    outcomes = _diff_rows(stored_outcomes, planned_outcomes, OUTCOME_FIELDS)
    return {
        "run_date": run_day.isoformat(),
        "rule_version": rules.RULE_VERSION,
        "signals_in_scope": len(signal_ids),
        "signals_with_expected_rows": len(expected),
        "entries": entries,
        "outcomes": outcomes,
        "match": not (
            entries["differing"]
            or entries["missing_in_recompute"]
            or entries["extra_in_recompute"]
            or outcomes["differing"]
            or outcomes["missing_in_recompute"]
            or outcomes["extra_in_recompute"]
        ),
    }
