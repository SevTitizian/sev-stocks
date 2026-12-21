"""Which stocks are moving unusually today, and the headlines that might say why.

A move is unusual when it's more than twice the stock's typical daily move.
The likely reasons are the news events from the last few days, plus headlines
that report the move itself, since those usually name the cause ("Lam Research
jumps as chip rally extends").

Nothing here uses Streamlit.
"""

from __future__ import annotations

import pandas as pd

from stocks import estimates, keyword_reader, news

THRESHOLD = 2.0    # times the stock's typical daily move
WINDOW_DAYS = 3    # how recent a headline must be to explain today's move


def board(view: pd.DataFrame, data: pd.DataFrame, hist: pd.DataFrame,
          threshold: float = THRESHOLD) -> pd.DataFrame:
    """Every stock in `view` with its move today measured in usual days,
    biggest first: "Usual day" (its typical daily move, percent), "Times usual"
    (today's move divided by that), "Sector today" (the cap-weighted move of the
    other top-50 stocks in its sector), "Own move" (the part of today's move its
    sector doesn't explain: its move minus the sector's, or all of it when no
    other top-50 stock shares its sector) and "Unusual" (more than `threshold`
    usual days)."""
    top = data[data["Top 50"]] if "Top 50" in data else data
    rows = []
    for _, stock in view.iterrows():
        sigma = estimates.typical_move(hist[stock["Ticker"]]) if stock["Ticker"] in hist else 2.0
        peers = top[(top["Sector"] == stock["Sector"]) & (top["Ticker"] != stock["Ticker"])]
        weights = peers["Market Cap"].fillna(0)
        sector = float((peers["Day %"] * weights).sum() / weights.sum()) if weights.sum() else None
        rows.append({"Ticker": stock["Ticker"], "Company": stock["Company"], "Sector": stock["Sector"],
                     "Day %": stock["Day %"], "Usual day": sigma,
                     "Times usual": stock["Day %"] / sigma if sigma else 0.0, "Sector today": sector,
                     "Own move": stock["Day %"] - (sector or 0.0)})
    table = pd.DataFrame(rows, columns=["Ticker", "Company", "Sector", "Day %", "Usual day",
                                        "Times usual", "Sector today", "Own move"])
    table["Unusual"] = table["Times usual"].abs() > threshold
    return table.sort_values("Times usual", key=abs, ascending=False, ignore_index=True)


def reasons(articles: list[news.Article], reading: news.Reading, ticker: str, company: str,
            now: pd.Timestamp, days: int = WINDOW_DAYS) -> dict:
    """Headlines from the last `days` days that might explain a move.

    "events": news events with a story that recent, "reports": other headlines
    that report the stock's own move, "latest": the newest headlines, given only
    when neither of the others found anything."""
    since = now - pd.Timedelta(days=days)
    recent = [a for a in articles if a.published >= since]
    events = [e for e in reading.events if any(a.published >= since for a in e.articles)]
    used = {a.id for e in events for a in e.articles}
    reports = [a for a in recent if a.id not in used and keyword_reader.reports_own_move(a.title, ticker, company)]
    latest = [] if events or reports else recent[:3]
    return {"events": events, "reports": reports, "latest": latest}
