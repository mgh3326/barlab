"""KR swing pipeline tests with fixed bars and a fake asyncpg reader. No database.

Derivations are the AT hk 8231 evidence rules: the latest write must fall on a
later KST date, exactly the trailing 201 KRX sessions decide a symbol, every
active symbol needs a settled bar or documented no-bar disposition before the
cohort is planned, and capture_time is the latest first-receipt/write time in
that 201-bar input window plus the official close receipt when used.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

import pytest

from barlab.kr_swing import pipeline, rules
from barlab.kr_swing.cli import commit_refusal, label_refusal
from barlab.kr_swing.pipeline import Loaded
from barlab.signals import krx_calendar
from barlab.signals.pipeline import KST_TZ
from tests.aio import aio

DAY = date(2026, 4, 14)  # a KRX session, as in the AT pipeline fixture


def _kst(day: date, hour: int = 0, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=KST_TZ)


def _universe(
    symbol: str, *, exchange: str = "KOSPI", suspended=False, delist_date=None
):
    return {
        "symbol": symbol,
        "exchange": exchange,
        "krx_trading_suspended": suspended,
        "delist_date": delist_date,
    }


def _series(symbol: str, *, rising: bool, value: str = "5000000000") -> list[dict]:
    """Settled KRX-session bars; rising rows break out by construction."""
    rows = []
    sessions = krx_calendar.trading_sessions_in_range(
        DAY - timedelta(days=pipeline.LOOKBACK_DAYS), DAY
    )
    for index, day in enumerate(sessions):
        close = str(100 + index) if rising else "100"
        ingested = _kst(day + timedelta(days=1), 8)
        rows.append(
            {
                "symbol": symbol,
                "time": _kst(day),
                "open": close,
                "high": close,
                "low": close,
                "close": close,
                "value": value,
                "first_received_at": ingested,
                "ingested_at": ingested,
            }
        )
    return rows


def _bars_for(shapes: dict[str, bool]) -> list[dict]:
    return [
        row
        for symbol, rising in shapes.items()
        for row in _series(symbol, rising=rising)
    ]


def _official(
    symbol: str,
    market: str,
    *,
    close_price: str | None = "100",
    received: datetime | None = None,
    zero_volume: bool = False,
) -> dict:
    return {
        "symbol": symbol,
        "market": market,
        "close_price": close_price,
        "first_received_at": received or _kst(DAY + timedelta(days=1), 8, 30),
        "full_day_zero_volume": zero_volume,
    }


class FakeReader:
    """Answers the three record-planning queries by table name."""

    def __init__(self, universe, bars, official=(), complete_markets=()):
        self.universe = universe
        self.bars = bars
        self.official = list(official)
        self.complete_markets = list(complete_markets)

    async def fetch(self, sql, *args):
        if "FROM public.kr_symbol_universe" in sql:
            return self.universe
        if "FROM public.kr_candles_1d" in sql:
            return self.bars
        if "krx_official_daily_market_completions" in sql:
            rows = []
            for row in self.official:
                copy = dict(row)
                copy["complete_markets"] = self.complete_markets
                rows.append(copy)
            if not rows:
                rows = [
                    {
                        "symbol": None,
                        "market": None,
                        "close_price": None,
                        "first_received_at": None,
                        "full_day_zero_volume": None,
                        "complete_markets": self.complete_markets,
                    }
                ]
            return rows
        raise AssertionError(f"unexpected query: {sql[:80]}")


@aio
async def test_plan_records_groups_control_and_display_flag() -> None:
    reader = FakeReader(
        universe=[
            _universe("000001"),
            _universe("000002"),
            _universe("267260"),
        ],
        bars=_bars_for({"000001": True, "000002": False, "267260": True}),
        official=[_official("000001", "kospi", close_price="999")],
        complete_markets=["kospi", "kosdaq"],
    )
    plan = await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))

    by_key = {(r.symbol, r.grp): r for r in plan.records}
    assert ("000001", "A") in by_key
    assert ("267260", "A") in by_key
    assert by_key[("267260", "A")].display_only is True
    assert by_key[("000001", "A")].display_only is False
    # Performance A has one member (000001). The display-only member is neither
    # counted nor in the control pool, so the sole flat name is the control.
    assert [r.symbol for r in plan.records if r.grp == "C"] == ["000002"]
    official_row = by_key[("000001", "A")]
    assert official_row.capture_source == "krx_official_daily"
    assert official_row.close == Decimal("999")
    assert by_key[("000002", "C")].capture_source == "kr_candles_1d"
    assert plan.counts["group_a"] == 2
    assert plan.counts["group_c"] == 1


@aio
async def test_first_enterable_is_next_regular_open_in_kst() -> None:
    reader = FakeReader(
        universe=[_universe("000001")], bars=_bars_for({"000001": True})
    )
    plan = await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))
    nxt = krx_calendar.next_trading_session(DAY)
    expected = datetime.combine(nxt, rules.REGULAR_OPEN, tzinfo=KST_TZ)
    assert plan.records
    assert all(r.first_enterable_at == expected for r in plan.records)


@aio
async def test_capture_time_is_the_latest_input_write_or_receipt() -> None:
    """Moving the signal bar's write two days out makes that time capture_time.

    AT derivation: all other 200 input writes are earlier; the signal row's
    first receipt is earlier than this revised ingest, so the latest write is
    the max. That late time also makes capture_after_open true when it passes
    the next 09:00 KST open.
    """
    rows = _bars_for({"000001": True})
    late = _kst(DAY + timedelta(days=2), 9, 15)
    for row in rows:
        if row["time"] == _kst(DAY):
            row["ingested_at"] = late
    reader = FakeReader(universe=[_universe("000001")], bars=rows)
    plan = await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=3))
    (record,) = [r for r in plan.records if r.grp == "A"]
    assert record.capture_time == late
    assert record.conditions["capture_after_open"] is True


@aio
async def test_same_day_ingested_signal_bar_refuses_the_whole_session() -> None:
    rows = _bars_for({"000001": True})
    for row in rows:
        if row["time"] == _kst(DAY):
            row["ingested_at"] = _kst(DAY, 20)
    reader = FakeReader(universe=[_universe("000001")], bars=rows)
    with pytest.raises(pipeline.SwingRefused) as refused:
        await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))
    assert refused.value.code == "collection_incomplete"


@aio
async def test_unexplained_missing_symbol_refuses_before_any_claim() -> None:
    reader = FakeReader(
        universe=[_universe("000001"), _universe("000002")],
        bars=_bars_for({"000001": True}),
    )
    with pytest.raises(pipeline.SwingRefused) as refused:
        await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))
    assert refused.value.code == "collection_incomplete"


@aio
async def test_complete_flat_collection_is_a_valid_empty_cohort() -> None:
    reader = FakeReader(
        universe=[_universe("000001"), _universe("000002")],
        bars=_bars_for({"000001": False, "000002": False}),
    )
    plan = await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))
    assert plan.records == ()
    assert plan.counts["evaluable"] == 2
    assert plan.counts["group_a"] == 0


@aio
async def test_missing_window_session_skips_only_that_symbol() -> None:
    required = pipeline._trailing_sessions(DAY, rules.BREAKOUT_LOOKBACK + 1)
    gap = sorted(required)[100]
    rows = [row for row in _bars_for({"000001": True}) if row["time"] != _kst(gap)]
    reader = FakeReader(universe=[_universe("000001")], bars=rows)
    plan = await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))
    assert plan.records == ()
    assert plan.counts["incomplete_history"] == 1


@aio
async def test_settled_by_later_write_is_counted_across_the_201_bar_window() -> None:
    rows = _bars_for({"000001": True})
    for row in rows:
        # First receipt on the session day, latest write the next morning.
        row["first_received_at"] = row["time"]
    reader = FakeReader(universe=[_universe("000001")], bars=rows)
    plan = await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))
    assert plan.counts["settled_by_later_write"] == rules.BREAKOUT_LOOKBACK + 1


@aio
async def test_documented_halt_allows_the_rest_of_the_cohort() -> None:
    reader = FakeReader(
        universe=[_universe("000001"), _universe("000002", suspended=True)],
        bars=_bars_for({"000001": True}),
    )
    plan = await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))
    assert plan.counts["documented_no_bar_suspended"] == 1
    assert any(r.symbol == "000001" for r in plan.records)


@aio
async def test_complete_official_lists_document_an_absent_symbol() -> None:
    reader = FakeReader(
        universe=[_universe("000001"), _universe("0231Y0")],
        bars=_bars_for({"000001": True}),
        official=[
            _official("000001", "kospi", close_price="999"),
            _official("900001", "kosdaq"),
        ],
        complete_markets=["kospi", "kosdaq"],
    )
    plan = await pipeline.plan_session(reader, DAY, run_day=DAY + timedelta(days=1))
    assert plan.counts["documented_no_bar_official_absent"] == 1
    assert any(r.symbol == "000001" for r in plan.records)


def _item(day: date, *, settled: bool = True, open_: str = "100") -> Loaded:
    value = Decimal(open_)
    bar = rules.Bar(
        session=day,
        open=value,
        high=value,
        low=value,
        close=value,
        value=Decimal("5000000000"),
    )
    ingested = _kst(day + timedelta(days=1), 8) if settled else _kst(day, 20)
    return Loaded(day, bar, ingested, ingested)


def test_forward_items_stop_at_run_date_gap_or_provisional_bar() -> None:
    series = []
    day = DAY
    for _ in range(6):
        day = krx_calendar.next_trading_session(day)
        series.append(_item(day))
    run_day = series[3].session
    assert len(pipeline._forward_items(series, DAY, run_day)) == 3
    gapped = [item for item in series if item.session != series[1].session]
    assert len(pipeline._forward_items(gapped, DAY, DAY + timedelta(days=40))) == 1
    provisional = list(series)
    provisional[2] = _item(series[2].session, settled=False)
    assert len(pipeline._forward_items(provisional, DAY, DAY + timedelta(days=40))) == 2


def test_capture_after_the_entry_open_is_not_enterable() -> None:
    entry = date(2026, 4, 15)
    assert pipeline.next_open_is_enterable(
        datetime(2026, 4, 15, 8, 30, tzinfo=KST_TZ), entry
    )
    assert not pipeline.next_open_is_enterable(
        datetime(2026, 4, 15, 9, 30, tzinfo=KST_TZ), entry
    )


def test_label_plan_uses_stored_entry_and_only_unwritten_rows() -> None:
    signal_day = date(2026, 12, 4)
    signal = _item(signal_day)
    first_day = krx_calendar.next_trading_session(signal_day)
    first = _item(first_day, open_="101")
    run_day = krx_calendar.next_trading_session(first_day)
    close = Decimal("100")
    written = {1: {("horizon", 1)}}
    plan = pipeline.label_plans_from_state(
        [
            {
                "id": 1,
                "session_date": signal_day,
                "symbol": "000001",
                "close": close,
                "capture_time": _kst(first_day, 8, 30),
            }
        ],
        {1: ("filled", Decimal("101"))},
        written,
        {"000001": [signal, first]},
        run_day=run_day,
    )
    assert plan == []  # horizon 1 is already written and no later horizon has settled
    fresh = pipeline.label_plans_from_state(
        [
            {
                "id": 1,
                "session_date": signal_day,
                "symbol": "000001",
                "close": close,
                "capture_time": _kst(first_day, 8, 30),
            }
        ],
        {1: ("filled", Decimal("101"))},
        {},
        {"000001": [signal, first]},
        run_day=run_day,
    )
    assert len(fresh) == 1
    items = pipeline.publish_items(fresh[0], ("filled", Decimal("101")))
    assert len(items) == 1
    assert items[0][0].net_return == Decimal("-0.0025")


def test_commit_and_label_refusal_reasons_match_at() -> None:
    run = date(2026, 12, 7)
    previous = date(2026, 12, 4)
    assert commit_refusal(previous, run, previous) is None
    assert (
        commit_refusal(date(2026, 12, 3), run, previous)
        == "not_current_forward_session"
    )
    assert commit_refusal(previous, run, None) == "calendar_unknown"
    assert (
        commit_refusal(date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 3))
        == "before_forward_start"
    )
    assert label_refusal(date(2026, 12, 8), run) == "run_date_in_future"
    assert label_refusal(run, run) is None
