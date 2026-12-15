import argparse
import asyncio
import csv
import math
import random
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.patterns import null, record


def _walk(symbol: str, count: int, seed: int) -> list[tuple]:
    rng = random.Random(seed)
    start = datetime(2015, 1, 1, tzinfo=UTC)
    price, rows = 100.0, []
    for index in range(count):
        open_ = price * (1 + rng.gauss(0, 0.005))
        close = open_ * (1 + rng.gauss(0, 0.02))
        high = max(open_, close) * (1 + abs(rng.gauss(0, 0.01)))
        low = min(open_, close) * (1 - abs(rng.gauss(0, 0.01)))
        rows.append(
            (
                symbol,
                start + timedelta(days=index),
                open_,
                high,
                low,
                close,
                1000.0 + index,
                close * (1000.0 + index),
            )
        )
        price = close
    return rows


def _bars(symbols: int = 12, count: int = 600) -> pl.DataFrame:
    rows = [row for k in range(symbols) for row in _walk(f"S{k}", count, k)]
    return pl.DataFrame(
        rows,
        schema=["symbol", "time", "open", "high", "low", "close", "volume", "value"],
        orient="row",
    )


def _completed_diamond(hit: bool, close: float = 100.0) -> dict:
    return {
        "module": "diamond",
        "row": {
            "symbol": "ABC",
            "kind": "top",
            "state": "completed",
            "direction": "bearish",
            "breakout_close": close,
            "target": close - 20,
            "apex_stop": close + 20,
            "swing_stop": close + 10,
            "target_before_apex_stop": hit,
            "target_before_swing_stop": hit,
        },
    }


# --- 1. null baseline ------------------------------------------------------


def test_null_bars_keep_ohlc_consistent_and_index_intact() -> None:
    bars = _bars(3, 200)
    rebuilt = null.null_bars(bars, seed=1)
    assert rebuilt.height == bars.height
    assert rebuilt["symbol"].to_list() == bars["symbol"].to_list()
    assert rebuilt["time"].to_list() == bars["time"].to_list()
    assert rebuilt.filter(
        (pl.col("low") > pl.col("open"))
        | (pl.col("low") > pl.col("close"))
        | (pl.col("high") < pl.col("open"))
        | (pl.col("high") < pl.col("close"))
        | (pl.col("low") <= 0)
    ).is_empty()
    first = bars.group_by("symbol", maintain_order=True).first()
    assert rebuilt.group_by("symbol", maintain_order=True).first().equals(first)


def test_null_bars_are_seeded_and_differ_between_seeds() -> None:
    bars = _bars(2, 100)
    assert null.null_bars(bars, 3).equals(null.null_bars(bars, 3))
    assert not null.null_bars(bars, 3).equals(null.null_bars(bars, 4))
    assert not null.null_bars(bars, 3).equals(bars)


def test_null_bars_resample_returns_in_blocks_of_five() -> None:
    count = 61
    start = datetime(2020, 1, 1, tzinfo=UTC)
    # Return k is (1 + (k + 1) / 1000): every return is unique and identifiable.
    closes = [100.0]
    for k in range(count - 1):
        closes.append(closes[-1] * (1 + (k + 1) / 1000))
    bars = pl.DataFrame(
        {
            "symbol": ["X"] * count,
            "time": [start + timedelta(days=k) for k in range(count)],
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": [1.0] * count,
            "value": closes,
        }
    )
    rebuilt = null.null_bars(bars, seed=7)["close"].to_list()
    ids = [round((rebuilt[i] / rebuilt[i - 1] - 1) * 1000) - 1 for i in range(1, count)]
    assert all(0 <= value < count - 1 for value in ids)
    for start_at in range(0, len(ids) - len(ids) % 5, 5):
        block = ids[start_at : start_at + 5]
        assert block == list(range(block[0], block[0] + 5))
    assert ids != list(range(count - 1))


