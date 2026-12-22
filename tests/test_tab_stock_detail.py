"""tabs/stock_detail.py: the Stock detail tab, on the made-up market."""

import re

import pandas as pd

from helpers import DETAIL, App, values
from stocks import news, storage
from tabs.shared import ny_day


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


def traces(app: App) -> dict[str, dict]:
    """The traces of the main chart, by name."""
    chart = next(c for c in app.charts() if any(t.get("fill") == "tozeroy" or t.get("name") == "Top 50"
                                                for t in c["data"]))
    return {t.get("name"): t for t in chart["data"]}


def test_the_numbers_for_the_year(market):
    app = App()
    at = app.run(DETAIL)
    [strip] = [h.proto.body for h in at.get("html") if "class=\"sev-strip sev-facts\"" in h.proto.body]
    facts = dict(re.findall(r"<span>(.*?)</span><b>(.*?)</b>", strip))
    assert re.fullmatch(r"\$[\d,]+ – \$[\d,]+", facts["52-week range"])
    assert facts["From its high"].startswith(("−", "+0"))
    assert facts["Typical day"].startswith("±")
    assert facts["Next report"] == ny_day(pd.Timestamp.now(tz=news.NEW_YORK).normalize() + pd.Timedelta(days=1))


def test_the_news_and_reports_on_the_chart(market):
    app = App()
    app.run(DETAIL)                                         # ARKA won a Pentagon contract
    t = traces(app)
    assert "Pentagon contract" in t["Good news"]["text"][0]
    assert len(t["Earnings report"]["x"]) >= 1               # its reports in the last six months
    assert r"Arkora wins \$5 billion Pentagon contract" in app.text()     # $ escaped for markdown
    assert "Latest headlines (2)" in [e.label for e in app.at.expander]


def test_comparing_with_its_sector_and_the_top_50(market):
    app = App()
    at = app.run(DETAIL)
    at.segmented_control(key="detail_view").set_value("Compare")
    app.run(DETAIL)
    t = traces(app)
    assert set(t) == {"ARKA", "Rest of Information Technology (9)", "Top 50"}
    assert all(t[name]["y"] and abs(_first(t[name]["y"])) < 1e-9 for name in t)   # all start at 0%
    assert "weighted by market cap" in app.text()


def test_a_stock_with_no_news(market):
    app = App()
    at = app.run(DETAIL)
    at.selectbox(key="detail_pick").set_value("ELMA · Elmora Inc.")
    app.run(DETAIL)
    assert "No headlines in the last two weeks." in app.text()
    assert "Good news" not in traces(app)


def _first(y):
    """The first number of a Plotly array, which may come base64-encoded."""
    return values(y)[0]


def test_a_fall_today_points_down(market):
    app = App()
    at = app.run(DETAIL)
    at.selectbox(key="detail_pick").set_value("BELA · Belora Inc.")        # down a little today
    app.run(DETAIL)
    [price] = [m for m in at.metric if m.label == "Price"]
    assert price.delta.startswith("-")              # a hyphen, which Streamlit reads as a fall
