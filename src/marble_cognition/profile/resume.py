"""Fill in the gaps, the branch (docs/LEARN_THE_RULE.md 5.8 section 6): carry on a walked-off case on a hidden copy.

    main    the real desk the person sees, exactly as they left it. Nothing in this module ever touches it.
    branch  a page on the same desk in a separate headless helper browser (no overlay, never shown, never in the person's window), rebuilt to where the person left off
    commit  each planned step done on the branch, with the rule and the habit behind it
    gap     no rule, an abstain, an unrevealed fact, low confidence, a guardrail, or a plan that did not work on the
            branch: work stops and the card is a draft with the open question

``build_branch`` returns the ReviewCard (the "pull request"). The branch page stays open until the person decides, so
its receipt is on screen as proof the plan works; ``Branch.close`` drops it. Writing to the real desk is the runtime's
job and only happens on Merge (or Check out, which stops before Save).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from .. import gaps
from ..models import CaseFacts, Proposal, UIEvent
from ..browser.desks import Desk, facts_from_dom, read_page
from ..browser.executor import execute, fill
from .habits import Habit, habit_note

_RESET = "reset practice desk"


@dataclass(frozen=True)
class Commit:
    label: str
    rule_id: str | None
    habit: str | None
    ok: bool
    detail: str  # what the branch's own desk showed


@dataclass
class Branch:
    """The hidden page and what was done on it."""

    page: object | None = None
    commits: list[Commit] = field(default_factory=list)
    replayed: list[str] = field(default_factory=list)  # the person's clicks that were redone on the branch
    skipped: list[str] = field(default_factory=list)  # ones that could not be (a different desk state)
    receipt: str = ""

    def close(self) -> None:
        page, self.page = self.page, None
        if page is not None:
            try:
                page.context.close()  # its own context: closes the page too
            except Exception:
                pass


def steps_so_far(events: list[UIEvent], case_id: str) -> list[UIEvent]:
    """The person's clicks on this case, in order: from the click that opened it (or the last desk reset)."""
    start = 0
    for i, e in enumerate(events):
        label = " ".join(e.target.split())
        if e.type == "click" and (label.casefold() == _RESET or label.startswith(f"{case_id} ·")):
            start = i
    return [e for e in events[start:] if e.type == "click" and " ".join(e.target.split()).casefold() != _RESET]


def _click(page, target: str) -> bool:
    label = " ".join(target.split())
    for loc in (page.get_by_role("button", name=label, exact=True), page.locator("summary", has_text=label)):
        if loc.count() == 1 and loc.is_visible():
            loc.click()
            return True
    return False


def _helper_browser(main_page):
    """A separate headless Chrome for the branch. The person's window never gains a tab, so nothing about which tab or
    window is in front, or which document has focus, can change while they are away."""
    owner = main_page.context.browser
    helper = getattr(owner, "_marble_branch_host", None)  # on the person's browser object: dies with it, never stale
    if helper is not None and helper.is_connected():
        return helper
    kind = owner.browser_type
    try:
        helper = kind.launch(channel="chrome", headless=True)
    except Exception:
        helper = kind.launch(headless=True)
    owner._marble_branch_host = helper
    return helper


def open_branch(main_page, desk: Desk) -> Branch:
    """The same desk, offline, in its own headless context with the same loaded cases. Never in the person's browser:
    no new tab, no bring_to_front, no focus change."""
    ctx = _helper_browser(main_page).new_context(offline=True, viewport=main_page.viewport_size, bypass_csp=True)
    page = ctx.new_page()
    branch = Branch(page)
    try:
        page.goto(main_page.url)
        if desk == "invoice":  # a custom case pack the person loaded is part of "the same desk"
            try:
                main_pack, own = main_page.evaluate("() => pack"), page.evaluate("() => pack")
                if main_pack != own:
                    page.evaluate("p => { pack = p; start(); }", main_pack)
            except Exception:
                pass
    except Exception:
        branch.close()
        raise
    return branch


def build_branch(main_page, desk: Desk, facts: CaseFacts, events: list[UIEvent], proposal: Proposal | None,
                 habits: list[Habit] | None, before: dict[str, str], *, revealed=frozenset(),
                 guardrail: gaps.Guardrail | None = None, away: str = "") -> tuple[gaps.ReviewCard, Branch]:
    """Rebuild the case on a hidden page, then commit the plan (``proposal``: the person's own rules, as decided for
    the facts on screen) step by step there. A gap gives a draft card with the open question.

    Returns (card, branch). The real desk is only ever read from (``before`` is what it shows now)."""
    branch = open_branch(main_page, desk)
    page = branch.page
    try:
        for e in steps_so_far(events, facts.case_id):
            (branch.replayed if _click(page, e.target) else branch.skipped).append(e.target)
        here = facts_from_dom(desk, read_page(page), revealed)
        if here is None or here.case_id != facts.case_id or here.fields != facts.fields:
            card = gaps.plan_gap(facts, Proposal(None, 0.0, "the branch does not match the desk"), before, away=away)
            return replace(card, question="I couldn't rebuild where you left off on a copy of the desk. "
                                          f"How should {facts.case_id} go?"), branch
        # the person's habits were already applied by their decider (profile/layers.py); here we only say which one
        note = habit_note(habits, proposal) if proposal.action is not None else None
        card = gaps.plan_gap(facts, proposal, before, guardrail=guardrail, away=away)
        if card.kind == "draft":
            return card, branch
        action = proposal.action
        commits: list[Commit] = []
        filled = fill(page, desk, action, facts.case_id)
        if filled.ok and action.kind in ("draft_reminder", "schedule_follow_up"):
            commits.append(Commit(f"Fill in: {action.label}", proposal.rule_id, note, True, filled.message))
        done = execute(page, desk, action, facts.case_id)  # a copy: safe to save, and its receipt is the proof
        if not (filled.ok and done.ok):
            branch.commits = commits
            why = done.message if filled.ok else filled.message
            draft = gaps.plan_gap(facts, Proposal(None, 0.0, f"the plan did not work on the branch: {why}"), before, away=away)
            return replace(draft, question=f"The plan ('{action.label}') failed on a copy of the desk: {why}. "
                                           f"How should {facts.case_id} go?"), branch
        commits.append(Commit(action.label, proposal.rule_id, note, True, done.message))
        branch.commits, branch.receipt = commits, done.message
        steps = tuple(gaps.Step(c.label, c.rule_id, proposal.confidence, proposal.rationale if i == 0 else c.detail, c.habit)
                      for i, c in enumerate(commits))
        steps += (gaps.Step("Verify the result on screen", None, None, "after Merge, the desk's own receipt is read back"),)
        return replace(card, steps=steps, receipt=done.message), branch
    except Exception:
        branch.close()
        raise
