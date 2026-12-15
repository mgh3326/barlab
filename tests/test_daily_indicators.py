import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import polars as pl
import pytest

from barlab.daily_indicators import __main__ as cli
from barlab.daily_indicators.compare import diff
from barlab.daily_indicators.pipeline import BAR_SCHEMA, KEY, plan_rows
from barlab.daily_indicators.sessions import input_windows, target_sessions
from barlab.daily_indicators.store import _FIELDS
from barlab.session import KST

GOLDEN = Path(__file__).parent / "fixtures" / "daily_indicators_at_v2.json"
DAY = date(2026, 11, 27)
NOW = datetime(2026, 12, 1, tzinfo=UTC)
CASES = {
    "kr": [
        ("005930", "KRX", "overlay"),
        ("000660", "KRX", "missing"),
        ("035420", "KRX", "conflict"),
        ("035720", "KRX", "halted"),
        ("000270", "KRX", "invalid"),
        ("006400", "KRX", "official_settles"),
    ],
    "us": [
        ("AAPL", "NASD", "early_close"),
        ("AAPL", "NYSE", "unsettled"),
        ("NEW", "AMEX", "short"),
        ("UP", "NASD", "undefined"),
    ],
}


def epoch(moment):
    if moment is None:
        return "null"
    delta = moment - datetime(1970, 1, 1, tzinfo=UTC)
    return format(
        Decimal(delta.days * 86400 + delta.seconds)
        + Decimal(delta.microseconds).scaleb(-6),
        ".6f",
    )


def fragment(time, prices, ingested, receipt, official):
    # PostgreSQL JSONB text uses length/byte ordering for object keys and
    # unquoted numeric tokens, preserving the scale of NUMERIC.
    parts = [
        epoch(time),
        *(format(v, "f") if v.is_finite() else json.dumps(str(v)) for v in prices),
        epoch(ingested),
        epoch(receipt),
    ]
    fields = []
    if official:
        for key in sorted(official, key=lambda key: (len(key), key)):
            value = official[key]
            encoded = epoch(value) if key == "received_epoch" else json.dumps(value)
            fields.append(f"{json.dumps(key)}: {encoded}")
    parts.append("{" + ", ".join(fields) + "}" if fields else "null")
    return ("[" + ", ".join(parts) + "]").encode()


def fixture_rows(market, sessions, cases):
    zone = KST if market == "kr" else UTC
    for symbol, venue, scenario in cases:
        for index, day in enumerate(sessions):
            offset = index - len(sessions)
            if scenario == "missing" and offset == -7:
                continue
            if scenario == "short" and offset < -19:
                continue
            base = Decimal("100.01000000000000000003") + Decimal(index).scaleb(-2)
            if scenario != "undefined":
                base += Decimal(index % 13)
            close = base + Decimal("0.25")
            amount = Decimal(1000 + index % 71)
            high, low = base + 2, base - 2
            if scenario == "halted" and offset >= -5:
                base = close = high = low = Decimal("100.25")
                amount = Decimal(0)
            if scenario == "invalid" and offset == -3:
                high = Decimal("NaN")
            bar_time = datetime.combine(day, time.min, zone).astimezone(UTC)
            received = bar_time + timedelta(days=1, microseconds=123456)
            ingested = received + timedelta(microseconds=1)
            official = None
            if offset == -1 and scenario in {"early_close", "unsettled"}:
                ingested = datetime.combine(day, time(18), UTC)
                if scenario == "unsettled":
                    ingested -= timedelta(microseconds=1)
                received = None
            if offset == -1 and scenario in {"overlay", "conflict", "official_settles"}:
                official = {
                    "open_price": str(base),
                    "high_price": str(high + 50) if scenario == "overlay" else None,
                    "low_price": str(low - 5) if scenario == "overlay" else None,
                    "close_price": str(
                        close if scenario == "official_settles" else close + 3
                    ),
                    "volume": str(amount),
                    "received_epoch": received,
                }
                if scenario == "official_settles":
                    ingested = bar_time + timedelta(hours=7)
            prices = [base, high, low, close, amount, close * amount]
            payload = fragment(bar_time, prices, ingested, received, official)
            yield symbol, venue, bar_time, ingested, received, payload
            if offset == -1 and scenario == "overlay":
                # Duplicate candle revision wins by timestamp for the KST day.
                bar_time += timedelta(hours=1)
                prices[3] += Decimal("0.01")
                payload = fragment(bar_time, prices, ingested, received, official)
                yield symbol, venue, bar_time, ingested, received, payload


