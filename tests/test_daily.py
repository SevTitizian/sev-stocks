"""stocks/daily.py: the job that reads the news once a day with nobody
looking, run against the made-up market."""

import json

import pandas as pd
import pytest

import fake_market
from stocks import daily, estimates
from stocks import track_record as tr

pytestmark = pytest.mark.usefixtures("backend")      # on the JSON file and on Postgres


def test_the_daily_job_saves_the_news(market):
    lines = []
    summary = daily.run(out=lines.append)
    assert {e["ticker"] for e in tr.entries()} == {"ARKA", "BELA", "CORA"}
    assert summary["stocks"] == 50 and summary["with news"] == 3 and summary["new or updated"] == 3
    assert all(e["reader"] == "keywords" for e in tr.entries())          # never Claude
    assert lines[0].startswith("Read the news for 50 stocks: 3 had news")
    daily.run(out=lines.append)
    assert len(tr.entries()) == 3                                       # the same stories, not again


def test_the_daily_job_checks_old_estimates(market):
    days = fake_market.trading_days()
    old = {"ticker": "SHOP", "company": "Shopify Inc.", "kind": "contract", "direction": 1, "severity": 3,
           "title": "Shopify wins a deal", "link": "https://example.com", "start": days[-10].strftime("%Y-%m-%d"),
           "sigma": 2.0, "adjusted": True, "reported": False, "reader": "keywords", "model": "",
           "saved": "2026-01-01T00:00:00+00:00", "base": estimates.SEVERITY_SIGMAS[3] * 2.0}
    tr._save([old])                     # a watchlist stock: the job fetches its prices itself
    lines = []
    summary = daily.run(out=lines.append)
    [shop] = [e for e in tr.entries() if e["ticker"] == "SHOP"]
    assert shop["actual"] is not None and pd.Timestamp(shop["end"]) == days[-7]
    assert summary["checked now"] == 1 and summary["waiting"] == 3
    assert any(line.startswith("Record so far: 1 counted") for line in lines)


def test_importing_from_the_command_line(market, tmp_path, capsys):
    saved = tmp_path / "laptop" / "news_log.json"
    saved.parent.mkdir()
    saved.write_text(json.dumps({"version": 1, "entries": [{
        "ticker": "ARKA", "kind": "contract", "direction": 1, "start": "2026-12-01", "title": "x"}]}))
    assert daily.main(["import", str(saved)]) == 0
    assert f"Added 1 estimate to {tr.where()}" in capsys.readouterr().out and len(tr.entries()) == 1


def test_a_record_that_cant_be_saved(market, monkeypatch, capsys):
    def down(readings):
        raise tr.StorageError("Couldn't reach the track record database: timeout")
    monkeypatch.setattr(tr, "remember", down)
    assert daily.main([]) == 1
    assert "Couldn't save the track record" in capsys.readouterr().err


def test_the_summary_on_the_actions_page(market, monkeypatch, tmp_path):
    page = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(page))
    assert daily.main([]) == 0
    text = page.read_text()
    assert text.startswith("## Daily news check") and "| ARKA | ▲ Contract | 3 | Arkora wins" in text
