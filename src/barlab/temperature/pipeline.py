"""KR market temperature ``kr-market-temperature/v1`` from settled KRX bars (hk 8970).

Polars port of auto_trader ``app.services.kr_market_temperature`` (hk 8611). Reads
only. The inputs, rules and refusals are AT's:

* universe: active KOSPI/KOSDAQ ``STOCK`` rows of ``public.kr_symbol_universe`` at
  read time; bars: ``public.kr_candles_1d`` (venue ``KRX``) with the KRX official
  OHLC overlay (hk 8568), all read in **one SQL statement** so universe, candles
  and overlay share one snapshot and one ``input_basis_at``;
* a bar is settled when its last write falls on a KST date after its session
  (hk 7647) and was received by ``input_basis_at``;
* five components, each a percentage share over the symbols that could be checked,
  with per-component ``counts`` of checked symbols and exclusion reasons.

Prices are exact. AT compares ``Decimal`` closes (``close * n > sum(closes)``,
``close >= 0.95 * max(high)``). Here every price is scaled to an ``Int64`` by one
common power of ten, so the same comparisons are exact in Polars; the scale is
derived from the data and refused rather than rounded.

The symbol x session grid is dense, so "first missing or unsettled bar in the
window, in session order" (AT's ``_window`` loop) is a group-wise
``first`` over the window rows. RSI is the shared Wilder RSI-14 (``ewm`` with
``alpha=1/14``, ``adjust=False``, ``min_periods=14``); a stored
``public.daily_indicators`` value is used when its input fingerprint equals the
window's, as in AT.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import numpy as np
import polars as pl
from asyncpg import PostgresError

from barlab.signals import krx_calendar
from barlab.signals.pipeline import KST_TZ, KST_ZONE

logger = logging.getLogger(__name__)

DEFINITION_VERSION = "kr-market-temperature/v1"
COMPOSITE_BASIS = "inferred_equal_weight"
RSI_HISTORY = 250
RSI_PERIOD = 14
#: ``daily_indicators`` definition version AT reads the stored RSI from.
DAILY_INDICATORS_VERSION = 2
#: Calendar lookback (days) of the session schedule, as AT.
SCHEDULE_DAYS = 400
COMPONENTS = (
    "long_trend",
    "short_trend",
    "rising_share",
    "near_high",
    "overheat_minus_oversold",
)
#: Minimum bars (sessions) each trend-style component needs.
_TREND_WINDOW = {"long_trend": 200, "short_trend": 20, "rising_share": 2}

# A single statement gives the universe, candles and official overlay one MVCC
# snapshot. Explicit KST bounds preserve chunk pruning on the candle hypertable.
# Verbatim from AT (named parameters turned positional): $1 session date,
# $2 window start (KST midnight), $3 window end (KST midnight after the session).
_INPUTS_SQL = """
    WITH complete_lists AS (
        SELECT count(DISTINCT market) = 2 AS both_complete
        FROM public.krx_official_daily_market_completions
        WHERE session_date = $1 AND row_count > 0 AND rejected_count = 0
          AND first_received_at <= statement_timestamp()
    )
    -- hk 8568: matching opens preserve the adjusted candle price basis.
    SELECT u.symbol, c.time, c.ingested_at, c.first_received_at,
           statement_timestamp() AS input_basis_at,
           u.delist_date, lists.both_complete,
           evidence.symbol AS official_symbol,
           evidence.market = lower(u.exchange) AS official_matches_market,
           evidence.volume AS official_volume,
           evidence.first_received_at AS official_received_at,
           COALESCE(o.close_price, c.close) AS close,
           COALESCE(o.high_price, c.high) AS high
    FROM public.kr_symbol_universe AS u
    CROSS JOIN complete_lists AS lists
    LEFT JOIN public.krx_official_daily AS evidence
      ON evidence.symbol = u.symbol AND evidence.session_date = $1
      AND evidence.first_received_at <= statement_timestamp()
    LEFT JOIN public.kr_candles_1d AS c
      ON c.symbol = u.symbol AND c.venue = 'KRX'
      AND c.time >= $2 AND c.time < $3
    LEFT JOIN public.krx_official_daily AS o
      ON o.symbol = u.symbol AND o.market = lower(u.exchange)
      AND o.session_date = (c.time AT TIME ZONE 'Asia/Seoul')::date
      AND o.first_received_at <= statement_timestamp()
      AND c.open = o.open_price AND o.open_price > 0
      AND o.high_price > 0 AND o.low_price > 0 AND o.close_price > 0
    WHERE u.is_active AND u.security_type = 'STOCK'
      AND u.exchange IN ('KOSPI', 'KOSDAQ')
    ORDER BY u.symbol, c.time, c.ingested_at
