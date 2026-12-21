"""Reading headlines with keyword rules: free and always available, but rougher than Claude.

Each rule matches a phrase such as "wins contract" or "CEO resigns", and only
counts when the company is named close by. Questions, opinion pieces and
speculation are skipped. Also here: spotting a headline that reports the
stock's own price move ("Lam Research up 7%"), which comes out after the move.
"""

from __future__ import annotations

import re
from functools import lru_cache

from stocks.news import Article, Event, Reading


def _rx(pattern: str) -> re.Pattern:
    # "[^.]" in a pattern means "any character in the same sentence"; the period
    # in a number such as "$1.3 billion" doesn't end the sentence
    return re.compile(pattern.replace("[^.]", r"(?:[^.]|\.(?=\d))"), re.IGNORECASE)


# Headlines that are opinion or speculation rather than news
_NOT_NEWS = re.compile(
    r"\?\W*$"                                   # questions: "Is it time to buy...?"
    r"|^\W*(?i:opinion|op-ed|commentary)\b"     # labelled opinion
    r"|\b(I|I'm|I’m|I've|I’ve|My|Me)\b"         # first person: "...that I keep buying"
    r"|\b(?i:could|might|would|should)\b")      # speculation: "...could face pressure"

_ESTIMATES = r"(estimates?|expectations?|forecasts?|consensus|views?)"
_RESULTS = r"(revenue|sales|profits?|earnings|eps)"
_FORESEES = r"(sees|forecasts?|expects?|projects?|guides?)"
_STARTS = r"(initiat\w*|starts?|started|begins?|began)"            # an analyst's first rating
_TRADE_MOOD = r"(trade|tariff|export)\b[^.]{0,10}\b(fears?|tensions?|worries|concerns?)"
_GOALS = ("sales", "revenue", "profit", "margin", "earnings", "delivery", "production",
          "growth", "cost", "savings")
_OUTLOOK = rf"(guidance|forecasts?|outlook|projections?|({'|'.join(_GOALS)}) targets?)"
# A bare "target" in a headline is an analyst's price target ("Wells Fargo lifts
# target"), unless it's a goal like a sales target
_TARGET = r"(price target|" + "".join(f"(?<!{w} )" for w in _GOALS) + r"target)"
_TRADE = (r"(tariffs?|export (controls?|curbs?|bans?|restrictions?|limits?|rules?)|sanctions?|"
          r"trade (war|curbs?|restrictions?))")
_LAWSUIT = r"(lawsuits?|case|suit|charges|probe|investigation|dispute)"

