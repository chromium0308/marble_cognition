"""E3 (#57): fill in the gaps, lite. Pure planning + detection, then the real invoice/purchase desks end to end.

Invariants checked: zero writes on the desk before Merge; Close leaves it unchanged; Check out fills without saving;
a gap (abstain, unknown fact, low confidence, guardrail) is a draft with the open question; typing is never "away".
"""
from __future__ import annotations

import pytest

from marble_cognition import gaps
from marble_cognition.browser import runtime as runtime_mod
from marble_cognition.browser.app import open_desk
from marble_cognition.browser.desks import extract_facts
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.decider import RuleDecider
from marble_cognition.models import INVOICE, Action, Activity, CaseFacts, Mode, Phase, Proposal, TrackerState
from marble_cognition.policy import QuietPolicy
from marble_cognition.tracker import WorkflowTracker
from marble_cognition.traces import load_all

FOLLOW = Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up for Mon 14 Dec")
FACTS = CaseFacts(INVOICE, "INV-204", {"name": "Fern Workshop"})


def act(**kw) -> Activity:
    base = dict(now_ms=100_000, ms_since_keystroke=None, ms_since_pointer=30_000, focused_editable=False)
    return Activity(**{**base, **kw})


def st(phase=Phase.AT_DECISION, case="INV-204") -> TrackerState:
    return TrackerState(INVOICE, phase=phase, case_id=case)


# --- pure: timing seam ---------------------------------------------------------------------------------------------
def test_timing_for_falls_back_to_the_documented_defaults():
    assert gaps.timing_for("anyone") == gaps.Timing(walked_off_ms=30_000, typing_quiet_ms=2500)
    assert gaps.timing_for().walked_off_ms == gaps.DEFAULT_WALKED_OFF_MS


def test_timing_for_uses_e2_profile_thresholds_when_present_and_falls_back_when_not(monkeypatch):
    """Stand-in for E2's `ProfileStore().load(user).thresholds()` (the "API for E3"): E2 isn't merged on this branch."""
    import sys
    import types
    from types import SimpleNamespace

    class Store:
        def load(self, user_id):
            if user_id != "sam":
                raise KeyError(user_id)  # ProfileNotFound is a KeyError
            return SimpleNamespace(thresholds=lambda: SimpleNamespace(walked_off_ms=75_000, typing_quiet_ms=4000))

    pkg, store = types.ModuleType("marble_cognition.profile"), types.ModuleType("marble_cognition.profile.store")
    pkg.__path__ = []
    store.ProfileStore = Store
    monkeypatch.setitem(sys.modules, "marble_cognition.profile", pkg)
    monkeypatch.setitem(sys.modules, "marble_cognition.profile.store", store)
    assert gaps.timing_for("sam") == gaps.Timing(walked_off_ms=75_000, typing_quiet_ms=4000)
    assert gaps.timing_for("nobody") == gaps.Timing()  # unknown person: the defaults


# --- pure: walk-off ------------------------------------------------------------------------------------------------
def test_walk_off_needs_mid_case_and_a_long_idle_or_a_hidden_tab():
    t = gaps.Timing()
    assert gaps.walked_off(st(), act(ms_since_pointer=35_000), False, t)  # idle past walked_off_ms
    assert gaps.walked_off(st(Phase.IN_TASK), act(ms_since_pointer=1000), True, t) == "you switched away"
    assert gaps.walked_off(st(), act(ms_since_pointer=29_000), False, t) is None  # not idle long enough
    for phase in (Phase.IDLE, Phase.DONE, Phase.ACTING, Phase.PAUSED):
        assert gaps.walked_off(st(phase), act(), True, t) is None  # only IN_TASK / AT_DECISION
    assert gaps.walked_off(st(case=None), act(), True, t) is None  # no case open


def test_typing_or_a_focused_field_is_never_away():
    t = gaps.Timing()
    assert gaps.walked_off(st(), act(focused_editable=True), True, t) is None
    assert gaps.walked_off(st(), act(ms_since_keystroke=1000), True, t) is None
    assert gaps.walked_off(st(), act(ms_since_keystroke=40_000), True, t)  # typed long ago: fine


def test_idle_counts_from_coming_back_not_from_the_last_click():
    t = gaps.Timing()
    assert gaps.walked_off(st(), act(ms_since_pointer=60_000), False, t, active_since_ms=95_000) is None
    assert gaps.walked_off(st(), act(ms_since_pointer=60_000), False, t, active_since_ms=70_000)


def test_a_custom_timing_changes_the_threshold():
    assert gaps.walked_off(st(), act(ms_since_pointer=8000), False, gaps.Timing(walked_off_ms=5000))
    assert gaps.walked_off(st(), act(ms_since_pointer=8000), False, gaps.Timing(walked_off_ms=9000)) is None


