"""Job opening mode: paste a job description (or a job-board link), get three tiers of people.

  Warm doors          at the company, with a two-way thread
  Right people, cold  at the company, no real thread, but the right function, a recruiter, or a likely hiring manager
  Bridges             shared school or past employer, sister orgs you have talked to, or shared group chats

Never sends anything. No LinkedIn automation of any kind.
"""
from __future__ import annotations

import re
import sqlite3
from collections import Counter
from datetime import date
from pydantic import BaseModel

from .config import load_settings
from .db import get_meta
from .enrich.title_rules import SENIORITY_RANK, classify_title
from .llm import LLMUnavailable, claude_available, claude_parse
from .normalize import norm_key
from .search.engine import BASE_SELECT, format_result, resolve_companies, warmth
from .search.planner_rules import company_surface_forms


class JobInfo(BaseModel):
    company: str | None = None
    title: str | None = None
    team: str | None = None
    function: str | None = None
    seniority: str | None = None
    location: str | None = None


JOB_SYSTEM = """Extract fields from a job posting. company is the hiring company (not a recruiting agency if the
real employer is named). title is the job title. team is the team or org if stated. function is one of product, eng,
data/ML, design, recruiting, sales, ops, research, founder, other. seniority is one of intern, IC, senior IC, manager,
director, VP+, founder/C-level. location as written, or null. Use null for anything not stated."""

ATS_PATTERNS = [
    (r"boards\.greenhouse\.io/([\w-]+)", 1), (r"job-boards\.greenhouse\.io/([\w-]+)", 1), (r"jobs\.lever\.co/([\w-]+)", 1),
    (r"jobs\.ashbyhq\.com/([\w-]+)", 1), (r"([\w-]+)\.wd\d+\.myworkdayjobs\.com", 1), (r"apply\.workable\.com/([\w-]+)", 1),
    (r"([\w-]+)\.breezy\.hr", 1), (r"careers\.([\w-]+)\.com", 1), (r"([\w-]+)\.com/careers", 1),
]


def _rule_extract(text: str, con: sqlite3.Connection) -> JobInfo:
    """Offline extraction. Company = the known network company mentioned most prominently."""
    forms = company_surface_forms(con)
    head = text[:4000]
    scores: Counter = Counter()
    low = head.lower()
    for form, canon in forms.items():
        if len(form) < 3 or form in {"the", "and", "inc"}:
            continue
        hits = [m.start() for m in re.finditer(r"(?<![\w&])" + re.escape(form) + r"(?![\w&])", low)]
        if not hits:
            continue
        # single dictionary words need a capital letter in the original to count
        if " " not in form and not any(head[i:i + 1].isupper() for i in hits):
            continue
        prominence = sum(3 if i < 300 else 1 for i in hits)
        if re.search(r"(about|at|join) " + re.escape(form), low):
            prominence += 4
        scores[canon] += prominence + len(form) / 20
    company = scores.most_common(1)[0][0] if scores else None
    title = None
    for line in [ln.strip(" -•*#\t") for ln in text.splitlines() if ln.strip()][:15]:
        if 3 <= len(line) <= 90 and classify_title(line)["function"] not in {"other"} and not line.lower().startswith(
                ("about", "we ", "our ", "the ")):
            title = line
            break
    states = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|"
              "OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC")
    loc = re.search(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+){0,2}, (?:" + states + r")\b|\b(?:Remote|Hybrid|On-?site)\b", head)
    info = classify_title(title) if title else {}
    return JobInfo(company=company, title=title, function=info.get("function"), seniority=info.get("seniority"),
                   location=loc.group(0) if loc else None)


def extract_job(con: sqlite3.Connection, text: str) -> tuple[JobInfo, list[str]]:
    notes: list[str] = []
    text = (text or "").strip()
    url = text if re.match(r"^https?://\S+$", text) else None
    if url:
        jid = re.search(r"linkedin\.com/jobs/view/(\d+)", url)
        if jid:
            row = con.execute("SELECT company_raw, title FROM job_targets WHERE url LIKE ?", (f"%{jid.group(1)}%",)).fetchone()
            if row:
                notes.append("Matched this LinkedIn job to your saved or applied jobs.")
                info = classify_title(row["title"])
                return JobInfo(company=row["company_raw"], title=row["title"], function=info["function"],
                               seniority=info["seniority"]), notes
        # Links are never opened: the app does not go online. A known job-board URL still names the company.
        for pat, grp in ATS_PATTERNS:
            m = re.search(pat, url)
            if m:
                slug = m.group(grp).replace("-", " ")
                notes.append(f"Company guessed from the link: {slug}. Paste the job text for a better match.")
                return JobInfo(company=slug), notes
        notes.append("Links are not opened (everything stays on your computer). Paste the job description text instead.")
        return JobInfo(), notes
    if claude_available():
        try:
            info = claude_parse(JOB_SYSTEM, text[:12000], JobInfo, effort="low", max_tokens=2000)
            notes.append("Job details extracted by Claude (job text only).")
            return info, notes
        except LLMUnavailable as e:
            notes.append(f"Claude extraction unavailable: {e}. Used offline rules.")
        except Exception as e:  # network errors
            notes.append(f"Claude extraction failed ({type(e).__name__}). Used offline rules.")
    info = _rule_extract(text, con)
    notes.append("Job details extracted offline. Fix the company below if it is wrong.")
    return info, notes


