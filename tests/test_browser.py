"""Browser lane: facts extraction, event normalisation, overlay keys and the accept->execute->verify loop.

Runs a real headless Chrome against Marble's unmodified desks, with fake tracker/decider/policy so it does not
depend on the other lanes. Skips if Chrome can't launch.
"""
from __future__ import annotations

import re
from dataclasses import replace

import pytest

from marble_cognition.browser.answers import answer_to_action
from marble_cognition.browser.app import open_desk
from marble_cognition.browser.desks import extract_facts
from marble_cognition.browser.executor import execute
from marble_cognition.browser.overlay import normalise_event, overlay_state
from marble_cognition.models import INVOICE, PURCHASE, Action, CaseFacts, Mode, Nudge, Phase, Proposal, TrackerState

FOLLOW = Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up for Mon 14 Dec")


# --- fakes ---------------------------------------------------------------------------------------------------------
class FakeTracker:
    def __init__(self, workflow_id=INVOICE):
        self.workflow_id, self.seen = workflow_id, []
        self._state = TrackerState(workflow_id)

    def reset(self, case_id=None):
        self._state = TrackerState(self.workflow_id, case_id=case_id)

    def observe(self, event):
        self.seen.append(event)
        if m := re.match(r"^((?:INV|P)-\d+) · ", event.target):
            self.reset(m.group(1))
        s = self._state
        if event.target in ("Read latest reply", "Inspect vendors"):
            s.phase = Phase.AT_DECISION
        elif event.type == "observe":
            s.phase = Phase.DONE
        return replace(s)

    @property
    def state(self):
        return replace(self._state)


class FakeDecider:
    def propose(self, facts, state):
        if "reply" in facts.fields:
            return Proposal(FOLLOW, 0.95, "Reply names Fri 11 Dec")
        if "vendors" in facts.fields:
            return Proposal(None, 0.4, "unsure", question="Which queue should P-104 go to?")
        return Proposal(None, 0.0, "nothing visible yet")


class FakePolicy:
    def decide(self, state, activity, proposal):
        if activity.focused_editable:
            return Nudge(Mode.SILENT, "Quiet: your cursor is in a text field")
        if state.phase is Phase.AT_DECISION and proposal is not None:
            return Nudge(Mode.OFFER if proposal.action else Mode.ASK, "fake: at decision", proposal)
        return Nudge(Mode.SILENT, "Quiet: fake policy says nothing to do")


def fakes(workflow_id=INVOICE):
    return {"tracker": FakeTracker(workflow_id), "decider": FakeDecider(), "policy": FakePolicy()}


# --- fixtures ------------------------------------------------------------------------------------------------------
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
def invoice(browser, tmp_path):
    rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, **fakes())
    yield rt
    rt.page.context.close()


@pytest.fixture
def purchase(browser, tmp_path):
    rt = open_desk(browser, "purchase", "P-104", out=tmp_path, log=lambda *_: None, **fakes(PURCHASE))
    yield rt
    rt.page.context.close()


def settle(rt, s=0.4):
    rt.run(timeout_s=s)


# --- pure ----------------------------------------------------------------------------------------------------------
def test_normalise_event_accepts_overlay_dicts_and_rejects_junk():
    ev = normalise_event({"t_ms": 12.0, "type": "select", "target": "  Follow-up\n date ", "value": "2026-12-14"})
    assert (ev.t_ms, ev.type, ev.target, ev.value) == (12, "select", "Follow-up date", "2026-12-14")
    assert normalise_event({"t_ms": 1, "type": "hover", "target": "x"}) is None
    assert normalise_event({"t_ms": 1, "type": "click", "target": "  "}) is None
    assert normalise_event({"type": "click", "target": "x"}) is None
    assert normalise_event("click") is None


def test_answers_map_to_actions_for_this_case_only():
    inv = CaseFacts(INVOICE, "INV-118", {"name": "Alder Studio"})
    pur = CaseFacts(PURCHASE, "P-104", {})
    assert answer_to_action("route it to vendor review", pur).params == {"queue": "Vendor review"}
    assert answer_to_action("Budget review please", pur).params == {"queue": "Budget review"}
    assert answer_to_action("no idea", pur) is None
    assert answer_to_action("follow up on 14 Dec", inv).params == {"date": "2026-12-14"}
    assert answer_to_action("send a reminder", inv).kind == "draft_reminder"
    assert answer_to_action("leave it", inv) is None


