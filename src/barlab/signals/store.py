"""The only writer of the KR signal tables from barlab (hk 8600).

Ported from auto_trader ``app.services.kr_signals.store`` for asyncpg.
``public.kr_signal_definitions``, ``public.kr_signal_runs`` and
``public.kr_signal_events`` are insert-only: UPDATE, DELETE and TRUNCATE are
refused by triggers for every role. Definitions and events are written with
``ON CONFLICT DO NOTHING`` on their natural keys, so a re-run never rewrites a
first capture. A definition whose stored content hash differs from the code's
is refused (``DefinitionDrift``): changing a definition means a new version.

Writes go through the writer connection (``AT_PI_WRITE_DSN``, role
``at_barlab_writer``: SELECT+INSERT on these three tables only) inside one
transaction; the read side never sees this DSN.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .definitions import Definition
from .rules import Event

AT_PI_WRITE_DSN = "AT_PI_WRITE_DSN"

_INSERT_DEFINITION = """
    INSERT INTO public.kr_signal_definitions
        (name, version, params, params_sha256, basis, inference)
    VALUES
        ($1, $2, CAST($3 AS jsonb), $4, $5, CAST($6 AS jsonb))
    ON CONFLICT (name, version) DO NOTHING
"""

_LOAD_DEFINITION = """
    SELECT params_sha256 FROM public.kr_signal_definitions
    WHERE name = $1 AND version = $2
"""

_INSERT_RUN = """
    INSERT INTO public.kr_signal_runs (
        session_date, computed_at, input_basis_at, last_good_receipt_at,
        definition_versions, backfilled, universe_basis, counts, undeterminable
    ) VALUES (
        $1, clock_timestamp(), $2, $3,
        CAST($4 AS jsonb), $5, $6,
        CAST($7 AS jsonb), CAST($8 AS jsonb)
    )
    RETURNING id, computed_at
"""

_INSERT_EVENT = """
    INSERT INTO public.kr_signal_events (
        run_id, session_date, symbol, signal, stage, definition_version,
        signal_values, first_captured_at
    ) VALUES (
        $1, $2, $3, $4, $5, $6,
        CAST($7 AS jsonb), $8
    )
    ON CONFLICT (session_date, signal, definition_version, symbol, stage)
    DO NOTHING
"""


class DefinitionDrift(RuntimeError):
    """The code's definition differs from the stored one of the same version."""


@dataclass(frozen=True)
class RunWritten:
    run_id: int
    computed_at: datetime
    events_inserted: int


def _dumps(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _affected(status: str) -> int:
    """asyncpg command tag 'INSERT 0 n' -> n."""
    return int(status.rsplit(" ", 1)[-1])


async def connect_writer() -> Any:
    """Open the writer connection from ``AT_PI_WRITE_DSN`` only."""
    import asyncpg

    dsn = os.environ.get(AT_PI_WRITE_DSN)
    if not dsn:
        raise RuntimeError(f"{AT_PI_WRITE_DSN} is not set")
    try:
        return await asyncpg.connect(dsn)
    except Exception:
        raise ConnectionError("pi write database connection failed") from None


async def ensure_definitions(
    conn: Any, definitions: Mapping[str, Definition]
) -> None:
    """Insert missing definitions and refuse any whose stored content differs."""
    for definition in definitions.values():
        await conn.execute(
            _INSERT_DEFINITION,
            definition.name,
            definition.version,
            _dumps(definition.params),
            definition.params_sha256,
            definition.basis,
            _dumps(definition.inference),
        )
        stored = await conn.fetchval(
            _LOAD_DEFINITION, definition.name, definition.version
        )
        if stored != definition.params_sha256:
            raise DefinitionDrift(
                f"{definition.name} {definition.version}: stored hash {stored} "
                f"differs from the code's {definition.params_sha256}; "
                "a definition change needs a new version"
            )


async def insert_run(
    conn: Any,
    *,
    session_date: date,
    input_basis_at: datetime | None,
    last_good_receipt_at: datetime | None,
    definition_versions: Mapping[str, str],
    backfilled: bool,
    universe_basis: str,
    counts: Mapping[str, Any],
    undeterminable: Mapping[str, Any],
) -> tuple[int, datetime]:
    row = await conn.fetchrow(
        _INSERT_RUN,
        session_date,
        input_basis_at,
        last_good_receipt_at,
        _dumps(dict(definition_versions)),
        backfilled,
        universe_basis,
        _dumps(counts),
        _dumps(undeterminable),
    )
    return int(row["id"]), row["computed_at"]


async def insert_events(
    conn: Any,
    *,
    run_id: int,
    session_date: date,
    first_captured_at: datetime,
    definition_versions: Mapping[str, str],
    events: Sequence[Event],
) -> int:
    """Insert events not already captured. Returns the number actually inserted."""
    inserted = 0
    for event in events:
        status = await conn.execute(
            _INSERT_EVENT,
            run_id,
            session_date,
            event.symbol,
            event.signal,
            event.stage,
            definition_versions[event.signal],
            _dumps(event.values),
            first_captured_at,
        )
        inserted += _affected(status)
    return inserted


async def write_run(
    conn: Any,
    plan: Any,
    *,
    universe_basis: str,
) -> RunWritten:
    """Definitions, one run row and its events in a single transaction."""
    async with conn.transaction():
        await ensure_definitions(conn, plan.definitions)
        versions = {
            name: definition.version
            for name, definition in plan.definitions.items()
        }
        run_id, computed_at = await insert_run(
            conn,
            session_date=plan.session_date,
            input_basis_at=plan.result.input_basis_at,
            last_good_receipt_at=plan.result.last_good_receipt_at,
            definition_versions=versions,
            backfilled=plan.backfilled,
            universe_basis=universe_basis,
            counts=plan.counts,
            undeterminable=plan.result.undeterminable,
        )
        inserted = await insert_events(
            conn,
            run_id=run_id,
            session_date=plan.session_date,
            first_captured_at=computed_at,
            definition_versions=versions,
            events=plan.result.events,
        )
    return RunWritten(
        run_id=run_id, computed_at=computed_at, events_inserted=inserted
    )
