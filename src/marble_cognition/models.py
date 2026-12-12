"""Shared types. Every lane builds against these contracts; change them only via the orchestrator.

Pipeline:  UIEvent ──► Tracker ──► TrackerState ─┐
           CaseFacts ─────────────► Decider ──► Proposal ─┤
           Activity ──────────────────────────────────────┴─► Policy ──► Nudge ──► UI / executor
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal, Protocol

EventType = Literal["click", "type", "select", "observe", "focus", "blur"]

INVOICE = "invoice-follow-up"
PURCHASE = "purchase-routing"


@dataclass(frozen=True)
class UIEvent:
    """One thing the person did (or saw) in the app. Same shape as a rollout event, plus optional value."""

    t_ms: int  # monotonic ms; rollouts count from recording start, live events use epoch ms (only differences matter)
    type: EventType
    target: str  # accessible label of the control, e.g. "Read latest reply", "INV-118 · Alder Studio"
    x: int | None = None
    y: int | None = None
    value: str | None = None  # typed text / selected value when known
    node_id: str | None = None  # ground truth from rollouts; live events leave it None


class Phase(str, Enum):
    IDLE = "idle"  # no case open, or between cases
    IN_TASK = "in_task"  # on a linear, obvious segment of the workflow
    AT_DECISION = "at_decision"  # just finished a node whose next step depends on a condition (the branch)
    ACTING = "acting"  # the person has started carrying out a branch (form open, typing)
    DONE = "done"  # the case's terminal action was saved / receipt seen


@dataclass
class TrackerState:
    workflow_id: str
    phase: Phase = Phase.IDLE
    node_id: str | None = None  # last node the person completed or is in
    case_id: str | None = None
    chosen_branch: str | None = None  # node id of the branch the person entered (e.g. "c" or "d"), if any
    last_event_ms: int | None = None
    last_keystroke_ms: int | None = None
    history: list[str] = field(default_factory=list)  # node ids visited, in order, deduplicated runs


@dataclass(frozen=True)
class CaseFacts:
    """What is on screen for the current case. Invoice: name, reply, status. Purchase: item, total, budget,
    preferred, vendors=[{name,status}]. Only include facts the person could see (no hidden fields)."""

    workflow_id: str
    case_id: str
    fields: dict[str, Any]
    today: str = "2026-12-07"  # the desk's simulated date (ISO)


@dataclass(frozen=True)
class Action:
    kind: Literal["draft_reminder", "schedule_follow_up", "route", "open_case", "file_ticket"]
    params: dict[str, str]  # draft_reminder: body; schedule_follow_up: date (YYYY-MM-DD); route: queue; open_case: case_id; file_ticket: ticket fields (Lychee)
    label: str  # human-readable, e.g. "Schedule follow-up for Mon 14 Dec"


@dataclass(frozen=True)
class Proposal:
    action: Action | None  # None means abstain
    confidence: float  # 0..1, calibrated-ish; policy thresholds live in policy.py
    rationale: str  # one sentence the person can check: "Reply names a date (Fri 11 Dec) ..."
    evidence: tuple[str, ...] = ()  # quoted facts and/or demonstration ids that support it
    question: str | None = None  # focused question to ask when abstaining or unsure


class Mode(str, Enum):
    SILENT = "silent"  # say nothing
    HINT = "hint"  # passive ghost text; no focus steal, no sound
    OFFER = "offer"  # visible chip "Tab to <label>"; still never steals focus
    ASK = "ask"  # a focused question at a branch the agent can't settle alone


@dataclass(frozen=True)
class Activity:
    now_ms: int
    ms_since_keystroke: int | None  # None = no keystroke yet in this case
    ms_since_pointer: int | None
    focused_editable: bool  # caret in a textarea/input
    dismissals_this_case: int = 0
    dismissals_total: int = 0
    accepts_total: int = 0


@dataclass(frozen=True)
class Nudge:
    mode: Mode
    reason: str  # why we spoke or stayed quiet; shown on "?" and logged for evals
    proposal: Proposal | None = None


class Tracker(Protocol):
    def reset(self, case_id: str | None = None) -> None: ...  # surfaces without a case-open click (purchase desk) call this on load
    def observe(self, event: UIEvent) -> TrackerState: ...
    @property
    def state(self) -> TrackerState: ...


class Decider(Protocol):
    def propose(self, facts: CaseFacts, state: TrackerState) -> Proposal: ...


class Policy(Protocol):
    def decide(self, state: TrackerState, activity: Activity, proposal: Proposal | None) -> Nudge: ...
