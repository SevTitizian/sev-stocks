"""The Earnings tab: when the companies report next, and how far their stocks
moved on past report days."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from stocks import earnings, estimates, news
from stocks.market_data import Market
from tabs.shared import fmt_pct, how_it_works, ny_day


def show(view: pd.DataFrame, market: Market) -> None:
    how_it_works("When the companies here report earnings next, and how far each stock moved "
                 "on its last four report days. Report days are often a stock's biggest move "
                 "of the quarter.")
    span = st.segmented_control("Reporting within", ["2 weeks", "1 month", "3 months"],
                                default="2 weeks", key="earnings_span") or "2 weeks"
    with st.spinner("Looking up report dates…"):
        dates = earnings.report_dates(list(view["Ticker"]))
    now = pd.Timestamp.now(tz=news.NEW_YORK)
    until = now + pd.Timedelta(days={"2 weeks": 14, "1 month": 31, "3 months": 92}[span])
    rows, later = [], []
    for _, stock in view.iterrows():
        ticker = stock["Ticker"]
        when = earnings.next_report(dates.get(ticker), now)
        if when is None:
            continue
        if when > until:
            later.append((when, ticker))
            continue
        closes = estimates.closes_of(market.hist, ticker)
        moves = earnings.report_moves(dates[ticker], closes, now)
        rows.append({
            "Date": when.date(), "When": earnings.timing(when), "Ticker": ticker,
            "Company": stock["Company"], "Days away": (when.normalize() - now.normalize()).days,
            "Typical move": earnings.typical_report_move(moves),
            "Last reports": "   ".join(fmt_pct(m, 1) for _, m in moves),
            "EPS estimate": dates[ticker].loc[when].get("EPS Estimate"),
        })
    unknown = [t for t, sector in zip(view["Ticker"], view["Sector"])     # funds don't report
               if sector != "Fund" and (dates.get(t) is None or dates[t].empty)]
    if not rows:
        soonest = ", ".join(f"{t} {ny_day(w)}" for w, t in sorted(later)[:5])
        st.caption(f"No reports in the next {span}." + (f" The next ones: {soonest}." if soonest else ""))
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
