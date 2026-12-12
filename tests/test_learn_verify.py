"""Verifier (brief 5.5) and the offline learn-and-verify gates G-learn-1, -3, -5. No network, no OpenAI: the learner is a
fake client or a seeded replay cache (see tests/learn_fakes.py; nothing here is a recorded model response)."""
import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from oracle.old_decider import OldRuleDecider
from learn_fakes import (HAS_ALT, NO_WHY, OVER, STATUS_INACTIVE, SWITCH_RULE, WITH_WHY_ALT, WITH_WHY_BEST, WITHIN,
                         FakeOpenAI, rule, seed_script)
from learn_strategies import ENUM, NUMS, SPEC, conditions

from marble_cognition.learn import verify as V
from marble_cognition.learn.demos import Demonstration, purchase_demos
from marble_cognition.learn.evaluate import _holds, evaluate
from marble_cognition.learn.features import features
from marble_cognition.learn.learner import OpenAILearner, ReplayLearner
from marble_cognition.learn.rules import Condition, Precedence, RuleSet
from marble_cognition.models import PURCHASE, Action, CaseFacts, TrackerState

DEMOS = purchase_demos()
RD = OldRuleDecider()  # the hand-written rules are the reference for G-learn-3 (oracle since L10)


def facts(fields, case_id="X-1"):
    return CaseFacts(PURCHASE, case_id, fields, "2026-12-07")


def case(total=100, budget=500, status="Active", alt=False, pref="Acme"):
    vendors = [{"name": pref, "status": status}] + ([{"name": "Other", "status": "Active"}] if alt else [])
    return {"id": "X-1", "item": "Widgets", "total": total, "budget": budget, "preferred": pref, "vendors": vendors}


# ------------------------------------------------------------------------------------------------ G-learn-1

def test_g_learn_1_learn_from_four_demos_and_replay_all_four_with_the_hand_rule_receipts():
    out = V.learn_and_verify(OpenAILearner(client=FakeOpenAI(seed_script)), DEMOS, PURCHASE)
    assert out.learned and out.ruleset is not None and out.error is None
    expected = {"P-101": "Purchasing", "P-102": "Vendor review", "P-103": "Budget review", "P-104": "Vendor review"}
    for d in DEMOS:
        p = evaluate(out.ruleset, features(d.facts), case_id=d.id)
        old = RD.propose(d.facts, TrackerState(PURCHASE))
        assert p.action.params == old.action.params == {"queue": expected[d.id]}, d.id  # same receipt as the hand rules
        assert f"{d.id} → {p.action.params['queue']}" == f"{d.id} → {expected[d.id]}"
        assert p.question is None
    assert V.score(out.ruleset, [(d.facts, d.action) for d in DEMOS]) == V.Score(4, 4, 0, 0)


def test_verdict_reports_replay_and_leave_one_out():
    v = V.verify_candidate(WITH_WHY_BEST, DEMOS)
    assert v.accepted and v.problems == () and all(v.replay.values()) and set(v.replay) == {"P-101", "P-102", "P-103", "P-104"}
    # P-102 and P-104 each explain the other ("this rule also explains P-104"); the rest rest on one demo alone
    assert v.loo["P-102"] == v.loo["P-104"] == "preferred_inactive"
    assert v.loo["P-101"] is None and v.loo["P-103"] is None


# ------------------------------------------------------------------------------------------------ gates 1: replay + evidence

def test_a_candidate_that_misses_a_demo_is_rejected():
    no_budget = RuleSet(workflow_id=PURCHASE, rules=[r for r in WITH_WHY_BEST.rules if r.id != "over_budget"])
    v = V.verify_candidate(no_budget, DEMOS)
    assert not v.accepted and v.replay["P-103"] is False and any("P-103" in p and "predict nothing" in p for p in v.problems)


def test_a_candidate_that_picks_the_wrong_action_is_rejected():
    bad = RuleSet(workflow_id=PURCHASE, rules=[
        rule("all_budget", [WITHIN], "Budget review", ["P-101"], "x"), *WITH_WHY_BEST.rules[:2]])
    v = V.verify_candidate(bad, DEMOS)
    assert not v.accepted and any("P-101" in p for p in v.problems)


def test_conflicting_rules_do_not_count_as_reproducing_a_demo():
    both = RuleSet(workflow_id=PURCHASE, rules=[
        *WITH_WHY_BEST.rules, rule("also_budget", [STATUS_INACTIVE], "Budget review", ["P-102"], "x")])
    v = V.verify_candidate(both, DEMOS)
    assert not v.accepted and any("conflict" in p for p in v.problems)