def test_answers_reject_unusable_dates_negations_and_ambiguity():
    inv = CaseFacts(INVOICE, "INV-118", {"name": "Alder Studio"})  # today = Mon 2026-12-07
    pur = CaseFacts(PURCHASE, "P-104", {})
    assert answer_to_action("14/12", inv).params == {"date": "2026-12-14"}
    assert answer_to_action("tuesday", inv).params == {"date": "2026-12-08"}
    assert answer_to_action("follow up on 1 Dec", inv) is None  # past
    assert answer_to_action("Saturday 12 Dec", inv) is None  # weekend
    assert answer_to_action("3/4", inv) is None  # 3 Apr or 4 Mar: ambiguous
    assert answer_to_action("don't remind them", inv) is None
    assert answer_to_action("not Friday, Monday 14 Dec", inv).params == {"date": "2026-12-14"}
    assert answer_to_action("remind them on 14 Dec", inv) is None  # two readings: ask again
    assert answer_to_action("not purchasing, vendor review", pur).params == {"queue": "Vendor review"}
    assert answer_to_action("budget is fine, send to purchasing", pur) is None  # two queues named
    assert answer_to_action("no, not budget review", pur) is None


# --- real desks ----------------------------------------------------------------------------------------------------
def test_invoice_events_use_accessible_names(invoice):
    page = invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    page.locator("#follow > summary").click()
    page.locator("#date").fill("2026-12-14")
    page.locator("#draft > summary").click()
    page.locator("#body").click()
    page.keyboard.type("Hi")
    settle(invoice)
    got = [(e.type, e.target, e.value) for e in invoice.events]
    assert ("click", "INV-204 · Fern Workshop", None) in got
    assert ("click", "Read latest reply", None) in got
    assert ("click", "Schedule follow-up", None) in got
    assert ("select", "Follow-up date", "2026-12-14") in got
    assert ("click", "Prepare reminder", None) in got
    assert ("click", "Reminder draft", None) in got
    assert ("focus", "Reminder draft", None) in got
    assert ("type", "Reminder draft", "Hi") in got
    assert invoice.editable  # caret in the textarea
    assert invoice.last_key_ms is not None


def test_invoice_facts_only_what_is_visible(invoice):
    page = invoice.page
    assert extract_facts(page, "invoice") is None  # no case open
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    f = extract_facts(page, "invoice")
    assert (f.workflow_id, f.case_id, f.today) == (INVOICE, "INV-204", "2026-12-07")
    assert f.fields == {"name": "Fern Workshop", "status": "Open"}  # reply is in the DOM but hidden
    page.get_by_role("button", name="Read latest reply").click()
    assert extract_facts(page, "invoice").fields["reply"] == "Thanks for checking. We will pay this Friday, 11 December."


def test_purchase_facts_under_csp(purchase):
    page = purchase.page
    f = extract_facts(page, "purchase")
    assert f.case_id == "P-104"
    assert f.fields == {"item": "Packing scales", "total": 310, "preferred": "Copper Fern", "receipt": "Not routed"}
    assert purchase.tracker.state.case_id == "P-104"  # runtime started the tracker on the case
    page.get_by_role("button", name="Check budget").click()
    page.get_by_role("button", name="Inspect vendors").click()
    f = extract_facts(page, "purchase")
    assert f.fields["budget"] == 900
    assert f.fields["vendors"] == [{"name": "Copper Fern", "status": "Inactive"}, {"name": "Lunar Birch", "status": "Active"}]
    assert page.locator("marble-overlay").count() == 1  # overlay mounted despite the desk's strict CSP


def test_executor_actions_are_not_captured_as_user_events(invoice):
    page = invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    settle(invoice)
    before = len(invoice.events)
    result = execute(page, "invoice", FOLLOW, "INV-204")
    settle(invoice)
    assert result.ok and result.message == "Follow-up on 2026-12-14"
    assert len(invoice.events) == before
    assert not execute(page, "invoice", FOLLOW, "INV-118").ok  # another case is on screen: refuse


def test_why_is_available_while_silent(invoice):
    page = invoice.page
    settle(invoice)
    assert overlay_state(page)["visible"] is False
    page.keyboard.press("?")
    state = overlay_state(page)
    assert state["visible"] and state["why"] == "Staying quiet: fake policy says nothing to do"
    page.keyboard.press("?")
    assert overlay_state(page)["visible"] is False


