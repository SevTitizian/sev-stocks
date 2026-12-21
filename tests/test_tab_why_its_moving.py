"""tabs/why_its_moving.py: the Why it's moving tab, on the made-up market,
where only ARKA is moving far more than usual."""

import numpy as np
import pytest

from helpers import MOVING, NEWS, App, FakeClaude, claude_response, values
from stocks import claude_reader


def test_unusual_moves_and_their_headlines(market):
    app = App()
    app.run(MOVING)
    assert list(app.table("Times usual")["Ticker"]) == ["ARKA"]
    text = app.text()
    assert "Pentagon contract" in text and "times its usual day" in text
    assert "What's being said about it" in text and "Jump 9%" in text


def test_nothing_unusual(market):
    app = App()
    at = app.run(MOVING)
    next(m for m in at.sidebar.multiselect if m.label == "Sectors").set_value(["Energy"])
    app.run(MOVING)
    assert any(c.value.startswith("A quiet day") for c in at.caption)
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


def test_the_move_split_by_sector(market):
    app = App()
    app.run(MOVING)
    row = app.table("Times usual").iloc[0]
    [chart] = [c for c in app.charts() if any(t.get("name") == "Its sector" for t in c["data"])]
    traces = {t["name"]: t for t in chart["data"]}
    assert set(traces) >= {"Its sector", "Today's move"}
    sector = values(traces["Its sector"]["x"])[-1]                     # ARKA, at the top
    # The up and down traces each leave a gap (NaN) where the other has the bar
    own = np.nansum([values(t["x"])[-1] for n, t in traces.items() if n.startswith("Its own move")])
    assert sector == pytest.approx(row["Sector today"])
    assert sector + own == pytest.approx(row["Day %"]) == values(traces["Today's move"]["x"])[-1]
