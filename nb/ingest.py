"""Parse a LinkedIn export into data/network.db. Idempotent and re-runnable.

  python -m nb.ingest            ingest the newest export (snapshots from every export found)
  python -m nb.ingest --diff     same, then print people whose company or title changed
  python -m nb.ingest --export PATH

The raw export is opened read-only. Nothing is ever written into it.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from .config import export_date, fill_me_from_export, find_exports, load_settings, save_settings
from .db import connect, set_meta
from .enrich.companies import INDUSTRIES, enrich_company_names, get_company_info
from .enrich.title_rules import SENIORITY_RANK, classify_title
from .asks import build_asks
from .normalize import (norm_key, norm_url, parse_connected_on, parse_msg_date, parse_short_date,
                        strip_html)

csv.field_size_limit(sys.maxsize)


def read_csv(path: Path, skip_until: str | None = None) -> list[dict]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8-sig")  # read-only access
    if skip_until:
        lines = text.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.startswith(skip_until):
                text = "".join(lines[i:])
                break
    return list(csv.DictReader(io.StringIO(text)))


def read_connections(export: Path) -> list[dict]:
    rows = read_csv(export / "Connections.csv", skip_until="First Name,")
    out = []
    for r in rows:
        url = norm_url(r.get("URL"))
        if not url:
            continue
        out.append({
            "url": url,
            "first": (r.get("First Name") or "").strip(),
            "last": (r.get("Last Name") or "").strip(),
            "email": (r.get("Email Address") or "").strip() or None,
            "company_raw": (r.get("Company") or "").strip(),
            "position_raw": (r.get("Position") or "").strip(),
            "connected_on": parse_connected_on(r.get("Connected On", "")),
        })
    return out


# ---------------------------------------------------------------- companies

def build_companies(con: sqlite3.Connection, raw_names: list[str]) -> dict[str, int]:
    """Upsert companies keyed by canonical name and map every raw string to a company id."""
    counts = Counter(n for n in raw_names if n)
    by_canonical: dict[str, dict] = {}
    raw_to_canonical: dict[str, str] = {}
    for raw, _ in counts.most_common():
        info = get_company_info(con, raw)
        if not info:
            continue
        canon = info["canonical_name"]
        raw_to_canonical[norm_key(raw)] = canon
        entry = by_canonical.setdefault(canon, {**info, "raw_names": []})
        entry["raw_names"].append(raw)
    now = datetime.now().isoformat(timespec="seconds")
    ids: dict[str, int] = {}
    for canon, e in by_canonical.items():
        con.execute("""
            INSERT INTO companies(canonical_name, raw_names, parent, industry, sub_industry, is_healthcare, is_ai,
                                  is_big_tech, size_bucket, source, enriched_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(canonical_name) DO UPDATE SET raw_names=excluded.raw_names, parent=excluded.parent,
              industry=excluded.industry, sub_industry=excluded.sub_industry, is_healthcare=excluded.is_healthcare,
              is_ai=excluded.is_ai, is_big_tech=excluded.is_big_tech, size_bucket=excluded.size_bucket,
              source=excluded.source, enriched_at=excluded.enriched_at""",
                    (canon, json.dumps(sorted(set(e["raw_names"]))), e.get("parent"), e["industry"],
                     e.get("sub_industry", ""), int(e["is_healthcare"]), int(e["is_ai"]), int(e.get("is_big_tech", False)),
                     e["size_bucket"], e.get("source"), now))
    for row in con.execute("SELECT id, canonical_name FROM companies"):
        ids[row["canonical_name"]] = row["id"]
    con.execute("DELETE FROM company_aliases")
    for raw_key, canon in raw_to_canonical.items():
        con.execute("INSERT OR REPLACE INTO company_aliases(raw_key, company_id) VALUES (?, ?)", (raw_key, ids[canon]))
    # Also alias canonical names and parents to themselves so planner lookups work on either.
    for canon, cid in ids.items():
        con.execute("INSERT OR IGNORE INTO company_aliases(raw_key, company_id) VALUES (?, ?)", (norm_key(canon), cid))
    return {norm_key(r): ids[c] for r, c in raw_to_canonical.items()}


# ---------------------------------------------------------------- people

def shared_background(settings: dict, company: dict | None, position: str) -> str | None:
    """Your schools and employers come from settings.json, which is filled from your own export."""
    me = settings["me"]
    names = {company["canonical_name"], company.get("parent"), company.get("raw_name")} if company else set()
    names = {norm_key(n) for n in names if n}
    low = (position or "").lower()
    for school in me.get("schools") or []:
        if norm_key(school) in names or (len(school) > 4 and school.lower() in low):
            return "School: " + school
    for past in me.get("past_employers") or []:
        if norm_key(past) in names:
            return "Past employer: " + past
    employer = me.get("current_employer") or ""
    if employer and norm_key(employer) in names:
        return "Colleague at " + employer
    return None


def upsert_people(con, settings, connections, alias_ids, export_day: date) -> dict[str, int]:
    me_url = norm_url(settings["me"].get("url"))
    companies = {r["id"]: dict(r) for r in con.execute("SELECT * FROM companies")}
    claude_titles = {r["raw_key"]: json.loads(r["data"]) for r in
                     con.execute("SELECT raw_key, data FROM title_cache WHERE source = 'claude'")}
    for c in connections:
        if c["url"] == me_url:
            continue
        cid = alias_ids.get(norm_key(c["company_raw"]))
        company = companies.get(cid)
        t = claude_titles.get(norm_key(c["position_raw"])) or classify_title(c["position_raw"])
        source = "claude" if norm_key(c["position_raw"]) in claude_titles else "rules"
        seniority = t.get("seniority") if c["position_raw"] else None
        employer = norm_key(settings["me"].get("current_employer"))
        is_colleague = bool(employer and company and employer in {norm_key(company["canonical_name"]),
                                                                   norm_key(company.get("parent"))})
        full = f"{c['first']} {c['last']}".strip()
        con.execute("""
            INSERT INTO people(url, first, last, full_name, email, company_raw, position_raw, connected_on, company_id,
                               function, seniority, seniority_rank, is_recruiter, is_hiring_manager_likely, is_colleague,
                               shared_background, title_source, last_seen_export)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(url) DO UPDATE SET first=excluded.first, last=excluded.last, full_name=excluded.full_name,
              email=excluded.email, company_raw=excluded.company_raw, position_raw=excluded.position_raw,
              connected_on=excluded.connected_on, company_id=excluded.company_id, function=excluded.function,
              seniority=excluded.seniority, seniority_rank=excluded.seniority_rank, is_recruiter=excluded.is_recruiter,
              is_hiring_manager_likely=excluded.is_hiring_manager_likely, is_colleague=excluded.is_colleague,
              shared_background=excluded.shared_background, title_source=excluded.title_source,
              last_seen_export=excluded.last_seen_export""",
                    (c["url"], c["first"], c["last"], full, c["email"], c["company_raw"], c["position_raw"],
                     c["connected_on"].isoformat() if c["connected_on"] else None, cid,
                     t["function"], seniority, SENIORITY_RANK.get(seniority) if seniority else None,
                     int(t["is_recruiter"]), int(t["is_hiring_manager_likely"]), int(is_colleague),
                     shared_background(settings, company, c["position_raw"]), source, export_day.isoformat()))
    return {r["url"]: r["id"] for r in con.execute("SELECT id, url FROM people")}


# ---------------------------------------------------------------- messages

def ingest_messages(con, export: Path, me_url: str, people: dict[str, int]) -> dict:
    rows = read_csv(export / "messages.csv")
    stats = Counter()
    convs: dict[str, dict] = {}
    kept = []
    for r in rows:
        stats["raw"] += 1
        folder = (r.get("FOLDER") or "").strip().upper()
        title = (r.get("CONVERSATION TITLE") or "").strip()
        sender = norm_url(r.get("SENDER PROFILE URL"))
        sender_name = (r.get("FROM") or "").strip()
        if folder == "SPAM" or title == "Sponsored Conversation" or sender_name == "LinkedIn Member" or not sender:
            stats["dropped_spam_or_sponsored"] += 1
            continue
        if (r.get("IS MESSAGE DRAFT") or "").strip().lower() == "yes":
            stats["dropped_draft"] += 1
            continue
        recips = [norm_url(u) for u in (r.get("RECIPIENT PROFILE URLS") or "").split(",") if u.strip()]
        sent = parse_msg_date(r.get("DATE", ""))
        cid = r["CONVERSATION ID"]
        conv = convs.setdefault(cid, {"title": title, "participants": set(), "msgs": 0})
        conv["participants"].update(u for u in [sender, *recips] if u and u != me_url)
        conv["msgs"] += 1
        kept.append({"cid": cid, "sender": sender, "recips": recips, "sent": sent, "folder": folder,
                     "content": strip_html(r.get("CONTENT") or "")})

    con.execute("DELETE FROM messages")
    con.execute("DELETE FROM conversations")
    per_person = defaultdict(lambda: {"out": 0, "in": 0, "threads": set(), "group_threads": set(),
                                      "first": None, "first_dir": None, "last": None, "last_dir": None,
                                      "two_way_threads": set(), "dirs": defaultdict(set)})
    for conv in convs.values():
        conv["is_group"] = len(conv["participants"]) > 1
    by_conv = defaultdict(list)
    for m in kept:
        by_conv[m["cid"]].append(m)
    for cid, msgs in by_conv.items():
        conv = convs[cid]
        msgs.sort(key=lambda m: m["sent"] or datetime.min)
        is_group = conv["is_group"]
        dts = [m["sent"] for m in msgs if m["sent"]]
        con.execute("INSERT INTO conversations VALUES (?,?,?,?,?,?,?)",
                    (cid, conv["title"], int(is_group), json.dumps(sorted(conv["participants"])), len(msgs),
                     min(dts).isoformat() if dts else None, max(dts).isoformat() if dts else None))
        for m in msgs:
            direction = "OUT" if m["sender"] == me_url else "IN"
            if is_group:
                pid = people.get(m["sender"]) if direction == "IN" else None
            else:
                other = next(iter(conv["participants"]), None)
                pid = people.get(other)
            if not is_group and pid is None:
                stats["dropped_non_connection"] += 1
                continue
            con.execute("INSERT INTO messages(conversation_id, person_id, direction, sent_at, content, folder, is_group)"
                        " VALUES (?,?,?,?,?,?,?)",
                        (cid, pid, direction, m["sent"].isoformat() if m["sent"] else None, m["content"], m["folder"],
                         int(is_group)))
            stats["kept_group" if is_group else "kept_1to1"] += 1
            if is_group or pid is None:
                continue
            p = per_person[pid]
            p["threads"].add(cid)
            p["out" if direction == "OUT" else "in"] += 1
            p["dirs"][cid].add(direction)
            if m["sent"]:
                if p["first"] is None or m["sent"] < p["first"]:
                    p["first"], p["first_dir"] = m["sent"], direction
                if p["last"] is None or m["sent"] >= p["last"]:
                    p["last"], p["last_dir"] = m["sent"], direction
        if is_group:
            for u in conv["participants"]:
                if u in people:
                    per_person[people[u]]["group_threads"].add(cid)
    stats["conversations"] = len(by_conv)
    return {"per_person": per_person, "stats": dict(stats)}


# ---------------------------------------------------------------- interactions

def build_interactions(con, export: Path, me_url: str, people: dict[str, int], per_person: dict) -> dict:
    invites = {}
    for r in read_csv(export / "Invitations.csv"):
        direction = (r.get("Direction") or "").strip().upper()
        other = norm_url(r.get("inviterProfileUrl") if direction == "INCOMING" else r.get("inviteeProfileUrl"))
        pid = people.get(other)
        if not pid:
            continue
        when = parse_short_date(r.get("Sent At", ""))
        prev = invites.get(pid)
        if prev is None or (when and prev["at"] and when > prev["at"]):
            invites[pid] = {"direction": direction, "note": (r.get("Message") or "").strip() or None, "at": when}
    endorsements = defaultdict(list)
    for r in read_csv(export / "Endorsement_Received_Info.csv"):
        pid = people.get(norm_url(r.get("Endorser Public Url")))
        if pid:
            endorsements[pid].append((r.get("Skill Name") or "").strip())

    con.execute("DELETE FROM interactions")
    for pid in set(per_person) | set(invites) | set(endorsements):
        p = per_person.get(pid)
        inv = invites.get(pid, {})
        two_way = bool(p and any(d == {"IN", "OUT"} for d in p["dirs"].values()))
        they_initiated = bool((p and p["first_dir"] == "IN") or inv.get("direction") == "INCOMING")
        con.execute("""INSERT INTO interactions(person_id, msg_total, msg_out, msg_in, two_way, first_msg_at, last_msg_at,
                         last_msg_direction, first_msg_direction, threads, group_threads, they_initiated,
                         invite_direction, invite_note, invite_at, endorsed_me, endorsement_skills)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (pid, (p["out"] + p["in"]) if p else 0, p["out"] if p else 0, p["in"] if p else 0, int(two_way),
                     p["first"].isoformat() if p and p["first"] else None,
                     p["last"].isoformat() if p and p["last"] else None,
                     p["last_dir"] if p else None, p["first_dir"] if p else None, len(p["threads"]) if p else 0,
                     len(p["group_threads"]) if p else 0, int(they_initiated), inv.get("direction"), inv.get("note"),
                     inv["at"].isoformat() if inv.get("at") else None, int(pid in endorsements),
                     json.dumps(sorted(set(endorsements.get(pid, []))))))
    return {"invites_matched": len(invites), "endorsers": len(endorsements)}


