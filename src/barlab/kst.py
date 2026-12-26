"""Korea Standard Time helpers shared by the KR jobs."""

from datetime import UTC, date, datetime, time, timedelta, timezone

#: Fixed-offset KST for instants; the zone name for Polars time-zone ops.
KST_TZ = timezone(timedelta(hours=9))
KST_ZONE = "Asia/Seoul"


def kst_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=KST_TZ)


def kst_date(moment: datetime) -> date:
    """KST calendar date of a timestamp (naive values are UTC)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(KST_TZ).date()


def today_kst() -> date:
    return datetime.now(KST_TZ).date()
