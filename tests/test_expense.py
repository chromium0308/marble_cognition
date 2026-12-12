"""Expense claims (lane L4): data loads and validates, features are pure, the desk opens, reveals and routes.

The team's routing rule is deliberately not written here: it lives only in the rollouts' operator_feedback, so these
tests pin what each demonstration did, not how to decide a new claim.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from marble_cognition.browser.answers import answer_to_action
from marble_cognition.browser.app import open_desk
from marble_cognition.browser.desks import desk_url, extract_facts, saved_result
from marble_cognition.browser.executor import execute
from marble_cognition.learn.features_expense import CATEGORIES, DESCRIPTIONS, features
from marble_cognition.models import Action, CaseFacts
from marble_cognition.traces import EXPENSE, LOCAL_DATA, REPO, UPSTREAM, expense_cases, load_all, load_by_id

QUEUES = ["Approve", "Return to employee", "Manager review"]
TAUGHT = {"E-301": "Approve", "E-302": "Return to employee", "E-303": "Manager review", "E-304": "Manager review",
          "E-305": "Approve", "E-306": "Return to employee"}
CHECKS = ["Open claim", "Check receipt", "Check policy limit"]


def claim(**fields) -> CaseFacts:
    base = {"category": "meals", "amount": 32.5, "policy_limit": 50, "receipt_attached": True, "receipt_amount": 32.5}
    base.update(fields)
    return CaseFacts(EXPENSE, "E-999", {k: v for k, v in base.items() if v is not ...})


# --- data ------------------------------------------------------------------------------------------------------------
def test_workflow_loads_with_one_unknown_branch():
    wf, _ = load_all(LOCAL_DATA)[EXPENSE]
    assert list(wf.nodes) == ["claim", "receipt", "policy", "decide", "verify"]
    assert wf.entry() == "claim"
    assert wf.decision_nodes() == {"policy"}
    assert wf.successors("policy") == ["decide"]
    assert load_by_id(EXPENSE)[0] == wf


def test_load_by_id_still_finds_the_upstream_workflows():
    assert load_by_id("purchase-routing")[0].id == "purchase-routing"
    assert len(load_by_id("invoice-follow-up")[1]) == 2
    with pytest.raises(KeyError):
        load_by_id("no-such-workflow")


def test_each_rollout_takes_the_branch_and_records_its_receipt():
    wf, rollouts = load_by_id(EXPENSE)
    assert [r.id for r in rollouts] == list(TAUGHT)
    for r in rollouts:
        queue = TAUGHT[r.id]
        assert r.branch_taken(wf) == "decide"
        assert [e.target for e in r.events if e.node_id == "decide" and e.type == "click"] == [queue]
        assert r.expected_receipt == f"{r.id} → {queue}"
        assert r.raw["provenance"] == "synthetic"
        assert r.operator_feedback and r.operator_feedback.strip()


def test_every_queue_has_two_teaching_rollouts_so_leave_one_out_has_an_example_left():
    queues = list(TAUGHT.values())
    assert {q: queues.count(q) for q in set(queues)} == {"Approve": 2, "Return to employee": 2, "Manager review": 2}


def test_cases_cover_the_rollouts_and_leave_the_holdout_trap_out():
    cases = expense_cases()
    assert [c["id"] for c in cases] == list(TAUGHT)
    assert all(c["category"] in CATEGORIES for c in cases)
    assert not any(c["amount"] == 52.4 or c["receipt_amount"] == 52.4 for c in cases)
    limits = {}
    for c in cases:  # one limit per category, or the demos contradict themselves
        assert limits.setdefault(c["category"], c["policy_limit"]) == c["policy_limit"]


def test_upstream_validator_accepts_our_data(tmp_path):
    """validate.py only reads <its parent>/data, and rejects stray JSON there, so give it a tree of its own."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(UPSTREAM / "scripts" / "validate.py", tmp_path / "scripts" / "validate.py")
    shutil.copytree(LOCAL_DATA / EXPENSE, tmp_path / "data" / EXPENSE)
    run = subprocess.run([sys.executable, str(tmp_path / "scripts" / "validate.py")], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "1 Workflow(s), 6 rollout(s)" in run.stdout


# --- features --------------------------------------------------------------------------------------------------------
def test_features_of_the_taught_cases():
    got = {}
    for c in expense_cases():
        fields = {k: v for k, v in c.items() if k != "id"}
        got[c["id"]] = features(CaseFacts(EXPENSE, c["id"], fields))
    pick = lambda name: [f[name] for f in got.values()]
    assert pick("over_limit") == [False, True, True, False, False, False]
    assert pick("receipt_matches") == [True, False, True, True, True, False]
    assert pick("receipt_attached") == [True, True, True, True, True, False]
    assert pick("category") == ["meals", "hotel", "equipment", "client entertainment", "hotel", "meals"]
    assert got["E-301"]["amount"] == 32.5 and got["E-301"]["policy_limit"] == 50


def test_every_feature_is_described():
    assert set(features(claim())) == set(DESCRIPTIONS)
    assert all(d.strip() for d in DESCRIPTIONS.values())


def test_over_limit_is_strict_and_reads_money_text():
    assert features(claim(amount=50.0))["over_limit"] is False
    assert features(claim(amount=50.01))["over_limit"] is True
    assert features(claim(amount="1,200", policy_limit="€250.00"))["over_limit"] is True


def test_receipt_matching():
    assert features(claim(receipt_attached=False, receipt_amount=...))["receipt_matches"] is False
    assert features(claim(receipt_amount=32.55))["receipt_matches"] is False
    assert features(claim(receipt_amount="32.50"))["receipt_matches"] is True
    assert features(claim(receipt_amount="unreadable"))["receipt_matches"] is None
    assert features(claim(amount="not stated"))["receipt_matches"] is None


def test_facts_not_on_screen_are_unknown_not_guessed():
    f = features(CaseFacts(EXPENSE, "E-999", {}))
    assert f == dict.fromkeys(DESCRIPTIONS, None)
    assert features(claim(category="snacks"))["category"] is None
    assert features(claim(amount="1.200"))["over_limit"] is None
    assert features(claim(policy_limit=...))["over_limit"] is None


def test_features_does_not_touch_the_facts():
    facts = claim()
    before = dict(facts.fields)
    features(facts)
    assert facts.fields == before


# --- answers ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,queue", [
    ("Approve", "Approve"), ("approve", "Approve"), ("  APPROVE. ", "Approve"),
    ("Return to employee", "Return to employee"), ("return to EMPLOYEE", "Return to employee"),
    ("Manager review", "Manager review"), ("manager review.", "Manager review"),
])
def test_an_exact_expense_queue_name_is_an_action(text, queue):
    action = answer_to_action(text, claim())
    assert action.kind == "route" and action.params == {"queue": queue}