def _people_at(con, company_ids: list[int]) -> list[dict]:
    if not company_ids:
        return []
    latest = get_meta(con, "latest_export_date")
    q = BASE_SELECT + f" WHERE p.last_seen_export = ? AND p.company_id IN ({','.join('?' * len(company_ids))})"
    return [dict(r) for r in con.execute(q, [latest, *company_ids])]


def job_match(con: sqlite3.Connection, job_text: str | None = None, company: str | None = None,
              title: str | None = None, include_colleagues: bool = False) -> dict:
    notes: list[str] = []
    if company:
        tinfo = classify_title(title) if title else {}
        info = JobInfo(company=company, title=title, function=tinfo.get("function"), seniority=tinfo.get("seniority"))
    else:
        info, notes = extract_job(con, job_text or "")
    if not info.company:
        return {"job": info.model_dump(), "notes": notes + ["No company found. Type the company name."],
                "tiers": {"warm": [], "cold": [], "bridges": []}, "company_labels": []}
    ids, labels, unknown = resolve_companies(con, [info.company])
    if unknown:
        notes.append(f"You have no connections at {info.company} yet.")
    settings = load_settings()
    today = date.today()
    as_of = get_meta(con, "latest_export_date")
    want_fn = info.function
    target_rank = SENIORITY_RANK.get(info.seniority or "", None)

    def pack(r, why):
        wscore, comps = warmth(r, settings["warmth"], today)
        rel = 40
        reasons = []
        if want_fn and r["function"] == want_fn:
            rel += 25
            reasons.append(f"same function ({want_fn})")
        if r["is_recruiter"]:
            rel += 20
            reasons.append("recruiter")
        if r["is_hiring_manager_likely"]:
            rel += 15
            reasons.append("likely hiring manager")
            if target_rank is not None and (r["seniority_rank"] or 0) > target_rank:
                rel += 5
        x = {"row": r, "warmth": wscore, "warmth_components": comps, "relevance": min(100, rel),
             "relevance_reasons": reasons + why, "score": round(0.6 * min(100, rel) + 0.4 * wscore, 1)}
        return format_result(x, as_of)

    people = _people_at(con, ids)
    if not include_colleagues:
        people = [p for p in people if not p["is_colleague"]]
    warm, cold, bridges = [], [], []
    for r in people:
        if r["two_way"]:
            warm.append(pack(r, []))
        elif (want_fn and r["function"] == want_fn) or r["is_recruiter"] or r["is_hiring_manager_likely"]:
            cold.append(pack(r, []))
        elif r["shared_background"]:
            bridges.append(pack(r, [r["shared_background"]]))
        elif r["group_threads"]:
            bridges.append(pack(r, [f"in {r['group_threads']} group chat(s) with you"]))
    # sister orgs: same parent, someone you have actually talked to
    parents = {row[0] for row in con.execute(
        f"SELECT COALESCE(parent, canonical_name) FROM companies WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else set()
    if parents:
        sib_ids = [row[0] for row in con.execute(
            f"SELECT id FROM companies WHERE (parent IN ({','.join('?' * len(parents))}) OR canonical_name IN "
            f"({','.join('?' * len(parents))})) AND id NOT IN ({','.join('?' * len(ids))})", [*parents, *parents, *ids])]
        for r in _people_at(con, sib_ids):
            if r["two_way"] and not r["is_colleague"]:
                bridges.append(pack(r, [f"talked with you, works at {r['canonical_name']}, a related org"]))
    for tier in (warm, cold, bridges):
        tier.sort(key=lambda x: (x["score"], x["warmth"]), reverse=True)
    return {"job": info.model_dump(), "notes": notes, "company_labels": labels,
            "tiers": {"warm": warm[:25], "cold": cold[:25], "bridges": bridges[:25]},
            "counts": {"warm": len(warm), "cold": len(cold), "bridges": len(bridges), "at_company": len(people)}}


def saved_jobs_overview(con: sqlite3.Connection) -> list[dict]:
    """Run job mode for every company in Saved Jobs and Job Applications."""
    out = []
    seen: dict[str, dict] = {}
    for jt in con.execute("SELECT * FROM job_targets ORDER BY saved_at DESC"):
        key = norm_key(jt["company_raw"])
        if key not in seen:
            m = job_match(con, company=jt["company_raw"], title=jt["title"])
            seen[key] = {"company": jt["company_raw"], "company_labels": m["company_labels"], "counts": m.get("counts", {}),
                         "top": [x for tier in ("warm", "cold", "bridges") for x in m["tiers"][tier]][:3], "jobs": []}
            out.append(seen[key])
        seen[key]["jobs"].append({"title": jt["title"], "source": jt["source"], "date": jt["saved_at"], "url": jt["url"]})
    out.sort(key=lambda x: (x["counts"].get("warm", 0), x["counts"].get("at_company", 0)), reverse=True)
    return out