# ---------------------------------------------------------------- jobs, comments, fts

def ingest_jobs(con, export: Path) -> list[str]:
    con.execute("DELETE FROM job_targets")
    names = []
    for source, fname, date_col in (("saved", "Jobs/Saved Jobs.csv", "Saved Date"),
                                    ("applied", "Jobs/Job Applications.csv", "Application Date")):
        for r in read_csv(export / fname):
            company = (r.get("Company Name") or "").strip()
            when = parse_short_date(r.get(date_col, ""))
            con.execute("INSERT INTO job_targets(source, saved_at, company_raw, title, url) VALUES (?,?,?,?,?)",
                        (source, when.isoformat() if when else None, company, (r.get("Job Title") or "").strip(),
                         (r.get("Job Url") or "").strip()))
            names.append(company)
    return names


CONGRATS_RX = re.compile(r"\b(?:congrat\w*|congo|happy birthday|well done|welcome)\s*,?\s*([A-Z][a-z]{2,})", re.I)


def ingest_comment_hints(con, export: Path) -> int:
    """Comments have no author field. 'Congrats <Name>' is only a weak guess, never treated as fact."""
    con.execute("DELETE FROM comment_hints")
    first_names = defaultdict(list)
    for r in con.execute("SELECT id, first FROM people"):
        if r["first"]:
            first_names[r["first"].split()[0].lower()].append(r["id"])
    n = 0
    for r in read_csv(export / "Comments.csv"):
        msg = (r.get("Message") or "").strip()
        m = CONGRATS_RX.search(msg)
        if not m:
            continue
        name = m.group(1)
        ids = first_names.get(name.lower(), [])
        if not ids or len(ids) > 3:
            continue
        con.execute("INSERT INTO comment_hints(commented_at, link, message, guessed_name, person_ids) VALUES (?,?,?,?,?)",
                    (r.get("Date"), r.get("Link"), msg[:300], name, json.dumps(ids)))
        n += 1
    return n


