"""The Stock detail tab: one stock's price over the last month to year, how it
compares with its sector and the top 50, and what's in its news."""

from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from stocks import earnings, estimates, news, reader
from stocks.estimates import closes_of
from stocks.market_data import Market
from tabs.news_impact import fmt_range
from tabs.news_scan import news_state
from tabs.shared import LINE, fmt_cap, fmt_pct, headline_list, md, ny_day, ny_now, palette

RANGES = ["1M", "3M", "6M", "YTD", "1Y"]
VIEWS = ["Price", "Compare"]


def range_start(closes: pd.Series, period: str) -> pd.Timestamp:
    end = closes.index.max()
    return {
        "1M": end - pd.DateOffset(months=1), "3M": end - pd.DateOffset(months=3),
        "6M": end - pd.DateOffset(months=6), "YTD": pd.Timestamp(end.year, 1, 1),
        "1Y": closes.index.min(),
    }[period]


def weighted_change(hist: pd.DataFrame, caps: pd.Series, start: pd.Timestamp) -> pd.Series | None:
    """The cap-weighted change of these stocks since `start`, in percent: what
    a fund holding them by market cap would have done."""
    tickers = [t for t in caps.index if t in hist]
    if not tickers:
        return None
    part = hist.loc[hist.index >= start, tickers].ffill().dropna(axis=1, how="any")
    if part.empty:
        return None
    weights = caps[part.columns] / caps[part.columns].sum()
    return ((part / part.iloc[0]) * weights).sum(axis=1).sub(1).mul(100)


@st.cache_data(ttl=15 * 60, show_spinner=False)
def keyword_news(ticker: str, company: str, cap: float):
    """This stock's headlines read by keyword, for when the news tabs haven't
    read them this visit."""
    articles = reader.headlines(ticker)
    return articles, reader.read(articles, {"Ticker": ticker, "Company": company, "Market Cap": cap})


def stock_news(ticker: str, row: pd.Series):
    """(articles, reading): what the news tabs read this visit (by Claude, if
    it was asked), or a fresh keyword reading."""
    if ticker in news_state()["items"]:
        return news_state()["items"][ticker]
    try:
        return keyword_news(ticker, row["Company"], float(row["Market Cap"]) if pd.notna(row["Market Cap"]) else 0.0)
    except Exception:
        return [], None


def price_chart(series: pd.Series, marks: list[tuple], colors: dict) -> None:
    """The price, with ▲/▼ where the market could first react to each piece
    of news and a ◆ on each earnings report day."""
    pad = (series.max() - series.min()) * 0.08 or 1
    fig = go.Figure(go.Scatter(
        x=series.index, y=series.values, mode="lines", name="Price",
        line=dict(color=LINE, width=2), fill="tozeroy", fillcolor="rgba(42,120,214,0.10)",
        hovertemplate="%{x|%b %d, %Y}<br>$%{y:,.2f}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=[series.index[-1]], y=[series.iloc[-1]], mode="markers",
        marker=dict(size=9, color=LINE, line=dict(width=2, color=colors["surface"])),
        hoverinfo="skip", showlegend=False,
    ))
    styles = {1: (colors["up"], "triangle-up", "Good news"), -1: (colors["down"], "triangle-down", "Bad news"),
              0: (colors["ink"], "diamond", "Earnings report")}
    for direction, (color, symbol, name) in styles.items():
        points = [(day, text) for day, d, text in marks if d == direction and day in series.index]
        if not points:
            continue
        offset = {1: 1, -1: -1, 0: 0}[direction] * pad * 0.6
        fig.add_trace(go.Scatter(
            x=[d for d, _ in points], y=[series[d] + offset for d, _ in points], mode="markers",
            name=name, text=[t for _, t in points],
            marker=dict(symbol=symbol, size=12 if direction else 9, color=color,
                        line=dict(width=2, color=colors["surface"])),
            hovertemplate="%{x|%b %d}<br>%{text}<extra></extra>",
        ))
    fig.update_layout(
        height=420, margin=dict(t=10, l=0, r=0, b=0), hovermode="closest",
        showlegend=len(fig.data) > 2, legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        yaxis=dict(range=[series.min() - 1.5 * pad, series.max() + 1.5 * pad], tickprefix="$"),
    )
    st.plotly_chart(fig, width="stretch")


def compare_chart(lines: list[tuple[str, pd.Series, str, str]], colors: dict) -> None:
    """Each line's change since the start of the range, so they share one axis.
    Each line is named at its end."""
    fig = go.Figure()
    for name, series, color, dash in lines:
        fig.add_trace(go.Scatter(
            x=series.index, y=series.values, mode="lines", name=name,
            line=dict(color=color, width=2.5 if dash == "solid" else 2, dash=dash),
            hovertemplate=f"{html.escape(name)}: %{{y:+.1f}}%<extra></extra>",
        ))
    fig.update_layout(
        height=420, margin=dict(t=10, l=0, r=0, b=0), hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        yaxis=dict(ticksuffix="%", zeroline=True, zerolinecolor=colors["quiet"], zerolinewidth=1),
    )
    st.plotly_chart(fig, width="stretch")


