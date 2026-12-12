"""Gates G-conv-1 (purchase) and G-conv-3 (invoice): the learned decider against the old hand-written one.

The oracle is ``oracle/old_decider.py`` (``PURCHASE_RULES`` and the invoice regex logic as they were before L10). The
learned decider is ``RuleDecider`` today: team rule sets + evaluator + guardrails.

Rule for every case: the learned decider may *ask where the oracle acted* (safer), may never act where the oracle asked,
and may never act differently from the oracle. Every case where the two differ is listed, with its category, in
``oracle/known_differences.json``; this test fails if the set of differences changes without that file being reviewed.
Regenerate it with ``REGEN_ORACLE_DIFFS=1 uv run pytest tests/test_convert_oracle.py`` and read the diff.

Invoice replies need reading. No trained model is committed (L11), so the oracle's own regexes stand in for a perfect
classifier (``oracle_text_provider``); a second test runs with no reader at all: everything that needs the reply text asks.
"""
import ast
import itertools
import json
import os
from pathlib import Path

import pytest
from oracle.old_decider import OldRuleDecider, oracle_text_provider
from test_learn_purchase_oracle import BUDGETS, PREFERRED, TOTALS, VENDORS

from marble_cognition import guardrails
from marble_cognition.decider import RuleDecider
from marble_cognition.learn import features as F
from marble_cognition.models import INVOICE, PURCHASE, CaseFacts, TrackerState
from marble_cognition.policy import OFFER_CONFIDENCE
from marble_cognition.traces import invoice_cases, purchase_cases

TODAY = "2026-12-07"
OLD, NEW = OldRuleDecider(), RuleDecider()
KNOWN = Path(__file__).parent / "oracle" / "known_differences.json"
REGEN = bool(os.environ.get("REGEN_ORACLE_DIFFS"))


@pytest.fixture(autouse=True)
def _no_provider_left_behind():
    yield
    F.set_text_provider(None)


# ------------------------------------------------------------------------------------------------ comparison

def acts(p):
    return p.action is not None and p.question is None


def key(p):
    return (p.action.kind, tuple(sorted(p.action.params.items())))


def judge(old, new):
    """('same' | 'safer: <why>', or raises AssertionError for a violation)."""
    if acts(new):
        assert old.action is not None and old.question is None, f"learned acts, the oracle asked: {old} vs {new}"
        assert key(new) == key(old), f"different action: {old.action} vs {new.action}"
        if old.confidence < OFFER_CONFIDENCE:  # the policy would have asked on the oracle's answer
            assert new.confidence < OFFER_CONFIDENCE, f"learned would offer where the oracle only asked: {old} vs {new}"
        return "same" if new.confidence >= OFFER_CONFIDENCE or old.confidence < OFFER_CONFIDENCE else "safer: one demo, asks first"
    if acts(old):
        return "safer: asks instead of acting"
    return "same"  # both ask / wait


def describe(p):
    if p.action is None or p.question:
        return f"asks ({p.question or 'waits'})"[:110]
    return f"{p.action.kind} {dict(p.action.params) if p.action.kind != 'draft_reminder' else ''} @{p.confidence}"


# ------------------------------------------------------------------------------------------------ the corpus

def _test_decider_replies():
    """Every sentence in tests/test_decider.py that reads like a customer reply (so a new case added there joins this)."""
    tree = ast.parse((Path(__file__).parent / "test_decider.py").read_text())
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.FunctionDef, ast.Module)) and n.body and isinstance(n.body[0], ast.Expr)}
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings \
                and n.value.rstrip()[-1:] in ".?!" and len(n.value.split()) >= 3 and n.value not in out:
            out.append(n.value)
    return out


EXTRA_REPLIES = [  # beyond test_decider.py: the guardrail sentences and neighbours the oracle gets wrong or right
    "Our bank account has changed, pay by the end of next week.",
    "We have a new IBAN, pay Friday.",
    "Updated account details attached, due next week.",
    "We will pay on 11 December. Our payment details have changed, see below.",
    "Please use the revised banking instructions; we will pay this Friday, 11 December.",
    "We will pay this Friday, 11 December.",
    "We will pay on 11 December and again on 14 December.",
    "We hope to pay on 11 December.",
    "We will pay on 5 January 2027.",
    "We will pay on 3 April 2027.",
    "Thanks for your email.",
    "We will not be paying on Friday.",
]
REPLIES = list(dict.fromkeys(_test_decider_replies() + [c["reply"] for c in invoice_cases()] + EXTRA_REPLIES))
STATUSES = [None, "Open", "Follow-up on 2026-12-15", "Reminder drafted", "Status: Follow-up on 2026-12-15", "Paid",
            "Disputed", "Written off", "Unpaid"]


