"""Describe exact evidence combinations on the offline DEV archive."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import polars as pl

from barlab.patterns import null

from . import study
from .events import EVIDENCE_TYPES

REGIMES = ("trend", "range", "unknown")
REQUIRED = sorted(EVIDENCE_TYPES) + [
    "order_block+sweep",
    "channel_touch+order_block",
    "channel_touch+order_block+sweep",
    "fvg+sweep",
]
BAR_KEYS = ("market", "symbol", "tf", "direction", "decision_at")
EVIDENCE_COLUMNS = ("evidence_type", "available_at", "zone_lo", "zone_hi")
SUMMARY_COLUMNS = ("tf", "decision_at", "entry_at", "outcome_status", "net_r")


def regime_label() -> pl.Expr:
    daily = pl.col("trend_structure_1d")
    return (
        pl.when(daily.is_in(["up", "down"]))
        .then(pl.lit("trend"))
        .when(daily == "range")
        .then(pl.lit("range"))
        .otherwise(pl.lit("unknown"))
        .alias("regime")
    )


def group_candidates(frame: pl.DataFrame) -> pl.DataFrame:
    """Retain one row per primary event and attach its exact evidence set."""
    candidates = frame.filter(
        pl.col("evidence_type").is_in(sorted(EVIDENCE_TYPES))
        & ~pl.col("detector").str.ends_with("_control").fill_null(False)
    )
    by_bar = defaultdict(list)
    for index, row in enumerate(
        candidates.select(*BAR_KEYS, *EVIDENCE_COLUMNS).iter_rows()
    ):
        by_bar[row[: len(BAR_KEYS)]].append((index, *row[len(BAR_KEYS) :]))
    combinations = [""] * candidates.height
    for peers in by_bar.values():
        for index, kind, at, lo, hi in peers:
            evidence = {kind}
            if at is not None and lo is not None and hi is not None:
                evidence.update(
                    peer_kind
                    for _, peer_kind, peer_at, peer_lo, peer_hi in peers
                    if peer_at is not None
                    and peer_at <= at
                    and peer_lo is not None
                    and peer_hi is not None
                    and max(lo, peer_lo) <= min(hi, peer_hi)
                )
            combinations[index] = "+".join(sorted(evidence))
    return candidates.with_columns(
        pl.Series("combination", combinations, dtype=pl.String), regime_label()
    )


def _interval(closed: pl.DataFrame) -> str:
    weeks = (
        closed.group_by(pl.col("decision_at").dt.truncate("1w").alias("week"))
        .agg(pl.col("net_r").sum(), pl.len().alias("trades"))
        .sort("week")
    )
    if weeks.height < 2:
        return "not enough data"
    draws = np.random.default_rng(study.BOOTSTRAP_SEED).integers(
        weeks.height, size=(study.BOOTSTRAP_DRAWS, weeks.height)
    )
    means = weeks["net_r"].to_numpy()[draws].sum(axis=1) / weeks["trades"].to_numpy()[
        draws
    ].sum(axis=1)
    lo, hi = np.quantile(means, [0.025, 0.975])
    return f"{lo:.4f} to {hi:.4f}"


def _cells(grouped: pl.DataFrame):
    return grouped.partition_by("tf", "combination", "regime", as_dict=True)


def statistics(real: pl.DataFrame, null_frames: list[pl.DataFrame]) -> str:
    cells = _cells(real)
    baselines = {}
    for frame in null_frames:
        for key, closed in _cells(
            frame.filter(pl.col("outcome_status") == "closed")
        ).items():
            if closed.height >= null.MIN_SAMPLES:
                baselines.setdefault(key, []).append(closed["net_r"].mean())

    lines = [
        "# Evidence combinations — DEV",
        "",
        "Exact sets by confirming timeframe and causal 1d market regime. "
        "W/L/BE use the sign of net R after the 25 bps round-trip cost. "
        "Entered trades may lack a closed outcome.",
        "",
        f"Means use at least {null.MIN_SAMPLES} closed trades. The 95% interval "
        f"uses {study.BOOTSTRAP_DRAWS:,} UTC-week resamples. The five-hour-block "
        f"null uses {len(null_frames)} seeds with the same threshold per seed.",
        "",
        "| TF | Exact evidence set | Regime | Candidates | Entered | Closed | W/L/BE | Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 |",
        "|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|",
    ]
    combinations = REQUIRED + sorted(set(real["combination"]) - set(REQUIRED))
    empty = real.clear()
    for tf in study.TF:
        for combination in combinations:
            for regime in REGIMES:
                key = (tf, combination, regime)
                candidates = cells.get(key, empty)
                closed = candidates.filter(pl.col("outcome_status") == "closed")
                entered = candidates.filter(
                    pl.col("entry_at").is_not_null()
                    & ~pl.col("outcome_status").is_in(["invalid_risk", "tiny_risk"])
                ).height
                counts = Counter(np.sign(closed["net_r"].to_numpy()))
                mean = interval = baseline = baseline_interval = "not enough data"
                if closed.height >= null.MIN_SAMPLES:
                    mean = study._fmt(closed["net_r"].mean())
                    interval = _interval(closed)
                values = baselines.get(key, [])
                if values:
                    baseline = study._fmt(np.mean(values))
                    baseline_interval = (
                        f"{study._fmt(null.percentile(values, 0.05))} to "
                        f"{study._fmt(null.percentile(values, 0.95))}"
                    )
                lines.append(
                    f"| {tf} | {combination} | {regime} | {candidates.height} | "
                    f"{entered} | {closed.height} | {counts[1]}/{counts[-1]}/{counts[0]} | "
                    f"{mean} | {interval} | {len(values)} | {baseline} | {baseline_interval} |"
                )
    return "\n".join(lines) + "\n"


def run(root: Path, out: Path) -> None:
    _, end = study.WINDOWS["dev"]
    records = [
        row
        for row in study.archive_index(root)
        if study._bounds(row["period"])[0] < end
    ]
    symbols = sorted({row["symbol"] for row in records})
    if not symbols:
        raise ValueError("archive has no DEV shards")
    cache = out / "_cache" / "dev" / study._cache_key(records)
    real, synthetic = [], [[] for _ in study.NULL_SEEDS]
    summary_columns = (*SUMMARY_COLUMNS, "combination", "regime")
    for symbol in symbols:
        print(f"DEV combinations: {symbol}", flush=True)
        path, null_paths = study.run_symbol(root, records, symbol, "dev", cache)
        real.append(group_candidates(pl.read_parquet(path)).select(summary_columns))
        for parts, null_path in zip(synthetic, null_paths, strict=True):
            parts.append(
                group_candidates(pl.read_parquet(null_path)).select(summary_columns)
            )

    (out / "combos-dev-summary.md").write_text(
        statistics(pl.concat(real), [pl.concat(parts) for parts in synthetic])
    )
    print(f"DEV archive records SHA-256: {study.canonical_sha256(records)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=Path("runs/confluence-combos"))
    args = parser.parse_args(argv)
    try:
        run(args.archive_root.expanduser(), args.out.expanduser())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
