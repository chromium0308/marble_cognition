"""Gate G-conv-4: the learned label map behaves like the hand-written ``_LABELS`` it replaces.

The oracle is ``oracle/old_tracker.py``, the tracker with ``_LABELS`` as it was. Three comparisons:
1. table level: what was learned from the rollouts equals what was written by hand;
2. every test in ``test_tracker.py`` runs again with the old tracker shadowing the new one, state for state;
3. thousands of seeded random event sequences, the same way, to reach paths the tests don't.
"""
import inspect
import random

import pytest
from oracle import old_tracker as old

import test_tracker as suite
from marble_cognition.learn.labels import labels_for
from marble_cognition.models import INVOICE, PURCHASE, UIEvent
from marble_cognition.traces import load_all
from marble_cognition.tracker import WorkflowTracker, case_id_for, is_desk_reset, is_terminal, node_for

DATA = load_all()
WIDS = [INVOICE, PURCHASE]
CASES = {
    INVOICE: ["INV-118 · Alder Studio", "inv-7 - Birch", "INV-9:  Cedar", "INV-5", "P-101 · Desk lamps"],
    PURCHASE: ["P-777 · Standing desks", "p-2 | Lamps", "P-101", "P-101 → Purchasing", "INV-118 · Alder Studio"],
}
# "reset practice desk" is the invoice desk's button. The purchase desk has no such button; see the test at the end.
EXTRA = {INVOICE: ["Reset practice desk"], PURCHASE: []}


def vocabulary(wid):
    table = old._LABELS[wid]
    labels = [*table.aliases, *DATA[wid][0].nodes.values(), *table.toggles, *CASES[wid], *EXTRA[wid],
              "Some banner", "  VENDOR   REVIEW ", "Read latest reply", "Check budget", ""]
    return labels


@pytest.mark.parametrize("wid", WIDS)
def test_learned_tables_equal_the_hand_written_ones(wid):
    table, learned = old._LABELS[wid], labels_for(wid)
    assert learned.nodes == table.aliases
    assert learned.terminal == table.terminal
    assert learned.toggles == table.toggles
    assert learned.form_of == (table.form_of or {})
    assert learned.case_node == table.case_node
    assert not learned.ambiguous


@pytest.mark.parametrize("wid", WIDS)
def test_learned_map_answers_like_the_old_functions(wid):
    old.register_workflow(DATA[wid][0])
    learned = labels_for(wid)
    for target in vocabulary(wid):
        for kind in ("click", "select", "type", "focus", "blur", "observe"):
            e = UIEvent(t_ms=0, type=kind, target=target)
            assert learned.node_for(e) == old.node_for(wid, e), (target, kind)
            assert learned.case_id(e) == old.case_id_for(wid, e), (target, kind)
            assert learned.is_terminal(e) == old.is_terminal(wid, e), (target, kind)


class Mirrored:
    """The tracker under test with the old one in step: every state must be identical."""

    compared = 0

    def __init__(self, workflow):
        self.new, self.old = WorkflowTracker(workflow), old.WorkflowTracker(workflow)

    def _same(self, got, want):
        Mirrored.compared += 1
        assert got == want
        return got

    def observe(self, event):
        return self._same(self.new.observe(event), self.old.observe(event))

    def settle(self, now_ms):
        return self._same(self.new.settle(now_ms), self.old.settle(now_ms))

    def reset(self, case_id=None):
        self.new.reset(case_id)
        self.old.reset(case_id)
        self._same(self.new.state, self.old.state)

    @property
    def state(self):
        return self._same(self.new.state, self.old.state)


def _both(new_fn, old_fn):
    def check(wid, event):
        got = new_fn(wid, event)
        assert got == old_fn(wid, event), (wid, event.target, event.type)
        return got

    return check


def test_every_tracker_test_gives_identical_sequences(monkeypatch):
    for wid in WIDS:
        old.register_workflow(DATA[wid][0])
    monkeypatch.setattr(suite, "WorkflowTracker", Mirrored)
    monkeypatch.setattr(suite, "node_for", _both(node_for, old.node_for))
    monkeypatch.setattr(suite, "case_id_for", _both(case_id_for, old.case_id_for))
    Mirrored.compared, ran = 0, 0
    for name, fn in inspect.getmembers(suite, inspect.isfunction):
        if not name.startswith("test_"):
            continue
        params = inspect.signature(fn).parameters
        assert set(params) <= {"wid", "rollout"}, f"{name}: teach the oracle about its arguments"
        for args in (suite.ROLLOUTS if params else [()]):
            fn(*args)
            ran += 1
    assert ran >= 38 and Mirrored.compared > 150, (ran, Mirrored.compared)


@pytest.mark.parametrize("wid", WIDS)
def test_random_event_sequences_give_identical_states(wid):
    rng = random.Random(47)
    labels = vocabulary(wid)
    real = [(e.target, e.type) for r in DATA[wid][1] for e in r.events]
    for _ in range(3000):
        t, now = Mirrored(DATA[wid][0]), 0
        for _ in range(rng.randint(1, 14)):
            now += rng.choice((1, 100, 5000, 20000))
            if rng.random() < 0.1:
                t.settle(now)
                continue
            target, kind = rng.choice(real) if rng.random() < 0.6 else (
                rng.choice(labels), rng.choice(("click", "select", "type", "focus", "blur", "observe")))
            event = UIEvent(t_ms=now, type=kind, target=target)
            t.observe(event)
            assert is_desk_reset(wid, event) == old.is_desk_reset(wid, event)
            assert is_terminal(wid, event) == old.is_terminal(wid, event)


def test_the_one_known_difference_is_reset_on_the_purchase_desk():
    """The reset label is no longer listed per workflow. The purchase desk has no such button, so nothing changes there."""
    e = UIEvent(t_ms=0, type="click", target="Reset practice desk")
    assert is_desk_reset(INVOICE, e) and old.is_desk_reset(INVOICE, e)
    assert is_desk_reset(PURCHASE, e) and not old.is_desk_reset(PURCHASE, e)