"""

# AT's read_daily_indicators for the one field the temperature consumes.
_INDICATORS_SQL = """
    SELECT DISTINCT ON (symbol, venue)
        symbol, rsi14_numeric AS rsi14, rsi_input_fingerprint
    FROM public.daily_indicators
    WHERE market = 'kr' AND symbol = ANY($1::text[])
      AND session_date = $2 AND definition_version = $3
      AND computed_at < $4
    ORDER BY symbol, venue, computed_at DESC, input_fingerprint DESC
"""

# Column order of ``_INPUTS_SQL`` rows (tests build plain rows in this order).
INPUT_COLUMNS = (
    "symbol",
    "time",
    "ingested_at",
    "first_received_at",
    "input_basis_at",
    "delist_date",
    "both_complete",
    "official_symbol",
    "official_matches_market",
    "official_volume",
    "official_received_at",
    "close",
    "high",
)


@dataclass(frozen=True)
class Snapshot:
    """One computed temperature row; ``as_row`` is the AT snapshot dict."""

    session_date: date
    values: dict[str, float | None]
    counts: dict[str, dict[str, object]]
    composite: float | None
    computed_at: datetime
    input_basis_at: datetime
    backfilled: bool

    def as_row(self) -> dict[str, object]:
        return {
            "session_date": self.session_date,
            **self.values,
            "counts": self.counts,
            "composite": self.composite,
            "composite_basis": COMPOSITE_BASIS,
            "definition_version": DEFINITION_VERSION,
            "computed_at": self.computed_at,
            "input_basis_at": self.input_basis_at,
            "backfilled": self.backfilled,
        }


def kst_date_expr(column: str) -> pl.Expr:
    """KST calendar date of a UTC timestamp column (AT ``kr_daily_bar_kst_date``)."""
    return pl.col(column).dt.convert_time_zone(KST_ZONE).dt.date()


def session_schedule(day: date) -> list[date] | None:
    """KRX sessions AT reads for ``day``: 52 calendar weeks and up to 250 sessions."""
    schedule = krx_calendar.trading_sessions_in_range(
        day - timedelta(days=SCHEDULE_DAYS), day
    )
    if not schedule or schedule[-1] != day:
        return None
    start = min(schedule[-RSI_HISTORY:][0], day - timedelta(weeks=52))
    return [session for session in schedule if session >= start]


# --- price handling -----------------------------------------------------------


def _decimal(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def scaled_prices(
    columns: Sequence[Sequence[object]],
) -> tuple[list[list[int]], list[list[bool]], int]:
    """Scale every price in ``columns`` to ``Int64`` by one power of ten.

    Returns the scaled values (0 where invalid), the validity flags (AT's
    ``_valid``: finite and positive) and the exponent ``k`` of the scale 10**k.
    A value needing more than 8 decimals, or a scaled magnitude that could
    overflow the 250-bar sums, is refused instead of rounded.
    """
    parsed = [[_decimal(value) for value in column] for column in columns]
    scale = 0
    for column in parsed:
        for value in column:
            if value is not None and value.is_finite():
                exponent = value.as_tuple().exponent
                if isinstance(exponent, int) and exponent < 0:
                    scale = max(scale, -exponent)
    if scale > 8:
        raise ValueError(f"price needs {scale} decimals; exact scaling refused")
    limit = 2**62 // (RSI_HISTORY + 50)
    scaled: list[list[int]] = []
    valid: list[list[bool]] = []
    for column in parsed:
        ints: list[int] = []
        flags: list[bool] = []
        for value in column:
            if value is None or not value.is_finite() or value <= 0:
                ints.append(0)
                flags.append(False)
                continue
            number = int(value.scaleb(scale))
            if number >= limit:
                raise ValueError("price too large for exact Int64 scaling")
            ints.append(number)
            flags.append(True)
        scaled.append(ints)
        valid.append(flags)
    return scaled, valid, scale


# --- frames -------------------------------------------------------------------

_UTC = "UTC"


def _column(records: Sequence[Any], name: str) -> list[Any]:
    return [record[name] for record in records]


def inputs_frame(records: Sequence[Any]) -> tuple[pl.DataFrame, int]:
    """``_INPUTS_SQL`` rows as a frame with scaled integer prices.

    ``records`` are asyncpg ``Record`` objects or mappings keyed by
    :data:`INPUT_COLUMNS`. Returns the frame and the price scale exponent.
    """
    (close_ints, high_ints), (close_ok, high_ok), scale = scaled_prices(
        [_column(records, "close"), _column(records, "high")]
    )
    frame = pl.DataFrame(
        {
            "symbol": _column(records, "symbol"),
            "time": _column(records, "time"),
            "ingested_at": _column(records, "ingested_at"),
            "first_received_at": _column(records, "first_received_at"),
            "input_basis_at": _column(records, "input_basis_at"),
            "delist_date": _column(records, "delist_date"),
            "both_complete": _column(records, "both_complete"),
            "official_symbol": _column(records, "official_symbol"),
            "official_matches_market": _column(records, "official_matches_market"),
            "official_volume": [
                None if v is None else float(v)
                for v in _column(records, "official_volume")
            ],
            "official_received_at": _column(records, "official_received_at"),
            "close": close_ints,
            "high": high_ints,
            "close_ok": close_ok,
            "high_ok": high_ok,
        },
        schema={
            "symbol": pl.String,
            "time": pl.Datetime("us", _UTC),
            "ingested_at": pl.Datetime("us", _UTC),
            "first_received_at": pl.Datetime("us", _UTC),
            "input_basis_at": pl.Datetime("us", _UTC),
            "delist_date": pl.Date,
            "both_complete": pl.Boolean,
            "official_symbol": pl.String,
            "official_matches_market": pl.Boolean,
            "official_volume": pl.Float64,
            "official_received_at": pl.Datetime("us", _UTC),
            "close": pl.Int64,
            "high": pl.Int64,
            "close_ok": pl.Boolean,
            "high_ok": pl.Boolean,
        },
    )
    return frame.sort("symbol", "time", "ingested_at", maintain_order=True), scale


def universe_frame(raw: pl.DataFrame) -> pl.DataFrame:
    """One row per universe symbol: the attributes of its first input row (AT)."""
    return raw.group_by("symbol", maintain_order=True).agg(
        pl.col("delist_date").first(),
        pl.col("both_complete").first(),
        pl.col("official_symbol").first(),
        pl.col("official_matches_market").first(),
        pl.col("official_volume").first(),
        pl.col("official_received_at").first(),
    )


def bars_frame(raw: pl.DataFrame, sessions: Sequence[date]) -> pl.DataFrame:
    """Settled-flagged bars keyed by (symbol, session index); last row wins."""
    basis = raw["input_basis_at"].max()
    index = pl.DataFrame(
        {"session": list(sessions), "sidx": list(range(len(sessions)))},
        schema={"session": pl.Date, "sidx": pl.Int32},
    )
    received = pl.max_horizontal(
        pl.col("ingested_at"),
        pl.coalesce(pl.col("first_received_at"), pl.col("ingested_at")),
    )
    bars = (
        raw.filter(pl.col("time").is_not_null())
        .with_columns(kst_date_expr("time").alias("session"))
        .join(index, on="session", how="inner")
        .with_columns(
            (
                (kst_date_expr("ingested_at") > pl.col("session"))
                & (received <= pl.lit(basis))
            ).alias("settled")
        )
        .select("symbol", "sidx", "close", "high", "close_ok", "high_ok", "settled")
    )
    # AT overwrites ``series[session_day]`` in row order: the last row wins.
    return bars.unique(subset=["symbol", "sidx"], keep="last", maintain_order=True)


def dense_grid(symbols: pl.DataFrame, bars: pl.DataFrame, count: int) -> pl.DataFrame:
    """Every universe symbol x every session, bars left-joined (``present`` flag)."""
    sessions = pl.DataFrame({"sidx": pl.Series(range(count), dtype=pl.Int32)})
    return (
        symbols.select("symbol")
        .join(sessions, how="cross")
        .join(bars, on=["symbol", "sidx"], how="left")
        .with_columns(
            pl.col("close").is_not_null().alias("present"),
            pl.col("settled").fill_null(False),
            pl.col("close_ok").fill_null(False),
            pl.col("high_ok").fill_null(False),
        )
        .sort("symbol", "sidx")
    )


# --- component evaluation -----------------------------------------------------


def _reason_expr(low: int, last: int, extra_invalid: pl.Expr) -> pl.Expr:
    """AT ``_evaluate`` exclusion precedence for the window ``[low, last]``.

    Session bar absent, session bar unsettled, too little history, the first
    missing/unsettled bar of the window in session order, then invalid prices.
    """
    sidx = pl.col("sidx")
    present, settled = pl.col("present"), pl.col("settled")
    in_window = sidx >= low
    kind = (
        pl.when(~present)
        .then(pl.lit("missing_history_bar"))
        .when(~settled)
        .then(pl.lit("unsettled_bar"))
    )
    at_last = sidx == last
    return pl.coalesce(
        pl.when(~present.filter(at_last).first()).then(pl.lit("missing_session_bar")),
        pl.when(~settled.filter(at_last).first()).then(pl.lit("unsettled_bar")),
        pl.when(sidx.filter(present).min() > low).then(pl.lit("insufficient_history")),
        kind.filter(in_window).drop_nulls().first(),
        pl.when(extra_invalid).then(pl.lit("invalid_price")),
    )


def _outcomes(
    grid: pl.DataFrame, low: int, last: int, value: pl.Expr, invalid: pl.Expr
) -> pl.DataFrame:
    """Per symbol ``reason`` (exclusion) or ``value`` (0/1) for one window."""
    out = grid.group_by("symbol", maintain_order=True).agg(
        _reason_expr(low, last, invalid).alias("reason"),
        value.alias("value"),
    )
    return out.with_columns(
        pl.when(pl.col("reason").is_null()).then(pl.col("value")).alias("value")
    )


def _last(column: str, last: int) -> pl.Expr:
    return pl.col(column).filter(pl.col("sidx") == last).first()


def trend_outcomes(grid: pl.DataFrame, component: str, last: int) -> pl.DataFrame:
    """``long_trend`` / ``short_trend`` / ``rising_share`` per symbol."""
    window = _TREND_WINDOW[component]
    low = last - window + 1
    in_window = pl.col("sidx") >= low
    close = pl.col("close")
    if component == "rising_share":
        value = _last("close", last) > _last("close", last - 1)
    else:
        # closes[-1] * n > sum(closes): exact on scaled integers.
        value = _last("close", last) * window > close.filter(in_window).sum()
    invalid = (~pl.col("close_ok").filter(in_window)).any()
    return _outcomes(grid, low, last, value.cast(pl.Int8), invalid)


def near_high_outcomes(
    grid: pl.DataFrame, sessions: Sequence[date], last: int
) -> pl.DataFrame:
    """Close within 5 % of the max intraday high of the last 52 weeks."""
    cutoff = sessions[-1] - timedelta(weeks=52)
    low = next(index for index, day in enumerate(sessions) if day > cutoff)
    in_window = pl.col("sidx") >= low
    # 100 * close >= 95 * max(high): AT's close >= Decimal("0.95") * max(high).
    value = _last("close", last) * 100 >= 95 * pl.col("high").filter(in_window).max()
    invalid = (~_last("close_ok", last)) | (~pl.col("high_ok").filter(in_window)).any()
    return _outcomes(grid, low, last, value.cast(pl.Int8), invalid)


def _rsi_extension(grid: pl.DataFrame, last: int) -> pl.DataFrame:
    """Consecutive known, settled, valid-close sessions before the base window.

    AT seeds Wilder smoothing with up to ``RSI_HISTORY`` sessions: it walks
    ``sessions[-250:-15]`` newest first and stops at the first bar that is
    missing, unsettled or has an invalid close.
    """
    base_low = last - (RSI_PERIOD + 1) + 1
    floor = max(last + 1 - RSI_HISTORY, 0)
    tail = (
        grid.filter((pl.col("sidx") >= floor) & (pl.col("sidx") < base_low))
        .sort(["symbol", "sidx"], descending=[False, True])
        .with_columns(
            (pl.col("present") & pl.col("settled") & pl.col("close_ok"))
            .cast(pl.Int8)
            .cum_min()
            .over("symbol")
            .alias("run")
        )
    )
    return tail.group_by("symbol").agg(pl.col("run").sum().alias("extension"))


def rsi_windows(
    grid: pl.DataFrame, eligible: Sequence[str], last: int, scale: int
) -> pl.DataFrame:
    """Per eligible symbol: Wilder RSI-14 of its window and the window closes."""
    base_low = last - (RSI_PERIOD + 1) + 1
    extension = _rsi_extension(grid, last).filter(pl.col("symbol").is_in(eligible))
    window = (
        grid.filter(pl.col("symbol").is_in(eligible))
        .join(extension, on="symbol", how="left")
        .with_columns(pl.col("extension").fill_null(0))
        .filter(pl.col("sidx") >= base_low - pl.col("extension"))
        .sort("symbol", "sidx")
        .with_columns(
            (pl.col("close").cast(pl.Float64) / float(10**scale)).alias("price")
        )
    )
    delta = pl.col("price").diff().over("symbol")
    window = window.with_columns(
        pl.when(delta > 0).then(delta).otherwise(0.0).alias("gain"),
        pl.when(delta < 0).then(-delta).otherwise(0.0).alias("loss"),
        delta.alias("delta"),
    )
    smooth = {"alpha": 1 / RSI_PERIOD, "adjust": False, "min_samples": RSI_PERIOD}
    window = window.with_columns(
        pl.col("gain").ewm_mean(**smooth).over("symbol").alias("avg_gain"),
        pl.col("loss").ewm_mean(**smooth).over("symbol").alias("avg_loss"),
    )
    return window.group_by("symbol", maintain_order=True).agg(
        pl.col("price").alias("prices"),
        (
            100
            - 100
            / (
                1
                + pl.col("avg_gain").last()
                / pl.when(pl.col("avg_loss").last() != 0).then(
                    pl.col("avg_loss").last()
                )
            )
        ).alias("rsi"),
        (pl.col("delta").drop_nulls() >= 0).all().alias("non_decreasing"),
        (pl.col("price").last() > pl.col("price").first()).alias("rose"),
    )


def input_fingerprint(prices: Sequence[float]) -> str:
    """AT ``indicator_input_fingerprint``: sha256 of the big-endian float64 closes."""
    return hashlib.sha256(np.asarray(prices, dtype=">f8").tobytes()).hexdigest()


def overheat_outcomes(
    grid: pl.DataFrame,
    last: int,
    scale: int,
    indicators: Mapping[str, Mapping[str, Any]],
) -> pl.DataFrame:
    """Net overheated minus oversold points per symbol (RSI >= 70 / <= 30)."""
    base_low = last - (RSI_PERIOD + 1) + 1
    in_window = pl.col("sidx") >= base_low
    invalid = (~pl.col("close_ok").filter(in_window)).any()
    base = _outcomes(grid, base_low, last, pl.lit(None, dtype=pl.Int8), invalid)
    eligible = base.filter(pl.col("reason").is_null())["symbol"].to_list()
    if not eligible:
        return base.select("symbol", "reason", "value")
    rsi = rsi_windows(grid, eligible, last, scale)
    outcome: dict[str, tuple[int | None, str | None]] = {}
    for row in rsi.iter_rows(named=True):
        symbol = row["symbol"]
        stored = indicators.get(symbol)
        value = row["rsi"]
        if (
            stored is not None
            and stored["rsi14"] is not None
            and stored["rsi_input_fingerprint"] == input_fingerprint(row["prices"])
        ):
            value = float(stored["rsi14"])
        if value is None or value != value:
            # The shared calculation leaves zero Wilder loss undefined.
            if row["non_decreasing"] and row["rose"]:
                outcome[symbol] = (1, None)
            else:
                outcome[symbol] = (None, "undefined_rsi")
        else:
            outcome[symbol] = (int(value >= 70) - int(value <= 30), None)
    resolved = pl.DataFrame(
        {
            "symbol": list(outcome),
            "rsi_value": [value for value, _ in outcome.values()],
            "rsi_reason": [reason for _, reason in outcome.values()],
        },
        schema={"symbol": pl.String, "rsi_value": pl.Int8, "rsi_reason": pl.String},
    )
    return (
        base.join(resolved, on="symbol", how="left")
        .with_columns(
            pl.coalesce("reason", "rsi_reason").alias("reason"),
            pl.col("rsi_value").alias("value"),
        )
        .select("symbol", "reason", "value")
    )


def summarize(outcomes: pl.DataFrame) -> tuple[float | None, dict[str, object]]:
    """AT's ``numerator * 100 / checked`` and the per-component ``counts``."""
    checked_rows = outcomes.filter(pl.col("reason").is_null())
    checked = checked_rows.height
    numerator = int(checked_rows["value"].sum() or 0)
    excluded = (
        outcomes.filter(pl.col("reason").is_not_null())
        .group_by("reason", maintain_order=True)
        .len()
    )
    counts = {
        "checked": checked,
        "excluded": dict(zip(excluded["reason"], excluded["len"], strict=True)),
    }
    return (numerator * 100 / checked if checked else None), counts


