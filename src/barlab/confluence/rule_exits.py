"""Compare rule entries and exits with the published DEV combination study."""

import argparse
from pathlib import Path

import polars as pl

from . import combos, study
from .events import build_events
from .rule_outcomes import LEVELS, label_rule_outcomes

SUMMARY = (
    *combos.SUMMARY_COLUMNS,
    "combination",
    "regime",
    "split_posted",
    *(f"filled_{level}" for level in LEVELS),
)


def analyze_hours(hours: pl.DataFrame) -> pl.DataFrame:
    frames = study.timeframe_bars(hours)
    found = build_events(
        frames, market="crypto", output_tfs=study.TF, include_controls=False
    )
    start, end = study.WINDOWS["dev"]
    eligible = found.filter(
        (pl.col("available_at") >= start + study.GAP)
        & (pl.col("available_at") < end - study.PURGE - study.GAP)
    )
    return label_rule_outcomes(combos.group_candidates(eligible), frames).select(
        SUMMARY
    )


def _table_rows(markdown: str) -> dict[tuple[str, ...], list[str]]:
    rows = {}
    for line in markdown.splitlines():
        if line.startswith(("| 1h |", "| 4h |")):
            cells = [part.strip() for part in line.split("|")[1:-1]]
            rows[tuple(cells[:3])] = cells[3:]
    return rows


def comparison(real: pl.DataFrame, synthetic: list[pl.DataFrame], previous: str) -> str:
    summary = combos.statistics(real, synthetic)
    current = _table_rows(summary)
    baseline = _table_rows(previous)
    counts = {
        tuple(row[:3]): row[3:]
        for row in real.group_by("tf", "combination", "regime")
        .agg(
            (pl.col("outcome_status") == "skipped_r").sum(),
            pl.col("split_posted").sum(),
            *(pl.col(f"filled_{level}").sum() for level in LEVELS),
        )
        .iter_rows()
    }
    header = next(line for line in summary.splitlines() if line.startswith("| TF"))
    lines = [
        header.replace("| Candidates", "| Model | Candidates").rstrip()
        + " Skipped by R | Near fill | Mid fill | Far fill |",
        "|---|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|---:|---:|---:|---:|",
    ]
    for key in dict.fromkeys([*current, *baseline]):
        skipped, posted, *fills = counts.get(key, (0, 0, 0, 0, 0))
        rates = [f"{n}/{posted} ({n / posted:.1%})" if posted else "—" for n in fills]
        empty = [
            "0",
            "0",
            "0",
            "0/0/0",
            "not enough data",
            "not enough data",
            "0",
            "not enough data",
            "not enough data",
        ]
        for model, cells, extra in (
            ("#33", baseline.get(key, empty), ["—"] * 4),
            ("Rule", current.get(key, empty), [str(skipped), *rates]),
        ):
            lines.append("| " + " | ".join([*key, model, *cells, *extra]) + " |")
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
    cache = out / "_cache" / study._cache_key(records)
    real, synthetic = [], [[] for _ in study.NULL_SEEDS]
    for symbol in symbols:
        print(f"DEV rule exits: {symbol}", flush=True)
        directory = cache / symbol
        paths = [directory / f"{seed}.parquet" for seed in (None, *study.NULL_SEEDS)]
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

    previous = study.PRE_REG.with_name("combos-dev-report.md").read_text()
    (out / "rule-exits-dev-summary.md").write_text(
        comparison(pl.concat(real), [pl.concat(parts) for parts in synthetic], previous)
    )
    print(f"DEV archive records SHA-256: {study.canonical_sha256(records)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    run(args.archive_root.expanduser(), args.out.expanduser())


if __name__ == "__main__":
    main()
