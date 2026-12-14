"""The only writer of ``public.kr_market_temperature`` from barlab (hk 8970).

Insert-only: the table's triggers refuse UPDATE, DELETE and TRUNCATE for every
role, and the insert is ``ON CONFLICT (session_date, definition_version) DO
NOTHING``, so an existing row is kept. The writer login (``AT_PI_WRITE_DSN``,
``at_barlab_writer``) needs SELECT+INSERT on the table (hk 9031).
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from .pipeline import DEFINITION_VERSION, Snapshot

_EXISTS = """
    SELECT EXISTS (
        SELECT 1 FROM public.kr_market_temperature
        WHERE session_date = $1 AND definition_version = $2
    )
"""

_INSERT = """
    INSERT INTO public.kr_market_temperature (
        session_date, long_trend, short_trend, rising_share, near_high,
        overheat_minus_oversold, counts, composite, composite_basis, definition_version,
        computed_at, input_basis_at, backfilled
    ) VALUES (
        $1, $2, $3, $4, $5, $6, CAST($7 AS jsonb), $8, $9, $10, $11, $12, $13
    )
    ON CONFLICT (session_date, definition_version) DO NOTHING
    RETURNING session_date
"""


async def snapshot_exists(conn: Any, day: date) -> bool:
    return bool(await conn.fetchval(_EXISTS, day, DEFINITION_VERSION))


async def insert_snapshot(conn: Any, snapshot: Snapshot) -> bool:
    """Insert one snapshot; False when the (session, version) row already exists."""
    row = snapshot.as_row()
    inserted = await conn.fetchval(
        _INSERT,
        row["session_date"],
        row["long_trend"],
        row["short_trend"],
        row["rising_share"],
        row["near_high"],
        row["overheat_minus_oversold"],
        json.dumps(row["counts"]),
        row["composite"],
        row["composite_basis"],
        row["definition_version"],
        row["computed_at"],
        row["input_basis_at"],
        row["backfilled"],
    )
    return inserted is not None
