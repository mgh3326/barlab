from datetime import UTC, datetime, timedelta

import polars as pl

from barlab.confluence import combos, study
from barlab.confluence import rsi_volume_ma as rvm
from tests.test_confluence_study import archive_fixture

START = datetime(2024, 1, 1, tzinfo=UTC)
WIDTH = timedelta(hours=1)


def frame(closes, lows=None, highs=None, volumes=None):
    lows = lows or [close - 1 for close in closes]
    highs = highs or [close + 1 for close in closes]
    volumes = volumes or [100.0 for _ in closes]
    return pl.DataFrame(
        [
            {
                "symbol": "X",
                "time": START + timedelta(hours=index),
                "open": close,
                "high": highs[index],
                "low": lows[index],
                "close": close,
                "volume": volumes[index],
            }
            for index, close in enumerate(closes)
        ],
        schema={
            "symbol": pl.String,
            "time": pl.Datetime("us", "UTC"),
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
        },
    )


def close_at(index):
    return START + timedelta(hours=index + 1)


def test_rsi_wilder_and_first_threshold_touch_actions():
    closes = [100.0] * 15 + [105.0, 110.0, 115.0]
    rsi = rvm.wilder_rsi(closes)
    assert rsi[:14] == [None] * 14
    assert rsi[14] == 50.0
    assert rsi[15] == 100.0

    events = rvm.rsi_candidates(frame(closes), "1h")
    assert [(event["bucket"], event["direction"]) for event in events] == [
        ("rsi70_follow", "bull"),
        ("rsi70_fade", "bear"),
    ]
    for event in events:
        assert event["decision_at"] == close_at(15)
        assert event["available_at"] == event["decision_at"]
    assert events[0]["invalidation"] == 104.0
    assert events[1]["invalidation"] == 106.0
    assert not [event for event in events if event["decision_at"] < close_at(15)]


def test_oversold_touch_fades_and_follows():
    closes = [100.0] * 15 + [95.0, 90.0, 85.0]
    events = rvm.rsi_candidates(frame(closes), "1h")
    assert [(event["bucket"], event["direction"]) for event in events] == [
        ("rsi30_follow", "bear"),
        ("rsi30_fade", "bull"),
    ]
    assert events[0]["invalidation"] == 96.0
    assert events[1]["invalidation"] == 94.0


def test_rsi_events_use_only_closed_prefix():
    closes = [100.0] * 15 + [105.0, 110.0, 115.0]
    full = rvm.rsi_candidates(frame(closes), "1h")
    prefix = rvm.rsi_candidates(frame(closes[:16]), "1h")
    assert [event for event in full if event["decision_at"] <= close_at(15)] == prefix


def support_rows():
    lows = [99] * 16 + [98, 100, 99.5, 100, 98.1, 100, 99.8, 100, 98.2, 100, 100]
    closes = [100] * 16 + [
        99,
        100.5,
        100,
        100.5,
        99,
        100.5,
        100,
        100.5,
        99.5,
        100.5,
        100.5,
    ]
    highs = [low + 2 for low in lows]
    return frame(closes, lows, highs)


def test_support_volume_buckets_and_exact_threshold():
    for close, volume, bucket, direction, invalidation in [
        (99.5, 200.0, "spike_reclaim", "bull", 98.2),
        (97.0, 250.0, "spike_below", "bear", 100.2),
        (99.5, 150.0, "no_spike_reclaim", "bull", 98.2),
        (97.0, 150.0, "no_spike_below", "bear", 100.2),
    ]:
        bars = support_rows()
        values = bars.get_column("close").to_list()
        values[24] = close
        lows = bars.get_column("low").to_list()
        highs = bars.get_column("high").to_list()
        if direction == "bear":
            lows[24] = 96.5
            highs[24] = 100.2
        volumes = [100.0] * len(values)
        volumes[24] = volume
        bars = frame(values, lows, highs, volumes)
        events = rvm.volume_candidates(bars, "1h")
        match = [event for event in events if event["decision_at"] == close_at(24)]
        assert [
            (event["bucket"], event["direction"], event["invalidation"])
            for event in match
        ] == [(bucket, direction, invalidation)]
        assert all(event["available_at"] == event["decision_at"] for event in match)


def test_support_touch_ignores_unavailable_zone_and_future_bars():
    bars = support_rows()
    full = rvm.volume_candidates(bars, "1h")
    prefix = rvm.volume_candidates(bars.head(25), "1h")
    assert [event for event in full if event["decision_at"] <= close_at(24)] == prefix

    rows = bars.to_dicts()
    zone = {
        "symbol": "X",
        "tf": "1h",
        "zone_kind": "level",
        "direction": "bull",
        "available_at": close_at(25),
        "zone_lo": 97.7,
        "zone_hi": 98.4,
    }
    assert rvm.support_candidates("X", "1h", rows, [zone]) == []


