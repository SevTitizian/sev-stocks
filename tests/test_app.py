"""The whole app, run headlessly with Streamlit's AppTest.

Most tests run on a made-up market, with no network: fake Wikipedia list,
Yahoo quotes, price history, headlines and earnings dates. test_live_app
runs on real data and is skipped unless asked for:  pytest -m live
"""

import json
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest
import requests
import streamlit as st
import yfinance as yf
from streamlit.testing.v1 import AppTest

import earnings
import news_impact as news
import track_record as tr
from conftest import PROJECT

NEWS, MOVING, EARNINGS, RECORD = "News impact", "Why it's moving", "Earnings", "Track record"
SECTORS = ["Information Technology", "Financials", "Health Care", "Energy", "Industrials"]

# 55 made-up companies, largest first: Arkora (ARKA), Belora (BELA), ... Kelix (KELE)
COMPANIES = [(a[:3].upper() + "ABCDE"[j], f"{a}{b} Inc.")
             for j, b in enumerate(("ora", "ex", "ium", "ant", "ix"))
             for a in ("Ark", "Bel", "Cor", "Dun", "Elm", "Fal", "Gor", "Hal", "Ivo", "Jun", "Kel")]
QUOTES = {t: {"symbol": t, "regularMarketPrice": 100.0 + i,
              "regularMarketPreviousClose": (100.0 + i) / (1.09 if t == "ARKA" else 1 + (i % 7 - 3) / 1000),
              "marketCap": 5e12 * 0.93 ** i}
          for i, (t, _) in enumerate(COMPANIES)}
WATCH_ONLY = {"SHOP": {"regularMarketPrice": 160.0, "regularMarketPreviousClose": 158.0, "quoteType": "EQUITY",
                       "longName": "Shopify Inc.", "sector": "Technology", "marketCap": 2.1e11},
              "SPY": {"regularMarketPrice": 700.0, "regularMarketPreviousClose": 698.0, "quoteType": "ETF",
                      "longName": "SPDR S&P 500 ETF Trust"}}


def trading_days() -> pd.DatetimeIndex:
    """A year of sessions, up to the last one before today."""
    return pd.bdate_range(end=pd.Timestamp.today().normalize() - pd.offsets.BDay(1), periods=260)


def closes(tickers) -> pd.DataFrame:
    days = trading_days()
    out = {}
    for t in tickers:
        if t not in QUOTES and t not in WATCH_ONLY:
            continue
        rng = np.random.default_rng(sum(map(ord, t)))
        walk = np.cumprod(1 + rng.normal(0, 0.015, len(days)))
        quote = QUOTES.get(t) or WATCH_ONLY[t]
        out[t] = walk / walk[-1] * quote["regularMarketPreviousClose"]
    return pd.DataFrame(out, index=days)


def headlines(ticker, *args, **kwargs):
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


def report_dates(ticker):
    if ticker == "SPY":
        return True, pd.DataFrame()                           # funds don't report
    i = next((n for n, (t, _) in enumerate(COMPANIES) if t == ticker), 7)
    upcoming = pd.Timestamp.now(tz=earnings.NEW_YORK).normalize() + pd.Timedelta(days=i % 40 + 1, hours=7)
    past = [upcoming.normalize() - pd.Timedelta(days=91 * k, hours=-16) for k in (4, 3, 2, 1)]
    return True, pd.DataFrame({"EPS Estimate": [1.0] * 5, "Reported EPS": [1.1] * 4 + [None]},
                              index=pd.DatetimeIndex(past + [upcoming]))


