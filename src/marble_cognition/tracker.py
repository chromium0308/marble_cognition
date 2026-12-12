"""Workflow tracker: turns a stream of UI events into "where is the person in the workflow".

Events are mapped to workflow nodes from their ``target`` label and ``type`` only. ``event.node_id`` is ground
truth from the rollouts and is never read here, so the tracker works the same on live events.

What each label means (node, case-open button, terminal action, form) is learned from the workflow's rollouts in
``learn/labels.py``; there is no per-workflow table here. An unknown click leaves the person on the current node.
"""
from __future__ import annotations

from dataclasses import replace

from . import gaps
from .learn.labels import LabelMap, labels_for, learn, norm
from .models import Activity, Phase, TrackerState, UIEvent
from .traces import Workflow

# The one label that isn't learned: a desk-wide reset button, which no demonstration presses. It can only clear state.
DESK_RESET_LABELS = frozenset({"reset practice desk"})


def case_id_for(workflow_id: str, event: UIEvent) -> str | None:
    """Case id if this event opens a case (e.g. a queue button "INV-999 · Birch Ltd"), else None."""
    labels = labels_for(workflow_id)
    return None if labels is None else labels.case_id(event)


def is_desk_reset(workflow_id: str, event: UIEvent) -> bool:
    """True if this event clears the whole desk (e.g. "Reset practice desk")."""
    return labels_for(workflow_id) is not None and event.type == "click" and norm(event.target) in DESK_RESET_LABELS


def node_for(workflow_id: str, event: UIEvent) -> str | None:
    """Workflow node this event belongs to, from its target label and type only. None if unknown."""
    labels = labels_for(workflow_id)
    return None if labels is None else labels.node_for(event)


def is_terminal(workflow_id: str, event: UIEvent) -> bool:
    """True if this event is the case's terminal action (saved / routed / receipt seen)."""
    labels = labels_for(workflow_id)
    return labels is not None and labels.is_terminal(event)


# After a case is DONE, touching its form again (focusing a field, opening a <details>) is ACTING only while it lasts.
# It settles back to DONE when the form closes, or after this long with no further events (see WorkflowTracker.settle).
POST_DONE_QUIET_MS = 4000  # looked, didn't edit
POST_DONE_EDITED_QUIET_MS = 12000  # edited the saved work but left it unsaved: a longer pause before we call it done


