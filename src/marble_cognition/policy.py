"""Interruption policy: decides *when* the agent speaks. Pure and deterministic: no I/O, no clock.

Implements the policy v1 table in docs/DESIGN.md. Rows are checked top to bottom; the first match wins.

    1. Hard quiet (no exceptions): phase ACTING, caret in an editable field, or a keystroke < TYPING_QUIET_MS ago.
    2. Dismissed >= MAX_DISMISSALS_PER_CASE times this case          -> SILENT for the rest of the case.
    3. IDLE / DONE: OFFER the next case only if a proposal with an action is given, the person has paused
       >= IDLE_BEFORE_OFFER_MS and confidence >= the effective offer threshold. Otherwise SILENT.
    4. IN_TASK: SILENT. Exception: HINT (passive ghost text) when a proposal has an action, confidence
       >= HINT_CONFIDENCE and the person has been idle >= HINT_IDLE_MS (they seem stuck on an obvious step).
    5. AT_DECISION: SILENT until idle >= IDLE_BEFORE_OFFER_MS. Then OFFER if the proposal has an action and
       confidence >= effective threshold; ASK if it abstains or is below threshold. No proposal yet -> SILENT.
    With a TrustSource (trust.TrustLedger) row 5 also consults the rule's rung for this person: Ask -> ASK even when
    confident; Offer -> OFFER; Do -> ACT if confidence >= ACT_CONFIDENCE and the rule isn't pinned / never-auto,
    else OFFER. Without one it is exactly policy v1. Rows 1-2 come first, so ACT never fires while someone works.
    A "waiting" abstain (Proposal.waiting, no action) -> SILENT in any phase (after rows 1-2): the facts aren't
    revealed yet and the next obvious click shows them, so a question would be noise.
    PAUSED (the person left mid-case) -> SILENT on the real desk; fill-in-the-gaps works on a hidden branch (L9).

Trust adaptation: the effective offer threshold is
    offer_confidence + TRUST_MAX_BUMP * dismissals_total / (dismissals_total + accepts_total + TRUST_PRIOR)
TRUST_PRIOR acts as pseudo-accepts, so one early dismissal nudges the bar up a little (+0.05) rather than all the way;
the bump approaches TRUST_MAX_BUMP (+0.15) only as dismissals dominate. Accepts earn trust back. Proposals that miss the
raised bar at a decision point turn into ASK (a question is cheaper to ignore than a wrong action).

"Idle" is the time since the most recent input (keyboard or pointer). If neither has happened yet, we fall back to
now_ms - state.last_event_ms, and if that is unknown too the person counts as idle.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from .models import Activity, Mode, Nudge, Phase, Proposal, TrackerState
from .trust import ASK as RUNG_ASK, DO as RUNG_DO, Standing, rule_key

TYPING_QUIET_MS = 2500  # a keystroke this recent means they are mid-thought: stay quiet
IDLE_BEFORE_OFFER_MS = 1000  # natural pause before an offer/ask may appear
OFFER_CONFIDENCE = 0.8  # base confidence for an OFFER (before trust adaptation)
MAX_DISMISSALS_PER_CASE = 2  # after this many Esc presses, silent for the rest of the case
HINT_CONFIDENCE = 0.9  # mid-task hints need a very confident proposal...
HINT_IDLE_MS = 4000  # ...and a long pause (the person looks stuck)
TRUST_MAX_BUMP = 0.15  # most the offer threshold can rise from dismissals
TRUST_PRIOR = 2  # pseudo-accepts that smooth the dismissal rate early on
ACT_CONFIDENCE = 0.9  # a rule at the Do rung still needs this much confidence to act on its own

DEFAULT_QUESTION = "Which way should this case go?"


@dataclass(frozen=True)
class PolicyConfig:
    typing_quiet_ms: int = TYPING_QUIET_MS
    idle_before_offer_ms: int = IDLE_BEFORE_OFFER_MS
    offer_confidence: float = OFFER_CONFIDENCE
    max_dismissals_per_case: int = MAX_DISMISSALS_PER_CASE
    hint_confidence: float = HINT_CONFIDENCE
    hint_idle_ms: int = HINT_IDLE_MS
    trust_max_bump: float = TRUST_MAX_BUMP
    trust_prior: int = TRUST_PRIOR
    act_confidence: float = ACT_CONFIDENCE


class TrustSource(Protocol):
    """Where the per-person, per-rule rung comes from (trust.TrustLedger). Read-only here: the policy stays pure."""

    promote_streak: int

    def standing(self, user_id: str, key: str) -> Standing: ...


def _secs(ms: int) -> str:
    return f"{ms / 1000:.1f} s"


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def is_waiting(proposal: Proposal | None) -> bool:
    """An abstain that means "the facts aren't on screen yet" (decider.waiting_proposal), not "I'm unsure".
    Reads the explicit flag, so learned-rule or LLM text that happens to start with "Waiting:" can't trigger it."""
    return proposal is not None and proposal.waiting and proposal.action is None and not proposal.question


