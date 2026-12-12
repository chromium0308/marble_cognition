"""Lychee overlay keys: Tab, u, digits and ? never act while a text field has focus, even one the desk focused by itself."""
from __future__ import annotations

import pytest
from playwright.sync_api import sync_playwright

from marble_cognition.lychee.app import launch, open_desks
from marble_cognition.lychee.overlay import overlay_state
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


def test_typing_u_in_a_desk_focused_reply_box_does_not_undo(rig, monkeypatch):
    # this test spends real seconds typing between filing and clicking Undo; on a slow CI runner that outlived the
    # 5 s undo window, so the Undo click found nothing to undo. Widen the window for this test only.
    import marble_cognition.lychee.runtime as R
    monkeypatch.setattr(R, "UNDO_MS", 60_000)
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


def test_an_offer_painting_never_takes_the_caret_from_the_reply_box(rig):
    """S-1: open a thread (the desk focuses Reply), read, the offer paints, then type: the words land in Reply."""
    rt, s = rig, rig.slack
    mid = s.evaluate("t => window.__slack.post({author: 'Ines', text: t})", BUG)
    s.get_by_role("button", name=f"Open thread {mid}", exact=True).click()
    assert s.evaluate("document.activeElement.id") == "reply-text"
    assert rt.run(lambda: rt.mode == "offer" and rt.focus == mid, timeout_s=15), rt.reason
    assert s.evaluate("document.activeElement.id") == "reply-text"  # the offer did not blur it
    assert "text box" in (overlay_state(s) or {})["note"]  # and the card says which keys need the caret elsewhere
    s.keyboard.type("thanks")
    rt.run(timeout_s=0.6)
    assert s.get_by_label("Reply", exact=True).input_value() == "thanks"
    assert rt.flow is None and not rt.results


def test_card_buttons_work_with_the_caret_in_the_reply_box_and_leave_it_there(rig):
    rt, s = rig, rig.slack
    mid = s.evaluate("t => window.__slack.post({author: 'Ines', text: t})", BUG)
    s.get_by_role("button", name=f"Open thread {mid}", exact=True).click()
    assert rt.run(lambda: rt.mode == "offer" and rt.focus == mid, timeout_s=15), rt.reason
    card = s.locator("lychee-overlay")
    card.get_by_role("button", name="Review", exact=True).click()
    assert rt.run(lambda: rt.mode in ("ask", "preview"), timeout_s=5)
    for _ in range(4):
        if rt.mode != "ask":
            break
        card.locator("button.opt").first.click()
        rt.run(timeout_s=0.4)
    assert rt.mode == "preview" and s.evaluate("document.activeElement.id") == "reply-text"
    before = n_issues(rt)
    card.get_by_role("button", name="File it", exact=True).click()
    assert rt.run(lambda: rt.mode == "reply", timeout_s=20), (rt.mode, rt.errors)
    assert n_issues(rt) == before + 1
    card.get_by_role("button", name="Skip the reply", exact=True).click()
    assert rt.run(lambda: rt.mode == "done", timeout_s=10)
    assert not rt.results[-1].reply_id and "reply skipped" in rt.results[-1].message


def test_the_preview_card_does_not_cover_the_message_being_filed(rig):
    rt = rig
    mid = to_preview(rt)
    rt.run(timeout_s=0.3)
    box = rt.slack.evaluate(
        "id => { const c = document.querySelector('lychee-overlay').getBoundingClientRect(); const m = document.querySelector(`article.msg[data-msg-id=\"${id}\"] .msg-text`);"
        " const r = document.createRange(); r.selectNodeContents(m); return [...r.getClientRects()].some(q => !(q.right <= c.left || q.left >= c.right || q.bottom <= c.top || q.top >= c.bottom)); }", mid)
    assert box is False


def _to_reply_card_via_buttons(rt, mid):
    """Open the thread (the desk puts the caret in Reply), then Review -> options -> File it, all by card buttons."""
    s = rt.slack
    s.get_by_role("button", name=f"Open thread {mid}", exact=True).click()
    assert s.evaluate("document.activeElement.id") == "reply-text"
    assert rt.run(lambda: rt.mode == "offer" and rt.focus == mid, timeout_s=15), rt.reason
    card = s.locator("lychee-overlay")
    card.get_by_role("button", name="Review", exact=True).click()
    assert rt.run(lambda: rt.mode in ("ask", "preview"), timeout_s=5)
    for _ in range(4):
        if rt.mode != "ask":
            break
        card.locator("button.opt").first.click()
        rt.run(timeout_s=0.4)
    assert rt.mode == "preview"
    card.get_by_role("button", name="File it", exact=True).click()
    assert rt.run(lambda: rt.mode == "reply", timeout_s=20), (rt.mode, rt.errors)
    return card


