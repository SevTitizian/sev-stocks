"""Formatting and colors the tabs share."""

import os
import re

import pandas as pd
import streamlit as st

from stocks import market_hours
from stocks.news import NEW_YORK

# Diverging pair for daily moves: blue = up, red = down, neutral gray at 0.
# Blue/red stays distinguishable for colorblind readers, unlike green/red.
UP, DOWN = "#2a78d6", "#e34948"
UP_DARK, DOWN_DARK = "#3987e5", "#e66767"
MID_LIGHT, MID_DARK = "#f0efec", "#383835"
LINE = "#2a78d6"
# Neutral inks for marks that aren't up or down, and the page background
# (for the ring that keeps a dot readable where it overlaps a bar or line)
INK_LIGHT, INK_DARK = "#31333f", "#fafafa"
QUIET_LIGHT, QUIET_DARK = "#83858c", "#a3a8b8"
SURFACE_LIGHT, SURFACE_DARK = "#ffffff", "#0e1117"
# A part of a bar that's neither up nor down (a stock's sector), lighter than the inks
NEUTRAL_LIGHT, NEUTRAL_DARK = "#c3c5cb", "#5b5e68"
# Up and down as text: a step darker on white, so small numbers stay readable
UP_TEXT, DOWN_TEXT = "#1f64b8", "#c4353a"


def ny_now() -> pd.Timestamp:
    """The time in New York. The market's days and hours are New York's, so this,
    not the computer's own clock, says what "today" is (a server may run on UTC)."""
    return pd.Timestamp.now(tz=NEW_YORK)


def demo() -> bool:
    """Whether this is the public demo (SEV_STOCKS_DEMO=1): settings last only
    for a visit, and headlines are always read by keyword, so visitors can't
    run up a Claude bill."""
    return os.environ.get("SEV_STOCKS_DEMO") == "1"


def is_dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def palette(dark: bool) -> dict:
    return dict(up=UP_DARK if dark else UP, down=DOWN_DARK if dark else DOWN,
                ink=INK_DARK if dark else INK_LIGHT, quiet=QUIET_DARK if dark else QUIET_LIGHT,
                surface=SURFACE_DARK if dark else SURFACE_LIGHT, mid=MID_DARK if dark else MID_LIGHT,
                up_text=UP_DARK if dark else UP_TEXT, down_text=DOWN_DARK if dark else DOWN_TEXT,
                neutral=NEUTRAL_DARK if dark else NEUTRAL_LIGHT)


def tone(v: float, colors: dict) -> str:
    """The text color for a move: blue up, red down, the page's ink at zero."""
    if v != v or v == 0:
        return colors["ink"]
    return colors["up_text"] if v > 0 else colors["down_text"]


def how_it_works(text: str) -> None:
    """A tab's explanation, out of the way until someone asks for it."""
    with st.popover("How this works", icon=":material/help_outline:", type="tertiary"):
        st.markdown(text)


def market_status(now: pd.Timestamp) -> str:
    """'Market open', or 'Market closed · Good Friday', by the NYSE's hours."""
    return market_hours.status(now)


def fmt_cap(v: float) -> str:
    if v != v:
        return "—"                                   # funds have no market cap
    return f"${v / 1e12:.2f}T" if v >= 1e12 else f"${v / 1e9:.0f}B"


def fmt_price(v: float) -> str:
    return "—" if v != v else f"${v:,.2f}"


def fmt_pct(v: float, places: int = 2) -> str:
    """'+1.23%', with a real minus sign so the columns line up."""
    return "—" if v != v else f"{v:+.{places}f}%".replace("-", "−")


def signed(table: pd.DataFrame, places: dict[str, int], dark: bool | None = None, colored=(),
           other: dict | None = None):
    """A table for st.dataframe with these columns as signed percentages
    ('+1.2%', '−0.8%', real minus signs so they line up), and the `colored`
    ones blue or red. It still sorts by the numbers underneath. (A format in
    the column config would win over these, so leave it out there.) `other`
    has formats for more columns: Styler.format, called again, would reset these."""
    formats = {c: (lambda v, n=n: fmt_pct(v, n)) for c, n in places.items() if c in table}
    styler = table.style.format(formats | {c: f for c, f in (other or {}).items() if c in table})
    if colored:
        colors = palette(bool(dark))
        styler = styler.map(lambda v: f"color: {tone(v, colors)}", subset=[c for c in colored if c in table])
    return styler


def count_of(n: int, thing: str) -> str:
    """'1 stock' or '3 stocks'."""
    return f"{n} {thing}" if n == 1 else f"{n} {thing}s"


def arrow(v: float) -> str:
    return f"▲ {v:.2f}%" if v > 0 else f"▼ {abs(v):.2f}%" if v < 0 else "0.00%"


def md(text: str) -> str:
    """Escape text for st.markdown, which would read "$5 to $6" as math."""
    return re.sub(r"([\\`*_\[\]<>#|$~])", r"\\\1", text)


def ny_time(ts: pd.Timestamp) -> str:
    return ts.tz_convert(NEW_YORK).strftime("%b %d, %I:%M %p ET").replace(" 0", " ")


def ny_day(ts: pd.Timestamp) -> str:
    """'Wed Jan 28'"""
    ts = ts.tz_convert(NEW_YORK) if ts.tzinfo else ts
    return f"{ts:%a %b} {ts.day}"


def headline_list(articles: list) -> str:
    return "\n".join(f"- [{md(a.title)}](<{a.link}>) · {md(a.publisher)} · {ny_time(a.published)}"
                     for a in articles)
