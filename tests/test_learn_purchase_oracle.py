"""G-conv-1 groundwork: a hand-written RuleSet equal to PURCHASE_RULES, run through features + evaluator, must give the
same action as the current RuleDecider on every purchase case in the existing tests (and a wide grid around them).

Confidence differs on purpose: the evaluator derives it from how many demos support a rule (one demo = 0.70, so the
policy asks), where the old code hard-coded 0.9. Everything else that decides (action, abstain, waiting, conflict) must match.
"""
import itertools
import math

import pytest

from oracle.old_decider import PURCHASE_RULES, OldRuleDecider

from marble_cognition.decider import demo_feedback
from marble_cognition.learn.evaluate import evaluate
from marble_cognition.learn.features import allowed_actions, feature_spec, features
from marble_cognition.learn.rules import Condition, Rule, RuleAction, RuleSet, lint
from marble_cognition.models import PURCHASE, CaseFacts, TrackerState
from marble_cognition.traces import purchase_cases

TODAY = "2026-12-07"
RD = OldRuleDecider()


def _r(rid, conds, queue, source, say):
    return Rule(id=rid, when=[Condition(**c) for c in conds], action=RuleAction(kind="route", params={"queue": queue}),
                say=say, source=source)


# One rule per PURCHASE_RULES entry, same ids, same demos, same order, same queues. No precedence pairs: the old code
# has none either (a vendor problem plus an over-budget total is a conflict that asks).
HAND_RULESET = RuleSet(workflow_id=PURCHASE, version=1, rules=[
    _r("preferred_inactive", [{"feature": "preferred_status", "op": "eq", "value": "inactive"}], "Vendor review",
       ["P-102", "P-104"], "The preferred vendor is inactive; route to vendor review and don't switch to an active alternate."),
    _r("preferred_missing", [{"feature": "preferred_status", "op": "eq", "value": "missing"}], "Vendor review",
       ["P-102", "P-104"], "The preferred vendor isn't in the vendor list, so it can't be confirmed active; route to vendor review."),
    _r("over_budget", [{"feature": "over_budget", "op": "is_true"}], "Budget review", ["P-103"],
       "The total {total} exceeds the remaining budget {budget}; route to budget review."),
    _r("clear", [{"feature": "over_budget", "op": "is_false"}, {"feature": "preferred_status", "op": "eq", "value": "active"}],
       "Purchasing", ["P-101"], "The total {total} is within the budget {budget} and the preferred vendor is active; route to Purchasing."),
])


def learned(fields, case_id="P-900"):
    facts = CaseFacts(PURCHASE, case_id, fields, TODAY)
    return evaluate(HAND_RULESET, features(facts), case_id=case_id, feedback=demo_feedback())


def old(fields, case_id="P-900"):
    return RD.propose(CaseFacts(PURCHASE, case_id, fields, TODAY), TrackerState(PURCHASE))


def same_decision(fields, case_id="P-900"):
    a, b = learned(fields, case_id), old(fields, case_id)
    assert (a.action is None) == (b.action is None), (fields, a, b)
    assert a.waiting == b.waiting, (fields, a, b)
    if a.action:
        assert (a.action.kind, a.action.params) == (b.action.kind, b.action.params), (fields, a, b)
        assert a.action.label == b.action.label
        assert a.rule_id is not None
        assert (a.question is None) == (b.question is None), (fields, a, b)  # conflicts ask on both sides
        if b.question:
            assert a.confidence == b.confidence == 0.55
        assert a.confidence in (0.55, 0.7, 0.82, 0.9)  # evidence-derived, not the hand-picked numbers
    else:
        assert a.question or a.waiting
        assert (a.question is None) == (b.question is None)
    return a, b


def test_hand_ruleset_mirrors_purchase_rules_and_lints_clean():
    assert [(r.id, r.action.params["queue"], tuple(r.source)) for r in HAND_RULESET.rules] == \
        [(r.id, r.queue, r.source) for r in PURCHASE_RULES]
    assert lint(HAND_RULESET, feature_spec(PURCHASE), allowed_actions(PURCHASE)) == []


@pytest.mark.parametrize("case", purchase_cases(), ids=lambda c: c["id"])
def test_sample_cases_same_queue_and_cited_demo(case):
    a, b = same_decision(case, case["id"])
    expected = {"P-101": "Purchasing", "P-102": "Vendor review", "P-103": "Budget review", "P-104": "Vendor review"}
    assert a.action.params == {"queue": expected[case["id"]]} and a.question is None
    assert any(e.startswith(case["id"]) for e in a.evidence), "cites the demo (with the operator's quote)"
    assert a.confidence == 0.7 if case["id"] in ("P-101", "P-103") else a.confidence == 0.82


TOTALS = [100, 500, 900, "£1,200", "€12,50", "1,200", "1.200", "1,2,3", "-50", "tbc", "", None, math.nan]
BUDGETS = [500, 1000, "2.000.000", "1.200", "", None, "n/a"]
PREFERRED = ["Acme", None]
VENDORS = [
    [{"name": "Acme", "status": "Active"}],
    [{"name": "Acme", "status": "inactive"}, {"name": "Beta", "status": "Active"}],
    [{"name": "Other", "status": "Active"}],
    [{"name": "Acme", "status": "Pending"}],
    [{"name": "Acme", "status": "Active - contract expired"}],
    [{"name": "Acme", "status": "Active"}, {"name": "acme", "status": "Inactive"}],
    [{"name": "Acme", "status": "Active"}, {"name": "Acme", "status": "active"}],
    [{"name": "Acme", "status": " ACTIVE "}],
    [],
    "oops",
]


def test_wide_grid_agrees_with_the_old_decider():
    n = 0
    for total, budget, pref, vendors in itertools.product(TOTALS, BUDGETS, PREFERRED, VENDORS):
        same_decision({"id": "P-900", "item": "Widgets", "total": total, "budget": budget, "preferred": pref,
                       "vendors": vendors})
        n += 1
    assert n == len(TOTALS) * len(BUDGETS) * len(PREFERRED) * len(VENDORS) > 1000


def test_unrevealed_facts_wait_exactly_like_the_old_decider():
    base = {"id": "P-900", "item": "Widgets", "total": 100, "budget": 500, "preferred": "Acme",
            "vendors": [{"name": "Acme", "status": "Active"}]}
    seen = set()
    for drop in [(), ("budget",), ("vendors",), ("budget", "vendors")]:
        fields = {k: v for k, v in base.items() if k not in drop}
        a, b = same_decision(fields)
        if a.waiting:  # the Waiting: abstain is word for word the existing one
            assert a.rationale == b.rationale and a.evidence == b.evidence and a.confidence == b.confidence, (drop, a, b)
        seen.add(a.waiting)
    assert seen == {True, False}


def test_both_problems_conflict_exactly_like_the_old_decider():
    a, b = same_decision({"id": "P-900", "total": 900, "budget": 500, "preferred": "Acme",
                          "vendors": [{"name": "Acme", "status": "Inactive"}]})
    assert a.action.params == {"queue": "Vendor review"} and a.confidence == 0.55
    assert "Budget review" in a.question and "rule over_budget" in a.evidence and "rule preferred_inactive" in a.evidence


def test_boundary_total_equals_budget_is_purchasing():
    a, _ = same_decision({"id": "P-900", "total": 500, "budget": 500, "preferred": "Acme",
                          "vendors": [{"name": "Acme", "status": "Active"}]})
    assert a.action.params == {"queue": "Purchasing"}
