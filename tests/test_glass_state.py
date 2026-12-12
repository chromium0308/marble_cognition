"""Marble Glass: which of the kit's window shapes the agent's state takes (pure mapping, no browser)."""
from __future__ import annotations

import pytest

from marble_cognition import gaps
from marble_cognition.desktop.state import Snapshot, guardrail_of, window_state
from marble_cognition.models import INVOICE, PURCHASE, Action, CaseFacts, Proposal
from marble_cognition.trust import Standing

FOLLOW = Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up for Mon 14 Dec")
FACTS = CaseFacts(INVOICE, "INV-204", {"name": "Fern Workshop", "reply": "We will pay on Friday 11 December."})
GOOD = Proposal(FOLLOW, 0.95, "Reply names Fri 11 Dec", ('reply: "We will pay on Friday 11 December."',))
BANK = Proposal(None, 0.35, "The reply raises an issue (bank details) that a person should handle.",
                ('reply: "Please use our new IBAN."', "issue: bank_details"),
                question="Fern Workshop mentions bank/account details for INV-204. Verify that first?")


def snap(mode="silent", proposal=None, **kw):
    view = {"mode": mode, "label": proposal.action.label if proposal and proposal.action else "", "reason": "because",
            "question": (proposal.question if proposal else "") or "", "status": "", "ok": True, "undo": False,
            "card": None, "trust": [], **kw.pop("view", {})}
    kw.setdefault("facts", FACTS)
    return Snapshot(view=view, proposal=proposal, **kw)


def card(kind="ready", proposal=GOOD, question=None):
    return gaps.ReviewCard("INV-204", kind, (gaps.Step("Schedule follow-up for Mon 14 Dec", None, 0.95, "r"),
                                             gaps.Step("Verify the result on screen", None, None, "r")),
                           (gaps.FieldDiff("date", "", "2026-12-14"),), (gaps.Check("Guardrails", True, "none hit"),),
                           question, proposal, "you switched away")


def test_working_is_a_dot():
    assert window_state(snap())["kind"] == "presence"
    assert window_state(snap())["variant"] == "dot"


def test_stepping_away_widens_the_dot_into_a_pill_with_a_count():
    s = window_state(snap(away=True, open_count=3))
    assert (s["kind"], s["variant"], s["title"]) == ("presence", "pill", "3 things I can take")
    assert window_state(snap(away=True, open_count=1))["title"] == "1 thing I can take"
    assert window_state(snap(away=True, open_count=0))["variant"] == "dot"  # nothing to pick up: stay a dot


def test_low_trust_guess_is_a_hint_under_70_characters():
    s = window_state(snap("hint", GOOD))
    assert s["kind"] == "hint" and "INV-204" in s["text"] and len(s["text"]) <= 70


def test_offer_names_the_case_shows_the_quote_and_one_primary():
    s = window_state(snap("offer", GOOD))
    assert s["kind"] == "offer" and s["case"] == "INV-204"
    assert s["title"].endswith("?") and "Fern Workshop" in s["title"]
    assert s["quote"] == "We will pay on Friday 11 December."
    assert s["why"] == "Reply names Fri 11 Dec" and s["accept"] == "Schedule it"


def test_offer_tag_shows_the_persons_rung():
    standing = Standing("k", 1, 2, 2, 2, False, False)
    assert window_state(snap("offer", GOOD, standing=standing, promote_streak=3))["tag"] == "Offer · 2/3"
    assert window_state(snap("offer", GOOD))["tag"] == "Offer"


def test_ask_with_a_concrete_action_preselects_yes():
    s = window_state(snap("ask", GOOD))
    assert s["kind"] == "ask" and s["chips"][0] == {"label": "Yes, do it", "send": "yes", "selected": True}
    assert s["input"] is True


def test_ask_without_an_action_offers_the_desks_queues_and_preselects_nothing():
    facts = CaseFacts(PURCHASE, "P-105", {"item": "Desk lamps", "total": 740, "budget": 600})
    p = Proposal(None, 0.4, "Over budget and the preferred vendor is inactive", question="Which queue should this go to?")
    s = window_state(snap("ask", p, facts=facts))
    assert [c["send"] for c in s["chips"]] == ["Vendor review", "Budget review", "Purchasing"]
    assert not any(c["selected"] for c in s["chips"])
    assert s["title"] == "Which queue should this go to?"


@pytest.mark.parametrize("issue", ["bank_details", "already_paid", "wrong_amount", "dispute"])
def test_guardrail_issues_are_stop_not_ask(issue):
    p = Proposal(None, 0.35, "r", ('reply: "x"', f"issue: {issue}"), question="q?")
    assert guardrail_of(p) == issue
    assert window_state(snap("ask", p))["kind"] == "stop"


def test_pinned_stop_is_stop_and_ordinary_questions_are_not():
    assert guardrail_of(Proposal(None, 0.0, "r", ("pinned stop bank_details",), question="q?")) == "bank_details"
    partial = Proposal(None, 0.35, "r", ('reply: "x"', "issue: partial"), question="q?")
    assert guardrail_of(partial) is None
    assert window_state(snap("ask", partial))["kind"] == "ask"


