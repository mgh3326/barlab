"""Cup-and-handle detector and read-only history CLI (hk 9038).

The detector is pure: it consumes a Polars frame of canonical bars and returns a
Polars frame. The CLI boundary reads pi or the research minute store read-only,
runs the detector, optionally writes one CSV file, and prints the descriptive
summary. It has no database write path.

Canonical bar columns are ``symbol``, ``time`` (UTC), ``open``, ``high``,
``low``, ``close``, ``volume`` and ``value`` (traded value in the quote
currency). ``*_date`` output columns are UTC bar start timestamps; for daily
bars they identify the daily bar.
"""

from __future__ import annotations

import argparse
import heapq
import math
import os
import statistics
import sys
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as day_time
from pathlib import Path
from typing import Any

import asyncpg
import polars as pl

from barlab.minute_store.db import DSN_ENV as RESEARCH_DSN_ENV
from barlab.mirror.compare_source import add_source_arguments, run_comparing
from barlab.mirror.reader import (
    open_read_transaction,
    resolve_source,
)
from barlab.pi import pi_read_transaction

BAR_COLUMNS = (
    "symbol",
    "time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "value",
)

PATTERN_SCHEMA = {
    "symbol": pl.String,
    "timeframe": pl.String,
    "left_date": pl.Datetime("us", "UTC"),
    "left_price": pl.Float64,
    "bottom_date": pl.Datetime("us", "UTC"),
    "bottom_price": pl.Float64,
    "right_date": pl.Datetime("us", "UTC"),
    "right_price": pl.Float64,
    "handle_date": pl.Datetime("us", "UTC"),
    "handle_price": pl.Float64,
    "depth": pl.Float64,
    "handle_depth": pl.Float64,
    "cup_bars": pl.Int64,
    "handle_bars": pl.Int64,
    "state": pl.String,
    "decision_date": pl.Datetime("us", "UTC"),
    "breakout_date": pl.Datetime("us", "UTC"),
    "breakout_close": pl.Float64,
    "forward_return_5": pl.Float64,
    "forward_return_5_reason": pl.String,
    "forward_return_10": pl.Float64,
    "forward_return_10_reason": pl.String,
    "forward_return_20": pl.Float64,
    "forward_return_20_reason": pl.String,
    "max_drawdown_after_breakout": pl.Float64,
    "max_drawdown_reason": pl.String,
    "average_value_20": pl.Float64,
    "prior_advance": pl.Float64,
}
PATTERN_COLUMNS = tuple(PATTERN_SCHEMA)

SUMMARY_SCHEMA = {
    "market": pl.String,
    "timeframe": pl.String,
    "completed_patterns": pl.Int64,
    "positive_return_20_share": pl.Float64,
    "median_return_20": pl.Float64,
    "dropped_invalid_bars": pl.Int64,
    "symbols_with_invalid_bars": pl.Int64,
    "symbols_skipped": pl.Int64,
    "skip_reason": pl.String,
    "baseline_median_return_20": pl.Float64,
    "excess_median_return_20": pl.Float64,
    "baseline_reason": pl.String,
}

_INTERVALS = {
    "1h": (timedelta(hours=1), "1h", "0h"),
    "4h": (timedelta(hours=4), "4h", None),
    "1d": (timedelta(days=1), "1d", None),
}


@dataclass
class _Cup:
    left_index: int
    left_price: float
    bottom_index: int
    bottom_price: float
    prior_advance: float
    order: int
    waiting_for_low: bool = False
    low_token: int = 0
    high_token: int = 0
    high_indexed: bool = False
    wait_high_token: int = 0


@dataclass
class _Handle:
    cup: _Cup
    right_index: int
    right_price: float
    low_index: int
    low_price: float


@dataclass
class DetectionRun:
    """Detector output plus the market-level counts the summary reports."""

    patterns: pl.DataFrame
    bars: pl.DataFrame
    dropped_invalid_bars: int
    symbols_with_invalid_bars: int
    symbols_skipped: int
    skip_reason: str | None


def _as_utc(value: object) -> datetime:
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        moment = datetime.combine(value, day_time.min)
    else:
        raise TypeError(f"bar time is not a date/datetime: {type(value).__name__}")
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _positive(value: object, name: str) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"bar {name} is not numeric") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"bar {name} must be finite and positive")
    return number


def _nonnegative(value: object, name: str) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"bar {name} is not numeric") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"bar {name} must be finite and non-negative")
    return number