def _silent(reason: str) -> Nudge:
    return Nudge(mode=Mode.SILENT, reason=reason, proposal=None)


class QuietPolicy:
    """Policy protocol implementation. See module docstring for the decision table."""

    def __init__(self, config: PolicyConfig | None = None, trust: TrustSource | None = None) -> None:
        self.config = config or PolicyConfig()
        self.trust = trust  # None = policy v1 (no ladder): every confident proposal is an OFFER

    # --- helpers -------------------------------------------------------------------------------------------------
    def effective_offer_confidence(self, activity: Activity) -> float:
        c = self.config
        d, a = max(activity.dismissals_total, 0), max(activity.accepts_total, 0)
        rate = d / (d + a + c.trust_prior) if (d + a + c.trust_prior) > 0 else 0.0
        return c.offer_confidence + c.trust_max_bump * rate

    @staticmethod
    def idle_ms(state: TrackerState, activity: Activity) -> int | None:
        """Ms since the last keyboard/pointer input. None = no input seen at all (treated as idle)."""
        seen = [v for v in (activity.ms_since_keystroke, activity.ms_since_pointer) if v is not None]
        if seen:
            return max(0, min(seen))
        if state.last_event_ms is not None:
            return max(0, activity.now_ms - state.last_event_ms)
        return None

    def _ladder(self, state: TrackerState, activity: Activity, proposal: Proposal, lead: str) -> Nudge | None:
        """Trust ladder (5.7) for a confident proposal at a decision point: rung 0 asks, rung 2 acts, rung 1 (and
        everything the ladder can't vouch for) falls through to the plain offer. Only ever called after the hard-quiet
        and dismissal rows, so ACT can never fire while someone is typing, in a field, or mid-action."""
        key = rule_key(proposal, state.workflow_id) if self.trust is not None else None
        if key is None:
            return None
        s = self.trust.standing(activity.user_id, key)
        label = proposal.action.label
        if s.rung == RUNG_ASK:
            q = f"Should I {label[:1].lower()}{label[1:]}? Say yes, or tell me what to do instead."
            return Nudge(
                Mode.ASK,
                f"Asking: {lead}{_pct(proposal.confidence)} sure, but this rule hasn't earned trust yet "
                f"({s.rung_name}, {s.progress(self.trust.promote_streak)})",
                replace(proposal, question=q),
            )
        if s.rung >= RUNG_DO and not s.never_auto and not s.pinned and proposal.confidence >= self.config.act_confidence:
            return Nudge(Mode.ACT, f"Doing: {label} ({s.describe()}), Undo for 5 s", proposal)
        return None

    # --- the decision --------------------------------------------------------------------------------------------
    def decide(self, state: TrackerState, activity: Activity, proposal: Proposal | None) -> Nudge:
        c = self.config

        # 1. Hard invariant: never interrupt someone who is doing something.
        if state.phase == Phase.ACTING:
            return _silent("Quiet: you're in the middle of carrying out this step")
        if activity.focused_editable:
            return _silent("Quiet: your cursor is in a text field")
        k = activity.ms_since_keystroke
        if k is not None and k < c.typing_quiet_ms:
            return _silent(f"Quiet: you typed {_secs(max(k, 0))} ago")

        # 2. Respect the "no".
        if activity.dismissals_this_case >= c.max_dismissals_per_case:
            return _silent(
                f"Quiet: you dismissed {activity.dismissals_this_case} suggestions on this case, so I'll stay out of it"
            )

        # 2b. Facts not revealed yet (any phase): the next obvious click shows them, so say why we wait, nothing more.
        if is_waiting(proposal):
            return _silent(proposal.rationale.strip())

        # 2c. Left mid-case: nothing on the real desk (fill in the gaps, if any, happens on a hidden branch).
        if state.phase == Phase.PAUSED:
            return _silent("Quiet: you stepped away mid-case, so I'm leaving the desk as you left it")

        idle = self.idle_ms(state, activity)
        idle_txt = "no activity yet" if idle is None else f"you paused {_secs(idle)}"
        threshold = self.effective_offer_confidence(activity)
        raised = threshold > c.offer_confidence + 1e-9

        # 3. Between cases: help before a task is welcome.
        if state.phase in (Phase.IDLE, Phase.DONE):
            where = ("case done" if state.phase == Phase.DONE
                     else "no case open" if state.case_id is None else f"{state.case_id} is open")
            if proposal is None or proposal.action is None:
                return _silent(f"Quiet: {where}, nothing to suggest")
            if idle is not None and idle < c.idle_before_offer_ms:
                return _silent(f"Waiting: you moved {_secs(idle)} ago")
            if proposal.confidence < threshold:
                return _silent(
                    f"Quiet: next step is only {_pct(proposal.confidence)} sure (need {_pct(threshold)})"
                )
            return Nudge(
                Mode.OFFER,
                f"Offering: {where}, {proposal.action.label} ({_pct(proposal.confidence)} sure)",
                proposal,
            )

        # 4. Mid linear segment: the next click is obvious, don't narrate it.
        if state.phase == Phase.IN_TASK:
            if (
                proposal is not None
                and proposal.action is not None
                and proposal.confidence >= c.hint_confidence
                and idle is not None
                and idle >= c.hint_idle_ms
            ):
                return Nudge(
                    Mode.HINT,
                    f"Hint: you paused {_secs(idle)}, next is {proposal.action.label} ({_pct(proposal.confidence)} sure)",
                    proposal,
                )
            return _silent("Quiet: you're on an obvious step and don't need help")

        # 5. At a branch: wait for a natural pause, then offer or ask.
        if state.phase == Phase.AT_DECISION:
            if idle is not None and idle < c.idle_before_offer_ms:
                return _silent(f"Waiting: you moved {_secs(idle)} ago, holding off until you pause")
            if proposal is None:
                return _silent("Quiet: at a decision point, still working out a suggestion")
            asked = proposal if proposal.question else replace(proposal, question=DEFAULT_QUESTION)
            if proposal.action is None:
                why = proposal.rationale.strip().rstrip(".") or "no rule covers this case"
                return Nudge(Mode.ASK, f"Asking: {why}", asked)
            if proposal.confidence < threshold:
                bar = f"need {_pct(threshold)}" + (" after recent dismissals" if raised else "")
                return Nudge(
                    Mode.ASK,
                    f"Asking: only {_pct(proposal.confidence)} sure about {proposal.action.label} ({bar})",
                    asked,
                )
            why = proposal.rationale.strip().rstrip(".")
            lead = f"{why}, " if why else ""
            ladder = self._ladder(state, activity, proposal, lead)
            if ladder is not None:
                return ladder
            return Nudge(
                Mode.OFFER,
                f"Offering: {lead}{_pct(proposal.confidence)} sure ({idle_txt})",
                proposal,
            )

        return _silent(f"Quiet: unknown phase {state.phase!r}")  # defensive; all Phase values are handled above
