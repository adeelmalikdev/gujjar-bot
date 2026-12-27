from gujjarbot.periods import Period, period_start
from helpers import at

NOW = at("2026-12-27 19:30")  # a Sunday


def test_period_starts():
    assert period_start(Period.TODAY, NOW) == at("2026-12-27 00:00")
    assert period_start(Period.WEEK, NOW) == at("2026-12-21 00:00")
    assert period_start(Period.MONTH, NOW) == at("2026-12-01 00:00")
    assert period_start(Period.ALL, NOW) == 0


def test_monday_midnight_starts_a_new_week():
    monday = at("2026-12-28 00:00")
    assert period_start(Period.WEEK, monday) == monday


def test_day_follows_karachi_not_utc():
    # 1 am in Karachi is still the previous day in UTC
    assert period_start(Period.TODAY, at("2026-12-28 01:00")) == at("2026-12-28 00:00")
