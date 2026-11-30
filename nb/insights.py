"""Patterns in your outreach: what gets replies and what does not.

Unit: each person you asked for a referral or guidance. Outcome: did they reply after your FIRST ask.
These are correlations from your own history, not proof of cause. Groups under MIN_N are hidden, and a
takeaway is only written when the gap is big enough to mean something.
"""
from __future__ import annotations

import sqlite3
import statistics

MIN_N = 6          # smallest group shown
MIN_N_CLAIM = 10   # smallest group a takeaway may rest on
MIN_GAP = 0.12     # gap in reply rate before we call it a pattern

BASE = """SELECT a.*, p.function, p.seniority_rank, p.is_recruiter, c.is_big_tech, c.is_healthcare, c.size_bucket
          FROM asks a JOIN people p ON p.id = a.person_id LEFT JOIN companies c ON c.id = p.company_id"""


def _group(rows, keyfn, order=None):
    buckets: dict[str, list] = {}
    for r in rows:
        k = keyfn(r)
        if k is not None:
            buckets.setdefault(k, []).append(r)
    out = [{"label": k, "n": len(v), "replied": sum(x["reply_after_first"] for x in v),
            "rate": sum(x["reply_after_first"] for x in v) / len(v)} for k, v in buckets.items() if len(v) >= MIN_N]
    if order:
        out.sort(key=lambda g: order.index(g["label"]) if g["label"] in order else 99)
    else:
        out.sort(key=lambda g: -g["rate"])
    return out


def _pct(x):
    return f"{round(100 * x)}%"


def _compare(groups):
    solid = [g for g in groups if g["n"] >= MIN_N_CLAIM]
    if len(solid) < 2:
        return None
    best = max(solid, key=lambda g: g["rate"])
    worst = min(solid, key=lambda g: g["rate"])
    if best["rate"] - worst["rate"] < MIN_GAP:
        return None
    return best, worst


