"""PIT publications against Auto Trader's afae3b151 reference functions."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from barlab.kr_screener import cli, inputs, store
from barlab.kr_screener.catalog import PRESETS
from barlab.kr_screener.compare import diff_publication
from barlab.kr_screener.evaluation import evaluate
from barlab.kr_screener.technicals import technical_metrics
from barlab.krx_calendar import trading_sessions_in_range
from barlab.session import KST

DAY = date(2026, 12, 14)
CUTOFF = datetime(2026, 12, 14, 23, 45, tzinfo=UTC)
KNOWN = CUTOFF - timedelta(minutes=8)
OLDER = CUTOFF - timedelta(days=2)
PREVIOUS = date(2026, 12, 11)
PARITY_PRESETS = (
    "low_per_high_roe",
    "high_dividend",
    "growth_stocks",
    "momentum_large_cap",
    "grade_garp",
    "grade_quality_value",
    "toss_2",
    "toss_4",
    "toss_10",
    "toss_12",
    "toss_18",
)
FIXTURE = Path(__file__).with_name("fixtures") / "kr_screener_at_afae3b151.json"


def source_rows(source, *, symbols=None, evidence=True, size=9):
    """Deterministic SQL-result fixtures. Bar rows describe the restored version."""
    symbols = (
        range(1, size + 1) if symbols is None else [int(symbol) for symbol in symbols]
    )
    if source == "_OFFICIAL_COMPLETENESS":
        return [{"market": "kospi", "known_at": KNOWN}] + (
            [{"market": "kosdaq", "known_at": KNOWN}] if evidence else []
        )

    rows = []
    for number in symbols:
        symbol = f"{number:06}"
        score = min(number, 5)
        row = {"symbol": symbol, "known_at": KNOWN}
        if source == "_UNIVERSE":
            rows.append(
                {
                    **row,
                    "exchange": "KOSPI" if number <= 6 else "KOSDAQ",
                    "sector": "전기전자"
                    if number <= 6
                    else "금융"
                    if number < 9
                    else None,
                    "sector_known_at": OLDER,
                }
            )
        elif source == "_OFFICIAL":
            rows.append(
                {
                    **row,
                    "price": Decimal("620.00"),
                    "market_cap": Decimal("3000000000000.00") - max(3, score) * 100,
                    "shares": Decimal("1200000"),
                    "amount": Decimal("110.0"),
                    "volume": Decimal("17"),
                }
            )
        elif source == "_VALUATION":
            rows.append(
                {
                    **row,
                    "per": Decimal("6.00") - score if number != 7 else Decimal("10.0"),
                    "pbr": Decimal("0.25") * score if number != 8 else None,
                    "roe": Decimal("16.000") + score if number != 9 else None,
                    "dividend_yield": Decimal("0.0110") * score,
                }
            )
        elif source == "_BARS":
            sessions = trading_sessions_in_range(DAY - timedelta(days=450), DAY)[-253:]
            for index, day in enumerate(sessions):
                close = (
                    Decimal("101.50")
                    + index * score
                    + (index % 9 if index < 245 else 0)
                )
                written_at = (
                    datetime.combine(day + timedelta(days=1), time(8), KST).astimezone(
                        UTC
                    )
                    if number != 8 or index != 250
                    else CUTOFF
                )
                rows.append(
                    {
                        "symbol": symbol,
                        "session_date": day,
                        "close": close,
                        "high": close + 1,
                        "low": close - 1,
                        "volume": Decimal("200.0") + index,
                        "written_at": written_at,
                        "first_received_at": written_at - timedelta(minutes=5),
                    }
                )
        elif source == "_FLOW":
            for day, bump in ((DAY, score), (PREVIOUS, 0)):
                rows.append(
                    {
                        **row,
                        "snapshot_date": day,
                        "flow_day": DAY,
                        "close": Decimal("620.00"),
                        "foreign_net": 28 + bump,
                        "institution_net": 34 + bump,
                        "individual_net": -62 - 2 * bump,
                    }
                )
        elif source == "_TECHNICAL_RATING":
            rows.append({**row, "rating_all": Decimal("0.200")})
        elif source == "_FINANCIALS":
            for year in (2023, 2024, 2025):
                base = Decimal("1200000000.00") + (year - 2023) * score * 100000000
                rows.append(
                    {
                        **row,
                        "period_type": "annual",
                        "period_end_date": date(year, 12, 31),
                        "revenue": base,
                        "gross_profit": base / 2,
                        "net_income": base / 4,
                        "dividend_per_share": Decimal(100),
                        "raw_payload": {
                            "income_statement": [
                                {
                                    "sj_div": "IS",
                                    "account_id": "ifrs-full_BasicEarningsLossPerShare",
                                    "thstrm_amount": str(
                                        100 + (year - 2023) * score * 35
                                    ),
                                },
                                {
                                    "sj_div": "IS",
                                    "account_id": "dart_OperatingIncomeLoss",
                                    "thstrm_amount": str(base * score / 10),
                                },
                            ]
                        },
                    }
                )
        elif source in {"_FNGUIDE", "_FNGUIDE_FINANCE", "_FNGUIDE_ROE"}:
            for year in (2024, 2025):
                base = Decimal("12000000000") + (year - 2024) * score * 1000000000
                for category, name, value in (
                    ("income", "매출액(수익)", base),
                    ("income", "매출총이익", base * score / 10),
                    ("income", "영업이익", base * score / 20),
                    ("income", "(지배주주지분)당기순이익", base / 5),
                    ("income", "당기순이익", base / 5),
                    ("balance", "자산총계", base * 2),
                    ("balance", "지배주주지분", base / 2),
                    ("balance", "자본총계", base / 2),
                    ("balance", "부채총계", base / score),
                    ("balance", "유동자산", base * score),
                    ("balance", "유동부채", base / 2),
                    ("valuation_index", "당기순이익(지배)", base / 5),
                    ("valuation_index", "자본총계(지배)", base / 2),
                ):
                    if source == "_FNGUIDE_ROE" and category != "valuation_index":
                        continue
                    if source == "_FNGUIDE_FINANCE" and category == "valuation_index":
                        continue
                    if source == "_FNGUIDE" and name in {"당기순이익", "자본총계"}:
                        continue
                    rows.append(
                        {
                            **row,
                            "category": category,
                            "account_name": name,
                            "account_group": "IFRS(연결)",
                            "period_end": date(year, 12, 31),
                            "period_scope": "annual",
                            "value": value,
                        }
                    )
        else:
            raise AssertionError(source)
    return rows


_QUERIES = {
    getattr(inputs, name): name
    for name in (
        "_UNIVERSE",
        "_OFFICIAL_COMPLETENESS",
        "_OFFICIAL",
        "_VALUATION",
        "_BARS",
        "_TECHNICAL_RATING",
        "_FLOW",
        "_FINANCIALS",
        "_FNGUIDE",
        "_FNGUIDE_FINANCE",
        "_FNGUIDE_ROE",
    )
}


class Reader:
    def __init__(self, *, changed=False, evidence=True, stored=None, size=9):
        self.changed = changed
        self.evidence = evidence
        self.stored = stored or {}
        self.size = size
        self.cutoffs = []

    async def execute(self, statement):
        assert statement == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"

    async def fetchval(self, statement, cutoff):
        assert statement == inputs._UNIVERSE_CHANGED
        self.cutoffs.append(cutoff)
        return self.changed

    async def fetchrow(self, statement, *args):
        metadata = {}
        if statement == store._LATEST_RUN:
            assert args[1] == DAY
            publication = self.stored.get(args[0])
            metadata = {"preset_scope": sorted(args[2]), "computed_at": CUTOFF}
        else:
            assert statement == store._LATEST_GRADE_RUN
            assert args[0] == DAY
            publication = self.stored.get("grades")
        if publication is None:
            return None
        return {
            **{key: value for key, value in publication.items() if key != "rows"},
            **metadata,
            "id": args[0] if statement == store._LATEST_RUN else "grades",
            "cutoff": datetime.fromisoformat(publication["cutoff"]),
            "session_date": DAY,
            **{
                key: store.dumps(publication[key])
                for key in store._RUN_JSON
                if key in publication
            },
        }

    async def fetch(self, statement, *args):
        if statement in (store._RUN_ROWS, store._GRADE_ROWS):
            return [
                {
                    key: store.dumps(value)
                    if key in (*store._GRADE_ROW_JSON, "metric_values")
                    else value
                    for key, value in row.items()
                }
                for row in self.stored[args[0]]["rows"]
            ]
        name = _QUERIES[statement]
        if name == "_BARS":
            batch = args[3]
            assert len(batch) <= 128
            return [
                (
                    row["symbol"],
                    datetime.combine(row["session_date"], time.min, KST),
                    None,
                    row["high"],
                    row["low"],
                    row["close"],
                    row["volume"],
                    row["first_received_at"],
                    row["written_at"],
                )
                for row in source_rows(name, symbols=batch)
            ]
        assert args[0] == DAY
        symbols = args[2] if len(args) > 2 else None
        rows = source_rows(
            name, evidence=self.evidence, symbols=symbols, size=self.size
        )
        if name == "_FINANCIALS":
            return [
                {**row, "raw_payload": store.dumps(row["raw_payload"])} for row in rows
            ]
        if name == "_FLOW":
            assert args[4] == PREVIOUS
        return rows


class ScreenerScaleBarsReader(Reader):
    async def fetch(self, statement, *args):
        if statement == inputs._UNIVERSE:
            return source_rows("_UNIVERSE", symbols=[218410, 5990])
        rows = await super().fetch(statement, *args)
        if statement == inputs._OFFICIAL:
            assert "close_price::text AS price" in statement
            return [
                {
                    **row,
                    "price": "73200" if row["symbol"] == "218410" else "109000",
                }
                for row in rows
            ]
        if statement == inputs._BARS:
            assert "END)::text AS close" in statement
            sessions = trading_sessions_in_range(DAY - timedelta(days=450), DAY)[-253:]
            scales = {
                "218410": {
                    DAY: "73200",
                    PREVIOUS: "70700",
                    date(2026, 12, 10): "67600",
                    sessions[-51]: "60000",
                },
                "005990": {
                    DAY: "109000",
                    sessions[-21]: "100000",
                },
            }
            return [
                (
                    (
                        *row[:5],
                        scales[row[0]].get(row[1].date(), row[5]),
                        *row[6:],
                    )
                    if row[0] in scales
                    else row
                )
                for row in rows
            ]
        return rows


class Writer:
    def __init__(self, *, reject_children=False, reject_preset=None):
        self.transactions = []
        self.closed = False
        self.pending = None
        self.reject_children = reject_children
        self.reject_preset = reject_preset

    @asynccontextmanager
    async def transaction(self):
        outer = self.pending is None
        if outer:
            self.pending = []
        start = len(self.pending)
        try:
            yield
            if outer:
                self.transactions.append(self.pending)
        except Exception:
            del self.pending[start:]
            raise
        finally:
            if outer:
                self.pending = None

    async def execute(self, statement, *args):
        assert statement in (store._INSERT_RUN, store._INSERT_GRADE_RUN)
        assert self.pending is not None
        if statement == store._INSERT_RUN and args[1] == self.reject_preset:
            raise RuntimeError("preset publication failed")
        self.pending.append((statement, args))

    async def executemany(self, statement, args):
        assert statement in (store._INSERT_ROWS, store._INSERT_GRADE_ROWS)
        assert self.pending
        assert all(row[0] == self.pending[-1][1][0] for row in args)
        if self.reject_children:
            raise RuntimeError("child insert failed")
        self.pending.append((statement, args))

    async def close(self):
        self.closed = True


@pytest.fixture
def golden():
    return json.loads(FIXTURE.read_text())


def _wire(monkeypatch, reader, writer=None):
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return (CUTOFF + timedelta(days=2)).astimezone(tz)

    @asynccontextmanager
    async def read():
        yield reader

    async def connect_writer():
        assert writer is not None, "write connection opened for a read or refused run"
        return writer

    monkeypatch.setattr(cli, "pi_read_transaction", read)
    monkeypatch.setattr(cli, "connect_writer", connect_writer)
    monkeypatch.setattr(cli, "datetime", Clock)


def test_preset_publication_parity(golden):
    assert len(PRESETS) == 29
    session = asyncio.run(
        inputs.load_inputs(Reader(), DAY, CUTOFF, tuple(PRESETS.values()))
    )
    assert session.unavailable_reason is None
    actual = {
        key: store.run_payload(session, evaluate(PRESETS[key], session.universe))
        for key in PARITY_PRESETS
    }
    assert json.loads(store.dumps(actual)) == golden["runs"]


@pytest.mark.parametrize(
    ("periods", "latest", "base", "expected"),
    [
        (50, "122.0000000", "100.00", "0.22000"),
        (20, "109.0000000", "100.00", "0.09000"),
        (50, "122.00", "100.00", "0.22"),
    ],
)
def test_relative_strength_preserves_decimal_scale(periods, latest, base, expected):
    trail = [
        (Decimal(latest if index == periods else base), None, None, None)
        for index in range(periods + 1)
    ]

    actual = technical_metrics(trail, {f"rs_{periods}"})[f"rs_{periods}"]

    assert str(actual) == expected


def test_one_day_return_uses_reference_decimal_scale():
    trail = [
        (Decimal("100.00"), None, None, None),
        (Decimal("122.00"), None, None, None),
    ]

    actual = technical_metrics(trail, {"ret_1d"})["ret_1d"]

    assert str(actual) == "22.00"


def test_input_loader_matches_screener_numeric_scale():
    session = asyncio.run(
        inputs.load_inputs(
            ScreenerScaleBarsReader(),
            DAY,
            CUTOFF,
            (PRESETS["momentum_large_cap"], PRESETS["frgn_buying_momentum"]),
        )
    )

    assert str(session.universe["218410"]["rs_50"]) == "0.22000"
    assert str(session.universe["005990"]["rs_20"]) == "0.09000"


def test_grade_publication_parity(golden):
    session = asyncio.run(inputs.load_inputs(Reader(), DAY, CUTOFF, (), grades=True))
    assert session.unavailable_reason is None
    assert json.loads(store.dumps(store.grade_payload(session))) == golden["grades"]


@pytest.mark.parametrize("changed,evidence", [(True, True), (False, False)])
def test_refusal_matches_at_and_never_opens_writer(
    monkeypatch, capsys, golden, changed, evidence
):
    reader = Reader(changed=changed, evidence=evidence)
    preset = PRESETS["low_per_high_roe"]
    session = asyncio.run(inputs.load_inputs(reader, DAY, CUTOFF, (preset,)))
    result = evaluate(
        preset, session.universe, unavailable_reason=session.unavailable_reason
    )
    expected = golden["refusals"][session.unavailable_reason]
    assert json.loads(store.dumps(result.summary())) == expected["summary"]
    assert session.basis == expected["input_basis"]
    _wire(monkeypatch, reader)
    assert (
        cli.main(
            [
                "run",
                "--preset",
                preset.id,
                "--date",
                str(DAY),
                "--cutoff",
                CUTOFF.isoformat(),
                "--commit",
            ]
        )
        == 2
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["unavailable_reason"] == session.unavailable_reason
    assert payload["runs"] == [{**expected["summary"], "top10": []}]
    with pytest.raises(ValueError):
        asyncio.run(store.persist(Writer(), session, result, computed_at=CUTOFF))


def test_compare_reads_latest_cutoff_and_reports_exact_text(
    monkeypatch, capsys, golden
):
    reader = Reader(stored={**golden["runs"], "grades": golden["grades"]})
    _wire(monkeypatch, reader)
    assert cli.main(["run", "--all", "--date", str(DAY), "--compare"]) == 1
    compared = json.loads(capsys.readouterr().out)["runs"]
    assert all(compared[key]["match"] for key in PARITY_PRESETS)
    assert compared["cash_rich"]["reason"] == "no_stored_run"
    assert CUTOFF in reader.cutoffs
    assert (
        cli.main(
            ["run", "--preset", "low_per_high_roe", "--date", str(DAY), "--compare"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["runs"]["low_per_high_roe"]["match"]
    assert cli.main(["grades", "--date", str(DAY), "--compare"]) == 0
    assert json.loads(capsys.readouterr().out)["matched"] == 9

    reader.stored["low_per_high_roe"]["rows"][0]["metric_values"]["per"] = "3.0000"
    assert cli.main(["run", "--all", "--date", str(DAY), "--compare"]) == 1
    changed = json.loads(capsys.readouterr().out)["runs"]["low_per_high_roe"]
    assert changed["differing"]
    assert changed["header"] == {}


@pytest.mark.parametrize(
    ("computed", "stored", "match"),
    [
        ("0.22", "0.22000", True),
        ("100", "100.0000", True),
        ("0.22", "0.23", False),
        (True, "true", False),
        (None, "0", False),
    ],
)
def test_compare_compares_decimal_metric_values_by_value(computed, stored, match):
    result = diff_publication(
        {"rows": [{"symbol": "x", "metric_values": {"metric": computed}}]},
        {
            "id": "stored",
            "rows": [{"symbol": "x", "metric_values": {"metric": stored}}],
        },
    )

    assert result["match"] is match
    if not match:
        assert result["differing"]["x"]["metric_values"] == {
            "computed": {"metric": computed},
            "stored": {"metric": stored},
        }


def test_publish_one_insert_transaction_per_batch(monkeypatch, capsys, golden):
    writer = Writer()
    _wire(monkeypatch, Reader(), writer)
    args = ["--date", str(DAY), "--cutoff", CUTOFF.isoformat(), "--commit"]
    assert cli.main(["run", "--all", *args]) == 0
    assert len(writer.transactions) == 1
    assert writer.closed
    assert json.loads(capsys.readouterr().out)["mode"] == "committed"
    assert all(
        statement.lstrip().startswith("INSERT")
        for tx in writer.transactions
        for statement, _ in tx
    )
    parents = {
        params[1]: params
        for statement, params in writer.transactions[0]
        if statement == store._INSERT_RUN
    }
    children = {
        rows[0][0]: rows
        for statement, rows in writer.transactions[0]
        if statement == store._INSERT_ROWS
    }
    assert len(parents) == 29
    for preset, expected in golden["runs"].items():
        header = parents[preset]
        assert header[2:4] == (expected["version"], DAY)
        assert json.loads(header[6]) == expected["input_basis"]
        assert header[7:11] == tuple(
            expected[key]
            for key in ("status", "checked", "passed", "undeterminable_symbols")
        )
        assert [json.loads(arg) for arg in header[11:]] == [
            expected[key] for key in ("undeterminable", "missing_metrics", "caveats")
        ]
        rows = children.get(header[0], [])
        assert [
            {"symbol": symbol, "rank": rank, "metric_values": json.loads(metrics)}
            for _, symbol, rank, metrics in rows
        ] == expected["rows"]

    assert cli.main(["grades", *args]) == 0
    tx = writer.transactions[-1]
    assert [part[0] for part in tx] == [
        store._INSERT_GRADE_RUN,
        store._INSERT_GRADE_ROWS,
    ]
    assert [
        {
            "symbol": symbol,
            "ordinal": ordinal,
            "sector": sector,
            **dict(zip(store._GRADE_ROW_JSON, map(json.loads, fields), strict=True)),
        }
        for _, symbol, ordinal, sector, *fields in tx[-1][1]
    ] == golden["grades"]["rows"]


def test_child_failure_rolls_back_parent():
    writer = Writer(reject_children=True)
    preset = PRESETS["low_per_high_roe"]
    session = asyncio.run(inputs.load_inputs(Reader(), DAY, CUTOFF, (preset,)))
    result = evaluate(preset, session.universe)
    with pytest.raises(RuntimeError, match="child insert failed"):
        asyncio.run(store.persist(writer, session, result, computed_at=CUTOFF))
    assert writer.transactions == []


def test_failed_batch_publishes_no_preset(monkeypatch, capsys):
    writer = Writer(reject_preset="high_dividend")
    _wire(monkeypatch, Reader(), writer)
    code = cli.main(
        [
            "run",
            "--all",
            "--date",
            str(DAY),
            "--cutoff",
            CUTOFF.isoformat(),
            "--commit",
        ]
    )
    assert code == 2
    output = capsys.readouterr()
    assert "preset publication failed" in output.err and not output.out
    assert writer.closed
    assert writer.transactions == []
