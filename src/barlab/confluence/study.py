"""Run the pre-registered crypto confluence study on offline Binance archives."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from barlab.minute_store.binance_archive import MONTH, next_month, shard_from_record
from barlab.patterns import null

from . import events
from .outcomes import label_outcomes

WINDOWS = {
    "dev": (datetime(2020, 12, 1, tzinfo=UTC), datetime(2024, 4, 1, tzinfo=UTC)),
    "validation": (datetime(2024, 4, 1, tzinfo=UTC), datetime(2026, 7, 1, tzinfo=UTC)),
    "test": (datetime(2026, 7, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
}
TF = ("1h", "4h")
TREND_COLUMNS = (
    "trend_structure_1d",
    "trend_sma_1d",
    "trend_structure_1w",
    "trend_sma_1w",
)
BOOTSTRAP_SEED = 9258
BOOTSTRAP_DRAWS = 10_000
NULL_SEEDS = tuple(range(925800, 925820))
PURGE = timedelta(days=8)
GAP = timedelta(days=8)
PRE_REG = Path(__file__).resolve().parents[3] / "docs/research/confluence/PREREG.md"
DEFAULT_MANIFEST = PRE_REG.with_name("manifest.json")
DEV_COMBOS_APPENDIX = b"\n## DEV-only evidence combinations (hk 9338)\n"


def canonical_sha256(value: object) -> str:
    content = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(content.encode()).hexdigest()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def authorize_window(
    window: str, test_look: str | None, manifest_path: Path
) -> dict | None:
    """Refuse a test look before opening the archive or any output file."""
    if window != "test":
        return None
    if not test_look or datetime.now(UTC).date() < date(2027, 1, 2):
        raise ValueError("TEST is sealed until 2027-01-02 UTC and requires --test-look")
    manifest = json.loads(manifest_path.read_text(), object_pairs_hook=_unique_object)
    prereg = PRE_REG.read_bytes()
    # The DEV appendix is outside the original sealed pre-registration.
    sealed_prereg = prereg.partition(DEV_COMBOS_APPENDIX)[0]
    prereg_digests = {
        hashlib.sha256(content).hexdigest() for content in (prereg, sealed_prereg)
    }
    if (
        manifest.get("manifest_format") != "experiment-manifest/v1"
        or manifest.get("hypothesis_id") != "H-confluence-9258"
        or manifest.get("status") != "sealed"
        or manifest.get("splits", {}).get("test", {}).get("period")
        != ["2026-07-01", "2026-12-31"]
        or manifest.get("hashes", {}).get("prereg_sha256") not in prereg_digests
        or canonical_sha256(manifest) != test_look
    ):
        raise ValueError("TEST requires the matching sealed confluence manifest")
    return manifest


def _bounds(period: str) -> tuple[datetime, datetime]:
    if MONTH.fullmatch(period):
        first = date.fromisoformat(period + "-01")
        after = next_month(first)
    else:
        first = date.fromisoformat(period)
        after = first + timedelta(days=1)
    return datetime(first.year, first.month, first.day, tzinfo=UTC), datetime(
        after.year, after.month, after.day, tzinfo=UTC
    )


def archive_index(root: Path) -> list[dict]:
    records = []
    keys = set()
    for line in (root / "binance/manifest.jsonl").read_text().splitlines():
        record = json.loads(line, object_pairs_hook=_unique_object)
        key = record["path"]
        shard = shard_from_record(key, record)
        if shard.market != "USDT" or key in keys:
            raise ValueError("archive manifest has a non-USDT or duplicate shard")
        keys.add(key)
        records.append(record)
    if not records:
        raise ValueError("archive manifest is empty")
    # A minute must have only one owner: overlapping daily/monthly shards could
    # otherwise duplicate bars or make their contents depend on read order.
    by_symbol = defaultdict(list)
    for record in records:
        by_symbol[record["symbol"]].append(_bounds(record["period"]))
    for intervals in by_symbol.values():
        ordered = sorted(intervals)
        if any(left[1] > right[0] for left, right in zip(ordered, ordered[1:])):
            raise ValueError("overlapping archive shards")
    return sorted(records, key=lambda row: row["path"])


def _snapshot_hash(records: list[dict]) -> str:
    # The pre-test source snapshot stays stable when future test shards arrive.
    snapshot = [
        {key: row[key] for key in ("path", "sha256", "rows")}
        for row in records
        if _bounds(row["period"])[1] <= WINDOWS["test"][0]
    ]
    return canonical_sha256(snapshot)


def read_shard(root: Path, record: dict) -> pl.DataFrame:
    path = root / record["path"]
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
            raise ValueError(f"archive checksum mismatch: {record['path']}")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            members = [name for name in archive.namelist() if name.endswith(".csv")]
            if len(members) != 1:
                raise ValueError("archive must contain exactly one CSV")
            data = archive.read(members[0])
    header = data.split(b",", 1)[0].strip().lower() in (b"open_time", b"opentime")
    frame = pl.read_csv(
        io.BytesIO(data),
        has_header=False,
        skip_rows=int(header),
        columns=[0, 1, 2, 3, 4, 5, 7],
    ).rename(
        {
            "column_0": "raw",
            "column_1": "open",
            "column_2": "high",
            "column_3": "low",
            "column_4": "close",
            "column_5": "volume",
            "column_7": "value",
        }
    )
    if frame.height != record["rows"] or frame.is_empty():
        raise ValueError(f"archive row count mismatch: {record['path']}")
    if any(frame.null_count().row(0)):
        raise ValueError(f"archive contains null fields: {record['path']}")
    raw = pl.col("raw")
    if frame.select(
        pl.when(raw >= 10**14)
        .then(raw % 60_000_000)
        .otherwise(raw % 60_000)
        .ne(0)
        .any()
    ).item():
        raise ValueError(f"archive has non-minute timestamps: {record['path']}")
    millis = pl.when(raw >= 10**14).then(raw // 1000).otherwise(raw)
    frame = frame.with_columns(
        pl.from_epoch(millis, time_unit="ms").dt.replace_time_zone("UTC").alias("time"),
        pl.lit(record["symbol"]).alias("symbol"),
    ).select("symbol", "time", "open", "high", "low", "close", "volume", "value")
    start, end = _bounds(record["period"])
    invalid = frame.select(
        (pl.col("time").dt.second() != 0).any()
        | (pl.col("time").dt.microsecond() != 0).any()
        | (pl.col("time").min() < start)
        | (pl.col("time").max() >= end)
        | pl.any_horizontal(
            *[
                (~pl.col(name).is_finite()) | (pl.col(name) <= 0)
                for name in ("open", "high", "low", "close")
            ],
            *[
                (~pl.col(name).is_finite()) | (pl.col(name) < 0)
                for name in ("volume", "value")
            ],
            pl.col("low") > pl.min_horizontal("open", "close"),
            pl.col("high") < pl.max_horizontal("open", "close"),
        ).any()
    ).item()
    if (
        invalid
        or not frame["time"].is_sorted()
        or frame["time"].n_unique() != frame.height
    ):
        raise ValueError(f"invalid or unordered archive bars: {record['path']}")
    return frame


def _aggregate(bars: pl.DataFrame, timeframe: str, expected: int) -> pl.DataFrame:
    return (
        bars.sort("symbol", "time")
        .group_by_dynamic("time", every=timeframe, group_by="symbol", closed="left")
        .agg(
            pl.col("open").first(),
            pl.col("high").max(),
            pl.col("low").min(),
            pl.col("close").last(),
            pl.col("volume").sum(),
            pl.col("value").sum(),
            pl.len().alias("_count"),
        )
        .filter(pl.col("_count") == expected)
        .drop("_count")
        .sort("symbol", "time")
    )


def timeframe_bars(hours: pl.DataFrame) -> dict[str, pl.DataFrame]:
    return {
        "1h": hours,
        "4h": _aggregate(hours, "4h", 4),
        "1d": _aggregate(hours, "1d", 24),
        "1w": _aggregate(hours, "1w", 168),
    }


def dataset_manifest(root: Path, records: list[dict]) -> dict:
    before_test = [
        row for row in records if _bounds(row["period"])[1] <= WINDOWS["test"][0]
    ]
    grouped = defaultdict(list)
    for row in before_test:
        grouped[row["symbol"]].append(row)
    universe = []
    for symbol, shards in sorted(grouped.items()):
        shards.sort(key=lambda row: _bounds(row["period"])[0])
        first = read_shard(root, shards[0])["time"][0]
        last = read_shard(root, shards[-1])["time"][-1]
        universe.append(
            {
                "symbol": symbol,
                "first_bar": first.isoformat(),
                "last_bar": last.isoformat(),
            }
        )
    return {
        "format": "barlab-confluence-dataset/v1",
        "source": "Binance USDT spot minute-store archive snapshot through 2026-06-30 UTC",
        "universe_coverage": "archive snapshot; delisted coverage not independently established",
        "archive_snapshot_sha256": _snapshot_hash(records),
        "symbols": universe,
    }


def _hours_for_symbol(
    root: Path, records: list[dict], symbol: str, window: str
) -> pl.DataFrame:
    start, end = WINDOWS[window]
    history_start = start - timedelta(days=events.WARMUP_DAYS)
    selected = []
    for row in records:
        lo, hi = _bounds(row["period"])
        if row["symbol"] != symbol or lo >= end or hi <= history_start:
            continue
        if hi > end:
            raise ValueError("archive shard crosses a study window boundary")
        selected.append(
            _aggregate(read_shard(root, row), "1h", 60).filter(
                (pl.col("time") >= history_start) & (pl.col("time") < end)
            )
        )
    if not selected:
        return pl.DataFrame(
            schema={
                "symbol": pl.String,
                "time": pl.Datetime("us", "UTC"),
                **{
                    name: pl.Float64
                    for name in ("open", "high", "low", "close", "volume", "value")
                },
            }
        )
    return pl.concat(selected).sort("symbol", "time")


def classify(frame: pl.DataFrame) -> pl.DataFrame:
    for trend in TREND_COLUMNS:
        agrees = ((pl.col("direction") == "bull") & (pl.col(trend) == "up")) | (
            (pl.col("direction") == "bear") & (pl.col(trend) == "down")
        )
        zone = pl.col("in_htf_zone")
        frame = frame.with_columns(
            pl.when(pl.col(trend).is_null() | zone.is_null())
            .then(None)
            .when(agrees & zone)
            .then(pl.lit("B3"))
            .when(agrees)
            .then(pl.lit("B1"))
            .when(zone)
            .then(pl.lit("B2"))
            .otherwise(pl.lit("B0"))
            .alias(f"bucket_{trend}")
        )
    return frame


def analyze_hours(hours: pl.DataFrame, window: str) -> pl.DataFrame:
    frames = timeframe_bars(hours)
    found = events.build_events(
        frames, market="crypto", output_tfs=TF, include_controls=False
    )
    start, end = WINDOWS[window]
    eligible = found.filter(
        (pl.col("available_at") >= start + GAP)
        & (pl.col("available_at") < end - PURGE - GAP)
    )
    return classify(label_outcomes(eligible, {tf: frames[tf] for tf in TF}))


def _null_hours(hours: pl.DataFrame, seed: int) -> pl.DataFrame:
    """Resample each contiguous symbol span without turning a gap into a return."""
    if hours.is_empty():
        return hours
    parts = []
    for (symbol,), group in hours.sort("symbol", "time").group_by(
        "symbol", maintain_order=True
    ):
        times = group["time"].to_list()
        original_closes = group["close"].to_list()
        previous_synthetic_close = None
        starts = [0] + [
            index
            for index in range(1, len(times))
            if times[index] - times[index - 1] != timedelta(hours=1)
        ]
        for segment, (left, right) in enumerate(zip(starts, [*starts[1:], len(times)])):
            segment_seed = seed
            if segment:
                payload = f"{seed}:{symbol}:{times[left].isoformat()}".encode()
                segment_seed = int.from_bytes(
                    hashlib.sha256(payload).digest()[:8], "big"
                )
            synthetic = null.null_bars(group.slice(left, right - left), segment_seed)
            if segment:
                gap_ratio = original_closes[left] / original_closes[left - 1]
                scale = previous_synthetic_close * gap_ratio / synthetic["close"][0]
                synthetic = synthetic.with_columns(
                    *(
                        pl.col(name) * scale
                        for name in ("open", "high", "low", "close", "value")
                    )
                )
            previous_synthetic_close = synthetic["close"][-1]
            parts.append(synthetic)
    return pl.concat(parts).sort("symbol", "time")


def _cache_key(records: list[dict]) -> str:
    package = Path(__file__).resolve().parents[1]
    files = sorted(package.rglob("*.py"))
    return canonical_sha256(
        {
            "source": [
                {key: row[key] for key in ("path", "sha256", "rows")} for row in records
            ],
            "code": [hashlib.sha256(path.read_bytes()).hexdigest() for path in files],
            "prereg": hashlib.sha256(PRE_REG.read_bytes()).hexdigest(),
            "null_seeds": NULL_SEEDS,
        }
    )[:20]


def _write_parquet(frame: pl.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    frame.write_parquet(temporary)
    temporary.replace(path)


def run_symbol(root: Path, records: list[dict], symbol: str, window: str, cache: Path):
    directory = cache / symbol
    real_path = directory / "real.parquet"
    null_paths = [directory / f"null-{seed}.parquet" for seed in NULL_SEEDS]
    if not real_path.exists() or any(not path.exists() for path in null_paths):
        hours_path = directory / "hours.parquet"
        if hours_path.exists():
            hours = pl.read_parquet(hours_path)
        else:
            hours = _hours_for_symbol(root, records, symbol, window)
            _write_parquet(hours, hours_path)
        if not real_path.exists():
            _write_parquet(analyze_hours(hours, window), real_path)
        for seed, path in zip(NULL_SEEDS, null_paths, strict=True):
            if not path.exists():
                synthetic = _null_hours(hours, seed)
                _write_parquet(analyze_hours(synthetic, window), path)
    return real_path, null_paths


def _bootstrap(frame: pl.DataFrame, bucket_column: str, tf: str):
    closed = frame.filter(
        (pl.col("tf") == tf)
        & (pl.col("outcome_status") == "closed")
        & pl.col(bucket_column).is_not_null()
    ).with_columns(pl.col("decision_at").dt.truncate("1w").alias("week"))
    weeks = closed["week"].unique().sort().to_list()
    if not weeks:
        return {}, {}
    week_index = {week: i for i, week in enumerate(weeks)}
    sums = np.zeros((len(weeks), 4))
    counts = np.zeros((len(weeks), 4))
    for row in closed.iter_rows(named=True):
        i = week_index[row["week"]]
        j = int(row[bucket_column][1])
        sums[i, j] += row["net_r"]
        counts[i, j] += 1
    draw = np.random.default_rng(BOOTSTRAP_SEED).integers(
        len(weeks), size=(BOOTSTRAP_DRAWS, len(weeks))
    )
    totals = sums[draw].sum(axis=1)
    ns = counts[draw].sum(axis=1)
    means = np.divide(totals, ns, out=np.full_like(totals, np.nan), where=ns > 0)
    distributions = {f"B{i}": means[:, i] for i in range(4)}
    distributions["B3-B0"] = means[:, 3] - means[:, 0]
    intervals = {}
    for bucket, values in distributions.items():
        intervals[bucket] = (
            tuple(np.quantile(values, [0.025, 0.975]))
            if len(values) and np.isfinite(values).all()
            else (None, None)
        )
    return intervals, distributions


def statistics(
    frame: pl.DataFrame, null_frames: list[pl.DataFrame], window: str
) -> str:
    lines = [f"# Confluence study: {window}", ""]
    if window == "validation":
        lines += ["VALIDATION is reused by earlier single-evidence studies.", ""]
    if window != "test":
        lines += [
            "DEV and reused VALIDATION are descriptive; no TEST verdict is made.",
            "",
        ]
    line = null.luck_line(8)
    lines += [
        f"UTC-week bootstrap: {BOOTSTRAP_DRAWS} resamples, seed {BOOTSTRAP_SEED}. "
        f"Synthetic baseline: {len(null_frames)} seeds, five 1h bars per block. "
        f"Primary family: 8 bucket × timeframe cells; luck line |t| = {line:.4f}.",
        "",
        "Hit rates are the shares of closed trades reaching T1 and T2.",
        "",
    ]
    outcomes = Counter(frame["outcome_status"].to_list())
    lines += [
        "Outcome counts: "
        + ", ".join(f"{key}={outcomes[key]}" for key in sorted(outcomes)),
        "",
    ]
    for population in ("primary triggers", "secondary patterns"):
        pop = frame.filter(
            pl.col("evidence_type").is_in(list(events.EVIDENCE_TYPES))
            if population == "primary triggers"
            else pl.col("evidence_type").str.starts_with("pattern:")
        )
        lines += [f"## {population}", ""]
        for trend in TREND_COLUMNS:
            column = f"bucket_{trend}"
            lines += [
                f"### {trend}",
                "",
                "| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |",
                "|---|---|---:|---:|---|---:|---:|",
            ]
            notes = []
            for tf in TF:
                intervals, _ = _bootstrap(pop, column, tf)
                samples = {}
                for bucket in ("B0", "B1", "B2", "B3"):
                    cell = pop.filter(
                        (pl.col("tf") == tf)
                        & (pl.col(column) == bucket)
                        & (pl.col("outcome_status") == "closed")
                    )
                    values = cell["net_r"].to_list()
                    samples[bucket] = values
                    mean = sum(values) / len(values) if values else None
                    ci = intervals.get(bucket, (None, None))
                    t1 = cell["t1_hit"].mean() if values else None
                    t2 = cell["t2_hit"].mean() if values else None
                    lines.append(
                        f"| {tf} | {bucket} | {len(values)} | {_fmt(mean)} | {_fmt(ci[0])} to {_fmt(ci[1])} | {_fmt(t1)} | {_fmt(t2)} |"
                    )
                b0, b3 = samples["B0"], samples["B3"]
                diff = sum(b3) / len(b3) - sum(b0) / len(b0) if b0 and b3 else None
                ci = intervals.get("B3-B0", (None, None))
                unknown = pop.filter(
                    (pl.col("tf") == tf) & pl.col(column).is_null()
                ).height
                lines.append(
                    f"| {tf} | B3 − B0 | — | {_fmt(diff)} | {_fmt(ci[0])} to {_fmt(ci[1])} | — | — |"
                )
                notes.append(
                    f"{tf}: {unknown} events have unknown {trend} or zone context."
                )
                if population == "primary triggers" and trend == "trend_structure_1d":
                    tstat = null.t_statistic(sum(b3) / len(b3) if b3 else None, b3)
                    notes.append(f"{tf} B3: t={_fmt(tstat)}.")
                    if window == "test":
                        verdict = test_verdict(b0, b3, intervals, tstat, line)
                        notes.append(f"{tf} TEST verdict: **{verdict}**.")
            lines.extend(["", *notes, ""])
            if population == "primary triggers" and trend == "trend_structure_1d":
                lines += [
                    "Synthetic null baseline (mean net R across available seeds):",
                    "",
                    "| tf | bucket | seeds | mean | p5 | p95 |",
                    "|---|---|---:|---:|---:|---:|",
                ]
                for tf in TF:
                    for bucket in ("B0", "B1", "B2", "B3"):
                        baseline = []
                        for synthetic in null_frames:
                            cell = synthetic.filter(
                                (pl.col("tf") == tf)
                                & pl.col("evidence_type").is_in(
                                    list(events.EVIDENCE_TYPES)
                                )
                                & (pl.col(column) == bucket)
                                & (pl.col("outcome_status") == "closed")
                            )
                            if cell.height:
                                baseline.append(cell["net_r"].mean())
                        mean = float(np.mean(baseline)) if baseline else None
                        lines.append(
                            f"| {tf} | {bucket} | {len(baseline)} | {_fmt(mean)} | {_fmt(null.percentile(baseline, 0.05))} | {_fmt(null.percentile(baseline, 0.95))} |"
                        )
                lines.append("")
    return "\n".join(lines) + "\n"


def _fmt(value):
    return "—" if value is None or not math.isfinite(value) else f"{value:.4f}"


def test_verdict(b0, b3, intervals, tstat, luck):
    if min(len(b0), len(b3)) < null.MIN_SAMPLES:
        return "INCONCLUSIVE"
    mean0, mean3 = sum(b0) / len(b0), sum(b3) / len(b3)
    lower3 = intervals.get("B3", (None, None))[0]
    lower_diff = intervals.get("B3-B0", (None, None))[0]
    if (
        mean3 > 0
        and lower3 is not None
        and lower3 > 0
        and mean3 - mean0 >= 0.10
        and lower_diff is not None
        and lower_diff > 0
        and tstat is not None
        and tstat > luck
    ):
        return "SUPPORTED"
    return "NOT_SUPPORTED"


def run(args: argparse.Namespace) -> int:
    manifest = authorize_window(args.window, args.test_look, args.manifest)
    root = args.archive_root.expanduser().resolve()
    records = archive_index(root)
    inventory = dataset_manifest(root, records)
    if manifest is not None and manifest["hashes"]["dataset_manifest"][
        "snapshot_sha256"
    ] != canonical_sha256(inventory):
        raise ValueError("dataset manifest does not match the sealed snapshot")
    out = args.out / args.window
    out.mkdir(parents=True, exist_ok=True)
    (out / "dataset-manifest.json").write_text(
        json.dumps(inventory, indent=2, sort_keys=True) + "\n"
    )
    cache = args.out / "_cache" / args.window / _cache_key(records)
    real_paths, null_paths = [], [[] for _ in NULL_SEEDS]
    for item in inventory["symbols"]:
        symbol = item["symbol"]
        print(f"{args.window}: {symbol}", flush=True)
        real, synthetics = run_symbol(root, records, symbol, args.window, cache)
        real_paths.append(real)
        for target, path in zip(null_paths, synthetics, strict=True):
            target.append(path)
    real = pl.concat([pl.read_parquet(path) for path in real_paths])
    null_columns = [
        "tf",
        "evidence_type",
        "bucket_trend_structure_1d",
        "outcome_status",
        "net_r",
    ]
    synthetic = [
        pl.concat([pl.read_parquet(path, columns=null_columns) for path in paths])
        for paths in null_paths
    ]
    _write_parquet(real, out / "outcomes.parquet")
    text = statistics(real, synthetic, args.window)
    (out / "summary.md").write_text(text)
    print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", required=True, choices=tuple(WINDOWS))
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=Path("runs/confluence"))
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--test-look")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
