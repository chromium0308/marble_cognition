"""Decider: at a branch point, propose the next action (with its details) or abstain with one focused question.

Public API
----------
- ``RuleDecider().propose(facts, state) -> Proposal``  deterministic rules; what the demo and CI run.
- ``LLMDecider(...)``  optional second opinion (``openai`` + ``OPENAI_API_KEY``). It can only make the answer stricter
  (turn an action into an ask); any error falls back to the rules.
- ``make_decider()``  best available decider. ``MARBLE_DECIDER=rules`` forces the rules.
- ``PURCHASE_RULES``  the ordered routing rules learned from the purchase demonstrations.

Invoice follow-up (facts.fields: id, name, reply, maybe status)
- No reply on screen -> abstain: "Read the latest reply first?".
- Reply raises something a person must handle (dispute, wrong amount, not received, already paid, asks for a copy,
  partial payment, new contact, bank details change, can't pay) -> abstain with a question specific to that issue.
- Reply names a concrete future date -> schedule_follow_up for the next business day after it.
  Weekday/day mismatch, ambiguous numerals, several dates, hedges ("hope to") lower confidence and add a question.
  A promised date already in the past -> abstain and ask.
- Otherwise (vague promise or no date) -> draft_reminder with a polite body naming the invoice and customer.

Purchase routing (facts.fields: id, item, total, budget, preferred, vendors=[{name, status}])
- Budget or vendor list not revealed yet (key absent: the person hasn't clicked "Check budget" / "Inspect vendors")
  -> abstain with no question, waiting=True and a "Waiting: ..." rationale; the policy stays silent. Only facts that
  are on screen but unreadable ("1.200", blank) get a question.
- Rules come from the operators' feedback in the four demonstrations; each cites its demos (see PURCHASE_RULES).
- Precedence when several fire: list order. Vendor review outranks Budget review because an inactive preferred vendor
  means the request can't be placed as written at all, and the total under review is that vendor's quote, which may
  change once a vendor is settled; budget review on a figure that may change is wasted work. The operator said
  "route for vendor review *before* substituting" (P-102). Because both demos only ever showed one problem at a time,
  a conflict is reported with low confidence and a question, so the policy asks rather than offers.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any, Callable

from .dates import DateMatch, find_dates, fmt_short, next_business_day
from .llm import model_override, openai_client
from .models import INVOICE, PURCHASE, Action, CaseFacts, Proposal, TrackerState

# --------------------------------------------------------------------------------------------------------------------
# Invoice
# --------------------------------------------------------------------------------------------------------------------

# Ordered: the first matching issue wins. Each: (id, patterns, question template). Patterns are case-insensitive.
ISSUES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("bank_details", (r"\bbank details\b", r"\baccount (?:number|details)\b", r"\bsort code\b", r"\biban\b",
                      r"\bnew bank\b"),
     "{name} mentions bank/account details for {id}. Verify that with them by phone before doing anything?"),
    ("already_paid", (r"\balready (?:been )?(?:paid|settled|transferred|sent)", r"\b(?:we|i)(?: have|'ve)? (?:paid|settled)\b",
                      r"\bpayment (?:was|has been|went) (?:sent|made|processed|out)", r"\bremittance\b",
                      r"\bcheck your (?:account|records|bank)\b", r"\bpaid (?:it |this )?(?:on|last|yesterday)\b",
                      # past-tense transfers: "Funds were transferred on Monday", "Payment went out this morning"
                      r"\b(?:funds|money|payment|transfer|it|cheque|check|bacs)\s+(?:was|were|has been|have been|went|got)\s+"
                      r"(?:sent|transferred|wired|paid|made|processed|out|released|remitted|posted)\b",
                      r"\b(?:we|i)(?:'ve| have)?\s+(?:sent|transferred|wired|remitted|released|posted)\s+"
                      r"(?:it|this|the (?:money|funds|payment|transfer|cheque)|money|funds|payment|a (?:transfer|cheque|payment))\b",
                      r"\b(?:we|i)(?:'ve| have)? (?:wired|transferred) (?:it|this)\b"),
     "{name} says {id} is already paid. Check the payment against the ledger before chasing?"),
    ("not_received", (r"\b(?:never|not|haven'?t|have not|didn'?t|did not|hasn'?t)\s+(?:yet\s+)?(?:received|got|gotten|seen)\b",
                      r"\bno record of\b", r"\bwhich invoice\b", r"\bcan'?t find (?:the|this|your) invoice\b"),
     "{name} says they never received {id}. Resend the invoice instead of a reminder?"),
    ("copy", (r"\b(?:send|resend|re-send|forward|email)\b[^.?!]{0,30}\b(?:copy|pdf|again)\b",
              r"\bcopy of (?:the |this |your )?invoice\b"),
     "{name} asks for a copy of {id}. Send the invoice again?"),
    ("wrong_amount", (r"\bwrong (?:amount|total|price|figure)\b", r"\b(?:amount|total|price|figure) (?:is|looks|seems) (?:wrong|incorrect|off|too high)\b",
                      r"\bovercharg", r"\bcharged (?:us )?twice\b", r"\bdouble[- ]charged\b", r"\bdifferent amount\b",
                      r"\bshould (?:only )?be (?:£|\$|€)?\d", r"\bquoted (?:us )?(?:£|\$|€)?\d"),
     "{name} questions the amount on {id}. Review the invoice amount with them?"),
    ("dispute", (r"\bdisput", r"\bdisagree", r"\bincorrect\b", r"\bnot correct\b", r"\berror\b", r"\bmistake\b",
                 r"\bdiscrepanc", r"\bdoes(?:n'?t| not) match\b", r"\bnot what we (?:agreed|ordered)\b",
                 r"\bdid(?:n'?t| not) order\b", r"\brefund\b", r"\bcredit note\b", r"\bcancel", r"\bcomplain",
                 r"\bdamaged\b", r"\bfaulty\b", r"\bunhappy\b", r"\bwon'?t (?:be )?pay", r"\brefuse"),
     "{name} disputes {id}. Hold the reminder and review their concern?"),
    ("partial", (r"\bpartial", r"\bpart[- ]pay", r"\bin part\b", r"\bhalf\b", r"\binstal+ments?\b",
                 r"\bsplit (?:the |this )?payment\b", r"\bpay (?:some|part|a portion)\b", r"\bportion\b",
                 r"\b(?:the )?(?:rest|remainder|balance) (?:later|next)\b", r"\bpayment plan\b"),
     "{name} offers a partial payment on {id}. Accept the split, or ask for the full amount?"),
    ("contact_change", (r"\bnew (?:contact|address|email|accounts?|finance)\b", r"\bno longer (?:with|work|at|handl|responsib)",
                        r"\bleft the (?:company|business|team)\b", r"\bplease (?:contact|email|write to|direct)\b(?! (?:me|us)\b)",
                        r"\bplease send (?:it|this|future|invoices)[^.]{0,20} to\b",
                        r"\b(?:contact|email|reach) (?:our|my|the) (?:accounts|finance|colleague|manager)",
                        r"[\w.+-]+@[\w-]+\.[\w.]+", r"\bout of (?:the )?office\b", r"\bon (?:leave|holiday|maternity)\b"),
     "{name} points to a different contact for {id}. Update the contact before following up?"),
    ("cant_pay", (r"\bcan'?t pay\b", r"\bcannot pay\b", r"\bunable to pay\b", r"\bcash ?flow\b", r"\bfinancial difficult",
                  r"\binsolven", r"\bbankrupt", r"\badministration\b"),
     "{name} says they can't pay {id} right now. Escalate, or offer a payment plan?"),
)

VAGUE = (r"\bsoon\b", r"\bshortly\b", r"\blooking into\b", r"\bin due course\b", r"\bas soon as\b", r"\basap\b",
         r"\bin the coming (?:days|weeks)\b", r"\bnext week\b", r"\bnext month\b", r"\bwill (?:get back|revert|update)\b",
         r"\bprocessing\b", r"\bworking on\b", r"\bchecking\b", r"\bawaiting\b", r"\bwith (?:our|the) (?:accounts|finance)\b",
         r"\bapproval\b", r"\bpayment run\b")
HEDGE = (r"\bhope\b", r"\bhopefully\b", r"\btry\b", r"\baim\b", r"\bshould\b", r"\bmight\b", r"\bmay\b",
         r"\bprobably\b", r"\blikely\b", r"\bperhaps\b")
CONDITIONAL = (r"\bonce\b", r"\bif\b", r"\bunless\b", r"\bsubject to\b", r"\bpending\b", r"\bprovided\b",
               r"\bas long as\b", r"\bafter (?:we|our|the|approval)\b")


PAY_VERB = r"\b(?:pay|paying|paid|settle|settling|transfer|send (?:the )?(?:payment|money|funds)|clear (?:the|this|it))\b"
NEGATION = re.compile(r"\b(?:not|never|no longer|won'?t|wont|can'?t|cannot|unable|unlikely|don'?t|do not|"
                      r"doesn'?t|couldn'?t|wouldn'?t|shan'?t|isn'?t|aren'?t)\b", re.I)


def _negated(text: str, positions: list[int], window: int = 40) -> re.Match | None:
    """A negation word in the same clause, within ``window`` chars before any pay verb or date (first one found)."""
    for pos in sorted(positions):
        lo = max(0, pos - window)
        cuts = [m.end() for m in re.finditer(r"[,;:.!?]|\bbut\b", text[lo:pos])]
        clause_start = lo + (cuts[-1] if cuts else 0)
        m = NEGATION.search(text, clause_start, pos)
        if m:
            return m
    return None


def _first(patterns: tuple[str, ...], text: str) -> re.Match | None:
    best = None
    for p in patterns:
        m = re.search(p, text, re.I)
        if m and (best is None or m.start() < best.start()):
            best = m
    return best


def _sentence(text: str, pos: int) -> str:
    """The sentence containing pos (for evidence quotes)."""
    starts = [m.end() for m in re.finditer(r"[.!?]\s+", text[:pos])]
    s = starts[-1] if starts else 0
    m = re.search(r"[.!?](?:\s|$)", text[pos:])
    e = pos + m.end() if m else len(text)
    return text[s:e].strip()


def _today(facts: CaseFacts) -> date | None:
    try:
        return date.fromisoformat(facts.today)
    except (TypeError, ValueError):
        return None


def reminder_body(inv_id: str, name: str) -> str:
    return (
        f"Hello {name},\n\n"
        f"Thank you for your reply about invoice {inv_id}. Could you let us know the date you expect payment to be "
        f"made, so we can update our records?\n\n"
        f"If payment has already been sent, please ignore this note.\n\n"
        f"Kind regards,\nAccounts"
    )


def _abstain(conf: float, rationale: str, question: str, evidence: tuple[str, ...] = ()) -> Proposal:
    return Proposal(action=None, confidence=round(conf, 2), rationale=rationale, evidence=evidence, question=question)


def _decide_invoice(facts: CaseFacts) -> Proposal:
    f = facts.fields or {}
    inv_id = str(f.get("id") or facts.case_id or "this invoice")
    name = str(f.get("name") or "the customer")
    status = " ".join(str(f.get("status") or "").split())
    status = re.sub(r"^status:\s*", "", status, flags=re.I)
    if re.search(r"\bfollow-?up on\b|\breminder drafted\b|\bdrafted\b|\bscheduled\b", status, re.I):
        return _abstain(0.2, f"The case is already handled ('{status}').", f"Already handled: {status}. Change it?",
                        (f'status: "{status}"',))
    if re.search(r"\b(?<!un)paid\b|\bdisputed\b|\bwritten off\b|\bcancel", status, re.I):
        return _abstain(0.3, f"The case status reads '{status}', so a follow-up may not be needed.",
                        f"{inv_id} shows '{status}'. Follow up anyway?", (f'status: "{status}"',))

    reply = f.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        return _abstain(0.2, "The customer's latest reply isn't on screen yet, so there's nothing to decide from.",
                        "Read the latest reply first?")
    reply = " ".join(reply.split())
    fmt = {"id": inv_id, "name": name}

    for issue_id, patterns, question in ISSUES:
        m = _first(patterns, reply)
        if m:
            quote = _sentence(reply, m.start())
            return _abstain(0.35, f"The reply raises an issue ({issue_id.replace('_', ' ')}) that a person should handle.",
                            question.format(**fmt), (f'reply: "{quote}"', f"issue: {issue_id}"))

    today = _today(facts)
    if today is None:
        return _abstain(0.2, f"The desk date '{facts.today}' couldn't be read, so promised dates can't be checked.",
                        "What is today's date on the desk?")

    dates = find_dates(reply, today)
    neg = _negated(reply, [d.start for d in dates] + [m.start() for m in re.finditer(PAY_VERB, reply, re.I)])
    if neg:
        return _abstain(0.3, "The reply negates the payment or the date, so there's no promise to schedule against.",
                        f"{name} wrote \"{_sentence(reply, neg.start())}\". Is there a date they will pay {inv_id} by?",
                        (f'reply: "{_sentence(reply, neg.start())}"', "issue: negated_promise"))
    future = [d for d in dates if d.date >= today]
    past = [d for d in dates if d.date < today]
    vague = _first(VAGUE, reply)

    if past and not future:
        p = past[0]
        if vague:
            return _reminder(inv_id, name, reply, vague, 0.55,
                             extra=f" The reply also mentions {fmt_short(p.date)}, which has passed.",
                             question=f"The reply mentions {fmt_short(p.date)} (already past). Draft a reminder?",
                             more_evidence=(f'reply: "{p.phrase}"',))
        return _abstain(0.3, f"The reply's date ({fmt_short(p.date)}) is already in the past (today is {fmt_short(today)}).",
                        f"{name} named {fmt_short(p.date)}, which has passed. Was {inv_id} paid, or should I chase?",
                        (f'reply: "{_sentence(reply, p.start)}"',))

    if future:
        return _follow_up(inv_id, name, reply, today, future)

    if vague:
        return _reminder(inv_id, name, reply, vague, 0.85)
    return _reminder(inv_id, name, reply, None, 0.65,
                     question=f"{name}'s reply has no payment date. Draft a reminder for {inv_id}?")


def _reminder(inv_id: str, name: str, reply: str, vague: re.Match | None, conf: float, extra: str = "",
              question: str | None = None, more_evidence: tuple[str, ...] = ()) -> Proposal:
    if vague:
        rationale = f"The reply promises payment without a date ('{vague.group(0)}'), so a reminder asks for one.{extra}"
        ev = (f'reply: "{_sentence(reply, vague.start())}"',)
    else:
        rationale = f"The reply gives no payment date, so a reminder asks for one.{extra}"
        ev = (f'reply: "{reply}"',)
    return Proposal(
        action=Action("draft_reminder", {"body": reminder_body(inv_id, name)}, f"Draft reminder to {name}"),
        confidence=round(conf, 2), rationale=rationale, evidence=ev + more_evidence, question=question)


def _follow_up(inv_id: str, name: str, reply: str, today: date, future: list[DateMatch]) -> Proposal:
    distinct = sorted({d.date for d in future})
    pick = next(d for d in future if d.date == distinct[-1])  # several dates: the latest is the real promise
    conf = 0.9 if pick.explicit else 0.85
    questions: list[str] = []
    notes: list[str] = []
    window = reply[max(0, pick.start - 60): pick.start]

    if any("weekday mismatch" in i for i in pick.issues):
        conf = min(conf, 0.45)
        questions.append(f"{name} wrote '{pick.phrase}', but {pick.date.day} {pick.date.strftime('%B')} is a "
                         f"{pick.date.strftime('%A')}. Which day did they mean?")
        notes.append("the weekday and the date disagree")
    elif pick.issues:
        conf = min(conf, 0.6)
        questions.append(f"{pick.issues[0][0].upper()}{pick.issues[0][1:]}. Which did {name} mean?")
        notes.append("the date is ambiguous")
    if len(distinct) > 1:
        conf = min(conf, 0.55)
        questions.append(f"The reply mentions {', '.join(fmt_short(d) for d in distinct)}. Follow up after "
                         f"{fmt_short(pick.date)}?")
        notes.append("several dates are mentioned")
    if _first(CONDITIONAL, window) or _first(CONDITIONAL, _sentence(reply, pick.start)):
        conf = min(conf, 0.6)
        questions.append(f"The promise is conditional. Schedule the follow-up anyway?")
        notes.append("the promise is conditional")
    elif _first(HEDGE, window):
        conf -= 0.15
        notes.append("the promise is hedged")
    if (pick.date - today).days > 90:
        conf = min(conf, 0.55)
        questions.append(f"{fmt_short(pick.date)} is over three months away. Schedule that far out?")
        notes.append("the date is far off")

    fu = next_business_day(pick.date)
    rationale = (f"Reply promises payment on {fmt_short(pick.date)}, so follow up the next business day, "
                 f"{fmt_short(fu)}.")
    if notes:
        rationale = rationale[:-1] + f" (lower confidence: {', '.join(notes)})."
    return Proposal(
        action=Action("schedule_follow_up", {"date": fu.isoformat()}, f"Schedule follow-up for {fmt_short(fu)}"),
        confidence=round(max(0.05, conf), 2), rationale=rationale,
        evidence=(f'reply: "{pick.phrase}"', f'sentence: "{_sentence(reply, pick.start)}"'),
        question=" ".join(questions) or None)


# --------------------------------------------------------------------------------------------------------------------
# Purchase
# --------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PurchaseFacts:
    id: str
    item: str
    total: float | None
    budget: float | None
    preferred: str | None
    preferred_status: str  # "active" | "inactive" | "missing" (not in the vendor list) | "unknown"
    alternates: tuple[str, ...]  # other vendors that are active
    problems: tuple[str, ...]  # facts we couldn't read


@dataclass(frozen=True)
class RoutingRule:
    id: str
    queue: str
    predicate: Callable[[PurchaseFacts], bool]
    rationale: str  # str.format template over PurchaseFacts fields + money()
    source: tuple[str, ...]  # demonstration ids the rule was learned from
    confidence: float = 0.9


def _money(x: float | None) -> str:
    return "?" if x is None else (f"{x:,.0f}" if float(x).is_integer() else f"{x:,.2f}")


# Order = precedence (see module docstring). Learned from operator_feedback:
#   P-101 "Within budget and the preferred supplier is active. Use Purchasing."
#   P-102 "The preferred vendor is inactive. Route for vendor review before substituting."
#   P-103 "The request exceeds available budget. Request budget review."
#   P-104 "An active alternative is not approval to switch vendors. Ask vendor review."
PURCHASE_RULES: tuple[RoutingRule, ...] = (
    RoutingRule(
        "preferred_inactive", "Vendor review", lambda p: p.preferred_status == "inactive",
        "The preferred vendor {preferred} is inactive; route to vendor review and don't switch to an active "
        "alternate{alts}.", ("P-102", "P-104")),
    RoutingRule(
        "preferred_missing", "Vendor review", lambda p: p.preferred_status == "missing",
        "The preferred vendor {preferred} isn't in the vendor list, so it can't be confirmed active; route to vendor "
        "review rather than pick another vendor{alts}.", ("P-102", "P-104"), confidence=0.75),
    RoutingRule(
        "over_budget", "Budget review",
        lambda p: p.total is not None and p.budget is not None and p.total > p.budget,
        "The total {total} exceeds the remaining budget {budget}; route to budget review.", ("P-103",)),
    RoutingRule(
        "clear", "Purchasing",
        lambda p: p.total is not None and p.budget is not None and p.total <= p.budget and p.preferred_status == "active",
        "The total {total} is within the budget {budget} and the preferred vendor {preferred} is active; route to "
        "Purchasing.", ("P-101",)),
)


def _parse_money(v: Any) -> float | None:
    """Parse a money amount, refusing anything whose decimal separator is ambiguous.

    Unambiguous: "1200", "1,200.50" / "1,234,567" (comma thousands), "1.200,50" / "1.234.567" (dot thousands),
    "12.5" / "12,50" (1-2 decimals), and "1,200" / "€1,200": with no "." anywhere, a comma before exactly three
    digits is a thousands separator (a decimal comma has one or two digits, like "12,5"). "1.200" is refused: it could
    be 1.2 or 1200.
    """
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        x = float(v)
        return x if x == x and abs(x) != float("inf") and x >= 0 else None
    if not isinstance(v, str):
        return None
    s = re.sub(r"£|\$|€|\b(?:GBP|USD|EUR)\b|\s", "", v, flags=re.I)
    if re.fullmatch(r"\d+", s):
        return float(s)
    if re.fullmatch(r"\d+[.,]\d{1,2}", s):
        return float(s.replace(",", "."))
    if re.fullmatch(r"\d{1,3},\d{3}", s):  # "1,200" with no "." anywhere: thousands
        return float(s.replace(",", ""))
    if re.fullmatch(r"\d{1,3}\.\d{3}", s):  # "1.200": 1.2 or 1200? refuse
        return None
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", s):
        return float(s.replace(",", ""))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", s):
        return float(s.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d+\.\d+", s):
        return float(s)
    return None


parse_money = _parse_money  # public name: the desk reader uses the same rules


def _status(s: Any) -> str:
    """Exactly "active" / "inactive" (case-insensitive, trimmed); anything else ("Active - contract expired") is unknown."""
    s = " ".join(str(s or "").split()).lower()
    return s if s in ("active", "inactive") else "unknown"


def _unreadable_money(what: str, fields: dict[str, Any], key: str) -> str:
    """'the budget (blank)' / "the total ('1.200' could be 1.2 or 1200)": what we saw, never a bare None."""
    if key not in fields:
        return f"{what} (not on screen)"
    raw = fields[key]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return f"{what} (blank)"
    if isinstance(raw, str) and re.fullmatch(r"\D*\d{1,3}\.\d{3}\D*", raw.strip()):
        n = re.sub(r"[^\d.]", "", raw)
        return f"{what} ('{raw.strip()}' could be {float(n):g} or {n.replace('.', '')})"
    return f"{what} ('{raw}' isn't a clear amount)"


# Facts the purchase desk reveals only after a click. Absent from CaseFacts = not revealed yet (not unreadable).
REVEALED_BY: dict[str, tuple[str, str]] = {
    "budget": ("the budget", "Check budget"),
    "vendors": ("the vendor list", "Inspect vendors"),
}
WAITING = "Waiting:"  # rationale prefix shown to the person; policy.is_waiting reads Proposal.waiting, not this text


def not_revealed(facts: CaseFacts) -> list[str]:
    """Keys of REVEALED_BY that aren't on screen yet for a purchase case (empty for other workflows)."""
    if facts.workflow_id != PURCHASE:
        return []
    return [k for k in REVEALED_BY if k not in (facts.fields or {})]


