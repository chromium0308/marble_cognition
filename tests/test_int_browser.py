"""E2 (profiles) + E3 (away review) + L7 (trust) together, in real Chrome, one runtime/session each.

These pin the seams between the three lanes: one user_id, E3's walk-off time read from E2's real thresholds,
L7's per-person ledger, and the three overlay panels coexisting.
"""
from __future__ import annotations

import pytest

import marble_cognition.browser.runtime as R
from marble_cognition.browser.app import open_desk
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.models import Mode, Phase
from marble_cognition.policy import QuietPolicy
from marble_cognition.profile import ProfileStore
from marble_cognition.profile.seed import seed
from marble_cognition.trust import OFFER, TrustLedger

KEY = "invoice-follow-up:schedule_follow_up"
SAM_KEY = "invoice-follow-up:draft_reminder"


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
def rig(browser, tmp_path):
    made = []

    def build(user="alex", trust=False):
        store = ProfileStore(tmp_path / "profiles")
        seed(store)
        parts = {}
        ledger = None
        if trust:
            ledger = TrustLedger(tmp_path / "trust.json")
            parts = {"trust": ledger, "policy": QuietPolicy(trust=ledger)}
        # learn_seeded=False: Alex and Sam keep their seeded rhythm, so their thresholds are fixed numbers
        rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, user_id=user, store=store,
                       learn_seeded=False, **parts)
        made.append(rt)
        return rt, store, ledger

    yield build
    for rt in made:
        rt.page.context.close()


def pick(rt, user):
    rt.page.locator("marble-overlay select").select_option(user)
    assert rt.run(until=lambda: rt.user_id == user, timeout_s=5)
    rt.run(timeout_s=0.5)


def at_decision(rt):
    rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    rt.page.get_by_role("button", name="Read latest reply").click()
    rt.run(timeout_s=0.4)
    assert rt.tracker.state.phase is Phase.AT_DECISION


def status(rt) -> str:
    return " ".join(rt.page.locator("#status").text_content().split())


def desk_snapshot(rt):
    return (status(rt), rt.page.locator("#date").input_value(), rt.page.locator("#body").input_value())


def ledger_snapshot(ledger, user):
    return [(s.key, s.accepts, s.outcomes, s.streak, s.rung) for s in ledger.standings(user)]


# --- (a) Alex and Sam walk off at different times, read from E2's real ProfileStore -------------------------------
def test_alex_and_sam_get_different_walk_off_times(rig, monkeypatch):
    rt, store, _ = rig("alex")
    alex_ms, sam_ms = store.load("alex").thresholds().walked_off_ms, store.load("sam").thresholds().walked_off_ms
    assert alex_ms < sam_ms  # fast Alex, deliberate Sam
    assert rt.timing.walked_off_ms == alex_ms  # the real store number, not a stand-in default

    at_decision(rt)
    real = R._now_ms
    idle = (alex_ms + sam_ms) // 2  # idle long enough for Alex to have walked off, not long enough for Sam
    monkeypatch.setattr(R, "_now_ms", lambda: real() + idle)
    rt.tick()
    assert rt._gap is not None and rt.mode == "silent"  # Alex: walked off, the plan is made on the side

    pick(rt, "sam")  # switching person drops Alex's pending plan and reads Sam's thresholds
    assert rt.timing.walked_off_ms == sam_ms and rt._gap is None
    rt.tick()
    assert rt._gap is None and rt.mode != "review"  # same idle time: Sam has not walked off

    monkeypatch.setattr(R, "_now_ms", lambda: real() + sam_ms + 2000)
    rt.tick()
    assert rt._gap is not None  # long enough now for Sam too
    assert status(rt) == "Status: Open"  # and nothing was written either time


# --- (b) trust panel and profile picker in one session, ledger per user_id --------------------------------------------
def test_trust_panel_and_profile_picker_in_one_session(rig):
    rt, store, L = rig("alex", trust=True)
    for _ in range(3):
        L.record("alex", KEY, "accept", "old")
    L.configure("alex", KEY, say="Alex's follow-up rule")
    L.record("sam", SAM_KEY, "dismiss", "old")
    L.configure("sam", SAM_KEY, say="Sam's reminder rule")
    assert L.standing("alex", KEY).rung == OFFER

    rt.page.mouse.click(5, 700)
    rt.page.keyboard.press("t")  # the trust panel
    assert rt.run(until=lambda: "Alex's follow-up rule" in overlay_state(rt.page)["trust"], timeout_s=3)
    assert "Sam's reminder rule" not in overlay_state(rt.page)["trust"]
    assert rt.page.locator("marble-overlay .who").is_visible()  # the picker is there with the trust panel open

    pick(rt, "sam")  # the ledger switches with the person (it is not just reset)
    assert rt.run(until=lambda: "Sam's reminder rule" in overlay_state(rt.page)["trust"], timeout_s=3)
    assert "Alex's follow-up rule" not in overlay_state(rt.page)["trust"]
    assert rt.policy.trust is L  # the per-person policy config kept the ledger
    rt.page.locator("marble-overlay .aboutbtn").click()  # the E2 panel opens alongside the trust panel
    assert rt.page.locator("marble-overlay .know").is_visible() and rt.page.locator("marble-overlay .trust").is_visible()
    assert "Sam" in rt.page.locator("marble-overlay .know h4").text_content()

    pick(rt, "alex")  # and back: Alex's earned rung is still there
    assert rt.run(until=lambda: "Alex's follow-up rule" in overlay_state(rt.page)["trust"], timeout_s=3)
    assert L.standing("alex", KEY).rung == OFFER and L.standing("alex", KEY).accepts == 3

    rt.page.locator("marble-overlay .reset").click()  # Reset trust clears the person on screen only
    assert rt.run(until=lambda: L.standing("alex", KEY).accepts == 0, timeout_s=3)
    assert L.standing("sam", SAM_KEY).outcomes == 1


