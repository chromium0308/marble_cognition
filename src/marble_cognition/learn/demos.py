"""Demonstrations: what the learner learns from (docs/LEARN_THE_RULE.md 4, 5.4).

A ``Demonstration`` is one case the person (or Marble's operator) already handled: the facts that were on screen, the
action they chose, and optionally the sentence they gave as the reason (``why``). Pure data, no I/O except
``purchase_demos`` which reads Marble's four purchase rollouts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..models import PURCHASE, Action, CaseFacts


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
