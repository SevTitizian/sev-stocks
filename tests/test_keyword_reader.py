"""stocks/keyword_reader.py: which headlines become events, and of what
kind, direction and severity.

Each case is a headline as Yahoo lists it, the stock whose news it is, and
the events the reader should find in it (an empty list means none).
"""

import pytest

from helpers import article
from stocks.keyword_reader import read_with_keywords, reports_own_move

# (ticker, company, market cap, headline, expected [(kind, direction, severity)])
CASES = [
    ("UNH", "UnitedHealth Group", 3.3e11, "UnitedHealth CEO resigns amid DOJ probe", [("leadership",-1,4)]),
    ("LMT", "Lockheed Martin", 1.1e11, "Lockheed Martin wins $11 billion Pentagon contract for F-35 parts", [("contract",1,4)]),
    ("RTX", "RTX Corporation", 2.5e11, "RTX awarded $1 billion Army contract", [("contract",1,3)]),
    ("AMZN", "Amazon", 2.7e12, "Amazon wins $10 billion government cloud contract", [("contract",1,3)]),
    ("NVDA", "Nvidia", 4.5e12, "Nvidia beats estimates and raises outlook on AI demand", [("guidance",1,3)]),
    ("NKE", "Nike, Inc.", 1e11, "Nike tops profit estimates but cuts full-year outlook", [("guidance",-1,3)]),
    ("TSLA", "Tesla, Inc.", 1.4e12, "Tesla recalls 2 million vehicles over Autopilot defect", [("operations",-1,2)]),
    ("AAPL", "Apple Inc.", 4.8e12, "Apple sued by DOJ over smartphone monopoly", [("legal",-1,3)]),
    ("META", "Meta Platforms", 1.8e12, "Meta hit with $1.3 billion EU fine over data transfers", [("legal",-1,1)]),
    ("META", "Meta Platforms", 1.8e12, "Judge dismisses shareholder lawsuit against Meta", [("legal",1,2)]),
    ("PFE", "Pfizer", 1.6e11, "Pfizer to acquire Seagen for $43 billion", [("deal",-1,3)]),
    ("SGEN", "Seagen", 4e10, "Pfizer to acquire Seagen for $43 billion", [("deal",1,5)]),
    ("SGEN", "Seagen", 4e10, "Seagen agrees to be acquired by Pfizer", [("deal",1,5)]),
    ("PFE", "Pfizer", 1.6e11, "Seagen agrees to be acquired by Pfizer", [("deal",-1,1)]),
    ("NVDA", "Nvidia", 4.5e12, "Nvidia-backed startup to be acquired by Cisco", []),
    ("GS", "Goldman Sachs", 2.6e11, "Goldman Sachs upgrades Apple to buy", []),
    ("AAPL", "Apple Inc.", 4.8e12, "Goldman Sachs upgrades Apple to buy", [("analyst",1,2)]),
    ("GS", "Goldman Sachs", 2.6e11, "Apple upgraded to buy at Goldman Sachs", []),
    ("LLY", "Lilly (Eli)", 1e12, "FDA approves Eli Lilly's obesity pill", [("product",1,3)]),
    ("MRK", "Merck & Co.", 3.5e11, "FDA rejects Merck's experimental cancer drug", [("product",-1,3)]),
    ("XOM", "ExxonMobil", 6.7e11, "Exxon Mobil cuts dividend for the first time in decades", [("capital",-1,3)]),
    ("AAPL", "Apple Inc.", 4.8e12, "Apple announces $110 billion buyback, raises dividend", [("capital",1,2)]),
    ("MU", "Micron Technology", 1.2e12, "China bans Micron chips in critical infrastructure", [("macro",-1,2)]),
    ("AAPL", "Apple Inc.", 4.8e12, "Trump threatens new tariffs on Apple iPhones made in India", [("macro",-1,2)]),
    ("NVDA", "Nvidia", 4.5e12, "US eases export curbs on Nvidia chips to China", [("macro",1,2)]),
    ("BA", "Boeing", 1.5e11, "Boeing 737 MAX grounded after door plug blowout", [("operations",-1,3)]),
    ("INTC", "Intel", 6.3e11, "Intel to cut 15,000 jobs in sweeping restructuring", [("operations",-1,1)]),
    ("TSLA", "Tesla, Inc.", 1.4e12, "Tesla CFO steps down", [("leadership",-1,3)]),
    ("WMT", "Walmart", 8.3e11, "Walmart CEO accused of sexual harassment in lawsuit", [("scandal",-1,4)]),
    ("AAPL", "Apple Inc.", 4.8e12, "Apple strikes deal with OpenAI to bring ChatGPT to Siri", []),
    ("NVDA", "Nvidia", 4.5e12, "Why Nvidia Could Be the Best AI Stock of 2027", []),
    ("NVDA", "Nvidia", 4.5e12, "Is Nvidia a buy after its record quarter?", []),
    ("NVDA", "Nvidia", 4.5e12, "3 Reasons I Keep Buying Nvidia Stock", []),
    ("NVDA", "Nvidia", 4.5e12, "Nvidia reports record revenue as data center sales soar", [("earnings",1,3)]),
    ("TSLA", "Tesla, Inc.", 1.4e12, "Tesla delays Cybercab production to 2027", [("product",-1,2)]),
    ("GOOGL", "Alphabet Inc.", 4.2e12, "Google Partners With NowVertical to Develop AI Fraud Detection Service", [("partnership",1,1)]),
    ("LRCX", "Lam Research", 4.3e11, "Lam Research (LRCX) Gets Paid Even When Nobody Orders a New Machine", []),
    ("KO", "Coca-Cola Company (The)", 3.7e11, "Coca-Cola Stock Has Survived Every Crash Since 1919. Here's How It Held Up in the Last 3.", []),
    ("GS", "Goldman Sachs", 2.6e11, "Goldman Sachs Cuts 2027 US Growth Forecast to 2% Amid AI Investment Concerns", []),
    ("PANW", "Palo Alto Networks", 3.3e11, "Palo Alto Networks Stocks Jump 7.41% to a Record as Wells Fargo Lifts Target", [("analyst",1,1)]),
    ("INTC", "Intel", 6.3e11, "Intel Stocks Fall 4.31% as GF Securities Cuts Target on PC Weakness", [("analyst",-1,1)]),
    ("JPM", "JPMorgan Chase", 8.8e11, "Wells Fargo Is Down 17.6% in 2026. Why JPMorgan Just Upgraded It Anyway", []),
    ("WFC", "Wells Fargo", 2.4e11, "Wells Fargo Is Down 17.6% in 2026. Why JPMorgan Just Upgraded It Anyway", [("analyst",1,2)]),
    ("UNH", "UnitedHealth Group", 3.3e11, "Piper Sandler Adjusts UnitedHealth Price Target to $507 From $504", []),
    ("UNH", "UnitedHealth Group", 3.3e11, "Barclays Adjusts UnitedHealth Price Target to $396 From $440", [("analyst",-1,1)]),
    ("TSLA", "Tesla, Inc.", 1.4e12, "Tesla cuts delivery target for 2027", [("guidance",-1,3)]),
    ("WMT", "Walmart", 8.3e11, "Major bread maker recalls 36 products sold at Walmart, Costco, Aldi, Target", []),
    ("LLY", "Lilly (Eli)", 1e12, "The FDA Approved Novo's Glemway, and Novo's Stock Still Fell. That's Good News for Eli Lilly", []),
    ("V", "Visa Inc.", 6.8e11, "Visa (V) shares slip after DOJ antitrust lawsuit over debit cards", [("legal",-1,3)]),
    ("BRK-B", "Berkshire Hathaway", 1.1e12, "Berkshire Hathaway reports record operating earnings", [("earnings",1,3)]),
    ("MSFT", "Microsoft", 3.8e12, "Microsoft hit by global outage affecting Teams and Outlook", [("operations",-1,2)]),
    ("LRCX", "Lam Research", 1.4e11, "Lam Research Stocks Climb 5.48% as Texas Mega-Fabs Lift Equipment Outlook", []),
    ("SNDK", "Sandisk", 3e10, "Sandisk (SNDK) Stock Falls As Weak NAND Outlook Hits Chip Sector", []),
    ("UNH", "UnitedHealth Group", 3.3e11, "UnitedHealth Sees 2027 EPS Above $23.50 as It Plans to Shrink Membership", []),
    ("UNH", "UnitedHealth Group", 3.3e11, "UnitedHealth sees 2027 profit above analysts' estimates", [("guidance",1,3)]),
    ("TGT", "Target", 5e10, "Target forecasts holiday sales below estimates", [("guidance",-1,3)]),
    ("META", "Meta Platforms", 1.8e12, "Meta raises 2027 spending forecast as AI race heats up", []),
    ("GOOGL", "Alphabet Inc.", 3.8e12, "NowVertical Partners with Google Cloud to Launch Atalaya, an AI-Powered Fraud and Collusion Intelligence Solution", [("partnership",1,1)]),
    ("AAPL", "Apple Inc.", 4e12, "Apple launches new iPhone with satellite messaging", [("product",1,1)]),
    ("AMZN", "Amazon", 2.4e12, "Exclusive: Amazon's Zoox unveils robotaxi for Las Vegas", [("product",1,1)]),
    ("RTX", "RTX Corporation", 2.3e11, "RTX's Raytheon Wins $1.9 Billion Patriot Air Defense System Contract for Germany", [("contract",1,2)]),
    ("MRVL", "Marvell Technology", 1e11, "Marvell Falls 4% as Micron’s $68 Billion Forecast Underwhelms", []),
    ("MU", "Micron Technology", 2e11, "Marvell Falls 4% as Micron’s $68 Billion Forecast Underwhelms", [("guidance",-1,3)]),
    ("MA", "Mastercard", 5e11, "Why Guggenheim Started Mastercard (MA) at Buy", [("analyst",1,1)]),
    ("GS", "Goldman Sachs", 2e11, "Goldman Sachs starts Apple at Buy", []),
    ("AAPL", "Apple Inc.", 4e12, "Goldman Sachs starts Apple at Buy", [("analyst",1,1)]),
    ("LRCX", "Lam Research", 1.4e11, "Applied Materials Soars 6%, Lam Research Up 7% as Chip Rally Extends on Easing China Trade Fears", [("macro",1,2)]),
    ("AAPL", "Apple Inc.", 4e12, "Apple slides as rising trade tensions threaten iPhone sales", [("macro",-1,2)]),
    ("NVDA", "Nvidia", 4.5e12, "Nvidia shares rise after chipmaker's upbeat forecast", [("guidance",1,3)]),
    ("NVDA", "Nvidia", 4.5e12, "Nvidia tops Wall Street's forecasts", [("earnings",1,3)]),
    ("NVDA", "Nvidia", 4.5e12, "Nvidia's forecast tops estimates", [("guidance",1,3)]),
]


