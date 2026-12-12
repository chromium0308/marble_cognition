"""Recording candidate, proof (d): the away review after a REAL switch-away (headed Chrome; skips with no display), plus
screenshots of the "?" card with the trust panel. Set ``MARBLE_SHOTS=<dir>`` to keep them."""
from __future__ import annotations

import os

import pytest

from away_helpers import desk_state, fake_blur, fake_hidden, switch_away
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


def _review_flow(rt, ledger, outcome, go_away, come_back, shot_name):
    """Read INV-204, walk away (go_away), see the card on return (come_back), then Merge or Close it."""
    rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    rt.page.get_by_role("button", name="Read latest reply").click()
    rt.run(timeout_s=0.4)
    desk0, ledger0 = _desk_state(rt), _ledger_state(ledger)
    go_away()
    assert rt.run(until=lambda: rt._gap is not None and rt._gap["card"] is not None, timeout_s=10)
    assert _desk_state(rt) == desk0 and not rt.results  # nothing written while away
    come_back()
    assert rt.run(until=lambda: rt.mode == "review", timeout_s=10)
    assert _desk_state(rt) == desk0 and not rt.results and rt.counts["accepts"] == 0  # the card only proposes
    assert _ledger_state(ledger) == ledger0  # and the trust ledger has not moved
    card = overlay_state(rt.page)["review"]
    assert "Merge" in card and "Close" in card
    shot(rt, shot_name)
    if outcome == "close":
        rt.page.locator("marble-overlay").get_by_role("button", name="Close").click()
        assert rt.run(until=lambda: rt._gap is None, timeout_s=5)
        assert _desk_state(rt) == desk0 and not rt.results  # the desk exactly as it was
    else:
        rt.page.locator("marble-overlay").get_by_role("button", name="Merge").click()
        assert rt.run(until=lambda: bool(rt.results), timeout_s=8)
        assert rt.results[-1][1].ok and _desk_state(rt)[0] != "Status: Open"  # Merge is the only write
        shot(rt, "away-review-merged")


def _desk(b, tmp_path, **extra):
    ledger = TrustLedger(tmp_path / "trust.json")  # fresh ledger, profile copy and output dir for every variant
    rt = open_desk(b, "invoice", out=tmp_path, log=lambda *_: None, user_id="alex", store=scratch_profiles(tmp_path),
                   learn_seeded=False, trust=ledger, policy=QuietPolicy(trust=ledger), **extra)
    return rt, ledger


@pytest.mark.parametrize("how", ["hidden", "blur", "idle"])
@pytest.mark.parametrize("outcome", ["close", "merge"])
def test_away_review_without_the_os_writes_nothing_before_merge_and_close_changes_nothing(browser, tmp_path, outcome, how):
    """Deterministic: the product's own visibilitychange / blur listeners (real DOM events), or a short walked_off_ms
    with no signal at all. Never depends on which app the OS has in front."""
    from marble_cognition.gaps import Timing

    rt, ledger = _desk(browser, tmp_path, **({"timing": Timing(walked_off_ms=1200)} if how == "idle" else {}))
    try:
        go = {"hidden": lambda: fake_hidden(rt.page), "blur": lambda: fake_blur(rt.page), "idle": lambda: None}[how]

        def back():
            if how == "hidden":
                fake_hidden(rt.page, False)
            elif how == "blur":
                fake_blur(rt.page, False)
            else:
                rt.page.mouse.click(5, 700)  # a touch: the person is back

        if how != "idle":
            rt._timing = Timing(walked_off_ms=10**9)  # only the signal under test may trigger it
        _review_flow(rt, ledger, outcome, go, back, f"away-review-card-{how}")
    finally:
        rt.page.context.close()


@pytest.mark.skipif(not _headed_possible(), reason="no display: a headed window can't open here")
@pytest.mark.parametrize("outcome", ["close", "merge"])
def test_away_review_after_a_real_switch_away_writes_nothing_before_merge_and_close_changes_nothing(browser, tmp_path, outcome):
    from marble_cognition.gaps import Timing

    if True:  # a fresh headed Chrome per variant (same Playwright as the module's headless one): no state shared
        try:
            b = browser.browser_type.launch(channel="chrome", headless=False)
        except Exception as e:
            pytest.skip(f"headed Chrome can't launch: {e}")
        try:
            rt, ledger = _desk(b, tmp_path, timing=Timing(walked_off_ms=10**9))  # only a real switch may trigger it
            seen = {}

            def go():
                other, state = switch_away(rt)
                if state is None:
                    pytest.skip(f"the OS did not take focus from the desk (state {desk_state(rt.page)}): a real switch "
                                "can't be driven here; the hidden/blur/idle variants cover the same flow without the OS")
                seen["state"] = state

            _review_flow(rt, ledger, outcome, go, lambda: rt.page.bring_to_front(), "away-review-card-after-real-switch-away")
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
