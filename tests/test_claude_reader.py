"""The Claude reader, with a fake client: no network, no credentials, no cost."""

import json
import time
from types import SimpleNamespace as NS

import anthropic
import httpx2 as httpx           # the HTTP library this SDK version uses
import pandas as pd
import pytest

import news_impact as news

NOW = pd.Timestamp.now(tz="UTC")
ARTICLES = [
    news.Article(f"id{i}", title, "Reuters", f"https://example.com/{i}", NOW - pd.Timedelta(hours=i), ("NVDA",))
    for i, title in enumerate([
        "Nvidia beats estimates and raises outlook",
        "Nvidia wins $5 billion Pentagon contract",
        "Analyst trims Nvidia price target",
    ])
]
STOCK = {"Ticker": "NVDA", "Company": "Nvidia", "Sector": "Information Technology", "Market Cap": 4.5e12}
ANSWER = {
    "events": [
        {"title": "Beat and raise", "kind": "earnings", "direction": "up", "severity": 3,
         "articles": [1, 1, 99], "why": " Results topped forecasts. "},
        {"title": "Pentagon deal", "kind": "contract", "direction": "up", "severity": 2,
         "articles": [2], "why": "Adds revenue."},
        {"title": "bad numbers", "kind": "analyst", "direction": "down", "severity": 1,
         "articles": [42], "why": "no valid article, dropped"},
        {"title": "bad severity", "kind": "analyst", "direction": "down", "severity": 9,
         "articles": [3], "why": "dropped"},
        {"title": "odd kind", "kind": "weather", "direction": "down", "severity": 1,
         "articles": [3], "why": "kept as other"},
        {"title": "missing why", "kind": "analyst", "direction": "down", "severity": 1, "articles": [3]},
    ],
    "summary": " Strong quarter. ",
}


def response(text=None, stop="end_turn"):
    content = [NS(type="thinking", thinking=""),
               NS(type="text", text=text if text is not None else json.dumps(ANSWER))]
    usage = NS(input_tokens=900, output_tokens=700, cache_creation_input_tokens=650, cache_read_input_tokens=0)
    return NS(stop_reason=stop, content=content, usage=usage)


class FakeClient:
    """Stands in for anthropic.Anthropic: returns (or raises) `result` for every request."""

    def __init__(self, result):
        self.result, self.calls = result, []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def status_error(cls, code, message="nope"):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message, response=httpx.Response(code, request=request), body=None)


def read(client, articles=ARTICLES, **kwargs):
    return news.read_with_claude(client, articles, "NVDA", "Nvidia", "Information Technology", 4.5e12, **kwargs)


def test_parses_the_answer():
    client = FakeClient(response())
    r = read(client)
    assert [(e.kind, e.direction, e.severity) for e in r.events] == [
        ("earnings", 1, 3), ("contract", 1, 2), ("other", -1, 1)]          # invalid ones dropped
    assert [a.id for a in r.events[0].articles] == ["id0"]                # deduped, unknown numbers dropped
    assert r.summary == "Strong quarter." and r.events[0].why == "Results topped forecasts."
    assert r.reader == "claude" and r.model == "claude-opus-5-5"
    assert r.usage == {"calls": 1, "input": 900, "output": 700, "cache_write": 650, "cache_read": 0}


def test_request_shape():
    client = FakeClient(response())
    read(client)
    kw = client.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["max_tokens"] == 16000
    assert kw["output_config"]["effort"] == "low"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["fallbacks"] == "default"
    assert "thinking" not in kw and "temperature" not in kw
    prompt = kw["messages"][0]["content"]
    assert "1. " in prompt and "Nvidia wins $5 billion Pentagon contract" in prompt


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "claude-opus-4-8"])
def test_no_fallbacks_where_unsupported(model):
    client = FakeClient(response())
    read(client, model=model)
    assert "fallbacks" not in client.calls[0] and "betas" not in client.calls[0]
    assert client.calls[0]["model"] == model


def test_cost():
    usage = {"input": 900, "output": 700, "cache_write": 650, "cache_read": 1000}
    assert news.cost(usage) == pytest.approx((900 * 4 + 650 * 4 * 1.25 + 1000 * 4 * 0.1 + 700 * 20) / 1e6)
    assert news.cost(usage, "claude-haiku-5-5") == pytest.approx(
        (900 * 0.1 + 650 * 0.1 * 1.25 + 1000 * 0.1 * 0.1 + 700 * 0.5) / 1e6)
    assert news.cost({"input": 5}, "claude-opus-4-8") is None          # price not known
    assert news.scan_cost_estimate(50) == pytest.approx(50 * 1500 * (4 + 20) / 1e6)
    assert news.scan_cost_estimate(50, "claude-made-up") is None


