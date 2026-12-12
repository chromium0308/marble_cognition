"""Sample data for every window kind (``marble-glass --gallery`` and the tests). Built through ``window_state``, the
same mapping the live window uses, so the gallery can't drift from the real schema."""
from __future__ import annotations

from .. import gaps
from ..models import INVOICE, PURCHASE, Action, CaseFacts, Proposal
from ..trust import Standing
from .state import Snapshot, window_state

_REPLY = "We are looking into this and expect to pay soon."
_INVOICE = CaseFacts(INVOICE, "INV-118", {"name": "Alder Studio", "reply": _REPLY})
_REMIND = Action("draft_reminder", {"body": "Hello Alder Studio, a friendly reminder."}, "Draft a reminder to Alder Studio")
_PROPOSAL = Proposal(_REMIND, 0.9, "No date in their reply, so a reminder, not a follow-up.", (f'reply: "{_REPLY}"',))
_FOLLOW = Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up for Mon 14 Dec")
_ROUTE = Action("route", {"queue": "Vendor review"}, "Route P-104 to Vendor review")
_STANDING = Standing("invoice:draft_reminder", 1, 3, 3, 3, False, False,
                     "When a reply has no date, draft a reminder")


def _view(mode: str, proposal: Proposal | None = None, **extra) -> dict:
    return {"mode": mode, "reason": proposal.rationale if proposal else "", "status": "", "ok": True,
            "question": (proposal.question if proposal else "") or "", "trust": [], **extra}


def _state(mode: str = "silent", proposal: Proposal | None = None, facts: CaseFacts | None = _INVOICE, **kw) -> dict:
    kw.setdefault("standing", _STANDING)
    return window_state(Snapshot(view=_view(mode, proposal), proposal=proposal, facts=facts, user_name="Alex",
                                 promote_streak=5, **kw))


def _samples() -> dict[str, dict]:
    hint_case = CaseFacts(INVOICE, "INV-204", {"name": "Fern Workshop"})
    hint = Proposal(_FOLLOW, 0.7, "INV-204 has a payment date.")
    both = CaseFacts(PURCHASE, "P-105", {"item": "Desk lamps", "total": 740, "budget": 600})
    question = Proposal(None, 0.4, "It's over budget (740 / 600) and the preferred vendor is inactive. Your demos only "
                        "ever had one of those at a time.", question="Which queue should this go to?")
    bank = Proposal(None, 0.35, "The reply raises an issue (bank details).",
                    ('reply: "Please use our new IBAN for this and future invoices."', "issue: bank_details"),
                    question="Verify with them by phone first?")
    card = gaps.ReviewCard(
        "E-302", "ready",
        (gaps.Step("Flag over limit 218 / 180", None, 0.9, "r", "Based on how you handled 6 similar hotel claims."),
         gaps.Step("Send to manager review", None, None, "r")),
        (gaps.FieldDiff("receipt", "", "E-302 → Manager review"),), (gaps.Check("Guardrails", True, "none hit"),),
        None, Proposal(Action("route", {"queue": "Manager review"}, "Route E-302 to Manager review"), 0.9,
                       "Over the hotel limit, so your manager decides."), "you were idle")
    half_done = gaps.ReviewCard("INV-311", "draft", (), (), (), "Which date should I use?",
                                Proposal(None, 0.2, "Two dates in the reply."), "you switched away")
    teach = {"stage": "learned", "lines": [], "demo_id": "P-102", "why_default": "",
             "rules": [{"text": "if the preferred vendor is inactive → Vendor review", "source": ["P-102", "P-104"]}],
             "questions": ["Not settled: over budget and inactive vendor. I'll ask."]}
    why_state = {**teach, "stage": "why", "lines": ["P-102 is routed to Vendor review. Want me to learn from it?"]}
    welcome = {"minutes": 26, "done": [(_REMIND, "INV-118", True), (_FOLLOW, "INV-204", True), (_ROUTE, "P-104", True),
                                       (Action("route", {"queue": "Purchasing"}, "Route P-101 to Purchasing"), "P-101", True),
                                       (_FOLLOW, "INV-215", False)]}
    offer = _state("offer", _PROPOSAL)
    out = {
        "dot": _state(),
        "pill": _state(away=True, open_count=3),
        "hint": _state("hint", hint, hint_case),
        "offer": offer,
        "ask": _state("ask", question, both, standing=None),
        "run": _state("act", _PROPOSAL, run=[(_REMIND, "INV-101"), (_FOLLOW, "INV-204")], run_elapsed_s=252),
        "undo": _state(undo=(_FOLLOW, "INV-204", 3600)),
        "stop": _state("ask", bank, CaseFacts(INVOICE, "INV-311", {"name": "Birch Studio"})),
        "welcome_back": _state("review", facts=_INVOICE, card=half_done, welcome=welcome,
                               undo=(_FOLLOW, "INV-204", 4000)),
        "teach": _state(teach=teach),
        "teach_why": _state(teach=why_state),
        "finish_for_you": _state("review", card.proposal, CaseFacts("expense-claims", "E-302", {}), card=card,
                                 your_steps=["Opened claim, checked receipt"]),
    }
    out["why"] = {**offer["explain"], "kind": "why"}
    out["dock"] = {"kind": "dock", "explain": offer["explain"]}
    return out


SAMPLES = _samples()