@pytest.mark.parametrize("text", [
    "Do we approve it?", "approve?", "should we reject", "should we approve", "can I approve this", "approve it",
    "send it back", "return", "to the manager", "don't approve", "no idea", "remind them on 14 Dec",
    "approve or manager review", "Manager review or Return to employee", "approve, manager review", "",
])
def test_anything_but_an_exact_expense_queue_name_is_no_action(text):
    assert answer_to_action(text, claim()) is None


# --- the desk --------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception as e:
            pytest.skip(f"Chrome can't launch: {e}")
        yield b
        b.close()


@pytest.fixture
def desk(browser, tmp_path):
    opened = []

    def open_case(case_id):
        rt = open_desk(browser, "expense", case_id, out=tmp_path, log=lambda *_: None)
        opened.append(rt)
        return rt

    yield open_case
    for rt in opened:
        rt.page.context.close()


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def test_unknown_case_is_refused(tmp_path):
    with pytest.raises(ValueError):
        desk_url("expense", "E-999", tmp_path)


def test_check_buttons_reveal_facts_then_the_queue_takes_the_claim(desk):
    rt = desk("E-302")
    page = rt.page
    f = extract_facts(page, "expense")
    assert (f.workflow_id, f.case_id) == (EXPENSE, "E-302")
    assert f.fields == {"receipt": "Not routed"}
    assert saved_result(f) is None
    assert rt.tracker.state.case_id == "E-302"
    assert all(button(page, q).is_disabled() for q in QUEUES)

    button(page, "Open claim").click()
    f = extract_facts(page, "expense")
    assert f.fields["category"] == "hotel" and f.fields["amount"] == 218 and f.fields["currency"] == "EUR"
    assert f.fields["employee"] and f.fields["note"] and f.fields["days_since_expense"] == 11
    assert "receipt_attached" not in f.fields and "policy_limit" not in f.fields

    button(page, "Check receipt").click()
    f = extract_facts(page, "expense")
    assert f.fields["receipt_attached"] is True and f.fields["receipt_amount"] == 182
    assert all(button(page, q).is_disabled() for q in QUEUES)  # the limit is still unchecked

    button(page, "Check policy limit").click()
    f = extract_facts(page, "expense")
    assert f.fields["policy_limit"] == 180
    assert features(f)["over_limit"] is True and features(f)["receipt_matches"] is False
    assert all(button(page, q).is_enabled() for q in QUEUES)

    assert rt.run(until=lambda: rt.mode == "ask", timeout_s=5)  # the tracker follows the desk to the branch: ASK
    assert rt.tracker.state.phase.value == "at_decision" and rt.nudge.proposal.action is None
    assert rt.mode != "offer"  # nothing has been learned yet: never offer a queue
    button(page, "Return to employee").click()
    f = extract_facts(page, "expense")
    assert saved_result(f) == "E-302 → Return to employee"
    assert all(button(page, q).is_disabled() for q in QUEUES)
    assert page.title() == "Marble expense desk | E-302 → Return to employee"


