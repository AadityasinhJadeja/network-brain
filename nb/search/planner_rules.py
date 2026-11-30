"""Offline rule-based query planner. Turns plain English into a Plan without any network call.
Used when no API key is set, when the LLM planner is off, and as the fallback when an LLM plan fails validation.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from ..config import load_settings
from .plan import Plan

COMPANY_ALIASES = {
    "aws": "Amazon Web Services", "amazon web services": "Amazon Web Services", "gcp": "Google",
    "google cloud": "Google", "deepmind": "Google DeepMind", "facebook": "Meta", "fb": "Meta", "msft": "Microsoft",
    "jpmorgan": "JPMorgan Chase", "jp morgan": "JPMorgan Chase", "jpmc": "JPMorgan Chase", "chase": "JPMorgan Chase",
    "j&j": "Johnson & Johnson", "jnj": "Johnson & Johnson", "tcs": "Tata Consultancy Services",
    "unitedhealth": "UnitedHealth Group", "uhg": "UnitedHealth Group", "bcg": "Boston Consulting Group",
    "mckinsey": "McKinsey & Company", "hpe": "Hewlett Packard Enterprise", "ibm": "IBM",
    "ms": "Morgan Stanley", "gs": "Goldman Sachs", "bofa": "Bank of America", "pwc": "PwC", "ey": "EY",
    "tiktok": "TikTok", "bytedance": "ByteDance",
}
NOT_COMPANIES = {"ai", "big", "tech", "big tech", "startup", "startups", "healthcare", "health", "data", "product",
                 "people", "folks", "everyone", "anyone", "someone", "recruiters", "founders", "digital", "independent",
                 "freelance", "confidential", "self-employed", "self employed", "stealth", "self", "network",
                 "foundation",
                 "the", "and", "or", "me", "my", "i", "this", "that", "last", "year", "month", "week", "who", "what"}
CONTEXT_BEFORE = re.compile(r"(?:\bat|\bfrom|@|\bin|\bwith|\bor|\band|,|\bjoined|\bworks? at|\bworking at|\bex-?)\s*$", re.I)
ROLE_AFTER = re.compile(r"^\s*(?:people|folks|employees|staff|recruiters?|engineers?|pms?|product|designers?|"
                        r"scientists?|alumni|colleagues|leaders?|managers?|founders?|connections?|team|data)\b", re.I)

FUNCTION_PATTERNS = [
    ("product", r"\bproduct (managers?|management|people|folks|leaders?|roles?|owners?)\b|\bpms?\b|\bproduct\b"),
    ("data/ML", r"data scien\w*|\bdata (engineers?|analysts?|people|folks|roles?)\b|machine learning|\bml\b|"
                r"\bai engineers?\b|\bai/ml\b|analytics|\banalysts?\b|\bai researchers?\b"),
    ("eng", r"\bengineers?\b|\bengineering\b|\bdevelopers?\b|\bswes?\b|\bsdes?\b|\bdevs\b|\bprogrammers?\b"),
    ("design", r"\bdesigners?\b|\bux\b|\bui\b|\bdesign\b"),
    ("sales", r"\bsales\b|\bmarketing\b|\bmarketers?\b|business development|\bbd\b|\bgtm\b|go[- ]to[- ]market|"
              r"\bpartnerships?\b|account executives?"),
    ("ops", r"\boperations\b|\bops\b|\bconsultants?\b|program managers?|project managers?|\bfinance\b|\bhr\b|"
            r"\bstrategy\b"),
    ("research", r"\bresearchers?\b|\bresearch\b|\bprofessors?\b|\bacademics?\b|\bphds?\b|\bfaculty\b"),
    ("founder", r"\bfounders?\b|\bco-?founders?\b|\bceos?\b|\bentrepreneurs?\b|\bbuilders\b"),
    ("student", r"\bstudents?\b|\bclassmates\b"),
    ("leadership", r"\bleadership\b|\bleaders?\b|\bexecutives?\b|\bexecs?\b|\bdecision[- ]makers?\b|\bsenior leaders?\b"),
]
SENIORITY_PATTERNS = [
    ("founder/C-level", r"\bc-?suite\b|\bc-?level\b|\bcxos?\b"),
    ("VP+", r"\bvps?\b|vice presidents?|\bvp\+|\bvp and (above|up)"),
    ("director", r"\bdirectors?\b(?! of)|director\+|director (and|or) (above|up)|director level|\bheads? of\b"),
    ("manager", r"(people )?managers? (and|or) (above|up)|manager\+|\bpeople managers?\b|manager level"),
    ("senior IC", r"senior (and|or) (above|up)|senior\+|senior level|\bsenior\b|\bstaff\+|\bexperienced\b"),
]
SENIORITY_MAX = [
    ("intern", r"\binterns?\b|\binternships?\b"),
    ("IC", r"\bjuniors?\b|entry[- ]level|new grads?|early[- ]career"),
]
INDUSTRY_PATTERNS = [
    ("FIN", r"\bfintech\b|\bbanks?\b|\bbanking\b|financial services|\binsurance\b|\bhedge funds?\b|\bvcs?\b|venture capital"),
    ("CONS", r"\bconsulting\b|\bconsultanc\w*|\bit services\b|\bagenc(y|ies)\b"),
    ("EDU", r"\buniversit\w*|\bacademia\b|\bcolleges?\b|\bedtech\b|\beducation\b"),
    ("HW", r"\bsemiconductors?\b|\bchips?\b|\bhardware\b"),
    ("RET", r"\bretail\b|\be-?commerce\b|\bconsumer goods\b|\bcpg\b"),
    ("GOV", r"\bgovernment\b|\bpublic sector\b"),
    ("ENE", r"\benergy\b|\butilit(y|ies)\b|\bclimate\b"),
    ("AUTO", r"\bautomotive\b|\bauto companies\b|\bev companies\b"),
    ("MED", r"\bmedia\b|\bgaming\b|\bentertainment\b|\bstreaming\b"),
    ("TEL", r"\btelecom\w*"),
    ("AERO", r"\baerospace\b|\bdefen[cs]e\b|\bspace (companies|industry)\b"),
    ("NPO", r"\bnon-?profits?\b|\bngos?\b"),
    ("STAFF", r"\bstaffing\b|\brecruiting agenc\w*"),
    ("MFG", r"\bmanufacturing\b|\bindustrial\b"),
]
STOPWORDS = set("""a an the and or of in on at to for from with by about who whom whose which that this these those i me my
mine we us our you your he she they them their it its is are was were be been being have has had do does did can could
would should will shall may might must people person folks everyone anyone someone somebody all any some every each
know knows knew find show list get give look looking search searching want need please roles role work works working
job jobs company companies firms firm based team teams like also just really actually ever who's whos than then there
here what when where why how not no yes very much many more most less least new old good great best top other others
employees employee staff network connections connection contacts contact but first so ok okay
ve ll re""".split())


@lru_cache(maxsize=1)
def _dictionary() -> frozenset[str]:
    p = Path("/usr/share/dict/words")
    if not p.exists():
        return frozenset()
    return frozenset(w.strip().lower() for w in p.read_text(errors="ignore").splitlines() if w.strip())


def company_surface_forms(con: sqlite3.Connection) -> dict[str, str]:
    """Lowercased surface form -> canonical company name, for every company in the network."""
    forms: dict[str, str] = {}
    for r in con.execute("SELECT canonical_name, parent, raw_names FROM companies"):
        import json
        canon = r["canonical_name"]
        for f in [canon, *json.loads(r["raw_names"] or "[]")]:
            k = f.strip().lower()
            if len(k) >= 2 and k not in NOT_COMPANIES:
                forms.setdefault(k, canon)
                short = re.sub(r"\s*\([^)]*\)\s*$", "", k).strip()
                if short and short not in NOT_COMPANIES:
                    forms.setdefault(short, canon)
        if r["parent"]:
            k = r["parent"].lower()
            if k not in NOT_COMPANIES:
                forms.setdefault(k, r["parent"])
    for k, v in COMPANY_ALIASES.items():
        forms[k] = v
    return forms


def _find_companies(query: str, forms: dict[str, str]) -> tuple[list[str], list[tuple[int, int]]]:
    low = query.lower()
    dictionary = _dictionary()
    found: list[str] = []
    spans: list[tuple[int, int]] = []
    for form in sorted(forms, key=len, reverse=True):
        for m in re.finditer(r"(?<![\w&])" + re.escape(form) + r"(?![\w&])", low):
            s, e = m.span()
            if any(s < e2 and e > s2 for s2, e2 in spans):
                continue
            original = query[s:e]
            single = " " not in form
            common = single and (form in dictionary or len(form) <= 3 or form in STOPWORDS)
            if common:
                has_context = bool(CONTEXT_BEFORE.search(query[:s])) or bool(ROLE_AFTER.match(query[e:]))
                exact_brand_case = original != original.lower() and (s > 0 or ROLE_AFTER.match(query[e:]))
                if form in COMPANY_ALIASES and len(form) > 2:
                    has_context = True
                if not (has_context or exact_brand_case):
                    continue
                if len(form) <= 3 and original == original.lower() and form not in COMPANY_ALIASES:
                    continue
            canon = forms[form]
            if canon not in found:
                found.append(canon)
            spans.append((s, e))
    return found, spans


def _year_start(d: date) -> date:
    return date(d.year, 1, 1)


def _date_phrase(low: str, today: date) -> tuple[date | None, date | None, tuple[int, int] | None]:
    patterns = [
        (r"\bthis year\b", lambda m: (_year_start(today), None)),
        (r"\blast year\b", lambda m: (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))),
        (r"\bthis month\b", lambda m: (today.replace(day=1), None)),
        (r"\b(?:in|during) (20\d\d)\b", lambda m: (date(int(m.group(1)), 1, 1), date(int(m.group(1)), 12, 31))),
        (r"\bsince (20\d\d)\b", lambda m: (date(int(m.group(1)), 1, 1), None)),
        (r"\b(?:in the )?(?:last|past) (\d+) (day|week|month|year)s?\b",
         lambda m: (today - timedelta(days=int(m.group(1)) * {"day": 1, "week": 7, "month": 30, "year": 365}[m.group(2)]), None)),
        (r"\b(?:in the )?(?:last|past) (day|week|month|year)\b",
         lambda m: (today - timedelta(days={"day": 1, "week": 7, "month": 30, "year": 365}[m.group(1)]), None)),
        (r"\brecently\b|\brecent(ly)? (connections?|adds?)\b|\bnew connections?\b", lambda m: (today - timedelta(days=90), None)),
    ]
    for pat, fn in patterns:
        m = re.search(pat, low)
        if m:
            a, b = fn(m)
            return a, b, m.span()
    return None, None, None


def plan_query(query: str, con: sqlite3.Connection, today: date | None = None) -> tuple[Plan, list[str]]:
    """Returns (plan, notes). Notes explain what the parser recognised."""
    today = today or date.today()
    q = " ".join(query.strip().split())
    low = q.lower()
    used: list[tuple[int, int]] = []
    notes: list[str] = []
    p: dict = {}

    def mark(span):
        used.append(span)

    def sfree(pattern):
        """First match that does not overlap text already claimed by an earlier rule."""
        for m in re.finditer(pattern, low):
            if not any(m.start() < e and m.end() > s for s, e in used):
                return m
        return None

    # asks you made: "people I asked for a referral who never replied"
    asked = re.search(r"\b(i|i've|i have|that i|who i|whom i)?\s*(asked|reached out( to)?|messaged|pinged|contacted)\b[^.]{0,40}?"
                      r"\bfor (a |an |some )?(referrals?|guidance|advice|help|coffee chats?|chats?|tips|intros?)\b|"
                      r"\b(referral|guidance|advice|coffee chat) (asks?|requests?|outreach)\b|\bmy (referral|outreach) (asks?|requests?)\b", low)
    if asked:
        p["asked_for_help"] = True
        kind = re.search(r"referral|guidance|advice|coffee chat|chat|tips|help|intro", asked.group(0))
        if kind and kind.group(0) == "referral":
            p["ask_kind"] = "referral"
        elif kind and kind.group(0) in {"guidance", "advice", "coffee chat", "chat", "tips"}:
            p["ask_kind"] = "guidance"
        mark(asked.span())
        noreply = re.search(r"(never|didn'?t|did not|haven'?t|have not|hasn'?t|not)( yet)? (replied|reply|respond\w*|answer\w*|get back|got back|write back)|"
                            r"no (reply|response|answer)|ghost\w*|ignored|unanswered|left (me )?on read|silent", low)
        yes = re.search(r"\b(replied|responded|answered|got back|helped|said yes|wrote back)\b", low)
        if noreply:
            p["ask_answered"] = False
            mark(noreply.span())
        elif yes:
            p["ask_answered"] = True
            mark(yes.span())

    # interaction phrases first, they contain words like "never" that would otherwise confuse things
    reply = None if asked else re.search(r"never (replied|responded|answered|got back)|(didn'?t|did not|haven'?t|have not) (reply|replied|respond\w*|answer\w*|get back)|"
                      r"no reply|unanswered|ignored|owe (them |a )?(a )?(reply|response)|waiting on me|left on read", low)
    if reply:
        p["awaiting_reply"] = True
        mark(reply.span())
    first = None if asked else re.search(r"(messaged|contacted|reached out to|dm'?d|wrote to|pinged) me( first)?|reached out first|"
                      r"they (initiated|started)|inbound|reached out", low)
    if first:
        p["they_initiated"] = True
        mark(first.span())
    if not reply and not asked:
        never = re.search(r"(never|haven'?t|have not|not yet|didn'?t|did not)( ever)? (talked|spoken|messaged|chatted|"
                          r"met|reached out|contacted)|\bcold\b|no messages|not talked|zero messages|"
                          r"don'?t (really )?know", low)
        talked = re.search(r"(actually |really |have |i'?ve |already )?(talked|spoken|chatted|messaged|conversations?|"
                           r"talk|speak|spoke)( to| with)?|i know (well|personally)|\bclose\b|\bwarm\b|have a thread|"
                           r"in touch", low)
        if never:
            p["has_talked"] = False
            mark(never.span())
        elif talked and not first:
            p["has_talked"] = True
            mark(talked.span())
    lost = re.search(r"lost touch|haven'?t talked (to )?in (a while|ages|years?)|gone quiet|reconnect|catch up|"
                     r"dormant|fell off|drifted", low)
    if lost:
        p["intent"] = "reconnect"
        p["has_talked"] = True
        p["last_msg_before"] = today - timedelta(days=365)
        p["sort"] = "warmth"
        mark(lost.span())
    if re.search(r"endorsed me|my endorsers|endorsements?", low):
        p["endorsed_me"] = True
        mark(re.search(r"endorsed me|my endorsers|endorsements?", low).span())
    shared = re.search(r"\balumni\b|classmates|shared (school|background|employer)|went to school|ex-?colleagues|"
                       r"former colleagues|worked with me", low)
    if shared:
        p["shared_background"] = True
        mark(shared.span())

    # companies
    forms = company_surface_forms(con)
    companies, cspans = _find_companies(q, forms)
    taken = [sp for sp in cspans if not any(sp[0] < e and sp[1] > s for s, e in used)]
    companies = [c for c, sp in zip(companies, cspans) if sp in taken]
    if companies:
        p["company"] = companies
        used.extend(taken)
        employer = (load_settings()["me"].get("current_employer") or "").lower()
        if employer and any(c.lower() == employer for c in companies):
            p["include_colleagues"] = True

    # recruiters and hiring managers
    m = sfree(r"\brecruit\w*|\btalent acquisition\b|\bsourcers?\b|\btalent partners?\b|\bta\b")
    if m:
        p["is_recruiter"] = True
        mark(m.span())
    m = sfree(r"hiring managers?|people who (could|can|might) hire( me)?|\bwho('s| is) hiring\b")
    if m:
        p["is_hiring_manager"] = True
        mark(m.span())

    # company flags
    m = sfree(r"\bhealth ?care\b|\bhealth ?tech\b|\bhealth\b|\bmedical\b|\bmedtech\b|\bpharma\w*|\bbiotech\w*|"
                  r"life sciences?|\bclinical\b|\bhospitals?\b|\bdigital health\b|\bpayers?\b|\bproviders?\b")
    if m:
        p["is_healthcare"] = True
        mark(m.span())
    ai_company = sfree(r"\bai (startups?|companies|company|labs?|firms?|native|first|space|industry)\b|"
                           r"\b(at|in|from) ai\b|\bgen ?ai (startups?|companies)\b|\bllm (startups?|companies)\b|"
                           r"\bai-?(native|first)\b|\bfrontier labs?\b")
    if ai_company:
        p["is_ai"] = True
        mark(ai_company.span())
    m = sfree(r"\bbig tech\b|\bfaang\b|\bmaang\b|\bmag ?7\b|\bmagnificent seven\b")
    if m:
        p["big_tech"] = True
        mark(m.span())
    m = re.search(r"\bstartups?\b|\bearly[- ]stage\b|\bseed[- ]stage\b|\bsmall companies\b|\byc\b", low)
    if m:
        p["size"] = ["startup"]
        mark(m.span())
    m = sfree(r"\b(large|big) (companies|enterprises?|corporations?|corporates?)\b|\benterprises?\b|\bfortune 500\b")
    if m and not p.get("big_tech"):
        p["size"] = ["large"]
        mark(m.span())
    industries = []
    for code, pat in INDUSTRY_PATTERNS:
        m = sfree(pat)
        if m:
            industries.append(code)
            mark(m.span())
    if industries:
        p["industry"] = industries

    # functions and seniority
    funcs = []
    for fn, pat in FUNCTION_PATTERNS:
        for m in re.finditer(pat, low):
            if any(m.start() < e and m.end() > s for s, e in used):
                continue
            if fn == "product" and re.match(r"product (marketing|designers?|engineers?)", low[m.start():]):
                continue
            if fn not in funcs:
                funcs.append(fn)
            mark(m.span())
            break
    if p.get("is_recruiter") and "recruiting" in funcs:
        funcs.remove("recruiting")
    if funcs:
        p["function"] = funcs
    for level, pat in SENIORITY_PATTERNS:
        m = re.search(pat, low)
        if m and not any(m.start() < e and m.end() > s for s, e in used if (s, e) not in [m.span()]):
            p["seniority_min"] = level
            mark(m.span())
            break
    for level, pat in SENIORITY_MAX:
        m = re.search(pat, low)
        if m:
            p["seniority_max"] = level
            mark(m.span())
            break

    # role keywords that should boost exact title matches ("data scientists" over "data engineers")
    keywords = []
    for kw in re.findall(r"data scientists?|machine learning engineers?|ml engineers?|ai engineers?|software engineers?|"
                         r"product managers?|technical program managers?|designers?|ux researchers?|research scientists?|"
                         r"applied scientists?|solutions architects?|forward deployed|devops|sre|"
                         r"\bai\b|genai|llm|agents?|agentic|nlp|computer vision|platform|growth|infrastructure|"
                         r"security|payments|fintech|cloud", low):
        kw = re.sub(r"s$", "", kw) if kw not in {"devops", "payments"} else kw
        if kw not in keywords:
            keywords.append(kw)
    if keywords:
        p["keywords"] = keywords

    # dates
    a, b, span = _date_phrase(low, today)
    if span:
        mark(span)
        cm = re.search(r"\b(connected|added|met)( with)?\b", low)
        if cm:
            mark(cm.span())
        about_messages = re.search(r"talked|messaged|spoke|chatted|heard from|last message", low) and not re.search(
            r"connected|added|met|joined my network|connections?", low)
        if about_messages:
            p["last_msg_after"], p["last_msg_before"] = a, b
        else:
            p["connected_after"], p["connected_before"] = a, b
            if re.search(r"recent", low):
                p.setdefault("sort", "recent")

    # intent and sort
    im = sfree(r"\bhiring\b|\breferrals?\b|\brefer me( to)?\b|\bjob\b|\bopenings?\b|\bapply\w*\b|\binterview\w*\b|"
                   r"\bget (me )?in(to)?\b|\bintro(duction)?s?( to)?\b|\bdoor\b")
    if im:
        p.setdefault("intent", "job")
        mark(im.span())
    if re.search(r"most senior|by seniority|highest|top (leaders|people)|\bsenior ?most\b", low):
        p["sort"] = "seniority"
    elif re.search(r"\bnewest\b|\blatest\b|most recent|recently connected", low):
        p["sort"] = "recent"
    elif re.search(r"warmest|closest|know (best|well)|strongest", low):
        p["sort"] = "warmth"
    if p.get("intent") == "job" and "include_colleagues" not in p:
        p["include_colleagues"] = False

    # leftover words become a text match only if nothing structured was recognised
    leftover = list(low)
    for s, e in used:
        for i in range(s, e):
            leftover[i] = " "
    words = [w for w in re.findall(r"[a-z0-9+#.&-]{2,}", "".join(leftover)) if w not in STOPWORDS and not w.isdigit()]
    structured = {k for k in p if k not in {"intent", "sort", "keywords", "include_colleagues"}}
    if words and not structured:
        p["free_text"] = " ".join(words)
        notes.append(f"No filters recognised, so searching text for: {p['free_text']}")
    elif words:
        notes.append("Not used: " + ", ".join(dict.fromkeys(words)))
    return Plan.model_validate(p), notes