def rebuild_fts(con) -> None:
    con.execute("DELETE FROM people_fts")
    rows = con.execute("""SELECT p.id, p.full_name, p.company_raw, p.position_raw, p.function, p.seniority, p.is_recruiter,
                                 p.is_colleague, c.canonical_name, c.parent, c.industry, c.sub_industry, c.is_healthcare,
                                 c.is_ai, c.is_big_tech, c.size_bucket
                          FROM people p LEFT JOIN companies c ON c.id = p.company_id""").fetchall()
    for r in rows:
        tags = [r["function"] or "", r["seniority"] or ""]
        if r["industry"]:
            tags += [INDUSTRIES.get(r["industry"], ""), r["sub_industry"] or "", r["size_bucket"] or ""]
        if r["is_healthcare"]:
            tags.append("healthcare health")
        if r["is_ai"]:
            tags.append("ai artificial intelligence")
        if r["is_big_tech"]:
            tags.append("big tech")
        if r["is_recruiter"]:
            tags.append("recruiter recruiting")
        company = " ".join(x for x in [r["company_raw"], r["canonical_name"], r["parent"]] if x)
        con.execute("INSERT INTO people_fts(rowid, full_name, company, position, tags) VALUES (?,?,?,?,?)",
                    (r["id"], r["full_name"] or "", company, r["position_raw"] or "", " ".join(tags)))


