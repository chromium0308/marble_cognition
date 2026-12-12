"""L9 (#44): fill in the gaps, the hidden branch and the review outcomes, in real Chrome. Gates G-user-3, G-user-4, G-user-7.

The invariants: the real desk is never written before an explicit Merge (DOM snapshot); Close leaves it byte for byte
as it was; Check out fills and stops before Save; a gap is a draft card with only Close and the question; Merge /
Check out / Close feed the trust ledger and the habits of the person on screen, and nobody else.
"""
from __future__ import annotations

import json

import pytest

from away_helpers import desk_state, fake_blur, fake_hidden, switch_away
from marble_cognition.browser.app import open_desk
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.models import Activity, Mode, Phase, TrackerState
from marble_cognition.policy import QuietPolicy
from marble_cognition.profile import ProfileStore
from marble_cognition.profile.habits import DEFAULT_SIGNOFF, Outcome, apply_habits, habit_note, mine_habits, sign_off_of
from marble_cognition.profile.seed import seed
from marble_cognition import gaps
from marble_cognition.models import Action, Proposal
from marble_cognition.tracker import WorkflowTracker
from marble_cognition.traces import load_all
from marble_cognition.trust import TrustLedger

PACK = [
    {"id": "INV-311", "name": "Birch Studio", "reply": "We will pay by the end of next week."},
    {"id": "INV-312", "name": "Cedar Works", "reply": "Please note our bank details have changed: use the new IBAN."},
    {"id": "INV-313", "name": "Larch Co", "reply": "We will pay by the end of next week."},
]
FOLLOW_KEY = "invoice-follow-up:schedule_follow_up"
REMINDER_KEY = "invoice-follow-up:draft_reminder"


@pytest.fixture(scope="module")
def pw():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="module")
def browser(pw):
    try:
        b = pw.chromium.launch(channel="chrome", headless=True)
    except Exception as e:
        pytest.skip(f"Chrome can't launch: {e}")
    yield b
    b.close()


@pytest.fixture
def rig(browser, tmp_path):
    made = []

    def build(user="sam", trust=True):
        store = ProfileStore(tmp_path / "profiles")
        seed(store)
        ledger = TrustLedger(tmp_path / "trust.json") if trust else None
        parts = {"trust": ledger, "policy": QuietPolicy(trust=ledger)} if trust else {}
        rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, user_id=user, store=store,
                       learn_seeded=False, **parts)
        cases = tmp_path / "cases.json"
        cases.write_text(json.dumps(PACK), encoding="utf-8")
        rt.page.locator("#load").set_input_files(str(cases))
        rt.run(timeout_s=0.3)
        made.append(rt)
        return rt, store, ledger

    yield build
    for rt in made:
        rt.page.context.close()


def read_reply(rt, case="INV-311 · Birch Studio"):
    rt.page.get_by_role("button", name=case).click()
    rt.page.get_by_role("button", name="Read latest reply").click()
    rt.run(timeout_s=0.4)
    assert rt.tracker.state.phase is Phase.AT_DECISION


def desk_dom(page) -> str:
    """The whole real desk as the DOM holds it (every field value too), minus our own overlay."""
    return page.evaluate("""() => {
        const c = document.documentElement.cloneNode(true);
        c.querySelectorAll('marble-overlay, script, style').forEach(e => e.remove());
        const fields = [...document.querySelectorAll('input, textarea')].map(e => e.id + '=' + e.value);
        return c.outerHTML + '\\n' + fields.join('|');}""")


def status(page) -> str:
    return " ".join(page.locator("#status").text_content().split())


def away(rt):
    rt.handle({"kind": "visibility", "hidden": True})
    assert rt.run(until=lambda: rt._gap is not None and rt._gap["card"] is not None, timeout_s=5)


def back(rt):
    rt.handle({"kind": "visibility", "hidden": False})
    assert rt.run(until=lambda: rt.mode == "review", timeout_s=5)


def standing(ledger, user, key):
    s = ledger.standing(user, key)
    return s.accepts, s.outcomes


