"""A small, deterministic, hand-templated reply set for training tests (fictional; not the real training data)."""
from __future__ import annotations

import itertools

NAMES = ("Alder Studio", "Fern Workshop", "Birch & Co", "Moss Lane", "Cedar Print", "Ivy Works")

# (template, reply_issue, promise, hedged, conditional)
TEMPLATES = (
    ("Please use our new bank details for {n}: IBAN to follow.", "bank_details", "none", False, False),
    ("Our bank account has changed, pay the new account number for {n}.", "bank_details", "none", False, False),
    ("We already paid this last Friday, {n} accounts.", "already_paid", "none", False, False),
    ("Payment was sent on Monday from {n}, please check your records.", "already_paid", "none", False, False),
    ("We dispute this invoice, the work for {n} was not what we agreed.", "dispute", "none", False, False),
    ("This charge is incorrect and {n} will not pay it.", "dispute", "none", False, False),
    ("We never received the invoice at {n}.", "not_received", "none", False, False),
    ("Could you send a copy of the invoice to {n} again?", "copy", "none", False, False),
    ("The amount is wrong, {n} was quoted less.", "wrong_amount", "none", False, False),
    ("{n} can pay half now and the rest in instalments.", "partial", "vague", False, False),
    ("Please contact our finance team at {n} instead, I have left.", "contact_change", "none", False, False),
    ("{n} has cash flow trouble and cannot pay right now.", "cant_pay", "none", False, False),
    ("{n} will pay this Friday, 11 December.", "none", "dated", False, False),
    ("We hope to pay on 14 December, {n}.", "none", "dated", True, False),
    ("{n} will pay on the 15th once the PO is approved.", "none", "dated", False, True),
    ("We are looking into this at {n} and expect to pay soon.", "none", "vague", False, False),
    ("{n} should be able to pay shortly.", "none", "vague", True, False),
    ("We will pay once finance approves it, {n}.", "none", "vague", False, True),
    ("{n} won't be able to pay by Friday.", "none", "negated", False, False),
    ("Thanks, received at {n}.", "none", "none", False, False),
)


def rows() -> list[dict]:
    out = []
    for (tpl, issue, promise, hedged, cond), n in itertools.product(TEMPLATES, NAMES):
        out.append({"reply": tpl.format(n=n), "reply_issue": issue, "promise": promise,
                    "promise_hedged": hedged, "promise_conditional": cond})
    return out