# --- pure: the plan ------------------------------------------------------------------------------------------------
def test_confident_proposal_becomes_a_ready_card_with_steps_diff_and_checks():
    p = Proposal(FOLLOW, 0.95, "Reply names Fri 11 Dec", rule_id="r-follow")
    card = gaps.plan_gap(FACTS, p, {"date": ""})
    assert card.kind == "ready" and card.action == FOLLOW and card.buttons == ("merge", "checkout", "close")
    assert card.steps[0].rule_id == "r-follow" and card.steps[0].confidence == 0.95
    assert [(d.field, d.before, d.after) for d in card.diff] == [("Follow-up date", "(empty)", "2026-12-14")]
    assert all(c.ok for c in card.checks)
    v = card.view()
    assert v["buttons"] == ["merge", "checkout", "close"] and v["steps"][0]["meta"] == "rule r-follow · 95% sure"


@pytest.mark.parametrize("proposal", [
    Proposal(None, 0.0, "Waiting: budget and vendors aren't on screen yet", waiting=True),
    Proposal(None, 0.3, "no rule covers this", question="Is it the vendor or the amount?"),
    Proposal(FOLLOW, 0.6, "maybe", question="Is Monday right?"),
    None,
])
def test_a_gap_is_a_draft_card_with_the_open_question_and_no_merge(proposal):
    card = gaps.plan_gap(FACTS, proposal)
    assert card.kind == "draft" and card.action is None and card.question
    assert card.buttons == ("close",) and not card.diff and not card.steps


def test_a_guardrail_can_only_turn_a_plan_into_a_question():
    calls = []

    def guard(facts, action):
        calls.append(action)
        return "The reply mentions new bank details."

    card = gaps.plan_gap(FACTS, Proposal(FOLLOW, 0.95, "x"), guardrail=guard)
    assert calls == [FOLLOW] and card.kind == "draft" and card.action is None
    assert "bank details" in card.question
    assert [c.ok for c in card.checks if c.name == "Guardrails"] == [False]
    # and it never picks an action: an abstaining proposal stays an abstain
    assert gaps.plan_gap(FACTS, Proposal(None, 0.9, "unsure"), guardrail=lambda f, a: "x").action is None


# --- real desks ----------------------------------------------------------------------------------------------------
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


def desk(browser, tmp_path, which="invoice", case=None, **kw):
    workflow, _ = load_all()[INVOICE if which == "invoice" else "purchase-routing"]
    return open_desk(browser, which, case, out=tmp_path, log=lambda *_: None, tracker=WorkflowTracker(workflow),
                     decider=RuleDecider(), policy=QuietPolicy(), **kw)


def status(rt) -> str:
    return " ".join(rt.page.locator("#status").text_content().split())


def at_decision(rt):
    page = rt.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    rt.run(timeout_s=0.4)
    assert rt.tracker.state.phase is Phase.AT_DECISION


def walk_off_and_back(rt):
    rt.handle({"kind": "visibility", "hidden": True})
    rt.run(timeout_s=0.5)
    assert rt.mode == "silent" and rt._gap is not None  # away: nothing on the real desk
    rt.handle({"kind": "visibility", "hidden": False})
    rt.run(until=lambda: rt.mode == "review", timeout_s=3)


def test_walk_off_then_back_shows_a_review_card_and_changes_nothing(browser, tmp_path):
    rt = desk(browser, tmp_path)
    try:
        at_decision(rt)
        before = status(rt)
        walk_off_and_back(rt)
        assert rt.mode == "review" and rt.nudge.mode is Mode.REVIEW
        shown = overlay_state(rt.page)["review"]
        assert "Schedule follow-up" in shown and "2026-12-14" in shown and "Merge" in shown and "Close" in shown
        assert status(rt) == before == "Status: Open"  # zero writes before Merge
        assert not rt.results
    finally:
        rt.page.context.close()


def test_close_leaves_the_desk_unchanged(browser, tmp_path):
    rt = desk(browser, tmp_path)
    try:
        at_decision(rt)
        walk_off_and_back(rt)
        rt.page.evaluate("() => window.__marble.state()")  # card is live
        rt.handle({"kind": "review", "choice": "close"})
        rt.run(timeout_s=0.3)
        assert rt._gap is None and not rt.results and status(rt) == "Status: Open"
        assert rt.page.locator("#date").input_value() == ""
    finally:
        rt.page.context.close()


def test_check_out_fills_the_field_but_does_not_save(browser, tmp_path):
    rt = desk(browser, tmp_path)
    try:
        at_decision(rt)
        walk_off_and_back(rt)
        rt.handle({"kind": "review", "choice": "checkout"})
        rt.run(timeout_s=0.3)
        assert rt.page.locator("#date").input_value() == "2026-12-14"
        assert status(rt) == "Status: Open"  # the final write is left to the person
        assert rt._gap is None
    finally:
        rt.page.context.close()


