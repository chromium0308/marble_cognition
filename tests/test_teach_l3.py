"""L3 (#40): teach mode on the integrated browser runtime (profiles + trust + the teach panel), offline.

* the "why?" field never takes focus: the caret stays where the person was, through every teach stage;
* learning runs off the UI thread: the page and the runtime stay live while a slow learner works;
* it goes through ``make_learner()`` + ``verify.learn_and_verify``; a failing learner keeps the last good rules;
* learned rules are kept per person (``data/learned/<user_id>/``) and follow the profile picker;
* taking a learned offer records a new demo; the rule's id is the proposal's ``rule_id``, which the L7 ladder tracks.
"""
from __future__ import annotations

import json
import threading
import time

import pytest

from marble_cognition.browser.app import open_desk
from marble_cognition.browser.teach import TeachController
from marble_cognition.gaps import Timing
from marble_cognition.learn import learner as L
from marble_cognition.learn.rules import load
from marble_cognition.learn.simple import SimpleBackend
from marble_cognition.learn.store import RuleStore
from marble_cognition.models import PURCHASE
from marble_cognition.profile import ProfileStore
from marble_cognition.profile.seed import seed
from marble_cognition.trust import TrustLedger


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


def wait(rt, cond, what, timeout_s=10):
    assert rt.run(until=cond, timeout_s=timeout_s), f"timed out waiting for {what}: {rt.nudge.reason if rt.nudge else None}"


def reveal(rt):
    rt.page.get_by_role("button", name="Check budget").click()
    rt.run(timeout_s=0.3)
    rt.page.get_by_role("button", name="Inspect vendors").click()
    rt.run(timeout_s=0.3)


def receipt(rt):
    return " ".join((rt.page.locator("#receipt").text_content() or "").split())


def switch_to(rt, case):
    rt.page.locator("marble-teach select.cases").select_option(case)
    wait(rt, lambda: rt.facts is not None and rt.facts.case_id == case and receipt(rt) == "Not routed", f"{case} on screen")


def route_by_hand(rt, queue):
    rt.page.locator("#routes").get_by_role("button", name=queue, exact=True).click()


def teach_p102(rt, why="The preferred vendor is inactive, vendor review before switching."):
    switch_to(rt, "P-102")
    reveal(rt)
    route_by_hand(rt, "Vendor review")
    wait(rt, lambda: rt.teach.stage == "why", "the why prompt")
    rt.page.locator("marble-teach input.why").fill(why)
    rt.page.locator("marble-teach button.learn").click()
    wait(rt, lambda: rt.teach.stage == "learned", "the Learned card")
    rt.page.locator("marble-teach button.keep").click()
    wait(rt, lambda: rt.teach.stage == "idle", "Keep")


PROBE = """() => { const i = document.createElement('input'); i.id = 'probe'; i.value = 'hello';
  document.body.appendChild(i); window.__focusCalls = 0;
  const f = HTMLElement.prototype.focus; HTMLElement.prototype.focus = function (...a) { window.__focusCalls++; return f.apply(this, a); }; }"""
ACTIVE = "() => { const p = document.getElementById('probe'); return {id: document.activeElement && document.activeElement.id, " \
         "start: p.selectionStart, end: p.selectionEnd, value: p.value, focusCalls: window.__focusCalls}; }"


@pytest.fixture
def desk(browser, tmp_path):
    logs: list[str] = []
    teach = TeachController(RuleStore(PURCHASE, tmp_path / "learned"), log=logs.append)
    rt = open_desk(browser, "purchase", "P-101", out=tmp_path / "out", teach=teach, log=logs.append)
    rt.logs = logs
    yield rt
    rt.page.context.close()


# ---------------------------------------------------------------------------------------------- focus


