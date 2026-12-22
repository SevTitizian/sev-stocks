"""The stocks on the dashboard and their prices.

The 50 largest S&P 500 members by market cap come from one Yahoo Finance
screener request (the 250 largest US stocks), matched against Wikipedia's
S&P 500 list. Watchlist stocks outside the top 50 take a request each. If
Yahoo doesn't respond, the last list that loaded is shown instead. Results
are kept in Streamlit's cache, so a rerun of the page doesn't ask again.
"""

from __future__ import annotations

import io
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

import pandas as pd
import requests
import streamlit as st
import yfinance as yf
from yfinance import EquityQuery

from stocks import estimates, storage
from stocks.news import NEW_YORK

TOP_N = 50
WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
LAST_GOOD = "last_good.csv"
HISTORY = "price_history.pkl"
HISTORY_MINUTES = 15   # how long saved closes count as current
_refreshed_at = 0.0    # when Refresh was last pressed
# Yahoo's sector names in the S&P's terms, for watchlist stocks outside the S&P list
YAHOO_SECTORS = {"Technology": "Information Technology", "Healthcare": "Health Care",
                 "Financial Services": "Financials", "Consumer Cyclical": "Consumer Discretionary",
                 "Consumer Defensive": "Consumer Staples", "Basic Materials": "Materials"}


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def load_constituents() -> pd.DataFrame:
    """Current S&P 500 members with name and sector."""
    html = requests.get(
        WIKI_URL, headers={"User-Agent": "Mozilla/5.0 sev-stocks"}, timeout=20
    ).text
    table = pd.read_html(io.StringIO(html), attrs={"id": "constituents"})[0]
    table = table.rename(
        columns={"Symbol": "Ticker", "Security": "Company", "GICS Sector": "Sector"}
    )[["Ticker", "Company", "Sector"]]
    # Yahoo uses BRK-B where Wikipedia uses BRK.B
    table["Ticker"] = table["Ticker"].str.replace(".", "-", regex=False)
    table["Company"] = table["Company"].map(tidy_name)
    return table


def tidy_name(name: str) -> str:
    """Wikipedia files some names the way an index would: "Home Depot (The)",
    "Lilly (Eli)" and "Schwab (Charles) Corp" read better as "Home Depot",
    "Eli Lilly" and "Charles Schwab Corp"."""
    name = re.sub(r"\s*\(The\)$", "", name)
    return re.sub(r"^(\w+) \(([A-Z][\w.]*)\)", r"\2 \1", name)


@st.cache_data(ttl=60, show_spinner=False)
def largest_us_stocks() -> pd.DataFrame:
    """The 250 largest US-listed stocks by market cap, with live quotes.

    One screener request covers every stock, which keeps us well under
    Yahoo's rate limit (a request per ticker gets throttled)."""
    query = EquityQuery("and", [
        EquityQuery("eq", ["region", "us"]),
        EquityQuery("gt", ["intradaymarketcap", 2e10]),
    ])
    quotes = yf.screen(query, size=250, sortField="intradaymarketcap", sortAsc=False)["quotes"]
    return pd.DataFrame([{
        "Ticker": q["symbol"],
        "Price": q.get("regularMarketPrice"),
        "Prev Close": q.get("regularMarketPreviousClose"),
        "Market Cap": q.get("marketCap"),
    } for q in quotes]).dropna()


