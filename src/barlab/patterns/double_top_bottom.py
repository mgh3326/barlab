"""Double-bottom and double-top detector with a read-only history CLI."""

from __future__ import annotations

import argparse
import asyncio
import math
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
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
_RETEST_WINDOW = 10
_COMBINATIONS = ("adam_adam", "adam_eve", "eve_adam", "eve_eve", "ambiguous")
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
    "right_date": _DATE,
    "right_price": pl.Float64,
    "right_shape": pl.String,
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
    "pullback_rate": pl.Float64,
}


@dataclass(frozen=True)
class _Pair:
    left: int
    right: int
    neckline: int
    left_start: int
    has_prior_trend: bool


def _shape(lows: list[float], pivot: int, start: int, end: int, height: float) -> str:
    width = end - start
    near = sum(price - lows[pivot] <= 0.25 * height for price in lows[start:end])
    if near <= 3 and 5 * near <= width:
        return "adam"
    if near >= 6 and 20 * near >= 7 * width:
        return "eve"
    return "ambiguous"


def _scan(
    bars: pl.DataFrame,
    sign: int,
    floor: float,
    include_rejected: bool,
    round_trip_cost: float,
) -> Iterator[dict[str, object]]:
    """Scan in signed prices, so a top is a reflected bottom."""
    times, values = (bars[column].to_list() for column in ("time", "value"))
    favorable, adverse = ("high", "low") if sign == 1 else ("low", "high")
    highs, lows, closes = (
        [sign * price for price in bars[column]]
        for column in (favorable, adverse, "close")
    )
    originals = bars["close"].to_list()
    opens = [sign * price for price in bars["open"]]
    active = None
    previous_low = None
    flat_start = 0
    used_through = -1

    def records(
        pair: _Pair, index: int, confirmed: bool
    ) -> Iterator[dict[str, object]]:
        neck = highs[pair.neckline]
        height = neck - min(lows[pair.left], lows[pair.right])
        # The neckline bar is the divider. The second swing ends at the
        # first return to neckline height, or at the observation boundary.
        right_end = next(
            (i for i in range(pair.right + 1, index + 1) if highs[i] >= neck),
            index + 1,
        )
        left_shape = _shape(lows, pair.left, pair.left_start, pair.neckline, height)
        right_shape = _shape(lows, pair.right, pair.neckline + 1, right_end, height)
        combination = f"{left_shape}_{right_shape}"
        stop = math.nextafter(lows[pair.right], -math.inf)
        minimum, maximum = neck + 0.5 * height, neck + height
        state = "completed" if confirmed else "forming"
        if not pair.has_prior_trend:
            state = "rejected_no_prior_trend"
        common = {
            "kind": "bottom" if sign == 1 else "top",
            "direction": "bullish" if sign == 1 else "bearish",
            "state": state,
            "decision_date": times[index],
            "left_date": times[pair.left],
            "left_price": sign * lows[pair.left],
            "left_shape": left_shape,
            "right_date": times[pair.right],
            "right_price": sign * lows[pair.right],
            "right_shape": right_shape,
            "neckline_date": times[pair.neckline],
            "neckline": sign * neck,
            "height": height,
            "combination": combination if combination in _COMBINATIONS else "ambiguous",
            "breakout_date": times[index] if confirmed else None,
            "breakout_close": originals[index] if confirmed else None,
            "stop": sign * stop,
            "minimum_target": sign * minimum,
            "maximum_target": sign * maximum,
        }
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
                    and (
                        abs(lows[right] - lows[previous_low])
                        <= abs(lows[previous_low]) * _RIM_TOLERANCE
                        and right - previous_low > 1
                    )
                ):
                    left = previous_low
                    neck = max(range(left + 1, right), key=highs.__getitem__)
                    if highs[neck] > max(lows[left], lows[right]):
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
                        active = _Pair(left, right, neck, left_start, prior)
                previous_low = right
            flat_start = index

        if active is None:
            continue
        if lows[index] < lows[active.right]:
            active = None
            continue
        confirmed = closes[index] > highs[active.neckline]
        if confirmed or index == bars.height - 1:
            if (active.has_prior_trend or include_rejected) and (
                floor == 0 or (_average_value(values, index, _WINDOW) or 0) >= floor
            ):
                yield from records(active, index, confirmed)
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
        if gross is not None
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
) -> DetectionRun:
    """Return one row per completed entry style or per forming/rejected pair.

    Returns and costs are fractions. Outcomes run from entry through the
    close 20 bars later, the mark for any position still open. The baseline
    uses the existing market close-to-close return from the entry date.
    """
    if min_average_value < 0:
        raise ValueError("min_average_value must be non-negative")
    if not math.isfinite(round_trip_cost) or round_trip_cost < 0:
        raise ValueError("round_trip_cost must be finite and non-negative")
    canonical, dropped, invalid = _clean_canonical_bars(bars)
    rows = []
    skipped = set(invalid)
    for (symbol,), group in canonical.group_by("symbol", maintain_order=True):
        if group.height < 5:
            skipped.add(symbol)
            continue
        skipped.discard(symbol)
        for sign in (1, -1):
            rows.extend(
                {"symbol": symbol, "timeframe": timeframe, **row}
                for row in _scan(
                    group, sign, min_average_value, include_rejected, round_trip_cost
                )
            )
    if any(row.get("forward_return_20") is not None for row in rows):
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
    round_trip_cost: float = float(ROUND_TRIP_COST),
) -> pl.DataFrame:
    return detect_patterns_detailed(
        bars,
        timeframe=timeframe,
        min_average_value=min_average_value,
        include_rejected=include_rejected,
        round_trip_cost=round_trip_cost,
    ).patterns


def summarize_patterns(
    run: DetectionRun, *, market: str, timeframe: str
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
        round_trip_cost=args.round_trip_cost,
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
        __doc__.splitlines()[0], "include pairs without a clear prior trend"
    )
    parser.add_argument(
        "--round-trip-cost",
        type=float,
        default=float(ROUND_TRIP_COST),
        help="market round-trip cost as a fraction of entry price (default: 0.0025)",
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
