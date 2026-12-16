"""Completed diamond detector and read-only history CLI."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import polars as pl

from .cup_handle import (
    SUMMARY_SCHEMA as CUP_SUMMARY_SCHEMA,
)
from .cup_handle import (
    DetectionRun,
    _average_value,
    _baseline_return_20,
    _clean_canonical_bars,
    _parser,
    _symbol_series,
    _write_csv,
    load_bars,
    load_pattern_bars,
)

_WINDOW = 20
_PRIOR_BARS = 20
_PRIOR_MOVE = 0.10
_ANCHORS = (
    "upper_left",
    "upper_apex",
    "upper_right",
    "lower_left",
    "lower_apex",
    "lower_right",
)
_DATE = pl.Datetime("us", "UTC")
PATTERN_SCHEMA = {
    "symbol": pl.String,
    "timeframe": pl.String,
    **{
        f"{anchor}_{suffix}": dtype
        for anchor in _ANCHORS
        for suffix, dtype in (("date", _DATE), ("price", pl.Float64))
    },
    "kind": pl.String,
    "state": pl.String,
    "direction": pl.String,
    "decision_date": _DATE,
    "breakout_date": _DATE,
    "breakout_close": pl.Float64,
    "height": pl.Float64,
    "height_pct": pl.Float64,
    "target": pl.Float64,
    "apex_stop": pl.Float64,
    "swing_stop": pl.Float64,
    "forward_return_20": pl.Float64,
    "forward_return_20_reason": pl.String,
    "baseline_return_20": pl.Float64,
    "excess_return_20": pl.Float64,
    "target_before_apex_stop": pl.Boolean,
    "target_before_swing_stop": pl.Boolean,
    "pullback": pl.Boolean,
}
SUMMARY_SCHEMA = {
    **CUP_SUMMARY_SCHEMA,
    "pullback_rate": pl.Float64,
    "target_before_apex_stop_rate": pl.Float64,
    "target_before_swing_stop_rate": pl.Float64,
}


@dataclass(frozen=True)
class _Swing:
    index: int
    price: float

    def project(self, right: _Swing, index: int) -> float:
        return right.price + (index - right.index) * (
            (right.price - self.price) / (right.index - self.index)
        )


@dataclass
class _Diamond:
    upper: tuple[_Swing, _Swing, _Swing]
    lower: tuple[_Swing, _Swing, _Swing]
    kind: str | None
    last_high: _Swing
    last_low: _Swing

    def boundaries(self, index: int) -> tuple[float, float]:
        return (
            self.upper[1].project(self.upper[2], index),
            self.lower[1].project(self.lower[2], index),
        )


def _geometry(
    peaks: deque[_Swing],
    troughs: deque[_Swing],
    bars: pl.DataFrame,
    closes: list[float],
    used_through: int,
) -> _Diamond | None:
    left_high, highest, right_high = peaks
    left_low, lowest, right_low = troughs
    start = min(left_high.index, left_low.index)
    if start <= used_through:
        return None
    if not (
        max(left_high.index, left_low.index) < min(highest.index, lowest.index)
        and max(highest.index, lowest.index) < min(right_high.index, right_low.index)
        and highest.price > max(left_high.price, right_high.price)
        and lowest.price < min(left_low.price, right_low.price)
    ):
        return None
    end = max(right_high.index, right_low.index)
    span = bars.slice(start, end - start + 1)
    if span["high"].max() != highest.price or span["low"].min() != lowest.price:
        return None
    kind = None
    # Measure the move ending immediately before the first pattern anchor.
    if start > _PRIOR_BARS:
        change = closes[start - 1] / closes[start - 1 - _PRIOR_BARS] - 1
        if change >= _PRIOR_MOVE:
            kind = "top"
        elif change <= -_PRIOR_MOVE:
            kind = "bottom"
    return _Diamond(tuple(peaks), tuple(troughs), kind, right_high, right_low)


class _Boundaries(Protocol):
    def boundaries(self, index: int) -> tuple[float, float]: ...


def _outcomes(
    diamond: _Boundaries,
    bars: pl.DataFrame,
    index: int,
    sign: int,
    target: float,
    apex_stop: float,
    swing_stop: float,
) -> dict[str, bool | None]:
    future = bars.slice(index + 1, _WINDOW)
    unresolved = False if future.height == _WINDOW else None
    apex_result = swing_result = pullback = None
    for offset, (high, low) in enumerate(future.select("high", "low").iter_rows(), 1):
        favorable, adverse = (high, low) if sign == 1 else (low, high)
        hit_target = sign * (favorable - target) >= 0
        # OHLC gives no ordering within a bar. Count a tie as stop first.
        if apex_result is None:
            if sign * (adverse - apex_stop) <= 0:
                apex_result = False
            elif hit_target:
                apex_result = True
        if swing_result is None:
            if sign * (adverse - swing_stop) <= 0:
                swing_result = False
            elif hit_target:
                swing_result = True
        boundary = diamond.boundaries(index + offset)[0 if sign == 1 else 1]
        if low <= boundary <= high:
            pullback = True
    return {
        "target_before_apex_stop": unresolved if apex_result is None else apex_result,
        "target_before_swing_stop": unresolved
        if swing_result is None
        else swing_result,
        "pullback": unresolved if pullback is None else pullback,
    }


def _record(
    diamond: _Diamond,
    bars: pl.DataFrame,
    index: int,
    sign: int,
    times: list[datetime],
    closes: list[float],
    include_outcomes: bool,
) -> dict[str, object]:
    close = closes[index]
    high, low = diamond.upper[1].price, diamond.lower[1].price
    height = high - low
    apex_stop = low if sign == 1 else high
    swing_stop = diamond.last_low.price if sign == 1 else diamond.last_high.price
    record = {
        "kind": diamond.kind,
        "state": "completed" if diamond.kind else "rejected_no_prior_trend",
        "direction": "bullish" if sign == 1 else "bearish",
        "decision_date": times[index],
        "breakout_date": times[index],
        "breakout_close": close,
        "height": height,
        "height_pct": 100 * height / close,
        "apex_stop": apex_stop,
        "swing_stop": swing_stop,
    }
    for name, swing in zip(_ANCHORS, (*diamond.upper, *diamond.lower), strict=True):
        record[f"{name}_date"] = times[swing.index]
        record[f"{name}_price"] = swing.price
    if not include_outcomes:
        return record
    target = close + sign * height
    available = len(closes) - index - 1
    record.update(
        target=target,
        forward_return_20=sign * (closes[index + _WINDOW] / close - 1)
        if available >= _WINDOW
        else None,
        forward_return_20_reason=f"only_{available}_bars_after_breakout"
        if available < _WINDOW
        else None,
    )
    return record | _outcomes(diamond, bars, index, sign, target, apex_stop, swing_stop)


def _scan(
    bars: pl.DataFrame,
    min_average_value: float,
    include_rejected: bool,
    include_outcomes: bool,
) -> list[dict[str, object]]:
    times, highs, lows, closes, values = (
        bars[column].to_list() for column in ("time", "high", "low", "close", "value")
    )
    peaks: deque[_Swing] = deque(maxlen=3)
    troughs: deque[_Swing] = deque(maxlen=3)
    active = None
    used_through = -1
    records = []

    for index in range(2, bars.height):
        # A pivot at index - 1 becomes observable on the current bar.
        previous = index - 1
        peak = highs[previous] > max(highs[previous - 1], highs[index])
        trough = lows[previous] < min(lows[previous - 1], lows[index])
        if peak:
            peaks.append(_Swing(previous, highs[previous]))
        if trough:
            troughs.append(_Swing(previous, lows[previous]))
        if (peak or trough) and len(peaks) == len(troughs) == 3:
            candidate = _geometry(peaks, troughs, bars, closes, used_through)
            if candidate is not None:
                active = candidate
        if active is None:
            continue
        if peak and peaks[-1].price < active.last_high.price:
            active.last_high = peaks[-1]
        if trough and troughs[-1].price > active.last_low.price:
            active.last_low = troughs[-1]
        upper, lower = active.boundaries(index)
        if upper <= lower:
            active = None
            continue
        close = closes[index]
        sign = 1 if close > upper else -1 if close < lower else 0
        if sign:
            if active.kind or include_rejected:
                average = _average_value(values, index, _WINDOW)
                if min_average_value == 0 or (
                    average is not None and average >= min_average_value
                ):
                    records.append(
                        _record(
                            active, bars, index, sign, times, closes, include_outcomes
                        )
                    )
            used_through = index
            active = None
        elif (
            highs[index] > active.upper[1].price or lows[index] < active.lower[1].price
        ):
            active = None
    return records


def detect_patterns_detailed(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    min_average_value: float = 0,
    include_rejected: bool = False,
    include_outcomes: bool = True,
) -> DetectionRun:
    """Find close-confirmed diamonds and compare signed returns to the market.

    Height is expressed in price units and percentage points of breakout close.
    Return and rate columns are fractions. Outcomes use up to 20 bars strictly
    after entry, and unresolved outcomes with shorter follow-up are null.
    """
    if min_average_value < 0:
        raise ValueError("min_average_value must be non-negative")
    canonical, dropped, invalid = _clean_canonical_bars(bars)
    rows = []
    skipped = set(invalid)
    for (symbol,), group in canonical.group_by("symbol", maintain_order=True):
        if group.height < 5:
            skipped.add(symbol)
            continue
        skipped.discard(symbol)
        rows.extend(
            {"symbol": symbol, "timeframe": timeframe, **record}
            for record in _scan(
                group, min_average_value, include_rejected, include_outcomes
            )
        )

    baselines = {}
    if include_outcomes and rows:
        series = _symbol_series(canonical, need_values=min_average_value > 0)
        for row in rows:
            if row["forward_return_20"] is None:
                continue
            moment = row["breakout_date"]
            if moment not in baselines:
                baselines[moment] = _baseline_return_20(
                    series,
                    moment,
                    liquidity_window=_WINDOW,
                    min_average_value=min_average_value,
                )
            baseline = baselines[moment]
            if baseline is not None:
                signed = baseline if row["direction"] == "bullish" else -baseline
                row["baseline_return_20"] = signed
                row["excess_return_20"] = row["forward_return_20"] - signed
    return DetectionRun(
        pl.DataFrame(rows, schema=PATTERN_SCHEMA),
        canonical,
        dropped,
        len(invalid),
        len(skipped),
        "too_short" if skipped else None,
    )


def detect_patterns(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    min_average_value: float = 0,
    include_rejected: bool = False,
) -> pl.DataFrame:
    return detect_patterns_detailed(
        bars,
        timeframe=timeframe,
        min_average_value=min_average_value,
        include_rejected=include_rejected,
    ).patterns


def summarize_patterns(
    run: DetectionRun, *, market: str, timeframe: str
) -> pl.DataFrame:
    completed = run.patterns.filter(pl.col("state") == "completed")
    returns = completed["forward_return_20"].drop_nulls()
    baseline = completed["baseline_return_20"]
    reason = None
    if completed.is_empty():
        reason = "no_completed_patterns"
    elif returns.is_empty():
        reason = "no_forward_return_20"
    elif baseline.drop_nulls().is_empty():
        reason = "no_eligible_baseline_symbols"
    return pl.DataFrame(
        [
            {
                "market": market,
                "timeframe": timeframe,
                "completed_patterns": completed.height,
                "positive_return_20_share": (returns > 0).mean(),
                "median_return_20": returns.median(),
                "dropped_invalid_bars": run.dropped_invalid_bars,
                "symbols_with_invalid_bars": run.symbols_with_invalid_bars,
                "symbols_skipped": run.symbols_skipped,
                "skip_reason": run.skip_reason,
                "baseline_median_return_20": baseline.median(),
                "excess_median_return_20": completed["excess_return_20"].median(),
                "baseline_reason": reason,
                "pullback_rate": completed["pullback"].mean(),
                "target_before_apex_stop_rate": completed[
                    "target_before_apex_stop"
                ].mean(),
                "target_before_swing_stop_rate": completed[
                    "target_before_swing_stop"
                ].mean(),
            }
        ],
        schema=SUMMARY_SCHEMA,
    )


async def run(args: argparse.Namespace) -> int:
    bars = await load_pattern_bars(
        args.market,
        args.timeframe,
        args.since,
        symbols=args.symbols,
        top_n=args.top_n,
        daily_loader=load_bars,
    )
    detection = detect_patterns_detailed(
        bars,
        timeframe=args.timeframe,
        min_average_value=args.liquidity_floor,
        include_rejected=args.include_rejected,
    )
    summary = summarize_patterns(
        detection, market=args.market, timeframe=args.timeframe
    )
    patterns = detection.patterns
    if args.state != "all":
        patterns = patterns.filter(pl.col("state") == args.state)
    _write_csv(patterns, args.out)
    summary.write_csv(sys.stderr if args.out is None else sys.stdout)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser(
        __doc__.splitlines()[0],
        "include completed geometry without a clear prior trend",
    ).parse_args(argv)
    try:
        return asyncio.run(run(args))
    except (RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
