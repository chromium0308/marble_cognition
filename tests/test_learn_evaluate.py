"""Evaluator: semantics of every op, evidence-based confidence, precedence, conflicts, unknowns, and properties."""
import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from learn_strategies import ENUM, NUMS, feature_values, rulesets
from marble_cognition.learn.evaluate import evaluate, match, support_confidence
from marble_cognition.learn.features import Scored, Unknown
from marble_cognition.learn.rules import Condition, Rule, RuleAction, RuleSet


def R(rid, conds, queue="Q1", source=(), say="because"):
    return Rule(id=rid, when=[Condition(**c) for c in conds], action=RuleAction(kind="route", params={"queue": queue}),
                say=say, source=list(source))


def rs(*rules, prec=()):
    return RuleSet(workflow_id="w", rules=list(rules), precedence=[list(p) for p in prec])


def holds(op, feat, value, given):
    cond = {"feature": "x", "op": op} | ({} if value is None else {"value": value})
    return bool(match(rs(R("r", [cond])), {"x": given}).matched)


@pytest.mark.parametrize("op,value,given,expected", [
    ("eq", "a", "a", True), ("eq", "a", "b", False), ("ne", "a", "b", True), ("ne", "a", "a", False),
    ("eq", 1, 1.0, True), ("eq", 1, True, False), ("eq", True, 1, False), ("eq", "1", 1, False),
    ("in", ["a", "b"], "b", True), ("in", ["a", "b"], "c", False), ("in", [1, 2], 2.0, True),
    ("lt", 3, 2, True), ("lt", 3, 3, False), ("le", 3, 3, True), ("le", 3, 4, False),
    ("gt", 3, 4, True), ("gt", 3, 3, False), ("ge", 3, 3, True), ("ge", 3, 2, False),
    ("is_true", None, True, True), ("is_true", None, False, False),
    ("is_false", None, False, True), ("is_false", None, True, False),
])
def test_ops(op, value, given, expected):
    assert holds(op, "x", value, given) is expected


@pytest.mark.parametrize("op,value,given", [
    ("lt", 3, "two"), ("gt", 3, True), ("is_true", None, "yes"), ("is_false", None, 0),
])
def test_wrong_type_is_undetermined_not_false(op, value, given):
    cond = {"feature": "x", "op": op} | ({} if value is None else {"value": value})
    m = match(rs(R("r", [cond])), {"x": given})
    assert not m.matched and len(m.undetermined) == 1


def test_conditions_are_anded():
    r = R("r", [{"feature": "a", "op": "is_true"}, {"feature": "b", "op": "gt", "value": 1}], source=["D1"])
    assert evaluate(rs(r), {"a": True, "b": 2}).action
    assert evaluate(rs(r), {"a": True, "b": 1}).action is None
    assert evaluate(rs(r), {"a": False, "b": 2}).action is None


def test_false_condition_beats_unknown_one():
    r = R("r", [{"feature": "a", "op": "is_true"}, {"feature": "b", "op": "gt", "value": 1}])
    p = evaluate(rs(r), {"a": False, "b": Unknown("b")})
    assert p.action is None and not p.waiting and "No rule covers" in p.rationale  # excluded, not undetermined


# ---------------------------------------------------------------- confidence

@pytest.mark.parametrize("n,conf", [(0, 0.70), (1, 0.70), (2, 0.82), (3, 0.90), (7, 0.90)])
def test_confidence_comes_from_evidence(n, conf):
    r = R("r", [{"feature": "a", "op": "is_true"}], source=[f"D{i}" for i in range(n)])
    p = evaluate(rs(r), {"a": True})
    assert p.confidence == conf == support_confidence(n) and p.rule_id == "r"


def test_one_demo_is_below_the_offer_threshold_so_the_policy_asks():
    from marble_cognition.policy import OFFER_CONFIDENCE
    r = R("r", [{"feature": "a", "op": "is_true"}], source=["D1"])
    assert evaluate(rs(r), {"a": True}).confidence < OFFER_CONFIDENCE <= support_confidence(2)


def test_classifier_probability_scales_confidence():
    r = R("r", [{"feature": "t", "op": "eq", "value": "vague"}], source=["D1", "D2", "D3"])
    assert evaluate(rs(r), {"t": Scored("vague", 0.8)}).confidence == 0.72
    assert evaluate(rs(r), {"t": "vague"}).confidence == 0.9


