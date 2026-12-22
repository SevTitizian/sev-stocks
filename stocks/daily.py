"""The daily job: read the news for the top 50 and check old estimates, with
nobody looking at the app.

    python -m stocks.daily                       # what the GitHub Action runs each weekday
    python -m stocks.daily import news_log.json  # copy a record kept on one computer into the database
    python -m stocks.daily snapshot              # save prices and news for the hosted app (every 15 minutes)

The track record only grows when the news is read, and the app reads it only
while someone has it open. This job reads it once a day after the close, with
the free keyword rules (never Claude, so it costs nothing), and saves the
estimates wherever the app keeps them: the database named by
SEV_STOCKS_DATABASE_URL, or news_log.json when that isn't set.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections import Counter
from pathlib import Path

# Streamlit's cache works without the app running, but says so for every
# cached function, as each is defined and on each call
for _name in ("cache_data_api", "cache_resource_api"):
    logging.getLogger(f"streamlit.runtime.caching.{_name}").addFilter(
        lambda record: "No runtime found" not in record.getMessage())

from stocks import market_data, news, reader, snapshot, track_record  # noqa: E402


def _count(n: int, thing: str) -> str:
    return f"{n} {thing}" if n == 1 else f"{n} {thing}s"


def run(out=print) -> dict:
    """Read the news, save the estimates and check the old ones. Returns what
    it did, for the summary."""
    data, hist, warning = market_data.build_table(())
    if warning:
        out(f"Note: {warning}")
    market = market_data.Market(data, hist)

    readings, failed = [], 0
    for ticker, _articles, reading in reader.scan(market.stocks, client=None):
        if reading.note and not reading.events:
            failed += 1
        if reading.events:
            readings.append((ticker, market.names[ticker], reading,
                             market.outlook(ticker, reading, scale=1.0)))
    noteworthy = track_record.remember(readings)

    log = track_record.entries()
    gone = track_record.waiting_for(log, hist)
    if gone:                     # stocks that have left the top 50 since their news
        hist = hist.join(market_data.price_history(tuple(gone)), how="outer")
    started = track_record._now()
    log = track_record.check(hist, market.caps)
    checked = [e for e in log if e.get("checked", "") >= started]

    summary = {
        "saved": [{k: e[k] for k in ("ticker", "kind", "direction", "severity", "title")} for e in noteworthy],
        "stocks": len(market.stocks),
        "with news": len(readings),
        "news failed": failed,
        "new or updated": len(noteworthy),
        "checked now": len(checked),
        "waiting": sum(1 for e in log if "checked" not in e),
        "total": len(log),
    }
    out(f"Read the news for {summary['stocks']} stocks: {summary['with news']} had news that "
        f"moves stocks{f', {failed} could not be loaded' if failed else ''}.")
    stories = "story" if summary["new or updated"] == 1 else "stories"
    out(f"Saved {summary['new or updated']} new or bigger {stories} to {track_record.where()}.")
    kinds = Counter(e["kind"] for e in noteworthy)
    if kinds:
        out("  " + ", ".join(f"{k} {n}" for k, n in kinds.most_common()))
    out(f"Checked {_count(summary['checked now'], 'estimate')} whose three trading days have passed; "
        f"{summary['waiting']} still waiting, {summary['total']} in the record.")
    card = track_record.scorecard(log)
    if card:
        out(f"Record so far: {card['checked']} counted, direction right {card['right']:.0%}, "
            f"average estimate ±{card['estimated']:.1f}%, average move the expected way "
            f"{card['actual']:+.1f}%.")
    return summary


def job_summary(lines: list[str], summary: dict) -> str:
    """The run in Markdown, for the GitHub Actions page of the run."""
    out = ["## Daily news check", "", *lines]
    if summary["saved"]:
        out += ["", "| Stock | News | Severity | Headline |", "|---|---|---|---|"]
        for e in sorted(summary["saved"], key=lambda e: -e["severity"]):
            mark = "▲" if e["direction"] > 0 else "▼"
            title = e["title"].replace("|", "\\|")
            out.append(f"| {e['ticker']} | {mark} {news.KINDS.get(e['kind'], e['kind'])} | {e['severity']} | {title} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m stocks.daily", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command")
    imp = sub.add_parser("import", help="copy the estimates in a news_log.json into the record")
    imp.add_argument("file", type=Path)
    sub.add_parser("snapshot", help="save the prices, headlines and report dates for the hosted app")
    args = parser.parse_args(argv)

    try:
        if args.command == "snapshot":
            if not snapshot.enabled():
                print(f"Set {snapshot.DATABASE_ENV} to save a snapshot.", file=sys.stderr)
                return 1
            parts = snapshot.collect()
            snapshot.save(parts)
            print("Saved a snapshot: " + ", ".join(f"{name} {len(data) / 1024:.0f} KB"
                                                   for name, data in parts.items()) + ".")
        elif args.command == "import":
            added = track_record.import_file(args.file)
            print(f"Added {_count(added, 'estimate')} to {track_record.where()} "
                  f"({len(track_record.entries())} in the record now).")
        else:
            lines: list[str] = []

            def out(line: str) -> None:
                print(line)
                lines.append(line)

            summary = run(out)
            if page := os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(page, "a") as f:
                    f.write(job_summary(lines, summary))
    except OSError as e:
        print(f"Couldn't save the track record: {e}", file=sys.stderr)
        return 1
    except Exception as e:                 # Yahoo didn't answer: keep the last snapshot as it is
        if args.command != "snapshot":
            raise
        print(f"Couldn't save a snapshot: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
