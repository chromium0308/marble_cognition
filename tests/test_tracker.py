import dataclasses

import pytest

from marble_cognition.models import INVOICE, PURCHASE, Phase, Tracker, UIEvent
from marble_cognition.traces import load_all
from marble_cognition.tracker import WorkflowTracker, case_id_for, node_for

DATA = load_all()
ROLLOUTS = [(wid, r) for wid, (_, rs) in DATA.items() for r in rs]
EXPECTED_BRANCH = {"demo-01": "c", "demo-02": "d", "P-101": "route", "P-102": "route", "P-103": "route", "P-104": "route"}


def _dedup(seq):
    out = []
    for x in seq:
        if not out or out[-1] != x:
            out.append(x)
    return out


def _blind(e: UIEvent) -> UIEvent:
    """Strip ground truth so the tracker can't cheat."""
    return dataclasses.replace(e, node_id=None)


def ev(target, type="click", t=0, value=None):
    return UIEvent(t_ms=t, type=type, target=target, value=value)


def test_six_rollouts_present():
    assert len(ROLLOUTS) == 6


def test_satisfies_protocol():
    wf, _ = DATA[INVOICE]
    t: Tracker = WorkflowTracker(wf)
    assert t.state.phase is Phase.IDLE


@pytest.mark.parametrize("wid,rollout", ROLLOUTS, ids=[r.id for _, r in ROLLOUTS])
def test_node_for_matches_ground_truth(wid, rollout):
    for e in rollout.events:
        assert node_for(wid, _blind(e)) == e.node_id, e.target


@pytest.mark.parametrize("wid,rollout", ROLLOUTS, ids=[r.id for _, r in ROLLOUTS])
def test_replay_rollout(wid, rollout):
    wf, _ = DATA[wid]
    tracker = WorkflowTracker(wf)
    assert tracker.state.phase is Phase.IDLE
    decision = wf.decision_nodes()
    for e in rollout.events:
        st = tracker.observe(_blind(e))
        assert st.last_event_ms == e.t_ms
        if e.node_id in decision:
            assert st.phase is Phase.AT_DECISION, e.target
    st = tracker.state
    assert st.history == _dedup([e.node_id for e in rollout.events])
    assert st.chosen_branch == EXPECTED_BRANCH[rollout.id] == rollout.branch_taken(wf)
    assert st.phase is Phase.DONE


def test_invoice_phase_sequence_demo_01():
    wf, rs = DATA[INVOICE]
    r = next(r for r in rs if r.id == "demo-01")
    t = WorkflowTracker(wf)
    phases = [t.observe(_blind(e)).phase for e in r.events]
    assert phases == [Phase.IN_TASK, Phase.AT_DECISION, Phase.ACTING, Phase.ACTING, Phase.ACTING, Phase.DONE]
    assert t.state.case_id == "INV-118"
    assert t.state.last_keystroke_ms == 5763


def test_invoice_phase_sequence_demo_02():
    wf, rs = DATA[INVOICE]
    r = next(r for r in rs if r.id == "demo-02")
    t = WorkflowTracker(wf)
    phases = [t.observe(_blind(e)).phase for e in r.events]
    assert phases == [Phase.IN_TASK, Phase.AT_DECISION, Phase.ACTING, Phase.ACTING, Phase.DONE]
    assert t.state.case_id == "INV-204"
    assert t.state.last_keystroke_ms == 4894  # select counts as a keystroke


def test_purchase_phase_sequence():
    wf, rs = DATA[PURCHASE]
    t = WorkflowTracker(wf)
    phases = [t.observe(_blind(e)) for e in rs[0].events]
    assert [s.phase for s in phases] == [
        Phase.IN_TASK, Phase.AT_DECISION, Phase.AT_DECISION, Phase.DONE, Phase.DONE,
    ]
    # Operator confirming is still deciding: no branch chosen until the queue click.
    assert phases[2].chosen_branch is None
    assert phases[3].chosen_branch == "route"


def test_unseen_invoice_case_label():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    assert node_for(INVOICE, ev("INV-999 · Birch Ltd")) == "a"
    assert case_id_for(INVOICE, ev("INV-999 · Birch Ltd")) == "INV-999"
    st = t.observe(ev("INV-999 · Birch Ltd", t=10))
    assert (st.phase, st.node_id, st.case_id, st.history) == (Phase.IN_TASK, "a", "INV-999", ["a"])


