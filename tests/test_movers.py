"""stocks/movers.py: unusual moves and the headlines that might explain them."""

import numpy as np
import pandas as pd
import pytest

from helpers import article
from stocks import estimates, movers
from stocks.news import Event, Reading

DAYS = pd.bdate_range(end="2026-12-18", periods=80)
_rng = np.random.default_rng(2)
_steps = {"AAA": 0.01, "BBB": 0.02, "CCC": 0.01, "DDD": 0.01, "EEE": 0.03}
HIST = pd.DataFrame({t: 100 * np.cumprod(1 + _rng.normal(0, s, len(DAYS))) for t, s in _steps.items()},
                    index=DAYS)
DATA = pd.DataFrame({
    "Ticker": ["AAA", "BBB", "CCC", "DDD", "EEE"],
    "Company": ["Alpha Corp", "Beta Inc.", "Gamma Co", "Delta Corp", "Echo Ltd"],
    "Sector": ["Tech", "Tech", "Tech", "Energy", "Tech"],
    "Day %": [4.0, -1.0, 2.0, 0.5, 9.0],
    "Market Cap": [3e12, 1e12, 1e12, 5e11, 2e10],
    "Top 50": [True, True, True, True, False],          # EEE is only on the watchlist
})


def test_board():
    table = movers.board(DATA, DATA, HIST)
    sigma = {t: estimates.typical_move(HIST[t]) for t in _steps}
    row = table.set_index("Ticker")
    for t in _steps:
        assert row.loc[t, "Usual day"] == pytest.approx(sigma[t])
        assert row.loc[t, "Times usual"] == pytest.approx(DATA.set_index("Ticker").loc[t, "Day %"] / sigma[t])
        assert row.loc[t, "Unusual"] == (abs(row.loc[t, "Times usual"]) > movers.THRESHOLD)
    assert list(table["Times usual"].abs()) == sorted(table["Times usual"].abs(), reverse=True)
    # The other top-50 stocks in its sector, weighted by market cap; never itself
    assert row.loc["AAA", "Sector today"] == pytest.approx((-1.0 * 1e12 + 2.0 * 1e12) / 2e12)
    assert row.loc["BBB", "Sector today"] == pytest.approx((4.0 * 3e12 + 2.0 * 1e12) / 4e12)
    assert row.loc["EEE", "Sector today"] == pytest.approx((4.0 * 3e12 - 1.0 * 1e12 + 2.0 * 1e12) / 5e12)
    assert pd.isna(row.loc["DDD", "Sector today"])                # alone in its sector
    # What the sector doesn't explain
    assert row.loc["AAA", "Own move"] == pytest.approx(4.0 - 0.5)
    assert row.loc["DDD", "Own move"] == pytest.approx(0.5)            # no sector to compare with


def test_board_for_part_of_the_page():
    table = movers.board(DATA[DATA["Sector"] == "Energy"], DATA, HIST)
    assert list(table["Ticker"]) == ["DDD"]
    assert movers.board(DATA.iloc[:0], DATA, HIST).empty


def test_board_without_history():
    table = movers.board(DATA, DATA, HIST.drop(columns="AAA"))
    assert table.set_index("Ticker").loc["AAA", "Usual day"] == 2.0     # the default guess


def test_reasons():
    now = pd.Timestamp("2026-12-18 18:00", tz="UTC")
    fresh, old = now - pd.Timedelta(hours=5), now - pd.Timedelta(days=6)
    contract = article("Alpha wins $2 billion Army contract", fresh, 1)
    stale = article("Alpha recalls widgets", old, 2)
    move = article("Alpha Corp Stock Jumps 6% on Army Deal", fresh, 3)
    chatter = article("Five stocks to watch this week", fresh, 4)
    articles = [move, contract, chatter, stale]
    reading = Reading([Event("contract", "contract", 1, 3, "w", [contract]),
                       Event("recall", "operations", -1, 2, "w", [stale])])
    why = movers.reasons(articles, reading, "AAA", "Alpha Corp", now)
    assert [e.title for e in why["events"]] == ["contract"]          # the recall is too old
    assert why["reports"] == [move] and why["latest"] == []

    nothing = movers.reasons([chatter, stale], Reading([]), "AAA", "Alpha Corp", now)
    assert nothing == {"events": [], "reports": [], "latest": [chatter]}    # only recent headlines
