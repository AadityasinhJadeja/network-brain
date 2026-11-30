"""Company enrichment: canonical name, parent, industry, healthcare / AI / big tech flags, size.

Resolution order for each raw company string (never re-enriched once cached):
  1. company_cache table (anything enriched before)
  2. seed list of well-known companies (seed/companies.txt), so common names work offline
  3. Claude, 50 names per call, strict JSON (only when ANTHROPIC_API_KEY is set)
  4. name heuristics (offline fallback, marked source=rules)

Run: python -m nb.enrich.companies [--llm]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..config import SEED_DIR
from ..normalize import norm_key

INDUSTRIES = {
    "SW": "Software & Internet", "HW": "Hardware & Semiconductors", "HC": "Healthcare & Life Sciences",
    "FIN": "Financial Services", "CONS": "Consulting & IT Services", "EDU": "Education & Research",
    "RET": "Retail & Consumer", "MFG": "Manufacturing & Industrial", "ENE": "Energy & Utilities",
    "AUTO": "Automotive & Mobility", "MED": "Media & Entertainment", "TEL": "Telecommunications",
    "GOV": "Government & Public Sector", "NPO": "Nonprofit & Community", "AERO": "Aerospace & Defense",
    "RE": "Real Estate & Construction", "LOG": "Transportation & Logistics", "STAFF": "Staffing & Recruiting",
    "HOSP": "Hospitality & Travel", "OTH": "Other",
}
SIZES = {"S": "startup", "M": "mid", "L": "large", "X": "unknown", "I": "individual"}
IndustryCode = Literal["SW", "HW", "HC", "FIN", "CONS", "EDU", "RET", "MFG", "ENE", "AUTO", "MED", "TEL", "GOV",
                       "NPO", "AERO", "RE", "LOG", "STAFF", "HOSP", "OTH"]
SizeBucket = Literal["startup", "mid", "large", "unknown", "individual"]


class CompanyInfo(BaseModel):
    raw_name: str
    canonical_name: str
    parent: str | None = None
    industry: IndustryCode
    sub_industry: str = ""
    is_healthcare: bool
    is_ai: bool
    is_big_tech: bool = False
    size_bucket: SizeBucket


class CompanyBatch(BaseModel):
    companies: list[CompanyInfo] = Field(default_factory=list)


def load_seed_kb() -> dict[str, dict]:
    kb: dict[str, dict] = {}
    for path in sorted(SEED_DIR.glob("*.txt")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            # The raw name may itself contain '|', so split from the right: six fixed fields follow it.
            parts = line.rsplit("|", 6)
            if len(parts) != 7:
                raise ValueError(f"Bad KB line in {path.name}: {line}")
            raw, canonical, parent, ind, sub, flags, size = parts
            if ind not in INDUSTRIES or size not in SIZES:
                raise ValueError(f"Bad code in {path.name}: {line}")
            kb[norm_key(raw)] = {
                "raw_name": raw, "canonical_name": canonical or raw, "parent": parent or None,
                "industry": ind, "sub_industry": sub,
                "is_healthcare": "h" in flags, "is_ai": "a" in flags, "is_big_tech": "b" in flags,
                "size_bucket": SIZES[size],
            }
    return kb


# ---------------------------------------------------------------- offline heuristics
_RULES: list[tuple[str, str, str]] = [
    (r"universit|college|institute of technology|school of|\biit\b|academy|polytechnic|vidyalaya", "EDU", ""),
    (r"hospital|health|medical|medic|clinic|pharma|bio|therapeut|life ?science|diagnost|care\b|surgery|dental", "HC", "h"),
    (r"\bbank\b|capital|financ|insurance|invest|fintech|payments?|credit|securities|asset management|wealth", "FIN", ""),
    (r"consult|services|solutions|infotech|technolab|softech|soft ?tech|infosys|it services|systems pvt", "CONS", ""),
    (r"\bai\b|\.ai$|artificial intelligence|machine learning|intelligence", "SW", "a"),
    (r"software|technolog|tech\b|labs?\b|digital|cloud|data|cyber|app\b|apps\b|web", "SW", ""),
    (r"energy|power|solar|electric|utility|oil|gas\b|petroleum", "ENE", ""),
    (r"motor|auto|vehicle|cars?\b|mobility", "AUTO", ""),
    (r"engineering|industries|manufactur|steel|chemical|machines|equipment|tools", "MFG", ""),
    (r"semiconductor|electronics|silicon|chip|devices", "HW", ""),
    (r"recruit|staffing|talent|placement", "STAFF", ""),
    (r"foundation|nonprofit|society|association|club|chapter|council", "NPO", ""),
    (r"city of|county|department of|ministry|government|municipal|authority", "GOV", ""),
    (r"media|studio|entertainment|films?|productions|games", "MED", ""),
    (r"construction|realty|real estate|infra|builders|properties|homes", "RE", ""),
    (r"logistics|transport|airlines?|shipping|freight", "LOG", ""),
]


def company_rules(raw: str) -> dict:
    low = raw.lower()
    canonical = re.sub(r"\s*\((?:[^)]*)\)\s*$", "", raw).strip()
    canonical = re.sub(r"(?:,|\s)+(pvt|private|ltd|limited|llc|llp|inc|corp|corporation|co)\b\.?", "", canonical,
                       flags=re.I).strip(" ,.-") or raw
    industry, flags = "OTH", ""
    for pattern, ind, fl in _RULES:
        if re.search(pattern, low):
            industry, flags = ind, fl
            break
    is_ai = bool(re.search(r"\bai\b|\.ai\b|artificial intelligence|machine learning", low))
    size = "startup" if re.search(r"stealth|startup|\(yc|labs?\b|\.ai\b", low) else "unknown"
    if re.search(r"self[- ]employed|freelanc|independent", low):
        canonical, industry, size = "Self-employed", "OTH", "individual"
    return {"raw_name": raw, "canonical_name": canonical, "parent": None, "industry": industry,
            "sub_industry": "", "is_healthcare": "h" in flags, "is_ai": is_ai or "a" in flags,
            "is_big_tech": False, "size_bucket": size}


# ---------------------------------------------------------------- Claude
SYSTEM = """You classify company names from a LinkedIn connections export. You only see the company name.
Return one entry per input name, with raw_name copied exactly.
- canonical_name: the common name of the company, merging spelling and suffix variants ("Microsoft Corp" -> "Microsoft",
  "Tata Consultancy Services (TCS)" -> "Tata Consultancy Services"). Keep distinct business units distinct
  (for example "Amazon Web Services" stays separate from "Amazon") and record the owner in parent.
