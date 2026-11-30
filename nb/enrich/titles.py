"""Title enrichment: function, seniority, is_recruiter, is_hiring_manager_likely.

Default is the deterministic rule classifier (title_rules.py), which runs offline.
With --llm and an API key, Claude classifies titles in batches of 50 (titles only are sent).
Cached per unique title; never re-enriched.

Run: python -m nb.enrich.titles [--llm]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..normalize import norm_key
from .title_rules import classify_title

Function = Literal["product", "eng", "data/ML", "design", "recruiting", "sales", "ops", "research", "founder",
                   "student", "other"]
Seniority = Literal["intern", "IC", "senior IC", "manager", "director", "VP+", "founder/C-level"]


class TitleInfo(BaseModel):
    title: str
    function: Function
    seniority: Seniority
    is_recruiter: bool
    is_hiring_manager_likely: bool


class TitleBatch(BaseModel):
    titles: list[TitleInfo] = Field(default_factory=list)


SYSTEM = """You classify LinkedIn job titles. Return one entry per input title with title copied exactly.
function (pick one): product, eng (all engineering incl. hardware, IT, QA), data/ML (data science, analytics, BI, ML, AI
engineering), design (UX, UI, visual), recruiting (recruiters, talent acquisition, sourcers), sales (sales, marketing,
business development, partnerships, customer success), ops (operations, consulting, finance, HR, program or project
management, strategy, admin), research (academic or scientific research, professors), founder (founders, CEOs, owners),
student (students, TAs, interns with no clear function), other.
seniority: intern (interns, trainees, students, TAs, research assistants), IC, senior IC (senior, staff, principal, lead),
manager (people managers; note a Product Manager or Project Manager is an IC), director (director, head of, AVP),
VP+ (VP, SVP, managing director, partner), founder/C-level (founders, C-suite, owners, presidents).
is_recruiter: recruiting function. is_hiring_manager_likely: manager or above in product, eng, data/ML, design, research,
or any director and above, excluding recruiters."""


def claude_classify(titles: list[str]) -> list[dict]:
    from ..llm import claude_parse

    out = []
    for i in range(0, len(titles), 50):
        batch = titles[i:i + 50]
        res = claude_parse(SYSTEM, "Classify these titles:\n" + "\n".join(f"- {t}" for t in batch), TitleBatch)
        by_t = {x.title: x for x in res.titles}
        for t in batch:
            x = by_t.get(t)
            out.append({**x.model_dump(), "source": "claude"} if x else {**classify_title(t), "title": t, "source": "rules"})
    return out


def enrich_titles(con: sqlite3.Connection, titles: list[str], use_llm: bool = False) -> dict[str, int]:
    cached = {r["raw_key"] for r in con.execute("SELECT raw_key FROM title_cache")}
    now = datetime.now().isoformat(timespec="seconds")
    counts = {"cached": 0, "rules": 0, "claude": 0}
    todo = []
    seen = set()
    for t in titles:
        key = norm_key(t)
        if not key or key in seen:
            continue
        seen.add(key)
        if key in cached:
            counts["cached"] += 1
        elif use_llm:
            todo.append(t)
        else:
            r = classify_title(t)
            con.execute("INSERT OR REPLACE INTO title_cache VALUES (?,?,?,?,?)", (key, t, json.dumps(r), "rules", now))
            counts["rules"] += 1
    if todo:
        for r in claude_classify(todo):
            src = r.pop("source")
            con.execute("INSERT OR REPLACE INTO title_cache VALUES (?,?,?,?,?)",
                        (norm_key(r["title"]), r["title"], json.dumps(r), src, now))
            counts[src] += 1
    con.commit()
    return counts


def get_title_info(con: sqlite3.Connection, title: str) -> dict:
    row = con.execute("SELECT data, source FROM title_cache WHERE raw_key = ?", (norm_key(title),)).fetchone()
    if not row:
        r = classify_title(title)
        r["source"] = "rules"
        return r
    d = json.loads(row["data"])
    d["source"] = row["source"]
    return d


if __name__ == "__main__":
    from ..db import connect

    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--reset", action="store_true", help="drop cached rule results so rule changes take effect")
    args = ap.parse_args()
    con = connect()
    if args.reset:
        con.execute("DELETE FROM title_cache WHERE source = 'rules'")
    titles = [r["position_raw"] for r in con.execute("SELECT DISTINCT position_raw FROM people WHERE position_raw != ''")]
    print(enrich_titles(con, titles, use_llm=args.llm))