# --- pure: the tracker owns PAUSED ------------------------------------------------------------------------------------
def test_the_tracker_owns_paused_and_resumes_on_the_next_event():
    from marble_cognition.models import UIEvent

    wf, _ = load_all()["invoice-follow-up"]
    t = WorkflowTracker(wf)
    t.observe(UIEvent(1, "click", "INV-204 · Fern Workshop"))
    t.observe(UIEvent(2, "click", "Read latest reply"))
    assert t.state.phase is Phase.AT_DECISION
    act = Activity(now_ms=100_000, ms_since_keystroke=None, ms_since_pointer=500, focused_editable=False)
    assert t.away(act, hidden=False, timing=gaps.Timing()) is None and t.state.phase is Phase.AT_DECISION
    assert t.away(act, hidden=True, timing=gaps.Timing()) == "you switched away"
    assert t.state.phase is Phase.PAUSED
    t.observe(UIEvent(3, "click", "Read latest reply"))  # they are back
    assert t.state.phase is Phase.AT_DECISION
    t.away(act, hidden=True, timing=gaps.Timing())
    t.resume()
    assert t.state.phase is Phase.AT_DECISION


def test_the_tracker_never_pauses_while_typing_or_when_idle_between_cases():
    from marble_cognition.models import UIEvent

    wf, _ = load_all()["invoice-follow-up"]
    t = WorkflowTracker(wf)
    act = Activity(now_ms=100_000, ms_since_keystroke=500, ms_since_pointer=40_000, focused_editable=False)
    assert t.away(act, True, gaps.Timing()) is None  # no case: nothing to pause
    t.observe(UIEvent(1, "click", "INV-204 · Fern Workshop"))
    assert t.away(act, True, gaps.Timing()) is None  # a keystroke half a second ago
    assert t.away(Activity(100_000, None, 40_000, True), True, gaps.Timing()) is None  # a focused field
    assert t.state.phase is not Phase.PAUSED


# --- pure: habits ----------------------------------------------------------------------------------------------------
def _signoffs(*finals: str) -> list[Outcome]:
    return [Outcome(f"INV-{900 + i}", "draft_reminder", DEFAULT_SIGNOFF, f) for i, f in enumerate(finals)]


def test_a_habit_needs_three_consistent_cases_and_no_recent_counter_example():
    assert mine_habits(_signoffs("Best,\nSam", "Best,\nSam")) == []
    (h,) = mine_habits(_signoffs("Best,\nSam", "Best,\nSam", "Best,\nSam"))
    assert h.id == "reminder_signoff" and h.value == "Best,\nSam"
    # a counter-example in the last 5
    assert mine_habits(_signoffs("Best,\nSam", "Best,\nSam", "Best,\nSam", "Regards,\nSam")) == []
    one = _signoffs("Best,\nSam")[0]
    assert Outcome.from_json(one.to_json()) == one


def test_a_habit_fills_the_sign_off_and_never_picks_a_branch():
    body = "Hello A,\n\nPlease tell us the date.\n\nKind regards,\nAccounts"
    assert sign_off_of(body) == "Kind regards,\nAccounts"
    habits = mine_habits(_signoffs(*["Best,\nSam"] * 3))
    proposal = Proposal(Action("draft_reminder", {"body": body}, "Draft"), 0.9, "r", rule_id="team")
    filled, used = apply_habits(habits, proposal)
    assert filled.action.params["body"].endswith("Best,\nSam") and "Please tell us the date." in filled.action.params["body"]
    note = habit_note(habits, filled)
    assert used == ("reminder_signoff",) and note and "Best, / Sam" in note
    follow = Proposal(Action("schedule_follow_up", {"date": "2026-12-14"}, "Follow up"), 0.9, "r", rule_id="team")
    assert apply_habits(habits, follow) == (follow, ())


# --- G-user-7: while away the real desk is untouched, the branch has the work and its receipt -------------------------
def test_while_away_main_has_zero_writes_and_the_branch_holds_the_planned_receipt(rig):
    rt, store, L = rig("alex")
    read_reply(rt)
    main0 = desk_dom(rt.page)
    away(rt)
    assert desk_dom(rt.page) == main0 and not rt.results  # zero writes while away
    branch = rt._gap["branch"]
    assert branch is not None and branch.page.context is not rt.page.context and len(rt.page.context.pages) == 1
    card = rt._gap["card"]
    assert card.kind == "ready" and card.action.kind == "schedule_follow_up"
    # the branch really did the work, on its own copy
    assert status(branch.page) == f"Status: {card.action.label.replace('Schedule follow-up for ', 'Follow-up on ')}" \
        or status(branch.page) == f"Status: Follow-up on {card.action.params['date']}"
    assert branch.receipt == f"Follow-up on {card.action.params['date']}" == card.receipt
    # every planned step is a commit with the rule behind it
    assert [c.label for c in branch.commits][-1] == card.action.label and all(c.ok for c in branch.commits)
    assert all(c.rule_id and c.rule_id.startswith("personal:") for c in branch.commits)
    assert [r for r in branch.replayed] == ["INV-311 · Birch Studio", "Read latest reply"] and not branch.skipped
    back(rt)
    assert desk_dom(rt.page) == main0  # the review card is up and the desk still has not been touched
    shown = overlay_state(rt.page)["review"]
    assert "rule personal:vague_week_monday" in shown and card.action.label in shown
    assert rt.page.locator("marble-overlay").get_by_role("button", name="Merge").is_visible()


