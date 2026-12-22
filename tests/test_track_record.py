"""stocks/track_record.py: saving estimates, checking them three sessions
later, and the scorecard that comes out of it."""

import json

import numpy as np
import pandas as pd
import pytest

from helpers import article, ny
from stocks import estimates
from stocks import track_record as tr
from stocks.news import Event, Reading

DAYS = pd.bdate_range(end="2026-12-18", periods=60)
_rng = np.random.default_rng(1)
HIST = pd.DataFrame({t: 100 * np.cumprod(1 + _rng.normal(0, 0.015, len(DAYS))) for t in ("AAA", "BBB", "CCC")},
                    index=DAYS)
CAPS = pd.Series({"AAA": 2e12, "BBB": 1e12, "CCC": 1e12})
PRICES = HIST.iloc[-1]

# Every test here runs on the JSON file and on Postgres (see conftest.py)
pytestmark = pytest.mark.usefixtures("backend")
file_only = pytest.mark.parametrize("backend", ["file"], indirect=True)


def estimate(title="Alpha wins $2 billion Army contract", when="2026-12-14 18:00", kind="contract",
             direction=1, severity=3, ticker="AAA", reader="keywords", model=""):
    """(ticker, company, reading, outlook) for one event, as the app saves them."""
    event = Event(title, kind, direction, severity, "why", [article(title, ny(when))])
    reading = Reading([event], reader=reader, model=model)
    return ticker, "Alpha Corp", reading, estimates.outlook(reading, ticker, HIST, PRICES, CAPS, "Alpha Corp")


def test_remember_saves_a_new_estimate():
    _, _, reading, outlook = item = estimate(reader="claude", model="claude-opus-5-5")
    new = tr.remember([item])
    [entry] = tr.entries()
    assert new == [entry]
    assert entry["start"] == "2026-12-14" and entry["kind"] == "contract" and entry["direction"] == 1
    assert entry["sigma"] == pytest.approx(outlook.sigma)
    assert entry["base"] == pytest.approx(estimates.SEVERITY_SIGMAS[3] * outlook.sigma)
    assert entry["adjusted"] and not entry["reported"]
    assert entry["reader"] == "claude" and entry["model"] == "claude-opus-5-5"
    assert entry["link"] == reading.events[0].articles[0].link and "checked" not in entry


def test_the_same_story_updates_its_entry():
    tr.remember([estimate(severity=3, when="2026-12-14 18:00")])
    # Read again a few days later: more severe, with an earlier headline found
    crossed = tr.remember([estimate(title="Alpha lands $9 billion Pentagon deal", severity=4,
                                    when="2026-12-10 18:00")])
    [entry] = tr.entries()
    assert crossed == [entry]                                  # it just became major news
    assert entry["severity"] == 4 and entry["start"] == "2026-12-10"
    assert entry["title"] == "Alpha lands $9 billion Pentagon deal"
    assert entry["base"] == pytest.approx(estimates.SEVERITY_SIGMAS[4] * entry["sigma"])
    assert tr.remember([estimate(severity=4, when="2026-12-10 18:00")]) == []   # nothing new


def test_a_different_story_gets_its_own_entry():
    tr.remember([estimate()])
    tr.remember([estimate(direction=-1, title="Alpha loses Army contract")])         # other direction
    tr.remember([estimate(when="2026-11-20 18:00")])                                  # weeks apart
    tr.remember([estimate(ticker="BBB")])                                             # another stock
    assert len(tr.entries()) == 4


def test_major_news_is_noteworthy_once():
    assert len(tr.remember([estimate(severity=5)])) == 1
    assert tr.remember([estimate(severity=5)]) == []


def test_headlines_that_report_the_move_are_saved_but_not_counted():
    tr.remember([estimate(title="Alpha Stock Jumps 5% After Army Contract")])
    [entry] = tr.entries()
    assert entry["reported"]
    log = tr.check(HIST, CAPS, now=ny("2026-12-21 12:00"))
    assert log[0]["actual"] is not None and tr.counted(log).empty and tr.scorecard(log) is None


def test_news_from_before_the_prices_is_skipped():
    assert tr.remember([estimate(when="2020-01-02 12:00")]) == [] and tr.entries() == []


def test_check_waits_three_sessions():
    # News after Monday Dec 14's close: measured from that close to the close
    # three sessions later, Thursday Dec 17's
    tr.remember([estimate(when="2026-12-14 18:00")])
    assert "checked" not in tr.check(HIST[HIST.index <= "2026-12-16"], CAPS,
                                     now=ny("2026-12-18 12:00"))[0]          # Thursday's close not in yet
    assert "checked" not in tr.check(HIST, CAPS, now=ny("2026-12-17 15:59"))[0]   # still trading
    [entry] = tr.check(HIST, CAPS, now=ny("2026-12-17 16:01"))
    assert entry["start"] == "2026-12-14" and entry["end"] == "2026-12-17"
    assert entry["actual"] == pytest.approx(estimates.move_between(HIST, CAPS, "AAA", pd.Timestamp("2026-12-14"),
                                                                   pd.Timestamp("2026-12-17")))