def test_offer_tab_accepts_executes_and_verifies(invoice):
    page = invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    assert invoice.run(until=lambda: invoice.mode == "offer", timeout_s=5)
    assert overlay_state(page)["text"] == "Schedule follow-up for Mon 14 Dec · Tab to accept · Esc to dismiss · ? why"
    page.keyboard.press("Tab")
    assert invoice.run(until=lambda: bool(invoice.results), timeout_s=5)
    assert page.locator("#status").text_content() == "Status: Follow-up on 2026-12-14"
    assert overlay_state(page)["status"].startswith("Done · verified: Follow-up on 2026-12-14")
    assert invoice.counts["accepts"] == 1
    assert invoice.tracker.seen[-1].type == "observe"  # terminal step reported as an observation


def test_tab_in_a_field_is_not_captured(invoice):
    page = invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    assert invoice.run(until=lambda: invoice.mode == "offer", timeout_s=5)
    page.locator("#draft > summary").click()
    page.locator("#body").focus()
    # The page-side handler checks the caret itself, even before Python hears about the focus change.
    page.keyboard.press("Tab")
    settle(invoice)
    assert not invoice.results and invoice.counts["accepts"] == 0


def test_escape_dismisses_and_is_counted(invoice):
    page = invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    assert invoice.run(until=lambda: invoice.mode == "offer", timeout_s=5)
    page.keyboard.press("Escape")
    settle(invoice)
    assert invoice.counts == {"dismissals_case": 1, "dismissals": 1, "accepts": 0}
    assert invoice.mode == "silent" and "dismissed" in invoice.nudge.reason


def test_ask_answer_becomes_an_offer_for_this_case(purchase):
    page = purchase.page
    page.get_by_role("button", name="Check budget").click()
    page.get_by_role("button", name="Inspect vendors").click()
    assert purchase.run(until=lambda: purchase.mode == "ask", timeout_s=5)
    assert overlay_state(page)["text"] == "Which queue should P-104 go to?"
    page.locator("marble-overlay input").fill("Vendor review")
    page.locator("marble-overlay input").press("Enter")
    assert purchase.run(until=lambda: purchase.mode == "offer", timeout_s=5)
    assert "applies to P-104 only" in purchase.nudge.reason
    page.mouse.click(5, 700)  # focus back on the page, not a field
    page.keyboard.press("Tab")
    assert purchase.run(until=lambda: bool(purchase.results), timeout_s=5)
    assert page.locator("#receipt").text_content() == "P-104 → Vendor review"
    assert purchase.results[-1][1].ok


# --- real tracker / policy (and decider) ------------------------------------------------------------------------------
class AskingDecider:
    """Always abstains once the reply is visible, so the real policy ASKs."""

    def propose(self, facts, state):
        if "reply" in facts.fields and facts.fields.get("status") == "Open":
            return Proposal(None, 0.3, "unsure", question=f"What should happen with {facts.case_id}?")
        return Proposal(None, 0.0, "nothing visible yet")


def real(desk, decider=None):
    from marble_cognition.browser.runtime import default_parts

    tracker, real_decider, policy = default_parts(desk)
    return {"tracker": tracker, "decider": decider or real_decider, "policy": policy}


@pytest.fixture
def real_invoice(browser, tmp_path):
    rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, **real("invoice"))
    yield rt
    rt.page.context.close()


def test_manual_follow_up_is_never_overwritten(real_invoice):
    rt, page = real_invoice, real_invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    page.locator("#follow > summary").click()
    page.locator("#date").fill("2026-12-15")  # the person picks their own date, not the decider's 14 Dec
    page.get_by_role("button", name="Save follow-up").click()
    rt.run(timeout_s=3)  # well past the policy's idle threshold
    for_this_case = lambda n: n.mode is Mode.OFFER and n.proposal.action.kind != "open_case"  # noqa: E731
    assert not for_this_case(rt.nudge), rt.nudge
    page.keyboard.press("Tab")  # focus is on "Save follow-up": not a field
    rt.run(timeout_s=1)
    assert all(a.kind == "open_case" for a, _ in rt.results)  # at most "Next: INV-118"
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    assert page.locator("#status").text_content() == "Status: Follow-up on 2026-12-15"