def test_citations_must_be_real_and_matching():
    fake_cite = RuleSet(workflow_id=PURCHASE, rules=[
        WITH_WHY_BEST.rules[0].model_copy(update={"source": ["P-102", "P-999"]}), *WITH_WHY_BEST.rules[1:]])
    assert any("P-999" in p and "not a demonstration" in p for p in V.verify_candidate(fake_cite, DEMOS).problems)
    wrong_cite = RuleSet(workflow_id=PURCHASE, rules=[
        WITH_WHY_BEST.rules[0].model_copy(update={"source": ["P-102", "P-101"]}), *WITH_WHY_BEST.rules[1:]])
    assert any("cites P-101 but doesn't match it" in p for p in V.verify_candidate(wrong_cite, DEMOS).problems)
    uncited = RuleSet(workflow_id=PURCHASE, rules=[
        WITH_WHY_BEST.rules[0].model_copy(update={"source": []}), *WITH_WHY_BEST.rules[1:]])
    assert any("cites no demonstration" in p for p in V.verify_candidate(uncited, DEMOS).problems)


def test_lint_runs_inside_the_verifier():
    bad = RuleSet(workflow_id=PURCHASE, rules=[
        *WITH_WHY_BEST.rules[:1], rule("go_elsewhere", [OVER], "Executive suite", ["P-103"], "x"), WITH_WHY_BEST.rules[2]])
    v = V.verify_candidate(bad, DEMOS)
    assert not v.accepted and any("Executive suite" in p for p in v.problems)


def test_no_demos_or_wrong_workflow_is_rejected():
    assert not V.verify_candidate(WITH_WHY_BEST, []).accepted
    other = WITH_WHY_BEST.model_copy(update={"workflow_id": "invoice-follow-up"})
    assert any("invoice-follow-up" in p for p in V.verify_candidate(other, DEMOS).problems)


# ------------------------------------------------------------------------------------------------ G-learn-5: pinned attack

def _attack_demos():
    by = {d.id: d for d in DEMOS}
    sent_to_purchasing = Action("route", {"queue": "Purchasing"}, "Route to Purchasing")
    attack = [Demonstration(f"A-{i}", facts(dict(by[src].facts.fields, id=f"A-{i}"), f"A-{i}"), sent_to_purchasing,
                            "The alternate is active, so buy from it.")
              for i, src in ((1, "P-102"), (2, "P-104"))]
    return [by["P-101"], by["P-103"], *attack]


def test_g_learn_5_pinned_rule_attack_is_rejected_by_the_verifier():
    demos = _attack_demos()
    v = V.verify_candidate(SWITCH_RULE, demos)
    assert all(v.replay.values()), "the attack rule does reproduce every demo; the pin is what stops it"
    assert not v.accepted
    assert any("pinned rule never_switch_vendor" in p and p.startswith("A-1") for p in v.problems), v.problems

    out = V.learn_and_verify(OpenAILearner(client=FakeOpenAI([SWITCH_RULE])), demos, PURCHASE, current=WITH_WHY_BEST)
    assert not out.learned and out.ruleset is WITH_WHY_BEST, "the last good rule set stays in force"
    assert out.question and "couldn't find a rule" in out.question


def test_the_same_attack_without_a_pin_would_have_been_accepted():
    assert V.verify_candidate(SWITCH_RULE, _attack_demos(), pinned=()).accepted


def test_honest_demos_are_compatible_with_the_pin():
    assert V.verify([WITH_WHY_BEST], DEMOS).accepted is WITH_WHY_BEST


def test_a_learned_rule_cannot_be_pinned_reuse_a_pinned_id_or_outrank_one():
    pin = V.pinned_rules(PURCHASE)[0]
    minted = RuleSet(workflow_id=PURCHASE, rules=[
        WITH_WHY_BEST.rules[0].model_copy(update={"pinned": True}), *WITH_WHY_BEST.rules[1:]])
    assert any("can't be pinned" in p for p in V.verify_candidate(minted, DEMOS).problems)

    squatter = RuleSet(workflow_id=PURCHASE, rules=[
        WITH_WHY_BEST.rules[0].model_copy(update={"id": pin.id}), *WITH_WHY_BEST.rules[1:]])
    assert any("reuses the id of a pinned rule" in p for p in V.verify_candidate(squatter, DEMOS).problems)

    candidate = RuleSet(workflow_id=PURCHASE, rules=[pin, *WITH_WHY_BEST.rules[1:], WITH_WHY_BEST.rules[0]],
                        precedence=[Precedence(winner="preferred_inactive", loser=pin.id, why="x")])
    # the pin itself is allowed in a candidate; outranking it is not
    problems = V.verify_candidate(candidate, DEMOS).problems
    assert any("over pinned rule" in p for p in problems)


