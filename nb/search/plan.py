"""The typed query plan. Every query, from the LLM or the rule planner, becomes one of these.
Validation is strict: unknown enum values raise, so a bad parse fails closed instead of silently widening results.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..enrich.companies import INDUSTRIES

FunctionName = Literal["product", "eng", "data/ML", "design", "recruiting", "sales", "ops", "research", "founder",
                       "student", "other", "leadership"]
SeniorityName = Literal["intern", "IC", "senior IC", "manager", "director", "VP+", "founder/C-level"]
IndustryCode = Literal["SW", "HW", "HC", "FIN", "CONS", "EDU", "RET", "MFG", "ENE", "AUTO", "MED", "TEL", "GOV",
                       "NPO", "AERO", "RE", "LOG", "STAFF", "HOSP", "OTH"]
SizeBucket = Literal["startup", "mid", "large", "individual", "unknown"]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: list[str] = Field(default_factory=list, description="Company names as the user wrote them")
    industry: list[IndustryCode] = Field(default_factory=list)
    is_healthcare: bool | None = None
    is_ai: bool | None = None
    big_tech: bool | None = None
    size: list[SizeBucket] = Field(default_factory=list)
    function: list[FunctionName] = Field(default_factory=list,
                                         description="'leadership' means director and above in any function")
    seniority_min: SeniorityName | None = None
    seniority_max: SeniorityName | None = None
    is_recruiter: bool | None = None
    is_hiring_manager: bool | None = None
    has_talked: bool | None = Field(None, description="true = two-way message thread exists, false = no messages at all")
    awaiting_reply: bool | None = Field(None, description="they messaged, the user never replied")
    they_initiated: bool | None = None
    asked_for_help: bool | None = Field(None, description="the user asked them for a referral or guidance")
    ask_kind: Literal["referral", "guidance"] | None = None
    ask_answered: bool | None = Field(None, description="false = the user's most recent ask got no reply")
    endorsed_me: bool | None = None
    shared_background: bool | None = None
    connected_after: date | None = None
    connected_before: date | None = None
    last_msg_after: date | None = None
    last_msg_before: date | None = None
    include_colleagues: bool | None = Field(None, description="None means default: hidden in job mode, shown otherwise")
    keywords: list[str] = Field(default_factory=list, description="Soft boosts matched against titles")
    free_text: str | None = Field(None, description="Hard full-text filter over name, company, title, tags")
    intent: Literal["browse", "job", "reconnect"] = "browse"
    sort: Literal["relevance", "warmth", "seniority", "recent"] = "relevance"

    @field_validator("company", "keywords")
    @classmethod
    def _clean_list(cls, v: list[str]) -> list[str]:
        out = []
        for x in v:
            x = x.strip()
            if x and x.lower() not in {o.lower() for o in out}:
                out.append(x)
        return out


FILTER_LABELS = {
    "company": "Company", "industry": "Industry", "is_healthcare": "Healthcare", "is_ai": "AI company",
    "big_tech": "Big tech", "size": "Company size", "function": "Function", "seniority_min": "Seniority at least",
    "seniority_max": "Seniority at most", "is_recruiter": "Recruiters", "is_hiring_manager": "Likely hiring managers",
    "has_talked": "Talked", "awaiting_reply": "Awaiting your reply", "they_initiated": "They reached out first",
    "asked_for_help": "You asked them for help", "ask_kind": "Ask type", "ask_answered": "They replied to your ask",
    "endorsed_me": "Endorsed you", "shared_background": "Shared school or employer",
    "connected_after": "Connected after", "connected_before": "Connected before",
    "last_msg_after": "Last message after", "last_msg_before": "Last message before",
    "include_colleagues": "Colleagues", "keywords": "Title keywords", "free_text": "Text match",
    "intent": "Mode", "sort": "Sort",
}


def chips(plan: Plan) -> list[dict]:
    """Human-readable filter chips. Each has a key the UI sends back to remove it."""
    out = []
    data = plan.model_dump()
    for key, label in FILTER_LABELS.items():
        v = data.get(key)
        if v in (None, [], "") or (key == "intent" and v == "browse") or (key == "sort" and v == "relevance"):
            continue
        if key == "industry":
            text = ", ".join(INDUSTRIES.get(x, x) for x in v)
        elif key == "function":
            text = " or ".join("leadership (director+)" if x == "leadership" else x for x in v)
        elif isinstance(v, list):
            text = " or ".join(str(x) for x in v)
        elif isinstance(v, bool):
            if key == "has_talked":
                text = "two-way thread" if v else "never messaged"
            elif key == "include_colleagues":
                text = "included" if v else "hidden"
            else:
                text = "yes" if v else "no"
        elif isinstance(v, date):
            text = v.strftime("%b %d, %Y")
        else:
            text = str(v)
        out.append({"key": key, "label": label, "value": text})
    return out


def remove_filter(plan: Plan, key: str) -> Plan:
    data = plan.model_dump()
    if key not in data:
        return plan
    if key == "include_colleagues":
        # Removing the "hidden" chip means: show them.
        data[key] = True
        return Plan.model_validate(data)
    default = Plan.model_fields[key].default
    if default is None and Plan.model_fields[key].default_factory is not None:
        default = Plan.model_fields[key].default_factory()
    data[key] = default
    return Plan.model_validate(data)
