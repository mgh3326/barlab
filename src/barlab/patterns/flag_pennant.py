"""Flag and pennant continuation detector and read-only history CLI."""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from datetime import datetime

import polars as pl

from .cup_handle import (
    SUMMARY_SCHEMA as CUP_SUMMARY_SCHEMA,
)
from .cup_handle import (
    DetectionRun,
    _average_value,
    _baseline_return_20,
    _clean_canonical_bars,
    _forward_fields,
    _parser,
    _symbol_series,
    _write_csv,
    load_bars,
    load_pattern_bars,
)
from .diamond import _Swing

_WINDOW = 20
_MAX_POLE_BARS = 10
_MIN_CONSOLIDATION_BARS = 2
_MIN_POLE_BARS = 3 * _MIN_CONSOLIDATION_BARS
_SLOPE_TOLERANCE = 0.20
_KINDS = ("flag", "pennant")
_DIRECTIONS = ("bullish", "bearish")
_STOPS = ("opposite", "midpoint")
_ANCHORS = (
    "pole_start",
    "pole_end",
    "upper_left",
    "upper_right",
    "lower_left",
    "lower_right",
)
_DATE = pl.Datetime("us", "UTC")
PATTERN_SCHEMA = {
    "symbol": pl.String,
    "timeframe": pl.String,
    "kind": pl.String,
    "state": pl.String,
    "direction": pl.String,
    "decision_date": _DATE,
    **{
        f"{anchor}_{suffix}": dtype
        for anchor in _ANCHORS
        for suffix, dtype in (("date", _DATE), ("price", pl.Float64))
    },
    "pole_length": pl.Float64,
    "pole_bars": pl.Int64,
    "pole_atr_20": pl.Float64,
    "consolidation_bars": pl.Int64,
    "breakout_date": _DATE,
    "breakout_close": pl.Float64,
    "upper_boundary": pl.Float64,
    "lower_boundary": pl.Float64,
    "target": pl.Float64,
    "bars_to_target": pl.Int64,
    "pullback": pl.Boolean,
    "forward_return_20": pl.Float64,
    "forward_return_20_reason": pl.String,
    "baseline_return_20": pl.Float64,
    "excess_return_20": pl.Float64,
    **{f"target_before_{stop}_stop": pl.Boolean for stop in _STOPS},
    **{f"{stop}_stop": pl.Float64 for stop in _STOPS},
    **{f"reward_risk_{stop}": pl.Float64 for stop in _STOPS},
}
SUMMARY_SCHEMA = {
    **CUP_SUMMARY_SCHEMA,
    "kind": pl.String,
    "direction": pl.String,
    "pullback_rate": pl.Float64,
    "median_bars_to_target": pl.Float64,
    **{f"target_before_{stop}_stop_rate": pl.Float64 for stop in _STOPS},
    **{f"median_reward_risk_{stop}": pl.Float64 for stop in _STOPS},
}


@dataclass(frozen=True)
class _Pole:
    start: _Swing
    end: _Swing
    sign: int
    atr: float

    @property
    def length(self) -> float:
        return self.sign * (self.end.price - self.start.price)

    @property
    def bars(self) -> int:
        return self.end.index - self.start.index


@dataclass(frozen=True)
class _Consolidation:
    upper: tuple[_Swing, _Swing]
    lower: tuple[_Swing, _Swing]
    kind: str

    def boundaries(self, index: int) -> tuple[float, float]:
        return (
            self.upper[0].project(self.upper[1], index),
            self.lower[0].project(self.lower[1], index),
        )


def _consolidation(
    end: int, highs: list[float], lows: list[float], sign: int
) -> _Consolidation | None:
    # Two consolidation bars determine the lines. Freeze them before testing
    # the next close so the breakout bar cannot influence its own boundary.
    left, right = end + 1, end + 2
    upper = (_Swing(left, highs[left]), _Swing(right, highs[right]))
    lower = (_Swing(left, lows[left]), _Swing(right, lows[right]))
    upper_slope = upper[1].price - upper[0].price
    lower_slope = lower[1].price - lower[0].price
    tolerance = _SLOPE_TOLERANCE * max(abs(upper_slope), abs(lower_slope))
    if sign * upper_slope < 0 and sign * lower_slope < 0:
        if abs(upper_slope - lower_slope) <= tolerance:
            return _Consolidation(upper, lower, "flag")
    if upper_slope < 0 < lower_slope:
        if abs(upper_slope + lower_slope) <= tolerance:
            return _Consolidation(upper, lower, "pennant")
    return None