def test_manual_route_is_never_re_offered(browser, tmp_path):
    rt = open_desk(browser, "purchase", "P-104", out=tmp_path, log=lambda *_: None, **real("purchase"))
    page = rt.page
    try:
        page.get_by_role("button", name="Check budget").click()
        page.get_by_role("button", name="Inspect vendors").click()
        page.locator("#routes").get_by_role("button", name="Budget review").click()  # the person's own call
        rt.run(timeout_s=3)
        assert rt.mode == "silent", rt.nudge
        page.keyboard.press("Tab")
        rt.run(timeout_s=1)
        assert not rt.results
        assert page.locator("#receipt").text_content() == "P-104 → Budget review"
    finally:
        page.context.close()


def _answer_offer(rt, text="follow up on 14/12"):
    page = rt.page
    page.get_by_role("button", name="INV-118 · Alder Studio").click()
    page.get_by_role("button", name="Read latest reply").click()
    assert rt.run(until=lambda: rt.mode == "ask", timeout_s=5), rt.nudge
    page.locator("marble-overlay input").fill(text)
    page.locator("marble-overlay input").press("Enter")
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=5), rt.nudge
    assert rt.nudge.proposal.confidence == 0.95
    page.mouse.click(5, 5)  # focus back on the page


def test_answer_offer_goes_quiet_when_the_person_starts_a_branch(browser, tmp_path):
    rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, **real("invoice", AskingDecider()))
    try:
        _answer_offer(rt)
        rt.page.locator("#draft > summary").click()  # "Prepare reminder": the person is acting
        rt.run(timeout_s=0.5)
        assert rt.mode == "silent" and "carrying out" in rt.nudge.reason
    finally:
        rt.page.context.close()


def test_answer_offer_respects_esc_and_the_dismissal_cap(browser, tmp_path):
    rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, **real("invoice", AskingDecider()))
    page = rt.page
    try:
        _answer_offer(rt)
        page.keyboard.press("Escape")
        rt.run(timeout_s=0.3)
        assert rt.counts["dismissals_case"] == 1 and rt.mode != "offer"
        rt.answer("remind them")  # a second answer-offer, then a second Esc reaches the cap
        rt.run(until=lambda: rt.mode == "offer", timeout_s=3)
        page.keyboard.press("Escape")
        rt.run(timeout_s=0.3)
        rt.answer("follow up on 15 Dec")
        rt.run(timeout_s=1.5)
        assert rt.counts["dismissals_case"] == 2
        assert rt.mode == "silent" and "dismissed 2" in rt.nudge.reason
        page.keyboard.press("Tab")
        rt.run(timeout_s=0.5)
        assert not rt.results
    finally:
        page.context.close()


# --- #18 / #19 follow-ups ------------------------------------------------------------------------------------------
def test_answer_weekday_said_on_that_weekday_means_next_week():
    inv = CaseFacts(INVOICE, "INV-118", {"name": "Alder Studio"})  # today = Mon 2026-12-07
    assert answer_to_action("monday", inv).params == {"date": "2026-12-14"}
    assert answer_to_action("follow up on Monday", inv).label == "Schedule follow-up for Mon 14 Dec"
    assert answer_to_action("tuesday", inv).params == {"date": "2026-12-08"}  # other weekdays: the coming one
    assert answer_to_action("this monday", inv).params == {"date": "2026-12-07"}  # said explicitly
    assert answer_to_action("today", inv).params == {"date": "2026-12-07"}


def _accept_follow_up(rt):
    page = rt.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=5), rt.nudge
    page.keyboard.press("Tab")
    assert rt.run(until=lambda: bool(rt.results), timeout_s=5)
    assert page.locator("#status").text_content() == "Status: Follow-up on 2026-12-14"


def test_accept_on_an_open_case_does_not_promise_undo(invoice):
    page = invoice.page
    _accept_follow_up(invoice)  # INV-204 was Open: the desk can't go back to Open, and its record keeps the date
    status = overlay_state(page)["status"]
    assert status == "Done · verified: Follow-up on 2026-12-14 · the desk keeps saved results; edit it there to change it"
    assert "Ctrl+Z" not in status and invoice._undo is None
    page.keyboard.press("Control+z")
    settle(invoice, 0.3)
    assert page.locator("#status").text_content() == "Status: Follow-up on 2026-12-14"
    assert page.locator("#date").input_value() == "2026-12-14"
    assert invoice.tracker.state.phase is Phase.DONE  # the case stays done


