"""Fill in the gaps, lite (docs/LEARN_THE_RULE.md 5.8 section 6, issue #57): the "while you were away" review card.

Pure and deterministic: no I/O, no clock. The runtime feeds it facts and a proposal and renders the card it returns.

Product invariants this module is built around:
- The card only proposes. Nothing here touches the desk; a write happens only when the person presses Merge.
- Guardrails can only turn a plan into a draft (a question). They never choose an action.
- A gap (the decider abstains, the facts aren't on screen, confidence is low, a guardrail hit) gives a draft card
  with the open question, never a guess.

Timing seam: ``timing_for(user_id)`` is the one place that says how long "away" is. Today it returns the defaults below.
When E2 (per-person rhythm, issue #56) lands a stable API, only this function changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

from .models import Action, Activity, CaseFacts, Phase, Proposal, TrackerState

# The brief (5.8 section 4) calls this ``walked_off_ms``: a mid-case pause this long means the person has left.
# Issue #57 names the knob but no number; 30 s matches E2's no-samples default (profile/rhythm.WALKED_OFF_DEFAULT_MS).
DEFAULT_WALKED_OFF_MS = 30_000
DEFAULT_TYPING_QUIET_MS = 2500  # same as policy.TYPING_QUIET_MS: a keystroke this recent is never "away"
READY_CONFIDENCE = 0.8  # same bar as policy.OFFER_CONFIDENCE: below it the plan is a draft with a question


@dataclass(frozen=True)
class Timing:
    walked_off_ms: int = DEFAULT_WALKED_OFF_MS
    typing_quiet_ms: int = DEFAULT_TYPING_QUIET_MS


def timing_from(thresholds) -> Timing:
    """Timing from E2's ``rhythm.Thresholds`` (what ``UserProfile.thresholds()`` returns). Duck-typed, no import."""
    return Timing(walked_off_ms=thresholds.walked_off_ms, typing_quiet_ms=thresholds.typing_quiet_ms)


def timing_for(user_id: str = "default", store=None) -> Timing:
    """Timing for a stored person: E2's per-person thresholds (``ProfileStore(...).load(user_id).thresholds()``),
    else the defaults above for an unknown person. The browser runtime reads its live profile directly
    (``timing_from(profile.thresholds())``); this is the same lookup by id, for callers without a profile in hand."""
    from .profile.store import ProfileStore

    try:
        return timing_from((store or ProfileStore()).load(user_id).thresholds())
    except (KeyError, ValueError, OSError):  # unknown person (ProfileNotFound) / bad id / bad file
        return Timing()


# --- walk-off detection ------------------------------------------------------------------------------------------------
def walked_off(state: TrackerState, activity: Activity, hidden: bool, timing: Timing,
               active_since_ms: int | None = None) -> str | None:
    """Why the person counts as away (a short phrase), or None.

    Away = mid-case (IN_TASK or AT_DECISION) and either the tab is hidden or they have been idle longer than
    ``timing.walked_off_ms``. Never while they are typing or a field has focus. ``active_since_ms`` is when they last
    came back: idle time counts from then, so coming back from a hidden tab does not re-trigger an idle pause.
    """
    if state.phase not in (Phase.IN_TASK, Phase.AT_DECISION) or state.case_id is None:
        return None
    if activity.focused_editable:
        return None
    k = activity.ms_since_keystroke
    if k is not None and k < timing.typing_quiet_ms:
        return None
    if hidden:
        return "you switched away"
    seen = [v for v in (activity.ms_since_keystroke, activity.ms_since_pointer) if v is not None]
    if active_since_ms is not None:
        seen.append(max(0, activity.now_ms - active_since_ms))
    if seen and min(seen) >= timing.walked_off_ms:
        return f"you were idle for {min(seen) / 1000:.0f} s"
    return None


# --- the card --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Step:
    label: str
    rule_id: str | None
    confidence: float | None
    rationale: str
    habit: str | None = None  # the person's habit that filled a value in this step (profile/habits.py)


