"""Person context for the drawer and the MCP server."""
from __future__ import annotations

import json
import sqlite3
from datetime import date

from .config import first_name, load_settings
from .db import get_meta
from .enrich.companies import INDUSTRIES
from .llm import LLMUnavailable, ollama_available, ollama_generate
from .normalize import norm_url
from .search.engine import BASE_SELECT, explain_line, warmth


def get_person_row(con: sqlite3.Connection, person_id: int | None = None, url: str | None = None) -> dict | None:
    if person_id is not None:
        row = con.execute(BASE_SELECT + " WHERE p.id = ?", (person_id,)).fetchone()
    else:
        row = con.execute(BASE_SELECT + " WHERE p.url = ?", (norm_url(url),)).fetchone()
    return dict(row) if row else None


def recent_messages(con: sqlite3.Connection, person_id: int, limit: int = 40) -> list[dict]:
    rows = con.execute("""SELECT direction, sent_at, content FROM messages
                          WHERE person_id = ? AND is_group = 0 ORDER BY sent_at DESC LIMIT ?""", (person_id, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def extractive_summary(msgs: list[dict], first_name: str) -> str:
    """No model needed: the last few real messages, trimmed."""
    if not msgs:
        return "No 1:1 messages."
    picked = [m for m in msgs if (m["content"] or "").strip()][-4:]
    lines = []
    for m in picked:
        who = "You" if m["direction"] == "OUT" else first_name
        text = " ".join(m["content"].split())
        lines.append(f"{(m['sent_at'] or '')[:10]} {who}: {text[:220]}{'...' if len(text) > 220 else ''}")
    return "\n".join(lines)


def thread_summary(con: sqlite3.Connection, row: dict) -> dict:
    """Summarise the thread with the LOCAL model only. Falls back to an extractive summary."""
    msgs = recent_messages(con, row["id"], limit=30)
    if not msgs:
        return {"summary": "No 1:1 messages.", "engine": "none"}
    if ollama_available():
        me = first_name(load_settings())
        transcript = "\n".join(f"{me if m['direction'] == 'OUT' else row['first']}: {m['content']}" for m in msgs
                               if (m["content"] or "").strip())[-6000:]
        try:
            text = ollama_generate(
                f"Summarise this LinkedIn thread between {me} and {row['full_name']} in 3 short bullet points: what it was "
                f"about, any asks or promises, and where it left off. No em dashes.\n\n{transcript}")
            return {"summary": text, "engine": "ollama (local)"}
        except LLMUnavailable:
            pass
    return {"summary": extractive_summary(msgs, row["first"] or "Them"), "engine": "extractive (no model)"}


def person_detail(con: sqlite3.Connection, person_id: int | None = None, url: str | None = None,
                  include_messages: bool = True, summarize: bool = False) -> dict | None:
    row = get_person_row(con, person_id, url)
    if not row:
        return None
    settings = load_settings()
    w, comps = warmth(row, settings["warmth"], date.today())
    company = con.execute("SELECT * FROM companies WHERE canonical_name = ?", (row["canonical_name"],)).fetchone() \
        if row["canonical_name"] else None
    history = [dict(r) for r in con.execute(
        "SELECT export_date, company_raw, position_raw FROM snapshots WHERE url = ? ORDER BY export_date", (row["url"],))]
    hints = []
    for h in con.execute("SELECT commented_at, link, message, guessed_name, person_ids FROM comment_hints"):
        ids = json.loads(h["person_ids"])
        if row["id"] in ids:
            hints.append({"date": h["commented_at"], "link": h["link"], "message": h["message"],
                          "candidates": len(ids)})
    detail = {
        "id": row["id"], "url": row["url"], "name": row["full_name"], "first": row["first"], "email": row["email"],
        "title": row["position_raw"], "company": row["company_raw"], "connected_on": row["connected_on"],
        "function": row["function"], "seniority": row["seniority"], "title_source": row["title_source"],
        "is_recruiter": bool(row["is_recruiter"]), "is_hiring_manager_likely": bool(row["is_hiring_manager_likely"]),
        "is_colleague": bool(row["is_colleague"]), "shared_background": row["shared_background"],
        "company_info": ({"canonical_name": company["canonical_name"], "parent": company["parent"],
                          "industry": INDUSTRIES.get(company["industry"]), "sub_industry": company["sub_industry"],
                          "is_healthcare": bool(company["is_healthcare"]), "is_ai": bool(company["is_ai"]),
                          "is_big_tech": bool(company["is_big_tech"]), "size_bucket": company["size_bucket"],
                          "source": company["source"]} if company else None),
        "warmth": w, "warmth_components": comps, "line": explain_line(row),
        "interactions": {k: row[k] for k in ("msg_total", "msg_out", "msg_in", "two_way", "first_msg_at", "last_msg_at",
                                             "first_msg_direction", "threads", "group_threads", "invite_direction",
                                             "invite_note", "invite_at", "endorsed_me")},
        "endorsement_skills": json.loads(row["endorsement_skills"] or "[]"),
        "ask": ({"kind": row["ask_kind"], "at": row["last_ask_at"], "answered": bool(row["ask_answered"]),
                 "text": row["ask_snippet"], "via": row["ask_via"], "total": row["asks_total"]} if row["ask_kind"] else None),
        "history": history, "comment_hints": hints, "as_of": get_meta(con, "latest_export_date"),
    }
    if include_messages:
        detail["messages"] = recent_messages(con, row["id"])
    if summarize:
        detail["thread_summary"] = thread_summary(con, row)
    return detail
