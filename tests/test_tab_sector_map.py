"""tabs/sector_map.py: the Sector map tab, on the made-up market."""

import pytest

import fake_market
from helpers import App, values
from stocks import storage
from tabs.shared import DOWN, MID_LIGHT, UP


def treemap(app: App) -> dict | None:
    return next((c for c in app.charts() if c["data"][0]["type"] == "treemap"), None)


def root(app: App) -> str:
    """The label of the map's outer box."""
    trace = treemap(app)["data"][0]
    [label] = [label for label, parent in zip(trace["labels"], trace["parents"]) if not parent]
    return label


def test_boxes_by_sector_sized_by_market_cap(market):
    app = App()
    app.run()
    fig = treemap(app)
    trace = fig["data"][0]
    sizes = dict(zip(trace["ids"], values(trace["values"])))
    stocks = {box.rsplit("/", 1)[1]: size for box, size in sizes.items() if box.count("/") == 2}
    assert stocks == pytest.approx({t: fake_market.QUOTES[t]["marketCap"] for t in fake_market.TOP_50})
    assert "Top 50/Information Technology/ARKA" in sizes and root(app) == "Top 50"
    colors = fig["layout"]["coloraxis"]
    assert colors["colorscale"] == [[0, DOWN], [0.5, MID_LIGHT], [1, UP]]       # red, gray, blue
    assert (colors["cmin"], colors["cmax"]) == (-3, 3)


def test_the_map_follows_the_show_switch(market):
    storage.save_settings(watchlist=["SHOP", "SPY"])
    app = App()
    at = app.run()
    assert root(app) == "Top 50 and watchlist"
    boxes = treemap(app)["data"][0]["ids"]
    assert any(b.endswith("/SHOP") for b in boxes)
    assert not any(b.endswith("/SPY") for b in boxes)                         # a fund has no market cap
    at.sidebar.segmented_control(key="show").set_value("Watchlist")
    app.run()
    assert root(app) == "Watchlist"
    at.sidebar.segmented_control(key="show").set_value("Top 50")
    app.run()
    assert root(app) == "Top 50"


def test_no_map_for_funds_alone(market):
    storage.save_settings(watchlist=["SPY"])
    app = App()
    at = app.run()
    at.sidebar.segmented_control(key="show").set_value("Watchlist")
    app.run()
    assert treemap(app) is None
    assert any("no map" in c.value for c in at.caption)


def test_each_sector_today(market):
    app = App()
    app.run()
    bars = next(c for c in app.charts() if c["data"][0]["type"] == "bar"
                and "weighted by market cap" in c["data"][0]["hovertemplate"])["data"][0]
    assert sorted(bars["y"]) == sorted(fake_market.SECTORS)
    moves = values(bars["x"])
    assert moves == sorted(moves)                       # biggest gain at the top (plotted last)
    tech = [t for t in fake_market.TOP_50 if fake_market.SECTOR[t] == "Information Technology"]
    caps = {t: fake_market.QUOTES[t]["marketCap"] for t in tech}
    day = {t: (fake_market.QUOTES[t]["regularMarketPrice"] / fake_market.QUOTES[t]["regularMarketPreviousClose"] - 1)
           * 100 for t in tech}
    expected = sum(day[t] * caps[t] for t in tech) / sum(caps.values())
    assert moves[bars["y"].index("Information Technology")] == pytest.approx(expected)
