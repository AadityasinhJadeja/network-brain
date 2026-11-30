"""Find the times you asked someone for a referral or guidance, and whether they replied.

Runs locally with rules over your own outgoing messages and invite notes. No model and no network.

An "ask" is an outgoing message (or invite note) that requests something: a referral, a chat, advice, or an
update on a role. For each person we keep their most recent ask. It counts as answered if they sent any
message after it.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime

REFERRAL = re.compile(
    r"\brefer(ral|rals|red|ring)?\b|\bjob ?id\b|\breq(uisition)?\b ?#?\d|\b(role|position|opening|opportunity|internship)\b"
    r".{0,60}\b(at|with|on your team)\b|put in a (good )?word|\bupdates? on\b.{0,40}\b(role|application|position)\b|"
    r"\bconsider(ed)? for\b|\bhiring manager\b|\bcandidacy\b", re.I)
GUIDANCE = re.compile(
    r"\bcoffee chat\b|\bquick (chat|call)\b|\b(10|15|20|30) ?-?min(ute)?s?\b|\bfew minutes\b|\bguidance\b|\badvice\b|"
    r"\btips?\b|\binsights?\b|\bpick your brain\b|\blearn (more )?(about|from)\b|\bmentor\w*\b|\bhow did you\b|"
    r"\bany suggestions?\b|\bconnect me\b|\bpoint me\b|\bintroduc(e|tion)\b", re.I)
REQUEST = re.compile(
    r"\?|\bwould you\b|\bcould you\b|\bcan you\b|\b(are you|be|if you're|if you are) open to\b|\bwilling to\b|\bplease\b|\bwould love\b|\bwould appreciate\b|"
    r"\bhappy to (hop|jump)\b|\bif you('| a)re (free|open|available)\b|\bfollow(ing)? up\b|\bany updates?\b", re.I)
NOT_AN_ASK = re.compile(r"^\s*(thanks|thank you|thx|congrat|happy (birthday|new year|diwali))", re.I)
STRONG_REQUEST = re.compile(
    r"\?|\b(would|could|can|will) you\b|\b(are you|would you be|be) open to\b|\bwilling to\b|\bplease\b|"
    r"\bif you (could|can|would|have)\b|\bappreciate (it )?if\b|\blet me know if\b|\bwould love (to|your|a)\b|"
    r"\bhoping (you|to)\b|\bis it possible\b|\bif you('re| are) (still )?open\b|\bi'?d (really )?appreciate (a|your|it)\b", re.I)
# You offering help to someone else is not you asking
OFFERING = re.compile(r"(provide|send|share) me your (email|resume|cv|details|full name)|\bi('ll| will| can|'d be happy to| am happy to) "
                      r"(refer|submit|forward) (you|your)|happy to refer you|refer you\b", re.I)


def classify_ask(text: str) -> str | None:
    """'referral', 'guidance', or None."""
    t = " ".join((text or "").replace("\u2019", "'").replace("\u2018", "'").split())
    if len(t) < 25 or (NOT_AN_ASK.search(t) and "?" not in t):
        return None
    # thank-you and wrap-up notes ("really appreciate you being open to referring me") are not asks
    if re.search(r"\bthank|\bappreciate|\bthanks\b|\bgrateful\b", t, re.I) and not STRONG_REQUEST.search(t):
        return None
    if not (REQUEST.search(t) or STRONG_REQUEST.search(t)) or OFFERING.search(t):
        return None
    if REFERRAL.search(t):
        return "referral"
    if GUIDANCE.search(t):
        return "guidance"
    return None


ASKS_SCHEMA = """
CREATE TABLE asks (
    person_id INTEGER PRIMARY KEY REFERENCES people(id),
    kind TEXT, last_ask_at TEXT, answered INTEGER, replied_ever INTEGER, asks_total INTEGER, snippet TEXT, via TEXT,
    first_ask_at TEXT, first_kind TEXT, first_via TEXT, first_words INTEGER, warm_before INTEGER, cold_open INTEGER,
    followed_up INTEGER, reply_after_first INTEGER, days_to_reply REAL, template_key TEXT, personalized INTEGER,
    template_size INTEGER
)"""

PERSONAL = re.compile(r"\byour (recent )?(post|profile|work|journey|article|talk|story|team|background|experience at)\b|"
                      r"\bsaw (your|that you)\b|\bcame across your\b|\bcongrat|\bloved your\b|\bread your\b|"
                      r"\bwe (met|talked|spoke)\b|\bremember me\b|\bfellow\b|\bboth\b", re.I)


def _template_key(text: str, first_name: str) -> str:
    t = text.lower().replace("\u2019", "'")
    if first_name:
        t = re.sub(r"\b" + re.escape(first_name.lower().split()[0]) + r"\b", "x", t)
    t = re.sub(r"[^a-z ]+", " ", t)
    words = t.split()
    return " ".join(words[2:14])  # skip the greeting, keep the next dozen words


def _dt(s: str | None):
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def build_asks(con: sqlite3.Connection) -> dict:
    con.execute("DROP TABLE IF EXISTS asks")
    con.execute(ASKS_SCHEMA)
    firsts = {r["id"]: r["first"] or "" for r in con.execute("SELECT id, first FROM people")}
    msgs: dict[int, list] = {}
    for r in con.execute("""SELECT person_id, direction, sent_at, content FROM messages
                            WHERE is_group = 0 AND person_id IS NOT NULL ORDER BY sent_at"""):
        msgs.setdefault(r["person_id"], []).append(r)
    # outgoing invite notes count as asks too; they come before any message
    notes = {r["person_id"]: r for r in con.execute(
        "SELECT person_id, invite_note, invite_at FROM interactions WHERE invite_direction = 'OUTGOING' AND invite_note IS NOT NULL")}
    stats = {"people_asked": 0, "answered": 0, "unanswered": 0}
    records = []
    for pid in set(msgs) | set(notes):
        asks = []
        n = notes.get(pid)
        if n and classify_ask(n["invite_note"]):
            asks.append((n["invite_at"] or "", classify_ask(n["invite_note"]), n["invite_note"], "invite note"))
        for m in msgs.get(pid, []):
            if m["direction"] == "OUT":
                kind = classify_ask(m["content"])
                if kind:
                    asks.append((m["sent_at"] or "", kind, m["content"], "message"))
        if not asks:
            continue
        asks.sort(key=lambda a: a[0])
        ms = msgs.get(pid, [])
        last_at, kind, text, via = asks[-1]
        if any(a[1] == "referral" for a in asks):
            kind = "referral"
        answered = any(m["direction"] == "IN" and (m["sent_at"] or "") > last_at for m in ms)
        replied_ever = any(m["direction"] == "IN" for m in ms)
        f_at, f_kind, f_text, f_via = asks[0]
        before = [m for m in ms if (m["sent_at"] or "") < f_at]
        after = [m for m in ms if (m["sent_at"] or "") > f_at]
        first_in_after = next((m for m in after if m["direction"] == "IN"), None)
        out_before_reply = [m for m in after if m["direction"] == "OUT" and
                            (first_in_after is None or (m["sent_at"] or "") < (first_in_after["sent_at"] or ""))]
        days = None
        if first_in_after and _dt(f_at) and _dt(first_in_after["sent_at"]):
            days = max(0.0, (_dt(first_in_after["sent_at"]) - _dt(f_at)).total_seconds() / 86400)
        records.append({
            "person_id": pid, "kind": kind, "last_ask_at": last_at or None, "answered": int(answered),
            "replied_ever": int(replied_ever), "asks_total": len(asks), "snippet": " ".join(text.split())[:400],
            "via": via, "first_ask_at": f_at or None, "first_kind": f_kind, "first_via": f_via,
            "first_words": len(f_text.split()), "warm_before": int(any(m["direction"] == "IN" for m in before)),
            "cold_open": int(not before), "followed_up": int(bool(out_before_reply)),
            "reply_after_first": int(first_in_after is not None), "days_to_reply": days,
            "template_key": _template_key(f_text, firsts.get(pid, "")), "personalized": int(bool(PERSONAL.search(f_text))),
        })
        stats["people_asked"] += 1
        stats["answered" if answered else "unanswered"] += 1
    sizes: dict[str, int] = {}
    for r in records:
        sizes[r["template_key"]] = sizes.get(r["template_key"], 0) + 1
    cols = list(records[0].keys()) + ["template_size"] if records else []
    for r in records:
        r["template_size"] = sizes[r["template_key"]]
        con.execute(f"INSERT INTO asks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [r[c] for c in cols])
    return stats


def ask_phrase(row: dict) -> str | None:
    """One short sentence for result cards."""
    if not row.get("ask_kind"):
        return None
    what = "a referral" if row["ask_kind"] == "referral" else "guidance"
    when = ""
    if row.get("last_ask_at"):
        try:
            when = " in " + datetime.fromisoformat(row["last_ask_at"]).strftime("%b %Y")
        except ValueError:
            pass
    if row["ask_answered"]:
        return f"You asked for {what}{when}. They replied."
    return f"You asked for {what}{when}. No reply."
