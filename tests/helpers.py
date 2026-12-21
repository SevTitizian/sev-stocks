"""What the tests share: times in New York, made-up headlines, a fake Claude,
and the app running in one browser session."""

import base64
import json
from pathlib import Path
from types import SimpleNamespace as NS

import httpx2 as httpx           # the HTTP library this version of the anthropic SDK uses
import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from stocks.news import NEW_YORK, Article

PROJECT = Path(__file__).resolve().parent.parent

# The tabs, by their names on the page
RANKINGS, MAP, DETAIL, NEWS, MOVING, EARNINGS, RECORD = (
    "Rankings", "Sector map", "Stock detail", "News impact", "Why it's moving", "Earnings", "Track record")


def ny(text: str) -> pd.Timestamp:
    """A time in New York."""
    return pd.Timestamp(text, tz=NEW_YORK)


def article(title: str, when: pd.Timestamp | None = None, n: int = 0) -> Article:
    """A headline, by default from 10 AM on Friday Dec 18, 2026."""
    when = when if when is not None else pd.Timestamp("2026-12-18 15:00", tz="UTC")
    return Article(f"a{n}", title, "Test", f"https://example.com/{n}", when.tz_convert("UTC"), ())


# ---------- a fake Claude ----------

def claude_response(answer: dict | str, stop: str = "end_turn", **usage):
    """What the Messages API returns: `answer` as the text (in JSON unless it's
    a string already), after an empty thinking block."""
    text = answer if isinstance(answer, str) else json.dumps(answer)
    tokens = dict(input_tokens=900, output_tokens=700, cache_creation_input_tokens=650,
                  cache_read_input_tokens=0) | usage
    return NS(stop_reason=stop, content=[NS(type="thinking", thinking=""), NS(type="text", text=text)],
              usage=NS(**tokens))


class FakeClaude:
    """Stands in for anthropic.Anthropic: answers every request with `result`,
    or raises it if it's an exception. Keeps each request's arguments."""

    def __init__(self, result):
        self.result, self.calls = result, []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    @property
    def models(self) -> list[str]:
        return [call["model"] for call in self.calls]


def status_error(cls, code: int, message: str = "nope"):
    """An error the anthropic SDK raises for an HTTP status, such as 401."""
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message, response=httpx.Response(code, request=request), body=None)


# ---------- the app ----------

def values(array) -> list:
    """An array from Plotly figure JSON, as a list. Plotly packs number arrays
    into base64, as {"dtype": "f8", "bdata": ...}."""
    if isinstance(array, dict) and "bdata" in array:
        return np.frombuffer(base64.b64decode(array["bdata"]), dtype=array["dtype"]).tolist()
    return list(array)


class App:
    """The app in one browser session, run headlessly with Streamlit's AppTest."""

    def __init__(self):
        self.at = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=120)

    def run(self, tab: str | None = None) -> AppTest:
        """Run the page (again) with `tab` open. AppTest doesn't keep a tab open
        from one run to the next, so the tab is set before each run."""
        if tab:
            self.at.session_state["tab"] = tab
        self.at.run()
        assert not self.at.exception, [e.message for e in self.at.exception]
        return self.at

    def table(self, column: str) -> pd.DataFrame:
        """The first table on the page with this column."""
        return next(d.value for d in self.at.dataframe if column in d.value.columns)

    def metrics(self) -> dict[str, str]:
        return {m.label: m.value for m in self.at.metric}

    def charts(self) -> list[dict]:
        """Every chart on the page, as Plotly figure JSON. Read number arrays
        in it with values()."""
        return [json.loads(c.proto.spec) for c in self.at.get("plotly_chart")]

    def text(self) -> str:
        """Everything written on the page in markdown, captions and notices."""
        parts = [*self.at.markdown, *self.at.caption, *self.at.info, *self.at.warning, *self.at.error]
        return "\n".join(p.value for p in parts)
