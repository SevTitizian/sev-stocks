"""The Track record tab: how the news estimates did against what the stocks
actually did."""

from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from stocks import claude_reader, market_data, news, storage, track_record
from stocks.market_data import Market
from tabs.news_scan import keep_news_fresh
from tabs.shared import count_of, fmt_pct, how_it_works, ny_now, palette, signed


def reader_label(entry: dict) -> str:
    if entry.get("reader") != "claude":
        return "Keyword matching"
    return claude_reader.MODELS.get(entry.get("model"), entry.get("model") or "Claude")


def record_chart(done: pd.DataFrame, colors: dict) -> None:
    """Each checked estimate: the estimated move across, the actual move up.
    Points on the dashed line were exactly right; points in the top-right and
    bottom-left quarters got the direction right."""
    lim = float(max(done["base"].abs().max(), done["actual"].abs().max())) * 1.1 or 1.0
    fig = go.Figure(go.Scatter(
        x=[-lim, lim], y=[-lim, lim], mode="lines", name="Estimate = actual",
        line=dict(color=colors["quiet"], width=1, dash="dash"), hoverinfo="skip",
    ))
    hover = ("<b>%{customdata[0]}</b> · from %{customdata[2]}<br>%{customdata[1]}<br>"
             "Estimate %{x:+.1f}%, actual %{y:+.1f}%<br>%{customdata[3]}<extra></extra>")
    done = done.assign(safe=done["title"].map(html.escape), who=done.apply(reader_label, axis=1))
    for direction, color, name in ((1, colors["up"], "Good news"), (-1, colors["down"], "Bad news")):
        part = done[done["direction"] == direction]
        if part.empty:
            continue
        fig.add_trace(go.Scatter(
            x=part["base"], y=part["actual"], mode="markers", name=name,
            marker=dict(size=10, color=color, line=dict(width=2, color=colors["surface"])),
            customdata=part[["ticker", "safe", "start", "who"]], hovertemplate=hover,
        ))
    axis = dict(ticksuffix="%", range=[-lim, lim], zeroline=True, zerolinecolor=colors["quiet"],
                zerolinewidth=1)
    fig.update_layout(
        height=440, margin=dict(t=10, l=0, r=0, b=0), hovermode="closest",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        xaxis=dict(title="Estimated move", **axis), yaxis=dict(title="Actual move", **axis),
    )
    st.plotly_chart(fig, width="stretch")


