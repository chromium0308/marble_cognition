"""Trust ladder (L7, docs/LEARN_THE_RULE.md 5.7 and gates G-trust-1..6): pure ledger + policy, no browser."""
import itertools
import json

import pytest

from marble_cognition.models import INVOICE, Action, Activity, Mode, Phase, Proposal, TrackerState
from marble_cognition.policy import ACT_CONFIDENCE, IDLE_BEFORE_OFFER_MS, TYPING_QUIET_MS, QuietPolicy
from marble_cognition.trust import ASK, DO, OFFER, PROMOTE_STREAK, TrustLedger, rule_key

SCHEDULE = Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up for Mon 14 Dec")
REMIND = Action("draft_reminder", {"body": "hi"}, "Draft a reminder to Alder Studio")
KEY = "invoice-follow-up:schedule_follow_up"


def prop(action=SCHEDULE, conf=0.95, rule_id=None):
    return Proposal(action, conf, "Reply names a date (Fri 11 Dec)", rule_id=rule_id)


def at_decision():
    return TrackerState(INVOICE, phase=Phase.AT_DECISION, case_id="INV-1")


def idle(user="default", **kw):
    return Activity(now_ms=100_000, ms_since_keystroke=None, ms_since_pointer=5000, focused_editable=False,
                    user_id=user, **kw)


def clean(ledger, n, key=KEY, user="default"):
    for i in range(n):
        ledger.record(user, key, "accept", f"INV-{i}")


def rung(ledger, key=KEY, user="default"):
    return ledger.standing(user, key).rung


# --- G-trust-1: the scripted session --------------------------------------------------------------------------------
def test_g_trust_1_three_clean_to_offer_three_more_to_do_one_undo_back_down():
    L = TrustLedger()
    seen = [rung(L)]
    for _ in range(6):
        clean(L, 1)
        seen.append(rung(L))
    assert seen == [ASK, ASK, ASK, OFFER, OFFER, OFFER, DO]
    L.record("default", KEY, "undo")
    assert rung(L) == ASK  # an undo of a Do rule drops to Ask
    clean(L, PROMOTE_STREAK)
    clean(L, PROMOTE_STREAK)
    assert rung(L) == DO
    L.record("default", KEY, "dismiss")
    assert rung(L) == OFFER  # a dismissal drops one rung
    L.record("default", KEY, "edit")
    assert rung(L) == ASK and L.standing("default", KEY).streak == 0
    L.record("default", KEY, "dismiss")
    assert rung(L) == ASK  # the floor


def test_undo_below_do_drops_one_rung_and_resets_the_streak():
    L = TrustLedger()
    clean(L, 3)
    clean(L, 2)
    assert rung(L) == OFFER and L.standing("default", KEY).streak == 2
    L.record("default", KEY, "undo")
    assert rung(L) == ASK and L.standing("default", KEY).streak == 0


# --- G-trust-2: pinned / never-auto never reach Do ------------------------------------------------------------------
@pytest.mark.parametrize("flag", ["pinned", "never_auto"])
def test_g_trust_2_pinned_and_never_auto_never_act(flag):
    L = TrustLedger()
    L.configure("default", KEY, **{flag: True})
    clean(L, 10)
    assert rung(L) == OFFER  # capped at Offer
    n = QuietPolicy(trust=L).decide(at_decision(), idle(), prop())
    assert n.mode is Mode.OFFER


def test_pinned_abstain_stays_ask():
    L = TrustLedger()
    L.configure("default", "bank-details-changed", pinned=True)
    clean(L, 10, key="bank-details-changed")
    p = Proposal(None, 0.0, "bank details changed", question="Verify the new bank details with the vendor?",
                 rule_id="bank-details-changed")
    modes = {QuietPolicy(trust=L).decide(at_decision(), idle(), p).mode for _ in range(10)}
    assert modes == {Mode.ASK}