def test_cache(data_dir):
    first = read(FakeClient(response()))
    assert json.loads(news.CACHE.read_text()) and not news.CACHE.with_suffix(".tmp").exists()

    unused = FakeClient(AssertionError("should not be called"))
    again = read(unused)
    assert not unused.calls and again.usage == {}
    assert ([(e.kind, e.severity, [a.id for a in e.articles]) for e in again.events]
            == [(e.kind, e.severity, [a.id for a in e.articles]) for e in first.events])
    assert again.summary == first.summary

    news._cache = None                                     # as if the app restarted
    assert len(read(unused).events) == 3 and not unused.calls

    assert read(FakeClient(response()), ARTICLES[:2]).usage["calls"] == 1     # new headlines
    assert read(FakeClient(response()), model="claude-haiku-5-5").usage["calls"] == 1   # another model


@pytest.mark.parametrize("result, error", [
    (response(stop="refusal"), news.ReadError),
    (response(stop="max_tokens"), news.ReadError),
    (response(text="{oops"), news.ReadError),
    (status_error(anthropic.AuthenticationError, 401), news.ClaudeUnavailable),
    (status_error(anthropic.PermissionDeniedError, 403), news.ClaudeUnavailable),
    (status_error(anthropic.NotFoundError, 404), news.ClaudeUnavailable),
    (status_error(anthropic.BadRequestError, 400, "credit balance is too low"), news.ClaudeUnavailable),
    (status_error(anthropic.PaymentRequiredError, 402), news.ClaudeUnavailable),
    (anthropic.CredentialsError("profile file is corrupt"), news.ClaudeUnavailable),
    (status_error(anthropic.RateLimitError, 429), news.ReadError),
    (status_error(anthropic.InternalServerError, 500), news.ReadError),
    (status_error(anthropic.APIStatusError, 529), news.ReadError),
    (anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")), news.ReadError),
    (anthropic.RetryableError("odd"), news.ReadError),
], ids=["refusal", "cut off", "not JSON", "bad key", "no access", "bad model", "no credits (400)",
        "no credits (402)", "sign-in unreadable", "rate limit", "server error", "overloaded",
        "offline", "other SDK error"])
def test_errors(result, error):
    with pytest.raises(news.ReadError) as raised:
        read(FakeClient(result), ARTICLES[1:])
    assert type(raised.value) is error and str(raised.value)


def test_read_falls_back_to_keywords():
    r = news.read(ARTICLES[1:], STOCK, FakeClient(response(stop="refusal")))
    assert r.reader == "keywords" and r.note
    with pytest.raises(news.ClaudeUnavailable):
        news.read(ARTICLES[1:], STOCK, FakeClient(status_error(anthropic.AuthenticationError, 401)))


def test_scan_stops_asking_claude_after_a_sign_in_error(monkeypatch):
    monkeypatch.setattr(news, "fetch_news", lambda ticker, *a, **k: [
        news.Article(f"{ticker}-1", f"{ticker} beats estimates", "X", "u", NOW, (ticker,))])
    stocks = [dict(STOCK, Ticker=t, Company=t) for t in ("AAA", "BBB", "CCC", "DDD", "EEE")]
    client = FakeClient(status_error(anthropic.AuthenticationError, 401))
    out = list(news.scan(stocks, client, workers=1))
    assert sorted(t for t, *_ in out) == ["AAA", "BBB", "CCC", "DDD", "EEE"]
    assert len(client.calls) == 1
    assert all(r.reader == "keywords" and "sign-in" in r.note and r.events for *_, r in out)


def test_scan_passes_the_model(monkeypatch):
    monkeypatch.setattr(news, "fetch_news", lambda ticker, *a, **k: ARTICLES)
    client = FakeClient(response())
    [(_, _, reading)] = list(news.scan([STOCK], client, "claude-sonnet-5-5"))
    assert client.calls[0]["model"] == "claude-sonnet-5-5" and reading.model == "claude-sonnet-5-5"


def test_scan_survives_a_news_error(monkeypatch):
    def broken(ticker, *a, **k):
        raise ConnectionError("offline")
    monkeypatch.setattr(news, "fetch_news", broken)
    [(ticker, articles, reading)] = list(news.scan([STOCK], None))
    assert ticker == "NVDA" and articles == [] and "ConnectionError" in reading.note


def test_closing_a_scan_returns_at_once(monkeypatch):
    monkeypatch.setattr(news, "fetch_news", lambda ticker, *a, **k: (time.sleep(0.2), [])[1])
    scan = news.scan([dict(STOCK, Ticker=f"T{i}") for i in range(40)], None, workers=4)
    next(scan)
    start = time.time()
    scan.close()
    assert time.time() - start < 1
