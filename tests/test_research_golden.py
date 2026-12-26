"""Pin the output of the pattern and confluence research on synthetic bars.

The digests were recorded before the shared code moved, so a refactoring that
changes any detector, outcome or null-baseline value fails here and names the
column. After an intended change, re-record and review the diff:

    uv run --locked python -m tests.test_research_golden
"""

import hashlib
import json
import random
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path

import polars as pl
import pytest

from barlab.confluence import divergence, rsi_volume_ma, rule_exits, study
from barlab.confluence.combos import group_candidates
from barlab.patterns import (
    consolidation,
    cup_handle,
    diamond,
    double_top_bottom,
    flag_pennant,
    head_shoulders,
    null,
)
from tests import test_double_top_bottom

GOLDEN = Path(__file__).parent / "fixtures" / "research_golden.json"
SEED = 925800


def _walk(symbol: str, count: int, seed: int, start: datetime, step: timedelta):
    rng = random.Random(seed)
    price = 100.0
    for index in range(count):
        # Rounded inputs keep libm differences between machines out of the bars.
        opening = round(price * (1 + rng.uniform(-0.005, 0.005)), 4)
        close = round(opening * (1 + rng.uniform(-0.03, 0.03)), 4)
        high = round(max(opening, close) * (1 + rng.uniform(0, 0.012)), 4)
        low = round(min(opening, close) * (1 - rng.uniform(0, 0.012)), 4)
        volume = float(rng.randrange(1000, 5000))
        yield (
            symbol,
            start + index * step,
            opening,
            high,
            low,
            close,
            volume,
            close * volume,
        )
        price = close


def _bars(symbols: int, count: int, start: datetime, step: timedelta) -> pl.DataFrame:
    return pl.DataFrame(
        [
            row
            for k in range(symbols)
            for row in _walk(f"S{k:02d}", count, k, start, step)
        ],
        schema=["symbol", "time", "open", "high", "low", "close", "volume", "value"],
        orient="row",
    )


@cache
def _daily() -> pl.DataFrame:
    return _bars(25, 600, datetime(2015, 1, 1, tzinfo=UTC), timedelta(days=1))


@cache
def _hours() -> pl.DataFrame:
    bars = _bars(1, 24 * 150, datetime(2021, 1, 1, tzinfo=UTC), timedelta(hours=1))
    # One missing stretch exercises the gap rules.
    return bars.filter(~pl.int_range(pl.len()).is_between(2000, 2004))


def _detector(module):
    def build() -> dict[str, pl.DataFrame]:
        bars = _daily()
        if module is double_top_bottom:
            # The random walk holds no double reversal; use the drawn shape.
            bars = test_double_top_bottom._bars()
        run = module.detect_patterns_detailed(bars)
        if module is cup_handle:
            summary = module.summarize_patterns(
                run.patterns, market="us", timeframe="1d", run=run
            )
        else:
            summary = module.summarize_patterns(run, market="us", timeframe="1d")
        return {"patterns": run.patterns, "summary": summary}

    return build


def _null() -> dict[str, pl.DataFrame]:
    cells = null.cell_results(_daily(), market="us", timeframe="1d", cost_bps=25)
    return {
        "bars": null.null_bars(_daily(), SEED),
        "cells": pl.DataFrame({"cell": [_text(item) for item in cells.items()]}),
        "gap_bars": study._null_hours(_hours(), SEED),
    }


def _confluence() -> dict[str, pl.DataFrame]:
    outcomes = study.analyze_hours(_hours(), "dev")
    return {
        "outcomes": outcomes,
        "combinations": group_candidates(outcomes),
        "rule_exits": rule_exits.analyze_hours(_hours()),
        "divergence": divergence.analyze_hours(_hours()),
        "rsi_volume_ma": rsi_volume_ma.analyze_hours(_hours()),
    }


CASES = {
    **{
        module.__name__.rsplit(".", 1)[-1]: _detector(module)
        for module in (
            consolidation,
            cup_handle,
            diamond,
            double_top_bottom,
            flag_pennant,
            head_shoulders,
        )
    },
    "null": _null,
    "confluence": _confluence,
}


def _text(value: object) -> str:
    if isinstance(value, float):
        return format(value, ".9g")
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, dict):
        return _text(list(value.items()))
    if isinstance(value, (list, tuple)):
        return f"[{', '.join(_text(item) for item in value)}]"
    return str(value)


def _digest(frame: pl.DataFrame) -> dict[str, object]:
    return {
        "rows": frame.height,
        "columns": {
            name: hashlib.sha256(
                "\n".join(_text(value) for value in frame[name].to_list()).encode()
            ).hexdigest()[:16]
            for name in frame.columns
        },
    }


def _digests(case: str) -> dict[str, object]:
    return {name: _digest(frame) for name, frame in CASES[case]().items()}


@pytest.mark.parametrize("case", CASES)
def test_research_output_is_unchanged(case: str) -> None:
    expected = json.loads(GOLDEN.read_text())[case]
    actual = _digests(case)
    assert actual == expected
    assert all(item["rows"] for item in actual.values())


if __name__ == "__main__":
    GOLDEN.write_text(
        json.dumps({case: _digests(case) for case in CASES}, indent=1) + "\n"
    )
