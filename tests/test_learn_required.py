"""Fail closed on missing required facts (Round 2, G-learn-2): the learned path never routes while a fact the hand policy
needs is absent, Unknown, or an unlisted preferred vendor that no rule speaks about."""
from hypothesis import given, settings
from hypothesis import strategies as st

from marble_cognition.decider import RuleDecider
from marble_cognition.learn.evaluate import evaluate
from marble_cognition.learn.features import INVOICE_REQUIRED, PURCHASE_REQUIRED, Unknown, features, required_facts
from marble_cognition.learn.rules import Condition, Rule, RuleAction, RuleSet
from marble_cognition.models import INVOICE, PURCHASE, CaseFacts, TrackerState

TODAY = "2026-12-07"


def R(rid, conds, queue, source=(), pinned=False):
    return Rule(id=rid, when=[Condition(**c) for c in conds], action=RuleAction(kind="route", params={"queue": queue}),
                say="because", source=list(source), pinned=pinned)


# What four demonstrations (P-101..P-104) teach: nothing about a vendor that is not listed.
FROM_DEMOS = RuleSet(workflow_id=PURCHASE, version=1, rules=[
    R("clear", [{"feature": "over_budget", "op": "is_false"}, {"feature": "preferred_status", "op": "eq", "value": "active"}],
      "Purchasing", ["P-101"]),
    R("inactive", [{"feature": "preferred_status", "op": "eq", "value": "inactive"}], "Vendor review", ["P-102", "P-104"]),
    R("over_budget", [{"feature": "over_budget", "op": "is_true"}], "Budget review", ["P-103"]),
])


def facts(fields, wf=PURCHASE):
    return CaseFacts(wf, "P-900", fields, TODAY)


def purchase(**kw):
    return {"id": "P-900", "item": "Widgets", "total": 100, "budget": 500, "preferred": "Acme",
            "vendors": [{"name": "Acme", "status": "Active"}], **kw}


GHOST = {"preferred": "Ghost", "vendors": [{"name": "Other", "status": "Active"}]}


def test_required_facts_are_declared_for_purchase_and_invoice():
    assert [r.feature for r in required_facts(PURCHASE)] == ["total", "budget", "preferred_status"]
    assert [r.feature for r in required_facts(INVOICE)] == ["reply_issue", "promise"]
    assert required_facts(PURCHASE) is PURCHASE_REQUIRED and required_facts(INVOICE) is INVOICE_REQUIRED
    assert required_facts("nobody_registered") == ()


def test_incomplete_vendor_scenario_asks_instead_of_budget_review():
    """The L2 finding: preferred vendor unlisted AND over budget. The hand policy asks; the learned path must too."""
    f = facts(purchase(total=900, **GHOST))
    p = evaluate(FROM_DEMOS, features(f), case_id="P-900")
    assert p.action is None and p.question and "preferred vendor" in p.question and "vendor list" in p.question
    assert not p.waiting
    assert RuleDecider().propose(f, TrackerState(PURCHASE)).question  # the hand policy asks as well


def test_unlisted_vendor_alone_asks_too_unless_a_rule_speaks_about_it():
    f = facts(purchase(**GHOST))
    assert evaluate(FROM_DEMOS, features(f)).action is None
    taught = RuleSet(workflow_id=PURCHASE, version=2, rules=[
        *FROM_DEMOS.rules,
        R("unlisted", [{"feature": "preferred_status", "op": "eq", "value": "missing"}], "Vendor review", ["D-9"])])
    assert evaluate(taught, features(f)).action.params == {"queue": "Vendor review"}
    p = evaluate(taught, features(facts(purchase(total=900, **GHOST))))  # taught, but it meets over budget: conflict
    assert p.question and p.confidence == 0.55


def test_known_facts_still_route():
    assert evaluate(FROM_DEMOS, features(facts(purchase()))).action.params == {"queue": "Purchasing"}
    assert evaluate(FROM_DEMOS, features(facts(purchase(total=900)))).action.params == {"queue": "Budget review"}


