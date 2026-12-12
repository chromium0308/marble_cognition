"""Lychee overlay keys: Tab, u, digits and ? never act while a text field has focus, even one the desk focused by itself."""
from __future__ import annotations

import pytest
from playwright.sync_api import sync_playwright

from marble_cognition.lychee.app import launch, open_desks
from marble_cognition.lychee.recipe import RecipeStore
from marble_cognition.lychee.runtime import SEEDS

BUG = ("Checkout button does nothing on Edge since this morning. Steps: 1) add any item to the cart 2) click Checkout "
       "3) nothing happens. Worked yesterday.")


@pytest.fixture()
def rig(tmp_path):
    with sync_playwright() as pw:
        try:
            browser = launch(pw, headless=True, log=lambda _t: None)
        except Exception as e:  # pragma: no cover
            pytest.skip(f"no browser: {e}")
        rt = open_desks(browser, RecipeStore([SEEDS]).all(), out_dir=tmp_path, runs_dir=tmp_path / "runs",
                        status_file=tmp_path / "status.json", log=lambda _t: None, validate=False)
        yield rt
        rt.close()
        rt.pages[0].context.close()
        browser.close()


def to_preview(rt):
    s = rt.slack
    mid = s.evaluate("t => window.__slack.post({author: 'Ines', text: t})", BUG)
    assert rt.run(lambda: rt.mode == "offer" and rt.focus == mid, timeout_s=15), rt.reason
    s.keyboard.press("Tab")
    for _ in range(4):
        assert rt.run(lambda: rt.mode in ("ask", "preview"), timeout_s=5)
        if rt.mode == "preview":
            break
        s.keyboard.press("1")
        rt.run(timeout_s=0.5)
    assert rt.mode == "preview"
    return mid


def n_issues(rt):
    return rt.jira.evaluate("window.__jira.issues().length")


def test_tab_in_a_desk_focused_jira_field_does_not_file(rig):
    rt = rig
    to_preview(rt)
    before = n_issues(rt)
    rt.jira.get_by_role("button", name="Create issue", exact=True).click()  # the desk focuses Summary by itself
    assert rt.jira.evaluate("document.activeElement.id") == "summary"
    rt.jira.keyboard.press("Tab")
    rt.run(timeout_s=1.5)
    assert rt.jira.evaluate("document.activeElement.id") != "summary"  # Tab moved the caret, as in any form
    assert n_issues(rt) == before and rt.flow is not None and rt.mode == "preview" and not rt.results


def test_typing_u_in_a_desk_focused_reply_box_does_not_undo(rig):
    rt = rig
    mid = to_preview(rt)
    rt.slack.keyboard.press("Tab")
    assert rt.run(lambda: rt.mode == "reply", timeout_s=20), (rt.mode, rt.errors)
    rt.slack.keyboard.press("Tab")
    assert rt.run(lambda: rt.undo_info is not None and rt.mode == "done", timeout_s=20), (rt.mode, rt.errors)
    after_filing = n_issues(rt)
    rt.slack.get_by_role("button", name="Open thread M-1", exact=True).click()  # the desk focuses Reply by itself
    assert rt.slack.evaluate("document.activeElement.id") == "reply-text"
    rt.slack.keyboard.type("uh, thanks ? 1")
    rt.run(timeout_s=1.5)
    assert rt.slack.get_by_label("Reply", exact=True).input_value() == "uh, thanks ? 1"
    assert n_issues(rt) == after_filing and rt.undo_info is not None and rt.filed[mid]
    # the Undo button still works with the keyboard in a field
    rt.slack.locator("lychee-overlay").get_by_role("button", name="Undo").click()
    assert rt.run(lambda: rt.undo_info is None and rt.mode != "working", timeout_s=10)
    assert n_issues(rt) == after_filing - 1