def show(view: pd.DataFrame, market: Market, dark: bool, full: bool = True) -> None:
    """`view` is the stocks on the page; `market` has all of them (for the rank)
    and their prices. The news and report dates are looked up only when
    `full` (the tab is open), since they take a request each."""
    data, hist, colors = market.data, market.hist, palette(dark)
    options = view["Ticker"] + " · " + view["Company"]
    if st.session_state.get("detail_pick") not in (None, *options):
        st.session_state["detail_pick"] = options.iloc[0]     # e.g. its sector was filtered out
    pick, when = st.columns([3, 2], vertical_alignment="bottom")
    choice = pick.selectbox("Stock", options, index=0, key="detail_pick")
    ticker = choice.split(" · ")[0]
    period = when.segmented_control("Range", RANGES, default="6M", key="detail_range") or "6M"

    closes = closes_of(hist, ticker)
    row = view.set_index("Ticker").loc[ticker]
    if closes.empty:
        st.caption(f"No price history for {ticker} yet.")
        return
    series = closes[closes.index >= range_start(closes, period)]
    change = (series.iloc[-1] / series.iloc[0] - 1) * 100

    m1, m2, m3, m4 = st.columns(4)
    # A plain hyphen here: the metric reads it to point the arrow down
    m1.metric("Price", f"${row['Price']:,.2f}", f"{row['Day %']:+.2f}% today")
    m2.metric(f"{period} change", fmt_pct(change))
    m3.metric("Market cap", fmt_cap(row["Market Cap"]) if pd.notna(row["Market Cap"]) else "—")
    m4.metric("Rank", f"#{int(row['Rank'])} of {int(data['Top 50'].sum())}"
              if pd.notna(row["Rank"]) else "Not in the top 50")

    year = closes[closes.index >= closes.index.max() - pd.DateOffset(years=1)]
    low, high = float(year.min()), float(year.max())
    facts = [
        ("52-week range", f"${low:,.0f} – ${high:,.0f}", "The lowest and highest close over the last year"),
        ("From its high", fmt_pct((row["Price"] / high - 1) * 100, 1) if high else "—",
         "How far the price is below the year's highest close"),
        ("Typical day", f"±{estimates.typical_move(closes):.1f}%",
         "How much it moved on a typical day over the last 60 trading days (one standard deviation)"),
    ]

    marks: list[tuple] = []
    articles, reading = [], None
    if full:
        now = ny_now()
        dates = earnings.report_dates([ticker]).get(ticker)
        upcoming = earnings.next_report(dates, now)
        facts.append(("Next report", ny_day(upcoming) if upcoming is not None else "not known",
                      earnings.timing(upcoming).capitalize() if upcoming is not None else
                      "Yahoo has no upcoming report date for it"))
        for day, move in earnings.report_moves(dates, closes, now, count=8):
            after = closes.index[closes.index >= day]
            if len(after):
                marks.append((after[0], 0, f"Earnings report: {fmt_pct(move, 1)} on the day"))
        articles, reading = stock_news(ticker, row)
        if reading is not None and reading.events:
            outlook = market.outlook(ticker, reading)
            for event, eo in zip(reading.events, outlook.events):
                if eo.day is None:
                    continue
                after = closes.index[closes.index > eo.day]
                day = after[0] if len(after) else closes.index[-1]
                marks.append((day, event.direction,
                              f"{html.escape(event.title)}<br>expected {fmt_range(eo.low, eo.high)}"))
    # A thin strip like the header's, so the chart stays near the top on a phone
    st.html('<div class="sev-strip sev-facts">' + "".join(
        f'<div title="{html.escape(tip)}"><span>{html.escape(label)}</span><b>{html.escape(value)}</b></div>'
        for label, value, tip in facts) + "</div>")

    shown = st.segmented_control("Chart", VIEWS, default="Price", key="detail_view",
                                 label_visibility="collapsed") or "Price"
    if shown == "Price":
        price_chart(series, marks, colors)
    else:
        start = series.index[0]
        own = (series / series.iloc[0] - 1) * 100
        caps = market.caps
        lines = [(ticker, own, LINE, "solid")]
        sector = row["Sector"]
        peers = data[(data["Top 50"]) & (data["Sector"] == sector) & (data["Ticker"] != ticker)]
        sector_line = weighted_change(hist, peers.set_index("Ticker")["Market Cap"].dropna(), start)
        if sector_line is not None and len(peers):
            lines.append((f"Rest of {sector} ({len(peers)})", sector_line, colors["quiet"], "dash"))
        top = weighted_change(hist, caps.drop(ticker, errors="ignore"), start)
        if top is not None:
            lines.append(("Top 50", top, colors["ink"], "dot"))
        compare_chart(lines, colors)
        ahead = [f"{name}: {fmt_pct(s.iloc[-1], 1)}" for name, s, _, _ in lines]
        st.caption("Change since " + f"{ny_day(start)}, {start.year} · " + " · ".join(ahead) +
                   ". The sector and the top 50 are weighted by market cap.")

    if not full:
        return
    if reading is not None and reading.events:
        st.markdown("**In the news**")
        for event in sorted(reading.events, key=lambda e: -e.severity):
            badge = ":blue-badge[▲ Good news]" if event.direction > 0 else ":red-badge[▼ Bad news]"
            st.markdown(f"{badge} {md(event.title)}  \n"
                        f":gray[{news.KINDS[event.kind]} · {news.SEVERITY[event.severity]}]")
        st.caption("The News impact tab has the estimates in full.")
    if articles:
        with st.expander(f"Latest headlines ({len(articles)})", expanded=not (reading and reading.events)):
            st.markdown(headline_list(articles[:10]))
    elif reading is not None:
        st.caption("No headlines in the last two weeks.")
