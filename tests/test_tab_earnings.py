"""tabs/earnings.py: the Earnings tab, on the made-up report dates (the next
report 1 to 40 days away, depending on the company's size)."""

import pandas as pd

import fake_market
from helpers import EARNINGS, App
from stocks import earnings, storage


def test_reports_in_the_next_two_weeks(market):
    app = App()
    app.run(EARNINGS)
    calendar = app.table("Typical move")
    # 23 report within 13 days; one more in 14, at 7 AM, which counts once it's past 7 AM
    assert len(calendar) in (23, 24) and list(calendar["Date"]) == sorted(calendar["Date"])
    assert calendar["Days away"].between(1, 14).all()
    assert calendar["Typical move"].notna().all() and calendar["Last reports"].str.len().gt(0).all()


def test_a_longer_span(market):
    app = App()
    at = app.run(EARNINGS)
    at.segmented_control(key="earnings_span").set_value("3 months")
    app.run(EARNINGS)
    assert len(app.table("Typical move")) == 50


def test_funds_dont_report(market):
    storage.save_settings(watchlist=["SPY"])
    app = App()
    at = app.run(EARNINGS)
    at.sidebar.segmented_control(key="show").set_value("Watchlist")
    app.run(EARNINGS)
    assert any(c.value == "No reports in the next 2 weeks." for c in at.caption)
    assert "no report dates" not in app.text()                         # not missing: funds just don't


def test_stocks_without_dates_are_named(market, monkeypatch):
    monkeypatch.setattr(earnings, "_fetch",
                        lambda t: (True, pd.DataFrame()) if t == "BELA" else fake_market.report_dates(t))
    app = App()
    app.run(EARNINGS)
    assert "Yahoo has no report dates for BELA." in app.text()


def test_the_next_reports_when_none_are_close(market, monkeypatch):
    real = fake_market.report_dates

    def later(ticker):                                  # every report moved two months out
        ok, dates = real(ticker)
        if not dates.empty:
            dates.index = dates.index + pd.Timedelta(days=60)
        return ok, dates
    monkeypatch.setattr(earnings, "_fetch", later)
    app = App()
    at = app.run(EARNINGS)
    [note] = [c.value for c in at.caption if c.value.startswith("No reports")]
    assert note.startswith("No reports in the next 2 weeks. The next ones: ARKA ")