# --- G-trust-3: hard-quiet with a rule at Do ------------------------------------------------------------------------
def test_g_trust_3_never_act_while_someone_works():
    L = TrustLedger()
    clean(L, 6)
    assert rung(L) == DO
    keys = [None, 0, 800, TYPING_QUIET_MS - 1, TYPING_QUIET_MS, 30_000]
    checked = 0
    for phase, key, focused, dc in itertools.product(list(Phase), keys, [False, True], [0, 1, 2, 3]):
        st = TrackerState(INVOICE, phase=phase, case_id="INV-1")
        a = Activity(now_ms=100_000, ms_since_keystroke=key, ms_since_pointer=IDLE_BEFORE_OFFER_MS * 5,
                     focused_editable=focused, dismissals_this_case=dc)
        n = QuietPolicy(trust=L).decide(st, a, prop(conf=1.0))
        if phase == Phase.ACTING or focused or (key is not None and key < TYPING_QUIET_MS):
            assert n.mode is Mode.SILENT and n.reason.startswith("Quiet")
        if phase != Phase.AT_DECISION:
            assert n.mode is not Mode.ACT  # Do only applies at a decision point
        checked += 1
    assert checked == len(Phase) * len(keys) * 8


# --- policy rows ----------------------------------------------------------------------------------------------------
def test_rung_zero_asks_even_when_confident_and_names_the_rung():
    L = TrustLedger()
    n = QuietPolicy(trust=L).decide(at_decision(), idle(), prop(conf=0.99))
    assert n.mode is Mode.ASK
    assert "hasn't earned trust" in n.reason and "0/3 to Offer" in n.reason
    assert n.proposal.question == "Should I schedule follow-up for Mon 14 Dec? Say yes, or tell me what to do instead."
    assert n.proposal.action == SCHEDULE  # the ask still carries the action, so a "yes" can carry it out


def test_rung_one_offers_and_rung_two_acts_at_the_confidence_bar():
    L = TrustLedger()
    clean(L, 3)
    assert QuietPolicy(trust=L).decide(at_decision(), idle(), prop()).mode is Mode.OFFER
    clean(L, 3)
    n = QuietPolicy(trust=L).decide(at_decision(), idle(), prop(conf=ACT_CONFIDENCE))
    assert n.mode is Mode.ACT and n.reason == "Doing: Schedule follow-up for Mon 14 Dec (Do, 6/6 approved), Undo for 5 s"
    below = QuietPolicy(trust=L).decide(at_decision(), idle(), prop(conf=0.85))
    assert below.mode is Mode.OFFER  # Do needs ACT_CONFIDENCE; offers need only the offer bar


def test_no_ledger_is_exactly_policy_v1():
    assert QuietPolicy().decide(at_decision(), idle(), prop(conf=0.99)).mode is Mode.OFFER


def test_dismissals_keep_the_global_bump_on_top_of_the_rung():
    L = TrustLedger()
    clean(L, 3)  # Offer
    p = prop(conf=0.85)
    assert QuietPolicy(trust=L).decide(at_decision(), idle(), p).mode is Mode.OFFER
    n = QuietPolicy(trust=L).decide(at_decision(), idle(dismissals_total=8, accepts_total=0), p)
    assert n.mode is Mode.ASK  # someone dismissing everything today sees fewer offers across the board


def test_rules_are_tracked_separately_and_per_person():
    L = TrustLedger()
    clean(L, 6)
    assert rung(L, KEY) == DO
    assert rung(L, "invoice-follow-up:draft_reminder") == ASK  # approving follow-ups says nothing about reminders
    assert rung(L, KEY, user="sam") == ASK  # Alex's trust never transfers to Sam
    pol = QuietPolicy(trust=L)
    assert pol.decide(at_decision(), idle(user="sam"), prop()).mode is Mode.ASK
    assert pol.decide(at_decision(), idle(user="default"), prop()).mode is Mode.ACT


def test_rule_key_prefers_the_rule_id_and_falls_back_to_workflow_and_action():
    assert rule_key(prop(rule_id="late_invoice_follow_up"), INVOICE) == "late_invoice_follow_up"
    assert rule_key(prop(), INVOICE) == KEY
    assert rule_key(prop(REMIND), INVOICE) == "invoice-follow-up:draft_reminder"
    route = Action("route", {"queue": "Vendor review"}, "Route to Vendor review")
    assert rule_key(prop(route), "purchase-routing") == "purchase-routing:route:Vendor review"
    assert rule_key(Proposal(None, 0.0, "abstain"), INVOICE) is None and rule_key(None, INVOICE) is None


# --- evidence caps --------------------------------------------------------------------------------------------------
def test_thin_evidence_caps_at_ask_until_clean_outcomes_arrive():
    L = TrustLedger()
    L.configure("default", "rule-1", demos=1)
    assert rung(L, "rule-1") == ASK
    clean(L, 3, key="rule-1")
    assert rung(L, "rule-1") == OFFER
    L.configure("default", "rule-2", demos=2)
    clean(L, 3, key="rule-2")
    assert rung(L, "rule-2") == OFFER


