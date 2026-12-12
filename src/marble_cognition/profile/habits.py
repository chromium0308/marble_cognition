"""Habits (docs/LEARN_THE_RULE.md 5.8 #5). Pure: no I/O, no clock.

Things a person does the same way that are not branch decisions, mined from the outcomes of their *completed* cases:

  * `followup_shift`: how many business days later (or earlier) than the team default they usually put a follow-up
    ("Sam gives customers one extra day").
  * `reminder_signoff`: how they close a reminder ("Best,\\nAlex"), read off the drafts they saved.

A habit needs MIN_CASES (3) consistent cases and no counter-example among the last WINDOW (5) outcomes of its kind.
Habits fill in action *params* (a date, a body). They never pick a branch: that stays with the rules.
Each habit shows up in "what you know about me" and can be forgotten (which drops the outcomes it came from).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

from ..dates import fmt_short, is_holiday
from ..models import Action, Proposal

MIN_CASES = 3
WINDOW = 5
KEEP = 20  # outcomes kept per kind

DEFAULT_SIGNOFF = "Kind regards,\nAccounts"  # the neutral template's closing (decider.reminder_body); cold-start default


@dataclass(frozen=True)
class Outcome:
    """What happened on one completed, verified case: the team-default action and the action the person ended with
    (accepted as offered, or edited). Synthetic in the seeded profiles."""
    case_id: str
    kind: str  # draft_reminder | schedule_follow_up
    default: str  # the default date (ISO) / the default closing
    final: str  # the date / closing they ended with

    def to_json(self) -> dict:
        return {"case_id": self.case_id, "kind": self.kind, "default": self.default, "final": self.final}

    @classmethod
    def from_json(cls, d: dict) -> "Outcome":
        return cls(str(d["case_id"]), str(d["kind"]), str(d.get("default", "")), str(d.get("final", "")))


@dataclass(frozen=True)
class Habit:
    id: str  # followup_shift | reminder_signoff
    value: str  # "1" (business days) | "Best,\nAlex"
    cases: tuple[str, ...]  # the outcomes that back it

    @property
    def text(self) -> str:
        if self.id == "followup_shift":
            n = int(self.value)
            return (f"You usually put follow-ups {abs(n)} business day{'s' if abs(n) != 1 else ''} "
                    f"{'later' if n > 0 else 'earlier'} than the default")
        return f"You close reminders with {self.value.replace(chr(10), ' ')!r}"


def business_days_between(a: date, b: date) -> int:
    """Signed count of business days from a to b (a itself not counted); 0 when equal."""
    step, n, d = (1 if b >= a else -1), 0, a
    while d != b:
        d += timedelta(days=step)
        if d.weekday() < 5 and not is_holiday(d):
            n += step
    return n


def add_business_days(d: date, n: int) -> date:
    step, left = (1 if n >= 0 else -1), abs(n)
    while left:
        d += timedelta(days=step)
        if d.weekday() < 5 and not is_holiday(d):
            left -= 1
    return d


def _value(o: Outcome) -> str:
    if o.kind == "schedule_follow_up":
        try:
            return str(business_days_between(date.fromisoformat(o.default), date.fromisoformat(o.final)))
        except ValueError:
            return ""
    return o.final


def _mine(outcomes: list[Outcome], kind: str, hid: str) -> Habit | None:
    ours = [o for o in outcomes if o.kind == kind][-KEEP:]
    vals = [_value(o) for o in ours]
    if not vals or "" in vals[-WINDOW:]:
        return None
    last = vals[-1]
    backing = [o.case_id for o, v in zip(ours, vals) if v == last]
    if len(backing) < MIN_CASES or any(v != last for v in vals[-WINDOW:]):
        return None
    if (kind == "schedule_follow_up" and last == "0") or (kind == "draft_reminder" and last == DEFAULT_SIGNOFF):
        return None  # "the default" isn't a habit worth listing
    return Habit(hid, last, tuple(backing))


def mine_habits(outcomes: list[Outcome]) -> list[Habit]:
    return [h for h in (_mine(outcomes, "schedule_follow_up", "followup_shift"),
                        _mine(outcomes, "draft_reminder", "reminder_signoff")) if h]


def habit_kind(habit_id: str) -> str:
    return "schedule_follow_up" if habit_id == "followup_shift" else "draft_reminder"


def forget_habit(outcomes: list[Outcome], habit_id: str) -> list[Outcome]:
    """The outcomes without the ones that make up this habit's kind: the habit is gone and has to be re-earned."""
    kind = habit_kind(habit_id)
    return [o for o in outcomes if o.kind != kind]


