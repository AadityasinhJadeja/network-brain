"""Search pipeline: plan -> parameterized SQL -> warmth + relevance -> ranked results with reasons.

The LLM never writes SQL. It only fills the typed Plan; this module compiles the plan.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import date, datetime

from pydantic import ValidationError

from ..config import load_settings
from ..db import get_meta
from ..enrich.companies import INDUSTRIES
from ..enrich.title_rules import SENIORITY_RANK
from ..normalize import norm_key
from ..asks import ask_phrase
from .plan import Plan, chips
from .planner_rules import plan_query

BASE_SELECT = """
SELECT p.id, p.url, p.full_name, p.first, p.last, p.company_raw, p.position_raw, p.connected_on, p.function,
       p.seniority, p.seniority_rank, p.is_recruiter, p.is_hiring_manager_likely, p.is_colleague,
       p.shared_background, p.email, p.last_seen_export, p.title_source,
       c.canonical_name, c.parent, c.industry, c.sub_industry, c.is_healthcare, c.is_ai, c.is_big_tech, c.size_bucket,
       COALESCE(i.msg_total, 0) AS msg_total, COALESCE(i.msg_out, 0) AS msg_out, COALESCE(i.msg_in, 0) AS msg_in,
       COALESCE(i.two_way, 0) AS two_way, i.first_msg_at, i.last_msg_at, i.last_msg_direction, i.first_msg_direction,
       COALESCE(i.threads, 0) AS threads, COALESCE(i.group_threads, 0) AS group_threads,
       COALESCE(i.they_initiated, 0) AS they_initiated, i.invite_direction, i.invite_note, i.invite_at,
       COALESCE(i.endorsed_me, 0) AS endorsed_me, i.endorsement_skills,
       ak.kind AS ask_kind, ak.last_ask_at, COALESCE(ak.answered, 0) AS ask_answered, ak.snippet AS ask_snippet,
       COALESCE(ak.asks_total, 0) AS asks_total, ak.via AS ask_via