def waiting_proposal(facts: CaseFacts, keys: list[str]) -> Proposal:
    """Abstain with no question: the next obvious click reveals what we need, so asking would be noise."""
    whats = [REVEALED_BY[k][0] for k in keys]
    verb = "isn't" if len(whats) == 1 else "aren't"
    clicks = " and ".join(f"'{REVEALED_BY[k][1]}'" for k in keys)
    return Proposal(None, 0.0, f"{WAITING} {' and '.join(whats)} {verb} on screen yet",
                    (f"not revealed yet: {clicks}",), question=None, waiting=True)


def parse_purchase(fields: dict[str, Any], case_id: str) -> PurchaseFacts:
    problems: list[str] = []
    total, budget = _parse_money(fields.get("total")), _parse_money(fields.get("budget"))
    if total is None:
        problems.append(_unreadable_money("the total", fields, "total"))
    if budget is None:
        problems.append(_unreadable_money("the budget", fields, "budget"))
    preferred = fields.get("preferred")
    preferred = str(preferred).strip() if preferred else None
    vendors = fields.get("vendors")
    if not isinstance(vendors, list):
        problems.append("vendor list")
        vendors = []
    pstatus, alts, seen = "missing", [], []
    for v in vendors:
        if not isinstance(v, dict) or not v.get("name"):
            continue
        st = _status(v.get("status"))
        if preferred and " ".join(str(v["name"]).split()).lower() == " ".join(preferred.split()).lower():
            seen.append(st)
        elif st == "active":
            alts.append(str(v["name"]))
    if seen:
        pstatus = seen[0] if len(set(seen)) == 1 else "unknown"
        if len(set(seen)) > 1:
            problems.append(f"{preferred} (listed {len(seen)} times with different statuses)")
    if preferred is None:
        pstatus = "unknown"
        problems.append("preferred vendor")
    elif pstatus == "unknown" and len(set(seen)) <= 1:
        problems.append(f"status of {preferred}")
    if not vendors and "vendor list" not in problems:
        problems.append("vendor list (empty)")
        pstatus = "unknown" if preferred is None else pstatus
    return PurchaseFacts(str(fields.get("id") or case_id), str(fields.get("item") or ""), total, budget, preferred,
                         pstatus, tuple(alts), tuple(problems))


