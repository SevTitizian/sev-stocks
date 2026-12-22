"""tabs/track_record.py: the Track record tab, with estimates saved by the
app as it reads the made-up headlines, and older ones put in the log by hand."""

import io
import json

import pandas as pd
import pytest

import fake_market
from helpers import NEWS, RECORD, App
from stocks import estimates, news, storage
from stocks import track_record as tr
from tabs import track_record as track_record_tab

pytestmark = pytest.mark.usefixtures("backend")      # on the JSON file and on Postgres


def seed(count: int = 24) -> pd.DatetimeIndex:
    """Save `count` estimates from 10 or more sessions ago, ready to be
    checked. The sixth one's headline reported the move, so it isn't counted."""
    days = fake_market.trading_days()
    entries = []
    for i in range(count):
        ticker, severity, direction = fake_market.COMPANIES[i % 12][0], 1 + i % 5, 1 if i % 2 == 0 else -1
        entries.append({
            "ticker": ticker, "company": ticker, "kind": "macro" if i % 8 == 0 else "contract",
            "direction": direction, "severity": severity, "title": f"Story <{i}> about $5",
            "link": "https://example.com", "start": days[-10 - i].strftime("%Y-%m-%d"), "sigma": 2.0,
            "adjusted": i % 8 != 0, "reported": i == 5, "reader": "claude" if i % 3 else "keywords",
            "model": "claude-opus-5-5" if i % 3 else "", "saved": "2026-01-01T00:00:00+00:00",
            "base": direction * estimates.SEVERITY_SIGMAS[severity] * 2.0})
    tr._save(entries)
    return days


def test_no_estimates_yet(market, monkeypatch):
    monkeypatch.setattr(news, "fetch_news", lambda *a, **k: [])         # no headlines at all
    app = App()
    app.run(RECORD)
    assert "No estimates saved yet. They're saved whenever the app reads the news." in app.text()


def test_estimates_wait_three_sessions(market):
    app = App()
    at = app.run(RECORD)
    assert {e["ticker"] for e in tr.entries()} == {"ARKA", "BELA", "CORA"}   # saved as the tab read the news
    assert "Nothing checked yet: 3 estimates waiting for three trading days to pass." in app.text()
    assert [e.label for e in at.expander] == ["Waiting to be checked (3)"]


def test_the_scorecard(market):
    days = seed()
    app = App()
    at = app.run(RECORD)
    seeded = [e for e in tr.entries() if e["title"].startswith("Story")]
    assert len(seeded) == 24 and all(e["actual"] is not None for e in seeded)
    assert all(days.get_loc(pd.Timestamp(e["end"])) - days.get_loc(pd.Timestamp(e["start"])) == 3
               for e in seeded)                                        # three sessions later
    assert app.metrics()["Checked"] == "23"                  # the one that reported its move isn't counted
    assert any(t.get("name") == "Estimate = actual" for c in app.charts() for t in c["data"])
    frames = [d.value for d in at.dataframe]
    assert any(f.index.name == "Severity" for f in frames) and any(f.index.name == "Read by" for f in frames)
    assert "Not counted" in set(app.table("Result")["Result"])
    assert "Waiting to be checked (3)" in [e.label for e in at.expander]   # today's news


@pytest.mark.parametrize("backend", ["file"], indirect=True)
def test_scaling_the_estimates(market, data_dir):
    seed()
    app = App()
    at = app.run(RECORD)
    log = tr.entries()
    for n, e in enumerate(e for e in log if e["title"].startswith("Story")):
        if n % 5:                                                       # point most the way the stocks went
            e["direction"] = 1 if e["actual"] >= 0 else -1
            e["base"] = e["direction"] * abs(e["base"])
    tr._save(log)
    app.run(RECORD)
    [toggle] = [t for t in at.toggle if t.key == "use_record"]
    factor = tr.scale_factor(log)
    assert f"{factor:.2f}×" in toggle.label
    toggle.set_value(True)
    app.run(RECORD)
    assert json.loads((data_dir / "settings.json").read_text())["use_track_record"] is True
    app.run(NEWS)
    assert any(c.value.startswith(f"Estimates are scaled by {factor:.2f}×") for c in at.caption)


def test_too_few_checked_to_scale(market):
    seed(count=10)
    app = App()
    app.run(RECORD)
    assert f"Once {tr.MIN_TO_SCALE} estimates have been checked (9 so far)" in app.text()


@pytest.mark.parametrize("backend", ["file"], indirect=True)
def test_the_record_cant_be_loaded(market, monkeypatch):
    def down():
        raise tr.StorageError("Couldn't reach the track record database: timeout")
    monkeypatch.setattr(tr, "entries", down)
    storage.save_settings(use_track_record=True)       # so the page tries to scale by it
    app = App()
    at = app.run(RECORD)
    assert "Couldn't load the track record from news_log.json" in at.error[0].value
    app.run(NEWS)                                            # the other tabs carry on, unscaled


def test_downloading_the_record(market):
    seed(3)
    app = App()
    at = app.run(RECORD)
    assert "Download the record as CSV" in [b.proto.label for b in at.get("download_button")]
    table = pd.read_csv(io.BytesIO(track_record_tab.record_csv(tr.entries())))
    assert list(table.columns[:4]) == ["from", "to", "ticker", "company"] and len(table) == len(tr.entries())
    assert f"{len(tr.entries())} estimates saved in {tr.where()}." in app.text()
