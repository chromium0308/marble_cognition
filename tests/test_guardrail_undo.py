"""Guardrail 4, never write without undo: what counts as undoable comes from the executor, not from a list in guardrails.py.

The runtime in this stack has no Do rung yet (the trust ladder is L7), so ``do_rung`` below stands in for it: it is what a
rung at Do must do, which is ask ``guardrails.apply(..., acting=True)`` and act only on what survives. A synthetic
non-undoable kind exists in this test only.
"""
import inspect

from marble_cognition import guardrails
from marble_cognition.browser import executor
from marble_cognition.learn import features as F
from marble_cognition.models import INVOICE, PURCHASE, Action, CaseFacts, Proposal

TODAY = "2026-12-07"


def do_rung(facts, proposal):
    """Trust at Do: the agent writes by itself, but only what the guardrails let through."""
    held = guardrails.apply(facts, F.features(facts), proposal, acting=True)
    return ("ask", held) if held.action is None else ("act", held)


def inv(status=None, **extra):
    f = {"id": "INV-1", "name": "Acme", "reply": "We will pay this Friday, 11 December.", **extra}
    if status:
        f["status"] = status
    return CaseFacts(INVOICE, "INV-1", f, TODAY)


FOLLOW = Proposal(Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up for Mon 14 Dec"), 0.9, "x")


def test_the_guardrail_has_no_write_list_of_its_own():
    src = inspect.getsource(guardrails)
    assert "UNDOABLE_KINDS" not in src and "WRITE_KINDS" not in src
    assert "executor" in src


def test_a_write_the_executor_cannot_restore_becomes_a_question_at_the_do_rung():
    synthetic = Proposal(Action("send_email", {}, "Send the reminder email"), 0.99, "x")  # not a kind the executor knows
    assert "send_email" not in executor.WRITES
    for facts in (inv(), inv("Follow-up on 2026-12-15", date="2026-12-15")):
        what, p = do_rung(facts, synthetic)
        assert what == "ask" and p.action is None and p.question and "guardrail: undo" in p.evidence


def test_routing_is_never_done_on_its_own_because_the_purchase_desk_locks_after_a_route():
    facts = CaseFacts(PURCHASE, "P-1", {"id": "P-1", "item": "x", "total": 1, "budget": 5, "preferred": "A",
                                        "vendors": [{"name": "A", "status": "Active"}]}, TODAY)
    route = Proposal(Action("route", {"queue": "Purchasing"}, "Route P-1 to Purchasing"), 0.95, "x")
    assert not executor.restorable("purchase", route.action, {"receipt": "Not routed"})
    what, p = do_rung(facts, route)
    assert what == "ask" and "can't be undone" in p.question
    assert guardrails.apply(facts, F.features(facts), route) == route  # an offer is still the person's click


def test_an_invoice_write_is_done_only_when_the_prior_saved_result_can_be_put_back():
    open_case = inv()  # prior state "Open": the desk can't go back to Open
    assert do_rung(open_case, FOLLOW)[0] == "ask"
    saved = inv("Follow-up on 2026-12-15", date="2026-12-15")  # prior is a saved result: re-saving it restores it
    assert executor.restorable("invoice", FOLLOW.action, {"status": "Follow-up on 2026-12-15", "date": "2026-12-15"})
    assert do_rung(saved, FOLLOW)[0] == "act"


def test_offers_still_pass_for_every_kind_the_executor_knows():
    for kind in executor.WRITES:
        a = Proposal(Action(kind, {"queue": "Purchasing"} if kind == "route" else {}, kind), 0.9, "x")
        facts = inv() if kind != "route" else CaseFacts(PURCHASE, "P-1", {"id": "P-1", "total": 1, "budget": 5, "preferred": "A",
                                                       "vendors": [{"name": "A", "status": "Active"}]}, TODAY)
        assert guardrails.apply(facts, F.features(facts), a).action is not None


def test_guardrail_fails_closed_when_the_executor_cannot_be_read(monkeypatch):
    monkeypatch.setattr(guardrails, "_executor", lambda: None)
    assert guardrails.apply(inv(), F.features(inv()), FOLLOW).action is None
