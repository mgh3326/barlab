"""DEV-only RSI, support-volume and moving-average reclaim studies."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import polars as pl

from barlab.patterns import null

from . import combos, events, study
from .detectors import Bar, bar_close_at, detect_level_events, strict_pivots
from .events import BAR_WIDTHS
from .outcomes import label_outcomes

RSI_PERIOD = 14
RSI_OVERBOUGHT = 70.0
RSI_OVERSOLD = 30.0
VOLUME_BASELINE_BARS = 20
VOLUME_SPIKE_RATIO = 2.0
SMA_PERIODS = (20, 50)
MIN_SAMPLES = null.MIN_SAMPLES

BUCKETS = {
    "rsi": (
        "rsi70_follow",
        "rsi70_fade",
        "rsi30_follow",
        "rsi30_fade",
    ),
    "volume_spike_support": (
        "spike_reclaim",
        "spike_below",
        "no_spike_reclaim",
        "no_spike_below",
    ),
    "sma_reclaim": (
        "sma20_alone",
        "sma20_higher_low",
        "sma50_alone",
        "sma50_higher_low",
    ),
}
TITLES = {
    "rsi": "RSI overbought and oversold touches",
    "volume_spike_support": "Volume spike at a support-zone touch",
    "sma_reclaim": "SMA reclaim and confirmed higher low",
}
CANDIDATE_SCHEMA = {
    "study": pl.String,
    "bucket": pl.String,
    "symbol": pl.String,
    "tf": pl.String,
    "direction": pl.String,
    "decision_at": pl.Datetime("us", "UTC"),
    "available_at": pl.Datetime("us", "UTC"),
    "invalidation": pl.Float64,
}
OUTPUT_COLUMNS = (
    "study",
    "bucket",
    "tf",
    "regime",
    "decision_at",
    "entry_at",
    "outcome_status",
    "net_r",
)


def _rows_with_volume(bars: pl.DataFrame):
    ordered = bars.sort("symbol", "time", maintain_order=True)
    for key, group in ordered.group_by("symbol", maintain_order=True):
        symbol = key[0] if isinstance(key, tuple) else key
        yield str(symbol), group.to_dicts()


def _rsi_value(average_gain: float, average_loss: float) -> float:
    if average_loss == 0:
        return 100.0 if average_gain > 0 else 50.0
    return 100 - 100 / (1 + average_gain / average_loss)


def _strictly_above(value: float, reference: float) -> bool:
    return value > reference and not math.isclose(
        value, reference, rel_tol=1e-12, abs_tol=0.0
    )


def _strictly_below(value: float, reference: float) -> bool:
    return value < reference and not math.isclose(
        value, reference, rel_tol=1e-12, abs_tol=0.0
    )


def wilder_rsi(closes: list[float], period: int = RSI_PERIOD) -> list[float | None]:
    """Causal Wilder RSI; ``None`` until ``period`` price changes exist."""
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= period:
        return out
    gains: list[float] = []
    losses: list[float] = []
    for index in range(1, period + 1):
        delta = closes[index] - closes[index - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    average_gain = sum(gains) / period
    average_loss = sum(losses) / period
    out[period] = _rsi_value(average_gain, average_loss)
    for index in range(period + 1, len(closes)):
        delta = closes[index] - closes[index - 1]
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        average_gain = (average_gain * (period - 1) + gain) / period
        average_loss = (average_loss * (period - 1) + loss) / period
        out[index] = _rsi_value(average_gain, average_loss)
    return out


def rsi_candidates(bars: pl.DataFrame, tf: str) -> list[dict[str, object]]:
    """First RSI threshold entry per excursion, with fade and follow actions."""
    width = BAR_WIDTHS[tf]
    candidates: list[dict[str, object]] = []
    for symbol, rows in _rows_with_volume(bars):
        rsi = wilder_rsi([float(row["close"]) for row in rows])
        for index in range(1, len(rows)):
            current, previous = rsi[index], rsi[index - 1]
            if current is None or previous is None:
                continue
            if current >= RSI_OVERBOUGHT and previous < RSI_OVERBOUGHT:
                threshold = "rsi70"
                directions = {"follow": "bull", "fade": "bear"}
            elif current <= RSI_OVERSOLD and previous > RSI_OVERSOLD:
                threshold = "rsi30"
                directions = {"follow": "bear", "fade": "bull"}
            else:
                continue
            row = rows[index]
            decision_at = bar_close_at(row["time"], width, "crypto")
            for action, direction in directions.items():
                candidates.append(
                    {
                        "study": "rsi",
                        "bucket": f"{threshold}_{action}",
                        "symbol": symbol,
                        "tf": tf,
                        "direction": direction,
                        "decision_at": decision_at,
                        "available_at": decision_at,
                        "invalidation": float(
                            row["low"] if direction == "bull" else row["high"]
                        ),
                    }
                )
    return candidates


def support_candidates(
    symbol: str,
    tf: str,
    rows: list[dict[str, object]],
    zones: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Classify active support-zone touches by completed-bar volume and close."""
    width = BAR_WIDTHS[tf]
    support = [
        zone
        for zone in zones
        if zone.get("direction") == "bull" and zone.get("tf") == tf
    ]
    volumes = [float(row["volume"]) for row in rows]
    candidates: list[dict[str, object]] = []
    for index, row in enumerate(rows):
        if index < VOLUME_BASELINE_BARS:
            continue
        baseline = (
            sum(volumes[index - VOLUME_BASELINE_BARS : index]) / VOLUME_BASELINE_BARS
        )
        if baseline <= 0:
            continue
        ratio = volumes[index] / baseline
        decision_at = bar_close_at(row["time"], width, "crypto")
        low, high, close = float(row["low"]), float(row["high"]), float(row["close"])
        for zone in support:
            if zone["available_at"] > decision_at:
                continue
            zone_lo, zone_hi = float(zone["zone_lo"]), float(zone["zone_hi"])
            if low > zone_hi or high < zone_lo:
                continue
            spike = ratio >= VOLUME_SPIKE_RATIO
            if close > zone_hi:
                bucket = "spike_reclaim" if spike else "no_spike_reclaim"
                direction = "bull"
                invalidation = low
            elif close < zone_lo:
                bucket = "spike_below" if spike else "no_spike_below"
                direction = "bear"
                invalidation = high
            else:
                continue
            candidates.append(
                {
                    "study": "volume_spike_support",
                    "bucket": bucket,
                    "symbol": symbol,
                    "tf": tf,
                    "direction": direction,
                    "decision_at": decision_at,
                    "available_at": decision_at,
                    "invalidation": invalidation,
                }
            )
    return candidates


