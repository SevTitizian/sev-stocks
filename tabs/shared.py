"""Formatting and colors the tabs share."""

import re

import pandas as pd
import streamlit as st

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


def is_dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def palette(dark: bool) -> dict:
    return dict(up=UP_DARK if dark else UP, down=DOWN_DARK if dark else DOWN,
                ink=INK_DARK if dark else INK_LIGHT, quiet=QUIET_DARK if dark else QUIET_LIGHT,
                surface=SURFACE_DARK if dark else SURFACE_LIGHT, mid=MID_DARK if dark else MID_LIGHT)


def fmt_cap(v: float) -> str:
    if v != v:
        return "—"                                   # funds have no market cap
    return f"${v / 1e12:.2f}T" if v >= 1e12 else f"${v / 1e9:.0f}B"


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
