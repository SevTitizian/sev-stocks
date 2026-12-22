"""Reading the news for one stock or many at once: with Claude when it's set
up, and with keyword rules otherwise, or for any stock Claude can't read."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from stocks import news, snapshot
from stocks.claude_reader import CLAUDE_MODEL, ClaudeUnavailable, ReadError, read_with_claude
from stocks.keyword_reader import read_with_keywords
from stocks.news import Article, Reading


def read(articles: list[Article], stock: dict, client=None, model: str = CLAUDE_MODEL) -> Reading:
    """Turn a stock's headlines into events: with Claude if a client is given,
    falling back to keywords for this stock if Claude can't read them.

    `stock` has Ticker, Company, Sector and Market Cap. Raises ClaudeUnavailable
    when Claude can't be used at all."""
    ticker, company, cap = stock["Ticker"], stock["Company"], stock["Market Cap"]
    if client is not None:
        try:
            return read_with_claude(client, articles, ticker, company, stock["Sector"], cap, model)
        except ClaudeUnavailable:
            raise
        except ReadError as e:
            reading = read_with_keywords(articles, ticker, company, cap)
            reading.note = str(e)
            return reading
    return read_with_keywords(articles, ticker, company, cap)


def headlines(ticker: str) -> list[Article]:
    """The stock's latest headlines from Yahoo, or from the snapshot (see
    stocks/snapshot.py) when Yahoo won't answer this server."""
    from stocks import market_data  # it uses Streamlit's cache, so only when needed

    saved = snapshot.headlines(ticker) if snapshot.enabled() else None
    if saved is not None and market_data.yahoo_down():
        return saved
    try:
        return news.fetch_news(ticker)
    except Exception:
        if saved is not None:
            return saved
        raise


def scan(stocks: list[dict], client=None, model: str = CLAUDE_MODEL, workers: int = 8):
    """Fetch and read the news for many stocks at once.

    Yields (ticker, articles, reading) as each stock finishes. If Claude turns
    out to be unusable (rejected credentials, no credits), the rest are read
    with keywords and their readings' note says why."""
    stop_claude = threading.Event()
    problem: list[str] = []

    def work(stock: dict):
        try:
            articles = headlines(stock["Ticker"])
        except Exception as e:
            return stock["Ticker"], [], Reading([], note=f"Couldn't load the news ({type(e).__name__}).")
        if client is not None and not stop_claude.is_set():
            try:
                return stock["Ticker"], articles, read(articles, stock, client, model)
            except ClaudeUnavailable as e:
                stop_claude.set()
                problem.append(str(e))
        reading = read(articles, stock)
        if problem:
            reading.note = problem[0]
        return stock["Ticker"], articles, reading

    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        for future in as_completed([pool.submit(work, s) for s in stocks]):
            yield future.result()
    finally:
        # If the page reruns mid-scan, drop the stocks not started yet
        pool.shutdown(wait=False, cancel_futures=True)
