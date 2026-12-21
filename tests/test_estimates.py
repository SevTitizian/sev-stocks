"""The price math behind the estimates, on made-up closes."""

import numpy as np
import pandas as pd
import pytest

import news_impact as news
from conftest import article, ny

# Three stocks, daily closes for the 30 sessions up to Friday Dec 18, 2026, as
# tz-naive midnight dates like yfinance gives
DAYS = pd.bdate_range(end="2026-12-18", periods=30)
_rng = np.random.default_rng(0)
HIST = pd.DataFrame({t: 100 * np.cumprod(1 + _rng.normal(0, 0.01, len(DAYS))) for t in ("AAA", "BBB", "CCC")},
                    index=DAYS)
CAPS = pd.Series({"AAA": 3e12, "BBB": 1e12, "CCC": 1e12})
PRICES = HIST.iloc[-1].copy()
T, W, TH, F = (pd.Timestamp(d) for d in ("2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"))
SIGMA = news.typical_move(HIST["AAA"])


def reading(*events, kind="earnings"):
    return news.Reading([news.Event("e", kind, d, s, "why", [article("t", when)]) for d, s, when in events])


def market_move(start, end_prices, ticker="AAA"):
    """The cap-weighted move of the other stocks, as a fraction."""
    rest = end_prices.drop(ticker) / HIST.loc[start].drop(ticker) - 1
    return (rest * CAPS.drop(ticker)).sum() / CAPS.drop(ticker).sum()


@pytest.mark.parametrize("when, close", [
    ("2026-12-16 10:00", T),            # during Wednesday's session: Tuesday's close
    ("2026-12-16 15:59", T),
    ("2026-12-16 16:01", W),            # after Wednesday's close
    ("2026-12-19 12:00", F),            # Saturday: Friday's close
    ("2020-01-01 12:00", None),         # before the data starts
])
def test_last_close_before(when, close):
    assert news.last_close_before(HIST.index, ny(when)) == close


def test_last_close_before_takes_utc():
    assert news.last_close_before(HIST.index, pd.Timestamp("2026-12-16 20:30", tz="UTC")) == T   # 3:30 PM ET


def test_typical_move():
    assert 0.6 < SIGMA < 1.4                                   # made with 1% daily moves
    assert news.typical_move(HIST["AAA"].tail(10)) == 2.0      # too short to tell


def test_move_since_takes_out_the_market():
    moved, traded = news.move_since(HIST, PRICES, CAPS, "AAA", T)
    own = PRICES["AAA"] / HIST.loc[T, "AAA"] - 1
    assert traded and moved == pytest.approx((own - market_move(T, PRICES)) * 100)
    raw, _ = news.move_since(HIST, PRICES, CAPS, "AAA", T, adjust=False)
    assert raw == pytest.approx(own * 100)


def test_move_since_leaves_the_stock_out_of_the_market():
    """A giant's own jump shouldn't count as the market's move."""
    live = PRICES.copy()
    live["AAA"] *= 1.10
    moved, _ = news.move_since(HIST, live, CAPS, "AAA", F)
    assert moved == pytest.approx(10)                          # the others didn't move


def test_move_since_before_and_after_trading():
    moved, traded = news.move_since(HIST, PRICES, CAPS, "AAA", F)
    assert not traded and moved == pytest.approx(0)
    live = PRICES.copy()
    live["AAA"] *= 1.03
    moved, traded = news.move_since(HIST, live, CAPS, "AAA", F)
    assert traded and moved == pytest.approx(3)
    assert news.move_since(HIST, PRICES, CAPS, "ZZZ", T) == (None, False)
    assert news.move_since(HIST, PRICES, CAPS, "AAA", None) == (None, False)


def test_move_between():
    moved = news.move_between(HIST, CAPS, "AAA", T, F)
    own = HIST.loc[F, "AAA"] / HIST.loc[T, "AAA"] - 1
    assert moved == pytest.approx((own - market_move(T, HIST.loc[F])) * 100)
    assert news.move_between(HIST, CAPS, "AAA", T, F, adjust=False) == pytest.approx(own * 100)
    assert news.move_between(HIST, CAPS, "AAA", T, pd.Timestamp("2026-12-19")) is None   # not a session
    assert news.move_between(HIST, CAPS, "ZZZ", T, F) is None


def test_no_events():
    o = news.outlook(reading(), "AAA", HIST, PRICES, CAPS)
    assert o.status == "No news events" and o.expected == 0 and o.events == []


def test_weekend_news_not_traded_yet():
    o = news.outlook(reading((+1, 3, ny("2026-12-19 09:00"))), "AAA", HIST, PRICES, CAPS)
    assert o.expected == pytest.approx(2 * SIGMA)              # severity 3 = two typical days
    assert o.low == pytest.approx(SIGMA) and o.high == pytest.approx(3 * SIGMA)
    assert o.status == "Not traded yet" and not o.traded


def test_bad_news_range():
    o = news.outlook(reading((-1, 4, ny("2026-12-19 09:00"))), "AAA", HIST, PRICES, CAPS)
    assert o.low < o.high < 0 and o.low == pytest.approx(-1.5 * 3.5 * SIGMA)


def test_scale():
    o = news.outlook(reading((+1, 3, ny("2026-12-19 09:00"))), "AAA", HIST, PRICES, CAPS, scale=0.5)
    assert o.expected == pytest.approx(SIGMA) and o.high == pytest.approx(1.5 * SIGMA)


