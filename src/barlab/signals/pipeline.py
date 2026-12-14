"""Plan one KR signal run from settled bars (hk 8600). Reads only.

Polars port of auto_trader ``app.services.kr_signals.pipeline``. Inputs are the
active KOSPI/KOSDAQ ``STOCK`` universe and settled KRX daily bars
(``public.kr_candles_1d``). A stored bar counts as settled when its latest write
falls on a KST date after its session (hk 7647: a same-day bar is an after-hours
print, never a settled close). A bar written on its own session day is still
accepted when the KRX official daily row for that session, received after the
session, carries the same close and volume (hk 8568 reconciliation); otherwise
it stays unsettled and the symbol is undeterminable (``unsettled_bar``). For
each settled bar, valid KRX official OHLC takes precedence when its open
matches the stored open, as in hk 8568 reconciliation. A positive official close
that disagrees on that same basis without coherent OHLC makes the bar unusable.

Rows land in Polars frames; the per-symbol series a rule sees is a lazy
column-backed mapping, so the full universe never becomes a forest of Python
row objects. The run is refused as ``collection_incomplete`` when too few
symbols have a settled bar for the session, so a partial collection never fixes
first-capture times or an RS percentile computed over a partial universe.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, NamedTuple

import polars as pl

from . import krx_calendar, rules
from .definitions import (
    DEFINITIONS_V1,
    HIGH52,
    MIN_SESSION_COVERAGE,
    RS,
    VOL,
    Definition,
)

UNIVERSE_BASIS = "kr_symbol_universe:current_row_at_record(STOCK,KOSPI|KOSDAQ,active)"
#: Calendar lookback for the 252-session high and calendar-year RS anchor.
LOOKBACK_DAYS = 420

#: Fixed-offset KST for instants; the zone name for Polars time-zone ops.
KST_TZ = timezone(timedelta(hours=9))
KST_ZONE = "Asia/Seoul"


class SignalsRefused(RuntimeError):
    """A run that must write nothing. ``code`` is a closed reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class RunPlan:
    session_date: date
    sessions: tuple[date, ...]
    result: rules.SessionResult
    counts: dict[str, Any]
    backfilled: bool
    definitions: dict[str, Definition]


_UNIVERSE_SQL = """
    SELECT symbol, exchange, krx_trading_suspended, delist_date
    FROM public.kr_symbol_universe
    WHERE is_active AND security_type = 'STOCK'
      AND exchange IN ('KOSPI', 'KOSDAQ')
    ORDER BY symbol
"""

_BARS_SQL = """
    SELECT symbol, time, open, high, low, close, volume,
           first_received_at, ingested_at
    FROM public.kr_candles_1d
    WHERE venue = 'KRX' AND symbol = ANY($1::text[])
      AND time >= $2 AND time < $3
    ORDER BY symbol, time
"""

_OFFICIAL_SQL = """
    SELECT symbol, session_date, open_price, high_price, low_price, close_price,
           volume, first_received_at
    FROM public.krx_official_daily
    WHERE session_date >= $1 AND session_date <= $2
      AND close_price IS NOT NULL AND first_received_at IS NOT NULL
"""


class OfficialEvidence(NamedTuple):
    opening: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal
    volume: Decimal | None
    received_at: datetime

    def compatible_prices(
        self, stored_open: Decimal
    ) -> tuple[Decimal, Decimal, Decimal] | None:
        if (
            self.opening == stored_open
            and self.high is not None
            and self.low is not None
            and 0 < self.low <= min(stored_open, self.close)
            and max(stored_open, self.close) <= self.high
        ):
            return self.high, self.low, self.close
        return None


#: Per-symbol bar columns held by :class:`SymbolSeries`.
_BAR_COLUMNS = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "ingested_at",
    "settled",
    "close_source",
    "received_at",
    "official_close_conflict",
)


