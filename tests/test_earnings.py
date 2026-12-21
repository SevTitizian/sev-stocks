"""stocks/earnings.py: report dates and report-day moves, on made-up dates and closes."""

import pandas as pd
import pytest

from helpers import ny
from stocks import earnings

DAYS = pd.bdate_range("2026-09-01", "2026-12-18")
CLOSES = pd.Series(100.0, index=DAYS)


def closes_with(moves: dict[str, float]) -> pd.Series:
    """Flat closes, except that on each day given the stock moves that many percent."""
    s = CLOSES.copy()
    for day, pct in moves.items():
        s[s.index >= day] *= 1 + pct / 100
    return s


def dates(*rows):
    """A frame like get_earnings_dates gives: (time, reported EPS or None)."""
    index = pd.DatetimeIndex([ny(t) for t, _ in rows], name="Earnings Date")
    return pd.DataFrame({"EPS Estimate": [1.0] * len(rows),
                         "Reported EPS": [eps for _, eps in rows]}, index=index).sort_index()


@pytest.mark.parametrize("when, kind", [
    ("2026-10-28 00:00", "time not set"),
    ("2026-10-28 06:00", "before the open"),
    ("2026-10-28 09:29", "before the open"),
    ("2026-10-28 12:00", "during the day"),
    ("2026-10-28 16:00", "after the close"),
    ("2026-10-28 16:05", "after the close"),
])
def test_timing(when, kind):
    assert earnings.timing(ny(when)) == kind


def test_next_and_last_report():
    d = dates(("2026-10-20 16:00", 1.1), ("2026-12-16 16:00", 1.2), ("2027-01-27 16:00", None))
    assert earnings.next_report(d, ny("2026-12-18 10:00")) == ny("2027-01-27 16:00")
    assert earnings.last_report(d, ny("2026-12-18 10:00")) == ny("2026-12-16 16:00")
    assert earnings.last_report(d, ny("2026-12-21 10:00")) is None           # over three days ago
    # A report due later today is still next; once out, it isn't
    today = dates(("2026-12-18 16:00", None))
    assert earnings.next_report(today, ny("2026-12-18 10:00")) == ny("2026-12-18 16:00")
    assert earnings.next_report(dates(("2026-12-18 16:00", 2.0)), ny("2026-12-18 17:00")) is None
    assert earnings.last_report(today, ny("2026-12-18 10:00")) is None       # not out yet
    for empty in (None, pd.DataFrame()):
        assert earnings.next_report(empty, ny("2026-12-18 10:00")) is None
        assert earnings.last_report(empty, ny("2026-12-18 10:00")) is None


def test_report_moves():
    closes = closes_with({"2026-10-21": 5.0,      # after Tue Oct 20's close: Wednesday's session
                          "2026-11-05": -3.0,     # before the open Thu Nov 5: that day's session
                          "2026-12-02": 2.0, "2026-12-03": 2.0})   # no time set: two sessions
    d = dates(("2026-10-20 16:00", 1), ("2026-11-05 07:00", 1), ("2026-12-02 00:00", 1))
    moves = earnings.report_moves(d, closes, ny("2026-12-18 17:00"))
    assert [str(day.date()) for day, _ in moves] == ["2026-12-02", "2026-11-05", "2026-10-20"]   # newest first
    assert [m for _, m in moves] == pytest.approx([1.02 * 1.02 * 100 - 100, -3.0, 5.0])
    assert earnings.typical_report_move(moves) == pytest.approx((4.04 + 3 + 5) / 3)
    assert len(earnings.report_moves(d, closes, ny("2026-12-18 17:00"), count=2)) == 2
    assert earnings.typical_report_move([]) is None


def test_report_moves_skip_what_hasnt_closed():
    d = dates(("2026-12-17 16:00", 1), ("2026-12-18 07:00", None))
    # Reacting during Friday's session: neither report's move is final yet
    assert earnings.report_moves(d, CLOSES, ny("2026-12-18 12:00")) == []
    assert len(earnings.report_moves(d, CLOSES, ny("2026-12-18 16:30"))) == 2
    # A report with no session after it in the closes yet
    assert earnings.report_moves(dates(("2026-12-18 16:00", 1)), CLOSES, ny("2026-12-21 12:00")) == []
    assert earnings.report_moves(None, CLOSES, ny("2026-12-18 12:00")) == []


