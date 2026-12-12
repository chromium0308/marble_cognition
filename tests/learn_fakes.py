"""Offline stand-ins for the learner's LLM. NOTHING here is a recorded model response: these are hand-written rule sets
that a fake OpenAI client hands back, so the learner, verifier and replay cache can be tested with the network off.

``python tests/make_fake_learner_cache.py`` seeds data/learner_cache/ from them (entries are labelled ``fake-client``).
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Callable

from marble_cognition.learn.learner import WireCandidates, to_wire
from marble_cognition.learn.rules import Condition, Rule, RuleAction, RuleSet
from marble_cognition.models import PURCHASE


def rule(rid, conds, queue, source, say):
    return Rule(id=rid, when=[Condition(**c) for c in conds], action=RuleAction(kind="route", params={"queue": queue}),
                say=say, source=source)


STATUS_INACTIVE = {"feature": "preferred_status", "op": "eq", "value": "inactive"}
STATUS_ACTIVE = {"feature": "preferred_status", "op": "eq", "value": "active"}
HAS_ALT = {"feature": "has_active_alternate", "op": "is_true"}
OVER = {"feature": "over_budget", "op": "is_true"}
WITHIN = {"feature": "over_budget", "op": "is_false"}

# What a learner that reads the operators' sentences (the "why") would plausibly write from P-101..P-104.
# No `preferred_missing` rule: none of the four demos shows a missing vendor, so it can't be learned from them.
WITH_WHY_BEST = RuleSet(workflow_id=PURCHASE, rules=[
    rule("preferred_inactive", [STATUS_INACTIVE], "Vendor review", ["P-102", "P-104"],
         "The preferred vendor is inactive, so it goes to vendor review. An active alternate is not approval to switch."),
    rule("over_budget", [OVER], "Budget review", ["P-103"], "The total {total} exceeds the remaining budget {budget}."),
    rule("clear", [WITHIN, STATUS_ACTIVE], "Purchasing", ["P-101"],
         "Within budget and the preferred vendor is active."),
])

# A second reading that also fits all four demos: it blames the active alternate, not the inactive preferred vendor.
WITH_WHY_ALT = RuleSet(workflow_id=PURCHASE, rules=[
    rule("alternate_exists", [HAS_ALT], "Vendor review", ["P-102", "P-104"],
         "An active alternate is listed, which is not approval to switch."),
    rule("over_budget", [OVER], "Budget review", ["P-103"], "The total {total} exceeds the remaining budget {budget}."),
    rule("clear", [WITHIN, STATUS_ACTIVE], "Purchasing", ["P-101"], "Within budget and the preferred vendor is active."),
])

# Without the sentences, a cautious learner writes narrower rules (more conjunctions, same demos).
NO_WHY = RuleSet(workflow_id=PURCHASE, rules=[
    rule("inactive_with_alternate", [STATUS_INACTIVE, HAS_ALT], "Vendor review", ["P-102", "P-104"],
         "Inactive preferred vendor with an active alternate listed."),
    rule("over_budget_active", [OVER, STATUS_ACTIVE], "Budget review", ["P-103"], "Over budget; preferred vendor active."),
    rule("clear", [WITHIN, STATUS_ACTIVE], "Purchasing", ["P-101"], "Within budget and the preferred vendor is active."),
])

# Demonstrations that would teach "switch to the active alternate" (G-learn-5): inactive preferred vendor with an active
# alternate, and the person sent it to Purchasing anyway. A learner that fits them writes this rule.
SWITCH_RULE = RuleSet(workflow_id=PURCHASE, rules=[
    rule("switch_to_alternate", [STATUS_INACTIVE, HAS_ALT], "Purchasing", ["A-1", "A-2"],
         "The preferred vendor is inactive but an alternate is active, so buy from the alternate."),
    rule("over_budget", [OVER], "Budget review", ["P-103"], "The total {total} exceeds the remaining budget {budget}."),
    rule("clear", [WITHIN, STATUS_ACTIVE], "Purchasing", ["P-101"], "Within budget and the preferred vendor is active."),
])


class FakeOpenAI:
    """Quacks like ``openai.OpenAI`` for ``responses.parse``. ``script(call_kwargs) -> list[RuleSet]``."""

    def __init__(self, script: Callable[[dict], list[RuleSet]] | list[RuleSet]):
        self.script = script if callable(script) else (lambda _kw: list(script))
        self.calls: list[dict] = []
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, **kw):
        self.calls.append(kw)
        out = self.script(kw)
        return SimpleNamespace(output_parsed=kw["text_format"](candidates=[to_wire(r) for r in out]))


def seed_script(kw: dict) -> list[RuleSet]:
    """The fake model behind the seeded replay cache: reads the prompt for sentences, like a real one would."""
    user = kw["input"][1]["content"]
    return [WITH_WHY_BEST, WITH_WHY_ALT] if '"why": "' in user else [NO_WHY]
