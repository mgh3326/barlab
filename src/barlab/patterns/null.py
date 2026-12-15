"""Test chart-pattern expectancy against a block-bootstrap random-price baseline."""

from __future__ import annotations

import argparse
import asyncio
import csv
import math
import random
import statistics
import sys
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from barlab.patterns import double_top_bottom, record
from barlab.patterns.cup_handle import BAR_COLUMNS, canonical_bars, load_bars

BLOCK = 5
MIN_SAMPLES = 30
COST_MULTIPLE = 2
VERDICTS = ("beats_null", "not_distinguishable", "below_null", "insufficient_sample")
# Both a hit-rate stop variant and its R outcomes use the tight stop.
STOP_VARIANT = "tight"
COLUMNS = (
    "market",
    "timeframe",
    "detector",
    "kind",
    "direction",
    "combination",
    "entry_style",
    "samples",
    "r_samples",
    "cost_bps",
    "expectancy_r",
    "t_stat",
    "luck_line",
    "cells",
    "null_seeds",
    "null_mean",
    "null_p05",
    "null_p95",
    "null_share_ge_real",
    "expectancy_r_cost_x2",
    "verdict",
)
_DOUBLE_KIND = {"bullish": ("double_bottom", "up"), "bearish": ("double_top", "down")}

Cell = tuple[str, str, str, str, str]  # detector, kind, direction, combination, style


@dataclass(frozen=True)
class CellResult:
    samples: int
    r_values: tuple[float, ...]
    expectancy: float | None


# ---------------------------------------------------------------- null series


def _blocks(rng: random.Random, count: int, block: int) -> list[int]:
    """Indices of ``count`` records drawn as moving blocks of ``block``."""
    block = max(1, min(block, count))
    picked: list[int] = []
    while len(picked) < count:
        start = rng.randrange(count - block + 1)
        picked.extend(range(start, start + block))
    return picked[:count]


def null_bars(bars: pl.DataFrame, seed: int, *, block: int = BLOCK) -> pl.DataFrame:
    """Rebuild every symbol from block-resampled bars of its own history.

    Each bar after the first is a record of its close-to-close return, its
    open gap, and its high/low excursions beyond the open-close body, plus
    volume and traded value per unit of price. Records move in blocks, so
    volatility clustering inside a block and fat tails survive while the order
    of blocks is destroyed. Prices are rebuilt from the first close and the
    sampled returns, so every rebuilt bar keeps ``low <= open, close <= high``.
    Timestamps are the symbol's own.
    """
    canonical = canonical_bars(bars)
    parts = []
    for (symbol,), group in canonical.group_by("symbol", maintain_order=True):
        rows = group.to_dict(as_series=False)
        o, h, low, c = rows["open"], rows["high"], rows["low"], rows["close"]
        volume, value = rows["volume"], rows["value"]
        count = len(c)
        out = {name: [rows[name][0]] for name in BAR_COLUMNS}
        if count > 1:
            pool = [
                (
                    c[i] / c[i - 1],
                    o[i] / c[i - 1],
                    h[i] / max(o[i], c[i]),
                    min(o[i], c[i]) / low[i],
                    volume[i],
                    value[i] / c[i],
                )
                for i in range(1, count)
            ]
            rng = random.Random(f"{seed}:{symbol}")
            previous = c[0]
            for index, offset in enumerate(_blocks(rng, count - 1, block), start=1):
                ret, gap, up, down, vol, turnover = pool[offset]
                new_open = previous * gap
                new_close = previous * ret
                out["symbol"].append(symbol)
                out["time"].append(rows["time"][index])
                out["open"].append(new_open)
                out["high"].append(max(new_open, new_close) * up)
                out["low"].append(min(new_open, new_close) / down)
                out["close"].append(new_close)
                out["volume"].append(vol)
                out["value"].append(turnover * new_close)
                previous = new_close
        parts.append(pl.DataFrame(out, schema=canonical.schema))
    if not parts:
        return canonical
    return pl.concat(parts)


# ----------------------------------------------------------------- cell stats


def _record_cells(
    bars: pl.DataFrame, *, market: str, timeframe: str, cost_bps: int
) -> dict[Cell, CellResult]:
    detections, _, _ = record.detect(bars, market=market, timeframe=timeframe)
    return _record_cells_from(detections, market=market, cost_bps=cost_bps)


