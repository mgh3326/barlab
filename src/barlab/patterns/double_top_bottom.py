"""Double-bottom and double-top detector with a read-only history CLI."""

from __future__ import annotations

import argparse
import asyncio
import math
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from itertools import product

import polars as pl

from barlab.kr_swing.rules import ROUND_TRIP_COST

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
from .diamond import _PRIOR_BARS, _PRIOR_MOVE, _WINDOW

_RIM_TOLERANCE = 0.05
_DEFAULT_RIM_TOLERANCE = 2 * _RIM_TOLERANCE
_RETEST_WINDOW = 10
_DEFAULT_PIVOT_ORDER = 5
_DEFAULT_MIN_LOW_SEPARATION = 5
_DEFAULT_ATR_PERIOD = 14
_DEFAULT_MIN_HEIGHT_ATR = 1.0
# Candidate pairs are counted once under the first rule they fail, in this order.
REJECTION_REASONS = (
    "no_pivot",
    "too_close",
    "too_shallow_atr",
    "rim_mismatch",
    "no_prior_trend",
    "no_breakout",
)
_NAMED_COMBINATIONS = ("adam_adam", "adam_eve", "eve_adam", "eve_eve")
_COMBINATIONS = (*_NAMED_COMBINATIONS, "ambiguous")
_SWEEP_PIVOT_ORDERS = (3, 5)
_SWEEP_MIN_LOW_SEPARATIONS = (5, 10)
_SWEEP_MIN_HEIGHT_ATRS = (1.0, 1.5, 2.0)
_SWEEP_RIM_TOLERANCES = (_RIM_TOLERANCE, 2 * _RIM_TOLERANCE)
_DATE = pl.Datetime("us", "UTC")
PATTERN_SCHEMA = {
    "symbol": pl.String,
    "timeframe": pl.String,
    "kind": pl.String,
    "direction": pl.String,
    "state": pl.String,
    "decision_date": _DATE,
    "left_date": _DATE,
    "left_price": pl.Float64,
    "left_shape": pl.String,
    "left_near_count": pl.Int64,
    "left_near_share": pl.Float64,
    "right_date": _DATE,
    "right_price": pl.Float64,
    "right_shape": pl.String,
    "right_near_count": pl.Int64,
    "right_near_share": pl.Float64,
    "neckline_date": _DATE,
    "neckline": pl.Float64,
    "height": pl.Float64,
    "combination": pl.String,
    "breakout_date": _DATE,
    "breakout_close": pl.Float64,
    "entry_style": pl.String,
    "filled": pl.Boolean,
    "entry_date": _DATE,
    "entry_price": pl.Float64,
    "stop": pl.Float64,
    "minimum_target": pl.Float64,
    "maximum_target": pl.Float64,
    "minimum_before_stop": pl.Boolean,
    "maximum_before_stop": pl.Boolean,
    "net_r": pl.Float64,
    "excluded_tiny_risk": pl.Boolean,
    "pullback": pl.Boolean,
    "forward_return_20": pl.Float64,
    "forward_return_20_reason": pl.String,
    "baseline_return_20": pl.Float64,
    "excess_return_20": pl.Float64,
}
SUMMARY_SCHEMA = {
    **CUP_SUMMARY_SCHEMA,
    "combination": pl.String,
    "entry_style": pl.String,
    "filled_entries": pl.Int64,
    "fill_rate": pl.Float64,
    "minimum_before_stop_rate": pl.Float64,
    "maximum_before_stop_rate": pl.Float64,
    "expectancy_r": pl.Float64,
    "r_samples": pl.Int64,
    "excluded_tiny_risk": pl.Int64,
    **{f"rejected_{reason}": pl.Int64 for reason in REJECTION_REASONS},
    "adam_share_cut": pl.Float64,
    "eve_share_cut": pl.Float64,
    "pullback_rate": pl.Float64,
}
SWEEP_SCHEMA = {
    "market": pl.String,
    "timeframe": pl.String,
    "pivot_order": pl.Int64,
    "min_low_separation": pl.Int64,
    "min_height_atr": pl.Float64,
    "rim_tolerance": pl.Float64,
    "completed": pl.Int64,
    **{name: pl.Int64 for name in _NAMED_COMBINATIONS},
    "expectancy_a": pl.Float64,
}


