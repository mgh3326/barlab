"""Every module must agree on which days are sessions."""

from datetime import date, datetime, timedelta

import pytest

from barlab import krx_calendar
from barlab.session import KST, regular_session_bounds, session_segment_of
from barlab.technical_rating import sessions as rating

DAYS = [date(2000, 1, 4) + timedelta(days=n) for n in range(0, 365 * 27)]


@pytest.mark.parametrize("market", ["kr", "us"])
def test_session_labels_and_jobs_share_one_calendar(market):
    different = [
        day
        for day in DAYS
        if (regular_session_bounds.__wrapped__(market, day) is not None)
        != rating.is_trading_session(market, day)
    ]
    assert different == []


@pytest.mark.parametrize("day", [date(2026, 6, 3), date(2026, 7, 17)])
def test_notice_closures_are_closed_everywhere(day):
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=KST)
    assert not krx_calendar.is_trading_session(day)
    assert day not in krx_calendar.trading_sessions_in_range(day, day)
    assert regular_session_bounds("kr", day) is None
    assert session_segment_of("kr", "KRX", noon) == "UNKNOWN"
    assert session_segment_of("kr", "NXT", noon) == "UNKNOWN"


def test_history_does_not_roll_with_the_run_date():
    # The library default starts twenty years before today.
    assert krx_calendar.is_trading_session(date(2001, 3, 5))
    assert rating.is_trading_session("us", date(2001, 3, 5))