class SymbolSeries(Mapping[date, rules.Bar]):
    """One symbol's bars as parallel column lists, ascending by session.

    ``Bar`` objects materialize on access only: the full-universe load stays
    columnar instead of becoming one Python object per field per bar.
    """

    __slots__ = ("_sessions", "_cols", "_index")

    def __init__(self, sessions: list[date], cols: dict[str, list[Any]]) -> None:
        self._sessions = sessions
        self._cols = cols
        self._index = {d: i for i, d in enumerate(sessions)}

    def __getitem__(self, key: date) -> rules.Bar:
        i = self._index[key]
        cols = self._cols
        return rules.Bar(
            session=self._sessions[i],
            open=cols["open"][i],
            high=cols["high"][i],
            low=cols["low"][i],
            close=cols["close"][i],
            volume=cols["volume"][i],
            ingested_at=cols["ingested_at"][i],
            settled=cols["settled"][i],
            close_source=cols["close_source"][i],
            received_at=cols["received_at"][i],
            official_close_conflict=cols["official_close_conflict"][i],
        )

    def __iter__(self) -> Iterator[date]:
        return iter(self._sessions)

    def __len__(self) -> int:
        return len(self._sessions)


class _SeriesBuilder:
    """Appends assembled bar tuples for one symbol."""

    __slots__ = ("sessions", "cols")

    def __init__(self) -> None:
        self.sessions: list[date] = []
        self.cols: dict[str, list[Any]] = {c: [] for c in _BAR_COLUMNS}

    def append(self, session: date, values: dict[str, Any]) -> None:
        self.sessions.append(session)
        for name, value in values.items():
            self.cols[name].append(value)

    def series(self) -> SymbolSeries:
        return SymbolSeries(self.sessions, self.cols)


def _kst_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=KST_TZ)


