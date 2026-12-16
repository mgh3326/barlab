from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from barlab.confluence import detectors
from barlab.confluence.detectors import (
    Bar,
    Pivot,
    channel_v1,
    detect_channel_touches,
    detect_fvgs,
    detect_level_events,
    detect_order_blocks,
)
from barlab.confluence.events import RetestSource, detect_neckline_retests

START = datetime(2024, 1, 1, tzinfo=UTC)
WIDTH = timedelta(hours=1)


def make_rows(lows, highs=None, closes=None, opens=None):
    count = len(lows)
    highs = highs or [low + 2 for low in lows]
    closes = closes or [low + 1.5 for low in lows]
    opens = opens or closes[:]
    return [
        Bar(
            START + timedelta(hours=index),
            opens[index],
            highs[index],
            lows[index],
            closes[index],
        )
        for index in range(count)
    ]


def frame_from_rows(rows):
    return pl.DataFrame(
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


def support_level_rows():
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
    return make_rows(lows, closes=closes)


def resistance_level_rows():
    count = 28
    lows = [99] * count
    highs = [101] * count
    closes = [100] * count
    highs[16] = 110
    lows[16] = 99.5
    highs[20] = 110.1
    lows[20] = 99.5
    return make_rows(lows, highs, closes)


def test_level_touch_positive_negative_boundary_and_confirmation_time():
    rows = support_level_rows()
    result = detect_level_events("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    assert len(result.zones) == 1
    zone = result.zones[0]
    activation_close = rows[22].time + WIDTH
    assert zone["available_at"] == activation_close

    touches = [
        event for event in result.events if event["evidence_type"] == "level_touch"
    ]
    assert len(touches) == 1
    assert touches[0]["decision_at"] == rows[24].time + WIDTH
    assert touches[0]["direction"] == "bull"
    assert touches[0]["available_at"] >= touches[0]["decision_at"]
    assert not [
        event for event in result.events if event["decision_at"] < activation_close
    ]

    quiet_rows = rows[:]
    quiet_rows[24] = Bar(
        rows[24].time,
        rows[24].open,
        rows[24].high,
        float(zone["zone_hi"]) + 0.01,
        rows[24].close,
    )
    quiet = detect_level_events(
        "X", quiet_rows, market="crypto", tf="1h", bar_width=WIDTH
    )
    assert not [
        event for event in quiet.events if event["evidence_type"] == "level_touch"
    ]

    boundary_rows = rows[:]
    boundary_rows[24] = Bar(
        rows[24].time,
        rows[24].open,
        rows[24].high,
        rows[24].low,
        float(zone["zone_hi"]),
    )
    boundary = detect_level_events(
        "X", boundary_rows, market="crypto", tf="1h", bar_width=WIDTH
    )
    assert not [
        event for event in boundary.events if event["evidence_type"] == "level_touch"
    ]


def test_sweep_requires_close_back_on_the_original_side():
    rows = support_level_rows()
    first = detect_level_events("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    zone = first.zones[0]
    rows[24] = Bar(
        rows[24].time,
        rows[24].open,
        rows[24].high,
        float(zone["zone_lo"]) - 0.2,
        float(zone["zone_hi"]) + 0.2,
    )
    swept = detect_level_events("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    events = [
        event for event in swept.events if event["decision_at"] == rows[24].time + WIDTH
    ]
    assert [event["evidence_type"] for event in events] == ["sweep"]
    assert events[0]["invalidation"] == rows[24].low

    rows[24] = Bar(
        rows[24].time,
        rows[24].open,
        rows[24].high,
        float(zone["zone_lo"]) - 0.2,
        float(zone["zone_hi"]),
    )
    boundary = detect_level_events("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    assert not [event for event in boundary.events if event["evidence_type"] == "sweep"]


@pytest.mark.parametrize("bars_back", [1, 2])
def test_fakeout_accepts_one_and_two_bar_returns(bars_back):
    rows = resistance_level_rows()
    probe = detect_level_events("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    zone_hi = probe.zones[0]["zone_hi"]
    breakout = 24
    rows[breakout] = Bar(
        rows[breakout].time, zone_hi + 1, zone_hi + 1.5, 100, zone_hi + 1
    )
    if bars_back == 2:
        rows[breakout + 1] = Bar(
            rows[breakout + 1].time, zone_hi + 0.8, zone_hi + 1.2, 100, zone_hi + 0.8
        )
    inside = breakout + bars_back
    rows[inside] = Bar(rows[inside].time, zone_hi, zone_hi + 0.2, 100, zone_hi)

    result = detect_level_events("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    fakeouts = [event for event in result.events if event["evidence_type"] == "fakeout"]
    assert len(fakeouts) == 1
    assert fakeouts[0]["decision_at"] == rows[inside].time + WIDTH
    assert fakeouts[0]["direction"] == "bear"

    negative_rows = rows[:]
    negative_rows[inside] = Bar(
        rows[inside].time, zone_hi + 0.4, zone_hi + 0.8, 100, zone_hi + 0.4
    )
    if bars_back == 1:
        negative_rows[inside + 1] = Bar(
            rows[inside + 1].time, zone_hi + 0.3, zone_hi + 0.7, 100, zone_hi + 0.3
        )
    negative = detect_level_events(
        "X", negative_rows, market="crypto", tf="1h", bar_width=WIDTH
    )
    assert not [
        event for event in negative.events if event["evidence_type"] == "fakeout"
    ]


def order_block_rows(*, sweep_low=False, open_b=98.0, close_b=103.0):
    count = 25
    lows = [99] * count
    highs = [101] * count
    closes = [100] * count
    opens = [100] * count
    if sweep_low:
        lows[6] = 90
        closes[6] = 99.5
    highs[10] = 120
    lows[10] = 99.5
    closes[10] = 101
    opens[20], closes[20], highs[20], lows[20] = 102, 98, 103, 95
    opens[21], closes[21], highs[21], lows[21] = open_b, close_b, 104, 97.5
    return make_rows(lows, highs, closes, opens)


def test_order_block_positive_negative_tolerance_boundary_and_control():
    rows = order_block_rows(sweep_low=True)
    result = detect_order_blocks("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    base = [event for event in result.events if event["detector"] == "order_block"]
    control = [
        event for event in result.events if event["detector"] == "order_block_control"
    ]
    assert len(base) == len(control) == 1
    assert (base[0]["zone_lo"], base[0]["zone_hi"], base[0]["invalidation"]) == (
        98.0,
        102.0,
        95.0,
    )
    assert (
        control[0]["zone_lo"],
        control[0]["zone_hi"],
        control[0]["invalidation"],
    ) == (
        93.0,
        97.0,
        90.0,
    )
    assert base[0]["decision_at"] == rows[21].time + WIDTH

    same_colour = order_block_rows(open_b=103.0, close_b=104.0)
    assert not detect_order_blocks(
        "X", same_colour, market="crypto", tf="1h", bar_width=WIDTH
    ).events

    tolerance = max(2 * 0.01, 0.0005 * 98.0)
    accepted = order_block_rows(open_b=98.0 + tolerance)
    assert detect_order_blocks(
        "X", accepted, market="crypto", tf="1h", bar_width=WIDTH
    ).events
    rejected = order_block_rows(open_b=98.0 + tolerance + 0.01)
    assert not detect_order_blocks(
        "X", rejected, market="crypto", tf="1h", bar_width=WIDTH
    ).events

    close_equal = order_block_rows(close_b=102.0)
    assert not detect_order_blocks(
        "X", close_equal, market="crypto", tf="1h", bar_width=WIDTH
    ).events


def test_fvg_positive_negative_boundary_and_control():
    count = 26
    lows = [99] * count
    highs = [101] * count
    closes = [100] * count
    lows[16], highs[16], closes[16] = 90, 101, 99
    lows[20], highs[20], closes[20] = 94, 95, 94.5
    lows[21], highs[21], closes[21] = 88, 97, 96
    lows[22], highs[22], closes[22] = 100, 102, 101
    rows = make_rows(lows, highs, closes)
    result = detect_fvgs("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    base = [
        event
        for event in result.events
        if event["detector"] == "fvg" and event["zone_hi"] == 100.0
    ]
    control = [event for event in result.events if event["detector"] == "fvg_control"]
    assert len(base) == len(control) == 1
    assert (base[0]["direction"], base[0]["zone_lo"], base[0]["invalidation"]) == (
        "bull",
        95.0,
        88.0,
    )
    assert (
        control[0]["zone_lo"],
        control[0]["zone_hi"],
        control[0]["invalidation"],
    ) == (
        97.0,
        102.0,
        90.0,
    )
    assert base[0]["decision_at"] == rows[22].time + WIDTH

    overlap = make_rows([90, 92, 94], [95, 96, 99], [94, 95, 98])
    assert not detect_fvgs(
        "X", overlap, market="crypto", tf="1h", bar_width=WIDTH
    ).events
    boundary = make_rows([90, 92, 95], [95, 96, 99], [94, 95, 98])
    assert not detect_fvgs(
        "X", boundary, market="crypto", tf="1h", bar_width=WIDTH
    ).events


def test_channel_v1_and_touch_positive_negative_and_boundary():
    channel = channel_v1([(10, False, 100.0), (20, True, 120.0), (30, False, 110.0)])
    assert channel is not None
    assert channel.lower.at(30) == 110.0
    assert channel.upper.at(20) == 120.0

    prices = [
        100,
        102,
        104,
        102,
        100,
        102,
        105,
        103,
        101,
        103,
        106,
        104,
        102,
        104,
        103,
        104,
        105,
    ]
    lows = [price - 0.5 for price in prices]
    highs = [price + 0.5 for price in prices]
    rows = make_rows(lows, highs, prices, prices)
    rows[14] = Bar(rows[14].time, 103, 103.5, 102.2, 103)
    result = detect_channel_touches(
        "X", rows, market="crypto", tf="1h", bar_width=WIDTH
    )
    assert result.events
    assert result.events[0]["evidence_type"] == "channel_touch"
    assert result.events[0]["direction"] == "bull"

    negative_rows = rows[:]
    negative_rows[14] = Bar(rows[14].time, 103, 103.5, 103, 103)
    negative = detect_channel_touches(
        "X", negative_rows, market="crypto", tf="1h", bar_width=WIDTH
    )
    assert not [
        event
        for event in negative.events
        if event["decision_at"] == rows[14].time + WIDTH
    ]

    touch = result.events[0]
    assert touch["decision_at"] == rows[14].time + WIDTH
    boundary_rows = rows[:]
    boundary_rows[14] = Bar(rows[14].time, 103, 103.5, 102.2, touch["zone_hi"])
    boundary = detect_channel_touches(
        "X", boundary_rows, market="crypto", tf="1h", bar_width=WIDTH
    )
    assert not [
        event
        for event in boundary.events
        if event["decision_at"] == rows[14].time + WIDTH
    ]


def test_neckline_retest_positive_negative_and_close_equal_boundary():
    rows = make_rows(
        [99, 99, 98, 99, 99], [101, 101, 101, 101, 101], [100, 101, 102, 100.5, 99]
    )
    frame = frame_from_rows(rows)
    source = RetestSource("X", 100.0, "bull", rows[1].time, 98.0)
    events = detect_neckline_retests(frame, [source], market="crypto", tf="1h")
    assert len(events) == 1
    assert events[0]["decision_at"] == rows[2].time + WIDTH
    assert events[0]["zone_lo"] == 100.0

    negative_rows = make_rows(
        [99, 99, 99.5, 99, 99], [101, 101, 101, 101, 101], [100, 101, 99.5, 100.5, 99]
    )
    negative = detect_neckline_retests(
        frame_from_rows(negative_rows), [source], market="crypto", tf="1h"
    )
    assert not negative

    boundary_rows = rows[:]
    boundary_rows[2] = Bar(rows[2].time, 100, 101, 98, 100)
    boundary = detect_neckline_retests(
        frame_from_rows(boundary_rows), [source], market="crypto", tf="1h"
    )
    assert [event["decision_at"] for event in boundary] == [rows[2].time + WIDTH]


def test_fakeout_can_return_with_a_wick_past_the_broken_level():
    rows = resistance_level_rows()
    level = detect_level_events(
        "X", rows, market="crypto", tf="1h", bar_width=WIDTH
    ).zones[0]
    low, high = level["zone_lo"], level["zone_hi"]
    rows[24] = Bar(rows[24].time, high + 1, high + 2, 100, high + 1)
    rows[25] = Bar(rows[25].time, high + 1, high + 3, 100, low - 1)
    result = detect_level_events("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    (fakeout,) = [
        event for event in result.events if event["evidence_type"] == "fakeout"
    ]
    assert fakeout["decision_at"] == rows[25].time + WIDTH
    assert fakeout["invalidation"] == high + 3


def test_sweep_of_single_confirmed_pivot_and_equal_close():
    rows = make_rows(
        [100, 100, 95, 100, 100, 94],
        highs=[103, 103, 103, 103, 103, 103],
        closes=[101, 101, 101, 101, 101, 96],
    )

    def sweeps(bars):
        result = detect_level_events(
            "X", bars, market="crypto", tf="1h", bar_width=WIDTH
        )
        assert not result.zones
        return [event for event in result.events if event["evidence_type"] == "sweep"]

    assert sweeps(rows[:4]) == []
    (event,) = sweeps(rows)
    assert (event["zone_lo"], event["zone_hi"], event["invalidation"]) == (95, 95, 94)
    assert event["decision_at"] == event["available_at"] == rows[5].time + WIDTH
    rows[5] = Bar(rows[5].time, 96, 103, 94, 95)
    assert sweeps(rows) == []


def test_fvg_pivot_lookups_do_not_rescan_history(monkeypatch):
    class CountedPivots(list):
        visits = 0

        def __iter__(self):
            for pivot in super().__iter__():
                self.visits += 1
                yield pivot

    rows = make_rows([100 + 3 * i for i in range(80)])
    pivots = CountedPivots(Pivot(i, i + 2, rows[i].low, False) for i in range(2, 78, 4))
    monkeypatch.setattr(detectors, "strict_pivots", lambda _: pivots)
    result = detect_fvgs("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    assert sum(event["detector"] == "fvg" for event in result.events) == 78
    assert pivots.visits <= len(pivots)


def test_reinforcing_pivots_keep_one_frozen_horizontal_level():
    lows = [100.0] * 40
    for index in (16, 21, 26, 31, 36):
        lows[index] = 98.0
    rows = make_rows(lows, highs=[104.0] * 40, closes=[102.0] * 40)
    kwargs = {"market": "crypto", "tf": "1h", "bar_width": WIDTH}
    first = detect_level_events("X", rows[:25], **kwargs)
    result = detect_level_events("X", rows, **kwargs)
    assert len(first.zones) == 1
    assert result.zones == first.zones
    assert (
        sum(
            event["evidence_type"] == "level_touch"
            for event in result.events
            if event["decision_at"] == rows[36].time + WIDTH
        )
        == 1
    )


def test_channel_accepts_descending_low_pivots():
    channel = channel_v1([(10, False, 120.0), (20, True, 115.0), (30, False, 100.0)])
    assert channel is not None
    assert channel.lower.at(30) == 100
    assert channel.upper.at(20) == 115


def test_channel_rejects_an_inverted_boundary_pair():
    assert (
        channel_v1([(10, True, 100.0), (15, False, 115.0), (18, True, 120.0)]) is None
    )


def test_old_fvg_pivot_cannot_create_a_translated_control():
    lows = [99.0] * 66
    lows[5] = 80.0
    highs = [101.0] * 66
    lows[60:63] = [92.0, 91.0, 102.0]
    highs[60:63] = [94.0, 96.0, 104.0]
    rows = make_rows(lows, highs=highs)
    result = detect_fvgs("X", rows, market="crypto", tf="1h", bar_width=WIDTH)
    gap = [
        event
        for event in result.events
        if event["decision_at"] == rows[62].time + WIDTH
    ]
    assert [event["detector"] for event in gap] == ["fvg"]
    assert gap[0]["invalidation"] == 91.0


def test_fakeout_timer_requires_a_fresh_crossing():
    rows = resistance_level_rows() + [
        Bar(START + timedelta(hours=i), 100, 101, 99, 100) for i in range(28, 32)
    ]
    kwargs = {"market": "crypto", "tf": "1h", "bar_width": WIDTH}
    level = detect_level_events("X", rows, **kwargs).zones[0]["zone_hi"]
    for i in (24, 25, 26, 27, 29):
        rows[i] = Bar(rows[i].time, level + 1, level + 2, 100, level + 1)
    result = detect_level_events("X", rows, **kwargs)
    assert [
        event["decision_at"]
        for event in result.events
        if event["evidence_type"] == "fakeout"
    ] == [rows[30].time + WIDTH]


def test_channel_limits_pivot_visits_to_its_lookback(monkeypatch):
    visits = []

    class TrackedPivot:
        is_high = False
        price = 100.0

        def __init__(self, index):
            self._index = index
            self.confirmed_index = index + 2

        @property
        def index(self):
            visits.append(self._index)
            return self._index

    rows = make_rows([99.0] * 80)
    windows = []
    monkeypatch.setattr(detectors, "CHANNEL_WINDOW_BARS", 5)
    monkeypatch.setattr(
        detectors, "strict_pivots", lambda _: [TrackedPivot(i) for i in range(2, 78)]
    )
    monkeypatch.setattr(detectors, "channel_v1", windows.append)
    detect_channel_touches("X", rows, market="crypto", tf="1h", bar_width=WIDTH)

    assert windows[-1] == [(i, False, 100.0) for i in range(74, 78)]
    assert len(visits) <= 10 * len(rows)
