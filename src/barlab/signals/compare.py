"""Read-only comparison of a recomputed session against stored AT rows (hk 8969).

``--compare --date D`` recomputes session D with this code and diffs the result
against the run counts and events AT already stored for D on pi. Nothing is
written: the whole check runs inside the read transaction.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from .pipeline import UNIVERSE_BASIS, RunPlan

_RUNS_SQL = """
    SELECT id, computed_at, input_basis_at, last_good_receipt_at,
           definition_versions, backfilled, universe_basis, counts, undeterminable
    FROM public.kr_signal_runs
    WHERE session_date = $1
    ORDER BY id
"""

_EVENTS_SQL = """
    SELECT symbol, signal, stage, definition_version, signal_values
    FROM public.kr_signal_events
    WHERE session_date = $1
"""


def _json(value: Any) -> Any:
    """asyncpg returns jsonb as str; normalize to parsed JSON."""
    return json.loads(value) if isinstance(value, str) else value


def _event_key(event: dict[str, Any]) -> tuple:
    return (
        event["symbol"],
        event["signal"],
        event["stage"],
        event.get("definition_version"),
    )


async def compare_session(conn: Any, plan: RunPlan, day: date) -> dict[str, Any]:
    """Diff ``plan`` against what AT stored for ``day``. Read-only."""
    runs = [dict(row) for row in await conn.fetch(_RUNS_SQL, day)]
    stored_events = [dict(row) for row in await conn.fetch(_EVENTS_SQL, day)]
    for event in stored_events:
        event["signal_values"] = _json(event["signal_values"])

    versions = {
        name: definition.version for name, definition in plan.definitions.items()
    }
    planned_events = [
        {
            "symbol": event.symbol,
            "signal": event.signal,
            "stage": event.stage,
            "definition_version": versions[event.signal],
            "signal_values": event.values,
        }
        for event in plan.result.events
    ]

    planned_keys = {_event_key(e): e for e in planned_events}
    stored_keys = {_event_key(e): e for e in stored_events}
    missing = sorted(set(stored_keys) - set(planned_keys))
    extra = sorted(set(planned_keys) - set(stored_keys))
    value_diffs = []
    for key in sorted(set(stored_keys) & set(planned_keys)):
        if stored_keys[key]["signal_values"] != planned_keys[key]["signal_values"]:
            value_diffs.append(
                {
                    "event": list(key),
                    "stored": stored_keys[key]["signal_values"],
                    "planned": planned_keys[key]["signal_values"],
                }
            )

    latest = runs[-1] if runs else None
    count_diffs: dict[str, dict[str, Any]] = {}
    if latest is not None:
        stored_counts = _json(latest["counts"])
        for key in sorted(set(stored_counts) | set(plan.counts)):
            if key == "inputs":
                continue  # input statistics are run-environment detail
            if stored_counts.get(key) != plan.counts.get(key):
                count_diffs[key] = {
                    "stored": stored_counts.get(key),
                    "planned": plan.counts.get(key),
                }
        stored_und = _json(latest["undeterminable"])
        und_diffs = {
            signal: {"stored": stored_und.get(signal), "planned": plan.result.undeterminable.get(signal)}
            for signal in set(stored_und) | set(plan.result.undeterminable)
            if stored_und.get(signal) != plan.result.undeterminable.get(signal)
        }
        if und_diffs:
            count_diffs["undeterminable"] = und_diffs

    matched = len(set(stored_keys) & set(planned_keys)) - len(value_diffs)
    return {
        "session_date": day.isoformat(),
        "stored_runs": len(runs),
        "compared_run_id": latest["id"] if latest else None,
        "events": {
            "stored": len(stored_events),
            "planned": len(planned_events),
            "matched": matched,
            "missing_in_recompute": [list(k) for k in missing],
            "extra_in_recompute": [list(k) for k in extra],
            "value_diffs": value_diffs,
        },
        "count_diffs": count_diffs,
        "run_fields": (
            {
                "backfilled": {
                    "stored": latest["backfilled"],
                    "planned": plan.backfilled,
                },
                "definition_versions": {
                    "stored": _json(latest["definition_versions"]),
                    "planned": versions,
                },
                "universe_basis": {
                    "stored": latest["universe_basis"],
                    "planned": UNIVERSE_BASIS,
                },
            }
            if latest
            else None
        ),
        "match": not (missing or extra or value_diffs or count_diffs),
    }
