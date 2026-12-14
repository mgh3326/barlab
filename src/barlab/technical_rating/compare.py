"""Read-only comparison of a recomputed rating session against the stored rows.

``--compare --market M --date D`` recomputes session D and diffs it against the
``public.technical_rating`` rows for (M, D, current definition version), keyed by
(symbol, listing). Ratings are reported as exact decimal strings (the shortest
round-trip form of the stored double); votes and missing reasons as stored.
``input_basis_at`` and ``computed_at`` describe the run and are not compared.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from .votes import DEFINITION_VERSION

_STORED = """
    SELECT symbol, listing, rating_all, rating_ma, rating_other, votes, missing_reasons
    FROM public.technical_rating
    WHERE market = $1 AND session_date = $2 AND definition_version = $3
"""
FIELDS = ("rating_all", "rating_ma", "rating_other", "votes", "missing_reasons")
#: Rows listed per category; the counts are always complete.
EXAMPLES = 20


def exact(value: Any) -> Any:
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str) and value[:1] in "{[":
        return json.loads(value)
    return value


def diff_rows(
    stored: list[dict[str, Any]], planned: list[dict[str, Any]], market: str, day: date
) -> dict[str, Any]:
    left = {(r["symbol"], r["listing"]): r for r in stored}
    right = {(r["symbol"], r["listing"]): r for r in planned}
    missing = sorted(set(left) - set(right))
    extra = sorted(set(right) - set(left))
    differing = []
    matched = 0
    for key in sorted(set(left) & set(right)):
        fields = [
            {
                "field": f,
                "stored": exact(left[key][f]),
                "recomputed": exact(right[key][f]),
            }
            for f in FIELDS
            if exact(left[key][f]) != exact(right[key][f])
        ]
        if fields:
            differing.append({"symbol": key[0], "listing": key[1], "fields": fields})
        else:
            matched += 1
    return {
        "market": market,
        "session_date": day.isoformat(),
        "definition_version": DEFINITION_VERSION,
        "rows": {
            "stored": len(left),
            "recomputed": len(right),
            "matched": matched,
            "differing": len(differing),
            "missing_in_recompute": len(missing),
            "extra_in_recompute": len(extra),
        },
        "differing": differing[:EXAMPLES],
        "missing_in_recompute": [list(k) for k in missing[:EXAMPLES]],
        "extra_in_recompute": [list(k) for k in extra[:EXAMPLES]],
        "match": not (differing or missing or extra) and bool(left),
    }


async def compare_session(
    conn: Any, planned: list[dict[str, Any]], market: str, day: date
) -> dict[str, Any]:
    rows = await conn.fetch(_STORED, market, day, DEFINITION_VERSION)
    return diff_rows([dict(r) for r in rows], planned, market, day)
