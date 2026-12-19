from datetime import UTC, datetime, timedelta

import polars as pl

from barlab.confluence import divergence as dv
from barlab.confluence import study
from barlab.confluence.detectors import Bar, strict_pivots

START = datetime(2021, 1, 1, tzinfo=UTC)
WIDTH = timedelta(hours=1)


def bear_rows(*, pad=4.0, open_pivot2=112.5, close_pivot2=112.8):
    closes = (
        [100.0] * 20
        + [100.0, 103.0, 106.0, 110.0, 107.0, 105.0, 103.0, 102.0]
        + [104.0, 106.0, close_pivot2, 107.0, 105.0]
        + [104.0] * 10
    )
    rows = []
    for index, close in enumerate(closes):
        high, low, opening = close + pad, close - pad, close
        if index == 23:
            high, low, opening = 112.0, 106.0, 110.0
        if index == 30:
            high, low, opening = 114.0, 110.0, open_pivot2
        rows.append(Bar(START + WIDTH * index, opening, high, low, close))
    return rows


def bull_rows():
    closes = (
        [100.0] * 20
        + [100.0, 97.0, 94.0, 90.0, 93.0, 95.0, 97.0, 98.0]
        + [96.0, 94.0, 87.2, 93.0, 95.0]
        + [96.0] * 10
    )
    rows = []
    for index, close in enumerate(closes):
        high, low, opening = close + 1.0, close - 1.0, close
        if index == 23:
            high, low, opening = 92.0, 88.0, 90.0
        if index == 30:
            high, low, opening = 90.0, 86.0, 87.5
        rows.append(Bar(START + WIDTH * index, opening, high, low, close))
    return rows


def test_divergence_detects_consecutive_confirmed_swings_bear_and_bull():
    bear = dv.detect_divergences(
        "X", bear_rows(), market="crypto", tf="1h", bar_width=WIDTH
    )
    assert len(bear) == 1
    event = bear[0]
    assert event["direction"] == "bear"
    assert event["prior_index"] == 23 and event["swing_index"] == 30
    assert strict_pivots(bear_rows())[0].is_high
    assert float(event["swing_price"]) > float(event["prior_price"])
    assert float(event["swing_rsi"]) < float(event["prior_rsi"])
    assert event["invalidation"] == 114.0

    bull = dv.detect_divergences(
        "X", bull_rows(), market="crypto", tf="1h", bar_width=WIDTH
    )
    assert len(bull) == 1
    event = bull[0]
    assert event["direction"] == "bull"
    assert event["prior_index"] == 23 and event["swing_index"] == 30
    assert float(event["swing_price"]) < float(event["prior_price"])
    assert float(event["swing_rsi"]) > float(event["prior_rsi"])
    assert event["invalidation"] == 86.0


def test_event_is_dated_at_swing2_confirmation_and_has_no_lookahead():
    rows = bear_rows()
    before = dv.detect_divergences(
        "X", rows[:32], market="crypto", tf="1h", bar_width=WIDTH
    )
    assert before == []
    confirmed = dv.detect_divergences(
        "X", rows[:33], market="crypto", tf="1h", bar_width=WIDTH
    )
    assert len(confirmed) == 1
    event = confirmed[0]
    assert event["confirmation_index"] == 32
    assert event["decision_at"] == rows[32].time + WIDTH
    assert event["available_at"] == event["decision_at"]
    assert event["decision_at"] != rows[30].time + WIDTH
    changed = [
        row if index < 33 else Bar(row.time, 50.0, 60.0, 40.0, 50.0)
        for index, row in enumerate(rows)
    ]
    later = dv.detect_divergences(
        "X", changed, market="crypto", tf="1h", bar_width=WIDTH
    )
    assert [item["decision_at"] for item in later] == [event["decision_at"]]
    assert [item["swing_rsi"] for item in later] == [event["swing_rsi"]]


