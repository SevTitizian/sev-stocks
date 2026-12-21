"""stocks/claude_reader.py: reading headlines with Claude, through a fake
client: no network, no credentials, no cost."""

import json
from types import SimpleNamespace as NS

import anthropic
import httpx2 as httpx           # the HTTP library this version of the anthropic SDK uses
import pandas as pd
import pytest

from helpers import FakeClaude, claude_response, status_error
from stocks import claude_reader
from stocks.claude_reader import ClaudeUnavailable, ReadError
from stocks.news import Article

NOW = pd.Timestamp.now(tz="UTC")
ARTICLES = [
    Article(f"id{i}", title, "Reuters", f"https://example.com/{i}", NOW - pd.Timedelta(hours=i), ("NVDA",))
    for i, title in enumerate([
        "Nvidia beats estimates and raises outlook",
        "Nvidia wins $5 billion Pentagon contract",
        "Analyst trims Nvidia price target",
    ])
]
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


def response(**changes):
    return claude_response(ANSWER, **changes)


def read(client, articles=ARTICLES, **kwargs):
    return claude_reader.read_with_claude(client, articles, "NVDA", "Nvidia", "Information Technology",
                                          4.5e12, **kwargs)


def test_parses_the_answer():
    r = read(FakeClaude(response()))
    assert [(e.kind, e.direction, e.severity) for e in r.events] == [
        ("earnings", 1, 3), ("contract", 1, 2), ("other", -1, 1)]          # invalid ones dropped
    assert [a.id for a in r.events[0].articles] == ["id0"]                # deduped, unknown numbers dropped
    assert r.summary == "Strong quarter." and r.events[0].why == "Results topped forecasts."
    assert r.reader == "claude" and r.model == "claude-opus-5-5"
    assert r.usage == {"calls": 1, "input": 900, "output": 700, "cache_write": 650, "cache_read": 0}


def test_request_shape():
    client = FakeClaude(response())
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
    client = FakeClaude(response())
    read(client, model=model)
    assert "fallbacks" not in client.calls[0] and "betas" not in client.calls[0]
    assert client.calls[0]["model"] == model


def test_no_headlines_no_request():
    client = FakeClaude(response())
    assert read(client, []).events == [] and not client.calls


def test_cost():
    usage = {"input": 900, "output": 700, "cache_write": 650, "cache_read": 1000}
    assert claude_reader.cost(usage) == pytest.approx((900 * 4 + 650 * 4 * 1.25 + 1000 * 4 * 0.1 + 700 * 20) / 1e6)
    assert claude_reader.cost(usage, "claude-haiku-5-5") == pytest.approx(
        (900 * 0.1 + 650 * 0.1 * 1.25 + 1000 * 0.1 * 0.1 + 700 * 0.5) / 1e6)
    assert claude_reader.cost({"input": 5}, "claude-opus-4-8") is None          # price not known
    assert claude_reader.scan_cost_estimate(50) == pytest.approx(50 * 1500 * (4 + 20) / 1e6)
    assert claude_reader.scan_cost_estimate(50, "claude-made-up") is None


def test_the_models_offered_have_prices():
    assert set(claude_reader.MODELS) <= set(claude_reader.PRICES)
    assert claude_reader.CLAUDE_MODEL == "claude-opus-5-5"


def test_answers_are_saved(data_dir):
    first = read(FakeClaude(response()))
    assert json.loads((data_dir / claude_reader.CACHE_FILE).read_text())
    assert [p.name for p in data_dir.iterdir()] == [claude_reader.CACHE_FILE]   # no temporary file left

    unused = FakeClaude(AssertionError("should not be called"))
    again = read(unused)
    assert not unused.calls and again.usage == {}
    assert ([(e.kind, e.severity, [a.id for a in e.articles]) for e in again.events]
            == [(e.kind, e.severity, [a.id for a in e.articles]) for e in first.events])
    assert again.summary == first.summary

    claude_reader._cache = None                                # as if the app restarted
    assert len(read(unused).events) == 3 and not unused.calls

    assert read(FakeClaude(response()), ARTICLES[:2]).usage["calls"] == 1     # new headlines
    assert read(FakeClaude(response()), model="claude-haiku-5-5").usage["calls"] == 1   # another model


def test_answers_are_kept_for_a_week(data_dir):
    read(FakeClaude(response()))
    [key] = claude_reader._cache
    claude_reader._cache[key]["saved"] -= claude_reader.CACHE_DAYS * 86400 + 1
    read(FakeClaude(response()), ARTICLES[:2])                 # saving a new answer clears out old ones
    saved = json.loads((data_dir / claude_reader.CACHE_FILE).read_text())
    assert len(saved) == 1 and key not in saved


@pytest.mark.parametrize("result, error", [
    (response(stop="refusal"), ReadError),
    (response(stop="max_tokens"), ReadError),
    (claude_response("{oops"), ReadError),
    (status_error(anthropic.AuthenticationError, 401), ClaudeUnavailable),
    (status_error(anthropic.PermissionDeniedError, 403), ClaudeUnavailable),
    (status_error(anthropic.NotFoundError, 404), ClaudeUnavailable),
    (status_error(anthropic.BadRequestError, 400, "credit balance is too low"), ClaudeUnavailable),
    (status_error(anthropic.PaymentRequiredError, 402), ClaudeUnavailable),
    (anthropic.CredentialsError("profile file is corrupt"), ClaudeUnavailable),
    (status_error(anthropic.RateLimitError, 429), ReadError),
    (status_error(anthropic.InternalServerError, 500), ReadError),
    (status_error(anthropic.APIStatusError, 529), ReadError),
    (anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")), ReadError),
    (anthropic.RetryableError("odd"), ReadError),
], ids=["refusal", "cut off", "not JSON", "bad key", "no access", "bad model", "no credits (400)",
        "no credits (402)", "sign-in unreadable", "rate limit", "server error", "overloaded",
        "offline", "other SDK error"])
def test_errors(result, error):
    with pytest.raises(ReadError) as raised:
        read(FakeClaude(result), ARTICLES[1:])
    assert type(raised.value) is error and str(raised.value)


# claude_client() looks for credentials without sending a request. These
# tests swap the SDK's client for a stand-in, so they never touch the real
# sign-in on this computer.

def test_no_client_without_credentials(monkeypatch):
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: NS(api_key=None, auth_token=None, credentials=None))
    assert claude_reader.claude_client() is None


def test_a_client_with_credentials(monkeypatch):
    signed_in = NS(api_key=None, auth_token=None, credentials=object())
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: signed_in)
    assert claude_reader.claude_client() is signed_in


def test_no_client_when_the_sign_in_cant_be_read(monkeypatch):
    def unreadable(**kw):
        raise anthropic.CredentialsError("profile file is corrupt")
    monkeypatch.setattr(anthropic, "Anthropic", unreadable)
    assert claude_reader.claude_client() is None


def test_money():
    assert claude_reader._money(4.5e12) == "$4.50 trillion"
    assert claude_reader._money(2.3e11) == "$230 billion"
    assert claude_reader._money(4.2e9) == "$4.2 billion"
    assert claude_reader._money(float("nan")) == "not known"            # funds have none
