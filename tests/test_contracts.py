"""Contract changes for docs/LEARN_THE_RULE.md (section 0): new fields default so every existing caller keeps working."""
from dataclasses import replace

from marble_cognition.decider import waiting_proposal
from marble_cognition.models import PURCHASE, Activity, CaseFacts, Mode, Phase, Proposal, TrackerState
from marble_cognition.policy import QuietPolicy, is_waiting


def idle_activity(**kw) -> Activity:
    return Activity(now_ms=10_000, ms_since_keystroke=None, ms_since_pointer=5000, focused_editable=False, **kw)


def at_decision() -> TrackerState:
    return TrackerState(PURCHASE, phase=Phase.AT_DECISION, node_id="vendor", case_id="P-900")


def test_new_fields_default_to_the_old_behaviour():
    p = Proposal(None, 0.0, "no rule covers this case")
    assert p.rule_id is None and p.waiting is False
    assert idle_activity().user_id == "default"
    assert Proposal(None, 0.5, "x", rule_id="preferred_inactive").rule_id == "preferred_inactive"
    assert idle_activity(user_id="alex").user_id == "alex"


def test_new_enum_members():
    assert Mode.ACT.value == "act" and Mode.REVIEW.value == "review"
    assert Phase.PAUSED.value == "paused"
    assert Mode("act") is Mode.ACT and Phase("paused") is Phase.PAUSED


def test_waiting_proposal_sets_the_flag_and_keeps_the_text():
    p = waiting_proposal(CaseFacts(PURCHASE, "P-900", {"id": "P-900"}), ["budget"])
    assert p.waiting is True and p.action is None and p.question is None
    assert p.rationale == "Waiting: the budget isn't on screen yet"
    assert is_waiting(p)


def test_is_waiting_reads_the_flag_not_the_text():
    # A learned rule or LLM rationale that happens to start with "Waiting:" is an ordinary abstain: the policy asks.
    lookalike = Proposal(None, 0.0, "Waiting: the vendor has not replied yet")
    assert not is_waiting(lookalike)
    assert QuietPolicy().decide(at_decision(), idle_activity(), lookalike).mode is Mode.ASK
    # The flag alone is enough, whatever the text says.
    flagged = Proposal(None, 0.0, "the budget isn't on screen yet", waiting=True)
    assert is_waiting(flagged)
    n = QuietPolicy().decide(at_decision(), idle_activity(), flagged)
    assert n.mode is Mode.SILENT and n.reason == "the budget isn't on screen yet"


def test_waiting_flag_never_silences_an_action_or_a_question():
    p = waiting_proposal(CaseFacts(PURCHASE, "P-900", {"id": "P-900"}), ["budget"])
    assert not is_waiting(replace(p, question="Which queue?"))
    assert not is_waiting(None)


def test_paused_phase_is_silent_on_the_real_desk():
    st = replace(at_decision(), phase=Phase.PAUSED)
    n = QuietPolicy().decide(st, idle_activity(), Proposal(None, 0.0, "no rule", question="Which queue?"))
    assert n.mode is Mode.SILENT and n.reason.startswith("Quiet")