def test_unknown_target_leaves_node_unchanged():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    t.observe(ev("INV-1 · X", t=1))
    t.observe(ev("Read latest reply", t=2))
    st = t.observe(ev("Some banner", t=3))
    assert node_for(INVOICE, ev("Some banner")) is None
    assert (st.node_id, st.phase, st.history, st.last_event_ms) == ("b", Phase.AT_DECISION, ["a", "b"], 3)


def test_new_case_resets_state():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    for label in ["INV-1 · A", "Read latest reply", "Schedule follow-up", "Save follow-up"]:
        t.observe(ev(label, t=1))
    assert t.state.phase is Phase.DONE and t.state.chosen_branch == "d"
    st = t.observe(ev("INV-2 · B", t=2))
    assert (st.case_id, st.phase, st.chosen_branch, st.history, st.last_keystroke_ms) == (
        "INV-2", Phase.IN_TASK, None, ["a"], None,
    )


def test_label_matching_is_whitespace_and_case_insensitive():
    assert node_for(INVOICE, ev("  read   LATEST reply ")) == "b"
    assert node_for(PURCHASE, ev("VENDOR REVIEW")) == "route"


def test_workflow_node_labels_are_data_driven():
    wf, _ = DATA[INVOICE]
    WorkflowTracker(wf)  # registers node labels
    assert node_for(INVOICE, ev("Prepare reminder draft")) == "c"
    assert node_for(INVOICE, ev("Read latest customer reply")) == "b"


def test_purchase_second_case_restarts_after_done():
    wf, rs = DATA[PURCHASE]
    t = WorkflowTracker(wf)
    for e in rs[0].events:
        t.observe(_blind(e))
    st = t.observe(ev("Check budget", t=9000))
    assert (st.phase, st.history, st.chosen_branch) == (Phase.IN_TASK, ["budget"], None)


def test_purchase_case_label_sets_case_id():
    wf, _ = DATA[PURCHASE]
    t = WorkflowTracker(wf)
    st = t.observe(ev("P-777 · Standing desks"))
    assert (st.case_id, st.phase, st.node_id) == ("P-777", Phase.IDLE, None)


def test_reset():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    t.observe(ev("INV-1 · A"))
    t.reset("INV-5")
    assert (t.state.case_id, t.state.phase, t.state.history) == ("INV-5", Phase.IDLE, [])


def test_observe_returns_snapshot():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    first = t.observe(ev("INV-1 · A"))
    t.observe(ev("Read latest reply"))
    assert first.history == ["a"] and first.phase is Phase.IN_TASK


# --- review fix round ---------------------------------------------------------------------------------------


def test_purchase_out_of_order_stays_at_decision():
    wf, _ = DATA[PURCHASE]
    t = WorkflowTracker(wf)
    assert t.observe(ev("Inspect vendors", t=1)).phase is Phase.AT_DECISION
    st = t.observe(ev("Check budget", t=2))
    assert (st.phase, st.node_id, st.chosen_branch, st.history) == (
        Phase.AT_DECISION, "budget", None, ["vendor", "budget"],
    )
    st = t.observe(ev("Vendor review", t=3))
    assert (st.phase, st.chosen_branch) == (Phase.DONE, "route")


def test_reply_read_twice_stays_at_decision():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    t.observe(ev("INV-1 · A", t=1))
    assert t.observe(ev("Read latest reply", t=2)).phase is Phase.AT_DECISION
    st = t.observe(ev("Read latest reply", t=3))
    assert (st.phase, st.history, st.chosen_branch) == (Phase.AT_DECISION, ["a", "b"], None)


def test_invoice_linear_node_after_decision_does_not_drop_phase():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    t.observe(ev("INV-1 · A"))
    t.observe(ev("Read latest reply"))
    # A linear node seen again without a case-open click (e.g. via node label) keeps AT_DECISION.
    st = t.observe(ev("Open overdue account"))
    assert st.phase is Phase.AT_DECISION


def test_purchase_restart_after_done_keeps_case_id():
    wf, rs = DATA[PURCHASE]
    t = WorkflowTracker(wf)
    t.reset("P-101")
    for e in rs[0].events:
        t.observe(_blind(e))
    assert (t.state.phase, t.state.case_id) == (Phase.DONE, "P-101")
    st = t.observe(ev("Check budget", t=9000))
    assert (st.case_id, st.phase, st.history) == ("P-101", Phase.IN_TASK, ["budget"])


