"""tabs/why_its_moving.py: the Why it's moving tab, on the made-up market,
where only ARKA is moving far more than usual."""

from helpers import MOVING, NEWS, App, FakeClaude, claude_response
from stocks import claude_reader


def test_unusual_moves_and_their_headlines(market):
    app = App()
    app.run(MOVING)
    assert list(app.table("Times usual")["Ticker"]) == ["ARKA"]
    text = app.text()
    assert "Pentagon contract" in text and "times its usual day" in text
    assert "Headlines about the move" in text and "Jump 9%" in text


def test_nothing_unusual(market):
    app = App()
    at = app.run(MOVING)
    next(m for m in at.sidebar.multiselect if m.label == "Sectors").set_value(["Energy"])
    app.run(MOVING)
    assert any(i.value.startswith("Nothing here is moving more than twice") for i in at.info)
    assert len(app.table("Times usual")) == 3                          # the three biggest moves instead


def test_never_asks_claude_by_itself(market, monkeypatch):
    claude = FakeClaude(claude_response({"events": [], "summary": ""}))
    monkeypatch.setattr(claude_reader, "claude_client", lambda: claude)
    app = App()
    app.run(MOVING)
    assert not claude.calls and "Pentagon contract" in app.text()     # read with keywords, for free


def test_uses_claudes_reading_after_a_scan(market, monkeypatch):
    claude = FakeClaude(claude_response({
        "events": [{"title": "Fake event", "kind": "contract", "direction": "up", "severity": 4,
                    "articles": [1], "why": "Because."}], "summary": ""}))
    monkeypatch.setattr(claude_reader, "claude_client", lambda: claude)
    app = App()
    at = app.run(NEWS)
    at.button(key="news_scan").click()
    app.run(NEWS)
    app.run(MOVING)
    assert "Fake event" in app.text()
