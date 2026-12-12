"""The learned label map (brief 5.1c): button labels, terminal labels, forms and the case pattern, from rollouts."""
import json

import pytest

from marble_cognition.learn import labels as L
from marble_cognition.models import INVOICE, PURCHASE, Phase, UIEvent
from marble_cognition.traces import Edge, Rollout, Workflow, load_all, load_workflow

DATA = load_all()


def ev(target, type="click", t=0, node=None):
    return UIEvent(t_ms=t, type=type, target=target, node_id=node)


def rollout(rid, *steps, wid="w"):
    """steps: (target, node_id[, type])"""
    events = tuple(ev(s[0], s[2] if len(s) > 2 else "click", i, s[1]) for i, s in enumerate(steps))
    return Rollout(workflow_id=wid, id=rid, events=events, viewport=(1, 1), recording=None)


def flow(nodes, edges, wid="w"):
    return Workflow(wid, "t", nodes, tuple(Edge(a, b, None) for a, b in edges), "?")


LINE = flow({"a": "Open the thing", "b": "Look at it", "c": "Finish it"}, [("a", "b"), ("b", "c")])


# --- the case-open pattern ----------------------------------------------------------------------------------------


def test_case_pattern_from_button_labels():
    p = L.learn_case_pattern(["INV-118 · Alder Studio", "INV-204 · Fern Workshop"])
    assert p.match("INV-999 · Birch Ltd").group(1) == "INV-999"
    assert not p.match("P-101 · Desk lamps")
    assert not p.match("INV-999")  # a bare id is not a case button
    assert not p.match("Read latest reply")


def test_case_pattern_with_two_prefixes():
    p = L.learn_case_pattern(["AB-1 · x", "CD-2 · y"])
    assert p.match("ab-7 · z") and p.match("CD-7 · z") and not p.match("EF-7 · z")


def test_case_pattern_none_without_case_labels():
    assert L.learn_case_pattern(["Check budget", "Open claim", "Step 1: begin"]) is None
    assert L.learn_case_pattern([]) is None


# --- counting -----------------------------------------------------------------------------------------------------


def test_counts_labels_and_marks_ambiguous_ones():
    m = L.learn(LINE, [rollout("r1", ("Go", "a"), ("Details", "b"), ("Done", "c")),
                       rollout("r2", ("  GO ", "a"), ("Details", "a"), ("Done", "c"))])
    assert m.node_for(ev("go")) == "a"
    assert m.ambiguous == frozenset({"details"})
    assert m.node_for(ev("Details")) is None  # never guessed


def test_ambiguous_label_is_not_rescued_by_the_node_label():
    m = L.learn(LINE, [rollout("r1", ("Look at it", "a")), rollout("r2", ("Look at it", "b"))])
    assert m.node_for(ev("Look at it")) is None


def test_unseen_label_falls_back_to_the_workflow_node_labels():
    m = L.learn(LINE, [])
    assert m.node_for(ev("  look AT it ")) == "b"
    assert m.node_for(ev("Some banner")) is None
    assert m.terminal == frozenset() and m.case_pattern is None


def test_terminal_is_the_last_event_of_a_rollout_that_reaches_a_terminal_node():
    m = L.learn(LINE, [rollout("r1", ("Go", "a"), ("Save", "c")),
                       rollout("r2", ("Go", "a"), ("Peek", "b"))])  # stops half way: teaches no terminal
    assert m.terminal == frozenset({"save"})


def test_terminal_read_back_includes_the_action_it_reads_back():
    m = L.learn(LINE, [rollout("r1", ("Go", "a"), ("Approve", "b"), ("Ask", "b", "observe"),
                               ("Read receipt", "c", "observe"))])
    assert m.terminal == frozenset({"approve", "read receipt"})
    assert m.is_terminal(ev("Approve")) and m.is_terminal(ev("Read receipt", "observe"))
    assert not m.is_terminal(ev("Approve", "focus"))


