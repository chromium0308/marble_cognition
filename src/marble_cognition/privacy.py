"""What never leaves the machine, and what Marble never watches. Hand-written on purpose: a guardrail (AGENTS.md).

- ``redact(text)`` masks personal identifiers (email addresses, IBANs, card numbers, phone numbers) before any text
  goes to an LLM. Case ids, amounts and dates are kept, because the decisions depend on them.
- ``PRIVATE_SITES`` are never captured by Marble Personal unless the owner turns ``private_defaults`` off: banking,
  health, personal chat and mail, password managers. Like Marble's "private apps and websites are never captured".
"""
from __future__ import annotations

import re

PRIVATE_SITES: tuple[str, ...] = (
    # personal mail and chat (work mail such as Gmail and Outlook is a work tool, so it is not on this list)
    "mail.yahoo.com", "proton.me", "web.whatsapp.com", "messenger.com",
    "web.telegram.org", "signal.org", "instagram.com", "facebook.com",
    # money
    "paypal.com", "revolut.com", "n26.com", "wise.com", "sparkasse.de", "commerzbank.de", "deutsche-bank.de",
    "dkb.de", "ing.de", "comdirect.de", "consorsbank.de", "chase.com", "bankofamerica.com", "wellsfargo.com",
    "coinbase.com", "binance.com", "trade-republic.com", "traderepublic.com",
    # health and identity
    "doctolib.de", "doctolib.fr", "tk.de", "aok.de", "mychart.com", "elster.de",
    # passwords
    "1password.com", "bitwarden.com", "lastpass.com", "dashlane.com",
)

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
_CARD = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
# International (+49 …) or grouped local numbers (030 1234 5678); a bare amount like 1200 or 680 / 500 is not a phone.
_PHONE = re.compile(r"(?<![\w/])(?:\+\d{1,3}[ .-]?)(?:\(?\d{1,5}\)?[ .-]?){2,5}\d{2,6}\b"
                    r"|\b0\d{2,4}[ /-]\d{3,8}(?:[ -]\d{2,6})?\b")


def _luhn(digits: str) -> bool:
    total, odd = 0, True
    for ch in reversed(digits):
        d = int(ch)
        if not odd:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        odd = not odd
    return total % 10 == 0


def _card(m: re.Match) -> str:
    digits = re.sub(r"\D", "", m.group(0))
    return "[card]" if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)


def redact(text: str) -> str:
    """Mask personal identifiers. Idempotent; leaves case ids, amounts and dates alone."""
    if not text:
        return text
    text = _EMAIL.sub("[email]", text)
    text = _IBAN.sub("[iban]", text)
    text = _CARD.sub(_card, text)
    text = _PHONE.sub("[phone]", text)
    return text


def redact_messages(messages: list[dict]) -> list[dict]:
    """A chat/responses ``messages`` list with every string ``content`` redacted (other content kept as is)."""
    return [{**m, "content": redact(m["content"])} if isinstance(m.get("content"), str) else m for m in messages]


__all__ = ["PRIVATE_SITES", "redact", "redact_messages"]