# ---------------------------------------------------------------- snapshots and diff

def record_snapshot(con, export_day: date, connections: list[dict], path: Path) -> None:
    con.execute("DELETE FROM snapshots WHERE export_date = ?", (export_day.isoformat(),))
    con.executemany("INSERT OR REPLACE INTO snapshots(url, export_date, company_raw, position_raw) VALUES (?,?,?,?)",
                    [(c["url"], export_day.isoformat(), c["company_raw"], c["position_raw"]) for c in connections])
    con.execute("INSERT OR REPLACE INTO exports(export_date, path, ingested_at, connections) VALUES (?,?,?,?)",
                (export_day.isoformat(), str(path), datetime.now().isoformat(timespec="seconds"), len(connections)))


def job_changes(con) -> dict:
    """People whose company or title differs between the two most recent snapshots."""
    dates = [r["export_date"] for r in con.execute("SELECT DISTINCT export_date FROM snapshots ORDER BY export_date DESC LIMIT 2")]
    if len(dates) < 2:
        return {"current": dates[0] if dates else None, "previous": None, "changes": []}
    cur, prev = dates
    rows = con.execute("""
        SELECT p.id, p.full_name, p.url, a.company_raw AS new_company, a.position_raw AS new_position,
               b.company_raw AS old_company, b.position_raw AS old_position
        FROM snapshots a JOIN snapshots b ON a.url = b.url AND b.export_date = ?
        JOIN people p ON p.url = a.url
        WHERE a.export_date = ? AND (a.company_raw != b.company_raw OR a.position_raw != b.position_raw)
          AND (a.company_raw != '' OR a.position_raw != '')  -- newer exports may leave these blank
    """, (prev, cur)).fetchall()
    changes = []
    for r in rows:
        kind = "new company" if norm_key(r["new_company"]) != norm_key(r["old_company"]) else "new title"
        changes.append({**dict(r), "kind": kind})
    return {"current": cur, "previous": prev, "changes": changes}


