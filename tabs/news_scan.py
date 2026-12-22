"""Reading the news while the dashboard is open.

Keeps each stock's latest reading for the browser session, rescans with the
free keyword rules every 15 minutes, saves the estimates to the track record,
and pops up a notice for each major story that's new. Claude only reads the
news when the button in the News impact tab is pressed, since it costs money.
Used by the News impact, Why it's moving and Track record tabs.
"""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
import streamlit as st

from stocks import claude_reader, reader, storage, track_record
from stocks.market_data import Market
from tabs.shared import demo, md, ny_now

NEWS_REFRESH = timedelta(minutes=15)


@st.cache_resource(show_spinner=False)
def claude_client():
    """None when no Anthropic credentials are set up (restart after signing
    in), and always in the public demo."""
    return None if demo() else claude_reader.claude_client()


def news_state() -> dict:
    """The latest reading of each stock's headlines, kept for the session."""
    return st.session_state.setdefault(
        "news", {"time": None, "items": {}, "calls": 0, "spent": 0.0, "scan_cost": 0.0})


def news_stale(state: dict) -> bool:
    return state["time"] is None or ny_now() - state["time"] > NEWS_REFRESH


def current_model() -> str:
    """The Claude model picked in the News impact tab, remembered between runs."""
    return (st.session_state.get("model") or storage.load_settings().get("model")
            or claude_reader.CLAUDE_MODEL)


def remember(market: Market, tickers: list[str], state: dict) -> None:
    """Save these stocks' estimates to the track record, and pop up a notice
    for each major story that's new this week."""
    readings = []
    for ticker in tickers:
        if ticker in state["items"] and ticker in market.names:
            reading = state["items"][ticker][1]
            if reading.events:
                readings.append((ticker, market.names[ticker], reading,
                                 market.outlook(ticker, reading, scale=1.0)))
    try:
        noteworthy = track_record.remember(readings)
    except OSError:
        return                                       # can't write the record: carry on without it
    recent = ny_now().tz_localize(None).normalize() - pd.Timedelta(days=4)   # start is a New York day
    major = [e for e in noteworthy
             if e["severity"] >= track_record.MAJOR and pd.Timestamp(e["start"]) >= recent]
    for entry in major[:3]:
        mark = "▲" if entry["direction"] > 0 else "▼"
        st.toast(f"**{entry['ticker']}** {mark} {md(entry['title'])}", icon=":material/campaign:",
                 duration="long")
    if len(major) > 3:
        more = len(major) - 3
        st.toast(f"…and {more} more major {'story' if more == 1 else 'stories'}. "
                 "The News impact tab has them all.", icon=":material/campaign:", duration="long")


def scan_news(market: Market, client, state: dict, model: str, quiet: bool = False) -> None:
    """Read every stock's headlines, keeping each result as soon as it's in, so a
    scan cut short by a page refresh still keeps (and never re-pays for) what it
    got. Then save the estimates to the track record."""
    stocks = market.stocks
    bar = None if quiet else st.progress(0.0, text="Reading the news…")
    calls, spent = 0, 0.0
    for done, (ticker, articles, reading) in enumerate(reader.scan(stocks, client, model), 1):
        state["items"][ticker] = (articles, reading)
        if reading.usage:
            calls += 1
            spent += claude_reader.cost(reading.usage, model) or 0.0
        if bar:
            bar.progress(done / len(stocks), text=f"Read {ticker} ({done} of {len(stocks)})")
    if bar:
        bar.empty()
    state.update(time=ny_now(), calls=calls, spent=state["spent"] + spent, scan_cost=spent)
    remember(market, [s["Ticker"] for s in stocks], state)


def keep_news_fresh(market: Market) -> None:
    """Keyword matching is free, so the news tabs rescan with it every 15
    minutes. Claude scans only when asked, since they cost money."""
    state = news_state()
    if claude_client() is None and news_stale(state):
        scan_news(market, None, state, current_model())


def check_in_background(market: Market, auto: bool) -> None:
    """With auto-refresh on, keep reading the news even when no news tab is
    open, so a notice still pops up when a major story breaks. Only keyword
    matching runs on its own: Claude costs money, so it waits for the button."""
    if auto and claude_client() is None and news_stale(news_state()):
        scan_news(market, None, news_state(), current_model(), quiet=True)
