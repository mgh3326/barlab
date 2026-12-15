"""Load KR screener inputs strictly before a cutoff, with source basis times."""

import json
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import batched
from typing import Any, Literal

import asyncpg

from barlab.session import KST, regular_session_bounds
from barlab.signals.krx_calendar import (
    is_trading_session,
    next_trading_session,
    previous_trading_session,
    trading_sessions_in_range,
)
from barlab.signals.pipeline import bars_frame
from barlab.technical_rating.votes import DEFINITION_VERSION as TECHNICAL_RATING_VERSION

from .catalog import METRICS, Preset, Value
from .financials import (
    _FNGUIDE_GRADE_ACCOUNTS,
    financial_metrics,
    fnguide_annual_roe,
    fnguide_grade_metrics,
)
from .fnguide import fnguide_metrics
from .grades import COMPONENTS, GRADE_METRICS, GradeRow, compute_grades
from .technicals import BAR_METRICS, add_rs_rank, settled_trails, technical_metrics

_UNIVERSE = """
    SELECT u.symbol, u.exchange, s.name_kr AS sector, GREATEST(u.created_at, u.updated_at) AS known_at,
           GREATEST(u.sector_updated_at, s.updated_at) AS sector_known_at
    FROM public.kr_symbol_universe AS u
    LEFT JOIN public.symbol_sectors AS s ON s.id = u.sector_id
      AND u.sector_updated_at < $2 AND s.updated_at < $2
    WHERE u.is_active AND u.security_type = 'STOCK'
      AND u.exchange IN ('KOSPI', 'KOSDAQ')
      AND (u.list_date IS NULL OR u.list_date <= $1)
      AND (u.delist_date IS NULL OR u.delist_date > $1)
      AND GREATEST(u.created_at, u.updated_at) < $2
    ORDER BY u.symbol
"""
_UNIVERSE_CHANGED = """
    SELECT EXISTS (
        SELECT FROM public.kr_symbol_universe
        WHERE created_at < $1 AND updated_at >= $1
    )
"""
_OFFICIAL_COMPLETENESS = """
    SELECT market, max(first_received_at) AS known_at
    FROM public.krx_official_daily_market_completions
    WHERE session_date = $1 AND first_received_at < $2
      AND row_count > 0 AND rejected_count = 0
    GROUP BY market
"""
_OFFICIAL = """
    SELECT symbol, close_price::text AS price, market_cap, listed_shares AS shares,
           trade_value / 100000000 AS amount, volume, first_received_at AS known_at
    FROM public.krx_official_daily
    WHERE session_date = $1 AND first_received_at < $2
      AND symbol = ANY($3)
"""
_VALUATION = """
    SELECT DISTINCT ON (symbol) symbol, per, pbr, roe, dividend_yield,
           GREATEST(created_at, computed_at, updated_at) AS known_at
    FROM public.market_valuation_snapshots
    WHERE market = 'kr' AND source = 'naver_finance' AND symbol = ANY($3)
      AND snapshot_date <= $1 AND GREATEST(created_at, computed_at, updated_at) < $2
    ORDER BY symbol, snapshot_date DESC
"""
_FACT_KEY = (
    "symbol, category, account_code, account_name, account_group, qualifier,"
    " period_end, period_scope"
)
#: When the confirming observation reached us: the page's fetch and write times and the
#: confirmation row's own write time.
_RECEIVED = "GREATEST(o.fetched_at, o.created_at, c.created_at)"
#: The commit time of the confirmation's transaction. A live confirmation's is its own
#: xmin (needs ``track_commit_timestamp``); a backfilled one's is the legacy snapshot's
#: commit, kept on the observation, and only for a fact whose legacy value rows all shared
#: that snapshot's transaction (``legacy_cell_proven``). NULL means unprovable, and
#: ``GREATEST`` ignores NULL, so the CASE below returns NULL in that case instead of
#: falling back to the receive/write times.
_COMMIT_AT = """CASE
                   WHEN o.backfilled THEN
                       CASE WHEN c.legacy_cell_proven IS TRUE
                            THEN o.source_committed_at END
                   WHEN current_setting('track_commit_timestamp') = 'on'
                       THEN pg_xact_commit_timestamp(c.xmin)
               END"""