@st.cache_data(ttl=60, show_spinner=False)
def watchlist_quotes(tickers: tuple[str, ...]) -> pd.DataFrame:
    """Name, sector and live quote for each ticker; tickers Yahoo doesn't know
    are left out. This takes a request per ticker, so it's only for the
    watchlist, not the whole market."""
    def quote(ticker: str) -> dict | None:
        try:
            info = yf.Ticker(ticker).info
        except Exception:
            return None
        price = info.get("regularMarketPrice") or info.get("currentPrice")
        if not price:
            return None
        sector = info.get("sector") or ("Fund" if info.get("quoteType") in ("ETF", "MUTUALFUND")
                                        else "Other")
        return {
            "Ticker": ticker, "Company": info.get("longName") or info.get("shortName") or ticker,
            "Sector": YAHOO_SECTORS.get(sector, sector), "Price": price,
            "Prev Close": info.get("regularMarketPreviousClose") or info.get("previousClose") or price,
            "Market Cap": info.get("marketCap") or float("nan"),   # funds have none
        }

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = [row for row in pool.map(quote, tickers) if row]
    return pd.DataFrame(rows, columns=["Ticker", "Company", "Sector", "Price", "Prev Close",
                                       "Market Cap"])


def top_by_market_cap() -> tuple[pd.DataFrame, str | None]:
    """The 50 largest S&P 500 members. If Yahoo can't be reached, falls back
    to the last successful result and returns a warning saying so."""
    error = None
    for attempt in range(3):
        try:
            ranked = load_constituents().merge(largest_us_stocks(), on="Ticker")
            break
        except Exception as e:
            # Yahoo and Wikipedia sometimes refuse a request for a few seconds
            error = f"{type(e).__name__}: {e}"
            time.sleep(2 * (attempt + 1))
    else:
        if not storage.path(LAST_GOOD).exists():
            raise RuntimeError(
                "The market data sources didn't respond after 3 tries. Check your "
                f"internet connection, wait a minute, then press Refresh. ({error})"
            )
        when = datetime.fromtimestamp(storage.path(LAST_GOOD).stat().st_mtime)
        return pd.read_csv(storage.path(LAST_GOOD)), (
            f"The market data sources didn't respond, so prices from "
            f"{when:%b %d at %I:%M %p} are shown. Press Refresh to try again. ({error})"
        )

    ranked = ranked.sort_values("Market Cap", ascending=False)
    # Companies with two share classes (GOOGL/GOOG, FOXA/FOX, NWSA/NWS) report the
    # whole company's market cap on each; keep one so nothing is counted twice
    company = ranked["Company"].str.replace(r"\s*\(Class [A-Z]\)", "", regex=True)
    ranked = ranked[~company.duplicated()].assign(Company=company).head(TOP_N)
    storage.write_text(storage.path(LAST_GOOD), ranked.to_csv(index=False))
    return ranked, None


def _download(tickers: list[str]) -> pd.DataFrame:
    closes = yf.download(tickers, period="1y", interval="1d", auto_adjust=True, progress=False)["Close"]
    if isinstance(closes, pd.Series):                    # one ticker
        closes = closes.to_frame(tickers[0])
    # Drop today's empty bar while the market is open, and tickers Yahoo had nothing for
    return closes.dropna(how="all").dropna(axis=1, how="all")


@st.cache_data(ttl=HISTORY_MINUTES * 60, show_spinner=False)
def price_history(tickers: tuple[str, ...]) -> pd.DataFrame:
    """One year of daily closes, one column per ticker.

    The closes are saved in price_history.pkl with when each stock's were
    downloaded. A stock downloaded in the last 15 minutes (and since the last
    Refresh) isn't downloaded again, so restarting the app is quicker. If
    Yahoo doesn't answer, the saved closes stand in, however old."""
    saved = storage.load_frames(HISTORY)
    if not (isinstance(saved, dict) and isinstance(saved.get("closes"), pd.DataFrame)):
        saved = {"closes": pd.DataFrame(), "fetched": {}}
    closes, fetched = saved["closes"], saved["fetched"]
    now = time.time()
    current = max(now - HISTORY_MINUTES * 60, _refreshed_at)
    wanted = [t for t in tickers if t not in closes or fetched.get(t, 0) < current]
    if wanted:
        try:
            new = _download(wanted)
        except Exception:
            new = pd.DataFrame()
        if not new.empty:
            closes = closes.drop(columns=new.columns, errors="ignore").join(new, how="outer") \
                if not closes.empty else new
            fetched = fetched | dict.fromkeys(new.columns, now)
            # Forget stocks not asked for in a month, and closes over a year and a bit old
            fetched = {t: when for t, when in fetched.items() if now - when < 30 * 86400}
            closes = closes[[t for t in closes if t in fetched]]
            closes = closes[closes.index >= closes.index.max() - pd.Timedelta(days=400)]
            try:
                storage.save_frames(HISTORY, {"closes": closes, "fetched": fetched})
            except OSError:
                pass
    return closes[[t for t in tickers if t in closes]].dropna(how="all")


