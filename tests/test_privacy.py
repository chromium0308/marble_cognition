"""privacy.py: redaction before any LLM call, private sites never captured."""
from __future__ import annotations

import pytest

from marble_cognition.personal.capture import Settings, denied
from marble_cognition.privacy import PRIVATE_SITES, redact, redact_messages


@pytest.mark.parametrize("text, gone, kept", [
    ("Reply to anna.berg@alder.example today", "anna.berg@alder.example", "[email]"),
    ("Pay to DE89 3704 0044 0532 0130 00", "DE89", "[iban]"),
    ("Card 4111 1111 1111 1111 on file", "4111", "[card]"),
    ("Call +49 30 1234 5678", "1234 5678", "[phone]"),
    ("Office 030 1234 5678", "1234 5678", "[phone]"),
])
def test_personal_identifiers_are_masked(text, gone, kept):
    out = redact(text)
    assert gone not in out and kept in out


@pytest.mark.parametrize("text", [
    "P-103 Monitor arms 680 / 500, preferred Moss Kite (active)",
    "INV-204 Fern Workshop: We will pay this Friday, 11 December.",
    "Total 1234567890123 is not a card (fails Luhn); due 2026-12-11, 11/12/2026, EUR 860.00",
    "E-301 taxi 42.50 on 2026-12-01",
])
def test_case_ids_amounts_and_dates_survive(text):
    assert redact(text) == text


def test_redaction_is_idempotent_and_messages_keep_shape():
    once = redact("a@b.example +49 151 2345 6789")
    assert redact(once) == once
    msgs = redact_messages([{"role": "user", "content": "x@y.example"}, {"role": "user", "content": [1]}])
    assert msgs == [{"role": "user", "content": "[email]"}, {"role": "user", "content": [1]}]


def test_private_sites_are_never_watched_by_default_and_can_be_turned_off():
    assert "paypal.com" in PRIVATE_SITES and "mail.google.com" not in PRIVATE_SITES  # Gmail is a work tool (demo)
    on = Settings()
    assert denied("https://web.whatsapp.com", on.never_watch())
    assert not denied("https://mail.google.com", on.never_watch())
    assert denied("https://www.paypal.com", on.never_watch())
    assert not denied("https://github.com", on.never_watch())
    off = Settings(private_defaults=False, deny_origins=["bank.example"])
    assert not denied("https://www.paypal.com", off.never_watch())
    assert denied("https://online.bank.example", off.never_watch())


def test_llm_decider_sends_redacted_facts():
    from marble_cognition.decider import LLMDecider

    sent = {}

    class Fake:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    sent.update(kw)
                    raise RuntimeError("offline")

    from marble_cognition.models import Action, CaseFacts, Proposal

    d = LLMDecider(client=Fake())
    facts = CaseFacts(workflow_id="invoice-follow-up", case_id="INV-204", today="2026-12-12",
                      fields={"reply": "Write to ops@fern.example, we pay Friday 11 December"})
    base = Proposal(action=Action(kind="schedule_follow_up", label="Schedule follow-up", params={"date": "2026-12-11"}), confidence=0.9,
                    rationale="date given")
    with pytest.raises(RuntimeError):
        d._review(facts, base)
    user = sent["messages"][1]["content"]
    assert "ops@fern.example" not in user and "[email]" in user and "11 December" in user
