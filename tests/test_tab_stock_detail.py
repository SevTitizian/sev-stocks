"""tabs/stock_detail.py: the Stock detail tab, on the made-up market."""

import pandas as pd

from helpers import App
from stocks import storage


def price_days(app: App) -> pd.DatetimeIndex:
    """The days on the price line (the chart with the shaded area under it)."""
    line = next(t for c in app.charts() for t in c["data"] if t.get("fill") == "tozeroy")
    return pd.DatetimeIndex(line["x"])


def test_the_largest_stock_first(market):
    app = App()
    at = app.run()
    assert at.selectbox(key="detail_pick").value == "ARKA · Arkora Inc."
    m = app.metrics()
    assert (m["Price"], m["Market cap"], m["Rank"]) == ("$100.00", "$5.00T", "#1 of 50")
    assert "6M change" in m
    days = price_days(app)
    assert pd.Timedelta(days=178) <= days[-1] - days[0] <= pd.Timedelta(days=185)


def test_another_range(market):
    app = App()
    at = app.run()
    at.segmented_control(key="detail_range").set_value("1M")
    app.run()
    assert "1M change" in app.metrics()
    days = price_days(app)
    assert pd.Timedelta(days=25) <= days[-1] - days[0] <= pd.Timedelta(days=31)


def test_a_watchlist_stock(market):
    storage.save_settings(watchlist=["SHOP"])
    app = App()
    at = app.run()
    at.selectbox(key="detail_pick").set_value("SHOP · Shopify Inc.")
    app.run()
    assert app.metrics()["Rank"] == "Not in the top 50"


def test_a_stock_with_no_history_yet(market):
    storage.save_settings(watchlist=["NEWC"])
    app = App()
    at = app.run()
    at.selectbox(key="detail_pick").set_value("NEWC · Newco Inc.")
    app.run()
    assert any(c.value == "No price history for NEWC yet." for c in at.caption)
