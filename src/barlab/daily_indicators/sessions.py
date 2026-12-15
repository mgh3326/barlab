"""The AT definition's target sessions and calendar-aligned input windows."""

from datetime import date, datetime

import exchange_calendars as calendars
import pandas as pd

from barlab.session import KST
from barlab.signals.pipeline import session_window
from barlab.technical_rating.sessions import Market, is_trading_session

LOOKBACK = 255
EXCHANGE = {"kr": "XKRX", "us": "XNYS"}
ZONE = {"kr": KST.key, "us": "UTC"}


def target_sessions(
    market: Market, count: int, day: date | None, *, now: datetime
) -> list[date]:
    calendar = calendars.get_calendar(EXCHANGE[market])
    try:
        last = calendar.minute_to_past_session(pd.Timestamp(now), count=1)
        if market == "kr" and last.date() == now.astimezone(KST).date():
            last = calendar.previous_session(last)
    except (ValueError, KeyError):
        return []
    if day is not None:
        return [day] if day <= last.date() and is_trading_session(market, day) else []
    stop = calendar.sessions.get_loc(last) + 1
    result = []
    for stamp in reversed(calendar.sessions[:stop]):
        if is_trading_session(market, candidate := stamp.date()):
            result.append(candidate)
            if len(result) == count:
                break
    return result[::-1]


def input_windows(market: Market, days: list[date]) -> dict[date, tuple[date, ...]]:
    if market == "kr":
        return {day: tuple(session_window(day)[-LOOKBACK:]) for day in days}
    sessions = calendars.get_calendar("XNYS").sessions
    windows = {}
    for day in days:
        stop = sessions.get_loc(pd.Timestamp(day)) + 1
        windows[day] = tuple(
            stamp.date() for stamp in sessions[max(0, stop - LOOKBACK) : stop]
        )
    return windows
