"""E1: the deterministic offline learner (learn/simple.py), the rule store and LearnedDecider. Pure, no browser, no network."""
from __future__ import annotations

from dataclasses import replace

import pytest

from marble_cognition.learn.evaluate import evaluate
from marble_cognition.learn.features import features
from marble_cognition.learn.rules import RuleAction, load
from marble_cognition.learn.simple import (PINNED_STOPS, Demo, SimpleLearner, ambiguity, make_learner, snapshot,
                                           stop_for, why_features)
from marble_cognition.learn.store import LearnedDecider, RuleStore
from marble_cognition.models import INVOICE, PURCHASE, CaseFacts, TrackerState
from marble_cognition.traces import load_all, purchase_cases

CASES = {c["id"]: c for c in purchase_cases()}
CASES["P-105"] = {"id": "P-105", "item": "Label printers", "total": 1250, "budget": 800, "preferred": "Slate Heron",
                  "vendors": [{"name": "Slate Heron", "status": "Inactive"}, {"name": "Pale Maple", "status": "Active"}]}
WHY = {
    "P-101": "Within budget and the preferred supplier is active. Use Purchasing.",
    "P-102": "The preferred vendor is inactive. Route for vendor review before substituting.",
    "P-103": "The request exceeds available budget. Request budget review.",
}


def facts(cid: str, **override) -> CaseFacts:
    c = {**CASES[cid], **override}
    return CaseFacts(PURCHASE, cid, {"item": c["item"], "total": c["total"], "preferred": c["preferred"],
                                     "budget": c["budget"], "vendors": c["vendors"]})


def demo(cid: str, queue: str, why: str | None = None, **override) -> Demo:
    snap = snapshot(PURCHASE, features(facts(cid, **override)))
    return Demo(cid, PURCHASE, snap, RuleAction(kind="route", params={"queue": queue}), why)


def by_cond(rs):
    return {tuple((c.feature, c.op, c.value) for c in r.when): r for r in rs.rules}


P101 = (("over_budget", "is_false", None), ("preferred_status", "eq", "active"))
P102 = (("preferred_status", "eq", "inactive"),)
P103 = (("over_budget", "is_true", None),)


# --- the three teaching demos ---------------------------------------------------------------------------------------
def test_why_sentences_name_the_features_that_mattered():
    assert why_features(WHY["P-101"], PURCHASE) == ["over_budget", "preferred_status"]
    assert why_features(WHY["P-102"], PURCHASE) == ["preferred_status"]  # "vendor review" names the answer, not a reason
    assert why_features(WHY["P-103"], PURCHASE) == ["over_budget"]
    assert why_features("An active alternative is not approval to switch vendors. Ask vendor review.", PURCHASE) == \
        ["preferred_status", "has_active_alternate"]
    assert why_features(None, PURCHASE) == [] and why_features("   ", PURCHASE) == []


def test_smallest_rules_from_demos_with_why_cite_their_demos():
    r = SimpleLearner().learn([demo("P-101", "Purchasing", WHY["P-101"]), demo("P-102", "Vendor review", WHY["P-102"])])
    assert r.ok
    rules = by_cond(r.ruleset)
    assert set(rules) == {P101, P102}
    assert rules[P101].source == ["P-101"] and rules[P101].action.params == {"queue": "Purchasing"}
    assert rules[P102].source == ["P-102"] and rules[P102].action.params == {"queue": "Vendor review"}
    assert rules[P102].say == "The preferred vendor is inactive, so route it to Vendor review."
    assert not r.ruleset.precedence and all(not x.pinned for x in r.ruleset.rules)


def test_without_why_it_adds_the_feature_that_rules_out_the_most_demos():
    ds = [demo("P-101", "Purchasing"), demo("P-102", "Vendor review"), demo("P-103", "Budget review")]
    r = SimpleLearner().learn(ds)
    assert r.ok
    assert set(by_cond(r.ruleset)) == {P101, P102, P103}  # greedy by feature gives the same rules the whys did


def test_a_lone_demo_with_no_why_is_not_generalised():
    r = SimpleLearner().learn([demo("P-101", "Purchasing")])
    (rule,) = r.ruleset.rules
    assert {c.feature for c in rule.when} == {"over_budget", "preferred_status", "has_active_alternate"}


