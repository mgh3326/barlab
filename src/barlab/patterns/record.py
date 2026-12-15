"""Record daily chart-pattern detections in the append-only AT pattern store."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from barlab.patterns import (
    consolidation,
    cup_handle,
    diamond,
    flag_pennant,
    head_shoulders,
)
from barlab.patterns.cup_handle import load_bars
from barlab.pi import pi_read_transaction
from barlab.signals.definitions import RS, VERSION_V1, VOL
from barlab.signals.krx_calendar import previous_trading_session
from barlab.signals.pipeline import today_kst

AT_PI_WRITE_DSN = "AT_PI_WRITE_DSN"
DEFINITION_VERSION = "barlab-patterns-v2"
_WINDOW = 20
_KST = ZoneInfo("Asia/Seoul")
COST_BPS = {"kr": 25, "us": 10, "upbit": 15, "binance": 25}
KINDS = (
    "diamond_top",
    "diamond_bottom",
    "cup_handle",
    "inverse_cup_handle",
    "head_shoulders",
    "inverse_head_shoulders",
    "ascending_triangle",
    "descending_triangle",
    "symmetric_triangle",
    "rising_wedge",
    "falling_wedge",
    "rectangle",
    "bull_flag",
    "bear_flag",
    "bull_pennant",
    "bear_pennant",
    "double_top",
    "double_bottom",
)
MODULES = (cup_handle, diamond, consolidation, head_shoulders, flag_pennant)

_INSERT_RUN = """
INSERT INTO public.chart_pattern_runs
    (market, timeframe, definition_version, input_basis_at, backfilled, counts)
VALUES ($1, $2, $3, $4, FALSE, $5::jsonb)
ON CONFLICT DO NOTHING
RETURNING id, computed_at
"""
_INSERT_EVENT = """
INSERT INTO public.chart_pattern_events
    (run_id, market, timeframe, symbol, venue, kind, direction, state,
     start_at, breakout_at, breakout_level, target, stop_tight, stop_wide,
     height, anchors, definition_version, first_captured_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14,
        $15, $16::jsonb, $17, clock_timestamp())
ON CONFLICT DO NOTHING
"""
_INSERT_STAT = """
INSERT INTO public.chart_pattern_stats
    (run_id, market, timeframe, kind, direction, definition_version,
     sample_count, positive_return_20_share, median_return_20,
     baseline_median_return_20, target_before_tight_stop_rate,
     target_before_wide_stop_rate, median_planned_rr_tight,
     median_planned_rr_wide, cost_bps, expectancy_r_tight, expectancy_r_wide,
     reasons)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14,
        $15, $16, $17, $18::jsonb)
ON CONFLICT DO NOTHING
"""


_SELECT_KR_SIGNALS = """
WITH committed_sessions AS (
    SELECT DISTINCT ON (session_date) session_date, undeterminable
    FROM public.kr_signal_runs
    WHERE session_date = ANY($1::date[])
      AND definition_versions->>'vol' = $2 AND definition_versions->>'rs' = $2
    ORDER BY session_date, id DESC
)
SELECT session.session_date, session.undeterminable,
       event.symbol, event.signal, event.signal_values
FROM committed_sessions AS session
LEFT JOIN public.kr_signal_events AS event
  ON event.session_date = session.session_date AND event.definition_version = $2
  AND ((event.signal = 'vol' AND event.stage IN ('surge', 'breakout'))
       OR event.signal = 'rs')
"""
_SELECT_CAPTURED_SIGNALS = """
SELECT symbol, venue, kind, direction, state, start_at, breakout_at,
       breakout_level, target, stop_tight, stop_wide, height, anchors
FROM public.chart_pattern_events
WHERE market = $1 AND timeframe = $2 AND definition_version = $3
  AND anchors ? 'signal_kind'