def test_keys_do_not_clash_t_toggles_trust_and_question_mark_the_why(rig):
    rt, _, _ = rig("alex", trust=True)
    at_decision(rt)
    rt.page.mouse.click(5, 700)
    rt.page.keyboard.press("t")
    rt.run(timeout_s=0.3)
    assert rt.page.locator("marble-overlay .trust").is_visible()
    rt.page.keyboard.press("?")
    rt.run(timeout_s=0.3)
    assert rt.page.locator("marble-overlay .why").is_visible() and rt.page.locator("marble-overlay .trust").is_visible()
    rt.page.keyboard.press("t")
    rt.run(timeout_s=0.3)
    assert not rt.page.locator("marble-overlay .trust").is_visible()


# --- (c) away review: nothing written before Merge; Close changes nothing ------------------------------------------
def walk_off_and_back(rt):
    rt.handle({"kind": "visibility", "hidden": True})
    rt.run(timeout_s=0.5)
    assert rt._gap is not None and rt.mode == "silent"
    rt.handle({"kind": "visibility", "hidden": False})
    assert rt.run(until=lambda: rt.mode == "review", timeout_s=3)


def test_away_review_merge_writes_nothing_before_merge(rig):
    rt, store, L = rig("alex", trust=True)
    at_decision(rt)
    desk0, ledger0, profile0 = desk_snapshot(rt), ledger_snapshot(L, "alex"), store.load("alex").to_json()
    walk_off_and_back(rt)
    assert rt.nudge.mode is Mode.REVIEW and "Merge" in overlay_state(rt.page)["review"]
    assert desk_snapshot(rt) == desk0 and status(rt) == "Status: Open"  # the card only proposes
    assert not rt.results and ledger_snapshot(L, "alex") == ledger0 and rt.counts["accepts"] == 0
    rt.page.locator("marble-overlay").get_by_role("button", name="Merge").click()
    assert rt.run(until=lambda: bool(rt.results), timeout_s=5)
    assert status(rt) != "Status: Open" and rt.results[-1][1].ok  # Merge is the only write, verified on screen
    assert store.load("alex").to_json() == profile0  # and it never edits who they are


def test_away_review_close_changes_nothing(rig):
    rt, store, L = rig("sam", trust=True)
    at_decision(rt)
    desk0, ledger0 = desk_snapshot(rt), ledger_snapshot(L, "sam")
    counts0 = dict(rt.counts)
    walk_off_and_back(rt)
    rt.page.locator("marble-overlay").get_by_role("button", name="Close").click()
    assert rt.run(until=lambda: rt._gap is None, timeout_s=3)
    assert desk_snapshot(rt) == desk0 and not rt.results
    assert rt.counts == counts0 and rt.profile.user_id == "sam"
    # L9: Close is a dismissal for the rule the plan used, for Sam only; the desk itself is untouched
    assert sum(o for _, _, o, *_ in ledger0) == 0 and sum(o for _, _, o, *_ in ledger_snapshot(L, "sam")) == 1
    assert ledger_snapshot(L, "alex") == []


# --- --reversible composes with the profile, trust and the away review -------------------------------------------------
def test_reversible_desk_with_profile_trust_and_away_review(browser, tmp_path):
    store = ProfileStore(tmp_path / "profiles")
    seed(store)
    L = TrustLedger(tmp_path / "trust.json")
    rt = open_desk(browser, "invoice", out=tmp_path, reversible=True, log=lambda *_: None, user_id="alex", store=store,
                   learn_seeded=False, trust=L, policy=QuietPolicy(trust=L))
    try:
        assert rt.user_id == "alex" and rt.policy.trust is L and rt.timing.walked_off_ms == 10_000
        at_decision(rt)
        before = desk_snapshot(rt)
        walk_off_and_back(rt)
        assert desk_snapshot(rt) == before  # still nothing written on the reversible desk
        rt.page.locator("marble-overlay").get_by_role("button", name="Merge").click()
        assert rt.run(until=lambda: bool(rt.results), timeout_s=5)
        assert status(rt) != before[0] and rt._undo is not None  # reversible: Merge arms a real Ctrl+Z
        rt.page.mouse.click(5, 700)
        rt.page.keyboard.press("Control+z")
        assert rt.run(until=lambda: status(rt) == before[0], timeout_s=5)
        pick(rt, "sam")  # and the person can still be switched with the reversible desk open
        assert rt.user_id == "sam" and rt.timing.walked_off_ms > 10_000
    finally:
        rt.page.context.close()
