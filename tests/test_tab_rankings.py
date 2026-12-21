"""tabs/rankings.py: the Rankings tab, on the made-up market."""

import pandas as pd
import pytest

import fake_market
from helpers import App
from stocks import storage
from tabs import rankings, shared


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


def test_how_the_numbers_read():
    table = pd.DataFrame({"Price": [1302.349, 8.5], "Market Cap": [4.5e12, 2.3e11],
                          "Sector": ["Information Technology", "Energy"],
                          "Day %": [1.234, -0.5], "1M %": [0.0, float("nan")],
                          "YTD %": [3.0, -3.0], "1Y %": [1.0, 1.0]})
    page = rankings.styled(table, dark=False).to_html()
    for text in ["$1,302.35", "$8.50", "$4.50T", "$230B", "+1.23%", "−0.50%", "+0.0%", "—", ">Tech<", ">Energy<"]:
        assert text in page
    assert f"color: {shared.UP_TEXT}" in page and f"color: {shared.DOWN_TEXT}" in page
    assert f"color: {shared.UP_DARK}" in rankings.styled(table, dark=True).to_html()