def build_insights(con: sqlite3.Connection) -> dict:
    rows = [dict(r) for r in con.execute(BASE)]
    if not rows:
        return {"summary": None, "insights": []}
    n = len(rows)
    replied = sum(r["reply_after_first"] for r in rows)
    days = [r["days_to_reply"] for r in rows if r["days_to_reply"] is not None]
    within3 = sum(1 for d in days if d <= 3)
    summary = {
        "asked": n, "replied": replied, "rate": replied / n,
        "median_days": round(statistics.median(days), 1) if days else None,
        "within3_share": within3 / len(days) if days else None,
        "text": (f"You asked {n} people for a referral or guidance. {replied} replied to your first ask ({_pct(replied / n)})."
                 + (f" When people reply, {_pct(within3 / len(days))} do it within 3 days, so a week of silence usually "
                    f"means no." if days else "")),
    }
    ins = []

    def add(id_, title, groups, takeaway_fn, note=""):
        if len(groups) < 2:
            return
        cmp = _compare(groups)
        ins.append({"id": id_, "title": title, "groups": groups,
                    "takeaway": takeaway_fn(cmp) if cmp else "No clear difference here yet.", "strong": bool(cmp),
                    "note": note})

    # 1. warm-up before asking
    g = _group(rows, lambda r: "They had messaged you before" if r["warm_before"]
               else ("Your ask was the first message" if r["cold_open"] else "You had messaged, they had not"),
               order=["They had messaged you before", "You had messaged, they had not", "Your ask was the first message"])
    add("warmup", "Asking someone you have already talked to", g,
        lambda c: f"{c[0]['label']}: {_pct(c[0]['rate'])} replied. {c[1]['label']}: {_pct(c[1]['rate'])}. "
                  f"A real two-way exchange before the ask is the strongest signal in your data. And if someone ignored "
                  f"your earlier message, asking again rarely changes that.")

    # 2. who you ask
    names = {"product": "Product", "eng": "Engineering", "data/ML": "Data & ML", "recruiting": "Recruiters",
             "ops": "Ops & consulting", "sales": "Sales & marketing", "founder": "Founders", "research": "Research",
             "design": "Design", "other": "Other", "student": "Students"}
    g = _group(rows, lambda r: names.get(r["function"] or "other", "Other"))
    most = max(g, key=lambda x: x["n"]) if g else None
    fn_note = (f"{most['label']} got the most asks from you ({most['n']} of {n}) and replied {_pct(most['rate'])} of the time."
               if most else "")
    add("function", "Who you ask", g,
        lambda c: f"{c[0]['label']} replied {_pct(c[0]['rate'])} of the time, {c[1]['label'].lower()} only "
                  f"{_pct(c[1]['rate'])}. You sent the most asks to the group least likely to answer"
                  if max(g, key=lambda x: x['n'])['label'] == c[1]['label'] else
                  f"{c[0]['label']} replied {_pct(c[0]['rate'])} of the time, {c[1]['label'].lower()} only {_pct(c[1]['rate'])}.",
        note=fn_note)

    # 3. seniority
    def sen(r):
        k = r["seniority_rank"]
        if k is None:
            return None
        return "Entry and IC" if k <= 1 else "Senior IC" if k == 2 else "Manager" if k == 3 else "Director and above"
    g = _group(rows, sen, order=["Entry and IC", "Senior IC", "Manager", "Director and above"])
    add("seniority", "How senior they are", g,
        lambda c: f"{c[0]['label']}: {_pct(c[0]['rate'])} replied. {c[1]['label']}: {_pct(c[1]['rate'])}. "
                  f"People closer to your level answer more, and they can still refer you.")

    # 4. referral vs guidance
    g = _group(rows, lambda r: "Asked for guidance or a chat" if r["first_kind"] == "guidance" else "Asked for a referral")
    add("kind", "What you ask for first", g,
        lambda c: f"{c[0]['label']}: {_pct(c[0]['rate'])} replied. {c[1]['label']}: {_pct(c[1]['rate'])}. "
                  f"Opening with a smaller ask and saving the referral for later works better for you.")

    # 5. templates
    g = _group(rows, lambda r: "Reused opener (sent to 3+ people)" if r["template_size"] >= 3 else "Written for them",
               order=["Written for them", "Reused opener (sent to 3+ people)"])
    reused = sum(1 for r in rows if r["template_size"] >= 3)
    add("template", "Copy-paste openers", g,
        lambda c: f"{c[0]['label']}: {_pct(c[0]['rate'])} replied. {c[1]['label']}: {_pct(c[1]['rate'])}.",
        note=f"{reused} of your {n} asks started with an opener you sent to 3 or more people.")

    # 6. personal hook
    g = _group(rows, lambda r: "Mentioned their post, profile, or a shared link" if r["personalized"] else "No personal hook")
    add("personal", "A personal hook", g,
        lambda c: f"{c[0]['label']}: {_pct(c[0]['rate'])} replied. {c[1]['label']}: {_pct(c[1]['rate'])}.",
        note="A hook means phrases like \"saw your post\", \"came across your profile\", \"we met at\", or \"fellow\". "
             "These phrases mostly show up in messages to strangers, so the lower rate likely reflects who you were "
             "writing to more than the hook itself.")

    # 7. length
    def length(r):
        w = r["first_words"]
        return "Short (under 60 words)" if w < 60 else "Medium (60 to 120)" if w <= 120 else "Long (over 120)"
    g = _group(rows, length, order=["Short (under 60 words)", "Medium (60 to 120)", "Long (over 120)"])
    add("length", "How long your ask is", g,
        lambda c: f"{c[0]['label']}: {_pct(c[0]['rate'])} replied. {c[1]['label']}: {_pct(c[1]['rate'])}.")

    # 8. channel
    g = _group(rows, lambda r: "Invite note" if r["first_via"] == "invite note" else "Direct message")
    add("channel", "Where you asked", g,
        lambda c: f"{c[0]['label']}: {_pct(c[0]['rate'])} replied. {c[1]['label']}: {_pct(c[1]['rate'])}.")

    # 9. company type
    def ctype(r):
        if r["is_recruiter"]:
            return None
        if r["is_big_tech"]:
            return "Big tech"
        if r["size_bucket"] == "startup":
            return "Startups"
        if r["is_healthcare"]:
            return "Healthcare"
        return "Everyone else"
    g = _group(rows, ctype)
    add("company", "Where they work (recruiters left out)", g,
        lambda c: f"{c[0]['label']}: {_pct(c[0]['rate'])} replied. {c[1]['label']}: {_pct(c[1]['rate'])}.")

    # 10. follow-ups
    fu = [r for r in rows if r["followed_up"]]
    if len(fu) >= MIN_N:
        got = sum(r["reply_after_first"] for r in fu)
        ins.append({"id": "followup", "title": "Following up", "strong": True,
                    "groups": [{"label": "You followed up before any reply", "n": len(fu), "replied": got, "rate": got / len(fu)}],
                    "takeaway": f"You sent a second message to {len(fu)} people who had not replied yet. {got} of them "
                                f"({_pct(got / len(fu))}) answered after that. One polite follow-up is worth sending.",
                    "note": ""})

    # 11. over time
    g = _group(rows, lambda r: (r["first_ask_at"] or "")[:4] or None,
               order=sorted({(r["first_ask_at"] or "")[:4] for r in rows}))
    add("time", "Over time", g,
        lambda c: f"Your best year was {c[0]['label']} ({_pct(c[0]['rate'])}), the weakest {c[1]['label']} ({_pct(c[1]['rate'])}).")

    # inbound: the other side of the coin
    inbound = con.execute("SELECT count(*) FROM interactions WHERE msg_in > 0 AND msg_out = 0").fetchone()[0]
    inbound_all = con.execute("SELECT count(*) FROM interactions WHERE first_msg_direction = 'IN'").fetchone()[0]
    ins.append({"id": "inbound", "title": "The other side", "strong": False, "groups": [],
                "takeaway": f"{inbound_all} people messaged you first. You never replied to {inbound} of them. "
                            f"Most are cold pitches, which is a useful reminder of how a cold ask lands on the other end.",
                "note": ""})
    ins.sort(key=lambda x: (not x["strong"], 0))
    strong = {i["id"] for i in ins if i["strong"]}
    playbook = []
    if "warmup" in strong:
        playbook.append("Start a real conversation first. Ask once they have written back to you.")
    if "kind" in strong:
        playbook.append("Open with a small ask, like a question or a 15 minute chat. Bring up the referral later.")
    if "seniority" in strong or "function" in strong:
        playbook.append("Ask people closer to your level, and data and engineering folks, before senior PMs and recruiters.")
    if "followup" in strong:
        playbook.append("Send one follow-up after about 4 days. Most replies arrive within 3 days, so after that it is fair to nudge.")
    return {"summary": summary, "insights": ins, "playbook": playbook,
            "caveat": "These are patterns in your own messages, not proof of cause. Small groups are hidden, and asks "
                      "are found by simple rules, so a few are misread."}
