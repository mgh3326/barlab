"""Table inventory for the local bar mirror.

The mirror copies the selected pi ``public`` tables into a local DuckDB file.
The table list is closed: it covers the inputs the barlab daily-bar readers
need, plus the minute-evidence tables from which local 1h/4h bars are derived.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class TableSpec:
    name: str
    market: str
    watermark: str | None = None
    watermark_fallbacks: tuple[str, ...] = ()
    overlap: timedelta | int | None = None
    keys: tuple[str, ...] = ()
    kind: str = "base"
    optional: bool = True


def _day() -> timedelta:
    return timedelta(days=1)


def _hour() -> timedelta:
    return timedelta(hours=1)


TABLE_SPECS: tuple[TableSpec, ...] = (
    TableSpec(
        "kr_candles_1d",
        "kr",
        watermark="ingested_at",
        watermark_fallbacks=("first_received_at",),
        overlap=_day(),
        keys=("symbol", "venue", "time"),
    ),
    TableSpec(
        "kr_candles_1d_revisions",
        "kr",
        watermark="id",
        overlap=100,
        keys=("id",),
    ),
    TableSpec(
        "kr_candles_1m_evidence",
        "kr",
        watermark="retrieved_at",
        watermark_fallbacks=("first_received_at",),
        overlap=_hour(),
        keys=(),
        kind="minute",
    ),
    TableSpec(
        "krx_official_daily",
        "kr",
        watermark="first_received_at",
        overlap=_day(),
        keys=("symbol", "session_date", "market"),
    ),
    TableSpec(
        "krx_official_daily_market_completions",
        "kr",
        watermark="first_received_at",
        overlap=_day(),
        keys=("session_date", "market"),
    ),
    TableSpec("kr_symbol_universe", "kr", keys=("symbol",), kind="snapshot"),
    TableSpec("symbol_sectors", "kr", keys=("id",), kind="snapshot"),
    TableSpec(
        "us_candles_1d",
        "us",
        watermark="ingested_at",
        watermark_fallbacks=("first_received_at",),
        overlap=_day(),
        keys=("symbol", "exchange", "time"),
    ),
    TableSpec(
        "us_candles_1d_revisions",
        "us",
        watermark="id",
        overlap=100,
        keys=("id",),
    ),
    TableSpec(
        "us_candles_1m_evidence",
        "us",
        watermark="retrieved_at",
        watermark_fallbacks=("first_received_at",),
        overlap=_hour(),
        keys=(),
        kind="minute",
    ),
    TableSpec("us_symbol_universe", "us", keys=("symbol",), kind="snapshot"),
    TableSpec(
        "crypto_instruments",
        "crypto",
        keys=("id",),
        kind="snapshot",
    ),
    TableSpec(
        "crypto_candles_1d",
        "crypto",
        watermark="ingested_at",
        watermark_fallbacks=("first_received_at",),
        overlap=_day(),
        keys=("instrument_id", "time"),
    ),
    TableSpec(
        "crypto_candles_1d_revisions",
        "crypto",
        watermark="id",
        overlap=100,
        keys=("id",),
    ),
    TableSpec(
        "crypto_candles_1m",
        "crypto",
        watermark="first_received_at",
        watermark_fallbacks=("retrieved_at",),
        overlap=_hour(),
        keys=(),
        kind="minute",
    ),
)

#: Local 1h/4h tables derived from the minute-evidence tables.
DERIVED_BARS: dict[str, tuple[str, str]] = {
    "kr_candles_1m_evidence": ("kr", "kr_candles"),
    "us_candles_1m_evidence": ("us", "us_candles"),
    "crypto_candles_1m": ("crypto", "crypto_candles"),
}

DERIVED_TABLES: frozenset[str] = frozenset(
    f"{prefix}_{interval}"
    for _, prefix in DERIVED_BARS.values()
    for interval in ("1h", "4h")
)

MIRRORED_TABLES: frozenset[str] = frozenset(
    {spec.name for spec in TABLE_SPECS} | set(DERIVED_TABLES)
)


def specs_for(market: str) -> tuple[TableSpec, ...]:
    if market == "all":
        return TABLE_SPECS
    return tuple(spec for spec in TABLE_SPECS if spec.market == market)
