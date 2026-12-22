"""When the New York Stock Exchange is open: weekdays from 9:30 to 4 New York
time, except on its holidays, and until 1 on the days around a few of them.

The rules follow the NYSE's: a holiday on a Saturday closes the Friday
before, and one on a Sunday closes the Monday after, except New Year's Day,
which never closes the last day of the old year. Closings the exchange
announces at short notice (a national day of mourning) can't be known ahead.

Nothing here uses Streamlit.
"""

from __future__ import annotations

from datetime import date, time, timedelta
from functools import lru_cache
from typing import ClassVar

import pandas as pd
from pandas.tseries.holiday import (
    AbstractHolidayCalendar,
    GoodFriday,
    Holiday,
    USLaborDay,
    USMartinLutherKingJr,
    USMemorialDay,
    USPresidentsDay,
    USThanksgivingDay,
    nearest_workday,
    sunday_to_monday,
)

from stocks.news import NEW_YORK

OPEN, CLOSE, EARLY_CLOSE = time(9, 30), time(16, 0), time(13, 0)


class _NYSEHolidays(AbstractHolidayCalendar):
    rules: ClassVar[list[Holiday]] = [
        Holiday("New Year's Day", month=1, day=1, observance=sunday_to_monday),
        Holiday("Martin Luther King Jr. Day", month=1, day=1, offset=USMartinLutherKingJr.offset),
        Holiday("Presidents' Day", month=2, day=1, offset=USPresidentsDay.offset),
        Holiday("Good Friday", month=1, day=1, offset=GoodFriday.offset),
        Holiday("Memorial Day", month=5, day=31, offset=USMemorialDay.offset),
        Holiday("Juneteenth", month=6, day=19, start_date="2022-01-01", observance=nearest_workday),
        Holiday("Independence Day", month=7, day=4, observance=nearest_workday),
        Holiday("Labor Day", month=9, day=1, offset=USLaborDay.offset),
        Holiday("Thanksgiving", month=11, day=1, offset=USThanksgivingDay.offset),
        Holiday("Christmas Day", month=12, day=25, observance=nearest_workday),
    ]


@lru_cache(maxsize=16)
def _holidays(year: int) -> dict[date, str]:
    days = _NYSEHolidays().holidays(f"{year}-01-01", f"{year}-12-31", return_name=True)
    return {d.date(): name for d, name in days.items()}


def holiday(day: date) -> str | None:
    """The name of the holiday the exchange is closed for on `day`, if any."""
    return _holidays(day.year).get(day)


def closes_at(day: date) -> time | None:
    """When the exchange closes on `day`: 4, 1 on an early-close day, or None
    when it doesn't open."""
    if day.weekday() >= 5 or holiday(day):
        return None
    thanksgiving = next(d for d, name in _holidays(day.year).items() if name == "Thanksgiving")
    if (day == thanksgiving + timedelta(days=1)                    # the day after Thanksgiving
            or (day.month, day.day) in ((7, 3), (12, 24))):        # Independence Day and Christmas Eve
        return EARLY_CLOSE
    return CLOSE


def close_time(day: date) -> pd.Timestamp:
    """The moment the exchange closes on `day`, in New York (4 on days it
    doesn't open, which is when that day's price would have been final)."""
    return pd.Timestamp.combine(day, closes_at(day) or CLOSE).tz_localize(NEW_YORK)


def status(now: pd.Timestamp) -> str:
    """'Market open', 'Market open · closes 1 PM', 'Market closed · Good
    Friday' or 'Market closed'."""
    now = now.tz_convert(NEW_YORK)
    today = now.date()
    if name := holiday(today):
        return f"Market closed · {name}"
    close = closes_at(today)
    if close is None or not OPEN <= now.time() < close:
        return "Market closed"
    return "Market open · closes 1 PM" if close == EARLY_CLOSE else "Market open"


def _span(gap: pd.Timedelta) -> str:
    """'2h 14m', or '45 min' under an hour."""
    minutes = max(1, int(gap.total_seconds() // 60))
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60}h {minutes % 60:02d}m"


def next_open(now: pd.Timestamp) -> pd.Timestamp:
    """When the market next opens after `now`."""
    now = now.tz_convert(NEW_YORK)
    day = now.date()
    for _ in range(14):                     # the longest break is a long weekend
        if closes_at(day) is not None and (day > now.date() or now.time() < OPEN):
            return pd.Timestamp.combine(day, OPEN).tz_localize(NEW_YORK)
        day += timedelta(days=1)
    raise ValueError("no trading day in the next two weeks")


def countdown(now: pd.Timestamp) -> str:
    """'closes in 2h 14m' while it's open; 'opens in 45 min', or 'opens Mon
    9:30 AM' when that's more than 12 hours off, while it's closed."""
    now = now.tz_convert(NEW_YORK)
    close = closes_at(now.date())
    if close is not None and OPEN <= now.time() < close:
        return f"closes in {_span(close_time(now.date()) - now)}"
    opens = next_open(now)
    if opens - now <= pd.Timedelta(hours=12):
        return f"opens in {_span(opens - now)}"
    return f"opens {opens:%a} 9:30 AM"