def _clean_canonical_bars(
    bars: pl.DataFrame,
) -> tuple[pl.DataFrame, int, set[str]]:
    """Validate, sort and de-duplicate canonical bars, dropping invalid rows.

    A bar is invalid when any canonical field fails validation: OHLC must be
    finite and positive with open and close inside the high-low range,
    volume and traded value finite and non-negative, and the timestamp must
    parse. Invalid rows are dropped per symbol rather than aborting the run.
    Rows with duplicate ``(symbol, time)`` keep the first valid row in sorted
    input order.

    Returns the clean frame, the number of dropped rows, and the set of
    symbols that contributed at least one dropped row.
    """
    missing = [name for name in BAR_COLUMNS if name not in bars.columns]
    if missing:
        raise ValueError(f"bars missing required columns: {', '.join(missing)}")
    ordered = bars.select(*BAR_COLUMNS).sort("symbol", "time", maintain_order=True)
    rows: list[dict[str, object]] = []
    # Sorted input makes duplicate (symbol, time) rows adjacent, so the first
    # valid row of each key is kept by tracking only the previous key.
    previous_key: tuple[str, datetime] | None = None
    dropped = 0
    dropped_symbols: set[str] = set()
    for row in ordered.iter_rows(named=True):
        symbol = str(row["symbol"])
        try:
            cleaned = {
                "symbol": symbol,
                "time": _as_utc(row["time"]),
                "open": _positive(row["open"], "open"),
                "high": _positive(row["high"], "high"),
                "low": _positive(row["low"], "low"),
                "close": _positive(row["close"], "close"),
                "volume": _nonnegative(row["volume"], "volume"),
                "value": _nonnegative(row["value"], "value"),
            }
            if not (
                cleaned["low"] <= cleaned["open"] <= cleaned["high"]
                and cleaned["low"] <= cleaned["close"] <= cleaned["high"]
            ):
                raise ValueError("bar OHLC range is inconsistent")
        except (TypeError, ValueError):
            dropped += 1
            dropped_symbols.add(symbol)
            continue
        key = (symbol, cleaned["time"])
        if key == previous_key:
            continue
        previous_key = key
        rows.append(cleaned)
    if not rows:
        return (
            pl.DataFrame(
                schema={
                    "symbol": pl.String,
                    "time": pl.Datetime("us", "UTC"),
                    "open": pl.Float64,
                    "high": pl.Float64,
                    "low": pl.Float64,
                    "close": pl.Float64,
                    "volume": pl.Float64,
                    "value": pl.Float64,
                }
            ),
            dropped,
            dropped_symbols,
        )
    return (
        pl.DataFrame(rows).sort("symbol", "time", maintain_order=True),
        dropped,
        dropped_symbols,
    )


def canonical_bars(bars: pl.DataFrame) -> pl.DataFrame:
    """Validate, sort and de-duplicate canonical bars.

    Bars that fail field validation are dropped; see
    :func:`_clean_canonical_bars` for the invalid-bar rule.
    """
    frame, _, _ = _clean_canonical_bars(bars)
    return frame


def resample_minute_bars(
    minute_bars: pl.DataFrame,
    timeframe: str,
    *,
    alignment: str = "utc",
) -> pl.DataFrame:
    """Resample canonical minute bars to UTC- or KST-aligned closed bars.

    The final partial bucket is dropped per symbol: a bucket is complete only
    when its end is at or before one minute after the symbol's newest minute
    bar. KST alignment is fixed UTC+9 (KST has no daylight-saving time).
    """
    if timeframe not in _INTERVALS:
        raise ValueError(f"unsupported resample timeframe: {timeframe}")
    if alignment not in {"utc", "kst"}:
        raise ValueError("alignment must be 'utc' or 'kst'")
    bars = canonical_bars(minute_bars)
    if bars.is_empty():
        return bars
    duration, every, _ = _INTERVALS[timeframe]
    if alignment == "utc":
        offset = "0h"
    elif timeframe == "1d":
        offset = "15h"  # KST midnight is 15:00 UTC on the prior date.
    elif timeframe == "4h":
        offset = "3h"  # KST 00/04/08/12/16/20 are UTC 15/19/23/03/07/11.
    else:
        offset = "0h"
    grouped = (
        bars.sort("symbol", "time")
        .group_by_dynamic(
            "time",
            every=every,
            period=every,
            closed="left",
            label="left",
            group_by="symbol",
            offset=offset,
        )
        .agg(
            pl.col("open").first(),
            pl.col("high").max(),
            pl.col("low").min(),
            pl.col("close").last(),
            pl.col("volume").sum(),
            pl.col("value").sum(),
        )
        .sort("symbol", "time")
    )
    bounds = bars.group_by("symbol").agg(
        pl.col("time").min().alias("first_minute"),
        pl.col("time").max().alias("latest_minute"),
    )
    width = pl.duration(days=duration.days, seconds=duration.seconds)
    return (
        grouped.join(bounds, on="symbol", how="left")
        .filter(
            (pl.col("first_minute") <= pl.col("time"))
            & (
                pl.col("time") + width
                <= pl.col("latest_minute") + pl.duration(minutes=1)
            )
        )
        .drop("first_minute", "latest_minute")
    )


def _average_value(values: Sequence[float], end: int, window: int) -> float | None:
    if end + 1 < window:
        return None
    sample = values[end + 1 - window : end + 1]
    if len(sample) < window or any(not math.isfinite(value) for value in sample):
        return None
    return sum(sample) / window


def _forward_fields(
    closes: Sequence[float],
    breakout_index: int | None,
    *,
    windows: Sequence[int],
    drawdown_window: int,
) -> dict[str, object]:
    fields: dict[str, object] = {}
    for window in windows:
        value_key = f"forward_return_{window}"
        reason_key = f"forward_return_{window}_reason"
        if breakout_index is None:
            fields[value_key] = None
            fields[reason_key] = "not_completed"
            continue
        target = breakout_index + window
        if target < len(closes):
            fields[value_key] = closes[target] / closes[breakout_index] - 1.0
            fields[reason_key] = None
        else:
            fields[value_key] = None
            available = len(closes) - breakout_index - 1
            fields[reason_key] = f"only_{available}_bars_after_breakout"
    if breakout_index is None:
        fields["max_drawdown_after_breakout"] = None
        fields["max_drawdown_reason"] = "not_completed"
        return fields
    end = min(len(closes), breakout_index + drawdown_window + 1)
    if end <= breakout_index + 1:
        fields["max_drawdown_after_breakout"] = None
        fields["max_drawdown_reason"] = "no_bars_after_breakout"
        return fields
    peak = closes[breakout_index]
    drawdown = 0.0
    for close in closes[breakout_index + 1 : end]:
        peak = max(peak, close)
        drawdown = min(drawdown, close / peak - 1.0)
    fields["max_drawdown_after_breakout"] = drawdown
    fields["max_drawdown_reason"] = None
    return fields


