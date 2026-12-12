"""Shared shapes for Marble Personal: Marble watching the owner's own Chrome, learning their routines, offering help.

Three builders work against this file at once, so it changes only by agreement (chromium):
- capture (personal/capture.py): Chrome page actions -> PageEvent, grouped into Episode.
- learner (personal/routines.py): Episodes -> LearnedRoutine; a live Episode prefix -> Suggestion.
- shell (personal/app.py): the `marble` command, Marble Glass window, trust ladder, acting with undo.

Everything stays on this machine (~/.marble/personal/). Secret fields are never stored.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ValueClass = Literal["empty", "text", "number", "date", "email", "url", "choice", "secret"]
EventKind = Literal["navigate", "click", "input", "select", "submit", "key", "message"]
# "message" (additive): a chat message that ARRIVED in the open conversation after load (never history).
# target.role == "message", target.name = sender display name, value = the text, clipped; secret rules apply.


class Target(BaseModel):
    """The element a person acted on, described the way a person would recognise it again."""

    role: str = ""  # ARIA role or tag-derived role: button, link, textbox, combobox, checkbox, menuitem...
    name: str = ""  # accessible name / label / visible text, trimmed to 80 chars
    tag: str = ""
    selector: str = ""  # stable CSS selector (id, data-testid, aria-label, name; never nth-child chains if avoidable)
    href: str = ""  # links only, without query string


class PageEvent(BaseModel):
    ts: float  # unix seconds
    tab_id: str
    url: str  # without query string and fragment
    origin: str  # scheme://host
    title: str = ""
    kind: EventKind
    target: Target | None = None  # None for navigate
    value_class: ValueClass | None = None  # input/select only
    value: str | None = None  # input/select only; ALWAYS None when value_class == "secret" (passwords, card, OTP, IBAN)
    key: str | None = None  # kind == "key": e.g. "Enter", "Ctrl+S"
    opaque_navigation: bool = False  # route context was dropped with the URL fragment; never store the fragment


class Episode(BaseModel):
    """One stretch of work in one tab: split on a new origin or an idle gap (capture decides, default 90 s)."""

    id: str
    tab_id: str
    origin: str
    started: float
    ended: float
    events: list[PageEvent] = Field(default_factory=list)


class Step(BaseModel):
    """One action Marble could take for the person. `value` may be a template like "{{today}}" or a learned constant."""

    kind: Literal["navigate", "click", "input", "select", "submit", "key", "message"]
    target: Target | None = None
    value: str | None = None
    url: str | None = None  # navigate


class LearnedRoutine(BaseModel):
    """A routine learned from the person's own repeated episodes. rule_id keys the trust ladder."""

    rule_id: str  # stable: hash of origin + normalised trigger + steps
    origin: str
    title: str  # plain words, first person: "Label new GitHub issues 'triage' after you open them"
    trigger: list[Step]  # the prefix that, once seen live, means the rest is coming
    steps: list[Step]  # what usually follows; Marble offers to do these
    support: int  # how many episodes it was learned from (>= 2 to exist at all)
    evidence: list[str]  # episode ids
    risky: bool = False  # sends, pays, deletes, publishes, submits money or credentials: pinned at Offer forever


class Suggestion(BaseModel):
    routine: LearnedRoutine
    episode_id: str  # the live episode that matched the trigger
    confidence: float  # 0..1 from support and how exactly the live prefix matched
    question: str  # what the window asks: "Label #412 'triage' like the last 5?"
    steps: list[Step]  # concrete steps with templates filled in