def volume_candidates(bars: pl.DataFrame, tf: str) -> list[dict[str, object]]:
    """Detect support zones with the existing causal level detector, then touches."""
    width = BAR_WIDTHS[tf]
    result: list[dict[str, object]] = []
    for symbol, rows in _rows_with_volume(bars):
        bars_rows = [
            Bar(
                time=row["time"],
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
            )
            for row in rows
        ]
        found = detect_level_events(
            symbol, bars_rows, market="crypto", tf=tf, bar_width=width
        )
        result.extend(support_candidates(symbol, tf, rows, found.zones))
    return result


def sma_candidates(bars: pl.DataFrame, tf: str) -> list[dict[str, object]]:
    """Close crossing above SMA20/50 split by a confirmed higher low."""
    width = BAR_WIDTHS[tf]
    candidates: list[dict[str, object]] = []
    for symbol, rows in _rows_with_volume(bars):
        bars_rows = [
            Bar(
                time=row["time"],
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
            )
            for row in rows
        ]
        closes = [bar.close for bar in bars_rows]
        smas: dict[int, list[float | None]] = {}
        for period in SMA_PERIODS:
            smas[period] = [
                math.fsum(closes[i + 1 - period : i + 1]) / period
                if i + 1 >= period
                else None
                for i in range(len(closes))
            ]
        low_pivots = [pivot for pivot in strict_pivots(bars_rows) if not pivot.is_high]
        pivot_index = 0
        confirmed_lows = []
        for index, row in enumerate(rows):
            while (
                pivot_index < len(low_pivots)
                and low_pivots[pivot_index].confirmed_index <= index
            ):
                confirmed_lows.append(low_pivots[pivot_index])
                pivot_index += 1
            higher_low = (
                len(confirmed_lows) >= 2
                and confirmed_lows[-1].price > confirmed_lows[-2].price
            )
            for period in SMA_PERIODS:
                if index < period:
                    continue
                current, previous = smas[period][index], smas[period][index - 1]
                if (
                    current is None
                    or previous is None
                    or not _strictly_above(closes[index], current)
                    or not _strictly_below(closes[index - 1], previous)
                ):
                    continue
                decision_at = bar_close_at(row["time"], width, "crypto")
                suffix = "higher_low" if higher_low else "alone"
                candidates.append(
                    {
                        "study": "sma_reclaim",
                        "bucket": f"sma{period}_{suffix}",
                        "symbol": symbol,
                        "tf": tf,
                        "direction": "bull",
                        "decision_at": decision_at,
                        "available_at": decision_at,
                        "invalidation": float(row["low"]),
                    }
                )
    return candidates


