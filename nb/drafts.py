"""Draft a short note to someone. Draft only: nothing is ever sent, and there is no LinkedIn automation.

Engines, in order:
  1. Claude, only if settings.privacy.allow_claude_for_drafts is true (off by default; the UI warns when on)
  2. Ollama, local model (default when running)
  3. A template written from the interaction facts, with no model at all
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime

from .config import about_me, first_name, load_settings
from .llm import LLMUnavailable, claude_available, claude_text, ollama_available, ollama_generate
from .people import get_person_row, recent_messages

PURPOSES = {
    "reconnect": "reconnect and catch up",
    "referral": "ask for advice or a referral for a role",
    "congrats": "congratulate them on a new role",
    "reply": "reply to a message you never answered",
    "followup": "follow up on an earlier message that got no reply",
    "intro": "introduce yourself for the first time",
}


def style(settings: dict) -> str:
    """System prompt for drafts, built from your own settings (filled from your export)."""
    me = (settings["me"].get("name") or "").strip() or "the user"
    about = about_me(settings)
    return (f"Write as {me}{', ' + about if about else ''}.\n"
            "Warm, specific, short: 3 to 5 sentences, under 90 words. No em dashes. No buzzwords. One clear, easy ask.\n"
            "Return only the message text.")


def _month(s: str | None) -> str:
    try:
        return datetime.fromisoformat(s).strftime("%B %Y") if s else ""
    except ValueError:
        return ""


def _clean(text: str) -> str:
    text = text.replace("\u2014", ", ").replace("\u2013", "-")
    return re.sub(r"\s+,", ",", text).strip()


def template_draft(row: dict, purpose: str, job: dict | None, settings: dict) -> str:
    first = (row["first"] or "there").split()[0]
    company = row["canonical_name"] or row["company_raw"] or "your company"
    last = _month(row["last_msg_at"])
    role = (job or {}).get("title")
    about = about_me(settings)
    my_name = (settings["me"].get("name") or "").strip().split(" ")[0]
    i_am = f"I am {about}" if about else ""
    intro = f"I am {my_name}, {about}." if my_name and about else (f"I am {my_name}." if my_name else "")
    if purpose == "reply":
        return (f"Hi {first}, I am really sorry I never got back to your message from {last or 'a while back'}. "
                f"That one slipped through. I would still love to connect properly. Would a quick chat sometime "
                f"in the next couple of weeks work for you?")
    if purpose == "followup":
        return (f"Hi {first}, following up on my note from {last or 'a while back'}. I know inboxes get busy. "
                + (f"{i_am}, and " if i_am else "I ")
                + f"would really value 15 minutes of your perspective on your work at {company}. "
                  f"Happy to work around your schedule.")
    if purpose == "congrats":
        return (f"Hi {first}, congrats on the new role at {company}! That is a great move. I would love to hear what "
                f"you are working on once you settle in. Coffee chat sometime?")
    if purpose == "referral":
        opener = (f"Hi {first}, hope you are doing well since we last talked in {last}." if row["two_way"] and last
                  else f"Hi {first}, {intro}".strip())
        ask = f"the {role} role" if role else f"roles on your team at {company}"
        return (f"{opener} I am looking at {ask} and it lines up closely with the work I have been "
                f"doing. Would you be open to a 15 minute chat about the team, or pointing me to the right person?")
    if purpose == "intro":
        return (f"Hi {first}, {intro + ' ' if intro else ''}I have been following what {company} is building and "
                f"would love to learn how you think about it. Open to a short chat sometime?")
    days = None
    if row["last_msg_at"]:
        try:
            days = (datetime.now() - datetime.fromisoformat(row["last_msg_at"])).days
        except ValueError:
            days = None
    if days is not None and days < 120:
        opener = f"Hi {first}, hope things are going well since we last talked!"
    elif last:
        opener = f"Hi {first}, it has been a while since we talked back in {last}!"
    else:
        opener = f"Hi {first}, it has been a while!"
    return (f"{opener} {i_am + ' now. ' if i_am else ''}I would love to hear what "
            f"you are up to at {company}. Free for a quick catch up in the next few weeks?")


def draft_note(con: sqlite3.Connection, person_id: int, purpose: str = "reconnect", job: dict | None = None,
               extra: str = "") -> dict:
    row = get_person_row(con, person_id)
    if not row:
        raise ValueError("person not found")
    if purpose not in PURPOSES:
        purpose = "reconnect"
    settings = load_settings()
    msgs = recent_messages(con, person_id, limit=12)
    me = first_name(settings)
    thread = "\n".join(f"{me if m['direction'] == 'OUT' else row['first']} ({(m['sent_at'] or '')[:10]}): "
                       f"{' '.join((m['content'] or '').split())[:400]}" for m in msgs if (m["content"] or "").strip())
    facts = (f"Recipient: {row['full_name']}, {row['position_raw']} at {row['company_raw']}.\n"
             f"Goal: {PURPOSES[purpose]}.\n"
             + (f"Role: {job.get('title')} at {job.get('company')}.\n" if job and job.get("title") else "")
             + (f"Extra context from {me}: {extra}\n" if extra else "")
             + (f"Last messages between them (most recent last):\n{thread}\n" if thread else "They have never messaged.\n"))
    warning = None
    if settings["privacy"].get("allow_claude_for_drafts") and claude_available():
        try:
            text = claude_text(style(settings), facts, effort="low", max_tokens=1000)
            return {"draft": _clean(text), "engine": "claude", "purpose": purpose,
                    "warning": "This draft sent your message history with this person to the Claude API."}
        except (LLMUnavailable, Exception) as e:  # noqa: BLE001
            warning = f"Claude draft failed ({type(e).__name__}). Fell back to local options."
    if ollama_available():
        try:
            text = ollama_generate(facts, system=style(settings))
            return {"draft": _clean(text), "engine": "ollama (local)", "purpose": purpose, "warning": warning}
        except LLMUnavailable:
            pass
    return {"draft": template_draft(row, purpose, job, settings), "engine": "template (no model running)", "purpose": purpose,
            "warning": warning or "Ollama is not running, so this is a template. Start Ollama for a draft that uses the thread."}


def suggest_purpose(row: dict) -> str:
    if row["msg_in"] and not row["msg_out"]:
        return "reply"
    if row["two_way"]:
        return "reconnect"
    if row["msg_out"] and not row["msg_in"]:
        return "followup"
    return "intro"