def _pattern_record(
    handle: _Handle,
    *,
    symbol: str,
    timeframe: str,
    state: str,
    decision_index: int,
    breakout_index: int | None,
    times: Sequence[datetime],
    closes: Sequence[float],
    values: Sequence[float],
    liquidity_window: int,
    forward_windows: Sequence[int],
    drawdown_window: int,
) -> dict[str, object]:
    cup = handle.cup
    cup_length = handle.right_index - cup.left_index + 1
    handle_length = decision_index - handle.right_index
    depth = (cup.left_price - cup.bottom_price) / cup.left_price
    handle_depth = (handle.right_price - handle.low_price) / handle.right_price
    record: dict[str, object] = {
        "symbol": symbol,
        "timeframe": timeframe,
        "left_date": times[cup.left_index],
        "left_price": cup.left_price,
        "bottom_date": times[cup.bottom_index],
        "bottom_price": cup.bottom_price,
        "right_date": times[handle.right_index],
        "right_price": handle.right_price,
        "handle_date": times[handle.low_index],
        "handle_price": handle.low_price,
        "depth": depth,
        "handle_depth": handle_depth,
        "cup_bars": cup_length,
        "handle_bars": handle_length,
        "state": state,
        "decision_date": times[decision_index],
        "breakout_date": None if breakout_index is None else times[breakout_index],
        "breakout_close": None if breakout_index is None else closes[breakout_index],
        "average_value_20": _average_value(values, decision_index, 20),
        "prior_advance": cup.prior_advance,
    }
    record.update(
        _forward_fields(
            closes,
            breakout_index,
            windows=forward_windows,
            drawdown_window=drawdown_window,
        )
    )
    return {name: record.get(name) for name in PATTERN_COLUMNS}


