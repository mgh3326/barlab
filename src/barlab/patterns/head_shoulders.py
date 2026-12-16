"""Head and shoulders and inverse detector with a read-only history CLI."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import deque
from dataclasses import dataclass
from datetime import datetime

import polars as pl

from .cup_handle import SUMMARY_SCHEMA as CUP_SUMMARY_SCHEMA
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
from .diamond import (
    _DATE,
    _PRIOR_BARS,
    _PRIOR_MOVE,
    _WINDOW,
    _outcomes,
    _Swing,
)

_ANCHORS = ("left_shoulder", "left_neck", "head", "right_neck", "right_shoulder")
_DIRECTIONS = (("top", "bearish", -1), ("bottom", "bullish", 1))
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
    "neckline_at_decision": pl.Float64,
    "height": pl.Float64,
    "height_pct": pl.Float64,
    "target": pl.Float64,
    "head_stop": pl.Float64,
    "shoulder_stop": pl.Float64,
    "forward_return_20": pl.Float64,
    "forward_return_20_reason": pl.String,
    "baseline_return_20": pl.Float64,
    "excess_return_20": pl.Float64,
    "target_before_head_stop": pl.Boolean,
    "target_before_shoulder_stop": pl.Boolean,
    "pullback": pl.Boolean,
    "bars_to_target": pl.Int64,
    "head_reward_risk": pl.Float64,
    "shoulder_reward_risk": pl.Float64,
}

SUMMARY_SCHEMA = {
    **CUP_SUMMARY_SCHEMA,
    "kind": pl.String,
    "direction": pl.String,
    "pullback_rate": pl.Float64,
    "target_before_head_stop_rate": pl.Float64,
    "target_before_shoulder_stop_rate": pl.Float64,
    "median_bars_to_target": pl.Float64,
    "median_head_reward_risk": pl.Float64,
    "median_shoulder_reward_risk": pl.Float64,
}


@dataclass(frozen=True)
class _Pattern:
    left_shoulder: _Swing
    left_neck: _Swing
    head: _Swing
    right_neck: _Swing
    right_shoulder: _Swing
    height: float
    has_prior_trend: bool

    def neckline(self, index: int) -> float:
        return self.left_neck.project(self.right_neck, index)

    def boundaries(self, index: int) -> tuple[float, float]:
        # Either breakout direction tests pullbacks against the same line.
        neck = self.neckline(index)
        return neck, neck


def _candidate(
    shoulders_and_head: deque[_Swing],
    neck: deque[_Swing],
    closes: list[float],
    sign: int,
    used_through: int,
) -> _Pattern | None:
    left, head, right = shoulders_and_head
    left_neck, right_neck = neck
    if not (
        used_through
        < left.index
        < left_neck.index
        < head.index
        < right_neck.index
        < right.index
        and sign * head.price < min(sign * left.price, sign * right.price)
    ):
        return None
    height = sign * (left_neck.project(right_neck, head.index) - head.price)
    if height <= 0 or abs(left.price - right.price) > 0.15 * height:
        return None
    start = left.index
    has_prior_trend = (
        start > _PRIOR_BARS
        and -sign * (closes[start - 1] / closes[start - 1 - _PRIOR_BARS] - 1)
        >= _PRIOR_MOVE
    )
    return _Pattern(left, left_neck, head, right_neck, right, height, has_prior_trend)


def _record(
    pattern: _Pattern,
    bars: pl.DataFrame,
    index: int,
    sign: int,
    kind: str,
    direction: str,
    times: list[datetime],
    closes: list[float],
    *,
    forming: bool,
    include_outcomes: bool,
) -> dict[str, object]:
    head_stop = pattern.head.price
    shoulder_stop = pattern.right_shoulder.price
    record = {
        "kind": kind,
        "direction": direction,
        "state": (
            "forming"
            if forming
            else "completed"
            if pattern.has_prior_trend
            else "rejected_no_prior_trend"
        ),
        "decision_date": times[index],
        "neckline_at_decision": pattern.neckline(index),
        "height": pattern.height,
        "head_stop": head_stop,
        "shoulder_stop": shoulder_stop,
    }
    for name in _ANCHORS:
        swing = getattr(pattern, name)
        record[f"{name}_date"] = times[swing.index]
        record[f"{name}_price"] = swing.price
    if forming:
        return record | (
            {"forward_return_20_reason": "not_completed"} if include_outcomes else {}
        )

    close = closes[index]
    record.update(breakout_date=times[index], breakout_close=close)
    if not include_outcomes:
        return record
    target = close + sign * pattern.height
    outcomes = _outcomes(pattern, bars, index, sign, target, head_stop, shoulder_stop)
    forward = _forward_fields(closes, index, windows=(_WINDOW,), drawdown_window=0)
    future = bars["high" if sign == 1 else "low"].slice(index + 1, _WINDOW)
    bars_to_target = next(
        (
            offset
            for offset, price in enumerate(future, 1)
            if sign * (price - target) >= 0
        ),
        None,
    )
    forward_return = forward["forward_return_20"]
    return record | {
        "height_pct": 100 * pattern.height / close,
        "target": target,
        "forward_return_20": sign * forward_return
        if forward_return is not None
        else None,
        "forward_return_20_reason": forward["forward_return_20_reason"],
        "target_before_head_stop": outcomes["target_before_apex_stop"],
        "target_before_shoulder_stop": outcomes["target_before_swing_stop"],
        "pullback": outcomes["pullback"],
        "bars_to_target": bars_to_target,
        "head_reward_risk": pattern.height / abs(close - head_stop),
        "shoulder_reward_risk": pattern.height / abs(close - shoulder_stop),
    }


def _scan(
    bars: pl.DataFrame,
    kind: str,
    direction: str,
    sign: int,
    min_average_value: float,
    include_rejected: bool,
    include_outcomes: bool,
) -> list[dict[str, object]]:
    times, highs, lows, closes, values = (
        bars[column].to_list() for column in ("time", "high", "low", "close", "value")
    )
    outer, inner = (lows, highs) if sign == 1 else (highs, lows)
    shoulders_and_head: deque[_Swing] = deque(maxlen=3)
    neck: deque[_Swing] = deque(maxlen=2)
    active = None
    used_through = -1
    records = []

    for index in range(2, bars.height):
        # The following bar confirms each strict swing.
        previous = index - 1
        if all(sign * (inner[previous] - inner[i]) > 0 for i in (index - 2, index)):
            neck.append(_Swing(previous, inner[previous]))
        if all(sign * (outer[previous] - outer[i]) < 0 for i in (index - 2, index)):
            shoulders_and_head.append(_Swing(previous, outer[previous]))
            if len(shoulders_and_head) == 3 and len(neck) == 2:
                candidate = _candidate(
                    shoulders_and_head, neck, closes, sign, used_through
                )
                if candidate is not None and (
                    candidate.has_prior_trend or include_rejected
                ):
                    active = candidate
        if active is None:
            continue
        if sign * (outer[index] - active.head.price) < 0:
            active = None
            continue
        close = closes[index]
        if sign * (close - active.neckline(index)) > 0:
            average = _average_value(values, index, _WINDOW)
            if sign * (close - active.right_shoulder.price) > 0 and (
                min_average_value == 0
                or (average is not None and average >= min_average_value)
            ):
                records.append(
                    _record(
                        active,
                        bars,
                        index,
                        sign,
                        kind,
                        direction,
                        times,
                        closes,
                        forming=False,
                        include_outcomes=include_outcomes,
                    )
                )
            used_through = index
            active = None

    if active is not None and active.has_prior_trend:
        index = bars.height - 1
        average = _average_value(values, index, _WINDOW)
        if min_average_value == 0 or (
            average is not None and average >= min_average_value
        ):
            records.append(
                _record(
                    active,
                    bars,
                    index,
                    sign,
                    kind,
                    direction,
                    times,
                    closes,
                    forming=True,
                    include_outcomes=include_outcomes,
                )
            )
    return records


def detect_patterns_detailed(
    bars: pl.DataFrame,
    *,
    timeframe: str = "1d",
    min_average_value: float = 0,
    include_rejected: bool = False,
    include_outcomes: bool = True,
) -> DetectionRun:
    """Return patterns and data quality counts using the diamond return conventions."""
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
        for kind, direction, sign in _DIRECTIONS:
            rows.extend(
                {"symbol": symbol, "timeframe": timeframe, **record}
                for record in _scan(
                    group,
                    kind,
                    direction,
                    sign,
                    min_average_value,
                    include_rejected,
                    include_outcomes,
                )
            )

    baselines = {}
    if include_outcomes and rows:
        series = _symbol_series(canonical, need_values=min_average_value > 0)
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
    rows = []
    for kind, direction, _ in _DIRECTIONS:
        completed = run.patterns.filter(
            (pl.col("kind") == kind) & (pl.col("state") == "completed")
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
                "target_before_head_stop_rate": completed[
                    "target_before_head_stop"
                ].mean(),
                "target_before_shoulder_stop_rate": completed[
                    "target_before_shoulder_stop"
                ].mean(),
                "median_bars_to_target": completed["bars_to_target"].median(),
                "median_head_reward_risk": completed["head_reward_risk"].median(),
                "median_shoulder_reward_risk": completed[
                    "shoulder_reward_risk"
                ].median(),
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