def pct_since(closes: pd.Series, start) -> float | None:
    window = closes[closes.index >= pd.Timestamp(start)].dropna()
    if window.empty:
        return None
    return (closes.dropna().iloc[-1] / window.iloc[0] - 1) * 100


def build_table(watch: tuple[str, ...]) -> tuple[pd.DataFrame, pd.DataFrame, str | None]:
    """The top 50 followed by any watchlist stocks outside it, with returns,
    plus a year of daily closes for all of them."""
    df, warning = top_by_market_cap()
    df = df.assign(**{"Top 50": True})
    extra = tuple(t for t in watch if t not in set(df["Ticker"]))
    if extra:
        quotes = watchlist_quotes(extra)
        if not quotes.empty:
            df = pd.concat([df, quotes.assign(**{"Top 50": False})], ignore_index=True)
    df["Watchlist"] = df["Ticker"].isin(watch)
    hist = price_history(tuple(df["Ticker"]))
    df["Day %"] = (df["Price"] / df["Prev Close"] - 1) * 100

    today = pd.Timestamp.now(tz=NEW_YORK).tz_localize(None).normalize()   # the closes are New York days
    year_start = pd.Timestamp(today.year, 1, 1)
    one_month = today - pd.DateOffset(months=1)
    rows = []
    for t in df["Ticker"]:
        s = estimates.closes_of(hist, t)
        rows.append({
            "Ticker": t,
            "1M %": pct_since(s, one_month),
            "YTD %": pct_since(s, year_start),
            "1Y %": pct_since(s, s.index.min()) if not s.empty else None,
            "30-day trend": s.tail(30).round(2).tolist(),
        })
    df = df.merge(pd.DataFrame(rows), on="Ticker")
    # The top 50 come first, in order; watchlist stocks outside it get no rank
    df.insert(0, "Rank", pd.array([i + 1 if top else None for i, top in enumerate(df["Top 50"])],
                                  dtype="Int64"))
    return df, hist, warning


@dataclass
class Market:
    """The stocks on the page and their prices, in the shape the news tabs use."""
    data: pd.DataFrame          # the top 50 and the watchlist
    hist: pd.DataFrame          # daily closes, one column per ticker
    # Multiplier for the news estimates, from the track record: one number, or
    # one for each kind of news (track_record.scale_factors)
    scale: float | dict[str, float] = 1.0

    def __post_init__(self):
        self.prices = self.data.set_index("Ticker")["Price"]
        # "Moved since the news" is measured against the top 50 only
        self.caps = self.data[self.data["Top 50"]].set_index("Ticker")["Market Cap"]
        self.names = dict(zip(self.data["Ticker"], self.data["Company"]))
        self.stocks = self.data[["Ticker", "Company", "Sector", "Market Cap"]].to_dict("records")

    def outlook(self, ticker: str, reading, scale: float | dict[str, float] | None = None):
        return estimates.outlook(reading, ticker, self.hist, self.prices, self.caps,
                                 self.names[ticker], self.scale if scale is None else scale)


def refresh() -> None:
    """Forget the cached quotes and prices, so the next load fetches them again."""
    largest_us_stocks.clear()
    price_history.clear()
    watchlist_quotes.clear()
    global _refreshed_at
    _refreshed_at = time.time()                          # the saved closes count as old now
