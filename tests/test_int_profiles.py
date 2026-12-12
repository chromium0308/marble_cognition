"""int-profiles (L8 + L9): the live accept / edit path feeds `UserProfile.record_outcome` (L8 left it unwired), and the
review outcomes (Merge, Check out) feed the same habits. One habit model: profile/habits.py."""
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


def build(browser, tmp_path, reversible=False):
    store = ProfileStore(tmp_path / "profiles")
    seed(store)
    rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, user_id="sam", store=store, learn_seeded=False,
                   reversible=reversible)
    case = "INV-118 · Alder Studio"  # the reversible desk has its own fixed cases
    if not reversible:
        cases = tmp_path / "cases.json"
        cases.write_text(json.dumps(CASE), encoding="utf-8")
        rt.page.locator("#load").set_input_files(str(cases))
        case = "INV-311 · Birch Studio"
    rt.page.get_by_role("button", name=case).click()
    rt.run(timeout_s=0.4)
    rt.page.get_by_role("button", name="Read latest reply").click()
    return rt, store


@pytest.fixture
def rig(browser, tmp_path):
    rt, store = build(browser, tmp_path)
    yield rt, store
    rt.page.context.close()


@pytest.fixture
def rig_reversible(browser, tmp_path):
    rt, store = build(browser, tmp_path, reversible=True)
    yield rt, store
    rt.page.context.close()


def reminders(store, user="sam"):
    return [(o.case_id, o.final) for o in store.load(user).outcomes if o.kind == "draft_reminder"]


def test_live_accept_then_edit_feeds_record_outcome(rig):
    rt, store = rig
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=10)
    assert rt.nudge.proposal.action.kind == "draft_reminder"
    assert reminders(store) == []
    rt.accept()
    rt.run(timeout_s=0.4)
    assert rt.page.locator("#status").text_content() == "Status: Reminder drafted"
    # accepted as offered: the outcome is the neutral closing, saved for Sam only
    assert reminders(store) == [("INV-311", "Kind regards,\nAccounts")]
    assert reminders(store, "alex") == [(f"INV-30{i}", "Best,\nAlex") for i in (1, 2, 3, 4)]
    # they then change the closing and save it themselves: what they ended with replaces the accepted one
    body = rt.page.locator("#body").input_value()
    rt.page.locator("#body").fill(body.replace("Kind regards,\nAccounts", "Cheers,\nSam"))
    rt.page.get_by_role("button", name="Save draft").click()
    rt.run(timeout_s=0.6)
    assert reminders(store) == [("INV-311", "Cheers,\nSam")]  # one outcome per case


def test_undo_takes_the_accepted_outcome_back(rig_reversible):
    rt, store = rig_reversible
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=10)
    rt.accept()
    rt.run(timeout_s=0.4)
    assert reminders(store) == [("INV-118", "Kind regards,\nAccounts")]
    rt.undo()
    rt.run(timeout_s=0.3)
    assert reminders(store) == []