_KNOWN_COMMITTED = f"""CASE
                   WHEN {_COMMIT_AT} IS NULL THEN NULL
                   ELSE GREATEST({_RECEIVED}, {_COMMIT_AT})
               END"""
#: The value of each fact is the one its latest eligible *confirmation* names: eligible =
#: the confirming observation is dated on or before the session day, was received and
#: written before the cutoff and (committed reads) committed before it. The eligibility
#: filter runs before the latest confirmation per fact is chosen, so a newer confirmation
#: that is not yet provable never hides an older one that is. Order is the confirming
#: observation's date (the confirmation id only breaks a tie), never the revision number.
_FACT_SQL = """
    WITH visible AS (
        SELECT r.symbol, r.category, r.account_code, r.account_name, r.account_group,
               r.qualifier, r.period_end, r.period_scope, r.value,
               o.observed_date AS confirmed_date, c.id AS confirmation_id,
               {known} AS known_at
        FROM public.financial_statement_confirmations AS c
        JOIN public.collection_observations AS o ON o.id = c.observation_id
        JOIN public.financial_statement_values AS r ON r.id = c.value_id
        WHERE o.source = 'fnguide' AND r.source = 'fnguide'
          AND r.symbol = ANY($3)
          AND o.observed_date <= $1
          AND {received} < $2
          AND ({where})
    ), latest AS (
        SELECT DISTINCT ON ({key}) *
        FROM visible
        WHERE known_at < $2
        ORDER BY {key}, confirmed_date DESC, confirmation_id DESC
    )
    SELECT symbol, known_at, category, account_name, account_group, period_end,
           period_scope, value
    FROM latest
"""


def _facts_sql(where: str, *, committed: bool) -> str:
    return _FACT_SQL.format(
        known=_KNOWN_COMMITTED if committed else _RECEIVED,
        received=_RECEIVED,
        where=where,
        key=_FACT_KEY,
    )


