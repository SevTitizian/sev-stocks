"""The Rankings tab: every stock on the page in one sortable table."""

import pandas as pd
import streamlit as st

COLUMNS = ["Rank", "Ticker", "Company", "Sector", "Price", "Day %", "Market Cap",
           "1M %", "YTD %", "1Y %", "30-day trend"]


def show(view: pd.DataFrame, starred: bool) -> None:
    """`starred` adds a ★ column marking the watchlist stocks."""
    columns = list(COLUMNS)
    table = view
    if starred:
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