- parent: owning company if this is a subsidiary or division, else null.
- industry: one code: SW software/internet, HW hardware/semiconductors, HC healthcare/life sciences, FIN financial,
  CONS consulting/IT services, EDU education/research, RET retail/consumer, MFG manufacturing/industrial,
  ENE energy/utilities, AUTO automotive/mobility, MED media/entertainment, TEL telecom, GOV government,
  NPO nonprofit/community, AERO aerospace/defense, RE real estate/construction, LOG transport/logistics,
  STAFF staffing/recruiting, HOSP hospitality/travel, OTH other or unknown.
- is_healthcare: true if the company's core business is healthcare, pharma, biotech, medtech, health insurance, or health IT.
- is_ai: true only if AI is the company's core product or identity, or it is a leading AI lab or AI chip company.
- is_big_tech: true only for Google, Alphabet units, Amazon and AWS, Microsoft and LinkedIn, Apple, Meta and its apps,
  NVIDIA, Netflix, Oracle, Uber, ByteDance and TikTok.
- size_bucket: startup (early stage, under about 200 people), mid, large (over about 10,000), individual
  (self-employed or freelance), or unknown. Use unknown rather than guessing for obscure names."""


def claude_enrich(names: list[str]) -> list[dict]:
    from ..llm import claude_parse

    out: list[dict] = []
    for i in range(0, len(names), 50):
        batch = names[i:i + 50]
        result = claude_parse(SYSTEM, "Classify these company names:\n" + "\n".join(f"- {n}" for n in batch),
                              CompanyBatch)
        by_raw = {c.raw_name: c for c in result.companies}
        for n in batch:
            c = by_raw.get(n)
            out.append(c.model_dump() if c else {**company_rules(n), "_missing": True})
    return out


# ---------------------------------------------------------------- pipeline

def enrich_company_names(con: sqlite3.Connection, names: list[str], use_llm: bool = False) -> dict[str, int]:
    """Fill company_cache for any raw name not already cached. Returns counts by source."""
    cached = {r["raw_key"] for r in con.execute("SELECT raw_key FROM company_cache")}
    kb = load_seed_kb()
    todo_llm: list[str] = []
    counts = {"cached": 0, "seed-kb": 0, "claude": 0, "rules": 0}
    now = datetime.now().isoformat(timespec="seconds")
    seen: set[str] = set()
    for raw in names:
        key = norm_key(raw)
        if not key or key in seen:
            continue
        seen.add(key)
        if key in cached:
            counts["cached"] += 1
            continue
        if key in kb:
            _put(con, key, raw, kb[key], "seed-kb", now)
            counts["seed-kb"] += 1
        elif use_llm:
            todo_llm.append(raw)
        else:
            _put(con, key, raw, company_rules(raw), "rules", now)
            counts["rules"] += 1
    if todo_llm:
        for record in claude_enrich(todo_llm):
            src = "rules" if record.pop("_missing", False) else "claude"
            _put(con, norm_key(record["raw_name"]), record["raw_name"], record, src, now)
            counts[src] += 1
    con.commit()
    return counts


def _put(con, key, raw, data, source, now):
    con.execute("INSERT OR REPLACE INTO company_cache(raw_key, raw_name, data, source, created_at) VALUES (?,?,?,?,?)",
                (key, raw, json.dumps(data), source, now))


def get_company_info(con: sqlite3.Connection, raw: str) -> dict | None:
    row = con.execute("SELECT data, source FROM company_cache WHERE raw_key = ?", (norm_key(raw),)).fetchone()
    if not row:
        return None
    d = json.loads(row["data"])
    d["source"] = row["source"]
    return d


if __name__ == "__main__":
    from ..db import connect

    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="use Claude for names not in the seed KB")
    args = ap.parse_args()
    con = connect()
    names = [r["company_raw"] for r in con.execute("SELECT DISTINCT company_raw FROM people WHERE company_raw != ''")]
    print(enrich_company_names(con, names, use_llm=args.llm))