_BEFORE_MONTH = "r.period_end < CAST(date_trunc('month', CAST($1 AS date)) AS date)"
_FNGUIDE_ROE = _facts_sql(
    "r.category = 'valuation_index' AND r.period_scope = 'annual'"
    " AND r.account_name IN ('당기순이익(지배)', '자본총계(지배)')"
    f" AND {_BEFORE_MONTH}",
    committed=False,
)
_FNGUIDE = _facts_sql(
    "(r.category = 'income' AND r.account_name IN ("
    " '매출액(수익)', '매출총이익', '영업이익', '(지배주주지분)당기순이익',"
    " '법인세비용차감전계속사업이익', '법인세비용'))"
    " OR (r.category = 'balance' AND r.account_name IN ("
    " '자산총계', '지배주주지분', '부채총계', '유동자산', '유동부채',"
    " '현금및현금성자산', '단기차입금', '장기차입금', '사채', '유동성장기부채'))"
    " OR (r.category = 'cashflow' AND r.account_name = '영업활동으로인한현금흐름')"
    " OR (r.category = 'valuation_index' AND r.account_name IN ("
    " 'EPS', 'EBITDA', 'EV/EBITDA', 'CAPEX', 'FCF', '매출액'))"
    " OR (r.category = 'dividend' AND r.account_name = 'DPS')"
    " OR (r.category = 'valuation_index' AND r.period_scope = 'annual'"
    " AND r.account_name IN ('당기순이익(지배)', '자본총계(지배)')"
    f" AND {_BEFORE_MONTH})",
    committed=True,
)
_FNGUIDE_FINANCE = _facts_sql(
    "r.category IN ('income', 'balance') AND r.period_scope = 'annual'"
    " AND r.account_name = ANY($4)"
    f" AND {_BEFORE_MONTH}",
    committed=False,
)
_FLOW = """
    WITH visible AS (
        SELECT symbol, snapshot_date, close, foreign_net, institution_net, individual_net,
               GREATEST(created_at, collected_at, updated_at) AS known_at
        FROM public.investor_flow_snapshots
        WHERE market = 'kr' AND source = 'naver_finance' AND symbol = ANY($3)
          AND (snapshot_date BETWEEN $4 AND $1 OR snapshot_date = $5)
          AND GREATEST(created_at, collected_at, updated_at) < $2
    ), latest AS (
        SELECT max(snapshot_date) AS flow_day
        FROM visible
        WHERE snapshot_date >= $4
          AND (foreign_net IS NOT NULL OR institution_net IS NOT NULL)
    )
    SELECT v.*, l.flow_day
    FROM visible v CROSS JOIN latest l
    WHERE v.snapshot_date = l.flow_day OR v.snapshot_date IN ($1, $5)
"""
_FINANCIALS = """
    SELECT symbol, period_type, period_end_date, revenue, net_income, gross_profit,
           dividend_per_share, raw_payload,
           GREATEST(source_collected_at, created_at, computed_at, updated_at) AS known_at
    FROM public.financial_fundamentals_snapshots
    WHERE market = 'kr' AND source = 'dart' AND symbol = ANY($3)
      AND currency = 'KRW' AND data_state <> 'unavailable'
      AND filing_date <= $1 AND effective_at <= $1 AND period_end_date <= $1
      AND period_end_date >= $4
      AND GREATEST(source_collected_at, created_at, computed_at, updated_at) < $2
    ORDER BY symbol, period_end_date
"""
_BARS = """
    WITH version_at_cutoff AS (
        SELECT c.symbol, c.time, c.first_received_at,
               (CASE WHEN c.ingested_at < $3 THEN c.close ELSE r.prev_close END)::text AS close,
               (CASE WHEN c.ingested_at < $3 THEN c.high ELSE r.prev_high END)::text AS high,
               (CASE WHEN c.ingested_at < $3 THEN c.low ELSE r.prev_low END)::text AS low,
               (CASE WHEN c.ingested_at < $3 THEN c.volume ELSE r.prev_volume END)::text AS volume,
               CASE WHEN c.ingested_at < $3 THEN c.ingested_at ELSE r.prev_ingested_at END AS written_at
        FROM public.kr_candles_1d AS c
        LEFT JOIN LATERAL (
            SELECT prev_close, prev_high, prev_low, prev_volume, prev_ingested_at
            FROM public.kr_candles_1d_revisions AS r
            WHERE c.ingested_at >= $3 AND r.symbol = c.symbol AND r.time = c.time
              AND r.venue = c.venue AND r.observed_at >= $3
            ORDER BY r.observed_at, r.id
            LIMIT 1
        ) AS r ON true
        WHERE c.venue = 'KRX' AND c.symbol = ANY($4)
          AND c.time >= $1 AND c.time < $2
    )
    SELECT symbol, time, NULL AS open, high, low, close, volume,
           first_received_at, written_at AS ingested_at
    FROM version_at_cutoff
    WHERE written_at IS NOT NULL
    ORDER BY symbol, time
"""
_TECHNICAL_RATING = """
    SELECT symbol, rating_all, computed_at AS known_at
    FROM public.technical_rating
    WHERE market = 'kr' AND listing = 'KRX' AND session_date = $1
      AND definition_version = $4 AND computed_at < $2
      AND input_basis_at < $2 AND symbol = ANY($3)
      AND rating_all IS NOT NULL
"""
_VALUATION_METRICS = {
    "per",
    "pbr",
    "roe",
    "dividend_yield",
    "per_rev",
    "toss_per",
    "toss_pbr",
    "toss_dividend_yield",
}
_OFFICIAL_METRICS = {"market_cap", "price", "amount", "shares", "turnover"}
_FLOW_METRICS = {
    "frgn_net",
    "inst_net",
    "indv_net",
    "frgn_net_vol",
    "inst_net_vol",
    "frgn_net_delta",
    "inst_net_delta",
}

_OFFICIAL_CLOSE_QUANTUM = Decimal("0.00001")
_FINANCIAL_METRICS = {
    key
    for key, metric in METRICS.items()
    if metric.status != "unavailable"
    and "financial_fundamentals_snapshots" in metric.source
} | {"psr_rev", "pcr_rev", "pgpr_rev", "por_rev"}

