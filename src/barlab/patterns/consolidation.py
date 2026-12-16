"""Detect triangle, wedge and rectangle breakouts from historical bars."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime

import polars as pl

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
from .diamond import (
    _DATE,
    _PRIOR_BARS,
    _PRIOR_MOVE,
    _WINDOW,
    _outcomes,
    _Swing,
)
from .diamond import (
    SUMMARY_SCHEMA as DIAMOND_SUMMARY_SCHEMA,
)
from .diamond import (
    summarize_patterns as _summarize_diamonds,
)

_FLAT_TOLERANCE = 0.01
_KINDS = {
    (0, 1): ("ascending_triangle", "bullish"),
    (-1, 0): ("descending_triangle", "bearish"),
    (-1, 1): ("symmetrical_triangle", None),
    (1, 1): ("rising_wedge", "bearish"),
    (-1, -1): ("falling_wedge", "bullish"),
    (0, 0): ("rectangle", None),
}
PATTERN_SCHEMA = {
    "symbol": pl.String,
    "timeframe": pl.String,
    "kind": pl.String,
    "state": pl.String,
    "direction": pl.String,
    "bias": pl.String,
    "with_bias": pl.Boolean,
    "start_date": _DATE,
    "decision_date": _DATE,
    "breakout_date": _DATE,
    "breakout_close": pl.Float64,
    "upper_at_start": pl.Float64,
    "lower_at_start": pl.Float64,
    "upper_slope": pl.Float64,
    "lower_slope": pl.Float64,
    "upper_at_decision": pl.Float64,
    "lower_at_decision": pl.Float64,
    "height": pl.Float64,
    "height_pct": pl.Float64,
    "target": pl.Float64,
    "line_stop": pl.Float64,
    "swing_stop": pl.Float64,
    "forward_return_20": pl.Float64,
    "forward_return_20_reason": pl.String,
    "baseline_return_20": pl.Float64,
    "excess_return_20": pl.Float64,
    "target_before_line_stop": pl.Boolean,
    "target_before_swing_stop": pl.Boolean,
    "pullback": pl.Boolean,
    "bars_to_target": pl.Int64,
    "line_reward_risk": pl.Float64,
    "swing_reward_risk": pl.Float64,
}
SUMMARY_SCHEMA = {
    "kind": pl.String,
    "direction": pl.String,
    **{
        key.replace("apex_stop", "line_stop"): dtype
        for key, dtype in DIAMOND_SUMMARY_SCHEMA.items()
    },
    "median_bars_to_target": pl.Float64,
    "median_line_reward_risk": pl.Float64,
    "median_swing_reward_risk": pl.Float64,
}


@dataclass(frozen=True)
class _Line:
    first: _Swing
    second: _Swing

    @property
    def slope(self) -> float:
        return (self.second.price - self.first.price) / (
            self.second.index - self.first.index
        )

    def at(self, index: int) -> float:
        return self.first.project(self.second, index)


def _fit(points: list[_Swing], *, upper: bool) -> _Line | None:
    first, second, *_ = points
    prices = [point.price for point in points]
    if max(prices) <= min(prices) * (1 + _FLAT_TOLERANCE):
        level = max(prices) if upper else min(prices)
        return _Line(_Swing(first.index, level), _Swing(second.index, level))
    line = _Line(first, second)
    if all(
        abs(point.price - line.at(point.index)) <= point.price * _FLAT_TOLERANCE
        for point in points[2:]
    ):
        return line
    return None


def _sign(number: float) -> int:
    return int(number > 0) - int(number < 0)


@dataclass
class _Pattern:
    kind: str
    bias: str | None
    start: int
    upper: _Line
    lower: _Line
    last_high: _Swing
    last_low: _Swing
    has_prior_trend: bool

    def boundaries(self, index: int) -> tuple[float, float]:
        return self.upper.at(index), self.lower.at(index)


def _geometry(
    pivots: deque[tuple[bool, _Swing]], closes: list[float], index: int
) -> _Pattern | None:
    sides, swings = zip(*pivots, strict=True)
    if any(left == right for left, right in zip(sides, sides[1:])):
        return None
    peaks = [swing for peak, swing in pivots if peak]
    troughs = [swing for peak, swing in pivots if not peak]
    upper, lower = _fit(peaks, upper=True), _fit(troughs, upper=False)
    if upper is None or lower is None:
        return None
    classification = _KINDS.get((_sign(upper.slope), _sign(lower.slope)))
    if classification is None:
        return None
    kind, bias = classification
    if kind != "rectangle" and upper.slope >= lower.slope:
        return None
    start = swings[0].index
    if upper.at(index) <= lower.at(index) or any(
        not lower.at(i) <= closes[i] <= upper.at(i) for i in range(start, index)
    ):
        return None
    has_prior_trend = True
    if kind.endswith("_wedge"):
        has_prior_trend = (
            start > _PRIOR_BARS
            and _sign(upper.slope)
            * (closes[start - 1] / closes[start - 1 - _PRIOR_BARS] - 1)
            >= _PRIOR_MOVE
        )
    return _Pattern(
        kind, bias, start, upper, lower, peaks[-1], troughs[-1], has_prior_trend
    )


def _record(
    pattern: _Pattern,
    bars: pl.DataFrame,
    times: list[datetime],
    closes: list,
    index: int,
    sign: int,
    include_outcomes: bool,
) -> dict[str, object]:
    upper_start, lower_start = pattern.boundaries(pattern.start)
    upper, lower = pattern.boundaries(index)
    height = upper_start - lower_start
    row = {
        "kind": pattern.kind,
        "state": "forming",
        "bias": pattern.bias,
        "start_date": times[pattern.start],
        "decision_date": times[index],
        "upper_at_start": upper_start,
        "lower_at_start": lower_start,
        "upper_at_decision": upper,
        "lower_at_decision": lower,
        "upper_slope": pattern.upper.slope,
        "lower_slope": pattern.lower.slope,
        "height": height,
    }
    if not sign:
        return row
    direction = "bullish" if sign > 0 else "bearish"
    close = closes[index]
    row.update(
        direction=direction,
        with_bias=direction == pattern.bias if pattern.bias else None,
        breakout_date=times[index],
        breakout_close=close,
        height_pct=100 * height / close,
    )
    if not pattern.has_prior_trend:
        return row | {"state": "rejected_no_prior_trend"}
    # Linear contraction leaves a quarter of the original height at 75% to the apex.
    if upper - lower < height * 0.25:
        return row | {"state": "late"}

    line_stop = lower if sign > 0 else upper
    swing_stop = pattern.last_low.price if sign > 0 else pattern.last_high.price
    row.update(state="completed", line_stop=line_stop, swing_stop=swing_stop)
    if not include_outcomes:
        return row
    target = close + sign * height
    outcomes = _outcomes(pattern, bars, index, sign, target, line_stop, swing_stop)
    column = "high" if sign > 0 else "low"
    bars_to_target = next(
        (
            offset
            for offset, price in enumerate(bars[column].slice(index + 1, _WINDOW), 1)
            if sign * (price - target) >= 0
        ),
        None,
    )
    available = len(closes) - index - 1
    swing_risk = sign * (close - swing_stop)
    return row | {
        "target": target,
        "line_reward_risk": height / (sign * (close - line_stop)),
        "swing_reward_risk": height / swing_risk if swing_risk > 0 else None,
        "forward_return_20": sign * (closes[index + _WINDOW] / close - 1)
        if available >= _WINDOW
        else None,
        "forward_return_20_reason": f"only_{available}_bars_after_breakout"
        if available < _WINDOW
        else None,
        "target_before_line_stop": outcomes["target_before_apex_stop"],
        "target_before_swing_stop": outcomes["target_before_swing_stop"]
        if swing_risk > 0
        else None,
        "pullback": outcomes["pullback"],
        "bars_to_target": bars_to_target,
    }


def _scan(
    bars: pl.DataFrame,
    min_average_value: float,
    include_rejected: bool,
    include_outcomes: bool,
) -> list[dict[str, object]]:
    times, highs, lows, closes, values = (
        bars[column].to_list() for column in ("time", "high", "low", "close", "value")
    )
    pivots: deque[tuple[bool, _Swing]] = deque(maxlen=5)
    active = None
    records = []

    def eligible(index: int) -> bool:
        if min_average_value == 0:
            return True
        average = _average_value(values, index, _WINDOW)
        return average is not None and average >= min_average_value

    for index in range(2, bars.height):
        # The previous bar becomes a confirmed swing when this bar arrives.
        prev = index - 1
        peak = highs[prev] > max(highs[prev - 1], highs[index])
        trough = lows[prev] < min(lows[prev - 1], lows[index])
        if peak and trough:
            # An outside bar gives no ordering for its two extrema.
            pivots.clear()
        elif peak or trough:
            swing = _Swing(prev, highs[prev] if peak else lows[prev])
            pivots.append((peak, swing))
            if active is None and len(pivots) == pivots.maxlen:
                active = _geometry(pivots, closes, index)
            elif active is not None:
                upper, lower = active.boundaries(prev)
                if lower <= swing.price <= upper:
                    if peak:
                        active.last_high = swing
                    else:
                        active.last_low = swing

        if active is None:
            continue
        upper, lower = active.boundaries(index)
        if upper <= lower:
            active = None
            pivots.clear()
            continue
        close = closes[index]
        sign = 1 if close > upper else -1 if close < lower else 0
        if sign:
            if eligible(index) and (active.has_prior_trend or include_rejected):
                records.append(
                    _record(active, bars, times, closes, index, sign, include_outcomes)
                )
            active = None
            pivots.clear()

    index = bars.height - 1
    if active is not None and active.has_prior_trend and eligible(index):
        records.append(_record(active, bars, times, closes, index, 0, include_outcomes))
    return records


def detect_patterns_detailed(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    min_average_value: float = 0,
    include_rejected: bool = False,
    include_outcomes: bool = True,
) -> DetectionRun:
    """Scan canonical bars and measure signed outcomes over the next 20 bars."""
    if min_average_value < 0:
        raise ValueError("min_average_value must be non-negative")
    canonical, dropped, invalid = _clean_canonical_bars(bars)
    rows = []
    skipped = set(invalid)
    for (symbol,), group in canonical.group_by("symbol", maintain_order=True):
        if group.height < 7:
            skipped.add(symbol)
            continue
        skipped.discard(symbol)
        rows.extend(
            {"symbol": symbol, "timeframe": timeframe, **record}
            for record in _scan(
                group, min_average_value, include_rejected, include_outcomes
            )
        )

    if include_outcomes and any(
        row.get("forward_return_20") is not None for row in rows
    ):
        series = _symbol_series(canonical, need_values=min_average_value > 0)
        baselines = {}
        for row in rows:
            if row.get("forward_return_20") is None:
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
    groups = {key: group for key, group in completed.group_by("kind", "direction")}
    rows = []
    for kind, _ in _KINDS.values():
        for direction in ("bullish", "bearish"):
            group = groups.get((kind, direction), completed.clear())
            diamond_columns = group.rename(
                {"target_before_line_stop": "target_before_apex_stop"}
            )
            summary = _summarize_diamonds(
                replace(run, patterns=diamond_columns),
                market=market,
                timeframe=timeframe,
            ).row(0, named=True)
            summary["target_before_line_stop_rate"] = summary.pop(
                "target_before_apex_stop_rate"
            )
            rows.append(
                {
                    "kind": kind,
                    "direction": direction,
                    **summary,
                    "median_bars_to_target": group["bars_to_target"].median(),
                    "median_line_reward_risk": group["line_reward_risk"].median(),
                    "median_swing_reward_risk": group["swing_reward_risk"].median(),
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
        "include wedge breakouts rejected by the prior-trend rule",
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
