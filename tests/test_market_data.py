"""stocks/market_data.py: the top 50, the watchlist and their prices, on the
made-up market."""

import time
from types import SimpleNamespace as NS

import pandas as pd
import pytest
import requests
import streamlit as st
import yfinance as yf

import fake_market
from helpers import article
from stocks import market_data
from stocks.news import Event, Reading


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """The app waits a few seconds between tries when a source doesn't answer.
    The tests don't."""
    monkeypatch.setattr(market_data, "time", NS(sleep=lambda seconds: None, time=time.time))


def offline(*args, **kwargs):
    raise ConnectionError("offline")


def test_constituents(market):
    members = market_data.load_constituents()
    assert list(members.columns) == ["Ticker", "Company", "Sector"] and len(members) == 55
    assert members.iloc[0].to_dict() == {"Ticker": "ARKA", "Company": "Arkora Inc.",
                                         "Sector": "Information Technology"}


def test_constituents_use_yahoos_tickers(monkeypatch):
    page = ('<table id="constituents"><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th>'
            "<th>Founded</th></tr><tr><td>BRK.B</td><td>Berkshire Hathaway</td><td>Financials</td>"
            "<td>1839</td></tr></table>")
    monkeypatch.setattr(requests, "get", lambda *a, **k: NS(text=page))
    assert market_data.load_constituents().to_dict("records") == [
        {"Ticker": "BRK-B", "Company": "Berkshire Hathaway", "Sector": "Financials"}]


def test_top_50(market, data_dir):
    top, warning = market_data.top_by_market_cap()
    assert warning is None and list(top["Ticker"]) == fake_market.TOP_50     # largest first
    assert (data_dir / "last_good.csv").exists()


def test_two_share_classes_count_once(monkeypatch):
    page = ('<table id="constituents"><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>'
            "<tr><td>GOOGL</td><td>Alphabet Inc. (Class A)</td><td>Communication Services</td></tr>"
            "<tr><td>GOOG</td><td>Alphabet Inc. (Class C)</td><td>Communication Services</td></tr>"
            "<tr><td>AAPL</td><td>Apple Inc.</td><td>Information Technology</td></tr></table>")
    quotes = [{"symbol": t, "regularMarketPrice": 100.0, "regularMarketPreviousClose": 99.0, "marketCap": cap}
              for t, cap in (("GOOGL", 4.01e12), ("GOOG", 4e12), ("AAPL", 3e12))]
    monkeypatch.setattr(requests, "get", lambda *a, **k: NS(text=page))
    monkeypatch.setattr(yf, "screen", lambda *a, **k: {"quotes": quotes})
    top, _ = market_data.top_by_market_cap()
    assert list(top["Ticker"]) == ["GOOGL", "AAPL"]
    assert list(top["Company"]) == ["Alphabet Inc.", "Apple Inc."]


def test_the_last_list_stands_in_when_yahoo_is_down(market, monkeypatch):
    market_data.top_by_market_cap()                                     # saves the list
    tries = []
    monkeypatch.setattr(yf, "screen", lambda *a, **k: tries.append(1) or offline())
    market_data.refresh()
    top, warning = market_data.top_by_market_cap()
    assert list(top["Ticker"]) == fake_market.TOP_50 and len(tries) == 3
    assert "didn't respond" in warning and "ConnectionError: offline" in warning


def test_no_market_data_at_all(market, monkeypatch):
    monkeypatch.setattr(yf, "screen", offline)
    with pytest.raises(RuntimeError, match=r"didn't respond after 3 tries.*offline"):
        market_data.top_by_market_cap()


def test_watchlist_quotes(market):
    quotes = market_data.watchlist_quotes(("SHOP", "SPY", "ZZZZ")).set_index("Ticker")
    assert list(quotes.index) == ["SHOP", "SPY"]                          # Yahoo doesn't know ZZZZ
    assert quotes.loc["SHOP", "Company"] == "Shopify Inc."
    assert quotes.loc["SHOP", "Sector"] == "Information Technology"      # Yahoo's sector, in the S&P's words
    assert quotes.loc["SPY", "Sector"] == "Fund" and pd.isna(quotes.loc["SPY", "Market Cap"])


def test_a_failed_lookup_is_left_out(market, monkeypatch):
    monkeypatch.setattr(yf, "Ticker", lambda t: offline() if t == "BOOM" else NS(info=fake_market.info(t)))
    assert list(market_data.watchlist_quotes(("BOOM", "SHOP"))["Ticker"]) == ["SHOP"]


