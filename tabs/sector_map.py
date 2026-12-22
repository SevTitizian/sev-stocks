"""The Sector map tab: a treemap of the stocks, sized by market cap and colored
by today's move, and how each sector did as a whole."""

import html

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from tabs.shared import arrow, fmt_cap, fmt_pct, palette

# The map's outer box, for each choice of the sidebar's Show switch
ROOTS = {"Top 50": "Top 50", "Watchlist": "Watchlist", "Both": "Top 50 and watchlist"}


def show(view: pd.DataFrame, showing: str, dark: bool) -> None:
    """`showing` is the sidebar's Show choice: Top 50, Watchlist or Both."""
    tm = view[view["Market Cap"] > 0]               # funds have no market cap to size by
    if tm.empty:
        st.caption("Funds have no market cap to size the boxes by, so there's no map for them.")
        return
    colors = palette(dark)
    st.caption("Size is market cap, color is today's move (shading stops at ±3%).")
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
                      coloraxis_colorbar=dict(title="Today", ticksuffix="%"))
    st.plotly_chart(fig, width="stretch")

    sectors = sector_moves(tm)
    if len(sectors) > 1:
        st.markdown("**Sectors today**")
        sector_chart(sectors, colors)


def sector_moves(table: pd.DataFrame) -> pd.DataFrame:
    """Each sector's move today, weighted by market cap, with how many of its
    stocks are up and its best and worst. Biggest gain first."""
    rows = []
    for sector, part in table.groupby("Sector"):
        weights = part["Market Cap"] / part["Market Cap"].sum()
        ranked = part.sort_values("Day %")
        rows.append({
            "Sector": sector, "Move": float((part["Day %"] * weights).sum()), "Stocks": len(part),
            "Up": int((part["Day %"] > 0).sum()),
            "Best": f"{ranked.iloc[-1]['Ticker']} {fmt_pct(ranked.iloc[-1]['Day %'])}",
            "Worst": f"{ranked.iloc[0]['Ticker']} {fmt_pct(ranked.iloc[0]['Day %'])}",
        })
    return pd.DataFrame(rows).sort_values("Move", ascending=False, ignore_index=True)


def sector_chart(sectors: pd.DataFrame, colors: dict) -> None:
    """A bar for each sector's move, blue up and red down, labeled with the move."""
    order = sectors.iloc[::-1]                       # biggest gain at the top
    hover = ("<b>%{y}</b><br>Today %{customdata[0]}, weighted by market cap<br>"
             "%{customdata[1]} of %{customdata[2]} up<br>Best %{customdata[3]} · "
             "worst %{customdata[4]}<extra></extra>")
    fig = go.Figure(go.Bar(
        name="Sector today", y=order["Sector"].map(html.escape), x=order["Move"], orientation="h", width=0.6,
        marker=dict(color=[colors["up"] if v >= 0 else colors["down"] for v in order["Move"]],
                    cornerradius=4),
        text=order["Move"].map(fmt_pct), textposition="outside", cliponaxis=False,
        textfont=dict(color=colors["ink"]),
        customdata=order.assign(M=order["Move"].map(fmt_pct))[["M", "Up", "Stocks", "Best", "Worst"]],
        hovertemplate=hover,
    ))
    reach = float(order["Move"].abs().max()) * 1.35 or 1.0
    fig.update_layout(
        height=60 + 34 * len(order), margin=dict(t=10, l=0, r=0, b=0), showlegend=False,
        xaxis=dict(ticksuffix="%", range=[-reach, reach], zeroline=True, zerolinecolor=colors["quiet"],
                   zerolinewidth=1),
    )
    st.plotly_chart(fig, width="stretch")
