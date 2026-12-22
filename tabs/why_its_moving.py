"""The Why it's moving tab: stocks moving more than twice their usual daily
amount today, and the headlines that might explain it."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from stocks import earnings, movers, news, reader
from stocks.market_data import Market
from tabs.news_scan import NEWS_REFRESH, keep_news_fresh, news_state
from tabs.shared import fmt_pct, headline_list, how_it_works, md, ny_day, palette, signed


def sector_split_chart(table: pd.DataFrame, colors: dict) -> None:
    """Today's move for each stock, split into the part its sector explains
    (light gray) and its own part (blue up, red down), with a dot for the whole move."""
    rows = table.iloc[::-1]                              # biggest at the top
    sector = rows["Sector today"].fillna(0.0)
    hover = ("<b>%{y}</b> · %{customdata[0]}<br>Today %{customdata[1]:+.2f}%<br>"
             "Its sector %{customdata[2]}<br>Its own move %{customdata[3]:+.2f}%<extra></extra>")
    custom = pd.DataFrame({"Company": rows["Company"], "Day %": rows["Day %"],
                           "Sector": rows["Sector today"].map(fmt_pct),
                           "Own": rows["Own move"]})
    fig = go.Figure()
    fig.add_trace(go.Bar(y=rows["Ticker"], x=sector, orientation="h", name="Its sector",
                         marker=dict(color=colors["neutral"], cornerradius=4), width=0.55,
                         customdata=custom, hovertemplate=hover))
    for sign, color, name in ((1, colors["up"], "Its own move, up"), (-1, colors["down"], "Its own move, down")):
        own = rows["Own move"].where(rows["Own move"] * sign > 0)
        if own.notna().any():
            fig.add_trace(go.Bar(y=rows["Ticker"], x=own, orientation="h", name=name, width=0.55,
                                 marker=dict(color=color, cornerradius=4),
                                 customdata=custom, hovertemplate=hover))
    fig.add_trace(go.Scatter(y=rows["Ticker"], x=rows["Day %"], mode="markers", name="Today's move",
                             marker=dict(size=10, color=colors["ink"], line=dict(width=2, color=colors["surface"])),
                             customdata=custom, hovertemplate=hover))
    fig.update_layout(
        barmode="relative", bargap=0.35, height=110 + 40 * len(rows), margin=dict(t=10, l=0, r=0, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        xaxis=dict(ticksuffix="%", zeroline=True, zerolinecolor=colors["quiet"], zerolinewidth=1),
        yaxis=dict(categoryorder="array", categoryarray=list(rows["Ticker"])),
    )
    st.plotly_chart(fig, width="stretch")


def show(view: pd.DataFrame, market: Market, dark: bool = False) -> None:
    keep_news_fresh(market)
    state = news_state()
    how_it_works("Stocks moving more than twice their usual daily amount today, and the "
                 "headlines from the last three days that might explain it. A big move with no "
                 "news behind it often follows its sector, or news that hasn't been reported yet."
                 "\n\nThe chart splits each move in two: the part its sector explains (how the "
                 "other top-50 stocks in its sector moved today, weighted by market cap) and the "
                 "rest, which is the stock's own move. A stock with no other top-50 stock in its "
                 "sector has only its own move.")
    table = movers.board(view, market.data, market.hist)
    flagged = table[table["Unusual"]]
    if flagged.empty:
        st.caption("A quiet day: nothing is moving more than twice its usual amount. These "
                   "three moved the most for their size.")
        flagged = table.head(3)
    sector_split_chart(flagged, palette(dark))
    st.dataframe(
        signed(flagged.drop(columns=["Unusual"]), {"Day %": 2, "Sector today": 2, "Own move": 2}, dark,
               colored=("Day %", "Own move"),
               other={"Times usual": lambda v: "—" if v != v else f"{abs(v):.1f}×",
                      "Usual day": lambda v: "—" if v != v else f"±{v:.1f}%"}),
        hide_index=True, width="stretch",
        column_config={
            "Day %": st.column_config.NumberColumn("Today"),
            "Usual day": st.column_config.NumberColumn(
                help="Typical daily move over the last 60 trading days"),
            "Times usual": st.column_config.NumberColumn(
                help="How many of its usual days today's move is"),
            "Sector today": st.column_config.NumberColumn(
                help="How the other top-50 stocks in its sector moved today, weighted by market cap"),
            "Own move": st.column_config.NumberColumn(
                "Its own move", help="The part of today's move its sector doesn't explain"),
        },
    )

    # Stocks the news tabs haven't read get a quick (free) keyword reading
    quick = st.session_state.setdefault("quick_news", {})
    need = [s for s in market.stocks if s["Ticker"] in set(flagged["Ticker"])
            and s["Ticker"] not in state["items"]
            and (s["Ticker"] not in quick or datetime.now() - quick[s["Ticker"]][0] > NEWS_REFRESH)]
    if need:
        with st.spinner("Reading their headlines…"):
            for ticker, articles, reading in reader.scan(need, None):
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
        st.divider()
        with st.container():
            badge = ":blue-badge[▲ Up]" if up else ":red-badge[▼ Down]"
            st.markdown(f"{badge} **{ticker} · {md(row['Company'])}** {fmt_pct(row['Day %'])} today")
            context = f"{abs(row['Times usual']):.1f} times its usual day (±{row['Usual day']:.1f}%)."
            if pd.notna(sector):
                context += f" Other {row['Sector']} stocks in the top 50: {fmt_pct(sector)} today."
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
                st.markdown("What's being said about it:")
                st.markdown(headline_list(why["reports"]))
                found = True
            if not found:
                same_way = pd.notna(sector) and (sector > 0) == up and abs(sector) >= abs(row["Day %"]) / 2
                st.markdown("No headline from the last three days explains it."
                            + (" Its sector is moving the same way." if same_way else ""))
                if why["latest"]:
                    st.markdown("Latest news:")
                    st.markdown(headline_list(why["latest"]))
