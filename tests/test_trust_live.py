"""Round 2 (L7): the Do rung acting live in real Chrome on the reversible practice desk, with the real tracker, decider
and policy. A synthetic invoice desk variant (browser/practice/) whose saves its own "Undo last save" gives back."""
import pytest
from test_browser import browser  # noqa: F401  (fixture)

from marble_cognition.browser.app import open_desk
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.policy import QuietPolicy
from marble_cognition.trust import ASK, DO, TrustLedger

FOLLOW_KEY = "invoice-follow-up:schedule_follow_up"
REMIND_KEY = "invoice-follow-up:draft_reminder"

DOM_STATE = """() => {
  const $ = id => document.getElementById(id), t = id => $(id).textContent.replace(/\\s+/g, ' ').trim();
  return {status: t('status'), receipt: t('receipt'), notice: t('notice'), body: $('body').value, date: $('date').value,
          draft_open: $('draft').open, follow_open: $('follow').open, reopen_disabled: $('reopen').disabled,
          reply_visible: !$('msg').hidden, case_visible: !$('case').hidden, heading: t('heading')};
}"""


def dom(page):
    return page.evaluate(DOM_STATE)


@pytest.fixture
def live(browser, tmp_path):
    made = []

    def build(do_keys=(FOLLOW_KEY, REMIND_KEY)):
        L = TrustLedger(tmp_path / "trust.json")
        for key in do_keys:
            for i in range(6):
                L.record("default", key, "accept", f"old-{i}")
            assert L.standing("default", key).rung == DO
        rt = open_desk(browser, "invoice", out=tmp_path, reversible=True, log=lambda *_: None,
                       trust=L, policy=QuietPolicy(trust=L))  # real tracker + decider
        made.append(rt)
        return rt, L

    yield build
    for rt in made:
        rt.page.context.close()


def open_and_read(rt, case):
    rt.page.get_by_role("button", name=case).click()
    rt.page.get_by_role("button", name="Read latest reply").click()


def test_a_do_rung_acts_offers_a_visible_undo_and_undo_restores_the_exact_dom(live):
    rt, L = live()
    page = rt.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()
    before = dom(page)
    assert before["status"] == "Status: Open" and before["receipt"] == "Receipt: none" and before["reopen_disabled"]
    # No keypress: the rule is at Do, the case is Open and the reply is on screen.
    assert rt.run(until=lambda: bool(rt.results), timeout_s=8), rt.nudge
    action, result = rt.results[-1]
    assert result.ok and action.kind == "schedule_follow_up"
    after = dom(page)
    assert after["status"] == "Status: Follow-up on 2026-12-14" and after["date"] == "2026-12-14"
    assert after["receipt"] == "Receipt: R-1 · Follow-up on 2026-12-14" and after["notice"] == "Saved locally."
    assert rt.counts["accepts"] == 0  # nobody pressed Tab
    card = overlay_state(page)
    assert "Ctrl+Z to undo (5 s)" in card["status"] and card["status"].startswith("Done · verified:")  # visible undo
    page.screenshot(path=str(rt.out_dir / "trust-do-acted.png"))
    page.keyboard.press("Control+z")
    assert rt.run(until=lambda: overlay_state(page)["status"].startswith("Undone"), timeout_s=5)
    assert dom(page) == before  # status, receipt line, fields, notice, open sections: exactly as before the write
    s = L.standing("default", FOLLOW_KEY)
    assert s.rung == ASK and s.history[-1]["outcome"] == "undo"  # Do -> Ask
    assert s.accepts == 6  # the undone write never counted as clean
    page.screenshot(path=str(rt.out_dir / "trust-do-undone.png"))


def test_a_undo_also_restores_a_previously_saved_reminder(live):
    """Undo goes back to *whatever was there*, not always Open: a saved reminder comes back, receipt line and all."""
    rt, L = live(do_keys=())
    page = rt.page
    rt.run(timeout_s=0.4)  # let the page's hello / first events through before acting
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.locator("#draft > summary").click()
    page.locator("#body").fill("My own reminder text")
    page.get_by_role("button", name="Save draft").click()
    rt.run(timeout_s=0.4)
    before = dom(page)
    assert before["receipt"] == "Receipt: R-1 · Reminder drafted"
    from marble_cognition.models import Action

    rt.execute(Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up for Mon 14 Dec"), "INV-204")
    assert dom(page)["receipt"] == "Receipt: R-2 · Follow-up on 2026-12-14"
    page.keyboard.press("Control+z")
    assert rt.run(until=lambda: overlay_state(page)["status"].startswith("Undone"), timeout_s=5)
    assert dom(page) == before


def test_b_bank_details_case_still_asks_with_trust_at_do(live):
    rt, L = live()
    open_and_read(rt, "INV-311 · Birch & Co")
    assert rt.run(until=lambda: rt.mode in ("ask", "act", "offer"), timeout_s=8)
    assert rt.mode == "ask" and "bank" in overlay_state(rt.page)["text"].lower()
    rt.run(timeout_s=2.5)  # it keeps asking; it never acts, however much trust the other rules have
    assert rt.mode == "ask" and not rt.results
    assert dom(rt.page)["status"] == "Status: Open"
    assert L.standing("default", FOLLOW_KEY).rung == DO and L.standing("default", REMIND_KEY).rung == DO


def test_c_typing_and_hard_quiet_still_win_at_do(live):
    rt, L = live()
    page = rt.page
    open_and_read(rt, "INV-204 · Fern Workshop")
    page.locator("#draft > summary").click()
    page.locator("#body").focus()
    page.keyboard.type("Hel")  # caret in a field, mid-keystroke, then phase ACTING
    rt.run(timeout_s=1.5)
    assert rt.mode == "silent" and not rt.results
    page.mouse.click(5, 5)  # caret out of the field, but they typed < 2.5 s ago
    rt.run(timeout_s=1.2)
    assert rt.mode == "silent" and not rt.results
    rt.run(timeout_s=3.5)  # even once the typing pause passes they are carrying out a step themselves
    assert not rt.results and dom(page)["status"] == "Status: Open"
    assert L.standing("default", FOLLOW_KEY).rung == DO and rt.counts["accepts"] == 0


def test_reversible_desk_never_writes_without_a_proposal_on_screen_facts(live):
    """Facts not revealed yet: nothing is proposed, so even a Do rule does nothing until the reply is on screen."""
    rt, L = live()
    rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    rt.run(timeout_s=2.0)
    assert not rt.results and dom(rt.page)["status"] == "Status: Open"
    rt.page.get_by_role("button", name="Read latest reply").click()
    assert rt.run(until=lambda: bool(rt.results), timeout_s=8)
