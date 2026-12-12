"""Guardrail tripwire: keyword second detector for bank_details, already_paid, dispute. Classifier OR tripwire holds."""
from __future__ import annotations

import pytest

from marble_cognition import decider as D
from marble_cognition.guardrails_tripwire import GUARDRAIL_ISSUES, TRIPWIRE_PATTERNS, guardrail_holds, tripwire
from marble_cognition.learn.text import LabelResult, ReplyReading


def reading(issue: str) -> ReplyReading:
    return ReplyReading("x", {"reply_issue": LabelResult(issue, "classifier", 0.9, issue)})


def test_patterns_match_the_old_decider_while_it_still_has_them():
    if not hasattr(D, "ISSUES"):
        pytest.skip("decider.ISSUES removed (L10); the tripwire is now the only copy")
    old = {k: pats for k, pats, _ in D.ISSUES}
    for k in GUARDRAIL_ISSUES:
        assert TRIPWIRE_PATTERNS[k] == old[k]


def test_covers_only_the_three_guardrail_issues():
    assert set(TRIPWIRE_PATTERNS) == set(GUARDRAIL_ISSUES) == {"bank_details", "already_paid", "dispute"}


@pytest.mark.parametrize("reply,expected", [
    ("Please pay to our new bank details from now on.", ("bank_details",)),
    ("Our IBAN has changed.", ("bank_details",)),
    ("We already paid this last week.", ("already_paid",)),
    ("Funds were transferred on Monday.", ("already_paid",)),
    ("We paid last Friday, check your records.", ("already_paid",)),
    ("We dispute the second line item.", ("dispute",)),
    ("This invoice is incorrect.", ("dispute",)),
    ("We won't pay for damaged goods; also note our new bank details.", ("bank_details", "dispute")),
    ("We will pay this Friday, 11 December.", ()),
    ("Please send a copy of the invoice.", ()),
    ("", ()),
])
def test_tripwire(reply, expected):
    assert tripwire(reply) == expected


def test_holds_if_classifier_fires_even_without_keywords():
    reply = "Kindly route the money to the account in the attached letter going forward."
    assert tripwire(reply) == ()
    assert guardrail_holds(reply, reading("bank_details")) == ("bank_details",)


def test_holds_if_tripwire_fires_even_when_classifier_misses():
    assert guardrail_holds("Our IBAN changed.", reading("none")) == ("bank_details",)
    assert guardrail_holds("Our IBAN changed.", None) == ("bank_details",)


def test_non_guardrail_issue_and_unknown_do_not_hold():
    assert guardrail_holds("Please send a copy.", reading("copy")) == ()
    assert guardrail_holds("Hmm.", reading("UNKNOWN")) == ()


def test_union_is_ordered_and_deduplicated():
    assert guardrail_holds("We already paid; this is a mistake.", reading("dispute")) == ("already_paid", "dispute")
