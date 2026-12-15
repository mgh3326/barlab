"""Plan changed indicator rows from one bulk set of candles and KRX evidence."""

from __future__ import annotations

import json
from bisect import bisect_left
from collections.abc import Iterator, Set
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from itertools import groupby
from typing import Any

import polars as pl

from barlab.signals import rules
from barlab.signals.pipeline import assemble_universe, bars_frame, official_frame
from barlab.technical_rating.sessions import regular_session_close

from .metrics import PRICE_FIELDS, History
from .sessions import ZONE, Market

DEFINITION_VERSION = 2
KEY = (
    "market",
    "symbol",
    "venue",
    "session_date",
    "definition_version",
    "input_fingerprint",
)
IDENTITY = KEY[:-1]
BarKey = tuple[str, str, str, date, int, str]
Row = dict[str, Any]
BAR_SCHEMA = {
    "symbol": pl.String,
    "venue": pl.String,
    "time": pl.Datetime(time_zone="UTC"),
    "ingested_at": pl.Datetime(time_zone="UTC"),
    "first_received_at": pl.Datetime(time_zone="UTC"),
    "fragment": pl.Binary,
}


def prepare_bars(
    raw: pl.DataFrame, market: Market, windows: dict[date, tuple[date, ...]]
) -> pl.DataFrame:
    sessions = sorted({day for days in windows.values() for day in days})
    # AT keeps the latest timestamp for each exchange-local date. An off-calendar
    # row cannot anchor a result or participate in its fingerprint.
    return (
        raw.with_columns(
            pl.col("time").dt.convert_time_zone(ZONE[market]).dt.date().alias("session")
        )
        .filter(pl.col("session").is_in(sessions))
        .sort("symbol", "venue", "time")
        .unique(subset=["symbol", "venue", "session"], keep="last", maintain_order=True)
    )


def _history(
    market: Market, symbol: str, bars: list[tuple], us_closes: dict
) -> History:
    days = []
    invalid = set()
    prices = {field: [] for field in PRICE_FIELDS}
    kr_bars, kr_official, us_bars = [], [], {}
    for _, _, time, ingested, received, fragment, day in bars:
        # The fragment contains PostgreSQL numeric lexemes. Decimal preserves
        # their scale and precision, including the raw values used for RSI/ATR.
        payload = json.loads(fragment, parse_float=Decimal, parse_int=Decimal)
        numbers = [Decimal(value) for value in payload[1:7]]
        evidence = payload[-1]
        official = None
        if evidence is not None:
            official = [
                Decimal(evidence[field]) if evidence[field] is not None else None
                for field in (
                    "open_price",
                    "high_price",
                    "low_price",
                    "close_price",
                    "volume",
                )
            ]
        if not all(value.is_finite() for value in numbers) or (
            official is not None
            and any(value is not None and not value.is_finite() for value in official)
        ):
            invalid.add(day)
            continue

        days.append(day)
        for field, value in zip(PRICE_FIELDS, numbers, strict=True):
            prices[field].append(value)
        opening, high, low, close, volume, _ = numbers
        if market == "kr":
            kr_bars.append(
                (symbol, time, opening, high, low, close, volume, received, ingested)
            )
            if (
                official is not None
                and official[3] is not None
                and evidence["received_epoch"] is not None
            ):
                receipt = datetime.fromtimestamp(float(evidence["received_epoch"]), UTC)
                kr_official.append((symbol, day, *official, receipt))
        else:
            deadline = us_closes[day]
            us_bars[day] = rules.Bar(
                day,
                opening,
                high,
                low,
                close,
                volume,
                settled=deadline is not None and ingested >= deadline,
            )
    if market == "kr":
        (inputs,), _ = assemble_universe(
            [{"symbol": symbol, "delist_date": None, "krx_trading_suspended": False}],
            bars_frame(kr_bars),
            official_frame(kr_official),
            bars[-1][-1],
        )
        # Materialize each shared signal Bar once for the overlapping windows.
        inputs = rules.SymbolInput(symbol, dict(inputs.bars))
    else:
        inputs = rules.SymbolInput(symbol, us_bars)
    return History(days, prices, invalid, inputs)


def plan_rows(
    market: Market,
    raw: pl.DataFrame,
    windows: dict[date, tuple[date, ...]],
    stored: Set[BarKey] = frozenset(),
) -> Iterator[Row]:
    """Yield a projection only for anchored sessions with a new physical key."""
    bars = prepare_bars(raw, market, windows)
    prefixes = {
        day: b"["
        + json.dumps([session.isoformat() for session in sessions]).encode()
        + b", ["
        for day, sessions in windows.items()
    }
    us_closes = (
        {
            day: regular_session_close(day)
            for day in {d for days in windows.values() for d in days}
        }
        if market == "us"
        else {}
    )
    for (symbol, venue), group in groupby(
        bars.iter_rows(), key=lambda row: (row[0], row[1])
    ):
        rows = list(group)
        observed = [row[-1] for row in rows]
        fragments = [row[-2] for row in rows]
        history = None
        for stop, day in enumerate(observed, start=1):
            if day not in windows:
                continue
            sessions = windows[day]
            start = bisect_left(observed, sessions[0], hi=stop)
            # PostgreSQL emits ", " between JSONB array elements. Reassemble
            # the AT array in memory using the server's canonical bar bytes.
            digest = sha256(
                prefixes[day] + b", ".join(fragments[start:stop]) + b"]]"
            ).hexdigest()
            key = (market, symbol, venue, day, DEFINITION_VERSION, digest)
            if key in stored:
                continue
            if history is None:
                history = _history(market, symbol, rows, us_closes)
            yield {
                **dict(zip(KEY, key, strict=True)),
                "latest_ingested_at": max(row[3] for row in rows[start:stop]),
                **history.project(market, sessions, observed[start:stop]),
            }
