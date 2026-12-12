"""Deterministic "the person switched away" for headed-Chrome tests.

Real OS focus depends on which app is frontmost and changes run to run, so a headed test must not assume that
``bring_to_front`` takes focus from the desk. ``switch_away`` tries a real switch, VERIFIES that the desk's own state
flipped (hidden or blurred) and returns it (or None) so the caller can ``pytest.skip`` with the observed state instead
of failing. ``fake_hidden`` / ``fake_blur`` fire the product's own listeners (``visibilitychange`` / ``blur`` in
overlay.js) with real DOM events and no OS involved, so the signal path is always testable.
"""
from __future__ import annotations

import time

STATE_JS = "() => [document.visibilityState, document.hasFocus()]"


def desk_state(page) -> list:
    return page.evaluate(STATE_JS)


def _away(state) -> bool:
    return state[0] != "visible" or state[1] is False


def switch_away(rt, settle_s: float = 1.0):
    """Take the front and the focus from the desk's page. Returns (other page, observed desk state once it flipped),
    or (other page, None) when the OS did not let the switch happen."""
    ctx = rt.page.context
    for page in ctx.pages:  # Playwright fakes "focused" for every page by default, which hides a real switch
        ctx.new_cdp_session(page).send("Emulation.setFocusEmulationEnabled", {"enabled": False})
    other = ctx.new_page()
    ctx.new_cdp_session(other).send("Emulation.setFocusEmulationEnabled", {"enabled": False})
    other.goto("about:blank")
    for attempt in (lambda: other.bring_to_front(),
                    lambda: ctx.new_cdp_session(other).send("Page.bringToFront")):
        attempt()
        end = time.monotonic() + settle_s
        while time.monotonic() < end:
            state = desk_state(rt.page)
            if _away(state):
                return other, state
            time.sleep(0.05)
    return other, None


def fake_hidden(page, hidden: bool = True) -> None:
    """A real ``visibilitychange`` event on the document, with ``document.hidden`` reading ``hidden``."""
    page.evaluate("""(h) => {
        Object.defineProperty(document, 'hidden', {configurable: true, get: () => h});
        document.dispatchEvent(new Event('visibilitychange'));
    }""", hidden)


def fake_blur(page, blurred: bool = True) -> None:
    page.evaluate("(b) => window.dispatchEvent(new Event(b ? 'blur' : 'focus'))", blurred)
