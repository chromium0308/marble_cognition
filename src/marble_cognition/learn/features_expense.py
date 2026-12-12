"""Expense claim features (brief 5.1, 8a): the vocabulary a learner may use about a claim.

Pure perception: it says what the claim shows, never where it should go. A fact that isn't on screen, or can't be
read, gives UNKNOWN, so whatever reads these asks instead of guessing. Lane L1 registers ``features`` and
``DESCRIPTIONS`` in its feature registry.
"""
from __future__ import annotations

from ..models import CaseFacts

UNKNOWN = None
Feature = bool | float | str | None

CATEGORIES = ("meals", "travel", "hotel", "equipment", "client entertainment")
QUEUES = ("Approve", "Return to employee", "Manager review")

DESCRIPTIONS: dict[str, str] = {
    "over_limit": "bool: the claimed amount is above the policy limit for its category",
    "receipt_matches": "bool: a receipt is attached and shows the same amount as the claim",
    "receipt_attached": "bool: a receipt is attached to the claim",
    "category": "enum: " + " | ".join(CATEGORIES),
    "amount": "number: the claimed amount",
    "policy_limit": "number: the most the policy allows for this category",
}


def features(facts: CaseFacts) -> dict[str, Feature]:
    """Every key of DESCRIPTIONS, always; UNKNOWN where the claim doesn't show it."""
    from ..decider import parse_money  # late: decider imports the learned path, which imports this module
    f = facts.fields or {}
    amount, limit = parse_money(f.get("amount")), parse_money(f.get("policy_limit"))
    attached = f.get("receipt_attached")
    attached = attached if isinstance(attached, bool) else UNKNOWN
    category = " ".join(str(f.get("category") or "").split()).lower()

    matches: bool | None = UNKNOWN
    if attached is False:
        matches = False  # nothing to match, whatever the amount
    elif attached:
        proof = parse_money(f.get("receipt_amount"))
        if proof is not None and amount is not None:
            matches = round(proof * 100) == round(amount * 100)

    return {
        "over_limit": UNKNOWN if amount is None or limit is None else round(amount * 100) > round(limit * 100),
        "receipt_matches": matches,
        "receipt_attached": attached,
        "category": category if category in CATEGORIES else UNKNOWN,
        "amount": amount,
        "policy_limit": limit,
    }
