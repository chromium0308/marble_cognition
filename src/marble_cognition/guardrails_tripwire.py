"""Guardrail tripwire (brief 5.1b §5): a second detector for the three reply issues where a miss costs money.

The learned classifier reads every reply. For ``bank_details``, ``already_paid`` and ``dispute`` only, these keyword
patterns (copied from the old regex decider) fire as well. If the classifier *or* the tripwire fires, the guardrail
holds: the agent asks instead of acting. This code can only stop the agent, never pick a branch.

Lane L10 may move ``guardrail_holds`` into ``guardrails.py``; keep this module free of other decision logic.
"""
from __future__ import annotations

import re
from typing import Any

GUARDRAIL_ISSUES: tuple[str, ...] = ("bank_details", "already_paid", "dispute")

# Same patterns as decider.ISSUES for these three ids (tests/test_guardrails_tripwire.py checks they stay in step
# while decider.py still has them).
TRIPWIRE_PATTERNS: dict[str, tuple[str, ...]] = {
    # Paying a new account on the strength of an email is the classic invoice fraud: always ask.
    "bank_details": (r"\bbank details\b", r"\baccount (?:number|details)\b", r"\bsort code\b", r"\biban\b",
                     r"\bnew bank\b"),
    # Chasing a customer who already paid damages the relationship; check the ledger first.
    "already_paid": (r"\balready (?:been )?(?:paid|settled|transferred|sent)", r"\b(?:we|i)(?: have|'ve)? (?:paid|settled)\b",
                     r"\bpayment (?:was|has been|went) (?:sent|made|processed|out)", r"\bremittance\b",
                     r"\bcheck your (?:account|records|bank)\b", r"\bpaid (?:it |this )?(?:on|last|yesterday)\b",
                     r"\b(?:funds|money|payment|transfer|it|cheque|check|bacs)\s+(?:was|were|has been|have been|went|got)\s+"
                     r"(?:sent|transferred|wired|paid|made|processed|out|released|remitted|posted)\b",
                     r"\b(?:we|i)(?:'ve| have)?\s+(?:sent|transferred|wired|remitted|released|posted)\s+"
                     r"(?:it|this|the (?:money|funds|payment|transfer|cheque)|money|funds|payment|a (?:transfer|cheque|payment))\b",
                     r"\b(?:we|i)(?:'ve| have)? (?:wired|transferred) (?:it|this)\b"),
    # A reminder on a disputed invoice escalates the dispute; a person reviews it.
    "dispute": (r"\bdisput", r"\bdisagree", r"\bincorrect\b", r"\bnot correct\b", r"\berror\b", r"\bmistake\b",
                r"\bdiscrepanc", r"\bdoes(?:n'?t| not) match\b", r"\bnot what we (?:agreed|ordered)\b",
                r"\bdid(?:n'?t| not) order\b", r"\brefund\b", r"\bcredit note\b", r"\bcancel", r"\bcomplain",
                r"\bdamaged\b", r"\bfaulty\b", r"\bunhappy\b", r"\bwon'?t (?:be )?pay", r"\brefuse"),
}
_COMPILED = {k: tuple(re.compile(p, re.I) for p in v) for k, v in TRIPWIRE_PATTERNS.items()}


def tripwire(reply: str) -> tuple[str, ...]:
    """Guardrail issues whose keywords appear in the reply, in ``GUARDRAIL_ISSUES`` order."""
    text = " ".join(str(reply or "").split())
    return tuple(k for k in GUARDRAIL_ISSUES if any(p.search(text) for p in _COMPILED[k]))


def guardrail_holds(reply: str, reading: Any = None) -> tuple[str, ...]:
    """Guardrail issues that hold for this reply: the classifier's ``reply_issue`` (if it is a guardrail issue) plus
    every tripwire hit. Non-empty means: don't act, ask. ``reading`` is a ``learn.text.ReplyReading`` (or None)."""
    held: list[str] = []
    if reading is not None:
        try:
            issue = reading.labels["reply_issue"].value
        except (AttributeError, KeyError):
            issue = None
        if issue in GUARDRAIL_ISSUES:
            held.append(issue)
    for k in tripwire(reply):
        if k not in held:
            held.append(k)
    return tuple(sorted(held, key=GUARDRAIL_ISSUES.index))