def calculate_temperature(
    grid: pl.DataFrame,
    sessions: Sequence[date],
    scale: int,
    indicators: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[dict[str, float | None], dict[str, dict[str, object]]]:
    """Percentage shares and RSI net points with per-component coverage."""
    last = len(sessions) - 1
    frames = {
        "long_trend": trend_outcomes(grid, "long_trend", last),
        "short_trend": trend_outcomes(grid, "short_trend", last),
        "rising_share": trend_outcomes(grid, "rising_share", last),
        "near_high": near_high_outcomes(grid, sessions, last),
        "overheat_minus_oversold": overheat_outcomes(
            grid, last, scale, indicators or {}
        ),
    }
    values: dict[str, float | None] = {}
    counts: dict[str, dict[str, object]] = {}
    for component in COMPONENTS:
        values[component], counts[component] = summarize(frames[component])
    return values, counts


def composite(values: Mapping[str, float | None]) -> float | None:
    components = [values[name] for name in COMPONENTS]
    if any(value is None for value in components):
        return None
    return (50 + sum(value for value in components if value is not None)) / 5


# --- inputs -> snapshot -------------------------------------------------------


def documented_no_bar(universe: pl.DataFrame, day: date) -> set[str]:
    """AT ``_documented_no_bar``: symbols whose missing bar has a recorded cause."""
    documented: set[str] = set()
    for row in universe.iter_rows(named=True):
        volume = row["official_volume"]
        if volume is not None and volume > 0:
            continue
        delist = row["delist_date"]
        if delist is not None and delist <= day:
            documented.add(row["symbol"])
            continue
        if not row["both_complete"]:
            continue
        received = row["official_received_at"]
        if row["official_symbol"] is None or (
            row["official_matches_market"]
            and volume == 0
            and received is not None
            and received.astimezone(KST_TZ).date() > day
        ):
            documented.add(row["symbol"])
    return documented


async def read_indicators(
    conn: Any, symbols: Sequence[str], day: date, known_at: datetime
) -> dict[str, Mapping[str, Any]]:
    """Stored RSI rows, isolated in a savepoint: a cache failure is not fatal."""
    if not symbols:
        return {}
    try:
        async with conn.transaction():
            rows = await conn.fetch(
                _INDICATORS_SQL,
                sorted(symbols),
                day,
                DAILY_INDICATORS_VERSION,
                known_at,
            )
    except PostgresError as exc:
        logger.warning(
            "daily_indicators lookup failed session=%s error=%s",
            day,
            type(exc).__name__,
        )
        return {}
    return {row["symbol"]: row for row in rows}


def _kst_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=KST_TZ)