def _saved_draft_then_follow_up(rt):
    page = rt.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.locator("#draft > summary").click()
    page.locator("#body").fill("My own reminder text")
    page.get_by_role("button", name="Save draft").click()
    settle(rt, 0.2)
    assert rt.execute(FOLLOW, "INV-204").ok  # e.g. accepted from an answer
    assert page.locator("#status").text_content() == "Status: Follow-up on 2026-12-14"
    page.mouse.click(5, 5)


def test_ctrl_z_restores_a_previously_saved_result(invoice):
    page = invoice.page
    _saved_draft_then_follow_up(invoice)
    assert overlay_state(page)["status"] == "Done · verified: Follow-up on 2026-12-14 · Ctrl+Z to undo (5 s)"
    page.keyboard.press("Control+z")
    assert invoice.run(until=lambda: overlay_state(page)["status"].startswith("Undone"), timeout_s=3)
    assert page.locator("#status").text_content() == "Status: Reminder drafted"
    assert page.locator("#body").input_value() == "My own reminder text"
    assert overlay_state(page)["status"] == "Undone: restored 'Reminder drafted'"


def test_ctrl_z_after_the_window_does_nothing(invoice):
    page = invoice.page
    _saved_draft_then_follow_up(invoice)
    action, case, prior, _ = invoice._undo
    invoice._undo = (action, case, prior, 0)  # the 5 s are over
    settle(invoice, 0.3)
    assert overlay_state(page)["status"] == ""  # hint gone with it
    page.keyboard.press("Control+z")
    settle(invoice, 0.3)
    assert page.locator("#status").text_content() == "Status: Follow-up on 2026-12-14"


def test_unreadable_snapshot_never_arms_undo(invoice, monkeypatch):
    """Codex blocker: a failed read of the prior state must not arm Ctrl+Z (it could clear fields on undo)."""
    import marble_cognition.browser.runtime as R

    page = invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.locator("#draft > summary").click()
    page.locator("#body").fill("My own reminder text")
    page.get_by_role("button", name="Save draft").click()
    settle(invoice, 0.2)

    def broken(*_):
        raise RuntimeError("page busy")

    monkeypatch.setattr(R, "snapshot", broken)
    assert invoice.execute(FOLLOW, "INV-204").ok
    assert invoice._undo is None and "Ctrl+Z" not in overlay_state(page)["status"]
    page.mouse.click(5, 5)
    page.keyboard.press("Control+z")
    settle(invoice, 0.3)
    assert page.locator("#status").text_content() == "Status: Follow-up on 2026-12-14"
    assert page.locator("#date").input_value() == "2026-12-14"


def test_restorable_needs_a_valid_saved_snapshot():
    from marble_cognition.browser.executor import restorable

    draft = Action("draft_reminder", {"body": "x"}, "Draft")
    assert restorable("invoice", FOLLOW, {"status": "Reminder drafted", "body": "hi", "date": ""})
    assert restorable("invoice", draft, {"status": "Follow-up on 2026-12-15", "body": "", "date": "2026-12-15"})
    assert not restorable("invoice", FOLLOW, {"status": "Open", "body": "", "date": ""})
    assert not restorable("invoice", FOLLOW, {})
    assert not restorable("invoice", FOLLOW, None)
    assert not restorable("invoice", FOLLOW, {"status": "Reminder drafted", "body": " "})
    assert not restorable("invoice", draft, {"status": "Follow-up on 2026-12-15", "date": ""})
    assert not restorable("purchase", Action("route", {"queue": "Purchasing"}, "Route"), {"receipt": "Not routed"})


def test_routing_says_it_cannot_be_undone(purchase):
    page = purchase.page
    page.get_by_role("button", name="Check budget").click()
    page.get_by_role("button", name="Inspect vendors").click()
    settle(purchase, 0.2)
    route = Action("route", {"queue": "Vendor review"}, "Route P-104 to Vendor review")
    assert purchase.execute(route, "P-104").ok
    assert overlay_state(page)["status"].endswith("Routing can't be undone here: ask Purchasing")
    assert "Ctrl+Z" not in overlay_state(page)["status"] and purchase._undo is None
    page.keyboard.press("Control+z")
    settle(purchase, 0.3)
    assert page.locator("#receipt").text_content() == "P-104 → Vendor review"


