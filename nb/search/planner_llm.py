"""Claude query planner. Sends only the query text. Output is validated against Plan; anything invalid
raises, and the caller falls back to the rule planner (fail closed, never open)."""
from __future__ import annotations

from datetime import date

from ..config import about_me, first_name, load_settings
from ..llm import claude_parse
from .plan import Plan

SYSTEM = """You turn a plain-English question about the user's LinkedIn network into a JSON search plan.
The user is {me}{about}. Today is {today}.
Only set fields the question actually asks for. Leave everything else at its default.

Fields:
- company: company names exactly as the user wrote them (e.g. "Amazon", "AWS"). Do not invent companies.
- industry: codes SW HW HC FIN CONS EDU RET MFG ENE AUTO MED TEL GOV NPO AERO RE LOG STAFF HOSP OTH.
- is_healthcare / is_ai / big_tech: true when the user restricts to healthcare companies, AI-first companies, or
  big tech (Google, Amazon, Microsoft, Apple, Meta, NVIDIA, Netflix, Oracle, Uber, ByteDance).
- size: startup, mid, large.
- function: product, eng, data/ML, design, recruiting, sales, ops, research, founder, student, other, or
  "leadership" which means director level and above in any function. Recruiters go in is_recruiter instead.
- seniority_min / seniority_max: intern < IC < senior IC < manager < director < VP+ < founder/C-level.
  "senior and above" = senior IC. "leaders" = use function "leadership".
- is_recruiter, is_hiring_manager.
- has_talked: true means a two-way message thread exists ("actually talked to"). false means never messaged.
- awaiting_reply: true when they messaged {me} and {me} never replied.
- they_initiated: true for "messaged me first", "reached out to me".
- endorsed_me, shared_background (alumni, ex-colleagues).
- connected_after / connected_before, last_msg_after / last_msg_before: ISO dates. "this year" = Jan 1 of this year.
- include_colleagues: {me}'s colleagues{employer} are hidden in job mode unless the user asks for them.
- keywords: short role words to boost in titles, like "data scientist" or "agents".
- free_text: only when no structured field captures the request; it becomes a hard full-text filter.
- intent: job (referrals, applying, hiring), reconnect (lost touch, catch up), else browse.
- sort: warmth, seniority, recent, or relevance."""


def llm_plan(query: str) -> Plan:
    settings = load_settings()
    about = about_me(settings)
    employer = settings["me"].get("current_employer") or ""
    system = SYSTEM.format(today=date.today().isoformat(), me=first_name(settings), about=f", {about}" if about else "",
                           employer=f" at {employer}" if employer else "")
    return claude_parse(system, query, Plan, effort="low", max_tokens=4000)
