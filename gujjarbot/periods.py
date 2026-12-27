from datetime import datetime, timedelta
from enum import Enum
from zoneinfo import ZoneInfo

KARACHI = ZoneInfo("Asia/Karachi")


class Period(Enum):
    TODAY = "Today"
    WEEK = "This week"
    MONTH = "This month"
    ALL = "All time"


def period_start(period: Period, now: int) -> int:
    """The Unix time at which the period containing `now` began, in Pakistan time."""
    if period is Period.ALL:
        return 0
    day = datetime.fromtimestamp(now, KARACHI).replace(hour=0, minute=0, second=0, microsecond=0)
    if period is Period.WEEK:
        day -= timedelta(days=day.weekday())
    elif period is Period.MONTH:
        day = day.replace(day=1)
    return int(day.timestamp())
