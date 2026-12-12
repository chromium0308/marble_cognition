"""Marble Glass end to end, headless: the real runtime on a desk page, the real window UI in a second page as the glass
window. Clicks in the window reach the runtime; the in-page overlay keeps capturing the person but stays hidden."""
from __future__ import annotations

import threading

import pytest

from marble_cognition.browser.app import open_desk
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.browser.sink import InPageOverlay
from marble_cognition.desktop.drive import drive
from marble_cognition.desktop.gallery import open_ui
from marble_cognition.desktop.sink import DesktopOverlay
from marble_cognition.models import Proposal
from test_browser import FakeDecider, FakePolicy, fakes

PURCHASE_ID = "purchase-routing"


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception as e:
            pytest.skip(f"Chrome can't launch: {e}")
        yield b


class PageWindow:
    """The glass window as a headless page running the real UI."""

    def __init__(self, browser):
        self.on_action = lambda _msg: None
        self.has_focus = False
        self.states: list[dict] = []
        self.page = open_ui(browser, lambda msg: self.on_action(msg))

    def render(self, state):
        self.states.append(state)
        self.page.evaluate("s => window.marble.render(s)", state)

    def toggle_why(self):
        self.page.evaluate("() => window.marble.toggleWhy()")

    def focused(self):
        return self.has_focus

    @property
    def kind(self):
        return self.states[-1]["kind"] if self.states else None

    def click(self, name):
        self.page.get_by_role("button", name=name).first.click()


@pytest.fixture()
def glass(browser):
    window = PageWindow(browser)
    opened = []

    def start(desk="invoice", case=None, tmp=None, **parts):
        parts.setdefault("log", lambda *_: None)
        sink = DesktopOverlay(window, in_page=parts.pop("in_page", False))
        if "tracker" not in parts and parts.pop("faked", True):
            parts = {**fakes("purchase-routing" if desk == "purchase" else "overdue-invoice-followup"), **parts}
        rt = open_desk(browser, desk, case, out=tmp, overlay=sink, **parts)
        opened.append(rt)
        return rt, sink

    yield window, start
    for rt in opened:
        rt.page.context.close()
    window.page.context.close()


def read_reply(rt):
    rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    rt.run(timeout_s=0.3)
    rt.page.get_by_role("button", name="Read latest reply").click()
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=10)


def status(rt):
    return " ".join(rt.page.locator("#status").text_content().split())


def test_an_offer_opens_in_the_window_and_the_in_page_card_stays_hidden(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path)
    read_reply(rt)
    assert window.kind == "offer" and window.states[-1]["case"] == "INV-204"
    assert rt.page.evaluate("() => getComputedStyle(document.querySelector('marble-overlay')).display") == "none"
    assert overlay_state(rt.page)["mode"] == "offer"  # the desk keys still work


def test_the_windows_primary_button_runs_the_step_and_shows_done(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path)
    read_reply(rt)
    window.click("Schedule it")
    assert rt.run(until=lambda: bool(rt.results), timeout_s=10)
    assert rt.results[-1][1].ok and status(rt).startswith("Status: Follow-up on")
    assert window.kind == "undo" and window.states[-1]["case"] == "INV-204"
    assert window.states[-1]["can_undo"] is False  # the upstream desk keeps what it saved: no undo promised


def test_tab_on_the_desk_still_accepts(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path)
    read_reply(rt)
    rt.page.keyboard.press("Tab")
    assert rt.run(until=lambda: bool(rt.results), timeout_s=10)


def test_not_now_dismisses_and_the_window_goes_quiet(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path)
    read_reply(rt)
    window.click("Not now")
    assert rt.run(until=lambda: rt.counts["dismissals"] == 1, timeout_s=5)
    rt.run(timeout_s=0.4)
    assert window.kind == "presence" and not rt.results


def test_undo_from_the_window_puts_the_case_back(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path, reversible=True)
    read_reply(rt)
    before = status(rt)
    window.click("Schedule it")
    assert rt.run(until=lambda: bool(rt.results), timeout_s=10)
    assert window.kind == "undo" and window.states[-1]["can_undo"] is True
    window.click("Undo")
    assert rt.run(until=lambda: status(rt) == before, timeout_s=10)