@pytest.fixture
def market(monkeypatch):
    """Replace every outside source with the made-up market."""
    rows = "".join(f"<tr><td>{t}</td><td>{name}</td><td>{SECTORS[i % 5]}</td></tr>"
                   for i, (t, name) in enumerate(COMPANIES))
    table = (f'<table id="constituents"><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>'
             f"{rows}</table>")
    monkeypatch.setattr(requests, "get", lambda *a, **k: NS(text=table))
    monkeypatch.setattr(yf, "screen", lambda *a, **k: {"quotes": list(QUOTES.values())})
    monkeypatch.setattr(yf, "download", lambda tickers, **k: pd.concat({"Close": closes(tickers)}, axis=1))
    monkeypatch.setattr(yf, "Ticker", lambda t: NS(info=WATCH_ONLY.get(t, {})))
    monkeypatch.setattr(news, "fetch_news", headlines)
    monkeypatch.setattr(news, "claude_client", lambda: None)
    monkeypatch.setattr(earnings, "_fetch", report_dates)
    monkeypatch.setattr(earnings, "_cache", {})
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()
    st.cache_resource.clear()


class App:
    """The app in one browser session."""

    def __init__(self):
        self.at = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=120)

    def run(self, tab=None):
        if tab:
            self.at.session_state["tab"] = tab      # AppTest doesn't keep a tab open by itself
        self.at.run()
        assert not self.at.exception, [e.message for e in self.at.exception]
        return self.at

    def table(self, column):
        return next(d.value for d in self.at.dataframe if column in d.value.columns)

    def metrics(self):
        return {m.label: m.value for m in self.at.metric}

    def charts(self):
        return [c.proto.spec for c in self.at.get("plotly_chart")]


def test_rankings(market):
    app = App()
    at = app.run()
    ranked = app.table("30-day trend")
    assert len(ranked) == 50 and list(ranked["Rank"]) == list(range(1, 51))
    assert list(ranked["Ticker"][:2]) == ["ARKA", "BELA"]
    assert "★" not in ranked.columns and not at.sidebar.segmented_control
    assert app.metrics()["Up / down today"] == f"{(ranked['Day %'] > 0).sum()} / {(ranked['Day %'] < 0).sum()}"
    assert len(app.charts()) == 2                                   # the sector map and the stock chart
    assert "news" not in at.session_state                           # no news read while its tab is closed


def test_watchlist(market, data_dir):
    app = App()
    at = app.run()
    at.sidebar.multiselect(key="watchlist").set_value(["shop", "zzzzq", "spy", "SHOP", "arka"])
    app.run()
    assert at.session_state["watchlist"] == ["SHOP", "SPY", "ARKA"]
    assert any("ZZZZQ" in w.value for w in at.sidebar.warning)
    assert json.loads((data_dir / "settings.json").read_text())["watchlist"] == ["SHOP", "SPY", "ARKA"]

    ranked = app.table("30-day trend")
    assert len(ranked) == 52 and list(ranked["Ticker"][-2:]) == ["SHOP", "SPY"]
    assert ranked["Rank"][-2:].isna().all()
    assert set(ranked.loc[ranked["★"] == "★", "Ticker"]) == {"SHOP", "SPY", "ARKA"}
    assert ranked.set_index("Ticker").loc["SHOP", "Sector"] == "Information Technology"   # Yahoo's name mapped
    assert ranked.set_index("Ticker").loc["SPY", "Sector"] == "Fund"

    at.sidebar.segmented_control(key="show").set_value("Watchlist")
    app.run()
    assert list(app.table("30-day trend")["Ticker"]) == ["ARKA", "SHOP", "SPY"]
    assert "Watchlist" in app.charts()[0]                           # the map's root
    at.selectbox(key="detail_pick").set_value("SHOP · Shopify Inc.")
    app.run()
    assert app.metrics()["Rank"] == "Not in the top 50"

    # Only a fund: no market cap to weight by or size the map by
    at.sidebar.multiselect(key="watchlist").set_value(["SPY"])
    app.run()
    assert "Average move today" in app.metrics() and app.metrics()["Combined market cap"] == "—"
    assert any("no map" in i.value for i in at.info)

    again = App()                                                   # a new visit
    again.run()
    assert again.at.session_state["watchlist"] == ["SPY"]


