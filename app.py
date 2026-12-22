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

from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

import tabs
from stocks import market_data, market_hours, storage, track_record
from tabs import news_scan
from tabs.shared import demo, fmt_cap, fmt_pct, fmt_price, is_dark, market_status, ny_now, palette, tone

TABS = ["Rankings", "Sector map", "Stock detail", "News impact", "Why it's moving",
        "Earnings", "Track record"]

HERE = Path(__file__).parent

st.set_page_config(page_title="Sev Stocks", page_icon=str(HERE / "assets" / "favicon.png"),
                   layout="wide")
st.html(HERE / "assets" / "style.css")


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


def summary(view: pd.DataFrame) -> list[tuple[str, str, float | None, str]]:
    """The strip under the header: (label, value, move to color it by, tooltip)."""
    caps = view["Market Cap"].fillna(0)                  # funds have no market cap
    weighted = (view["Day %"] * caps).sum() / caps.sum() if caps.sum() else view["Day %"].mean()
    best = view.loc[view["Day %"].idxmax()]
    worst = view.loc[view["Day %"].idxmin()]
    up, down = int((view["Day %"] > 0).sum()), int((view["Day %"] < 0).sum())
    return [
        ("Market cap", fmt_cap(caps.sum()) if caps.sum() else "—", None,
         "All of these companies together"),
        ("Today", fmt_pct(weighted), weighted,
         "Weighted by market cap" if caps.sum() else "Average of these stocks"),
        ("Up / down", f"{up} / {down}", None, "How many are up and down today"),
        (f"Best · {best['Ticker']}", fmt_pct(best["Day %"]), best["Day %"], fmt_price(best["Price"])),
        (f"Worst · {worst['Ticker']}", fmt_pct(worst["Day %"]), worst["Day %"], fmt_price(worst["Price"])),
    ]


def header(view: pd.DataFrame, dark: bool, saved: pd.Timestamp | None = None) -> None:
    """The name on the left, whether the market is open on the right, and a thin
    strip of today's numbers underneath. `saved` is when the prices were
    saved, if they're a snapshot rather than live."""
    colors = palette(dark)
    now = pd.Timestamp.now(tz="UTC")
    status = market_status(now)
    when, words = (saved, "prices from") if saved is not None else (ny_now(), "updated")
    updated = f"{words} {when:%I:%M %p} ET".replace(" 0", " ")
    soon = market_hours.countdown(now)       # says when an early close is, so the status needn't
    status = status.replace(" · closes 1 PM", "")
    cells = "".join(
        f'<div title="{escape(tip)}"><span>{escape(label)}</span>'
        f'<b style="color:{tone(move, colors) if move is not None else colors["ink"]}">'
        f'{escape(value)}</b></div>'
        for label, value, move, tip in summary(view))
    st.html(f"""
<div class="sev-head">
  <div class="sev-name">Sev Stocks<span>the 50 biggest S&amp;P 500 companies</span></div>
  <div class="sev-clock"><i class="{'open' if status.startswith('Market open') else 'closed'}"></i>
    {status} · {soon} · {updated}</div>
</div>
<div class="sev-strip">{cells}</div>""")


if demo():                                       # each visitor gets their own settings
    storage.settings_store = lambda: st.session_state.setdefault("settings", {})
st.session_state.setdefault("watchlist", list(storage.load_settings().get("watchlist", [])))

with st.sidebar:
    if st.button("Refresh", icon=":material/refresh:", width="stretch"):
        market_data.refresh()
    auto = st.toggle("Auto-refresh every minute", value=False,
                     help="Also checks the news every 15 minutes (free keyword matching) and "
                          "pops up a notice when a major story breaks.")
    st.multiselect("My watchlist", list(st.session_state["watchlist"]), key="watchlist",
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
    picked = st.multiselect("Sectors", sectors, placeholder="All sectors")


@st.fragment(run_every=60 if auto else None)
def dashboard():
    with st.spinner("Loading market data…"):
        try:
            data, hist, warning = market_data.build_table(watch)
        except Exception as e:
            st.error(f"Couldn't load market data. {e}")
            return
    saved = getattr(warning, "when", None)        # a snapshot: expected online, so said quietly, below
    if warning and saved is None:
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
        try:
            scale = track_record.scale_factors(track_record.entries()) or 1.0
        except OSError:
            pass                    # the record can't be read right now: estimates unscaled
    market = market_data.Market(data, hist, scale)
    header(view, dark, saved)
    if saved is not None:
        st.caption(warning, help="Yahoo Finance refuses requests from many cloud servers. A GitHub "
                   "Action, which Yahoo does answer, saves the prices, headlines and report dates "
                   "to the database, and this page shows the latest.")

    # on_change="rerun" lets a tab tell whether it's open, so the news tabs do
    # their work (and spend money on Claude) only while someone is looking
    (rankings_tab, map_tab, detail_tab, news_tab, moving_tab, earnings_tab,
     record_tab) = st.tabs(TABS, key="tab", on_change="rerun")
    with rankings_tab:
        tabs.rankings.show(view, starred=bool(watch), dark=dark, detail_tab=TABS[2])
    with map_tab:
        tabs.sector_map.show(view, showing, dark)
    with detail_tab:
        tabs.stock_detail.show(view, market, dark, full=detail_tab.open)
    with news_tab:
        if news_tab.open:
            tabs.news_impact.show(view, market, dark)
    with moving_tab:
        if moving_tab.open:
            tabs.why_its_moving.show(view, market, dark)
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

st.html('<div class="sev-foot">'
        + ("Demo: your watchlist lasts for this visit · " if demo() else "")
        + 'Data: Yahoo Finance · Wikipedia · quotes can be 15 min late · not investment advice</div>')