def test_several_matching_rules_same_action_use_the_best_supported():
    a = R("a", [{"feature": "x", "op": "ge", "value": 1}], source=["D1"])
    b = R("b", [{"feature": "x", "op": "ge", "value": 0}], source=["D1", "D2"])
    p = evaluate(rs(a, b), {"x": 5})
    assert p.rule_id == "b" and p.confidence == 0.82 and p.question is None
    assert "rule a" in p.evidence and "rule b" in p.evidence and "D2" in p.evidence


# ---------------------------------------------------------------- conflicts and precedence

def _two(prec=()):
    a = R("inactive", [{"feature": "s", "op": "eq", "value": "inactive"}], "Vendor review", ["D2", "D4"],
          "The vendor {s} is not approved.")
    b = R("over", [{"feature": "o", "op": "is_true"}], "Budget review", ["D3"])
    return rs(a, b, prec=prec)


def test_conflict_without_precedence_asks_at_055():
    p = evaluate(_two(), {"s": "inactive", "o": True}, case_id="P-9")
    assert p.confidence == 0.55 and p.action.params == {"queue": "Vendor review"}  # best supported, but it asks
    assert p.question and "P-9" in p.question and "Budget review" in p.question and "Vendor review" in p.question
    assert p.rule_id == "inactive"


def test_precedence_settles_the_conflict():
    p = evaluate(_two(prec=[("inactive", "over", "the vendor must be settled first")]), {"s": "inactive", "o": True})
    assert p.action.params == {"queue": "Vendor review"} and p.confidence == 0.82 and p.question is None
    assert "over also applied; the vendor must be settled first." in p.rationale
    assert "rule over" in p.evidence


def test_precedence_only_applies_when_the_winner_matched():
    p = evaluate(_two(prec=[("inactive", "over", "x")]), {"s": "active", "o": True})
    assert p.action.params == {"queue": "Budget review"} and p.rule_id == "over"


def test_precedence_chain():
    a, b, c = (R(i, [{"feature": "x", "op": "is_true"}], q) for i, q in (("a", "QA"), ("b", "QB"), ("c", "QC")))
    p = evaluate(rs(a, b, c, prec=[("a", "b", "1"), ("b", "c", "2")]), {"x": True})
    assert p.rule_id == "a" and p.question is None


# ---------------------------------------------------------------- abstaining

def test_no_rule_covers_asks_naming_the_situation():
    r = R("r", [{"feature": "s", "op": "eq", "value": "inactive"}])
    p = evaluate(rs(r), {"s": "active", "t": 9}, case_id="P-7")
    assert p.action is None and p.rule_id is None and not p.waiting
    assert "s=active" in p.question and "P-7" in p.question and p.confidence <= 0.3


def test_empty_ruleset_always_asks():
    assert evaluate(rs(), {"s": 1}).action is None


def test_waiting_unknowns_stay_silent_like_decider_waiting():
    r = R("r", [{"feature": "b", "op": "gt", "value": 0}])
    p = evaluate(rs(r), {"b": Unknown("the budget", waiting=True, click="Check budget")})
    assert p.waiting and p.action is None and p.question is None and p.confidence == 0.0
    assert p.rationale == "Waiting: the budget isn't on screen yet"
    assert p.evidence == ("not revealed yet: 'Check budget'",)


def test_two_waiting_facts_are_named_in_feature_order():
    r1 = R("r1", [{"feature": "b", "op": "gt", "value": 0}])
    r2 = R("r2", [{"feature": "v", "op": "is_true"}])
    p = evaluate(rs(r1, r2), {"b": Unknown("the budget", True, "Check budget"),
                              "v": Unknown("the vendor list", True, "Inspect vendors")})
    assert p.rationale == "Waiting: the budget and the vendor list aren't on screen yet"
    assert p.evidence == ("not revealed yet: 'Check budget' and 'Inspect vendors'",)


def test_unreadable_unknown_asks_instead_of_waiting():
    r = R("r", [{"feature": "t", "op": "gt", "value": 0}])
    p = evaluate(rs(r), {"t": Unknown("the total ('1.200' could be 1.2 or 1200)")}, case_id="P-5")
    assert not p.waiting and p.action is None
    assert "1.200" in p.rationale and "P-5" in p.question


def test_unreadable_beats_waiting_so_we_ask():
    r1 = R("r1", [{"feature": "b", "op": "gt", "value": 0}])
    r2 = R("r2", [{"feature": "t", "op": "gt", "value": 0}])
    p = evaluate(rs(r1, r2), {"b": Unknown("the budget", True, "Check budget"), "t": Unknown("the total (blank)")})
    assert not p.waiting and p.question and "the total (blank)" in p.question and "budget" not in p.question


