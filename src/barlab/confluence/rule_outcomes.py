"""Trade outcomes for the preregistered OB, FVG and sweep rules."""

from bisect import bisect_right, insort
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isclose, isfinite

import polars as pl

from .detectors import Bar, bar_close_at, rows_by_symbol, strict_pivots
from .events import BAR_WIDTHS
from .outcomes import HORIZON_BARS, ROUND_TRIP_COST

WEIGHTS = (0.25, 0.25, 0.5)
ANCHORS = {"order_block", "fvg", "sweep"}
LEVELS = ("near", "mid", "far")
SCHEMA = {
    "entry_at": pl.Datetime("us", "UTC"),
    "outcome_status": pl.String,
    "net_r": pl.Float64,
    "exit_reason": pl.String,
    "t1_hit": pl.Boolean,
    "split_posted": pl.Boolean,
    **{f"filled_{level}": pl.Boolean for level in LEVELS},
}


@dataclass(frozen=True)
class Plan:
    # Prices are oriented so favorable movement is always upward.
    sign: int
    orders: tuple[tuple[float, float], ...]
    stop: float
    target1: float
    target2: float | None

    @property
    def risk(self) -> float:
        return sum(price * weight for price, weight in self.orders) - self.stop


def _next_level(levels: list[float], price: float) -> float | None:
    index = bisect_right(levels, price)
    return levels[index] if index < len(levels) else None


def _plan(event: dict, bars: list[Bar], index: int, levels: list[float]) -> Plan | None:
    sign = 1 if event["direction"] == "bull" else -1
    kind = event["evidence_type"]
    signal = bars[index]
    if kind == "sweep":
        orders = ((sign * signal.close, 1.0),)
        stop = sign * event["invalidation"]
        target1 = _next_level(levels, orders[0][0])
        if target1 is None:
            return None
    else:
        first = index - (1 if kind == "order_block" else 2)
        if first < 0:
            return None
        far, near = sorted(sign * event[key] for key in ("zone_lo", "zone_hi"))
        orders = tuple(zip((near, (near + far) / 2, far), WEIGHTS, strict=True))
        stop = far if kind == "fvg" else sign * event["invalidation"]
        target1 = max(
            row.high if sign > 0 else -row.low for row in bars[first : index + 1]
        )
    return Plan(sign, orders, stop, target1, _next_level(levels, target1))


def _simulate(
    plan: Plan, bars: list[Bar], index: int, signal_close: datetime, width: timedelta
) -> dict:
    risk = plan.risk
    result = dict(outcome_status="invalid_risk")
    if not isfinite(risk) or risk <= 0:
        return result
    planned_r = (plan.target1 - plan.stop - risk) / risk
    if planned_r < 1.5 and not isclose(planned_r, 1.5, rel_tol=1e-12):
        return dict(outcome_status="skipped_r")

    split = len(plan.orders) == len(WEIGHTS)
    result.update(outcome_status="incomplete_window", split_posted=split)
    filled = notional = gross = 0.0
    remaining_orders = list(enumerate(plan.orders))
    active_stop = plan.stop
    t1_hit = False
    if not split:
        filled, notional = 1.0, plan.orders[0][0]
        remaining_orders.clear()
        result["entry_at"] = signal_close

    for offset, bar in enumerate(bars[index + 1 : index + 1 + HORIZON_BARS]):
        if bar.time != signal_close + offset * width:
            result["outcome_status"] = "missing_bar"
            break
        low, high = (bar.low, bar.high) if plan.sign > 0 else (-bar.high, -bar.low)
        if not all(isfinite(value) for value in (low, high, bar.close)):
            result["outcome_status"] = "invalid_bar"
            break
        added = False
        while remaining_orders and low <= remaining_orders[0][1][0]:
            level, (price, weight) = remaining_orders.pop(0)
            added = True
            filled += weight
            notional += price * weight
            result.setdefault("entry_at", bar.time)
            result[f"filled_{LEVELS[level]}"] = True
        if not filled:
            if offset == HORIZON_BARS - 1:
                result["outcome_status"] = "no_entry"
            continue
        average = notional / filled
        if low <= active_stop:
            exit_price = active_stop
            reason = "break_even" if t1_hit else "stop"
        else:
            if not added and not t1_hit and high >= plan.target1:
                t1_hit = True
                gross += filled / 2 * (plan.target1 - average)
                active_stop = average
                remaining_orders.clear()
            if t1_hit and plan.target2 is not None and high >= plan.target2:
                exit_price, reason = plan.target2, "target2"
            elif offset == HORIZON_BARS - 1:
                exit_price, reason = plan.sign * bar.close, "deadline"
            else:
                continue
        gross += filled * (0.5 if t1_hit else 1.0) * (exit_price - average)
        result.update(
            outcome_status="closed",
            exit_reason=reason,
            net_r=(gross - ROUND_TRIP_COST * abs(notional)) / risk,
        )
        break
    result["t1_hit"] = t1_hit
    return result


def label_rule_outcomes(
    candidates: pl.DataFrame, bars_by_tf: dict[str, pl.DataFrame]
) -> pl.DataFrame:
    """Attach outcomes to grouped crypto DEV events in their original order."""
    bars = {
        (symbol, tf): rows
        for tf, frame in bars_by_tf.items()
        for symbol, rows in rows_by_symbol(frame)
    }
    results = [{"outcome_status": "no_rule"} for _ in range(candidates.height)]
    supported = (
        candidates.with_row_index("_rule_row")
        .filter(pl.col("evidence_type").is_in(sorted(ANCHORS)))
        .sort("decision_at")
    )
    for (symbol, tf), group in supported.group_by("symbol", "tf"):
        rows = bars.get((symbol, tf), [])
        width = BAR_WIDTHS[tf]
        indices = {
            bar_close_at(bar.time, width, "crypto"): i for i, bar in enumerate(rows)
        }
        if len(indices) != len(rows):
            raise ValueError(f"duplicate bars: {symbol} {tf}")
        pivots = iter(strict_pivots(rows))
        pivot = next(pivots, None)
        levels: dict[bool, list[float]] = {True: [], False: []}
        for event in group.iter_rows(named=True):
            out = event["_rule_row"]
            index = indices.get(event["decision_at"])
            if index is None or event["available_at"] != event["decision_at"]:
                results[out] = {"outcome_status": "missing_signal"}
                continue
            while pivot is not None and pivot.confirmed_index <= index:
                insort(
                    levels[pivot.is_high],
                    pivot.price if pivot.is_high else -pivot.price,
                )
                pivot = next(pivots, None)
            plan = _plan(event, rows, index, levels[event["direction"] == "bull"])
            results[out] = (
                _simulate(plan, rows, index, event["decision_at"], width)
                if plan is not None
                else {"outcome_status": "missing_target"}
            )
    return candidates.with_columns(
        pl.Series(name, [row.get(name) for row in results], dtype=dtype)
        for name, dtype in SCHEMA.items()
    )
