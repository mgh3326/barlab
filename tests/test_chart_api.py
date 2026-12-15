import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import polars as pl
import pytest

from barlab.patterns import chart_api, cup_handle


class _Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


def _confirmed(time="2026-12-01T00:00:00Z", **overrides):
    return {
        "time": time,
        "status": "confirmed",
        "open": "10",
        "high": "12",
        "low": "9",
        "close": "11",
        "volume": "3",
        "value": "33",
        "source": "test-source",
        "minutes_expected": 60,
        "minutes_present": 60,
        **overrides,
    }


def test_chart_page_maps_response_and_drops_unavailable_slots():
    seen = {}

    def opener(request, timeout):
        seen["url"] = request.full_url
        seen["authorization"] = request.get_header("Authorization")
        seen["timeout"] = timeout
        return _Response(
            {
                "store": "research",
                "bars": [
                    _confirmed(),
                    _confirmed(
                        "2026-12-01T01:00:00Z",
                        status="incomplete",
                        minutes_expected=60,
                        minutes_present=59,
                    ),
                    _confirmed("2026-12-01T02:00:00Z", status="not_collected"),
                    _confirmed("2026-12-01T03:00:00Z", status="no_trade"),
                ],
            }
        )

    frame = chart_api.fetch_page(
        base_url="http://127.0.0.1:8793",
        token="test-token",
        market="crypto",
        venue="upbit",
        symbol="KRW-BTC",
        interval="1h",
        start=datetime(2026, 12, 1, tzinfo=UTC),
        end=datetime(2026, 12, 2, tzinfo=UTC),
        opener=opener,
    )

    query = parse_qs(urlsplit(seen["url"]).query)
    assert urlsplit(seen["url"]).path == "/v1/bars"
    assert query["market"] == ["crypto"]
    assert query["venue"] == ["upbit"]
    assert query["symbol"] == ["KRW-BTC"]
    assert query["interval"] == ["1h"]
    assert seen["authorization"] == "Bearer test-token"
    assert seen["timeout"] == 30
    assert frame.select("symbol", "source", "store").row(0) == (
        "KRW-BTC",
        "test-source",
        "research",
    )
    assert frame["minutes_expected"].to_list() == [60]
    assert frame["minutes_present"].to_list() == [60]


def test_chart_page_reports_503_as_series_unavailable():
    def unavailable(_request, **_kwargs):
        raise HTTPError("http://local/v1/bars", 503, "busy", {}, None)

    with pytest.raises(chart_api.ChartApiUnavailable, match="503"):
        chart_api.fetch_page(
            base_url="http://127.0.0.1:8793",
            token="test-token",
            market="kr",
            venue="KRX",
            symbol="005930",
            interval="4h",
            start=datetime(2026, 12, 1, tzinfo=UTC),
            end=datetime(2026, 12, 2, tzinfo=UTC),
            opener=unavailable,
        )


def test_chart_page_reports_busy_fill_as_series_unavailable():
    with pytest.raises(chart_api.ChartApiUnavailable, match="busy"):
        chart_api.fetch_page(
            base_url="http://127.0.0.1:8793",
            token="test-token",
            market="crypto",
            venue="upbit",
            symbol="KRW-BTC",
            interval="1h",
            start=datetime(2026, 12, 1, tzinfo=UTC),
            end=datetime(2026, 12, 2, tzinfo=UTC),
            opener=lambda *_args, **_kwargs: _Response(
                {"fill": {"state": "busy"}, "bars": []}
            ),
        )


def test_top_n_uses_latest_twenty_daily_values():
    start = datetime(2026, 11, 1, tzinfo=UTC)
    rows = []
    for symbol, value in (("LOW", 10), ("HIGH", 20), ("TIE-B", 15), ("TIE-A", 15)):
        for offset in range(20):
            rows.append(
                {
                    "symbol": symbol,
                    "time": start + timedelta(days=offset),
                    "value": float(value),
                }
            )
    # A larger old value must not affect the latest-20 average.
    rows.append({"symbol": "LOW", "time": start - timedelta(days=1), "value": 9999.0})
    assert cup_handle._top_value_symbols(pl.DataFrame(rows), 3) == [
        "HIGH",
        "TIE-A",
        "TIE-B",
    ]


def test_pattern_loader_limits_concurrency_and_skips_busy_symbols(monkeypatch):
    start = datetime(2026, 11, 1, tzinfo=UTC)
    daily = pl.DataFrame(
        [
            {"symbol": symbol, "time": start + timedelta(days=i), "value": 1.0}
            for symbol in ("A", "B", "C", "D", "E")
            for i in range(20)
        ]
    )
    active = 0
    maximum = 0
    called = []

    async def daily_loader(market, timeframe, since):
        assert (market, timeframe, since) == ("upbit", "1d", None)
        return daily

    async def fake_load_bars(**kwargs):
        nonlocal active, maximum
        assert (kwargs["market"], kwargs["venue"], kwargs["interval"]) == (
            "crypto",
            "upbit",
            "4h",
        )
        called.append(kwargs["symbol"])
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0.01)
        active -= 1
        if kwargs["symbol"] == "E":
            raise chart_api.ChartApiUnavailable("busy")
        return pl.DataFrame(
            [
                {
                    "symbol": kwargs["symbol"],
                    "time": start,
                    "open": 1.0,
                    "high": 2.0,
                    "low": 0.5,
                    "close": 1.5,
                    "volume": 2.0,
                    "value": 3.0,
                }
            ]
        )

    monkeypatch.setattr(chart_api, "load_bars", fake_load_bars)
    frame = asyncio.run(
        cup_handle.load_pattern_bars(
            "upbit", "4h", date(2026, 11, 20), top_n=5, daily_loader=daily_loader
        )
    )

    assert sorted(called) == ["A", "B", "C", "D", "E"]
    assert maximum <= 4
    assert set(frame["symbol"].to_list()) == {"A", "B", "C", "D"}


def test_intraday_pattern_loader_requires_symbol_selection():
    with pytest.raises(ValueError, match="--symbols 또는 --top-n"):
        asyncio.run(cup_handle.load_pattern_bars("upbit", "4h", None))


def test_intraday_cli_parser_accepts_comma_separated_symbols():
    args = cup_handle._parser().parse_args(
        ["--market", "upbit", "--timeframe", "4h", "--symbols", "KRW-BTC, KRW-ETH"]
    )
    assert args.symbols == ("KRW-BTC", "KRW-ETH")
    assert args.top_n is None
