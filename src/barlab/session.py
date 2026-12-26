"""Equity bar-start labels adapted from auto_trader's session_segment.py."""

from datetime import date, datetime, time, timedelta
from enum import StrEnum
from functools import lru_cache
from zoneinfo import ZoneInfo

import exchange_calendars as calendars

KST = ZoneInfo("Asia/Seoul")
ET = ZoneInfo("America/New_York")
NXT_LAUNCH = date(2025, 3, 4)
KRX_AFTER_LAUNCH = date(2026, 9, 14)
# KRX notice: 2026-06-03 closed for the nationwide local elections (https://kind.krx.co.kr/external/2026/05/20/000110/20260520000197/32154.htm).
# KRX notice: 2026-07-17 closed for Constitution Day, restored as a public holiday (https://kind.krx.co.kr/external/2026/05/20/000110/20260520000197/32154.htm).
KRX_CLOSED_DATES = frozenset({date(2026, 6, 3), date(2026, 7, 17)})
KRX_CSAT = {date(2024, 11, 14), date(2025, 11, 13), date(2026, 11, 19)}


class SessionSegment(StrEnum):
    KRX_REGULAR = "KRX_REGULAR"
    KRX_AFTER = "KRX_AFTER"
    NXT_PRE = "NXT_PRE"
    NXT_OVERLAP = "NXT_OVERLAP"
    NXT_POST = "NXT_POST"
    US_PRE = "US_PRE"
    US_REGULAR = "US_REGULAR"
    US_POST = "US_POST"
    UNKNOWN = "UNKNOWN"


@lru_cache(maxsize=2)
def exchange_calendar(market: str):
    """The one XKRX/XNYS calendar of this package.

    The library's default start rolls with today's date, so old sessions would
    drop out as time passes. A fixed start keeps every run on the same history.
    """
    return calendars.get_calendar(
        {"kr": "XKRX", "us": "XNYS"}[market], start="2000-01-01"
    )


@lru_cache(maxsize=4096)
def regular_session_bounds(market: str, day: date) -> tuple[datetime, datetime] | None:
    if market == "kr" and day in KRX_CLOSED_DATES:
        return None
    try:
        calendar = exchange_calendar(market)
        if calendar.is_session(day.isoformat()):
            opens = calendar.session_open(day.isoformat())
            closes = calendar.session_close(day.isoformat())
            if market == "kr" and day in KRX_CSAT:
                if opens.astimezone(KST).time() == time(9):
                    opens += timedelta(hours=1)
                if closes.astimezone(KST).time() == time(15, 30):
                    closes += timedelta(hours=1)
            return opens.to_pydatetime(), closes.to_pydatetime()
    except (KeyError, ValueError):
        # Unsupported markets and dates outside the calendar fail closed.
        return None
    return None


def session_segment_of(
    market: str, venue: str, bar_start_utc: datetime
) -> SessionSegment:
    s = SessionSegment
    if bar_start_utc.utcoffset() is None or market not in {"kr", "us"}:
        return s.UNKNOWN
    local = bar_start_utc.astimezone(KST if market == "kr" else ET)
    day, clock = local.date(), local.time()
    bounds = regular_session_bounds(market, day)
    if bounds is None:
        return s.UNKNOWN
    opens, closes = bounds
    if market == "us" and venue in {"SIP", "NASD", "NYSE", "AMEX"}:
        if opens <= local < closes:
            return s.US_REGULAR
        if time(4) <= clock < opens.astimezone(ET).time():
            return s.US_PRE
        if closes.astimezone(ET).time() <= clock < time(20):
            return s.US_POST
    if market == "kr" and venue == "KRX":
        if opens <= local < closes:
            return s.KRX_REGULAR
        after_open = time(17) if day in KRX_CSAT else time(16)
        if (
            day >= KRX_AFTER_LAUNCH
            and local >= closes
            and after_open <= clock < time(20)
        ):
            return s.KRX_AFTER
    if market == "kr" and venue in {"NXT", "NTX"} and day >= NXT_LAUNCH:
        # Main trading opens at 09:00:30, inside the bar labelled 09:00.
        if day in {date(2025, 11, 13), date(2026, 11, 19)}:
            windows = (
                (time(10), time(16, 20), s.NXT_OVERLAP),
                (time(16, 40), time(20), s.NXT_POST),
            )
        else:
            windows = (
                (time(8), time(8, 50), s.NXT_PRE),
                (time(9), time(15, 20), s.NXT_OVERLAP),
                (time(15, 40), time(20), s.NXT_POST),
            )
        for start, end, segment in windows:
            if start <= clock < end:
                return segment
    return s.UNKNOWN