def test_stop_quotes_the_reply_and_has_no_choices():
    s = window_state(snap("ask", BANK))
    assert s["quote"] == "Please use our new IBAN." and s["case"] == "INV-204"
    assert "chips" not in s and "accept" not in s


def test_after_a_write_the_undo_pill_counts_down():
    s = window_state(snap(undo=(FOLLOW, "INV-204", 4200)))
    assert (s["kind"], s["can_undo"], s["remaining_ms"]) == ("undo", True, 4200)
    assert s["text"] == "Follow-up set for Mon 14 Dec" and s["case"] == "INV-204"


def test_a_write_with_no_undo_path_says_done_without_an_undo_button():
    s = window_state(snap(view={"status": "Done · verified: P-104 → Vendor review · can't undo"},
                          done_now=(Action("route", {"queue": "Vendor review"}, "Route P-104"), "P-104")))
    assert (s["kind"], s["can_undo"], s["text"]) == ("undo", False, "Routed to Vendor review")


def test_several_do_steps_in_a_row_are_a_run():
    s = window_state(snap("act", GOOD, run=[(Action("draft_reminder", {"body": "b"}, "Draft"), "INV-118")],
                          run_elapsed_s=252))
    assert s["kind"] == "run" and s["caption"] == "Working · 2 of 2" and s["elapsed"] == "04:12"
    assert [r["state"] for r in s["rows"]] == ["done", "now"]


def test_one_do_step_on_its_own_is_not_a_run():
    assert window_state(snap("act", GOOD))["kind"] == "undo"


def test_a_half_done_case_is_finish_for_you():
    s = window_state(snap("review", GOOD, card=card(), your_steps=["Read latest reply"]))
    assert s["kind"] == "finish_for_you" and s["case"] == "INV-204"
    assert [(r["state"], r.get("who")) for r in s["rows"]][:2] == [("done", "you"), ("now", "next")]
    assert [b["choice"] for b in s["buttons"]] == ["merge", "checkout", "close"]
    assert s["buttons"][0]["primary"] is True


def test_a_draft_card_asks_its_question_and_can_only_be_left():
    s = window_state(snap("review", card=card("draft", Proposal(None, 0.2, "r", question="Which date?"),
                                              "Which date?")))
    assert s["kind"] == "finish_for_you" and s["question"] == "Which date?"
    assert [b["choice"] for b in s["buttons"]] == ["close"]


def test_a_draft_card_blocked_by_a_guardrail_is_stop():
    assert window_state(snap("review", card=card("draft", BANK, BANK.question)))["kind"] == "stop"


def test_coming_back_after_marble_did_things_is_welcome_back():
    welcome = {"minutes": 26, "done": [(FOLLOW, "INV-204", True)]}
    s = window_state(snap("review", GOOD, card=card(), welcome=welcome))
    assert s["kind"] == "welcome_back" and s["caption"] == "While you were away · 26 min"
    assert s["stats"] == {"done": 1, "needs": 1, "left": 0}
    assert [r["icon"] for r in s["rows"]] == ["warn", "ok"]  # needs-you first
    assert s["accept"] == "Keep all" and s["open_case"] == "INV-204"


def test_teaching_shows_the_learned_rule_and_its_demos():
    teach = {"stage": "learned", "lines": ["Learned: x"], "demo_id": "P-102", "why_default": "",
             "rules": [{"text": "if the preferred vendor is inactive → Vendor review", "source": ["P-102"]}],
             "questions": ["Two dates: I'll ask."]}
    s = window_state(snap(teach=teach))
    assert s["kind"] == "teach" and s["caption"] == "New rule · from 1 demo"
    assert "Vendor review" in s["rule"] and s["tag"] == "Starts at Ask"
    assert [r["icon"] for r in s["rows"]] == ["ok", "warn"]


def test_the_undo_ring_comes_before_the_teach_card():
    teach = {"stage": "why", "lines": ["P-102 is routed. Learn?"], "demo_id": "P-102", "rules": [], "questions": [],
             "why_default": ""}
    assert window_state(snap(teach=teach, undo=(FOLLOW, "INV-204", 4000)))["kind"] == "undo"
    assert window_state(snap(teach=teach))["stage"] == "why"


def test_paused_is_a_dot_whatever_the_agent_thinks():
    s = window_state(snap("offer", GOOD, paused=True))
    assert (s["kind"], s["variant"], s["paused"]) == ("presence", "dot", True)


def test_the_why_panel_is_carried_by_every_window_and_names_the_person():
    standing = Standing("k", 1, 2, 2, 2, False, False, "when a reply names a date → follow up")
    why = window_state(snap("offer", GOOD, standing=standing, user_name="Alex", promote_streak=3))["explain"]
    assert why["title"] == "when a reply names a date → follow up" and why["rung"] == 1
    assert why["tag"] == "Alex's trust" and "2 approvals" in why["text"] and "1 more in a row moves it to Do" in why["text"]
    assert "because" in why["reason"] and why["guardrail"]


def test_a_failed_action_is_said_out_loud():
    s = window_state(snap(view={"status": "Not done: the receipt never showed", "ok": False}))
    assert s["kind"] == "hint" and "Not done" in s["text"]