# Each rule: kind, direction (+1 good, -1 bad, 0 decided later), severity,
# pattern, an optional special step, and where the company must be named:
# "near" the phrase, "before" it, as the "subject" at the start of the headline,
# or "any"where in it. A headline gives at most one event: the most severe rule
# it matches, or among equals the first listed, so specific phrases go first.
_RULES = [
    ("deal", 0, 0, _rx(r"\b(to be (acquired|bought)|agrees? to be (acquired|bought)|acquired by|"
                       r"explor\w+ (a )?sale|receives? (a )?(takeover|buyout) (offer|bid)|takeover target)\b"),
     "passive deal", "any"),
    ("deal", 0, 0, _rx(r"\b(to acquire|agrees? to (acquire|buy)|agreed to (acquire|buy)|in talks to (acquire|buy)|"
                       r"deal to (acquire|buy)|acquires|acquisition of|merger with|merge with|to merge)\b"),
     "active deal", "any"),
    ("analyst", 0, 1, _rx(rf"\b{_TARGET}\b[^.]{{0,40}}?\bto \$?([\d,]+(?:\.\d+)?)\b[^.]{{0,10}}?"
                          rf"\bfrom \$?([\d,]+(?:\.\d+)?)"), "target change", "any"),
    ("analyst", -1, 2, _rx(r"\bdowngrade[sd]?\b|\bcut to (sell|underweight|underperform|neutral|hold)\b"),
     "rating", "any"),
    ("analyst", +1, 2, _rx(r"\bupgrade[sd]?\b|\braised to (buy|overweight|outperform)\b"), "rating", "any"),
    ("analyst", +1, 1, _rx(rf"\b{_STARTS}\b[^.]{{0,40}}\b(at|with)( an?)? (strong )?(buy|outperform|overweight)\b"),
     "rating", "any"),
    ("analyst", -1, 1, _rx(rf"\b{_STARTS}\b[^.]{{0,40}}\b(at|with)( an?)? (sell|underperform|underweight)\b"),
     "rating", "any"),
    ("analyst", -1, 1, _rx(rf"\b(cuts?|lowers?|lowered|slashes?|slashed|trims?|trimmed|reduces?|reduced)\b"
                           rf"[^.]{{0,40}}\b{_TARGET}\b|\b{_TARGET}\b[^.]{{0,20}}\b(cuts?|lowered|slashed|"
                           rf"trimmed|reduced)\b"), "rating", "any"),
    ("analyst", +1, 1, _rx(rf"\b(raises?|raised|lifts?|lifted|boosts?|boosted|hikes?|hiked|ups)\b[^.]{{0,40}}"
                           rf"\b{_TARGET}\b|\b{_TARGET}\b[^.]{{0,20}}\b(raised|lifted|boosted|hiked)\b"),
     "rating", "any"),
    ("scandal", -1, 3, _rx(r"\b(scandal|misconduct|harass\w*|embezzl\w*|brib(e|es|ed|ery)|cover-?up|"
                           r"inappropriate relationship|accounting (irregularit\w+|probe|errors?)|"
                           r"whistle-?blower|insider trading|(securities|accounting|wire) fraud)\b|"
                           r"\b(accus\w+|alleg\w+|charged|probe|investigat\w+)\b[^.]{0,30}\bfraud\w*\b|"
                           r"\bfraud\w*\b[^.]{0,20}\b(charges?|probe|investigation|lawsuit|suit|scheme|"
                           r"allegations?|case|claims)\b"), None, "near"),
    ("leadership", -1, 3, _rx(r"\b(ceo|chief executive|cfo|chief financial officer|founder|chair(man|woman)?)\b"
                              r"[^.]{0,60}\b(resign\w*|steps? down|stepping down|ousted|fired|departs?|"
                              r"departure|exits?|quits?|terminated)\b|"
                              r"\b(ousts?|fires?)\b[^.]{0,30}\b(ceo|chief executive|cfo)\b"), None, "near"),
    ("legal", +1, 2, _rx(rf"\b(wins?|won)\b[^.]{{0,30}}\b(lawsuit|case|appeal|ruling|trial|dispute)\b|"
                         rf"\b{_LAWSUIT}\b[^.]{{0,20}}\b(dismissed|dropped|thrown out|ended|closed)\b|"
                         rf"\b(dismiss\w*|drops?|ends?|closes?|settles?)\b[^.]{{0,30}}\b{_LAWSUIT}\b"),
     None, "near"),
    ("legal", -1, 2, _rx(r"\b(sued|sues|lawsuits?|class[- ]action|antitrust|indict\w*|charged with|"
                         r"criminal charges?|subpoena\w*|probes?|probed|investigat\w+|fined|fine of|"
                         r"penalt(y|ies)|violat\w+|scrutiny)\b|"
                         r"(\$\s?\d[^.]{0,20}|\b(hit with|faces?|slapped with|record)\b[^.]{0,20})\bfines?\b"),
     "legal", "near"),
    ("guidance", -1, 3, _rx(rf"\b(cuts?|lowers?|lowered|slashes?|slashed|reduces?|reduced|trims?|trimmed|"
                            rf"withdraws?|withdrew|pulls?|pulled|suspends?|suspended)\b[^.]{{0,30}}\b{_OUTLOOK}\b|"
                            rf"\b(weak|weaker|soft|softer|disappointing|gloomy|downbeat)\b[^.]{{0,15}}"
                            rf"\b{_OUTLOOK}\b|\b(profit|sales|revenue) warning\b|"
                            rf"\b{_FORESEES}\b[^.]{{0,40}}\bbelow\b[^.]{{0,15}}\b{_ESTIMATES}\b|"
                            rf"\b{_OUTLOOK}\b[^.]{{0,15}}\b(underwhelm\w*|disappoint\w*|falls? short|fell short)\b"),
     "guidance", "near"),
    ("guidance", +1, 3, _rx(rf"\b(raises?|raised|lifts?|lifted|boosts?|boosted|hikes?|hiked|ups|upped|"
                            rf"increases?|increased)\b[^.]{{0,30}}\b{_OUTLOOK}\b|"
                            rf"\b(strong|stronger|upbeat|bullish|rosy|robust|solid)\b[^.]{{0,15}}\b{_OUTLOOK}\b|"
                            rf"\b{_FORESEES}\b[^.]{{0,40}}\babove\b[^.]{{0,15}}\b{_ESTIMATES}\b|"
                            rf"\b{_OUTLOOK}\b[^.]{{0,15}}\b(impress\w*|tops|topped|beats?|exceeds?|exceeded)\b"),
     "guidance", "near"),
    ("earnings", -1, 3, _rx(rf"\b(miss(es|ed)?|falls? short of|fell short of|below|lags?|lagged|trails?|"
                            rf"disappoint\w*)\b[^.]{{0,40}}\b{_ESTIMATES}\b|"
                            rf"\b{_RESULTS}\b[^.]{{0,15}}\b(falls?|fell|drops?|dropped|declines?|declined|"
                            rf"plunges?|plunged|slumps?|slumped|misses?|missed|shrinks?|shrank)\b"),
     None, "near"),
    ("earnings", +1, 3, _rx(rf"\b(beats?|tops?|topped|exceeds?|exceeded|surpass\w*|crush\w*|blows? past)\b"
                            rf"[^.]{{0,40}}\b{_ESTIMATES}\b|"
                            rf"\brecord (\w+ )?(revenue|sales|profits?|earnings|quarter|results)\b|"
                            rf"\b{_RESULTS}\b[^.]{{0,15}}\b(jumps?|jumped|soars?|soared|surges?|surged|"
                            rf"rises?|rose|climbs?|climbed|grows?|grew|doubles?|doubled)\b"), None, "near"),
    ("contract", -1, 2, _rx(r"\b(loses?|lost|cancels?|cancell?ed|terminates?|terminated|scraps?|scrapped|"
                            r"pulls? out of)\b[^.]{0,30}\b(contracts?|deals?|orders?|agreements?|partnerships?)\b"),
     "contract", "near"),
    ("contract", +1, 2, _rx(r"\b(wins?|won|awarded|lands?|landed|secures?|secured|clinches?|clinched|nabs?|"
                            r"nabbed|bags?|bagged|inks?|inked|books?|booked|receives?|received)\b[^.]{0,50}"
                            r"\b(contracts?|orders?|awards?|deals?)\b|\bcontract (win|award)\b"),
     "contract", "near"),
    ("product", -1, 3, _rx(r"\b(fda|regulators?|ema)\b[^.]{0,30}\b(rejects?|rejected|declines?|declined|denies|"
                           r"denied|refuses?|refused|halts?|halted)\b|\bcomplete response letter\b|"
                           r"\b(trial|study)\b[^.]{0,20}\b(fails?|failed|misses?|missed|halted|stopped)\b"),
     None, "near"),
    ("product", -1, 2, _rx(r"\b(delays?|delayed|postpones?|postponed|pushes back)\b[^.]{0,40}"
                           r"\b(launch|release|rollout|production|shipments?|deliveries)\b"), None, "near"),
    ("product", +1, 3, _rx(r"\b(fda|regulators?|ema|european commission)\b[^.]{0,30}\b(approves?|approved|"
                           r"approval|clears?|cleared|grants?|granted|authoriz\w+)\b"), None, "near"),
    ("product", +1, 2, _rx(r"\b(wins?|gets?|receives?|secures?|earns?)\b[^.]{0,20}\b(approval|clearance|"
                           r"authorization)\b"), None, "near"),
    ("product", +1, 1, _rx(r"\b(launch(es|ed)?|unveils?|unveiled|debuts?|debuted|introduces?|introduced|"
                           r"rolls? out|rolled out)\b"), None, "subject"),
    ("operations", -1, 3, _rx(r"\b(grounded|explosion|fatal\w*|deaths?|killed|bankrupt\w*)\b|"
                              r"\b(plane|jet|aircraft|vehicle|car|helicopter|train|robotaxi)s? crash(es|ed)?\b"),
     None, "before"),
    ("operations", -1, 2, _rx(r"\b(recalls?|recalled|outages?|breach(es)?|hacked|hackers?|cyber-?attack(ed)?|"
                              r"walkouts?|shutdowns?|shortages?|disruptions?)\b|"
                              r"\bstrikes?\b(?![^.]{0,15}\b(deal|agreement|pact|partnership|balance)\b)"),
     None, "before"),
    ("operations", -1, 1, _rx(r"\b(layoffs?|job cuts|cut(s|ting)? [\d,]+ jobs|lay(s|ing)? off)\b"),
     None, "before"),
    ("capital", -1, 3, _rx(r"\b(cuts?|suspends?|slashes?|eliminates?)\b[^.]{0,15}\bdividends?\b|"
                           r"\bdividend (cut|suspension)\b"), None, "near"),
    ("capital", -1, 1, _rx(r"\b(share|stock) (sale|offering)\b|\bconvertible (notes?|bonds?|offering)\b|"
                           r"\bdilut\w+\b"), None, "near"),
    ("capital", +1, 1, _rx(r"\b(buybacks?|repurchases?|stock split)\b|"
                           r"\b(raises?|hikes?|boosts?|increases?)\b[^.]{0,15}\bdividends?\b|"
                           r"\bspecial dividend\b"), "buyback", "near"),
    ("macro", +1, 2, _rx(rf"\b{_TRADE}\b[^.]{{0,25}}\b(relief|exempt\w*|waivers?|lifted|eased|paused|removed)\b|"
                         rf"\b(lifts?|eases?|pauses?|removes?|scraps?|exempts?|exempted)\b[^.]{{0,30}}\b{_TRADE}\b|"
                         rf"\b(eas(e|es|ed|ing)|cool(s|ed|ing)?)\b[^.]{{0,20}}\b{_TRADE_MOOD}\b|"
                         rf"\b{_TRADE_MOOD}\b[^.]{{0,10}}\b(eas(e|es|ed|ing)|cool(s|ed|ing)?|fad(e|es|ed|ing))\b"),
     None, "near"),
    ("macro", -1, 2, _rx(rf"\b(new|higher|more|imposes?|imposed|slaps?|threatens?|raises?|hikes?|tighten\w*|"
                         rf"expand\w*)\b[^.]{{0,20}}\b{_TRADE}\b|\b{_TRADE}\b[^.]{{0,15}}\b(on|against|hit|hits|"
                         rf"hurt|hurts|weigh\w*|threat\w*|cost|costs)\b|\b(bans?|banned|blacklist\w*)\b|"
                         rf"\b(escalat\w*|mounting|rising|renewed|growing)\b[^.]{{0,20}}\b{_TRADE_MOOD}\b"),
     None, "near"),
    ("partnership", +1, 1, _rx(r"\b(partners? with|partnership|teams? up|collaborat\w+|alliance|joint venture|"
                               r"strategic (deal|agreement))\b"), None, "near"),
]
_NEAR = 40   # characters between the company's name and the phrase

