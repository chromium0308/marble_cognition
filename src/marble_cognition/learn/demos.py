"""Demonstrations: what the learner learns from (docs/LEARN_THE_RULE.md 4, 5.4).

A ``Demonstration`` is one case the person (or Marble's operator) already handled: the facts that were on screen, the
action they chose, and optionally the sentence they gave as the reason (``why``). Pure data, no I/O except
``purchase_demos`` which reads Marble's four purchase rollouts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..models import INVOICE, PURCHASE, Action, CaseFacts


@dataclass(frozen=True)
class Demonstration:
    id: str
    facts: CaseFacts  # what was on screen when the choice was made
    action: Action  # what they chose (kind + params; the label is for people)
    why: str | None = None  # the operator's stated reason; None = learn from the facts and the choice alone

    @property
    def workflow_id(self) -> str:
        return self.facts.workflow_id


def purchase_demos(*, with_why: bool = True, today: str = "2026-12-07") -> list[Demonstration]:
    """P-101..P-104: facts from Marble's cases, chosen queue from each rollout's receipt, why = ``operator_feedback``.

    ``with_why=False`` drops the sentences (gate G-learn-3: learn from facts and choices alone).
    """
    from ..traces import load_all, purchase_cases

    _, rollouts = load_all()[PURCHASE]
    cases = {c["id"]: c for c in purchase_cases()}
    out: list[Demonstration] = []
    for r in rollouts:
        m = re.match(r"^(\S+)\s*(?:→|->)\s*(.+)$", r.expected_receipt or "")
        if not m or r.id not in cases:
            continue
        queue = m.group(2).strip()
        out.append(Demonstration(
            id=r.id, facts=CaseFacts(PURCHASE, r.id, dict(cases[r.id]), today),
            action=Action("route", {"queue": queue}, f"Route {r.id} to {queue}"),
            why=(r.operator_feedback if with_why else None)))
    return out


def action_json(a: Action) -> dict[str, Any]:
    return {"kind": a.kind, "params": dict(a.params)}


# What the two sample replies say, labelled by hand. Stands in for the learned reply classifier (L11) wherever the rule
# sets are built and verified offline (scripts/build_team_rules.py, tests). Never used at runtime: with no trained model
# the runtime reads every reply as UNKNOWN and asks.
INVOICE_DEMO_LABELS: dict[str, dict[str, Any]] = {
    "We are looking into this and expect to pay soon.": {
        "reply_issue": "none", "promise": "vague", "promise_hedged": False, "promise_conditional": False},
    "Thanks for checking. We will pay this Friday, 11 December.": {
        "reply_issue": "none", "promise": "dated", "promise_hedged": False, "promise_conditional": False},
}

_INVOICE_SAVES = {"Save draft": ("draft_reminder", "Draft a reminder"),
                  "Save follow-up": ("schedule_follow_up", "Schedule a follow-up")}


def invoice_demos(*, today: str = "2026-12-07") -> list[Demonstration]:
    """demo-01 (INV-118: reminder) and demo-02 (INV-204: follow-up). The rollouts carry the clicks, the reply text comes
    from ``data/cases/invoice.json`` (what the desk showed). Params the desk fills in (body, date) are not part of a rule."""
    from ..traces import invoice_cases, load_all

    _, rollouts = load_all()[INVOICE]
    cases = {c["id"]: c for c in invoice_cases()}
    out: list[Demonstration] = []
    for r in rollouts:
        case_id = re.match(r"^(INV-\d+)", r.events[0].target)
        save = next((e.target for e in r.events if e.target in _INVOICE_SAVES), None)
        if not case_id or save is None or case_id.group(1) not in cases:
            continue
        kind, label = _INVOICE_SAVES[save]
        cid = case_id.group(1)
        out.append(Demonstration(id=r.id, facts=CaseFacts(INVOICE, cid, dict(cases[cid]), today),
                                 action=Action(kind, {}, label), why=None))
    return out


def demo_label_provider(reply: str) -> dict[str, Any]:
    """A text provider (``features.set_text_provider``) that knows only the two sample replies; unseen text gets nothing."""
    return dict(INVOICE_DEMO_LABELS.get(" ".join(reply.split()), {}))