def test_the_why_field_never_steals_focus(desk):
    """The person is typing in a field elsewhere when a route finishes: the why prompt, the thinking state, the Learned
    card and Keep all appear without moving the caret, and what they type next still lands where they were."""
    rt = desk
    reveal(rt)
    rt.page.evaluate(PROBE)
    route_by_hand(rt, "Purchasing")
    rt.page.evaluate("() => { const p = document.getElementById('probe'); p.focus(); p.setSelectionRange(2, 2); window.__focusCalls = 0; }")
    seen = []

    def at(stage, caret):
        wait(rt, lambda: rt.teach.stage == stage, f"stage {stage}")
        seen.append((stage, caret, rt.page.evaluate(ACTIVE)))

    at("why", 2)
    assert rt.page.locator("marble-teach input.why").is_visible()  # it IS on screen, just not focused
    rt.page.keyboard.type("X")  # keystrokes still go to the person's own field
    assert rt.page.evaluate(ACTIVE)["value"] == "heXllo"
    rt.page.locator("marble-teach button.skip").click()  # clicking the card's buttons doesn't move focus either
    wait(rt, lambda: rt.teach.stage in ("thinking", "learned"), "learning")
    at("learned", 3)
    rt.page.locator("marble-teach button.keep").click()
    at("idle", 3)
    for stage, caret, a in seen:
        assert a["id"] == "probe", f"{stage}: focus moved to {a['id']!r}"
        assert (a["start"], a["end"]) == (caret, caret), f"{stage}: caret moved to {a['start']}-{a['end']}"
        assert a["focusCalls"] == 0, f"{stage}: something called focus() {a['focusCalls']} time(s)"


def test_why_field_waits_for_the_person_and_then_takes_typing(desk):
    """Not focused until the person asks for it (click or Tab); then it is an ordinary field and Enter submits."""
    rt = desk
    reveal(rt)
    route_by_hand(rt, "Purchasing")
    wait(rt, lambda: rt.teach.stage == "why", "the why prompt")
    assert rt.page.evaluate("() => document.activeElement && document.activeElement.tagName") != "MARBLE-TEACH"
    rt.page.locator("marble-teach input.why").click()
    rt.page.keyboard.type("Within budget and the vendor is active.")
    rt.page.keyboard.press("Enter")
    wait(rt, lambda: rt.teach.stage == "learned", "the Learned card")
    assert rt.teach.pending.why == "Within budget and the vendor is active."


# ---------------------------------------------------------------------------------------------- async + learner seam


class SlowBackend:
    """The simple backend, but slow and recording which thread it ran on (a stand-in for a real LLM call)."""

    name = "slow"

    def __init__(self, delay=1.2):
        self.inner, self.delay, self.threads = SimpleBackend(), delay, []

    @property
    def last(self):
        return self.inner.last

    def learn(self, demos, workflow_id, current=None):
        self.threads.append(threading.current_thread())
        time.sleep(self.delay)
        return self.inner.learn(demos, workflow_id, current)


def test_learning_is_async_the_desk_stays_live(browser, tmp_path):
    backend = SlowBackend()
    teach = TeachController(RuleStore(PURCHASE, tmp_path / "learned", learner=backend), log=lambda *_: None)
    rt = open_desk(browser, "purchase", "P-102", out=tmp_path / "out", teach=teach, log=lambda *_: None)
    try:
        reveal(rt)
        rt.page.evaluate(PROBE)
        route_by_hand(rt, "Vendor review")
        wait(rt, lambda: rt.teach.stage == "why", "the why prompt")
        rt.page.locator("marble-teach button.skip").click()
        wait(rt, lambda: rt.teach.stage == "thinking", "the learner to start")
        t0, ticks = time.monotonic(), 0
        rt.page.evaluate("() => document.getElementById('probe').focus()")
        rt.run(timeout_s=0.2)
        assert "Learning" in rt.page.evaluate("() => window.__teach.state().card")  # the card says so while it works
        while rt.teach.stage == "thinking":  # the runtime keeps ticking, the page keeps answering
            rt.run(timeout_s=0.1)
            ticks += 1
            q0 = time.monotonic()
            rt.page.keyboard.type("a")
            assert time.monotonic() - q0 < 0.5, "the page stalled while learning"
        assert ticks >= 3 and time.monotonic() - t0 > 0.5  # it really did take a while
        assert rt.page.evaluate(ACTIVE)["value"].startswith("hello" + "a")  # typing landed during learning
        assert rt.teach.stage == "learned"
        assert backend.threads and all(t is not threading.main_thread() for t in backend.threads)
    finally:
        rt.page.context.close()