def _record_cells_from(
    detections: list[dict], *, market: str, cost_bps: int
) -> dict[Cell, CellResult]:
    cells: dict[Cell, CellResult] = {}
    grouped = record._converted_by_kind(detections, market=market, cost_bps=cost_bps)
    for (kind, direction), converted in grouped.items():
        if not converted:
            continue
        r_values = tuple(
            float(item["hit_tight"]) * float(item["rr_tight"])
            - (1 - float(item["hit_tight"]))
            - float(item["cost_tight"])
            for item in converted
            if None not in (item["hit_tight"], item["rr_tight"], item["cost_tight"])
        )
        stat = record._summarize(kind, direction, market, converted)
        cells[("record", kind, direction, "", "")] = CellResult(
            len(converted), r_values, stat[f"expectancy_r_{STOP_VARIANT}"]
        )
    return cells


def _double_cells(
    bars: pl.DataFrame, *, timeframe: str, cost_bps: int
) -> dict[Cell, CellResult]:
    run = double_top_bottom.detect_patterns_detailed(
        bars, timeframe=timeframe, round_trip_cost=cost_bps / 10000
    )
    completed = run.patterns.filter(pl.col("state") == "completed")
    cells: dict[Cell, CellResult] = {}
    keys = completed.select("direction", "combination", "entry_style").unique()
    for direction, combination, style in keys.iter_rows():
        group = completed.filter(
            (pl.col("direction") == direction)
            & (pl.col("combination") == combination)
            & (pl.col("entry_style") == style)
        )
        r_values = tuple(group["net_r"].drop_nulls().to_list())
        kind, side = _DOUBLE_KIND[direction]
        cells[("double_top_bottom", kind, side, combination, style)] = CellResult(
            group.height,
            r_values,
            sum(r_values) / len(r_values) if r_values else None,
        )
    return cells


def cell_results(
    bars: pl.DataFrame, *, market: str, timeframe: str, cost_bps: int
) -> dict[Cell, CellResult]:
    """Run every detector and its own outcome code at ``cost_bps``."""
    return {
        **_record_cells(bars, market=market, timeframe=timeframe, cost_bps=cost_bps),
        **_double_cells(bars, timeframe=timeframe, cost_bps=cost_bps),
    }


# ------------------------------------------------------------------ statistics


def t_statistic(expectancy: float | None, r_values: Iterable[float]) -> float | None:
    """Expectancy over the standard error of the per-pattern R outcomes."""
    values = list(r_values)
    if expectancy is None or len(values) < 2:
        return None
    spread = statistics.stdev(values)
    if spread == 0:
        return None
    return expectancy / (spread / math.sqrt(len(values)))


def luck_line(cells: int) -> float:
    """Expected maximum |t| of ``cells`` independent standard-normal tests.

    Exact, E[max |Z|] = integral of 1 - (2 Phi(x) - 1)^N over x >= 0, by the
    trapezoid rule; it approaches sqrt(2 ln N) as N grows.
    """
    if cells < 1:
        return 0.0
    step, top = 0.002, 12.0
    total = 0.0
    previous = 1.0
    x = 0.0
    while x < top:
        x += step
        current = 1 - math.erf(x / math.sqrt(2)) ** cells
        total += (previous + current) / 2 * step
        previous = current
    return total


