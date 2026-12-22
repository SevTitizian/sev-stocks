"""stocks/market_hours.py: when the New York Stock Exchange is open."""

from datetime import date

import pandas as pd
import pytest

from stocks import market_hours as mh


def at(when: str) -> pd.Timestamp:
    return pd.Timestamp(when, tz="America/New_York")


@pytest.mark.parametrize("day, name", [
    (date(2026, 1, 1), "New Year's Day"),
    (date(2026, 1, 19), "Martin Luther King Jr. Day"),
    (date(2026, 2, 16), "Presidents' Day"),
    (date(2026, 4, 3), "Good Friday"),
    (date(2026, 5, 25), "Memorial Day"),
    (date(2026, 6, 19), "Juneteenth"),
    (date(2026, 7, 3), "Independence Day"),             # July 4 is a Saturday: closed the Friday
    (date(2027, 7, 5), "Independence Day"),             # July 4 is a Sunday: closed the Monday
    (date(2026, 9, 7), "Labor Day"),
    (date(2026, 11, 26), "Thanksgiving"),
    (date(2026, 12, 25), "Christmas Day"),
    (date(2027, 12, 24), "Christmas Day"),              # Christmas is a Saturday
])
def test_holidays(day, name):
    assert mh.holiday(day) == name
    assert mh.closes_at(day) is None


def test_new_years_day_on_a_saturday_keeps_the_old_year_open():
    assert mh.closes_at(date(2027, 12, 31)) == mh.CLOSE


def test_juneteenth_started_in_2022():
    assert mh.holiday(date(2021, 6, 18)) is None and mh.holiday(date(2022, 6, 20)) == "Juneteenth"


@pytest.mark.parametrize("day", [date(2026, 11, 27), date(2026, 12, 24), date(2025, 7, 3)])
def test_early_closes(day):
    assert mh.closes_at(day) == mh.EARLY_CLOSE


@pytest.mark.parametrize("when, status", [
    ("2026-12-21 09:29", "Market closed"),               # a Monday, just before the open
    ("2026-12-21 09:30", "Market open"),
    ("2026-12-21 15:59", "Market open"),
    ("2026-12-21 16:00", "Market closed"),
    ("2026-12-19 12:00", "Market closed"),               # a Saturday
    ("2026-12-25 12:00", "Market closed · Christmas Day"),
    ("2026-12-24 12:00", "Market open · closes 1 PM"),
    ("2026-12-24 13:00", "Market closed"),
])
def test_status(when, status):
    assert mh.status(at(when)) == status
    assert mh.status(at(when).tz_convert("UTC")) == status


def test_close_time():
    assert mh.close_time(date(2026, 12, 24)) == at("2026-12-24 13:00")
    assert mh.close_time(date(2026, 12, 23)) == at("2026-12-23 16:00")


@pytest.mark.parametrize("when, says", [
    ("2026-12-21 13:46", "closes in 2h 14m"),                 # a Monday afternoon
    ("2026-12-21 15:15", "closes in 45 min"),
    ("2026-12-24 12:30", "closes in 30 min"),                 # Christmas Eve closes at 1
    ("2026-12-21 08:45", "opens in 45 min"),
    ("2026-12-21 22:00", "opens in 11h 30m"),
    ("2026-12-21 17:00", "opens Tue 9:30 AM"),                # more than 12 hours off
    ("2026-12-24 14:00", "opens Mon 9:30 AM"),                # over Christmas and the weekend
    ("2026-12-19 12:00", "opens Mon 9:30 AM"),                # a Saturday
])
def test_countdown(when, says):
    assert mh.countdown(at(when)) == says
    assert mh.countdown(at(when).tz_convert("UTC")) == says