def _scan_symbol(
    rows: Sequence[dict[str, object]],
    *,
    symbol: str,
    timeframe: str,
    left_lip_lookback: int,
    min_cup_depth: float,
    max_cup_depth: float,
    lip_tolerance: float,
    bottom_min_position: float,
    bottom_max_position: float,
    min_cup_bars: int,
    min_handle_bars: int,
    max_handle_bars: int,
    min_handle_depth: float,
    max_handle_depth: float,
    liquidity_window: int,
    min_average_value: float,
    prior_advance_min: float,
    prior_advance_bars: int,
    include_rejected: bool,
    forward_windows: Sequence[int],
    drawdown_window: int,
) -> list[dict[str, object]]:
    times = [_as_utc(row["time"]) for row in rows]
    highs = [_positive(row["high"], "high") for row in rows]
    lows = [_positive(row["low"], "low") for row in rows]
    closes = [_positive(row["close"], "close") for row in rows]
    values = [_nonnegative(row["value"], "value") for row in rows]
    cups: dict[int, _Cup] = {}
    low_heap: list[tuple[float, int, int]] = []
    high_heap: list[tuple[float, int, int]] = []
    wait_high_heap: list[tuple[float, int, int]] = []
    handles: list[_Handle] = []
    found: list[dict[str, object]] = []
    next_order = 0

    def emit(
        handle: _Handle, state: str, decision_index: int, breakout_index: int | None
    ) -> None:
        average = _average_value(values, decision_index, liquidity_window)
        if min_average_value > 0 and (average is None or average < min_average_value):
            return
        if handle.cup.prior_advance < prior_advance_min:
            if not include_rejected:
                return
            state = "rejected_prior_downtrend"
        found.append(
            _pattern_record(
                handle,
                symbol=symbol,
                timeframe=timeframe,
                state=state,
                decision_index=decision_index,
                breakout_index=breakout_index,
                times=times,
                closes=closes,
                values=values,
                liquidity_window=liquidity_window,
                forward_windows=forward_windows,
                drawdown_window=drawdown_window,
            )
        )

    def push_low(cup: _Cup) -> None:
        cup.low_token += 1
        heapq.heappush(low_heap, (-cup.bottom_price, cup.order, cup.low_token))

    def push_high(cup: _Cup) -> None:
        cup.high_token += 1
        cup.high_indexed = True
        threshold = cup.left_price * (1.0 - lip_tolerance)
        heapq.heappush(high_heap, (threshold, cup.order, cup.high_token))

    def invalidate_high(cup: _Cup) -> None:
        cup.high_token += 1
        cup.high_indexed = False

    def push_wait_high(cup: _Cup) -> None:
        cup.wait_high_token += 1
        heapq.heappush(wait_high_heap, (cup.left_price, cup.order, cup.wait_high_token))

    def invalidate_wait_high(cup: _Cup) -> None:
        cup.wait_high_token += 1

    def retire(cup: _Cup) -> None:
        cups.pop(cup.order, None)
        cup.low_token += 1
        invalidate_high(cup)
        invalidate_wait_high(cup)

    for index in range(len(rows)):
        high = highs[index]
        low = lows[index]
        close = closes[index]

        next_handles: list[_Handle] = []
        for handle in handles:
            length = index - handle.right_index
            if length > max_handle_bars:
                continue
            if low < handle.low_price:
                handle.low_price = low
                handle.low_index = index
            midpoint = (handle.cup.left_price + handle.cup.bottom_price) / 2.0
            if handle.low_price <= midpoint:
                continue
            handle_depth = (handle.right_price - handle.low_price) / handle.right_price
            if handle_depth > max_handle_depth:
                continue
            valid_handle = (
                length >= min_handle_bars and handle_depth >= min_handle_depth
            )
            if close > handle.right_price:
                if valid_handle:
                    emit(handle, "completed", index, index)
                # A close above the right lip ends the handle window whether or
                # not a valid pullback had formed first.
                continue
            if index == len(rows) - 1 and valid_handle:
                emit(handle, "forming", index, None)
            next_handles.append(handle)
        handles = next_handles

        triggered: dict[int, _Cup] = {}

        # A cup's bottom changes only on a lower low. Cups whose last lip touch
        # was too shallow or too early wait in this heap instead of being
        # rescanned; an equal or higher low cannot change either failure mode.
        while low_heap and low_heap[0][0] < -low:
            _, order, token = heapq.heappop(low_heap)
            cup = cups.get(order)
            if cup is None or cup.low_token != token:
                continue
            cup.bottom_price = low
            cup.bottom_index = index
            depth = (cup.left_price - cup.bottom_price) / cup.left_price
            if depth > max_cup_depth:
                retire(cup)
                continue
            cup.waiting_for_low = False
            invalidate_wait_high(cup)
            push_low(cup)
            triggered[order] = cup

        # While a cup is dormant, only a strictly higher high can end it. An
        # equal high is the already-evaluated shallow/early touch and cannot
        # change the result until a lower low updates the bottom first.
        while wait_high_heap and high > wait_high_heap[0][0]:
            _, order, token = heapq.heappop(wait_high_heap)
            cup = cups.get(order)
            if cup is None or cup.wait_high_token != token:
                continue
            if cup.waiting_for_low:
                retire(cup)

        # Active cups need no work on bars whose high stays below the lip band.
        while high_heap and high >= high_heap[0][0]:
            _, order, token = heapq.heappop(high_heap)
            cup = cups.get(order)
            if cup is None or cup.high_token != token:
                continue
            cup.high_indexed = False
            if not cup.waiting_for_low:
                triggered.setdefault(order, cup)

        for cup in sorted(triggered.values(), key=lambda item: item.order):
            if cup.order not in cups:
                continue
            depth = (cup.left_price - cup.bottom_price) / cup.left_price
            if depth > max_cup_depth:
                retire(cup)
                continue
            cup_bars = index - cup.left_index + 1
            lower_lip = cup.left_price * (1.0 - lip_tolerance)
            upper_lip = cup.left_price * (1.0 + lip_tolerance)
            potential_right = False
            higher_than_left = high > cup.left_price
            if higher_than_left:
                if high > upper_lip:
                    retire(cup)
                    continue
                if cup_bars >= min_cup_bars:
                    potential_right = True
                else:
                    # A higher high before a complete cup means the left lip
                    # was not the cup's governing local high.
                    retire(cup)
                    continue
            elif high >= lower_lip and cup_bars >= min_cup_bars:
                potential_right = True

            if potential_right:
                span = index - cup.left_index
                bottom_position = (cup.bottom_index - cup.left_index) / span
                valid_geometry = (
                    min_cup_depth <= depth <= max_cup_depth
                    and bottom_min_position <= bottom_position <= bottom_max_position
                )
                if valid_geometry:
                    handles.append(
                        _Handle(
                            cup=cup,
                            right_index=index,
                            right_price=high,
                            low_index=index,
                            low_price=high,
                        )
                    )
                    retire(cup)
                    continue
                if not higher_than_left and (
                    depth < min_cup_depth or bottom_position < bottom_min_position
                ):
                    # This failure can change only after a lower low moves the
                    # bottom deeper or later. Until then equal lip touches are
                    # exact repeats, so the cup is dormant in the low heap.
                    cup.waiting_for_low = True
                    invalidate_high(cup)
                    push_wait_high(cup)
                else:
                    # Invalid geometry at a higher high is terminal: that high
                    # cannot become an interior cup bar. A bottom already past
                    # the position window also remains past it at this touch.
                    retire(cup)
                    continue

            if cup.order in cups and not cup.waiting_for_low and not cup.high_indexed:
                push_high(cup)

        if index >= left_lip_lookback and high > max(
            highs[index - left_lip_lookback : index]
        ):
            prior_start = max(0, index - prior_advance_bars)
            prior_lows = lows[prior_start:index]
            prior_advance = high / min(prior_lows) - 1.0 if prior_lows else 0.0
            cup = _Cup(
                left_index=index,
                left_price=high,
                bottom_index=index,
                bottom_price=low,
                prior_advance=prior_advance,
                order=next_order,
            )
            next_order += 1
            cups[cup.order] = cup
            push_low(cup)
            push_high(cup)
    return found


def _validate_rules(
    left_lip_lookback: int,
    min_cup_depth: float,
    max_cup_depth: float,
    lip_tolerance: float,
    bottom_min_position: float,
    bottom_max_position: float,
    min_cup_bars: int,
    min_handle_bars: int,
    max_handle_bars: int,
    min_handle_depth: float,
    max_handle_depth: float,
    liquidity_window: int,
    min_average_value: float,
    prior_advance_min: float,
    prior_advance_bars: int,
) -> None:
    if left_lip_lookback < 1:
        raise ValueError("left_lip_lookback must be positive")
    if not 0 < min_cup_depth <= max_cup_depth < 1:
        raise ValueError("cup depths must satisfy 0 < min <= max < 1")
    if not 0 <= lip_tolerance < 1:
        raise ValueError("lip_tolerance must be in [0, 1)")
    if not 0 <= bottom_min_position <= bottom_max_position <= 1:
        raise ValueError("bottom positions must satisfy 0 <= min <= max <= 1")
    if min_cup_bars < 2:
        raise ValueError("min_cup_bars must be at least 2")
    if not 1 <= min_handle_bars <= max_handle_bars:
        raise ValueError("handle lengths must satisfy 1 <= min <= max")
    if not 0 <= min_handle_depth <= max_handle_depth < 1:
        raise ValueError("handle depths must satisfy 0 <= min <= max < 1")
    if liquidity_window < 1:
        raise ValueError("liquidity_window must be positive")
    if not math.isfinite(min_average_value) or min_average_value < 0:
        raise ValueError("min_average_value must be finite and non-negative")
    if not math.isfinite(prior_advance_min) or prior_advance_min < 0:
        raise ValueError("prior_advance_min must be finite and non-negative")
    if prior_advance_bars < 1:
        raise ValueError("prior_advance_bars must be positive")


