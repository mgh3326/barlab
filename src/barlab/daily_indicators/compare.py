"""Compare a recomputation with the latest stored v2 rows for each logical key."""

import json
from collections.abc import Iterable
from decimal import Decimal

from .pipeline import IDENTITY, Row

EXAMPLES = 10


def _identity(row: Row) -> tuple:
    return tuple(row[field] for field in IDENTITY)


def _value(field: str, value: object) -> object:
    if field == "missing_reasons" and isinstance(value, str):
        return json.loads(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def diff(recomputed: Iterable[Row], stored: Iterable[Row]) -> dict:
    old = {_identity(row): row for row in stored}
    matched = changed = missing = 0
    examples = []

    def example(key: tuple, **details: object) -> None:
        if len(examples) < EXAMPLES:
            examples.append({**dict(zip(IDENTITY, key, strict=True)), **details})

    for row in recomputed:
        key = _identity(row)
        previous = old.pop(key, None)
        if previous is None:
            missing += 1
            example(key, status="missing", input_fingerprint=row["input_fingerprint"])
            continue
        fields = {}
        for field, value in row.items():
            actual = _value(field, value)
            expected = _value(field, previous[field])
            if actual != expected:
                fields[field] = {"recomputed": actual, "stored": expected}
        if fields:
            changed += 1
            example(key, status="changed", fields=fields)
        else:
            matched += 1
    for key, row in sorted(old.items()):
        example(key, status="stored_only", input_fingerprint=row["input_fingerprint"])
    return {
        "recomputed": matched + changed + missing,
        "stored": matched + changed + len(old),
        "matched": matched,
        "changed": changed,
        "missing": missing,
        "stored_only": len(old),
        "examples": examples,
    }
