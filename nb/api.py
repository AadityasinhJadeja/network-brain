"""FastAPI backend. start.py binds it to 127.0.0.1 only, so only your own computer can reach it."""
from __future__ import annotations

import threading
from collections import Counter
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import WEB_DIST, has_claude_key, load_settings, save_settings
from .db import connect, get_meta
from .drafts import PURPOSES, draft_note, suggest_purpose
from .enrich.companies import INDUSTRIES
from .ingest import job_changes
from .jobs import job_match, saved_jobs_overview
from .llm import ollama_available
from .people import get_person_row, person_detail
from .search.engine import search, warmth
from .search.plan import Plan, remove_filter

app = FastAPI(title="Network Brain", docs_url=None, redoc_url=None, openapi_url=None)
# Blocks "DNS rebinding": a website pretending to be 127.0.0.1 to read your data from the browser.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
_local = threading.local()


def db():
    con = getattr(_local, "con", None)
    if con is None:
        con = connect()
        _local.con = con
    return con


class SearchIn(BaseModel):
    query: str = ""
    plan: Plan | None = None
    remove: str | None = None
    limit: int | None = None


class DraftIn(BaseModel):
    person_id: int
    purpose: str | None = None
    job: dict | None = None
    extra: str = ""


class JobIn(BaseModel):
    text: str | None = None
    company: str | None = None
    title: str | None = None
    include_colleagues: bool = False


@app.get("/api/status")
def status():
    con = db()
    s = load_settings()
    latest = get_meta(con, "latest_export_date")
    if not latest:
        return {"ready": False, "message": "No data yet. Put your LinkedIn export in the exports folder and run start.py again."}
    return {
        "ready": True, "export_date": latest, "ingested_at": get_meta(con, "ingested_at"),
        "people": con.execute("SELECT count(*) FROM people WHERE last_seen_export = ?", (latest,)).fetchone()[0],
        "companies": con.execute("SELECT count(*) FROM companies").fetchone()[0],
        "two_way": con.execute("SELECT count(*) FROM interactions WHERE two_way = 1").fetchone()[0],
        "exports": [dict(r) for r in con.execute("SELECT export_date, connections FROM exports ORDER BY export_date")],
        "claude_key": has_claude_key(), "ollama": ollama_available(),
        "planner": "claude" if (has_claude_key() and s["planner"].get("use_llm_when_available")) else "rules",
        "allow_claude_for_drafts": s["privacy"].get("allow_claude_for_drafts", False),
        "missing_company_fields": get_meta(con, "missing_company_fields") == "1",
    }


@app.post("/api/search")
def api_search(body: SearchIn):
    con = db()
    plan = body.plan
    if plan is not None and body.remove:
        plan = remove_filter(plan, body.remove)
    if plan is None and not body.query.strip():
        raise HTTPException(400, "Type a question or pass a plan.")
    return search(con, body.query, plan=plan, limit=body.limit)


@app.get("/api/person/{person_id}")
def api_person(person_id: int, summarize: bool = False):
    d = person_detail(db(), person_id=person_id, summarize=summarize)
    if not d:
        raise HTTPException(404, "Not found")
    row = get_person_row(db(), person_id)
    d["suggested_purpose"] = suggest_purpose(row)
    d["purposes"] = PURPOSES
    return d


@app.post("/api/draft")
def api_draft(body: DraftIn):
    con = db()
    row = get_person_row(con, body.person_id)
    if not row:
        raise HTTPException(404, "Not found")
    return draft_note(con, body.person_id, body.purpose or suggest_purpose(row), body.job, body.extra)


@app.post("/api/job")
def api_job(body: JobIn):
    if not (body.text or body.company):
        raise HTTPException(400, "Paste a job URL or description, or type a company.")
    return job_match(db(), job_text=body.text, company=body.company, title=body.title,
                     include_colleagues=body.include_colleagues)


@app.get("/api/saved-jobs")
def api_saved_jobs():
    return saved_jobs_overview(db())