_WHY = {
    ("earnings", +1): "Results that beat forecasts usually lift a stock, mostly on the next trading day.",
    ("earnings", -1): "Results that miss forecasts usually push a stock down, mostly on the next trading day.",
    ("guidance", +1): "A higher forecast tells investors future profits should beat what they expected.",
    ("guidance", -1): "A lower forecast tells investors future profits should fall short of what they expected.",
    ("contract", +1): "A big contract adds future revenue, and moves the stock more when it's large next to the company's size.",
    ("contract", -1): "Losing a contract takes away revenue investors were counting on.",
    ("deal", +1): "Takeover offers usually come at a premium, so the target's shares jump toward the offer price.",
    ("deal", -1): "Buyers often slip on big purchases, because they pay a premium and take on risk.",
    ("partnership", +1): "Partnerships can open new sales, but most move a large stock only a little.",
    ("product", +1): "Approvals and new products can open new sales.",
    ("product", -1): "Rejections, failed trials and delays push back sales investors expected.",
    ("legal", +1): "Ending a legal fight removes a risk that was hanging over the stock.",
    ("legal", -1): "Lawsuits and investigations can bring fines or limits on the business, and investors dislike the uncertainty.",
    ("scandal", -1): "Scandals hurt trust in the company and its leaders and can lead to fines or leadership changes.",
    ("leadership", -1): "A sudden exit at the top raises questions about the company's direction.",
    ("analyst", +1): "Upgrades and higher price targets can draw buyers, but usually move a large stock only a little.",
    ("analyst", -1): "Downgrades and lower price targets can push a stock down a little.",
    ("capital", +1): "Buybacks and higher dividends hand cash back to shareholders.",
    ("capital", -1): "Dividend cuts and new share sales hurt what shareholders get back.",
    ("operations", -1): "Recalls, outages, accidents and job cuts can mean extra costs or lost sales.",
    ("macro", +1): "Easing trade limits can bring back sales or lower costs.",
    ("macro", -1): "Tariffs, export limits and sanctions can cut sales or raise costs.",
}

