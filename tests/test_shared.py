"""tabs/shared.py: the formatting and colors the tabs share."""

import pandas as pd
import pytest

from helpers import article
from tabs import shared


@pytest.mark.parametrize("cap, text", [(4.5e12, "$4.50T"), (2.3e11, "$230B"), (float("nan"), "—")])
def test_fmt_cap(cap, text):
    assert shared.fmt_cap(cap) == text


@pytest.mark.parametrize("move, text", [(1.234, "▲ 1.23%"), (-0.5, "▼ 0.50%"), (0.0, "0.00%")])
def test_arrow(move, text):
    assert shared.arrow(move) == text


@pytest.mark.parametrize("price, text", [(1302.349, "$1,302.35"), (8.5, "$8.50"), (float("nan"), "—")])
def test_fmt_price(price, text):
    assert shared.fmt_price(price) == text


def test_fmt_pct():
    assert shared.fmt_pct(1.234) == "+1.23%"
    assert shared.fmt_pct(-12.345, 1) == "−12.3%"                    # a real minus, as wide as the plus
    assert shared.fmt_pct(float("nan")) == "—"


def test_tone():
    colors = shared.palette(False)
    assert shared.tone(2.0, colors) == shared.UP_TEXT
    assert shared.tone(-2.0, colors) == shared.DOWN_TEXT
    assert shared.tone(0.0, colors) == shared.tone(float("nan"), colors) == shared.INK_LIGHT
    assert shared.tone(2.0, shared.palette(True)) == shared.UP_DARK


@pytest.mark.parametrize("when, status", [
    ("2026-12-21 09:29", "Market closed"),                           # a Monday, just before the open
    ("2026-12-21 09:30", "Market open"),
    ("2026-12-21 15:59", "Market open"),
    ("2026-12-21 16:00", "Market closed"),
    ("2026-12-19 12:00", "Market closed"),                           # a Saturday
])
def test_market_status(when, status):
    assert shared.market_status(pd.Timestamp(when, tz="America/New_York")) == status
    assert shared.market_status(pd.Timestamp(when, tz="America/New_York").tz_convert("UTC")) == status


def test_count_of():
    assert [shared.count_of(n, "stock") for n in (0, 1, 2)] == ["0 stocks", "1 stock", "2 stocks"]


def test_md_keeps_dollar_signs_from_becoming_math():
    assert shared.md("Costs $5 to $6 *now*") == r"Costs \$5 to \$6 \*now\*"


def test_times_in_new_york():
    when = pd.Timestamp("2026-12-18 20:05", tz="UTC")
    assert shared.ny_time(when) == "Dec 18, 3:05 PM ET"
    assert shared.ny_day(when) == "Fri Dec 18"
    assert shared.ny_day(pd.Timestamp("2027-01-04")) == "Mon Jan 4"


def test_headline_list():
    assert shared.headline_list([article("Alpha wins $5 billion deal")]) == (
        r"- [Alpha wins \$5 billion deal](<https://example.com/0>) · Test · Dec 18, 10:00 AM ET")


def test_palette():
    light, dark = shared.palette(False), shared.palette(True)
    assert (light["up"], light["down"], light["mid"]) == (shared.UP, shared.DOWN, shared.MID_LIGHT)
    assert (dark["up"], dark["down"], dark["mid"]) == (shared.UP_DARK, shared.DOWN_DARK, shared.MID_DARK)
    assert (light["surface"], dark["surface"]) == (shared.SURFACE_LIGHT, shared.SURFACE_DARK)