_FNGUIDE_METRICS = {
    key
    for key, metric in METRICS.items()
    if metric.status != "unavailable" and "financial_statement_values" in metric.source
} | {"per_rev", "psr_rev", "pcr_rev", "pgpr_rev", "por_rev"}


@dataclass(frozen=True)
class SessionInputs:
    day: date
    cutoff: datetime
    universe: dict[str, dict[str, Value]]
    basis: dict[str, str]
    unavailable_reason: (
        Literal["universe_coverage_unavailable", "official_market_cap_unavailable"]
        | None
    ) = None
    grades: tuple[GradeRow, ...] = ()


def session_cutoff(
    day: date, now: datetime, override: datetime | None = None
) -> datetime:
    bounds = regular_session_bounds("kr", day) if is_trading_session(day) else None
    if bounds is None or now < bounds[1]:
        raise ValueError("date must name a closed KR trading session")
    if override is not None:
        if override.utcoffset() is None or not bounds[1] <= override <= now:
            raise ValueError(
                "cutoff must be timezone-aware, at or after the session close, and no later than now"
            )
        return override
    next_session = next_trading_session(day)
    next_bounds = regular_session_bounds("kr", next_session) if next_session else None
    if next_bounds is None:
        raise ValueError("next KR session is unknown")
    return min(now, next_bounds[0])


def _put(values: dict[str, Value], key: str, value: Value | None) -> None:
    if value is not None:
        values[key] = value


def _decimal_value(value: Any) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


def _decimal_bar_records(records: list[asyncpg.Record]) -> list[tuple[Any, ...]]:
    """Parse the textual NUMERIC values independently before framing bar rows."""
    numeric_columns = (3, 4, 5, 6)  # high, low, close, volume
    converted = []
    for record in records:
        row = list(record)
        for index in numeric_columns:
            row[index] = _decimal_value(row[index])
        converted.append(tuple(row))
    return converted


