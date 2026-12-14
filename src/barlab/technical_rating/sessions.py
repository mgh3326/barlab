"""Settlement deadlines of the sessions a rating reads (hk 8628 / hk 8970).

Ported from auto_trader ``app.services.technical_rating_store.session_bounds``
and the XNYS parts of ``app.services.market_events.session_calendar``. The KRX
calendar is shared with the signals (``barlab.signals.krx_calendar``). Every
calendar failure fails closed: a date the library cannot positively classify as
a session is not a session.

A session's bars count as settled once written at or after its deadline:

* KR: the KST midnight after the session (the KR writers drop same-day rows
  even after the after-hours settlement clock);
* US: the XNYS regular-session close (early closes included).
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from barlab.signals import krx_calendar
from barlab.signals.pipeline import KST_TZ

from .votes import HISTORY_LIMIT

logger = logging.getLogger(__name__)

Market = Literal["kr", "us"]
#: Calendar days scanned back for the rating history, as AT.
HISTORY_DAYS = 650
_SEARCH_DAYS = 32


def _xnys():
    import exchange_calendars as xcals

    return xcals.get_calendar("XNYS")


def _us_is_session(day: date) -> bool:
    import pandas as pd

    try:
        return bool(_xnys().is_session(pd.Timestamp(day)))
    except (ValueError, KeyError):
        return False
    except Exception:  # noqa: BLE001 - fail closed on any calendar/library error
        logger.warning("xnys calendar: unexpected error for %s", day, exc_info=True)
        return False


def is_trading_session(market: Market, day: date) -> bool:
    return (
        krx_calendar.is_trading_session(day) if market == "kr" else _us_is_session(day)
    )


def previous_trading_session(market: Market, day: date) -> date | None:
    """Last session strictly before ``day`` within a bounded horizon."""
    for offset in range(1, _SEARCH_DAYS + 1):
        candidate = day - timedelta(days=offset)
        if is_trading_session(market, candidate):
            return candidate
    return None


def trading_sessions_in_range(market: Market, start: date, end: date) -> list[date]:
    """Session dates in the inclusive ``[start, end]`` range (empty on failure)."""
    if market == "kr":
        return krx_calendar.trading_sessions_in_range(start, end)
    import pandas as pd

    if end < start:
        return []
    try:
        sessions = _xnys().sessions_in_range(pd.Timestamp(start), pd.Timestamp(end))
    except (ValueError, KeyError):
        return []
    except Exception:  # noqa: BLE001 - fail closed on any calendar/library error
        logger.warning("xnys calendar: unexpected error enumerating", exc_info=True)
        return []
    return [ts.date() for ts in sessions]


def regular_session_close(day: date) -> datetime | None:
    """UTC close of the XNYS regular session on ``day`` (None if not a session)."""
    if not _us_is_session(day):
        return None
    import pandas as pd

    try:
        return _xnys().session_close(pd.Timestamp(day)).to_pydatetime()
    except (ValueError, KeyError):
        return None
    except Exception:  # noqa: BLE001 - fail closed on any calendar/library error
        logger.warning("xnys calendar: unexpected error for %s", day, exc_info=True)
        return None


def session_bounds(market: Market, day: date) -> dict[date, datetime]:
    """Settlement deadline per session of the history window ending on ``day``.

    Empty when ``day`` is not the last session of the window or a deadline
    cannot be determined.
    """
    sessions = trading_sessions_in_range(
        market, day - timedelta(days=HISTORY_DAYS), day
    )[-HISTORY_LIMIT:]
    if not sessions or sessions[-1] != day:
        return {}
    if market == "kr":
        return {
            session: datetime.combine(session + timedelta(days=1), time.min, KST_TZ)
            for session in sessions
        }
    closes = {session: regular_session_close(session) for session in sessions}
    if any(close is None for close in closes.values()):
        return {}
    return {session: close for session, close in closes.items() if close is not None}


def default_session(market: Market, now: datetime) -> date | None:
    """Latest session whose deadline has passed at ``now``."""
    today = now.astimezone(KST_TZ if market == "kr" else UTC).date()
    for offset in range(_SEARCH_DAYS):
        candidate = today - timedelta(days=offset)
        if not is_trading_session(market, candidate):
            continue
        deadline = session_bounds(market, candidate).get(candidate)
        if deadline is not None and deadline <= now:
            return candidate
    return None
