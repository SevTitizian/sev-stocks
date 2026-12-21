"""Sev Stocks: a dashboard for the 50 largest S&P 500 companies.

Ranks S&P 500 members by live market cap, keeps the 50 largest, and shows
prices, daily moves, and trends for them and for any stocks on your
watchlist. The news tabs estimate how far recent headlines could move each
stock, explain unusual moves, list upcoming earnings reports, and keep a
track record of how the estimates did. Data comes from Wikipedia (member
list) and Yahoo Finance via yfinance.

This file lays out the page: the sidebar, the summary row and the tabs. Each
tab is drawn by its own module in tabs/, and the data and math are in stocks/.

Run with:  ./run.sh
"""

from datetime import datetime

import pandas as pd
import streamlit as st

import tabs
from stocks import market_data, storage, track_record
from tabs import news_scan
from tabs.shared import fmt_cap, is_dark

TABS = ["Rankings", "Sector map", "Stock detail", "News impact", "Why it's moving",
        "Earnings", "Track record"]

st.set_page_config(page_title="Sev Stocks", page_icon="📈", layout="wide")


def update_watchlist() -> None:
    """Tidy what was typed, drop tickers Yahoo doesn't know, and save the list."""
    wanted = []
    for raw in st.session_state["watchlist"]:
        ticker = raw.strip().upper().replace(".", "-")     # "brk.b" -> "BRK-B"
        if ticker and ticker not in wanted:
            wanted.append(ticker)
    known = set(storage.load_settings().get("watchlist", []))
    try:
        known |= set(market_data.load_constituents()["Ticker"])   # S&P 500 members need no lookup
    except Exception:
        pass
    unknown = [t for t in wanted if t not in known and market_data.watchlist_quotes((t,)).empty]
    st.session_state["watchlist"] = [t for t in wanted if t not in unknown]
    st.session_state["watch_error"] = (f"Couldn't find {', '.join(unknown)} on Yahoo Finance."
                                       if unknown else None)
    storage.save_settings(watchlist=st.session_state["watchlist"])


def summary_row(view: pd.DataFrame) -> None:
    """Combined market cap, today's move, how many are up, and the best and worst."""
    advancers = int((view["Day %"] > 0).sum())
    decliners = int((view["Day %"] < 0).sum())
    caps = view["Market Cap"].fillna(0)                  # funds have no market cap
    weighted = (view["Day %"] * caps).sum() / caps.sum() if caps.sum() else view["Day %"].mean()
    best = view.loc[view["Day %"].idxmax()]
    worst = view.loc[view["Day %"].idxmin()]

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Combined market cap", fmt_cap(caps.sum()) if caps.sum() else "—")
    c2.metric("Cap-weighted move today" if caps.sum() else "Average move today", f"{weighted:+.2f}%")
    c3.metric("Up / down today", f"{advancers} / {decliners}")
    c4.metric(f"Top gainer · {best['Ticker']}", f"${best['Price']:,.2f}", f"{best['Day %']:+.2f}%")
    c5.metric(f"Top loser · {worst['Ticker']}", f"${worst['Price']:,.2f}", f"{worst['Day %']:+.2f}%")
    st.caption(f"Last updated {datetime.now():%b %d, %Y %I:%M:%S %p}")


st.title("Sev Stocks")
st.caption("The 50 largest S&P 500 companies by market cap, re-ranked on every refresh.")

st.session_state.setdefault("watchlist", list(storage.load_settings().get("watchlist", [])))

with st.sidebar:
    st.header("Controls")
    if st.button("Refresh", width="stretch"):
        market_data.refresh()
    auto = st.toggle("Auto-refresh every minute", value=False,
                     help="Also checks the news every 15 minutes (free keyword matching) and "
                          "pops up a notice when a major story breaks.")
    st.multiselect("Watchlist", list(st.session_state["watchlist"]), key="watchlist",
                   accept_new_options=True, on_change=update_watchlist,
                   placeholder="Add a ticker, like SHOP",
                   help="Follow any US-listed stock or fund alongside the top 50. "
                        "Saved on this computer.")
    if st.session_state.get("watch_error"):
        st.warning(st.session_state["watch_error"])
    watch = tuple(st.session_state["watchlist"])
    showing = "Top 50"
    if watch:
        showing = st.segmented_control("Show", ["Top 50", "Watchlist", "Both"], default="Both",
                                       key="show") or "Both"
    try:
        sectors = sorted(market_data.load_constituents()["Sector"].unique())
    except Exception:
        sectors = []
    picked = st.multiselect("Sectors", sectors, default=sectors)


@st.fragment(run_every=60 if auto else None)
def dashboard():
    with st.spinner("Loading market data…"):
        try:
            data, hist, warning = market_data.build_table(watch)
        except Exception as e:
            st.error(f"Couldn't load market data. {e}")
            return
    if warning:
        st.warning(warning)
    chosen = {"Top 50": data[data["Top 50"]], "Watchlist": data[data["Watchlist"]]}.get(showing, data)
    # Sectors the filter doesn't list (funds, or Yahoo's "Other") always show
    view = chosen[chosen["Sector"].isin(picked) | ~chosen["Sector"].isin(sectors)] if picked else chosen
    if view.empty:
        st.info("Couldn't get quotes for your watchlist right now. Press Refresh to try again."
                if showing == "Watchlist" and not data["Watchlist"].any() else
                "None of these stocks are in the selected sectors.")
        return

    dark = is_dark()
    scale = 1.0
    if storage.load_settings().get("use_track_record"):
        scale = track_record.scale_factor(track_record.entries()) or 1.0
    market = market_data.Market(data, hist, scale)
    summary_row(view)

    # on_change="rerun" lets a tab tell whether it's open, so the news tabs do
    # their work (and spend money on Claude) only while someone is looking
    (rankings_tab, map_tab, detail_tab, news_tab, moving_tab, earnings_tab,
     record_tab) = st.tabs(TABS, key="tab", on_change="rerun")
    with rankings_tab:
        tabs.rankings.show(view, starred=bool(watch))
    with map_tab:
        tabs.sector_map.show(view, showing, dark)
    with detail_tab:
        tabs.stock_detail.show(view, data, hist, dark)
    with news_tab:
        if news_tab.open:
            tabs.news_impact.show(view, market, dark)
    with moving_tab:
        if moving_tab.open:
            tabs.why_its_moving.show(view, market)
    with earnings_tab:
        if earnings_tab.open:
            tabs.earnings.show(view, market)
    with record_tab:
        if record_tab.open:
            tabs.track_record.show(market, dark)

    # With auto-refresh on, keep reading the news even when no news tab is open,
    # so a notice still pops up when a major story breaks
    news_scan.check_in_background(market, auto)


dashboard()

st.caption("Data from Yahoo Finance (via yfinance) and Wikipedia's S&P 500 list. "
           "Quotes may be delayed up to 15 minutes. Not investment advice.")