def test_forms_are_the_click_that_opens_a_field_run():
    m = L.learn(LINE, [rollout("r1", ("Go", "a"), ("Write note", "c"), ("Note", "c"), ("Note", "c", "type"),
                               ("Save note", "c"))])
    assert m.toggles == frozenset({"write note"})
    assert m.form_of == {"note": "write note", "save note": "write note"}


def test_a_field_is_never_learned_as_a_form_toggle():
    """A demo that starts with the form already open must not turn the field into its opener."""
    m = L.learn(LINE, [rollout("r1", ("Go", "a"), ("Note", "c"), ("Note", "c", "type"), ("Save note", "c"))])
    assert m.toggles == frozenset() and m.form_of == {}


# --- the two sample desks -----------------------------------------------------------------------------------------


def test_learned_from_marble_invoice_rollouts():
    m = L.labels_for(INVOICE)
    assert m.terminal == frozenset({"save draft", "save follow-up"})
    assert m.toggles == frozenset({"prepare reminder", "schedule follow-up"})
    assert m.case_node == "a" and m.case_id(ev("inv-7 · Someone")) == "INV-7"
    assert not m.ambiguous


def test_learned_from_marble_purchase_rollouts():
    m = L.labels_for(PURCHASE)
    assert m.terminal == frozenset({"purchasing", "vendor review", "budget review", "read receipt"})
    assert m.toggles == frozenset() and m.form_of == {}
    # No rollout opens a case by clicking: the pattern comes from the rollout ids (P-101 ... P-104).
    assert m.case_node is None and m.case_id(ev("P-777 · Standing desks")) == "P-777"
    assert not m.ambiguous


def test_unknown_workflow_has_no_map():
    assert L.labels_for("no-such-workflow") is None


# --- a third workflow needs data, not code ------------------------------------------------------------------------


def test_new_workflow_needs_no_tracker_code(tmp_path, monkeypatch):
    """A workflow folder with rollouts is all the tracker needs (brief 5.1c, section 8a)."""
    from marble_cognition.tracker import WorkflowTracker

    folder = tmp_path / "leave-requests"
    (folder / "rollouts").mkdir(parents=True)
    (folder / "workflow.json").write_text(json.dumps({
        "version": 1, "workflow_id": "leave-requests", "title": "Leave requests",
        "nodes": [{"id": "open", "label": "Open request"}, {"id": "balance", "label": "Check balance"},
                  {"id": "decide", "label": "Decide"}, {"id": "verify", "label": "Read receipt line"}],
        "edges": [{"from": "open", "to": "balance"}, {"from": "balance", "to": "decide", "condition": None},
                  {"from": "decide", "to": "verify"}],
        "open_question": "When is leave escalated?",
    }), encoding="utf-8")
    for rid, queue in (("LR-1", "Approve"), ("LR-2", "Escalate")):
        steps = [("View request", "open", "click"), ("Show balance", "balance", "click"),
                 (queue, "decide", "click"), ("Read the receipt", "verify", "observe")]
        (folder / "rollouts" / f"{rid}.json").write_text(json.dumps({
            "workflow_id": "leave-requests", "rollout_id": rid, "viewport": {"width": 1, "height": 1},
            "events": [{"t_ms": i, "target": t, "node_id": n, "type": k} for i, (t, n, k) in enumerate(steps)],
        }), encoding="utf-8")
    monkeypatch.setattr(L, "DATA_ROOTS", (*L.DATA_ROOTS, tmp_path))

    t = WorkflowTracker(load_workflow(folder))
    opened = t.observe(ev("LR-9 · Sam, 3 days", t=1))
    assert (opened.case_id, opened.phase, opened.node_id) == ("LR-9", Phase.IDLE, None)
    phases = [t.observe(ev(x, t=2)).phase for x in ("View request", "Show balance", "Escalate")]
    assert phases == [Phase.IN_TASK, Phase.AT_DECISION, Phase.DONE]
    assert t.state.chosen_branch == "decide"


@pytest.mark.parametrize("wid", sorted(DATA))
def test_every_rollout_event_is_reproduced(wid):
    m = L.labels_for(wid)
    for r in DATA[wid][1]:
        for e in r.events:
            assert m.node_for(e) == e.node_id, e.target
