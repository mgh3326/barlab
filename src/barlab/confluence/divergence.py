"""RSI divergence on confirmed swings in the offline DEV confluence study."""

from __future__ import annotations

import argparse
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import polars as pl

from barlab.patterns import null

from . import combos, events, study
from .detectors import (
    LEVEL_TOLERANCE_ATR,
    _cluster_levels,
    bar_close_at,
    detect_level_events,
    rows_by_symbol,
    strict_pivots,
    wilder_atr,
)
from .outcomes import label_outcomes

RSI_PERIOD = 14
GROUPS = (
    "level_touch",
    "level+divergence",
    "level+divergence+wick",
    "divergence",
)
CANDIDATE_SCHEMA = {
    **events.BASE_EVENT_SCHEMA,
    "in_zone": pl.Boolean,
    "rejection_wick": pl.Boolean,
    "group": pl.String,
}
DIVERGENCE_SCHEMA = {
    **events.BASE_EVENT_SCHEMA,
    "prior_price": pl.Float64,
    "swing_price": pl.Float64,
    "prior_rsi": pl.Float64,
    "swing_rsi": pl.Float64,
    "prior_index": pl.Int64,
    "swing_index": pl.Int64,
    "confirmation_index": pl.Int64,
    "in_zone": pl.Boolean,
    "rejection_wick": pl.Boolean,
}
SUMMARY_COLUMNS = (
    "group",
    "tf",
    "regime",
    "decision_at",
    "entry_at",
    "outcome_status",
    "net_r",
)