# --- G-user-3: Merge, Check out, Close -----------------------------------------------------------------------------
def test_merge_gives_the_receipt_the_persons_own_rules_give_and_feeds_the_ledger(rig, browser, tmp_path):
    rt, store, L = rig("alex")
    read_reply(rt)
    away(rt)
    planned = rt._gap["branch"].receipt
    branch_page = rt._gap["branch"].page
    back(rt)
    rt.page.locator("marble-overlay").get_by_role("button", name="Merge").click()
    assert rt.run(until=lambda: bool(rt.results), timeout_s=5)
    assert rt.results[-1][1].ok and status(rt.page) == f"Status: {planned}"
    assert rt._gap is None and branch_page.is_closed()  # the branch is gone
    assert standing(L, "alex", "personal:vague_week_monday") == (1, 1) or standing(L, "alex", FOLLOW_KEY) == (1, 1)
    # control: the same person accepting their own offer on the same case gets the same receipt
    ctl, _, _ = rig("alex", trust=False)
    read_reply(ctl)
    assert ctl.run(until=lambda: ctl.mode == "offer", timeout_s=5)
    ctl.handle({"kind": "accept"})
    assert ctl.run(until=lambda: bool(ctl.results), timeout_s=5)
    assert status(ctl.page) == status(rt.page)


def test_check_out_fills_the_fields_and_stops_before_save(rig):
    rt, store, L = rig("alex")
    read_reply(rt)
    away(rt)
    planned = rt._gap["card"].action.params["date"]
    back(rt)
    rt.page.locator("marble-overlay").get_by_role("button", name="Check out").click()
    assert rt.run(until=lambda: rt._gap is None, timeout_s=5)
    assert rt.page.locator("#date").input_value() == planned
    assert status(rt.page) == "Status: Open" and not rt.page.locator("#notice").text_content().strip()  # no Save pressed
    assert len(rt.page.context.pages) == 1


def test_close_leaves_the_desk_byte_for_byte_and_feeds_only_this_persons_ledger(rig):
    rt, store, L = rig("alex")
    read_reply(rt)
    main0 = desk_dom(rt.page)
    away(rt)
    branch_page = rt._gap["branch"].page
    back(rt)
    rt.page.locator("marble-overlay").get_by_role("button", name="Close").click()
    assert rt.run(until=lambda: rt._gap is None, timeout_s=5)
    assert desk_dom(rt.page) == main0 and not rt.results  # field diff = 0
    assert branch_page.is_closed()
    outcomes = [h["outcome"] for s in L.standings("alex") for h in s.history]
    assert outcomes == ["dismiss"] and L.standings("sam") == []


# --- G-user-4: a gap is a draft with the open question ------------------------------------------------------------
def test_a_gap_is_a_draft_with_only_close_and_the_question_and_changes_nothing(rig):
    rt, store, L = rig("sam")
    read_reply(rt, "INV-312 · Cedar Works")  # bank details changed: the decider abstains, a pinned stop
    main0 = desk_dom(rt.page)
    away(rt)
    card = rt._gap["card"]
    assert card.kind == "draft" and card.question and card.buttons == ("close",)
    assert not rt._gap["branch"].commits and desk_dom(rt.page) == main0
    back(rt)
    shown = overlay_state(rt.page)["review"]
    assert card.question[:30] in shown and "Close" in shown and "Merge" not in shown and "Check out" not in shown
    assert rt.review("merge") is None and rt.review("checkout") is None and not rt.results  # nothing to merge
    assert desk_dom(rt.page) == main0
    rt.page.locator("marble-overlay").get_by_role("button", name="Close").click()
    assert rt.run(until=lambda: rt._gap is None, timeout_s=5)
    assert desk_dom(rt.page) == main0 and L.standings("sam") == []  # a draft has no rule to dismiss