def test_unknown_blocks_even_when_another_rule_matches():
    a = R("a", [{"feature": "x", "op": "is_true"}], source=["D1", "D2", "D3"])
    b = R("b", [{"feature": "y", "op": "is_true"}])
    p = evaluate(rs(a, b), {"x": True, "y": Unknown("y")})
    assert p.action is None  # never route while a rule could still apply


def test_missing_feature_is_unknown_not_a_crash():
    p = evaluate(rs(R("r", [{"feature": "ghost", "op": "is_true"}])), {})
    assert p.action is None and "ghost" in p.rationale


def test_say_fills_known_features_only():
    r = R("r", [{"feature": "s", "op": "is_true"}], say="Total {total} vs {budget}; {nope}; ok={s}", source=["D1"])
    p = evaluate(rs(r), {"s": True, "total": 1200.0, "budget": 1000.5, "x": 1})
    assert p.rationale == "Total 1,200 vs 1,000.50; {nope}; ok=yes"


def test_feedback_quotes_are_cited():
    r = R("r", [{"feature": "s", "op": "is_true"}], source=["P-1", "P-2"])
    p = evaluate(rs(r), {"s": True}, feedback={"P-1": "Use Purchasing."})
    assert 'P-1: "Use Purchasing."' in p.evidence and "P-2" in p.evidence


def test_action_labels():
    p = evaluate(rs(R("r", [{"feature": "s", "op": "is_true"}], "Budget review")), {"s": True}, case_id="P-1")
    assert p.action.label == "Route P-1 to Budget review" and p.action.kind == "route"
    r = Rule(id="r", when=[Condition(feature="s", op="is_true")], say="x",
             action=RuleAction(kind="draft_reminder", label="Remind {case_id}"))
    assert evaluate(rs(r), {"s": True}, case_id="INV-1").action.label == "Remind INV-1"


# ---------------------------------------------------------------- properties

def oracle_true(c: Condition, v):
    if c.op == "is_true":
        return v is True
    if c.op == "is_false":
        return v is False
    if c.op == "eq":
        return v == c.value
    if c.op == "ne":
        return v != c.value
    if c.op == "in":
        return v in c.value
    return {"lt": v < c.value, "le": v <= c.value, "gt": v > c.value, "ge": v >= c.value}[c.op]


@settings(max_examples=300, deadline=None)
@given(rulesets(), feature_values())
def test_evaluation_is_deterministic_and_order_independent(ruleset, feats):
    first = evaluate(ruleset, feats, case_id="C")
    assert evaluate(ruleset, dict(feats), case_id="C") == first
    assert evaluate(ruleset, dict(reversed(list(feats.items()))), case_id="C") == first
    assert evaluate(RuleSet.model_validate_json(ruleset.model_dump_json()), feats, case_id="C") == first


@settings(max_examples=300, deadline=None)
@given(rulesets(), feature_values())
def test_sound_and_complete_against_an_independent_oracle(ruleset, feats):
    matching = [r for r in ruleset.rules if all(oracle_true(c, feats[c.feature]) for c in r.when)]
    p = evaluate(ruleset, feats)
    assert 0.0 <= p.confidence <= 1.0 and not p.waiting
    if not matching:
        assert p.action is None and p.rule_id is None and p.question  # default is ask
        return
    assert p.action is not None and p.rule_id in {r.id for r in matching}
    chosen = ruleset.rule(p.rule_id)
    assert p.action.params == chosen.action.params
    ids = {r.id for r in matching}
    outranked = {pp.loser for pp in ruleset.precedence if pp.winner in ids and pp.loser in ids}
    assert p.rule_id not in outranked
    survivors = [r for r in matching if r.id not in outranked]
    conflict = len({tuple(r.action.params.items()) for r in survivors}) > 1
    assert (p.confidence == 0.55 and p.question is not None) if conflict else (p.question is None and p.confidence >= 0.7)
    assert f"rule {p.rule_id}" in p.evidence


@settings(max_examples=200, deadline=None)
@given(rulesets(), feature_values(), st.sets(st.sampled_from(["f_bool", "f_num", "f_enum"]), min_size=1))
def test_unknown_facts_never_change_a_decision_they_could_change(ruleset, feats, hide):
    """If a decision is made while some features are Unknown, every concrete value of them gives the same matched set."""
    hidden = {**feats, **{k: Unknown(k) for k in hide}}
    p = evaluate(ruleset, hidden)
    if p.action is None:
        return
    pools = {"f_bool": (True, False), "f_num": NUMS, "f_enum": ENUM}
    base = match(ruleset, hidden).matched
    for combo in itertools.product(*(pools[k] for k in sorted(hide))):
        full = {**feats, **dict(zip(sorted(hide), combo))}
        assert match(ruleset, full).matched == base
