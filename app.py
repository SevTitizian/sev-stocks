"""Sev Stocks: a dashboard for the 50 largest S&P 500 companies.

Ranks S&P 500 members by live market cap, keeps the 50 largest, and shows
prices, daily moves, and trends for them and for any stocks on your
watchlist. The news tabs estimate how far recent headlines could move each
stock, explain unusual moves, list upcoming earnings reports, and keep a
track record of how the estimates did. Data comes from Wikipedia (member
list) and Yahoo Finance via yfinance.

Run with:  ./run.sh
"""

import html
import io
import json
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
import yfinance as yf
from yfinance import EquityQuery

import earnings
import movers
import news_impact as news
import track_record

TOP_N = 50
LAST_GOOD = news.DATA_DIR / "last_good.csv"
SETTINGS = news.DATA_DIR / "settings.json"
WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NEWS_REFRESH = timedelta(minutes=15)

# The Claude models the News impact tab offers
MODELS = {"claude-opus-5-5": "Claude Opus 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5",
          "claude-haiku-5-5": "Claude Haiku 5.5"}
# Yahoo's sector names in the S&P's terms, for watchlist stocks outside the S&P list
YAHOO_SECTORS = {"Technology": "Information Technology", "Healthcare": "Health Care",
                 "Financial Services": "Financials", "Consumer Cyclical": "Consumer Discretionary",
                 "Consumer Defensive": "Consumer Staples", "Basic Materials": "Materials"}

# Diverging pair for daily moves: blue = up, red = down, neutral gray at 0.
# Blue/red stays distinguishable for colorblind readers, unlike green/red.
UP, DOWN = "#2a78d6", "#e34948"
UP_DARK, DOWN_DARK = "#3987e5", "#e66767"
MID_LIGHT, MID_DARK = "#f0efec", "#383835"
LINE = "#2a78d6"
# Neutral inks for marks that aren't up or down, and the page background
# (for the ring that keeps a dot readable where it overlaps a bar or line)
INK_LIGHT, INK_DARK = "#31333f", "#fafafa"
QUIET_LIGHT, QUIET_DARK = "#83858c", "#a3a8b8"
SURFACE_LIGHT, SURFACE_DARK = "#ffffff", "#0e1117"

st.set_page_config(page_title="Sev Stocks", page_icon="📈", layout="wide")


# ---------- settings ----------

def load_settings() -> dict:
    """What the app remembers between runs: the watchlist, the Claude model,
    and whether to scale estimates by the track record."""
    try:
        settings = json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


def save_settings(**changes) -> None:
    settings = load_settings() | changes
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2))
    tmp.replace(SETTINGS)


# ---------- data ----------

@st.cache_data(ttl=24 * 3600, show_spinner=False)
def load_constituents() -> pd.DataFrame:
    """Current S&P 500 members with name and sector."""
    html = requests.get(
        WIKI_URL, headers={"User-Agent": "Mozilla/5.0 sev-stocks"}, timeout=20
    ).text
    table = pd.read_html(io.StringIO(html), attrs={"id": "constituents"})[0]
    table = table.rename(
        columns={"Symbol": "Ticker", "Security": "Company", "GICS Sector": "Sector"}
    )[["Ticker", "Company", "Sector"]]
    # Yahoo uses BRK-B where Wikipedia uses BRK.B
    table["Ticker"] = table["Ticker"].str.replace(".", "-", regex=False)
    return table


@st.cache_data(ttl=60, show_spinner=False)
def largest_us_stocks() -> pd.DataFrame:
    """The 250 largest US-listed stocks by market cap, with live quotes.

    One screener request covers every stock, which keeps us well under
    Yahoo's rate limit (a request per ticker gets throttled)."""
    query = EquityQuery("and", [
        EquityQuery("eq", ["region", "us"]),
        EquityQuery("gt", ["intradaymarketcap", 2e10]),
    ])
    quotes = yf.screen(query, size=250, sortField="intradaymarketcap", sortAsc=False)["quotes"]
    return pd.DataFrame([{
        "Ticker": q["symbol"],
        "Price": q.get("regularMarketPrice"),
        "Prev Close": q.get("regularMarketPreviousClose"),
        "Market Cap": q.get("marketCap"),
    } for q in quotes]).dropna()


@st.cache_data(ttl=60, show_spinner=False)
def watchlist_quotes(tickers: tuple[str, ...]) -> pd.DataFrame:
    """Name, sector and live quote for each ticker; tickers Yahoo doesn't know
    are left out. This takes a request per ticker, so it's only for the
    watchlist, not the whole market."""
    def quote(ticker: str) -> dict | None:
        try:
            info = yf.Ticker(ticker).info
        except Exception:
            return None
        price = info.get("regularMarketPrice") or info.get("currentPrice")
        if not price:
            return None
        sector = info.get("sector") or ("Fund" if info.get("quoteType") in ("ETF", "MUTUALFUND")
                                        else "Other")
        return {
            "Ticker": ticker, "Company": info.get("longName") or info.get("shortName") or ticker,
            "Sector": YAHOO_SECTORS.get(sector, sector), "Price": price,
            "Prev Close": info.get("regularMarketPreviousClose") or info.get("previousClose") or price,
            "Market Cap": info.get("marketCap") or float("nan"),   # funds have none
        }

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = [row for row in pool.map(quote, tickers) if row]
    return pd.DataFrame(rows, columns=["Ticker", "Company", "Sector", "Price", "Prev Close",
                                       "Market Cap"])


def top_by_market_cap() -> tuple[pd.DataFrame, str | None]:
    """The 50 largest S&P 500 members. If Yahoo can't be reached, falls back
    to the last successful result and returns a warning saying so."""
    error = None
    for attempt in range(3):
        try:
            ranked = load_constituents().merge(largest_us_stocks(), on="Ticker")
            break
        except Exception as e:
            # Yahoo and Wikipedia sometimes refuse a request for a few seconds
            error = f"{type(e).__name__}: {e}"
            time.sleep(2 * (attempt + 1))
    else:
        if not LAST_GOOD.exists():
            raise RuntimeError(
                "The market data sources didn't respond after 3 tries. Check your "
                f"internet connection, wait a minute, then press Refresh. ({error})"
            )
        when = datetime.fromtimestamp(LAST_GOOD.stat().st_mtime)
        return pd.read_csv(LAST_GOOD), (
            f"The market data sources didn't respond, so prices from "
            f"{when:%b %d at %I:%M %p} are shown. Press Refresh to try again. ({error})"
        )

    ranked = ranked.sort_values("Market Cap", ascending=False)
    # Companies with two share classes (GOOGL/GOOG, FOXA/FOX, NWSA/NWS) report the
    # whole company's market cap on each; keep one so nothing is counted twice
    company = ranked["Company"].str.replace(r"\s*\(Class [A-Z]\)", "", regex=True)
    ranked = ranked[~company.duplicated()].assign(Company=company).head(TOP_N)
    ranked.to_csv(LAST_GOOD, index=False)
    return ranked, None


