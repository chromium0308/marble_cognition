"""Personal rules (docs/LEARN_THE_RULE.md 5.8 #2).

Two kinds of `PersonalRule`:
  * kind "learned": learned from the person's own demos (learned.py) and checked by verify.py. This is what every seeded
    profile and every live profile uses.
  * kind "vague_week_monday" / "no_exact_date_reminder": E2's two hand-written rules, kept ONLY as the oracle the learned
    rules are tested against (tests/test_profile_learned.py). No profile stores them any more.

Layering (profile/layers.py): pinned safety (the base decider's stops: disputes, bank details, ... are never touched) ->
the person's own rules -> the team default (the base decider's proposal). A personal rule only ever swaps one *action*
for another on a case the base decider was already confident enough to act on; it can never turn a question into an action.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

from ..dates import find_dates, fmt_short
from ..decider import reminder_body
from ..models import INVOICE, Action, CaseFacts, Proposal, TrackerState
from .learned import apply_learned, monday_after

PERSONAL_CONFIDENCE = 0.9
WEEK_PHRASE = re.compile(r"\b(?:end of (?:the |this |next )?week|next week|this week|week or so)\b", re.I)


@dataclass(frozen=True)
class PersonalRule:
    id: str  # stable, e.g. "vague_week_follow_up"; keys the Forget button
    kind: str  # "learned" or one of the legacy hand-written KINDS
    say: str  # shown in "What you know about me"
    source: str  # the (synthetic) demonstration it came from, e.g. "INV-311"
    feature: str = ""  # learned: the reply feature the rule fires on (learned.FEATURES)
    action_kind: str = ""  # learned: the action the person took
    date_rule: str = ""  # learned follow-up: how the date is derived (learned.date_by_rule)
    sources: tuple[str, ...] = ()  # learned: every demo that backs it

    def to_json(self) -> dict:
        d = {"id": self.id, "kind": self.kind, "say": self.say, "source": self.source}
        if self.kind == "learned":
            d.update(feature=self.feature, action_kind=self.action_kind, date_rule=self.date_rule,
                     sources=list(self.sources))
        return d

    @classmethod
    def from_json(cls, r: dict) -> "PersonalRule":
        return cls(str(r["id"]), str(r["kind"]), str(r.get("say", "")), str(r.get("source", "")), str(r.get("feature", "")),
                   str(r.get("action_kind", "")), str(r.get("date_rule", "")), tuple(str(x) for x in r.get("sources", [])))


def _today(facts: CaseFacts) -> date | None:
    try:
        return date.fromisoformat(facts.today)
    except ValueError:
        return None


def _vague_week(rule: PersonalRule, facts: CaseFacts) -> Proposal | None:
    reply = " ".join(str((facts.fields or {}).get("reply") or "").split())
    today = _today(facts)
    m = WEEK_PHRASE.search(reply)
    if not m or today is None:
        return None
    dates = find_dates(reply, today)
    if any(d.explicit for d in dates):  # an exact date is named: not a vague week
        return None
    # the week's last day: what the reply resolves to ("end of next week"), else this/next Friday
    week_end = max((d.date for d in dates), default=None)
    if week_end is None:
        week_end = today + timedelta(days=(4 - today.weekday()) % 7 + (7 if "next" in m.group(0).lower() else 0))
    when = monday_after(week_end)
    why = (f'Your rule (from {rule.source}), not the team default: a vague week ("{m.group(0)}") gets a follow-up '
           f"on the Monday after, {fmt_short(when)}.")
    return Proposal(Action("schedule_follow_up", {"date": when.isoformat()}, f"Schedule follow-up for {fmt_short(when)}"),
                    PERSONAL_CONFIDENCE, why, (f'reply: "{m.group(0)}"', f"your rule from {rule.source}"),
                    rule_id=f"personal:{rule.id}")


def _no_exact_date(rule: PersonalRule, facts: CaseFacts) -> Proposal | None:
    f = facts.fields or {}
    reply = " ".join(str(f.get("reply") or "").split())
    today = _today(facts)
    if not reply or today is None or any(d.explicit for d in find_dates(reply, today)):
        return None
    inv_id, name = str(f.get("id") or facts.case_id), str(f.get("name") or "the customer")
    why = f"Your rule (from {rule.source}), not the team default: no exact date in the reply means a reminder."
    return Proposal(Action("draft_reminder", {"body": reminder_body(inv_id, name)}, f"Draft reminder to {name}"),
                    PERSONAL_CONFIDENCE, why, (f'reply: "{reply}"', f"your rule from {rule.source}"),
                    rule_id=f"personal:{rule.id}")


KINDS: dict[str, Callable[[PersonalRule, CaseFacts], Proposal | None]] = {
    "learned": lambda rule, facts: apply_learned(rule, facts),
    "vague_week_monday": _vague_week,
    "no_exact_date_reminder": _no_exact_date,
}


def apply_personal_rules(rules: list[PersonalRule], facts: CaseFacts, base: Proposal) -> Proposal:
    """The base proposal, or the first matching personal rule's override. Only acts on invoice cases where the base is
    already a clean reminder / follow-up (no open question): pinned stops stay stops."""
    if facts.workflow_id != INVOICE or base.action is None or base.question or base.waiting:
        return base
    if base.action.kind not in ("draft_reminder", "schedule_follow_up"):
        return base
    for rule in rules:
        fn = KINDS.get(rule.kind)
        if fn and (p := fn(rule, facts)) is not None:
            return p
    return base


class PersonalDecider:
    """Decider wrapper: base decider (team rules + pinned stops), then the current person's rules and habits on top
    (profile/layers.py). `get_rules` / `get_habits` are read on every call, so switching person or pressing Forget takes
    effect immediately."""

    def __init__(self, base, get_rules: Callable[[], list[PersonalRule]], get_habits: Callable[[], list] | None = None) -> None:
        self.base, self.get_rules, self.get_habits = base, get_rules, get_habits or (lambda: [])
        self.team_defaults: dict[str, Proposal] = {}  # case id -> what the team layer proposed last (habit outcomes need it)

    @property
    def rules(self):  # the runtime's deterministic fallback keeps the personal layer too
        return PersonalDecider(getattr(self.base, "rules", None) or self.base, self.get_rules, self.get_habits)

    def propose(self, facts: CaseFacts, state: TrackerState | None = None) -> Proposal:
        from .layers import layer_propose
        layered = layer_propose(self.base.propose(facts, state), facts, self.get_rules(), self.get_habits())
        self.team_defaults[facts.case_id] = layered.team
        return layered.proposal