def _blocks(body: str) -> list[str]:
    return [b.strip() for b in body.replace("\r\n", "\n").split("\n\n") if b.strip()]


def sign_off_of(body: str) -> str | None:
    """The closing block of a reminder ("Kind regards,\\nAccounts"), if it looks like one (1-3 short lines, after a body)."""
    blocks = _blocks(body or "")
    if len(blocks) < 2:
        return None
    last = blocks[-1]
    return last if len(last.splitlines()) <= 3 and len(last) <= 60 else None


def outcome_of(case_id: str, action: Action | None, team_default: Action | None = None) -> Outcome | None:
    """The Outcome a *completed, verified* case teaches: the team default and what the person ended with (accepted as
    offered, or checked out / edited). None when the action teaches nothing (not a habit kind, no sign-off, no default)."""
    if action is None:
        return None
    if action.kind == "draft_reminder":
        s = sign_off_of(action.params.get("body", ""))
        return Outcome(case_id, "draft_reminder", DEFAULT_SIGNOFF, s) if s else None
    if action.kind == "schedule_follow_up" and action.params.get("date") and team_default is not None \
            and team_default.kind == "schedule_follow_up" and team_default.params.get("date"):
        return Outcome(case_id, "schedule_follow_up", team_default.params["date"], action.params["date"])
    return None


def habit_note(habits: list[Habit] | None, proposal: Proposal) -> str | None:
    """Which habit filled this (already layered) proposal, as one line for a card or a branch commit."""
    used = {e.rsplit(": ", 1)[-1] for e in proposal.evidence if e.startswith("your habit (")}
    notes = []
    for h in habits or []:
        if h.id not in used:
            continue
        if h.id == "reminder_signoff":
            notes.append(f"habit: you close reminders with \"{h.value.replace(chr(10), ' / ')}\"")
        else:
            n = int(h.value)
            notes.append(f"habit: you put follow-ups {abs(n)} business day{'s' if abs(n) != 1 else ''} {'later' if n > 0 else 'earlier'}")
    return "; ".join(notes) or None


def _swap_signoff(body: str, signoff: str) -> str:
    head, sep, _ = body.rpartition("\n\n")
    return f"{head}{sep}{signoff}" if sep else body


def apply_habits(habits: list[Habit], proposal: Proposal) -> tuple[Proposal, tuple[str, ...]]:
    """Fill the proposal's params from the person's habits. Never changes the branch/action kind, never touches a stop."""
    a, used = proposal.action, []
    if a is None or proposal.question or proposal.waiting:
        return proposal, ()
    for h in habits:
        if h.id == "followup_shift" and a.kind == "schedule_follow_up" and a.params.get("date"):
            when = add_business_days(date.fromisoformat(a.params["date"]), int(h.value))
            a = Action(a.kind, {**a.params, "date": when.isoformat()}, f"Schedule follow-up for {fmt_short(when)}")
        elif h.id == "reminder_signoff" and a.kind == "draft_reminder" and a.params.get("body"):
            a = Action(a.kind, {**a.params, "body": _swap_signoff(a.params["body"], h.value)}, a.label)
        else:
            continue
        used.append(h.id)
        proposal = replace(proposal, action=a, rationale=f"{proposal.rationale} Your habit: {h.text.lower()}.",
                           evidence=proposal.evidence + (f"your habit ({len(h.cases)} cases): {h.id}",))
    return proposal, tuple(used)
