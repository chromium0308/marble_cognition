"""Recording candidate proofs, on the integrated runtime (teach + profiles + trust ladder + away review), real Chrome.

(a) on ``--reversible`` at Do the action fires, Undo restores the exact state, the rung drops to Ask;
(b) INV-311 bank details still asks at Do;
(c) demo steps 1-5 on the purchase desk, with and without ``--trust``: whether P-104 offers or asks;
(6) the trust promotion pack: a synthetic walk of one rule Ask -> Offer -> Do, in one go (also ``scripts/trust_pack.py``).

Set ``MARBLE_SHOTS=<dir>`` to keep screenshots of each step (used for docs/demo/).
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from marble_cognition.browser.app import open_desk, scratch_profiles
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.browser.teach import TeachController
from marble_cognition.gaps import Timing
from marble_cognition.policy import QuietPolicy
from marble_cognition.trust import ASK, DO, OFFER, TrustLedger
from test_teach_l3 import (_answer_and_accept, _say_why_and_keep, browser, receipt, reveal, route_by_hand,  # noqa: F401
                           switch_to, wait)

FOLLOW_KEY = "invoice-follow-up:schedule_follow_up"
SHOTS = Path(os.environ["MARBLE_SHOTS"]) if os.environ.get("MARBLE_SHOTS") else None

DOM_STATE = """() => {
  const $ = id => document.getElementById(id), t = id => $(id).textContent.replace(/\\s+/g, ' ').trim();
  return {status: t('status'), receipt: t('receipt'), notice: t('notice'), body: $('body').value, date: $('date').value,
          draft_open: $('draft').open, follow_open: $('follow').open, reopen_disabled: $('reopen').disabled,
          reply_visible: !$('msg').hidden, case_visible: !$('case').hidden, heading: t('heading')};
}"""


def shot(rt, name):
    if SHOTS is not None:
        SHOTS.mkdir(parents=True, exist_ok=True)
        rt.page.screenshot(path=str(SHOTS / f"{name}.png"))


def reversible_desk(browser, tmp_path, ledger, user="alex"):
    return open_desk(browser, "invoice", out=tmp_path, reversible=True, log=lambda *_: None, user_id=user,
                     store=scratch_profiles(tmp_path), trust=ledger, policy=QuietPolicy(trust=ledger),
                     timing=Timing(walked_off_ms=10**9))  # a test that waits on Chrome is not "walking off"


def read_case(rt, case):
    rt.page.get_by_role("button", name=case).click()
    rt.run(timeout_s=0.4)
    rt.page.get_by_role("button", name="Read latest reply").click()


def walk_one_session(browser, tmp_path, ledger, tag):
    """One fresh desk on INV-204: answer the question / press Tab / watch it act, then let the undo window pass clean."""
    rt = reversible_desk(browser, tmp_path / tag, ledger)
    try:
        before = ledger.standing("alex", FOLLOW_KEY).rung_name
        read_case(rt, "INV-204 · Fern Workshop")
        assert rt.run(until=lambda: rt.mode in ("ask", "offer", "act"), timeout_s=8), rt.nudge
        mode = rt.mode
        shot(rt, f"pack-{tag}-{mode}")
        if mode == "ask":
            rt.answer("yes")
        elif mode == "offer":
            rt.accept()
        assert rt.run(until=lambda: bool(rt.results), timeout_s=8), rt.nudge
        assert rt.results[-1][1].ok
        rt.run(timeout_s=5.8)  # the 5 s undo window passes untouched: the write counts as clean
        return before, mode, ledger.standing("alex", FOLLOW_KEY)
    finally:
        rt.page.context.close()


def test_trust_promotion_pack_then_a_b_undo_and_bank_details(browser, tmp_path):
    """Case pack: INV-204 on six fresh reversible desks walks the follow-up rule Ask -> Offer -> Do; a seventh acts alone."""
    L = TrustLedger(tmp_path / "trust.json")
    modes = []
    for i in range(1, 7):
        before, mode, after = walk_one_session(browser, tmp_path, L, f"s{i}")
        modes.append((before, mode, after.rung_name))
    assert [m for _, m, _ in modes] == ["ask"] * 3 + ["offer"] * 3, modes
    assert [r for *_, r in modes] == ["Ask", "Ask", "Offer", "Offer", "Offer", "Do"], modes
    assert L.standing("alex", FOLLOW_KEY).rung == DO

    # (b) INV-311 (bank details) with the rule at Do: still a question, nothing written
    rt = reversible_desk(browser, tmp_path / "bank", L)
    try:
        read_case(rt, "INV-311 · Birch & Co")
        assert rt.run(until=lambda: rt.mode in ("ask", "act", "offer"), timeout_s=8)
        assert rt.mode == "ask" and "bank" in overlay_state(rt.page)["text"].lower(), overlay_state(rt.page)["text"]
        rt.run(timeout_s=2.5)
        assert rt.mode == "ask" and not rt.results
        assert rt.page.evaluate(DOM_STATE)["status"] == "Status: Open"
        assert L.standing("alex", FOLLOW_KEY).rung == DO  # asking didn't cost the rule its trust
        shot(rt, "bank-details-ask-at-do")
    finally:
        rt.page.context.close()

    # (a) INV-204 at Do: it acts by itself, Undo restores the exact state, the rung drops to Ask
    rt = reversible_desk(browser, tmp_path / "do", L)
    try:
        rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
        rt.page.get_by_role("button", name="Read latest reply").click()
        before = rt.page.evaluate(DOM_STATE)
        assert before["status"] == "Status: Open" and before["receipt"] == "Receipt: none"
        assert rt.run(until=lambda: bool(rt.results), timeout_s=8), rt.nudge
        action, result = rt.results[-1]
        assert result.ok and action.kind == "schedule_follow_up" and rt.counts["accepts"] == 0  # nobody pressed Tab
        after = rt.page.evaluate(DOM_STATE)
        assert after["status"] == "Status: Follow-up on 2026-12-14" and after["receipt"].endswith("Follow-up on 2026-12-14")
        assert "Ctrl+Z to undo (5 s)" in overlay_state(rt.page)["status"]
        shot(rt, "do-acted-with-undo")
        rt.page.keyboard.press("Control+z")
        assert rt.run(until=lambda: overlay_state(rt.page)["status"].startswith("Undone"), timeout_s=5)
        assert rt.page.evaluate(DOM_STATE) == before  # exactly as before the write
        s = L.standing("alex", FOLLOW_KEY)
        assert s.rung == ASK and s.history[-1]["outcome"] == "undo"
        shot(rt, "undone-rung-ask")
    finally:
        rt.page.context.close()


@pytest.fixture
def purchase(browser, tmp_path):
    made = []

    def build(trust):
        parts = {}
        if trust:
            ledger = TrustLedger(tmp_path / "trust.json")
            parts = {"trust": ledger, "policy": QuietPolicy(trust=ledger)}
        teach = TeachController.per_user(tmp_path / "learned", log=lambda *_: None)
        rt = open_desk(browser, "purchase", "P-101", out=tmp_path / "out", teach=teach, log=lambda *_: None,
                       user_id="alex", store=scratch_profiles(tmp_path), timing=Timing(walked_off_ms=10**9), **parts)
        made.append(rt)
        return rt

    yield build
    for rt in made:
        rt.page.context.close()


@pytest.mark.parametrize("trust", [False, True], ids=["no-trust", "trust"])
def test_demo_steps_1_to_5_p104_offers_without_trust_and_asks_with_it(purchase, trust):
    rt = purchase(trust)
    tag = "trust" if trust else "plain"
    switch_to(rt, "P-101")
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask", "the agent to ask about P-101")
    shot(rt, f"purchase-{tag}-01-asks")
    route_by_hand(rt, "Purchasing")
    wait(rt, lambda: receipt(rt) == "P-101 → Purchasing", "the receipt")
    _say_why_and_keep(rt, "Within budget and the preferred supplier is active. Use Purchasing.",
                      "Learned: if the request is within budget and the preferred vendor is active → Purchasing. From P-101.")
    switch_to(rt, "P-102")
    reveal(rt)
    _answer_and_accept(rt, "Vendor review")
    _say_why_and_keep(rt, "The preferred vendor is inactive, vendor review before switching.",
                      "Learned: if the preferred vendor is inactive → Vendor review. From P-102.")
    shot(rt, f"purchase-{tag}-02-learned-card-kept")
    switch_to(rt, "P-103")
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask", "P-103 asks")
    shot(rt, f"purchase-{tag}-03-p103-asks")
    _answer_and_accept(rt, "Budget review")
    _say_why_and_keep(rt, "The request exceeds available budget.", "Learned: if the request is over budget → Budget review.")
    switch_to(rt, "P-104")
    reveal(rt)
    wait(rt, lambda: rt.nudge.proposal is not None and rt.nudge.proposal.rule_id, "the learned rule on P-104")
    rt.run(timeout_s=0.8)
    p = rt.nudge.proposal
    assert p.rule_id == "preferred_inactive" and p.action.params == {"queue": "Vendor review"} and "P-102" in p.action.label
    shot(rt, f"purchase-{tag}-04-p104-{rt.mode}")
    print(f"\nP-104 {'with' if trust else 'without'} --trust: {rt.mode} ({rt.nudge.reason})")
    if trust:
        assert rt.mode == "ask" and "Should I route" in p.question
        rt.page.locator("marble-overlay input").fill("yes")
        rt.page.locator("marble-overlay input").press("Enter")
    else:
        assert rt.mode == "offer"
        rt.page.keyboard.press("Tab")
    wait(rt, lambda: receipt(rt) == "P-104 → Vendor review", "the verified route")
    wait(rt, lambda: "recorded P-104" in rt.page.evaluate("() => window.__teach.state().notice"), "the quiet demo")
    switch_to(rt, "P-105")
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask" and rt.nudge.proposal is not None and "Which goes first?" in (rt.nudge.proposal.question or ""),
         "the precedence question")
    shot(rt, f"purchase-{tag}-05-p105-precedence")
