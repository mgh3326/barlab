from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from barlab.minute_store.segments import us_segments
from barlab.session import session_segment_of

# early close (day after Thanksgiving), DST start/end, holiday, weekend, normal day
DAYS = [
    date(2025, 11, 28),
    date(2024, 3, 11),
    date(2024, 11, 4),
    date(2024, 12, 25),
    date(2024, 3, 9),
    date(2024, 6, 14),
]


def _grid(day: date) -> list[datetime]:
    start = datetime(day.year, day.month, day.day, 3, 0, tzinfo=UTC)
    return [start + timedelta(minutes=15 * i) for i in range(0, 24 * 4)]


def test_vectorised_labels_equal_the_scalar_session_function() -> None:
    times = [t for day in DAYS for t in _grid(day)]
    expected = [session_segment_of("us", "NASD", t) for t in times]
    assert us_segments(times) == expected
    assert {"US_PRE", "US_REGULAR", "US_POST", "UNKNOWN"} <= set(expected)


def test_empty_input() -> None:
    assert us_segments([]) == []


@pytest.mark.parametrize(
    ("venue", "day", "hour", "minute", "label"),
    [
        ("KRX", date(2026, 9, 11), 16, 0, "UNKNOWN"),
        ("KRX", date(2026, 9, 14), 16, 0, "KRX_AFTER"),
        ("KRX", date(2026, 11, 19), 16, 35, "UNKNOWN"),
        ("KRX", date(2026, 11, 19), 17, 0, "KRX_AFTER"),
        ("NXT", date(2025, 11, 13), 16, 0, "NXT_OVERLAP"),
        ("KRX", date(2026, 9, 14), 20, 0, "UNKNOWN"),
        ("NXT", date(2025, 3, 4), 8, 49, "NXT_PRE"),
        ("NXT", date(2025, 3, 4), 8, 50, "UNKNOWN"),
        ("NXT", date(2025, 3, 4), 9, 0, "NXT_OVERLAP"),
        ("NXT", date(2025, 3, 4), 15, 20, "UNKNOWN"),
        ("NXT", date(2025, 3, 4), 15, 40, "NXT_POST"),
        ("NXT", date(2026, 11, 19), 9, 0, "UNKNOWN"),
        ("NXT", date(2026, 11, 19), 10, 0, "NXT_OVERLAP"),
        ("NXT", date(2026, 11, 21), 10, 0, "UNKNOWN"),
    ],
)
def test_kr_session_boundaries(venue, day, hour, minute, label):
    from barlab.session import KST

    t = datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)
    assert session_segment_of("kr", venue, t) == label