def test_relearning_a_changed_rule_resets_it_to_ask():
    L = TrustLedger()
    clean(L, 6)
    L.relearn("default", KEY)
    assert rung(L) == ASK and L.standing("default", KEY).streak == 0


# --- G-trust-5: unverified outcomes ----------------------------------------------------------------------------------
def test_g_trust_5_unverified_receipt_leaves_the_streak_alone():
    L = TrustLedger()
    clean(L, 2)
    before = L.standing("default", KEY)
    after = L.record("default", KEY, "accept", "INV-9", verified=False)
    assert (after.streak, after.accepts, after.rung) == (before.streak, before.accepts, before.rung) == (2, 2, ASK)
    assert after.history[-1]["outcome"] == "unverified"
    clean(L, 1)
    assert rung(L) == OFFER  # the unverified one did not count, the next clean one is the third


# --- G-trust-4: restart ---------------------------------------------------------------------------------------------
def test_g_trust_4_rungs_and_history_survive_a_restart(tmp_path):
    path = tmp_path / "learned" / "trust.json"
    L = TrustLedger(path)
    clean(L, 4)
    L.record("default", KEY, "dismiss", "INV-7")
    L.configure("default", "purchase-routing:route:Vendor review", never_auto=True, say="Route to Vendor review")
    clean(L, 6, key="purchase-routing:route:Vendor review", user="sam")
    again = TrustLedger(path)
    assert again.standing("default", KEY) == L.standing("default", KEY)
    assert again.standing("default", KEY).history[-1] == {"outcome": "dismiss", "case": "INV-7", "verified": True,
                                                           "rung": ASK}
    sam = again.standing("sam", "purchase-routing:route:Vendor review")
    assert sam.rung == DO and not sam.never_auto  # sam has her own flags and rung (default's copy is capped)
    assert again.standing("default", "purchase-routing:route:Vendor review").never_auto
    assert json.loads(path.read_text())["version"] == 1
    assert not list(path.parent.glob("*.tmp"))  # the atomic write leaves no temp file behind


def test_unreadable_store_means_everything_starts_at_ask(tmp_path):
    path = tmp_path / "trust.json"
    path.write_text("{not json")
    assert rung(TrustLedger(path)) == ASK


def test_history_keeps_only_the_last_outcomes_and_reset_clears_one_person():
    L = TrustLedger()
    clean(L, 30)
    assert len(L.standing("default", KEY).history) == 20
    clean(L, 1, user="sam")
    L.reset("default")
    assert rung(L) == ASK and L.standing("sam", KEY).accepts == 1


# --- G-trust-6: interruptions over a session -------------------------------------------------------------------------
def test_g_trust_6_fewer_interruptions_by_the_end_and_zero_wrong_acts():
    """Twelve invoice cases that all want the same (correct) follow-up. Policy v1 offers on every one; the ladder asks,
    then offers, then acts. The person approves every ask/offer and keeps every Do."""
    v1 = QuietPolicy()
    L = TrustLedger()
    ladder = QuietPolicy(trust=L)
    v1_modes, ladder_modes = [], []
    for i in range(12):
        v1_modes.append(v1.decide(at_decision(), idle(), prop()).mode)
        ladder_modes.append(ladder.decide(at_decision(), idle(), prop()).mode)
        L.record("default", KEY, "accept", f"INV-{i}")  # approved (ask: "yes", offer: Tab, act: left alone)

    def interruptions(modes):
        return sum(m in (Mode.ASK, Mode.OFFER) for m in modes)

    assert ladder_modes == [Mode.ASK] * 3 + [Mode.OFFER] * 3 + [Mode.ACT] * 6
    assert interruptions(v1_modes) == 12 and interruptions(ladder_modes) == 6
    assert interruptions(ladder_modes[-4:]) == 0 < interruptions(v1_modes[-4:])
    # every ACT was the correct, approved action: the proposal never changed, so there are no wrong acts
    assert all(ladder.decide(at_decision(), idle(), prop()).proposal.action == SCHEDULE for _ in range(3))


def test_unknown_outcome_is_rejected():
    with pytest.raises(ValueError):
        TrustLedger().record("default", KEY, "applaud")
