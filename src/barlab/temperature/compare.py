"""Read-only comparison of a recomputed temperature against the stored AT row.

``--compare --date D`` recomputes session D and diffs it against
``public.kr_market_temperature`` for D and the current definition version.
Values are reported as exact decimal strings (shortest round-trip form of the
stored double). ``computed_at``, ``input_basis_at`` and ``backfilled`` describe
the run, not the market, so they are shown but never counted as differences.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from .pipeline import COMPONENTS, DEFINITION_VERSION, Snapshot

_STORED = """
    SELECT session_date, long_trend, short_trend, rising_share, near_high,
           overheat_minus_oversold, counts, composite, composite_basis,
           definition_version, computed_at, input_basis_at, backfilled
    FROM public.kr_market_temperature
    WHERE session_date = $1 AND definition_version = $2
"""

VALUE_FIELDS = (*COMPONENTS, "composite", "composite_basis", "counts")


def exact(value: Any) -> Any:
    """Exact decimal string of a number; other values pass through."""
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str) and value.startswith(("{", "[")):
        return json.loads(value)
    return value


def diff_snapshot(stored: dict[str, Any] | None, snapshot: Snapshot) -> dict[str, Any]:
    planned = snapshot.as_row()
    differing: list[dict[str, Any]] = []
    matched: list[str] = []
    if stored is not None:
        for field in VALUE_FIELDS:
            left, right = exact(stored[field]), exact(planned[field])
            if left == right:
                matched.append(field)
            else:
                differing.append({"field": field, "stored": left, "recomputed": right})
    rows_match = stored is not None and not differing
    return {
        "session_date": snapshot.session_date.isoformat(),
        "definition_version": DEFINITION_VERSION,
        "rows": {
            "stored": int(stored is not None),
            "recomputed": 1,
            "matched": int(rows_match),
            "differing": int(stored is not None and bool(differing)),
            "missing_in_recompute": 0,
            "extra_in_recompute": int(stored is None),
        },
        "matched_fields": matched,
        "differing_fields": differing,
        "run_fields": (
            {
                name: {
                    "stored": _text(stored[name]),
                    "recomputed": _text(planned[name]),
                }
                for name in ("backfilled", "input_basis_at", "computed_at")
            }
            if stored is not None
            else None
        ),
        "match": rows_match,
    }


def _text(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


async def compare_session(conn: Any, snapshot: Snapshot, day: date) -> dict[str, Any]:
    row = await conn.fetchrow(_STORED, day, DEFINITION_VERSION)
    return diff_snapshot(dict(row) if row is not None else None, snapshot)
