"""Record daily chart-pattern detections in the append-only AT pattern store."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime
from typing import Any

import polars as pl

from barlab.patterns import (
    consolidation,
    cup_handle,
    diamond,
    flag_pennant,
    head_shoulders,
)
from barlab.patterns.cup_handle import load_bars

AT_PI_WRITE_DSN = "AT_PI_WRITE_DSN"
DEFINITION_VERSION = "barlab-patterns-v1"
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


def _is_squeeze(row: dict[str, Any], bars: pl.DataFrame) -> bool:
    initial_height = row.get("height")
    upper = row.get("upper_at_decision")
    lower = row.get("lower_at_decision")
    if initial_height is None or initial_height <= 0 or upper is None or lower is None:
        return False
    remaining_height = upper - lower
    if remaining_height < 0 or 1 - remaining_height / initial_height <= 0.75:
        return False
    close_row = bars.filter(
        (pl.col("symbol") == row["symbol"]) & (pl.col("time") == row["decision_date"])
    )
    if close_row.is_empty():
        return False
    close = close_row.get_column("close")[0]
    return any(
        boundary > 0 and abs(close - boundary) / boundary <= 0.02
        for boundary in (upper, lower)
    )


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
    module: str, row: dict[str, Any], bars: pl.DataFrame, *, market: str, timeframe: str
) -> dict[str, Any] | None:
    mapped = _mapped_kind(module, row)
    if mapped is None:
        return None
    kind, direction = mapped
    state = row.get("state")
    if state == "forming":
        event_state = (
            "squeeze"
            if module == "consolidation" and _is_squeeze(row, bars)
            else "forming"
        )
        breakout_at = None
    elif state == "completed":
        breakout_at = row.get("breakout_date")
        if breakout_at is None or _bars_since(bars, row, breakout_at) not in range(5):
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


def _stat_rows(
    detections: list[dict[str, Any]], *, market: str, timeframe: str
) -> list[dict[str, Any]]:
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
    result = []
    for kind in KINDS:
        for direction in ("up", "down"):
            rows = grouped[(kind, direction)]
            converted = []
            for row in rows:
                module = row.pop("module")
                variants = _stop_variants(module, row)
                entry = row.get("breakout_close")
                bps = COST_BPS[market]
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

            def vals(key: str) -> list[float]:
                return [float(item[key]) for item in converted if item[key] is not None]

            rates = [vals("hit_tight"), vals("hit_wide")]
            rrs = [vals("rr_tight"), vals("rr_wide")]
            costs = [vals("cost_tight"), vals("cost_wide")]
            samples = len(converted)
            pos = vals("positive")
            baselines = vals("baseline")
            reason_map: dict[str, str] = {}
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

            result.append(
                {
                    "kind": kind,
                    "direction": direction,
                    "sample_count": samples,
                    "positive_return_20_share": sum(value > 0 for value in pos)
                    / len(pos)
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
                    "median_planned_rr_tight": statistics.median(rrs[0])
                    if rrs[0]
                    else None,
                    "median_planned_rr_wide": statistics.median(rrs[1])
                    if rrs[1]
                    else None,
                    "cost_bps": COST_BPS[market],
                    "expectancy_r_tight": expectancy(0),
                    "expectancy_r_wide": expectancy(1),
                    "reasons": reason_map,
                }
            )
    return result


def _cost_r(bps: int, entry: float | None, risk: float | None) -> float | None:
    if entry is None or risk is None or entry <= 0 or risk <= 0:
        return None
    return (bps / 10000) * entry / risk


async def write(
    conn: Any,
    *,
    market: str,
    timeframe: str,
    bars: pl.DataFrame,
    detections: list[dict[str, Any]],
    events: list[dict[str, Any]],
    counts: dict[str, int],
) -> dict[str, Any]:
    computed_input = bars.get_column("time").max() if bars.height else None
    stats = _stat_rows(detections, market=market, timeframe=timeframe)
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
    bars = await load_bars(args.market, args.timeframe, None)
    detections, events, counts = detect(
        bars, market=args.market, timeframe=args.timeframe
    )
    stats = _stat_rows(detections, market=args.market, timeframe=args.timeframe)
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
