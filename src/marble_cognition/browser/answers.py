"""Turn the person's typed answer to an ASK into an action for this case only (or None: stay quiet)."""
from __future__ import annotations

import re
from datetime import date, timedelta

from ..models import PURCHASE, Action, CaseFacts, Proposal

QUEUES = ("Purchasing", "Vendor review", "Budget review")
_KEYWORDS = {"purchasing": "Purchasing", "vendor": "Vendor review", "budget": "Budget review"}
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"


def nice_date(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def parse_date(text: str, today: date) -> date | None:
    """ISO, '14 Dec', 'Dec 14', 'monday' (next one after today), 'tomorrow'."""
    low = text.lower()
    try:
        if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", low):
            return date(*map(int, m.groups()))
        if m := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}\b", low):
            return date(today.year, _MONTHS.index(m.group(2)) + 1, int(m.group(1)))
        if m := re.search(rf"\b{_MON}\s+(\d{{1,2}})\b", low):
            return date(today.year, _MONTHS.index(m.group(1)) + 1, int(m.group(2)))
    except ValueError:
        return None
    if "tomorrow" in low:
        return today + timedelta(days=1)
    if m := re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday)?\b", low):
        ahead = (_DAYS.index(m.group(1)) - today.weekday()) % 7 or 7
        return today + timedelta(days=ahead)
    return None


def answer_to_action(text: str, facts: CaseFacts, proposal: Proposal | None = None) -> Action | None:
    low = " ".join(text.lower().split())
    if facts.workflow_id == PURCHASE:
        named = [q for q in QUEUES if q.lower() in low] or list({q for k, q in _KEYWORDS.items() if k in low})
        if len(named) == 1:
            return Action("route", {"queue": named[0]}, f"Route {facts.case_id} to {named[0]}")
        return None
    today = date.fromisoformat(facts.today)
    if "remind" in low:
        body = None
        if proposal and proposal.action and proposal.action.kind == "draft_reminder":
            body = proposal.action.params.get("body")
        name = facts.fields.get("name", "there")
        body = body or (f"Hello {name}, a friendly reminder that invoice {facts.case_id} is overdue. "
                        "Could you let us know when we can expect payment? Thank you.")
        return Action("draft_reminder", {"body": body}, f"Draft a reminder to {name}")
    if (d := parse_date(low, today)) is not None:
        return Action("schedule_follow_up", {"date": d.isoformat()}, f"Schedule follow-up for {nice_date(d)}")
    return None
