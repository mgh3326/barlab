"""Point-in-time, cost-adjusted outcomes for confluence events."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Mapping
from datetime import UTC, datetime

import polars as pl

from .events import BAR_WIDTHS

HORIZON_BARS = 48
ROUND_TRIP_COST = 0.0025
MIN_RISK_FRACTION = 0.001

_RESULT_SCHEMA = {
    "entry_at": pl.Datetime("us", "UTC"),
    "entry_price": pl.Float64,
    "risk": pl.Float64,
    "exit_bar_at": pl.Datetime("us", "UTC"),
    "exit_reason": pl.String,
    "t1_hit": pl.Boolean,
    "t2_hit": pl.Boolean,
    "net_r": pl.Float64,
    "outcome_status": pl.String,
}


def label_outcomes(
    events: pl.DataFrame, bars_by_tf: Mapping[str, pl.DataFrame]
) -> pl.DataFrame:
    """Label each event from its first eligible bar without mutating either input.

    Bars are keyed by timeframe and contain symbol, UTC bar-start time and OHLC.
    The stop active at the start of a bar takes precedence over its targets.
    A stop moved after T1 becomes active on the next bar. Missing bars or an
    unfinished horizon are unknown outcomes, never deadline exits.
    """
    indexed = {}
    for tf, bars in bars_by_tf.items():
        if tf not in ("1h", "4h"):
            raise ValueError(f"unsupported timeframe: {tf}")
        for (symbol,), group in bars.sort("symbol", "time").group_by(
            "symbol", maintain_order=True
        ):
            rows = group.to_dicts()
            times = [row["time"] for row in rows]
            if len(set(times)) != len(times):
                raise ValueError(f"duplicate bars: {symbol} {tf}")
            indexed[(str(symbol), tf)] = (times, rows)

    results = []
    for event in events.iter_rows(named=True):
        result = dict.fromkeys(_RESULT_SCHEMA)
        result["outcome_status"] = "no_entry"
        available_at = event.get("available_at")
        if available_at is None:
            results.append(result)
            continue
        key = (str(event["symbol"]), str(event["tf"]))
        times, rows = indexed.get(key, ([], []))
        width = BAR_WIDTHS[str(event["tf"])]
        epoch = datetime(1970, 1, 1, tzinfo=UTC)
        scheduled = epoch + ((available_at - epoch) // width) * width
        if scheduled < available_at:
            scheduled += width
        start = bisect_left(times, scheduled)
        if start == len(rows) or times[start] != scheduled:
            result["outcome_status"] = "missing_bar"
            results.append(result)
            continue
        direction = event["direction"]
        if direction not in ("bull", "bear"):
            raise ValueError(f"invalid direction: {direction}")
        sign = 1 if direction == "bull" else -1
        entry = float(rows[start]["open"])
        stop_value = event.get("invalidation")
        if stop_value is None or not math.isfinite(float(stop_value)):
            result["outcome_status"] = "invalid_risk"
            results.append(result)
            continue
        stop = float(stop_value)
        risk = abs(entry - stop)
        result.update(entry_at=times[start], entry_price=entry, risk=risk)
        if (
            not math.isfinite(entry)
            or entry <= 0
            or not math.isfinite(risk)
            or risk <= 0
        ):
            result["outcome_status"] = "invalid_risk"
            results.append(result)
            continue
        minimum_risk = MIN_RISK_FRACTION * entry
        if risk < minimum_risk and not math.isclose(risk, minimum_risk, rel_tol=1e-12):
            result["outcome_status"] = "tiny_risk"
            results.append(result)
            continue

        target1, target2 = entry + sign * risk, entry + sign * 2 * risk
        t1 = False
        gross_r = 0.0
        result["outcome_status"] = "incomplete_window"
        for offset, bar in enumerate(rows[start : start + HORIZON_BARS]):
            if bar["time"] != times[start] + offset * width:
                result["outcome_status"] = "missing_bar"
                break
            opening, high, low, close = (
                float(bar[name]) for name in ("open", "high", "low", "close")
            )
            if not all(math.isfinite(x) and x > 0 for x in (opening, high, low, close)):
                result["outcome_status"] = "invalid_bar"
                break
            if low > min(opening, close) or high < max(opening, close):
                result["outcome_status"] = "invalid_bar"
                break
            active_stop = entry if t1 else stop
            stop_hit = low <= active_stop if sign > 0 else high >= active_stop
            if stop_hit:
                exit_price = (
                    min(opening, active_stop) if sign > 0 else max(opening, active_stop)
                )
                gross_r += (0.5 if t1 else 1.0) * sign * (exit_price - entry) / risk
                reason = "break_even" if t1 else "stop"
            else:
                hit1 = high >= target1 if sign > 0 else low <= target1
                hit2 = high >= target2 if sign > 0 else low <= target2
                if hit1 and not t1:
                    t1 = True
                    gross_r += 0.5
                if hit2:
                    gross_r += 1.0
                    reason = "target2"
                elif offset == HORIZON_BARS - 1:
                    gross_r += (0.5 if t1 else 1.0) * sign * (close - entry) / risk
                    reason = "deadline"
                else:
                    continue
            result.update(
                exit_bar_at=bar["time"],
                exit_reason=reason,
                t1_hit=t1,
                t2_hit=reason == "target2",
                net_r=gross_r - ROUND_TRIP_COST * entry / risk,
                outcome_status="closed",
            )
            break
        results.append(result)
    columns = [
        pl.Series(name, [row[name] for row in results], dtype=dtype)
        for name, dtype in _RESULT_SCHEMA.items()
    ]
    return events.with_columns(columns)