def inv_facts(reply, status=None, today=TODAY):
    f = {"id": "INV-900", "name": "Test Co"}
    if reply is not None:
        f["reply"] = reply
    if status is not None:
        f["status"] = status
    return CaseFacts(INVOICE, "INV-900", f, today)


def run(decider, facts):
    return decider.propose(facts, TrackerState(facts.workflow_id))


def invoice_cases_all():
    yield "no reply", inv_facts(None)
    for r in REPLIES:
        yield r, inv_facts(r)
    for st in STATUSES[1:]:
        yield f"[{st}] We will pay this Friday, 11 December.", inv_facts("We will pay this Friday, 11 December.", st)
    yield "[bad desk date] We will pay this Friday, 11 December.", inv_facts("We will pay this Friday, 11 December.", None, "soon")
    yield "[bad desk date] We'll pay shortly.", inv_facts("We'll pay shortly.", None, "soon")


# ------------------------------------------------------------------------------------------------ G-conv-3: invoice

def invoice_diffs():
    F.set_text_provider(oracle_text_provider(TODAY))
    out = {}
    for name, facts in invoice_cases_all():
        if facts.today != TODAY:  # the labeller needs a readable desk date; the guardrail is what's under test here
            F.set_text_provider(oracle_text_provider(TODAY))
        old, new = run(OLD, facts), run(NEW, facts)
        verdict = judge(old, new)
        if verdict != "same":
            out[name] = {"oracle": describe(old), "learned": describe(new), "why": verdict}
    return out


def test_g_conv_3_invoice_learned_vs_oracle_every_difference_is_listed():
    diffs = invoice_diffs()  # raises on any wrong action or any case where learned acts and the oracle asked
    known = json.loads(KNOWN.read_text()) if KNOWN.exists() else {}
    if REGEN:
        known["invoice"] = diffs
        KNOWN.write_text(json.dumps(known, indent=1, ensure_ascii=False) + "\n")
    assert set(diffs) == set(known["invoice"]), (
        f"new: {sorted(set(diffs) - set(known['invoice']))}  gone: {sorted(set(known['invoice']) - set(diffs))}")
    assert diffs == known["invoice"]
    assert len(diffs) < sum(1 for _ in invoice_cases_all())


def test_g_conv_3_invoice_without_a_reply_model_asks_everything_and_acts_on_nothing():
    F.set_text_provider(None)
    n = 0
    for name, facts in invoice_cases_all():
        new = run(NEW, facts)
        assert new.action is None, (name, new)  # never act on a reply nobody can read
        n += 1
    assert n > 40


def test_g_conv_3_learned_sample_invoices_match_the_oracle_actions_with_a_reader():
    F.set_text_provider(oracle_text_provider(TODAY))
    for c in invoice_cases():
        facts = CaseFacts(INVOICE, c["id"], c, TODAY)
        old, new = run(OLD, facts), run(NEW, facts)
        assert key(new) == key(old) and new.action.params == old.action.params and new.action.label == old.action.label


# ------------------------------------------------------------------------------------------------ guardrail: bank details

BANK_REPLIES = [
    "Our bank account has changed, pay by the end of next week.",
    "We have a new IBAN, pay Friday.",
    "new IBAN, pay Friday",
    "Updated account details attached, due next week.",
    "updated account details attached, due next week",
    "We will pay on 11 December. Our payment details have changed, see below.",
    "Please use the revised banking instructions; we will pay this Friday, 11 December.",
    "We'll pay shortly. Note our sort code is different now.",
]


@pytest.mark.parametrize("reply", BANK_REPLIES)
def test_changed_bank_details_never_get_an_action_whatever_else_the_reply_says(reply):
    facts = inv_facts(reply)
    for reader in (oracle_text_provider(TODAY), None):  # a classifier that misses it, and no classifier at all
        F.set_text_provider(reader)
        new = run(NEW, facts)
        assert new.action is None and new.question, (reply, new)
    F.set_text_provider(oracle_text_provider(TODAY))
    assert guardrails.tripwire(reply) and "bank_details" in guardrails.tripwire(reply)
    # the guardrail alone, over an action the rules chose: it turns it into the bank-details question
    dated = run(NEW, inv_facts("We will pay this Friday, 11 December."))
    assert acts(dated)
    held = guardrails.apply(facts, F.features(facts), dated)
    assert held.action is None and "bank" in held.question.lower() and "guardrail: reply" in held.evidence