def _deduplicate_right_lip(records: list[dict[str, object]]) -> list[dict[str, object]]:
    """Keep one pattern per (symbol, right-lip bar).

    Several left-lip candidates can share one right-lip bar; the survivor is
    the candidate whose right/left price ratio is closest to 1, with ties
    going to the earlier left lip. ``rejected_prior_downtrend`` rows are
    diagnostics: they never displace a forming or completed candidate for the
    same right-lip bar.
    """
    best: dict[tuple[str, object], tuple[bool, float, object, int]] = {}
    for position, record in enumerate(records):
        key = (str(record["symbol"]), record["right_date"])
        diagnostic = record["state"] == "rejected_prior_downtrend"
        gap = abs(record["right_price"] / record["left_price"] - 1.0)
        rank = (diagnostic, gap, record["left_date"], position)
        current = best.get(key)
        if current is None or rank < current:
            best[key] = rank
    survivors = {rank[3] for rank in best.values()}
    return [record for position, record in enumerate(records) if position in survivors]


def detect_patterns_detailed(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    state: str = "all",
    left_lip_lookback: int = 5,
    min_cup_depth: float = 0.12,
    max_cup_depth: float = 0.45,
    lip_tolerance: float = 0.05,
    bottom_min_position: float = 0.20,
    bottom_max_position: float = 0.80,
    min_cup_bars: int = 25,
    min_handle_bars: int = 3,
    max_handle_bars: int = 25,
    min_handle_depth: float = 0.03,
    max_handle_depth: float = 0.15,
    liquidity_window: int = 20,
    min_average_value: float = 0.0,
    prior_advance_min: float = 0.25,
    prior_advance_bars: int = 120,
    include_rejected: bool = False,
    forward_windows: Sequence[int] = (5, 10, 20),
    drawdown_window: int = 20,
) -> DetectionRun:
    """Detect patterns and report the market-level cleaning counts.

    Same contract as :func:`detect_patterns`, additionally returning the
    cleaned canonical bars (the baseline universe) and the counts of dropped
    invalid bars and skipped too-short symbols.
    """
    if state not in {"forming", "completed", "all"}:
        raise ValueError("state must be forming, completed or all")
    if sorted(forward_windows) != [5, 10, 20]:
        raise ValueError("forward_windows must be the contract windows (5, 10, 20)")
    _validate_rules(
        left_lip_lookback,
        min_cup_depth,
        max_cup_depth,
        lip_tolerance,
        bottom_min_position,
        bottom_max_position,
        min_cup_bars,
        min_handle_bars,
        max_handle_bars,
        min_handle_depth,
        max_handle_depth,
        liquidity_window,
        min_average_value,
        prior_advance_min,
        prior_advance_bars,
    )
    canonical, dropped_invalid, dropped_symbols = _clean_canonical_bars(bars)
    # A series shorter than this cannot contain even the smallest allowed
    # cup plus handle, so scanning it cannot produce a pattern.
    min_symbol_bars = left_lip_lookback + min_cup_bars + min_handle_bars
    records: list[dict[str, object]] = []
    symbols_skipped = 0
    present_symbols: set[str] = set()
    if not canonical.is_empty():
        for key, group in canonical.group_by("symbol", maintain_order=True):
            symbol = key[0] if isinstance(key, tuple) else key
            symbol = str(symbol)
            present_symbols.add(symbol)
            rows = list(group.iter_rows(named=True))
            if len(rows) < min_symbol_bars:
                symbols_skipped += 1
                continue
            records.extend(
                _scan_symbol(
                    rows,
                    symbol=symbol,
                    timeframe=timeframe,
                    left_lip_lookback=left_lip_lookback,
                    min_cup_depth=min_cup_depth,
                    max_cup_depth=max_cup_depth,
                    lip_tolerance=lip_tolerance,
                    bottom_min_position=bottom_min_position,
                    bottom_max_position=bottom_max_position,
                    min_cup_bars=min_cup_bars,
                    min_handle_bars=min_handle_bars,
                    max_handle_bars=max_handle_bars,
                    min_handle_depth=min_handle_depth,
                    max_handle_depth=max_handle_depth,
                    liquidity_window=liquidity_window,
                    min_average_value=min_average_value,
                    prior_advance_min=prior_advance_min,
                    prior_advance_bars=prior_advance_bars,
                    include_rejected=include_rejected,
                    forward_windows=forward_windows,
                    drawdown_window=drawdown_window,
                )
            )
    # A symbol whose every bar was invalid has an empty remaining series; it
    # is too short by the same rule even though it has no group to scan.
    symbols_skipped += len(dropped_symbols - present_symbols)
    skip_reason = "too_short" if symbols_skipped else None
    if state != "all":
        records = [record for record in records if record["state"] == state]
    records = _deduplicate_right_lip(records)
    if not records:
        patterns = pl.DataFrame(schema=PATTERN_SCHEMA)
    else:
        patterns = pl.DataFrame(records, schema=PATTERN_SCHEMA).sort(
            "symbol", "decision_date", "left_date", maintain_order=True
        )
    return DetectionRun(
        patterns=patterns,
        bars=canonical,
        dropped_invalid_bars=dropped_invalid,
        symbols_with_invalid_bars=len(dropped_symbols),
        symbols_skipped=symbols_skipped,
        skip_reason=skip_reason,
    )


