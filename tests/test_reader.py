"""stocks/reader.py: reading one stock's news, or many stocks' at once, with
Claude where it can and keyword matching where it can't."""

import time

import anthropic
import pandas as pd
import pytest

from helpers import FakeClaude, claude_response, status_error
from stocks import news, reader
from stocks.claude_reader import ClaudeUnavailable
from stocks.news import Article

NOW = pd.Timestamp.now(tz="UTC")
STOCK = {"Ticker": "NVDA", "Company": "Nvidia", "Sector": "Information Technology", "Market Cap": 4.5e12}
CONTRACT = [Article("id1", "Nvidia wins $5 billion Pentagon contract", "Reuters", "https://example.com/1",
                    NOW, ("NVDA",))]
ANSWER = {"events": [{"title": "Pentagon deal", "kind": "contract", "direction": "up", "severity": 2,
                      "articles": [1], "why": "Adds revenue."}], "summary": "A big contract."}


def test_read_with_claude():
    r = reader.read(CONTRACT, STOCK, FakeClaude(claude_response(ANSWER)))
    assert r.reader == "claude" and r.summary == "A big contract." and not r.note


def test_read_without_claude():
    r = reader.read(CONTRACT, STOCK)
    assert r.reader == "keywords" and [e.kind for e in r.events] == ["contract"]


def test_read_falls_back_to_keywords():
    r = reader.read(CONTRACT, STOCK, FakeClaude(claude_response(ANSWER, stop="refusal")))
    assert r.reader == "keywords" and r.note and [e.kind for e in r.events] == ["contract"]


def test_read_says_when_claude_cant_be_used():
    with pytest.raises(ClaudeUnavailable):
        reader.read(CONTRACT, STOCK, FakeClaude(status_error(anthropic.AuthenticationError, 401)))


def test_scan_stops_asking_claude_after_a_sign_in_error(monkeypatch):
    monkeypatch.setattr(news, "fetch_news", lambda ticker, *a, **k: [
        Article(f"{ticker}-1", f"{ticker} beats estimates", "X", "u", NOW, (ticker,))])
    stocks = [dict(STOCK, Ticker=t, Company=t) for t in ("AAA", "BBB", "CCC", "DDD", "EEE")]
    client = FakeClaude(status_error(anthropic.AuthenticationError, 401))
    out = list(reader.scan(stocks, client, workers=1))
    assert sorted(t for t, *_ in out) == ["AAA", "BBB", "CCC", "DDD", "EEE"]
    assert len(client.calls) == 1
    assert all(r.reader == "keywords" and "sign-in" in r.note and r.events for *_, r in out)


def test_scan_passes_the_model(monkeypatch):
    monkeypatch.setattr(news, "fetch_news", lambda ticker, *a, **k: CONTRACT)
    client = FakeClaude(claude_response(ANSWER))
    [(_, _, reading)] = list(reader.scan([STOCK], client, "claude-sonnet-5-5"))
    assert client.models == ["claude-sonnet-5-5"] and reading.model == "claude-sonnet-5-5"


def test_scan_survives_a_news_error(monkeypatch):
    def broken(ticker, *a, **k):
        raise ConnectionError("offline")
    monkeypatch.setattr(news, "fetch_news", broken)
    [(ticker, articles, reading)] = list(reader.scan([STOCK], None))
    assert ticker == "NVDA" and articles == [] and "ConnectionError" in reading.note


def test_closing_a_scan_returns_at_once(monkeypatch):
    """A page rerun in the middle of a scan shouldn't wait for the rest of it."""
    monkeypatch.setattr(news, "fetch_news", lambda ticker, *a, **k: (time.sleep(0.2), [])[1])
    scan = reader.scan([dict(STOCK, Ticker=f"T{i}") for i in range(40)], None, workers=4)
    next(scan)
    start = time.time()
    scan.close()
    assert time.time() - start < 1
