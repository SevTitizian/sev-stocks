"""Real market data from Wikipedia and Yahoo Finance. These need the internet,
so they're skipped unless asked for:  pytest -m live"""

import pytest

from helpers import EARNINGS, MOVING, NEWS, RECORD, App
from stocks import claude_reader, earnings, market_data, news

pytestmark = pytest.mark.live


@pytest.fixture(autouse=True)
def keywords_only(monkeypatch):
    """Read the news with keyword matching even if this computer is signed in
    to Claude, so these tests never cost anything."""
    monkeypatch.setattr(claude_reader, "claude_client", lambda: None)


def test_the_top_50():
    members = market_data.load_constituents()
    assert len(members) > 490 and {"AAPL", "MSFT", "BRK-B"} <= set(members["Ticker"])
    top, warning = market_data.top_by_market_cap()
    assert warning is None and len(top) == 50 and top["Market Cap"].is_monotonic_decreasing


def test_headlines_and_report_dates():
    articles = news.fetch_news("AAPL")
    assert articles and all(a.title and a.published.tzinfo is not None for a in articles)
    found, dates = earnings._fetch("AAPL")
    assert found and not dates.empty and str(dates.index.tz) == news.NEW_YORK


def test_every_tab():
    app = App()
    at = app.run()
    assert len(app.table("30-day trend")) == 50
    at.sidebar.multiselect(key="watchlist").set_value(["SHOP", "SPY"])
    app.run()
    assert len(app.table("30-day trend")) == 52
    for tab in (NEWS, MOVING, EARNINGS, RECORD):
        app.run(tab)
    assert at.session_state["news"]["items"]
