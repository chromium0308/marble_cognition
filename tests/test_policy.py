import itertools

import pytest

from marble_cognition.models import INVOICE, Action, Activity, Mode, Phase, Proposal, TrackerState
from marble_cognition.policy import (
    DEFAULT_QUESTION,
    IDLE_BEFORE_OFFER_MS,
    MAX_DISMISSALS_PER_CASE,
    OFFER_CONFIDENCE,
    TRUST_MAX_BUMP,
    TYPING_QUIET_MS,
    PolicyConfig,
    QuietPolicy,
)

SCHEDULE = Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up for Mon 14 Dec")
NEXT = Action("route", {"queue": "next"}, "Open next case: INV-204")


def st(phase: Phase, **kw) -> TrackerState:
    return TrackerState(workflow_id=INVOICE, phase=phase, case_id="INV-118", **kw)


def act(key=None, ptr=5000, focused=False, now=100_000, **kw) -> Activity:
    return Activity(now_ms=now, ms_since_keystroke=key, ms_since_pointer=ptr, focused_editable=focused, **kw)


def prop(conf=0.92, action=SCHEDULE, question=None, rationale="Reply names a date (Fri 11 Dec)") -> Proposal:
    return Proposal(action=action, confidence=conf, rationale=rationale, question=question)


P = QuietPolicy()


# --- hard invariant ---------------------------------------------------------------------------------------------
def test_sweep_never_interrupts_someone_working():
    keys = [None, 0, 1, 800, TYPING_QUIET_MS - 1, TYPING_QUIET_MS, 10_000]
    ptrs = [None, 0, 500, IDLE_BEFORE_OFFER_MS, 60_000]
    proposals = [None, prop(0.99), prop(0.5), prop(0.99, action=None, question="Dispute?"), prop(1.0, action=NEXT)]
    counts = [(0, 0, 0), (1, 0, 5), (0, 10, 0), (5, 5, 5)]
    configs = [PolicyConfig(), PolicyConfig(typing_quiet_ms=500, idle_before_offer_ms=0, offer_confidence=0.1)]
    checked = 0
    for phase, key, ptr, focused, p, (dc, dt, at), cfg in itertools.product(
        list(Phase), keys, ptrs, [False, True], proposals, counts, configs
    ):
        a = act(key=key, ptr=ptr, focused=focused, dismissals_this_case=dc, dismissals_total=dt, accepts_total=at)
        n = QuietPolicy(cfg).decide(st(phase), a, p)
        assert n.reason.strip()
        must_be_quiet = (
            phase == Phase.ACTING or focused or (key is not None and key < cfg.typing_quiet_ms)
        )
        if must_be_quiet:
            assert n.mode == Mode.SILENT, (phase, key, ptr, focused, p, dc, cfg)
            assert n.reason.startswith("Quiet")
        checked += 1
    assert checked > 5000


def test_typing_reason_has_the_number():
    n = P.decide(st(Phase.AT_DECISION), act(key=800, ptr=5000), prop())
    assert n.mode == Mode.SILENT and n.reason == "Quiet: you typed 0.8 s ago"


def test_focused_and_acting_reasons():
    assert "text field" in P.decide(st(Phase.AT_DECISION), act(focused=True), prop()).reason
    assert P.decide(st(Phase.ACTING), act(), prop()).mode == Mode.SILENT


# --- IDLE / DONE ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("phase", [Phase.IDLE, Phase.DONE])
def test_between_cases_silent_without_proposal(phase):
    assert P.decide(st(phase), act(), None).mode == Mode.SILENT
    assert P.decide(st(phase), act(), prop(action=None)).mode == Mode.SILENT


@pytest.mark.parametrize("phase", [Phase.IDLE, Phase.DONE])
def test_between_cases_offers_next_case(phase):
    n = P.decide(st(phase), act(ptr=3000), prop(1.0, action=NEXT))
    assert n.mode == Mode.OFFER and "INV-204" in n.reason and "100%" in n.reason
    assert n.proposal is not None


def test_between_cases_waits_for_pause_and_confidence():
    assert P.decide(st(Phase.DONE), act(ptr=200), prop(1.0, action=NEXT)).mode == Mode.SILENT
    n = P.decide(st(Phase.DONE), act(ptr=3000), prop(0.5, action=NEXT))
    assert n.mode == Mode.SILENT and "50%" in n.reason


# --- IN_TASK ----------------------------------------------------------------------------------------------------
def test_in_task_silent_by_default():
    assert P.decide(st(Phase.IN_TASK), act(ptr=2000), prop(0.99)).mode == Mode.SILENT
    assert P.decide(st(Phase.IN_TASK), act(ptr=60_000), None).mode == Mode.SILENT
    assert P.decide(st(Phase.IN_TASK), act(ptr=60_000), prop(0.85)).mode == Mode.SILENT


def test_in_task_hint_when_stuck_and_confident():
    n = P.decide(st(Phase.IN_TASK), act(ptr=5000), prop(0.95))
    assert n.mode == Mode.HINT and "5.0 s" in n.reason and "95%" in n.reason