def test_learned_rules_replay_the_sample_demonstrations():
    """G-learn-1 in miniature: learn from P-101..P-104 (operator_feedback as the why), replay every receipt."""
    _, rollouts = load_all()[PURCHASE]
    ds = []
    for ro in rollouts:
        queue = ro.expected_receipt.split(" → ")[1]
        ds.append(demo(ro.id, queue, ro.operator_feedback))
    r = SimpleLearner().learn(ds)
    assert r.ok and r.ruleset is not None
    for ro, d in zip(rollouts, ds):
        p = evaluate(r.ruleset, d.features, case_id=ro.id)
        assert f"{ro.id} → {p.action.params['queue']}" == ro.expected_receipt and p.question is None


# --- conflicts, ambiguity ----------------------------------------------------------------------------------------------
def test_a_conflict_demo_becomes_a_precedence_rule():
    ds = [demo("P-101", "Purchasing", WHY["P-101"]), demo("P-102", "Vendor review", WHY["P-102"]),
          demo("P-103", "Budget review", WHY["P-103"])]
    rs = SimpleLearner().learn(ds).ruleset
    both = evaluate(rs, demo("P-105", "x").features, case_id="P-105")
    assert both.question and "different actions" in both.question  # no precedence yet: the evaluator asks

    r = SimpleLearner().learn(ds + [demo("P-105", "Vendor review", "The vendor has to be settled first")])
    assert r.ok
    rules = by_cond(r.ruleset)
    assert rules[P102].source == ["P-102", "P-105"]  # P-105 merged into the vendor rule
    (p,) = r.ruleset.precedence
    assert (p.winner, p.loser) == (rules[P102].id, rules[P103].id) and "P-105" in p.why
    answer = evaluate(r.ruleset, demo("P-105", "x").features, case_id="P-105")
    assert answer.question is None and answer.action.params == {"queue": "Vendor review"}


def test_opposite_orders_are_a_question_not_a_guess():
    vendor_first = demo("P-105", "Vendor review", "The vendor has to be settled first")
    budget_first = Demo("P-106", PURCHASE, dict(vendor_first.features), RuleAction(kind="route", params={"queue": "Budget review"}),
                        "The request exceeds available budget")
    r = SimpleLearner().learn([demo("P-102", "Vendor review", WHY["P-102"]), demo("P-103", "Budget review", WHY["P-103"]),
                               vendor_first, budget_first])
    assert not r.ok and r.questions
    assert any("Which goes first" in q or "look the same" in q for q in r.questions)


def test_readings_that_disagree_on_the_current_case_become_a_question():
    a = demo("P-102", "Vendor review")  # inactive, alternate exists
    b = demo("P-103", "Budget review")  # over budget
    r = SimpleLearner().learn([a, b])
    assert r.ok and len(r.candidates) >= 2
    # inactive but no active alternate: the minimal reading says Vendor review, the most specific one has never seen it
    odd = snapshot(PURCHASE, features(facts("P-102", vendors=[{"name": "Quiet Quarry", "status": "Inactive"}])))
    q = ambiguity(r, odd, "P-110")
    assert q and "P-110" in q and "within budget (Vendor review)" in q and "haven't been shown" in q and q.endswith("?")
    assert ambiguity(r, a.features, "P-102") is None  # everything agrees on a case already shown


# --- pinned stops ----------------------------------------------------------------------------------------------------
def test_a_demo_under_a_pinned_stop_is_rejected_not_learned():
    odd = snapshot(PURCHASE, features(facts("P-102", preferred="Nobody Ltd")))  # preferred vendor not listed -> "missing"
    assert odd["preferred_status"] == "missing"
    d = Demo("P-109", PURCHASE, odd, RuleAction(kind="route", params={"queue": "Purchasing"}), "just buy it")
    r = SimpleLearner().learn([demo("P-101", "Purchasing", WHY["P-101"]), d])
    assert [x.id for x, _ in r.rejected] == ["P-109"] and "pinned stop" in r.rejected[0][1]
    assert [x.id for x in r.used] == ["P-101"]
    assert not any(c.feature == "preferred_status" and c.value == "missing" for x in r.ruleset.rules for c in x.when)