class FakeTicker:
    def __init__(self, frame):
        self.frame = frame

    def get_earnings_dates(self, limit):
        if isinstance(self.frame, Exception):
            raise self.frame
        return self.frame


def test_fetch_puts_dates_in_new_york(monkeypatch):
    utc = pd.DataFrame({"Reported EPS": [1.0, 1.0, None]},
                       index=pd.DatetimeIndex(["2026-12-16 21:00", "2026-10-20 20:00", "2026-12-16 21:00"], tz="UTC"))
    monkeypatch.setattr(earnings.yf, "Ticker", lambda t: FakeTicker(utc))
    ok, d = earnings._fetch("AAA")
    assert ok and list(d.index) == [ny("2026-10-20 16:00"), ny("2026-12-16 16:00")]   # sorted, deduped
    naive = utc.set_axis(utc.index.tz_localize(None) - pd.Timedelta(hours=5))      # New York times
    monkeypatch.setattr(earnings.yf, "Ticker", lambda t: FakeTicker(naive))
    assert list(earnings._fetch("AAA")[1].index) == [ny("2026-10-20 15:00"), ny("2026-12-16 16:00")]
    monkeypatch.setattr(earnings.yf, "Ticker", lambda t: FakeTicker(None))           # a fund
    ok, d = earnings._fetch("SPY")
    assert ok and d.empty
    monkeypatch.setattr(earnings.yf, "Ticker", lambda t: FakeTicker(ConnectionError("offline")))
    ok, d = earnings._fetch("AAA")
    assert not ok and d.empty


def fake_frame():
    return dates(("2026-10-28 16:05", 1.2), ("2027-01-27 16:05", None))


def test_report_dates_are_saved_for_the_next_run(monkeypatch, data_dir):
    calls = []

    def fetch(ticker):
        calls.append(ticker)
        return ticker != "BAD", fake_frame()

    monkeypatch.setattr(earnings, "_fetch", fetch)
    earnings.report_dates(["AAA", "BAD"])
    monkeypatch.setattr(earnings, "_cache", None)               # as if the app restarted
    dates = earnings.report_dates(["AAA", "BAD"])
    assert calls == ["AAA", "BAD", "BAD"]                       # only the failed lookup again
    pd.testing.assert_frame_equal(dates["AAA"], fake_frame())


def test_a_damaged_save_is_ignored(monkeypatch, data_dir):
    (data_dir / earnings.SAVED).write_bytes(b"not a pickle")
    monkeypatch.setattr(earnings, "_fetch", lambda t: (True, fake_frame()))
    assert not earnings.report_dates(["AAA"])["AAA"].empty


def test_report_dates_are_looked_up_twice_a_day(monkeypatch):
    calls = []

    def fetch(ticker):
        calls.append(ticker)
        return ticker != "BAD", pd.DataFrame()

    def age(seconds):
        for ticker, (when, ok, frame) in list(earnings._cache.items()):
            earnings._cache[ticker] = (when - seconds, ok, frame)

    monkeypatch.setattr(earnings, "_fetch", fetch)
    monkeypatch.setattr(earnings, "_cache", {})
    assert set(earnings.report_dates(["AAA", "BAD"])) == {"AAA", "BAD"}
    earnings.report_dates(["AAA", "BAD"])
    assert sorted(calls) == ["AAA", "BAD"]                      # both remembered
    age(earnings.RETRY_MINUTES * 60 + 1)
    earnings.report_dates(["AAA", "BAD"])
    assert sorted(calls) == ["AAA", "BAD", "BAD"]               # a failed lookup is tried again
    age(earnings.KEEP_HOURS * 3600)
    earnings.report_dates(["AAA"])
    assert calls.count("AAA") == 2