def test_reset_practice_desk_forgets_completed_cases(real_invoice):
    rt, page = real_invoice, real_invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.locator("#draft > summary").click()
    page.locator("#body").fill("Reminder")
    page.get_by_role("button", name="Save draft").click()
    settle(rt, 0.3)
    assert "INV-204" in rt.completed
    page.get_by_role("button", name="Reset practice desk").click()
    settle(rt, 0.3)
    assert rt.completed == {}
    page.get_by_role("button", name="INV-118 · Alder Studio").click()
    page.locator("#draft > summary").click()
    page.locator("#body").fill("Reminder")
    page.get_by_role("button", name="Save draft").click()
    page.mouse.click(5, 5)
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=4), rt.nudge
    assert rt.nudge.proposal.action.params["case"] == "INV-204"  # open again after the reset


def test_glancing_at_a_saved_form_lets_the_next_case_offer_return(real_invoice, monkeypatch):
    import marble_cognition.tracker as T

    monkeypatch.setattr(T, "POST_DONE_QUIET_MS", 600)
    rt, page = real_invoice, real_invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    page.locator("#follow > summary").click()
    page.locator("#date").fill("2026-12-15")
    page.get_by_role("button", name="Save follow-up").click()
    page.mouse.click(5, 5)
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=4), rt.nudge  # "Next: INV-118"
    page.locator("#date").focus()  # looks at the saved date again...
    rt.run(timeout_s=0.3)
    assert rt.mode == "silent" and rt.tracker.state.phase is Phase.ACTING
    page.mouse.click(5, 5)  # ...and leaves it alone
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=4), rt.nudge
    assert rt.tracker.state.phase is Phase.DONE
    assert rt.nudge.proposal.action.kind == "open_case"


def test_purchase_before_check_budget_stays_quiet(browser, tmp_path):
    rt = open_desk(browser, "purchase", "P-104", out=tmp_path, log=lambda *_: None, **real("purchase"))
    page = rt.page
    try:
        page.get_by_role("button", name="Inspect vendors").click()  # the budget is still hidden
        rt.run(timeout_s=2)
        assert rt.mode == "silent", rt.nudge
        assert rt.nudge.reason == "Waiting: the budget isn't on screen yet"
        page.get_by_role("button", name="Check budget").click()
        assert rt.run(until=lambda: rt.mode == "offer", timeout_s=4), rt.nudge
        assert rt.nudge.proposal.action.params["queue"] == "Vendor review"
    finally:
        page.context.close()


class SlowDecider:
    """An LLM backend that hangs."""

    def __init__(self, delay_s=30.0):
        import threading

        self.delay_s, self.calls, self.release = delay_s, 0, threading.Event()

    def propose(self, facts, state):
        self.calls += 1
        self.release.wait(self.delay_s)
        return Proposal(None, 0.1, "the slow backend finally answered", question="?")


def test_slow_decider_never_stalls_the_ticker(browser, tmp_path, monkeypatch):
    import time

    import marble_cognition.browser.runtime as R

    monkeypatch.setattr(R, "DECIDER_TIMEOUT_S", 0.5)
    from marble_cognition.learn import features as F
    from marble_cognition.learn.demos import demo_label_provider

    F.set_text_provider(demo_label_provider)  # no trained reply model yet: the two sample replies are hand-labelled
    slow = SlowDecider()
    rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, **real("invoice", slow))
    page = rt.page
    try:
        page.get_by_role("button", name="INV-204 · Fern Workshop").click()
        page.get_by_role("button", name="Read latest reply").click()
        rt.pump()
        t0 = time.monotonic()
        rt.tick()
        assert time.monotonic() - t0 < 0.5  # waited DECIDER_WAIT_S at most, not the backend's 30 s
        assert rt.mode == "silent"  # nothing to say while it thinks
        # After the timeout the rules answer instead. The learned rule has one demo behind it (confidence 0.70), so the
        # policy asks about the follow-up rather than offering it.
        assert rt.run(until=lambda: rt.mode == "ask", timeout_s=4), rt.nudge
        assert rt.nudge.proposal.action.params == {"date": "2026-12-14"}
        calls = slow.calls
        rt.run(timeout_s=0.6)
        assert slow.calls == calls  # cached by facts + state: no new call for the same screen
    finally:
        F.set_text_provider(None)
        slow.release.set()
        page.context.close()


# --- PR #20 review round ------------------------------------------------------------------------------------------
def _pur_raw(facts="", request="€1200 requested from Copper Fern.", routes_enabled=False):
    return {"item": "P-104 · Desks", "request": request, "facts": facts, "receipt": "Not routed",
            "routes_enabled": routes_enabled, "header": None}


