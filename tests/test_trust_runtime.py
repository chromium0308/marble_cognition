"""Trust ladder in the browser runtime (L7): Ask -> yes, Offer -> Tab, Do -> ACT, and what each outcome teaches."""
import pytest
from test_browser import FOLLOW, FakeDecider, FakeTracker, browser, settle  # noqa: F401  (browser is a fixture)

import marble_cognition.browser.runtime as R
from marble_cognition.browser.app import open_desk
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.models import INVOICE, Mode
from marble_cognition.policy import QuietPolicy
from marble_cognition.trust import ASK, DO, OFFER, TrustLedger

KEY = "invoice-follow-up:schedule_follow_up"


def make(browser, tmp_path, ledger):
    return open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, tracker=FakeTracker(INVOICE),
                     decider=FakeDecider(), policy=QuietPolicy(trust=ledger), trust=ledger)


def read_reply(rt):
    page = rt.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    page.get_by_role("button", name="Read latest reply").click()


def earn(ledger, n):
    for i in range(n):
        ledger.record("default", KEY, "accept", f"old-{i}")


@pytest.fixture
def rig(browser, tmp_path):
    made = []

    def build(ledger=None):
        ledger = ledger or TrustLedger(tmp_path / "trust.json")
        rt = make(browser, tmp_path, ledger)
        made.append(rt)
        return rt, ledger

    yield build
    for rt in made:
        rt.page.context.close()


def test_new_rule_asks_and_a_yes_does_it_and_counts(rig):
    rt, L = rig()
    read_reply(rt)
    assert rt.run(until=lambda: rt.mode == "ask", timeout_s=5)
    assert overlay_state(rt.page)["text"].startswith("Should I schedule follow-up for Mon 14 Dec?")
    assert not rt.results  # asked, did nothing
    rt.page.locator("marble-overlay input").fill("yes")
    rt.page.locator("marble-overlay input").press("Enter")
    assert rt.run(until=lambda: bool(rt.results), timeout_s=5)
    assert rt.page.locator("#status").text_content() == "Status: Follow-up on 2026-12-14"
    s = L.standing("default", KEY)
    assert (s.accepts, s.streak, s.rung) == (1, 1, ASK)  # no undo path on an Open case: counted straight away


def test_offer_dismissal_demotes_and_survives_a_restart(rig, tmp_path):
    rt, L = rig()
    earn(L, 3)
    assert L.standing("default", KEY).rung == OFFER
    read_reply(rt)
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=5)
    rt.page.keyboard.press("Escape")
    settle(rt)
    assert L.standing("default", KEY).rung == ASK
    assert TrustLedger(tmp_path / "trust.json").standing("default", KEY).rung == ASK  # restored from disk
    assert [h["outcome"] for h in L.standing("default", KEY).history][-1] == "dismiss"


def test_do_rung_acts_without_a_keypress_and_the_clean_outcome_lands_after_the_window(rig, monkeypatch):
    rt, L = rig()
    earn(L, 6)
    assert L.standing("default", KEY).rung == DO
    monkeypatch.setattr(R, "restorable", lambda *a: True)  # pretend the desk can restore: see the next test
    read_reply(rt)
    assert rt.run(until=lambda: bool(rt.results), timeout_s=5)
    assert rt.page.locator("#status").text_content() == "Status: Follow-up on 2026-12-14"
    assert rt.counts["accepts"] == 0  # nobody pressed Tab
    assert rt._pending is not None and L.standing("default", KEY).accepts == 6  # not clean yet: the 5 s are running
    key, case, _ = rt._pending
    rt._pending = (key, case, 0)  # the window is over
    settle(rt, 0.4)
    assert L.standing("default", KEY).accepts == 7 and rt._pending is None


