"""Turn the person's typed answer to an ASK into an action for this case only (or None: ask again / stay quiet).

Every reading of the answer is an "interpretation": a queue name, "remind", or a date. Negated ones ("not purchasing",
"don't remind") are dropped. An unusable date (past, weekend, ambiguous) makes the whole answer unusable. Exactly one
surviving interpretation becomes the action; none or several -> None, so we never guess.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from ..dates import WEEKDAYS, find_dates, fmt_short
from ..learn.features_expense import QUEUES as EXPENSE_QUEUES
from ..models import PURCHASE, Action, CaseFacts, Proposal
from ..traces import EXPENSE

QUEUES = {"purchasing": "Purchasing", "vendor": "Vendor review", "budget": "Budget review"}
# Expense answers: the whole answer must be exactly one queue name, as typed. No words, no questions, no guessing.
_EXPENSE_QUEUES = {q.lower(): q for q in EXPENSE_QUEUES}
_NEG = re.compile(r"\b(?:not|no|never|don't|dont|do not|won't|wont|without|instead of|rather than|skip)\b|n't\b")
_CLAUSE = re.compile(r"[,.;:!?]|\bbut\b|\band\b|\bthen\b")


_YES = {"yes", "y", "yep", "yeah", "ok", "okay", "sure", "do it", "go ahead", "yes please", "please do", "confirm"}


def is_confirmation(text: str) -> bool:
    """A bare "yes" to a question about one concrete action (the Ask rung). Anything longer goes through the parser."""
    return " ".join(text.lower().replace("!", "").replace(".", "").split()) in _YES


def _negated(text: str, start: int) -> bool:
    """A negation in the same clause, within three words before position `start`."""
    before = text[:start]
    cut = max((m.end() for m in _CLAUSE.finditer(before)), default=0)
    words = before[cut:].split()[-3:]
    return bool(_NEG.search(" ".join(words)))


_WEEKDAY = re.compile(r"\b(?:" + "|".join(sorted(WEEKDAYS, key=len, reverse=True)) + r")\b")


def _answer_date(m, today: date) -> date:
    """A bare weekday in an answer ("monday") said on that weekday means the next one, not today.

    The person is answering "when should we follow up?": following up today is never what "monday" means on a Monday.
    "this monday" keeps today (they said so explicitly).
    """
    phrase = m.phrase.lower()
    if m.date == today and not m.explicit and _WEEKDAY.search(phrase) and not phrase.startswith("this"):
        return today + timedelta(days=7)
    return m.date


def _hits(text: str, word: str) -> list[int]:
    return [m.start() for m in re.finditer(rf"\b{word}", text)]


def answer_to_action(text: str, facts: CaseFacts, proposal: Proposal | None = None) -> Action | None:
    low = " ".join(text.lower().replace("’", "'").split())
    if facts.workflow_id == EXPENSE:
        queue = _EXPENSE_QUEUES.get(low.rstrip("."))
        return Action("route", {"queue": queue}, f"Route {facts.case_id} to {queue}") if queue else None
    if facts.workflow_id == PURCHASE:
        queues = {q for k, q in QUEUES.items() for i in _hits(low, k) if not _negated(low, i)}
        if len(queues) != 1:
            return None
        (queue,) = queues
        return Action("route", {"queue": queue}, f"Route {facts.case_id} to {queue}")

    today = date.fromisoformat(facts.today)
    options: list[Action] = []
    if any(not _negated(low, i) for i in _hits(low, "remind")):
        body = proposal.action.params.get("body") if proposal and proposal.action and \
            proposal.action.kind == "draft_reminder" else None
        name = facts.fields.get("name", "there")
        body = body or (f"Hello {name}, a friendly reminder that invoice {facts.case_id} is overdue. "
                        "Could you let us know when we can expect payment? Thank you.")
        options.append(Action("draft_reminder", {"body": body}, f"Draft a reminder to {name}"))
    dates: set[date] = set()
    for m in find_dates(low, today):
        if _negated(low, m.start):
            continue
        d = _answer_date(m, today)
        if m.issues or d < today or d.weekday() >= 5:
            return None  # they named a date we can't use: ask again rather than pick something else
        dates.add(d)
    options += [Action("schedule_follow_up", {"date": d.isoformat()}, f"Schedule follow-up for {fmt_short(d)}")
                for d in sorted(dates)]
    return options[0] if len(options) == 1 else None
