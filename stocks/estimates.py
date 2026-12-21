"""From news events to expected moves, and how far a stock has moved since.

An event's expected move is its severity times the stock's typical daily move
(the standard deviation of its last 60 daily returns), so the same news counts
for more on a jumpy stock than on a steady one. "Moved since the news" is the
change since the last close before the story, minus the rest of the top 50's
move over the same days, except for market-wide news such as tariffs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time as clock

import pandas as pd

from stocks.keyword_reader import reports_own_move
from stocks.news import NEW_YORK, Article, Reading

# How many typical days of movement news of each severity is worth. Big
# surprises such as an earnings miss often move a large stock two to four
# times its normal daily range; an analyst's price-target change rarely moves
# it one. The range shown is half to one and a half times this.
SEVERITY_SIGMAS = {1: 0.5, 2: 1.0, 3: 2.0, 4: 3.5, 5: 6.0}

STATUS_HELP = {
    "Priced in": "The stock has already moved about as far as news like this usually moves it.",
    "Partly priced in": "The stock has moved the expected way, but not as far as news like this usually moves it.",
    "Little reaction": "The stock has barely moved since the news, compared with its usual daily swings.",
    "Market disagrees": "The stock has moved the opposite way since the news.",
    "Not traded yet": "The news came out after the last close, so the market hasn't reacted yet.",
    "Mixed news": "The good and bad news roughly cancel out.",
    "No news events": "None of the recent headlines looked likely to move the stock.",
    "No price data": "There's no price history to compare against.",
}


@dataclass
class EventOutlook:
    expected: float             # typical move for news like this, percent
    low: float
    high: float
    moved: float | None         # move since the news, minus the market's, percent
    day: pd.Timestamp | None    # the last close before the news
    traded: bool                # has the market traded since the news?
    adjusted: bool = True       # was the market's move taken out of `moved`?


@dataclass
class Outlook:
    """A stock's news-implied move, and how much of it has already happened."""
    expected: float
    low: float
    high: float
    moved: float | None
    traded: bool
    sigma: float                # typical daily move, percent
    status: str
    events: list[EventOutlook]
    adjusted: bool = True       # was the market's move taken out of `moved`?


def closes_of(hist: pd.DataFrame, ticker: str) -> pd.Series:
    """One stock's daily closes. When Yahoo had none, an empty series that's
    still indexed by date, so comparing it with dates works."""
    if ticker in hist:
        return hist[ticker].dropna()
    return pd.Series(dtype=float, index=pd.DatetimeIndex([]))


def typical_move(closes: pd.Series, days: int = 60) -> float:
    """The stock's typical daily move in percent: the standard deviation of
    its last 60 daily returns."""
    returns = closes.dropna().pct_change().dropna().tail(days)
    return float(returns.std() * 100) if len(returns) >= 20 else 2.0


def last_close_before(index: pd.DatetimeIndex, when: pd.Timestamp) -> pd.Timestamp | None:
    """The last trading day whose 4 PM New York close came before `when`."""
    if len(index) == 0:
        return None
    local = index.tz_localize(NEW_YORK) if index.tz is None else index.tz_convert(NEW_YORK)
    before = index[local + pd.Timedelta(hours=16) <= when]
    return before[-1] if len(before) else None


def reaction_start(index: pd.DatetimeIndex, article: Article, ticker: str,
                   company: str = "") -> pd.Timestamp | None:
    """The close to measure the market's reaction to a story from: the last
    close before it came out. A story that reports the stock's own move and came
    out after hours is about the session that just closed, so that session's
    move counts too: measure from the close before it."""
    day = last_close_before(index, article.published)
    if day is None or not reports_own_move(article.title, ticker, company or ticker):
        return day
    t = article.published.tz_convert(NEW_YORK)
    if pd.Timestamp(t.date()) in index and clock(9, 30) <= t.time() < clock(16):
        return day                  # reported during the session it's about
    i = index.get_loc(day)
    return index[i - 1] if i > 0 else day


