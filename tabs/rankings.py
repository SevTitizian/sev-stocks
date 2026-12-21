"""The Rankings tab: every stock on the page in one sortable table."""

import pandas as pd
import streamlit as st

from tabs.shared import fmt_cap, fmt_pct, fmt_price, palette, tone

COLUMNS = ["Rank", "Ticker", "Company", "Sector", "Price", "Day %", "Market Cap",
           "1M %", "YTD %", "1Y %", "30-day trend"]
MOVES = ["Day %", "1M %", "YTD %", "1Y %"]
# Shorter sector names, so the whole table fits on a laptop screen. Only the
# Rankings table shows these; everything else keeps the S&P's names.
SHORT_SECTORS = {
    "Information Technology": "Tech",
    "Communication Services": "Communication",
    "Consumer Discretionary": "Consumer disc.",
    "Consumer Staples": "Staples",
}


def styled(table: pd.DataFrame, dark: bool):
    """Prices with commas, market caps like $4.50T, moves in blue or red, and
    short sector names.
    The table still sorts by the numbers underneath. (Formats set in the
    column config would win over these, so the config leaves them out.)"""
    colors = palette(dark)
    return (table.style
            .format({"Sector": lambda v: SHORT_SECTORS.get(v, v), "Price": fmt_price, "Market Cap": fmt_cap, "Day %": fmt_pct,
                     **{c: lambda v: fmt_pct(v, 1) for c in MOVES[1:]}})
            .map(lambda v: f"color: {tone(v, colors)}", subset=MOVES))


def show(view: pd.DataFrame, starred: bool, dark: bool = False) -> None:
    """`starred` adds a ★ column marking the watchlist stocks."""
    columns = list(COLUMNS)
    table = view
    if starred:
        table = view.assign(**{"★": view["Watchlist"].map({True: "★", False: ""})})
        columns.insert(1, "★")
    st.dataframe(
        styled(table[columns], dark),
        hide_index=True,
        width="stretch",
        height=min(38 + 35 * len(view), 1800),
        column_config={
            # Widths in pixels, about 860 in all (890 with the ★), so the table
            # fits beside the sidebar on a 1280-pixel screen. Set by hand
            # because the table sizes columns by the raw numbers, which are
            # narrower than "$1,306.05" or "+186.0%".
            "Rank": st.column_config.NumberColumn("#", width=36),
            "★": st.column_config.TextColumn(width=30, help="On your watchlist"),
            "Ticker": st.column_config.TextColumn(width=62),
            "Company": st.column_config.TextColumn(width=145),
            "Sector": st.column_config.TextColumn(width=105),
            "Price": st.column_config.NumberColumn(width=82),
            "Day %": st.column_config.NumberColumn("Today", width=70),
            "Market Cap": st.column_config.NumberColumn("Market cap", width=78),
            "1M %": st.column_config.NumberColumn("1 month", width=66),
            "YTD %": st.column_config.NumberColumn("This year", width=72),
            "1Y %": st.column_config.NumberColumn("1 year", width=66),
            # "auto" is the theme's green and red, which the theme makes blue and red
            "30-day trend": st.column_config.LineChartColumn("Last 30 days", width=80,
                                                             color="auto"),
        },
    )
