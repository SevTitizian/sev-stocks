# Sev Stocks

[![CI](https://github.com/SevTitizian/sev-stocks/actions/workflows/ci.yml/badge.svg)](https://github.com/SevTitizian/sev-stocks/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)

A live dashboard for the 50 largest S&P 500 companies that reads each stock's
news, estimates how far that news could move the price, and then checks its own
estimates against what the stocks actually did.

**Live demo:** [sev-stocks.streamlit.app](https://sev-stocks.streamlit.app)

![Rankings](docs/screenshots/rankings.png)

| News impact | Why it's moving |
|---|---|
| ![News impact](docs/screenshots/news.png) | ![Why it's moving](docs/screenshots/moving.png) |
| **Sector map (dark mode)** | **Track record** |
| ![Sector map](docs/screenshots/map_dark.png) | ![Track record](docs/screenshots/record.png) |
| **Stock detail: against its sector and the top 50** | |
| ![Stock detail](docs/screenshots/detail.png) | |

## Highlights

- **Two interchangeable news readers behind one interface.** A rule-based
  keyword reader that costs nothing, and a Claude reader that reads headlines in
  context. Claude's answers are constrained to a JSON schema, its instructions
  are prompt-cached, answers are cached for a week by a hash of the headlines,
  and each scan shows what it cost. If Claude fails for a stock, that stock falls
  back to keyword matching and the page says why.
- **Estimates that grade themselves.** Every estimate is logged, then scored
  three trading days later against the stock's move net of the rest of the
  market. Once 20 are checked, the app can rescale future estimates, with a
  separate scale for each kind of news that is pulled toward the overall scale
  when there's little data for that kind.
- **Works where its data source doesn't.** Yahoo Finance blocks the cloud
  host, so a scheduled GitHub Action, which Yahoo does answer, saves a market
  snapshot to Postgres every 15 minutes, and the hosted app falls back to it.
- **A record that grows on its own.** A GitHub Action reads the news after
  every weekday's close and checks old estimates, so the record keeps growing
  while nobody has the app open. Locally the record is a JSON file; deployed, it
  lives in Postgres (Neon), where each change runs in one transaction under an
  advisory lock, so the app and the job never overwrite each other's entries.
- **Built to keep working when the data sources don't.** Retries with backoff,
  a last-known-good fallback for quotes, saved price history and earnings dates,
  and writes that go to a temporary file first, so a crash or two browser tabs
  saving at once never leave a half-written file.
- **Fast without hammering Yahoo.** One screener request ranks 250 stocks
  instead of a request per stock, results are cached in memory and on disk, and
  the expensive news tabs only do their work while they're open.
- **A real market calendar.** NYSE hours, holidays (with their weekend rules)
  and 1 PM early closes, used for the market status, the countdown to the next
  open or close, and for scoring estimates.
- **Tested end to end.** 369 tests with 97% line coverage run offline in about
  15 seconds against a made-up market and a fake Claude client, including every
  tab rendered through Streamlit's AppTest. The track record tests run on both
  the JSON file and a real Postgres, including two copies saving the same story
  at once and a connection dropped mid-run. GitHub Actions runs them with the
  linter on every push.
- **Readable for everyone.** A colorblind-safe blue/red palette, numbers that
  line up, light and dark themes, and a phone layout.

<img src="docs/screenshots/phone.png" alt="The dashboard on a phone" width="260">

## How it works

```mermaid
flowchart LR
    subgraph Sources
        W[Wikipedia<br>S&P 500 list]
        Y[Yahoo Finance<br>quotes, prices, news,<br>earnings dates]
        C[Claude API]
    end
    subgraph stocks["stocks/ (data and math, no UI)"]
        MD[market_data]
        RD[reader:<br>keyword or Claude]
        ES[estimates]
        TR[track_record]
        ST[(storage:<br>data/ folder)]
        DB[(Postgres<br>on Neon)]
    end
    GA[GitHub Actions:<br>daily job,<br>snapshot every 15 min] --> DJ[stocks/daily]
    DJ -->|snapshot| DB
    subgraph tabs["tabs/ (one file per tab)"]
        T[Rankings, Sector map,<br>Stock detail, News impact,<br>Why it's moving, Earnings,<br>Track record]
    end
    W --> MD
    Y --> MD
    Y --> RD
    C --> RD
    MD --> ES
    RD --> ES
    ES --> TR
    MD --> T
    ES --> T
    TR --> T
    MD <--> ST
    RD <--> ST
    TR <--> ST
    TR <-.->|when deployed| DB
    DB -.->|when Yahoo refuses| MD
    DJ --> RD
    DJ --> TR
```

`stocks/` never imports the UI, so all the logic can be tested without a
browser; `tabs/` only draws. `app.py` lays out the page and passes each tab the
data it needs.

**Built with** Python 3.12, Streamlit, pandas, Plotly, yfinance, the Anthropic
Python SDK, Postgres (Neon) with psycopg, GitHub Actions, pytest and ruff.

## Run it

You need Python 3.12 on macOS or Linux.

    git clone https://github.com/SevTitizian/sev-stocks.git
    cd sev-stocks
    ./run.sh

The first run creates a virtual environment and installs the dependencies.

It opens at http://localhost:8501 and loads in a few seconds. Stop it with Ctrl+C.

### Put a public demo online

The app runs on [Streamlit Community Cloud](https://share.streamlit.io) for free:

1. Sign in there with GitHub and choose **Create app**.
2. Pick this repository, the `main` branch and `app.py`. Under **Advanced
   settings**, choose Python 3.12 and add these secrets (the database is the
   next section's):

       SEV_STOCKS_DEMO = "1"
       SEV_STOCKS_DATABASE_URL = "postgresql://..."

3. Press **Deploy**.

`SEV_STOCKS_DEMO=1` turns on demo mode: each visitor's watchlist and settings
last only for their visit instead of being shared, and headlines are always read
by keyword, so visitors can't run up a Claude bill.

### Keep the track record in a database

A deployed app loses its files whenever it restarts, so online the track
record belongs in Postgres. [Neon](https://neon.com)'s free plan is plenty:

1. Create a Neon project (or a new database in one you have) and copy its
   connection string. The pooled one is fine.
2. Add it to the Streamlit app's secrets, next to the demo one:

       SEV_STOCKS_DATABASE_URL = "postgresql://..."

3. Add the same string as a GitHub Actions secret named
   `SEV_STOCKS_DATABASE_URL` (the repository's **Settings → Secrets and
   variables → Actions**). That turns on the daily job.

The app makes its `track_record` table on first use. The variable has its own
name, not the usual `DATABASE_URL`, so it never picks up another app's
database. To move a record you've built on your own computer into the database:

    SEV_STOCKS_DATABASE_URL="postgresql://..." .venv/bin/python -m stocks.daily import data/news_log.json

It skips estimates the database already has.

### When Yahoo won't answer the server

Yahoo Finance refuses requests from many cloud servers, Streamlit Community
Cloud's among them, while it answers GitHub's. So
`.github/workflows/snapshot.yml` runs `python -m stocks.daily snapshot` every
15 minutes while the market is open. It saves the top 50's quotes, a year of
daily closes, each stock's headlines and its report dates to the database
(about half a megabyte, replaced each time). When Yahoo refuses the app, the
app shows the latest snapshot instead, with a note saying how old it is, and
doesn't ask Yahoo again for five minutes, so visitors don't wait on it. Every
tab works from the snapshot except watchlist stocks outside the top 50, which
it doesn't cover.

The snapshot is only saved from Yahoo's own answers: if Yahoo refuses GitHub
too, the job fails and the last snapshot stays as it was. GitHub turns off a
public repository's scheduled jobs after 60 days without a commit, so
`.github/workflows/keepalive.yml` switches them back on every week.

### The daily job

`.github/workflows/daily.yml` runs `python -m stocks.daily` at 21:40 UTC on
weekdays, after the close. It reads the news for the top 50 with keyword
matching (never Claude, so it's free), saves the estimates, checks the ones
whose three trading days have passed, and prints a summary in the run's log
and on the run's page, with a table of the stories it saved.
Without the secret it skips with a warning. Run it by hand from the Actions
tab (**Daily news check → Run workflow**), or on your own computer, where it
uses `data/news_log.json` unless the variable is set:

    .venv/bin/python -m stocks.daily

## What it shows

- **Header**: whether the market is open, by the NYSE's hours and holidays (and
  its 1 PM early closes), how long until it closes or opens, and a strip with the combined market cap, the
  cap-weighted move today, how many are up or down, and the best and worst stock.
- **Rankings**: price, today's move, market cap, 1-month, year-to-date and 1-year
  returns, plus a 30-day trend line for each stock. Click a column header to sort,
  or a stock to open it in Stock detail. **Download as CSV** saves the table.
- **Sector map**: a treemap sized by market cap and colored by today's move, and
  under it each sector's move today (weighted by market cap) with its best and
  worst stock.
- **Stock detail**: one stock over 1M, 3M, 6M, YTD or 1Y: its price, with ▲/▼
  where news came out and ◆ on earnings report days, or **Compare**, its change
  next to the rest of its sector and the top 50. Also its 52-week range, how
  far it is from its high, its typical day, its next report, and its latest news.
- **News impact**: reads each stock's recent headlines, picks out events such as
  earnings, contracts, lawsuits or scandals, and estimates how far news like that
  usually moves the stock. Click a row to see the headlines behind an estimate.
- **Why it's moving**: stocks moving more than twice their usual daily amount
  today, with the headlines from the last three days that might explain it, any
  earnings report, and how the rest of their sector is doing. A chart splits
  each move into the part its sector explains and the stock's own part.
- **Earnings**: when each company reports next (before the open or after the
  close), how far the stock moved on its last four report days, and analysts'
  earnings-per-share estimate.
- **Track record**: how the News impact estimates have done against what the
  stocks actually did. **Download the record as CSV** saves every estimate.

The sidebar has a Refresh button, a one-minute auto-refresh toggle, the
watchlist, and a sector filter (all sectors until you pick some). Every
refresh re-ranks the list, so a company that climbs into the top 50 shows up
right away. On a phone the sidebar folds away behind the » button at the top.

### Watchlist

Type a ticker into the watchlist box (SHOP, or BRK.B) and press Enter. Any
US-listed stock or fund works. Watchlist stocks appear next to the top 50 with
a ★ and no rank, and every tab covers them. A **Show** switch picks the top 50,
the watchlist, or both. The list is saved on this computer.

## News impact

The News impact tab estimates how each stock might move on its recent news. A
CEO caught in a scandal points down. A large government contract points up.

How an estimate is made:

1. The app reads up to 20 headlines per stock from Yahoo Finance, from the last
   two weeks, and groups them into events.
2. Each event is good or bad news with a severity from 1 (minor) to 5 (extreme),
   judged against the company's size. A $2 billion contract means more to a
   $50 billion company than to a $3 trillion one.
3. The expected move is the severity times the stock's typical daily move (the
   standard deviation of its last 60 daily returns): 0.5, 1, 2, 3.5 or 6 typical
   days. The likely range runs from half to one and a half times that. A stock's
   events add up.
4. "Moved since the news" is the change since the last close before the first
   story, minus the move of the rest of the top 50 over the same days, so a broad
   rally isn't mistaken for a reaction. For market-wide news such as tariffs, the
   market's move stays in.
5. The status compares the two: Priced in, Partly priced in, Little reaction,
   Market disagrees, or Not traded yet when the news came out after the last close.

When a company reports earnings within two weeks, its detail view says so, with
how far its last few reports moved it.

These are rough rules of thumb drawn from headlines, not predictions or
investment advice.

### Two ways to read the headlines

**Keyword matching** is the default. It needs no setup and costs nothing. It
matches phrases such as "wins contract", "CEO resigns" or "cuts outlook" when the
company is named close by, and rescans every 15 minutes while a news tab is open.
It misses context, such as whether a forecast beat what analysts expected.

**Claude** reads every headline in context. It groups stories about the same
event, skips opinion pieces and roundups, and rates each event against the
company's size. To use it, sign in with a Claude Console account (separate from
claude.ai, and billed separately), then restart the app:

    brew install anthropics/tap/ant    # on Linux, get ant from github.com/anthropics/anthropic-cli/releases
    ant auth login

Or set an API key from the Console instead: `export ANTHROPIC_API_KEY=...`

With Claude, a scan only runs when you press **Scan the news**. Pick the model
in the tab: Claude Opus 5.5 (the default, about $2 to scan the top 50), Claude
Sonnet 5.5 (about half that), or Claude Haiku 5.5 (about 5 cents). The menu
shows the estimate for each, and the page shows what each scan actually cost.
Your choice is remembered. To start with a different model:

    SEV_STOCKS_MODEL=claude-haiku-5-5 ./run.sh

Answers are saved in `data/news_cache.json` for a week, so stocks whose
headlines haven't changed cost nothing to scan again.

Requests to Opus and Sonnet use Anthropic's server-side fallback: if a safety
check declines a request, the API retries it on another Claude model instead
of failing. If Claude can't read a stock's headlines at all, that stock falls
back to keyword matching and the page says why.

### Alerts

When a major story (severity 4 or 5) turns up for a stock on the page, a notice
pops up in the corner, once per story. With auto-refresh on, the app checks the
news with keyword matching every 15 minutes even when no news tab is open, so
alerts arrive without you looking. Claude only reads the news when you press
the button, since each scan costs money, so with Claude the alerts come with
each scan.

## Track record

Every estimate is saved when the app reads the news. Three trading days later
the app checks it against how far the stock actually moved from the close
before the news, measured like "Moved since the news". The Track record tab
shows:

- how often the stock moved the way the news pointed (a coin flip gets about half)
- the average estimate next to the average move that actually happened
- a chart of each estimate against its actual move
- the same scores for each severity level, each kind of news, and for keywords
  against Claude

Stories whose headlines already report the move ("Lam Research up 7% as...")
are saved but not counted, since the headline gives the answer away.

The record is kept in `data/news_log.json`, or in Postgres when
`SEV_STOCKS_DATABASE_URL` is set (see [Keep the track record in a
database](#keep-the-track-record-in-a-database)). Every change is one
transaction under a lock, and only the entries it touches are written.

Once 20 estimates have been checked, the tab offers to scale the estimates to
match the record. If stocks have moved half as far as estimated, estimates are
halved. Each kind of news (contracts, lawsuits, and so on) also gets its own
scale, blended with the overall one by how many of that kind were checked: with
10 they count equally, so a kind with two lucky estimates barely moves. The
record itself keeps the unscaled estimates.

## Data

- Members: Wikipedia's "List of S&P 500 companies" table.
- Prices and market caps: Yahoo Finance via `yfinance`. Quotes can be delayed up to 15 minutes.
- News, earnings dates and watchlist quotes: Yahoo Finance via `yfinance`.
- Companies with two share classes (Alphabet, Fox, News Corp) count once.

Prices and the ranking come from one Yahoo screener request (the 250 largest
US stocks), matched against the S&P 500 list. If Yahoo doesn't respond, the
app shows the last successful result and says when it's from.

## Files it saves

In the `data/` folder next to the app, which it creates on the first run (or in
the folder `SEV_STOCKS_DATA_DIR` names):

- `settings.json`: the watchlist, the Claude model, and whether to scale estimates.
- `news_log.json`: the track record, unless it's kept in a database.
- `news_cache.json`: Claude's answers, kept a week.
- `last_good.csv`: the last market data that loaded, shown if Yahoo doesn't respond.
- `price_history.pkl`: a year of daily closes. A restart within 15 minutes of
  downloading them doesn't download them again, and they stand in if Yahoo
  doesn't respond.
- `earnings_dates.pkl`: report dates, looked up twice a day. Looking them up
  takes a few seconds for 50 stocks, so a restart reuses these.

Git ignores the folder.

## How it's organized

    app.py                the page: header, sidebar, summary strip, and the tabs
    tabs/                 one file per tab, each with a show() that draws it
      rankings.py         Rankings
      sector_map.py       Sector map
      stock_detail.py     Stock detail
      news_impact.py      News impact
      why_its_moving.py   Why it's moving
      earnings.py         Earnings
      track_record.py     Track record
      news_scan.py        reading the news while the page is open, and the alerts
      shared.py           colors and formatting the tabs share
    assets/               the tab icon and a little CSS for the header and summary strip
    .streamlit/           config.toml: the theme (font, colors, corners), and no Deploy button
    stocks/               getting the data and doing the math; nothing here draws the page
      market_data.py      the top 50, the watchlist and their prices
      market_hours.py     when the NYSE is open: its hours, holidays and early closes
      news.py             headlines from Yahoo Finance
      keyword_reader.py   reading headlines with keyword rules
      claude_reader.py    reading headlines with Claude
      reader.py           picking a reader, and reading many stocks at once
      estimates.py        expected moves, and how far a stock has moved since the news
      earnings.py         report dates and report-day moves
      movers.py           stocks moving more than usual today
      track_record.py     saving estimates and checking them three trading days later,
                          in news_log.json or Postgres
      daily.py            the daily job: read the news and check old estimates, nobody looking
      snapshot.py         prices and news saved by a scheduled job, for a server Yahoo won't answer
      storage.py          where files are saved, and the settings
    tests/                the tests (see below)
    data/                 what the app saves between runs
    docs/screenshots/     the pictures in this README
    .github/workflows/    ci.yml: the linter and the tests on every push; daily.yml: the daily job;
                          snapshot.yml: the market snapshot; keepalive.yml: keeps the schedules on
    run.sh                starts the app
    requirements.txt      what the app needs (requirements-dev.txt adds pytest and ruff)
    pyproject.toml        settings for pytest, coverage and ruff

## Tests

After `./run.sh` has created the virtual environment:

    .venv/bin/pip install -r requirements-dev.txt
    .venv/bin/pytest                 # the tests
    .venv/bin/pytest --cov           # the tests, with line coverage (97%)
    .venv/bin/ruff check .           # the linter

The tests run offline. A made-up market stands in for Wikipedia and Yahoo
Finance (the S&P list, quotes, prices, headlines and earnings dates), and a
fake client stands in for Claude, so they need no internet, no Claude account
and no money. There are 369 of them and they take about 15 seconds. A run fails
if it takes longer than 3 minutes, even when every test passes. GitHub Actions
runs the linter and the tests on every push and pull request, a second time
with the clock set to UTC+14, since the market's days are New York's whatever
time zone the computer is in.

The track record tests also run on Postgres when `TEST_DATABASE_URL` names a
database they may empty; CI starts one for them. Without it, those 35 are
skipped:

    TEST_DATABASE_URL=postgresql://localhost/sevtest .venv/bin/pytest

Each test file covers one file of the app:

- `test_<name>.py` covers `stocks/<name>.py`, such as `test_estimates.py`.
- `test_tab_<name>.py` covers the tab in `tabs/<name>.py`, running the whole
  app with that tab open.
- `test_shared.py` covers `tabs/shared.py`. `test_app.py` covers `app.py`: the
  header and summary strip, the sidebar, and what happens when Yahoo doesn't respond.
- `fake_market.py` is the made-up market, `helpers.py` holds what the tests
  share, and `conftest.py` gives every test its own empty data folder.

To also check the app against real market data (about 15 seconds; it never
uses Claude):

    .venv/bin/pytest -m live