# --- 2. cost stress and shared outcome code --------------------------------


def test_record_cells_use_the_stored_expectancy_code_and_costs_double() -> None:
    detections = [_completed_diamond(True)] * 12 + [_completed_diamond(False)] * 18
    stored = record._stat_rows(detections, market="kr", timeframe="1d")
    stored_cell = next(
        row
        for row in stored
        if (row["kind"], row["direction"]) == ("diamond_top", "down")
    )
    base = null._record_cells_from(detections, market="kr", cost_bps=25)
    stressed = null._record_cells_from(detections, market="kr", cost_bps=50)
    key = ("record", "diamond_top", "down", "", "")
    assert base[key].expectancy == stored_cell["expectancy_r_tight"]
    assert base[key].samples == 30 and len(base[key].r_values) == 30
    # Risk is 10 on a 100 entry: cost_r = bps / 10000 * 100 / 10.
    assert base[key].expectancy - stressed[key].expectancy == pytest.approx(0.0025 * 10)
    assert len(stressed[key].r_values) == 30


def test_double_cells_cost_stress_lowers_net_r() -> None:
    bars = _bars()
    base = null._double_cells(bars, timeframe="1d", cost_bps=25)
    stressed = null._double_cells(bars, timeframe="1d", cost_bps=50)
    assert base and set(base) == set(stressed)
    shared = [
        key
        for key in base
        if base[key].expectancy is not None and stressed[key].expectancy is not None
    ]
    assert shared
    assert all(stressed[key].expectancy < base[key].expectancy for key in shared)
    assert {key[1] for key in base} <= {"double_top", "double_bottom"}


# --- 3. luck line and t ----------------------------------------------------


def test_luck_line_is_expected_max_abs_normal() -> None:
    assert null.luck_line(1) == pytest.approx(math.sqrt(2 / math.pi), abs=1e-3)
    values = [null.luck_line(n) for n in (1, 2, 10, 100, 1000)]
    assert values == sorted(values)
    assert null.luck_line(2) == pytest.approx(1.1284, abs=2e-3)
    assert 3.0 < null.luck_line(1000) < math.sqrt(2 * math.log(1000))


def test_t_statistic_divides_by_standard_error() -> None:
    values = [1.0, -1.0, 1.0, -1.0]
    se = (4 / 3) ** 0.5 / 2
    assert null.t_statistic(0.5, values) == pytest.approx(0.5 / se)
    assert null.t_statistic(None, values) is None
    assert null.t_statistic(0.5, [1.0]) is None
    assert null.t_statistic(0.5, [1.0, 1.0]) is None


def test_percentile_interpolates() -> None:
    assert null.percentile([], 0.5) is None
    assert null.percentile([3.0], 0.95) == 3.0
    values = [float(v) for v in range(21)]
    assert null.percentile(values, 0.05) == pytest.approx(1.0)
    assert null.percentile(values, 0.95) == pytest.approx(19.0)


# --- 4. verdicts -----------------------------------------------------------

_BEAT = dict(
    r_samples=40, expectancy=0.5, t_stat=4.0, line=2.0, null_p05=-0.3, null_p95=0.2,
    cost_x2=0.4,
)  # fmt: skip


def test_verdict_vocabulary() -> None:
    assert null.verdict(**_BEAT) == "beats_null"
    assert null.verdict(**{**_BEAT, "r_samples": 29}) == "insufficient_sample"
    assert null.verdict(**{**_BEAT, "expectancy": None}) == "insufficient_sample"
    assert null.verdict(**{**_BEAT, "t_stat": 1.9}) == "not_distinguishable"
    assert null.verdict(**{**_BEAT, "t_stat": None}) == "not_distinguishable"
    assert null.verdict(**{**_BEAT, "cost_x2": 0.0}) == "not_distinguishable"
    assert null.verdict(**{**_BEAT, "expectancy": 0.1}) == "not_distinguishable"
    assert null.verdict(**{**_BEAT, "null_p95": None}) == "not_distinguishable"
    below = {**_BEAT, "expectancy": -0.5, "t_stat": -3.0, "cost_x2": -0.6}
    assert null.verdict(**below) == "below_null"
    assert set(null.VERDICTS) == {
        "beats_null",
        "not_distinguishable",
        "below_null",
        "insufficient_sample",
    }