def detect_patterns(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    state: str = "all",
    left_lip_lookback: int = 5,
    min_cup_depth: float = 0.12,
    max_cup_depth: float = 0.45,
    lip_tolerance: float = 0.05,
    bottom_min_position: float = 0.20,
    bottom_max_position: float = 0.80,
    min_cup_bars: int = 25,
    min_handle_bars: int = 3,
    max_handle_bars: int = 25,
    min_handle_depth: float = 0.03,
    max_handle_depth: float = 0.15,
    liquidity_window: int = 20,
    min_average_value: float = 0.0,
    prior_advance_min: float = 0.25,
    prior_advance_bars: int = 120,
    include_rejected: bool = False,
    forward_windows: Sequence[int] = (5, 10, 20),
    drawdown_window: int = 20,
) -> pl.DataFrame:
    """Detect cup-and-handle rows in canonical bars.

    The scan is causal: cups and handles are updated bar by bar, a completed
    state is decided on its breakout bar, and a forming state is decided only
    on the final available bar. Later bars are used exclusively to fill forward
    outcome columns for already-completed breakouts. Geometry that passes the
    cup and handle rules but fails the prior-uptrend rule is omitted unless
    ``include_rejected`` is true, in which case it is reported as
    ``rejected_prior_downtrend``. Invalid bars are dropped per symbol, one
    pattern survives per (symbol, right-lip bar), and symbols whose remaining
    series is too short are skipped; see :func:`detect_patterns_detailed` for
    the market-level counts.
    """
    return detect_patterns_detailed(
        bars,
        timeframe=timeframe,
        state=state,
        left_lip_lookback=left_lip_lookback,
        min_cup_depth=min_cup_depth,
        max_cup_depth=max_cup_depth,
        lip_tolerance=lip_tolerance,
        bottom_min_position=bottom_min_position,
        bottom_max_position=bottom_max_position,
        min_cup_bars=min_cup_bars,
        min_handle_bars=min_handle_bars,
        max_handle_bars=max_handle_bars,
        min_handle_depth=min_handle_depth,
        max_handle_depth=max_handle_depth,
        liquidity_window=liquidity_window,
        min_average_value=min_average_value,
        prior_advance_min=prior_advance_min,
        prior_advance_bars=prior_advance_bars,
        include_rejected=include_rejected,
        forward_windows=forward_windows,
        drawdown_window=drawdown_window,
    ).patterns


def _symbol_series(
    bars: pl.DataFrame, *, need_values: bool
) -> dict[str, tuple[list[datetime], list[float], list[float] | None]]:
    """Per-symbol (times, closes, values) lists from cleaned canonical bars."""
    series: dict[str, tuple[list[datetime], list[float], list[float] | None]] = {}
    for key, group in bars.group_by("symbol", maintain_order=True):
        symbol = key[0] if isinstance(key, tuple) else key
        rows = group.iter_rows(named=True)
        times: list[datetime] = []
        closes: list[float] = []
        values: list[float] | None = [] if need_values else None
        for row in rows:
            times.append(row["time"])
            closes.append(float(row["close"]))
            if values is not None:
                values.append(float(row["value"]))
        series[str(symbol)] = (times, closes, values)
    return series


def _baseline_return_20(
    series: dict[str, tuple[list[datetime], list[float], list[float] | None]],
    moment: datetime,
    *,
    liquidity_window: int,
    min_average_value: float,
    window: int = 20,
) -> float | None:
    """Equal-weight mean 20-bar forward return at ``moment`` across symbols.

    A symbol is eligible when it has a bar at exactly ``moment``, passes the
    same liquidity floor the detector applies at a decision bar, and has
    ``window`` bars after it. The return uses only bars up to ``moment`` plus
    ``window``, the same span the pattern's own forward return uses.
    """
    total = 0.0
    count = 0
    for times, closes, values in series.values():
        position = bisect_left(times, moment)
        if position >= len(times) or times[position] != moment:
            continue
        if min_average_value > 0:
            if values is None:
                continue
            average = _average_value(values, position, liquidity_window)
            if average is None or average < min_average_value:
                continue
        target = position + window
        if target >= len(closes):
            continue
        total += closes[target] / closes[position] - 1.0
        count += 1
    if count == 0:
        return None
    return total / count