def test_news_tabs_with_keywords(market):
    app = App()
    at = app.run(NEWS)
    state = at.session_state["news"]
    assert state["time"] is not None and len(state["items"]) == 50   # keyword matching runs by itself
    assert any("ant auth login" in i.value for i in at.info)
    assert not [s for s in at.selectbox if s.key == "model"]       # no model to pick without Claude
    impact = app.table("Expected")
    assert set(impact.dropna(subset=["Expected"])["Ticker"]) == {"ARKA", "BELA", "CORA"}
    assert any("Expected rise" in spec for spec in app.charts())
    toasts = [t.value for t in at.toast]
    assert toasts and all("BELA" in t for t in toasts)            # the major story pops up

    pick = at.selectbox(key="news_pick")
    pick.set_value("ARKA · Arkora Inc.")
    app.run(NEWS)
    assert {"Expected move", "Moved since the news", "Typical daily move", "Status"} <= set(app.metrics())
    assert any(i.value.startswith("Reports earnings") for i in at.info)   # it reports tomorrow
    assert any("Pentagon contract" in m.value for m in at.markdown)
    assert not at.toast                                             # no repeat notice

    app.run(MOVING)
    board = app.table("Times usual")
    assert list(board["Ticker"]) == ["ARKA"]                       # the only unusual move
    text = " ".join(m.value for m in at.markdown)
    assert "Pentagon contract" in text and "Headlines about the move" in text and "Jump 9%" in text

    app.run(EARNINGS)
    calendar = app.table("Typical move")
    # 23 report within 13 days; one more in 14, at 7 AM, which counts once it's past 7 AM
    assert len(calendar) in (23, 24) and list(calendar["Date"]) == sorted(calendar["Date"])
    assert calendar["Days away"].between(1, 14).all()
    at.segmented_control(key="earnings_span").set_value("3 months")
    app.run(EARNINGS)
    assert len(app.table("Typical move")) == 50

    app.run(RECORD)
    log = tr.entries()
    assert {e["ticker"] for e in log} == {"ARKA", "BELA", "CORA"}
    assert any(i.value.startswith("Nothing checked yet") for i in at.info)


def test_auto_refresh_reads_the_news_in_the_background(market):
    app = App()
    at = app.run()
    at.sidebar.toggle[0].set_value(True)
    app.run()
    assert at.session_state["news"]["time"] is not None
    assert any("BELA" in t.value for t in at.toast)
    assert tr.entries()


class FakeClaude:
    """Reads every stock's first headline as major good news."""

    def __init__(self):
        self.models = []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kwargs):
        self.models.append(kwargs["model"])
        answer = {"events": [{"title": "Fake event", "kind": "contract", "direction": "up", "severity": 4,
                              "articles": [1], "why": "Because."}], "summary": "Costs $5 to $6."}
        return NS(stop_reason="end_turn", content=[NS(type="text", text=json.dumps(answer))],
                  usage=NS(input_tokens=1200, output_tokens=800, cache_creation_input_tokens=0,
                           cache_read_input_tokens=650))


def test_claude(market, monkeypatch, data_dir):
    claude = FakeClaude()
    monkeypatch.setattr(news, "claude_client", lambda: claude)
    app = App()
    at = app.run(NEWS)
    assert at.session_state["news"]["time"] is None               # waits for the button
    picker = at.selectbox(key="model")
    assert picker.value == "claude-opus-5-5"
    assert [o.split(" · ")[0] for o in picker.options] == ["Claude Opus 5.5", "Claude Sonnet 5.5",
                                                           "Claude Haiku 5.5"]
    assert all("a scan" in o for o in picker.options)
    picker.set_value("claude-haiku-5-5")
    app.run(NEWS)
    assert json.loads((data_dir / "settings.json").read_text())["model"] == "claude-haiku-5-5"

    at.button(key="news_scan").click()
    app.run(NEWS)
    assert claude.models == ["claude-haiku-5-5"] * 4              # only stocks with headlines
    assert all(e["model"] == "claude-haiku-5-5" for e in tr.entries())
    toasts = [t.value for t in at.toast]                           # three at most, then a count
    assert [t.split("**")[1] for t in toasts[:3]] == ["ARKA", "BELA", "CORA"]
    assert toasts[3].startswith("…and 1 more major story.") and len(toasts) == 4
    assert any(c.value.startswith("Scanned at") and "Claude read 4 stocks" in c.value for c in at.caption)
    assert at.button(key="news_scan").label == "Scan again"

    at.button(key="news_scan").click()
    app.run(NEWS)
    assert len(claude.models) == 4 and not at.toast                # unchanged headlines: no new calls

    pick = at.selectbox(key="news_pick")
    pick.set_value("ARKA · Arkora Inc.")
    app.run(NEWS)
    assert any(r"\$5 to \$6" in m.value for m in at.markdown)      # dollar signs escaped

    app.run(MOVING)                                                 # uses Claude's reading
    assert any("Fake event" in m.value for m in at.markdown)


