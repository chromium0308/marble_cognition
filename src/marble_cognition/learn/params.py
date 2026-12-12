"""Cold-start defaults for the parameters a rule leaves open (brief 2b: "next business day" and "neutral template").

A rule picks the action kind (and the closed params such as the queue). What a reminder says and which day the follow-up
falls on are filled in here, from perception (``dates.py``). Later these become the person's own habits (brief 5.8).
"""
from __future__ import annotations

from datetime import date

from ..dates import find_dates, fmt_short, next_business_day
from ..models import INVOICE, Action, CaseFacts, Proposal


def reminder_body(inv_id: str, name: str) -> str:
    """The neutral reminder text (cold-start default)."""
    return (
        f"Hello {name},\n\n"
        f"Thank you for your reply about invoice {inv_id}. Could you let us know the date you expect payment to be "
        f"made, so we can update our records?\n\n"
        f"If payment has already been sent, please ignore this note.\n\n"
        f"Kind regards,\nAccounts"
    )


def _abstain(p: Proposal, rationale: str, question: str) -> Proposal:
    return Proposal(None, round(min(p.confidence, 0.3), 2), rationale, p.evidence, question=question, rule_id=p.rule_id)


def fill(p: Proposal, facts: CaseFacts) -> Proposal:
    """The proposal with its open params filled in; untouched when there is nothing to fill."""
    a = p.action
    if a is None or facts.workflow_id != INVOICE:
        return p
    f = facts.fields or {}
    inv_id, name = str(f.get("id") or facts.case_id or "this invoice"), str(f.get("name") or "the customer")
    if a.kind == "draft_reminder":
        return Proposal(Action(a.kind, {**a.params, "body": reminder_body(inv_id, name)}, f"Draft reminder to {name}"),
                        p.confidence, p.rationale, p.evidence, p.question, p.rule_id, p.waiting)
    if a.kind == "schedule_follow_up":
        try:
            today = date.fromisoformat(facts.today)
        except ValueError:
            return _abstain(p, "The desk date can't be read, so the follow-up day can't be worked out.",
                            "What is today's date on the desk?")
        reply = " ".join(str(f.get("reply") or "").split())
        dates = find_dates(reply, today)
        if not dates:
            return _abstain(p, "The reply's date can't be found again, so the follow-up day can't be worked out.",
                            f"Which day should the follow-up for {inv_id} be?")
        latest = max(d.date for d in dates)  # several dates: the latest is the real promise
        pick = next(d for d in dates if d.date == latest)
        follow = next_business_day(latest)
        rationale = (f"Reply promises payment on {fmt_short(latest)}, so follow up the next business day, "
                     f"{fmt_short(follow)}.")
        return Proposal(Action(a.kind, {**a.params, "date": follow.isoformat()}, f"Schedule follow-up for {fmt_short(follow)}"),
                        p.confidence, rationale, p.evidence + (f'reply: "{pick.phrase}"',), p.question, p.rule_id, p.waiting)
    return p