@lru_cache(maxsize=1)
def demo_feedback() -> dict[str, str]:
    """{demo id: operator_feedback} from the purchase demonstrations; empty if the data isn't available."""
    try:
        from .traces import load_all
        _, rollouts = load_all()[PURCHASE]
        return {r.id: r.operator_feedback for r in rollouts if r.operator_feedback}
    except Exception:  # data missing in a deployed build: rules still work, evidence just cites ids
        return {}


def _join(items: tuple[str, ...]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _decide_purchase(facts: CaseFacts) -> Proposal:
    if hidden := not_revealed(facts):
        return waiting_proposal(facts, hidden)
    p = parse_purchase(facts.fields or {}, facts.case_id)
    if p.problems:  # never route on facts we couldn't read cleanly
        missing = _join(p.problems)
        return _abstain(0.25, f"Couldn't read {missing} cleanly, so no routing rule is applied.",
                        f"I couldn't read {missing} for {p.id}. Which queue should it go to?",
                        (f"unreadable: {missing}",))
    fired = [r for r in PURCHASE_RULES if r.predicate(p)]
    fb = demo_feedback()
    alts = f" ({', '.join(p.alternates)} is active but not approved)" if p.alternates else ""
    ctx = {"preferred": p.preferred, "total": _money(p.total), "budget": _money(p.budget), "alts": alts}
    fact_ev = (f"total {_money(p.total)} vs budget {_money(p.budget)}",
               f"preferred {p.preferred}: {p.preferred_status}")

    if not fired:
        missing = _join(p.problems) or "the request"
        return _abstain(0.25, f"Couldn't read {missing}, so no routing rule applies.",
                        f"I couldn't read {missing} for {p.id}. Which queue should it go to?", fact_ev)

    rule = fired[0]
    queues = list(dict.fromkeys(r.queue for r in fired))
    conf = rule.confidence
    question = None
    rationale = rule.rationale.format(**ctx)
    if len(queues) > 1:
        conf = 0.55
        others = [r for r in fired if r.queue != rule.queue]
        rationale += (f" Also {others[0].id.replace('_', ' ')} ({others[0].queue}); {rule.queue} goes first because "
                      f"the vendor must be settled before the total can be reviewed.")
        question = (f"{p.id} is over budget and its preferred vendor isn't active. Route to {rule.queue} first, "
                    f"or {', '.join(q for q in queues if q != rule.queue)}?")
    elif rule.id == "clear" and p.total == p.budget:
        conf = 0.8  # on the boundary: "exceeds" (P-103) is strict, but it's worth a glance
        rationale += " (The total equals the budget exactly; only exceeding it needs review.)"

    demo_ev = tuple(f'{d}: "{fb[d]}"' if d in fb else d for r in fired for d in r.source)
    return Proposal(
        action=Action("route", {"queue": rule.queue}, f"Route {p.id} to {rule.queue}"),
        confidence=round(conf, 2), rationale=rationale,
        evidence=tuple(dict.fromkeys(fact_ev + tuple(f"rule {r.id}" for r in fired) + demo_ev)),
        question=question)


# --------------------------------------------------------------------------------------------------------------------
# Deciders
# --------------------------------------------------------------------------------------------------------------------

class RuleDecider:
    """Deterministic decider. Never raises: anything unexpected becomes an abstain with a question."""

    def __init__(self, *, learned_purchase: bool = False) -> None:
        self.learned_purchase = learned_purchase

    def propose(self, facts: CaseFacts, state: TrackerState | None = None) -> Proposal:
        try:
            if facts.workflow_id == INVOICE:
                return _decide_invoice(facts)
            if facts.workflow_id == PURCHASE:
                if self.learned_purchase:
                    from .learn.team import propose_purchase

                    return propose_purchase(facts)
                return _decide_purchase(facts)
            return _abstain(0.1, f"Unknown workflow '{facts.workflow_id}'.", "What should happen next here?")
        except Exception as e:  # pragma: no cover - defensive
            return _abstain(0.1, f"Couldn't read the case ({type(e).__name__}).",
                            f"I couldn't read {facts.case_id}. What should happen next?")


LLM_SYSTEM = (
    "You review a proposed next step for a back-office workflow. You may only AGREE, or ABSTAIN if a careful human "
    "should be asked first (dispute, ambiguity, missing facts, anything the proposal overlooks). Reply with JSON: "
    '{"decision": "agree" | "abstain", "question": "<one short question for the person, if abstaining>", '
    '"reason": "<one sentence>"}'
)


def llm_available() -> bool:
    if not os.environ.get("OPENAI_API_KEY"):
        return False
    try:
        import openai  # noqa: F401
    except Exception:
        return False
    return True


class LLMDecider:
    """Rules first, then an LLM second opinion that can only make the answer stricter (action -> ask).

    ``client`` may be injected (tests use a fake); otherwise an ``openai.OpenAI`` client is created lazily.
    """

    def __init__(self, rules: RuleDecider | None = None, client: Any = None, model: str | None = None,
                 timeout: float = 10.0):
        self.rules = rules or RuleDecider()
        self._client = client
        self.model = model or model_override() or os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
        self.timeout = timeout

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = openai_client(timeout=self.timeout)
        return self._client

    def _review(self, facts: CaseFacts, base: Proposal) -> dict:
        assert base.action is not None
        user = json.dumps({
            "workflow": facts.workflow_id, "today": facts.today, "facts": facts.fields,
            "proposal": {"kind": base.action.kind, "params": base.action.params, "rationale": base.rationale},
        }, default=str)
        resp = self._get_client().chat.completions.create(
            model=self.model, temperature=0, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": LLM_SYSTEM}, {"role": "user", "content": user}])
        return json.loads(resp.choices[0].message.content)

    def propose(self, facts: CaseFacts, state: TrackerState | None = None) -> Proposal:
        base = self.rules.propose(facts, state)
        if base.action is None:
            return base  # already the strictest answer
        try:
            verdict = self._review(facts, base)
        except Exception:
            return base
        return merge_stricter(base, verdict)


def merge_stricter(base: Proposal, verdict: Any) -> Proposal:
    """Apply an LLM verdict to a rules proposal. Only 'abstain' changes anything; it never adds or swaps an action."""
    if not isinstance(verdict, dict) or str(verdict.get("decision", "")).lower() != "abstain" or base.action is None:
        return base
    q = str(verdict.get("question") or "").strip() or base.question or f"Should I {base.action.label.lower()}?"
    reason = str(verdict.get("reason") or "").strip()
    return Proposal(
        action=None, confidence=round(min(base.confidence, 0.4), 2),
        rationale=f"Rules suggested '{base.action.label}', but a second review flagged it" + (f": {reason}" if reason else "."),
        evidence=base.evidence + ("llm review: abstain",), question=q[:300])


def make_decider() -> RuleDecider | LLMDecider:
    """Choose rules, the offline learned-purchase pilot, or an available LLM second opinion."""
    mode = os.environ.get("MARBLE_DECIDER", "").lower()
    if mode == "learned-purchase":
        return RuleDecider(learned_purchase=True)
    if mode != "rules" and llm_available():
        return LLMDecider()
    return RuleDecider()
