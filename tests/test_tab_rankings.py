"""tabs/rankings.py: the Rankings tab, on the made-up market."""

import pytest

import fake_market
from helpers import App
from stocks import storage
from tabs import rankings


def test_the_top_50_by_market_cap(market):
    app = App()
    app.run()
    ranked = app.table("30-day trend")
    assert list(ranked.columns) == rankings.COLUMNS
    assert list(ranked["Ticker"]) == fake_market.TOP_50 and list(ranked["Rank"]) == list(range(1, 51))
    assert ranked["Market Cap"].is_monotonic_decreasing
    assert ranked.set_index("Ticker").loc["ARKA", "Day %"] == pytest.approx(9.0)
    assert ranked["30-day trend"].map(len).eq(30).all()


def test_watchlist_stocks_are_starred(market):
    storage.save_settings(watchlist=["SHOP", "ARKA"])
    app = App()
    app.run()
    ranked = app.table("30-day trend")
    assert list(ranked.columns[:2]) == ["Rank", "★"]
    assert ranked["Ticker"].iloc[-1] == "SHOP" and ranked["Rank"].isna().sum() == 1   # outside the top 50: no rank
    assert set(ranked.loc[ranked["★"] == "★", "Ticker"]) == {"ARKA", "SHOP"}