class WorkflowTracker:
    """Implements the ``Tracker`` protocol for one workflow.

    Revisiting a finished case: once DONE, an event on a branch's form (focus, open the form, type) makes the phase
    ACTING again, because the person may be revising what they saved. That is temporary: closing the form (its toggle
    clicked again, tracked per form; a save leaves its form open) or ``settle(now_ms)`` after a quiet period returns
    the case to DONE, so the next-case offer can come back. Saving again is a terminal event as usual.
    """

    def __init__(self, workflow: Workflow, labels: LabelMap | None = None) -> None:
        self.workflow = workflow
        # Learned from this workflow's rollouts on disk; a workflow with none still knows its own node labels.
        self.labels = labels or labels_for(workflow.id) or learn(workflow, [])
        self._decision = workflow.decision_nodes()
        self._branches = {n for d in self._decision for n in workflow.successors(d)}
        self._entry = workflow.entry()
        self._state = TrackerState(workflow_id=workflow.id)
        self._decided = False  # a decision node has been completed in the current case
        self._open_forms: set[str] = set()  # toggles (normalised) whose form is open, as far as events tell
        self._revisit: bool = False  # ACTING on a case that was already DONE
        self._revisit_edited: bool = False
        self._paused_from: Phase | None = None  # the phase to go back to when the person returns (see ``away``)

    @property
    def state(self) -> TrackerState:
        return self._state

    def reset(self, case_id: str | None = None) -> None:
        self._state = TrackerState(workflow_id=self.workflow.id, case_id=case_id)
        self._decided = False
        self._open_forms = set()  # opening a case (or resetting the desk) closes its forms
        self._revisit = self._revisit_edited = False
        self._paused_from = None

    # --- walk-off (docs/LEARN_THE_RULE.md 5.8 section 6): the tracker owns PAUSED ---------------------------------------
    def away(self, activity: Activity, hidden: bool, timing: gaps.Timing, active_since_ms: int | None = None) -> str | None:
        """Mark the case PAUSED if the person has walked off (mid-case, and the tab is hidden or they were idle longer
        than their ``walked_off_ms``; never while typing). Returns why, or None. The phase change is all it does: planning
        and the review card live in gaps.py / profile/resume.py."""
        reason = gaps.walked_off(self._state, activity, hidden, timing, active_since_ms)
        if reason is not None:
            self._paused_from = self._state.phase
            self._state.phase = Phase.PAUSED
        return reason

    def resume(self) -> None:
        """They are back (or the review is settled): return to where they were. A no-op unless PAUSED."""
        if self._state.phase is Phase.PAUSED:
            self._state.phase = self._paused_from or Phase.IN_TASK
        self._paused_from = None

    def settle(self, now_ms: int) -> TrackerState:
        """Return a revisited finished case to DONE after a quiet period. Call on every tick (live clock, same epoch
        as event t_ms). A no-op unless the case was DONE and the person only touched its form again."""
        s = self._state
        if self._revisit and s.phase is Phase.ACTING and s.last_event_ms is not None:
            quiet = POST_DONE_EDITED_QUIET_MS if self._revisit_edited else POST_DONE_QUIET_MS
            if now_ms - s.last_event_ms >= quiet:
                self._end_revisit()
        return self._snapshot()

    def _end_revisit(self) -> None:
        self._state.phase = Phase.DONE
        self._revisit = self._revisit_edited = False

    def _track_forms(self, key: str, event: UIEvent, terminal: bool) -> bool:
        """Update which forms are open. True if this event closed a form."""
        labels = self.labels
        if key in labels.toggles and event.type == "click":
            if key in self._open_forms:
                self._open_forms.discard(key)
                return True
            self._open_forms.add(key)
        elif key in labels.form_of and (terminal or event.type in ("focus", "type", "select")):
            self._open_forms.add(labels.form_of[key])  # a field or save button in use: its form is open
        return False

    def observe(self, event: UIEvent) -> TrackerState:
        self.resume()  # any event from the person means they are back
        node = self.labels.node_for(event)
        case_id = self.labels.case_id(event)

        if event.type == "click" and norm(event.target) in DESK_RESET_LABELS:
            self.reset()
        elif case_id is not None:
            self.reset(case_id)
        elif node == self._entry and self._state.phase is Phase.DONE:
            # Starting the workflow again after finishing (purchase desk has no case-open click). Without a
            # case-open event this is the same case continuing, so keep its id; a new case arrives via reset(id).
            self.reset(self._state.case_id)

        s = self._state
        s.last_event_ms = event.t_ms
        if event.type in ("type", "select"):
            s.last_keystroke_ms = event.t_ms

        terminal = self.labels.is_terminal(event)
        closed = self._track_forms(norm(event.target), event, terminal)

        if node is None:
            return self._snapshot()

        s.node_id = node
        if not s.history or s.history[-1] != node:
            s.history.append(node)

        revisiting = s.phase is Phase.DONE or self._revisit
        if terminal:
            if node in self._branches:
                s.chosen_branch = node
            s.phase = Phase.DONE
            self._revisit = self._revisit_edited = False
        elif revisiting and node in self._branches:
            if event.type in ("type", "select"):
                self._revisit_edited = True
            if closed and not self._open_forms:
                self._end_revisit()  # they closed the form again: still done
            elif event.type in ("click", "focus", "type", "select"):
                s.chosen_branch = node
                s.phase = Phase.ACTING
                self._revisit = True
        elif node in self._decision:
            self._decided = True
            s.phase = Phase.AT_DECISION
        elif node in self._branches:
            if event.type == "observe":
                # Seeing the branch (e.g. "Operator confirms route") is still deciding, not choosing.
                if s.phase is not Phase.ACTING:
                    s.phase = Phase.AT_DECISION
            else:
                s.chosen_branch = node
                s.phase = Phase.ACTING
        elif s.phase is Phase.DONE:
            pass
        elif s.chosen_branch is not None and s.phase is Phase.ACTING:
            pass  # glancing back at an earlier step while carrying out a branch
        elif self._decided:
            # Revisiting an earlier linear step (e.g. Check budget after Inspect vendors) is still deciding.
            s.phase = Phase.AT_DECISION
        else:
            s.phase = Phase.IN_TASK
        return self._snapshot()

    def _snapshot(self) -> TrackerState:
        return replace(self._state, history=list(self._state.history))