@app.get("/api/changes")
def api_changes():
    con = db()
    d = job_changes(con)
    s = load_settings()
    out = []
    for c in d["changes"]:
        row = get_person_row(con, c["id"])
        w, _ = warmth(row, s["warmth"], __import__("datetime").date.today())
        out.append({**c, "warmth": w})
    out.sort(key=lambda x: x["warmth"], reverse=True)
    return {**d, "changes": out}


@app.get("/api/stats")
def api_stats():
    con = db()
    latest = get_meta(con, "latest_export_date")
    q = lambda sql, *a: [dict(r) for r in con.execute(sql, a)]  # noqa: E731
    by_industry = q("""SELECT c.industry AS k, count(*) AS n FROM people p JOIN companies c ON c.id = p.company_id
                       WHERE p.last_seen_export = ? GROUP BY 1 ORDER BY 2 DESC""", latest)
    for r in by_industry:
        r["label"] = INDUSTRIES.get(r["k"], r["k"])
    by_year = q("""SELECT substr(connected_on, 1, 4) AS k, count(*) AS n FROM people WHERE last_seen_export = ?
                   AND connected_on IS NOT NULL GROUP BY 1 ORDER BY 1""", latest)
    s = load_settings()
    from datetime import date
    rows = con.execute("""SELECT p.*, c.canonical_name, COALESCE(i.msg_total,0) msg_total, COALESCE(i.msg_out,0) msg_out,
        COALESCE(i.msg_in,0) msg_in, COALESCE(i.two_way,0) two_way, i.last_msg_at, i.first_msg_direction,
        i.invite_direction, i.invite_note, COALESCE(i.they_initiated,0) they_initiated, COALESCE(i.endorsed_me,0) endorsed_me,
        i.endorsement_skills, COALESCE(i.group_threads,0) group_threads
        FROM people p LEFT JOIN companies c ON c.id = p.company_id LEFT JOIN interactions i ON i.person_id = p.id
        WHERE p.last_seen_export = ?""", (latest,)).fetchall()
    buckets = Counter()
    for r in rows:
        w, _ = warmth(dict(r), s["warmth"], date.today())
        buckets["warm (50+)" if w >= 50 else "some contact (20 to 49)" if w >= 20 else "cold (under 20)"] += 1
    return {
        "as_of": latest,
        "by_function": q("SELECT function AS k, count(*) AS n FROM people WHERE last_seen_export = ? GROUP BY 1 ORDER BY 2 DESC", latest),
        "by_seniority": q("""SELECT COALESCE(seniority, 'unknown') AS k, count(*) AS n FROM people WHERE last_seen_export = ?
                             GROUP BY 1 ORDER BY min(COALESCE(seniority_rank, -1))""", latest),
        "by_industry": by_industry, "by_year": by_year,
        "top_companies": q("""SELECT c.canonical_name AS k, count(*) AS n, sum(COALESCE(i.two_way,0)) AS talked
                              FROM people p JOIN companies c ON c.id = p.company_id LEFT JOIN interactions i ON i.person_id = p.id
                              WHERE p.last_seen_export = ? AND c.canonical_name NOT IN ('Self-employed','Stealth Startup','Confidential')
                              GROUP BY 1 ORDER BY 2 DESC LIMIT 15""", latest),
        "warmth_buckets": [{"k": k, "n": buckets[k]} for k in ("warm (50+)", "some contact (20 to 49)", "cold (under 20)")],
        "flags": q("""SELECT sum(c.is_healthcare) AS healthcare, sum(c.is_ai) AS ai, sum(c.is_big_tech) AS big_tech,
                      sum(p.is_recruiter) AS recruiters, sum(p.is_colleague) AS colleagues
                      FROM people p LEFT JOIN companies c ON c.id = p.company_id WHERE p.last_seen_export = ?""", latest)[0],
        "awaiting_reply": con.execute("SELECT count(*) FROM interactions WHERE msg_in > 0 AND msg_out = 0").fetchone()[0],
        "asks": dict(con.execute("""SELECT count(*) AS total, sum(answered) AS answered,
                                    sum(CASE WHEN kind = 'referral' THEN 1 ELSE 0 END) AS referral,
                                    sum(CASE WHEN kind = 'referral' AND answered = 0 THEN 1 ELSE 0 END) AS referral_unanswered
                                    FROM asks""").fetchone()),
    }