def test_market_wide_news_is_checked_with_the_market_move_in():
    tr.remember([estimate(kind="macro", title="Tariffs on chips eased")])
    [entry] = tr.check(HIST, CAPS, now=ny("2026-12-21 12:00"))
    assert not entry["adjusted"]
    assert entry["actual"] == pytest.approx(estimates.move_between(HIST, CAPS, "AAA", pd.Timestamp("2026-12-14"),
                                                                   pd.Timestamp("2026-12-17"), adjust=False))


def test_checked_entries_are_frozen():
    tr.remember([estimate(severity=2)])
    [checked] = tr.check(HIST, CAPS, now=ny("2026-12-21 12:00"))
    tr.remember([estimate(severity=5)])
    assert tr.entries() == [checked]


def test_check_gives_up_on_prices_that_never_come():
    tr.remember([estimate()])
    no_prices = HIST.drop(columns="AAA")
    assert "checked" not in tr.check(no_prices, CAPS, now=ny("2026-12-28 12:00"))[0]
    [entry] = tr.check(no_prices, CAPS, now=ny("2027-01-20 12:00"))
    assert entry["checked"] and entry["actual"] is None


def entry(base, actual, direction=None, severity=3, reported=False, reader="keywords", kind="contract"):
    direction = direction or (1 if base > 0 else -1)
    return {"ticker": "AAA", "kind": kind, "direction": direction, "severity": severity,
            "base": base, "actual": actual, "reported": reported, "reader": reader, "checked": "x"}


def test_scorecard():
    log = [entry(2.0, 1.0), entry(-4.0, -3.0), entry(2.0, -1.0), entry(-2.0, 0.5),
           entry(9.0, 9.0, reported=True), {"ticker": "BBB", "base": 1.0, "direction": 1}]   # not counted
    card = tr.scorecard(log)
    assert card["checked"] == 4 and card["right"] == 0.5
    assert card["estimated"] == pytest.approx(2.5)
    assert card["actual"] == pytest.approx((1 + 3 - 1 - 0.5) / 4)
    assert card["scale"] == pytest.approx(card["actual"] / card["estimated"])
    assert tr.scorecard([]) is None


def test_by_severity():
    table = tr.by([entry(1.0, 1.0, severity=1), entry(1.0, -1.0, severity=1), entry(7.0, 7.0, severity=4)],
                  "severity")
    assert list(table.index) == [1, 4] and list(table["Checked"]) == [2, 1]
    assert list(table["Right direction"]) == [0.5, 1.0]
    assert list(table["Actual move the expected way"]) == [0.0, 7.0]


def test_scale_factor():
    assert tr.scale_factor([entry(2.0, 1.0)] * (tr.MIN_TO_SCALE - 1)) is None          # too few yet
    assert tr.scale_factor([entry(2.0, 1.0)] * tr.MIN_TO_SCALE) == pytest.approx(0.5)
    assert tr.scale_factor([entry(2.0, -1.0)] * 30) is None                            # wrong way on average
    assert tr.scale_factor([entry(1.0, 10.0)] * 30) == 3.0                             # capped
    assert tr.scale_factor([entry(10.0, 0.1)] * 30) == 0.25


def test_scale_factors_for_each_kind_of_news():
    log = ([entry(2.0, 1.0)] * 20                                      # contracts: half as far
           + [entry(2.0, 4.0, kind="legal")] * 10                      # lawsuits: twice as far
           + [entry(2.0, 4.0, kind="product")] * 2)                    # too few to say much
    factors = tr.scale_factors(log)
    overall = tr.scale_factor(log)
    assert factors["*"] == overall
    assert factors["contract"] == pytest.approx((20 * 0.5 + 10 * overall) / 30)
    assert factors["legal"] == pytest.approx((2.0 + overall) / 2)       # 10 checked: half its own, half overall
    assert abs(factors["product"] - overall) < abs(factors["legal"] - overall)
    assert tr.scale_factors(log[:19]) is None                           # too few overall


def test_a_kind_that_moves_the_wrong_way_is_scaled_down():
    log = [entry(2.0, 2.0)] * 20 + [entry(2.0, -2.0, kind="scandal")] * 40
    assert tr.scale_factors(log[:20] + log[20:30])["scandal"] < tr.scale_factor(log[:20])


@file_only
def test_a_damaged_log_is_kept_aside(data_dir):
    tr.log_path().write_text("{not json")
    assert tr.entries() == []
    assert [p.name.startswith("news_log.broken-") for p in data_dir.iterdir()] == [True]


@file_only
def test_the_log_is_written_whole(data_dir):
    tr.remember([estimate()])
    saved = json.loads(tr.log_path().read_text())
    assert saved["version"] == 1 and len(saved["entries"]) == 1
    assert [p.name for p in data_dir.iterdir()] == ["news_log.json"]      # no temporary file left
