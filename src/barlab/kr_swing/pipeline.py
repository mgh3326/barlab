"""Plan KR swing signal rows and outcome rows from settled bars (hk 8231).

Reads only. Ported from auto_trader ``app.services.kr_swing.pipeline``; the CLI
writes returned plans through :mod:`.store`. The 200-session high, SMA sums,
20-session traded-value median and 20-session return base are evaluated with
Polars rolling-window operations. Database NUMERIC values are first scaled to
exact integers, so the final Decimal arithmetic is the same arithmetic AT
performs (no float enters a signal or outcome value).

Evidence rules: a session is claimed only when every active universe symbol has
a settled bar or a documented no-bar disposition; a stored bar is settled when
its latest write falls on a KST date after its session; the next-open decision
is stored once and all outcome rows are published incrementally from it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import polars as pl

from barlab.signals import krx_calendar
from barlab.signals.pipeline import KST_TZ, today_kst

from . import rules
from .rules import Bar, OutcomeRow
from .store import SignalRecord

UNIVERSE_BASIS = "kr_symbol_universe:current_row_at_record"
#: Calendar days of history loaded before the signal session. 200 sessions plus
#: the 120-session SMA fit comfortably inside 500 calendar days.
LOOKBACK_DAYS = 500
#: First session of the forward window (decision/2026-12-03). Nothing earlier
#: is recorded: the sealed sample must never be written as signal rows.
FORWARD_START = date(2026, 12, 4)

Decision = tuple[str, Decimal | None]


class SwingRefused(RuntimeError):
    """A run that must write nothing. ``code`` is a closed reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SessionPlan:
    session_date: date
    records: tuple[SignalRecord, ...]
    counts: dict[str, int]


@dataclass(frozen=True)
class Loaded:
    session: date
    bar: Bar
    received: datetime | None
    ingested: datetime | None

    @property
    def settled(self) -> bool:
        """Whether the latest write falls on a KST date after the session."""
        return self.ingested is not None and _kst_date(self.ingested) > self.session

    @property
    def settled_by_later_write(self) -> bool:
        """Whether a later write settles a legacy or same-day-first receipt."""
        return self.settled and (
            self.received is None or _kst_date(self.received) == self.session
        )


@dataclass(frozen=True)
class LabelPlan:
    """What is needed to publish one signal's outcome rows once the entry is known."""

    signal_id: int
    close: Decimal
    signal_item: Loaded
    forward: tuple[Loaded, ...]
    stored: Decision | None
    planned: Decision | None
    written: frozenset[tuple[str, int]]


@dataclass(frozen=True)
class ExpectedLabel:
    """One signal's entry and every outcome row expected as of a label run."""

    signal_id: int
    decision: Decision
    entry_session: date
    entry_evidence_at: datetime
    outcomes: tuple[tuple[OutcomeRow, datetime], ...]


_UNIVERSE_SQL = """
    SELECT symbol, exchange, krx_trading_suspended, delist_date
    FROM public.kr_symbol_universe
    WHERE is_active AND security_type = 'STOCK'
      AND exchange IN ('KOSPI', 'KOSDAQ')
    ORDER BY symbol
"""

_BARS_SQL = """
    SELECT symbol, time, open, high, low, close, value,
           first_received_at, ingested_at
    FROM public.kr_candles_1d
    WHERE venue = 'KRX' AND symbol = ANY($1::text[])
      AND time >= $2 AND time < $3
    ORDER BY symbol, time
"""

_OFFICIAL_EVIDENCE_SQL = """
    WITH clean_markets AS (
        SELECT array_agg(market) AS markets
        FROM public.krx_official_daily_market_completions
        WHERE session_date = $1
          AND row_count > 0
          AND rejected_count = 0
    )
    SELECT official.symbol, official.market, official.close_price,
           official.first_received_at, official.full_day_zero_volume,
           clean_markets.markets AS complete_markets
    FROM clean_markets
    LEFT JOIN public.krx_official_daily AS official
      ON official.session_date = $1
"""

_SIGNALS_SQL = """
    SELECT id, session_date, symbol, close, capture_time FROM public.kr_swing_signals
    WHERE session_date < $1
    ORDER BY id
"""