_GOVERNMENT = _rx(r"\b(government|pentagon|army|navy|air force|space force|department of|dod|nasa|federal|"
                  r"nato|homeland security|military)\b")
_REGULATOR = _rx(r"\b(doj|justice department|sec|ftc|fcc|eu|european commission|regulators?|"
                 r"attorney general|antitrust)\b")
_LEADER = _rx(r"\b(ceo|chief executive|founder|chair(man|woman)?)\b")
_MISCONDUCT = _rx(r"\b(scandal|misconduct|probe|investigat\w+|harass\w*|fraud\w*)\b")
# Forecasts that don't say whether the company will earn more: for the economy,
# markets or a whole industry ("cuts US growth forecast", "lifts equipment
# outlook"), or for its own spending, where a rise isn't good news
_OTHER_FORECAST = _rx(r"\b(u\.?s\.?|global|world|economic|economy|gdp|inflation|oil|gas|rates?|s&p|"
                      r"market|china|europe|recession|fed|industry|sector|equipment|chips?|semiconductors?|"
                      r"nand|memory|dram|housing|freight|spending|capex|capital|expenses?|costs?|investment)\b"
                      r"[^.]{0,12}\b(forecasts?|outlook|projections?|guidance)\b")
# "Micron's $68 billion forecast": the forecast or results of whoever is named
_OWNED = _rx(rf"([\w&.-]+)(?:'s|’s)\s+(?:\S+\s+){{0,3}}?({_OUTLOOK}|{_RESULTS}|results|quarter)\b")
_STAND_IN = _rx(r"company|firm|group|street|analysts?|investors?|market|consensus|giant|bank|lender|"
                r"insurer|retailer|\w*maker")
