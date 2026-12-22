"""Market data saved by a scheduled job, for a copy of the app that Yahoo won't
answer.

Yahoo Finance refuses requests from some cloud servers, Streamlit Community
Cloud's among them, while it answers GitHub's. So a GitHub Action
(.github/workflows/snapshot.yml) runs `python -m stocks.daily snapshot` every
15 minutes while the market is open and saves what the app needs into the
database named by SEV_STOCKS_DATABASE_URL: the top 50 with their quotes, a
year of daily closes, each stock's headlines and its report dates. When Yahoo
won't answer the app, it shows the latest snapshot instead, and says how old
it is.

Without the database nothing here does anything, and the app works as before.
Nothing here uses Streamlit.
"""

from __future__ import annotations

import io
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from stocks.news import NEW_YORK, Article

DATABASE_ENV = "SEV_STOCKS_DATABASE_URL"    # the same database as the track record
KEEP_SECONDS = 5 * 60                        # how long a loaded snapshot is used before asking again
PARTS = ("market", "closes", "news", "earnings")

SCHEMA = """
    CREATE TABLE IF NOT EXISTS snapshot (
        name text PRIMARY KEY,
        data bytea NOT NULL,
        saved_at timestamptz NOT NULL DEFAULT now()
    )"""

_loaded: dict[str, tuple[float, tuple[bytes, pd.Timestamp] | None]] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return bool(os.environ.get(DATABASE_ENV))


def _connect():
    import psycopg

    conn = psycopg.connect(os.environ[DATABASE_ENV], autocommit=True, connect_timeout=10,
                           prepare_threshold=None)
    conn.execute(SCHEMA)
    return conn


# ---------- saving (the scheduled job) ----------

def frame_bytes(frame: pd.DataFrame) -> bytes:
    out = io.BytesIO()
    frame.to_parquet(out)
    return out.getvalue()


def bytes_frame(data: bytes) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(data))


def articles_json(news: dict[str, list[Article]]) -> bytes:
    return json.dumps({t: [{"id": a.id, "title": a.title, "publisher": a.publisher, "link": a.link,
                            "published": a.published.isoformat(), "tickers": list(a.tickers)}
                           for a in found] for t, found in news.items()}).encode()


def json_articles(data: bytes) -> dict[str, list[Article]]:
    return {t: [Article(a["id"], a["title"], a["publisher"], a["link"], pd.Timestamp(a["published"]),
                        tuple(a["tickers"])) for a in found]
            for t, found in json.loads(data).items()}


def collect(workers: int = 8) -> dict[str, bytes]:
    """Everything the app needs, straight from Yahoo. Raises if Yahoo didn't
    answer, so an old snapshot is never saved again as a new one."""
    from stocks import earnings, market_data, news

    ranked = market_data.live_ranking(attempts=3)
    tickers = list(ranked["Ticker"])
    closes = market_data.download_closes(tickers)
    if closes.empty:
        raise RuntimeError("Yahoo sent no price history")

    def headlines(ticker: str) -> list[Article]:
        try:
            return news.fetch_news(ticker)
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=workers) as pool:
        found = dict(zip(tickers, pool.map(headlines, tickers)))
        dates = dict(zip(tickers, pool.map(earnings._fetch, tickers)))
    reports = [d.assign(Ticker=t).rename_axis("When").reset_index()
               for t, (ok, d) in dates.items() if ok and not d.empty]
    return {
        "market": frame_bytes(ranked.reset_index(drop=True)),
        "closes": frame_bytes(closes),
        "news": articles_json(found),
        "earnings": frame_bytes(pd.concat(reports, ignore_index=True) if reports else pd.DataFrame()),
    }


def save(parts: dict[str, bytes]) -> None:
    """Replace the saved snapshot, all of it at once."""
    with _connect() as conn, conn.transaction():
        for name, data in parts.items():
            conn.execute("""
                INSERT INTO snapshot (name, data) VALUES (%s, %s)
                ON CONFLICT (name) DO UPDATE SET data = EXCLUDED.data, saved_at = now()""", (name, data))


# ---------- loading (the app) ----------

def _load(name: str) -> tuple[bytes, pd.Timestamp] | None:
    """A saved part and when it was saved, or None when there's no database,
    no snapshot yet, or the database doesn't answer. Kept for five minutes."""
    if not enabled():
        return None
    now = time.time()
    with _lock:
        if name in _loaded and now - _loaded[name][0] < KEEP_SECONDS:
            return _loaded[name][1]
    try:
        with _connect() as conn:
            row = conn.execute("SELECT data, saved_at FROM snapshot WHERE name = %s", (name,)).fetchone()
        found = (bytes(row[0]), pd.Timestamp(row[1]).tz_convert(NEW_YORK)) if row else None
    except Exception:
        found = None
    with _lock:
        _loaded[name] = (now, found)
    return found


def forget() -> None:
    """Load the snapshot afresh next time (the tests, and Refresh)."""
    with _lock:
        _loaded.clear()


def market() -> tuple[pd.DataFrame, pd.Timestamp] | None:
    """The top 50 with their quotes, and when they were saved."""
    found = _load("market")
    return (bytes_frame(found[0]), found[1]) if found else None


def closes() -> pd.DataFrame | None:
    found = _load("closes")
    return bytes_frame(found[0]) if found else None


def headlines(ticker: str) -> list[Article] | None:
    """The stock's headlines when the snapshot was saved; None if it has none
    for this stock (one outside the top 50)."""
    found = _load("news")
    return json_articles(found[0]).get(ticker) if found else None


def report_dates() -> dict[str, pd.DataFrame]:
    found = _load("earnings")
    if not found:
        return {}
    table = bytes_frame(found[0])
    if table.empty:
        return {}
    return {t: part.drop(columns="Ticker").set_index("When").rename_axis("Earnings Date")
            for t, part in table.groupby("Ticker")}
