"""Upcoming earnings reports, and how far each stock moved on its past ones.

Report days are often a stock's biggest moves of the quarter, so knowing one
is coming, and how much the stock usually moves on it, is an estimate you can
make before the news is out. Dates come from Yahoo Finance via yfinance, and
are saved in earnings_dates.pkl, so a restart doesn't look them all up again
(that takes a few seconds for 50 stocks).

Nothing here uses Streamlit.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import time as clock

import pandas as pd
import yfinance as yf

from stocks import snapshot, storage
from stocks.news import NEW_YORK

KEEP_HOURS = 12        # report dates rarely change
RETRY_MINUTES = 10     # after a failed lookup
SAVED = "earnings_dates.pkl"

# ticker -> (when it was looked up, whether that worked, the dates). None until
# the saved lookups are read in.
_cache: dict[str, tuple[float, bool, pd.DataFrame]] | None = None
_lock = threading.Lock()


def _fetch(ticker: str) -> tuple[bool, pd.DataFrame]:
    """Recent and upcoming report dates, oldest first. Each row is indexed by
    the report's time in New York; past reports have a Reported EPS."""
    try:
        dates = yf.Ticker(ticker).get_earnings_dates(limit=8)
    except Exception:
        return False, pd.DataFrame()
    if dates is None or dates.empty:
        return True, pd.DataFrame()                  # e.g. a fund, which doesn't report
    dates = dates[~dates.index.duplicated()]
    index = pd.DatetimeIndex(dates.index)
    dates.index = index.tz_localize(NEW_YORK) if index.tz is None else index.tz_convert(NEW_YORK)
    return True, dates.sort_index()


def report_dates(tickers: list[str], workers: int = 8) -> dict[str, pd.DataFrame]:
    """Report dates for each ticker, looked up at most twice a day."""
    global _cache
    now = time.time()
    with _lock:
        if _cache is None:
            saved = storage.load_frames(SAVED)
            _cache = {t: (when, True, d) for t, (when, d) in saved.items()} if isinstance(saved, dict) else {}
        missing = [t for t in tickers if t not in _cache
                   or now - _cache[t][0] > (KEEP_HOURS * 3600 if _cache[t][1] else RETRY_MINUTES * 60)]
    if missing:
        from stocks import market_data  # it uses Streamlit's cache, so only when needed

        if market_data.yahoo_down():        # don't wait on Yahoo; the snapshot's dates stand in below
            found = [(False, pd.DataFrame())] * len(missing)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                found = list(pool.map(_fetch, missing))
        saved = snapshot.report_dates() if not all(ok for ok, _ in found) else {}
        for ticker, (ok, dates) in zip(missing, found):
            if not ok and ticker in saved:
                dates = saved[ticker]       # still not ok, so it's looked up again in 10 minutes
            with _lock:
                _cache[ticker] = (now, ok, dates)
        with _lock:
            try:                                     # only lookups that worked are worth keeping
                storage.save_frames(SAVED, {t: (when, d) for t, (when, ok, d) in _cache.items() if ok})
            except OSError:
                pass
    with _lock:
        return {t: _cache[t][2] for t in tickers}


def timing(when: pd.Timestamp) -> str:
    """When in the day a report comes out."""
    t = when.tz_convert(NEW_YORK).time()
    if t == clock(0, 0):
        return "time not set"
    if t < clock(9, 30):
        return "before the open"
    if t >= clock(16, 0):
        return "after the close"
    return "during the day"


def _reported(dates: pd.DataFrame) -> pd.Series:
    if "Reported EPS" in dates:
        return dates["Reported EPS"].notna()
    return pd.Series(False, index=dates.index)


def next_report(dates: pd.DataFrame | None, now: pd.Timestamp) -> pd.Timestamp | None:
    """The next report not out yet: today's or later."""
    if dates is None or dates.empty:
        return None
    today = now.tz_convert(NEW_YORK).normalize()
    upcoming = dates.index[(dates.index >= today) & ~_reported(dates)]
    return upcoming[0] if len(upcoming) else None


def last_report(dates: pd.DataFrame | None, now: pd.Timestamp, days: int = 3) -> pd.Timestamp | None:
    """The latest report that's out, if it came in the last `days` days."""
    if dates is None or dates.empty:
        return None
    out = dates.index[(dates.index <= now) & (dates.index >= now - pd.Timedelta(days=days))]
    return out[-1] if len(out) else None


def report_moves(dates: pd.DataFrame | None, closes: pd.Series, now: pd.Timestamp,
                 count: int = 4) -> list[tuple[pd.Timestamp, float]]:
    """How far the stock moved on each of its last `count` report days, newest
    first, in percent: the session after a report that came after the close,
    or the session of one before the open. A report without a time gets both."""
    if dates is None or dates.empty:
        return []
    closes = closes.dropna()
    days = closes.index
    moves = []
    for when in sorted(dates.index, reverse=True):
        day = pd.Timestamp(when.tz_convert(NEW_YORK).date())
        kind = timing(when)
        if kind == "after the close":
            first = days.searchsorted(day, side="right")        # the session after
        else:
            first = days.searchsorted(day, side="left")         # that day's session
        last = first + 1 if kind == "time not set" else first
        if first == 0 or last >= len(days):
            continue
        before, after = days[first - 1], days[last]
        if after.tz_localize(NEW_YORK) + pd.Timedelta(hours=16) > now:
            continue                                            # still trading on it
        moves.append((day, float(closes[after] / closes[before] - 1) * 100))
        if len(moves) == count:
            break
    return moves


def typical_report_move(moves: list[tuple[pd.Timestamp, float]]) -> float | None:
    """The average size of the moves, up or down."""
    return sum(abs(m) for _, m in moves) / len(moves) if moves else None
