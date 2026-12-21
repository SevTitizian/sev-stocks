"""The news itself: headlines from Yahoo Finance, and the events read from them.

A reader (keyword_reader or claude_reader) turns a stock's headlines into a
Reading: a list of Events, each good or bad news for the share price, with a
severity from 1 (minor) to 5 (extreme) and the headlines behind it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd
import yfinance as yf

NEW_YORK = "America/New_York"

# Kinds of news, with the label the dashboard shows.
KINDS = {
    "earnings": "Earnings",
    "guidance": "Forecast",
    "contract": "Contract",
    "deal": "Merger or acquisition",
    "partnership": "Partnership",
    "product": "Product",
    "legal": "Legal or regulatory",
    "scandal": "Scandal",
    "leadership": "Leadership",
    "analyst": "Analyst call",
    "capital": "Buyback or dividend",
    "operations": "Operations",
    "macro": "Trade or economy",
    "other": "Other",
}

SEVERITY = {1: "Minor", 2: "Notable", 3: "Significant", 4: "Major", 5: "Extreme"}


@dataclass(frozen=True)
class Article:
    id: str
    title: str
    publisher: str
    link: str
    published: pd.Timestamp     # UTC
    tickers: tuple[str, ...]    # tickers Yahoo tagged on the story


@dataclass
class Event:
    title: str
    kind: str
    direction: int              # +1 good for the share price, -1 bad
    severity: int               # 1 (minor) to 5 (extreme)
    why: str
    articles: list[Article]


@dataclass
class Reading:
    """What a reader made of one stock's headlines."""
    events: list[Event]
    summary: str = ""
    reader: str = "keywords"    # "claude" or "keywords"
    note: str = ""              # why keywords were used when Claude was asked
    usage: dict = field(default_factory=dict)   # tokens for a new Claude call
    model: str = ""             # the Claude model that read them


def fetch_news(ticker: str, count: int = 20, max_age_days: int = 14) -> list[Article]:
    """The latest stories Yahoo Finance lists for a ticker, newest first."""
    # Not yf.Ticker(ticker).news: Yahoo dropped the endpoint behind it, and
    # yfinance reports that as "Yahoo Finance is currently down"
    found = yf.Search(ticker, news_count=count, max_results=1,
                      enable_fuzzy_query=False).news
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=max_age_days)
    articles, seen = [], set()
    for item in found:
        title = " ".join((item.get("title") or "").split())
        when = item.get("providerPublishTime")
        if not title or when is None or title.lower() in seen:
            continue
        published = pd.Timestamp(when, unit="s", tz="UTC")
        if published < cutoff:
            continue
        seen.add(title.lower())
        articles.append(Article(
            id=str(item.get("uuid") or title),
            title=title,
            publisher=item.get("publisher") or "",
            link=item.get("link") or "",
            published=published,
            # Yahoo sometimes glues the exchange on ("COST\nNYSE")
            tickers=tuple(t.split()[0] for t in item.get("relatedTickers") or () if t.strip()),
        ))
    return sorted(articles, key=lambda a: a.published, reverse=True)
