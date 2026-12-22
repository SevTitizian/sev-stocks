"""The News impact tab: what each stock's recent news could do to its price,
and how much of that has happened already."""

from __future__ import annotations

import html
from collections import Counter

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from stocks import claude_reader, earnings, estimates, news, reader, storage
from stocks.market_data import Market
from tabs.news_scan import claude_client, current_model, news_stale, news_state, remember, scan_news
from tabs.shared import count_of, demo, fmt_pct, headline_list, how_it_works, md, ny_day, palette, signed


def fmt_range(low: float, high: float) -> str:
    """'+1.2% to +3.6%', or '-1.2% to -3.6%' for a drop (smaller move first)."""
    if high <= 0:
        low, high = high, low
    return f"{fmt_pct(low, 1)} to {fmt_pct(high, 1)}"


def expected_moves_chart(table: pd.DataFrame, up: str, down: str, ink: str, quiet: str,
                         surface: str) -> None:
    """Bars for the move each stock's news usually brings, dots for the move so far."""
    movers = table.dropna(subset=["Expected"]).head(20).sort_values("Expected")
    hover = ("<b>%{y}</b> · %{customdata[0]}<br>Expected %{customdata[1]}<br>"
             "Moved since the news: %{customdata[2]}<br>%{customdata[3]}<br>"
             "Biggest story: %{customdata[4]}<extra></extra>")
    custom = ["Company", "Range", "Moved note", "Status", "Biggest story"]
    fig = go.Figure()
    for part, color, name in ((movers[movers["Expected"] > 0], up, "Expected rise"),
                              (movers[movers["Expected"] < 0], down, "Expected drop")):
        fig.add_trace(go.Bar(
            y=part["Ticker"], x=part["Expected"], orientation="h", name=name, width=0.6,
            marker=dict(color=color, cornerradius=4), customdata=part[custom],
            hovertemplate=hover,
        ))
    fig.add_trace(go.Scatter(
        y=movers["Ticker"], x=movers["Since news"], mode="markers", name="Moved since the news",
        marker=dict(size=10, color=ink, line=dict(width=2, color=surface)),
        customdata=movers[custom], hovertemplate=hover,
    ))
    fig.update_layout(
        barmode="overlay", height=90 + 32 * len(movers), margin=dict(t=10, l=0, r=0, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        xaxis=dict(ticksuffix="%", zeroline=True, zerolinecolor=quiet, zerolinewidth=1),
        yaxis=dict(categoryorder="array", categoryarray=list(movers["Ticker"])),
    )
    st.plotly_chart(fig, width="stretch")


def moved_note(o) -> str:
    """The move since the news, in words for a tooltip."""
    if o.moved is None:
        return "not known"
    if not o.traded:
        return "not traded yet"
    if o.adjusted:
        return f"{fmt_pct(o.moved, 1)} vs the rest of the top 50"
    return f"{fmt_pct(o.moved, 1)}, market's move included (market-wide news)"


def news_price_chart(closes: pd.Series, reading, outlook, up: str, down: str, quiet: str,
                     surface: str) -> None:
    """The last month of prices, with a marker where the market could first react
    to each piece of news: ▲ above the line for good news, ▼ below it for bad."""
    days = [e.day for e in outlook.events if e.day is not None]
    end = closes.index.max()
    start = min([end - pd.DateOffset(months=1)] + [d - pd.Timedelta(days=7) for d in days])
    series = closes[closes.index >= start]
    pad = (series.max() - series.min()) * 0.06 or 1
    fig = go.Figure(go.Scatter(
        x=series.index, y=series.values, mode="lines", name="Price",
        line=dict(color=quiet, width=2), hovertemplate="%{x|%b %d}<br>$%{y:,.2f}<extra></extra>",
    ))
    marks: dict = {}
    for event, eo in zip(reading.events, outlook.events):
        if eo.day is None or eo.day < series.index[0]:
            continue
        after = series.index[series.index > eo.day]
        day = after[0] if len(after) else series.index[-1]   # not traded yet: the last close
        line = f"{html.escape(event.title)}: {fmt_range(eo.low, eo.high)}"
        marks.setdefault((day, event.direction), []).append(line)
    for direction, color, symbol, name in ((1, up, "triangle-up", "Good news"),
                                           (-1, down, "triangle-down", "Bad news")):
        points = [(day, lines) for (day, d), lines in marks.items() if d == direction]
        if not points:
            continue
        fig.add_trace(go.Scatter(
            x=[day for day, _ in points], y=[series[day] + direction * pad for day, _ in points],
            mode="markers", name=name, text=["<br>".join(lines) for _, lines in points],
            marker=dict(symbol=symbol, size=14, color=color, line=dict(width=2, color=surface)),
            hovertemplate="%{x|%b %d}<br>%{text}<extra></extra>",
        ))
    fig.update_layout(
        height=360, margin=dict(t=10, l=0, r=0, b=0), hovermode="closest",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        yaxis=dict(tickprefix="$", range=[series.min() - 2.5 * pad, series.max() + 2.5 * pad]),
    )
    st.plotly_chart(fig, width="stretch")


def earnings_note(ticker: str, closes: pd.Series) -> str | None:
    """A line about the next earnings report, if it's two weeks away or less."""
    dates = earnings.report_dates([ticker])[ticker]
    now = pd.Timestamp.now(tz=news.NEW_YORK)
    when = earnings.next_report(dates, now)
    if when is None or when - now > pd.Timedelta(days=14):
        return None
    note = f"Reports earnings {ny_day(when)}, {earnings.timing(when)}."
    typical = earnings.typical_report_move(earnings.report_moves(dates, closes, now))
    if typical:
        note += f" Its last few reports moved it about ±{typical:.1f}% on the day."
    return note


def scale_note(scale: float | dict[str, float]) -> str:
    """'Estimates are scaled by 1.20× to match the track record (contracts 1.45×, ...).'"""
    factors = scale if isinstance(scale, dict) else {"*": scale}
    note = f"Estimates are scaled by {factors['*']:.2f}× to match the track record"
    own = [f"{news.KINDS[k].lower()} {v:.2f}×" for k, v in sorted(factors.items(), key=lambda kv: -kv[1])
           if k in news.KINDS and round(v, 2) != round(factors["*"], 2)]
    if own:
        note += f", and by kind of news: {', '.join(own)}"
    return note + " (see the Track record tab)."


def news_detail(ticker: str, articles: list, reading, outlook, closes: pd.Series,
                colors: dict) -> None:
    m1, m2, m3, m4 = st.columns(4)
    has_news = bool(reading.events)
    m1.metric("Expected move", fmt_range(outlook.low, outlook.high) if has_news else "None",
              help="The typical move for news like this, scaled by how much this stock "
                   "usually moves in a day.")
    m2.metric("Moved since the news",
              fmt_pct(outlook.moved, 1) if has_news and outlook.moved is not None and outlook.traded
              else "—",
              help="Change since the close before the first story, minus the move of the "
                   "rest of the top 50 over the same days." if outlook.adjusted else
                   "Change since the close before the first story. The news is market-wide, "
                   "so the market's move is left in.")
    m3.metric("Typical daily move", f"±{outlook.sigma:.1f}%",
              help="How much the stock moved on a typical day over the last 60 trading days "
                   "(one standard deviation).")
    m4.metric("Status", outlook.status, help=estimates.STATUS_HELP[outlook.status])

    if note := earnings_note(ticker, closes):
        st.info(note, icon=":material/event:")
    if reading.summary:
        st.markdown(md(reading.summary))
    reader = "Claude" if reading.reader == "claude" else "keyword matching"
    note = f" Claude couldn't read them, so keyword matches are shown: {md(reading.note)}" \
        if reading.note else ""
    st.caption(f"{count_of(len(articles), 'headline')} from the last two weeks, read by {reader}.{note}")

    if has_news and not closes.empty:
        news_price_chart(closes, reading, outlook, colors["up"], colors["down"],
                         colors["quiet"], colors["surface"])

    pairs = sorted(zip(reading.events, outlook.events), key=lambda p: abs(p[1].expected),
                   reverse=True)
    for event, eo in pairs:
        st.divider()
        with st.container():
            badge = ":blue-badge[▲ Good news]" if event.direction > 0 else ":red-badge[▼ Bad news]"
            st.markdown(f"{badge} **{md(event.title)}**")
            facts = [news.KINDS[event.kind], news.SEVERITY[event.severity],
                     f"expected {fmt_range(eo.low, eo.high)}"]
            if eo.moved is not None:
                facts.append(f"moved {fmt_pct(eo.moved, 1)} since" + ("" if eo.adjusted else ", with the market")
                             if eo.traded else "not traded yet")
            st.caption(" · ".join(facts))
            st.markdown(md(event.why))
            st.markdown(headline_list(event.articles))

    used = {a.id for e in reading.events for a in e.articles}
    rest = [a for a in articles if a.id not in used]
    if rest:
        with st.expander(f"Other headlines ({len(rest)})"):
            st.caption("Not tied to an event: opinion pieces, roundups, or news that's "
                       "unlikely to move the stock.")
            st.markdown(headline_list(rest))


def show(view: pd.DataFrame, market: Market, dark: bool) -> None:
    colors = palette(dark)
    client = claude_client()
    state = news_state()
    model = current_model()

    how_it_works(
        "Reads each stock's latest headlines, sorts them into events like earnings, contracts, "
        "lawsuits or scandals, and estimates how far news like that usually moves a stock this "
        "jumpy. These are rough estimates, not predictions.\n\n"
        "In the chart, bars show the typical move for each stock's recent news (the 20 "
        "biggest). Dots show how far each stock has actually moved since, after taking out the "
        "rest of the top 50's move (left in for market-wide news like tariffs). No dot means "
        "the stock hasn't traded since its news.")
    if client is None:
        st.caption("This demo reads headlines by keyword (free, but it misses context). Run the "
                   "app on your own computer to have Claude read them; the README has the steps."
                   if demo() else
                   "Reading headlines by keyword (free, but it misses context). To have Claude "
                   "read them, sign in with `ant auth login` or set `ANTHROPIC_API_KEY`, then "
                   "restart. Steps are in the README.")
        left, right = st.columns([1, 5], vertical_alignment="center")
        middle = None
    else:
        left, middle, right = st.columns([1, 2, 3], vertical_alignment="bottom")

    # The button's label depends on whether a scan has run, so scan before drawing
    # it; a click is already in session state when the run starts
    pressed = st.session_state.get("news_scan", False)
    if pressed or (client is None and news_stale(state)):   # keyword matching is free
        scan_news(market, client, state, model)
    first = state["time"] is None
    left.button("Scan the news" if first else "Scan again", key="news_scan",
                type="primary" if first else "secondary")
    if middle is not None:
        options = list(claude_reader.MODELS) + ([model] if model not in claude_reader.MODELS else [])

        def label(m: str) -> str:
            estimate = claude_reader.scan_cost_estimate(len(market.stocks), m)
            name = claude_reader.MODELS.get(m, m)
            return f"{name} · about ${estimate:.2f} a scan" if estimate is not None else name

        middle.selectbox("Claude model", options, index=options.index(model), format_func=label,
                         key="model", on_change=lambda: storage.save_settings(model=st.session_state["model"]),
                         help="Stronger models read headlines more carefully and cost more. "
                              "Stocks whose headlines haven't changed are reused at no cost.")
    if state["time"] is not None:
        summary = f"Scanned at {state['time']:%I:%M %p} ET".replace(" 0", " ")
        if client is not None:
            summary += f". Claude read {count_of(state['calls'], 'stock')}"
            if model in claude_reader.PRICES:
                summary += f" for about ${state['scan_cost']:.2f} (${state['spent']:.2f} this session)"
        right.caption(summary + ".")
    elif client is not None:
        right.caption("Claude reads the headlines only when you press the button.")
    if market.scale != 1.0:
        st.caption(scale_note(market.scale))

    labels = dict(zip(view["Ticker"], view["Ticker"] + " · " + view["Company"]))
    rows, outlooks = [], {}
    for ticker in view["Ticker"]:
        if ticker not in state["items"]:
            continue
        articles, reading = state["items"][ticker]
        o = outlooks[ticker] = market.outlook(ticker, reading)
        top = max(zip(reading.events, o.events), key=lambda p: abs(p[1].expected),
                  default=(None, None))[0]
        rows.append({
            "Ticker": ticker, "Company": market.names[ticker],
            "Expected": o.expected if reading.events else None,
            "Range": fmt_range(o.low, o.high) if reading.events else "",
            "Since news": o.moved if reading.events and o.traded else None,
            "Moved note": moved_note(o) if reading.events else "not known",
            "Status": o.status, "Events": len(reading.events),
            "Biggest story": top.title if top else "",
        })

    if rows:
        notes = Counter(r.note for _, r in state["items"].values() if r.note)
        if notes:
            note, n = notes.most_common(1)[0]
            st.warning(f"Keyword matching was used for {count_of(n, 'stock')} instead of Claude. {note}")
        # Numbers even when no stock here has news (all None would be objects)
        table = pd.DataFrame(rows).astype({"Expected": float, "Since news": float})
        table = table.sort_values("Expected", key=abs, ascending=False, na_position="last",
                                  ignore_index=True)
        if table["Expected"].notna().any():
            expected_moves_chart(table, colors["up"], colors["down"], colors["ink"],
                                 colors["quiet"], colors["surface"])

        def pick_row():
            picked = st.session_state["news_table"].selection.rows
            if picked:
                st.session_state["news_pick"] = labels[table["Ticker"][picked[0]]]

        st.dataframe(
            signed(table, {"Expected": 1, "Since news": 1}, dark, colored=("Expected",)),
            hide_index=True, width="stretch", key="news_table",
            on_select=pick_row, selection_mode="single-row",
            column_order=[c for c in table.columns if c != "Moved note"],
            column_config={
                "Expected": st.column_config.NumberColumn(
                    help="Typical move for news like this, scaled by how "
                                           "much the stock usually moves in a day"),
                "Range": st.column_config.TextColumn("Likely range"),
                "Since news": st.column_config.NumberColumn(
                    "Since the news", help="Move since the first story, minus the move of the "
                                           "rest of the top 50 (left in for market-wide news)"),
                "Status": st.column_config.TextColumn(
                    help="Whether the stock has already moved the way the news suggests"),
                "Events": st.column_config.NumberColumn(width="small"),
                "Biggest story": st.column_config.TextColumn(width="large"),
            },
        )
        st.caption("Click a row for its headlines.")

    if st.session_state.get("news_pick") not in (None, *labels.values()):
        st.session_state["news_pick"] = None     # e.g. its sector was filtered out
    choice = st.selectbox("Stock", list(labels.values()), index=None, key="news_pick",
                          placeholder="Choose a stock to see its headlines")
    if not choice:
        return
    ticker = choice.split(" · ")[0]
    if ticker not in state["items"]:
        with st.spinner(f"Reading {ticker}'s headlines…"):
            stock = next(s for s in market.stocks if s["Ticker"] == ticker)
            [(_, articles, reading)] = list(reader.scan([stock], client, model))
            state["items"][ticker] = (articles, reading)
            state["spent"] += claude_reader.cost(reading.usage, model) or 0.0
        remember(market, [ticker], state)
    articles, reading = state["items"][ticker]
    o = outlooks.get(ticker) or market.outlook(ticker, reading)
    closes = estimates.closes_of(market.hist, ticker)
    news_detail(ticker, articles, reading, o, closes, colors)
