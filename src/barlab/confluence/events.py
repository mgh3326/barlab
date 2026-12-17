"""Build the point-in-time chart-evidence event table.

The table records when evidence became knowable. It intentionally has no
outcome, forward-return, R, label or statistics columns.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from barlab.minute_store.db import DSN_ENV, DsnMissing
from barlab.minute_store.loading import LoaderRefused
from barlab.minute_store.us_corpus import SEALED_END, SEALED_START
from barlab.patterns import (
    consolidation,
    cup_handle,
    diamond,
    double_top_bottom,
    flag_pennant,
    head_shoulders,
)
from barlab.session import ET, KST

from .detectors import (
    Bar,
    StructureDetection,
    bar_close_at,
    detect_structure_events,
    strict_pivots,
)

DEFINITION_VERSION = "barlab-confluence-events-v1"
SUPPORTED_TIMEFRAMES = ("1h", "4h", "1d", "1w")
CONTEXT_TIMEFRAMES = ("1d", "1w")
CONTEXT_TARGET_TIMEFRAMES = ("1h", "4h")
WARMUP_DAYS = 400
NECKLINE_RETEST_WINDOW = 10
NECKLINE_RETEST_TOLERANCE = 0.015

BAR_WIDTHS = {
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
    "1d": timedelta(days=1),
    "1w": timedelta(days=7),
}
BASE_EVENT_SCHEMA = {
    "symbol": pl.String,
    "market": pl.String,
    "tf": pl.String,
    "evidence_type": pl.String,
    "direction": pl.String,
    "decision_at": pl.Datetime("us", "UTC"),
    "available_at": pl.Datetime("us", "UTC"),
    "zone_lo": pl.Float64,
    "zone_hi": pl.Float64,
    "invalidation": pl.Float64,
    "detector": pl.String,
    "definition_version": pl.String,
}
EVENT_SCHEMA = {
    **BASE_EVENT_SCHEMA,
    "trend_structure_1d": pl.String,
    "trend_sma_1d": pl.String,
    "trend_structure_1w": pl.String,
    "trend_sma_1w": pl.String,
    "in_htf_zone": pl.Boolean,
}
EVENT_COLUMNS = tuple(EVENT_SCHEMA)
EVIDENCE_TYPES = frozenset(
    {
        "order_block",
        "fvg",
        "fakeout",
        "sweep",
        "level_touch",
        "channel_touch",
        "neckline_retest",
    }
)


@dataclass(frozen=True)
class TimeframeDetection:
    events: list[dict[str, object]]
    zones: list[dict[str, object]]


@dataclass(frozen=True)
class RetestSource:
    symbol: str
    level: float
    direction: str
    breakout_time: datetime
    invalidation: float
    slope: float = 0.0


def _events_frame(rows: list[dict[str, object]]) -> pl.DataFrame:
    if not rows:
        return pl.DataFrame(schema=BASE_EVENT_SCHEMA)
    materialized = []
    for row in rows:
        item = dict(row)
        item["definition_version"] = DEFINITION_VERSION
        materialized.append({name: item.get(name) for name in BASE_EVENT_SCHEMA})
    return pl.DataFrame(materialized, schema=BASE_EVENT_SCHEMA)


def _empty_events_frame() -> pl.DataFrame:
    return pl.DataFrame(schema=EVENT_SCHEMA)


def _direction(value: object) -> str | None:
    return {"bullish": "bull", "bearish": "bear"}.get(str(value))


def _pattern_kind_direction(
    module: str, row: Mapping[str, Any]
) -> tuple[str, str] | None:
    if module == "cup_handle":
        return "cup_handle", "bull"
    if module == "diamond":
        direction = _direction(row.get("direction"))
        if row.get("kind") == "top" and direction:
            return "diamond_top", direction
        if row.get("kind") == "bottom" and direction:
            return "diamond_bottom", direction
        return None
    if module == "head_shoulders":
        direction = _direction(row.get("direction"))
        if row.get("kind") == "top" and direction:
            return "head_shoulders", direction
        if row.get("kind") == "bottom" and direction:
            return "inverse_head_shoulders", direction
        return None
    if module == "consolidation":
        aliases = {"symmetrical_triangle": "symmetric_triangle"}
        kind = aliases.get(str(row.get("kind")), str(row.get("kind")))
        direction = _direction(row.get("direction"))
        if direction is None:
            direction = _direction(row.get("bias"))
        return (kind, direction) if direction else None
    if module == "flag_pennant":
        direction = _direction(row.get("direction"))
        if row.get("kind") not in {"flag", "pennant"} or direction is None:
            return None
        side = "bull" if direction == "bull" else "bear"
        return f"{side}_{row['kind']}", direction
    if module == "double_top_bottom":
        if row.get("kind") == "top":
            return "double_top", "bear"
        if row.get("kind") == "bottom":
            return "double_bottom", "bull"
    return None


def _zone_and_invalidation(
    module: str, row: Mapping[str, Any], direction: str
) -> tuple[float, float, float] | None:
    def number(name: str) -> float | None:
        value = row.get(name)
        return float(value) if value is not None else None

    if module == "cup_handle":
        low = number("handle_price")
        high = number("right_price")
        invalidation = low
    elif module == "diamond":
        low = min(
            value
            for value in (number("lower_apex_price"), number("lower_right_price"))
            if value is not None
        )
        high = max(
            value
            for value in (number("upper_apex_price"), number("upper_right_price"))
            if value is not None
        )
        invalidation = number("swing_stop")
    elif module == "head_shoulders":
        low = high = number("neckline_at_decision")
        invalidation = number("shoulder_stop")
    elif module == "consolidation":
        low = number("lower_at_decision")
        high = number("upper_at_decision")
        invalidation = number("line_stop")
    elif module == "flag_pennant":
        low = number("lower_boundary")
        high = number("upper_boundary")
        invalidation = number("opposite_stop")
    elif module == "double_top_bottom":
        left = number("left_price")
        right = number("right_price")
        low = min(left, right) if left is not None and right is not None else None
        high = max(left, right) if left is not None and right is not None else None
        invalidation = number("stop")
    else:
        return None
    if low is None or high is None or invalidation is None:
        return None
    lo, hi = min(low, high), max(low, high)
    return lo, hi, invalidation


def _detector_kwargs(module: str, market: str) -> dict[str, Any]:
    if module == "cup_handle":
        return {
            "state": "completed",
            "max_cup_depth": 0.50 if market == "crypto" else 0.45,
        }
    return {}


def detect_pattern_events(
    bars: pl.DataFrame,
    *,
    market: str,
    tf: str,
) -> tuple[list[dict[str, object]], list[RetestSource]]:
    """Reuse the pattern detectors and keep only completed causal evidence."""
    modules = {
        "cup_handle": cup_handle,
        "diamond": diamond,
        "consolidation": consolidation,
        "head_shoulders": head_shoulders,
        "flag_pennant": flag_pennant,
        "double_top_bottom": double_top_bottom,
    }
    events: list[dict[str, object]] = []
    retest_sources: list[RetestSource] = []
    width = BAR_WIDTHS[tf]
    for module_name, module in modules.items():
        run = module.detect_patterns_detailed(
            bars,
            timeframe=tf,
            include_outcomes=False,
            **_detector_kwargs(module_name, market),
        )
        positions = {}
        if module_name == "head_shoulders" and not run.patterns.is_empty():
            for (symbol,), group in run.bars.group_by("symbol", maintain_order=True):
                positions[symbol] = {
                    moment: i for i, moment in enumerate(group["time"])
                }
        for row in run.patterns.iter_rows(named=True):
            if row.get("state") != "completed":
                continue
            mapped = _pattern_kind_direction(module_name, row)
            if mapped is None:
                continue
            kind, direction = mapped
            geometry = _zone_and_invalidation(module_name, row, direction)
            breakout_time = row.get("breakout_date")
            if geometry is None or breakout_time is None:
                continue
            zone_lo, zone_hi, invalidation = geometry
            decision_at = bar_close_at(breakout_time, width, market)
            events.append(
                {
                    "symbol": str(row["symbol"]),
                    "market": market,
                    "tf": tf,
                    "evidence_type": f"pattern:{kind}",
                    "direction": direction,
                    "decision_at": decision_at,
                    "available_at": decision_at,
                    "zone_lo": zone_lo,
                    "zone_hi": zone_hi,
                    "invalidation": invalidation,
                    "detector": module_name,
                }
            )
            level = row.get("neckline") or row.get("neckline_at_decision")
            if (
                module_name in {"double_top_bottom", "head_shoulders"}
                and level is not None
            ):
                slope = 0.0
                if module_name == "head_shoulders":
                    indices = positions[row["symbol"]]
                    span = (
                        indices[row["right_neck_date"]] - indices[row["left_neck_date"]]
                    )
                    slope = (row["right_neck_price"] - row["left_neck_price"]) / span
                retest_sources.append(
                    RetestSource(
                        str(row["symbol"]),
                        float(level),
                        direction,
                        breakout_time,
                        invalidation,
                        slope,
                    )
                )
    return events, retest_sources


def detect_neckline_retests(
    bars: pl.DataFrame,
    sources: list[RetestSource],
    *,
    market: str,
    tf: str,
) -> list[dict[str, object]]:
    """Detect the first causal retest of a confirmed neckline or rim line."""
    if not sources:
        return []
    width = BAR_WIDTHS[tf]
    rows_by_symbol: dict[str, list[dict[str, object]]] = {}
    for key, group in bars.sort("symbol", "time").group_by(
        "symbol", maintain_order=True
    ):
        symbol = key[0] if isinstance(key, tuple) else key
        rows_by_symbol[str(symbol)] = list(group.iter_rows(named=True))
    events: list[dict[str, object]] = []
    for source in sources:
        rows = rows_by_symbol.get(source.symbol, [])
        indices = {row["time"]: index for index, row in enumerate(rows)}
        breakout_index = indices.get(source.breakout_time)
        if breakout_index is None:
            continue
        sign = 1 if source.direction == "bull" else -1
        limit = min(len(rows), breakout_index + 1 + NECKLINE_RETEST_WINDOW)
        for index in range(breakout_index + 1, limit):
            row = rows[index]
            level = source.level + source.slope * (index - breakout_index)
            boundary = level * (1 + sign * NECKLINE_RETEST_TOLERANCE)
            touches = row["low"] <= boundary if sign > 0 else row["high"] >= boundary
            closes_breakout_side = (
                row["close"] >= level if sign > 0 else row["close"] <= level
            )
            if touches and closes_breakout_side:
                decision_at = bar_close_at(row["time"], width, market)
                if sign > 0:
                    zone_lo, zone_hi = level, boundary
                else:
                    zone_lo, zone_hi = boundary, level
                events.append(
                    {
                        "symbol": source.symbol,
                        "market": market,
                        "tf": tf,
                        "evidence_type": "neckline_retest",
                        "direction": source.direction,
                        "decision_at": decision_at,
                        "available_at": decision_at,
                        "zone_lo": zone_lo,
                        "zone_hi": zone_hi,
                        "invalidation": source.invalidation,
                        "detector": "neckline_retest",
                    }
                )
                break
            if sign * (row["close"] - level) < 0:
                break
    return events


def detect_timeframe_events(
    bars: pl.DataFrame,
    *,
    market: str,
    tf: str,
) -> TimeframeDetection:
    """Run pattern, structure and retest detectors for one resampled timeframe."""
    canonical = cup_handle.canonical_bars(bars)
    width = BAR_WIDTHS[tf]
    pattern_events, retest_sources = detect_pattern_events(
        canonical, market=market, tf=tf
    )
    structure: StructureDetection = detect_structure_events(
        canonical, market=market, tf=tf, bar_width=width
    )
    rows = [
        *pattern_events,
        *structure.events,
        *detect_neckline_retests(canonical, retest_sources, market=market, tf=tf),
    ]
    rows.sort(
        key=lambda row: (
            str(row["symbol"]),
            row["decision_at"],
            str(row["evidence_type"]),
            str(row["detector"]),
        )
    )
    return TimeframeDetection(rows, structure.zones)


def _trend_states(bars: pl.DataFrame, tf: str, market: str = "crypto") -> pl.DataFrame:
    """Point-in-time structure and SMA trend state for every closed bar."""
    width = BAR_WIDTHS[tf]
    rows_out: list[dict[str, object]] = []
    ordered = bars.sort("symbol", "time", maintain_order=True)
    for key, group in ordered.group_by("symbol", maintain_order=True):
        symbol = key[0] if isinstance(key, tuple) else key
        rows = list(group.iter_rows(named=True))
        highs: list[tuple[int, float]] = []
        lows: list[tuple[int, float]] = []
        by_confirmation: dict[int, list[Any]] = {}
        bar_rows = [
            Bar(
                time=row["time"],
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
            )
            for row in rows
        ]
        for pivot in strict_pivots(bar_rows):
            by_confirmation.setdefault(pivot.confirmed_index, []).append(pivot)
        closes = [float(row["close"]) for row in rows]
        for index, row in enumerate(rows):
            for pivot in by_confirmation.get(index, []):
                target = highs if pivot.is_high else lows
                target.append((pivot.index, pivot.price))
            structure = "range"
            if len(highs) >= 2 and len(lows) >= 2:
                higher_high = highs[-1][1] > highs[-2][1]
                higher_low = lows[-1][1] > lows[-2][1]
                lower_high = highs[-1][1] < highs[-2][1]
                lower_low = lows[-1][1] < lows[-2][1]
                if higher_high and higher_low:
                    structure = "up"
                elif lower_high and lower_low:
                    structure = "down"
            sma_state = None
            if index >= 49:
                sma20 = sum(closes[index - 19 : index + 1]) / 20
                sma50 = sum(closes[index - 49 : index + 1]) / 50
                previous20 = sum(closes[index - 20 : index]) / 20
                if sma20 > sma50 and sma20 > previous20:
                    sma_state = "up"
                elif sma20 < sma50 and sma20 < previous20:
                    sma_state = "down"
                else:
                    sma_state = "range"
            rows_out.append(
                {
                    "symbol": str(symbol),
                    "available_at": bar_close_at(row["time"], width, market),
                    f"trend_structure_{tf}": structure,
                    f"trend_sma_{tf}": sma_state,
                }
            )
    schema = {
        "symbol": pl.String,
        "available_at": pl.Datetime("us", "UTC"),
        f"trend_structure_{tf}": pl.String,
        f"trend_sma_{tf}": pl.String,
    }
    return pl.DataFrame(rows_out, schema=schema)


def _join_trend(
    events: pl.DataFrame, bars: pl.DataFrame, tf: str, market: str
) -> pl.DataFrame:
    trend = _trend_states(bars, tf, market).rename({"available_at": f"_available_{tf}"})
    parts: list[pl.DataFrame] = []
    for key, group in events.sort("symbol", "decision_at").group_by(
        "symbol", maintain_order=True
    ):
        symbol = key[0] if isinstance(key, tuple) else key
        right = trend.filter(pl.col("symbol") == symbol).sort(f"_available_{tf}")
        parts.append(
            group.sort("decision_at")
            .join_asof(
                right,
                left_on="decision_at",
                right_on=f"_available_{tf}",
                strategy="backward",
            )
            .drop(f"_available_{tf}", "symbol_right")
        )
    joined = pl.concat(parts) if parts else events
    for column in (f"trend_structure_{tf}", f"trend_sma_{tf}"):
        joined = joined.with_columns(
            pl.when(pl.col("tf").is_in(CONTEXT_TARGET_TIMEFRAMES))
            .then(pl.col(column))
            .otherwise(None)
            .alias(column)
        )
    return joined


def _invalidated_at(
    zone: Mapping[str, object],
    bars_by_symbol: Mapping[str, list[dict[str, object]]],
) -> datetime | None:
    rows = bars_by_symbol.get(str(zone["symbol"]), [])
    direction = str(zone["direction"])
    invalidation = float(zone["invalidation"])
    for row in rows:
        close_time = row["_close_time"]
        if close_time < zone["available_at"]:
            continue
        if direction == "bull" and row["close"] < invalidation:
            return close_time
        if direction == "bear" and row["close"] > invalidation:
            return close_time
    return None


def _bars_index(
    bars: pl.DataFrame, width: timedelta, market: str
) -> dict[str, list[dict[str, object]]]:
    indexed: dict[str, list[dict[str, object]]] = {}
    for key, group in bars.sort("symbol", "time").group_by(
        "symbol", maintain_order=True
    ):
        symbol = key[0] if isinstance(key, tuple) else key
        rows = list(group.iter_rows(named=True))
        for row in rows:
            row["_close_time"] = bar_close_at(row["time"], width, market)
        indexed[str(symbol)] = rows
    return indexed


def _add_zone_flags(
    events: pl.DataFrame,
    zones: list[dict[str, object]],
    bars_by_tf: Mapping[str, pl.DataFrame],
    market: str,
) -> pl.DataFrame:
    htf_bars = {
        tf: _bars_index(bars_by_tf[tf], BAR_WIDTHS[tf], market)
        for tf in CONTEXT_TIMEFRAMES
    }
    event_prices = {
        (tf, symbol, row["_close_time"]): float(row["close"])
        for tf in CONTEXT_TARGET_TIMEFRAMES
        if tf in bars_by_tf
        for symbol, rows in _bars_index(bars_by_tf[tf], BAR_WIDTHS[tf], market).items()
        for row in rows
    }
    zone_rows: list[dict[str, object]] = []
    for zone in zones:
        tf = str(zone["tf"])
        if tf not in CONTEXT_TIMEFRAMES or tf not in bars_by_tf:
            continue
        item = dict(zone)
        item["_invalidated_at"] = _invalidated_at(item, htf_bars[tf])
        zone_rows.append(item)
    by_symbol: dict[str, list[dict[str, object]]] = {}
    for zone in zone_rows:
        by_symbol.setdefault(str(zone["symbol"]), []).append(zone)

    flags: list[bool | None] = []
    for row in events.iter_rows(named=True):
        if row["tf"] not in CONTEXT_TARGET_TIMEFRAMES:
            flags.append(None)
            continue
        decision = row["decision_at"]
        price = event_prices.get((row["tf"], row["symbol"], decision))
        if price is None:
            flags.append(None)
            continue
        inside = False
        for zone in by_symbol.get(str(row["symbol"]), []):
            if zone["available_at"] > decision:
                continue
            invalidated = zone["_invalidated_at"]
            if invalidated is not None and invalidated <= decision:
                continue
            if float(zone["zone_lo"]) <= price <= float(zone["zone_hi"]):
                inside = True
                break
        flags.append(inside)
    return events.with_columns(pl.Series("in_htf_zone", flags, dtype=pl.Boolean))


def add_higher_timeframe_context(
    events: pl.DataFrame,
    *,
    bars_by_tf: Mapping[str, pl.DataFrame],
    zones: list[dict[str, object]],
) -> pl.DataFrame:
    """Attach closed-bar 1d/1w context at the confirming 1h/4h close price."""
    if events.is_empty():
        return _empty_events_frame()
    missing = [tf for tf in CONTEXT_TIMEFRAMES if tf not in bars_by_tf]
    if missing:
        raise ValueError(f"missing higher-timeframe bars: {', '.join(missing)}")
    ordered = events.sort("decision_at", maintain_order=True).with_row_index("_order")
    (market,) = ordered["market"].unique().to_list()
    joined = ordered
    for tf in CONTEXT_TIMEFRAMES:
        joined = _join_trend(joined, bars_by_tf[tf], tf, market)
    joined = _add_zone_flags(joined, zones, bars_by_tf, market)
    return joined.sort("_order").drop("_order").select(*EVENT_COLUMNS)


def build_events(
    bars_by_tf: Mapping[str, pl.DataFrame],
    *,
    market: str,
    output_tfs: tuple[str, ...] = ("1h", "4h"),
    start: datetime | None = None,
    end: datetime | None = None,
    include_controls: bool = True,
) -> pl.DataFrame:
    """Build the long evidence table and higher-timeframe context.

    ``bars_by_tf`` contains resampled closed bars. 1d and 1w bars are required
    even when only 1h/4h rows are requested, because their closed-bar context is
    joined onto those events. The optional date bounds include closes in
    the interval `(start, end]`. With controls excluded, translated control
    events and their higher-timeframe zones are omitted together.
    """
    unknown = set(output_tfs) - set(SUPPORTED_TIMEFRAMES)
    if unknown:
        raise ValueError(f"unsupported timeframes: {sorted(unknown)}")
    detections: dict[str, TimeframeDetection] = {}
    for tf in dict.fromkeys((*output_tfs, *CONTEXT_TIMEFRAMES)):
        if tf not in bars_by_tf:
            raise ValueError(f"missing bars for timeframe {tf}")
        detections[tf] = detect_timeframe_events(bars_by_tf[tf], market=market, tf=tf)
    rows = [
        row
        for tf in output_tfs
        for row in detections[tf].events
        if (start is None or row["decision_at"] > start)
        and (end is None or row["decision_at"] <= end)
        and (
            include_controls
            or row["detector"] not in {"order_block_control", "fvg_control"}
        )
    ]
    if not rows:
        return _empty_events_frame()
    base = _events_frame(rows)
    zones = [zone for tf in CONTEXT_TIMEFRAMES for zone in detections[tf].zones]
    if not include_controls:

        def identity(item: Mapping[str, object], kind: object) -> tuple[object, ...]:
            return (
                item["symbol"],
                item["tf"],
                kind,
                item["direction"],
                item["available_at"],
                item["zone_lo"],
                item["zone_hi"],
                item["invalidation"],
            )

        genuine = {
            identity(row, row["evidence_type"])
            for tf in CONTEXT_TIMEFRAMES
            for row in detections[tf].events
            if row["detector"] in {"order_block", "fvg"}
        }
        zones = [
            zone
            for zone in zones
            if zone["zone_kind"] not in {"order_block", "fvg"}
            or identity(zone, zone["zone_kind"]) in genuine
        ]
    return add_higher_timeframe_context(base, bars_by_tf=bars_by_tf, zones=zones)


def _parse_symbols(value: str) -> tuple[str, ...]:
    symbols = tuple(
        dict.fromkeys(part.strip() for part in value.split(",") if part.strip())
    )
    if not symbols:
        raise ValueError("--symbols에 종목 코드를 입력하세요")
    return symbols


def _parse_tfs(value: str) -> tuple[str, ...]:
    tfs = tuple(
        dict.fromkeys(part.strip() for part in value.split(",") if part.strip())
    )
    unknown = set(tfs) - set(SUPPORTED_TIMEFRAMES)
    if not tfs or unknown:
        raise ValueError(f"--tf는 {','.join(SUPPORTED_TIMEFRAMES)} 중에서 선택하세요")
    return tfs


def _date_utc(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"날짜 형식은 YYYY-MM-DD입니다: {value}") from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="barlab.confluence.events")
    parser.add_argument("--market", choices=("crypto", "kr", "us"), required=True)
    parser.add_argument("--symbols", required=True, type=_parse_symbols)
    parser.add_argument("--tf", required=True, type=_parse_tfs)
    parser.add_argument("--from", dest="start", required=True, type=_date_utc)
    parser.add_argument("--to", dest="end", required=True, type=_date_utc)
    parser.add_argument("--out", required=True, type=Path)
    return parser


def _validate_us_window(start: datetime, end: datetime) -> None:
    sealed_start = datetime.combine(SEALED_START, time.min, UTC)
    sealed_end = datetime.combine(SEALED_END + timedelta(days=1), time.min, ET)
    if start < sealed_end and end > sealed_start:
        raise LoaderRefused("US request intersects the sealed minute holdout window")


async def load_minute_bars(
    market: str,
    symbols: tuple[str, ...],
    start: datetime,
    end: datetime,
) -> pl.DataFrame:
    """Read canonical minute bars from the research minute store, read-only."""
    if market == "us":
        _validate_us_window(start, end)
    dsn = os.environ.get(DSN_ENV)
    if not dsn:
        raise DsnMissing(f"{DSN_ENV} is not set")
    import asyncpg

    try:
        connection = await asyncpg.connect(
            dsn, server_settings={"default_transaction_read_only": "on"}
        )
    except Exception:
        raise ConnectionError("research database connection failed") from None
    try:
        async with connection.transaction(readonly=True):
            if market == "crypto":
                records = await connection.fetch(
                    """
                    SELECT symbol, time_utc, open, high, low, close, volume,
                           quote_volume AS value
                    FROM crypto_minute_bars
                    WHERE venue = 'BINANCE_SPOT' AND symbol = ANY($1::text[])
                      AND time_utc >= $2 AND time_utc < $3
                    ORDER BY symbol, time_utc
                    """,
                    list(symbols),
                    start,
                    end,
                )
            elif market == "kr":
                records = await connection.fetch(
                    """
                    SELECT symbol, time_utc, open, high, low, close, volume,
                           COALESCE(value, close * volume) AS value
                    FROM kr_minute_bars
                    WHERE symbol = ANY($1::text[])
                      AND time_utc >= $2 AND time_utc < $3
                      AND venue = 'KRX' AND source = 'KIS' AND venue_pure IS TRUE
                      AND COALESCE(is_padding, FALSE) = FALSE
                    ORDER BY symbol, time_utc
                    """,
                    list(symbols),
                    start,
                    end,
                )
            else:
                records = await connection.fetch(
                    """
                    SELECT symbol, time_utc, session_date, open, high, low, close,
                           volume, COALESCE(vwap * volume, close * volume) AS value
                    FROM us_minute_bars
                    WHERE symbol = ANY($1::text[])
                      AND time_utc >= $2 AND time_utc < $3
                    ORDER BY symbol, time_utc, source
                    """,
                    list(symbols),
                    start,
                    end,
                )
    except asyncpg.PostgresError:
        raise RuntimeError("research minute read failed") from None
    finally:
        await connection.close()

    rows: list[dict[str, object]] = []
    for record in records:
        item = dict(record)
        moment = item["time_utc"]
        if market == "us":
            session_date = item.get("session_date")
            local_date = moment.astimezone(ET).date()
            if (
                session_date is not None and SEALED_START <= session_date <= SEALED_END
            ) or SEALED_START <= local_date <= SEALED_END:
                raise LoaderRefused("US minute rows include the sealed holdout window")
        rows.append(
            {
                "symbol": str(item["symbol"]),
                "time": moment.astimezone(UTC),
                "open": float(item["open"]),
                "high": float(item["high"]),
                "low": float(item["low"]),
                "close": float(item["close"]),
                "volume": float(item["volume"]),
                "value": float(item["value"]),
            }
        )
    schema = {
        "symbol": pl.String,
        "time": pl.Datetime("us", "UTC"),
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "volume": pl.Float64,
        "value": pl.Float64,
    }
    return pl.DataFrame(rows, schema=schema)


MinuteLoader = Callable[
    [str, tuple[str, ...], datetime, datetime], Awaitable[pl.DataFrame]
]


def _resample_all(
    minute_bars: pl.DataFrame,
    *,
    market: str,
    output_tfs: tuple[str, ...],
    closed_through: datetime | None = None,
) -> dict[str, pl.DataFrame]:
    alignment = {"crypto": "utc", "kr": "kst", "us": "et"}[market]
    frames: dict[str, pl.DataFrame] = {}
    for tf in dict.fromkeys((*output_tfs, *CONTEXT_TIMEFRAMES)):
        frames[tf] = cup_handle.resample_minute_bars(
            minute_bars, tf, alignment=alignment, closed_through=closed_through
        )
    return frames


async def run(args: argparse.Namespace, *, minute_loader: MinuteLoader) -> int:
    if args.end < args.start:
        raise ValueError("--to는 --from보다 빠를 수 없습니다")
    timezone = {"crypto": UTC, "kr": KST, "us": ET}[args.market]
    start = datetime.combine(args.start, time.min, timezone).astimezone(UTC)
    end = datetime.combine(args.end + timedelta(days=1), time.min, timezone).astimezone(
        UTC
    )
    input_start = datetime.combine(
        args.start - timedelta(days=WARMUP_DAYS), time.min, timezone
    ).astimezone(UTC)
    if args.market == "us":
        _validate_us_window(input_start, end)
    # Silence after a session ends is normal. Use the same time bound for
    # the minute read and bucket closure so an open bucket cannot slip in.
    closed_through = min(end, datetime.now(UTC)) if args.market != "crypto" else None
    read_end = closed_through if closed_through is not None else end
    minute_bars = await minute_loader(args.market, args.symbols, input_start, read_end)
    bars_by_tf = _resample_all(
        minute_bars,
        market=args.market,
        output_tfs=args.tf,
        closed_through=closed_through,
    )
    events = build_events(
        bars_by_tf,
        market=args.market,
        output_tfs=args.tf,
        start=start,
        end=end,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    events.write_parquet(args.out)
    print(
        json.dumps(
            {
                "rows": events.height,
                "symbols": len(args.symbols),
                "timeframes": list(args.tf),
                "out": str(args.out),
            },
            sort_keys=True,
        )
    )
    return 0


def main(
    argv: list[str] | None = None, *, minute_loader: MinuteLoader = load_minute_bars
) -> int:
    args = _parser().parse_args(argv)
    try:
        return asyncio.run(run(args, minute_loader=minute_loader))
    except (DsnMissing, LoaderRefused, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (RuntimeError, ConnectionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
