from datetime import date

import pytest

from marble_cognition import decider as D
from marble_cognition.dates import find_dates, next_business_day
from oracle.old_decider import OldRuleDecider, oracle_text_provider

from marble_cognition.decider import LLMDecider, RuleDecider, demo_feedback, make_decider, merge_stricter
from marble_cognition.learn import features as F
from marble_cognition.learn.team import team_ruleset
from marble_cognition.models import INVOICE, PURCHASE, CaseFacts, TrackerState
from marble_cognition.traces import invoice_cases, load_all, purchase_cases

TODAY = "2026-12-07"  # Monday
RD = RuleDecider()


OLD = OldRuleDecider()


@pytest.fixture(autouse=True)
def reader():
    """No trained reply model is committed, so wherever the learned decider reads a reply here it uses the old regexes
    (``oracle_text_provider``) as a stand-in for a perfect classifier."""
    F.set_text_provider(oracle_text_provider(TODAY))
    yield
    F.set_text_provider(None)


def inv(reply, **extra):
    """The ORACLE's answer: these invoice cases pin the old hand-written decider. How the learned decider compares is
    tests/test_convert_oracle.py (G-conv-3)."""
    fields = {"id": "INV-900", "name": "Test Co", **({"reply": reply} if reply is not None else {}), **extra}
    return OLD.propose(CaseFacts(INVOICE, "INV-900", fields, TODAY), TrackerState(INVOICE))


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
    assert p.confidence == 0.7 and p.rule_id == "vague_reminder" and "demo-01" in p.evidence  # one demo: ask first


def test_inv_204_schedule_follow_up():
    c = invoice_cases()[1]
    p = RD.propose(CaseFacts(INVOICE, c["id"], c, TODAY), TrackerState(INVOICE))
    assert p.action and p.action.kind == "schedule_follow_up"
    assert p.action.params == {"date": "2026-12-14"}
    assert p.action.label == "Schedule follow-up for Mon 14 Dec"
    assert p.confidence == 0.7 and p.question is None and p.rule_id == "dated_follow_up"  # one demo: the policy asks first
    assert any("Friday, 11 December" in e for e in p.evidence)


@pytest.mark.parametrize("i", [0, 1])
def test_no_reply_model_means_the_sample_invoices_are_asked_never_acted_on(i):
    F.set_text_provider(None)  # what runs today: no trained model, every text feature is UNKNOWN
    c = invoice_cases()[i]
    p = RD.propose(CaseFacts(INVOICE, c["id"], c, TODAY), TrackerState(INVOICE))
    assert p.action is None and p.question and "no trained reply model" in p.question


EXPECTED_QUEUE = {"P-101": "Purchasing", "P-102": "Vendor review", "P-103": "Budget review", "P-104": "Vendor review"}


@pytest.mark.parametrize("case", purchase_cases(), ids=lambda c: c["id"])
def test_purchase_samples(case):
    p = RD.propose(CaseFacts(PURCHASE, case["id"], case, TODAY), TrackerState(PURCHASE))
    assert p.action and p.action.kind == "route"
    assert p.action.params == {"queue": EXPECTED_QUEUE[case["id"]]}
    # evidence-derived confidence: P-102 and P-104 support the vendor rule (0.82); P-101 and P-103 stand alone (0.70, so ask)
    assert p.confidence == (0.82 if case["id"] in ("P-102", "P-104") else 0.7) and p.question is None
    assert any(e.startswith(case["id"]) for e in p.evidence), "should cite the demo the rule came from"


def test_rules_agree_with_demo_receipts():
    """Each rule's queue matches the expected_receipt of every demo it claims as its source."""
    _, rollouts = load_all()[PURCHASE]
    receipts = {r.id: r.expected_receipt for r in rollouts}
    for rule in team_ruleset(PURCHASE).rules:
        for demo in rule.source:
            assert receipts[demo].endswith(rule.action.params["queue"]), (rule.id, demo)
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
    ("Paying on 2026-12-24.", "2026-12-29"),  # Thu 24 -> 25 Christmas, 26-27 weekend, 28 substitute -> Tue 29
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
    assert p.action.params["queue"] == "Purchasing" and p.confidence == 0.7  # one demo (P-101): ask, never offer