@dataclass(frozen=True)
class FieldDiff:
    field: str
    before: str
    after: str


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class ReviewCard:
    case_id: str
    kind: Literal["ready", "draft"]
    steps: tuple[Step, ...]
    diff: tuple[FieldDiff, ...]
    checks: tuple[Check, ...]
    question: str | None  # the open question on a draft card
    proposal: Proposal
    away: str = ""  # why we think they were away, for the "?" reason
    receipt: str = ""  # what the hidden branch's own desk showed after the planned write (profile/resume.py); "" = no branch

    @property
    def action(self) -> Action | None:
        return self.proposal.action if self.kind == "ready" else None

    @property
    def buttons(self) -> tuple[str, ...]:
        # A draft has nothing to merge or fill in: the person decides the open question themselves.
        return ("merge", "checkout", "close") if self.kind == "ready" else ("close",)

    def view(self) -> dict:
        """Plain data for the overlay (JSON-able)."""
        def meta(s: Step) -> str:
            parts = []
            if s.rule_id:
                parts.append(f"rule {s.rule_id}")
            if s.confidence is not None:
                parts.append(f"{round(s.confidence * 100)}% sure")
            if s.habit:
                parts.append(s.habit)
            return " · ".join(parts)

        return {
            "case": self.case_id,
            "kind": self.kind,
            "title": (f"While you were away: plan for {self.case_id}" if self.kind == "ready"
                      else f"While you were away: draft for {self.case_id}, needs you"),
            "steps": [{"label": s.label, "meta": meta(s), "why": s.rationale} for s in self.steps],
            "diff": [{"field": d.field, "before": d.before, "after": d.after} for d in self.diff],
            "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in self.checks],
            "question": self.question or "",
            "receipt": self.receipt,
            "buttons": list(self.buttons),
        }


def _diff_for(action: Action, before: dict[str, str]) -> tuple[FieldDiff, ...]:
    def b(key: str, empty: str = "(empty)") -> str:
        return " ".join((before.get(key) or "").split()) or empty

    p = action.params
    if action.kind == "draft_reminder":
        return (FieldDiff("Reminder draft", b("body"), p.get("body", "")),)
    if action.kind == "schedule_follow_up":
        return (FieldDiff("Follow-up date", b("date"), p.get("date", "")),)
    if action.kind == "route":
        return (FieldDiff("Routed to", b("receipt", "Not routed"), p.get("queue", "")),)
    return ()


Guardrail = Callable[[CaseFacts, Action], "str | None"]  # a reason the action must become a question, else None


def plan_gap(facts: CaseFacts, proposal: Proposal | None, before: dict[str, str] | None = None, *,
             min_confidence: float = READY_CONFIDENCE, guardrail: Guardrail | None = None, away: str = "") -> ReviewCard:
    """The review card for the rest of this case. Reads nothing from the desk and writes nothing to it.

    ``proposal`` is the current decider's answer for the facts on screen; ``before`` maps field name -> what the desk
    shows now (body, date, receipt). Ready only if the decider has an action, is sure enough, and no guardrail objects.
    """
    before = before or {}
    if proposal is None:
        proposal = Proposal(None, 0.0, "no suggestion yet")
    action = proposal.action
    pct = f"{round(proposal.confidence * 100)}%"
    question = None
    block = ""
    guarded = False
    if action is None:
        block = "the decider has no action for this case"
        question = proposal.question or proposal.rationale.strip() or "What should happen next on this case?"
    elif proposal.confidence < min_confidence:
        block = f"only {pct} sure (need {round(min_confidence * 100)}%)"
        question = proposal.question or f"Is '{action.label}' right for {facts.case_id}?"
    elif guardrail is not None and (why := guardrail(facts, action)):
        block, guarded = why, True
        question = f"{why} Which way should {facts.case_id} go?"
    checks = (
        Check("Guardrails", not guarded, block if guarded else "none hit"),
        Check("Confidence", not block or guarded, pct if not block or guarded else f"{pct}, {block}"),
        Check("Desk", True, "untouched until you merge"),
    )
    if block:
        return ReviewCard(facts.case_id, "draft", (), (), checks, question, proposal, away)
    steps = (
        Step(action.label, proposal.rule_id, proposal.confidence, proposal.rationale),
        Step("Verify the result on screen", None, None, "after Merge, the desk's own receipt is read back"),
    )
    return ReviewCard(facts.case_id, "ready", steps, _diff_for(action, before), checks, None, proposal, away)
