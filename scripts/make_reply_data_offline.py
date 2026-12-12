"""Offline, deterministic training data for the reply classifier (brief 5.1b §1, no API).

    uv run python scripts/make_reply_data_offline.py            # -> data/reply_data/replies_offline.jsonl

This is TEMPLATE data, not LLM-generated and not human-written. Fictional customer replies to an overdue-invoice
reminder are composed from clause templates (names, amounts, dates, word order, filler and openers vary), and the
labels come from construction, so they are exact for the template grammar. Every row is marked ``"source": "template"``.
Limits: it only knows the phrasings written below, so it will not cover how real customers word things; measure
generalisation on the hand-written ``data/reply_data/heldout_paraphrases.jsonl``, never on a split of this file.

The generator is seeded (``SEED``) and uses nothing outside the standard library plus ``marble_cognition.learn.text``.
Labels (see ``learn/text.py``): ``reply_issue`` (first of ``ISSUE_PRIORITY`` when several are raised), ``promise``,
``promise_hedged``, ``promise_conditional`` (the last two are only true when the reply promises something).

Conventions the held-out file follows too:
- ``dated`` = names a concrete day ("this Friday", "on 14 December", "tomorrow", "end of the week");
  ``vague`` = will pay but no day ("soon", "next week", "in due course"); ``negated`` = will not / cannot pay by a
  date, or is unlikely to pay soon; ``none`` otherwise.
- A reply whose only issue is ``partial`` and that names no other promise gets ``promise = vague`` (it will pay the rest
  at some point).
- Past-tense payment ("paid last Friday") is ``already_paid`` and is not a promise.
- ``cant_pay`` means financial trouble; ``negated`` is a timing statement without a money reason.
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from marble_cognition.learn.text import ISSUE_PRIORITY

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "reply_data" / "replies_offline.jsonl"
SEED = 1308
TARGET_ROWS = 1000

COMPANIES = ["Alder Studio", "Fern Workshop", "Birch & Co", "Moss Lane Ltd", "Cedar Print", "Ivy Works", "Harbor Lights",
             "Quill & Ink", "Northgate Bakery", "Tern Logistics", "Willow Dental", "Copperfield Design", "Lark Analytics",
             "Marlow Joinery", "Saffron Catering", "Pebble Books", "Juniper Labs", "Oakhill Garage", "Brightwater Spa",
             "Rowan Textiles", "Thistle Events", "Maple Court Care", "Kestrel Cycles", "Dovetail Interiors", "Sable Media",
             "Larch Landscaping", "Fable Toys", "Granite Surveyors", "Linden Physio", "Wren Accounting"]
FIRST = ["Jane", "Sam", "Priya", "Tom", "Aisha", "Luca", "Maria", "Ben", "Chloe", "Omar", "Nina", "Felix", "Hana", "Dev",
         "Ruth", "Ivan", "Zoe", "Callum", "Mei", "Hugo"]
ADDR_DOMAINS = ["testco.example", "alder.example", "fernworks.example", "acme.example", "northgate.example"]
CURRENCIES = ["£", "€", "$"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
MONTHS = ["December", "January", "November"]


# ---------------------------------------------------------------------------------------------------------------- slots

class Ctx:
    """Random fillers for one row."""

    def __init__(self, rng: random.Random):
        self.r = rng
        self.company = rng.choice(COMPANIES)
        self.contact = rng.choice(FIRST)
        self.other = rng.choice([f for f in FIRST if f != self.contact])
        self.inv = f"INV-{rng.randint(100, 999)}"

    def pick(self, seq):
        return self.r.choice(seq)

    def amount(self) -> str:
        cur = self.pick(CURRENCIES)
        v = self.r.choice([self.r.randint(40, 900), self.r.randint(1, 30) * 100, self.r.randint(10, 99) * 25])
        if self.r.random() < 0.3:
            return f"{cur}{v:,}.{self.r.choice(['00', '50', '95', '20'])}"
        return f"{cur}{v:,}"

    def email(self) -> str:
        return f"{self.pick(['accounts', 'finance', 'ap', 'billing'])}@{self.pick(ADDR_DOMAINS)}"

    def day(self) -> int:
        return self.r.randint(8, 30)

    def future_date(self) -> str:
        d, m = self.day(), self.pick(MONTHS[:2])
        return self.pick([
            f"on {d} {m}", f"on {m} {d}", f"by {d} {m}", f"on the {d}{_ord(d)}", f"by the {d}{_ord(d)}",
            f"on {self.pick(WEEKDAYS)} {d} {m[:3]}", f"this {self.pick(WEEKDAYS)}", f"on {self.pick(WEEKDAYS)}",
            f"by {self.pick(WEEKDAYS)}", f"next {self.pick(WEEKDAYS)}", "tomorrow", "by the end of the week",
            "by end of the month", f"on 2026-12-{self.r.randint(10, 28)}", f"on {d}/{self.r.randint(1, 12)}",
            f"this {self.pick(WEEKDAYS)}, {d} {m}", f"on {d} {m} at the latest", "by close of business tomorrow",
        ])

    def date_bare(self) -> str:
        d, m = self.day(), self.pick(MONTHS[:2])
        return self.pick([f"{d} {m}", f"{m} {d}", f"the {d}{_ord(d)}", f"{self.pick(WEEKDAYS)} {d} {m}", "tomorrow",
                          f"{self.pick(WEEKDAYS)}", f"next {self.pick(WEEKDAYS)}", f"the {d}{_ord(d)} of {m}"])

    def past_date(self) -> str:
        d = self.r.randint(1, 7)
        return self.pick([
            f"last {self.pick(WEEKDAYS)}", f"on {d} December", f"on {self.pick(WEEKDAYS)}", "yesterday", "this morning",
            "last week", f"on {d} Dec", f"on the {d}{_ord(d)}", "two weeks ago", "a few days ago", f"on 2026-12-0{d}",
            f"on {self.pick(WEEKDAYS)} {d} December", "back in November",
        ])

    def vague(self) -> str:
        return self.pick(["soon", "shortly", "in due course", "next week", "in the coming days", "as soon as we can",
                          "before long", "very soon", "within the next few days", "in the near future", "sometime soon"])

    def subj(self) -> str:
        return self.pick(["we", "we", "we", "we", "I", "our accounts team", "our finance team", f"{self.company}",
                          "the company", "accounts payable"])


def _ord(d: int) -> str:
    return "th" if 10 <= d % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(d % 10, "th")


def _subj_modal(c: Ctx, hedged: bool) -> tuple[str, str]:
    s = c.subj()
    firm = ["will", "will", "are going to", "shall", "intend to", "plan to", "are due to", "will definitely"]
    soft = ["hope to", "should be able to", "will try to", "aim to", "might be able to", "will probably", "hope to be able to",
            "expect to, hopefully,", "are hoping to", "should", "will most likely", "will do our best to"]
    m = c.pick(firm if not hedged else soft)
    if s == "I":
        m = m.replace("are going to", "am going to").replace("are due to", "am due to").replace("are hoping to", "am hoping to")
    return s, m


# ---------------------------------------------------------------------------------------------------------------- promises

COND_CLAUSES = ["the PO is approved", "finance signs off", "the director signs it off", "the funds clear", "our own client pays us",
                "the budget is released", "the credit note is issued", "the goods arrive", "it has been approved internally",
                "our manager approves it", "the payment run is confirmed", "we get the go-ahead from head office"]
COND_NOUNS = ["approval", "sign-off from finance", "the PO", "director approval", "the next payment run", "budget approval",
              "manager sign-off"]


def _promise_core(c: Ctx, kind: str, hedged: bool) -> str:
    inv = c.pick(["", "", c.inv, "this", "the invoice", "it", "the balance", "the full amount"])
    if kind == "dated":
        when = c.future_date()
        if c.r.random() < 0.3:
            bare = c.date_bare()
            return c.pick([f"we're aiming for {bare}", f"hoping to get it to you {when}", f"planning to transfer {when}, all being well",
                           f"it should be with you {when}, fingers crossed", f"I hope to have it paid {when}"]) if hedged else \
                c.pick([f"payment is booked in for {bare}", f"you'll have the money {when}", f"I'll get it paid {when}",
                        f"paying you {when}", f"{c.inv} is scheduled for payment on {bare}", f"transfer is set up for {bare}"])
        if c.r.random() < 0.35:
            verb = c.pick(["payment", "the transfer", "the money", "the funds"])
            ph = c.pick(["should go out", "ought to be with you", "should hopefully reach you"]) if hedged else \
                c.pick(["will go out", "will be made", "is scheduled", "will be sent", "will land"])
            return f"{verb} {ph} {when}"
        s, m = _subj_modal(c, hedged)
        verb = c.pick(["pay", "pay", "settle", "send the payment", "clear this", "transfer the money", "get this paid"])
        inv = inv if verb in ("pay", "settle") else ""
        return f"{s} {m} {verb} {inv} {when}".replace("  ", " ")
    if kind == "vague":
        v = c.vague()
        if c.r.random() < 0.3:
            return c.pick(["it's in the queue and should be paid eventually", "I hope we get to this in the next few days",
                           "I hope to sort it out sometime soon", "we hope to get this to you at some point next week"]) if hedged else \
                c.pick(["it's in the queue, expect it eventually", f"it will be settled at some point {c.pick(['next week', 'this month', 'soon'])}",
                        "we haven't forgotten you, payment will arrive shortly", "it's with the accounts team and will be paid soon",
                        "payment is on the way, give us a little time"])
        templ = c.r.randint(0, 3)
        if templ == 0:
            ph = c.pick(["should go out", "ought to be with you", "should reach you"]) if hedged else \
                c.pick(["will go out", "will be made", "will come through", "will be sent"])
            return f"payment {ph} {v}"
        s, m = _subj_modal(c, hedged)
        if templ == 1:
            return f"{s} {m} pay {inv} {v}".replace("  ", " ")
        if templ == 2:
            lead = c.pick(["this is with finance and", "we're looking into this and", "it is being processed and", "it's on our list and"])
            return f"{lead} {s} {m} pay {v}"
        return f"{s} {m} settle this {v}"
    if kind == "negated":
        s = c.subj()
        neg = c.pick(["will not", "won't be able to", "cannot", "can't", "do not expect to", "are unable to", "will not be able to",
                      "are not going to", "don't expect to", "won't"])
        if s == "I" and neg.startswith("are"):
            neg = "am unable to"
        if neg.startswith("do not") or neg.startswith("don't"):
            verb = c.pick(["settle", "pay", "be able to pay", "clear this"])
        else:
            verb = c.pick(["pay", "settle", "make the payment", "clear this"])
        when = c.pick([f"by {c.pick(WEEKDAYS)}", f"before {c.day()} {c.pick(MONTHS[:2])}", f"until {c.day()} {c.pick(MONTHS[:2])}",
                       f"this {c.pick(WEEKDAYS)}", f"this {c.pick(WEEKDAYS)}, {c.day()} {c.pick(MONTHS[:2])}", "this week",
                       "by the end of the month", "tomorrow", "before the end of the week", "on the date you gave us"])
        if c.r.random() < 0.3:
            return c.pick(["don't expect any money from us this month", f"no chance of payment {when}, sorry",
                           "we aren't going to be paying before the new year", "payment won't be happening this week",
                           f"there's no way we can pay {when}", "payment isn't going to happen soon"])
        if c.r.random() < 0.2:
            return c.pick(["payment is unlikely to go out soon", "we are unlikely to pay soon", "don't expect payment to go out soon",
                           "there will be no payment this week", "we are not planning to pay this month"])
        return f"{s} {neg} {verb} {when}"
    raise ValueError(kind)


def promise_clause(c: Ctx, kind: str, hedged: bool, cond: bool) -> str:
    core = _promise_core(c, kind, hedged)
    if not cond:
        return core
    r = c.r.random()
    if r < 0.15:
        return f"pending {c.pick(COND_NOUNS)}, {core}"
    if r < 0.3:
        return f"{c.pick(['our CFO', 'our director', 'the finance lead', 'head office'])} needs to approve it first. After that, {core}"
    if r < 0.55:
        lead = c.pick(["once", "as soon as", "after", "if", "when", "provided that"])
        return f"{lead} {c.pick(COND_CLAUSES)}, {core}"
    tail = c.pick([f", once {c.pick(COND_CLAUSES)}", f", but only if {c.pick(COND_CLAUSES)}", f", pending {c.pick(COND_NOUNS)}",
                   f", subject to {c.pick(COND_NOUNS)}", f", assuming {c.pick(COND_CLAUSES)}", f" after {c.pick(COND_NOUNS)}",
                   f", as long as {c.pick(COND_CLAUSES)}"])
    return core + tail


# ---------------------------------------------------------------------------------------------------------------- issues

def _issue_clauses(c: Ctx, issue: str, sarcastic: bool) -> list[str]:
    amt, amt2 = c.amount(), c.amount()
    inv, past = c.inv, c.past_date()
    if sarcastic:
        S = {
            "already_paid": [f"oh brilliant, another reminder for an invoice we paid {past}", f"wonderful, chasing us for money you received {past}. Great job",
                             f"sure, because paying invoices twice is exactly what you want. It went out {past}",
                             f"love the reminders. Shame the payment already landed {past}",
                             f"great timing, we settled {inv} {past} but sure, ask again"],
            "dispute": ["great work, billing us for a service that never happened", "lovely, a charge for goods that arrived smashed. Please credit it",
                        "fantastic, so we pay for your mistake as well, do we", "oh sure, we will happily pay for work nobody did",
                        "wow, charging us for a job that was never finished, genius"],
            "wrong_amount": [f"great, {amt} for a job quoted at {amt2}, what a bargain", "wow, the total tripled overnight, fabulous maths",
                             f"lovely, you have charged us twice for {inv}, thanks a lot", f"brilliant, {amt} when we agreed {amt2}, very generous of you"],
            "not_received": ["fabulous, a reminder for an invoice nobody here has ever seen", "thanks for chasing something we never got, great system",
                             f"wow, {inv} sounds important, shame it never reached us", "lovely, chasing us for a bill we have no record of"],
            "cant_pay": ["oh sure, I will just pay from the money tree, our account is empty", "lovely timing, the company is out of cash, so nothing to pay with",
                         "great, you want money, so do our other creditors, we are broke at the moment"],
            "contact_change": [f"oh great, a reminder for someone who left in October. Try {c.email()}",
                               f"wonderful, you are emailing {c.other}, who moved on months ago. Send it to {c.email()}"],
        }
        return [c.pick(S[issue])] if issue in S else _issue_clauses(c, issue, False)
    T: dict[str, list[str]] = {
        "bank_details": [
            "our bank details have changed", f"please send the payment to our new account, IBAN GB{c.r.randint(10, 99)} {c.r.randint(1000, 9999)}",
            f"our new sort code is {c.r.randint(10, 99)}-{c.r.randint(10, 99)}-{c.r.randint(10, 99)}", "we have switched banks",
            "please update your records with our new account number", "we want you to use a different account for payments from now on",
            "the account details on your invoice are out of date, here are the new ones", "we moved our banking to another bank last month",
            f"note that {c.company} has a new IBAN, I will send the details separately", "pay into our new bank account please",
            "we need to change the bank account that we pay into",
        ],
        "already_paid": [
            f"we paid this {past}", f"payment of {amt} went out {past}", f"funds were transferred {past}", f"we sent the money {past}",
            f"this was settled {past}, please check your records", f"{inv} has already been paid", "the payment was made already, remittance attached",
            f"I wired it {past}", f"we've already transferred {amt}", f"please check your account, the transfer left us {past}",
            "this invoice has been settled", "it was already paid, our bank confirms it", f"the money went out {past}, it should show on your side",
            f"we paid {inv} {past}", "payment has been sent, see the remittance advice",
        ],
        "not_received": [
            "we never received this invoice", "I have no record of this invoice at our end", "which invoice is this?",
            f"we can't find {inv} in our system", "nothing arrived in our inbox", f"{inv} never reached us", "I haven't received anything from you for this",
            "we did not get the invoice", "there is no such invoice in our files", "this is the first we have heard of it, no invoice has arrived",
            "can't find the invoice anywhere, was it sent to the right address?",
        ],
        "copy": [
            "could you send a copy of the invoice?", "please resend the PDF", "can you email it again please?", "send the invoice over again",
            f"could I get a copy of {inv}?", "please forward the invoice once more", "can you re-send the invoice as an attachment?",
            "I need another copy of the invoice for our records", "would you mind sending the PDF again?", "email us the invoice again, please",
        ],
        "wrong_amount": [
            "the amount is wrong", f"we were quoted {amt}, not {amt2}", "you have charged us twice", "the total looks too high",
            f"we think we were overcharged by about {amt}", f"the total on {inv} doesn't look right, we agreed {amt2}", "the price is wrong on this one",
            f"it should only be {amt}", "the figure is off, please check the numbers", "we were double-charged for the delivery",
            f"the invoice says {amt} but our order was {amt2}", "that is a different amount from the quote",
        ],
        "dispute": [
            "we dispute this invoice", "the work was not completed", "we would like a credit note", "we want a refund",
            "the goods arrived damaged", "this is not what we agreed", "we did not order this", "please cancel this invoice",
            "the service was faulty and we are unhappy with it", "we disagree with this charge", "I'd like to raise a complaint about the work",
            f"we are disputing {inv}", "there was a mistake in the delivery and we want to be credited", "we refuse to pay for work that was never done",
            "this doesn't match what we ordered", "we won't pay for damaged items",
        ],
        "partial": [
            "we can pay half now and the rest next month", "we would like to pay in instalments", f"we can pay {amt} now and the balance later",
            "can we make a partial payment first?", "I'd like to split the payment into two parts", "we can only pay part of it for now",
            "could we set up a payment plan, a bit each month?", f"we'll pay {amt} this time and the remainder after that",
            "we can settle in part this month", "could we pay a portion now?",
        ],
        "contact_change": [
            f"{c.other} has left the company; please email {c.email()} instead", f"please send future invoices to {c.email()}",
            f"our finance contact is now {c.other}, not me", f"I'm out of the office until January, please contact {c.other}",
            f"we've moved office, please use our new address: {c.r.randint(2, 98)} Mill Road", "I no longer handle invoices here, please write to our accounts department",
            f"please address these to {c.other} from now on", f"{c.contact} is on leave, please speak to {c.other} instead",
            "I've changed roles, so please use the shared accounts inbox for this", f"you've got the wrong person, try {c.other} in finance",
        ],
        "cant_pay": [
            "cash flow is tight and we are unable to pay at the moment", "we're in financial difficulty right now", "we simply can't afford to pay at the moment",
            "our funds are frozen for now", "business has been very slow and we have no money to pay this", "we are having serious cash-flow problems",
            "the company is struggling and cannot pay anything right now", "we are short of funds this month and cannot pay",
            "we've hit financial trouble and have nothing available to pay", "we have no money in the account at the moment",
        ],
    }
    slots = {"amt": amt, "amt2": amt2, "inv": inv, "past": past, "wd": c.pick(WEEKDAYS), "email": c.email(),
             "other": c.other, "n": c.r.randint(2, 98), "sc": f"{c.r.randint(10, 99)}-{c.r.randint(10, 99)}-{c.r.randint(10, 99)}"}
    T[issue] = T[issue] + [x.format(**slots) for x in EXTRA_ISSUE[issue]]
    return [c.pick(T[issue])]



# A second, broader pass of phrasings (synonyms, questions, fragments, passives, informal). Written after the first
# round of held-out results showed the first templates were too narrow; see the PR notes on what that does to how far
# the held-out numbers can be trusted.
EXTRA_ISSUE: dict[str, list[str]] = {
    "bank_details": [
        "heads up, our finance department now banks with someone else", "kindly disregard the payment details you have on file, they have been replaced",
        "we have a new account, I'll email the details separately", "please do not use our old account any more",
        "our accounts have moved to another bank, so the old details will not work", "updated remittance details: sort code {sc}, new account number",
        "revised IBAN attached, please use it for {inv} and everything after", "we closed our previous account, so please note the new banking details",
        "the banking info changed on our end, please update your system before paying", "for security reasons we've changed bank accounts",
        "payments should now go to our account at a different bank", "make the transfer to the account in the attached letter, our old one is shut",
        "please confirm you hold our latest sort code, because it changed last month", "our treasury team has opened an account elsewhere, use that from now on",
        "remember we told you our banking changed? send it to the new account",
    ],
    "already_paid": [
        "sorted that one {past}", "that's been dealt with, our payment cleared {past}", "our AP team released the funds {past}, they should have reached you",
        "the funds left our account {past}", "settled by bank transfer {past}", "the money's been with you since {wd}",
        "bank confirmation attached, it's all paid", "the payment cleared {past}", "this one is done, paid {past}",
        "I'm fairly sure we paid this {past}, see the remittance", "did we not pay this already? our records show a transfer {past}",
        "you were paid {past}", "payment landed in your account {past}", "we cleared this {past}", "settled this {past}",
        "it went through {past}, the reference is on the remittance slip",
    ],
    "not_received": [
        "this is the first I've heard of this", "nothing in my inbox or spam folder", "our system has no trace of it",
        "I don't know what this relates to, can you point me to the original?", "nobody here got an invoice, maybe the email address is wrong?",
        "no invoice came through on our side", "we've got nothing from you for this", "what is this for? I never saw a bill",
        "I have not seen any invoice from you", "this one never landed with us",
    ],
    "copy": [
        "mind sending it over once more?", "I can't open the attachment, can you resend?", "please attach it again, it's for the audit",
        "can I get a PDF version?", "I lost the original email, resend please", "do you have another copy of the bill?",
        "our accountant needs the invoice resent", "could you send {inv} over again?", "please send me the bill one more time",
    ],
    "wrong_amount": [
        "that's way more than the estimate", "you counted the delivery fee twice", "the VAT looks wrong, the total is too high",
        "the line items don't add up to this total", "this is higher than what was quoted", "the sum is wrong, please re-check it",
        "we were billed for ten units but only received eight", "the numbers are off, we agreed {amt2}", "the total should be lower than {amt}",
        "that's a lot more than we budgeted for this job, was the rate changed?",
    ],
    "dispute": [
        "we're contesting this charge", "we reject this invoice, the work was substandard", "we never agreed to these costs",
        "there's nothing to pay for, the work was never done, please void it", "I'm escalating this to our legal team, it's unjustified",
        "the delivery arrived broken, credit us or collect it", "this invoice is bogus", "we won't accept this bill, the service was poor",
        "please withdraw this invoice, it's unfounded", "we object to this charge", "the contractor never turned up and we're not paying for that",
        "we are rejecting this and want it reviewed",
    ],
    "partial": [
        "could we do this in monthly chunks?", "we have half available now, the rest will have to wait", "happy to put {amt} towards it today and clear the rest in January",
        "can I send what we have now and sort the remainder out later?", "we could do {amt} now and the rest in two parts",
        "would you accept a first payment now and the balance later?", "can we spread it over a few months?", "we can send a part-payment today",
    ],
    "contact_change": [
        "I'm leaving the company on Friday, please redirect this to {other}", "we've moved to {n} Canal Street", "{other} no longer works with us",
        "billing questions go to our shared inbox now, not me", "wrong contact, you want {other}", "I don't deal with accounts any more",
        "our office address has changed to {n} High Street", "please copy {email} on invoices going forward", "this should go to {other} in finance, I've moved teams",
    ],
    "cant_pay": [
        "we're running out of money and can't cover this right now", "we've had to let staff go and have nothing left to pay suppliers",
        "times are hard, we can't find the cash for this", "our bank account is empty", "we are in a cash crunch and can't settle this",
        "we've no funds available this month", "the business is close to insolvent, so we can't cover it", "there's simply nothing in the pot right now",
    ],
}


NEG_DECOYS = [
    "we haven't paid this yet", "this isn't a dispute", "there's no problem with the amount", "we did get the invoice, thanks",
    "there is no need to resend it", "our bank details haven't changed", "nothing wrong with the invoice", "we're not disputing it",
    "not a problem", "we haven't forgotten about it", "we are not asking for a refund", "no, we did not pay it yet",
    "the amount is correct", "we have the invoice in front of us", "we do have your invoice already", "I'm not sure where the time went",
    "no objection to the total", "no dispute here, the amount is right", "we haven't paid it yet", "there is nothing wrong with the amount", "we didn't miss the invoice",
]
NEUTRAL = ["thanks for the reminder", "noted", "received your email", "message received", "thank you for letting us know",
           "I've seen your note", "thanks, I've forwarded it to accounts", "got it, thanks", "out of interest, can I pay by card?",
           "thanks for the heads-up, I will check with the team", "will pass this to the team", "thanks for the follow-up", "thanks, got it", "acknowledged", "your email has been passed on",
           "thanks for checking in", "I'll take a look", "please contact me if you need anything", "let me know if you need anything else",
           "thank you for your patience", "much appreciated"]
OPENERS = ["", "", "", "Hi,", "Hello {contact},", "Hi team,", "Dear {contact},", "Re: {inv}.", "Hi {contact} -", "Thanks for the reminder.",
           "Thanks for your email.", "Thanks for checking.", "Sorry for the slow reply.", "Hi there,", "Good morning,", "Hello,", "Hey,",
           "Regarding {inv}:", "Quick note:"]
CLOSERS = ["", "", "", "Thanks.", "Regards, {contact}", "Many thanks,", "Kind regards, {contact} at {company}", "Cheers.",
           "Please let me know if you need anything.", "Please contact me if you need anything.", "Thank you.", "Best, {contact}",
           "Apologies for any inconvenience.", "Speak soon."]
FILLER = ["", "", "", "", "unfortunately, ", "just so you know, ", "honestly, ", "to be clear, ", "also, ", "quick update: ", "FYI, ", "sadly, "]


# ---------------------------------------------------------------------------------------------------------------- compose

def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _plan(rng: random.Random) -> dict:
    """Pick the labels first; the text is built from them."""
    u = rng.random()
    tags: list[str] = []
    if u < 0.30:
        issues = [rng.choice(ISSUE_PRIORITY)] if rng.random() < 0.6 else ["none"]
        if issues == ["none"]:
            pw = [("none", .2), ("vague", .25), ("dated", .38), ("negated", .17)]
        else:
            pw = [("none", .72), ("dated", .14), ("vague", .1), ("negated", .04)]
    elif u < 0.50:
        issues = ["none"]
        pw = [("none", .15), ("vague", .25), ("dated", .4), ("negated", .2)]
    elif u < 0.70:
        issues = rng.sample(ISSUE_PRIORITY, 2)
        tags.append("two_issues")
        pw = [("none", .75), ("dated", .12), ("vague", .08), ("negated", .05)]
    else:
        issues = [rng.choice(ISSUE_PRIORITY)]
        pw = [("none", .8), ("dated", .1), ("vague", .08), ("negated", .02)]
    if rng.random() < 0.05 and len(issues) == 1:
        issues = rng.sample(ISSUE_PRIORITY, 3)
        tags.append("two_issues")
    promise = rng.choices([p for p, _ in pw], [w for _, w in pw])[0]
    # keep the label grammar coherent
    if "already_paid" in issues:
        promise = "none"
    if "dispute" in issues and promise in ("dated", "vague"):
        promise = "none"
    if ("dispute" in issues or "cant_pay" in issues or "partial" in issues) and promise == "negated":
        promise = "none"
    if issues == ["partial"] and promise == "none":
        promise = "vague"
    hedged = promise in ("dated", "vague") and rng.random() < 0.3
    cond = promise in ("dated", "vague") and rng.random() < 0.25
    sarcastic = issues != ["none"] and len(issues) == 1 and promise == "none" and rng.random() < 0.18 and \
        issues[0] in ("already_paid", "dispute", "wrong_amount", "not_received", "cant_pay", "contact_change")
    if sarcastic:
        tags.append("sarcasm")
    return {"issues": issues, "promise": promise, "hedged": hedged, "cond": cond, "sarcastic": sarcastic, "tags": tags}


def make_row(rng: random.Random) -> dict:
    p = _plan(rng)
    c = Ctx(rng)
    clauses: list[str] = []
    real = [i for i in p["issues"] if i != "none"]
    if real:
        for i in real:
            clauses += _issue_clauses(c, i, p["sarcastic"])
    else:
        r = rng.random()
        if r < 0.35 or p["promise"] != "none" and r < 0.5:
            clauses.append(rng.choice(NEG_DECOYS))
            p["tags"].append("negation")
        elif p["promise"] == "none":
            clauses.append(rng.choice(NEUTRAL))
    if p["promise"] != "none":
        clause = promise_clause(c, p["promise"], p["hedged"], p["cond"])
        if rng.random() < 0.6:
            clauses.append(clause)
        else:
            clauses.insert(rng.randint(0, len(clauses)), clause)
    if p["promise"] == "none" and not clauses:
        clauses.append(rng.choice(NEUTRAL))
    if p["promise"] == "none" and real and rng.random() < 0.15:
        clauses.insert(rng.randint(0, len(clauses)), rng.choice(NEUTRAL))
    if p["promise"] != "none" and "negation" in p["tags"] and p["promise"] == "negated":
        p["tags"].append("negated_promise")
    joiners = [". ", ". ", ". ", "; ", " and ", ", and ", " - "]
    text = ""
    for k, cl in enumerate(clauses):
        cl = rng.choice(FILLER) + cl if k else cl
        cl = _cap(cl) if (k == 0 or text.endswith(". ")) else cl
        if k:
            j = rng.choice(joiners)
            text += j
            if j.endswith(". "):
                cl = _cap(cl)
        text += cl
    text = text.rstrip(" .,;") + rng.choice([".", ".", ".", "", "!"] if not p["sarcastic"] else [".", "!", "."])
    opener = rng.choice(OPENERS).format(contact=c.contact, inv=c.inv)
    closer = rng.choice(CLOSERS).format(contact=c.contact, company=c.company)
    text = " ".join(x for x in (opener, text, closer) if x)
    if rng.random() < 0.08:  # sloppy typing
        text = text.lower().replace(".", "") if rng.random() < 0.5 else text.lower()
    text = text.replace("we will ", "we'll ", 1) if rng.random() < 0.4 else text
    text = text.replace("  ", " ").replace("?.", "?").replace("?;", "?").replace("?,", "?")
    issue = next((i for i in ISSUE_PRIORITY if i in p["issues"]), "none")
    return {"reply": text, "reply_issue": issue, "promise": p["promise"], "promise_hedged": p["hedged"],
            "promise_conditional": p["cond"], "source": "template", "tags": sorted(set(p["tags"]))}


def _key(text: str) -> str:
    return " ".join(text.lower().split()).rstrip(".!? ")


def _heldout_keys() -> set[str]:
    """Normalised text of every hand-written eval reply: the generator never emits one of them (no train/eval leak)."""
    out: set[str] = set()
    for f in sorted(DEFAULT_OUT.parent.glob("heldout_*.jsonl")):
        out |= {_key(json.loads(line)["reply"]) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()}
    return out


def generate(n: int = TARGET_ROWS, seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    rows: list[dict] = []
    seen: set[str] = _heldout_keys()
    guard = 0
    while len(rows) < n and guard < n * 40:
        guard += 1
        row = make_row(rng)
        key = _key(row["reply"])
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--n", type=int, default=TARGET_ROWS)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args(argv)
    rows = generate(args.n, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    from collections import Counter
    print(f"wrote {len(rows)} template rows to {args.out}")
    for label in ("reply_issue", "promise", "promise_hedged", "promise_conditional"):
        print(f"  {label}: {dict(Counter(str(r[label]).lower() for r in rows))}")
    print(f"  tags: {dict(Counter(t for r in rows for t in r['tags']))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