def test_a_choice_in_the_ask_window_becomes_an_offer(glass, tmp_path):
    window, start = glass
    rt, _ = start("purchase", "P-104", tmp=tmp_path)
    rt.page.get_by_role("button", name="Inspect vendors").click()
    assert rt.run(until=lambda: rt.mode == "ask", timeout_s=10)
    assert window.kind == "ask"
    window.click("Vendor review")
    window.click("Route it")
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=5)
    assert window.kind == "offer" and "Vendor review" in window.states[-1]["title"]


class BankDecider(FakeDecider):
    def propose(self, facts, state):
        return Proposal(None, 0.35, "bank details", ('reply: "new IBAN"', "issue: bank_details"), question="Verify?")


def test_a_guardrail_is_a_stop_window_and_later_is_a_dismissal(glass, tmp_path):
    window, start = glass
    parts = {**fakes(), "decider": BankDecider()}
    rt, _ = start(tmp=tmp_path, **parts)
    rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    rt.run(timeout_s=0.3)
    rt.page.get_by_role("button", name="Read latest reply").click()
    assert rt.run(until=lambda: rt.mode == "ask", timeout_s=10)
    assert window.kind == "stop" and window.page.locator(".mg-btn.primary").count() == 0
    window.click("Later")
    assert rt.run(until=lambda: rt.mode == "silent", timeout_s=5) and not rt.results


def test_a_click_that_focuses_the_window_is_not_walking_away(glass, tmp_path):
    window, start = glass
    rt, sink = start(tmp=tmp_path)
    window.has_focus = True
    rt.page.evaluate("() => window.marbleBridge({kind: 'focus', focused: false})")
    rt.run(timeout_s=0.3)
    assert rt._blurred is False
    window.has_focus = False
    rt.page.evaluate("() => window.marbleBridge({kind: 'focus', focused: false})")
    rt.run(timeout_s=0.3)
    assert rt._blurred is True


def test_paused_marble_neither_decides_nor_accepts(glass, tmp_path):
    window, start = glass
    rt, sink = start(tmp=tmp_path)
    read_reply(rt)
    sink.on_action({"kind": "pause"})
    stop = threading.Event()
    drive(rt, sink, stop, timeout_s=0.5)
    assert sink.paused and window.kind == "presence" and window.states[-1]["paused"]
    rt.page.keyboard.press("Tab")
    drive(rt, sink, stop, timeout_s=0.5)
    assert not rt.results
    sink.on_action({"kind": "resume"})
    drive(rt, sink, stop, timeout_s=1.0)
    assert not sink.paused and window.kind == "offer"


def test_quit_ends_the_drive_loop(glass, tmp_path):
    window, start = glass
    rt, sink = start(tmp=tmp_path)
    sink.on_action({"kind": "quit"})
    drive(rt, sink, threading.Event(), timeout_s=5)
    assert sink.quit


def test_stepping_away_shows_the_pill_with_what_it_could_take(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path)
    rt._hidden = True
    rt.tick()
    state = window.states[-1]
    assert (state["kind"], state["variant"]) == ("presence", "pill") and "while you're away" in state["sub"]


def test_coming_back_after_a_half_done_case_offers_to_finish_it(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path)
    read_reply(rt)
    rt._hidden = True
    rt.tick()
    assert rt._gap is not None and window.kind == "presence"  # quiet while they are away
    rt._hidden = False
    assert rt.run(until=lambda: rt.mode == "review", timeout_s=10)
    assert window.kind == "finish_for_you" and window.states[-1]["case"] == "INV-204"
    window.click("Finish it")
    assert rt.run(until=lambda: bool(rt.results), timeout_s=10)


def test_what_marble_did_while_you_were_away_is_welcome_back_and_keep_all_costs_no_trust(glass, tmp_path):
    window, start = glass
    rt, sink = start(tmp=tmp_path)
    read_reply(rt)
    rt._hidden = True
    sink.sync(rt)
    rt.execute(rt.nudge.proposal.action, "INV-204")  # a step taken while they are away
    rt._drop_gap()
    rt._hidden = False
    sink.sync(rt)
    assert window.kind in ("welcome_back", "undo")
    rt._undo = None
    sink.sync(rt)
    assert window.kind == "welcome_back" and window.states[-1]["stats"]["done"] == 1
    window.click("Keep all")
    rt.run(timeout_s=0.4)
    assert window.kind != "welcome_back" and rt.counts["dismissals"] == 0


