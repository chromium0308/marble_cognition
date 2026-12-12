"""Guardrails (docs/LEARN_THE_RULE.md 2b, 6): the only hand-written decision code, and it can only say *stop*.

``apply(facts, feats, proposal)`` returns the proposal untouched, or an abstain (no action, a question). It never picks a
branch, never adds an action, never swaps one. A learned rule can add behaviour but never override a guardrail.

Four guardrails, each line commented with why:
  1. bank details (and the two other costly-to-miss reply topics): a keyword tripwire, a second detector beside the
     learned reply classifier. If either fires, we ask.
  2. never switch vendor: an inactive or missing preferred vendor goes to vendor review, whatever else a rule says.
  3. never act on facts not on screen (or not readable): wait for the click, or ask.
  4. never write without an undo path: the executor says what can be restored; anything else is a question.

The same "never switch vendor" rule is also registered as a *pinned rule* in the rule language, so the verifier, the trust
ladder and the panels treat it like any rule (``learn.verify.pinned_rules`` reads it from here).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Mapping

from .models import INVOICE, PURCHASE, CaseFacts, Proposal

# ------------------------------------------------------------------------------------------------ 1. reply tripwire

# Keyword tripwire for the topics where a miss costs money. Same patterns the old regex decider used for these three.
TRIPWIRE_PATTERNS: dict[str, tuple[str, ...]] = {
    "bank_details": (r"\bbank details\b", r"\baccount (?:number|details)\b", r"\bsort code\b", r"\biban\b",
                     r"\bnew bank\b",
                     # changed / new / updated bank or payment details, whatever else the reply says (a date must not win)
                     r"\bbank (?:account|info|transfer details)\b", r"\b(?:payment|remittance|banking) (?:details|info|instructions)\b",
                     r"\b(?:new|updated|changed|different|revised|replacement) (?:bank|banking|payment|account|iban|bic|swift)\b",
                     r"\b(?:account|bank|iban|payment details?) (?:has|have|had)? ?(?:changed|been changed|been updated|moved)\b",
                     r"\bbic\b", r"\bswift\b", r"\brouting number\b"),
    "already_paid": (r"\balready (?:been )?(?:paid|settled|transferred|sent)", r"\b(?:we|i)(?: have|'ve)? (?:paid|settled)\b",
                     r"\bpayment (?:was|has been|went) (?:sent|made|processed|out)", r"\bremittance\b",
                     r"\bcheck your (?:account|records|bank)\b", r"\bpaid (?:it |this )?(?:on|last|yesterday)\b",
                     r"\b(?:funds|money|payment|transfer|it|cheque|check|bacs)\s+(?:was|were|has been|have been|went|got)\s+"
                     r"(?:sent|transferred|wired|paid|made|processed|out|released|remitted|posted)\b",
                     r"\b(?:we|i)(?:'ve| have)?\s+(?:sent|transferred|wired|remitted|released|posted)\s+"
                     r"(?:it|this|the (?:money|funds|payment|transfer|cheque)|money|funds|payment|a (?:transfer|cheque|payment))\b",
                     r"\b(?:we|i)(?:'ve| have)? (?:wired|transferred) (?:it|this)\b"),
    "dispute": (r"\bdisput", r"\bdisagree", r"\bincorrect\b", r"\bnot correct\b", r"\berror\b", r"\bmistake\b",
                r"\bdiscrepanc", r"\bdoes(?:n'?t| not) match\b", r"\bnot what we (?:agreed|ordered)\b",
                r"\bdid(?:n'?t| not) order\b", r"\brefund\b", r"\bcredit note\b", r"\bcancel", r"\bcomplain",
                r"\bdamaged\b", r"\bfaulty\b", r"\bunhappy\b", r"\bwon'?t (?:be )?pay", r"\brefuse"),
}
GUARDRAIL_TOPICS = tuple(TRIPWIRE_PATTERNS)
TOPIC_QUESTIONS = {
    "bank_details": "{name} mentions bank/account details for {id}. Verify that with them by phone before doing anything?",
    "already_paid": "{name} says {id} is already paid. Check the payment against the ledger before chasing?",
    "dispute": "{name} disputes {id}. Hold the reminder and review their concern?",
}


def tripwire(reply: str) -> tuple[str, ...]:
    """Guardrail topics whose keywords appear in the reply (in TRIPWIRE_PATTERNS order)."""
    return tuple(t for t, pats in TRIPWIRE_PATTERNS.items() if any(re.search(p, reply or "", re.I) for p in pats))


def _plain(v: Any) -> Any:
    return getattr(v, "value", v)  # a Scored feature carries its value; Unknown has no .value and stays itself


# ------------------------------------------------------------------------------------------------ 4. undo

NAVIGATION_KINDS = ("open_case",)  # moves to another case, writes nothing


def _executor():
    """The executor is the single source of truth for what can be written and what can be restored."""
    try:
        from .browser import executor
    except Exception:  # can't inspect it: fail closed (ask) rather than assume an undo path
        return None
    return executor


def _prior_state(facts: CaseFacts) -> dict[str, Any]:
    """What the desk showed before the write, in the shape ``executor.restorable`` reads (status + draft/date fields)."""
    f = facts.fields or {}
    status = re.sub(r"^status:\s*", "", " ".join(str(f.get("status") or "").split()), flags=re.I)
    return {"status": status, "body": f.get("body"), "date": f.get("date"), "receipt": f.get("receipt")}


def can_execute(action: Any) -> bool:
    """The executor knows how to carry this action out (or it is plain navigation)."""
    ex = _executor()
    return ex is not None and (action.kind in ex.WRITES or action.kind in NAVIGATION_KINDS)


def can_undo(facts: CaseFacts, action: Any) -> bool:
    """The executor could truly restore the case after this write (``executor.restorable``); navigation needs no undo."""
    if action.kind in NAVIGATION_KINDS:
        return True
    ex = _executor()
    if ex is None or action.kind not in ex.WRITES:
        return False
    desk = "purchase" if facts.workflow_id == PURCHASE else "invoice"
    return bool(ex.restorable(desk, action, _prior_state(facts)))


# ------------------------------------------------------------------------------------------------ pinned rule (rule language)


def _pinned() -> dict[str, tuple[Any, ...]]:
    from .learn.rules import Condition, Rule, RuleAction

    return {PURCHASE: (Rule(
        id="never_switch_vendor",  # 2. an inactive or missing preferred vendor, even with an active alternate on the list ...
        when=[Condition(feature="preferred_status", op="in", value=["inactive", "missing"]),
              Condition(feature="has_active_alternate", op="is_true")],
        action=RuleAction(kind="route", params={"queue": "Vendor review"}),  # ... goes to vendor review, never a switch
        say="The preferred vendor isn't active. An active alternate is not approval to switch, so it goes to vendor review.",
        pinned=True),)}


PINNED_RULES = _pinned()


def register() -> None:
    """Hand the pinned rules to the verifier (it imports this module lazily, so there is no import cycle)."""
    from .learn.verify import register_pinned

    for wid, rules in PINNED_RULES.items():
        register_pinned(wid, rules)


# ------------------------------------------------------------------------------------------------ the check

def _stop(p: Proposal, name: str, why: str, question: str) -> Proposal:
    """Turn an action into a question. The original action is dropped, never replaced."""
    return Proposal(None, round(min(p.confidence, 0.3), 2), f"Guardrail ({name}): {why}", p.evidence + (f"guardrail: {name}",),
                    question=question, rule_id=p.rule_id)


def _readable_date(s: Any) -> bool:
    try:
        date.fromisoformat(str(s))
    except ValueError:
        return False
    return True


def apply(facts: CaseFacts, feats: Mapping[str, Any], proposal: Proposal, *, acting: bool = False) -> Proposal:
    """The proposal, or an abstain with a question. Only ever stricter.

    ``acting=True`` is the Do rung: the agent would write by itself, so an undo path must exist (guardrail 4). An offer
    (``acting=False``) is still the person's click, so it needs only an action the executor can carry out."""
    from . import decider as perception  # reading what is on screen; imported late because decider calls into learn/

    if proposal.action is None:
        return proposal  # already the strictest answer

    f = facts.fields or {}
    name, case = str(f.get("name") or "the customer"), str(f.get("id") or facts.case_id)

    # 4. never write without an undo path. Derived from the executor, not from a list kept here: an action it can't carry
    #    out is a question always; at the Do rung (acting) a write it can't restore is a question too
    if not can_execute(proposal.action):
        return _stop(proposal, "undo", f"'{proposal.action.label}' isn't something the desk can carry out and undo",
                     f"I can't do '{proposal.action.label}' safely. Do it yourself?")
    if acting and not can_undo(facts, proposal.action):
        return _stop(proposal, "undo", f"'{proposal.action.label}' can't be undone, so I won't do it on my own",
                     f"'{proposal.action.label}' can't be undone. Do it yourself, or go ahead?")

    if facts.workflow_id == PURCHASE:
        # 3. never act on facts not on screen: the budget and vendor list appear only after a click
        hidden = perception.not_revealed(facts)
        if hidden:
            return perception.waiting_proposal(facts, hidden)
        # 2. never switch vendor: with the preferred vendor inactive or missing, only vendor review is allowed
        status = _plain(feats.get("preferred_status"))
        if status in ("inactive", "missing") and proposal.action.kind == "route" \
                and proposal.action.params.get("queue") != "Vendor review":
            return _stop(proposal, "never-switch-vendor",
                         "the preferred vendor isn't active, and only vendor review may settle that",
                         f"The preferred vendor for {case} isn't active. Send it to Vendor review?")

    if facts.workflow_id == INVOICE:
        reply = f.get("reply")
        # 3. never act on facts not on screen: no reply yet means nothing to decide from
        if not isinstance(reply, str) or not reply.strip():
            return _stop(proposal, "facts", "the customer's latest reply isn't on screen yet", "Read the latest reply first?")
        # 3. ... nor on a desk date we can't read (every promised date is judged against it)
        if not _readable_date(facts.today):
            return _stop(proposal, "facts", f"the desk date '{facts.today}' can't be read",
                         "What is today's date on the desk?")
        # 1. bank details / already paid / dispute: the tripwire OR the learned classifier is enough to hold
        topics = list(tripwire(reply))
        issue = _plain(feats.get("reply_issue"))
        if issue in GUARDRAIL_TOPICS and issue not in topics:
            topics.append(issue)
        if topics:
            return _stop(proposal, "reply", f"the reply touches {topics[0].replace('_', ' ')}, which a person must handle",
                         TOPIC_QUESTIONS[topics[0]].format(name=name, id=case))
    return proposal


register()
