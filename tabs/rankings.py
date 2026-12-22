"""The Rankings tab: every stock on the page in one sortable table."""

import pandas as pd
import streamlit as st

from tabs.shared import fmt_cap, fmt_pct, fmt_price, ny_now, palette, tone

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
            .format({"Sector": lambda v: SHORT_SECTORS.get(v, v), "Price": fmt_price,
                     "Market Cap": fmt_cap, "Day %": fmt_pct,
                     **{c: lambda v: fmt_pct(v, 1) for c in MOVES[1:]}})
            .map(lambda v: f"color: {tone(v, colors)}", subset=MOVES))


def open_detail(labels: list[str], detail_tab: str) -> None:
    """After a click on a cell: show that row's stock in the Stock detail tab."""
    cells = st.session_state["rankings_table"].selection.cells
    if cells:
        st.session_state["detail_pick"] = labels[cells[0][0]]
        st.session_state["tab"] = detail_tab
        # Unselect it, so coming back and clicking the same stock opens it again
        st.session_state["rankings_table"] = {"selection": {"rows": [], "columns": [], "cells": []}}


def as_csv(table: pd.DataFrame) -> bytes:
    """The table as a spreadsheet would want it: plain numbers, full sector names."""
    out = table.drop(columns=["30-day trend", "★"], errors="ignore").rename(columns={
        "Day %": "Today %", "1M %": "1 month %", "YTD %": "This year %", "1Y %": "1 year %"})
    return out.round({"Price": 2, "Today %": 2, "1 month %": 2, "This year %": 2,
                      "1 year %": 2}).to_csv(index=False).encode()


def show(view: pd.DataFrame, starred: bool, dark: bool = False,
         detail_tab: str = "Stock detail") -> None:
    """`starred` adds a ★ column marking the watchlist stocks. Clicking a
    stock opens it in `detail_tab`."""
    columns = list(COLUMNS)
    table = view
    if starred:
        table = view.assign(**{"★": view["Watchlist"].map({True: "★", False: ""})})
        columns.insert(1, "★")
    labels = list(table["Ticker"] + " · " + table["Company"])      # as Stock detail lists them
    st.dataframe(
        styled(table[columns], dark),
        key="rankings_table", on_select=lambda: open_detail(labels, detail_tab),
        selection_mode="single-cell",
        hide_index=True,
        width="stretch",
        height=min(38 + 35 * len(view), 1800),
        column_config={
            # Widths in pixels, about 860 in all (890 with the ★), so the table
            # fits beside the sidebar on a 1280-pixel screen. Set by hand
            # because the table sizes columns by the raw numbers, which are
            # narrower than "$1,306.05" or "+186.0%".
            # Pinned, so they stay in view when the table scrolls sideways on a phone
            "Rank": st.column_config.NumberColumn("#", width=36, pinned=True),
            "★": st.column_config.TextColumn(width=30, help="On your watchlist", pinned=True),
            "Ticker": st.column_config.TextColumn(width=62, pinned=True),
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
    left, right = st.columns([3, 1], vertical_alignment="center")
    left.caption("Click a stock to see its chart.")
    right.download_button("Download as CSV", as_csv(table[columns]), icon=":material/download:",
                          file_name=f"sev-stocks-{ny_now():%Y-%m-%d}.csv", mime="text/csv",
                          type="tertiary", width="stretch")