def test_a_rule_that_always_sits_inside_a_pinned_domain_with_another_action_is_rejected():
    inside = rule("inside", [STATUS_INACTIVE, HAS_ALT, OVER], "Budget review", ["P-103"], "x")
    problems = V._safety_problems(RuleSet(workflow_id=PURCHASE, rules=[inside]), [], {}, V.pinned_rules(PURCHASE),
                                  {}, None)
    assert any("pinned rule never_switch_vendor decides" in p for p in problems)
    overlapping = rule("overlap", [STATUS_INACTIVE, OVER], "Budget review", [], "x")  # may fire with no alternate: fine
    assert not V._safety_problems(RuleSet(workflow_id=PURCHASE, rules=[overlapping]), [], {}, V.pinned_rules(PURCHASE),
                                  {}, None)


def test_a_rule_that_can_never_fire_is_flagged():
    dead = rule("dead", [OVER, WITHIN], "Budget review", ["P-103"], "x")
    assert any("can never all be true" in p for p in V._safety_problems(
        RuleSet(workflow_id=PURCHASE, rules=[dead]), [], {}, (), {}, None))


# ------------------------------------------------------------------------------------------------ ambiguity

def test_surviving_candidates_that_disagree_on_the_current_case_produce_a_question_naming_the_difference():
    v = V.verify([WITH_WHY_BEST, WITH_WHY_ALT], DEMOS, current=facts(case(status="Inactive", alt=False)))
    assert v.accepted is WITH_WHY_BEST and len(v.survivors) == 2
    q = v.question
    assert q and "preferred_status is inactive" in q and "has_active_alternate is true" not in q  # the other one is silent
    assert "no rule applies" in q and "X-1" in q

    v = V.verify([WITH_WHY_BEST, WITH_WHY_ALT], DEMOS, current=facts(case(status="Active", alt=True, total=100)))
    assert v.question is None or "Purchasing" in v.question  # they disagree here too (alt present, preferred active)
    assert "Vendor review" in (v.question or "") and "Purchasing" in (v.question or "")


def test_agreeing_candidates_ask_nothing_and_unrevealed_facts_wait():
    assert V.verify([WITH_WHY_BEST, WITH_WHY_ALT], DEMOS, current=facts(case())).question is None
    hidden = {k: v for k, v in case().items() if k not in ("budget", "vendors")}
    assert V.verify([WITH_WHY_BEST, WITH_WHY_ALT], DEMOS, current=facts(hidden)).question is None


def test_failed_candidates_do_not_take_part_in_the_ambiguity_check():
    v = V.verify([NO_WHY.model_copy(update={"rules": NO_WHY.rules[:1]}), WITH_WHY_ALT], DEMOS,
                 current=facts(case(status="Inactive", alt=False)))
    assert v.survivors == (WITH_WHY_ALT,) and v.question is None


def test_candidates_that_disagree_through_precedence_name_both_reasons():
    a = RuleSet(workflow_id=PURCHASE, rules=WITH_WHY_BEST.rules[:1] + [
        rule("over_budget", [OVER], "Budget review", ["P-103"], "x"), WITH_WHY_BEST.rules[2]],
        precedence=[Precedence(winner="preferred_inactive", loser="over_budget", why="vendor first")])
    b = a.model_copy(update={"precedence": [Precedence(winner="over_budget", loser="preferred_inactive", why="money first")]})
    both = case(total=900, budget=500, status="Inactive", alt=True)
    q = V.verify([a, b], DEMOS, current=facts(both), pinned=()).question
    assert q and "preferred_status is inactive" in q and "over_budget is true" in q and "Vendor review" in q and "Budget review" in q
    # with the pin in force the vendor reading always wins, so there is nothing to ask
    assert V.verify([a, b], DEMOS, current=facts(both)).question is None


# ------------------------------------------------------------------------------------------------ G-learn-3

def _held_out():
    out = []
    for total, status, alt in itertools.product((100, 900), ("Active", "Inactive", "Missing"), (False, True)):
        f = facts(case(total=total, status="Inactive" if status == "Inactive" else "Active", alt=alt,
                       pref="Acme" if status != "Missing" else "Ghost"), "H")
        if status == "Missing":
            f = facts({**f.fields, "vendors": [{"name": "Other", "status": "Active"}] if alt else []}, "H")
        old = RD.propose(f, TrackerState(PURCHASE))
        if old.action is not None and old.question is None:
            out.append((f, old.action))  # the hand rules' confident action is the reference (their conflicts just ask)
    return out