def _within_retracement(
    pole: _Pole, index: int, highs: list[float], lows: list[float]
) -> bool:
    adverse = lows[index] if pole.sign == 1 else highs[index]
    return pole.sign * (pole.end.price - adverse) <= 0.5 * pole.length


def _outcomes(
    shape: _Consolidation,
    bars: pl.DataFrame,
    index: int,
    sign: int,
    target: float,
    stops: dict[str, float],
) -> dict[str, object]:
    future = bars.slice(index + 1, _WINDOW)
    results = dict.fromkeys(stops)
    pullback = None
    bars_to_target = None
    for offset, (high, low) in enumerate(future.select("high", "low").iter_rows(), 1):
        favorable, adverse = (high, low) if sign == 1 else (low, high)
        hit_target = sign * (favorable - target) >= 0
        if hit_target and bars_to_target is None:
            bars_to_target = offset
        for name, stop in stops.items():
            if results[name] is None:
                # A bar touching both is counted as stop first, as in diamond.
                if sign * (adverse - stop) <= 0:
                    results[name] = False
                elif hit_target:
                    results[name] = True
        upper, lower = shape.boundaries(index + offset)
        boundary = upper if sign == 1 else lower
        if low <= boundary <= high:
            pullback = True
    unresolved = False if future.height == _WINDOW else None
    return {
        "bars_to_target": bars_to_target,
        "pullback": unresolved if pullback is None else pullback,
        **{
            f"target_before_{name}_stop": unresolved if result is None else result
            for name, result in results.items()
        },
    }


def _record(
    pole: _Pole,
    shape: _Consolidation,
    bars: pl.DataFrame,
    times: list[datetime],
    closes: list[float],
    index: int,
    state: str,
    include_outcomes: bool,
) -> dict[str, object]:
    upper, lower = shape.boundaries(index)
    forming = state == "forming"
    breakout = None if forming else index
    record = {
        "kind": shape.kind,
        "state": state,
        "direction": "bullish" if pole.sign == 1 else "bearish",
        "decision_date": times[index],
        "pole_length": pole.length,
        "pole_bars": pole.bars,
        "pole_atr_20": pole.atr,
        "consolidation_bars": index - pole.end.index - (not forming),
        "breakout_date": None if forming else times[index],
        "breakout_close": None if forming else closes[index],
        "upper_boundary": upper,
        "lower_boundary": lower,
    }
    anchors = (pole.start, pole.end, *shape.upper, *shape.lower)
    for name, anchor in zip(_ANCHORS, anchors, strict=True):
        record[f"{name}_date"] = times[anchor.index]
        record[f"{name}_price"] = anchor.price
    if not forming:
        record["opposite_stop"] = lower if pole.sign == 1 else upper
    if not include_outcomes:
        return record
    forward = _forward_fields(closes, breakout, windows=(_WINDOW,), drawdown_window=0)
    raw_return = forward["forward_return_20"]
    record.update(
        forward_return_20=pole.sign * raw_return if raw_return is not None else None,
        forward_return_20_reason=forward["forward_return_20_reason"],
    )
    if not forming:
        close = closes[index]
        target = close + pole.sign * pole.length
        stops = {
            "opposite": record["opposite_stop"],
            "midpoint": (upper + lower) / 2,
        }
        record["target"] = target
        for name, stop in stops.items():
            record[f"{name}_stop"] = stop
            record[f"reward_risk_{name}"] = pole.length / abs(close - stop)
        record.update(_outcomes(shape, bars, index, pole.sign, target, stops))
    return record