def test_a_plan_over_what_the_person_already_typed_is_a_draft(rig):
    rt, store, L = rig("sam")
    read_reply(rt)
    # their own half-written draft sits in the field (set without events: the tracker still says "deciding")
    rt.page.evaluate("() => { document.getElementById('body').value = 'Hi, quick note'; }")
    main0 = desk_dom(rt.page)
    away(rt)
    card = rt._gap["card"]
    assert card.kind == "draft" and "already started" in card.question and desk_dom(rt.page) == main0


# --- learning from the review: the right person's ledger and habits -----------------------------------------------
def test_merge_teaches_the_persons_sign_off_habit_and_nobody_elses(rig):
    rt, store, L = rig("sam")
    read_reply(rt)
    away(rt)
    card = rt._gap["card"]
    assert card.kind == "ready" and card.action.kind == "draft_reminder"
    back(rt)
    rt.handle({"kind": "review", "choice": "merge"})
    rt.run(timeout_s=0.3)
    assert status(rt.page) == "Status: Reminder drafted"
    assert standing(L, "sam", card.proposal.rule_id) == (1, 1) and L.standings("alex") == []
    reminders = lambda u: [o.final for o in store.load(u).outcomes if o.kind == "draft_reminder"]  # noqa: E731
    assert reminders("sam") == ["Kind regards,\nAccounts"]
    assert reminders("alex") == ["Best,\nAlex"] * 4  # only the seeded ones: nothing from Sam's Merge


def test_a_learned_habit_fills_the_branch_and_check_out_plus_own_save_teaches_the_next_one(rig):
    rt, store, L = rig("sam")
    rt.profile.outcomes = _signoffs(*["Best,\nSam"] * 3)  # three completed cases with the same closing
    read_reply(rt)
    away(rt)
    card, branch = rt._gap["card"], rt._gap["branch"]
    assert card.kind == "ready" and card.action.params["body"].endswith("Best,\nSam")
    assert any(c.habit and "Best, / Sam" in c.habit for c in branch.commits)
    assert "habit: you close reminders" in json.dumps(card.view())
    assert branch.page.locator("#body").input_value().endswith("Best,\nSam")  # the branch used the habit
    back(rt)
    rt.handle({"kind": "review", "choice": "checkout"})
    rt.run(timeout_s=0.3)
    assert status(rt.page) == "Status: Open"
    body = rt.page.locator("#body").input_value()
    assert body.endswith("Best,\nSam")
    # the person edits the sign-off and saves it themselves: that is the new signal, and Check out cost one rung
    rt.page.locator("#body").fill(body.replace("Best,\nSam", "Cheers,\nSam"))
    rt.page.get_by_role("button", name="Save draft").click()
    rt.run(timeout_s=0.6)
    last = lambda p: [o.final for o in p.outcomes if o.kind == "draft_reminder"][-1]  # noqa: E731
    assert last(rt.profile) == "Cheers,\nSam" and last(store.load("sam")) == "Cheers,\nSam"
    assert [h["outcome"] for s in L.standings("sam") for h in s.history] == ["edit"]
    assert L.standings("alex") == []


# --- the person's view is never disturbed while the branch is built ---------------------------------------------------
def view_state(rt):
    ctx = rt.page.context
    return rt.page.evaluate("() => [document.visibilityState, document.hasFocus()]"), ctx.pages.index(rt.page), len(ctx.pages)


def test_building_the_branch_changes_neither_visibility_focus_nor_the_active_page(rig, monkeypatch):
    import marble_cognition.browser.runtime as R

    rt, store, L = rig("alex")
    read_reply(rt)
    rt.page.bring_to_front()
    before = view_state(rt)
    assert before[0][0] == "visible"
    # an idle walk-off (no tab or focus signal at all): the plan is built while the tab stays exactly as it was
    real = R._now_ms
    monkeypatch.setattr(R, "_now_ms", lambda: real() + 120_000)
    rt.tick()
    assert rt.run(until=lambda: rt._gap is not None and rt._gap["card"] is not None, timeout_s=5)
    assert rt._gap["card"].kind == "ready" and rt._gap["branch"].page.context is not rt.page.context
    assert view_state(rt) == before  # same visibilityState, same hasFocus, same page index, no extra tab


