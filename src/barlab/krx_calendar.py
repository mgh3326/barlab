"""Fail-closed XKRX session calendar.

Ported from auto_trader ``app.services.market_events.session_calendar`` (the KR
parts only): ``exchange_calendars`` XKRX plus the KRX notice close overrides.
Fail-closed contract: any date the calendar cannot positively classify as open —
out of its precomputed range, or any ``ValueError``/``KeyError`` from the
library or pandas — is treated as **not a trading session**.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from barlab.session import KRX_CLOSED_DATES, exchange_calendar

logger = logging.getLogger(__name__)

# Bounded search horizon for next/previous session lookups. The worst-case
# Korean lunar-holiday cluster (Seollal / Chuseok overlapping weekends and an
# adjacent public holiday) can span ~10 calendar days; 32 leaves a generous
# safety margin so a real session is never missed within the supported range.
_SESSION_SEARCH_DAYS = 32


def _status(day: date) -> str:
    """``open``, ``closed`` or ``unknown`` (unresolvable: fail closed)."""
    if day in KRX_CLOSED_DATES:
        return "closed"

    import pandas as pd

    try:
        return (
            "open"
            if bool(exchange_calendar("kr").is_session(pd.Timestamp(day)))
            else "closed"
        )
    except (ValueError, KeyError):
        return "unknown"
    except Exception:  # noqa: BLE001 - expose uncertainty without claiming open/closed
        logger.warning(
            "krx_calendar: unexpected error classifying %s; status unknown",
            day,
            exc_info=True,
        )
        return "unknown"


def is_trading_session(day: date) -> bool:
    """True iff ``day`` is a confirmed KRX trading session (never raises)."""
    return _status(day) == "open"


def previous_trading_session(day: date) -> date | None:
    """Last KRX session strictly before ``day`` within a bounded horizon."""
    for offset in range(1, _SESSION_SEARCH_DAYS + 1):
        candidate = day - timedelta(days=offset)
        if is_trading_session(candidate):
            return candidate
    return None


def next_trading_session(day: date) -> date | None:
    """First KRX session strictly after ``day`` within a bounded horizon."""
    for offset in range(1, _SESSION_SEARCH_DAYS + 1):
        candidate = day + timedelta(days=offset)
        if is_trading_session(candidate):
            return candidate
    return None


def trading_sessions_in_range(start: date, end: date) -> list[date]:
    """KRX session dates in the inclusive ``[start, end]`` range (fail-closed)."""
    import pandas as pd

    if end < start:
        return []
    try:
        sessions = exchange_calendar("kr").sessions_in_range(
            pd.Timestamp(start), pd.Timestamp(end)
        )
    except (ValueError, KeyError):
        return []
    except Exception:  # noqa: BLE001 - fail-closed on any calendar/library error
        logger.warning(
            "krx_calendar: unexpected error enumerating %s..%s; treating as no "
            "sessions (fail-closed)",
            start,
            end,
            exc_info=True,
        )
        return []
    return [ts.date() for ts in sessions if _status(ts.date()) == "open"]
