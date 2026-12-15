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


def test_chart_page_busy_fill_keeps_confirmed_bars_and_warns(caplog):
    start = datetime(2026, 12, 1, tzinfo=UTC)
    with caplog.at_level("WARNING"):
        frame = chart_api.fetch_page(
            base_url="http://127.0.0.1:8793",
            token="test-token",
            market="crypto",
            venue="upbit",
            symbol="KRW-BTC",
            interval="1h",
            start=start,
            end=start + timedelta(days=1),
            opener=lambda *_args, **_kwargs: _Response(
                {
                    "fill": {"state": "busy"},
                    "store": "research",
                    "bars": [_confirmed()],
                }
            ),
        )
    assert frame.height == 1
    assert "busy" in caplog.text


def test_busy_later_page_keeps_confirmed_bars_from_both_pages(caplog):
    start = datetime(2026, 12, 1, tzinfo=UTC)
    requested = 0

    def opener(_request, **_kwargs):
        nonlocal requested
        requested += 1
        if requested == 1:
            return _Response({"bars": [_confirmed()]})
        return _Response(
            {
                "fill": {"state": "busy"},
                "bars": [_confirmed("2026-12-02T00:00:00Z")],
            }
        )

    with caplog.at_level("WARNING"):
        frame = asyncio.run(
            chart_api.load_bars(
                market="crypto",
                venue="upbit",
                symbol="KRW-BTC",
                interval="1h",
                since=start.date(),
                base_url="http://127.0.0.1:8793",
                token="test-token",
                now=start + timedelta(hours=48),
                opener=opener,
            )
        )

    assert requested == 2
    assert frame["time"].to_list() == [
        start,
        start + timedelta(days=1),
    ]
    assert "busy" in caplog.text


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
            for symbol in ("KRW-A", "KRW-B", "KRW-C", "KRW-D", "KRW-E")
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
        if kwargs["symbol"] == "KRW-E":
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

    assert sorted(called) == ["KRW-A", "KRW-B", "KRW-C", "KRW-D", "KRW-E"]
    assert maximum <= 4
    assert set(frame["symbol"].to_list()) == {"KRW-A", "KRW-B", "KRW-C", "KRW-D"}


def test_intraday_pattern_loader_requires_symbol_selection():
    with pytest.raises(ValueError, match="--symbols 또는 --top-n"):
        asyncio.run(cup_handle.load_pattern_bars("upbit", "4h", None))


def test_intraday_cli_parser_accepts_comma_separated_symbols():
    args = cup_handle._parser().parse_args(
        ["--market", "upbit", "--timeframe", "4h", "--symbols", "KRW-BTC, KRW-ETH"]
    )
    assert args.symbols == ("KRW-BTC", "KRW-ETH")
    assert args.top_n is None


@pytest.mark.parametrize("interval", ["1h", "4h"])
def test_api_pagination_uses_1440_input_minute_budget(interval):
    start = datetime(2026, 12, 1, tzinfo=UTC)
    end = start + timedelta(hours=48)
    requested = []

    def opener(request, **_kwargs):
        requested.append(parse_qs(urlsplit(request.full_url).query))
        return _Response({"bars": []})

    frame = asyncio.run(
        chart_api.load_bars(
            market="crypto",
            venue="upbit",
            symbol="KRW-BTC",
            interval=interval,
            since=start.date(),
            base_url="http://127.0.0.1:8793",
            token="test-token",
            now=end,
            opener=opener,
        )
    )

    assert frame.is_empty()
    assert len(requested) == 2
    for query in requested:
        from_time = datetime.fromisoformat(query["from"][0].replace("Z", "+00:00"))
        to_time = datetime.fromisoformat(query["to"][0].replace("Z", "+00:00"))
        assert (to_time - from_time) <= timedelta(minutes=1440)


def test_us_symbol_uses_listing_exchange_from_daily_bars(monkeypatch):
    start = datetime(2026, 11, 1, tzinfo=UTC)
    daily = pl.DataFrame(
        [
            {
                "symbol": "AAPL",
                "venue": "NYSE",
                "time": start + timedelta(days=i),
                "value": 100.0,
            }
            for i in range(20)
        ]
    )
    requested = []

    async def daily_loader(market, timeframe, since):
        assert (market, timeframe, since) == ("us", "1d", None)
        return daily

    async def fake_load_bars(**kwargs):
        requested.append(kwargs)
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
            "us",
            "1h",
            date(2026, 11, 20),
            symbols=("AAPL",),
            daily_loader=daily_loader,
        )
    )

    assert frame.height == 1
    assert requested[0]["market"] == "us"
    assert requested[0]["venue"] == "NYSE"


def test_us_top_n_keeps_listing_exchange_with_ranked_symbol(monkeypatch):
    start = datetime(2026, 11, 1, tzinfo=UTC)
    daily = pl.DataFrame(
        [
            {
                "symbol": symbol,
                "venue": venue,
                "time": start + timedelta(days=i),
                "value": value,
            }
            for symbol, venue, value in (
                ("AAPL", "NYSE", 200.0),
                ("MSFT", "NASD", 100.0),
            )
            for i in range(20)
        ]
    )
    requested = []

    async def daily_loader(_market, _timeframe, _since):
        return daily

    async def fake_load_bars(**kwargs):
        requested.append(kwargs)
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
            "us", "1h", None, top_n=1, daily_loader=daily_loader
        )
    )

    assert frame["symbol"].to_list() == ["AAPL"]
    assert [(request["symbol"], request["venue"]) for request in requested] == [
        ("AAPL", "NYSE")
    ]


def test_upbit_top_n_filters_to_krw_before_ranking(monkeypatch):
    start = datetime(2026, 11, 1, tzinfo=UTC)
    daily = pl.DataFrame(
        [
            {
                "symbol": symbol,
                "time": start + timedelta(days=i),
                "value": value,
            }
            for symbol, value in (("KRW-BTC", 10.0), ("USDT-BTC", 1_000.0))
            for i in range(20)
        ]
    )
    requested = []

    async def daily_loader(_market, _timeframe, _since):
        return daily

    async def fake_load_bars(**kwargs):
        requested.append(kwargs)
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
            "upbit", "4h", None, top_n=1, daily_loader=daily_loader
        )
    )

    assert frame["symbol"].to_list() == ["KRW-BTC"]
    assert [request["symbol"] for request in requested] == ["KRW-BTC"]