def summarize_patterns(
    patterns: pl.DataFrame,
    *,
    market: str,
    timeframe: str,
    run: DetectionRun,
    liquidity_window: int = 20,
    min_average_value: float = 0.0,
) -> pl.DataFrame:
    """The descriptive per-run summary required by the CLI contract.

    ``run`` is the :class:`DetectionRun` that produced ``patterns``; its
    cleaned bars are the baseline universe and its counts fill the
    invalid-bar and skipped-symbol columns. The baseline compares each
    completed pattern's 20-bar forward return with the equal-weight average
    of every eligible symbol's 20-bar forward return from the same breakout
    date under the same liquidity floor.
    """
    completed = patterns.filter(pl.col("state") == "completed")
    returns = completed["forward_return_20"].drop_nulls()
    count = completed.height
    positive_share = None
    median = None
    if len(returns):
        positive_share = sum(1 for value in returns if value > 0) / len(returns)
        median = float(returns.median())

    evaluated = completed.filter(pl.col("forward_return_20").is_not_null())
    baseline_values: list[float] = []
    excess_values: list[float] = []
    baseline_reason = None
    if evaluated.height == 0:
        baseline_reason = (
            "no_completed_patterns" if count == 0 else "no_forward_return_20"
        )
    else:
        series = _symbol_series(run.bars, need_values=min_average_value > 0)
        breakout_dates = sorted(
            {row["breakout_date"] for row in evaluated.iter_rows(named=True)}
        )
        baselines = {
            moment: _baseline_return_20(
                series,
                moment,
                liquidity_window=liquidity_window,
                min_average_value=min_average_value,
            )
            for moment in breakout_dates
        }
        for row in evaluated.iter_rows(named=True):
            baseline = baselines[row["breakout_date"]]
            if baseline is None:
                continue
            baseline_values.append(baseline)
            excess_values.append(row["forward_return_20"] - baseline)
        if not baseline_values:
            baseline_reason = "no_eligible_baseline_symbols"

    return pl.DataFrame(
        [
            {
                "market": market,
                "timeframe": timeframe,
                "completed_patterns": count,
                "positive_return_20_share": positive_share,
                "median_return_20": median,
                "dropped_invalid_bars": run.dropped_invalid_bars,
                "symbols_with_invalid_bars": run.symbols_with_invalid_bars,
                "symbols_skipped": run.symbols_skipped,
                "skip_reason": run.skip_reason,
                "baseline_median_return_20": (
                    float(statistics.median(baseline_values))
                    if baseline_values
                    else None
                ),
                "excess_median_return_20": (
                    float(statistics.median(excess_values)) if excess_values else None
                ),
                "baseline_reason": baseline_reason,
            }
        ],
        schema=SUMMARY_SCHEMA,
    )


# --- read-only CLI boundary ---------------------------------------------------

_PI_DAILY_SQL = {
    "kr": """
        SELECT c.symbol, c.time,
               c.open::float8 AS open, c.high::float8 AS high,
               c.low::float8 AS low, c.close::float8 AS close,
               c.volume::float8 AS volume, c.value::float8 AS value
        FROM public.kr_candles_1d AS c
        WHERE c.venue = 'KRX'
          AND ($1::timestamptz IS NULL OR c.time >= $1)
        ORDER BY c.symbol, c.time
    """,
    "us": """
        SELECT c.symbol, c.time,
               c.open::float8 AS open, c.high::float8 AS high,
               c.low::float8 AS low, c.close::float8 AS close,
               c.volume::float8 AS volume, c.value::float8 AS value
        FROM public.us_candles_1d AS c
        WHERE ($1::timestamptz IS NULL OR c.time >= $1)
        ORDER BY c.symbol, c.time
    """,
    "upbit": """
        SELECT ci.venue_symbol AS symbol, c.time,
               c.open::float8 AS open, c.high::float8 AS high,
               c.low::float8 AS low, c.close::float8 AS close,
               c.base_volume::float8 AS volume, c.quote_volume::float8 AS value
        FROM public.crypto_candles_1d AS c
        JOIN public.crypto_instruments AS ci ON ci.id = c.instrument_id
        WHERE ci.venue = 'upbit' AND ci.product = 'spot'
          AND c.is_closed = TRUE
          AND ($1::timestamptz IS NULL OR c.time >= $1)
        ORDER BY symbol, c.time
    """,
}

_RESEARCH_RESAMPLE_SQL = """
    WITH minutes AS (
        SELECT symbol, time_utc, open, high, low, close, volume, quote_volume
        FROM crypto_minute_bars
        WHERE venue = $1 AND market = $2
          AND ($3::timestamptz IS NULL OR time_utc >= $3)
    ), buckets AS (
        SELECT symbol,
               date_bin($4::interval, time_utc, $5::timestamptz) AS time,
               open::float8 AS open, high::float8 AS high, low::float8 AS low,
               close::float8 AS close, volume::float8 AS volume,
               quote_volume::float8 AS value, time_utc
        FROM minutes
    ), aggregated AS (
        SELECT symbol, time,
               (array_agg(open ORDER BY time_utc))[1] AS open,
               max(high) AS high,
               min(low) AS low,
               (array_agg(close ORDER BY time_utc DESC))[1] AS close,
               sum(volume) AS volume,
               sum(value) AS value
        FROM buckets
        GROUP BY symbol, time
    ), bounds AS (
        SELECT symbol, min(time_utc) AS first_minute, max(time_utc) AS latest_minute
        FROM minutes
        GROUP BY symbol
    )
    SELECT aggregated.symbol, aggregated.time, aggregated.open, aggregated.high,
           aggregated.low, aggregated.close, aggregated.volume, aggregated.value
    FROM aggregated
    JOIN bounds USING (symbol)
    WHERE bounds.first_minute <= aggregated.time
      AND aggregated.time + $4::interval
          <= bounds.latest_minute + interval '1 minute'
      AND ($3::timestamptz IS NULL OR aggregated.time >= $3)
    ORDER BY aggregated.symbol, aggregated.time
"""


def _records_frame(records: Sequence[Any]) -> pl.DataFrame:
    rows = []
    for record in records:
        row = dict(record)
        rows.append({name: row[name] for name in BAR_COLUMNS})
    if not rows:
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
            }
        )
    return pl.DataFrame(rows)


def _since_datetime(since: date | None) -> datetime | None:
    return None if since is None else datetime.combine(since, day_time.min, UTC)


async def _read_pi_daily(market: str, since: date | None) -> pl.DataFrame:
    async with open_read_transaction(pi_read_transaction) as reader:
        records = await reader.fetch(_PI_DAILY_SQL[market], _since_datetime(since))
    return _records_frame(records)