def test_make_learner_default_is_simple_offline(monkeypatch, tmp_path):
    monkeypatch.delenv("MARBLE_LEARNER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    store = RuleStore(PURCHASE, tmp_path)
    assert isinstance(store.backend, SimpleBackend) and store.backend.name == "simple"
    assert L.make_learner("simple").name == "simple"
    monkeypatch.setenv("MARBLE_LEARNER", "replay")  # the selector is honoured
    assert isinstance(RuleStore(PURCHASE, tmp_path).backend, L.ReplayLearner)


def _demo(case, queue, why=None):
    from marble_cognition.learn.features import features
    from marble_cognition.learn.rules import RuleAction
    from marble_cognition.learn.simple import Demo, snapshot
    from marble_cognition.models import CaseFacts
    from marble_cognition.traces import purchase_cases

    c = next(c for c in purchase_cases() if c["id"] == case)
    facts = CaseFacts(PURCHASE, case, dict(c), "2026-12-07")
    return Demo(case, PURCHASE, snapshot(PURCHASE, features(facts)), RuleAction(kind="route", params={"queue": queue}), why,
                facts={"fields": dict(c), "today": "2026-12-07"})


def test_a_failing_learner_keeps_the_last_good_rules(tmp_path):
    good = RuleStore(PURCHASE, tmp_path)
    r = good.preview(_demo("P-102", "Vendor review", "The preferred vendor is inactive."))
    assert r.ok
    good.commit(r, kept="P-102")
    before = (tmp_path / "purchase-routing.json").read_text()

    class Broken:
        name = "broken"

        def learn(self, demos, workflow_id, current=None):
            raise L.LearnerError("the network is down")

    good.backend = Broken()
    bad = good.preview(_demo("P-101", "Purchasing", "Within budget."))
    assert bad.ruleset is None and not bad.ok and "Nothing changed" in bad.questions[0]
    assert [r.id for r in good.ruleset.rules] == ["preferred_inactive"]  # the last good rules still answer
    assert (tmp_path / "purchase-routing.json").read_text() == before

    good.backend = L.ReplayLearner(tmp_path / "empty-cache")  # a cache miss is the same story
    assert good.preview(_demo("P-101", "Purchasing", "Within budget.")).ruleset is None
    assert [r.id for r in good.ruleset.rules] == ["preferred_inactive"]


def test_an_unsafe_candidate_is_not_accepted(tmp_path):
    """Pinned stops come first: a demo that switches vendors on an inactive preferred one is never learned."""
    store = RuleStore(PURCHASE, tmp_path)
    r = store.preview(_demo("P-104", "Purchasing", "Use the active alternate."))
    assert r.ruleset is None and not r.ok and "never_switch_vendor" in r.questions[0]  # L2's pinned rule vetoes it


# ---------------------------------------------------------------------------------------------- per person + trust


@pytest.fixture
def people(browser, tmp_path):
    ps = ProfileStore(tmp_path / "profiles")
    seed(ps)
    ledger = TrustLedger(tmp_path / "trust.json")
    teach = TeachController.per_user(tmp_path / "learned", log=lambda *_: None)
    from marble_cognition.policy import QuietPolicy

    rt = open_desk(browser, "purchase", "P-102", out=tmp_path / "out", teach=teach, log=lambda *_: None,
                   user_id="alex", store=ps, trust=ledger, policy=QuietPolicy(trust=ledger),
                   timing=Timing(walked_off_ms=10**9))  # a test that waits on Chrome is not "walking off"
    rt.ledger = ledger
    yield rt
    rt.page.context.close()


def test_rules_are_per_person_and_persist_under_data_learned_user(people, tmp_path):
    rt = people
    assert rt.user_id == "alex" and rt.teach.user_id == "alex"
    teach_p102(rt)
    mine = tmp_path / "learned" / "alex" / "purchase-routing.json"
    assert mine.exists() and [r.id for r in load(mine).rules] == ["preferred_inactive"]
    assert not (tmp_path / "learned" / "sam").exists()

    # Sam sees none of it: P-104 is a question for them, an offer (citing P-102) for Alex
    rt.page.locator("marble-overlay select").select_option("sam")
    wait(rt, lambda: rt.user_id == "sam", "Sam on screen")
    assert rt.teach.store.ruleset.rules == []
    switch_to(rt, "P-104")
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask", "Sam's question")
    assert rt.nudge.proposal.rule_id is None  # nothing learned for Sam
    rt.page.locator("marble-overlay select").select_option("alex")
    wait(rt, lambda: rt.user_id == "alex", "Alex back")
    reveal(rt)
    # (a brand-new learned rule starts at the Ask rung of the L7 ladder: it shows its proposal, but as a question)
    wait(rt, lambda: rt.nudge.proposal is not None and rt.nudge.proposal.rule_id, "Alex's proposal")
    assert rt.nudge.proposal.rule_id == "preferred_inactive" and "P-102" in rt.nudge.proposal.rationale

    # a fresh controller over the same folder (a restart) still knows Alex's rule: it persisted
    again = TeachController.per_user(tmp_path / "learned", log=lambda *_: None)
    again.on_user("alex")
    assert [r.id for r in again.store.ruleset.rules] == ["preferred_inactive"]
    again.on_user("sam")
    assert again.store.ruleset.rules == []


def test_taking_a_learned_offer_records_a_demo_and_the_ladder_tracks_the_rule(people, tmp_path):
    rt = people
    teach_p102(rt)
    switch_to(rt, "P-104")
    reveal(rt)
    wait(rt, lambda: rt.nudge.proposal is not None and rt.nudge.proposal.rule_id, "the learned rule's proposal for P-104")
    assert rt.nudge.proposal.rule_id == "preferred_inactive" and rt.mode == "ask"  # a new rule has to earn Offer first
    rt.run(timeout_s=0.4)  # the person reads it for a moment
    rt.page.locator("marble-overlay input").fill("yes")  # confirm it at the Ask rung
    rt.page.locator("marble-overlay input").press("Enter")
    wait(rt, lambda: receipt(rt) == "P-104 → Vendor review", "the verified route")
    wait(rt, lambda: "recorded P-104" in rt.page.evaluate("() => window.__teach.state().notice"), "the quiet demo")
    demos = json.loads((tmp_path / "learned" / "alex" / "purchase-routing.demos.json").read_text())["demos"]
    assert [d["id"] for d in demos] == ["P-102", "P-104"] and demos[1].get("facts")
    assert [r.source for r in rt.teach.store.ruleset.rules] == [["P-102", "P-104"]]
    # L7: the same rule id, per person, with its evidence (2 demos) and its words
    row = rt.ledger._users["alex"]["preferred_inactive"]
    assert row.demos == 2 and "preferred vendor is inactive" in row.say and row.accepts <= 1
    assert "preferred_inactive" not in rt.ledger._users.get("sam", {})  # nothing is shared with Sam


def test_forget_in_the_rule_panel_drops_the_rule_and_its_demos(people, tmp_path):
    rt = people
    teach_p102(rt)
    rt.page.locator("marble-teach button.toggle").click()
    rt.page.locator("marble-teach button[data-forget]").click()
    wait(rt, lambda: rt.teach.store.ruleset.rules == [], "Forget")
    assert load(tmp_path / "learned" / "alex" / "purchase-routing.json").rules == []
    assert json.loads((tmp_path / "learned" / "alex" / "purchase-routing.demos.json").read_text())["demos"] == []
    switch_to(rt, "P-104")
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask", "a question again, the rule is gone")


# ---------------------------------------------------------------------------------------------- the demo, integrated


def _say_why_and_keep(rt, sentence, expect_line):
    wait(rt, lambda: rt.teach.stage == "why", "the why prompt")
    rt.page.locator("marble-teach input.why").fill(sentence)
    rt.page.locator("marble-teach button.learn").click()
    wait(rt, lambda: rt.teach.stage == "learned", "the Learned card")
    card = " ".join(rt.page.evaluate("() => window.__teach.state().card").split())
    assert expect_line in card, card
    rt.page.locator("marble-teach button.keep").click()
    wait(rt, lambda: rt.teach.stage == "idle", "Keep")


def _answer_and_accept(rt, queue):
    wait(rt, lambda: rt.mode == "ask", "the agent to ask")
    rt.page.locator("marble-overlay input").fill(queue)
    rt.page.locator("marble-overlay input").press("Enter")
    wait(rt, lambda: rt.mode == "offer", "the offer built from the answer", 6)
    rt.page.mouse.click(5, 700)
    rt.page.keyboard.press("Tab")
    wait(rt, lambda: bool(rt.results) and rt.results[-1][1].ok, "the verified route")


def test_demo_steps_1_to_5_on_the_integrated_runtime(people, tmp_path):
    """docs/LEARN_THE_RULE.md section 3, steps 1-5, on the purchase desk with profile + trust ladder + per-user rules."""
    rt, store = people, people.teach.store
    assert store.ruleset.rules == []  # step 1: Alex has taught it nothing yet
    switch_to(rt, "P-101")
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask", "the agent to ask about P-101")
    route_by_hand(rt, "Purchasing")
    wait(rt, lambda: receipt(rt) == "P-101 → Purchasing", "the receipt")
    _say_why_and_keep(rt, "Within budget and the preferred supplier is active. Use Purchasing.",
                      "Learned: if the request is within budget and the preferred vendor is active → Purchasing. From P-101.")

    switch_to(rt, "P-102")  # step 2: asked, answered, learned
    reveal(rt)
    _answer_and_accept(rt, "Vendor review")
    _say_why_and_keep(rt, "The preferred vendor is inactive, vendor review before switching.",
                      "Learned: if the preferred vendor is inactive → Vendor review. From P-102.")

    switch_to(rt, "P-103")  # over budget: nothing covers it, so it asks
    reveal(rt)
    _answer_and_accept(rt, "Budget review")
    _say_why_and_keep(rt, "The request exceeds available budget.", "Learned: if the request is over budget → Budget review.")

    switch_to(rt, "P-104")  # step 3, the trap: the learned vendor rule speaks up (at the Ask rung: it has earned nothing yet)
    reveal(rt)
    wait(rt, lambda: rt.nudge.proposal is not None and rt.nudge.proposal.rule_id, "the learned rule on P-104")
    p = rt.nudge.proposal
    assert p.rule_id == "preferred_inactive" and p.action.params == {"queue": "Vendor review"}
    assert "P-102" in p.action.label and rt.mode == "ask" and "Should I route" in p.question
    rt.run(timeout_s=0.4)
    rt.page.locator("marble-overlay input").fill("yes")
    rt.page.locator("marble-overlay input").press("Enter")
    wait(rt, lambda: receipt(rt) == "P-104 → Vendor review", "the verified route")  # not Lunar Birch, not Purchasing
    wait(rt, lambda: "recorded P-104" in rt.page.evaluate("() => window.__teach.state().notice"), "the quiet demo")

    switch_to(rt, "P-105")  # step 4: over budget AND inactive vendor: which goes first?
    reveal(rt)
    wait(rt, lambda: rt.mode == "ask" and rt.nudge.proposal is not None and "Which goes first?" in (rt.nudge.proposal.question or ""),
         "the precedence question")
    _answer_and_accept(rt, "Vendor review")
    _say_why_and_keep(rt, "The preferred vendor has to be settled first.",
                      "Learned: when both apply, Vendor review goes before Budget review.")

    # step 5: it sticks, per person, on disk
    on_disk = load(tmp_path / "learned" / "alex" / "purchase-routing.json")
    assert [(p.winner, p.loser) for p in on_disk.precedence] == [("preferred_inactive", "over_budget")]
    switch_to(rt, "P-105")
    reveal(rt)
    wait(rt, lambda: rt.nudge.proposal is not None and rt.nudge.proposal.action is not None
         and rt.nudge.proposal.action.params == {"queue": "Vendor review"}, "the learned order is applied to P-105")
    assert "Which goes first" not in (rt.nudge.proposal.question or "")
    assert not (tmp_path / "learned" / "sam").exists()