def test_preferred_missing_from_list_goes_to_vendor_review():
    # difference from the old rules (listed in tests/test_convert_oracle.py): no demo shows a vendor missing from the list,
    # so no rule covers it. The old rules offered vendor review at 0.75 (the policy asked); now it asks outright.
    p = pur(preferred="Acme", vendors=[{"name": "Other", "status": "Active"}])
    assert p.action is None and p.question


def test_inactive_never_switches_to_alternate():
    p = pur(vendors=[{"name": "Acme", "status": "inactive"}, {"name": "Beta", "status": "Active"}])
    assert p.action.params["queue"] == "Vendor review" and "not approval to switch" in p.rationale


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


# ---------------------------------------------------------------- review fixes (#15)

@pytest.mark.parametrize("status", ["Follow-up on 2026-12-15", "Reminder drafted", "Status: Follow-up on 2026-12-15"])
def test_desk_saved_statuses_are_already_handled(status):
    p = inv("We will pay this Friday, 11 December.", status=status)
    assert p.action is None and p.confidence <= 0.3
    assert p.question.startswith("Already handled: ") and p.question.endswith("Change it?")
    assert "Status:" not in p.question


def test_open_status_still_decides():
    assert inv("We will pay this Friday, 11 December.", status="Open").action.kind == "schedule_follow_up"


@pytest.mark.parametrize("reply", [
    "Funds were transferred on Monday.",
    "We sent the money yesterday.",
    "Payment went out this morning.",
    "We wired it on Friday 4 December.",
    "We've transferred the funds.",
])
def test_past_tense_payment_is_already_paid(reply):
    p = inv(reply)
    assert p.action is None and "issue: already_paid" in p.evidence


def test_future_payment_wording_is_not_already_paid():
    p = inv("We will send the payment on Friday 11 December.")
    assert p.action and p.action.kind == "schedule_follow_up"


@pytest.mark.parametrize("reply", [
    "We will not pay this Friday, 11 December.",
    "Sorry, we won't be able to pay until 18 December.",
    "We can't pay by Friday.",
    "We do not expect to settle before 15 December.",
    "We are unlikely to pay soon.",
])
def test_negation_never_gives_confident_follow_up(reply):
    p = inv(reply)
    assert p.action is None and p.question and p.confidence < 0.5


def test_negation_in_other_clause_is_ignored():
    p = inv("Not a problem, we will pay this Friday, 11 December.")
    assert p.action and p.action.params["date"] == "2026-12-14" and p.confidence >= 0.8


@pytest.mark.parametrize("total,budget,queue", [
    ("1,200.50", 1000, "Budget review"),
    ("1.200,50", 1000, "Budget review"),
    ("1,234,567", "2.000.000", "Purchasing"),
    ("€12,50", 100, "Purchasing"),
    ("$1,200", 1000, "Budget review"),
    ("1,200", 1000, "Budget review"),  # no "." anywhere: comma = thousands (#19)
    ("€1,200", 1000, "Budget review"),
    ("€1,200", 1200, "Purchasing"),
])
def test_unambiguous_money(total, budget, queue):
    assert pur(total=total, budget=budget).action.params["queue"] == queue


@pytest.mark.parametrize("total", ["1.200", "€1.200", "1,2,3", "12..5", "-50", float("nan")])
def test_ambiguous_or_bad_money_abstains(total):
    p = pur(total=total)
    assert p.action is None and p.question


@pytest.mark.parametrize("status,queue", [(" ACTIVE ", "Purchasing"), ("inactive", "Vendor review")])
def test_vendor_status_exact_case_insensitive(status, queue):
    assert pur(vendors=[{"name": "Acme", "status": status}]).action.params["queue"] == queue


@pytest.mark.parametrize("status", ["Active - contract expired", "Active (pending)", "Inactive?", "Suspended", ""])
def test_vendor_status_not_exact_abstains(status):
    p = pur(vendors=[{"name": "Acme", "status": status}])
    assert p.action is None and "Acme" in p.question


def test_unknown_status_and_over_budget_abstains():
    assert pur(total=900, vendors=[{"name": "Acme", "status": "Active - contract expired"}]).action is None


def test_duplicate_preferred_conflicting_status_abstains():
    p = pur(vendors=[{"name": "Acme", "status": "Active"}, {"name": "acme", "status": "Inactive"}])
    assert p.action is None and "different statuses" in p.question


def test_duplicate_preferred_same_status_is_fine():
    p = pur(vendors=[{"name": "Acme", "status": "Active"}, {"name": "Acme", "status": "active"}])
    assert p.action.params["queue"] == "Purchasing"