@st.cache_data(ttl=15 * 60, show_spinner=False)
def price_history(tickers: tuple[str, ...]) -> pd.DataFrame:
    """One year of daily closes, one column per ticker."""
    closes = yf.download(
        list(tickers), period="1y", interval="1d", auto_adjust=True, progress=False
    )["Close"]
    # Drop today's empty bar while the market is open
    return closes.dropna(how="all")


def pct_since(closes: pd.Series, start) -> float | None:
    window = closes[closes.index >= pd.Timestamp(start)].dropna()
    if window.empty:
        return None
    return (closes.dropna().iloc[-1] / window.iloc[0] - 1) * 100


def build_table(watch: tuple[str, ...]) -> tuple[pd.DataFrame, pd.DataFrame, str | None]:
    """The top 50 followed by any watchlist stocks outside it, with returns,
    plus a year of daily closes for all of them."""
    df, warning = top_by_market_cap()
    df = df.assign(**{"Top 50": True})
    extra = tuple(t for t in watch if t not in set(df["Ticker"]))
    if extra:
        quotes = watchlist_quotes(extra)
        if not quotes.empty:
            df = pd.concat([df, quotes.assign(**{"Top 50": False})], ignore_index=True)
    df["Watchlist"] = df["Ticker"].isin(watch)
    hist = price_history(tuple(df["Ticker"]))
    df["Day %"] = (df["Price"] / df["Prev Close"] - 1) * 100

    today = pd.Timestamp.now().normalize()
    year_start = pd.Timestamp(today.year, 1, 1)
    one_month = today - pd.DateOffset(months=1)
    rows = []
    for t in df["Ticker"]:
        s = hist[t].dropna() if t in hist else pd.Series(dtype=float)
        rows.append({
            "Ticker": t,
            "1M %": pct_since(s, one_month),
            "YTD %": pct_since(s, year_start),
            "1Y %": pct_since(s, s.index.min()) if not s.empty else None,
            "30-day trend": s.tail(30).round(2).tolist(),
        })
    df = df.merge(pd.DataFrame(rows), on="Ticker")
    # The top 50 come first, in order; watchlist stocks outside it get no rank
    df.insert(0, "Rank", pd.array([i + 1 if top else None for i, top in enumerate(df["Top 50"])],
                                  dtype="Int64"))
    return df, hist, warning


@dataclass
class Market:
    """The stocks on the page and their prices, in the shape the news tabs use."""
    data: pd.DataFrame          # the top 50 and the watchlist
    hist: pd.DataFrame          # daily closes, one column per ticker
    scale: float = 1.0          # multiplier for the news estimates, from the track record

    def __post_init__(self):
        self.prices = self.data.set_index("Ticker")["Price"]
        # "Moved since the news" is measured against the top 50 only
        self.caps = self.data[self.data["Top 50"]].set_index("Ticker")["Market Cap"]
        self.names = dict(zip(self.data["Ticker"], self.data["Company"]))
        self.stocks = self.data[["Ticker", "Company", "Sector", "Market Cap"]].to_dict("records")

    def outlook(self, ticker: str, reading, scale: float | None = None):
        return news.outlook(reading, ticker, self.hist, self.prices, self.caps,
                            self.names[ticker], self.scale if scale is None else scale)


def is_dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def palette(dark: bool) -> dict:
    return dict(up=UP_DARK if dark else UP, down=DOWN_DARK if dark else DOWN,
                ink=INK_DARK if dark else INK_LIGHT, quiet=QUIET_DARK if dark else QUIET_LIGHT,
                surface=SURFACE_DARK if dark else SURFACE_LIGHT)


def fmt_cap(v: float) -> str:
    if v != v:
        return "—"                                   # funds have no market cap
    return f"${v / 1e12:.2f}T" if v >= 1e12 else f"${v / 1e9:.0f}B"


def arrow(v: float) -> str:
    return f"▲ {v:.2f}%" if v > 0 else f"▼ {abs(v):.2f}%" if v < 0 else "0.00%"


def md(text: str) -> str:
    """Escape text for st.markdown, which would read "$5 to $6" as math."""
    return re.sub(r"([\\`*_\[\]<>#|$~])", r"\\\1", text)


def ny_time(ts: pd.Timestamp) -> str:
    return ts.tz_convert(news.NEW_YORK).strftime("%b %d, %I:%M %p ET").replace(" 0", " ")


def ny_day(ts: pd.Timestamp) -> str:
    """'Wed Jan 28'"""
    ts = ts.tz_convert(news.NEW_YORK) if ts.tzinfo else ts
    return f"{ts:%a %b} {ts.day}"


def headline_list(articles: list) -> str:
    return "\n".join(f"- [{md(a.title)}](<{a.link}>) · {md(a.publisher)} · {ny_time(a.published)}"
                     for a in articles)


# ---------- reading the news ----------

@st.cache_resource(show_spinner=False)
def claude_client():
    """None when no Anthropic credentials are set up (restart after signing in)."""
    return news.claude_client()


def news_state() -> dict:
    """The latest reading of each stock's headlines, kept for the session."""
    return st.session_state.setdefault(
        "news", {"time": None, "items": {}, "calls": 0, "spent": 0.0, "scan_cost": 0.0})


def news_stale(state: dict) -> bool:
    return state["time"] is None or datetime.now() - state["time"] > NEWS_REFRESH


def current_model() -> str:
    """The Claude model picked in the News impact tab, remembered between runs."""
    return st.session_state.get("model") or load_settings().get("model") or news.CLAUDE_MODEL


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
    recent = pd.Timestamp.now().normalize() - pd.Timedelta(days=4)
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
    for done, (ticker, articles, reading) in enumerate(news.scan(stocks, client, model), 1):
        state["items"][ticker] = (articles, reading)
        if reading.usage:
            calls += 1
            spent += news.cost(reading.usage, model) or 0.0
        if bar:
            bar.progress(done / len(stocks), text=f"Read {ticker} ({done} of {len(stocks)})")
    if bar:
        bar.empty()
    state.update(time=datetime.now(), calls=calls, spent=state["spent"] + spent, scan_cost=spent)
    remember(market, [s["Ticker"] for s in stocks], state)