@dataclass
class DoubleReversalRun(DetectionRun):
    adam_share_cut: float | None
    eve_share_cut: float | None
    rejection_counts: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(REJECTION_REASONS, 0)
    )


@dataclass(frozen=True)
class _Pair:
    left: int
    right: int
    neckline: int
    left_start: int
    has_prior_trend: bool


def _swing_measure(
    lows: list[float], pivot: int, other: int, height: float
) -> tuple[int, float]:
    half_width = max(3, abs(other - pivot) // 4)
    start = max(0, pivot - half_width)
    end = min(len(lows), pivot + half_width + 1)
    near = sum(price - lows[pivot] <= 0.25 * height for price in lows[start:end])
    return near, near / (end - start)


def _is_pivot_low(lows: list[float], pivot: int, order: int, end: int) -> bool:
    start = max(0, pivot - order)
    stop = min(end, pivot + order + 1)
    floor = lows[pivot]
    return all(floor <= lows[index] for index in range(start, stop))


def _true_ranges(
    highs: list[float], lows: list[float], closes: list[float]
) -> list[float]:
    ranges = [highs[0] - lows[0]]
    for index in range(1, len(highs)):
        previous_close = closes[index - 1]
        ranges.append(
            max(
                highs[index] - lows[index],
                abs(highs[index] - previous_close),
                abs(lows[index] - previous_close),
            )
        )
    return ranges


def _atr_at(ranges: list[float], index: int, period: int) -> float | None:
    start = index - period + 1
    if start < 0:
        return None
    return sum(ranges[start : index + 1]) / period


def _rejection_reason(
    lows: list[float],
    highs: list[float],
    ranges: list[float],
    pair: _Pair,
    *,
    end: int,
    pivot_order: int,
    min_low_separation: int,
    atr_period: int,
    min_height_atr: float,
    rim_tolerance: float,
) -> str | None:
    """Return the first rule a candidate pair fails, in REJECTION_REASONS order."""
    if not (
        _is_pivot_low(lows, pair.left, pivot_order, end)
        and _is_pivot_low(lows, pair.right, pivot_order, end)
    ):
        return "no_pivot"
    if pair.right - pair.left < min_low_separation:
        return "too_close"
    atr = _atr_at(ranges, pair.right, atr_period)
    height = highs[pair.neckline] - min(lows[pair.left], lows[pair.right])
    if atr is None or height < min_height_atr * atr:
        return "too_shallow_atr"
    if abs(lows[pair.right] - lows[pair.left]) > abs(lows[pair.left]) * rim_tolerance:
        return "rim_mismatch"
    if not pair.has_prior_trend:
        return "no_prior_trend"
    return None


def _fixed_shape(count: int, share: float) -> str:
    """Preserve the single-pattern classification when no calibration is available."""
    if share <= 1 / 3:
        return "adam"
    if share >= 2 / 3:
        return "eve"
    return "ambiguous"


def _calibrate_shapes(
    rows: list[dict[str, object]],
) -> tuple[float | None, float | None]:
    # Each completed pair contributes two swings, independent of its fills.
    shares = pl.Series(
        [
            row[f"{side}_near_share"]
            for row in rows
            if row.get("entry_style") == "a"
            for side in ("left", "right")
        ],
        dtype=pl.Float64,
    )
    adam = eve = None
    if len(shares) >= 4:
        adam = shares.quantile(1 / 3, interpolation="linear")
        eve = shares.quantile(2 / 3, interpolation="linear")

    for row in rows:
        for side in ("left", "right"):
            share = row[f"{side}_near_share"]
            if adam is None or eve is None:
                shape = _fixed_shape(row[f"{side}_near_count"], share)
            elif share < adam or (share == adam and adam < eve):
                shape = "adam"
            elif share > eve or (share == eve and adam < eve):
                shape = "eve"
            else:
                shape = "ambiguous"
            row[f"{side}_shape"] = shape
        combination = f"{row['left_shape']}_{row['right_shape']}"
        row["combination"] = (
            combination if combination in _COMBINATIONS else "ambiguous"
        )
    return adam, eve


def _observed_tick(bars: pl.DataFrame) -> float:
    """Infer the zero-based decimal price grid from the symbol's available OHLC."""
    numerator, denominator = 0, 1
    for column in ("open", "high", "low", "close"):
        for price in bars[column].unique():
            value = Fraction(str(price))
            common = math.lcm(denominator, value.denominator)
            numerator = math.gcd(
                numerator * (common // denominator),
                value.numerator * (common // value.denominator),
            )
            denominator = common
    return numerator / denominator


def _scan(
    bars: pl.DataFrame,
    sign: int,
    tick: float,
    floor: float,
    include_rejected: bool,
    round_trip_cost: float,
    pivot_order: int,
    min_low_separation: int,
    atr_period: int,
    min_height_atr: float,
    rim_tolerance: float,
    rejection_counts: dict[str, int],
    include_outcomes: bool,
) -> Iterator[dict[str, object]]:
    """Scan in signed prices, so a top is a reflected bottom."""
    times, values = (bars[column].to_list() for column in ("time", "value"))
    favorable, adverse = ("high", "low") if sign == 1 else ("low", "high")
    highs, lows, closes = (
        [sign * price for price in bars[column]]
        for column in (favorable, adverse, "close")
    )
    ranges = _true_ranges(highs, lows, closes)
    originals = bars["close"].to_list()
    opens = [sign * price for price in bars["open"]]
    active = None
    previous_low = None
    flat_start = 0
    used_through = -1

    def reason_for(pair: _Pair, end: int) -> str | None:
        return _rejection_reason(
            lows,
            highs,
            ranges,
            pair,
            end=end,
            pivot_order=pivot_order,
            min_low_separation=min_low_separation,
            atr_period=atr_period,
            min_height_atr=min_height_atr,
            rim_tolerance=rim_tolerance,
        )

    def count_unresolved(pair: _Pair, end: int) -> None:
        reason = reason_for(pair, end)
        rejection_counts[reason or "no_breakout"] += 1

    def records(
        pair: _Pair, index: int, confirmed: bool
    ) -> Iterator[dict[str, object]]:
        neck = highs[pair.neckline]
        height = neck - min(lows[pair.left], lows[pair.right])
        stop = math.nextafter(lows[pair.right], -math.inf)
        reason = reason_for(pair, index + 1)
        if reason is not None:
            rejection_counts[reason] += 1
        elif not confirmed:
            rejection_counts["no_breakout"] += 1
        if reason in ("no_pivot", "too_close", "too_shallow_atr", "rim_mismatch"):
            state = "rejected_too_small"
        elif reason == "no_prior_trend":
            state = "rejected_no_prior_trend"
        else:
            state = "completed" if confirmed else "forming"
        common = {
            "kind": "bottom" if sign == 1 else "top",
            "direction": "bullish" if sign == 1 else "bearish",
            "state": state,
            "decision_date": times[index],
            "left_date": times[pair.left],
            "left_price": sign * lows[pair.left],
            "right_date": times[pair.right],
            "right_price": sign * lows[pair.right],
            "neckline_date": times[pair.neckline],
            "neckline": sign * neck,
            "height": height,
            "breakout_date": times[index] if confirmed else None,
            "breakout_close": originals[index] if confirmed else None,
            "stop": sign * stop,
        }
        if not include_outcomes:
            yield common
            return
        left_count, left_share = _swing_measure(lows, pair.left, pair.right, height)
        right_count, right_share = _swing_measure(lows, pair.right, pair.left, height)
        minimum, maximum = neck + 0.5 * height, neck + height
        common.update(
            left_near_count=left_count,
            left_near_share=left_share,
            right_near_count=right_count,
            right_near_share=right_share,
            minimum_target=sign * minimum,
            maximum_target=sign * maximum,
        )
        if state != "completed":
            yield common
            return
        pullback = any(
            lows[i] <= neck <= highs[i]
            for i in range(index + 1, min(index + _WINDOW + 1, bars.height))
        )
        yield from (
            common
            | {
                "entry_style": style,
                "pullback": pullback
                if pullback or index + _WINDOW < bars.height
                else None,
            }
            | _entry_outcomes(
                opens,
                highs,
                lows,
                closes,
                times,
                index,
                sign,
                style,
                neck,
                stop,
                minimum,
                maximum,
                round_trip_cost,
                tick,
            )
            for style in ("a", "b")
        )

    for index in range(1, bars.height):
        if lows[index] != lows[index - 1]:
            # A flat trough becomes observable when price rises from it.
            if (
                flat_start > used_through
                and flat_start > 0
                and (lows[flat_start] < min(lows[flat_start - 1], lows[index]))
            ):
                right = (flat_start + index - 1) // 2
                if (
                    previous_low is not None
                    and previous_low > used_through
                    and right - previous_low > 1
                ):
                    left = previous_low
                    neck = max(range(left + 1, right), key=highs.__getitem__)
                    if highs[neck] > max(lows[left], lows[right]):
                        rim_ok = (
                            abs(lows[right] - lows[left])
                            <= abs(lows[left]) * rim_tolerance
                        )
                        if not rim_ok:
                            candidate = _Pair(left, right, neck, 0, True)
                            reason = reason_for(
                                candidate,
                                min(bars.height, right + pivot_order + 1),
                            )
                            rejection_counts[reason or "rim_mismatch"] += 1
                        else:
                            left_start = next(
                                (
                                    i + 1
                                    for i in range(left - 1, used_through, -1)
                                    if highs[i] >= highs[neck]
                                ),
                                used_through + 1,
                            )
                            # Apply the diamond trend rule before the first swing.
                            prior = left_start > _PRIOR_BARS and (
                                sign
                                * (
                                    originals[left_start - 1]
                                    / originals[left_start - 1 - _PRIOR_BARS]
                                    - 1
                                )
                                <= -_PRIOR_MOVE
                            )
                            if include_outcomes or right - left >= min_low_separation:
                                if active is not None:
                                    count_unresolved(active, index + 1)
                                active = _Pair(left, right, neck, left_start, prior)
                            else:
                                rejection_counts["too_close"] += 1
                previous_low = right
            flat_start = index

        if active is None:
            continue
        if lows[index] < lows[active.right]:
            count_unresolved(active, index + 1)
            active = None
            continue
        # Evidence waits for the full right-side window. The legacy outcome
        # scan preserves its breakout convention for existing callers.
        right_confirmed = include_outcomes or index >= active.right + pivot_order
        confirmed = right_confirmed and closes[index] > highs[active.neckline]
        if confirmed or index == bars.height - 1:
            if floor == 0 or (_average_value(values, index, _WINDOW) or 0) >= floor:
                for row in records(active, index, confirmed):
                    if (
                        row["state"] == "rejected_too_small"
                        or active.has_prior_trend
                        or include_rejected
                    ):
                        yield row
            if confirmed:
                used_through = index
                active = None


def _entry_outcomes(
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    times: list[datetime],
    breakout: int,
    sign: int,
    style: str,
    neck: float,
    stop: float,
    minimum: float,
    maximum: float,
    round_trip_cost: float,
    tick: float,
) -> dict[str, object]:
    first = breakout + 1
    if style == "a":
        if first == len(closes):
            return {"forward_return_20_reason": "no_next_open"}
        entry_index = first
        entry = opens[first]
    else:
        end = min(first + _RETEST_WINDOW, len(closes))
        entry_index = next((i for i in range(first, end) if lows[i] < neck), None)
        if entry_index is None:
            return {
                "filled": False if end == first + _RETEST_WINDOW else None,
                "forward_return_20_reason": "unfilled"
                if end == first + _RETEST_WINDOW
                else "incomplete_fill_window",
            }
        entry = neck

    horizon = entry_index + _WINDOW
    complete = horizon < len(closes)
    result = {
        "filled": True,
        "entry_date": times[entry_index],
        "entry_price": sign * entry,
        "forward_return_20": (closes[horizon] - entry) / abs(entry)
        if complete
        else None,
        "forward_return_20_reason": None if complete else "incomplete_outcome_window",
    }
    risk = entry - stop
    tiny_risk = risk < max(tick, 0.002 * abs(entry))
    result["excluded_tiny_risk"] = tiny_risk
    if risk <= 0:
        return result

    # Targets already crossed by the next open are marketable at entry.
    minimum_hit = True if entry >= minimum else None
    maximum_hit = True if entry >= maximum else None
    minimum_exit = max(minimum, entry)
    half_taken = minimum_hit is True
    gross = 0.0 if maximum_hit else None
    for i in range(entry_index, min(horizon + 1, len(closes))):
        # A same-bar stop wins. A limit fill can occur after the favorable
        # extreme, so only its adverse extreme is usable on the fill bar.
        stopped = lows[i] <= stop
        favorable = highs[i] if style == "a" or i > entry_index else -math.inf
        if minimum_hit is None:
            minimum_hit = False if stopped else True if favorable >= minimum else None
        if maximum_hit is None:
            maximum_hit = False if stopped else True if favorable >= maximum else None
        if gross is not None:
            continue
        if half_taken and lows[i] <= entry:
            gross = 0.5 * (minimum_exit + min(entry, opens[i])) - entry
        elif not half_taken and stopped:
            gross = min(stop, opens[i]) - entry
        elif favorable >= maximum:
            gross = 0.5 * (minimum_exit + maximum) - entry
        elif favorable >= minimum:
            half_taken = True
    if gross is None and complete:
        gross = (
            0.5 * (minimum_exit + closes[horizon]) - entry
            if half_taken
            else closes[horizon] - entry
        )
    result.update(
        minimum_before_stop=False if complete and minimum_hit is None else minimum_hit,
        maximum_before_stop=False if complete and maximum_hit is None else maximum_hit,
        net_r=(gross - abs(entry) * round_trip_cost) / risk
        if gross is not None and not tiny_risk
        else None,
    )
    return result


def detect_patterns_detailed(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    min_average_value: float = 0,
    include_rejected: bool = False,
    round_trip_cost: float = float(ROUND_TRIP_COST),
    pivot_order: int = _DEFAULT_PIVOT_ORDER,
    min_low_separation: int = _DEFAULT_MIN_LOW_SEPARATION,
    atr_period: int = _DEFAULT_ATR_PERIOD,
    min_height_atr: float = _DEFAULT_MIN_HEIGHT_ATR,
    rim_tolerance: float = _DEFAULT_RIM_TOLERANCE,
    include_outcomes: bool = True,
) -> DoubleReversalRun:
    """Return one row per completed entry style or per forming/rejected pair.

    Returns and costs are fractions. Outcomes run from entry through the
    close 20 bars later, the mark for any position still open. The baseline
    uses the existing market close-to-close return from the entry date.
    With include_outcomes=False, emit one row per pair after full pivot confirmation.
    Rejection counts classify each candidate pair under the first rule it
    fails, in ``REJECTION_REASONS`` order.
    """
    if min_average_value < 0:
        raise ValueError("min_average_value must be non-negative")
    if not math.isfinite(round_trip_cost) or round_trip_cost < 0:
        raise ValueError("round_trip_cost must be finite and non-negative")
    if pivot_order < 0:
        raise ValueError("pivot_order must be non-negative")
    if min_low_separation < 0:
        raise ValueError("min_low_separation must be non-negative")
    if atr_period < 1:
        raise ValueError("atr_period must be at least 1")
    if not math.isfinite(min_height_atr) or min_height_atr < 0:
        raise ValueError("min_height_atr must be finite and non-negative")
    if not math.isfinite(rim_tolerance) or rim_tolerance < 0:
        raise ValueError("rim_tolerance must be finite and non-negative")
    canonical, dropped, invalid = _clean_canonical_bars(bars)
    rows = []
    skipped = set(invalid)
    rejection_counts = dict.fromkeys(REJECTION_REASONS, 0)
    for (symbol,), group in canonical.group_by("symbol", maintain_order=True):
        if group.height < 5:
            skipped.add(symbol)
            continue
        skipped.discard(symbol)
        tick = _observed_tick(group) if include_outcomes else 0.0
        for sign in (1, -1):
            rows.extend(
                {"symbol": symbol, "timeframe": timeframe, **row}
                for row in _scan(
                    group,
                    sign,
                    tick,
                    min_average_value,
                    include_rejected,
                    round_trip_cost,
                    pivot_order,
                    min_low_separation,
                    atr_period,
                    min_height_atr,
                    rim_tolerance,
                    rejection_counts,
                    include_outcomes,
                )
            )
    if not include_rejected:
        rows = [row for row in rows if row.get("state") != "rejected_too_small"]
    if include_outcomes and any(
        row.get("forward_return_20") is not None for row in rows
    ):
        series = _symbol_series(canonical, need_values=min_average_value > 0)
        baselines = {}
        for row in rows:
            if row.get("forward_return_20") is None:
                continue
            moment = row["entry_date"]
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
    adam, eve = _calibrate_shapes(rows) if include_outcomes else (None, None)
    return DoubleReversalRun(
        patterns=pl.DataFrame(rows, schema=PATTERN_SCHEMA),
        bars=canonical,
        dropped_invalid_bars=dropped,
        symbols_with_invalid_bars=len(invalid),
        symbols_skipped=len(skipped),
        skip_reason="too_short" if skipped else None,
        adam_share_cut=adam,
        eve_share_cut=eve,
        rejection_counts=rejection_counts,
    )


def detect_patterns(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    min_average_value: float = 0,
    include_rejected: bool = False,
    round_trip_cost: float = float(ROUND_TRIP_COST),
    pivot_order: int = _DEFAULT_PIVOT_ORDER,
    min_low_separation: int = _DEFAULT_MIN_LOW_SEPARATION,
    atr_period: int = _DEFAULT_ATR_PERIOD,
    min_height_atr: float = _DEFAULT_MIN_HEIGHT_ATR,
    rim_tolerance: float = _DEFAULT_RIM_TOLERANCE,
) -> pl.DataFrame:
    return detect_patterns_detailed(
        bars,
        timeframe=timeframe,
        min_average_value=min_average_value,
        include_rejected=include_rejected,
        round_trip_cost=round_trip_cost,
        pivot_order=pivot_order,
        min_low_separation=min_low_separation,
        atr_period=atr_period,
        min_height_atr=min_height_atr,
        rim_tolerance=rim_tolerance,
    ).patterns


def summarize_patterns(
    run: DoubleReversalRun, *, market: str, timeframe: str
) -> pl.DataFrame:
    completed = run.patterns.filter(pl.col("state") == "completed")
    rows = []
    for combination, style in product(_COMBINATIONS, ("a", "b")):
        group = completed.filter(
            (pl.col("combination") == combination) & (pl.col("entry_style") == style)
        )
        returns = group["forward_return_20"].drop_nulls()
        baseline = group["baseline_return_20"].drop_nulls()
        reason = None
        if group.is_empty():
            reason = "no_completed_patterns"
        elif returns.is_empty():
            reason = "no_forward_return_20"
        elif baseline.is_empty():
            reason = "no_eligible_baseline_symbols"
        rows.append(
            {
                "market": market,
                "timeframe": timeframe,
                "combination": combination,
                "entry_style": style,
                "completed_patterns": group.height,
                "filled_entries": group["filled"].fill_null(False).sum(),
                "fill_rate": group["filled"].mean(),
                "positive_return_20_share": (returns > 0).mean(),
                "median_return_20": returns.median(),
                "dropped_invalid_bars": run.dropped_invalid_bars,
                "symbols_with_invalid_bars": run.symbols_with_invalid_bars,
                "symbols_skipped": run.symbols_skipped,
                "skip_reason": run.skip_reason,
                "baseline_median_return_20": baseline.median(),
                "excess_median_return_20": group["excess_return_20"].median(),
                "baseline_reason": reason,
                "pullback_rate": group["pullback"].mean(),
                "minimum_before_stop_rate": group["minimum_before_stop"].mean(),
                "maximum_before_stop_rate": group["maximum_before_stop"].mean(),
                "expectancy_r": group["net_r"].mean(),
                "r_samples": group["net_r"].count(),
                "excluded_tiny_risk": group["excluded_tiny_risk"].sum(),
                **{
                    f"rejected_{reason}": run.rejection_counts[reason]
                    for reason in REJECTION_REASONS
                },
                "adam_share_cut": run.adam_share_cut,
                "eve_share_cut": run.eve_share_cut,
            }
        )
    return pl.DataFrame(rows, schema=SUMMARY_SCHEMA)


def sweep_patterns(
    bars: pl.DataFrame,
    *,
    market: str,
    timeframe: str,
    min_average_value: float = 0,
    round_trip_cost: float = float(ROUND_TRIP_COST),
    atr_period: int = _DEFAULT_ATR_PERIOD,
) -> pl.DataFrame:
    """Run the sensitivity grid and report pair counts plus style-a expectancy."""
    rows = []
    for (
        pivot_order,
        min_low_separation,
        min_height_atr,
        rim_tolerance,
    ) in product(
        _SWEEP_PIVOT_ORDERS,
        _SWEEP_MIN_LOW_SEPARATIONS,
        _SWEEP_MIN_HEIGHT_ATRS,
        _SWEEP_RIM_TOLERANCES,
    ):
        run = detect_patterns_detailed(
            bars,
            timeframe=timeframe,
            min_average_value=min_average_value,
            round_trip_cost=round_trip_cost,
            pivot_order=pivot_order,
            min_low_separation=min_low_separation,
            atr_period=atr_period,
            min_height_atr=min_height_atr,
            rim_tolerance=rim_tolerance,
        )
        completed = run.patterns.filter(
            (pl.col("state") == "completed") & (pl.col("entry_style") == "a")
        )
        rows.append(
            {
                "market": market,
                "timeframe": timeframe,
                "pivot_order": pivot_order,
                "min_low_separation": min_low_separation,
                "min_height_atr": min_height_atr,
                "rim_tolerance": rim_tolerance,
                "completed": completed.height,
                **{
                    name: completed.filter(pl.col("combination") == name).height
                    for name in _NAMED_COMBINATIONS
                },
                "expectancy_a": completed["net_r"].mean(),
            }
        )
    return pl.DataFrame(rows, schema=SWEEP_SCHEMA)


async def run(args: argparse.Namespace) -> int:
    bars = await load_pattern_bars(
        args.market,
        args.timeframe,
        args.since,
        symbols=args.symbols,
        top_n=args.top_n,
        daily_loader=load_bars,
    )
    if getattr(args, "sweep", False):
        table = sweep_patterns(
            bars,
            market=args.market,
            timeframe=args.timeframe,
            min_average_value=args.liquidity_floor,
            round_trip_cost=args.round_trip_cost,
            atr_period=getattr(args, "atr_period", _DEFAULT_ATR_PERIOD),
        )
        table.write_csv(sys.stdout)
        if args.out is not None:
            table.write_csv(args.out)
        return 0
    detection = detect_patterns_detailed(
        bars,
        timeframe=args.timeframe,
        min_average_value=args.liquidity_floor,
        include_rejected=args.include_rejected,
        round_trip_cost=args.round_trip_cost,
        pivot_order=getattr(args, "pivot_order", _DEFAULT_PIVOT_ORDER),
        min_low_separation=getattr(
            args, "min_low_separation", _DEFAULT_MIN_LOW_SEPARATION
        ),
        atr_period=getattr(args, "atr_period", _DEFAULT_ATR_PERIOD),
        min_height_atr=getattr(args, "min_height_atr", _DEFAULT_MIN_HEIGHT_ATR),
        rim_tolerance=getattr(args, "rim_tolerance", _DEFAULT_RIM_TOLERANCE),
    )
    patterns = detection.patterns
    if args.state != "all":
        patterns = patterns.filter(pl.col("state") == args.state)
    _write_csv(patterns, args.out)
    summary = summarize_patterns(
        detection, market=args.market, timeframe=args.timeframe
    )
    summary.write_csv(sys.stderr if args.out is None else sys.stdout)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser(
        __doc__.splitlines()[0],
        "include pairs rejected by the prior-trend or minimum-size rule",
    )
    parser.add_argument(
        "--round-trip-cost",
        type=float,
        default=float(ROUND_TRIP_COST),
        help="market round-trip cost as a fraction of entry price (default: 0.0025)",
    )
    parser.add_argument(
        "--pivot-order",
        type=int,
        default=_DEFAULT_PIVOT_ORDER,
        help=f"bars on each side a low must be the minimum of (default: {_DEFAULT_PIVOT_ORDER})",
    )
    parser.add_argument(
        "--min-low-separation",
        type=int,
        default=_DEFAULT_MIN_LOW_SEPARATION,
        help=f"minimum bars between the two lows (default: {_DEFAULT_MIN_LOW_SEPARATION})",
    )
    parser.add_argument(
        "--atr-period",
        type=int,
        default=_DEFAULT_ATR_PERIOD,
        help=f"ATR true-range period at the right low (default: {_DEFAULT_ATR_PERIOD})",
    )
    parser.add_argument(
        "--min-height-atr",
        type=float,
        default=_DEFAULT_MIN_HEIGHT_ATR,
        help=f"minimum height as a multiple of ATR (default: {_DEFAULT_MIN_HEIGHT_ATR})",
    )
    parser.add_argument(
        "--rim-tolerance",
        type=float,
        default=_DEFAULT_RIM_TOLERANCE,
        help=f"maximum rim mismatch as a fraction of the left rim price (default: {_DEFAULT_RIM_TOLERANCE})",
    )
    parser.add_argument(
        "--sweep",
        action="store_true",
        help="run the sensitivity grid and print one row per setting",
    )
    args = parser.parse_args(argv)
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