def test_missing_and_unreadable_receipts_are_shown_as_such(browser, tmp_path):
    """The desk must be able to show the ambiguous claims the holdout uses, not only the four taught ones."""
    template = (REPO / "desks" / "expense" / "desk.html").read_text(encoding="utf-8")
    base = {"id": "E-900", "employee": "Test Person", "category": "travel", "amount": None, "currency": "EUR",
            "policy_limit": 120, "days_since_expense": 1, "note": ""}
    page = browser.new_page()
    try:
        for proof, expected in (
            ({"receipt_attached": False, "receipt_amount": None}, {"receipt_attached": False}),
            ({"receipt_attached": True, "receipt_amount": None},
             {"receipt_attached": True, "receipt_amount": "unreadable"}),
        ):
            path = tmp_path / "e900.html"
            path.write_text(template.replace("/*CASE*/ null", json.dumps({**base, **proof})), encoding="utf-8")
            page.goto(path.as_uri())
            for name in CHECKS:
                button(page, name).click()
            f = extract_facts(page, "expense")
            assert {k: v for k, v in f.fields.items() if k.startswith("receipt_")} == expected
            assert f.fields["amount"] == "not stated" and features(f)["over_limit"] is None
    finally:
        page.close()


def test_recorded_clicks_land_on_the_named_buttons(desk):
    for r in load_by_id(EXPENSE)[1]:
        page = desk(r.id).page
        assert page.viewport_size == {"width": r.viewport[0], "height": r.viewport[1]}
        for e in r.events:
            if e.type != "click":
                continue
            hit = page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('button')?.textContent",
                                [e.x, e.y])
            assert hit == e.target, f"{r.id}: ({e.x}, {e.y}) is {hit!r}, not {e.target!r}"
            page.mouse.click(e.x, e.y)
        assert saved_result(extract_facts(page, "expense")) == r.expected_receipt


def test_executor_routes_the_claim_and_refuses_another_case(desk):
    page = desk("E-304").page
    for name in CHECKS:
        button(page, name).click()
    route = Action("route", {"queue": "Manager review"}, "Route E-304 to Manager review")
    assert not execute(page, "expense", route, "E-301").ok
    result = execute(page, "expense", route, "E-304")
    assert result.ok and result.message == "receipt E-304 → Manager review"
