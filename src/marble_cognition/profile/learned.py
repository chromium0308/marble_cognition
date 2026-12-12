"""Personal rules LEARNED from a person's own demonstrations (docs/LEARN_THE_RULE.md 2b, 5.8 #2).

A `Demo` is one synthetic case plus the action the person took on it. `learn_personal_rules` looks for a small number of
perceptual features of the reply (is it a vague week? is there no exact date?) under which the person *always* does the
same thing and that thing differs from the team default. Nothing about Alex or Sam is written here: their rules come out
of `data/profiles/<id>/demos.json`.

How a rule is learned (all deterministic, no API call):
  1. Demos on a case the base layer stops on (bank details, dispute, already paid ...) are NOT learned from: a personal
     rule may never unlock a pinned stop. They are returned as rejections (see verify.py, G-user-6).
  2. For each feature F, take the demos where F holds. F is usable if they all taught the same kind of action (and one
     follow-up-date derivation explains all the dates), at least MIN_DEMOS of them, and at least one differs from what the
     team default would have done.
  3. Prefer the widest usable feature; skip a feature whose demos an already-chosen rule covers.

Hand-written here, on purpose: the feature vocabulary (perception, like dates.py) and the two follow-up date derivations
(`monday_after_week`, `offset_days:N`). What the person *does* with them is learned. The confidence of a learned rule is
a cold-start function of how many demos back it (2 demos -> 0.9); calibration against outcomes is L7's job.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable

from ..dates import find_dates, fmt_short, is_holiday, next_business_day
from ..decider import reminder_body
from ..models import INVOICE, Action, CaseFacts, Proposal

MIN_DEMOS = 2
BASE_CONFIDENCE, PER_DEMO, MAX_CONFIDENCE = 0.8, 0.05, 0.95
WEEK_PHRASE = re.compile(r"\b(?:end of (?:the |this |next )?week|next week|this week|week or so)\b", re.I)


# --- demonstrations ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Demo:
    """One synthetic demonstration: the case as the person saw it and the action they took."""
    case_id: str
    name: str
    reply: str
    today: str  # the desk's date (ISO)
    kind: str  # taught action kind: draft_reminder | schedule_follow_up
    date: str = ""  # taught follow-up date (ISO) when kind == schedule_follow_up

    def facts(self) -> CaseFacts:
        return CaseFacts(INVOICE, self.case_id, {"id": self.case_id, "name": self.name, "reply": self.reply}, self.today)

    def to_json(self) -> dict:
        d = {"case_id": self.case_id, "name": self.name, "reply": self.reply, "today": self.today, "kind": self.kind}
        if self.date:
            d["date"] = self.date
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Demo":
        return cls(str(d["case_id"]), str(d.get("name", "")), str(d.get("reply", "")), str(d.get("today", "")),
                   str(d.get("kind", "")), str(d.get("date", "")))


# --- features (perception) --------------------------------------------------------------------------------------------
def _today(facts: CaseFacts) -> date | None:
    try:
        return date.fromisoformat(facts.today)
    except (TypeError, ValueError):
        return None


def _reply(facts: CaseFacts) -> str:
    return " ".join(str((facts.fields or {}).get("reply") or "").split())


def _has_exact_date(facts: CaseFacts) -> bool:
    today = _today(facts)
    return today is not None and any(d.explicit for d in find_dates(_reply(facts), today))


def vague_week(facts: CaseFacts) -> bool:
    return bool(WEEK_PHRASE.search(_reply(facts))) and _today(facts) is not None and not _has_exact_date(facts)


def no_exact_date(facts: CaseFacts) -> bool:
    return bool(_reply(facts)) and _today(facts) is not None and not _has_exact_date(facts)


FEATURES: dict[str, tuple[Callable[[CaseFacts], bool], str]] = {  # name -> (test, how the panel says it)
    "vague_week": (vague_week, "A vague week ('next week', 'end of next week')"),
    "no_exact_date": (no_exact_date, "No exact date in the reply"),
}


# --- follow-up date derivations ---------------------------------------------------------------------------------------
def monday_after(week_end: date) -> date:
    d = week_end + timedelta(days=1)
    while d.weekday() != 0:
        d += timedelta(days=1)
    return next_business_day(d - timedelta(days=1)) if is_holiday(d) else d


def week_end_of(facts: CaseFacts) -> date | None:
    """The last day of the week the reply talks about: what it resolves to ('end of next week'), else this/next Friday."""
    today, reply = _today(facts), _reply(facts)
    m = WEEK_PHRASE.search(reply)
    if today is None or not m:
        return None
    dates = find_dates(reply, today)
    return max((d.date for d in dates), default=None) or today + timedelta(
        days=(4 - today.weekday()) % 7 + (7 if "next" in m.group(0).lower() else 0))


def date_by_rule(rule: str, facts: CaseFacts) -> date | None:
    today = _today(facts)
    if rule == "monday_after_week":
        w = week_end_of(facts)
        return monday_after(w) if w else None
    if rule.startswith("offset_days:") and today is not None:
        return today + timedelta(days=int(rule.split(":", 1)[1]))
    return None


def explain_dates(demos: list[Demo]) -> str | None:
    """The first derivation that reproduces every taught follow-up date, else None."""
    candidates = ["monday_after_week"]
    offs = {(date.fromisoformat(d.date) - date.fromisoformat(d.today)).days for d in demos if d.date and d.today}
    if len(offs) == 1:
        candidates.append(f"offset_days:{offs.pop()}")
    for rule in candidates:
        if all(date_by_rule(rule, d.facts()) == (date.fromisoformat(d.date) if d.date else None) for d in demos):
            return rule
    return None


# --- the learned rule -------------------------------------------------------------------------------------------------
def say_for(feature: str, kind: str, date_rule: str) -> str:
    when = FEATURES[feature][1]
    if kind == "draft_reminder":
        return f"{when} means a reminder, not a follow-up"
    if date_rule == "monday_after_week":
        return f"{when} gets a follow-up on the Monday after"
    n = date_rule.split(":", 1)[1] if ":" in date_rule else "?"
    return f"{when} gets a follow-up {n} days out"


def confidence_for(n_demos: int) -> float:
    return round(min(MAX_CONFIDENCE, BASE_CONFIDENCE + PER_DEMO * n_demos), 2)


def apply_learned(rule, facts: CaseFacts) -> Proposal | None:
    """Proposal from a learned `PersonalRule` (kind 'learned'), or None when its feature doesn't hold here."""
    fn = FEATURES.get(rule.feature)
    if fn is None or not fn[0](facts):
        return None
    f = facts.fields or {}
    reply = _reply(facts)
    src = rule.source
    note = f"Your rule (from {src}), not the team default: {rule.say}."
    ev = (f'reply: "{reply}"', f"your rule from {src}")
    rid = f"personal:{rule.id}"
    conf = confidence_for(max(1, len(rule.sources)))
    if rule.action_kind == "schedule_follow_up":
        when = date_by_rule(rule.date_rule, facts)
        if when is None:
            return None
        return Proposal(Action("schedule_follow_up", {"date": when.isoformat()}, f"Schedule follow-up for {fmt_short(when)}"),
                        conf, note, ev, rule_id=rid)
    if rule.action_kind == "draft_reminder":
        inv, name = str(f.get("id") or facts.case_id), str(f.get("name") or "the customer")
        return Proposal(Action("draft_reminder", {"body": reminder_body(inv, name)}, f"Draft reminder to {name}"),
                        conf, note, ev, rule_id=rid)
    return None