def test_build_rows_reports_null_summary_cost_and_shared_luck_line() -> None:
    def cell(name: str) -> null.Cell:
        return ("record", name, "up", "", "")

    names = ["a", "b", "c"]
    r_values = tuple([1.0, 0.0] * 20)
    real = {
        cell(name): null.CellResult(40, r_values, 0.5 if name != "c" else -2.0)
        for name in names
    }
    stressed = {
        cell("a"): null.CellResult(40, r_values, 0.4),
        cell("b"): null.CellResult(40, r_values, -0.1),
        cell("c"): null.CellResult(40, r_values, -2.1),
    }
    nulls = [
        {cell(name): null.CellResult(40, r_values, value) for name in names}
        for value in [i / 100 for i in range(-10, 11)]  # -0.10 .. 0.10
    ]
    rows = {
        row["kind"]: row
        for row in null.build_rows(real, stressed, nulls, market="kr", timeframe="1d")
    }
    assert {row["cells"] for row in rows.values()} == {3}
    assert len({row["luck_line"] for row in rows.values()}) == 1
    a = rows["a"]
    assert a["null_seeds"] == 21
    assert a["null_mean"] == pytest.approx(0.0, abs=1e-9)
    assert a["null_p05"] == pytest.approx(-0.09)
    assert a["null_p95"] == pytest.approx(0.09)
    assert a["null_share_ge_real"] == 0.0
    assert a["expectancy_r_cost_x2"] == 0.4
    assert a["cost_bps"] == 25
    assert a["t_stat"] > a["luck_line"]
    assert a["verdict"] == "beats_null"
    assert rows["b"]["verdict"] == "not_distinguishable"  # cost x2 expectancy < 0
    assert rows["c"]["verdict"] == "below_null"


# --- 5. CLI, CSV and markdown ----------------------------------------------


def test_cli_writes_csv_and_markdown_without_a_database(tmp_path, capsys) -> None:
    bars = _bars()

    async def loader(market: str, timeframe: str, since):
        assert (market, timeframe, since) == ("us", "1d", None)
        return bars

    args = argparse.Namespace(market="us", timeframe="1d", seeds=2, out=tmp_path)
    assert asyncio.run(null.run(args, loader)) == 0
    with (tmp_path / "pattern_null_us_1d.csv").open() as handle:
        table = list(csv.DictReader(handle))
    assert table and list(table[0]) == list(null.COLUMNS)
    assert {row["verdict"] for row in table} <= set(null.VERDICTS)
    assert {row["cells"] for row in table} == {str(len(table))}
    assert {row["cost_bps"] for row in table} == {"10"}
    assert all(row["null_seeds"] != "" and int(row["null_seeds"]) <= 2 for row in table)
    text = (tmp_path / "pattern_null_us_1d.md").read_text()
    assert f"Cells reported (N): {len(table)}" in text
    assert "Luck line" in text and "costs x2" in text and "2 seeds" in text
    assert capsys.readouterr().out == text
    keys = {
        (
            row["detector"],
            row["kind"],
            row["direction"],
            row["combination"],
            row["entry_style"],
        )
        for row in table
    }
    assert len(keys) == len(table)
    assert {row["detector"] for row in table} == {"record", "double_top_bottom"}


def test_cli_rejects_unsupported_market(capsys) -> None:
    with pytest.raises(SystemExit):
        null.main(["--market", "binance", "--timeframe", "1d"])
    with pytest.raises(SystemExit):
        null.main(["--market", "kr", "--timeframe", "1d", "--seeds", "0"])