@app.get("/api/insights")
def api_insights():
    from .insights import build_insights
    return build_insights(db())


@app.get("/api/settings")
def get_settings():
    return load_settings()


@app.put("/api/settings")
def put_settings(body: dict[str, Any]):
    current = load_settings()
    for section in ("warmth", "ranking", "privacy", "planner", "models"):
        if section in body and isinstance(body[section], dict):
            for k, v in body[section].items():
                if k in current[section] and type(v) in (int, float, bool, str):
                    if isinstance(current[section][k], bool) != isinstance(v, bool):
                        raise HTTPException(400, f"Bad type for {section}.{k}")
                    current[section][k] = v
    rw, ww = current["ranking"]["relevance_weight"], current["ranking"]["warmth_weight"]
    if not (0 <= rw <= 1 and 0 <= ww <= 1):
        raise HTTPException(400, "Ranking weights must be between 0 and 1.")
    save_settings(current)
    return current


@app.get("/api/companies")
def api_companies(q: str = ""):
    rows = db().execute("""SELECT c.canonical_name AS name, count(p.id) AS n FROM companies c
                           LEFT JOIN people p ON p.company_id = c.id WHERE lower(c.canonical_name) LIKE ?
                           GROUP BY c.id ORDER BY n DESC LIMIT 10""", (f"%{q.lower()}%",)).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/companies/browse")
def api_companies_browse():
    """Every company with at least one current connection, with head counts."""
    con = db()
    latest = get_meta(con, "latest_export_date")
    rows = con.execute("""
        SELECT c.canonical_name AS name, c.parent, c.industry, c.sub_industry, c.is_healthcare, c.is_ai, c.is_big_tech,
               c.size_bucket, count(p.id) AS people, sum(COALESCE(i.two_way, 0)) AS talked,
               sum(p.is_recruiter) AS recruiters, sum(CASE WHEN p.seniority_rank >= 4 THEN 1 ELSE 0 END) AS leaders
        FROM companies c JOIN people p ON p.company_id = c.id AND p.last_seen_export = ?
        LEFT JOIN interactions i ON i.person_id = p.id
        GROUP BY c.id ORDER BY people DESC, c.canonical_name""", (latest,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["industry_label"] = INDUSTRIES.get(d["industry"] or "", "Other")
        for k in ("is_healthcare", "is_ai", "is_big_tech"):
            d[k] = bool(d[k])
        out.append(d)
    return out


@app.get("/api/companies/people")
def api_company_people(name: str):
    """People at exactly this company (not its subsidiaries), most senior first."""
    from datetime import date
    from .search.engine import BASE_SELECT, format_result
    con = db()
    latest = get_meta(con, "latest_export_date")
    rows = con.execute(BASE_SELECT + " WHERE p.last_seen_export = ? AND c.canonical_name = ?", (latest, name)).fetchall()
    s = load_settings()
    out = []
    for r in rows:
        r = dict(r)
        w, comps = warmth(r, s["warmth"], date.today())
        out.append(format_result({"row": r, "warmth": w, "warmth_components": comps, "relevance": 0,
                                  "relevance_reasons": [], "score": 0}, latest))
    out.sort(key=lambda x: (-(get_rank(x["seniority"])), -x["warmth"]))
    related = [dict(r) for r in con.execute(
        "SELECT canonical_name AS name FROM companies WHERE parent = ? ORDER BY canonical_name", (name,))]
    return {"company": name, "people": out, "related": related, "as_of": latest}


def get_rank(seniority):
    from .enrich.title_rules import SENIORITY_RANK
    return SENIORITY_RANK.get(seniority or "", -1)


if WEB_DIST.exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = WEB_DIST / path
        if path and f.is_file() and WEB_DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(WEB_DIST / "index.html")