async def load_inputs(
    db: asyncpg.Connection,
    day: date,
    cutoff: datetime,
    presets: tuple[Preset, ...],
    *,
    grades: bool = False,
) -> SessionInputs:
    metric_keys = {
        key
        for preset in presets
        if all(METRICS[k].status != "unavailable" for k in preset.metrics)
        for key in preset.metrics
    }
    load_raw_fnguide = bool(metric_keys & _FNGUIDE_METRICS)
    grades = grades or bool(metric_keys & GRADE_METRICS)
    if grades:
        metric_keys.update(
            metric for components in COMPONENTS.values() for _, metric, _ in components
        )
    basis: dict[str, str] = {}

    def record_basis(source: str, latest: datetime | None) -> None:
        if latest is not None:
            if source in basis:
                latest = max(latest, datetime.fromisoformat(basis[source]))
            basis[source] = latest.isoformat()

    async def read(source: str, statement: str, *args: object) -> list[asyncpg.Record]:
        rows = await db.fetch(statement, *args)
        record_basis(source, max((row["known_at"] for row in rows), default=None))
        return rows

    # An overwritten row can also have switched classification or deactivated.
    # Checking only rows that still match the current selector misses those cases.
    if await db.fetchval(_UNIVERSE_CHANGED, cutoff):
        return SessionInputs(day, cutoff, {}, basis, "universe_coverage_unavailable")

    universe: dict[str, dict[str, Value]] = {}
    official_closes: dict[str, Decimal] = {}
    for row in await read("kr_symbol_universe", _UNIVERSE, day, cutoff):
        values: dict[str, Value] = {"country": "KR", "exchange": row["exchange"]}
        _put(values, "sector", row["sector"])
        if row["sector"] is not None:
            record_basis("symbol_sectors", row["sector_known_at"])
        universe[row["symbol"]] = values
    if not universe:
        return SessionInputs(day, cutoff, {}, basis, "universe_coverage_unavailable")

    symbols = list(universe)
    if "market_cap" in metric_keys:
        markets = await read(
            "krx_official_daily_market_completions", _OFFICIAL_COMPLETENESS, day, cutoff
        )
        if {row["market"] for row in markets} != {"kospi", "kosdaq"}:
            return SessionInputs(
                day, cutoff, universe, basis, "official_market_cap_unavailable"
            )

    if metric_keys & (_OFFICIAL_METRICS | _FINANCIAL_METRICS | _FNGUIDE_METRICS):
        for row in await read("krx_official_daily", _OFFICIAL, day, cutoff, symbols):
            values = universe[row["symbol"]]
            official_close = _decimal_value(row["price"])
            if official_close is not None:
                official_closes[row["symbol"]] = official_close.quantize(
                    _OFFICIAL_CLOSE_QUANTUM
                )
            for key in ("price", "market_cap", "shares", "amount"):
                _put(
                    values,
                    key,
                    official_close if key == "price" else _decimal_value(row[key]),
                )
        if "market_cap" in metric_keys and not any(
            "market_cap" in item for item in universe.values()
        ):
            return SessionInputs(
                day, cutoff, universe, basis, "official_market_cap_unavailable"
            )

    bar_keys = metric_keys & BAR_METRICS
    if grades:
        bar_keys.update({"rs_63", "rs_126", "rs_252", "sharpe_252"})
    if bar_keys:
        sessions = trading_sessions_in_range(day - timedelta(days=450), day)[-253:]
        if not sessions or sessions[-1] != day:
            raise ValueError("KR lookback calendar is unavailable")
        start = datetime.combine(sessions[0], time.min, tzinfo=KST)
        end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=KST)
        # Keep decoded NUMERICs and frame buffers bounded by one symbol batch.
        for batch in batched(symbols, 128):
            records = await db.fetch(_BARS, start, end, cutoff, batch)
            frame = bars_frame(_decimal_bar_records(records))
            known, trails = settled_trails(frame, sessions, cutoff)
            record_basis("kr_candles_1d", known)
            for symbol, history in trails.items():
                observed = universe[symbol]
                if (
                    symbol in official_closes
                    and Decimal(str(history[-1][0])) == official_closes[symbol]
                ):
                    history = list(history)
                    history[-1] = (official_closes[symbol], *history[-1][1:])
                cap = observed.get("market_cap")
                for key, value in technical_metrics(
                    history,
                    bar_keys,
                    market_cap=cap if isinstance(cap, Decimal) else None,
                ).items():
                    observed.setdefault(key, value)
        if "rs_rank" in bar_keys:
            add_rs_rank(universe)

    if "technical_rating" in metric_keys:
        for row in await read(
            "technical_rating",
            _TECHNICAL_RATING,
            day,
            cutoff,
            symbols,
            TECHNICAL_RATING_VERSION,
        ):
            universe[row["symbol"]]["technical_rating"] = Decimal(
                str(row["rating_all"])
            )

    if metric_keys & _VALUATION_METRICS:
        for row in await read(
            "market_valuation_snapshots", _VALUATION, day, cutoff, symbols
        ):
            values = universe[row["symbol"]]
            for key in ("per", "pbr", "roe"):
                _put(values, key, row[key])
            for key in ("per", "pbr"):
                _put(values, f"toss_{key}", row[key])
            if row["dividend_yield"] is not None:
                values["dividend_yield"] = row["dividend_yield"] * 100
                values["toss_dividend_yield"] = values["dividend_yield"]

    if metric_keys & _FLOW_METRICS:
        previous = previous_trading_session(day)
        flow_start = day - timedelta(days=7)
        flow_by_symbol: dict[str, dict[date, Mapping[str, Any]]] = defaultdict(dict)
        for row in await read(
            "investor_flow_snapshots", _FLOW, day, cutoff, symbols, flow_start, previous
        ):
            flow_by_symbol[row["symbol"]][row["snapshot_date"]] = row
        for symbol, history in flow_by_symbol.items():
            values = universe[symbol]
            for flow_day, row in history.items():
                if flow_day != row["flow_day"]:
                    continue
                for key, column in (
                    ("frgn_net", "foreign_net"),
                    ("inst_net", "institution_net"),
                    ("indv_net", "individual_net"),
                ):
                    shares = row[column]
                    if shares is not None:
                        if key != "indv_net":
                            values[f"{key}_vol"] = Decimal(shares)
                        if row["close"] is not None:
                            values[key] = row["close"] * shares
            current, prior = history.get(day), history.get(previous)
            if current is not None and prior is not None:
                for key, column in (
                    ("frgn_net_delta", "foreign_net"),
                    ("inst_net_delta", "institution_net"),
                ):
                    if current[column] is not None and prior[column] is not None:
                        values[key] = Decimal(current[column] - prior[column])

    if metric_keys & _FINANCIAL_METRICS:
        financial_start = date(max(day.year - 20, 1), 1, 1)
        for batch in batched(symbols, 128):
            financials: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
            for row in await read(
                "financial_fundamentals_snapshots",
                _FINANCIALS,
                day,
                cutoff,
                batch,
                financial_start,
            ):
                payload = row["raw_payload"]
                financials[row["symbol"]].append(
                    {**row, "raw_payload": json.loads(payload)}
                    if isinstance(payload, str)
                    else row
                )
            for symbol, statements in financials.items():
                values = universe[symbol]
                cap = values.get("market_cap")
                values.update(
                    financial_metrics(
                        statements, cap if isinstance(cap, Decimal) else None
                    )
                )

    if "roe" in metric_keys:
        missing_roe = [
            symbol for symbol, values in universe.items() if "roe" not in values
        ]
        if missing_roe:
            for batch in batched(missing_roe, 128):
                annual_roe: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
                for row in await read(
                    "financial_statement_values:roe", _FNGUIDE_ROE, day, cutoff, batch
                ):
                    annual_roe[row["symbol"]].append(row)
                for symbol, facts in annual_roe.items():
                    _put(universe[symbol], "roe", fnguide_annual_roe(facts))

    # hk 8615 v1 uses its original observations before new raw metrics.
    grade_inputs = (
        {symbol: values.copy() for symbol, values in universe.items()} if grades else {}
    )
    for values in grade_inputs.values():
        yield_ratio = values.get("dividend_yield")
        if isinstance(yield_ratio, Decimal):
            values["dividend_yield"] = yield_ratio / 100

    if load_raw_fnguide:
        for batch in batched(symbols, 128):
            by_symbol: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
            for row in await read(
                "financial_statement_values:committed", _FNGUIDE, day, cutoff, batch
            ):
                by_symbol[row["symbol"]].append(row)
            for symbol, facts in by_symbol.items():
                values = universe[symbol]
                cap = values.get("market_cap")
                values.update(
                    fnguide_metrics(
                        facts, day, cap if isinstance(cap, Decimal) else None
                    )
                )

    for values in universe.values():
        for name in ("per", "psr", "pcr", "pgpr", "por"):
            value = values.get(name)
            if isinstance(value, Decimal) and value > 0:
                values[f"{name}_rev"] = 1 / value
    grade_rows: tuple[GradeRow, ...] = ()
    if grades:
        finance_names = sorted({name for _, name in _FNGUIDE_GRADE_ACCOUNTS})
        for batch in batched(symbols, 128):
            finance: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
            for row in await read(
                "financial_statement_values:finance",
                _FNGUIDE_FINANCE,
                day,
                cutoff,
                batch,
                finance_names,
            ):
                if (row["category"], row["account_name"]) in _FNGUIDE_GRADE_ACCOUNTS:
                    finance[row["symbol"]].append(row)
            # Keep fallback observations local to grades. Raw screener metrics
            # retain their own source priority.
            for symbol, facts in finance.items():
                values = grade_inputs[symbol]
                cap = values.get("market_cap")
                for key, value in fnguide_grade_metrics(
                    facts, cap if isinstance(cap, Decimal) else None
                ).items():
                    values.setdefault(key, value)
        grade_rows = tuple(compute_grades(grade_inputs))
        for row in grade_rows:
            universe[row.symbol].update(
                {
                    key: value
                    for key, value in row.points.items()
                    if key in GRADE_METRICS
                }
            )
    return SessionInputs(day, cutoff, universe, basis, grades=grade_rows)