def test_merge_is_the_normal_accept_path_with_verify_and_undo(browser, tmp_path):
    rt = desk(browser, tmp_path)
    try:
        at_decision(rt)
        walk_off_and_back(rt)
        rt.handle({"kind": "review", "choice": "merge"})
        rt.run(timeout_s=0.3)
        assert status(rt) == "Status: Follow-up on 2026-12-14"  # written, and verified on screen
        assert rt.results and rt.results[-1][1].ok
        # same honest undo note the normal accept path gives (an "Open" case can't be restored; see executor.restorable)
        assert rt._status and rt._status[0].startswith("Done · verified: Follow-up on 2026-12-14")
        assert rt.counts["accepts"] == 1
    finally:
        rt.page.context.close()


def test_review_buttons_in_the_overlay_drive_the_same_path(browser, tmp_path):
    rt = desk(browser, tmp_path)
    try:
        at_decision(rt)
        walk_off_and_back(rt)
        rt.page.locator("marble-overlay").get_by_role("button", name="Close").click()
        rt.run(until=lambda: rt._gap is None, timeout_s=3)
        assert rt._gap is None and status(rt) == "Status: Open" and not rt.results
    finally:
        rt.page.context.close()


def test_visibilitychange_in_the_page_reaches_the_runtime(browser, tmp_path):
    rt = desk(browser, tmp_path)
    try:
        rt.page.evaluate("""() => {
            Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
            document.dispatchEvent(new Event('visibilitychange'));}""")
        rt.run(timeout_s=0.3)
        assert rt._hidden is True
    finally:
        rt.page.context.close()


def test_idle_past_walked_off_ms_pauses_and_new_input_brings_the_card_back(browser, tmp_path, monkeypatch):
    rt = desk(browser, tmp_path)
    try:
        at_decision(rt)
        real = runtime_mod._now_ms
        monkeypatch.setattr(runtime_mod, "_now_ms", lambda: real() + 35_000)  # 35 s later, no input
        rt.tick()
        assert rt._gap is not None and rt.mode == "silent"
        rt.run(timeout_s=0.3)
        rt.handle({"kind": "event", "event": {"t_ms": real() + 36_000, "type": "click", "target": "Read latest reply"}})
        rt.last_pointer_ms = real() + 36_000
        rt.tick()
        assert rt.mode == "review"
        assert status(rt) == "Status: Open"
    finally:
        rt.page.context.close()


def test_typing_in_a_field_means_not_away(browser, tmp_path):
    rt = desk(browser, tmp_path)
    try:
        at_decision(rt)
        rt.page.locator("#draft > summary").click()
        rt.page.locator("#body").click()
        rt.page.keyboard.type("Hi")
        rt.run(timeout_s=0.4)
        rt.handle({"kind": "visibility", "hidden": True})
        rt.run(timeout_s=0.4)
        assert rt._gap is None  # a focused field never counts as walked off
    finally:
        rt.page.context.close()


def test_a_gap_on_the_purchase_desk_is_a_draft_with_the_open_question(browser, tmp_path):
    rt = desk(browser, tmp_path, "purchase", "P-104")
    try:
        rt.page.get_by_role("button", name="Check budget").click()  # vendors not inspected yet: an unknown fact
        rt.run(timeout_s=0.4)
        rt.handle({"kind": "visibility", "hidden": True})
        rt.run(timeout_s=0.5)
        rt.handle({"kind": "visibility", "hidden": False})
        rt.run(until=lambda: rt.mode == "review", timeout_s=3)
        card = rt._gap["card"]
        assert card.kind == "draft" and card.question and card.buttons == ("close",)
        assert " ".join(rt.page.locator("#receipt").text_content().split()) == "Not routed"
        rt.handle({"kind": "review", "choice": "merge"})  # no merge on a draft
        assert rt._gap is not None and not rt.results
        assert extract_facts(rt.page, "purchase").fields["receipt"] == "Not routed"
    finally:
        rt.page.context.close()


def test_a_different_case_drops_the_pending_plan(browser, tmp_path):
    rt = desk(browser, tmp_path)
    try:
        at_decision(rt)
        rt.handle({"kind": "visibility", "hidden": True})
        rt.run(timeout_s=0.5)
        assert rt._gap is not None
        rt.page.get_by_role("button", name="INV-118 · Alder Studio").click()
        rt.run(timeout_s=0.4)
        assert rt._gap is None or rt._gap["case"] != "INV-204"
    finally:
        rt.page.context.close()