def test_rejection_wick_condition_requires_swing_side_wick_half_of_range():
    wick = dv.detect_divergences(
        "X",
        bear_rows(pad=4.0, open_pivot2=110.5, close_pivot2=112.0),
        market="crypto",
        tf="1h",
        bar_width=WIDTH,
    )[0]
    assert wick["rejection_wick"] is True
    no_wick = dv.detect_divergences(
        "X",
        bear_rows(pad=4.0, open_pivot2=112.5, close_pivot2=112.8),
        market="crypto",
        tf="1h",
        bar_width=WIDTH,
    )[0]
    assert no_wick["rejection_wick"] is False


def test_level_zone_condition_uses_active_matching_side_zone_at_confirmation():
    in_zone = dv.detect_divergences(
        "X", bear_rows(pad=4.0), market="crypto", tf="1h", bar_width=WIDTH
    )[0]
    assert in_zone["in_zone"] is True
    assert (
        float(in_zone["zone_lo"])
        <= float(in_zone["swing_price"])
        <= float(in_zone["zone_hi"])
    )
    outside = dv.detect_divergences(
        "X", bear_rows(pad=1.0), market="crypto", tf="1h", bar_width=WIDTH
    )[0]
    assert outside["in_zone"] is False
    assert outside["zone_lo"] is None


def test_analyze_hours_expands_groups_and_keeps_sparse_outcomes_as_candidates():
    rows = bear_rows(pad=4.0, open_pivot2=110.5, close_pivot2=112.0)
    hours = pl.DataFrame(
        [
            {
                "symbol": "X",
                "time": row.time,
                "open": row.open,
                "high": row.high,
                "low": row.low,
                "close": row.close,
                "volume": 1.0,
                "value": 1.0,
            }
            for row in rows
        ]
    )
    result = dv.analyze_hours(hours)
    assert set(result["group"]) == {
        "divergence",
        "level+divergence",
        "level+divergence+wick",
    }
    assert result.height == 3
    assert set(result["outcome_status"]) == {"incomplete_window"}
    assert result["net_r"].to_list() == [None, None, None]


def test_statistics_reports_sparse_cells_and_counts_null_seeds():
    at = datetime(2021, 1, 4, tzinfo=UTC)
    closed = [
        {
            "group": "divergence",
            "tf": "1h",
            "regime": "trend",
            "decision_at": at + timedelta(weeks=index % 2),
            "entry_at": at,
            "outcome_status": "closed",
            "net_r": value,
        }
        for index, value in enumerate([0.5, -0.25, 0.0] * 10)
    ]
    real = pl.DataFrame(
        closed,
        schema={
            "group": pl.String,
            "tf": pl.String,
            "regime": pl.String,
            "decision_at": pl.Datetime("us", "UTC"),
            "entry_at": pl.Datetime("us", "UTC"),
            "outcome_status": pl.String,
            "net_r": pl.Float64,
        },
    )
    null_frame = real.with_columns(pl.lit(-1.0).alias("net_r"))
    report = dv.statistics(real, [null_frame, null_frame.head(29)])
    assert (
        "| divergence | 1h | trend | 30 | 30 | 30 | 10/10/10 | "
        "0.0833 | 0.0833 to 0.0833 | 1 | -1.0000 | -1.0000 to -1.0000 |"
    ) in report
    assert (
        "| level_touch | 4h | range | 0 | 0 | 0 | 0/0/0 | "
        "not enough data | not enough data | 0 | not enough data | not enough data |"
    ) in report


def test_runner_reads_only_dev_shards_for_real_and_null(tmp_path, monkeypatch):
    from tests.test_confluence_study import archive_fixture

    source = tmp_path / "source"
    dev = archive_fixture(source)
    later = [
        dict(dev, period=month, path=dev["path"].replace("2020-12", month))
        for month in ("2024-04", "2026-07")
    ]
    monkeypatch.setattr(study, "archive_index", lambda _: [dev, *later])
    monkeypatch.setattr(study, "NULL_SEEDS", (925800,))
    out = tmp_path / "out"
    dv.run(source, out)
    report = (out / "divergence-dev-summary.md").read_text()
    assert report.startswith("# RSI divergence on confirmed swings — DEV")
    assert len(list(out.glob("_cache/*/*/*/*.parquet"))) == 2