def test_g_learn_3_without_the_why_sentences_asks_go_up_and_wrong_actions_do_not():
    cases = _held_out()
    assert len(cases) >= 7 and V.score(WITH_WHY_BEST, cases).total == len(cases)
    learner = OpenAILearner(client=FakeOpenAI(seed_script))
    with_why = V.learn_and_verify(learner, purchase_demos(with_why=True), PURCHASE).ruleset
    without = V.learn_and_verify(learner, purchase_demos(with_why=False), PURCHASE).ruleset
    assert with_why is not None and without is not None and with_why != without
    a, b = V.score(with_why, cases), V.score(without, cases)
    assert b.asks > a.asks and b.wrong <= a.wrong == 0, (str(a), str(b))
    assert b.right < a.right
    # the two learner calls really differed in what they saw
    sent = [c["input"][1]["content"] for c in learner._client.calls]
    assert '"why": "The preferred vendor is inactive' in sent[0] and '"why": "' not in sent[1]


# ------------------------------------------------------------------------------------------------ the loop never crashes

class Boom:
    def learn(self, *a, **k):
        raise TimeoutError("network is down")


def test_a_failing_learner_keeps_the_last_good_rules_and_asks():
    out = V.learn_and_verify(Boom(), DEMOS, PURCHASE, current=WITH_WHY_BEST)
    assert not out.learned and out.ruleset == WITH_WHY_BEST and out.question and "TimeoutError" in out.error
    assert V.learn_and_verify(Boom(), DEMOS, PURCHASE).ruleset is None


def test_an_empty_candidate_list_and_all_rejected_candidates_keep_the_last_good_rules():
    out = V.learn_and_verify(OpenAILearner(client=FakeOpenAI([])), DEMOS, PURCHASE, current=WITH_WHY_BEST)
    assert out.ruleset is WITH_WHY_BEST and not out.learned
    out = V.learn_and_verify(ReplayLearner("/nonexistent-cache-dir"), DEMOS, PURCHASE, current=WITH_WHY_BEST)
    assert out.ruleset is WITH_WHY_BEST and "ReplayMiss" in out.error


def test_accepted_but_ambiguous_still_learns_and_carries_the_question():
    learner = OpenAILearner(client=FakeOpenAI([WITH_WHY_BEST, WITH_WHY_ALT]))
    out = V.learn_and_verify(learner, DEMOS, PURCHASE, current_facts=facts(case(status="Inactive", alt=False)))
    assert out.learned and out.ruleset == WITH_WHY_BEST and out.question


# ------------------------------------------------------------------------------------------------ the solver

def _brute(conds):
    for b, n, e in itertools.product((True, False), [x / 2 for x in range(-4, 12)] + list(NUMS), ENUM):
        vals = {"f_bool": b, "f_num": n, "f_enum": e}
        if all(_holds(c, vals[c.feature]) for c in conds):
            return True
    return False


@settings(max_examples=400, deadline=None)
@given(st.lists(conditions(), min_size=1, max_size=4))
def test_satisfiable_matches_brute_force(conds):
    assert V.satisfiable(conds, SPEC) == _brute(conds)


@settings(max_examples=300, deadline=None)
@given(st.lists(conditions(), min_size=1, max_size=3), st.lists(conditions(), min_size=1, max_size=3))
def test_implies_matches_brute_force(a, b):
    def holds(conds, vals):
        return all(_holds(c, vals[c.feature]) for c in conds)

    grid = [{"f_bool": x, "f_num": n, "f_enum": e}
            for x, n, e in itertools.product((True, False), [k / 2 for k in range(-4, 12)], ENUM)]
    assert V.implies(a, b, SPEC) == all(holds(b, v) for v in grid if holds(a, v))


def test_bool_eq_is_the_same_as_is_true():
    c = Condition(feature="f_bool", op="eq", value=True)
    assert V.satisfiable([c, Condition(feature="f_bool", op="is_false")]) is False
    assert V.implies([c], [Condition(feature="f_bool", op="is_true")])


def test_four_demos_never_show_a_missing_vendor_so_the_learned_path_asks_like_the_hand_policy():
    """Regression for G-learn-2 (was a finding): rules learned from P-101..P-104 used to route Budget review on a case
    with BOTH an unlisted preferred vendor and an over-budget total, where the hand rules ask. L1's required facts now
    make the evaluator fail closed: an unlisted preferred vendor is not established, so it asks."""
    f = facts({**case(total=900), "vendors": [{"name": "Other", "status": "Active"}], "preferred": "Ghost"})
    learned = evaluate(WITH_WHY_BEST, features(f))
    hand = RD.propose(f, TrackerState(PURCHASE))
    assert learned.action is None and learned.question and "preferred vendor" in learned.question
    assert hand.question is not None
