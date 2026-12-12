"""Rule layering (docs/LEARN_THE_RULE.md 5.8 #2): pinned -> personal -> team. Pure.

    pinned   the base layer's stops (disputes, bank details, already paid, a question, facts not on screen yet). Always
             win. A personal rule or a habit can never turn one into an action. Can't be overridden by anyone.
    personal the person's own learned rules (only on a case the team layer already acts on), then their habits, which
             only fill in params (a date, a closing line).
    team     the base decider's proposal (today `RuleDecider`; later the learned team rule set, L10).

`layer_propose` returns which layer decided, so the card can say "Your rule (from INV-311), not the team default".

Trust seam (L7, not merged here): the trust ledger is keyed by (user_id, rule_id) and `rule_id` is already on every
proposal ("personal:<id>" for a personal rule, whatever the team layer set otherwise). `TrustLedgerLike` is the two calls
this lane needs from it; `trust.TrustLedger.standing/reset` match. Nothing in this module imports trust.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from ..models import INVOICE, CaseFacts, Proposal
from .habits import Habit, apply_habits
from .rules import KINDS, PersonalRule

Layer = Literal["pinned", "personal", "team"]


class TrustLedgerLike(Protocol):
    """What profiles need from L7's `TrustLedger` (kept as a seam so L7 can land independently)."""

    def standing(self, user_id: str, key: str): ...
    def reset(self, user_id: str | None = None) -> None: ...


@dataclass(frozen=True)
class Layered:
    proposal: Proposal
    layer: Layer
    team: Proposal  # what the team layer proposed (so a card can show "not the team default")
    habits: tuple[str, ...] = ()  # habit ids that filled params


def is_pinned_stop(base: Proposal) -> bool:
    """A base proposal nobody below the pinned layer may turn into an action."""
    return base.action is None or bool(base.question) or base.waiting


def trust_key(user_id: str, proposal: Proposal) -> tuple[str, str] | None:
    """The (user, rule) key L7's ledger uses for this proposal, or None for a stop."""
    return (user_id, proposal.rule_id) if proposal.rule_id and proposal.action is not None else None


def layer_propose(base: Proposal, facts: CaseFacts, rules: list[PersonalRule], habits: list[Habit] | None = None) -> Layered:
    if is_pinned_stop(base):
        return Layered(base, "pinned", base)
    chosen, layer = base, "team"
    if facts.workflow_id == INVOICE and base.action.kind in ("draft_reminder", "schedule_follow_up"):
        for rule in rules:
            fn = KINDS.get(rule.kind)
            if fn and (p := fn(rule, facts)) is not None:
                chosen, layer = p, "personal"
                break
    filled, used = apply_habits(habits or [], chosen) if facts.workflow_id == INVOICE else (chosen, ())
    return Layered(filled, layer, base, used)  # type: ignore[arg-type]