def raw_frame(rows):
    return pl.DataFrame(list(rows), schema=BAR_SCHEMA, orient="row")


def long_float_rows(sessions):
    """Long, varied OHLCV histories used by the float-arithmetic golden."""
    for symbol, scale in (("FLOAT_A", 1), ("FLOAT_B", 3), ("FLOAT_C", 7)):
        for index, day in enumerate(sessions):
            close = (
                Decimal("41.237") * scale
                + Decimal((index * 17 + index * index // 13) % 137) / 10
                + Decimal(index % 9).scaleb(-3)
            )
            opening = close + Decimal((index % 5) - 2) / 20
            high = max(opening, close) + Decimal("0.31") + Decimal(index % 5) / 100
            low = min(opening, close) - Decimal("0.27") - Decimal(index % 7) / 100
            volume = Decimal(12000 + (index * 7919) % 17003)
            moment = datetime.combine(day, time.min, UTC)
            received = moment + timedelta(days=1, microseconds=123456)
            ingested = received + timedelta(microseconds=1)
            prices = [opening, high, low, close, volume, close * volume]
            yield (
                symbol,
                "NYSE",
                moment,
                ingested,
                received,
                fragment(moment, prices, ingested, received, None),
            )


def golden(market):
    return json.loads(GOLDEN.read_text())["markets"][market]


@pytest.mark.parametrize("market", ["kr", "us"])
def test_at_golden_rows(market):
    expected = golden(market)
    windows = input_windows(market, [DAY])
    session_array = json.dumps([day.isoformat() for day in windows[DAY]])
    assert (
        sha256(session_array.encode()).hexdigest() == expected["session_array_sha256"]
    )
    raw = raw_frame(fixture_rows(market, windows[DAY], CASES[market]))
    actual = list(plan_rows(market, raw, windows))
    assert json.loads(json.dumps(actual, default=str)) == expected["rows"]


def test_long_float_series_match_at_text():
    windows = input_windows("us", [DAY])
    sessions = windows[DAY]
    raw = raw_frame(long_float_rows(sessions))
    actual = list(plan_rows("us", raw, windows))
    expected = json.loads(
        (GOLDEN.parent / "daily_indicators_float_parity.json").read_text()
    )
    assert len(sessions) >= 250 and len(actual) == 3
    assert {
        row["symbol"]: {
            "rsi14": str(row["rsi14"]),
            "atr14": str(row["atr14"]),
            "input_fingerprint": row["input_fingerprint"],
        }
        for row in actual
    } == expected


def test_requested_sessions_honor_early_close_and_kr_midnight():
    before = datetime(2026, 11, 27, 17, 59, 59, tzinfo=UTC)
    assert target_sessions("us", 1, None, now=before) == [date(2026, 11, 25)]
    assert target_sessions("us", 1, DAY, now=before + timedelta(seconds=1)) == [DAY]
    just_before_midnight = datetime(2026, 11, 27, 14, 59, 59, tzinfo=UTC)
    assert target_sessions("kr", 1, DAY, now=just_before_midnight) == []
    assert target_sessions(
        "kr", 1, DAY, now=just_before_midnight + timedelta(seconds=1)
    ) == [DAY]


class FakeCursor:
    def __init__(self, rows):
        self.rows = iter(rows)

    async def fetch(self, count):
        from itertools import islice

        return [(*row[:-1], row[-1].decode()) for row in islice(self.rows, count)]


class FakePi:
    def __init__(self, market, days, rows):
        self.market, self.days, self.rows = market, days, rows
        self.revisions = {}
        self.bulk_reads = self.insert_calls = self.locks = 0

    async def cursor(self, query, *args):
        assert "jsonb_build_array" in query
        assert query.count("public.us_candles_1d") == 1
        assert "LATERAL" not in query
        windows = input_windows(self.market, self.days)
        assert args == (
            datetime.combine(windows[self.days[0]][0], time.min, UTC),
            datetime.combine(self.days[-1] + timedelta(days=1), time.min, UTC),
        )
        self.bulk_reads += 1
        return FakeCursor(self.rows)

    async def fetch(self, query, *args):
        assert args == (self.market, 2, self.days)
        assert "FROM public.daily_indicators" in query
        if "DISTINCT ON" in query:
            latest = {}
            for key, row in self.revisions.items():
                latest[key[:-1]] = row
            return list(latest.values())
        return list(self.revisions)

    async def execute(self, query, key):
        assert "pg_advisory_xact_lock" in query
        assert key == f"daily_indicators:{self.market}"
        self.locks += 1

    async def fetchmany(self, query, args):
        from barlab.daily_indicators.metrics import NUMERIC_FIELDS

        assert "INSERT INTO public.daily_indicators" in query
        assert "DO NOTHING" in query
        assert "UPDATE" not in query and "DELETE" not in query
        inserted = []
        self.insert_calls += 1
        for row in args:
            stored = dict(zip(_FIELDS, row, strict=True))
            for field in NUMERIC_FIELDS:
                if stored[field] is not None:
                    assert isinstance(stored[field], str)
                    stored[field] = Decimal(stored[field])
            key = tuple(stored[field] for field in KEY)
            assert key not in self.revisions
            self.revisions[key] = stored
            inserted.append((1,))
        return inserted


def test_cli_bulk_compare_and_changed_only(monkeypatch, capsys):
    from barlab.daily_indicators import sessions

    days = target_sessions("us", 3, None, now=NOW)
    windows = input_windows("us", days)
    union = sorted({day for window in windows.values() for day in window})
    rows = list(fixture_rows("us", union, [("AAPL", "NASD", "baseline")]))
    pi = FakePi("us", days, rows)

    @asynccontextmanager
    async def reader(*, isolation=None):
        assert isolation in (None, "repeatable_read")
        yield pi

    @asynccontextmanager
    async def writer():
        yield pi

    monkeypatch.setattr(cli, "pi_read_transaction", reader)
    monkeypatch.setattr(cli, "pi_write_transaction", writer)
    monkeypatch.setattr(
        cli,
        "target_sessions",
        lambda *args, **kwargs: sessions.target_sessions(*args, now=NOW),
    )

    def run(*mode):
        status = cli.main(["--market", "us", "--sessions", "3", *mode])
        return status, json.loads(capsys.readouterr().out)

    assert run("--dry-run")[1]["pending"] == 3
    assert run("--commit")[1]["inserted"] == 3
    assert run("--commit")[1]["inserted"] == 0
    assert pi.insert_calls == 1
    assert run("--compare")[1]["matched"] == 3

    # Change the oldest in-scope bar. It is in the earliest session's 255-bar
    # window and has rolled out of both later windows.
    row = rows[0]
    values = json.loads(row[-1], parse_float=Decimal, parse_int=Decimal)
    values[6] += Decimal("0.01")
    rows[0] = (*row[:-1], fragment(row[2], values[1:7], row[3], row[4], None))
    status, compared = run("--compare")
    assert status == 1 and compared["changed"] == 1 and compared["matched"] == 2
    (example,) = compared["examples"]
    assert example["session_date"] == days[0].isoformat()
    assert set(example["fields"]) == {"input_fingerprint"}
    assert pi.insert_calls == 1

    assert run("--commit")[1]["inserted"] == 1
    assert pi.insert_calls == 2 and len(pi.revisions) == 4
    assert run("--compare")[1]["matched"] == 3
    assert pi.bulk_reads == 7 and pi.locks == 3


def test_compare_counts_extra_and_missing():
    windows = input_windows("us", [DAY])
    first, second = plan_rows(
        "us", raw_frame(fixture_rows("us", windows[DAY], CASES["us"][:2])), windows
    )
    result = diff([first], [second])
    assert result["missing"] == result["stored_only"] == 1
    assert [example["status"] for example in result["examples"]] == [
        "missing",
        "stored_only",
    ]
