from datetime import date

import pytest

from marble_cognition import decider as D
from marble_cognition.dates import find_dates, next_business_day
from marble_cognition.decider import (PURCHASE_RULES, LLMDecider, RuleDecider, demo_feedback, make_decider,
                                      merge_stricter)
from marble_cognition.models import INVOICE, PURCHASE, CaseFacts, TrackerState
from marble_cognition.traces import invoice_cases, load_all, purchase_cases

TODAY = "2026-12-07"  # Monday
RD = RuleDecider()


def inv(reply, **extra):
    fields = {"id": "INV-900", "name": "Test Co", **({"reply": reply} if reply is not None else {}), **extra}
    return RD.propose(CaseFacts(INVOICE, "INV-900", fields, TODAY), TrackerState(INVOICE))


def pur(total=100, budget=500, preferred="Acme", vendors=None):
    vendors = [{"name": "Acme", "status": "Active"}] if vendors is None else vendors
    f = {"id": "P-900", "item": "Widgets", "total": total, "budget": budget, "preferred": preferred, "vendors": vendors}
    return RD.propose(CaseFacts(PURCHASE, "P-900", f, TODAY), TrackerState(PURCHASE))


# ---------------------------------------------------------------- the six sample cases

def test_inv_118_draft_reminder():
    c = invoice_cases()[0]
    p = RD.propose(CaseFacts(INVOICE, c["id"], c, TODAY), TrackerState(INVOICE))
    assert p.action and p.action.kind == "draft_reminder"
    assert "INV-118" in p.action.params["body"] and "Alder Studio" in p.action.params["body"]
    assert p.confidence >= 0.8 and any("soon" in e or "looking into" in e for e in p.evidence)


def test_inv_204_schedule_follow_up():
    c = invoice_cases()[1]
    p = RD.propose(CaseFacts(INVOICE, c["id"], c, TODAY), TrackerState(INVOICE))
    assert p.action and p.action.kind == "schedule_follow_up"
    assert p.action.params == {"date": "2026-12-14"}
    assert p.action.label == "Schedule follow-up for Mon 14 Dec"
    assert p.confidence >= 0.8 and p.question is None
    assert any("Friday, 11 December" in e for e in p.evidence)


EXPECTED_QUEUE = {"P-101": "Purchasing", "P-102": "Vendor review", "P-103": "Budget review", "P-104": "Vendor review"}


@pytest.mark.parametrize("case", purchase_cases(), ids=lambda c: c["id"])
def test_purchase_samples(case):
    p = RD.propose(CaseFacts(PURCHASE, case["id"], case, TODAY), TrackerState(PURCHASE))
    assert p.action and p.action.kind == "route"
    assert p.action.params == {"queue": EXPECTED_QUEUE[case["id"]]}
    assert p.confidence >= 0.8 and p.question is None
    assert any(e.startswith(case["id"]) for e in p.evidence), "should cite the demo the rule came from"


def test_rules_agree_with_demo_receipts():
    """Each rule's queue matches the expected_receipt of every demo it claims as its source."""
    _, rollouts = load_all()[PURCHASE]
    receipts = {r.id: r.expected_receipt for r in rollouts}
    for rule in PURCHASE_RULES:
        for demo in rule.source:
            assert receipts[demo].endswith(rule.queue), (rule.id, demo)
    assert set(demo_feedback()) == {"P-101", "P-102", "P-103", "P-104"}


# ---------------------------------------------------------------- invoice edge cases

@pytest.mark.parametrize("reply,issue", [
    ("We dispute this invoice; the work was not completed.", "dispute"),
    ("We never received this invoice. Can you check?", "not_received"),
    ("This was already paid on 2 December, please check your records.", "already_paid"),
    ("Could you send a copy of the invoice? We will pay this Friday.", "copy"),
    ("The amount is wrong, we were quoted £400.", "wrong_amount"),
    ("We can pay half now and the rest next month.", "partial"),
    ("Jane has left the company; please email accounts@testco.example instead.", "contact_change"),
    ("Please note our new bank details before you send anything.", "bank_details"),
    ("Sorry, cash flow is tight and we are unable to pay at the moment.", "cant_pay"),
])
def test_issues_abstain_with_specific_question(reply, issue):
    p = inv(reply)
    assert p.action is None and p.question and p.confidence < 0.5
    assert f"issue: {issue}" in p.evidence
    assert "INV-900" in p.question


def test_no_reply_yet_asks_to_read_first():
    p = inv(None)
    assert p.action is None and p.question == "Read the latest reply first?" and p.confidence <= 0.3


def test_past_date_asks():
    p = inv("We will pay on 3 December.")
    assert p.action is None and "passed" in p.question


def test_weekday_mismatch_lowers_confidence_and_asks():
    p = inv("We will pay on Thursday 11 December.")  # 11 Dec 2026 is a Friday
    assert p.action and p.action.params["date"] == "2026-12-14"
    assert p.confidence < 0.5 and "Friday" in p.question


def test_next_tuesday_is_ambiguous():
    p = inv("We will pay next Tuesday.")
    assert p.action.kind == "schedule_follow_up"
    assert p.action.params["date"] == "2026-12-16"  # Tue 15 Dec -> Wed 16 Dec
    assert p.confidence < 0.8 and "Tue 8 Dec" in p.question


@pytest.mark.parametrize("reply,follow", [
    ("Payment will go out Friday 11 Dec.", "2026-12-14"),
    ("We'll settle on 11/12.", "2026-12-14"),
    ("We'll pay on the 15th.", "2026-12-16"),
    ("We'll pay tomorrow.", "2026-12-09"),
    ("It will be paid by the end of the week.", "2026-12-14"),
    ("We will pay by Friday.", "2026-12-14"),
    ("Paying on 2026-12-24.", "2026-12-28"),  # Thu 24 -> Fri 25 is Christmas -> Mon 28
    ("We will pay on 5 January.", "2027-01-06"),  # year rolls forward
])
def test_concrete_dates(reply, follow):
    p = inv(reply)
    assert p.action and p.action.kind == "schedule_follow_up", p
    assert p.action.params["date"] == follow