def keep_news_fresh(market: Market) -> None:
    """Keyword matching is free, so the news tabs rescan with it every 15
    minutes. Claude scans only when asked, since they cost money."""
    state = news_state()
    if claude_client() is None and news_stale(state):
        scan_news(market, None, state, current_model())


# ---------- news impact ----------

def fmt_range(low: float, high: float) -> str:
    """'+1.2% to +3.6%', or '-1.2% to -3.6%' for a drop (smaller move first)."""
    if high <= 0:
        low, high = high, low
    return f"{low:+.1f}% to {high:+.1f}%"


def expected_moves_chart(table: pd.DataFrame, up: str, down: str, ink: str, quiet: str,
                         surface: str) -> None:
    """Bars for the move each stock's news usually brings, dots for the move so far."""
    movers = table.dropna(subset=["Expected"]).head(20).sort_values("Expected")
    hover = ("<b>%{y}</b> · %{customdata[0]}<br>Expected %{customdata[1]}<br>"
             "Moved since the news: %{customdata[2]}<br>%{customdata[3]}<br>"
             "Biggest story: %{customdata[4]}<extra></extra>")
    custom = ["Company", "Range", "Moved note", "Status", "Biggest story"]
    fig = go.Figure()
    for part, color, name in ((movers[movers["Expected"] > 0], up, "Expected rise"),
                              (movers[movers["Expected"] < 0], down, "Expected drop")):
        fig.add_trace(go.Bar(
            y=part["Ticker"], x=part["Expected"], orientation="h", name=name, width=0.6,
            marker=dict(color=color, cornerradius=4), customdata=part[custom],
            hovertemplate=hover,
        ))
    fig.add_trace(go.Scatter(
        y=movers["Ticker"], x=movers["Since news"], mode="markers", name="Moved since the news",
        marker=dict(size=10, color=ink, line=dict(width=2, color=surface)),
        customdata=movers[custom], hovertemplate=hover,
    ))
    fig.update_layout(
        barmode="overlay", height=90 + 32 * len(movers), margin=dict(t=10, l=0, r=0, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        xaxis=dict(ticksuffix="%", zeroline=True, zerolinecolor=quiet, zerolinewidth=1),
        yaxis=dict(categoryorder="array", categoryarray=list(movers["Ticker"])),
    )
    st.plotly_chart(fig, width="stretch")


def moved_note(o) -> str:
    """The move since the news, in words for a tooltip."""
    if o.moved is None:
        return "not known"
    if not o.traded:
        return "not traded yet"
    if o.adjusted:
        return f"{o.moved:+.1f}% vs the rest of the top 50"
    return f"{o.moved:+.1f}%, market's move included (market-wide news)"


def news_price_chart(closes: pd.Series, reading, outlook, up: str, down: str, quiet: str,
                     surface: str) -> None:
    """The last month of prices, with a marker where the market could first react
    to each piece of news: ▲ above the line for good news, ▼ below it for bad."""
    days = [e.day for e in outlook.events if e.day is not None]
    end = closes.index.max()
    start = min([end - pd.DateOffset(months=1)] + [d - pd.Timedelta(days=7) for d in days])
    series = closes[closes.index >= start]
    pad = (series.max() - series.min()) * 0.06 or 1
    fig = go.Figure(go.Scatter(
        x=series.index, y=series.values, mode="lines", name="Price",
        line=dict(color=quiet, width=2), hovertemplate="%{x|%b %d}<br>$%{y:,.2f}<extra></extra>",
    ))
    marks: dict = {}
    for event, eo in zip(reading.events, outlook.events):
        if eo.day is None or eo.day < series.index[0]:
            continue
        after = series.index[series.index > eo.day]
        day = after[0] if len(after) else series.index[-1]   # not traded yet: the last close
        line = f"{html.escape(event.title)}: {fmt_range(eo.low, eo.high)}"
        marks.setdefault((day, event.direction), []).append(line)
    for direction, color, symbol, name in ((1, up, "triangle-up", "Good news"),
                                           (-1, down, "triangle-down", "Bad news")):
        points = [(day, lines) for (day, d), lines in marks.items() if d == direction]
        if not points:
            continue
        fig.add_trace(go.Scatter(
            x=[day for day, _ in points], y=[series[day] + direction * pad for day, _ in points],
            mode="markers", name=name, text=["<br>".join(lines) for _, lines in points],
            marker=dict(symbol=symbol, size=14, color=color, line=dict(width=2, color=surface)),
            hovertemplate="%{x|%b %d}<br>%{text}<extra></extra>",
        ))
    fig.update_layout(
        height=360, margin=dict(t=10, l=0, r=0, b=0), hovermode="closest",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        yaxis=dict(tickprefix="$", range=[series.min() - 2.5 * pad, series.max() + 2.5 * pad]),
    )
    st.plotly_chart(fig, width="stretch")


def earnings_note(ticker: str, closes: pd.Series) -> str | None:
    """A line about the next earnings report, if it's two weeks away or less."""
    dates = earnings.report_dates([ticker])[ticker]
    now = pd.Timestamp.now(tz=news.NEW_YORK)
    when = earnings.next_report(dates, now)
    if when is None or when - now > pd.Timedelta(days=14):
        return None
    note = f"Reports earnings {ny_day(when)}, {earnings.timing(when)}."
    typical = earnings.typical_report_move(earnings.report_moves(dates, closes, now))
    if typical:
        note += f" Its last few reports moved it about ±{typical:.1f}% on the day."
    return note


def news_detail(ticker: str, articles: list, reading, outlook, closes: pd.Series,
                colors: dict) -> None:
    m1, m2, m3, m4 = st.columns(4)
    has_news = bool(reading.events)
    m1.metric("Expected move", fmt_range(outlook.low, outlook.high) if has_news else "None",
              help="The typical move for news like this, scaled by how much this stock "
                   "usually moves in a day.")
    m2.metric("Moved since the news",
              f"{outlook.moved:+.1f}%" if has_news and outlook.moved is not None and outlook.traded
              else "—",
              help="Change since the close before the first story, minus the move of the "
                   "rest of the top 50 over the same days." if outlook.adjusted else
                   "Change since the close before the first story. The news is market-wide, "
                   "so the market's move is left in.")
    m3.metric("Typical daily move", f"±{outlook.sigma:.1f}%",
              help="How much the stock moved on a typical day over the last 60 trading days "
                   "(one standard deviation).")
    m4.metric("Status", outlook.status, help=news.STATUS_HELP[outlook.status])

    if note := earnings_note(ticker, closes):
        st.info(note, icon=":material/event:")
    if reading.summary:
        st.markdown(md(reading.summary))
    reader = "Claude" if reading.reader == "claude" else "keyword matching"
    note = f" Claude couldn't read them, so keyword matches are shown: {md(reading.note)}" \
        if reading.note else ""
    st.caption(f"{len(articles)} headlines from the last two weeks, read by {reader}.{note}")

    if has_news and not closes.empty:
        news_price_chart(closes, reading, outlook, colors["up"], colors["down"],
                         colors["quiet"], colors["surface"])

    pairs = sorted(zip(reading.events, outlook.events), key=lambda p: abs(p[1].expected),
                   reverse=True)
    for event, eo in pairs:
        with st.container(border=True):
            badge = ":blue-badge[▲ Good news]" if event.direction > 0 else ":red-badge[▼ Bad news]"
            st.markdown(f"{badge} **{md(event.title)}**")
            facts = [news.KINDS[event.kind], news.SEVERITY[event.severity],
                     f"expected {fmt_range(eo.low, eo.high)}"]
            if eo.moved is not None:
                facts.append(("moved {:+.1f}% since" + ("" if eo.adjusted else ", with the market"))
                             .format(eo.moved) if eo.traded else "not traded yet")
            st.caption(" · ".join(facts))
            st.markdown(md(event.why))
            st.markdown(headline_list(event.articles))

    used = {a.id for e in reading.events for a in e.articles}
    rest = [a for a in articles if a.id not in used]
    if rest:
        with st.expander(f"Other headlines ({len(rest)})"):
            st.caption("Not tied to an event: opinion pieces, roundups, or news that's "
                       "unlikely to move the stock.")
            st.markdown(headline_list(rest))


def news_tab(view: pd.DataFrame, market: Market, dark: bool) -> None:
    colors = palette(dark)
    client = claude_client()
    state = news_state()
    model = current_model()

    st.caption("Reads each stock's latest headlines, sorts them into events like earnings, "
               "contracts, lawsuits or scandals, and estimates how far news like that usually "
               "moves a stock this jumpy. These are rough estimates, not predictions.")
    if client is None:
        st.info("Headlines are matched against phrases like “wins contract” or “CEO resigns”, "
                "which is free but misses context. To have Claude read them instead, sign in "
                "with `ant auth login` (or set `ANTHROPIC_API_KEY`) and restart the app. "
                "The README has the steps.", icon=":material/info:")
        left, right = st.columns([1, 5], vertical_alignment="center")
        middle = None
    else:
        left, middle, right = st.columns([1, 2, 3], vertical_alignment="bottom")

    # The button's label depends on whether a scan has run, so scan before drawing
    # it; a click is already in session state when the run starts
    pressed = st.session_state.get("news_scan", False)
    if pressed or (client is None and news_stale(state)):   # keyword matching is free
        scan_news(market, client, state, model)
    first = state["time"] is None
    left.button("Scan the news" if first else "Scan again", key="news_scan",
                type="primary" if first else "secondary")
    if middle is not None:
        options = list(MODELS) + ([model] if model not in MODELS else [])

        def label(m: str) -> str:
            estimate = news.scan_cost_estimate(len(market.stocks), m)
            name = MODELS.get(m, m)
            return f"{name} · about ${estimate:.2f} a scan" if estimate is not None else name

        middle.selectbox("Claude model", options, index=options.index(model), format_func=label,
                         key="model", on_change=lambda: save_settings(model=st.session_state["model"]),
                         help="Stronger models read headlines more carefully and cost more. "
                              "Stocks whose headlines haven't changed are reused at no cost.")
    if state["time"] is not None:
        summary = f"Scanned at {state['time']:%I:%M %p}".replace(" 0", " ")
        if client is not None:
            summary += f". Claude read {state['calls']} stocks"
            if model in news.PRICES:
                summary += f" for about ${state['scan_cost']:.2f} (${state['spent']:.2f} this session)"
        right.caption(summary + ".")
    elif client is not None:
        right.caption("Claude reads the headlines only when you press the button.")
    if market.scale != 1.0:
        st.caption(f"Estimates are scaled by {market.scale:.2f}× to match the track record "
                   "(see the Track record tab).")

    labels = dict(zip(view["Ticker"], view["Ticker"] + " · " + view["Company"]))
    rows, outlooks = [], {}
    for ticker in view["Ticker"]:
        if ticker not in state["items"]:
            continue
        articles, reading = state["items"][ticker]
        o = outlooks[ticker] = market.outlook(ticker, reading)
        top = max(zip(reading.events, o.events), key=lambda p: abs(p[1].expected),
                  default=(None, None))[0]
        rows.append({
            "Ticker": ticker, "Company": market.names[ticker],
            "Expected": o.expected if reading.events else None,
            "Range": fmt_range(o.low, o.high) if reading.events else "",
            "Since news": o.moved if reading.events and o.traded else None,
            "Moved note": moved_note(o) if reading.events else "not known",
            "Status": o.status, "Events": len(reading.events),
            "Biggest story": top.title if top else "",
        })

    if rows:
        notes = Counter(r.note for _, r in state["items"].values() if r.note)
        if notes:
            note, count = notes.most_common(1)[0]
            st.warning(f"Keyword matching was used for {count} stocks instead of Claude. {note}")
        # Numbers even when no stock here has news (all None would be objects)
        table = pd.DataFrame(rows).astype({"Expected": float, "Since news": float})
        table = table.sort_values("Expected", key=abs, ascending=False, na_position="last",
                                  ignore_index=True)
        if table["Expected"].notna().any():
            st.caption("Bars show the typical move for each stock's recent news (the 20 "
                       "biggest). Dots show how far each stock has actually moved since, after "
                       "taking out the rest of the top 50's move (left in for market-wide news "
                       "like tariffs). No dot means the stock hasn't traded since its news.")
            expected_moves_chart(table, colors["up"], colors["down"], colors["ink"],
                                 colors["quiet"], colors["surface"])

        def pick_row():
            picked = st.session_state["news_table"].selection.rows
            if picked:
                st.session_state["news_pick"] = labels[table["Ticker"][picked[0]]]

        st.dataframe(
            table, hide_index=True, width="stretch", key="news_table",
            on_select=pick_row, selection_mode="single-row",
            column_order=[c for c in table.columns if c != "Moved note"],
            column_config={
                "Expected": st.column_config.NumberColumn(
                    format="%+.1f%%", help="Typical move for news like this, scaled by how "
                                           "much the stock usually moves in a day"),
                "Range": st.column_config.TextColumn("Likely range"),
                "Since news": st.column_config.NumberColumn(
                    format="%+.1f%%", help="Move since the first story, minus the move of the "
                                           "rest of the top 50 (left in for market-wide news)"),
                "Status": st.column_config.TextColumn(
                    help="Whether the stock has already moved the way the news suggests"),
                "Events": st.column_config.NumberColumn(width="small"),
                "Biggest story": st.column_config.TextColumn(width="large"),
            },
        )
        st.caption("Click a row to see that stock's headlines below.")

    if st.session_state.get("news_pick") not in (None, *labels.values()):
        st.session_state["news_pick"] = None     # e.g. its sector was filtered out
    choice = st.selectbox("Stock", list(labels.values()), index=None, key="news_pick",
                          placeholder="Choose a stock to see its headlines")
    if not choice:
        return
    ticker = choice.split(" · ")[0]
    if ticker not in state["items"]:
        with st.spinner(f"Reading {ticker}'s headlines…"):
            stock = next(s for s in market.stocks if s["Ticker"] == ticker)
            [(_, articles, reading)] = list(news.scan([stock], client, model))
            state["items"][ticker] = (articles, reading)
            state["spent"] += news.cost(reading.usage, model) or 0.0
        remember(market, [ticker], state)
    articles, reading = state["items"][ticker]
    o = outlooks.get(ticker) or market.outlook(ticker, reading)
    closes = market.hist[ticker].dropna() if ticker in market.hist else pd.Series(dtype=float)
    news_detail(ticker, articles, reading, o, closes, colors)


# ---------- why it's moving ----------

def moving_tab(view: pd.DataFrame, market: Market) -> None:
    keep_news_fresh(market)
    state = news_state()
    st.caption("Stocks moving more than twice their usual daily amount today, and the headlines "
               "from the last three days that might explain it. A big move with no news behind "
               "it often follows its sector, or news that hasn't been reported yet.")
    table = movers.board(view, market.data, market.hist)
    flagged = table[table["Unusual"]]
    if flagged.empty:
        st.info("Nothing here is moving more than twice its usual daily amount today. These "
                "three moved the most for their size.", icon=":material/check_circle:")
        flagged = table.head(3)
    st.dataframe(
        flagged.drop(columns=["Unusual"]), hide_index=True, width="stretch",
        column_config={
            "Day %": st.column_config.NumberColumn("Today", format="%+.2f%%"),
            "Usual day": st.column_config.NumberColumn(
                format="±%.1f%%", help="Typical daily move over the last 60 trading days"),
            "Times usual": st.column_config.NumberColumn(
                format="%+.1f×", help="Today's move divided by its usual day"),
            "Sector today": st.column_config.NumberColumn(
                format="%+.2f%%", help="How the other top-50 stocks in its sector moved today, "
                                       "weighted by market cap"),
        },
    )

    # Stocks the news tabs haven't read get a quick (free) keyword reading
    quick = st.session_state.setdefault("quick_news", {})
    need = [s for s in market.stocks if s["Ticker"] in set(flagged["Ticker"])
            and s["Ticker"] not in state["items"]
            and (s["Ticker"] not in quick or datetime.now() - quick[s["Ticker"]][0] > NEWS_REFRESH)]
    if need:
        with st.spinner("Reading their headlines…"):
            for ticker, articles, reading in news.scan(need, None):
                quick[ticker] = (datetime.now(), articles, reading)
    with st.spinner("Checking for earnings reports…"):
        reports = earnings.report_dates(list(flagged["Ticker"]))

    now = pd.Timestamp.now(tz="UTC")
    for _, row in flagged.iterrows():
        ticker, up = row["Ticker"], row["Day %"] > 0
        articles, reading = state["items"][ticker] if ticker in state["items"] else quick[ticker][1:]
        why = movers.reasons(articles, reading, ticker, row["Company"], now)
        reported = earnings.last_report(reports.get(ticker), now)
        sector = row["Sector today"]
        with st.container(border=True):
            badge = ":blue-badge[▲ Up]" if up else ":red-badge[▼ Down]"
            st.markdown(f"{badge} **{ticker} · {md(row['Company'])}** {row['Day %']:+.2f}% today")
            context = f"{abs(row['Times usual']):.1f} times its usual day (±{row['Usual day']:.1f}%)."
            if pd.notna(sector):
                context += f" Other {row['Sector']} stocks in the top 50: {sector:+.2f}% today."
            st.caption(context)
            found = False
            if reported is not None:
                st.markdown(f"**Reported earnings** {ny_day(reported)}, {earnings.timing(reported)}.")
                found = True
            for event in why["events"]:
                mark = "▲" if event.direction > 0 else "▼"
                fits = "" if (event.direction > 0) == up else " · points the other way"
                st.markdown(f"{mark} **{md(event.title)}** · {news.KINDS[event.kind]}{fits}")
                since = now - pd.Timedelta(days=movers.WINDOW_DAYS)
                st.markdown(headline_list([a for a in event.articles if a.published >= since]))
                found = True
            if why["reports"]:
                st.markdown("Headlines about the move:")
                st.markdown(headline_list(why["reports"]))
                found = True
            if not found:
                same_way = pd.notna(sector) and (sector > 0) == up and abs(sector) >= abs(row["Day %"]) / 2
                st.markdown("No headline from the last three days explains it."
                            + (" Its sector is moving the same way." if same_way else ""))
                if why["latest"]:
                    st.markdown("Latest headlines:")
                    st.markdown(headline_list(why["latest"]))


# ---------- earnings ----------

def earnings_tab(view: pd.DataFrame, market: Market) -> None:
    st.caption("When the companies here report earnings next, and how far each stock moved on "
               "its last four report days. Report days are often a stock's biggest move of "
               "the quarter.")
    span = st.segmented_control("Reporting within", ["2 weeks", "1 month", "3 months"],
                                default="2 weeks", key="earnings_span") or "2 weeks"
    with st.spinner("Looking up report dates…"):
        dates = earnings.report_dates(list(view["Ticker"]))
    now = pd.Timestamp.now(tz=news.NEW_YORK)
    until = now + pd.Timedelta(days={"2 weeks": 14, "1 month": 31, "3 months": 92}[span])
    rows = []
    for _, stock in view.iterrows():
        ticker = stock["Ticker"]
        when = earnings.next_report(dates.get(ticker), now)
        if when is None or when > until:
            continue
        closes = market.hist[ticker] if ticker in market.hist else pd.Series(dtype=float)
        moves = earnings.report_moves(dates[ticker], closes, now)
        rows.append({
            "Date": when.date(), "When": earnings.timing(when), "Ticker": ticker,
            "Company": stock["Company"], "Days away": (when.normalize() - now.normalize()).days,
            "Typical move": earnings.typical_report_move(moves),
            "Last reports": "   ".join(f"{m:+.1f}%" for _, m in moves),
            "EPS estimate": dates[ticker].loc[when].get("EPS Estimate"),
        })
    unknown = [t for t, sector in zip(view["Ticker"], view["Sector"])     # funds don't report
               if sector != "Fund" and (dates.get(t) is None or dates[t].empty)]
    if not rows:
        st.info(f"None of the stocks here report earnings in the next {span}.",
                icon=":material/event_busy:")
    else:
        table = pd.DataFrame(rows).sort_values(["Date", "Ticker"], ignore_index=True)
        biggest = float(table["Typical move"].max()) if table["Typical move"].notna().any() else 10.0
        st.dataframe(
            table, hide_index=True, width="stretch",
            column_config={
                "Date": st.column_config.DateColumn(format="ddd MMM D"),
                "When": st.column_config.TextColumn(
                    help="Before the open: the stock reacts that day. After the close: the "
                         "next trading day."),
                "Days away": st.column_config.NumberColumn(width="small"),
                "Typical move": st.column_config.ProgressColumn(
                    format="±%.1f%%", min_value=0.0, max_value=biggest,
                    help="Average size of the move on its last four report days, up or down"),
                "Last reports": st.column_config.TextColumn(
                    "Moves on its last reports", help="Newest first"),
                "EPS estimate": st.column_config.NumberColumn(
                    format="$%.2f", help="Analysts' average estimate of earnings per share"),
            },
        )
    if unknown:
        st.caption(f"Yahoo has no report dates for {', '.join(unknown)}.")


# ---------- track record ----------

def reader_label(entry: dict) -> str:
    if entry.get("reader") != "claude":
        return "Keyword matching"
    return MODELS.get(entry.get("model"), entry.get("model") or "Claude")


def record_chart(done: pd.DataFrame, colors: dict) -> None:
    """Each checked estimate: the estimated move across, the actual move up.
    Points on the dashed line were exactly right; points in the top-right and
    bottom-left quarters got the direction right."""
    lim = float(max(done["base"].abs().max(), done["actual"].abs().max())) * 1.1 or 1.0
    fig = go.Figure(go.Scatter(
        x=[-lim, lim], y=[-lim, lim], mode="lines", name="Estimate = actual",
        line=dict(color=colors["quiet"], width=1, dash="dash"), hoverinfo="skip",
    ))
    hover = ("<b>%{customdata[0]}</b> · from %{customdata[2]}<br>%{customdata[1]}<br>"
             "Estimate %{x:+.1f}%, actual %{y:+.1f}%<br>%{customdata[3]}<extra></extra>")
    done = done.assign(safe=done["title"].map(html.escape), who=done.apply(reader_label, axis=1))
    for direction, color, name in ((1, colors["up"], "Good news"), (-1, colors["down"], "Bad news")):
        part = done[done["direction"] == direction]
        if part.empty:
            continue
        fig.add_trace(go.Scatter(
            x=part["base"], y=part["actual"], mode="markers", name=name,
            marker=dict(size=10, color=color, line=dict(width=2, color=colors["surface"])),
            customdata=part[["ticker", "safe", "start", "who"]], hovertemplate=hover,
        ))
    axis = dict(ticksuffix="%", range=[-lim, lim], zeroline=True, zerolinecolor=colors["quiet"],
                zerolinewidth=1)
    fig.update_layout(
        height=440, margin=dict(t=10, l=0, r=0, b=0), hovermode="closest",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        xaxis=dict(title="Estimated move", **axis), yaxis=dict(title="Actual move", **axis),
    )
    st.plotly_chart(fig, width="stretch")


def record_tab(market: Market, dark: bool) -> None:
    keep_news_fresh(market)
    colors = palette(dark)
    st.caption("Every estimate is saved when the app reads the news. Three trading days later, "
               "it's checked against how far the stock actually moved from the close before the "
               "news, after taking out the rest of the top 50's move (left in for market-wide "
               "news). Stories whose headlines already report the move aren't counted, since the "
               "headline gives the answer away.")
    log = track_record.entries()
    hist = market.hist
    gone = sorted({e["ticker"] for e in log if "checked" not in e and e["ticker"] not in hist})
    if gone:                                 # stocks that have left the top 50 or the watchlist
        try:
            hist = hist.join(price_history(tuple(gone)), how="outer")
        except Exception:
            pass
    try:
        log = track_record.check(hist, market.caps)
    except OSError:
        pass                                 # can't write the record: show it unchecked
    waiting = pd.DataFrame([e for e in log if "checked" not in e])
    card = track_record.scorecard(log)

    if card is None:
        st.info(f"Nothing checked yet. {len(waiting)} estimates are waiting for their three "
                "trading days." if len(waiting) else
                "No estimates saved yet. They're saved whenever the app reads the news.",
                icon=":material/hourglass_top:")
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Estimates checked", card["checked"])
        m2.metric("Right direction", f"{card['right']:.0%}",
                  help="Share of estimates where the stock moved the way the news pointed. "
                       "A coin flip would get about half.")
        m3.metric("Average estimate", f"±{card['estimated']:.1f}%",
                  help="The average size of the estimated moves")
        m4.metric("Average actual move", f"{card['actual']:+.1f}%",
                  help="The average move in the direction the estimates pointed. Negative "
                       "means the stocks went the other way.")
        if card["scale"] is not None:
            st.caption(f"So far, stocks moved {card['scale']:.2f} times as far as estimated, "
                       "counting moves the other way as negative.")

        record_chart(track_record.counted(log), colors)

        levels = track_record.by(log, "severity")
        levels.index = pd.Index([f"{s} · {news.SEVERITY[s]}" for s in levels.index], name="Severity")
        levels["Right direction"] *= 100
        readers = track_record.by([e | {"who": reader_label(e)} for e in log], "who")
        readers.index.name = "Read by"
        readers["Right direction"] *= 100
        config = {
            "Right direction": st.column_config.NumberColumn(format="%.0f%%"),
            "Estimated move": st.column_config.NumberColumn(format="±%.1f%%"),
            "Actual move the expected way": st.column_config.NumberColumn(format="%+.1f%%"),
        }
        st.markdown("**By severity**")
        st.caption("If the actual moves run smaller or bigger than the estimates at some "
                   "level, the scale for that level is off.")
        st.dataframe(levels, width="stretch", column_config=config)
        if len(readers) > 1:
            st.markdown("**By reader**")
            st.dataframe(readers, width="stretch", column_config=config)

        factor = track_record.scale_factor(log)
        if factor:
            st.toggle(f"Scale every estimate by {factor:.2f}× to match this record", key="use_record",
                      value=bool(load_settings().get("use_track_record")),
                      on_change=lambda: save_settings(use_track_record=st.session_state["use_record"]),
                      help="Multiplies the expected moves in the News impact tab. The record "
                           "keeps the unscaled estimates, so it isn't checking itself.")
        elif card["checked"] < track_record.MIN_TO_SCALE:
            st.caption(f"Once {track_record.MIN_TO_SCALE} estimates have been checked "
                       f"({card['checked']} so far), you can scale the estimates to match this record.")
        else:
            st.caption("On average the estimates haven't pointed the right way, so scaling them "
                       "wouldn't help.")

        done = pd.DataFrame([e for e in log if e.get("actual") is not None]).sort_values(
            ["start", "ticker"], ascending=[False, True])
        result = done.apply(lambda e: "Not counted" if e["reported"] else
                            "Right direction" if e["actual"] * e["direction"] > 0 else
                            "Wrong direction", axis=1)
        st.markdown("**Checked estimates**")
        st.dataframe(
            pd.DataFrame({"From": pd.to_datetime(done["start"]), "To": pd.to_datetime(done["end"]),
                          "Ticker": done["ticker"], "Event": done["title"],
                          "Kind": done["kind"].map(news.KINDS), "Severity": done["severity"],
                          "Estimate": done["base"], "Actual": done["actual"], "Result": result}),
            hide_index=True, width="stretch",
            column_config={
                "From": st.column_config.DateColumn(format="MMM D", help="The close before the news"),
                "To": st.column_config.DateColumn(format="MMM D", help="Three trading days later"),
                "Estimate": st.column_config.NumberColumn(format="%+.1f%%"),
                "Actual": st.column_config.NumberColumn(format="%+.1f%%"),
                "Event": st.column_config.TextColumn(width="large"),
                "Severity": st.column_config.NumberColumn(width="small"),
            },
        )

    if len(waiting):
        with st.expander(f"Waiting to be checked ({len(waiting)})", expanded=card is None):
            waiting = waiting.sort_values(["start", "ticker"], ascending=[False, True])
            st.dataframe(
                pd.DataFrame({"From": pd.to_datetime(waiting["start"]), "Ticker": waiting["ticker"],
                              "Event": waiting["title"], "Estimate": waiting["base"],
                              "Checked after": pd.to_datetime(waiting["start"])
                              + pd.offsets.BDay(track_record.HORIZON)}),
                hide_index=True, width="stretch",
                column_config={
                    "From": st.column_config.DateColumn(format="MMM D", help="The close before the news"),
                    "Checked after": st.column_config.DateColumn(
                        format="MMM D", help="About three trading days later (holidays push it back)"),
                    "Estimate": st.column_config.NumberColumn(format="%+.1f%%"),
                    "Event": st.column_config.TextColumn(width="large"),
                },
            )


# ---------- layout ----------

st.title("Sev Stocks")
st.caption("The 50 largest S&P 500 companies by market cap, re-ranked on every refresh.")

st.session_state.setdefault("watchlist", list(load_settings().get("watchlist", [])))


def update_watchlist() -> None:
    """Tidy what was typed, drop tickers Yahoo doesn't know, and save the list."""
    wanted = []
    for raw in st.session_state["watchlist"]:
        ticker = raw.strip().upper().replace(".", "-")     # "brk.b" -> "BRK-B"
        if ticker and ticker not in wanted:
            wanted.append(ticker)
    known = set(load_settings().get("watchlist", []))
    try:
        known |= set(load_constituents()["Ticker"])         # S&P 500 members need no lookup
    except Exception:
        pass
    unknown = [t for t in wanted if t not in known and watchlist_quotes((t,)).empty]
    st.session_state["watchlist"] = [t for t in wanted if t not in unknown]
    st.session_state["watch_error"] = (f"Couldn't find {', '.join(unknown)} on Yahoo Finance."
                                       if unknown else None)
    save_settings(watchlist=st.session_state["watchlist"])


with st.sidebar:
    st.header("Controls")
    if st.button("Refresh", width="stretch"):
        largest_us_stocks.clear()
        price_history.clear()
        watchlist_quotes.clear()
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
    show = "Top 50"
    if watch:
        show = st.segmented_control("Show", ["Top 50", "Watchlist", "Both"], default="Both",
                                    key="show") or "Both"
    try:
        sectors = sorted(load_constituents()["Sector"].unique())
    except Exception:
        sectors = []
    picked = st.multiselect("Sectors", sectors, default=sectors)


@st.fragment(run_every=60 if auto else None)
def dashboard():
    with st.spinner("Loading market data…"):
        try:
            data, hist, warning = build_table(watch)
        except Exception as e:
            st.error(f"Couldn't load market data. {e}")
            return
    if warning:
        st.warning(warning)
    chosen = {"Top 50": data[data["Top 50"]], "Watchlist": data[data["Watchlist"]]}.get(show, data)
    # Sectors the filter doesn't list (funds, or Yahoo's "Other") always show
    view = chosen[chosen["Sector"].isin(picked) | ~chosen["Sector"].isin(sectors)] if picked else chosen
    if view.empty:
        st.info("Couldn't get quotes for your watchlist right now. Press Refresh to try again."
                if show == "Watchlist" and not data["Watchlist"].any() else
                "None of these stocks are in the selected sectors.")
        return

    dark = is_dark()
    up, down = (UP_DARK, DOWN_DARK) if dark else (UP, DOWN)
    mid = MID_DARK if dark else MID_LIGHT
    scale = 1.0
    if load_settings().get("use_track_record"):
        scale = track_record.scale_factor(track_record.entries()) or 1.0
    market = Market(data, hist, scale)

    # Summary row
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

    # on_change="rerun" lets a tab tell whether it's open, so the news tabs do
    # their work (and spend money on Claude) only while someone is looking
    (tab_table, tab_map, tab_detail, tab_news, tab_moving, tab_earnings,
     tab_record) = st.tabs(["Rankings", "Sector map", "Stock detail", "News impact",
                            "Why it's moving", "Earnings", "Track record"],
                           key="tab", on_change="rerun")

    with tab_table:
        columns = ["Rank", "Ticker", "Company", "Sector", "Price", "Day %", "Market Cap",
                   "1M %", "YTD %", "1Y %", "30-day trend"]
        table = view
        if watch:
            table = view.assign(**{"★": view["Watchlist"].map({True: "★", False: ""})})
            columns.insert(1, "★")
        st.dataframe(
            table[columns],
            hide_index=True,
            width="stretch",
            height=min(38 + 35 * len(view), 1800),
            column_config={
                "Rank": st.column_config.NumberColumn(width="small"),
                "★": st.column_config.TextColumn(width="small", help="On your watchlist"),
                "Price": st.column_config.NumberColumn(format="$%.2f"),
                "Day %": st.column_config.NumberColumn(format="%+.2f%%"),
                "Market Cap": st.column_config.NumberColumn(format="compact"),
                "1M %": st.column_config.NumberColumn(format="%+.1f%%"),
                "YTD %": st.column_config.NumberColumn(format="%+.1f%%"),
                "1Y %": st.column_config.NumberColumn(format="%+.1f%%"),
                "30-day trend": st.column_config.LineChartColumn(width="medium"),
            },
        )

    with tab_map:
        tm = view[view["Market Cap"] > 0]               # funds have no market cap to size by
        if tm.empty:
            st.info("Funds have no market cap to size the boxes by, so there's no map for them.")
        else:
            st.caption("Box size is market cap. Color is today's move: blue is up, red is down, "
                       "capped at ±3%.")
            tm = tm.assign(
                Label=tm["Ticker"] + "<br>" + tm["Day %"].map(arrow),
                Cap=tm["Market Cap"].map(fmt_cap),
            )
            root = {"Watchlist": "Watchlist", "Both": "Top 50 and watchlist"}.get(show, "Top 50")
            fig = px.treemap(
                tm, path=[px.Constant(root), "Sector", "Ticker"], values="Market Cap",
                color="Day %", color_continuous_scale=[(0, down), (0.5, mid), (1, up)],
                range_color=(-3, 3), custom_data=["Company", "Cap", "Day %", "Price"],
            )
            fig.update_traces(
                marker=dict(line=dict(width=2)),
                texttemplate="<b>%{label}</b><br>%{customdata[2]:+.2f}%",
                hovertemplate="<b>%{label}</b> · %{customdata[0]}<br>Price $%{customdata[3]:,.2f}"
                              "<br>Market cap %{customdata[1]}<br>Today %{customdata[2]:+.2f}%<extra></extra>",
            )
            fig.update_layout(margin=dict(t=10, l=0, r=0, b=0), height=640,
                              coloraxis_colorbar=dict(title="Day %", ticksuffix="%"))
            st.plotly_chart(fig, width="stretch")

    with tab_detail:
        options = view["Ticker"] + " · " + view["Company"]
        choice = st.selectbox("Stock", options, index=0, key="detail_pick")
        ticker = choice.split(" · ")[0]
        period = st.segmented_control("Range", ["1M", "3M", "6M", "YTD", "1Y"],
                                      default="6M", key="detail_range") or "6M"

        closes = hist[ticker].dropna() if ticker in hist else pd.Series(dtype=float)
        row = view.set_index("Ticker").loc[ticker]
        if closes.empty:
            st.info(f"No price history for {ticker} yet.")
        else:
            end = closes.index.max()
            start = {
                "1M": end - pd.DateOffset(months=1), "3M": end - pd.DateOffset(months=3),
                "6M": end - pd.DateOffset(months=6), "YTD": pd.Timestamp(end.year, 1, 1),
                "1Y": closes.index.min(),
            }[period]
            series = closes[closes.index >= start]
            change = (series.iloc[-1] / series.iloc[0] - 1) * 100

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Price", f"${row['Price']:,.2f}", f"{row['Day %']:+.2f}% today")
            m2.metric(f"{period} change", f"{change:+.2f}%")
            m3.metric("Market cap", fmt_cap(row["Market Cap"]))
            m4.metric("Rank", f"#{int(row['Rank'])} of {int(data['Top 50'].sum())}"
                      if pd.notna(row["Rank"]) else "Not in the top 50")

            fig = go.Figure(go.Scatter(
                x=series.index, y=series.values, mode="lines",
                line=dict(color=LINE, width=2), fill="tozeroy",
                fillcolor="rgba(42,120,214,0.10)",
                hovertemplate="%{x|%b %d, %Y}<br>$%{y:,.2f}<extra></extra>",
            ))
            fig.add_trace(go.Scatter(
                x=[series.index[-1]], y=[series.iloc[-1]], mode="markers",
                marker=dict(size=9, color=LINE, line=dict(width=2, color=mid)),
                hoverinfo="skip", showlegend=False,
            ))
            pad = (series.max() - series.min()) * 0.08 or 1
            fig.update_layout(
                height=420, margin=dict(t=10, l=0, r=0, b=0), showlegend=False,
                hovermode="x unified",
                yaxis=dict(range=[series.min() - pad, series.max() + pad], tickprefix="$"),
            )
            st.plotly_chart(fig, width="stretch")

    with tab_news:
        if tab_news.open:
            news_tab(view, market, dark)
    with tab_moving:
        if tab_moving.open:
            moving_tab(view, market)
    with tab_earnings:
        if tab_earnings.open:
            earnings_tab(view, market)
    with tab_record:
        if tab_record.open:
            record_tab(market, dark)

    # With auto-refresh on, keep reading the news even when no news tab is open,
    # so a notice still pops up when a major story breaks. Only keyword matching
    # runs on its own: Claude costs money, so it waits for the button.
    if auto and claude_client() is None and news_stale(news_state()):
        scan_news(market, None, news_state(), current_model(), quiet=True)


dashboard()

st.caption("Data from Yahoo Finance (via yfinance) and Wikipedia's S&P 500 list. "
           "Quotes may be delayed up to 15 minutes. Not investment advice.")