def test_reset_practice_desk_is_full_reset():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    for label in ["INV-1 · A", "Read latest reply", "Prepare reminder"]:
        t.observe(ev(label, t=1))
    assert node_for(INVOICE, ev("Reset practice desk")) is None
    st = t.observe(ev("Reset practice desk", t=5))
    assert (st.case_id, st.phase, st.node_id, st.chosen_branch, st.history, st.last_event_ms) == (
        None, Phase.IDLE, None, None, [], 5,
    )


def test_switch_case_midway_resets_to_new_case():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    for label in ["INV-118 · Alder Studio", "Read latest reply", "Prepare reminder"]:
        t.observe(ev(label, t=1))
    t.observe(ev("Reminder draft", type="type", t=2, value="Hi"))
    assert (t.state.phase, t.state.chosen_branch) == (Phase.ACTING, "c")
    st = t.observe(ev("INV-204 · Fern Workshop", t=3))
    assert (st.case_id, st.phase, st.node_id, st.chosen_branch, st.history, st.last_keystroke_ms) == (
        "INV-204", Phase.IN_TASK, "a", None, ["a"], None,
    )
    assert t.observe(ev("Read latest reply", t=4)).phase is Phase.AT_DECISION


def test_switch_branch_from_reminder_to_follow_up():
    wf, _ = DATA[INVOICE]
    t = WorkflowTracker(wf)
    for label in ["INV-1 · A", "Read latest reply", "Prepare reminder"]:
        t.observe(ev(label))
    assert (t.state.phase, t.state.chosen_branch) == (Phase.ACTING, "c")
    st = t.observe(ev("Schedule follow-up"))
    assert (st.phase, st.chosen_branch, st.history) == (Phase.ACTING, "d", ["a", "b", "c", "d"])
    st = t.observe(ev("Save follow-up"))
    assert (st.phase, st.chosen_branch) == (Phase.DONE, "d")


# --- #18: a finished case that is touched again returns to DONE ------------------------------------------------------
from marble_cognition.tracker import POST_DONE_EDITED_QUIET_MS, POST_DONE_QUIET_MS


def _done_inv():
    t = WorkflowTracker(DATA[INVOICE][0])
    for i, (target, typ) in enumerate([("INV-204 · Fern Workshop", "click"), ("Read latest reply", "click"),
                                       ("Schedule follow-up", "click"), ("Follow-up date", "select"),
                                       ("Save follow-up", "click")]):
        t.observe(ev(target, typ, t=1000 * i))
    assert t.state.phase is Phase.DONE
    return t


def test_after_done_focusing_a_field_settles_back_to_done():
    t = _done_inv()
    assert t.observe(ev("Follow-up date", "focus", t=10_000)).phase is Phase.ACTING  # might be revising
    assert t.settle(10_000 + POST_DONE_QUIET_MS - 1).phase is Phase.ACTING
    assert t.settle(10_000 + POST_DONE_QUIET_MS).phase is Phase.DONE
    assert t.state.case_id == "INV-204"


def test_after_done_closing_the_form_is_done_again():
    t = _done_inv()  # the save left "Schedule follow-up" open
    assert t.observe(ev("Schedule follow-up", t=10_000)).phase is Phase.DONE  # closes it
    assert t.observe(ev("Prepare reminder", t=11_000)).phase is Phase.ACTING  # opens the other form
    assert t.observe(ev("Prepare reminder", t=12_000)).phase is Phase.DONE  # and closes it


def test_after_done_editing_is_acting_until_a_longer_pause():
    t = _done_inv()
    t.observe(ev("Follow-up date", "focus", t=10_000))
    assert t.observe(ev("Follow-up date", "select", t=10_500, value="2026-12-16")).phase is Phase.ACTING
    assert t.settle(10_500 + POST_DONE_QUIET_MS).phase is Phase.ACTING  # editing is legitimately ACTING
    assert t.settle(10_500 + POST_DONE_EDITED_QUIET_MS).phase is Phase.DONE


def test_after_done_saving_again_is_done_immediately():
    t = _done_inv()
    t.observe(ev("Follow-up date", "select", t=10_000, value="2026-12-16"))
    assert t.observe(ev("Save follow-up", t=11_000)).phase is Phase.DONE
    assert t.settle(11_000 + POST_DONE_EDITED_QUIET_MS).phase is Phase.DONE


def test_settle_never_ends_a_first_attempt():
    t = WorkflowTracker(DATA[INVOICE][0])
    for target in ("INV-204 · Fern Workshop", "Read latest reply", "Schedule follow-up"):
        t.observe(ev(target))
    assert t.state.phase is Phase.ACTING
    assert t.settle(10 ** 9).phase is Phase.ACTING  # not done yet: no quiet period makes it done
