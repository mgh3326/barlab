"""The only writer of ``public.technical_rating`` from barlab (hk 8970).

Insert-only: the table's triggers refuse UPDATE, DELETE and TRUNCATE for every
role and the insert is ``ON CONFLICT ... DO NOTHING`` on the table key, so an
existing row is kept. ``computed_at`` is the database clock (never earlier than
the input basis), as in AT. The writer login (``AT_PI_WRITE_DSN``,
``at_barlab_writer``) needs SELECT+INSERT on the table (hk 9031). One transaction
inserts the whole session.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

_INSERT = """
    INSERT INTO public.technical_rating (
        market, symbol, listing, session_date, definition_version, input_basis_at,
        computed_at, rating_all, rating_ma, rating_other, votes, missing_reasons
    ) VALUES (
        $1, $2, $3, $4, $5, $6,
        GREATEST(clock_timestamp(), $6), $7, $8, $9, CAST($10 AS jsonb), CAST($11 AS jsonb)
    )
    ON CONFLICT (market, symbol, listing, session_date, definition_version) DO NOTHING
"""


def _args(snapshot: dict[str, Any]) -> tuple:
    return (
        snapshot["market"],
        snapshot["symbol"],
        snapshot["listing"],
        snapshot["session_date"],
        snapshot["definition_version"],
        snapshot["input_basis_at"],
        snapshot["rating_all"],
        snapshot["rating_ma"],
        snapshot["rating_other"],
        json.dumps(snapshot["votes"], sort_keys=True),
        json.dumps(snapshot["missing_reasons"], sort_keys=True),
    )


async def insert_session(conn: Any, snapshots: Sequence[dict[str, Any]]) -> None:
    async with conn.transaction():
        await conn.executemany(_INSERT, [_args(s) for s in snapshots])