async def load_inputs(conn: Any, day: date, sessions: Sequence[date]) -> Sequence[Any]:
    return await conn.fetch(
        _INPUTS_SQL,
        day,
        _kst_midnight(sessions[0]),
        _kst_midnight(day + timedelta(days=1)),
    )


async def build_snapshot(
    conn: Any, day: date, *, backfilled: bool, require_complete: bool = False
) -> Snapshot | None:
    """Compute the session snapshot, or None when its inputs are unavailable."""
    sessions = session_schedule(day)
    if sessions is None:
        return None
    records = await load_inputs(conn, day, sessions)
    return await snapshot_from_records(
        records, sessions, day, backfilled, require_complete, conn
    )


async def snapshot_from_records(
    records: Sequence[Any],
    sessions: Sequence[date],
    day: date,
    backfilled: bool,
    require_complete: bool,
    conn: Any,
) -> Snapshot | None:
    if not records:
        return None
    raw, scale = inputs_frame(records)
    basis: datetime = raw["input_basis_at"].max()
    universe = universe_frame(raw)
    bars = bars_frame(raw, sessions)
    last = len(sessions) - 1
    settled_on_day = set(
        bars.filter((pl.col("sidx") == last) & pl.col("settled"))["symbol"]
    )
    if not settled_on_day:
        return None
    if require_complete:
        covered = settled_on_day | documented_no_bar(universe, day)
        if set(universe["symbol"]) - covered:
            return None
    grid = dense_grid(universe, bars, len(sessions))
    indicators = await read_indicators(conn, sorted(settled_on_day), day, basis)
    values, counts = calculate_temperature(grid, sessions, scale, indicators)
    return Snapshot(
        session_date=day,
        values=values,
        counts=counts,
        composite=composite(values),
        computed_at=datetime.now(KST_TZ),
        input_basis_at=basis,
        backfilled=backfilled,
    )
