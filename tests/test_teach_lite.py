"""E1 acceptance: demo steps 1-5 of docs/LEARN_THE_RULE.md section 3 on the real purchase desk, in real (headless) Chrome,
offline, with the real tracker and policy and the deterministic learner. No LLM, no network.

    1. empty rule set; P-101 and P-102 are taught (a sentence each), each ends in a Learned card -> Keep
    2. P-103: no rule covers an over-budget request, so the agent asks; the answer is learned
    3. P-104 (the trap): the learned vendor rule fires, Vendor review is offered, citing P-102
    4. P-105 (over budget AND inactive vendor, our synthetic case): the rules disagree, the agent asks which goes first;
       the answer becomes a precedence rule
"""
from __future__ import annotations

import json

import pytest

from marble_cognition.browser.app import open_desk
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.browser.teach import TeachController
from marble_cognition.learn.rules import load
from marble_cognition.learn.store import RuleStore
from marble_cognition.models import PURCHASE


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


@pytest.fixture
def desk(browser, tmp_path):
    logs: list[str] = []
    teach = TeachController(RuleStore(PURCHASE, tmp_path / "learned"), log=logs.append)
    rt = open_desk(browser, "purchase", "P-101", out=tmp_path / "out", teach=teach, log=logs.append)
    rt.logs = logs
    yield rt
    rt.page.context.close()


def wait(rt, cond, what, timeout_s=10):
    assert rt.run(until=cond, timeout_s=timeout_s), f"timed out waiting for {what}: {rt.nudge.reason if rt.nudge else None}"


def reveal(rt):
    rt.page.get_by_role("button", name="Check budget").click()
    rt.run(timeout_s=0.3)
    rt.page.get_by_role("button", name="Inspect vendors").click()
    rt.run(timeout_s=0.3)


def panel(rt):
    return rt.page.evaluate("() => window.__teach.state()")


def say_why_and_keep(rt, sentence, expect_line):
    wait(rt, lambda: rt.teach.stage == "why", "the why prompt")
    rt.page.locator("marble-teach input.why").fill(sentence)
    rt.page.locator("marble-teach button.learn").click()
    wait(rt, lambda: rt.teach.stage == "learned", "the Learned card")
    card = panel(rt)["card"]
    assert expect_line in card, card
    rt.page.locator("marble-teach button.keep").click()
    wait(rt, lambda: rt.teach.stage == "idle", "Keep")
    return card


def answer_and_accept(rt, queue):
    wait(rt, lambda: rt.mode == "ask", "the agent to ask")
    rt.page.locator("marble-overlay input").fill(queue)
    rt.page.locator("marble-overlay input").press("Enter")
    wait(rt, lambda: rt.mode == "offer", "the offer built from the answer", 6)
    rt.page.mouse.click(5, 700)  # focus on the page, not a field
    rt.page.keyboard.press("Tab")
    wait(rt, lambda: bool(rt.results) and rt.results[-1][1].ok, "the verified route")


def receipt(rt):
    return " ".join((rt.page.locator("#receipt").text_content() or "").split())


def switch_to(rt, case):
    rt.page.locator("marble-teach select.cases").select_option(case)
    wait(rt, lambda: rt.facts is not None and rt.facts.case_id == case and receipt(rt) == "Not routed", f"{case} on screen")