# ---------------------------------------------------------------- main

def missing_company_fields(connections: list[dict]) -> bool:
    """Exports made after Dec 20, 2026 reportedly leave out Company and Position. True if they are all blank."""
    return bool(connections) and not any(c["company_raw"] or c["position_raw"] for c in connections)


def run(export_path: Path | None = None, use_llm: bool = False, verbose: bool = True) -> dict:
    if export_path:
        export_path = export_path.resolve()
        d = export_date(export_path)
        exports = [(d, export_path)]
        latest_day, latest = d, export_path
    else:
        exports = find_exports()
        if not exports:
            raise SystemExit("No LinkedIn export found. Put the zip LinkedIn emailed you (or its unzipped folder) "
                             "in the exports/ folder and run again.")
        latest_day, latest = exports[-1]
    settings = load_settings()
    if fill_me_from_export(settings, latest):
        save_settings(settings)
    me_url = norm_url(settings["me"].get("url"))

    con = connect()
    with con:
        for d, p in exports:  # snapshots from every export, so --diff has history
            record_snapshot(con, d, [c for c in read_connections(p) if c["url"] != me_url], p)
        connections = [c for c in read_connections(latest) if c["url"] != me_url]
        job_names = ingest_jobs(con, latest)
        enrich_counts = enrich_company_names(con, [c["company_raw"] for c in connections] + job_names, use_llm=use_llm)
        alias_ids = build_companies(con, [c["company_raw"] for c in connections] + job_names)
        for row in con.execute("SELECT id, company_raw FROM job_targets").fetchall():
            con.execute("UPDATE job_targets SET company_id = ? WHERE id = ?", (alias_ids.get(norm_key(row["company_raw"])), row["id"]))
        people = upsert_people(con, settings, connections, alias_ids, latest_day)
        msg = ingest_messages(con, latest, me_url, people)
        inter = build_interactions(con, latest, me_url, people, msg["per_person"])
        hints = ingest_comment_hints(con, latest)
        asks = build_asks(con)
        rebuild_fts(con)
        set_meta(con, "latest_export_date", latest_day.isoformat())
        set_meta(con, "latest_export_path", str(latest))
        set_meta(con, "missing_company_fields", int(missing_company_fields(connections)))
        set_meta(con, "ingested_at", datetime.now().isoformat(timespec="seconds"))
    summary = {
        "export": str(latest), "export_date": latest_day.isoformat(), "connections": len(connections),
        "company_enrichment": enrich_counts, "messages": msg["stats"], "interactions": inter, "comment_hints": hints, "asks": asks,
        "people_with_threads": con.execute("SELECT count(*) FROM interactions WHERE threads > 0").fetchone()[0],
        "two_way": con.execute("SELECT count(*) FROM interactions WHERE two_way = 1").fetchone()[0],
        "colleagues": con.execute("SELECT count(*) FROM people WHERE is_colleague = 1").fetchone()[0],
    }
    if verbose:
        print(json.dumps(summary, indent=2))
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", type=Path, help="path to an export folder (default: newest one in exports/)")
    ap.add_argument("--diff", action="store_true", help="print job changes vs the previous export")
    ap.add_argument("--llm", action="store_true", help="enrich unknown companies with Claude (names only)")
    args = ap.parse_args()
    run(args.export, use_llm=args.llm)
    if args.diff:
        con = connect()
        d = job_changes(con)
        if not d["previous"]:
            print("Only one export so far. Drop a newer export into exports/ and run again.")
        else:
            print(f"Changes between {d['previous']} and {d['current']}: {len(d['changes'])}")
            for c in d["changes"]:
                print(f"  {c['full_name']}: {c['old_position']} @ {c['old_company']}  ->  {c['new_position']} @ {c['new_company']}")


if __name__ == "__main__":
    main()