_AMOUNT = _rx(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?(trillion|billion|million|tn|bn|t|b|m)\b")
_UNITS = {"t": 1e12, "tn": 1e12, "trillion": 1e12, "b": 1e9, "bn": 1e9, "billion": 1e9,
          "m": 1e6, "million": 1e6}
_RATES = r"(upgrades?|downgrades?|raises?|lifts?|cuts?|lowers?|adjusts?|initiates?|starts?|" \
         r"reiterates?|maintains?|boosts?|trims?|hikes?|sets?)"
_RATED = r"(upgraded|downgraded|raised|cut|lowered|lifted|trimmed|boosted)"

# Words that start many company names, so alone they don't identify one
_GENERIC = {"advanced", "american", "applied", "bank", "first", "general", "home", "johnson",
            "morgan", "palo", "philip", "procter", "texas", "united", "wells"}
_SUFFIX = _rx(r"[,\s]+(inc\.?|corp\.?|corporation|company|co\.?|group|holdings|technologies|technology|"
              r"platforms|international|ltd\.?|plc)$")
# Names headlines use that the official name doesn't contain
_EXTRA_NAMES = {
    "GOOGL": ["Google"], "GOOG": ["Google"], "META": ["Facebook", "Instagram", "WhatsApp"],
    "LLY": ["Eli Lilly"], "XOM": ["Exxon"], "JNJ": ["J&J"], "PG": ["P&G"], "BAC": ["BofA"],
    "KO": ["Coke"], "RTX": ["Raytheon", "Pratt & Whitney"], "BRK-B": ["Buffett"],
    "PANW": ["Palo Alto"], "GS": ["Goldman"], "AMD": ["AMD"],
}


def company_names(ticker: str, company: str) -> list[str]:
    """Names a headline might use for the company, longest first."""
    name = re.sub(r"\s*\([^)]*\)", "", company).strip()   # "Home Depot (The)"
    while (shorter := _SUFFIX.sub("", name).rstrip(" ,&")) != name:
        name = shorter                                      # "Merck & Co." -> "Merck"
    names = {name, *_EXTRA_NAMES.get(ticker, [])}
    first = name.split()[0]
    if len(first) >= 4 and first.lower() not in _GENERIC:
        names.add(first)                                    # "JPMorgan Chase" -> "JPMorgan"
    if m := re.search(r"\(([^)]*)\)", company):
        if m.group(1).lower() != "the" and not m.group(1).lower().startswith("class"):
            names.add(f"{m.group(1)} {name}")               # "Lilly (Eli)" -> "Eli Lilly"
    return sorted(names, key=len, reverse=True)


@lru_cache(maxsize=512)
def _name_patterns(ticker: str, company: str) -> tuple[str, re.Pattern, re.Pattern]:
    """The company's names as a regex alternation, as a pattern (any case),
    and the ticker as a pattern (exact case)."""
    names = "|".join(re.escape(n) for n in company_names(ticker, company))
    base = re.escape(ticker).replace(r"\-", "[.-]")          # BRK-B or BRK.B
    if len(ticker) >= 3:
        symbol = rf"\b{base}\b"
    else:                                                    # "V" only as "(V)" or "NYSE:V"
        symbol = rf"\({base}\)|:{base}\b"
    return names, _rx(rf"\b(?:{names})(?:'s|’s)?(?!\w)"), re.compile(symbol)


def _amount(text: str) -> float:
    """The largest dollar amount in a headline, e.g. "$2.5 billion" -> 2.5e9."""
    best = 0.0
    for number, unit in _AMOUNT.findall(text):
        try:
            best = max(best, float(number.replace(",", "")) * _UNITS[unit.lower()])
        except (ValueError, KeyError):
            continue
    return best


def _size(amount: float, market_cap: float) -> int:
    """Severity of a dollar amount next to the company's market value (0 if none)."""
    if not amount or not market_cap or market_cap != market_cap:
        return 0
    share = amount / market_cap
    return 5 if share >= 0.10 else 4 if share >= 0.03 else 3 if share >= 0.01 else 2 if share >= 0.0025 else 1


def _named(spans: list[tuple[int, int]], match: re.Match, where: str) -> bool:
    """Is the company named where the rule needs it, relative to the phrase?"""
    if where == "any":
        return True
    if where == "before":
        return any(end <= match.start() and match.start() - end <= _NEAR for _, end in spans)
    if where == "subject":                  # "Apple launches", not "X teams with Apple to launch"
        start, end = spans[0]
        return start <= 12 and end <= match.start()
    return any(max(start - match.end(), match.start() - end) <= _NEAR for start, end in spans)


def _rates_others(title: str, names: str) -> bool:
    """Is the company the one giving a rating ("Goldman Sachs upgrades Apple",
    "...why JPMorgan just upgraded it", "Apple upgraded at Goldman")?"""
    return bool(re.match(rf"\W*(?:{names})\W+(\w+\W+)?{_RATES}\b", title, re.I)
                or re.search(rf"\b(?:{names})\W+(just\W+)?{_RATED}\s+(it|its|them|shares|the stock)\b",
                             title, re.I)
                or re.search(rf"\b(at|by)\s+(?:{names})\b", title, re.I))


def _someone_elses(title: str, spans: list[tuple[int, int]]) -> bool:
    """Does the headline's forecast or results belong to another company, as in
    "Marvell falls as Micron's forecast underwhelms"? Words that stand for the
    company itself ("the chipmaker's forecast") don't count."""
    for m in _OWNED.finditer(title):
        owner = m.group(1)
        if owner[0].islower() or _STAND_IN.fullmatch(owner) or any(s <= m.start(1) < e for s, e in spans):
            continue
        return True
    return False


def _decide(kind, direction, severity, special, match, title, names, spans, market_cap):
    """Adjust a matched rule for this headline. Returns (direction, severity);
    direction 0 means the rule doesn't apply to this company after all."""
    size = _size(_amount(title), market_cap)
    if kind in ("guidance", "earnings") and _someone_elses(title, spans):
        return 0, 0
    if kind == "analyst":
        if _rates_others(title, names):
            return 0, 0
        if special == "target change":
            new, old = (float(g.replace(",", "")) for g in match.groups()[-2:])
            if not old or abs(new / old - 1) < 0.05:     # small tweaks are noise
                return 0, 0
            direction = 1 if new > old else -1
    elif special in ("passive deal", "active deal"):
        # The company named first is the subject: in "X to be acquired" that's the
        # target, in "X to acquire Y" the buyer. It only counts when named near the
        # start, and not as "X's" or "X-backed"
        start, end = next(((s, e) for s, e in spans if s < match.start()), (None, None))
        subject = (start is not None and start <= 25
                   and not title[start:end].endswith(("'s", "’s")) and title[end:end + 1] != "-")
        object_ = any(match.end() <= s <= match.end() + 5 for s, _ in spans)
        is_target = subject if special == "passive deal" else object_ and not subject
        is_buyer = object_ and not subject if special == "passive deal" else subject
        if is_target:
            return +1, 5
        if is_buyer:
            return -1, min(3, max(1, size))
        return 0, 0
    elif special == "contract":
        severity = max(severity, size) + (1 if _GOVERNMENT.search(title) else 0)
        return direction, min(severity, 4)
    elif special == "guidance" and _OTHER_FORECAST.search(title):
        return 0, 0
    elif special == "legal":
        if size:
            severity = min(3, size)
        elif _REGULATOR.search(title):
            severity = 3
        elif match.group(0).lower() == "scrutiny":
            severity = 1
    elif special == "buyback":
        severity = min(2, max(1, size - 1))
    elif kind == "scandal" and _LEADER.search(title):
        severity = 4
    elif kind == "leadership" and _MISCONDUCT.search(title):
        severity = 4
    return direction, severity


def read_with_keywords(articles: list[Article], ticker: str, company: str,
                       market_cap: float) -> Reading:
    """Match headlines against phrases like "beats estimates" or "CEO resigns".

    A phrase only counts when the company is named close to it. Questions,
    opinion pieces and speculation ("...could face") are skipped. Each headline
    counts once, and headlines with the same kind and direction of news are
    grouped into one event."""
    names, names_rx, symbol_rx = _name_patterns(ticker, company)
    groups: dict[tuple[str, int], Event] = {}
    for article in articles:
        title = article.title
        spans = sorted(m.span() for rx in (names_rx, symbol_rx) for m in rx.finditer(title))
        if not spans or _NOT_NEWS.search(title):
            continue
        best = None                         # (severity, kind, direction)
        for kind, direction, severity, pattern, special, where in _RULES:
            if not (match := pattern.search(title)) or not _named(spans, match, where):
                continue
            direction, severity = _decide(kind, direction, severity, special, match, title,
                                          names, spans, market_cap)
            if direction and (best is None or severity > best[0]):
                best = severity, kind, direction
        if best is None:
            continue
        severity, kind, direction = best
        event = groups.get((kind, direction))
        if event is None:
            groups[kind, direction] = Event(title, kind, direction, severity,
                                            _WHY[kind, direction], [article])
        else:
            event.articles.append(article)
            if severity > event.severity:
                event.severity, event.title = severity, title
    events = sorted(groups.values(), key=lambda e: e.severity, reverse=True)
    return Reading(events=events, reader="keywords")


# ---------- headlines that report the stock's own move ----------

# A headline reporting the stock's own move: "Lam Research Up 7%", "Palo Alto
# Networks Stocks Jump 7.41%", "Visa (V) shares slip after..."
_MOVE = (r"(soar\w*|jump\w*|surg\w*|climb\w*|ris(e|es|ing)|rose|rall\w*|gain\w*|rocket\w*|spik\w*|"
         r"pop(s|ped)?|fall\w*|fell|drop\w*|slid\w*|slip\w*|sink\w*|sank|plung\w*|tumbl\w*|slump\w*|"
         r"crater\w*|dip(s|ped)?|up|down|higher|lower)")
_EXTENDED_HOURS = _rx(r"\b(pre-?market|pre-?bell|after-?hours|after the bell|extended trading|overnight)\b")
_GUESS = _rx(r"\W*(can|could|will|would|should|is|are|might|may)\b")   # "Can Home Depot stock fall 30%?"


def reports_own_move(title: str, ticker: str, company: str) -> bool:
    """Does the headline report the stock's own price move? A story like that
    comes out after the move has begun. Moves outside market hours ("...rises
    premarket") don't count: they aren't in the daily closes yet."""
    names, _, _ = _name_patterns(ticker, company)
    subject = (rf"\b(?:{names}|{re.escape(ticker)})"
               rf"(?:\s+(?:inc|corp|co|ltd|plc|group|holdings)\b\.?)?(?:'s|’s)?")
    return (bool(re.search(rf"{subject}\s+(?:\([A-Z.\-]+\)\s+)?(?:(?:stocks?|shares?)\s+)?{_MOVE}\b",
                           title, re.I))
            and not _EXTENDED_HOURS.search(title) and not _GUESS.match(title))