def _jira_keys(rt):
    return rt.jira.evaluate("window.__jira.issues().map(i => i.key)")


def _reply_count(rt):
    return rt.slack.evaluate("document.querySelectorAll('#thread .reply').length")


def test_b1_stray_u_and_ctrl_z_after_send_the_reply_keep_the_ticket_and_reply(rig):
    """B-1: the executor clicked the desk's Send reply and left focus on it (not a text control), so a stray `u` / Ctrl+Z
    undid the ticket the person had just confirmed. The caret goes back where the person had it."""
    rt, s = rig, rig.slack
    mid = s.evaluate("t => window.__slack.post({author: 'Ines', text: t})", BUG)
    card = _to_reply_card_via_buttons(rt, mid)
    keys_before, replies_before = _jira_keys(rt), _reply_count(rt)
    card.get_by_role("button", name="Send the reply", exact=True).click()
    assert rt.run(lambda: rt.undo_info is not None and rt.mode == "done", timeout_s=20), (rt.mode, rt.errors)
    assert rt.undo_info.reply_id and _reply_count(rt) == replies_before + 1
    assert s.evaluate("document.activeElement.id") == "reply-text"  # the person's caret, restored
    s.keyboard.type("u")
    s.keyboard.press("Control+z")
    s.keyboard.press("Meta+z")
    rt.run(timeout_s=1.5)
    assert rt.undo_info is not None and rt.filed[mid]  # still undoable, not undone
    assert _jira_keys(rt) == keys_before and len(keys_before) >= 1
    assert _reply_count(rt) == replies_before + 1
    # the explicit Undo button still works afterwards
    card.get_by_role("button", name="Undo").click()
    assert rt.run(lambda: rt.undo_info is None and rt.mode != "working", timeout_s=10)
    assert len(_jira_keys(rt)) == len(keys_before) - 1


def test_b1_nothing_focused_before_send_blurs_to_body_and_explicit_u_still_undoes(rig):
    """Smoke step d: with nothing focused, `u` is the explicit undo. Focus after the write is the body, never #send-reply."""
    rt, s = rig, rig.slack
    mid = s.evaluate("t => window.__slack.post({author: 'Ines', text: t})", BUG)
    card = _to_reply_card_via_buttons(rt, mid)
    s.evaluate("document.activeElement && document.activeElement.blur()")
    assert s.evaluate("document.activeElement === document.body")
    card.get_by_role("button", name="Send the reply", exact=True).click()
    assert rt.run(lambda: rt.undo_info is not None and rt.mode == "done", timeout_s=20), (rt.mode, rt.errors)
    assert s.evaluate("document.activeElement === document.body")
    n = len(_jira_keys(rt))
    s.keyboard.press("u")
    assert rt.run(lambda: rt.undo_info is None and rt.mode != "working", timeout_s=10)
    assert len(_jira_keys(rt)) == n - 1


def test_repeated_tab_on_one_offer_writes_exactly_once(rig):
    """Tab pressed many times, fast, on each card: one ticket, one reply (a held Tab auto-repeats)."""
    rt, s = rig, rig.slack
    mid = s.evaluate("t => window.__slack.post({author: 'Ines', text: t})", BUG)
    assert rt.run(lambda: rt.mode == "offer" and rt.focus == mid, timeout_s=15), rt.reason
    before = len(_jira_keys(rt))
    s.keyboard.press("Tab")  # accept the offer ...
    for _ in range(5):
        s.keyboard.press("Tab")  # ... and hammer: later Tabs name a card that is gone
    assert rt.run(lambda: rt.mode in ("ask", "preview"), timeout_s=5)
    rt.run(timeout_s=0.5)
    assert rt.flow is not None and not rt.results and len(_jira_keys(rt)) == before  # still only asking / previewing
    for _ in range(4):
        if rt.mode != "ask":
            break
        s.keyboard.press("1")
        rt.run(timeout_s=0.5)
    assert rt.mode == "preview"
    for _ in range(4):
        s.keyboard.press("Tab")  # File it, four times
    assert rt.run(lambda: rt.mode == "reply", timeout_s=20), (rt.mode, rt.errors)
    rt.run(timeout_s=1.0)
    assert len(_jira_keys(rt)) == before + 1 and _reply_count(rt) == 0 and rt.mode == "reply"
    for _ in range(4):
        s.keyboard.press("Tab")  # Send the reply, four times
    assert rt.run(lambda: rt.undo_info is not None and rt.mode == "done", timeout_s=20), (rt.mode, rt.errors)
    rt.run(timeout_s=1.0)
    assert len(_jira_keys(rt)) == before + 1 and _reply_count(rt) == 1 and len(rt.results) == 1