def test_unreadable_required_fact_asks_naming_it():
    p = evaluate(FROM_DEMOS, features(facts(purchase(total="1.200"))), case_id="P-900")
    assert p.action is None and p.question and "total" in p.question


def test_unrevealed_budget_stays_silent_waiting():
    fields = purchase()
    del fields["budget"]
    p = evaluate(FROM_DEMOS, features(facts(fields)), case_id="P-900")
    assert p.action is None and p.waiting and p.question is None


def test_absent_feature_is_missing():
    p = evaluate(FROM_DEMOS, {"over_budget": True, "total": 900, "budget": 500}, case_id="P-900")
    assert p.action is None and p.question and "preferred vendor" in p.question


def test_pinned_rule_that_matches_keeps_precedence():
    pinned = R("stop_unlisted", [{"feature": "preferred_status", "op": "eq", "value": "missing"}], "Vendor review",
               pinned=True)
    rs = RuleSet(workflow_id=PURCHASE, version=3, rules=[*FROM_DEMOS.rules, pinned])
    p = evaluate(rs, features(facts(purchase(total=900, **GHOST))))
    assert p.action is not None  # decided as before, not gated away


def test_invoice_rules_cannot_act_without_the_reply_read():
    rs = RuleSet(workflow_id=INVOICE, version=1, rules=[Rule(
        id="future", when=[Condition(feature="promise_in_past", op="is_false")],
        action=RuleAction(kind="schedule_follow_up", params={}), say="x", source=["I-1"])])
    p = evaluate(rs, {"promise_in_past": False, "reply_issue": Unknown("no classifier"), "promise": "dated"})
    assert p.action is None and p.question


# ------------------------------------------------------------------ property: a missing required fact gives no action

CONDS = st.one_of(
    st.sampled_from(["is_true", "is_false"]).map(lambda op: Condition(feature="over_budget", op=op)),
    st.tuples(st.sampled_from(["lt", "le", "gt", "ge"]), st.integers(-500, 500)).map(
        lambda t: Condition(feature="budget_headroom", op=t[0], value=t[1])),
    st.sampled_from(["is_true", "is_false"]).map(lambda op: Condition(feature="has_active_alternate", op=op)),
)


@st.composite
def purchase_rulesets(draw):
    rules = [Rule(id=f"r{i}", when=draw(st.lists(CONDS, min_size=1, max_size=3)),
                  action=RuleAction(kind="route", params={"queue": draw(st.sampled_from(
                      ["Purchasing", "Vendor review", "Budget review"]))}),
                  say="because", source=draw(st.lists(st.sampled_from(["P-101", "P-102", "P-103"]), max_size=3, unique=True)))
             for i in range(draw(st.integers(0, 5)))]
    return RuleSet(workflow_id=PURCHASE, version=1, rules=rules)


@st.composite
def feats_with_a_gap(draw):
    total, budget = draw(st.integers(0, 2000)), draw(st.integers(0, 2000))
    feats = {"over_budget": total > budget, "budget_headroom": budget - total, "total": total, "budget": budget,
             "preferred_status": draw(st.sampled_from(["active", "inactive"])),
             "has_active_alternate": draw(st.booleans())}
    gap = draw(st.sampled_from(["total", "budget", "preferred_status"]))
    how = draw(st.sampled_from(["unknown", "absent", "unlisted"] if gap == "preferred_status" else ["unknown", "absent"]))
    if how == "unknown":
        feats[gap] = Unknown(f"the {gap}")
    elif how == "absent":
        del feats[gap]
    else:
        feats[gap] = "missing"  # the rules above never mention preferred_status, so nothing taught what to do
    return feats


@settings(max_examples=500, deadline=None)
@given(purchase_rulesets(), feats_with_a_gap())
def test_any_missing_required_fact_gives_no_action(ruleset, feats):
    p = evaluate(ruleset, feats, case_id="P-900")
    assert p.action is None
    assert p.question or p.waiting