async def _read_mirror_bars(
    market: str, timeframe: str, since: date | None
) -> pl.DataFrame:
    prefix = market if market in {"kr", "us"} else "crypto"
    table = f"public.{prefix}_candles_{timeframe}"
    venue_filter = {
        "binance": "AND venue = 'BINANCE_SPOT' AND market = 'USDT'",
        "upbit": "AND venue = 'UPBIT' AND market = 'KRW'",
    }.get(market, "")
    sql = f"""
        SELECT symbol, time,
               open::float8 AS open, high::float8 AS high,
               low::float8 AS low, close::float8 AS close,
               volume::float8 AS volume, value::float8 AS value
        FROM {table}
        WHERE ($1::timestamptz IS NULL OR time >= $1) {venue_filter}
        ORDER BY symbol, time
    """
    async with open_read_transaction(pi_read_transaction) as reader:
        records = await reader.fetch(sql, _since_datetime(since))
    return _records_frame(records)


async def _research_read_transaction() -> asyncpg.Connection:
    dsn = os.environ.get(RESEARCH_DSN_ENV)
    if not dsn:
        raise RuntimeError(f"{RESEARCH_DSN_ENV} is not set")
    try:
        connection = await asyncpg.connect(
            dsn, server_settings={"default_transaction_read_only": "on"}
        )
    except Exception:
        raise ConnectionError("research read database connection failed") from None
    return connection


async def _read_research_crypto(
    market: str, timeframe: str, since: date | None
) -> pl.DataFrame:
    duration, _, _ = _INTERVALS[timeframe]
    if market == "binance":
        venue, product = "BINANCE_SPOT", "USDT"
        origin = datetime(1970, 1, 1, tzinfo=UTC)
    elif market == "upbit":
        venue, product = "UPBIT", "KRW"
        # KST midnight (UTC+9) in UTC for daily/4h alignment. The phase is
        # irrelevant to 1h because one hour divides the UTC day.
        origin = datetime(1970, 1, 1, 15, tzinfo=UTC)
    else:
        raise ValueError(f"no research minute source for market {market}")
    connection = await _research_read_transaction()
    try:
        async with connection.transaction(readonly=True):
            records = await connection.fetch(
                _RESEARCH_RESAMPLE_SQL,
                venue,
                product,
                _since_datetime(since),
                duration,
                origin,
            )
    finally:
        await connection.close()
    return _records_frame(records)


async def load_bars(market: str, timeframe: str, since: date | None) -> pl.DataFrame:
    """Load canonical bars through the selected read-only boundary."""
    source = resolve_source()
    if market in {"kr", "us"}:
        if timeframe == "1d":
            return await _read_pi_daily(market, since)
        if timeframe in {"1h", "4h"} and source == "mirror":
            return await _read_mirror_bars(market, timeframe, since)
        raise ValueError(f"{market} {timeframe} is outside this task's data scope")
    if market == "upbit" and timeframe == "1d":
        return await _read_pi_daily(market, since)
    if (
        market in {"binance", "upbit"}
        and timeframe in {"4h", "1h"}
        and source == "mirror"
    ):
        return await _read_mirror_bars(market, timeframe, since)
    if market in {"binance", "upbit"} and timeframe in {"1d", "4h", "1h"}:
        return await _read_research_crypto(market, timeframe, since)
    raise ValueError(f"{market} {timeframe} is outside this task's data scope")


def _write_csv(frame: pl.DataFrame, target: Path | None) -> None:
    if target is None:
        frame.write_csv(sys.stdout)
    else:
        frame.write_csv(target)


async def run(args: argparse.Namespace) -> int:
    bars = await load_bars(args.market, args.timeframe, args.since)
    max_depth = 0.50 if args.market in {"upbit", "binance"} else 0.45
    detection = detect_patterns_detailed(
        bars,
        timeframe=args.timeframe,
        state="all",
        max_cup_depth=max_depth,
        min_average_value=args.liquidity_floor,
        include_rejected=args.include_rejected,
    )
    detected = detection.patterns
    summary = summarize_patterns(
        detected,
        market=args.market,
        timeframe=args.timeframe,
        run=detection,
        min_average_value=args.liquidity_floor,
    )
    selected = detected
    if args.state != "all":
        selected = detected.filter(pl.col("state") == args.state)
    _write_csv(selected, args.out)
    if args.out is None:
        summary.write_csv(sys.stderr)
    else:
        summary.write_csv(sys.stdout)
    return 0


def _parser(
    description: str = __doc__.splitlines()[0],
    rejected_help: str = "include geometry rejected by the prior-uptrend rule",
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--market", choices=("kr", "us", "upbit", "binance"), required=True
    )
    parser.add_argument("--timeframe", choices=("1d", "4h", "1h"), required=True)
    parser.add_argument("--since", type=date.fromisoformat, default=None)
    parser.add_argument(
        "--state", choices=("forming", "completed", "all"), default="all"
    )
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--include-rejected",
        action="store_true",
        help=rejected_help,
    )
    parser.add_argument(
        "--liquidity-floor",
        type=float,
        default=0.0,
        help="minimum 20-bar average traded value at the decision bar",
    )
    add_source_arguments(parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if (
        args.market in {"kr", "us"}
        and args.timeframe != "1d"
        and not args.compare_source
        and resolve_source(args.source) != "mirror"
    ):
        print("error: no intraday KR/US in this task", file=sys.stderr)
        return 2
    try:
        return run_comparing(lambda: run(args), args)
    except (RuntimeError, ValueError) as exc:
        # RuntimeError messages here name missing env keys but never print a DSN.
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