def test_hedged_date_lower_confidence():
    firm, hedged = inv("We will pay on 11 December."), inv("We hope to pay on 11 December.")
    assert hedged.action.params == firm.action.params and hedged.confidence < firm.confidence


def test_conditional_date_asks():
    p = inv("Once the director signs off we will pay on 11 December.")
    assert p.action.kind == "schedule_follow_up" and p.confidence < 0.8 and "conditional" in p.question


def test_vague_and_no_date_give_reminder():
    assert inv("We'll pay shortly.").action.kind == "draft_reminder"
    p = inv("Thanks for your email.")
    assert p.action.kind == "draft_reminder" and p.confidence < 0.8


def test_already_actioned_status_asks():
    p = inv("We will pay this Friday, 11 December.", status="Follow-up scheduled")
    assert p.action is None


def test_please_contact_me_is_not_a_contact_change():
    p = inv("We will pay this Friday, 11 December. Please contact me if you need anything.")
    assert p.action and p.action.kind == "schedule_follow_up"


# ---------------------------------------------------------------- purchase edge cases

def test_budget_equal_total_is_purchasing_on_boundary():
    p = pur(total=500, budget=500)
    assert p.action.params["queue"] == "Purchasing" and p.confidence == 0.8


def test_preferred_missing_from_list_goes_to_vendor_review():
    p = pur(preferred="Acme", vendors=[{"name": "Other", "status": "Active"}])
    assert p.action.params["queue"] == "Vendor review" and "Other" in p.rationale


def test_inactive_never_switches_to_alternate():
    p = pur(vendors=[{"name": "Acme", "status": "inactive"}, {"name": "Beta", "status": "Active"}])
    assert p.action.params["queue"] == "Vendor review" and "don't switch" in p.rationale


def test_both_rules_fire_vendor_first_low_confidence():
    p = pur(total=900, budget=500, vendors=[{"name": "Acme", "status": "Inactive"}])
    assert p.action.params["queue"] == "Vendor review"
    assert p.confidence < 0.8 and "Budget review" in p.question
    assert "rule over_budget" in p.evidence and "rule preferred_inactive" in p.evidence


def test_money_strings_parse():
    assert pur(total="£1,200", budget="1000").action.params["queue"] == "Budget review"


def test_unparseable_abstains():
    p = pur(total="tbc")
    assert p.action is None and p.question and "total" in p.question


def test_unknown_vendor_status_abstains():
    p = pur(vendors=[{"name": "Acme", "status": "Pending"}])
    assert p.action is None and p.question


def test_no_preferred_abstains():
    p = pur(preferred=None)
    assert p.action is None


# ---------------------------------------------------------------- dates helper

def test_next_business_day_skips_weekend():
    assert next_business_day(date(2026, 12, 11)) == date(2026, 12, 14)


def test_sat_as_verb_is_not_saturday():
    assert find_dates("It sat in our inbox; we'll pay soon.", date(2026, 12, 7)) == []


# ---------------------------------------------------------------- LLM backend (no network)

class FakeClient:
    def __init__(self, content=None, exc=None):
        self.content, self.exc, self.calls = content, exc, 0
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.calls += 1
        if self.exc:
            raise self.exc
        msg = type("M", (), {"content": self.content})
        return type("R", (), {"choices": [type("C", (), {"message": msg})]})


def _inv204():
    c = invoice_cases()[1]
    return CaseFacts(INVOICE, c["id"], c, TODAY)


def test_llm_abstain_makes_stricter():
    d = LLMDecider(client=FakeClient('{"decision": "abstain", "question": "Confirm the date?", "reason": "x"}'))
    p = d.propose(_inv204(), TrackerState(INVOICE))
    assert p.action is None and p.question == "Confirm the date?" and p.confidence <= 0.4


def test_llm_agree_or_garbage_keeps_rules():
    base = RD.propose(_inv204(), TrackerState(INVOICE))
    for content in ('{"decision": "agree"}', '{"decision": "route", "queue": "Purchasing"}', "not json"):
        assert LLMDecider(client=FakeClient(content)).propose(_inv204(), TrackerState(INVOICE)) == base


def test_llm_error_falls_back():
    base = RD.propose(_inv204(), TrackerState(INVOICE))
    assert LLMDecider(client=FakeClient(exc=RuntimeError("boom"))).propose(_inv204(), TrackerState(INVOICE)) == base


def test_llm_not_called_when_rules_abstain():
    fc = FakeClient('{"decision": "agree"}')
    LLMDecider(client=fc).propose(CaseFacts(INVOICE, "X", {"id": "X"}, TODAY), TrackerState(INVOICE))
    assert fc.calls == 0


def test_merge_never_adds_action():
    abstain = inv(None)
    assert merge_stricter(abstain, {"decision": "agree"}) == abstain


def test_make_decider(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert isinstance(make_decider(), RuleDecider)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("MARBLE_DECIDER", "rules")
    assert isinstance(make_decider(), RuleDecider)
    monkeypatch.delenv("MARBLE_DECIDER")
    monkeypatch.setattr(D, "llm_available", lambda: True)
    assert isinstance(make_decider(), LLMDecider)


def test_unknown_workflow_abstains():
    p = RD.propose(CaseFacts("other", "X", {}, TODAY), TrackerState("other"))
    assert p.action is None and p.question
