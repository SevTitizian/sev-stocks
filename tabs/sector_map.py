"""The Sector map tab: a treemap of the stocks, sized by market cap and colored
by today's move."""

import pandas as pd
import plotly.express as px
import streamlit as st

from tabs.shared import arrow, fmt_cap, palette

# The map's outer box, for each choice of the sidebar's Show switch
ROOTS = {"Top 50": "Top 50", "Watchlist": "Watchlist", "Both": "Top 50 and watchlist"}


def show(view: pd.DataFrame, showing: str, dark: bool) -> None:
    """`showing` is the sidebar's Show choice: Top 50, Watchlist or Both."""
    tm = view[view["Market Cap"] > 0]               # funds have no market cap to size by
    if tm.empty:
        st.info("Funds have no market cap to size the boxes by, so there's no map for them.")
        return
    colors = palette(dark)
    st.caption("Box size is market cap. Color is today's move: blue is up, red is down, "
               "capped at ±3%.")
    tm = tm.assign(
        Label=tm["Ticker"] + "<br>" + tm["Day %"].map(arrow),
        Cap=tm["Market Cap"].map(fmt_cap),
    )
    fig = px.treemap(
        tm, path=[px.Constant(ROOTS.get(showing, "Top 50")), "Sector", "Ticker"], values="Market Cap",
        color="Day %",
        color_continuous_scale=[(0, colors["down"]), (0.5, colors["mid"]), (1, colors["up"])],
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