# --- AT_DECISION ------------------------------------------------------------------------------------------------
def test_decision_waits_for_idle():
    n = P.decide(st(Phase.AT_DECISION), act(key=None, ptr=IDLE_BEFORE_OFFER_MS - 600), prop())
    assert n.mode == Mode.SILENT and "0.4 s" in n.reason


def test_decision_idle_uses_most_recent_input():
    # pointer idle long, but a keystroke 2.6 s ago is not typing-quiet and still counts as idle >= 1 s -> offer
    assert P.decide(st(Phase.AT_DECISION), act(key=2600, ptr=500), prop()).mode == Mode.SILENT
    assert P.decide(st(Phase.AT_DECISION), act(key=2600, ptr=1500), prop()).mode == Mode.OFFER


def test_decision_offers_when_confident():
    n = P.decide(st(Phase.AT_DECISION), act(ptr=1200), prop(0.92))
    assert n.mode == Mode.OFFER
    assert n.reason.startswith("Offering: Reply names a date") and "92%" in n.reason
    assert n.proposal.action == SCHEDULE


def test_decision_offer_at_exact_threshold():
    assert P.decide(st(Phase.AT_DECISION), act(), prop(OFFER_CONFIDENCE)).mode == Mode.OFFER


def test_decision_asks_when_abstaining():
    p = prop(0.0, action=None, question="Is this invoice disputed?", rationale="No rule covers a disputed invoice")
    n = P.decide(st(Phase.AT_DECISION), act(), p)
    assert n.mode == Mode.ASK and n.reason == "Asking: No rule covers a disputed invoice"
    assert n.proposal.question == "Is this invoice disputed?"


def test_decision_asks_when_unsure_and_fills_question():
    n = P.decide(st(Phase.AT_DECISION), act(), prop(0.6))
    assert n.mode == Mode.ASK and "60%" in n.reason and "80%" in n.reason
    assert n.proposal.question == DEFAULT_QUESTION


def test_decision_without_proposal_is_silent():
    assert P.decide(st(Phase.AT_DECISION), act(), None).mode == Mode.SILENT


def test_no_input_yet_falls_back_to_last_event():
    s = st(Phase.AT_DECISION, last_event_ms=99_700)
    assert P.decide(s, act(key=None, ptr=None, now=100_000), prop()).mode == Mode.SILENT
    s = st(Phase.AT_DECISION, last_event_ms=90_000)
    assert P.decide(s, act(key=None, ptr=None, now=100_000), prop()).mode == Mode.OFFER
    assert P.decide(st(Phase.AT_DECISION), act(key=None, ptr=None), prop()).mode == Mode.OFFER


# --- dismissals -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("phase", [Phase.AT_DECISION, Phase.IN_TASK, Phase.DONE])
def test_dismissal_backoff(phase):
    p = prop(0.99, action=NEXT if phase == Phase.DONE else SCHEDULE)
    one = P.decide(st(phase), act(ptr=10_000, dismissals_this_case=MAX_DISMISSALS_PER_CASE - 1), p)
    two = P.decide(st(phase), act(ptr=10_000, dismissals_this_case=MAX_DISMISSALS_PER_CASE), p)
    assert one.mode != Mode.SILENT
    assert two.mode == Mode.SILENT and str(MAX_DISMISSALS_PER_CASE) in two.reason


def test_dismissal_backoff_also_silences_asks():
    n = P.decide(st(Phase.AT_DECISION), act(dismissals_this_case=2), prop(0.1, action=None, question="?"))
    assert n.mode == Mode.SILENT


# --- trust adaptation -------------------------------------------------------------------------------------------
def test_trust_threshold_monotone_and_bounded():
    base = P.effective_offer_confidence(act())
    assert base == pytest.approx(OFFER_CONFIDENCE)
    prev = base
    for d in range(1, 200):
        t = P.effective_offer_confidence(act(dismissals_total=d))
        assert prev <= t <= OFFER_CONFIDENCE + TRUST_MAX_BUMP + 1e-9
        prev = t
    assert prev > OFFER_CONFIDENCE + TRUST_MAX_BUMP - 0.01
    # accepts earn trust back
    assert P.effective_offer_confidence(act(dismissals_total=5, accepts_total=20)) < P.effective_offer_confidence(
        act(dismissals_total=5)
    )


def test_trust_turns_borderline_offer_into_ask():
    p = prop(0.85)
    assert P.decide(st(Phase.AT_DECISION), act(), p).mode == Mode.OFFER
    n = P.decide(st(Phase.AT_DECISION), act(dismissals_total=8, accepts_total=0), p)
    assert n.mode == Mode.ASK and "dismissals" in n.reason


def test_config_is_tunable():
    loose = QuietPolicy(PolicyConfig(offer_confidence=0.5))
    assert loose.decide(st(Phase.AT_DECISION), act(), prop(0.6)).mode == Mode.OFFER


def test_deterministic():
    args = (st(Phase.AT_DECISION), act(), prop())
    assert P.decide(*args) == P.decide(*args)