def _kst_date(moment: datetime) -> date:
    """KST calendar date of a timestamp (naive values are UTC)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(KST_TZ).date()


def _to_decimal(value: object) -> Decimal:
    return Decimal(str(value))


def _optional_decimal(value: object) -> Decimal | None:
    return None if value is None else _to_decimal(value)


def required_sessions(definitions: dict[str, Definition] | None = None) -> int:
    """Session-count lookback needed for the high and volume signals."""
    defs = definitions if definitions is not None else DEFINITIONS_V1
    return max(
        int(defs[HIGH52].params["window_sessions"])
        + int(defs[HIGH52].params["breakout_recent_sessions"]),
        int(defs[VOL].params["baseline_sessions"]) + 1,
        int(defs[VOL].params["near_high_sessions"]) + 1,
        rules.HALT_LOOKBACK,
    )


def session_window(
    day: date, definitions: dict[str, Definition] | None = None
) -> list[date]:
    """The KRX sessions ending at ``day`` (inclusive) that the definitions need."""
    defs = definitions if definitions is not None else DEFINITIONS_V1
    needed = required_sessions(defs)
    sessions = krx_calendar.trading_sessions_in_range(
        day - timedelta(days=LOOKBACK_DAYS), day
    )
    earliest_rs = min(rules.rs_anchor_dates(day, defs[RS].params["horizon_months"]))
    anchor_index = bisect_right(sessions, earliest_rs) - 1
    if len(sessions) < needed or sessions[-1] != day or anchor_index < 0:
        raise SignalsRefused("calendar_unknown")
    return sessions[min(len(sessions) - needed, anchor_index) :]


# --- Polars frame shapes ------------------------------------------------------
# Numeric and timestamp columns keep whatever the driver returned; assembly
# converts each value with Decimal(str(...)) exactly as AT does, so stored
# signal_values strings are identical.

_BARS_SCHEMA = {
    "symbol": pl.String,
    "time": pl.Datetime(time_zone="UTC"),
    "open": pl.Object,
    "high": pl.Object,
    "low": pl.Object,
    "close": pl.Object,
    "volume": pl.Object,
    "first_received_at": pl.Datetime(time_zone="UTC"),
    "ingested_at": pl.Datetime(time_zone="UTC"),
}

_OFFICIAL_SCHEMA = {
    "symbol": pl.String,
    "session_date": pl.Date,
    "open_price": pl.Object,
    "high_price": pl.Object,
    "low_price": pl.Object,
    "close_price": pl.Object,
    "volume": pl.Object,
    "first_received_at": pl.Datetime(time_zone="UTC"),
}


def bars_frame(records: Sequence[Any]) -> pl.DataFrame:
    """``kr_candles_1d`` rows as a frame with a KST ``session`` column.

    ``records`` are asyncpg ``Record`` objects (or plain row sequences in
    tests). A ``Record`` is not a ``collections.abc.Sequence``, so it is
    materialized as a tuple before the frame build.
    """
    df = pl.DataFrame([tuple(r) for r in records], schema=_BARS_SCHEMA, orient="row")
    return df.with_columns(
        pl.col("time").dt.convert_time_zone(KST_ZONE).dt.date().alias("session")
    ).sort("symbol", "session")


def official_frame(records: Sequence[Any]) -> pl.DataFrame:
    """``krx_official_daily`` rows confirmed after their session only."""
    df = pl.DataFrame(
        [tuple(r) for r in records], schema=_OFFICIAL_SCHEMA, orient="row"
    )
    received_kst = pl.col("first_received_at").dt.convert_time_zone(KST_ZONE).dt.date()
    # AT keys evidence by (symbol, session_date), last row wins.
    return df.filter(received_kst > pl.col("session_date")).unique(
        subset=["symbol", "session_date"], keep="last", maintain_order=True
    )


async def load_frames(
    conn: Any, sessions: Sequence[date], day: date
) -> tuple[list[Any], pl.DataFrame, pl.DataFrame]:
    """Fetch universe, bars and official rows through the read connection."""
    universe = await conn.fetch(_UNIVERSE_SQL)
    symbols = [row["symbol"] for row in universe]
    bars = bars_frame(
        await conn.fetch(
            _BARS_SQL,
            symbols,
            _kst_midnight(sessions[0]),
            _kst_midnight(day + timedelta(days=1)),
        )
        if symbols
        else []
    )
    official = official_frame(await conn.fetch(_OFFICIAL_SQL, sessions[0], day))
    return universe, bars, official


def assemble_universe(
    universe_rows: Sequence[Any],
    bars: pl.DataFrame,
    official: pl.DataFrame,
    day: date,
) -> tuple[list[rules.SymbolInput], dict[str, int]]:
    """Fold loaded frames into per-symbol inputs. Pure.

    Returns the inputs and input statistics for the run counts.
    """
    official_cols = (
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
        "first_received_at",
    )
    joined = bars.join(
        official.select(
            "symbol",
            "session_date",
            *[pl.col(c).alias(f"o_{c}") for c in official_cols],
        ),
        left_on=["symbol", "session"],
        right_on=["symbol", "session_date"],
        how="left",
    ).sort("symbol", "session")
    stats = {
        "official_rows": official.height,
        "official_close_replaced": 0,
        "official_ohlc_replaced": 0,
        "official_close_conflicts": 0,
        "settled_via_official": 0,
    }
    builders: dict[str, _SeriesBuilder] = {}
    columns = joined.columns
    pos = {name: columns.index(name) for name in columns}
    for row in joined.iter_rows():

        def get(name: str) -> Any:
            return row[pos[name]]

        symbol = get("symbol")
        session = get("session")
        opening = _to_decimal(get("open"))
        close = _to_decimal(get("close"))
        high = _to_decimal(get("high"))
        low = _to_decimal(get("low"))
        volume = _to_decimal(get("volume"))
        ingested = get("ingested_at")
        receipt = get("first_received_at") or ingested
        settled = ingested is not None and _kst_date(ingested) > session
        source = "kr_candles_1d"
        close_conflict = False
        o_close_raw = get("o_close_price")
        if o_close_raw is not None:
            received = get("o_first_received_at")
            evidence = OfficialEvidence(
                opening=_optional_decimal(get("o_open_price")),
                high=_optional_decimal(get("o_high_price")),
                low=_optional_decimal(get("o_low_price")),
                close=_to_decimal(o_close_raw),
                volume=_optional_decimal(get("o_volume")),
                received_at=received,
            )
            if not settled and evidence.close == close and evidence.volume == volume:
                settled = True
                stats["settled_via_official"] += 1
                ingested = received if ingested is None else max(ingested, received)
                receipt = received if receipt is None else max(receipt, received)
            if settled:
                prices = evidence.compatible_prices(opening)
                if prices is not None and prices != (high, low, close):
                    stats["official_close_replaced"] += prices[2] != close
                    stats["official_ohlc_replaced"] += 1
                    high, low, close = prices
                    source = "krx_official_daily"
                elif (
                    prices is None
                    and evidence.opening == opening
                    and 0 < evidence.close != close
                ):
                    close_conflict = True
                    stats["official_close_conflicts"] += 1
                if source == "krx_official_daily" or close_conflict:
                    ingested = received if ingested is None else max(ingested, received)
                    receipt = received if receipt is None else max(receipt, received)
        builder = builders.get(symbol)
        if builder is None:
            builder = builders[symbol] = _SeriesBuilder()
        builder.append(
            session,
            {
                "open": opening,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
                "ingested_at": ingested,
                "settled": settled,
                "close_source": source,
                "received_at": receipt,
                "official_close_conflict": close_conflict,
            },
        )
    inputs: list[rules.SymbolInput] = []
    for row in universe_rows:
        delist_date = row["delist_date"]
        builder = builders.get(row["symbol"])
        inputs.append(
            rules.SymbolInput(
                symbol=row["symbol"],
                bars=builder.series() if builder is not None else {},
                suspended=row["krx_trading_suspended"] is True,
                delisted=delist_date is not None and delist_date <= day,
            )
        )
    return inputs, stats


def coverage(inputs: Sequence[rules.SymbolInput], day: date) -> Decimal | None:
    """Share of expected symbols with a settled bar on ``day`` (None if none expected)."""
    expected = [i for i in inputs if not i.suspended and not i.delisted]
    if not expected:
        return None
    have = sum(1 for i in expected if day in i.bars and i.bars[day].settled)
    return Decimal(have) / Decimal(len(expected))


def is_backfilled(day: date, run_day: date) -> bool:
    """True unless ``day`` is the latest settled KRX session as of ``run_day``."""
    return krx_calendar.previous_trading_session(run_day) != day


def today_kst() -> date:
    return datetime.now(KST_TZ).date()


def plan_from_inputs(
    inputs: list[rules.SymbolInput],
    stats: dict[str, int],
    sessions: Sequence[date],
    day: date,
    *,
    run_day: date | None = None,
    definitions: dict[str, Definition] | None = None,
) -> RunPlan:
    """Coverage gate + rule evaluation over already-assembled inputs."""
    current = run_day if run_day is not None else today_kst()
    defs = definitions if definitions is not None else DEFINITIONS_V1
    share = coverage(inputs, day)
    if share is None or share < MIN_SESSION_COVERAGE:
        raise SignalsRefused("collection_incomplete")
    result = rules.compute_session(inputs, sessions, defs)
    counts = dict(result.counts)
    counts["inputs"] = {**stats, "session_coverage": format(share, ".4f")}
    return RunPlan(
        session_date=day,
        sessions=tuple(sessions),
        result=result,
        counts=counts,
        backfilled=is_backfilled(day, current),
        definitions=dict(defs),
    )


async def plan_session(
    conn: Any,
    day: date,
    *,
    run_day: date | None = None,
    definitions: dict[str, Definition] | None = None,
) -> RunPlan:
    """Plan one run for a settled KRX session. Reads only."""
    current = run_day if run_day is not None else today_kst()
    if not krx_calendar.is_trading_session(day):
        raise SignalsRefused("not_a_session")
    if day >= current:
        raise SignalsRefused("session_not_settled")
    sessions = session_window(day, definitions)
    universe, bars, official = await load_frames(conn, sessions, day)
    inputs, stats = assemble_universe(universe, bars, official, day)
    return plan_from_inputs(
        inputs, stats, sessions, day, run_day=current, definitions=definitions
    )
