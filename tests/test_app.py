"""app.py: the page around the tabs, on the made-up market: the summary row,
the sidebar's controls, and what happens when the market data doesn't load."""

import json
import time
from types import SimpleNamespace as NS

import pytest
import yfinance as yf

import fake_market
from helpers import DETAIL, EARNINGS, MAP, MOVING, NEWS, RANKINGS, RECORD, App, FakeClaude
from stocks import claude_reader, market_data, storage
from stocks import track_record as tr
from tabs.shared import fmt_cap


def offline(*args, **kwargs):
    raise ConnectionError("offline")


@pytest.fixture
def no_waiting(monkeypatch):
    """The app waits a few seconds between tries when Yahoo doesn't answer."""
    monkeypatch.setattr(market_data, "time", NS(sleep=lambda seconds: None, time=time.time))


def header(at) -> str:
    """The header and the summary strip under it, as HTML."""
    return next(h.proto.body for h in at.get("html") if "sev-head" in h.proto.body)


def refresh(at) -> None:
    next(b for b in at.sidebar.button if b.label == "Refresh").click()


def test_the_page(market):
    app = App()
    at = app.run()
    top_of_page = header(at)
    assert "Sev Stocks" in top_of_page and ("Market open" in top_of_page or "Market closed" in top_of_page)
    assert [t.label for t in at.tabs] == [RANKINGS, MAP, DETAIL, NEWS, MOVING, EARNINGS, RECORD]
    top = [fake_market.QUOTES[t] for t in fake_market.TOP_50]
    moves = [q["regularMarketPrice"] / q["regularMarketPreviousClose"] - 1 for q in top]
    assert fmt_cap(sum(q["marketCap"] for q in top)) in top_of_page
    assert f"{sum(x > 0 for x in moves)} / {sum(x < 0 for x in moves)}" in top_of_page
    assert "Best · ARKA" in top_of_page and "Weighted by market cap" in top_of_page
    assert "news" not in at.session_state                              # no news read while those tabs are closed
    assert not at.sidebar.segmented_control                            # no Show switch without a watchlist


def test_watchlist(market, data_dir):
    app = App()
    at = app.run()
    at.sidebar.multiselect(key="watchlist").set_value(["shop", "zzzzq", "spy", "SHOP", "arka", "kele"])
    app.run()
    watch = ["SHOP", "SPY", "ARKA", "KELE"]                            # tidied, without the one Yahoo doesn't know
    assert at.session_state["watchlist"] == watch
    assert any("ZZZZQ" in w.value for w in at.sidebar.warning)
    assert json.loads((data_dir / "settings.json").read_text())["watchlist"] == watch

    ranked = app.table("30-day trend")
    assert len(ranked) == 53 and list(ranked["Ticker"][-3:]) == ["SHOP", "SPY", "KELE"]
    assert ranked["Rank"][-3:].isna().all()
    rows = ranked.set_index("Ticker")
    assert rows.loc["SHOP", "Sector"] == "Information Technology"     # Yahoo's sector, in the S&P's words
    assert rows.loc["SPY", "Sector"] == "Fund"

    at.sidebar.segmented_control(key="show").set_value("Watchlist")
    app.run()
    assert list(app.table("30-day trend")["Ticker"]) == ["ARKA", "SHOP", "SPY", "KELE"]

    again = App()                                                      # a new visit
    again.run()
    assert again.at.session_state["watchlist"] == watch


def test_a_fund_alone(market):
    storage.save_settings(watchlist=["SPY"])
    app = App()
    at = app.run()
    at.sidebar.segmented_control(key="show").set_value("Watchlist")
    app.run()
    top_of_page = header(at)                                           # no market cap to weight the move by
    assert ">—</b>" in top_of_page and "Average of these stocks" in top_of_page


def test_sector_filter(market):
    app = App()
    at = app.run(NEWS)

    def sectors():
        return next(m for m in at.sidebar.multiselect if m.label == "Sectors")

    sectors().set_value(["Energy"])                                    # no news in Energy
    app.run(NEWS)
    assert set(app.table("30-day trend")["Sector"]) == {"Energy"}
    assert app.table("Expected")["Expected"].isna().all()
    sectors().set_value([])                                            # nothing picked shows everything
    app.run(NEWS)
    assert len(app.table("30-day trend")) == 50


def test_auto_refresh_reads_the_news_in_the_background(market):
    app = App()
    at = app.run()
    at.sidebar.toggle[0].set_value(True)
    app.run()
    assert at.session_state["news"]["time"] is not None
    assert any("BELA" in t.value for t in at.toast)
    assert tr.entries()


def test_refresh_asks_yahoo_again(market, monkeypatch):
    calls = []
    monkeypatch.setattr(yf, "screen", lambda *a, **k: calls.append(1) or {"quotes": list(fake_market.QUOTES.values())})
    app = App()
    at = app.run()
    app.run()
    assert len(calls) == 1                                             # quotes are kept for a minute
    refresh(at)
    app.run()
    assert len(calls) == 2


def test_the_last_prices_stand_in_when_yahoo_is_down(market, monkeypatch, no_waiting):
    app = App()
    at = app.run()                                                     # saves the list
    monkeypatch.setattr(yf, "screen", offline)
    refresh(at)
    app.run()
    assert any("didn't respond, so prices from" in w.value for w in at.warning)
    assert len(app.table("30-day trend")) == 50


def test_no_market_data(market, monkeypatch, no_waiting):
    monkeypatch.setattr(yf, "screen", offline)
    app = App()
    at = app.run()
    assert at.error[0].value.startswith("Couldn't load market data.")
    assert not at.tabs and not at.metric


def test_the_demo_keeps_settings_to_each_visit(market, data_dir, monkeypatch):
    monkeypatch.setenv("SEV_STOCKS_DEMO", "1")
    app = App()
    at = app.run()
    at.sidebar.multiselect(key="watchlist").set_value(["SHOP"])
    app.run()
    assert at.session_state["watchlist"] == ["SHOP"]
    assert not (data_dir / storage.SETTINGS).exists()                 # nothing saved for the next visitor
    assert "Demo: your watchlist lasts for this visit" in next(
        h.proto.body for h in at.get("html") if "sev-foot" in h.proto.body)

    other = App()                                                      # another visitor
    other.run()
    assert other.at.session_state["watchlist"] == []


def test_the_demo_never_uses_claude(market, monkeypatch):
    monkeypatch.setenv("SEV_STOCKS_DEMO", "1")
    monkeypatch.setattr(claude_reader, "claude_client", lambda: FakeClaude(AssertionError("not in the demo")))
    app = App()
    at = app.run(NEWS)
    assert any(c.value.startswith("This demo reads headlines by keyword") for c in at.caption)
    assert not any(s.key == "model" for s in at.selectbox)            # no model to pick