def _beyond_market(change: pd.Series, caps: pd.Series, ticker: str, adjust: bool) -> float:
    """`ticker`'s move in `change` minus the move of the other stocks in `caps`
    weighted by market cap, in percent (or the whole move if not adjust)."""
    others = change.drop(ticker)
    weights = caps.reindex(others.index).fillna(0)
    market = float((others * weights).sum() / weights.sum()) if adjust and weights.sum() else 0.0
    return (float(change[ticker]) - market) * 100


def move_since(hist: pd.DataFrame, prices: pd.Series, caps: pd.Series, ticker: str,
               day: pd.Timestamp | None, adjust: bool = True) -> tuple[float | None, bool]:
    """How far `ticker` has moved since the close on `day`, minus the move of
    the other stocks in `caps` (the top 50) weighted by market cap, in percent.
    Taking out the market's move keeps a broad rally or selloff from being read
    as a reaction to the news; leaving the stock itself out of the market keeps
    a giant's own jump from cancelling itself. With adjust=False the market's
    move stays in. Also says whether the market has traded since that close."""
    if day is None or ticker not in hist or ticker not in prices.index:
        return None, False
    base = hist.loc[day]
    change = (prices.reindex(base.index) / base - 1).dropna()
    if ticker not in change.index:
        return None, False
    traded = day != hist[ticker].dropna().index[-1] or abs(change[ticker]) > 1e-4
    return _beyond_market(change, caps, ticker, adjust), traded


def move_between(hist: pd.DataFrame, caps: pd.Series, ticker: str, start: pd.Timestamp,
                 end: pd.Timestamp, adjust: bool = True) -> float | None:
    """Like move_since, but from the close on `start` to the close on `end`."""
    if ticker not in hist or start not in hist.index or end not in hist.index:
        return None
    change = (hist.loc[end] / hist.loc[start] - 1).dropna()
    if ticker not in change.index:
        return None
    return _beyond_market(change, caps, ticker, adjust)


def _status(expected: float, moved: float | None, traded: bool, sigma: float) -> str:
    if abs(expected) < 0.25 * sigma:
        return "Mixed news"
    if moved is None:
        return "No price data"
    if not traded:
        return "Not traded yet"
    if abs(moved) < 0.5 * sigma:
        return "Little reaction"
    ratio = moved / expected
    return "Priced in" if ratio >= 0.75 else "Partly priced in" if ratio > 0 else "Market disagrees"


def outlook(reading: Reading, ticker: str, hist: pd.DataFrame, prices: pd.Series,
            caps: pd.Series, company: str = "", scale: float | dict[str, float] = 1.0) -> Outlook:
    """Expected moves for a stock's news events, and the move so far.

    `hist` holds daily closes (one column per ticker), `prices` the latest
    prices and `caps` market caps, both indexed by ticker. The company's name
    helps spot headlines that report the stock's own move. `scale` multiplies
    every expected move, to correct them by the track record: one number, or
    one for each kind of news with "*" for the rest (track_record.scale_factors)."""
    closes = closes_of(hist, ticker)
    sigma = typical_move(closes)
    per_event = []
    for event in reading.events:
        # News that moves the whole market (tariffs, rates) shows up in the
        # market's move too, so taking that out would hide the reaction
        adjust = event.kind != "macro"
        factor = scale.get(event.kind, scale.get("*", 1.0)) if isinstance(scale, dict) else scale
        center = event.direction * SEVERITY_SIGMAS[event.severity] * sigma * factor
        starts = [d for a in event.articles
                  if (d := reaction_start(closes.index, a, ticker, company)) is not None]
        day = min(starts) if starts else None
        moved, traded = move_since(hist, prices, caps, ticker, day, adjust)
        per_event.append(EventOutlook(center, min(0.5 * center, 1.5 * center),
                                      max(0.5 * center, 1.5 * center), moved, day, traded, adjust))
    if not per_event:
        return Outlook(0.0, 0.0, 0.0, None, False, sigma, "No news events", [])

    expected = sum(e.expected for e in per_event)
    days = [e.day for e in per_event if e.day is not None]
    adjust = any(e.adjusted for e in per_event)
    moved, traded = move_since(hist, prices, caps, ticker, min(days) if days else None, adjust)
    return Outlook(expected, sum(e.low for e in per_event), sum(e.high for e in per_event),
                   moved, traded, sigma, _status(expected, moved, traded, sigma), per_event, adjust)
