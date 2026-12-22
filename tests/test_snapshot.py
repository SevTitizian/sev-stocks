"""stocks/snapshot.py: the prices, headlines and report dates a scheduled job
saves, and the app showing them when Yahoo won't answer it, as on Streamlit
Community Cloud. Needs TEST_DATABASE_URL, like the Postgres track record tests."""

import time
from types import SimpleNamespace as NS

import pandas as pd
import pytest
import streamlit as st
import yfinance as yf

import fake_market
from helpers import EARNINGS, NEWS, App
from stocks import daily, earnings, market_data, news, snapshot

on_postgres = pytest.mark.parametrize("backend", ["postgres"], indirect=True)


@pytest.fixture
def saved(market, backend):
    """A snapshot of the made-up market, saved by the scheduled job."""
    assert daily.main(["snapshot"]) == 0
    snapshot.forget()
    st.cache_data.clear()                 # the app starts fresh, on another server


@pytest.fixture
def yahoo_refuses(monkeypatch):
    """Yahoo refusing every request, as it does Streamlit Cloud's servers.
    Returns the number of times it was asked for the ranking."""
    asked = []

    def refuse(*args, **kwargs):
        asked.append(1)
        raise RuntimeError("HTTP Error 401: ")

    def no_news(ticker, *args, **kwargs):
        raise RuntimeError("HTTP Error 401: ")

    monkeypatch.setattr(yf, "screen", refuse)
    monkeypatch.setattr(yf, "download", lambda *a, **k: pd.DataFrame())     # what yfinance gives on errors
    monkeypatch.setattr(news, "fetch_news", no_news)
    monkeypatch.setattr(earnings, "_fetch", lambda ticker: (False, pd.DataFrame()))
    return asked


@on_postgres
def test_the_snapshot_keeps_everything(saved):
    frame, when = snapshot.market()
    assert list(frame["Ticker"]) == fake_market.TOP_50
    assert pd.Timestamp.now(tz="UTC") - when < pd.Timedelta(minutes=1)
    closes = snapshot.closes()
    assert list(closes.columns) == fake_market.TOP_50 and len(closes) > 200
    [*arka] = snapshot.headlines("ARKA")
    assert [a.title for a in arka] == [a.title for a in fake_market.headlines("ARKA")]
    assert arka[0].published.tzinfo is not None
    assert snapshot.headlines("SHOP") is None                    # not in the top 50
    dates = snapshot.report_dates()
    assert set(dates) == set(fake_market.TOP_50)
    pd.testing.assert_frame_equal(dates["ARKA"], fake_market.report_dates("ARKA")[1], check_freq=False,
                                  check_names=False)


@on_postgres
def test_the_app_shows_the_snapshot_when_yahoo_refuses(saved, yahoo_refuses):
    app = App()
    at = app.run(NEWS)
    [note] = [c.value for c in at.caption if "doesn't answer this server" in c.value]
    assert "saved by a scheduled job every 15 minutes" in note
    assert not at.warning and not at.error
    top = next(h.proto.body for h in at.get("html") if "sev-head" in h.proto.body)
    assert "prices from" in top
    assert set(app.table("Expected").dropna(subset=["Expected"])["Ticker"]) == {"ARKA", "BELA", "CORA"}
    at.session_state["tab"] = EARNINGS
    at.run()
    assert len(app.table("Typical move")) > 0                    # the report dates came from it too


@on_postgres
def test_yahoo_is_asked_once_then_left_alone(saved, yahoo_refuses):
    app = App()
    app.run()
    app.run()
    assert len(yahoo_refuses) == 1          # no retries, and not again for a few minutes
    assert market_data.yahoo_down()


@on_postgres
def test_without_a_snapshot_the_page_says_why(market, backend, yahoo_refuses, monkeypatch):
    monkeypatch.setattr(market_data, "time", NS(sleep=lambda s: None, time=time.time))
    at = App().at
    at.session_state["tab"] = NEWS
    at.run()
    assert "Couldn't load market data" in at.error[0].value


@on_postgres
def test_a_snapshot_isnt_saved_from_old_prices(saved, yahoo_refuses, capsys):
    before = snapshot.market()[1]
    assert daily.main(["snapshot"]) == 1
    assert "Couldn't save a snapshot" in capsys.readouterr().err
    snapshot.forget()
    assert snapshot.market()[1] == before


def test_a_snapshot_needs_the_database(market, monkeypatch, capsys):
    assert daily.main(["snapshot"]) == 1
    assert "Set SEV_STOCKS_DATABASE_URL" in capsys.readouterr().err