@pytest.mark.parametrize("ticker, company, cap, title, want", CASES,
                         ids=[f"{c[0]}: {c[3][:60]}" for c in CASES])
def test_headline(ticker, company, cap, title, want):
    reading = read_with_keywords([article(title)], ticker, company, cap)
    assert sorted((e.kind, e.direction, e.severity) for e in reading.events) == sorted(want)


def test_one_event_per_headline():
    """A headline with several matches counts once, as its most severe."""
    reading = read_with_keywords([article("UnitedHealth CEO resigns amid DOJ probe")],
                                 "UNH", "UnitedHealth Group", 3.3e11)
    assert len(reading.events) == 1


def test_events_group_their_headlines():
    """Two headlines about the same kind of news become one event."""
    titles = ["Lockheed Martin wins $11 billion Pentagon contract for F-35 parts",
              "Lockheed Martin awarded $2 billion Navy contract"]
    reading = read_with_keywords([article(t, n=i) for i, t in enumerate(titles)],
                                 "LMT", "Lockheed Martin", 1.1e11)
    assert [(e.kind, len(e.articles)) for e in reading.events] == [("contract", 2)]
    assert reading.reader == "keywords"


def test_no_headlines():
    assert read_with_keywords([], "AAPL", "Apple Inc.", 4e12).events == []


# Headlines that report the stock's own move come out after the move began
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
    assert reports_own_move(title, ticker, company) is reports