"""


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, default=_json_default)


def _json_default(value: object) -> object:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def _venue(market: str) -> str:
    return {"kr": "KRX", "us": "US", "upbit": "UPBIT", "binance": "BINANCE_SPOT"}[
        market
    ]


def _mapped_kind(module: str, row: dict[str, Any]) -> tuple[str, str] | None:
    kind = row.get("kind")
    direction = row.get("direction")
    mapped_direction = {"bullish": "up", "bearish": "down"}.get(direction)
    if module == "cup_handle":
        return "cup_handle", "up"
    if module == "diamond":
        if kind not in {"top", "bottom"} or mapped_direction is None:
            return None
        return ("diamond_top" if kind == "top" else "diamond_bottom"), mapped_direction
    if module == "head_shoulders":
        if kind not in {"top", "bottom"} or mapped_direction is None:
            return None
        return (
            "head_shoulders" if kind == "top" else "inverse_head_shoulders",
            mapped_direction,
        )
    if module == "consolidation":
        aliases = {"symmetrical_triangle": "symmetric_triangle"}
        mapped = aliases.get(kind, kind)
        if mapped_direction is not None:
            return mapped, mapped_direction
        bias = row.get("bias")
        # The schema requires a direction even for an unbiased forming pattern.
        return mapped, "up" if bias != "bearish" else "down"
    if module == "flag_pennant":
        if kind not in {"flag", "pennant"} or mapped_direction is None:
            return None
        mapped = ("bull" if direction == "bullish" else "bear") + "_" + kind
        return mapped, mapped_direction
    return None


def _start_at(module: str, row: dict[str, Any]) -> datetime:
    keys = {
        "cup_handle": ("left_date",),
        "diamond": ("upper_left_date", "lower_left_date"),
        "consolidation": ("start_date",),
        "head_shoulders": ("left_shoulder_date",),
        "flag_pennant": ("pole_start_date",),
    }[module]
    values = [row[key] for key in keys if row.get(key) is not None]
    anchors = [
        value
        for key, value in row.items()
        if key.endswith("_date") and value is not None
    ]
    candidates = values or anchors
    if not candidates:
        raise ValueError(f"{module} detection is missing its start anchor")
    return min(candidates)


def _stop_variants(
    module: str, row: dict[str, Any]
) -> dict[str, dict[str, Any] | None]:
    fields = {
        "diamond": (
            ("apex_stop", "target_before_apex_stop", None),
            ("swing_stop", "target_before_swing_stop", None),
        ),
        "consolidation": (
            ("line_stop", "target_before_line_stop", "line_reward_risk"),
            ("swing_stop", "target_before_swing_stop", "swing_reward_risk"),
        ),
        "head_shoulders": (
            ("head_stop", "target_before_head_stop", "head_reward_risk"),
            ("shoulder_stop", "target_before_shoulder_stop", "shoulder_reward_risk"),
        ),
        "flag_pennant": (
            ("opposite_stop", "target_before_opposite_stop", "reward_risk_opposite"),
            ("midpoint_stop", "target_before_midpoint_stop", "reward_risk_midpoint"),
        ),
    }
    variants: dict[str, dict[str, Any] | None] = {"tight": None, "wide": None}
    if module not in fields:
        return variants
    entry = row.get("breakout_close")
    direction = {"bullish": 1, "bearish": -1}.get(row.get("direction"))
    if entry is None or direction is None:
        return variants

    candidates = []
    for stop_name, outcome_name, rr_name in fields[module]:
        stop = row.get(stop_name)
        if stop is None:
            continue
        risk = direction * (entry - stop)
        if risk <= 0:
            continue
        rr = row.get(rr_name) if rr_name else None
        target = row.get("target")
        reward = direction * (target - entry) if target is not None else None
        if rr is None and reward is not None:
            rr = reward / risk if reward > 0 else None
        if rr is not None and rr <= 0:
            rr = None
        outcome = row.get(outcome_name)
        candidates.append(
            {
                "stop": stop,
                "risk": risk,
                "hit": None if outcome is None else float(bool(outcome)),
                "rr": rr,
            }
        )
    candidates.sort(key=lambda candidate: candidate["risk"])
    if candidates:
        variants["tight"] = candidates[0]
    if len(candidates) > 1:
        variants["wide"] = candidates[-1]
    return variants


def _stops_and_rr(
    module: str, row: dict[str, Any]
) -> tuple[float | None, float | None, float | None, float | None]:
    variants = _stop_variants(module, row)
    tight, wide = variants["tight"], variants["wide"]
    return (
        tight["stop"] if tight else None,
        wide["stop"] if wide else None,
        tight["rr"] if tight else None,
        wide["rr"] if wide else None,
    )


def _anchors(module: str, row: dict[str, Any]) -> dict[str, Any]:
    ignored = {"symbol", "timeframe", "state"}
    return {
        key: value
        for key, value in row.items()
        if key not in ignored
        and (
            key.endswith("_date")
            or key.endswith("_price")
            or key in {"bias", "with_bias", "direction"}
        )
    }


def _bars_since(
    bars: pl.DataFrame, row: dict[str, Any], breakout_at: datetime
) -> int | None:
    times = bars.filter(pl.col("symbol") == row["symbol"]).get_column("time").to_list()
    indices = [index for index, value in enumerate(times) if value == breakout_at]
    if not indices:
        return None
    return len(times) - 1 - indices[-1]


def _squeeze_direction(
    row: dict[str, Any], bars: pl.DataFrame, direction: str
) -> str | None:
    initial_height = row.get("height")
    upper = row.get("upper_at_decision")
    lower = row.get("lower_at_decision")
    if initial_height is None or initial_height <= 0 or upper is None or lower is None:
        return None
    remaining_height = upper - lower
    if remaining_height < 0 or 1 - remaining_height / initial_height <= 0.75:
        return None
    close_row = bars.filter(
        (pl.col("symbol") == row["symbol"]) & (pl.col("time") == row["decision_date"])
    )
    if close_row.is_empty():
        return None
    close = close_row.get_column("close")[0]
    if not lower <= close <= upper:
        return None
    boundaries = {direction: upper if direction == "up" else lower}
    if row.get("direction") is None and row.get("bias") is None:
        boundaries = {"up": upper, "down": lower}
    distances = {
        side: abs(close - level) / level
        for side, level in boundaries.items()
        if level > 0
    }
    best = min(distances, key=distances.__getitem__, default=None)
    return best if best is not None and distances[best] <= 0.02 else None


def _add_cup_baselines(rows: list[dict[str, Any]], bars: pl.DataFrame) -> None:
    series = cup_handle._symbol_series(bars, need_values=False)
    for row in rows:
        if row.get("state") == "completed" and row.get("forward_return_20") is not None:
            row["baseline_return_20"] = cup_handle._baseline_return_20(
                series,
                row["breakout_date"],
                liquidity_window=20,
                min_average_value=0.0,
            )


def _event(
    module: str,
    row: dict[str, Any],
    bars: pl.DataFrame,
    *,
    market: str,
    timeframe: str,
    recent_only: bool = True,
) -> dict[str, Any] | None:
    mapped = _mapped_kind(module, row)
    if mapped is None:
        return None
    kind, direction = mapped
    state = row.get("state")
    if state == "forming":
        squeeze_direction = (
            _squeeze_direction(row, bars, direction)
            if module == "consolidation"
            else None
        )
        event_state = "squeeze" if squeeze_direction else "forming"
        direction = squeeze_direction or direction
        breakout_at = None
    elif state == "completed" or (state == "late" and not recent_only):
        breakout_at = row.get("breakout_date")
        if breakout_at is None or (
            recent_only and _bars_since(bars, row, breakout_at) not in range(5)
        ):
            return None
        event_state = "broke_up" if direction == "up" else "broke_down"
    else:
        return None
    tight, wide, _, _ = _stops_and_rr(module, row)
    breakout_level = row.get("breakout_close")
    if breakout_level is None:
        breakout_level = row.get("right_price") or row.get("neckline_at_decision")
    if breakout_level is None:
        upper = row.get("upper_at_decision", row.get("upper_boundary"))
        lower = row.get("lower_at_decision", row.get("lower_boundary"))
        if direction == "up" and upper is not None:
            breakout_level = upper
        elif direction == "down" and lower is not None:
            breakout_level = lower
        elif upper is not None and lower is not None:
            breakout_level = (upper + lower) / 2
    start = _start_at(module, row)
    return {
        "symbol": row["symbol"],
        "venue": _venue(market),
        "kind": kind,
        "direction": direction,
        "state": event_state,
        "start_at": start,
        "breakout_at": breakout_at,
        "breakout_level": breakout_level,
        "target": row.get("target"),
        "stop_tight": tight,
        "stop_wide": wide,
        "height": row.get("height", row.get("pole_length")),
        "anchors": _anchors(module, row),
    }


def detect(
    bars: pl.DataFrame, *, market: str, timeframe: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    detections: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for module in MODULES:
        name = module.__name__.rsplit(".", 1)[-1]
        if module is cup_handle:
            run = module.detect_patterns_detailed(
                bars,
                timeframe=timeframe,
                state="all",
                max_cup_depth=0.50 if market in {"upbit", "binance"} else 0.45,
            )
            patterns = run.patterns
            module_rows = [dict(row) for row in patterns.iter_rows(named=True)]
            _add_cup_baselines(module_rows, run.bars)
            detections.extend({"module": name, "row": row} for row in module_rows)
            counts[name] = patterns.height
            events.extend(
                event
                for row in patterns.iter_rows(named=True)
                if (
                    event := _event(
                        name, row, run.bars, market=market, timeframe=timeframe
                    )
                )
                is not None
            )
            continue
        elif module is flag_pennant:
            run = module.detect_patterns_detailed(bars, timeframe=timeframe)
            patterns = run.patterns
        else:
            run = module.detect_patterns_detailed(bars, timeframe=timeframe)
            patterns = run.patterns
        rows = patterns.iter_rows(named=True)
        module_rows = [dict(row) for row in rows]
        detections.extend({"module": name, "row": row} for row in module_rows)
        counts[name] = len(module_rows)
        events.extend(
            event
            for row in module_rows
            if (
                event := _event(name, row, run.bars, market=market, timeframe=timeframe)
            )
            is not None
        )
    return detections, events, counts


def _converted_by_kind(
    detections: list[dict[str, Any]], *, market: str, cost_bps: int | None = None
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Completed detections per (kind, direction) with outcome and cost fields."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in detections:
        module, row = item["module"], item["row"]
        if row.get("state") != "completed":
            continue
        mapped = _mapped_kind(module, row)
        if mapped is None:
            continue
        key = mapped
        grouped[key].append({"module": module, **row})
    bps = COST_BPS[market] if cost_bps is None else cost_bps
    result: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for key, rows in grouped.items():
        converted = []
        for row in rows:
            module = row.pop("module")
            variants = _stop_variants(module, row)
            entry = row.get("breakout_close")
            tight, wide = variants["tight"], variants["wide"]
            converted.append(
                {
                    "row": row,
                    "positive": row.get("forward_return_20"),
                    "baseline": row.get("baseline_return_20"),
                    "hit_tight": tight["hit"] if tight else None,
                    "rr_tight": tight["rr"] if tight else None,
                    "hit_wide": wide["hit"] if wide else None,
                    "rr_wide": wide["rr"] if wide else None,
                    "cost_tight": _cost_r(
                        bps,
                        entry,
                        tight["risk"] if tight else None,
                    ),
                    "cost_wide": _cost_r(
                        bps,
                        entry,
                        wide["risk"] if wide else None,
                    ),
                }
            )
        result[key] = converted
    return result


def _stat_rows(
    detections: list[dict[str, Any]], *, market: str, timeframe: str
) -> list[dict[str, Any]]:
    grouped = _converted_by_kind(detections, market=market)
    result = []
    for kind in KINDS:
        for direction in ("up", "down"):
            result.append(
                _summarize(kind, direction, market, grouped.get((kind, direction), []))
            )
    return result


def _summarize(
    kind: str, direction: str, market: str, converted: list[dict[str, Any]]
) -> dict[str, Any]:
    def vals(key: str) -> list[float]:
        return [float(item[key]) for item in converted if item[key] is not None]

    rates = [vals("hit_tight"), vals("hit_wide")]
    rrs = [vals("rr_tight"), vals("rr_wide")]
    costs = [vals("cost_tight"), vals("cost_wide")]
    samples = len(converted)
    pos = vals("positive")
    baselines = vals("baseline")
    reason_map: dict[str, Any] = {}
    if samples == 0:
        reason_map["sample"] = "no_completed_patterns"
    for index, suffix in enumerate(("tight", "wide")):
        if not rates[index]:
            reason_map[f"{suffix}_outcome"] = "outcome_unavailable"
        if not rrs[index]:
            reason_map[f"{suffix}_planned_rr"] = "planned_rr_unavailable"
        if not costs[index]:
            reason_map[f"{suffix}_cost_r"] = "stop_risk_unavailable"

    def expectancy(index: int) -> float | None:
        if not rates[index] or not rrs[index] or not costs[index]:
            return None
        rate = sum(rates[index]) / len(rates[index])
        rr, cost = (
            statistics.median(rrs[index]),
            statistics.median(costs[index]),
        )
        return rate * rr - (1 - rate) - cost

    return {
        "kind": kind,
        "direction": direction,
        "sample_count": samples,
        "positive_return_20_share": sum(value > 0 for value in pos) / len(pos)
        if pos
        else None,
        "median_return_20": statistics.median(pos) if pos else None,
        "baseline_median_return_20": statistics.median(baselines)
        if baselines
        else None,
        "target_before_tight_stop_rate": sum(rates[0]) / len(rates[0])
        if rates[0]
        else None,
        "target_before_wide_stop_rate": sum(rates[1]) / len(rates[1])
        if rates[1]
        else None,
        "median_planned_rr_tight": statistics.median(rrs[0]) if rrs[0] else None,
        "median_planned_rr_wide": statistics.median(rrs[1]) if rrs[1] else None,
        "cost_bps": COST_BPS[market],
        "expectancy_r_tight": expectancy(0),
        "expectancy_r_wide": expectancy(1),
        "reasons": reason_map,
    }


def _cost_r(bps: int, entry: float | None, risk: float | None) -> float | None:
    if entry is None or risk is None or entry <= 0 or risk <= 0:
        return None
    return (bps / 10000) * entry / risk


@dataclass
class _SignalBars:
    frame: pl.DataFrame
    times: list[datetime]
    positions: dict[datetime, int]
    closes: list[float]
    highs: list[float]
    lows: list[float]
    volumes: list[float]

    @classmethod
    def from_frame(cls, frame: pl.DataFrame) -> _SignalBars:
        times = frame["time"].to_list()
        return cls(
            frame,
            times,
            {moment: index for index, moment in enumerate(times)},
            *(frame[column].to_list() for column in ("close", "high", "low", "volume")),
        )


def _project(
    row: dict[str, Any], bars: _SignalBars, left: str, right: str, index: int
) -> float | None:
    a = bars.positions.get(row.get(f"{left}_date"))
    b = bars.positions.get(row.get(f"{right}_date"))
    if a is None or b is None or a == b:
        return None
    return diamond._Swing(a, row[f"{left}_price"]).project(
        diamond._Swing(b, row[f"{right}_price"]), index
    )


def _boundaries(
    module: str, row: dict[str, Any], bars: _SignalBars, index: int
) -> tuple[float | None, float | None]:
    if module == "diamond":
        return (
            _project(row, bars, "upper_apex", "upper_right", index),
            _project(row, bars, "lower_apex", "lower_right", index),
        )
    if module == "cup_handle":
        return row.get("right_price"), row.get("handle_price")
    if module == "head_shoulders":
        if row["direction"] == "bearish":
            return row.get("head_price"), row.get("neckline_at_decision")
        return row.get("neckline_at_decision"), row.get("head_price")
    if module == "flag_pennant":
        return row.get("upper_boundary"), row.get("lower_boundary")
    return row.get("upper_at_decision"), row.get("lower_at_decision")


def _trade_levels(
    close: float, sign: int, target: float | None, *stops: float | None
) -> dict[str, float | None]:
    valid = sorted(
        {stop for stop in stops if stop is not None and sign * (close - stop) > 0},
        key=lambda stop: sign * (close - stop),
    )
    return {
        "target": target
        if target is not None and sign * (target - close) > 0
        else None,
        "stop_tight": valid[0] if valid else None,
        "stop_wide": valid[-1] if len(valid) > 1 else None,
    }


def _signal_event(
    event: dict[str, Any], kind: str, moment: datetime, close: float, **changes: Any
) -> dict[str, Any]:
    state = event["state"] if kind == "breakout" else kind
    anchors = event["anchors"] | {
        "signal_kind": kind,
        "signal_at": moment.isoformat(),
        "entry_close": close,
    }
    if kind in {"squeeze", "retest"}:
        anchors["label"] = {"squeeze": "돌파 임박", "retest": "되돌림"}[kind]
    return event | {"state": state, "anchors": anchors} | changes


def _confluence(
    bars: _SignalBars, index: int, sign: int, market: str, kr_flags: set[str]
) -> dict[str, Any]:
    volume = bars.volumes
    previous = sum(volume[index - _WINDOW : index]) if index >= _WINDOW else 0
    ratio = volume[index] * _WINDOW / previous if previous > 0 else None
    span = 365 if market in {"upbit", "binance"} else 252
    near_high = near_low = False
    if index + 1 >= span:
        start = index + 1 - span
        if sign > 0:
            near_high = bars.closes[index] >= 0.95 * max(bars.highs[start : index + 1])
        else:
            near_low = bars.closes[index] <= 1.05 * min(bars.lows[start : index + 1])
    return {
        "volume_ratio": ratio,
        "confluence": {
            "volume_ratio_gte_1_8": ratio is not None and ratio >= 1.8,
            "kr_vol_surge": VOL in kr_flags,
            "kr_rs_gte_90": RS in kr_flags,
            "near_52_week_high": near_high,
            "near_52_week_low": near_low,
        },
    }


def _squeeze_signal(
    module: str,
    row: dict[str, Any],
    bars: _SignalBars,
    index: int,
    event: dict[str, Any],
) -> dict[str, Any] | None:
    if module == "flag_pennant" and row["kind"] == "pennant":
        start = bars.positions[row["pole_end_date"]] + 1
        upper = _project(row, bars, "upper_left", "upper_right", start)
        lower = _project(row, bars, "lower_left", "lower_right", start)
        if upper is not None and lower is not None:
            row = row | {
                "height": upper - lower,
                "upper_at_decision": row["upper_boundary"],
                "lower_at_decision": row["lower_boundary"],
            }
    direction = _squeeze_direction(row, bars.frame, event["direction"])
    if direction is None:
        return None
    close = bars.closes[index]
    sign = 1 if direction == "up" else -1
    upper, lower = row["upper_at_decision"], row["lower_at_decision"]
    boundary, opposite = (upper, lower) if sign > 0 else (lower, upper)
    trade = _trade_levels(close, sign, close + sign * row["height"], opposite)
    return _signal_event(
        event,
        "squeeze",
        row["decision_date"],
        close,
        direction=direction,
        breakout_level=boundary,
        **trade,
    )


def _breakout_signal(
    module: str,
    row: dict[str, Any],
    bars: _SignalBars,
    index: int,
    event: dict[str, Any],
    market: str,
    kr_flags: set[str],
) -> dict[str, Any] | None:
    sign = 1 if event["direction"] == "up" else -1
    upper, lower = _boundaries(module, row, bars, index)
    boundary, opposite = (upper, lower) if sign > 0 else (lower, upper)
    close = bars.closes[index]
    if boundary is None or boundary <= 0 or sign * (close - boundary) <= 0:
        return None
    height = event["height"]
    if module == "cup_handle":
        height = boundary - row["bottom_price"]
        stops = (row.get("handle_price"), row.get("bottom_price"))
    else:
        stops = (event["stop_tight"], event["stop_wide"])
    if row["state"] == "late":
        stops = (opposite,)
    target = row.get("target")
    if target is None and height:
        target = close + sign * height
    trade = _trade_levels(close, sign, target, *stops)
    breakout = _signal_event(
        event,
        "breakout",
        row["breakout_date"],
        close,
        breakout_level=boundary,
        height=height,
        **trade,
    )
    breakout["anchors"].update(_confluence(bars, index, sign, market, kr_flags))

    breakout["anchors"]["opposite_boundary"] = opposite
    return breakout


def _followups(
    breakout: dict[str, Any],
    bars: _SignalBars,
    retest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    anchors = breakout["anchors"]
    sign = 1 if breakout["direction"] == "up" else -1
    boundary = float(breakout["breakout_level"])
    opposite = anchors.get("opposite_boundary")
    close = float(anchors["entry_close"])
    height = float(breakout["height"]) if breakout["height"] is not None else None
    levels = [
        float(breakout[field]) if breakout[field] is not None else None
        for field in ("target", "stop_tight", "stop_wide")
    ]
    after = _signal_time(retest) if retest is not None else breakout["breakout_at"]
    start = bisect_right(bars.times, after)
    signals = []
    retested = retest is not None
    near_limit = boundary * (1 + sign * 0.015)
    for i in range(start, len(bars.closes)):
        entry = bars.closes[i]
        away = sign * (entry - boundary)
        if away < 0:
            # A close beyond the far edge invalidates the setup without
            # setting up the inside-pattern reversal entry.
            if opposite is not None and sign * (entry - opposite) < 0:
                break
            reversal = "down" if sign > 0 else "up"
            reversal_target = entry - sign * height if height else None
            trade = _trade_levels(entry, -sign, reversal_target, boundary, close)
            signals.append(
                _signal_event(
                    breakout,
                    "failed",
                    bars.times[i],
                    entry,
                    direction=reversal,
                    **trade,
                )
            )
            break
        touches = (
            bars.lows[i] <= near_limit if sign > 0 else bars.highs[i] >= near_limit
        )
        if not retested and touches:
            trade = _trade_levels(entry, sign, *levels)
            signals.append(
                _signal_event(breakout, "retest", bars.times[i], entry, **trade)
            )
            retested = True
    return signals


def _event_key(event: dict[str, Any]) -> tuple:
    return tuple(event[key] for key in ("symbol", "venue", "kind", "start_at", "state"))


def _session(moment: datetime) -> date:
    return moment.astimezone(_KST).date()


async def _signal_inputs(
    conn: Any,
    detections: list[dict[str, Any]],
    market: str,
    timeframe: str,
    *,
    required_session: date | None = None,
) -> tuple[dict[date, dict[str, set[str]]], dict[date, set[str]], list[dict[str, Any]]]:
    unresolved: dict[date, set[str]] = {}
    flags: dict[date, dict[str, set[str]]] = {}
    sessions = (
        {
            _session(moment)
            for item in detections
            if (moment := item["row"].get("breakout_date")) is not None
        }
        if market == "kr"
        else set()
    )
    if required_session is not None:
        sessions.add(required_session)
    if sessions:
        for row in await conn.fetch(_SELECT_KR_SIGNALS, sorted(sessions), VERSION_V1):
            # The left join also returns committed sessions with zero events.
            session = row["session_date"]
            symbols = flags.setdefault(session, {})
            if session not in unresolved:
                reasons = json.loads(row["undeterminable"])
                unresolved[session] = {
                    symbol
                    for signal in (VOL, RS)
                    for symbols_for_reason in reasons.get(signal, {}).values()
                    for symbol in symbols_for_reason
                }
            if row["symbol"] is None:
                continue
            if (
                row["signal"] == RS
                and json.loads(row["signal_values"]).get("percentile", 0) < 90
            ):
                continue
            symbols.setdefault(row["symbol"], set()).add(row["signal"])
    if required_session is not None and required_session not in flags:
        raise RuntimeError(
            f"KR 신호 집계 커밋 대기 중 ({required_session.isoformat()})"
        )
    captured = []
    for raw in await conn.fetch(
        _SELECT_CAPTURED_SIGNALS, market, timeframe, DEFINITION_VERSION
    ):
        event = dict(raw)
        event["anchors"] = json.loads(event["anchors"])
        captured.append(event)
    return flags, unresolved, captured


def _plan_signals(
    bars: pl.DataFrame,
    detections: list[dict[str, Any]],
    events: list[dict[str, Any]],
    *,
    market: str,
    timeframe: str,
    flags: dict[date, dict[str, set[str]]],
    captured: list[dict[str, Any]],
    unresolved: dict[date, set[str]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    unresolved = unresolved or {}
    canonical = cup_handle.canonical_bars(bars)
    instruments = {
        symbol: _SignalBars.from_frame(group)
        for (symbol,), group in canonical.group_by("symbol", maintain_order=True)
    }
    pending = {_event_key(event): event for event in events}
    samples = {_event_key(event): event for event in captured}
    captured_breakouts = {
        key[:-1]: event
        for key, event in samples.items()
        if event["anchors"]["signal_kind"] == "breakout"
    }
    for episode, breakout in captured_breakouts.items():
        history = instruments.get(breakout["symbol"])
        if history is None or (*episode, "failed") in samples:
            continue
        for signal in _followups(breakout, history, samples.get((*episode, "retest"))):
            key = _event_key(signal)
            samples[key] = pending[key] = signal

    for item in detections:
        module, row = item["module"], item["row"]
        history = instruments.get(row["symbol"])
        if history is None or _mapped_kind(module, row) is None:
            continue
        if row["state"] == "forming":
            moment = row["decision_date"]
            index = history.positions.get(moment)
            if index is None:
                continue
            event = _event(
                module, row, history.frame, market=market, timeframe=timeframe
            )
            squeeze = _squeeze_signal(module, row, history, index, event)
            if squeeze is not None:
                forming = event | {"state": "forming"}
                pending.setdefault(_event_key(forming), forming)
                key = _event_key(squeeze)
                samples.setdefault(key, squeeze)
                pending[key] = samples[key]
            continue
        if row["state"] not in {"completed", "late"}:
            continue
        moment = row.get("breakout_date")
        index = history.positions.get(moment)
        if index is None:
            continue
        event = _event(
            module,
            row,
            history.frame,
            market=market,
            timeframe=timeframe,
            recent_only=False,
        )
        if event is None:
            continue
        # Only verified closes are breakout signals in this definition.
        key = _event_key(event)
        pending.pop(key, None)
        session = _session(moment)
        if key[:-1] in captured_breakouts:
            continue
        if market == "kr" and (
            session not in flags or row["symbol"] in unresolved.get(session, ())
        ):
            continue
        breakout = _breakout_signal(
            module,
            row,
            history,
            index,
            event,
            market,
            flags.get(session, {}).get(row["symbol"], set()),
        )
        if breakout is None:
            continue
        signals = [breakout, *_followups(breakout, history)]
        # Previously unavailable KR evidence can arrive after the normal publish window.
        publish = market == "kr" or any(
            len(history.times) - history.positions[_signal_time(signal)] <= 5
            for signal in signals
        )
        for signal in signals:
            key = _event_key(signal)
            sample = samples.setdefault(key, signal)
            if publish:
                pending[key] = sample
    return list(pending.values()), _signal_stats(samples.values(), instruments, market)


def _signal_time(event: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(event["anchors"]["signal_at"])


def _signal_metrics(
    event: dict[str, Any],
    bars: _SignalBars,
    index: int,
    baseline: float | None,
    bps: int,
) -> dict[str, Any]:
    entry = float(event["anchors"]["entry_close"])
    sign = 1 if event["direction"] == "up" else -1
    target = float(event["target"]) if event["target"] is not None else None
    end = index + _WINDOW + 1
    full_window = len(bars.closes) >= end
    metrics = {
        "positive": sign * (bars.closes[end - 1] / entry - 1) if full_window else None,
        "baseline": sign * baseline if baseline is not None and full_window else None,
    }
    future = list(
        zip(bars.highs[index + 1 : end], bars.lows[index + 1 : end], strict=True)
    )
    for variant in ("tight", "wide"):
        stop = event[f"stop_{variant}"]
        risk = sign * (entry - float(stop)) if stop is not None else None
        hit = rr = None
        if risk is not None and risk > 0 and target is not None:
            rr = sign * (target - entry) / risk
            hit = 0.0 if full_window else None
            for high, low in future:
                favorable, adverse = (high, low) if sign > 0 else (low, high)
                if sign * (adverse - float(stop)) <= 0:
                    hit = 0.0
                    break
                if sign * (favorable - target) >= 0:
                    hit = 1.0
                    break
        metrics.update(
            {
                f"hit_{variant}": hit,
                f"rr_{variant}": rr,
                f"cost_{variant}": _cost_r(bps, entry, risk),
            }
        )
    return metrics


def _signal_stats(
    samples: Iterable[dict[str, Any]], instruments: dict[str, _SignalBars], market: str
) -> list[dict[str, Any]]:
    series = {
        symbol: (bars.times, bars.closes, None) for symbol, bars in instruments.items()
    }
    baselines: dict[datetime, float | None] = {}
    cohorts: dict[tuple[str, str, str, bool], list[dict[str, Any]]] = defaultdict(list)
    for event in samples:
        moment = _signal_time(event)
        bars = instruments.get(event["symbol"])
        if bars is None or moment not in bars.positions:
            continue
        if moment not in baselines:
            baselines[moment] = cup_handle._baseline_return_20(
                series, moment, liquidity_window=_WINDOW, min_average_value=0
            )
        anchors = event["anchors"]
        key = (
            event["kind"],
            event["direction"],
            anchors["signal_kind"],
            any(anchors.get("confluence", {}).values()),
        )
        cohorts[key].append(
            _signal_metrics(
                event, bars, bars.positions[moment], baselines[moment], COST_BPS[market]
            )
        )
    stats = []
    for kind, direction, signal_kind, has_confluence in sorted(cohorts):
        stat = _summarize(
            kind,
            direction,
            market,
            cohorts[kind, direction, signal_kind, has_confluence],
        )
        stat["reasons"].update(signal_kind=signal_kind, has_confluence=has_confluence)
        stats.append(stat)
    return stats


async def write(
    conn: Any,
    *,
    market: str,
    timeframe: str,
    bars: pl.DataFrame,
    detections: list[dict[str, Any]],
    events: list[dict[str, Any]],
    counts: dict[str, int],
    signal_stats: Iterable[dict[str, Any]] = (),
) -> dict[str, Any]:
    computed_input = bars.get_column("time").max() if bars.height else None
    stats = _stat_rows(detections, market=market, timeframe=timeframe)
    stats.extend(signal_stats)
    async with conn.transaction():
        run = await conn.fetchrow(
            _INSERT_RUN,
            market,
            timeframe,
            DEFINITION_VERSION,
            computed_input,
            _json(counts),
        )
        if run is None:
            raise RuntimeError("chart pattern run was not inserted")
        run_id, computed_at = int(run["id"]), run["computed_at"]
        event_count = 0
        for event in events:
            status = await conn.execute(
                _INSERT_EVENT,
                run_id,
                market,
                timeframe,
                event["symbol"],
                event["venue"],
                event["kind"],
                event["direction"],
                event["state"],
                event["start_at"],
                event["breakout_at"],
                event["breakout_level"],
                event["target"],
                event["stop_tight"],
                event["stop_wide"],
                event["height"],
                _json(event["anchors"]),
                DEFINITION_VERSION,
            )
            event_count += int(status.rsplit(" ", 1)[-1])
        for stat in stats:
            await conn.execute(
                _INSERT_STAT,
                run_id,
                market,
                timeframe,
                stat["kind"],
                stat["direction"],
                DEFINITION_VERSION,
                stat["sample_count"],
                stat["positive_return_20_share"],
                stat["median_return_20"],
                stat["baseline_median_return_20"],
                stat["target_before_tight_stop_rate"],
                stat["target_before_wide_stop_rate"],
                stat["median_planned_rr_tight"],
                stat["median_planned_rr_wide"],
                stat["cost_bps"],
                stat["expectancy_r_tight"],
                stat["expectancy_r_wide"],
                _json(stat["reasons"]),
            )
    return {
        "run_id": run_id,
        "computed_at": computed_at,
        "events_inserted": event_count,
        "stats_inserted": len(stats),
    }


async def run(args: argparse.Namespace) -> int:
    required_session = None
    if getattr(args, "wait_for_kr_signals", False):
        required_session = previous_trading_session(today_kst())
        if required_session is None:
            raise RuntimeError("최근 KRX 세션을 확인할 수 없습니다")
    bars = await load_bars(args.market, args.timeframe, None)
    detections, events, counts = detect(
        bars, market=args.market, timeframe=args.timeframe
    )
    stats = _stat_rows(detections, market=args.market, timeframe=args.timeframe)
    async with pi_read_transaction() as reader:
        flags, unresolved, captured = await _signal_inputs(
            reader,
            detections,
            args.market,
            args.timeframe,
            required_session=required_session,
        )
    events, signal_stats = _plan_signals(
        bars,
        detections,
        events,
        market=args.market,
        timeframe=args.timeframe,
        flags=flags,
        captured=captured,
        unresolved=unresolved,
    )
    stats.extend(signal_stats)
    summary: dict[str, Any] = {
        "status": "dry_run",
        "market": args.market,
        "timeframe": args.timeframe,
        "definition_version": DEFINITION_VERSION,
        "input_basis_at": bars.get_column("time").max() if bars.height else None,
        "pattern_counts": counts,
        "events_planned": len(events),
        "stats_planned": len(stats),
        "expectancy_rows": sum(
            row["expectancy_r_tight"] is not None
            or row["expectancy_r_wide"] is not None
            for row in stats
        ),
    }
    if args.commit:
        import asyncpg

        dsn = os.environ.get(AT_PI_WRITE_DSN)
        if not dsn:
            raise RuntimeError(f"{AT_PI_WRITE_DSN} is not set")
        conn = await asyncpg.connect(dsn)
        try:
            summary.update(
                await write(
                    conn,
                    market=args.market,
                    timeframe=args.timeframe,
                    bars=bars,
                    detections=detections,
                    events=events,
                    counts=counts,
                    signal_stats=signal_stats,
                )
            )
        finally:
            await conn.close()
        summary["status"] = "committed"
    print(json.dumps(summary, sort_keys=True, default=_json_default))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--market", choices=("kr", "us", "upbit", "binance"), required=True
    )
    parser.add_argument("--timeframe", choices=("1d",), required=True)
    parser.add_argument("--commit", action="store_true")
    parser.add_argument(
        "--wait-for-kr-signals",
        action="store_true",
        help="require a committed KR signal run for the previous KRX session",
    )
    args = parser.parse_args(argv)
    if args.wait_for_kr_signals and args.market != "kr":
        parser.error("--wait-for-kr-signals requires --market kr")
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