T = date(2026, 12, 7)


@pytest.mark.parametrize("text,expected", [
    ("by end of month", date(2026, 12, 31)),
    ("by the end of the month", date(2026, 12, 31)),
    ("end of week", date(2026, 12, 11)),
    ("am 11.12.", date(2026, 12, 11)),
    ("am 11.12.2026", date(2026, 12, 11)),
    ("on 12/31", date(2026, 12, 31)),  # day/month impossible -> month/day
    ("on 31/12", date(2026, 12, 31)),
])
def test_find_dates_formats(text, expected):
    got = find_dates(text, T)
    assert [d.date for d in got] == [expected], got


def test_find_dates_accepts_iso_string_and_ignores_decimals():
    assert [d.date for d in find_dates("Friday 11 Dec", "2026-12-07")] == [date(2026, 12, 11)]
    assert find_dates("The total is 1.20 or 11.5", T) == []


def test_holidays_2026_2027():
    assert next_business_day(date(2026, 12, 24)) == date(2026, 12, 29)  # skips 25, 26/27 weekend, 28 substitute
    assert next_business_day(date(2026, 12, 31)) == date(2027, 1, 4)  # 1 Jan, weekend
    assert next_business_day(date(2027, 12, 24)) == date(2027, 12, 29)


# ---------------------------------------------------------------- #18/#19: not revealed vs unreadable

def test_comma_thousands_parse_as_whole_amounts():
    _parse_money = D._parse_money
    assert _parse_money("1,200") == 1200 and _parse_money("€1,200") == 1200 and _parse_money("12,5") == 12.5
    assert _parse_money("1.200") is None and _parse_money("€1.200") is None


def _pur_fields(**drop_or_set):
    f = {"id": "P-900", "item": "Widgets", "total": 100, "budget": 500, "preferred": "Acme",
         "vendors": [{"name": "Acme", "status": "Active"}]}
    for k, v in drop_or_set.items():
        if v is _DROP:
            f.pop(k)
        else:
            f[k] = v
    return RD.propose(CaseFacts(PURCHASE, "P-900", f, TODAY), TrackerState(PURCHASE))


_DROP = object()


def test_budget_not_revealed_waits_without_a_question():
    p = _pur_fields(budget=_DROP)
    assert p.action is None and p.question is None
    assert p.rationale == "Waiting: the budget isn't on screen yet"
    assert "None" not in p.rationale + "".join(p.evidence)


def test_budget_and_vendors_not_revealed_wait_together():
    p = _pur_fields(budget=_DROP, vendors=_DROP)
    assert p.action is None and p.question is None
    assert p.rationale == "Waiting: the budget and the vendor list aren't on screen yet"


def test_inactive_vendor_still_waits_for_the_budget():
    p = _pur_fields(budget=_DROP, vendors=[{"name": "Acme", "status": "Inactive"}])
    assert p.action is None and p.question is None and p.rationale.startswith("Waiting:")


@pytest.mark.parametrize("budget,phrase", [(None, "the budget (blank)"), ("", "the budget (blank)"),
                                           ("1.200", "the budget ('1.200' could be 1.2 or 1200)"),
                                           ("lots", "the budget ('lots' isn't a clear amount)")])
def test_visible_but_unreadable_budget_asks_in_plain_words(budget, phrase):
    p = _pur_fields(budget=budget)
    assert p.action is None and p.question and phrase in p.question
    assert "None" not in p.question


def test_waiting_abstain_is_silent_at_a_decision():
    from marble_cognition.models import Activity, Mode, Phase
    from marble_cognition.policy import QuietPolicy, is_waiting

    p = _pur_fields(budget=_DROP)
    assert is_waiting(p) and not is_waiting(_pur_fields(budget=None))
    st = TrackerState(PURCHASE, phase=Phase.AT_DECISION, node_id="vendor", case_id="P-900")
    n = QuietPolicy().decide(st, Activity(now_ms=10_000, ms_since_keystroke=None, ms_since_pointer=5000,
                                          focused_editable=False), p)
    assert n.mode is Mode.SILENT and n.reason == "Waiting: the budget isn't on screen yet"
    n = QuietPolicy().decide(st, Activity(now_ms=10_000, ms_since_keystroke=None, ms_since_pointer=5000,
                                          focused_editable=False), _pur_fields(budget=None))
    assert n.mode is Mode.ASK