FROM people p
LEFT JOIN companies c ON c.id = p.company_id
LEFT JOIN interactions i ON i.person_id = p.id
LEFT JOIN asks ak ON ak.person_id = p.id
"""


# ---------------------------------------------------------------- company resolution

def resolve_companies(con: sqlite3.Connection, names: list[str]) -> tuple[list[int], list[str], list[str]]:
    """Map user-typed names to company ids, including subsidiaries. Returns (ids, labels, unknown)."""
    ids: set[int] = set()
    labels, unknown = [], []
    for name in names:
        key = norm_key(name)
        canon_rows = con.execute(
            "SELECT DISTINCT c.canonical_name FROM company_aliases a JOIN companies c ON c.id = a.company_id WHERE a.raw_key = ?",
            (key,)).fetchall()
        canon = [r[0] for r in canon_rows]
        if not canon:
            # a parent name that has no direct entry, e.g. "Alphabet"
            canon = [r[0] for r in con.execute("SELECT DISTINCT parent FROM companies WHERE lower(parent) = ?", (key,))]
        if not canon:
            canon = [r[0] for r in con.execute(
                "SELECT canonical_name FROM companies WHERE lower(canonical_name) LIKE ? ORDER BY length(canonical_name) LIMIT 3",
                (f"{key}%",))]
        if not canon:
            unknown.append(name)
            continue
        found = set()
        for cn in canon:
            for r in con.execute("SELECT id FROM companies WHERE canonical_name = ? OR parent = ?", (cn, cn)):
                found.add(r[0])
        subs = len(found) - len(canon)
        ids |= found
        labels.append(", ".join(canon) + (f" (+{subs} related)" if subs > 0 else ""))
    return sorted(ids), labels, unknown


def _fts_query(text: str) -> str:
    tokens = [t for t in re.findall(r"[\w+#]+", text.lower()) if len(t) > 1]
    return " AND ".join(f'"{t}"*' for t in tokens)


# ---------------------------------------------------------------- compile plan to SQL

def compile_plan(con: sqlite3.Connection, plan: Plan) -> tuple[str, list, list[str], dict]:
    where = ["p.last_seen_export = ?"]
    params: list = [get_meta(con, "latest_export_date")]
    warnings: list[str] = []
    extra: dict = {}

    if plan.company:
        ids, labels, unknown = resolve_companies(con, plan.company)
        extra["company_labels"] = labels
        if unknown:
            warnings.append("No one in your network at: " + ", ".join(unknown))
        if not ids:
            where.append("0")  # fail closed
        else:
            where.append(f"p.company_id IN ({','.join('?' * len(ids))})")
            params += ids
    if plan.industry:
        where.append(f"c.industry IN ({','.join('?' * len(plan.industry))})")
        params += list(plan.industry)
    for field, col in (("is_healthcare", "c.is_healthcare"), ("is_ai", "c.is_ai"), ("big_tech", "c.is_big_tech")):
        v = getattr(plan, field)
        if v is not None:
            where.append(f"COALESCE({col}, 0) = ?")
            params.append(int(v))
    if plan.size:
        where.append(f"c.size_bucket IN ({','.join('?' * len(plan.size))})")
        params += list(plan.size)
    if plan.function:
        funcs = [f for f in plan.function if f != "leadership"]
        ors = []
        if funcs:
            ors.append(f"p.function IN ({','.join('?' * len(funcs))})")
            params += funcs
        if "leadership" in plan.function:
            ors.append("p.seniority_rank >= ?")
            params.append(SENIORITY_RANK["director"])
        where.append("(" + " OR ".join(ors) + ")")
    if plan.seniority_min:
        where.append("p.seniority_rank >= ?")
        params.append(SENIORITY_RANK[plan.seniority_min])
    if plan.seniority_max:
        where.append("p.seniority_rank <= ?")
        params.append(SENIORITY_RANK[plan.seniority_max])
    if plan.is_recruiter is not None:
        where.append("p.is_recruiter = ?")
        params.append(int(plan.is_recruiter))
    if plan.is_hiring_manager is not None:
        where.append("p.is_hiring_manager_likely = ?")
        params.append(int(plan.is_hiring_manager))
    if plan.has_talked is True:
        where.append("COALESCE(i.two_way, 0) = 1")
    elif plan.has_talked is False:
        where.append("COALESCE(i.msg_total, 0) = 0")
    if plan.awaiting_reply:
        where.append("COALESCE(i.msg_in, 0) > 0 AND COALESCE(i.msg_out, 0) = 0")
    if plan.asked_for_help is True:
        where.append("ak.kind IS NOT NULL")
    elif plan.asked_for_help is False:
        where.append("ak.kind IS NULL")
    if plan.ask_kind:
        where.append("ak.kind = ?")
        params.append(plan.ask_kind)
    if plan.ask_answered is not None:
        where.append("ak.kind IS NOT NULL AND COALESCE(ak.answered, 0) = ?")
        params.append(int(plan.ask_answered))
    if plan.they_initiated is not None:
        where.append("COALESCE(i.they_initiated, 0) = ?")
        params.append(int(plan.they_initiated))
    if plan.endorsed_me is not None:
        where.append("COALESCE(i.endorsed_me, 0) = ?")
        params.append(int(plan.endorsed_me))
    if plan.shared_background is True:
        where.append("p.shared_background IS NOT NULL")
    elif plan.shared_background is False:
        where.append("p.shared_background IS NULL")
    for field, col, op in (("connected_after", "p.connected_on", ">="), ("connected_before", "p.connected_on", "<="),
                           ("last_msg_after", "date(i.last_msg_at)", ">="), ("last_msg_before", "date(i.last_msg_at)", "<=")):
        v = getattr(plan, field)
        if v:
            where.append(f"{col} {op} ?")
            params.append(v.isoformat())
    hide_colleagues = plan.include_colleagues is False or (plan.include_colleagues is None and plan.intent == "job")
    if hide_colleagues:
        where.append("p.is_colleague = 0")
    if plan.free_text:
        fq = _fts_query(plan.free_text)
        if fq:
            where.append("p.id IN (SELECT rowid FROM people_fts WHERE people_fts MATCH ?)")
            params.append(fq)
            extra["fts"] = fq
    sql = BASE_SELECT + " WHERE " + " AND ".join(where)
    return sql, params, warnings, extra


# ---------------------------------------------------------------- warmth

def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def warmth(row: dict, w: dict, today: date) -> tuple[int, list[dict]]:
    comps: list[dict] = []

    def add(key, label, pts, detail=""):
        if pts > 0:
            comps.append({"key": key, "label": label, "points": round(pts, 1), "detail": detail})

    if row["two_way"]:
        add("two_way", "Two-way thread", w["two_way_thread"])
    n = row["msg_total"]
    if n:
        vol = min(w["volume_max"], w["volume_max"] * math.log1p(n) / math.log1p(w["volume_cap_messages"]))
        add("volume", "Message volume", vol, f"{n} message{'s' if n != 1 else ''}")
    last = _parse_dt(row["last_msg_at"])
    if last:
        days = (today - last.date()).days
        if days < 90:
            add("recency", "Recent contact", w["recency_90d"], f"{days} days ago")
        elif days < 365:
            add("recency", "Contact this year", w["recency_1y"], f"{days} days ago")
        elif days < 730:
            add("recency", "Contact in last 2 years", w["recency_2y"], f"{days // 30} months ago")
    if row["first_msg_direction"] == "IN":
        add("initiated", "They reached out", w["they_initiated"], "sent the first message")
    elif row["invite_direction"] == "INCOMING":
        add("initiated", "They reached out", w["they_initiated"],
            "sent you an invite with a note" if row["invite_note"] else "sent you the invite")
    if row["endorsed_me"]:
        skills = ", ".join(json.loads(row["endorsement_skills"] or "[]")[:3])
        add("endorsed", "Endorsed you", w["endorsed_me"], skills)
    if row["shared_background"]:
        add("shared", "Shared background", w["shared_background"], row["shared_background"])
    connected = date.fromisoformat(row["connected_on"]) if row["connected_on"] else None
    if connected and (today - connected).days < 90 and not n:
        add("new", "New connection", w["new_connection"], f"connected {connected.strftime('%b %d')}")
    total = min(100, round(sum(c["points"] for c in comps)))
    return total, comps


# ---------------------------------------------------------------- relevance

def relevance(row: dict, plan: Plan, fts_rank: dict[int, float]) -> tuple[int, list[str]]:
    score = 40.0
    reasons: list[str] = []
    title = (row["position_raw"] or "").lower()
    rank = row["seniority_rank"] if row["seniority_rank"] is not None else 1
    if plan.function:
        if row["function"] in plan.function:
            score += 25
            reasons.append(f"{row['function']} role")
        elif "leadership" in plan.function and rank >= SENIORITY_RANK["director"]:
            score += 20
            reasons.append(f"{row['seniority']} level")
    wants_seniority = plan.seniority_min or "leadership" in plan.function or plan.sort == "seniority"
    if wants_seniority:
        score += 20 * rank / 6
        if rank >= SENIORITY_RANK["director"] and "leadership" not in plan.function:
            reasons.append(f"{row['seniority']}")
    else:
        score += 1.5 * rank
    hits = [k for k in plan.keywords if re.search(r"\b" + re.escape(k.lower()), title)]
    if hits:
        score += min(25, 15 * len(hits))
        reasons.append("title mentions " + ", ".join(hits))
    if plan.company and row["canonical_name"] and any(norm_key(c) == norm_key(row["canonical_name"]) for c in plan.company):
        score += 5
    if plan.intent == "job":
        if row["is_recruiter"]:
            score += 15
            reasons.append("recruiter")
        elif row["is_hiring_manager_likely"]:
            score += 12
            reasons.append("likely hiring manager")
    if row["id"] in fts_rank:
        score += 30 * fts_rank[row["id"]]
        reasons.append("text match")
    return min(100, round(score)), reasons


# ---------------------------------------------------------------- one-line explanation

def month_year(s: str | None) -> str:
    d = _parse_dt(s)
    return d.strftime("%b %Y") if d else ""


def explain_line(row: dict) -> str:
    parts = []
    n, out, inn = row["msg_total"], row["msg_out"], row["msg_in"]
    if n and row["two_way"]:
        parts.append(f"You talked {n} time{'s' if n != 1 else ''}.")
    elif inn and not out:
        parts.append(f"They messaged you {inn} time{'s' if inn != 1 else ''}. You never replied.")
    elif out and not inn:
        parts.append(f"You messaged {out} time{'s' if out != 1 else ''}. No reply yet.")
    if n:
        parts.append(f"Last message {month_year(row['last_msg_at'])}.")
    elif row["group_threads"]:
        parts.append(f"Only in {row['group_threads']} group chat{'s' if row['group_threads'] != 1 else ''}.")
    else:
        parts.append("No messages yet." if not row["connected_on"]
                     else f"Connected {date.fromisoformat(row['connected_on']).strftime('%b %Y')}. No messages yet.")
    ask = ask_phrase(row)
    if ask:
        parts.append(ask)
    if row["first_msg_direction"] == "IN":
        parts.append("They reached out first.")
    elif row["invite_direction"] == "INCOMING":
        parts.append("They sent the invite" + (" with a note." if row["invite_note"] else "."))
    elif row["invite_direction"] == "OUTGOING":
        parts.append("You sent the invite.")
    if row["endorsed_me"]:
        parts.append("They endorsed you.")
    if row["shared_background"]:
        parts.append(row["shared_background"] + ".")
    return " ".join(parts)


# ---------------------------------------------------------------- run

def execute_plan(con: sqlite3.Connection, plan: Plan, limit: int | None = None, today: date | None = None) -> dict:
    settings = load_settings()
    today = today or date.today()
    limit = limit or settings["ranking"]["result_limit"]
    sql, params, warnings, extra = compile_plan(con, plan)
    rows = [dict(r) for r in con.execute(sql, params).fetchall()]
    fts_rank: dict[int, float] = {}
    if extra.get("fts") and rows:
        ranks = con.execute("SELECT rowid, bm25(people_fts) AS r FROM people_fts WHERE people_fts MATCH ?",
                            (extra["fts"],)).fetchall()
        if ranks:
            vals = [-r["r"] for r in ranks]
            lo, hi = min(vals), max(vals)
            fts_rank = {r["rowid"]: ((-r["r"] - lo) / (hi - lo) if hi > lo else 1.0) for r in ranks}
    wr, ww = settings["ranking"]["relevance_weight"], settings["ranking"]["warmth_weight"]
    results = []
    for r in rows:
        wscore, wcomps = warmth(r, settings["warmth"], today)
        rscore, rreasons = relevance(r, plan, fts_rank)
        results.append({"row": r, "warmth": wscore, "warmth_components": wcomps, "relevance": rscore,
                        "relevance_reasons": rreasons, "score": round(wr * rscore + ww * wscore, 1)})
    key = {
        "warmth": lambda x: (x["warmth"], x["score"]),
        "seniority": lambda x: (x["row"]["seniority_rank"] or 0, x["score"]),
        "recent": lambda x: (x["row"]["connected_on"] or "", x["score"]),
        "relevance": lambda x: (x["score"], x["warmth"]),
    }[plan.sort]
    results.sort(key=key, reverse=True)
    export_date = get_meta(con, "latest_export_date")
    out = [format_result(x, export_date) for x in results[:limit]]
    company_labels = extra.get("company_labels")
    return {"total": len(results), "results": out, "warnings": warnings, "company_labels": company_labels,
            "as_of": export_date}


def format_result(x: dict, export_date: str | None) -> dict:
    r = x["row"]
    return {
        "id": r["id"], "url": r["url"], "name": r["full_name"], "title": r["position_raw"], "company": r["company_raw"],
        "company_canonical": r["canonical_name"], "industry": INDUSTRIES.get(r["industry"] or "", None),
        "sub_industry": r["sub_industry"], "function": r["function"], "seniority": r["seniority"],
        "is_recruiter": bool(r["is_recruiter"]), "is_hiring_manager_likely": bool(r["is_hiring_manager_likely"]),
        "is_colleague": bool(r["is_colleague"]), "is_healthcare": bool(r["is_healthcare"]), "is_ai": bool(r["is_ai"]),
        "connected_on": r["connected_on"], "warmth": x["warmth"], "warmth_components": x["warmth_components"],
        "relevance": x["relevance"], "relevance_reasons": x["relevance_reasons"], "score": x["score"],
        "line": explain_line(r), "as_of": export_date,
        "msg_total": r["msg_total"], "last_msg_at": r["last_msg_at"],
        "ask_kind": r["ask_kind"], "ask_answered": bool(r["ask_answered"]) if r["ask_kind"] else None,
    }


def make_plan(con: sqlite3.Connection, query: str) -> tuple[Plan, str, list[str]]:
    """Pick the planner. Returns (plan, planner_name, notes)."""
    settings = load_settings()
    notes: list[str] = []
    from ..llm import LLMUnavailable, claude_available
    if settings["planner"].get("use_llm_when_available") and claude_available():
        from .planner_llm import llm_plan
        try:
            return llm_plan(query), "claude", notes
        except (LLMUnavailable, ValidationError) as e:
            notes.append(f"Claude planner unavailable ({type(e).__name__}), used the offline rules instead.")
        except Exception as e:  # network or API errors
            notes.append(f"Claude planner failed ({type(e).__name__}), used the offline rules instead.")
    plan, rule_notes = plan_query(query, con)
    return plan, "rules", notes + rule_notes


def search(con: sqlite3.Connection, query: str, plan: Plan | None = None, limit: int | None = None) -> dict:
    planner, notes = "edited", []
    if plan is None:
        plan, planner, notes = make_plan(con, query)
    res = execute_plan(con, plan, limit=limit)
    chip_list = chips(plan)
    if res.get("company_labels"):
        for c in chip_list:
            if c["key"] == "company":
                c["value"] = " or ".join(res["company_labels"])
    return {"query": query, "plan": plan.model_dump(mode="json"), "planner": planner, "notes": notes,
            "chips": chip_list, **res}
