"""Build one ``technical-rating/v1`` session from settled daily bars (hk 8970). Reads only.

Port of auto_trader ``app.services.technical_rating_store`` (hk 8628). Same
inputs and rules:

* KR: ``public.kr_candles_1d`` (venue ``KRX``), the target session's OHLC must equal
  a positive KRX official daily row; US: ``public.us_candles_1d`` per exchange
  listing;
* a bar counts as settled when ``deadline <= ingested_at <= input_basis_at``
  (:mod:`.sessions`); the history of a symbol/listing is the contiguous settled
  suffix of sessions ending on the requested one (a gap or an unsettled bar
  ends it) and is rated by :func:`.votes.calculate`;
* nothing is rated before the session's deadline has passed.

The candle query is one statement, so ``input_basis_at`` (``statement_timestamp()``)
is one value for the whole session. Prices arrive as ``float8`` (what AT's
``float(Decimal)`` gives), so no Decimal objects are built per bar. Polars does
the settlement window per symbol/listing (the contiguous suffix is a grouped
cumulative minimum over the session sequence); the vote math is :mod:`.votes`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import polars as pl

from barlab.signals.pipeline import KST_TZ

from .sessions import Market, session_bounds
from .votes import DEFINITION_VERSION, Bar, calculate

# Shared with AT's read-only evidence export: the select lists differ only in the
# ``float8`` casts (identical to AT's ``float(...)``, NULL -> NaN) and positional
# parameters: $1 window start, $2 window end, $3 (KR) target session start.
DAILY_SQL = {
    "kr": """
        SELECT c.symbol, c.venue AS listing, c.time,
               COALESCE(c.high::float8, 'NaN'::float8) AS high,
               COALESCE(c.low::float8, 'NaN'::float8) AS low,
               COALESCE(c.close::float8, 'NaN'::float8) AS close,
               COALESCE(c.volume::float8, 'NaN'::float8) AS volume,
               c.ingested_at, statement_timestamp() AS input_basis_at,
               CASE WHEN c.time >= $3 THEN EXISTS (
                   SELECT 1 FROM public.krx_official_daily AS o
                   WHERE o.symbol = c.symbol
                     AND o.session_date = (c.time AT TIME ZONE 'Asia/Seoul')::date
                     AND o.open_price > 0 AND o.high_price > 0
                     AND o.low_price > 0 AND o.close_price > 0
                     AND (c.open, c.high, c.low, c.close) =
                         (o.open_price, o.high_price, o.low_price, o.close_price)
               ) ELSE false END AS official_match
        FROM public.kr_candles_1d AS c
        WHERE c.time >= $1 AND c.time < $2 AND c.venue = 'KRX'
        ORDER BY c.symbol, listing, c.time
    """,
    "us": """
        SELECT c.symbol, c.exchange AS listing, c.time,
               COALESCE(c.high::float8, 'NaN'::float8) AS high,
               COALESCE(c.low::float8, 'NaN'::float8) AS low,
               COALESCE(c.close::float8, 'NaN'::float8) AS close,
               COALESCE(c.volume::float8, 'NaN'::float8) AS volume,
               c.ingested_at, statement_timestamp() AS input_basis_at,
               false AS official_match
        FROM public.us_candles_1d AS c
        WHERE c.time >= $1 AND c.time < $2
        ORDER BY c.symbol, listing, c.time
    """,
}

ROW_COLUMNS = (
    "symbol",
    "listing",
    "time",
    "high",
    "low",
    "close",
    "volume",
    "ingested_at",
    "input_basis_at",
    "official_match",
)
_ROW_SCHEMA = {
    "symbol": pl.String,
    "listing": pl.String,
    "time": pl.Datetime("us", "UTC"),
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "ingested_at": pl.Datetime("us", "UTC"),
    "input_basis_at": pl.Datetime("us", "UTC"),
    "official_match": pl.Boolean,
}
_KEYS = ["symbol", "listing"]
_CHUNK = 100_000


def rows_frame(records: Sequence[Any]) -> pl.DataFrame:
    """Candle rows (asyncpg ``Record`` or mappings) as a frame, in slices."""
    frames = [
        pl.DataFrame(
            {name: [r[name] for r in records[i : i + _CHUNK]] for name in ROW_COLUMNS},
            schema=_ROW_SCHEMA,
        )
        for i in range(0, max(len(records), 1), _CHUNK)
    ]
    return pl.concat(frames)


def _zone(market: Market) -> str:
    return "Asia/Seoul" if market == "kr" else "UTC"


def settled_histories(
    rows: pl.DataFrame,
    market: Market,
    day: date,
    deadlines: Mapping[date, datetime],
) -> pl.DataFrame:
    """The contiguous settled suffix per (symbol, listing), oldest first, as lists.

    A symbol is dropped when its row for ``day`` is missing, unsettled, or (KR)
    not equal to a positive official row. Output columns: symbol, listing,
    input_basis_at (of the ``day`` row) and the ``high``/``low``/``close``/
    ``volume`` lists.
    """
    if rows.is_empty():
        return pl.DataFrame()
    ordered = list(deadlines.items())
    count = len(ordered)
    index = pl.DataFrame(
        {
            "session": [d for d, _ in ordered],
            "pos": pl.Series(range(count), dtype=pl.Int32),
            "deadline": [t for _, t in ordered],
        },
        schema={
            "session": pl.Date,
            "pos": pl.Int32,
            "deadline": pl.Datetime("us", "UTC"),
        },
    )
    joined = (
        rows.with_columns(
            pl.col("time")
            .dt.convert_time_zone(_zone(market))
            .dt.date()
            .alias("session")
        )
        .join(index, on="session", how="inner")
        # AT keeps one row per session date, the last in (symbol, listing, time) order.
        .unique(subset=[*_KEYS, "pos"], keep="last", maintain_order=True)
        .with_columns(
            (
                (pl.col("deadline") <= pl.col("ingested_at"))
                & (pl.col("ingested_at") <= pl.col("input_basis_at"))
            )
            .fill_null(False)
            .alias("ok")
        )
        .sort([*_KEYS, "pos"], descending=[False, False, True])
    )
    newest = pl.int_range(pl.len()).over(_KEYS)
    target_ok = pl.col("official_match") if market == "kr" else pl.lit(True)
    good = (
        (pl.col("pos") == count - 1 - newest)
        & pl.col("ok")
        & ((newest > 0) | target_ok)
    )
    suffix = joined.filter(good.cast(pl.Int8).cum_min().over(_KEYS) == 1)
    return (
        suffix.sort([*_KEYS, "pos"])
        .group_by(_KEYS, maintain_order=True)
        .agg(
            pl.col("input_basis_at").last(),
            pl.col("high"),
            pl.col("low"),
            pl.col("close"),
            pl.col("volume"),
        )
    )


def snapshots_from_histories(histories: pl.DataFrame, market: Market, day: date):
    """Rate every history; the dict is the stored row (AT ``session_snapshot``)."""
    snapshots: list[dict[str, Any]] = []
    for row in histories.iter_rows(named=True):
        bars = [
            Bar(*values)
            for values in zip(
                row["high"], row["low"], row["close"], row["volume"], strict=True
            )
        ]
        rating = calculate(bars)
        snapshots.append(
            {
                "market": market,
                "symbol": row["symbol"],
                "listing": row["listing"],
                "session_date": day,
                "definition_version": DEFINITION_VERSION,
                "input_basis_at": row["input_basis_at"],
                "rating_all": rating.overall,
                "rating_ma": rating.ma,
                "rating_other": rating.other,
                "votes": rating.votes,
                "missing_reasons": rating.missing_reasons,
            }
        )
    return snapshots


def _midnight(day: date, market: Market) -> datetime:
    return datetime.combine(day, time.min, KST_TZ if market == "kr" else UTC)


async def build_session(
    conn: Any, market: Market, day: date, *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Ratings of one closed session; empty when it is unsettled or has no inputs."""
    deadlines = session_bounds(market, day)
    current = now if now is not None else datetime.now(UTC)
    if not deadlines or current < deadlines[day]:
        return []
    params: list[Any] = [
        _midnight(next(iter(deadlines)), market),
        _midnight(day + timedelta(days=1), market),
    ]
    if market == "kr":
        params.append(_midnight(day, market))
    records = await conn.fetch(DAILY_SQL[market], *params)
    rows = rows_frame(records)
    del records
    return snapshots_from_histories(
        settled_histories(rows, market, day, deadlines), market, day
    )