def test_pinned_stop_beats_a_learned_rule_in_the_decider(tmp_path):
    store = RuleStore(PURCHASE, tmp_path)
    # a learned rule that would fire on anything within budget (taught from one demo, why = within budget only)
    r = store.learner.learn([demo("P-101", "Purchasing", "Within budget.")])
    store.commit(r)
    odd = facts("P-101", preferred="Nobody Ltd")
    p = LearnedDecider(store).propose(odd, TrackerState(PURCHASE))
    assert p.action is None and p.question and "vendor list" in p.question and "pinned stop preferred_missing" in p.evidence
    inv = CaseFacts(INVOICE, "INV-9", {"reply": "Please pay to our new bank details."})
    assert stop_for(INVOICE, {"reply_issue": "bank_details"}).id == "bank_details" == PINNED_STOPS[INVOICE][0].id


# --- store + decider -------------------------------------------------------------------------------------------------
def test_store_round_trips_and_forgets(tmp_path):
    store = RuleStore(PURCHASE, tmp_path)
    ds = [demo("P-101", "Purchasing", WHY["P-101"]), demo("P-102", "Vendor review", WHY["P-102"])]
    store.commit(store.learner.learn(ds, version=1), kept="P-102")
    assert load(tmp_path / "purchase-routing.json").version == 1
    again = RuleStore(PURCHASE, tmp_path)
    assert [r.id for r in again.ruleset.rules] == [r.id for r in store.ruleset.rules]
    assert [(d.id, d.kept) for d in again.demos] == [("P-101", False), ("P-102", True)]
    assert again.feedback()["P-102"].startswith("The preferred vendor")
    assert again.forget_rule("preferred_inactive")
    assert [r.id for r in again.ruleset.rules] == ["within_budget_preferred_active"] and again.ruleset.version == 2
    again.clear()
    assert not (tmp_path / "purchase-routing.json").exists() and again.ruleset.rules == []


def test_decider_asks_when_nothing_covers_cites_demos_and_asks_for_precedence(tmp_path):
    store = RuleStore(PURCHASE, tmp_path)
    dec = LearnedDecider(store)
    st = TrackerState(PURCHASE)
    hidden = CaseFacts(PURCHASE, "P-103", {"item": "Monitor arms", "total": 680, "preferred": "Moss Kite"})
    assert dec.propose(hidden, st).waiting  # budget and vendors not revealed: stay quiet
    empty = dec.propose(facts("P-103"), st)
    assert empty.action is None and empty.question.startswith("No rule covers this yet: the request is over budget")
    assert empty.question.endswith("Which queue should it go to?")

    ds = [demo("P-101", "Purchasing", WHY["P-101"]), demo("P-102", "Vendor review", WHY["P-102"]),
          demo("P-103", "Budget review", WHY["P-103"])]
    ds = [replace(d, kept=True) for d in ds]  # the person pressed Keep on each rule as they taught it
    store.commit(store.learner.learn(ds))
    p = dec.propose(facts("P-104"), st)
    assert p.action.params == {"queue": "Vendor review"} and p.question is None
    assert p.confidence == 0.82  # one demo + the person's Keep with a why
    assert "P-102" in p.rationale and "(from P-102)" in p.action.label and any(e.startswith("P-102") for e in p.evidence)
    c = dec.propose(facts("P-105"), st)
    assert c.question and "Which goes first?" in c.question and c.confidence == 0.55


def test_unkept_rule_does_not_get_the_extra_vote(tmp_path):
    store = RuleStore(PURCHASE, tmp_path)
    store.commit(store.learner.learn([demo("P-102", "Vendor review", WHY["P-102"])]))  # nobody pressed Keep on it
    p = LearnedDecider(store).propose(facts("P-104"), TrackerState(PURCHASE))
    assert p.action.params == {"queue": "Vendor review"} and p.confidence == 0.70


def test_make_learner_selects_simple_only(monkeypatch):
    monkeypatch.setenv("MARBLE_LEARNER", "simple")
    assert make_learner().name == "simple"
    monkeypatch.setenv("MARBLE_LEARNER", "replay")
    with pytest.raises(RuntimeError, match="L2"):
        make_learner()