def show(market: Market, dark: bool) -> None:
    keep_news_fresh(market)
    colors = palette(dark)
    how_it_works("Every estimate is saved when the app reads the news. Three trading days "
                 "later, it's checked against how far the stock actually moved from the close "
                 "before the news, after taking out the rest of the top 50's move (left in for "
                 "market-wide news). Stories whose headlines already report the move aren't "
                 "counted, since the headline gives the answer away.")
    try:
        log = track_record.entries()
    except OSError as e:
        st.error(f"Couldn't load the track record from {track_record.where()}. Try again in a "
                 "minute.", icon=":material/cloud_off:")
        st.caption(str(e))
        return
    hist = market.hist
    gone = track_record.waiting_for(log, hist)
    if gone:                                 # stocks that have left the top 50 or the watchlist
        try:
            hist = hist.join(market_data.price_history(tuple(gone)), how="outer")
        except Exception:
            pass
    try:
        log = track_record.check(hist, market.caps)
    except OSError:
        pass                                 # can't write the record: show it unchecked
    waiting = pd.DataFrame([e for e in log if "checked" not in e])
    card = track_record.scorecard(log)

    if card is None:
        st.caption(f"Nothing checked yet: {count_of(len(waiting), 'estimate')} waiting for three "
                   "trading days to pass." if len(waiting) else
                   "No estimates saved yet. They're saved whenever the app reads the news.")
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Checked", card["checked"])
        m2.metric("Got the direction right", f"{card['right']:.0%}",
                  help="Share of estimates where the stock moved the way the news pointed. "
                       "A coin flip would get about half.")
        m3.metric("Average estimate", f"±{card['estimated']:.1f}%",
                  help="The average size of the estimated moves")
        m4.metric("Average real move", fmt_pct(card["actual"], 1),
                  help="The average move in the direction the estimates pointed. Negative "
                       "means the stocks went the other way.")
        if card["scale"] is not None:
            st.caption(f"So far, stocks moved {card['scale']:.2f} times as far as estimated, "
                       "counting moves the other way as negative.")

        record_chart(track_record.counted(log), colors)

        levels = track_record.by(log, "severity")
        levels.index = pd.Index([f"{s} · {news.SEVERITY[s]}" for s in levels.index], name="Severity")
        levels["Right direction"] *= 100
        readers = track_record.by([e | {"who": reader_label(e)} for e in log], "who")
        readers.index.name = "Read by"
        readers["Right direction"] *= 100
        config = {
            "Right direction": st.column_config.NumberColumn(format="%.0f%%"),
            "Estimated move": st.column_config.NumberColumn(format="±%.1f%%"),
        }
        mine = {"Actual move the expected way": 1}
        st.markdown("**By severity**")
        st.caption("If the actual moves run smaller or bigger than the estimates at some "
                   "level, the scale for that level is off.")
        st.dataframe(signed(levels, mine, dark), width="stretch", column_config=config)
        factors = track_record.scale_factors(log)
        kinds = track_record.by(log, "kind")
        kinds["Right direction"] *= 100
        if factors:
            kinds["Scale"] = [factors.get(k, factors["*"]) for k in kinds.index]
        kinds.index = pd.Index([news.KINDS.get(k, k) for k in kinds.index], name="Kind of news")
        st.markdown("**By kind of news**")
        st.caption("Once the estimates can be scaled, each kind of news gets its own scale. A "
                   "kind with only a few checked estimates stays close to the overall scale.")
        st.dataframe(signed(kinds.sort_values("Checked", ascending=False), mine, dark), width="stretch",
                     column_config=config | {"Scale": st.column_config.NumberColumn(format="%.2f×")})
        if len(readers) > 1:
            st.markdown("**By reader**")
            st.dataframe(signed(readers, mine, dark), width="stretch", column_config=config)

        factor = factors["*"] if factors else None
        if factor:
            st.toggle(f"Scale the estimates to match this record: {factor:.2f}× overall, "
                      "adjusted for each kind of news", key="use_record",
                      value=bool(storage.load_settings().get("use_track_record")),
                      on_change=lambda: storage.save_settings(use_track_record=st.session_state["use_record"]),
                      help="Multiplies the expected moves in the News impact tab. The record "
                           "keeps the unscaled estimates, so it isn't checking itself.")
        elif card["checked"] < track_record.MIN_TO_SCALE:
            st.caption(f"Once {track_record.MIN_TO_SCALE} estimates have been checked "
                       f"({card['checked']} so far), you can scale the estimates to match this record.")
        else:
            st.caption("On average the estimates haven't pointed the right way, so scaling them "
                       "wouldn't help.")

        done = pd.DataFrame([e for e in log if e.get("actual") is not None]).sort_values(
            ["start", "ticker"], ascending=[False, True])
        result = done.apply(lambda e: "Not counted" if e["reported"] else
                            "Right direction" if e["actual"] * e["direction"] > 0 else
                            "Wrong direction", axis=1)
        st.markdown("**Checked estimates**")
        st.dataframe(
            signed(pd.DataFrame({"From": pd.to_datetime(done["start"]), "To": pd.to_datetime(done["end"]),
                                 "Ticker": done["ticker"], "Event": done["title"],
                                 "Kind": done["kind"].map(news.KINDS), "Severity": done["severity"],
                                 "Estimate": done["base"], "Actual": done["actual"], "Result": result}),
                   {"Estimate": 1, "Actual": 1}, dark, colored=("Actual",)),
            hide_index=True, width="stretch",
            column_config={
                "From": st.column_config.DateColumn(format="MMM D", help="The close before the news"),
                "To": st.column_config.DateColumn(format="MMM D", help="Three trading days later"),
                "Event": st.column_config.TextColumn(width="large"),
                "Severity": st.column_config.NumberColumn(width="small"),
            },
        )

    if len(waiting):
        with st.expander(f"Waiting to be checked ({len(waiting)})", expanded=card is None):
            waiting = waiting.sort_values(["start", "ticker"], ascending=[False, True])
            st.dataframe(
                signed(pd.DataFrame({"From": pd.to_datetime(waiting["start"]), "Ticker": waiting["ticker"],
                                     "Event": waiting["title"], "Estimate": waiting["base"],
                                     "Checked after": pd.to_datetime(waiting["start"])
                                     + pd.offsets.BDay(track_record.HORIZON)}),
                       {"Estimate": 1}),
                hide_index=True, width="stretch",
                column_config={
                    "From": st.column_config.DateColumn(format="MMM D", help="The close before the news"),
                    "Checked after": st.column_config.DateColumn(
                        format="MMM D", help="About three trading days later (holidays push it back)"),
                    "Event": st.column_config.TextColumn(width="large"),
                },
            )

    if log:
        st.download_button("Download the record as CSV", record_csv(log),
                           file_name=f"sev-stocks-track-record-{ny_now():%Y-%m-%d}.csv", mime="text/csv",
                           icon=":material/download:")
        st.caption(f"{count_of(len(log), 'estimate')} saved in {track_record.where()}.")


def record_csv(log: list[dict]) -> bytes:
    """Every saved estimate, one a row, oldest first."""
    columns = ["start", "end", "ticker", "company", "kind", "direction", "severity", "title", "base",
               "actual", "reported", "reader", "model", "link", "saved", "checked"]
    table = pd.DataFrame(log).reindex(columns=columns).rename(columns={
        "start": "from", "end": "to", "base": "estimate %", "actual": "actual %"})
    return table.to_csv(index=False).encode()