def analyze_hours(hours: pl.DataFrame) -> pl.DataFrame:
    """Evaluate all three DEV event studies on one symbol's 1h hours."""
    frames = study.timeframe_bars(hours)
    trend = (
        events._trend_states(frames["1d"], "1d")
        .select(
            "symbol",
            pl.col("available_at").alias("_trend_at"),
            "trend_structure_1d",
        )
        .sort("symbol", "_trend_at")
    )
    start, end = study.WINDOWS["dev"]
    parts: list[pl.DataFrame] = []
    for tf in study.TF:
        rows = [
            *rsi_candidates(frames[tf], tf),
            *volume_candidates(frames[tf], tf),
            *sma_candidates(frames[tf], tf),
        ]
        if not rows:
            continue
        candidates = (
            pl.DataFrame(rows, schema=CANDIDATE_SCHEMA)
            .sort("symbol", "decision_at")
            .join_asof(
                trend,
                left_on="decision_at",
                right_on="_trend_at",
                by="symbol",
                strategy="backward",
            )
            .drop("_trend_at")
        )
        candidates = candidates.with_columns(combos.regime_label()).filter(
            (pl.col("available_at") >= start + study.GAP)
            & (pl.col("available_at") < end - study.PURGE - study.GAP)
        )
        if not candidates.is_empty():
            labelled = label_outcomes(candidates, {tf: frames[tf]})
            parts.append(labelled.select(*OUTPUT_COLUMNS))
    if not parts:
        return pl.DataFrame(
            schema={
                "study": pl.String,
                "bucket": pl.String,
                "tf": pl.String,
                "regime": pl.String,
                "decision_at": pl.Datetime("us", "UTC"),
                "entry_at": pl.Datetime("us", "UTC"),
                "outcome_status": pl.String,
                "net_r": pl.Float64,
            }
        )
    return pl.concat(parts)


def _cells(frame: pl.DataFrame) -> dict[tuple, pl.DataFrame]:
    if frame.is_empty():
        return {}
    return frame.partition_by(["study", "tf", "bucket", "regime"], as_dict=True)