def test_undoing_a_do_action_drops_the_rule_to_ask(rig, monkeypatch):
    rt, L = rig()
    earn(L, 6)
    monkeypatch.setattr(R, "restorable", lambda *a: True)
    monkeypatch.setattr(R, "undo", lambda *a: R.Result(True, "restored"))  # the desk-level revert is tested elsewhere
    read_reply(rt)
    assert rt.run(until=lambda: bool(rt.results), timeout_s=5)
    rt.undo()
    s = L.standing("default", KEY)
    assert s.rung == ASK and s.history[-1]["outcome"] == "undo" and s.accepts == 6  # the undone write never counted
    assert rt._pending is None


def test_do_rung_without_an_undo_path_only_offers(rig):
    rt, L = rig()
    earn(L, 6)
    read_reply(rt)  # INV-204 is Open: Ctrl+Z could not put it back, so Do is not allowed to act
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=5)
    assert "no undo path" in rt.nudge.reason and not rt.results


def test_do_rung_never_acts_while_typing(rig, monkeypatch):
    rt, L = rig()
    earn(L, 6)
    monkeypatch.setattr(R, "restorable", lambda *a: True)
    read_reply(rt)
    rt.page.locator("#draft > summary").click()
    rt.page.locator("#body").focus()
    rt.page.keyboard.type("Hel")
    settle(rt, 0.8)
    assert rt.mode == "silent" and not rt.results


def test_unverified_write_counts_for_nothing(rig, monkeypatch):
    rt, L = rig()
    earn(L, 2)
    monkeypatch.setattr(R, "execute", lambda *a: R.Result(False, "receipt never showed"))
    read_reply(rt)
    assert rt.run(until=lambda: rt.mode == "ask", timeout_s=5)
    rt.page.locator("marble-overlay input").fill("yes")
    rt.page.locator("marble-overlay input").press("Enter")
    assert rt.run(until=lambda: bool(rt.results), timeout_s=5)
    s = L.standing("default", KEY)
    assert (s.accepts, s.streak) == (2, 2) and s.history[-1]["outcome"] == "unverified"


def test_trust_panel_shows_rungs_and_reset_clears_them(rig):
    rt, L = rig()
    earn(L, 3)
    L.configure("default", KEY, say="Schedule a follow-up")
    read_reply(rt)
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=5)
    rt.page.mouse.click(5, 700)
    rt.page.keyboard.press("t")
    assert rt.run(until=lambda: "Offer" in overlay_state(rt.page)["trust"], timeout_s=3)
    text = overlay_state(rt.page)["trust"]
    assert "Schedule a follow-up" in text and "0/3 to Do" in text and "+ + +" in text
    rt.page.locator("marble-overlay .reset").click()
    assert rt.run(until=lambda: L.standing("default", KEY).rung == ASK, timeout_s=3)


def test_purchase_routing_is_never_auto(browser, tmp_path):
    from marble_cognition.models import PURCHASE

    L = TrustLedger()
    rt = open_desk(browser, "purchase", "P-104", out=tmp_path, log=lambda *_: None, tracker=FakeTracker(PURCHASE),
                   decider=_RouteDecider(), policy=QuietPolicy(trust=L), trust=L)
    try:
        key = "purchase-routing:route:Vendor review"
        for i in range(10):
            L.record("default", key, "accept", f"P-{i}")
        rt.page.get_by_role("button", name="Check budget").click()
        rt.page.get_by_role("button", name="Inspect vendors").click()
        assert rt.run(until=lambda: rt.mode in ("offer", "ask", "act"), timeout_s=5)
        assert rt.mode == "offer" and L.standing("default", key).never_auto  # capped at Offer: routing has no undo
    finally:
        rt.page.context.close()


class _RouteDecider:
    def propose(self, facts, state):
        from marble_cognition.models import Action, Proposal

        if "vendors" in facts.fields:
            return Proposal(Action("route", {"queue": "Vendor review"}, "Route P-104 to Vendor review"), 0.97, "rule")
        return Proposal(None, 0.0, "nothing visible yet")