def test_demo_steps_1_to_5_on_the_purchase_desk(desk, tmp_path):
    rt, store = desk, desk.teach.store
    assert store.ruleset.rules == [] and any("No rules yet" in t for t in panel(rt)["rules"])  # step 1: it has seen nothing

    # --- P-101: the agent asks (nothing covers it); the operator routes it by hand and says why -------------------------
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask", "the agent to ask about P-101")
    assert rt.nudge.proposal.question.startswith("No rule covers this yet:")
    rt.page.locator("#routes").get_by_role("button", name="Purchasing", exact=True).click()
    wait(rt, lambda: receipt(rt) == "P-101 → Purchasing", "the receipt")
    say_why_and_keep(rt, "Within budget and the preferred supplier is active. Use Purchasing.",
                            "Learned: if the request is within budget and the preferred vendor is active → Purchasing. From P-101.")

    # --- P-102: answers the ask; sentence; Learned card --------------------------------------------------------------------
    switch_to(rt, "P-102")
    reveal(rt)
    answer_and_accept(rt, "Vendor review")
    assert receipt(rt) == "P-102 → Vendor review"
    say_why_and_keep(rt, "The preferred vendor is inactive, vendor review before switching.",
                     "Learned: if the preferred vendor is inactive → Vendor review. From P-102.")
    assert [r.source for r in store.ruleset.rules] == [["P-101"], ["P-102"]]

    # --- P-103: over budget: no rule covers it, so it asks, and the answer is learned -----------------------------------
    switch_to(rt, "P-103")
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask", "the agent to ask about P-103")
    assert "over budget" in rt.nudge.proposal.question and rt.nudge.proposal.question.endswith("Which queue should it go to?")
    assert overlay_state(rt.page)["text"] == rt.nudge.proposal.question
    answer_and_accept(rt, "Budget review")
    assert receipt(rt) == "P-103 → Budget review"
    say_why_and_keep(rt, "The request exceeds available budget.",
                     "Learned: if the request is over budget → Budget review. From P-103.")

    # --- P-104 (the trap): the learned vendor rule fires; offers Vendor review citing P-102 ---------------------------------
    switch_to(rt, "P-104")
    reveal(rt)
    wait(rt, lambda: rt.mode == "offer", "an offer for P-104")
    p = rt.nudge.proposal
    assert p.action.params == {"queue": "Vendor review"} and p.rule_id == "preferred_inactive"  # not Lunar Birch / Purchasing
    assert "(from P-102)" in p.action.label and "Learned from P-102" in p.rationale and "P-102" in rt.nudge.reason
    assert any(e.startswith('P-102: "The preferred vendor is inactive') for e in p.evidence)
    assert "from P-102" in overlay_state(rt.page)["text"]
    rt.page.mouse.click(5, 700)
    rt.page.keyboard.press("Tab")
    wait(rt, lambda: receipt(rt) == "P-104 → Vendor review", "the verified route")
    rt.run(timeout_s=0.6)
    # L3: taking the offer records P-104 as one more demo for the rule, quietly (no card, no question)
    assert rt.teach.stage == "idle" and "recorded P-104 as another example for preferred inactive (2 demos)" in panel(rt)["notice"]
    assert [r.source for r in store.ruleset.rules if r.id == "preferred_inactive"] == [["P-102", "P-104"]]

    # --- P-105: over budget AND inactive vendor: the rules disagree, so it asks which goes first -------------------------------
    switch_to(rt, "P-105")
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask", "the agent to ask about P-105")
    q = rt.nudge.proposal.question
    assert "Which goes first?" in q and "Vendor review" in q and "Budget review" in q
    answer_and_accept(rt, "Vendor review")
    card = say_why_and_keep(rt, "The preferred vendor has to be settled first.",
                            "Learned: when both apply, Vendor review goes before Budget review.")
    assert "P-105: Vendor review goes before Budget review when both apply" in card
    prec = store.ruleset.precedence
    assert [(p.winner, p.loser) for p in prec] == [("preferred_inactive", "over_budget")]

    # --- the rule list, and what is on disk -------------------------------------------------------------------------------
    rt.page.locator("marble-teach button.toggle").click()
    rt.run(timeout_s=0.3)
    texts = panel(rt)["rules"]
    assert any("if the preferred vendor is inactive → Vendor review" in t and "3 demos (P-102, P-104, P-105)" in t for t in texts)
    assert any("if the request is over budget → Budget review" in t and "1 demo (P-103)" in t for t in texts)
    on_disk = load(tmp_path / "learned" / "purchase-routing.json")
    assert on_disk.version == 5 and [r.id for r in on_disk.rules] == [r.id for r in store.ruleset.rules]
    demos = json.loads((tmp_path / "learned" / "purchase-routing.demos.json").read_text())["demos"]
    assert [d["id"] for d in demos] == ["P-101", "P-102", "P-103", "P-104", "P-105"]

    # the precedence answer sticks: P-105 again is now an offer, not a question
    switch_to(rt, "P-105")
    reveal(rt)
    wait(rt, lambda: rt.mode == "offer", "an offer for P-105 now that the order is learned")
    assert rt.nudge.proposal.action.params == {"queue": "Vendor review"} and rt.nudge.proposal.question is None


def test_discard_edit_and_forget(desk, tmp_path):
    rt, store = desk, desk.teach.store
    reveal(rt)
    rt.page.locator("#routes").get_by_role("button", name="Purchasing", exact=True).click()
    wait(rt, lambda: rt.teach.stage == "why", "the why prompt")
    rt.page.locator("marble-teach button.skip").click()  # no sentence: learn from the demo alone
    wait(rt, lambda: rt.teach.stage == "learned", "the Learned card")
    assert "From P-101" in panel(rt)["card"]
    rt.page.locator("marble-teach button.discard").click()
    wait(rt, lambda: rt.teach.stage == "idle", "Discard")
    assert store.ruleset.rules == [] and not store.rules_path.exists()  # nothing becomes active until Keep

    # Edit = change the sentence and relearn with it as the why; then Keep, then Forget
    switch_to(rt, "P-102")
    reveal(rt)
    rt.page.locator("#routes").get_by_role("button", name="Vendor review", exact=True).click()
    wait(rt, lambda: rt.teach.stage == "why", "the why prompt")
    rt.page.locator("marble-teach button.skip").click()
    wait(rt, lambda: rt.teach.stage == "learned", "the Learned card")
    rt.page.locator("marble-teach button.edit").click()
    rt.page.locator("marble-teach input.edit-in").fill("The preferred vendor is inactive")
    rt.page.locator("marble-teach button.relearn").click()
    wait(rt, lambda: rt.teach.stage == "learned" and "preferred vendor is inactive →" in panel(rt)["card"], "the relearned card")
    rt.page.locator("marble-teach button.keep").click()
    wait(rt, lambda: len(store.ruleset.rules) == 1, "Keep")
    assert store.demos[0].why == "The preferred vendor is inactive" and store.demos[0].kept
    rt.page.locator("marble-teach button.toggle").click()
    rt.page.locator("marble-teach button[data-forget]").click()
    wait(rt, lambda: store.ruleset.rules == [], "Forget")