def wilder_rsi(closes: list[float], period: int = RSI_PERIOD) -> list[float]:
    """Wilder RSI; NaN until ``period`` changes exist."""
    n = len(closes)
    out = [math.nan] * n
    if n <= period:
        return out
    gains = []
    losses = []
    for index in range(1, n):
        change = closes[index] - closes[index - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period

    def value(gain: float, loss: float) -> float:
        if loss == 0:
            return 100.0 if gain > 0 else 50.0
        return 100.0 - 100.0 / (1.0 + gain / loss)

    out[period] = value(average_gain, average_loss)
    for index in range(period + 1, n):
        average_gain = (average_gain * (period - 1) + gains[index - 1]) / period
        average_loss = (average_loss * (period - 1) + losses[index - 1]) / period
        out[index] = value(average_gain, average_loss)
    return out


def detect_divergences(
    symbol: str,
    rows: list,
    *,
    market: str,
    tf: str,
    bar_width,
) -> list[dict[str, object]]:
    """Detect RSI14 divergences on consecutive confirmed swings of one kind."""
    pivots = sorted(strict_pivots(rows), key=lambda pivot: pivot.index)
    if len(pivots) < 2:
        return []
    atr = wilder_atr(rows)
    levels, _ = _cluster_levels(
        rows,
        pivots,
        atr,
        tolerance_atr=LEVEL_TOLERANCE_ATR,
        bar_width=bar_width,
        market=market,
    )
    rsi = wilder_rsi([row.close for row in rows])
    latest: dict[bool, object] = {True: None, False: None}
    found: list[dict[str, object]] = []
    for pivot in pivots:
        prior = latest[pivot.is_high]
        latest[pivot.is_high] = pivot
        if prior is None:
            continue
        first_rsi = rsi[prior.index]
        second_rsi = rsi[pivot.index]
        if not (math.isfinite(first_rsi) and math.isfinite(second_rsi)):
            continue
        if pivot.is_high:
            if not (pivot.price > prior.price and second_rsi < first_rsi):
                continue
            direction = "bear"
            side = "resistance"
        else:
            if not (pivot.price < prior.price and second_rsi > first_rsi):
                continue
            direction = "bull"
            side = "support"
        confirmation = pivot.confirmed_index
        decision_at = bar_close_at(rows[confirmation].time, bar_width, market)
        level = next(
            (
                item
                for item in levels
                if item.active_index <= confirmation
                and item.side == side
                and item.zone_lo <= pivot.price <= item.zone_hi
            ),
            None,
        )
        bar = rows[pivot.index]
        span = bar.high - bar.low
        if pivot.is_high:
            wick = bar.high - max(bar.open, bar.close)
        else:
            wick = min(bar.open, bar.close) - bar.low
        found.append(
            {
                "symbol": symbol,
                "market": market,
                "tf": tf,
                "evidence_type": "divergence",
                "direction": direction,
                "decision_at": decision_at,
                "available_at": decision_at,
                "zone_lo": level.zone_lo if level is not None else None,
                "zone_hi": level.zone_hi if level is not None else None,
                "invalidation": pivot.price,
                "detector": "swing_divergence",
                "definition_version": events.DEFINITION_VERSION,
                "prior_price": prior.price,
                "swing_price": pivot.price,
                "prior_rsi": first_rsi,
                "swing_rsi": second_rsi,
                "prior_index": prior.index,
                "swing_index": pivot.index,
                "confirmation_index": confirmation,
                "in_zone": level is not None,
                "rejection_wick": span > 0 and wick >= span / 2,
            }
        )
    return found


def _trend_1d(bars: pl.DataFrame) -> pl.DataFrame:
    return (
        events._trend_states(bars, "1d", "crypto")
        .rename({"available_at": "_trend_available_at"})
        .select("symbol", "_trend_available_at", "trend_structure_1d")
    )


def _join_trend(frame: pl.DataFrame, trend: pl.DataFrame) -> pl.DataFrame:
    parts: list[pl.DataFrame] = []
    for key, group in frame.sort("symbol", "decision_at").group_by(
        "symbol", maintain_order=True
    ):
        symbol = key[0] if isinstance(key, tuple) else key
        right = trend.filter(pl.col("symbol") == symbol).sort("_trend_available_at")
        if right.is_empty():
            parts.append(
                group.with_columns(
                    pl.lit(None, dtype=pl.String).alias("trend_structure_1d")
                )
            )
        else:
            parts.append(
                group.sort("decision_at").join_asof(
                    right.select("_trend_available_at", "trend_structure_1d"),
                    left_on="decision_at",
                    right_on="_trend_available_at",
                    strategy="backward",
                )
            )
    if not parts:
        return frame.with_columns(
            pl.lit(None, dtype=pl.String).alias("trend_structure_1d")
        )
    return pl.concat(parts)


def _candidate_rows(rows: list[dict[str, object]]) -> pl.DataFrame:
    materialized = [{name: row.get(name) for name in CANDIDATE_SCHEMA} for row in rows]
    return pl.DataFrame(materialized, schema=CANDIDATE_SCHEMA)


def analyze_hours(hours: pl.DataFrame) -> pl.DataFrame:
    """Build divergence and level-touch candidates for one symbol's hours."""
    frames = study.timeframe_bars(hours)
    trend = _trend_1d(frames["1d"])
    rows: list[dict[str, object]] = []
    for tf in study.TF:
        width = events.BAR_WIDTHS[tf]
        for symbol, bars in rows_by_symbol(frames[tf]):
            touches = detect_level_events(
                symbol, bars, market="crypto", tf=tf, bar_width=width
            )
            for item in touches.events:
                if item["evidence_type"] != "level_touch":
                    continue
                rows.append(
                    {
                        **item,
                        "in_zone": False,
                        "rejection_wick": False,
                        "group": "level_touch",
                    }
                )
            for item in detect_divergences(
                symbol, bars, market="crypto", tf=tf, bar_width=width
            ):
                groups = ["divergence"]
                if item["in_zone"]:
                    groups.append("level+divergence")
                if item["in_zone"] and item["rejection_wick"]:
                    groups.append("level+divergence+wick")
                for group in groups:
                    rows.append({**item, "group": group})
    candidates = _join_trend(_candidate_rows(rows), trend)
    candidates = candidates.with_columns(combos.regime_label())
    start, end = study.WINDOWS["dev"]
    eligible = candidates.filter(
        (pl.col("available_at") >= start + study.GAP)
        & (pl.col("available_at") < end - study.PURGE - study.GAP)
    )
    return label_outcomes(eligible, {tf: frames[tf] for tf in study.TF}).select(
        *SUMMARY_COLUMNS
    )


def statistics(real: pl.DataFrame, null_frames: list[pl.DataFrame]) -> str:
    baselines: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for frame in null_frames:
        if frame.is_empty():
            continue
        closed_all = frame.filter(pl.col("outcome_status") == "closed")
        if closed_all.is_empty():
            continue
        for key, closed in closed_all.partition_by(
            "group", "tf", "regime", as_dict=True
        ).items():
            if closed.height >= null.MIN_SAMPLES:
                baselines[key].append(float(closed["net_r"].mean()))
    lines = [
        "# RSI divergence on confirmed swings — DEV",
        "",
        "Groups overlap: one divergence candidate can appear in several groups. "
        "Level touch is the existing level_touch evidence. Direction fades the "
        "prior move; the existing shared exit and 25 bps round-trip cost apply. "
        "W/L/BE use the sign of net R after cost. Entered trades may lack a "
        "closed outcome. Regime is trend_structure_1d at the confirming close.",
        "",
        f"Means use at least {null.MIN_SAMPLES} closed trades. The 95% interval "
        f"uses {study.BOOTSTRAP_DRAWS:,} UTC-week resamples. The five-hour-block "
        f"null uses {len(null_frames)} seeds with the same threshold per seed.",
        "",
        "| Group | TF | Regime | Candidates | Entered | Closed | W/L/BE | Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 |",
        "|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|",
    ]
    for group in GROUPS:
        for tf in study.TF:
            for regime in combos.REGIMES:
                key = (group, tf, regime)
                candidates = real.filter(
                    (pl.col("group") == group)
                    & (pl.col("tf") == tf)
                    & (pl.col("regime") == regime)
                )
                closed = candidates.filter(pl.col("outcome_status") == "closed")
                entered = candidates.filter(
                    pl.col("entry_at").is_not_null()
                    & ~pl.col("outcome_status").is_in(["invalid_risk", "tiny_risk"])
                ).height
                counts = Counter(np.sign(closed["net_r"].to_numpy()))
                mean = interval = baseline = baseline_interval = "not enough data"
                if closed.height >= null.MIN_SAMPLES:
                    mean = study._fmt(closed["net_r"].mean())
                    interval = combos._interval(closed)
                values = baselines.get(key, [])
                if values:
                    baseline = study._fmt(np.mean(values))
                    baseline_interval = (
                        f"{study._fmt(null.percentile(values, 0.05))} to "
                        f"{study._fmt(null.percentile(values, 0.95))}"
                    )
                lines.append(
                    f"| {group} | {tf} | {regime} | {candidates.height} | "
                    f"{entered} | {closed.height} | "
                    f"{counts[1]}/{counts[-1]}/{counts[0]} | {mean} | {interval} | "
                    f"{len(values)} | {baseline} | {baseline_interval} |"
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
    real: list[pl.DataFrame] = []
    synthetic: list[list[pl.DataFrame]] = [[] for _ in study.NULL_SEEDS]
    for symbol in symbols:
        print(f"DEV divergence: {symbol}", flush=True)
        directory = cache / symbol
        paths = [
            directory / f"{'real' if seed is None else seed}.parquet"
            for seed in (None, *study.NULL_SEEDS)
        ]
        hours = None
        for seed, path, parts in zip(
            (None, *study.NULL_SEEDS), paths, [real, *synthetic], strict=True
        ):
            if path.exists():
                frame = pl.read_parquet(path)
            else:
                if hours is None:
                    hours = study._hours_for_symbol(root, records, symbol, "dev")
                source = hours if seed is None else study._null_hours(hours, seed)
                frame = analyze_hours(source)
                study._write_parquet(frame, path)
            parts.append(frame)
    (out / "divergence-dev-summary.md").write_text(
        statistics(pl.concat(real), [pl.concat(parts) for parts in synthetic])
    )
    print(f"DEV archive records SHA-256: {study.canonical_sha256(records)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=Path("runs/confluence-divergence"))
    args = parser.parse_args(argv)
    try:
        run(args.archive_root.expanduser(), args.out.expanduser())
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
