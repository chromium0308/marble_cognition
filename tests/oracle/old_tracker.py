"""ORACLE ONLY (gate G-conv-4): tracker.py with its hand-written `_LABELS`, as of 109d8d3. Never imported by src.

Workflow tracker: turns a stream of UI events into "where is the person in the workflow".

Events are mapped to workflow nodes from their ``target`` label and ``type`` only. ``event.node_id`` is ground
truth from the rollouts and is never read here, so the tracker works the same on live events.

The label table is kept in one place (``_LABELS``). It is data-driven where it can be: every node's own label
from ``workflow.json`` maps to that node, and a small alias table adds the button texts the desks actually show.
Case-opening buttons are matched by pattern (``INV-118 · Alder Studio``) so unseen cases work too.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from marble_cognition.models import INVOICE, PURCHASE, Phase, TrackerState, UIEvent
from marble_cognition.traces import Workflow

# Separators the desks put between a case id and its name ("INV-118 · Alder Studio").
_CASE_SEP = r"\s*[·•|:—–-]\s*"


@dataclass(frozen=True)
class _LabelTable:
    aliases: dict[str, str]  # normalised target -> node id
    terminal: frozenset[str]  # normalised targets whose click/observe ends the case
    case_pattern: re.Pattern[str] | None  # group 1 = case id; a match opens a new case
    case_node: str | None  # node a case-open event lands on (None: opening a case is not a workflow node)
    reset_labels: frozenset[str] = frozenset()  # normalised targets that clear the desk (full reset, no case)
    toggles: frozenset[str] = frozenset()  # normalised targets that open/close a branch's form (<details> summary)
    form_of: dict[str, str] | None = None  # normalised target inside a form (field, save button) -> its toggle


_LABELS: dict[str, _LabelTable] = {
    INVOICE: _LabelTable(
        aliases={
            "read latest reply": "b",
            "prepare reminder": "c",
            "reminder draft": "c",
            "save draft": "c",
            "schedule follow-up": "d",
            "follow-up date": "d",
            "save follow-up": "d",
        },
        terminal=frozenset({"save draft", "save follow-up"}),
        case_pattern=re.compile(rf"^(INV-\d+){_CASE_SEP}\S.*$", re.IGNORECASE),
        case_node="a",
        reset_labels=frozenset({"reset practice desk"}),
        toggles=frozenset({"prepare reminder", "schedule follow-up"}),
        form_of={"reminder draft": "prepare reminder", "save draft": "prepare reminder",
                 "follow-up date": "schedule follow-up", "save follow-up": "schedule follow-up"},
    ),
    PURCHASE: _LabelTable(
        aliases={
            "check budget": "budget",
            "inspect vendors": "vendor",
            "purchasing": "route",
            "vendor review": "route",
            "budget review": "route",
            "operator confirms route": "route",
            "read receipt": "verify",
        },
        terminal=frozenset({"purchasing", "vendor review", "budget review", "read receipt"}),
        case_pattern=re.compile(rf"^(P-\d+){_CASE_SEP}\S.*$", re.IGNORECASE),
        case_node=None,
    ),
}

# Node labels from the workflow maps, registered on first use of a Workflow (data-driven half of the table).
_NODE_LABELS: dict[str, dict[str, str]] = {}


def _norm(label: str) -> str:
    return " ".join(label.split()).casefold()


def register_workflow(workflow: Workflow) -> None:
    """Let each node's own label (from workflow.json) map to that node, alongside the alias table."""
    _NODE_LABELS[workflow.id] = {_norm(label): node for node, label in workflow.nodes.items()}


def case_id_for(workflow_id: str, event: UIEvent) -> str | None:
    """Case id if this event opens a case (e.g. a queue button "INV-999 · Birch Ltd"), else None."""
    table = _LABELS.get(workflow_id)
    if table is None or table.case_pattern is None or event.type not in ("click", "select"):
        return None
    m = table.case_pattern.match(" ".join(event.target.split()))
    return m.group(1).upper() if m else None


def is_desk_reset(workflow_id: str, event: UIEvent) -> bool:
    """True if this event clears the whole desk (e.g. "Reset practice desk")."""
    table = _LABELS.get(workflow_id)
    return table is not None and event.type == "click" and _norm(event.target) in table.reset_labels


def node_for(workflow_id: str, event: UIEvent) -> str | None:
    """Workflow node this event belongs to, from its target label and type only. None if unknown."""
    table = _LABELS.get(workflow_id)
    if table is None:
        return None
    if case_id_for(workflow_id, event) is not None:
        return table.case_node
    key = _norm(event.target)
    if key in table.aliases:
        return table.aliases[key]
    return _NODE_LABELS.get(workflow_id, {}).get(key)


def is_terminal(workflow_id: str, event: UIEvent) -> bool:
    """True if this event is the case's terminal action (saved / routed / receipt seen)."""
    table = _LABELS.get(workflow_id)
    return table is not None and _norm(event.target) in table.terminal and event.type in ("click", "observe")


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

    def __init__(self, workflow: Workflow) -> None:
        self.workflow = workflow
        register_workflow(workflow)
        self._decision = workflow.decision_nodes()
        self._branches = {n for d in self._decision for n in workflow.successors(d)}
        self._entry = workflow.entry()
        self._state = TrackerState(workflow_id=workflow.id)
        self._decided = False  # a decision node has been completed in the current case
        self._open_forms: set[str] = set()  # toggles (normalised) whose form is open, as far as events tell
        self._revisit: bool = False  # ACTING on a case that was already DONE
        self._revisit_edited: bool = False

    @property
    def state(self) -> TrackerState:
        return self._state

    def reset(self, case_id: str | None = None) -> None:
        self._state = TrackerState(workflow_id=self.workflow.id, case_id=case_id)
        self._decided = False
        self._open_forms = set()  # opening a case (or resetting the desk) closes its forms
        self._revisit = self._revisit_edited = False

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
        table = _LABELS[self.workflow.id]
        if key in table.toggles and event.type == "click":
            if key in self._open_forms:
                self._open_forms.discard(key)
                return True
            self._open_forms.add(key)
        elif table.form_of and key in table.form_of and (terminal or event.type in ("focus", "type", "select")):
            self._open_forms.add(table.form_of[key])  # a field or save button in use: its form is open
        return False

    def observe(self, event: UIEvent) -> TrackerState:
        wid = self.workflow.id
        node = node_for(wid, event)
        case_id = case_id_for(wid, event)

        if is_desk_reset(wid, event):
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

        terminal = is_terminal(wid, event)
        closed = self._track_forms(_norm(event.target), event, terminal) if wid in _LABELS else False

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
