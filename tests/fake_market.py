"""A made-up market, so the tests never touch the internet.

55 S&P 500 companies, largest first: Arkora (ARKA), Belora (BELA), ...
Kelix (KELE). ARKA is up 9% today, far more than usual. A few have news:
ARKA won a Pentagon contract, BELA's CEO resigned amid a fraud probe (major
news), CORA cut its outlook. Each company reports earnings 1 to 40 days from
now, and reported four times before. Outside the S&P list there are Shopify
(SHOP), an ETF (SPY, which has no market cap) and NEWC, which listed so
recently it has no price history yet.

install() swaps this in for Wikipedia, Yahoo Finance and Claude.
"""

from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import requests
import yfinance as yf

from stocks import claude_reader, earnings, market_data, news

SECTORS = ["Information Technology", "Financials", "Health Care", "Energy", "Industrials"]

COMPANIES = [(a[:3].upper() + "ABCDE"[j], f"{a}{b} Inc.")
             for j, b in enumerate(("ora", "ex", "ium", "ant", "ix"))
             for a in ("Ark", "Bel", "Cor", "Dun", "Elm", "Fal", "Gor", "Hal", "Ivo", "Jun", "Kel")]
NAMES = dict(COMPANIES)
SECTOR = {t: SECTORS[i % 5] for i, (t, _) in enumerate(COMPANIES)}
QUOTES = {t: {"symbol": t, "regularMarketPrice": 100.0 + i,
              "regularMarketPreviousClose": (100.0 + i) / (1.09 if t == "ARKA" else 1 + (i % 7 - 3) / 1000),
              "marketCap": 5e12 * 0.93 ** i}
          for i, (t, _) in enumerate(COMPANIES)}
TOP_50 = [t for t, _ in COMPANIES[:50]]

# Stocks only a watchlist brings in, as yf.Ticker(...).info gives them
WATCH_ONLY = {
    "SHOP": {"regularMarketPrice": 160.0, "regularMarketPreviousClose": 158.0, "quoteType": "EQUITY",
             "longName": "Shopify Inc.", "sector": "Technology", "marketCap": 2.1e11},
    "SPY": {"regularMarketPrice": 700.0, "regularMarketPreviousClose": 698.0, "quoteType": "ETF",
            "longName": "SPDR S&P 500 ETF Trust"},
    "NEWC": {"regularMarketPrice": 21.0, "regularMarketPreviousClose": 20.0, "quoteType": "EQUITY",
             "longName": "Newco Inc.", "sector": "Industrials", "marketCap": 3e9},
}
NO_HISTORY = {"NEWC"}
_YAHOO_NAMES = {sp: yahoo for yahoo, sp in market_data.YAHOO_SECTORS.items()}


def wikipedia_page() -> str:
    """The S&P 500 table, as Wikipedia's page has it."""
    rows = "".join(f"<tr><td>{t}</td><td>{name}</td><td>{SECTOR[t]}</td></tr>" for t, name in COMPANIES)
    return (f'<table id="constituents"><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>'
            f"{rows}</table>")


def info(ticker: str) -> dict:
    """yf.Ticker(ticker).info: empty for a ticker Yahoo doesn't know."""
    if ticker in WATCH_ONLY:
        return WATCH_ONLY[ticker]
    if ticker in QUOTES:
        q = QUOTES[ticker]
        return {"regularMarketPrice": q["regularMarketPrice"], "quoteType": "EQUITY",
                "regularMarketPreviousClose": q["regularMarketPreviousClose"], "longName": NAMES[ticker],
                "sector": _YAHOO_NAMES.get(SECTOR[ticker], SECTOR[ticker]), "marketCap": q["marketCap"]}
    return {}


def trading_days() -> pd.DatetimeIndex:
    """A year of sessions, up to the last one before today."""
    return pd.bdate_range(end=pd.Timestamp.today().normalize() - pd.offsets.BDay(1), periods=260)


def closes(tickers) -> pd.DataFrame:
    """Daily closes, as yf.download gives them: a random walk ending at
    yesterday's close."""
    days = trading_days()
    out = {}
    for t in tickers:
        quote = QUOTES.get(t) or WATCH_ONLY.get(t)
        if quote is None or t in NO_HISTORY:
            continue
        rng = np.random.default_rng(sum(map(ord, t)))
        walk = np.cumprod(1 + rng.normal(0, 0.015, len(days)))
        out[t] = walk / walk[-1] * quote["regularMarketPreviousClose"]
    return pd.DataFrame(out, index=days)


def headlines(ticker: str, *args, **kwargs) -> list[news.Article]:
    """news.fetch_news: the latest headlines for a ticker, newest first."""
    now = pd.Timestamp.now(tz="UTC")
    stories = {
        "ARKA": [("Arkora Shares Jump 9% as Investors Cheer", 1),
                 ("Arkora wins $5 billion Pentagon contract", 3)],
        "BELA": [("Belora CEO resigns amid fraud probe", 2)],
        "CORA": [("Corora cuts full-year outlook", 26)],
        "DUNA": [("Five stocks to watch this week", 5)],
    }.get(ticker, [])
    return [news.Article(f"{ticker}-{n}", title, "Wire", f"https://example.com/{ticker}/{n}",
                         now - pd.Timedelta(hours=hours), (ticker,))
            for n, (title, hours) in enumerate(stories)]


def report_dates(ticker: str) -> tuple[bool, pd.DataFrame]:
    """earnings._fetch: the next report i % 40 + 1 days from now at 7 AM, where
    i is the company's place by size, and four past reports at 4 PM."""
    if ticker == "SPY":
        return True, pd.DataFrame()                           # funds don't report
    i = next((n for n, (t, _) in enumerate(COMPANIES) if t == ticker), 7)
    upcoming = pd.Timestamp.now(tz=news.NEW_YORK).normalize() + pd.Timedelta(days=i % 40 + 1, hours=7)
    past = [upcoming.normalize() - pd.Timedelta(days=91 * k, hours=-16) for k in (4, 3, 2, 1)]
    return True, pd.DataFrame({"EPS Estimate": [1.0] * 5, "Reported EPS": [1.1] * 4 + [None]},
                              index=pd.DatetimeIndex([*past, upcoming]))


def install(monkeypatch) -> None:
    """Swap every outside source for the made-up market, and leave Claude out."""
    monkeypatch.setattr(requests, "get", lambda *a, **k: NS(text=wikipedia_page()))
    monkeypatch.setattr(yf, "screen", lambda *a, **k: {"quotes": list(QUOTES.values())})
    monkeypatch.setattr(yf, "download", lambda tickers, **k: pd.concat({"Close": closes(tickers)}, axis=1))
    monkeypatch.setattr(yf, "Ticker", lambda t: NS(info=info(t)))
    monkeypatch.setattr(news, "fetch_news", headlines)
    monkeypatch.setattr(claude_reader, "claude_client", lambda: None)
    monkeypatch.setattr(earnings, "_fetch", report_dates)
