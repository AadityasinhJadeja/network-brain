"""Normalization helpers: URLs, names, dates, text."""
from __future__ import annotations

import html
import re
from datetime import date, datetime


def norm_url(url: str | None) -> str:
    """lowercase, strip trailing slash, strip www., force https://"""
    if not url:
        return ""
    u = url.strip().lower()
    u = re.sub(r"^[a-z]+://", "", u)
    if u.startswith("www."):
        u = u[4:]
    u = u.split("?")[0].split("#")[0].rstrip("/")
    return "https://" + u if u else ""


def norm_key(name: str | None) -> str:
    """Key for exact-ish company or title matching."""
    if not name:
        return ""
    s = name.strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def parse_connected_on(s: str) -> date | None:
    s = (s or "").strip()
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def parse_msg_date(s: str) -> datetime | None:
    s = (s or "").strip().replace(" UTC", "")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def parse_short_date(s: str) -> datetime | None:
    """Formats like '11/19/26, 5:11 PM' (Invitations, Saved Jobs)."""
    s = (s or "").strip()
    for fmt in ("%m/%d/%y, %I:%M %p", "%m/%d/%Y, %I:%M %p", "%m/%d/%y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


_TAG_RE = re.compile(r"<[^>]+>")


def strip_html(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"<br\s*/?>|</p>", "\n", s, flags=re.I)
    s = _TAG_RE.sub("", s)
    s = html.unescape(s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()
