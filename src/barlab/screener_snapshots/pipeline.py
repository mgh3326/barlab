"""Pure Polars transformation for stored KR/US daily bars.

Field definitions are pinned to auto_trader ``afae3b151``. A symbol with no
stored OHLCV bars is skipped with AT's ``unavailable OHLCV data`` reason.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

LOOKBACK = 30
MIN_RELIABLE_STREAK = 6
VALUE_COLUMNS = (
    "latest_close",
    "prev_close",
    "change_amount",
    "change_rate",
    "consecutive_up_days",
    "week_change_rate",
    "closes_window",
    "daily_volume",
    "daily_turnover",
    "market_cap",
    "market_cap_source",
    "market_cap_snapshot_date",
    "support_price",
    "support_kind",
    "support_strength",
    "dist_to_support_pct",
    "support_computed_at",
    "source",
)
UPSERT_COLUMNS = VALUE_COLUMNS + ("computed_at", "updated_at")


def _decimal(value: Any) -> Decimal:
    return Decimal(str(value))


def _session_day(value: Any, market: str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo("UTC"))
    # Daily US candle ``time`` is UTC midnight on the session date; KR candle
    # timestamps encode local midnight in UTC.
    tz = ZoneInfo("Asia/Seoul" if market == "kr" else "UTC")
    return value.astimezone(tz).date()


def derive_metrics(closes: Iterable[Decimal]) -> dict[str, Any]:
    """Return the exact Decimal metrics used by AT's ``derive_metrics``."""
    series = [_decimal(value) for value in closes]
    if not series:
        raise ValueError("closes must be non-empty")
    latest = series[-1]
    previous = series[-2] if len(series) >= 2 else None
    change = latest - previous if previous is not None else None
    change_rate = (
        change / previous * Decimal("100")
        if change is not None and previous != 0
        else None
    )
    if len(series) < MIN_RELIABLE_STREAK:
        streak = None
    else:
        streak = 0
        for current, prior in zip(reversed(series[1:]), reversed(series[:-1])):
            if current <= prior:
                break
            streak += 1
    week_rate = None
    if len(series) >= 5:
        base = series[-5]
        week_rate = (latest - base) / base * Decimal("100") if base else None
    return {
        "latest_close": latest,
        "prev_close": previous,
        "change_amount": change,
        "change_rate": change_rate,
        "consecutive_up_days": streak,
        "week_change_rate": week_rate,
    }


def build_snapshots(
    market: str, bars: Iterable[Mapping[str, Any]], *, today: date
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Build snapshots from records, returning rows and skipped-symbol reasons."""
    if market not in {"kr", "us"}:
        raise ValueError(f"unsupported market: {market}")
    records = [dict(row) for row in bars]
    if not records:
        return [], {}
    frame = pl.DataFrame(records).with_columns(
        pl.col("time")
        .map_elements(lambda value: _session_day(value, market), return_dtype=pl.Date)
        .alias("session_date"),
        pl.col("close").cast(pl.Decimal(precision=38, scale=10)),
    )
    # SQL already bounds the input to the completed as-of date and 30 rows per
    # symbol. Keep ordering explicit here to make fixture and query paths equal.
    frame = frame.filter(pl.col("session_date") <= today).sort(
        ["symbol", "session_date"]
    )
    snapshots: list[dict[str, Any]] = []
    for group in frame.partition_by("symbol", maintain_order=True):
        group = group.tail(LOOKBACK)
        symbol = group.item(0, "symbol")
        closes = [
            _decimal(v) for v in group.get_column("close").to_list() if v is not None
        ]
        if not closes:
            continue
        metrics = derive_metrics(closes)
        latest = group.row(-1, named=True)
        volume_value = latest.get("volume")
        volume = int(_decimal(volume_value)) if volume_value is not None else None
        snapshots.append(
            {
                "market": market,
                "symbol": symbol,
                "snapshot_date": latest["session_date"],
                **metrics,
                "closes_window": [float(c) for c in closes[-LOOKBACK:]],
                "daily_volume": volume,
                "daily_turnover": metrics["latest_close"] * Decimal(volume)
                if volume is not None
                else None,
                "market_cap": None,
                "market_cap_source": None,
                "market_cap_snapshot_date": None,
                "support_price": None,
                "support_kind": None,
                "support_strength": None,
                "dist_to_support_pct": None,
                "support_computed_at": None,
                "source": "kis" if market == "kr" else "yahoo",
            }
        )
    return snapshots, {}


def add_missing_reasons(
    snapshots: list[dict[str, Any]], symbols: Iterable[str]
) -> dict[str, str]:
    built = {row["symbol"] for row in snapshots}
    return {
        symbol: "unavailable OHLCV data" for symbol in symbols if symbol not in built
    }