def test_build_table(market):
    data, hist, warning = market_data.build_table(("SHOP", "ARKA", "SPY", "KELE"))
    assert warning is None
    # The top 50, then the watchlist stocks outside it, with no rank
    assert list(data["Ticker"]) == [*fake_market.TOP_50, "SHOP", "SPY", "KELE"]
    assert list(data["Rank"][:50]) == list(range(1, 51)) and data["Rank"][50:].isna().all()
    assert list(data["Top 50"]) == [True] * 50 + [False] * 3
    assert list(data.loc[data["Watchlist"], "Ticker"]) == ["ARKA", "SHOP", "SPY", "KELE"]
    arka, closes = data.set_index("Ticker").loc["ARKA"], hist["ARKA"]
    assert arka["Day %"] == pytest.approx(9.0)
    assert arka["1Y %"] == pytest.approx((closes.iloc[-1] / closes.iloc[0] - 1) * 100)
    assert arka["30-day trend"] == list(closes.tail(30).round(2))


def test_a_stock_with_no_history_yet(market):
    data, hist, _ = market_data.build_table(("NEWC",))
    newco = data.set_index("Ticker").loc["NEWC"]
    assert "NEWC" not in hist and newco["30-day trend"] == [] and pd.isna(newco["1Y %"])


def test_pct_since():
    closes = pd.Series([100.0, 110.0, 121.0], index=pd.bdate_range("2026-12-14", periods=3))
    assert market_data.pct_since(closes, "2026-12-15") == pytest.approx(10.0)
    assert market_data.pct_since(closes, "2026-12-01") == pytest.approx(21.0)
    assert market_data.pct_since(closes, "2026-12-17") is None           # no close since


def test_market(market):
    data, hist, _ = market_data.build_table(("SHOP",))
    m = market_data.Market(data, hist, scale=0.5)
    assert "SHOP" in m.prices and "SHOP" not in m.caps                   # moves are measured against the top 50
    assert m.names["SHOP"] == "Shopify Inc." and len(m.stocks) == 51
    assert set(m.stocks[0]) == {"Ticker", "Company", "Sector", "Market Cap"}
    when = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=3)
    reading = Reading([Event("deal", "contract", 1, 3, "why", [article("Arkora wins deal", when)])])
    assert m.outlook("ARKA", reading).expected == pytest.approx(
        0.5 * m.outlook("ARKA", reading, scale=1.0).expected)           # scaled by the track record


def test_refresh_asks_again(market, monkeypatch):
    calls = []
    monkeypatch.setattr(yf, "screen", lambda *a, **k: calls.append(1) or {"quotes": list(fake_market.QUOTES.values())})
    market_data.largest_us_stocks()
    market_data.largest_us_stocks()
    assert len(calls) == 1                                               # kept for a minute
    market_data.refresh()
    market_data.largest_us_stocks()
    assert len(calls) == 2


@pytest.fixture
def downloads(market, monkeypatch):
    """Which tickers each price download asked for."""
    asked = []
    real = yf.download
    monkeypatch.setattr(yf, "download", lambda tickers, **k: asked.append(sorted(tickers)) or real(tickers, **k))
    return asked


def restart() -> None:
    """Forget what's cached in memory, as a restart of the app does."""
    st.cache_data.clear()


def test_prices_are_saved_for_the_next_run(downloads, data_dir):
    first = market_data.price_history(("ARKA", "BELA"))
    restart()
    again = market_data.price_history(("ARKA", "BELA", "CORA"))
    assert downloads == [["ARKA", "BELA"], ["CORA"]]                      # only the new stock
    pd.testing.assert_frame_equal(again[["ARKA", "BELA"]], first)


def test_saved_prices_go_stale(downloads, monkeypatch):
    market_data.price_history(("ARKA",))
    restart()
    later = time.time() + market_data.HISTORY_MINUTES * 60 + 1
    monkeypatch.setattr(market_data, "time", NS(sleep=lambda s: None, time=lambda: later))
    market_data.price_history(("ARKA",))
    assert downloads == [["ARKA"], ["ARKA"]]


def test_refresh_downloads_the_prices_again(downloads):
    market_data.price_history(("ARKA",))
    time.sleep(0.01)
    market_data.refresh()
    market_data.price_history(("ARKA",))
    assert downloads == [["ARKA"], ["ARKA"]]


def test_saved_prices_stand_in_when_yahoo_is_down(market, monkeypatch):
    saved = market_data.price_history(("ARKA", "BELA"))
    market_data.refresh()
    monkeypatch.setattr(yf, "download", offline)
    pd.testing.assert_frame_equal(market_data.price_history(("ARKA", "BELA")), saved)


@pytest.mark.parametrize("wikipedia, shown", [
    ("Home Depot (The)", "Home Depot"), ("Lilly (Eli)", "Eli Lilly"),
    ("Schwab (Charles) Corp", "Charles Schwab Corp"), ("Apple Inc.", "Apple Inc."),
    ("Alphabet Inc. (Class A)", "Alphabet Inc. (Class A)"),     # share classes are handled later
])
def test_names_read_naturally(wikipedia, shown):
    assert market_data.tidy_name(wikipedia) == shown