def test_reader_keeps_visible_but_unreadable_facts():
    from marble_cognition.browser.desks import facts_from_dom
    from marble_cognition.decider import RuleDecider

    f = facts_from_dom("purchase", _pur_raw("Budget €-50  |  Copper Fern: Active"))
    assert f.fields["budget"] == "€-50"
    p = RuleDecider().propose(f, TrackerState(PURCHASE))
    assert p.action is None and p.question and "'€-50'" in p.question  # asks, doesn't wait
    assert facts_from_dom("purchase", _pur_raw("Budget €1.200,50")).fields["budget"] == 1200.5  # not 1.2
    f = facts_from_dom("purchase", _pur_raw("Budget €1.200  |  Copper Fern: Active", request="€900 requested from Copper Fern."))
    assert f.fields["budget"] == "€1.200"
    assert "could be 1.2 or 1200" in RuleDecider().propose(f, TrackerState(PURCHASE)).question
    assert facts_from_dom("purchase", _pur_raw(request="€1.200 requested from Copper Fern.")).fields["total"] == "€1.200"


def test_reader_tells_an_opened_empty_vendor_list_from_an_unopened_one():
    from marble_cognition.browser.desks import facts_from_dom
    from marble_cognition.decider import RuleDecider

    unopened = facts_from_dom("purchase", _pur_raw("Budget €5000"))
    assert "vendors" not in unopened.fields
    assert RuleDecider().propose(unopened, TrackerState(PURCHASE)).rationale.startswith("Waiting:")
    for f in (facts_from_dom("purchase", _pur_raw("Budget €5000"), {"budget", "vendors"}),
              facts_from_dom("purchase", _pur_raw("Budget €5000", routes_enabled=True))):
        assert f.fields["vendors"] == []
        p = RuleDecider().propose(f, TrackerState(PURCHASE))
        assert p.action is None and p.question and "vendor list" in p.question


def test_purchase_on_load_explains_the_wait_without_a_doubled_prefix(browser, tmp_path):
    rt = open_desk(browser, "purchase", "P-104", out=tmp_path, log=lambda *_: None, **real("purchase"))
    page = rt.page
    try:
        rt.run(timeout_s=0.5)
        assert rt.nudge.reason == "Waiting: the budget and the vendor list aren't on screen yet", rt.nudge
        page.keyboard.press("?")
        settle(rt, 0.2)
        assert overlay_state(page)["why"] == "Staying quiet: the budget and the vendor list aren't on screen yet"
    finally:
        page.context.close()


def test_unsaved_edit_after_done_blocks_settle_and_next_case(real_invoice, monkeypatch):
    import marble_cognition.tracker as T

    monkeypatch.setattr(T, "POST_DONE_QUIET_MS", 300)
    monkeypatch.setattr(T, "POST_DONE_EDITED_QUIET_MS", 300)
    rt, page = real_invoice, real_invoice.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.locator("#follow > summary").click()
    page.locator("#date").fill("2026-12-15")
    page.get_by_role("button", name="Save follow-up").click()
    page.mouse.click(5, 5)
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=4), rt.nudge  # "Next: INV-118"
    page.locator("#draft > summary").click()
    page.locator("#body").fill("half-written note")  # not saved
    page.locator("#draft > summary").click()  # closes the form, typing still in it
    page.mouse.click(5, 5)
    rt.run(timeout_s=1.5)  # well past the (shortened) quiet periods
    assert rt.mode == "silent" and rt.nudge.reason == "Quiet: unsaved edit in INV-204", rt.nudge
    page.keyboard.press("Tab")
    rt.run(timeout_s=0.3)
    assert not rt.results and page.locator("#body").input_value() == "half-written note"
    page.locator("#draft > summary").click()
    page.locator("#body").fill("")  # back to what was saved: the offer may return
    page.mouse.click(5, 5)
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=4), rt.nudge


def test_decider_thread_gets_a_copy_of_the_tracker_state(browser, tmp_path):
    seen = []

    class Recording:
        def propose(self, facts, state):
            seen.append(state)
            return Proposal(None, 0.0, "nothing visible yet")

    rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, **real("invoice", Recording()))
    try:
        rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
        rt.run(timeout_s=0.5)
        assert seen
        live = rt.tracker._state
        assert all(s is not live and s.history is not live.history for s in seen)
    finally:
        rt.page.context.close()
