"""stocks/news.py: fetching a stock's latest headlines from Yahoo Finance."""

from types import SimpleNamespace as NS

import pandas as pd
import yfinance as yf

from stocks import news

NOW = pd.Timestamp.now(tz="UTC").floor("s")


def story(title, hours_ago, **changes) -> dict:
    """An item as yf.Search lists it."""
    return {"uuid": f"id-{title}", "title": title, "publisher": "Wire", "link": f"https://example.com/{title}",
            "providerPublishTime": int((NOW - pd.Timedelta(hours=hours_ago)).timestamp()),
            "relatedTickers": ["AAA"]} | changes


def test_fetch_news(monkeypatch):
    searches = []
    found = [
        story("Older story", 30),
        story("  Alpha   wins\ncontract ", 2, relatedTickers=["AAA", "COST\nNYSE", " "]),
        story("ALPHA WINS CONTRACT", 1),                    # the same story again
        story("", 1),                                       # no headline
        story("No time", 1, providerPublishTime=None),
        story("Too old", 24 * 15),
        story("Bare", 3, uuid=None, publisher=None, link=None, relatedTickers=None),
    ]
    monkeypatch.setattr(yf, "Search", lambda query, **kw: searches.append((query, kw)) or NS(news=found))
    articles = news.fetch_news("AAA", count=7)
    assert searches == [("AAA", {"news_count": 7, "max_results": 1, "enable_fuzzy_query": False})]
    assert [a.title for a in articles] == ["Alpha wins contract", "Bare", "Older story"]   # newest first
    contract, bare, _ = articles
    assert contract.published == NOW - pd.Timedelta(hours=2) and str(contract.published.tz) == "UTC"
    assert contract.tickers == ("AAA", "COST")              # Yahoo glues the exchange on sometimes
    assert (bare.id, bare.publisher, bare.link, bare.tickers) == ("Bare", "", "", ())


def test_no_news(monkeypatch):
    monkeypatch.setattr(yf, "Search", lambda query, **kw: NS(news=[]))
    assert news.fetch_news("AAA") == []