def test_a_blur_alone_is_a_walk_off_and_focus_back_is_a_return(rig):
    rt, store, L = rig("alex")
    read_reply(rt)
    main0 = desk_dom(rt.page)
    rt.page.evaluate("() => window.dispatchEvent(new Event('blur'))")  # the window lost focus
    assert rt.run(until=lambda: rt._gap is not None and rt._gap["card"] is not None, timeout_s=5)
    assert desk_dom(rt.page) == main0 and rt.mode == "silent"
    rt.page.evaluate("() => window.dispatchEvent(new Event('focus'))")
    assert rt.run(until=lambda: rt.mode == "review", timeout_s=5)
    assert desk_dom(rt.page) == main0


def test_a_hidden_tab_event_alone_is_a_walk_off_and_showing_it_again_is_a_return(rig):
    rt, store, L = rig("alex")
    read_reply(rt)
    main0 = desk_dom(rt.page)
    fake_hidden(rt.page)  # the product's own visibilitychange listener, no OS focus involved
    assert rt.run(until=lambda: rt._gap is not None and rt._gap["card"] is not None, timeout_s=8)
    assert desk_dom(rt.page) == main0
    fake_hidden(rt.page, False)
    assert rt.run(until=lambda: rt.mode == "review", timeout_s=8)
    assert desk_dom(rt.page) == main0


def test_the_idle_path_alone_always_triggers_the_gap_and_the_card_on_a_touch(rig):
    """No hidden, no blur, nothing from the OS: just a short walked_off_ms and a quiet person. This is the recording-safe
    trigger."""
    from marble_cognition.gaps import Timing

    rt, store, L = rig("alex")
    rt._timing = Timing(walked_off_ms=1200)
    read_reply(rt)
    main0 = desk_dom(rt.page)
    assert rt.run(until=lambda: rt._gap is not None and rt._gap["card"] is not None, timeout_s=10)
    assert "idle" in rt._gap["reason"] and rt._gap["by_tab"] is False
    assert desk_dom(rt.page) == main0 and rt.mode == "silent"
    rt.page.mouse.move(40, 300)
    rt.page.mouse.click(5, 700)  # the person is back
    assert rt.run(until=lambda: rt.mode == "review", timeout_s=8)
    assert desk_dom(rt.page) == main0


# --- a real switch-away in a headed window (skips cleanly with no display) ----------------------------------------------
def _headed_possible() -> bool:
    import os
    import sys

    return sys.platform in ("darwin", "win32") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


@pytest.mark.skipif(not _headed_possible(), reason="no display: a headed window can't open here")
def test_headed_really_switching_away_triggers_the_gap_and_the_card_on_return(pw, tmp_path, capsys):
    if True:
        try:
            b = pw.chromium.launch(channel="chrome", headless=False)
        except Exception as e:
            pytest.skip(f"headed Chrome can't launch: {e}")
        try:
            store = ProfileStore(tmp_path / "profiles")
            seed(store)
            rt = open_desk(b, "invoice", out=tmp_path, log=lambda *_: None, user_id="alex", store=store, learn_seeded=False)
            read_reply(rt, "INV-204 · Fern Workshop")
            main0 = desk_dom(rt.page)
            # a real switch, verified: whether the OS lets another tab take focus depends on which app is in front, so if
            # the desk's own state did not flip we skip with what we saw (the hidden/blur/idle tests below always run).
            other, seen = switch_away(rt)
            if seen is None:
                pytest.skip(f"the OS did not take focus from the desk (state {desk_state(rt.page)}): a real switch can't "
                            "be driven here; the hidden, blur and idle paths are covered by the tests around this one")
            with capsys.disabled():
                print(f"\nheaded harness: desk after another tab is brought to front (headed Chrome, real focus) -> visibility/focus {seen}")
            assert rt.run(until=lambda: rt._gap is not None and rt._gap["card"] is not None, timeout_s=8), \
                f"switching to another window did not trigger the gap (desk state {seen})"
            assert desk_dom(rt.page) == main0 and status(rt.page) == "Status: Open"  # planned on the copy only
            assert rt._gap["branch"].page.context is not rt.page.context
            rt.page.bring_to_front()  # back
            assert rt.run(until=lambda: rt.mode == "review", timeout_s=8)
            assert desk_dom(rt.page) == main0
        finally:
            for c in list(b.contexts):
                c.close()
            b.close()
