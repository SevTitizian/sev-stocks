"""tabs/news_impact.py: the News impact tab, reading the made-up headlines
with keyword matching and with a fake Claude."""

import json

import anthropic

from helpers import NEWS, App, FakeClaude, claude_response, status_error
from stocks import claude_reader, track_record
from tabs import news_impact


def fake_claude() -> FakeClaude:
    """Reads every stock's first headline as major good news."""
    return FakeClaude(claude_response({
        "events": [{"title": "Fake event", "kind": "contract", "direction": "up", "severity": 4,
                    "articles": [1], "why": "Because."}],
        "summary": "Costs $5 to $6."}))


def test_keyword_matching_reads_the_news_by_itself(market):
    app = App()
    at = app.run(NEWS)
    state = at.session_state["news"]
    assert state["time"] is not None and len(state["items"]) == 50
    assert any("ant auth login" in c.value for c in at.caption)
    assert not [s for s in at.selectbox if s.key == "model"]          # no model to pick without Claude
    assert at.button(key="news_scan").label == "Scan again"
    impact = app.table("Expected")
    with_news = impact.dropna(subset=["Expected"])
    assert set(with_news["Ticker"]) == {"ARKA", "BELA", "CORA"}
    assert list(impact["Ticker"][:3]) == list(with_news.sort_values("Expected", key=abs, ascending=False)["Ticker"])
    bars = {t["name"]: set(t["y"]) for c in app.charts() for t in c["data"]
            if t["type"] == "bar" and t["name"].startswith("Expected")}
    assert bars == {"Expected rise": {"ARKA"}, "Expected drop": {"BELA", "CORA"}}
    toasts = [t.value for t in at.toast]
    assert toasts and all("BELA" in t for t in toasts)                 # the major story pops up


def test_a_stocks_headlines(market):
    app = App()
    at = app.run(NEWS)
    at.selectbox(key="news_pick").set_value("ARKA · Arkora Inc.")
    app.run(NEWS)
    m = app.metrics()
    assert m["Expected move"].startswith("+") and m["Status"] == "Priced in"
    assert {"Moved since the news", "Typical daily move"} <= set(m)
    assert any(i.value.startswith("Reports earnings") for i in at.info)   # it reports tomorrow
    text = app.text()
    assert "Pentagon contract" in text and "2 headlines from the last two weeks, read by keyword matching." in text
    assert [e.label for e in at.expander] == ["Other headlines (1)"]     # the move itself isn't an event
    marks = {t.get("name") for c in app.charts() for t in c["data"]}
    assert {"Price", "Good news"} <= marks                               # the news, marked on the price chart
    assert not at.toast                                                  # no repeat notice


def test_a_stock_with_no_news_events(market):
    app = App()
    at = app.run(NEWS)
    at.selectbox(key="news_pick").set_value("DUNA · Dunora Inc.")
    app.run(NEWS)
    m = app.metrics()
    assert (m["Expected move"], m["Status"]) == ("None", "No news events")
    assert "1 headline from the last two weeks" in app.text()


def test_claude_reads_only_when_asked(market, monkeypatch, data_dir):
    claude = fake_claude()
    monkeypatch.setattr(claude_reader, "claude_client", lambda: claude)
    app = App()
    at = app.run(NEWS)
    assert at.session_state["news"]["time"] is None and not claude.calls   # waits for the button
    assert "Claude reads the headlines only when you press the button." in app.text()
    picker = at.selectbox(key="model")
    assert picker.value == "claude-opus-5-5"
    assert [o.split(" · ")[0] for o in picker.options] == list(claude_reader.MODELS.values())
    assert all("a scan" in o for o in picker.options)                     # with what a scan costs
    picker.set_value("claude-haiku-5-5")
    app.run(NEWS)
    assert json.loads((data_dir / "settings.json").read_text())["model"] == "claude-haiku-5-5"

    at.button(key="news_scan").click()
    app.run(NEWS)
    assert claude.models == ["claude-haiku-5-5"] * 4                    # only the stocks with headlines
    assert all(e["model"] == "claude-haiku-5-5" for e in track_record.entries())
    toasts = [t.value for t in at.toast]                                # three at most, then a count
    assert [t.split("**")[1] for t in toasts[:3]] == ["ARKA", "BELA", "CORA"]
    assert toasts[3].startswith("…and 1 more major story.") and len(toasts) == 4
    assert any(c.value.startswith("Scanned at") and "Claude read 4 stocks" in c.value for c in at.caption)
    assert at.button(key="news_scan").label == "Scan again"

    at.button(key="news_scan").click()
    app.run(NEWS)
    assert len(claude.calls) == 4 and not at.toast                      # same headlines: no new calls

    at.selectbox(key="news_pick").set_value("ARKA · Arkora Inc.")
    app.run(NEWS)
    assert r"\$5 to \$6" in app.text()                                  # dollar signs escaped for markdown

    again = App()                                                       # a new visit remembers the model
    again.run(NEWS)
    assert again.at.selectbox(key="model").value == "claude-haiku-5-5"


def test_keywords_take_over_when_claude_turns_the_sign_in_down(market, monkeypatch):
    claude = FakeClaude(status_error(anthropic.AuthenticationError, 401))
    monkeypatch.setattr(claude_reader, "claude_client", lambda: claude)
    app = App()
    at = app.run(NEWS)
    at.button(key="news_scan").click()
    app.run(NEWS)
    assert 1 <= len(claude.calls) <= 4                                  # it stops asking once it knows
    assert any(w.value.startswith("Keyword matching was used for") for w in at.warning)
    assert set(app.table("Expected").dropna(subset=["Expected"])["Ticker"]) == {"ARKA", "BELA", "CORA"}


def test_the_note_on_scaled_estimates():
    assert news_impact.scale_note(1.2) == ("Estimates are scaled by 1.20× to match the track "
                                           "record (see the Track record tab).")
    note = news_impact.scale_note({"*": 1.2, "contract": 1.45, "legal": 0.8, "product": 1.2})
    assert note.startswith("Estimates are scaled by 1.20× to match the track record, and by kind "
                           "of news: contract 1.45×, legal or regulatory 0.80× (see")