def test_good_and_bad_cancel():
    o = news.outlook(reading((+1, 3, ny("2026-12-19 09:00")), (-1, 3, ny("2026-12-19 10:00"))),
                     "AAA", HIST, PRICES, CAPS)
    assert o.status == "Mixed news" and o.expected == pytest.approx(0)


def test_a_reaction():
    """AAA jumps on Wednesday after Tuesday-evening news."""
    h = HIST.copy()
    h.loc[h.index >= "2026-12-16", "AAA"] *= 1.04
    p = h.iloc[-1]
    o = news.outlook(reading((+1, 3, ny("2026-12-15 18:00"))), "AAA", h, p, CAPS)
    assert o.events[0].day == T
    own = p["AAA"] / h.loc[T, "AAA"] - 1
    rest = (p.drop("AAA") / h.loc[T].drop("AAA") - 1)
    want = (own - (rest * CAPS.drop("AAA")).sum() / CAPS.drop("AAA").sum()) * 100
    assert o.moved == pytest.approx(want) and o.status == "Priced in"
    assert news.outlook(reading((-1, 3, ny("2026-12-15 18:00"))), "AAA", h, p, CAPS).status == "Market disagrees"


@pytest.mark.parametrize("title, when, start", [
    ("Alpha wins contract", "2026-12-16 17:00", W),
    ("Alpha Stock Jumps 5% After Deal", "2026-12-16 17:00", T),          # reports Wednesday's move
    ("Alpha Corp (AAA) shares slip after probe", "2026-12-17 07:00", T),
    ("Alpha Stock Jumps 5% After Deal", "2026-12-16 14:00", T),          # during the session it's about
    ("Beta Soars 6%, Alpha Up 7% as rally extends", "2026-12-19 10:00", TH),
    ("AAA Stock Rises Premarket On Upgrade", "2026-12-19 08:00", F),     # not in the closes yet
    ("XE Stock Rockets As X-Energy Partners With Vistra, Alpha", "2026-12-19 10:00", F),   # someone else's
    ("Alpha Is Down 9% in 2026. Now Barclays Upgraded It", "2026-12-19 10:00", F),
    ("Alpha’s shares fell after the report", "2026-12-19 10:00", TH),
    ("Can Alpha stock fall 30%?", "2026-12-19 10:00", F),                 # a guess
])
def test_reaction_start(title, when, start):
    assert news.reaction_start(HIST.index, article(title, ny(when)), "AAA", "Alpha Corp") == start


def test_outlook_uses_the_earliest_reaction_start():
    event = news.Event("e", "contract", 1, 3, "w", [article("Alpha Stock Jumps 5% After Deal", ny("2026-12-16 17:00")),
                                                    article("Alpha wins deal", ny("2026-12-16 18:00"), 1)])
    o = news.outlook(news.Reading([event]), "AAA", HIST, PRICES, CAPS, "Alpha Corp")
    assert o.events[0].day == T


def test_market_wide_news_keeps_the_market_move():
    macro = news.Event("tariffs eased", "macro", 1, 2, "w", [article("Tariffs on chips eased", ny("2026-12-15 18:00"))])
    raw = (PRICES["AAA"] / HIST.loc[T, "AAA"] - 1) * 100
    o = news.outlook(news.Reading([macro]), "AAA", HIST, PRICES, CAPS, "Alpha Corp")
    assert not o.adjusted and not o.events[0].adjusted and o.moved == pytest.approx(raw)

    deal = news.Event("deal", "contract", 1, 2, "w", [article("Alpha wins deal", ny("2026-12-15 18:00"), 1)])
    o = news.outlook(news.Reading([macro, deal]), "AAA", HIST, PRICES, CAPS, "Alpha Corp")
    assert o.adjusted and not o.events[0].adjusted and o.events[1].adjusted
    assert o.events[0].moved == pytest.approx(raw)


@pytest.mark.parametrize("expected, moved, traded, status", [
    (4.0, 0.5, True, "Little reaction"),
    (4.0, 3.5, True, "Priced in"),
    (4.0, 2.0, True, "Partly priced in"),
    (4.0, -2.0, True, "Market disagrees"),
    (4.0, 0.0, False, "Not traded yet"),
    (4.0, None, False, "No price data"),
    (0.4, 3.0, True, "Mixed news"),
])
def test_status(expected, moved, traded, status):
    assert news._status(expected, moved, traded, 2.0) == status
    assert status in news.STATUS_HELP


@pytest.mark.parametrize("ticker, company, title, reports", [
    ("LRCX", "Lam Research", "Applied Materials Soars 6%, Lam Research Up 7% as chip rally extends", True),
    ("PANW", "Palo Alto Networks", "Palo Alto Networks Stocks Jump 7.41% to a Record", True),
    ("V", "Visa Inc.", "Visa (V) shares slip after DOJ suit", True),
    ("V", "Visa Inc.", "Visa Inc. shares slip after DOJ suit", True),
    ("V", "Visa Inc.", "Visa rises premarket on upgrade", False),
    ("V", "Visa Inc.", "Could Visa stock fall 20%?", False),
    ("V", "Visa Inc.", "Mastercard jumps after earnings", False),
    ("AMAT", "Applied Materials", "Applied Materials Soars 6%, Lam Research Up 7%", True),
])
def test_reports_own_move(ticker, company, title, reports):
    assert news.reports_own_move(title, ticker, company) is reports


def test_money():
    assert news._money(4.5e12) == "$4.50 trillion"
    assert news._money(2.3e11) == "$230 billion"
    assert news._money(4.2e9) == "$4.2 billion"
    assert news._money(float("nan")) == "not known"            # funds have none
