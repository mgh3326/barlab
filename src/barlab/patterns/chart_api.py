"""Read pattern bars through fillwire's authenticated chart API."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

import polars as pl

CHART_API_URL_ENV = "FILLWIRE_CHART_API_URL"
CHART_API_TOKEN_ENV = "FILLWIRE_CHART_API_TOKEN"
_INTERVAL = {
    "1m": timedelta(minutes=1),
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
}
_PAGE_INPUT_MINUTES = 1440
_MISSING_STATUSES = {"not_collected", "incomplete", "no_trade"}
_KNOWN_STATUSES = _MISSING_STATUSES | {"confirmed", "forming"}


class ChartApiUnavailable(RuntimeError):
    """A chart series is temporarily unavailable (503 or busy)."""


logger = logging.getLogger(__name__)


def _endpoint(base_url: str) -> str:
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{CHART_API_URL_ENV} must be an http(s) URL")
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path.rstrip("/") + "/v1/bars", "", "")
    )


def _json_request(
    endpoint: str,
    token: str,
    params: Mapping[str, str],
    *,
    opener: Callable[..., Any] = urlopen,
) -> Mapping[str, Any]:
    request = Request(
        f"{endpoint}?{urlencode(params)}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    try:
        with opener(request, timeout=30) as response:
            payload = json.loads(response.read())
    except HTTPError as exc:
        if exc.code == 503:
            raise ChartApiUnavailable("chart-api series unavailable (503)") from None
        raise RuntimeError(f"chart-api returned HTTP {exc.code}") from None
    except (URLError, TimeoutError, OSError):
        raise ConnectionError("chart-api request failed") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise RuntimeError("chart-api returned invalid JSON") from None
    if not isinstance(payload, Mapping):
        raise RuntimeError("chart-api response is not an object")
    if payload.get("error") == "busy" and not isinstance(payload.get("bars"), list):
        raise ChartApiUnavailable("chart-api series busy")
    if not isinstance(payload.get("bars"), list):
        raise RuntimeError("chart-api response has no bars array")
    return payload


def _as_utc(value: str | datetime) -> datetime:
    parsed = (
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        if isinstance(value, str)
        else value
    )
    if parsed.tzinfo is None:
        raise ValueError("chart-api timestamp must include a timezone")
    return parsed.astimezone(UTC)


def _bar_row(
    bar: Mapping[str, Any], store: str | None, symbol: str
) -> dict[str, Any] | None:
    status = bar.get("status")
    if status not in _KNOWN_STATUSES:
        raise RuntimeError(f"chart-api returned unknown bar status: {status}")
    if status in _MISSING_STATUSES:
        return None
    return {
        "symbol": str(bar["symbol"]) if bar.get("symbol") is not None else symbol,
        "time": _as_utc(bar["time"]),
        "open": float(bar["open"]),
        "high": float(bar["high"]),
        "low": float(bar["low"]),
        "close": float(bar["close"]),
        "volume": float(bar["volume"]),
        "value": float(bar["value"]) if bar.get("value") is not None else None,
        "source": bar.get("source"),
        "status": status,
        "minutes_expected": bar.get("minutes_expected"),
        "minutes_present": bar.get("minutes_present"),
        "store": bar.get("store", store),
    }


def fetch_page(
    *,
    base_url: str,
    token: str,
    market: str,
    venue: str,
    symbol: str,
    interval: str,
    start: datetime,
    end: datetime,
    opener: Callable[..., Any] = urlopen,
) -> pl.DataFrame:
    """Fetch one bounded page and remove unavailable or incomplete slots."""
    if interval not in _INTERVAL:
        raise ValueError(f"unsupported chart interval: {interval}")
    endpoint = _endpoint(base_url)
    payload = _json_request(
        endpoint,
        token,
        {
            "market": market,
            "venue": venue,
            "symbol": symbol,
            "interval": interval,
            "from": start.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "to": end.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        },
        opener=opener,
    )
    fill = payload.get("fill")
    if (isinstance(fill, Mapping) and fill.get("state") == "busy") or payload.get(
        "error"
    ) == "busy":
        missing_from = fill.get("span_from") if isinstance(fill, Mapping) else None
        missing_until = fill.get("span_until") if isinstance(fill, Mapping) else None
        logger.warning(
            "종목 %s chart-api busy: 구간 %s–%s의 미수집 분봉이 있을 수 있습니다",
            symbol,
            missing_from or start.isoformat(),
            missing_until or end.isoformat(),
        )
    rows = [
        row
        for bar in payload["bars"]
        if isinstance(bar, Mapping)
        if (row := _bar_row(bar, payload.get("store"), symbol)) is not None
    ]
    if not rows:
        return _empty_frame()
    return pl.DataFrame(rows).sort("time")


def _empty_frame() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "symbol": pl.String,
            "time": pl.Datetime("us", "UTC"),
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
            "value": pl.Float64,
            "source": pl.String,
            "status": pl.String,
            "minutes_expected": pl.Int64,
            "minutes_present": pl.Int64,
            "store": pl.String,
        }
    )


def _default_start(market: str, interval: str, now: datetime) -> datetime:
    # Pattern history starts at the earliest supported calendar date.  The
    # provider is paged in bounded requests, so this does not impose a fixed
    # lookback on existing CLI calls that omit --since.
    return datetime(2000, 1, 1, tzinfo=UTC)


async def load_bars(
    *,
    market: str,
    venue: str,
    symbol: str,
    interval: str,
    since: date | None,
    base_url: str | None = None,
    token: str | None = None,
    now: datetime | None = None,
    opener: Callable[..., Any] = urlopen,
) -> pl.DataFrame:
    """Page a single chart series in bounded intervals using worker threads."""
    if interval not in _INTERVAL:
        raise ValueError(f"unsupported chart interval: {interval}")
    base_url = base_url if base_url is not None else os.environ.get(CHART_API_URL_ENV)
    token = token if token is not None else os.environ.get(CHART_API_TOKEN_ENV)
    if not base_url:
        raise RuntimeError(f"{CHART_API_URL_ENV} is not set")
    if not token:
        raise RuntimeError(f"{CHART_API_TOKEN_ENV} is not set")
    now = (now or datetime.now(UTC)).astimezone(UTC)
    start = (
        datetime.combine(since, time.min, UTC)
        if since
        else _default_start(market, interval, now)
    )
    frames = []
    while start < now:
        end = min(
            start + timedelta(minutes=_PAGE_INPUT_MINUTES),
            now,
        )
        try:
            page = await asyncio.to_thread(
                fetch_page,
                base_url=base_url,
                token=token,
                market=market,
                venue=venue,
                symbol=symbol,
                interval=interval,
                start=start,
                end=end,
                opener=opener,
            )
        except ChartApiUnavailable as exc:
            logger.warning(
                "종목 %s chart-api 구간 %s–%s를 결측 처리합니다: %s",
                symbol,
                start.isoformat(),
                end.isoformat(),
                exc,
            )
        else:
            frames.append(page)
        start = end
    frames = [frame for frame in frames if not frame.is_empty()]
    return (
        pl.concat(frames).unique(subset=["symbol", "time"], keep="last").sort("time")
        if frames
        else _empty_frame()
    )