# --- the learner ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Rejection:
    what: str  # a demo id or a feature
    why: str


def _same_action(d: Demo, base: Proposal) -> bool:
    a = base.action
    if a is None or a.kind != d.kind:
        return False
    return d.kind != "schedule_follow_up" or a.params.get("date") == d.date


def pinned_demos(demos: list[Demo], base_decider) -> dict[str, str]:
    """case id -> why, for every demo on a case the team/pinned layer stops on (so no personal rule may act on it)."""
    out: dict[str, str] = {}
    for d in demos:
        b = base_decider.propose(d.facts())
        if b.action is None and not b.waiting:
            out[d.case_id] = f"the base layer stops on {d.case_id}: {b.rationale}"
    return out


def learn_personal_rules(demos: list[Demo], base_decider) -> tuple[list[Any], list[Rejection]]:
    """Learn `PersonalRule`s from demos. Returns (rules, rejections). See the module docstring for the procedure."""
    from .rules import PersonalRule  # late: rules.py imports this module for apply_learned

    rejections: list[Rejection] = []
    pinned = pinned_demos(demos, base_decider)
    usable = []
    for d in demos:
        if d.case_id in pinned:
            rejections.append(Rejection(d.case_id, f"pinned: {pinned[d.case_id]}; a personal rule can't override a stop"))
        elif d.kind in ("draft_reminder", "schedule_follow_up"):
            usable.append(d)
        else:
            rejections.append(Rejection(d.case_id, f"unknown action kind {d.kind!r}"))

    team = {d.case_id: base_decider.propose(d.facts()) for d in usable}
    cands = []
    for name, (test, _) in FEATURES.items():
        held = [d for d in usable if test(d.facts())]
        if len(held) < MIN_DEMOS:
            continue
        kinds = {d.kind for d in held}
        if len(kinds) != 1:
            rejections.append(Rejection(name, f"inconsistent: {', '.join(sorted(kinds))} on {', '.join(d.case_id for d in held)}"))
            continue
        kind = kinds.pop()
        date_rule = ""
        if kind == "schedule_follow_up":
            date_rule = explain_dates(held) or ""
            if not date_rule:
                rejections.append(Rejection(name, "no single follow-up date rule explains the taught dates"))
                continue
        if all(_same_action(d, team[d.case_id]) for d in held):
            continue  # the team default already does exactly this: nothing to personalise
        cands.append((name, held, kind, date_rule))

    cands.sort(key=lambda c: (-len(c[1]), c[0]))
    rules, covered = [], set()
    for name, held, kind, date_rule in cands:
        ids = {d.case_id for d in held}
        if ids <= covered:
            continue
        covered |= ids
        tail = "reminder" if kind == "draft_reminder" else "monday" if date_rule == "monday_after_week" else "follow_up"
        rules.append(PersonalRule(id=f"{name}_{tail}", kind="learned",
                                  say=say_for(name, kind, date_rule), source=min(ids), feature=name, action_kind=kind,
                                  date_rule=date_rule, sources=tuple(sorted(ids))))
    return rules, rejections
