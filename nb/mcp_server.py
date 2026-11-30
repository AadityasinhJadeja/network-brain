"""Local MCP server so Claude can query the network directly (stdio transport, no network listener).

Tools: search_network, who_do_i_know_at, person_context, job_match.

Privacy: tool results go to whichever Claude client calls them. Results contain names, titles, companies and
interaction counts. Thread summaries (message content) are only included when
settings.json -> privacy.mcp_include_thread_summary is true. It is false by default.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .config import load_settings
from .db import connect
from .jobs import job_match as _job_match
from .people import person_detail, thread_summary, get_person_row
from .search.engine import search

server = MCPServer(
    name="network-brain",
    instructions=("Search the user's LinkedIn network. Every result includes a warmth score (0 to 100) with the reasons, "
                  "and data is as of the export date shown. Titles can be stale. Never send messages; drafts only."),
)
_con = None


def con():
    global _con
    if _con is None:
        _con = connect()
    return _con


def _slim(p: dict) -> dict:
    return {"name": p["name"], "title": p["title"], "company": p["company"], "url": p["url"], "warmth": p["warmth"],
            "why": p["line"], "match_reasons": p["relevance_reasons"],
            "warmth_breakdown": [f"{c['label']} +{c['points']}" for c in p["warmth_components"]]}


@server.tool()
def search_network(query: str, limit: int = 15) -> dict:
    """Search the user's network in plain English, e.g. 'recruiters at big tech' or 'healthcare PMs I have talked to'.
    Returns ranked people with the parsed filters and the reasons for each rank."""
    r = search(con(), query, limit=max(1, min(limit, 50)))
    return {"understood_as": [f"{c['label']}: {c['value']}" for c in r["chips"]], "total_matches": r["total"],
            "as_of": r["as_of"], "notes": r["notes"] + r["warnings"], "people": [_slim(p) for p in r["results"]]}


@server.tool()
def who_do_i_know_at(company: str, function: str | None = None, limit: int = 20) -> dict:
    """Everyone the user knows at a company (subsidiaries included), warmest first. Optional function filter:
    product, eng, data/ML, design, recruiting, sales, ops, research, founder."""
    q = f"people at {company}" + (f" in {function}" if function else "")
    from .search.plan import Plan
    plan = Plan(company=[company], function=[function] if function and function != "recruiting" else [],
                is_recruiter=True if function == "recruiting" else None, include_colleagues=True)
    r = search(con(), q, plan=plan, limit=max(1, min(limit, 50)))
    return {"company": company, "total": r["total"], "as_of": r["as_of"], "notes": r["warnings"],
            "people": [_slim(p) for p in r["results"]]}


@server.tool()
def person_context(url: str) -> dict:
    """Title, company, warmth breakdown and interaction history for one person, by LinkedIn profile URL."""
    d = person_detail(con(), url=url, include_messages=False)
    if not d:
        return {"error": "No connection with that profile URL."}
    out = {k: d[k] for k in ("name", "title", "company", "connected_on", "function", "seniority", "shared_background",
                             "warmth", "line", "endorsement_skills", "as_of")}
    out["warmth_breakdown"] = [f"{c['label']} +{c['points']}" + (f" ({c['detail']})" if c["detail"] else "")
                               for c in d["warmth_components"]]
    out["interactions"] = d["interactions"]
    if load_settings()["privacy"].get("mcp_include_thread_summary"):
        out["thread_summary"] = thread_summary(con(), get_person_row(con(), d["id"]))
    else:
        out["thread_summary"] = ("Not shared. Message content stays local by default. Set "
                                 "privacy.mcp_include_thread_summary to true in settings.json to include it.")
    return out


@server.tool()
def job_match(job_text: str) -> dict:
    """Paste a job description. Returns warm doors, right people who are cold, and bridges."""
    r = _job_match(con(), job_text=job_text)
    return {"job": r["job"], "notes": r["notes"], "counts": r.get("counts"),
            "warm_doors": [_slim(p) for p in r["tiers"]["warm"][:10]],
            "right_people_cold": [_slim(p) for p in r["tiers"]["cold"][:10]],
            "bridges": [_slim(p) for p in r["tiers"]["bridges"][:10]]}


def main():
    server.run("stdio")


if __name__ == "__main__":
    main()
