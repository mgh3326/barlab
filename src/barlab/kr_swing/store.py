"""The only writer of the KR swing tables from barlab (hk 8231 port).

``public.kr_swing_signals``, ``public.kr_swing_sessions``,
``public.kr_swing_entries`` and ``public.kr_swing_outcomes`` are insert-only:
the database triggers refuse UPDATE, DELETE and TRUNCATE for every role. Every
insert here is ``ON CONFLICT DO NOTHING`` on the natural key, so a re-run writes
zero rows and the first stored value is never overwritten. Reads never use the
writer connection; the writer is opened by :func:`barlab.signals.store.connect_writer`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .rules import OutcomeRow

_INSERT_SIGNAL = """
    INSERT INTO public.kr_swing_signals (
        rule_version, session_date, symbol, grp, display_only, close,
        conditions, capture_time, capture_source, first_enterable_at,
        universe_basis
    ) VALUES (
        $1, $2, $3, $4, $5, $6,
        CAST($7 AS jsonb), $8, $9, $10, $11
    )
    ON CONFLICT (rule_version, session_date, symbol, grp) DO NOTHING
"""

_CLAIM_SESSION = """
    INSERT INTO public.kr_swing_sessions (rule_version, session_date, group_counts)
    VALUES ($1, $2, CAST($3 AS jsonb))
    ON CONFLICT (rule_version, session_date) DO NOTHING
    RETURNING session_date
"""

_INSERT_ENTRY = """
    INSERT INTO public.kr_swing_entries (
        signal_id, fill_status, entry_session, entry_price, evidence_at
    ) VALUES (
        $1, $2, $3, $4, $5
    )
    ON CONFLICT (signal_id) DO NOTHING
"""

_LOAD_ENTRY = """
    SELECT fill_status, entry_price FROM public.kr_swing_entries
    WHERE signal_id = $1
"""

_INSERT_OUTCOME = """
    INSERT INTO public.kr_swing_outcomes (
        signal_id, kind, horizon, fill_status, entry_session, entry_price,
        exit_session, net_return, mfe, mae, touch_result, touch_session,
        evidence_at
    ) VALUES (
        $1, $2, $3, $4, $5, $6,
        $7, $8, $9, $10, $11, $12,
        $13
    )
    ON CONFLICT (signal_id, kind, horizon) DO NOTHING
"""


@dataclass(frozen=True)
class SignalRecord:
    rule_version: str
    session_date: date
    symbol: str
    grp: str
    display_only: bool
    close: Decimal
    conditions: dict[str, object]
    capture_time: datetime
    capture_source: str
    first_enterable_at: datetime
    universe_basis: str


@dataclass(frozen=True)
class RecordWritten:
    claimed: bool
    inserted: int


def _dumps(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _affected(status: str) -> int:
    """asyncpg command tag 'INSERT 0 n' -> n."""
    return int(status.rsplit(" ", 1)[-1])


async def insert_signals(conn: Any, records: Sequence[SignalRecord]) -> int:
    """Insert signal rows. Returns the number actually inserted."""
    inserted = 0
    for record in records:
        status = await conn.execute(
            _INSERT_SIGNAL,
            record.rule_version,
            record.session_date,
            record.symbol,
            record.grp,
            record.display_only,
            record.close,
            _dumps(record.conditions),
            record.capture_time,
            record.capture_source,
            record.first_enterable_at,
            record.universe_basis,
        )
        inserted += _affected(status)
    return inserted


async def claim_session(
    conn: Any,
    rule_version: str,
    session_date: date,
    counts: dict[str, int],
) -> bool:
    """Claim one rule and session. True only for the first claim."""
    row = await conn.fetchrow(
        _CLAIM_SESSION, rule_version, session_date, _dumps(counts)
    )
    return row is not None


async def store_entry(
    conn: Any,
    signal_id: int,
    decision: tuple[str, Decimal | None],
    *,
    entry_session: date,
    evidence_at: datetime,
) -> tuple[str, Decimal | None]:
    """Store the next-open decision once and return the stored (winning) decision."""
    fill_status, entry_price = decision
    await conn.execute(
        _INSERT_ENTRY,
        signal_id,
        fill_status,
        entry_session if entry_price is not None else None,
        entry_price,
        evidence_at,
    )
    row = await conn.fetchrow(_LOAD_ENTRY, signal_id)
    price = None if row["entry_price"] is None else Decimal(str(row["entry_price"]))
    return (row["fill_status"], price)


async def insert_outcomes(
    conn: Any,
    signal_id: int,
    items: Sequence[tuple[OutcomeRow, datetime]],
) -> int:
    """Insert outcome rows for one signal, each with its evidence timestamp."""
    inserted = 0
    for row, evidence_at in items:
        status = await conn.execute(
            _INSERT_OUTCOME,
            signal_id,
            row.kind,
            row.horizon,
            row.fill_status,
            row.entry_session,
            row.entry_price,
            row.exit_session,
            row.net_return,
            row.mfe,
            row.mae,
            row.touch_result,
            row.touch_session,
            evidence_at,
        )
        inserted += _affected(status)
    return inserted


async def write_record(conn: Any, rule_version: str, plan: Any) -> RecordWritten:
    """Claim one session and insert its cohort in a single transaction."""
    async with conn.transaction():
        claimed = await claim_session(
            conn, rule_version, plan.session_date, plan.counts
        )
        inserted = await insert_signals(conn, plan.records) if claimed else 0
    return RecordWritten(claimed=claimed, inserted=inserted)


async def write_label_plans(
    conn: Any,
    plans: Sequence[Any],
    publish: Callable[
        [Any, tuple[str, Decimal | None]], Sequence[tuple[OutcomeRow, datetime]]
    ],
) -> int:
    """Store missing entry decisions and outcome rows in one transaction.

    ``publish`` is the pipeline's pure row builder. Keeping it as an argument
    avoids a module cycle while preserving this module as the only writer.
    """
    inserted = 0
    async with conn.transaction():
        for plan in plans:
            decision = plan.stored
            if decision is None:
                if plan.planned is None or not plan.forward:
                    continue
                first = plan.forward[0]
                evidence = max(plan.signal_item.ingested, first.ingested)
                decision = await store_entry(
                    conn,
                    plan.signal_id,
                    plan.planned,
                    entry_session=first.session,
                    evidence_at=evidence,
                )
            inserted += await insert_outcomes(
                conn, plan.signal_id, publish(plan, decision)
            )
    return inserted