def test_sma_reclaim_alone_and_with_confirmed_higher_low():
    closes = [100.0] * 20 + [90.0, 95.0, 100.0, 105.0, 110.0]
    lows = [99.0] * 20 + [90.0, 90.0, 90.0, 104.0, 109.0]
    lows[2] = 90.0
    lows[6] = 92.0
    highs = [101.0] * 20 + [91.0, 96.0, 101.0, 106.0, 111.0]
    higher = rvm.sma_candidates(frame(closes, lows, highs), "1h")
    at_cross = [event for event in higher if event["decision_at"] == close_at(22)]
    assert [(event["bucket"], event["direction"]) for event in at_cross] == [
        ("sma20_higher_low", "bull")
    ]
    assert at_cross[0]["invalidation"] == 90.0

    lows_alone = lows[:]
    lows_alone[6] = 88.0
    alone = rvm.sma_candidates(frame(closes, lows_alone, highs), "1h")
    at_cross = [event for event in alone if event["decision_at"] == close_at(22)]
    assert [(event["bucket"], event["direction"]) for event in at_cross] == [
        ("sma20_alone", "bull")
    ]


def test_sma_reclaim_does_not_fire_on_equal_flat_window():
    closes = [100.0] + [0.1] * 20
    assert rvm.sma_candidates(frame(closes), "1h") == []


def test_sma50_reclaim_and_prefix_causality():
    closes = [100.0] * 49 + [80.0, 120.0, 125.0]
    bars = frame(closes)
    full = rvm.sma_candidates(bars, "1h")
    at_cross = [event for event in full if event["decision_at"] == close_at(50)]
    assert [event["bucket"] for event in at_cross] == ["sma20_alone", "sma50_alone"]
    prefix = rvm.sma_candidates(bars.head(51), "1h")
    assert full == prefix


def test_sma_prefix_causality():
    closes = [100.0] * 20 + [90.0, 95.0, 100.0, 105.0, 110.0]
    lows = [99.0] * 20 + [90.0, 90.0, 90.0, 104.0, 109.0]
    lows[2] = 90.0
    lows[6] = 92.0
    highs = [101.0] * 20 + [91.0, 96.0, 101.0, 106.0, 111.0]
    bars = frame(closes, lows, highs)
    full = rvm.sma_candidates(bars, "1h")
    prefix = rvm.sma_candidates(bars.head(23), "1h")
    assert full == prefix


def test_sma_does_not_look_ahead_for_pivot_confirmation():
    closes = [100.0] * 20 + [90.0, 95.0, 100.0, 105.0, 110.0]
    lows = [99.0] * 20 + [90.0, 89.0, 90.0, 104.0, 109.0]
    lows[2] = 90.0
    lows[6] = 92.0
    highs = [101.0] * 20 + [91.0, 96.0, 101.0, 106.0, 111.0]
    bars = frame(closes, lows, highs)
    full = rvm.sma_candidates(bars, "1h")
    truncated = rvm.sma_candidates(bars.head(23), "1h")
    for events in (full, truncated):
        at_cross = [event for event in events if event["decision_at"] == close_at(22)]
        assert [(event["bucket"], event["direction"]) for event in at_cross] == [
            ("sma20_higher_low", "bull")
        ]


def test_statistics_repeats_table_header_before_each_study():
    schema = {
        "study": pl.String,
        "bucket": pl.String,
        "tf": pl.String,
        "regime": pl.String,
        "decision_at": pl.Datetime("us", "UTC"),
        "entry_at": pl.Datetime("us", "UTC"),
        "outcome_status": pl.String,
        "net_r": pl.Float64,
    }
    text = rvm.statistics(pl.DataFrame(schema=schema), [])
    lines = text.splitlines()
    for title in rvm.TITLES.values():
        index = lines.index(f"## {title}")
        assert lines[index + 1] == ""
        assert lines[index + 2].startswith("| TF | Regime | Bucket |")
        assert lines[index + 3].startswith("|---")
        assert lines[index + 4].startswith("| 1h |")
    assert "| 1h | trend | no_spike_below |" in text


def test_runner_cache_namespace_allows_combos_same_out(tmp_path, monkeypatch):
    source = tmp_path / "source"
    archive_fixture(source)
    monkeypatch.setattr(study, "NULL_SEEDS", (925800,))
    out = tmp_path / "out"
    assert rvm.main(["--archive-root", str(source), "--out", str(out)]) == 0
    assert combos.main(["--archive-root", str(source), "--out", str(out)]) == 0