def _scan(
    bars: pl.DataFrame,
    min_average_value: float,
    include_rejected: bool,
    include_outcomes: bool,
) -> list[dict[str, object]]:
    times, highs, lows, closes, values = (
        bars[column].to_list() for column in ("time", "high", "low", "close", "value")
    )
    # The ATR at the pole's starting close uses only true ranges known then.
    ranges = [0.0] + [
        max(highs[i], closes[i - 1]) - min(lows[i], closes[i - 1])
        for i in range(1, bars.height)
    ]
    records = []
    used_through = -1
    for end in range(_WINDOW + _MIN_POLE_BARS, bars.height - 2):
        for sign in (1, -1):
            shape = _consolidation(end, highs, lows, sign)
            if shape is None:
                continue
            candidates = []
            for span in range(_MIN_POLE_BARS, _MAX_POLE_BARS + 1):
                start = end - span
                if start < _WINDOW or start < used_through:
                    continue
                signed_closes = [sign * close for close in closes[start : end + 1]]
                if signed_closes[0] >= min(signed_closes[1:]) or signed_closes[
                    -1
                ] <= max(signed_closes[:-1]):
                    continue
                atr = sum(ranges[start - _WINDOW + 1 : start + 1]) / _WINDOW
                pole = _Pole(
                    _Swing(start, closes[start]), _Swing(end, closes[end]), sign, atr
                )
                if not all(
                    _within_retracement(pole, i, highs, lows)
                    for i in (end + 1, end + 2)
                ):
                    continue
                if pole.length >= 3 * atr or include_rejected:
                    candidates.append(pole)

            # Some durations share the same end and lines. Prefer qualified
            # poles and then the greatest move, keeping the shorter span on ties.
            candidates.sort(
                key=lambda pole: (pole.length >= 3 * pole.atr, pole.length),
                reverse=True,
            )
            for pole in candidates:
                state, index = _decision(pole, shape, highs, lows, closes)
                if state is None:
                    continue
                if pole.length < 3 * pole.atr:
                    if state == "forming":
                        continue
                    state = "rejected_weak_pole"
                average = _average_value(values, index, _WINDOW)
                if min_average_value == 0 or (
                    average is not None and average >= min_average_value
                ):
                    records.append(
                        _record(
                            pole,
                            shape,
                            bars,
                            times,
                            closes,
                            index,
                            state,
                            include_outcomes,
                        )
                    )
                if state == "completed":
                    used_through = index
                break
    return records


def _decision(
    pole: _Pole,
    shape: _Consolidation,
    highs: list[float],
    lows: list[float],
    closes: list[float],
) -> tuple[str | None, int]:
    right = pole.end.index + _MIN_CONSOLIDATION_BARS
    deadline = pole.end.index + pole.bars // 3 + 1
    last = len(closes) - 1
    upper, lower = shape.boundaries(right)
    if upper <= lower:
        return None, right
    for index in range(right + 1, min(last, deadline) + 1):
        upper, lower = shape.boundaries(index)
        if upper <= lower:
            return None, index
        close = closes[index]
        favorable, adverse = (upper, lower) if pole.sign == 1 else (lower, upper)
        if pole.sign * (close - favorable) > 0:
            return "completed", index
        if (
            index == deadline
            or pole.sign * (close - adverse) < 0
            or not _within_retracement(pole, index, highs, lows)
        ):
            return None, index
    return "forming", last


def detect_patterns_detailed(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    min_average_value: float = 0,
    include_rejected: bool = False,
    include_outcomes: bool = True,
) -> DetectionRun:
    """Find continuation patterns from close-to-close poles and OHLC boundaries."""
    if min_average_value < 0:
        raise ValueError("min_average_value must be non-negative")
    canonical, dropped, invalid = _clean_canonical_bars(bars)
    rows = []
    skipped = set(invalid)
    for (symbol,), group in canonical.group_by("symbol", maintain_order=True):
        if group.height < _WINDOW + _MIN_POLE_BARS + 1 + _MIN_CONSOLIDATION_BARS:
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
            forward = row["forward_return_20"]
            if forward is None:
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
                row["excess_return_20"] = forward - signed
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
    """Summarize signed returns and 20-bar outcomes by kind and direction.

    Time to target measures the first price touch independently of either stop.
    """
    rows = []
    for kind in _KINDS:
        for direction in _DIRECTIONS:
            completed = run.patterns.filter(
                (pl.col("state") == "completed")
                & (pl.col("kind") == kind)
                & (pl.col("direction") == direction)
            )
            returns = completed["forward_return_20"].drop_nulls()
            baseline = completed["baseline_return_20"]
            reason = None
            if completed.is_empty():
                reason = "no_completed_patterns"
            elif returns.is_empty():
                reason = "no_forward_return_20"
            elif baseline.drop_nulls().is_empty():
                reason = "no_eligible_baseline_symbols"
            rows.append(
                {
                    "market": market,
                    "timeframe": timeframe,
                    "kind": kind,
                    "direction": direction,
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
                    "median_bars_to_target": completed["bars_to_target"].median(),
                    **{
                        f"target_before_{stop}_stop_rate": completed[
                            f"target_before_{stop}_stop"
                        ].mean()
                        for stop in _STOPS
                    },
                    **{
                        f"median_reward_risk_{stop}": completed[
                            f"reward_risk_{stop}"
                        ].median()
                        for stop in _STOPS
                    },
                }
            )
    return pl.DataFrame(rows, schema=SUMMARY_SCHEMA)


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
        "include breakouts whose pole falls below the 3 ATR minimum",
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
