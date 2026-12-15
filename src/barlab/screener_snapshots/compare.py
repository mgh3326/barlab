"""Read-only diff between a Polars plan and stored AT snapshot rows."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

from .pipeline import VALUE_COLUMNS


def _canon(value: Any) -> Any:
    if isinstance(value, Decimal):
        return Decimal(str(value))
    if isinstance(value, str) and value[:1] in "[{":
        return json.loads(value)
    return value


def diff_rows(
    market: str,
    day: date,
    planned: list[dict[str, Any]],
    stored: dict[tuple[str, date], dict[str, Any]],
) -> dict[str, Any]:
    expected = {(row["symbol"], row["snapshot_date"]): row for row in planned}
    missing = sorted(set(stored) - set(expected))
    extra = sorted(set(expected) - set(stored))
    differing: list[dict[str, Any]] = []
    matched = 0
    for key in sorted(set(expected) & set(stored)):
        fields = [
            {
                "field": column,
                "stored": str(stored[key].get(column))
                if isinstance(stored[key].get(column), Decimal)
                else stored[key].get(column),
                "recomputed": str(expected[key].get(column))
                if isinstance(expected[key].get(column), Decimal)
                else expected[key].get(column),
            }
            for column in VALUE_COLUMNS
            if _canon(stored[key].get(column)) != _canon(expected[key].get(column))
        ]
        if fields:
            differing.append({"key": list(key), "fields": fields})
        else:
            matched += 1
    return {
        "market": market,
        "date": day.isoformat(),
        "stored": len(stored),
        "recomputed": len(expected),
        "matched": matched,
        "differing": len(differing),
        "missing_in_recompute": len(missing),
        "extra_in_recompute": len(extra),
        "differing_examples": differing[:10],
        "missing_examples": [list(key) for key in missing[:10]],
        "extra_examples": [list(key) for key in extra[:10]],
        "match": not missing and not extra and not differing,
    }
