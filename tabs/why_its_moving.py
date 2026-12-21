"""The Why it's moving tab: stocks moving more than twice their usual daily
amount today, and the headlines that might explain it."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from stocks import earnings, movers, news, reader
from stocks.market_data import Market
from tabs.news_scan import NEWS_REFRESH, keep_news_fresh, news_state
from tabs.shared import headline_list, md, ny_day


def show(view: pd.DataFrame, market: Market) -> None:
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