def test_track_record(market, data_dir):
    days = trading_days()
    seed = []
    for i in range(24):
        ticker, severity, direction = COMPANIES[i % 12][0], 1 + i % 5, 1 if i % 2 == 0 else -1
        seed.append({"ticker": ticker, "company": ticker, "kind": "macro" if i % 8 == 0 else "contract",
                     "direction": direction, "severity": severity, "title": f"Story <{i}> about $5",
                     "link": "https://example.com", "start": days[-10 - i].strftime("%Y-%m-%d"), "sigma": 2.0,
                     "adjusted": i % 8 != 0, "reported": i == 5, "reader": "claude" if i % 3 else "keywords",
                     "model": "claude-opus-5-5" if i % 3 else "", "saved": "2026-01-01T00:00:00+00:00",
                     "base": direction * news.SEVERITY_SIGMAS[severity] * 2.0})
    tr._save(seed)
    app = App()
    at = app.run(RECORD)
    log = tr.entries()
    seeded = [e for e in log if e["title"].startswith("Story")]
    assert len(seeded) == 24 and all(e["actual"] is not None for e in seeded)
    assert all(days.get_loc(pd.Timestamp(e["end"])) - days.get_loc(pd.Timestamp(e["start"])) == 3
               for e in seeded)
    assert {e["ticker"] for e in log if "checked" not in e} == {"ARKA", "BELA", "CORA"}   # today's news
    assert app.metrics()["Estimates checked"] == "23"              # the reported one isn't counted
    assert any("Estimate = actual" in spec for spec in app.charts())
    frames = [d.value for d in at.dataframe]
    assert any(f.index.name == "Severity" for f in frames) and any(f.index.name == "Read by" for f in frames)
    assert "Not counted" in set(app.table("Result")["Result"])

    # Point most estimates the way the stocks went, so scaling helps
    for n, e in enumerate(seeded):
        if n % 5:
            e["direction"] = 1 if e["actual"] >= 0 else -1
            e["base"] = e["direction"] * abs(e["base"])
    tr._save(log)
    app.run(RECORD)
    [toggle] = [t for t in at.toggle if t.key == "use_record"]
    factor = tr.scale_factor(log)
    assert f"{factor:.2f}×" in toggle.label
    toggle.set_value(True)
    app.run(RECORD)
    assert json.loads((data_dir / "settings.json").read_text())["use_track_record"] is True
    app.run(NEWS)
    assert any(c.value.startswith(f"Estimates are scaled by {factor:.2f}×") for c in at.caption)


def test_sector_filter(market):
    app = App()
    at = app.run(NEWS)
    def sectors():
        return next(m for m in at.sidebar.multiselect if m.label == "Sectors")

    sectors().set_value(["Energy"])                                 # no news in Energy
    app.run(NEWS)
    assert set(app.table("30-day trend")["Sector"]) == {"Energy"}
    assert app.table("Expected")["Expected"].isna().all()
    sectors().set_value([])                                         # nothing picked shows everything
    app.run(NEWS)
    assert len(app.table("30-day trend")) == 50


@pytest.mark.live
def test_live_app():
    """Every tab on real market data (needs the internet)."""
    st.cache_data.clear()
    app = App()
    at = app.run()
    assert len(app.table("30-day trend")) == 50
    at.sidebar.multiselect(key="watchlist").set_value(["SHOP", "SPY"])
    app.run()
    assert len(app.table("30-day trend")) == 52
    for tab in (NEWS, MOVING, EARNINGS, RECORD):
        app.run(tab)
    assert at.session_state["news"]["items"]