def percentile(values: list[float], share: float) -> float | None:
    """Linear-interpolated percentile, ``share`` in [0, 1]."""
    if not values:
        return None
    ordered = sorted(values)
    position = share * (len(ordered) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def verdict(
    *,
    r_samples: int,
    expectancy: float | None,
    t_stat: float | None,
    line: float,
    null_p05: float | None,
    null_p95: float | None,
    cost_x2: float | None,
) -> str:
    if r_samples < MIN_SAMPLES or expectancy is None:
        return "insufficient_sample"
    if null_p95 is None or null_p05 is None:
        return "not_distinguishable"
    if (
        expectancy > null_p95
        and t_stat is not None
        and t_stat > line
        and cost_x2 is not None
        and cost_x2 > 0
    ):
        return "beats_null"
    if expectancy < null_p05:
        return "below_null"
    return "not_distinguishable"


def build_rows(
    real: dict[Cell, CellResult],
    stressed: dict[Cell, CellResult],
    nulls: list[dict[Cell, CellResult]],
    *,
    market: str,
    timeframe: str,
) -> list[dict]:
    cells = sorted(real)
    line = luck_line(len(cells))
    bps = record.COST_BPS[market]
    rows = []
    for cell in cells:
        result = real[cell]
        detector, kind, direction, combination, style = cell
        null_values = [
            seed[cell].expectancy
            for seed in nulls
            if cell in seed and seed[cell].expectancy is not None
        ]
        t_stat = t_statistic(result.expectancy, result.r_values)
        p05, p95 = percentile(null_values, 0.05), percentile(null_values, 0.95)
        cost_x2 = stressed[cell].expectancy if cell in stressed else None
        share = (
            sum(value >= result.expectancy for value in null_values) / len(null_values)
            if null_values and result.expectancy is not None
            else None
        )
        rows.append(
            {
                "market": market,
                "timeframe": timeframe,
                "detector": detector,
                "kind": kind,
                "direction": direction,
                "combination": combination,
                "entry_style": style,
                "samples": result.samples,
                "r_samples": len(result.r_values),
                "cost_bps": bps,
                "expectancy_r": result.expectancy,
                "t_stat": t_stat,
                "luck_line": line,
                "cells": len(cells),
                "null_seeds": len(null_values),
                "null_mean": statistics.fmean(null_values) if null_values else None,
                "null_p05": p05,
                "null_p95": p95,
                "null_share_ge_real": share,
                "expectancy_r_cost_x2": cost_x2,
                "verdict": verdict(
                    r_samples=len(result.r_values),
                    expectancy=result.expectancy,
                    t_stat=t_stat,
                    line=line,
                    null_p05=p05,
                    null_p95=p95,
                    cost_x2=cost_x2,
                ),
            }
        )
    return rows


# ---------------------------------------------------------------------- output


def _fmt(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def write_csv(rows: list[dict], path: Path) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        for row in rows:
            writer.writerow(_fmt(row[name]) for name in COLUMNS)


def summary_markdown(
    rows: list[dict], *, market: str, timeframe: str, seeds: int
) -> str:
    cells = len(rows)
    line = rows[0]["luck_line"] if rows else 0.0
    counts = {name: sum(row["verdict"] == name for row in rows) for name in VERDICTS}
    lines = [
        f"# Pattern null test: {market} {timeframe}",
        "",
        f"- Null: {seeds} seeds; each symbol rebuilt from its own bars resampled in "
        f"blocks of {BLOCK}, OHLC re-derived, same detectors, outcome code and costs.",
        f"- Cells reported (N): {cells}.",
        f"- Luck line: {line:.2f} = exact expected maximum |t| of N independent "
        "standard-normal tests (numerical integral of the maximum's survival "
        "function); sqrt(2 ln N) is its large-N approximation. A cell passes "
        "when its t is above this line.",
        f"- Cost stress: real expectancy with costs x{COST_MULTIPLE}.",
        f"- Expectancy is in R on the {STOP_VARIANT} stop; double_top_bottom uses "
        "its own net R.",
        "- Verdicts: " + ", ".join(f"{name} {counts[name]}" for name in VERDICTS) + ".",
        "",
        "| detector | kind | dir | comb | style | n | exp R | t | null mean | "
        "null p5 | null p95 | share null >= real | exp R x2 | verdict |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            "| "
            + " | ".join(
                _fmt(row[name])
                for name in (
                    "detector",
                    "kind",
                    "direction",
                    "combination",
                    "entry_style",
                    "r_samples",
                    "expectancy_r",
                    "t_stat",
                    "null_mean",
                    "null_p05",
                    "null_p95",
                    "null_share_ge_real",
                    "expectancy_r_cost_x2",
                    "verdict",
                )
            )
            + " |"
        )
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------- CLI


def analyze(
    bars: pl.DataFrame, *, market: str, timeframe: str, seeds: int
) -> list[dict]:
    bps = record.COST_BPS[market]
    real = cell_results(bars, market=market, timeframe=timeframe, cost_bps=bps)
    stressed = cell_results(
        bars, market=market, timeframe=timeframe, cost_bps=bps * COST_MULTIPLE
    )
    nulls = [
        cell_results(
            null_bars(bars, seed), market=market, timeframe=timeframe, cost_bps=bps
        )
        for seed in range(seeds)
    ]
    return build_rows(real, stressed, nulls, market=market, timeframe=timeframe)


async def run(
    args: argparse.Namespace,
    loader: Callable[..., Awaitable[pl.DataFrame]] = load_bars,
) -> int:
    bars = await loader(args.market, args.timeframe, None)
    rows = analyze(bars, market=args.market, timeframe=args.timeframe, seeds=args.seeds)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"pattern_null_{args.market}_{args.timeframe}"
    write_csv(rows, out / f"{stem}.csv")
    text = summary_markdown(
        rows, market=args.market, timeframe=args.timeframe, seeds=args.seeds
    )
    (out / f"{stem}.md").write_text(text)
    sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--market", choices=("kr", "us", "upbit"), required=True)
    parser.add_argument("--timeframe", choices=("1d",), required=True)
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--out", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    if args.seeds < 1:
        parser.error("--seeds must be at least 1")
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
