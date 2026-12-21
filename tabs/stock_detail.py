"""The Stock detail tab: one stock's price over the last month to year."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from stocks.estimates import closes_of
from tabs.shared import LINE, fmt_cap, palette

RANGES = ["1M", "3M", "6M", "YTD", "1Y"]


def show(view: pd.DataFrame, data: pd.DataFrame, hist: pd.DataFrame, dark: bool) -> None:
    """`view` is the stocks on the page, `data` all of them (for the rank), and
    `hist` their daily closes."""
    options = view["Ticker"] + " · " + view["Company"]
    if st.session_state.get("detail_pick") not in (None, *options):
        st.session_state["detail_pick"] = options.iloc[0]     # e.g. its sector was filtered out
    choice = st.selectbox("Stock", options, index=0, key="detail_pick")
    ticker = choice.split(" · ")[0]
    period = st.segmented_control("Range", RANGES, default="6M", key="detail_range") or "6M"

    closes = closes_of(hist, ticker)
    row = view.set_index("Ticker").loc[ticker]
    if closes.empty:
        st.caption(f"No price history for {ticker} yet.")
        return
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
        marker=dict(size=9, color=LINE, line=dict(width=2, color=palette(dark)["mid"])),
        hoverinfo="skip", showlegend=False,
    ))
    pad = (series.max() - series.min()) * 0.08 or 1
    fig.update_layout(
        height=420, margin=dict(t=10, l=0, r=0, b=0), showlegend=False,
        hovermode="x unified",
        yaxis=dict(range=[series.min() - pad, series.max() + pad], tickprefix="$"),
    )
    st.plotly_chart(fig, width="stretch")