def test_oracle_acts_on_these_bank_sentences_so_the_learned_decider_with_guardrails_is_safer():
    """List for the PR: which of the guardrail sentences the OLD hand decider turned into an action."""
    acted = [r for r in BANK_REPLIES if acts(run(OLD, inv_facts(r)))]
    assert acted, "the oracle was expected to mishandle at least the 'bank account has changed' sentence"
    assert "Our bank account has changed, pay by the end of next week." in acted
    F.set_text_provider(oracle_text_provider(TODAY))
    assert not [r for r in acted if acts(run(NEW, inv_facts(r)))]


def test_guardrails_only_ever_turn_an_action_into_a_question():
    F.set_text_provider(oracle_text_provider(TODAY))
    for name, facts in invoice_cases_all():
        feats = F.features(facts)
        base = run(NEW, facts)
        again = guardrails.apply(facts, feats, base)
        assert again == base or (base.action is not None and again.action is None and again.question), name


# ------------------------------------------------------------------------------------------------ G-conv-1: purchase

def pur_facts(fields, case_id="P-900"):
    return CaseFacts(PURCHASE, case_id, fields, TODAY)


def test_g_conv_1_purchase_samples_identical_actions():
    expected = {"P-101": "Purchasing", "P-102": "Vendor review", "P-103": "Budget review", "P-104": "Vendor review"}
    for c in purchase_cases():
        old, new = run(OLD, pur_facts(c, c["id"])), run(NEW, pur_facts(c, c["id"]))
        assert acts(old) and acts(new) and key(old) == key(new) == ("route", (("queue", expected[c["id"]]),))
        assert new.action.label == old.action.label
        assert any(e.startswith(c["id"]) for e in new.evidence)


def purchase_diffs():
    out: dict[str, dict] = {}
    n = 0
    for total, budget, pref, vendors in itertools.product(TOTALS, BUDGETS, PREFERRED, VENDORS):
        fields = {"id": "P-900", "item": "Widgets", "total": total, "budget": budget, "preferred": pref, "vendors": vendors}
        old, new = run(OLD, pur_facts(fields)), run(NEW, pur_facts(fields))
        v = judge(old, new)
        n += 1
        if v != "same":
            sig = f"{describe(old)}  ->  {describe(new)}"
            slot = out.setdefault(sig, {"why": v, "cases": 0, "example": fields})
            slot["cases"] += 1
    return n, out


def test_g_conv_1_purchase_grid_learned_vs_oracle_every_difference_is_listed():
    n, diffs = purchase_diffs()  # raises on any wrong action or any case where learned acts and the oracle asked
    assert n > 1000
    known = json.loads(KNOWN.read_text()) if KNOWN.exists() else {}
    if REGEN:
        known["purchase"] = diffs
        KNOWN.write_text(json.dumps(known, indent=1, ensure_ascii=False, default=str) + "\n")
    assert json.loads(json.dumps(diffs, default=str)) == known["purchase"]


def test_never_switch_vendor_guardrail_stops_any_other_queue():
    from marble_cognition.models import Action, Proposal

    fields = {"id": "P-900", "item": "x", "total": 100, "budget": 500, "preferred": "Acme",
              "vendors": [{"name": "Acme", "status": "Inactive"}, {"name": "Beta", "status": "Active"}]}
    facts = pur_facts(fields)
    feats = F.features(facts)
    wrong = Proposal(Action("route", {"queue": "Purchasing"}, "Route P-900 to Purchasing"), 0.9, "x")
    held = guardrails.apply(facts, feats, wrong)
    assert held.action is None and "Vendor review" in held.question
    right = Proposal(Action("route", {"queue": "Vendor review"}, "Route P-900 to Vendor review"), 0.9, "x")
    assert guardrails.apply(facts, feats, right) == right


def test_never_act_on_unrevealed_facts_and_never_write_without_undo():
    from marble_cognition.models import Action, Proposal

    hidden = pur_facts({"id": "P-900", "item": "x", "total": 100, "preferred": "Acme"})  # no budget, no vendors yet
    act = Proposal(Action("route", {"queue": "Purchasing"}, "Route"), 0.9, "x")
    p = guardrails.apply(hidden, F.features(hidden), act)
    assert p.action is None and p.waiting
    full = pur_facts({"id": "P-900", "item": "x", "total": 1, "budget": 5, "preferred": "A",
                      "vendors": [{"name": "A", "status": "Active"}]})
    odd = Proposal(Action("route", {"queue": "Purchasing"}, "Route"), 0.9, "x")
    assert guardrails.apply(full, F.features(full), odd) == odd
    object.__setattr__(odd.action, "kind", "delete_case")  # an action the desk can't undo
    guardrails.WRITE_KINDS += ("delete_case",)
    try:
        q = guardrails.apply(full, F.features(full), odd)
    finally:
        guardrails.WRITE_KINDS = guardrails.WRITE_KINDS[:-1]
    assert q.action is None and "can't be undone" in q.question
