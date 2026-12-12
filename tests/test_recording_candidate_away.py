"""Recording candidate, proof (d): the away review after a REAL switch-away (headed Chrome; skips with no display), plus
screenshots of the "?" card with the trust panel. Set ``MARBLE_SHOTS=<dir>`` to keep them."""
from __future__ import annotations

import os

import pytest

from marble_cognition.browser.app import open_desk, scratch_profiles
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.policy import QuietPolicy
from marble_cognition.trust import TrustLedger
from test_recording_candidate import browser, read_case, reversible_desk, shot  # noqa: F401


def _headed_possible() -> bool:
    import sys

    return sys.platform in ("darwin", "win32") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _desk_state(rt):
    return (" ".join(rt.page.locator("#status").text_content().split()), rt.page.locator("#date").input_value(),
            rt.page.locator("#body").input_value())


def _ledger_state(ledger):
    return [(s.key, s.accepts, s.outcomes, s.streak, s.rung) for s in ledger.standings("alex")]


@pytest.mark.skipif(not _headed_possible(), reason="no display: a headed window can't open here")
@pytest.mark.parametrize("outcome", ["close", "merge"])
def test_away_review_after_a_real_switch_away_writes_nothing_before_merge_and_close_changes_nothing(tmp_path, outcome):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=False)
        except Exception as e:
            pytest.skip(f"headed Chrome can't launch: {e}")
        try:
            ledger = TrustLedger(tmp_path / "trust.json")
            rt = open_desk(b, "invoice", out=tmp_path, log=lambda *_: None, user_id="alex", store=scratch_profiles(tmp_path),
                           learn_seeded=False, trust=ledger, policy=QuietPolicy(trust=ledger))
            rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
            rt.page.get_by_role("button", name="Read latest reply").click()
            rt.run(timeout_s=0.4)
            desk0, ledger0 = _desk_state(rt), _ledger_state(ledger)
            rt.page.context.new_cdp_session(rt.page).send("Emulation.setFocusEmulationEnabled", {"enabled": False})
            other = rt.page.context.new_page()
            other.goto("about:blank")
            other.bring_to_front()  # a real switch: another tab takes the front and the focus
            assert rt.run(until=lambda: rt._gap is not None and rt._gap["card"] is not None, timeout_s=10), \
                rt.page.evaluate("() => [document.visibilityState, document.hasFocus()]")
            assert _desk_state(rt) == desk0 and not rt.results  # nothing written while away
            rt.page.bring_to_front()  # back
            assert rt.run(until=lambda: rt.mode == "review", timeout_s=10)
            assert _desk_state(rt) == desk0 and not rt.results and rt.counts["accepts"] == 0  # the card only proposes
            card = overlay_state(rt.page)["review"]
            assert "Merge" in card and "Close" in card
            shot(rt, "away-review-card-after-real-switch-away")
            if outcome == "close":
                rt.page.locator("marble-overlay").get_by_role("button", name="Close").click()
                assert rt.run(until=lambda: rt._gap is None, timeout_s=5)
                assert _desk_state(rt) == desk0 and not rt.results  # the desk exactly as it was
            else:
                rt.page.locator("marble-overlay").get_by_role("button", name="Merge").click()
                assert rt.run(until=lambda: bool(rt.results), timeout_s=8)
                assert rt.results[-1][1].ok and _desk_state(rt)[0] != "Status: Open"  # Merge is the only write
                shot(rt, "away-review-merged")
        finally:
            for c in list(b.contexts):
                c.close()
            b.close()


def test_screenshot_why_card_with_the_trust_panel(browser, tmp_path):
    ledger = TrustLedger(tmp_path / "trust.json")
    rt = reversible_desk(browser, tmp_path, ledger)
    try:
        read_case(rt, "INV-204 · Fern Workshop")
        assert rt.run(until=lambda: rt.mode in ("ask", "offer"), timeout_s=8)
        rt.page.mouse.click(5, 700)
        rt.page.keyboard.press("t")
        rt.run(timeout_s=0.3)
        rt.page.keyboard.press("?")
        rt.run(timeout_s=0.3)
        assert rt.page.locator("marble-overlay .why").is_visible() and rt.page.locator("marble-overlay .trust").is_visible()
        shot(rt, "why-card-and-trust-panel")
    finally:
        rt.page.context.close()
