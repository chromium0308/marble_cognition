"""Profiles lite in the real overlay: picker, same case -> different offers, panel, Forget, Forget me."""
from __future__ import annotations

import json

import pytest

from marble_cognition.browser.app import open_desk
from marble_cognition.profile import ProfileStore
from marble_cognition.profile.seed import seed

CASE = [{"id": "INV-311", "name": "Birch Studio", "reply": "We will pay by the end of next week."}]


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
def rt(browser, tmp_path):
    store = ProfileStore(tmp_path / "profiles")
    seed(store)
    r = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, user_id="alex", store=store)
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps(CASE), encoding="utf-8")
    r.page.locator("#load").set_input_files(str(cases))
    r.page.get_by_role("button", name="INV-311 · Birch Studio").click()
    r.run(timeout_s=0.4)
    r.page.get_by_role("button", name="Read latest reply").click()
    yield r
    r.page.context.close()


def offer(rt):
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=10)
    return rt.nudge


def pick(rt, user):
    rt.page.locator("marble-overlay select").select_option(user)
    assert rt.run(until=lambda: rt.user_id == user or rt.user_id.startswith("person-"), timeout_s=5)
    rt.run(timeout_s=0.5)


def test_same_case_different_offers_citing_own_rule(rt):
    a = offer(rt).proposal
    assert a.action.label == "Schedule follow-up for Mon 21 Dec" and "INV-311" in a.rationale
    pick(rt, "sam")
    s = offer(rt).proposal
    assert s.action.label == "Draft reminder to Birch Studio" and "INV-322" in s.rationale
    assert "Sam usually pauses 3.0 s" in rt.nudge.reason
    pick(rt, "alex")
    assert "Alex usually pauses 0.6 s" in offer(rt).reason


def test_picker_lists_people_and_new_person_gets_team_default(rt):
    opts = rt.page.locator("marble-overlay option").all_text_contents()
    assert opts == ["Alex", "Sam", "New person"]
    pick(rt, "new")
    assert rt.user_id == "person-1"
    p = offer(rt).proposal
    assert p.rule_id is None and "Your rule" not in p.rationale
    assert rt.profile.know() == []


def test_panel_forget_rule_changes_the_proposal(rt):
    offer(rt)
    rt.page.locator("marble-overlay .aboutbtn").click()
    rows = rt.page.locator("marble-overlay .know .row span").all_text_contents()
    assert len(rows) == 3 and "INV-311" in rows[0] and "Best, Alex" in rows[1]
    rt.page.locator("marble-overlay .know .row button").first.click()
    assert rt.run(until=lambda: not rt.profile.rules, timeout_s=5)
    rt.run(timeout_s=0.6)
    assert "Your rule" not in rt.nudge.proposal.rationale  # back to the team default
    assert "alex" in ProfileStore(rt.store.root).list_users()
    assert ProfileStore(rt.store.root).load("alex").rules == []


def test_forget_me_deletes_the_folder_and_starts_a_new_person(rt):
    root = rt.store.root
    assert (root / "alex").exists()
    rt.page.locator("marble-overlay .aboutbtn").click()
    rt.page.locator("marble-overlay .forgetme").click()
    assert rt.run(until=lambda: rt.user_id.startswith("person-"), timeout_s=5)
    assert not (root / "alex").exists() and (root / "sam").exists()
    assert rt.profile.rules == [] and rt.profile.know() == []


def test_live_events_add_rhythm_samples_and_persist(rt):
    before = len(rt.profile.rhythm.between_steps_ms)
    for _ in range(6):  # more than the batch size, so it persists
        rt.page.get_by_role("button", name="Read latest reply").click()
        rt.run(timeout_s=0.3)
    assert len(rt.profile.rhythm.between_steps_ms) > before
    saved = ProfileStore(rt.store.root).load("alex")
    assert len(saved.rhythm.between_steps_ms) > 0


def test_seeded_profiles_stay_frozen_unless_learn(browser, tmp_path):
    store = ProfileStore(tmp_path / "profiles")
    seed(store)
    r = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, user_id="alex", store=store, learn_seeded=False)
    try:
        before = list(r.profile.rhythm.between_steps_ms)
        for _ in range(3):
            r.page.get_by_role("button", name="INV-118 · Alder Studio").click()
            r.run(timeout_s=0.3)
        assert r.profile.rhythm.between_steps_ms == before
    finally:
        r.page.context.close()