def statistics(real: pl.DataFrame, null_frames: list[pl.DataFrame]) -> str:
    cells = _cells(real)
    baselines: dict[tuple, list[float]] = defaultdict(list)
    for frame in null_frames:
        for key, cell in _cells(
            frame.filter(pl.col("outcome_status") == "closed")
        ).items():
            if cell.height >= MIN_SAMPLES:
                baselines[key].append(float(cell["net_r"].mean()))

    lines = [
        "# RSI, volume spike and SMA reclaim — DEV",
        "",
        "Three descriptive DEV-only studies with the published shared outcome "
        "labeller and 25 bps round-trip cost. W/L/BE use the sign of net R. "
        "Entered trades may lack a closed outcome.",
        "",
        f"Means use at least {MIN_SAMPLES} closed trades. The 95% interval uses "
        f"{study.BOOTSTRAP_DRAWS:,} UTC-week resamples. The five-hour-block null "
        f"uses {len(null_frames)} seeds with the same threshold per seed.",
        "",
    ]
    for study_name, buckets in BUCKETS.items():
        lines += [
            f"## {TITLES[study_name]}",
            "",
            "| TF | Regime | Bucket | Candidates | Entered | Closed | W/L/BE | "
            "Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 |",
            "|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|",
        ]
        for tf in study.TF:
            for regime in combos.REGIMES:
                for bucket in buckets:
                    cell = cells.get((study_name, tf, bucket, regime), real.clear())
                    closed = cell.filter(pl.col("outcome_status") == "closed")
                    entered = cell.filter(
                        pl.col("entry_at").is_not_null()
                        & ~pl.col("outcome_status").is_in(["invalid_risk", "tiny_risk"])
                    ).height
                    counts = Counter(np.sign(closed["net_r"].to_numpy()))
                    mean = interval = baseline = baseline_interval = "not enough data"
                    if closed.height >= MIN_SAMPLES:
                        mean = study._fmt(closed["net_r"].mean())
                        interval = combos._interval(closed)
                    values = baselines.get((study_name, tf, bucket, regime), [])
                    if values:
                        baseline = study._fmt(np.mean(values))
                        baseline_interval = (
                            f"{study._fmt(null.percentile(values, 0.05))} to "
                            f"{study._fmt(null.percentile(values, 0.95))}"
                        )
                    lines.append(
                        f"| {tf} | {regime} | {bucket} | {cell.height} | "
                        f"{entered} | {closed.height} | "
                        f"{counts[1]}/{counts[-1]}/{counts[0]} | "
                        f"{mean} | {interval} | {len(values)} | {baseline} | "
                        f"{baseline_interval} |"
                    )
        lines.append("")
    return "\n".join(lines) + "\n"


def _write_parquet(frame: pl.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    frame.write_parquet(temporary)
    temporary.replace(path)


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
    cache = out / "_cache" / "rsi-volume-ma" / "dev" / study._cache_key(records)
    real_parts: list[pl.DataFrame] = []
    synthetic: list[list[pl.DataFrame]] = [[] for _ in study.NULL_SEEDS]
    for symbol in symbols:
        print(f"DEV RSI/volume/MA: {symbol}", flush=True)
        directory = cache / symbol
        hours_path = directory / "hours.parquet"
        if hours_path.exists():
            hours = pl.read_parquet(hours_path)
        else:
            hours = study._hours_for_symbol(root, records, symbol, "dev")
            _write_parquet(hours, hours_path)
        real_path = directory / "studies.parquet"
        if not real_path.exists():
            _write_parquet(analyze_hours(hours), real_path)
        real_parts.append(pl.read_parquet(real_path))
        for index, seed in enumerate(study.NULL_SEEDS):
            null_path = directory / f"null-{seed}.parquet"
            if not null_path.exists():
                synthetic_frame = analyze_hours(study._null_hours(hours, seed))
                _write_parquet(synthetic_frame, null_path)
            synthetic[index].append(pl.read_parquet(null_path))
    real = pl.concat(real_parts)
    null_frames = [pl.concat(parts) for parts in synthetic]
    (out / "rsi-volume-ma-dev-summary.md").write_text(statistics(real, null_frames))
    print(f"DEV archive records SHA-256: {study.canonical_sha256(records)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument(
        "--out", type=Path, default=Path("runs/confluence-rsi-volume-ma")
    )
    args = parser.parse_args(argv)
    try:
        run(args.archive_root.expanduser(), args.out.expanduser())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