_ENTRIES_SQL = "SELECT signal_id, fill_status, entry_price FROM public.kr_swing_entries"

_WRITTEN_SQL = "SELECT signal_id, kind, horizon FROM public.kr_swing_outcomes"


def next_open_is_enterable(capture_time: datetime, entry_session: date) -> bool:
    """True when the close was known before the entry session's regular open."""
    opened = datetime.combine(entry_session, rules.REGULAR_OPEN, tzinfo=KST_TZ)
    return capture_time <= opened


def _kst_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=KST_TZ)


def _kst_date(moment: datetime) -> date:
    """KST calendar date of a timestamp (naive values are UTC)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(KST_TZ).date()


def _trailing_sessions(day: date, count: int) -> frozenset[date]:
    """The ``count`` KRX sessions ending at ``day`` (inclusive)."""
    sessions = [day]
    cursor = day
    while len(sessions) < count:
        prior = krx_calendar.previous_trading_session(cursor)
        if prior is None:
            raise SwingRefused("calendar_unknown")
        sessions.append(prior)
        cursor = prior
    return frozenset(sessions)


def _decimal(value: object) -> Decimal:
    return Decimal(str(value))


async def _load_bars(
    conn: Any,
    symbols: Sequence[str],
    start_day: date,
    end_day: date,
) -> dict[str, list[Loaded]]:
    """KRX daily bars whose KST session date lies in [start_day, end_day)."""
    if not symbols:
        return {}
    rows = await conn.fetch(
        _BARS_SQL,
        list(symbols),
        _kst_midnight(start_day),
        _kst_midnight(end_day),
    )
    series: dict[str, list[Loaded]] = defaultdict(list)
    for row in rows:
        session_day = _kst_date(row["time"])
        bar = Bar(
            session=session_day,
            open=_decimal(row["open"]),
            high=_decimal(row["high"]),
            low=_decimal(row["low"]),
            close=_decimal(row["close"]),
            value=_decimal(row["value"]),
        )
        series[row["symbol"]].append(
            Loaded(session_day, bar, row["first_received_at"], row["ingested_at"])
        )
    return dict(series)


# --- Exact Polars rolling-window math ---------------------------------------


def _scaled_series(
    values: Sequence[Decimal], window: int
) -> tuple[pl.Series, int, list[int]]:
    """Finite decimals as an exact scaled Int128 series, its scale and input scales.

    Scaling is parsing at the boundary: the rolling windows themselves are
    Polars operations over integers, so no binary float can perturb a boundary
    comparison. The per-input scales are retained because AT's Decimal results
    preserve significant trailing zeroes in stored JSON strings.
    """
    scale = 0
    scales: list[int] = []
    parts: list[tuple[int, int]] = []
    for value in values:
        tup = value.as_tuple()
        if not isinstance(tup.exponent, int):
            raise ValueError("non-finite numeric input")
        digits = int("".join(str(d) for d in tup.digits) or "0")
        coeff = -digits if tup.sign else digits
        parts.append((coeff, tup.exponent))
        input_scale = max(-tup.exponent, 0)
        scales.append(input_scale)
        scale = max(scale, input_scale)
    scaled = [coeff * 10 ** (scale + exponent) for coeff, exponent in parts]
    if scaled and max(abs(v) for v in scaled) * max(window, 1) >= 10**32:
        raise ValueError("numeric input outside exact Int128 rolling-window range")
    return pl.Series("x", scaled, dtype=pl.Int128), scale, scales


def _unscale(value: int, scale: int) -> Decimal:
    return Decimal(value).scaleb(-scale)


def _index_factor(length: int) -> int:
    """Power-of-two spacing that makes an encoded integer order-preserving."""
    factor = 1024
    while factor <= length:
        factor *= 2
    return factor


def _max_key(scaled: int, index: int, factor: int) -> int:
    # For equal numeric values the earliest index must win, as Python's max does.
    return scaled * factor + (factor - 1 - index)


def _median_key(scaled: int, index: int, factor: int) -> int:
    # Ascending numeric order, stable by input order for equal numeric values.
    return scaled * factor + index


def _packed_middle_indexes(factor: int):
    def pack(window: pl.Series) -> int:
        values = sorted(int(v) for v in window.to_list())
        middle = len(values) // 2
        if len(values) % 2:
            left = right = values[middle]
        else:
            left, right = values[middle - 1], values[middle]
        return (left % factor) * factor + (right % factor)

    return pack


@dataclass(frozen=True)
class WindowMetrics:
    prior_high: Decimal
    sma: Mapping[int, Decimal]
    median_value: Decimal
    relative_strength: Decimal


def window_metrics(bars: Sequence[Bar]) -> WindowMetrics | None:
    """Polars rolling-window inputs of the signal session, exact as Decimal.

    The final row is the signal session. Polars performs the rolling high,
    rolling SMA sums/scales, rolling median order statistics and shifted return
    base over exact integer-scaled values. The final Decimal construction uses
    the original input scale/order so strings match AT byte-for-byte, including
    significant trailing zeroes. ``None`` means history shorter than the locked
    201-session evaluation requirement.
    """
    needed = max(
        rules.BREAKOUT_LOOKBACK + 1,
        rules.SMA_LONG,
        rules.RELATIVE_STRENGTH_WINDOW + 1,
    )
    if len(bars) < needed:
        return None
    closes, close_scale, close_scales = _scaled_series(
        [bar.close for bar in bars], rules.SMA_LONG
    )
    highs, high_scale, _ = _scaled_series(
        [bar.high for bar in bars], rules.BREAKOUT_LOOKBACK
    )
    values, value_scale, _ = _scaled_series(
        [bar.value for bar in bars], rules.VALUE_WINDOW
    )
    high_factor = _index_factor(len(bars))
    value_factor = _index_factor(len(bars))
    high_keys = pl.Series(
        "high_key",
        [
            _max_key(int(scaled), index, high_factor)
            for index, scaled in enumerate(highs.to_list())
        ],
        dtype=pl.Int128,
    )
    value_keys = pl.Series(
        "value_key",
        [
            _median_key(int(scaled), index, value_factor)
            for index, scaled in enumerate(values.to_list())
        ],
        dtype=pl.Int128,
    )
    frame = pl.DataFrame(
        {
            "close": closes,
            "close_scale": pl.Series("close_scale", close_scales, dtype=pl.Int32),
            "high_key": high_keys,
            "value_key": value_keys,
        }
    )

    high_key = frame.select(
        pl.col("high_key").shift(1).rolling_max(rules.BREAKOUT_LOOKBACK).alias("x")
    )["x"][-1]
    _, high_remainder = divmod(int(high_key), high_factor)
    prior_high = bars[high_factor - 1 - high_remainder].high

    sma: dict[int, Decimal] = {}
    for width in (rules.SMA_SHORT, rules.SMA_MID, rules.SMA_LONG):
        total_scaled = frame.select(pl.col("close").rolling_sum(width).alias("x"))["x"][
            -1
        ]
        window_scale = frame.select(
            pl.col("close_scale").rolling_max(width).alias("x")
        )["x"][-1]
        delta = close_scale - int(window_scale)
        divisor = 10**delta
        if int(total_scaled) % divisor:
            raise ValueError("inconsistent exact rolling scale")
        total = Decimal(int(total_scaled) // divisor).scaleb(-int(window_scale))
        sma[width] = total / Decimal(width)

    packed = frame.select(
        pl.col("value_key")
        .rolling_map(
            _packed_middle_indexes(value_factor), window_size=rules.VALUE_WINDOW
        )
        .alias("x")
    )["x"][-1]
    left_index, right_index = divmod(int(packed), value_factor)
    if rules.VALUE_WINDOW % 2:
        median_value = bars[left_index].value
    else:
        median_value = (bars[left_index].value + bars[right_index].value) / 2

    # The shifted rolling base selects the input; the division itself is AT's
    # Decimal operation on the original values (scaling cancels numerically but
    # not always textually).
    base_scaled = frame.select(
        pl.col("close").shift(rules.RELATIVE_STRENGTH_WINDOW).alias("x")
    )["x"][-1]
    base_index = len(bars) - rules.RELATIVE_STRENGTH_WINDOW - 1
    if base_scaled is None:
        raise ValueError("missing shifted relative-strength base")
    relative_strength = bars[-1].close / bars[base_index].close - Decimal(1)
    return WindowMetrics(
        prior_high=prior_high,
        sma=sma,
        median_value=median_value,
        relative_strength=relative_strength,
    )


async def plan_session(
    conn: Any, day: date, *, run_day: date | None = None
) -> SessionPlan:
    """Plan the signal rows for one settled KRX session. Reads only."""
    current = run_day if run_day is not None else today_kst()
    if not krx_calendar.is_trading_session(day):
        raise SwingRefused("not_a_session")
    if day >= current:
        raise SwingRefused("session_not_settled")
    nxt = krx_calendar.next_trading_session(day)
    if nxt is None:
        raise SwingRefused("calendar_unknown")
    opened = datetime.combine(nxt, rules.REGULAR_OPEN, tzinfo=KST_TZ)

    universe = await conn.fetch(_UNIVERSE_SQL)
    symbols = [row["symbol"] for row in universe]
    series = await _load_bars(
        conn,
        symbols,
        day - timedelta(days=LOOKBACK_DAYS),
        day + timedelta(days=1),
    )

    evidence_rows = await conn.fetch(_OFFICIAL_EVIDENCE_SQL, day)
    complete_markets = set(evidence_rows[0]["complete_markets"] or ())
    official_rows = [row for row in evidence_rows if row["symbol"] is not None]
    official_by_symbol = {row["symbol"]: row for row in official_rows}
    official_market_counts = {
        market: sum(row["market"] == market for row in official_rows)
        for market in ("kospi", "kosdaq")
    }
    official_complete = {"kospi", "kosdaq"} <= complete_markets

    # Readiness comes before any permanent write. Every active symbol must have
    # a settled bar or one documented no-bar disposition.
    documented = defaultdict(int)
    unexplained: list[str] = []
    for row in universe:
        has_settled = any(
            item.session == day and item.settled
            for item in series.get(row["symbol"], [])
        )
        if has_settled:
            continue
        halted = row["krx_trading_suspended"] is True
        delisted = row["delist_date"] is not None and row["delist_date"] <= day
        if halted:
            documented["suspended"] += 1
            continue
        if delisted:
            documented["delisted"] += 1
            continue
        official_row = official_by_symbol.get(row["symbol"])
        if (
            official_complete
            and official_row is None
            and row["exchange"].lower() in official_market_counts
        ):
            documented["official_absent"] += 1
            continue
        if (
            official_complete
            and official_row is not None
            and official_row["market"] == row["exchange"].lower()
            and official_row["full_day_zero_volume"] is True
            and official_row["first_received_at"] is not None
            and _kst_date(official_row["first_received_at"]) > day
        ):
            documented["official_zero_volume"] += 1
            continue
        unexplained.append(row["symbol"])
    if unexplained:
        raise SwingRefused("collection_incomplete")

    # A confirmed close is only usable once it was received after the session.
    official = {
        row["symbol"]: (_decimal(row["close_price"]), row["first_received_at"])
        for row in official_rows
        if row["close_price"] is not None
        and row["first_received_at"] is not None
        and _kst_date(row["first_received_at"]) > day
    }

    required = _trailing_sessions(day, rules.BREAKOUT_LOOKBACK + 1)
    counts = {
        "universe": len(symbols),
        "documented_no_bar": sum(documented.values()),
        "documented_no_bar_suspended": documented["suspended"],
        "documented_no_bar_delisted": documented["delisted"],
        "documented_no_bar_official_absent": documented["official_absent"],
        "documented_no_bar_official_zero_volume": documented["official_zero_volume"],
        "official_kospi_rows": official_market_counts["kospi"],
        "official_kosdaq_rows": official_market_counts["kosdaq"],
        "official_kospi_complete": int("kospi" in complete_markets),
        "official_kosdaq_complete": int("kosdaq" in complete_markets),
        "incomplete_history": 0,
        "unsettled_bar": 0,
        "settled_by_later_write": 0,
        "insufficient_history": 0,
        "evaluable": 0,
    }
    evaluations: dict[str, tuple[rules.Evaluation, datetime, str]] = {}
    for symbol in symbols:
        upto = [item for item in series.get(symbol, []) if item.session <= day]
        if not upto or upto[-1].session != day:
            continue  # documented no-bar disposition: counted above, not evaluated
        # Only the required window decides the symbol; older rows never do.
        window = [item for item in upto if item.session in required]
        if {item.session for item in window} != required:
            counts["incomplete_history"] += 1
            continue
        counts["settled_by_later_write"] += sum(
            item.settled_by_later_write for item in window
        )
        if not all(item.settled for item in window):
            counts["unsettled_bar"] += 1
            continue
        window.sort(key=lambda item: item.session)
        capture_time = max(
            moment
            for item in window
            for moment in (item.received, item.ingested)
            if moment is not None
        )
        bars = [item.bar for item in window]
        if symbol in official:
            close_price, official_capture_time = official[symbol]
            capture_time = max(capture_time, official_capture_time)
            source = "krx_official_daily"
            bars[-1] = replace(bars[-1], close=close_price)
        else:
            source = "kr_candles_1d"
        metrics = window_metrics(bars)
        if metrics is None:
            counts["insufficient_history"] += 1
            continue
        evaluation = rules.evaluation_from_windows(
            session=day,
            close=bars[-1].close,
            prior_high=metrics.prior_high,
            sma=metrics.sma,
            median_value=metrics.median_value,
            relative_strength=metrics.relative_strength,
        )
        counts["evaluable"] += 1
        evaluations[symbol] = (evaluation, capture_time, source)

    group_a = sorted(sym for sym, (ev, _, _) in evaluations.items() if ev.group_a)
    group_b = sorted(sym for sym, (ev, _, _) in evaluations.items() if ev.group_b)
    # Performance groups exclude the display-only checks; the control count
    # matches the performance group A, so display-only names never change it.
    performance_a = [s for s in group_a if s not in rules.DISPLAY_ONLY_SYMBOLS]
    pool = {
        sym: (ev.relative_strength, ev.median_value)
        for sym, (ev, _, _) in evaluations.items()
        if sym not in rules.DISPLAY_ONLY_SYMBOLS
    }
    group_c = rules.select_control(
        pool, count=len(performance_a), exclude=frozenset(performance_a)
    )
    counts.update(
        {"group_a": len(group_a), "group_b": len(group_b), "group_c": len(group_c)}
    )

    records: list[SignalRecord] = []
    for grp, members in (
        (rules.GROUP_A, group_a),
        (rules.GROUP_B, group_b),
        (rules.GROUP_C, group_c),
    ):
        for symbol in members:
            evaluation, capture_time, source = evaluations[symbol]
            conditions: dict[str, object] = dict(evaluation.conditions())
            conditions["capture_after_open"] = capture_time > opened
            if grp == rules.GROUP_C:
                conditions["control"] = {
                    "matched_to": rules.GROUP_A,
                    "count": len(performance_a),
                    "pool": len(pool),
                }
            records.append(
                SignalRecord(
                    rule_version=rules.RULE_VERSION,
                    session_date=day,
                    symbol=symbol,
                    grp=grp,
                    display_only=symbol in rules.DISPLAY_ONLY_SYMBOLS,
                    close=evaluation.close,
                    conditions=conditions,
                    capture_time=capture_time,
                    capture_source=source,
                    first_enterable_at=opened,
                    universe_basis=UNIVERSE_BASIS,
                )
            )
    return SessionPlan(session_date=day, records=tuple(records), counts=counts)


def _forward_items(
    series: Sequence[Loaded], signal_day: date, run_day: date
) -> list[Loaded]:
    """Settled, contiguous sessions after the signal, up to the touch window."""
    by_session = {item.session: item for item in series}
    forward: list[Loaded] = []
    cursor = signal_day
    for _ in range(rules.TOUCH_WINDOW):
        nxt = krx_calendar.next_trading_session(cursor)
        if nxt is None or nxt >= run_day:
            break
        item = by_session.get(nxt)
        if item is None or not item.settled:
            break
        forward.append(item)
        cursor = nxt
    return forward


def outcome_items(
    plan: LabelPlan, decision: Decision
) -> list[tuple[OutcomeRow, datetime]]:
    """Every outcome row currently supported by the settled forward bars."""
    forward = [item.bar for item in plan.forward]
    items: list[tuple[OutcomeRow, datetime]] = []
    for row in rules.label(plan.close, forward, decision=decision):
        used_count = row.horizon if row.kind == "horizon" else rules.TOUCH_WINDOW
        used = [plan.signal_item, *plan.forward[:used_count]]
        evidence = max(item.ingested for item in used if item.ingested is not None)
        items.append((row, evidence))
    return items


def publish_items(
    plan: LabelPlan, decision: Decision
) -> list[tuple[OutcomeRow, datetime]]:
    """Outcome rows not yet written, each with its evidence timestamp."""
    return [
        item
        for item in outcome_items(plan, decision)
        if (item[0].kind, item[0].horizon) not in plan.written
    ]


async def _label_state(conn: Any, current: date):
    signals = [dict(row) for row in await conn.fetch(_SIGNALS_SQL, current)]
    if not signals:
        return [], {}, {}, {}
    stored: dict[int, Decision] = {}
    for row in await conn.fetch(_ENTRIES_SQL):
        price = None if row["entry_price"] is None else _decimal(row["entry_price"])
        stored[int(row["signal_id"])] = (row["fill_status"], price)
    written: dict[int, set[tuple[str, int]]] = defaultdict(set)
    for row in await conn.fetch(_WRITTEN_SQL):
        written[int(row["signal_id"])].add((row["kind"], int(row["horizon"])))
    symbols = sorted({row["symbol"] for row in signals})
    earliest = min(row["session_date"] for row in signals)
    series = await _load_bars(conn, symbols, earliest, current)
    return signals, stored, written, series


def label_plans_from_state(
    signals: Sequence[Mapping[str, Any]],
    stored: Mapping[int, Decision],
    written: Mapping[int, set[tuple[str, int]]],
    series: Mapping[str, list[Loaded]],
    *,
    run_day: date,
    include_written: bool = False,
) -> list[LabelPlan]:
    """Build label plans from loaded rows; shared by publish and compare paths."""
    plans: list[LabelPlan] = []
    for row in signals:
        history = series.get(row["symbol"], [])
        signal_item = next(
            (item for item in history if item.session == row["session_date"]), None
        )
        if signal_item is None or not signal_item.settled:
            continue
        forward = _forward_items(history, row["session_date"], run_day)
        if forward and not next_open_is_enterable(
            row["capture_time"], forward[0].session
        ):
            continue  # evidence arrived after the entry open: not enterable
        close = _decimal(row["close"])
        signal_id = int(row["id"])
        already = stored.get(signal_id)
        planned = None
        if already is None and forward:
            planned = rules.decide_entry(close, forward[0].bar)
        decision = already if already is not None else planned
        if decision is None:
            continue  # entry pending: no evidence yet
        plan = LabelPlan(
            signal_id=signal_id,
            close=close,
            signal_item=signal_item,
            forward=tuple(forward),
            stored=already,
            planned=planned,
            written=frozenset(written.get(signal_id, set())),
        )
        if include_written or publish_items(plan, decision):
            plans.append(plan)
    return plans


async def plan_labels(conn: Any, *, run_day: date | None = None) -> list[LabelPlan]:
    """Label plans for recorded signals with at least one new horizon settled."""
    current = run_day if run_day is not None else today_kst()
    signals, stored, written, series = await _label_state(conn, current)
    return label_plans_from_state(signals, stored, written, series, run_day=current)


async def expected_labels(conn: Any, *, run_day: date) -> list[ExpectedLabel]:
    """Recompute every entry/outcome row that should exist as of ``run_day``."""
    signals, stored, written, series = await _label_state(conn, run_day)
    plans = label_plans_from_state(
        signals,
        stored,
        written,
        series,
        run_day=run_day,
        include_written=True,
    )
    expected: list[ExpectedLabel] = []
    for plan in plans:
        decision = plan.stored if plan.stored is not None else plan.planned
        if decision is None or not plan.forward:
            continue
        first = plan.forward[0]
        evidence = max(plan.signal_item.ingested, first.ingested)
        expected.append(
            ExpectedLabel(
                signal_id=plan.signal_id,
                decision=decision,
                entry_session=first.session,
                entry_evidence_at=evidence,
                outcomes=tuple(outcome_items(plan, decision)),
            )
        )
    return expected
