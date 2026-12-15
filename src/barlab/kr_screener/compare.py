"""Compare a recomputed publication with the latest stored publication."""

from decimal import Decimal, InvalidOperation


def _decimal_value(value: object) -> Decimal | None:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation:
            pass
    return None


def _metric_values_equal(expected: object, stored: object) -> bool:
    if not isinstance(expected, dict) or not isinstance(stored, dict):
        return type(expected) is type(stored) and expected == stored
    if expected.keys() != stored.keys():
        return False
    for key, computed in expected.items():
        persisted = stored[key]
        computed_decimal = _decimal_value(computed)
        stored_decimal = _decimal_value(persisted)
        if computed_decimal is not None and stored_decimal is not None:
            if computed_decimal != stored_decimal:
                return False
        elif type(computed) is not type(persisted) or computed != persisted:
            return False
    return True


def _fields(expected: dict, stored: dict) -> dict:
    return {
        key: {"computed": expected.get(key), "stored": stored.get(key)}
        for key in sorted(expected.keys() | stored.keys())
        if (
            not _metric_values_equal(expected.get(key), stored.get(key))
            if key == "metric_values"
            else expected.get(key) != stored.get(key)
        )
        or (key in expected) != (key in stored)
    }


def diff_publication(expected: dict, stored: dict | None) -> dict:
    if stored is None:
        return {"match": False, "reason": "no_stored_run"}
    header = _fields(
        {key: value for key, value in expected.items() if key != "rows"},
        {
            key: value
            for key, value in stored.items()
            if key not in {"id", "rows", "computed_at", "preset_scope"}
        },
    )
    computed_rows = {row["symbol"]: row for row in expected["rows"]}
    stored_rows = {row["symbol"]: row for row in stored["rows"]}
    missing = sorted(computed_rows.keys() - stored_rows.keys())
    extra = sorted(stored_rows.keys() - computed_rows.keys())
    differing = {
        symbol: differences
        for symbol in sorted(computed_rows.keys() & stored_rows.keys())
        if (differences := _fields(computed_rows[symbol], stored_rows[symbol]))
    }
    return {
        "match": not (header or missing or extra or differing),
        "stored_run_id": stored["id"],
        "header": header,
        "matched": len(computed_rows.keys() & stored_rows.keys()) - len(differing),
        "differing": differing,
        "missing": missing,
        "extra": extra,
    }
