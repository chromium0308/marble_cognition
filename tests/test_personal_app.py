"""The `marble` brain with a fake capture, learner, window and page: when it speaks, what it shows, what trust learns."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from marble_cognition.personal.act import ActError
from marble_cognition.personal.brain import Marble, pause_after
from marble_cognition.personal.contracts import Episode, LearnedRoutine, PageEvent, Step, Suggestion, Target
from marble_cognition.personal.view import decide
from marble_cognition.trust import ASK, DO, OFFER, TrustLedger

ORIGIN = "https://github.test"


@pytest.mark.parametrize("confidence, rung, risky, ambiguous, kind", [
    (0.3, ASK, False, False, "hint"),
    (0.3, DO, False, False, "hint"),
    (0.8, ASK, False, False, "ask"),
    (0.8, OFFER, False, False, "offer"),
    (0.8, DO, False, False, "do"),
    (0.8, OFFER, False, True, "ask"),
    (0.8, DO, False, True, "ask"),
    (0.8, ASK, True, False, "offer"),
    (0.8, OFFER, True, False, "offer"),
    (0.8, DO, True, False, "stop"),
    (0.8, DO, True, True, "stop"),
])
def test_mode_table(confidence, rung, risky, ambiguous, kind):
    assert decide(confidence, rung, risky, ambiguous) == kind


def routine(rule_id="r1", risky=False, title="Label new issues 'triage'"):
    steps = [Step(kind="click", target=Target(role="button", name="Labels")),
             Step(kind="input", target=Target(role="textbox", name="Filter"), value="triage")]
    return LearnedRoutine(rule_id=rule_id, origin=ORIGIN, title=title, trigger=steps[:1], steps=steps,
                          support=5, evidence=["e1", "e2", "e3", "e4", "e5"], risky=risky)


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


class FakePage:
    def __init__(self, url=f"{ORIGIN}/issues/412"):
        self.url, self.scripts, self.front, self.closed = url, [], 0, False

    async def evaluate(self, script, *_):
        self.scripts.append(script)

    async def bring_to_front(self):
        self.front += 1

    def is_closed(self):
        return self.closed


class FakeStore:
    def __init__(self):
        self.live, self.all, self.wiped = {}, [], 0

    def episodes(self):
        return list(self.all)

    def live_episode(self, tab_id):
        return self.live.get(tab_id)

    def forget_all(self):
        self.wiped += 1
        self.live, self.all = {}, []


class FakeLearner:
    def __init__(self, routines):
        self.routines, self.confidence, self.branches, self.asked = routines, 0.9, [], 0
        self.risky_steps = False

    def learn(self, episodes, min_support=2):
        self.learned_with = (list(episodes), min_support)
        return list(self.routines)

    def suggest(self, routines, live, now):
        self.asked += 1
        if not routines or live is None:
            return None
        r = routines[0]
        return Suggestion(routine=r, episode_id=live.id, confidence=self.confidence,
                          question=f"{r.title} like the last {r.support}?", steps=r.steps)

    def is_risky(self, steps):
        return self.risky_steps

    def ambiguous(self, episodes):
        return list(self.branches)


class FakeWindow:
    def __init__(self):
        self.on_action, self.states = lambda _m: None, []

    def render(self, state):
        self.states.append(state)

    @property
    def state(self):
        return self.states[-1]


class Harness:
    def __init__(self, tmp_path, routines=None, ledger=None):
        self.clock, self.page, self.store, self.window = Clock(), FakePage(), FakeStore(), FakeWindow()
        self.learner = FakeLearner([routine()] if routines is None else routines)
        self.ledger = ledger or TrustLedger(tmp_path / "trust.json")
        self.performed, self.undone, self.fail_at, self.during = [], [], None, None
        self.marble = Marble(store=self.store, learner=self.learner, window=self.window, ledger=self.ledger,
                             home=tmp_path, clock=self.clock, perform=self.perform,
                             can_replay_with_undo=self.can_replay_with_undo)
        self.loop = asyncio.new_event_loop()
        self.run(self.marble.relearn())

    async def can_replay_with_undo(self, page, steps):
        return True

    async def perform(self, page, step, *, guard=None, automatic=False):
        if self.during:
            self.during()
        guard()
        if self.fail_at == len(self.performed):
            raise ActError("I couldn't find exactly one textbox")
        self.performed.append(step)

        async def undo():
            self.undone.append(step)

        return undo

    def run(self, coro):
        return self.loop.run_until_complete(coro)

    def event(self, kind="click", episode="ep1", tab="t1"):
        e = PageEvent(ts=self.clock.t, tab_id=tab, url=self.page.url, origin=ORIGIN, kind=kind,
                      target=Target(role="button", name="Labels"))
        ep = self.store.live.get(tab)
        if ep is None or ep.id != episode:
            ep = self.store.live[tab] = Episode(id=episode, tab_id=tab, origin=ORIGIN, started=e.ts, ended=e.ts)
        ep.events.append(e)
        self.marble.on_event(e, self.page)

    def tick(self, after=0.0):
        self.clock.t += after
        self.run(self.marble.tick())

    def say(self, kind, **extra):
        self.window.on_action({"kind": kind, **extra})
        self.tick()

    def pause_after_event(self, **kw):
        self.event(**kw)
        self.tick(after=4.5)

    @property
    def kind(self):
        return self.window.state["kind"]

    @property
    def rung(self):
        return self.ledger.standing("me", "r1").rung

    def earn(self, rung):
        for _ in range(3 * rung):
            self.ledger.record("me", "r1", "accept", "x")


@pytest.fixture()
def h(tmp_path):
    harness = Harness(tmp_path)
    yield harness
    harness.loop.close()


def test_says_nothing_until_the_person_pauses(h):
    h.event()
    h.tick(after=1.0)
    assert h.kind == "presence" and h.learner.asked == 0
    h.tick(after=3.5)
    assert h.kind == "ask"


def test_typing_keeps_it_quiet(h):
    h.event()
    for _ in range(5):
        h.clock.t += 1.5
        h.marble.activity(h.page, "key")
        h.tick()
    assert h.kind == "presence" and h.performed == []


def test_one_pause_asks_the_learner_once(h):
    h.learner.routines = []
    h.run(h.marble.relearn())
    h.pause_after_event()
    h.tick(after=5)
    h.tick(after=5)
    assert h.learner.asked <= 1


def test_low_confidence_is_only_a_hint(h):
    h.learner.confidence = 0.3
    h.pause_after_event()
    assert h.kind == "hint" and h.performed == []


def test_new_rule_asks_and_yes_does_it_then_earns_after_the_undo_window(h):
    h.pause_after_event()
    assert h.kind == "ask" and h.window.state["title"].startswith("Label new issues")
    h.say("answer", text="yes")
    assert len(h.performed) == 2 and h.kind == "undo" and h.window.state["can_undo"]
    assert h.ledger.standing("me", "r1").accepts == 0  # still undoable
    h.tick(after=6)
    assert h.ledger.standing("me", "r1").accepts == 1 and h.kind == "presence"


def test_offer_accept_dismiss(h):
    h.earn(OFFER)
    h.pause_after_event()
    assert h.kind == "offer"
    h.say("dismiss")
    assert h.rung == ASK and h.performed == [] and h.kind == "presence"
    h.tick(after=10)
    assert h.kind == "presence"  # not offered again for the same episode


def test_no_and_skip_count_as_dismissals(h):
    h.pause_after_event()
    h.say("answer", text="no")
    assert h.ledger.standing("me", "r1").outcomes == 1 and h.performed == []


def test_at_do_it_acts_by_itself_and_undo_demotes(h):
    h.earn(DO)
    h.pause_after_event()
    assert len(h.performed) == 2 and h.kind == "undo" and h.window.state["can_undo"]
    assert any("__marbleUndoArmed = true" in s for s in h.page.scripts)
    h.say("undo")
    assert h.undone == list(reversed(h.performed)) and h.rung == ASK


def test_ctrl_z_in_the_page_undoes(h):
    h.earn(DO)
    h.pause_after_event()
    h.marble.activity(h.page, "undo")
    h.tick()
    assert len(h.undone) == 2 and h.rung == ASK


def test_undo_after_the_window_does_nothing(h):
    h.earn(DO)
    h.pause_after_event()
    h.tick(after=6)
    h.say("undo")
    assert h.undone == [] and h.rung == DO


def test_risky_steps_at_do_are_refused_and_capped_at_offer(h):
    h.earn(DO)
    h.learner.risky_steps = True
    h.pause_after_event()
    assert h.kind == "stop" and h.performed == []
    assert h.rung == OFFER


def test_risky_routine_is_offered_never_done(tmp_path):
    h = Harness(tmp_path, routines=[routine(risky=True)])
    for _ in range(12):
        h.ledger.record("me", "r1", "accept", "x")
    h.pause_after_event()
    assert h.kind == "offer" and h.performed == []


def test_input_during_a_run_stops_it(h):
    h.earn(DO)

    def person_types():
        if len(h.performed) == 1:
            h.clock.t += 0.1
            h.marble.activity(h.page, "key")

    h.during = person_types
    h.pause_after_event()
    assert len(h.performed) == 1 and h.rung == DO
    assert "took over" in h.window.state["text"] and h.window.state["can_undo"]


def test_pause_during_a_run_stops_it(h):
    h.earn(DO)
    h.during = lambda: h.window.on_action({"kind": "pause"}) if len(h.performed) == 1 else None
    h.pause_after_event()
    assert len(h.performed) == 1 and h.marble.paused


def test_failure_stops_and_reports_without_earning(h):
    h.earn(OFFER)
    h.fail_at = 0
    h.pause_after_event()
    h.say("accept")
    assert h.kind == "stop" and "couldn't find" in h.window.state["body"]
    h.tick(after=10)
    assert h.ledger.standing("me", "r1").accepts == 3


def test_working_on_withdraws_the_offer_without_penalty(h):
    h.earn(OFFER)
    h.pause_after_event()
    h.clock.t += 1
    h.marble.activity(h.page, "key")
    h.tick()
    assert h.kind == "presence" and h.rung == OFFER


def test_accept_on_a_tab_that_moved_elsewhere_does_nothing(h):
    h.earn(OFFER)
    h.pause_after_event()
    h.page.url = "https://bank.test/pay"
    h.say("accept")
    assert h.performed == []


def test_marbles_own_actions_are_not_captured(h):
    h.earn(DO)
    seen = []
    h.during = lambda: seen.append(h.marble.muted("t1"))
    h.pause_after_event()
    assert seen == [True, True]
    h.tick(after=6)
    assert not h.marble.muted("t1")


def test_why_shows_title_support_evidence_and_rung(h):
    h.earn(OFFER)
    h.pause_after_event()
    why = h.window.state["explain"]
    assert why["title"] == "Label new issues 'triage'" and why["rung"] == OFFER
    assert "5 times" in why["text"] and "5 episodes" in why["text"] and "Offer" in why["text"]


def test_learned_view_lists_routines_and_forget_sticks(h, tmp_path):
    h.say("learned")
    assert h.kind == "learned"
    assert [r["id"] for r in h.window.state["rows"]] == ["r1"]
    h.say("forget", id="r1")
    assert h.window.state["rows"] == []
    h.run(h.marble.relearn())  # the learner still finds it in the episodes; it stays forgotten
    assert h.marble.routines == []
    again = Harness(tmp_path, ledger=h.ledger)
    assert again.marble.routines == []
    h.say("keep_all")
    assert h.kind == "presence"


def test_forget_everything_needs_a_confirm(h):
    h.earn(DO)
    h.say("forget_all")
    assert h.kind == "learned" and h.window.state["confirm"] and h.store.wiped == 0
    h.learner.routines = []
    h.say("forget_all_confirm")
    assert h.store.wiped == 1 and h.marble.routines == [] and h.rung == ASK


def test_pause_stops_watching_and_offering(h):
    h.say("pause")
    assert h.marble.muted("t1") and h.window.state["paused"]
    h.pause_after_event()
    assert h.kind == "presence" and h.learner.asked == 0
    h.say("resume")
    assert not h.marble.muted("t1")


def test_quit(h):
    h.say("quit")
    assert h.marble.quit


def branch():
    def pick(name):
        return [Step(kind="click", target=Target(role="menuitem", name=name))]

    return SimpleNamespace(origin=ORIGIN, trigger=[Step(kind="click", target=Target(role="button", name="Labels"))],
                           options=[pick("bug"), pick("triage")], counts=[3, 2], evidence=["e1", "e2"],
                           question="After you click 'Labels' you pick different things. Which should I do?")


def test_a_branch_asks_which_and_does_only_the_chosen_one(h):
    h.learner.branches = [branch()]
    h.run(h.marble.relearn())
    h.pause_after_event()
    assert h.kind == "ask" and h.window.state["title"].startswith("After you click")
    assert [c["label"] for c in h.window.state["chips"]] == ["bug", "triage"]
    assert not any(c["selected"] for c in h.window.state["chips"])
    h.say("answer", text="option:1")
    assert [s.target.name for s in h.performed] == ["triage"]
    h.tick(after=6)
    assert h.ledger.standings("me") == [] or h.ledger.standing("me", "r1").outcomes == 0


def test_skipping_a_branch_question_does_nothing(h):
    h.learner.branches = [branch()]
    h.run(h.marble.relearn())
    h.pause_after_event()
    h.say("dismiss")
    h.tick(after=10)
    assert h.performed == [] and h.kind == "presence"


def test_an_episode_ending_triggers_relearning(h):
    h.event()
    h.learner.routines = [routine("r2")]
    h.event(episode="ep2")
    h.tick(after=1)
    assert [r.rule_id for r in h.marble.routines] == ["r1"]  # same stretch of work so far
    h.clock.t += 120
    h.event(episode="ep3")
    h.tick()
    assert [r.rule_id for r in h.marble.routines] == ["r2"]


def test_pause_rhythm_is_learned_when_there_is_enough_to_learn_from():
    def episode(gap, n):
        events = [PageEvent(ts=i * gap, tab_id="t", url=ORIGIN, origin=ORIGIN, kind="click") for i in range(n)]
        return Episode(id="e", tab_id="t", origin=ORIGIN, started=0, ended=n * gap, events=events)

    assert pause_after([]) == 4.0
    assert pause_after([episode(1.0, 10)]) == 4.0
    assert pause_after([episode(4.0, 50)]) == 6.0
    assert pause_after([episode(0.2, 50)]) == 2.5
    assert pause_after([episode(60.0, 50)]) == 4.0  # idle stretches are not the rhythm of the work


def test_moving_to_a_new_tab_relearns_so_the_third_time_is_asked(tmp_path):
    """Demo path: the routine is done in one tab, then again in a new tab. Before the fix, nothing was learned for
    up to RELEARN_EVERY_S (180 s) because only an origin change or a 90 s gap in the same tab made relearning due."""
    h = Harness(tmp_path, routines=[])
    h.event()
    h.tick(after=1)
    h.learner.routines = [routine()]  # what the learner finds once it sees the finished episode
    h.page = FakePage()  # the person opens another tab
    h.event(episode="ep2", tab="t2")
    h.tick(after=1)
    h.tick(after=10)
    assert [r.rule_id for r in h.marble.routines] == ["r1"] and h.kind == "ask"
    h.loop.close()


def test_a_routine_learned_after_the_pause_is_still_asked(tmp_path):
    """The pause can come before the (throttled) relearn; once the routine is learned, Marble looks again."""
    h = Harness(tmp_path, routines=[])
    h.pause_after_event()
    assert h.kind == "presence"
    h.learner.routines = [routine()]
    h.run(h.marble.relearn())
    h.tick()
    assert h.kind == "ask"
    h.loop.close()