def test_teaching_runs_entirely_in_the_window(glass, tmp_path):
    from marble_cognition.browser.teach import TeachController
    from marble_cognition.learn.store import RuleStore
    from marble_cognition.models import PURCHASE

    window, start = glass
    teach = TeachController(RuleStore(PURCHASE, tmp_path / "rules"), log=lambda *_: None)
    rt, _ = start("purchase", "P-102", tmp=tmp_path, faked=False, teach=teach)
    rt.page.get_by_role("button", name="Check budget").click()
    rt.run(timeout_s=0.4)
    rt.page.get_by_role("button", name="Inspect vendors").click()
    assert rt.run(until=lambda: rt.mode == "ask", timeout_s=10) and window.kind == "ask"
    window.click("Vendor review")
    window.click("Route it")
    assert rt.run(until=lambda: rt.mode == "offer", timeout_s=5)
    window.click("Route it")
    assert rt.run(until=lambda: window.kind == "teach", timeout_s=10)
    window.page.locator("input.mg-input").fill("The preferred vendor is inactive.")
    window.click("Learn")
    assert rt.run(until=lambda: window.states[-1].get("stage") == "learned", timeout_s=10)
    assert "Vendor review" in window.states[-1]["rule"]
    window.click("Use this rule")
    assert rt.run(until=lambda: bool(teach.store.ruleset.rules), timeout_s=5)


def test_question_mark_on_the_desk_opens_why_in_the_window(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path)
    read_reply(rt)
    rt.page.keyboard.press("?")
    rt.run(timeout_s=0.4)
    assert window.page.locator(".mg-ladder").count() == 1


def test_the_default_overlay_is_still_the_in_page_one(browser, tmp_path):
    rt = open_desk(browser, "invoice", out=tmp_path, log=lambda *_: None, **fakes())
    try:
        assert isinstance(rt.overlay, InPageOverlay)
        read_reply(rt)
        assert rt.page.evaluate("() => getComputedStyle(document.querySelector('marble-overlay')).display") != "none"
        assert overlay_state(rt.page)["visible"]
    finally:
        rt.page.context.close()


def test_in_page_can_be_kept_alongside_the_window(glass, tmp_path):
    window, start = glass
    rt, _ = start(tmp=tmp_path, in_page=True)
    read_reply(rt)
    assert window.kind == "offer"
    assert rt.page.evaluate("() => getComputedStyle(document.querySelector('marble-overlay')).display") != "none"


def test_welcome_back_folds_away_once_you_get_on_with_the_desk(glass, tmp_path):
    window, start = glass
    rt, sink = start(tmp=tmp_path)
    read_reply(rt)
    sink._welcome = {"minutes": 3, "done": [(rt.nudge.proposal.action, "INV-204", True)]}
    sink.sync(rt)
    assert window.kind == "welcome_back"
    rt.page.get_by_role("button", name="INV-118 · Alder Studio").click()
    rt.run(timeout_s=0.5)
    assert window.kind != "welcome_back"


def test_tab_on_the_desk_is_only_keep_all_while_welcome_back_is_what_shows(glass, tmp_path):
    window, start = glass
    rt, sink = start(tmp=tmp_path)
    read_reply(rt)
    sink._welcome = {"minutes": 3, "done": []}  # nothing to show: the offer is on screen
    rt.page.keyboard.press("Tab")
    assert rt.run(until=lambda: bool(rt.results), timeout_s=10)

@pytest.mark.parametrize("kind", ["pause", "quit"])
def test_stop_blocks_an_accept_queued_before_the_next_pump(glass, tmp_path, kind):
    _, start = glass
    rt, sink = start(tmp=tmp_path)
    read_reply(rt)
    sink.on_action({"kind": kind})
    rt.page.keyboard.press("Tab")
    drive(rt, sink, threading.Event(), timeout_s=1.0)
    assert sink.paused if kind == "pause" else sink.quit
    assert not rt.results
