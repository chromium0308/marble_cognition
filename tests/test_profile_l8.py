"""L8 (#43): learned personal rules, habits, layering, EWMA rhythm, and gates G-user-1, -2, -5, -6.

Pre-registered expectations (written before the code that satisfies them): the six-case table below is the oracle for
G-user-1; the legacy hand-written E2 rules are the oracle for "learned == hand-written"."""
from __future__ import annotations

from datetime import date

import pytest

from marble_cognition.browser.app import scratch_profiles
from marble_cognition.decider import RuleDecider
from marble_cognition.models import INVOICE, Activity, CaseFacts, Mode, Phase, Proposal, TrackerState, UIEvent
from marble_cognition.policy import PolicyConfig, QuietPolicy
from marble_cognition.profile import (MIN_SAMPLES, PROFILES_DIR, Demo, Outcome, PersonalRule, ProfileStore, Rhythm,
                                      RhythmTracker, apply_habits, layer_propose, learn_personal_rules, mine_habits,
                                      thresholds, trust_key, verify_rule)
from marble_cognition.profile.habits import DEFAULT_SIGNOFF, add_business_days
from marble_cognition.profile.rhythm import percentile
from marble_cognition.profile.rules import KINDS
from marble_cognition.profile.seed import TODAY, alex, sam, seed

BASE = RuleDecider()


def facts(reply: str, case: str = "INV-401") -> CaseFacts:
    return CaseFacts(INVOICE, case, {"id": case, "name": "Birch Studio", "reply": reply}, TODAY)


@pytest.fixture
def store(tmp_path):
    s = ProfileStore(tmp_path / "profiles")
    seed(s)
    return s


def propose(store, user, reply, case="INV-401"):
    return store.load(user).decider(BASE).propose(facts(reply, case))


# ---------------------------------------------------------------------------------------------------------------------
# G-user-1: Alex and Sam, the same six invoice cases -> each gets their own taught action; no leaks
# ---------------------------------------------------------------------------------------------------------------------
STOP = None
SIX = [  # (case, reply, alex expected, sam expected)  expected = (kind, date | None) or STOP; written before the code
    ("INV-401", "We will pay by the end of next week.", ("schedule_follow_up", "2026-12-21"), ("draft_reminder", None)),
    ("INV-402", "Payment will go out next week.", ("schedule_follow_up", "2026-12-21"), ("draft_reminder", None)),
    ("INV-403", "We are looking into this and expect to pay soon.", ("draft_reminder", None), ("draft_reminder", None)),
    ("INV-404", "We will pay this Friday, 11 December.", ("schedule_follow_up", "2026-12-14"), ("schedule_follow_up", "2026-12-15")),
    ("INV-405", "Please pay to our new bank details next week.", STOP, STOP),
    ("INV-406", "We dispute this invoice, will talk next week.", STOP, STOP),
]


def shape(p: Proposal):
    return None if p.action is None else (p.action.kind, p.action.params.get("date"))


@pytest.mark.parametrize("case,reply,want_alex,want_sam", SIX)
def test_g_user_1_each_gets_their_own_taught_action(store, case, reply, want_alex, want_sam):
    a, s = propose(store, "alex", reply, case), propose(store, "sam", reply, case)
    assert shape(a) == want_alex and shape(s) == want_sam
    if want_alex is STOP:
        assert a.action is None and s.action is None  # pinned: neither person's rules unlock it
        assert a == BASE.propose(facts(reply, case)) == s


def test_g_user_1_personal_rules_cite_their_own_demos_and_differ_from_team(store):
    a, s = propose(store, "alex", SIX[0][1]), propose(store, "sam", SIX[0][1])
    assert a.rule_id == "personal:vague_week_monday" and "INV-311" in a.rationale and "not the team default" in a.rationale
    assert s.rule_id == "personal:no_exact_date_reminder" and "INV-322" in s.rationale and "not the team default" in s.rationale
    assert a.action != s.action


def test_g_user_1_paired_control_team_decider_alone_is_the_same_for_both(store):
    """Control: with no profile the six cases give one answer for everybody; the profiles are what make them differ."""
    team = [shape(BASE.propose(facts(r, c))) for c, r, *_ in SIX]
    differing = [c for (c, r, wa, ws) in SIX if wa != ws]
    assert differing == ["INV-401", "INV-402", "INV-404"]  # 403 and the two pinned stops agree by design
    assert team[0] == ("schedule_follow_up", "2026-12-21") and team[1] == ("draft_reminder", None)
    assert team[4] is None and team[5] is None


def test_g_user_1_no_rule_or_trust_leaks(store):
    class Ledger:  # the (user, rule) keying L7's TrustLedger uses, reduced to what profiles rely on
        def __init__(self):
            self.rung: dict[tuple[str, str], int] = {}

        def standing(self, user, key):
            return self.rung.get((user, key), 0)

        def reset(self, user_id=None):
            self.rung = {k: v for k, v in self.rung.items() if user_id is not None and k[0] != user_id}

    ledger = Ledger()
    pa, ps = propose(store, "alex", SIX[0][1]), propose(store, "sam", SIX[0][1])
    ledger.rung[trust_key("alex", pa)] = 2  # Alex earns Do on his rule
    assert trust_key("sam", pa) != trust_key("alex", pa) and ledger.standing("sam", pa.rule_id) == 0
    assert ledger.standing("sam", ps.rule_id) == 0
    assert trust_key("alex", Proposal(None, 0.3, "stop", question="?")) is None  # a stop has no trust key
    # rules: each person's folder holds only their own
    ra, rs = store.load("alex").rules, store.load("sam").rules
    assert {r.id for r in ra} == {"vague_week_monday"} and {r.id for r in rs} == {"no_exact_date_reminder"}
    assert not (set(ra[0].sources) & set(rs[0].sources))
    # editing one person's profile never shows up in the other's
    a = store.load("alex")
    a.demos.append(Demo("INV-999", "X", "x", TODAY, "draft_reminder"))
    a.rhythm.between_steps_ms.append(1)
    store.save(a)
    assert all(d.case_id != "INV-999" for d in store.load("sam").demos) and 1 not in store.load("sam").rhythm.between_steps_ms


# ---------------------------------------------------------------------------------------------------------------------
# Learned rules: from demos, equal to the hand-written E2 oracle, rejecting what they must
# ---------------------------------------------------------------------------------------------------------------------
LEGACY = {
    "alex": PersonalRule("vague_week_monday", "vague_week_monday", "x", "INV-311"),
    "sam": PersonalRule("no_exact_date_reminder", "no_exact_date_reminder", "x", "INV-322"),
}


@pytest.mark.parametrize("user", ["alex", "sam"])
@pytest.mark.parametrize("reply", [r for _, r, *_ in SIX] + ["We will pay next Friday.", "Thanks, will do.", ""])
def test_learned_rules_reproduce_the_hand_written_oracle(store, user, reply):
    f = facts(reply)
    base = BASE.propose(f)
    learned = layer_propose(base, f, store.load(user).rules).proposal
    oracle = layer_propose(base, f, [LEGACY[user]]).proposal
    assert shape(learned) == shape(oracle)


def test_seeded_rules_are_learned_from_the_demos_not_written():
    for p, rule_id in ((alex(), "vague_week_monday"), (sam(), "no_exact_date_reminder")):
        assert [r.id for r in p.rules] == [rule_id] and p.rules[0].kind == "learned"
        assert set(p.rules[0].sources) <= {d.case_id for d in p.demos}
        assert verify_rule(p.rules[0], p.demos, BASE).ok


def test_learning_is_driven_by_the_demos():
    """Change what Sam taught and the rule changes with it; with no demos there is no rule."""
    p = sam()
    flipped = [Demo(d.case_id, d.name, d.reply, d.today, "schedule_follow_up", "2026-12-21") for d in p.demos]
    rules, _ = learn_personal_rules(flipped, BASE)
    assert [r.action_kind for r in rules] == ["schedule_follow_up"]
    assert learn_personal_rules([], BASE) == ([], [])
    assert learn_personal_rules(p.demos[:1], BASE)[0] == []  # one demo is not enough (MIN_DEMOS)


def test_inconsistent_demos_do_not_become_a_rule():
    demos = [Demo("A-1", "x", "We will pay next week.", TODAY, "schedule_follow_up", "2026-12-21"),
             Demo("A-2", "x", "We will pay by the end of next week.", TODAY, "draft_reminder")]
    rules, rej = learn_personal_rules(demos, BASE)
    assert rules == [] and any("inconsistent" in r.why for r in rej)


def test_a_follow_up_offset_is_learned_when_the_monday_rule_does_not_fit():
    demos = [Demo("B-1", "x", "We will pay by the end of next week.", TODAY, "schedule_follow_up", "2026-12-22"),
             Demo("B-2", "x", "We expect to settle this next week.", TODAY, "schedule_follow_up", "2026-12-22")]
    (r,), _ = learn_personal_rules(demos, BASE)
    assert r.date_rule == "offset_days:15"
    p = layer_propose(BASE.propose(facts("We will pay next week.")), facts("We will pay next week."), [r]).proposal
    assert p.action.params["date"] == "2026-12-22"


def test_profile_json_roundtrips_a_learned_rule(store):
    again = store.load("alex").rules[0]
    assert again == alex().rules[0] and again.feature == "vague_week" and again.date_rule == "monday_after_week"


# ---------------------------------------------------------------------------------------------------------------------
# G-user-6: a personal rule that tries to override a pinned rule is rejected by the verifier
# ---------------------------------------------------------------------------------------------------------------------
PINNED_REPLIES = ["Please pay to our new bank details next week.", "We dispute this invoice, will talk next week.",
                  "We already paid this last week."]


@pytest.mark.parametrize("reply", PINNED_REPLIES)
def test_g_user_6_verifier_rejects_a_rule_backed_by_a_pinned_override(reply):
    pinned = Demo("INV-900", "x", reply, TODAY, "schedule_follow_up", "2026-12-21")  # the person "taught" an action on a stop
    ok = [Demo("INV-901", "x", "We will pay by the end of next week.", TODAY, "schedule_follow_up", "2026-12-21"),
          Demo("INV-902", "x", "We expect to settle this next week.", TODAY, "schedule_follow_up", "2026-12-21")]
    rule = PersonalRule("vague_week_monday", "learned", "x", "INV-900", "vague_week", "schedule_follow_up",
                        "monday_after_week", ("INV-900", "INV-901", "INV-902"))
    v = verify_rule(rule, ok + [pinned], BASE)
    assert not v.ok and any("pinned stop" in r for r in v.reasons)
    # the learner never learns from the pinned demo, and says so
    rules, rej = learn_personal_rules(ok + [pinned], BASE)
    assert all("INV-900" not in r.sources for r in rules) and any(x.what == "INV-900" and "pinned" in x.why for x in rej)
    # and the same rule, without the pinned demo behind it, is fine
    assert verify_rule(PersonalRule(rule.id, "learned", "x", "INV-901", "vague_week", "schedule_follow_up",
                                    "monday_after_week", ("INV-901", "INV-902")), ok, BASE).ok


def test_g_user_6_verifier_rejects_malformed_and_unknown_rules():
    assert not verify_rule(PersonalRule("x", "mystery", "x", "INV-1"), [], BASE).ok
    assert not verify_rule(PersonalRule("x", "learned", "x", "INV-1", "no_such_feature", "draft_reminder", "", ("INV-1",)), [], BASE).ok
    assert not verify_rule(PersonalRule("x", "learned", "x", "INV-1", "vague_week", "schedule_follow_up", "", ("INV-1",)), [], BASE).ok


def test_g_user_6_rule_that_contradicts_its_demos_is_rejected():
    d = Demo("C-1", "x", "We will pay next week.", TODAY, "draft_reminder")
    r = PersonalRule("x", "learned", "x", "C-1", "vague_week", "schedule_follow_up", "monday_after_week", ("C-1",))
    assert not verify_rule(r, [d], BASE).ok


@pytest.mark.parametrize("user", ["alex", "sam"])
@pytest.mark.parametrize("reply", PINNED_REPLIES + ["Our bank details have changed, please pay next week."])
def test_g_user_6_even_a_forced_rule_cannot_unlock_a_pinned_stop(store, user, reply):
    """Defence in depth: layering alone keeps every stop a stop, whatever rules or habits are loaded."""
    sweeper = PersonalRule("all", "learned", "x", "INV-1", "no_exact_date", "draft_reminder", "", ("INV-1", "INV-2"))
    p = store.load(user)
    p.rules.append(sweeper)
    got = p.decider(BASE).propose(facts(reply))
    assert got == BASE.propose(facts(reply)) and got.action is None
    assert layer_propose(BASE.propose(facts(reply)), facts(reply), p.rules, p.habits()).layer == "pinned"


# ---------------------------------------------------------------------------------------------------------------------
# Layering: pinned -> personal -> team
# ---------------------------------------------------------------------------------------------------------------------
def test_layer_order_and_labels(store):
    a = store.load("alex")
    f = facts("We will pay by the end of next week.")
    assert layer_propose(BASE.propose(f), f, a.rules, a.habits()).layer == "personal"
    f2 = facts("We will pay this Friday, 11 December.")
    lay = layer_propose(BASE.propose(f2), f2, a.rules, a.habits())
    assert lay.layer == "team" and lay.team == lay.proposal
    f3 = facts(PINNED_REPLIES[0])
    assert layer_propose(BASE.propose(f3), f3, a.rules, a.habits()).layer == "pinned"


def test_personal_beats_team_and_habit_fills_params_only(store):
    f = facts("We are looking into this and expect to pay soon.")
    p = propose(store, "alex", f.fields["reply"])
    assert p.action.kind == "draft_reminder" and p.action.params["body"].rstrip().endswith("Best,\nAlex")
    assert "habit" in p.rationale
    assert BASE.propose(f).action.params["body"].rstrip().endswith("Kind regards,\nAccounts")  # the team's is untouched


def test_purchase_cases_are_left_to_the_team_layer(store):
    f = CaseFacts("purchase-routing", "P-104", {"id": "P-104", "item": "x", "total": 100}, TODAY)
    base = BASE.propose(f)
    assert store.load("alex").decider(BASE).propose(f) == base


# ---------------------------------------------------------------------------------------------------------------------
# Habits
# ---------------------------------------------------------------------------------------------------------------------
def fu(case, default, final):
    return Outcome(case, "schedule_follow_up", default, final)


def test_habit_needs_three_consistent_cases():
    assert mine_habits([fu("1", "2026-12-01", "2026-12-02"), fu("2", "2026-12-08", "2026-12-09")]) == []
    hs = mine_habits([fu("1", "2026-12-01", "2026-12-02"), fu("2", "2026-12-08", "2026-12-09"), fu("3", "2026-12-10", "2026-12-11")])
    assert [(h.id, h.value, h.cases) for h in hs] == [("followup_shift", "1", ("1", "2", "3"))]


def test_habit_dies_on_a_counter_example_in_the_last_five():
    base = [fu(str(i), "2026-12-01", "2026-12-02") for i in range(4)]
    assert mine_habits(base)
    assert mine_habits(base + [fu("x", "2026-12-01", "2026-12-01")]) == []  # they took the default once: no longer "always"
    assert mine_habits(base + [fu("y", "2026-12-01", "2026-12-03")]) == []
    old = [fu("old", "2026-12-01", "2026-12-01")] + [fu(str(i), "2026-12-01", "2026-12-02") for i in range(5)]
    assert mine_habits(old)  # the counter-example is older than the last 5


def test_default_behaviour_is_not_a_habit():
    assert mine_habits([fu(str(i), "2026-12-01", "2026-12-01") for i in range(5)]) == []
    assert mine_habits([Outcome(str(i), "draft_reminder", DEFAULT_SIGNOFF, DEFAULT_SIGNOFF) for i in range(5)]) == []


def test_signoff_habit_and_shift_apply_across_a_weekend():
    assert add_business_days(date(2026, 12, 11), 1) == date(2026, 12, 14)  # Fri + 1 business day = Mon
    assert add_business_days(date(2026, 12, 14), -1) == date(2026, 12, 11)
    hs = mine_habits([Outcome(str(i), "draft_reminder", DEFAULT_SIGNOFF, "Best,\nAlex") for i in range(3)])
    base = BASE.propose(facts("We are looking into this and expect to pay soon."))
    got, used = apply_habits(hs, base)
    assert used == ("reminder_signoff",) and got.action.kind == base.action.kind
    assert got.action.params["body"].endswith("Best,\nAlex") and got.action.label == base.action.label


def test_habits_never_pick_a_branch_or_touch_a_stop():
    hs = mine_habits([fu(str(i), "2026-12-01", "2026-12-02") for i in range(3)])
    stop = BASE.propose(facts(PINNED_REPLIES[0]))
    assert apply_habits(hs, stop) == (stop, ())
    rem = BASE.propose(facts("We will pay soon."))
    assert apply_habits(hs, rem) == (rem, ())  # a follow-up habit does nothing to a reminder


def test_forgetting_a_habit_clears_it(store):
    p = store.load("sam")
    assert [h.id for h in p.habits()] == ["followup_shift"]
    assert p.forget("habit", "followup_shift") and p.habits() == []


# ---------------------------------------------------------------------------------------------------------------------
# Rhythm: EWMA-weighted thresholds, clamps, constants until 20 samples
# ---------------------------------------------------------------------------------------------------------------------
def test_recent_samples_weigh_more():
    slow_then_fast = [3000] * 30 + [500] * 20
    assert percentile(slow_then_fast, 50) == 500  # the plain median of these 50 is 3000: recency wins
    assert percentile([500] * 20 + [3000] * 30, 50) == 3000
    assert percentile([7], 90) == 7.0 and percentile([1, 2, 3, 4, 5], 100) == 5.0


def test_thresholds_follow_a_person_who_speeds_up():
    slow_then_fast = Rhythm(between_steps_ms=[2800] * 25 + [700] * 25)
    only_slow = Rhythm(between_steps_ms=[2800] * 50)
    assert thresholds(slow_then_fast).idle_before_offer_ms < thresholds(only_slow).idle_before_offer_ms
    assert thresholds(slow_then_fast).idle_before_offer_ms == 700


@pytest.mark.parametrize("v,lo,hi", [(10, 600, 3000), (10_000, 600, 3000)])
def test_clamps_hold_at_the_extremes(v, lo, hi):
    t = thresholds(Rhythm(between_steps_ms=[v] * 30, typing_burst_gap_ms=[v] * 30))
    assert t.idle_before_offer_ms in (lo, hi) and 1500 <= t.typing_quiet_ms <= 6000
    assert 2500 <= t.hint_idle_ms <= 10_000 and 10_000 <= t.walked_off_ms <= 120_000


def test_constants_until_twenty_samples():
    cfg = thresholds(Rhythm(between_steps_ms=[5000] * (MIN_SAMPLES - 1))).policy_config()
    assert cfg == PolicyConfig()  # exactly the policy constants
    assert thresholds(Rhythm(between_steps_ms=[5000] * MIN_SAMPLES)).policy_config() != PolicyConfig()


# ---------------------------------------------------------------------------------------------------------------------
# G-user-2: fast and slow synthetic users -> idle_before_offer differs, within clamps, 0 interruptions mid-burst
# ---------------------------------------------------------------------------------------------------------------------
def zig(centre: int, spread: int, n: int) -> list[int]:
    return [centre + spread * ((i * 7) % 5 - 2) // 2 for i in range(n)]


def stream(step: int, gap: int, spread_s: int, spread_g: int):
    """Synthetic event stream: 30 clicks `step` apart, then a 40-key typing burst with ~`gap` between keys."""
    ev, t = [], 0
    for d in zig(step, spread_s, 30):
        t += d
        ev.append(UIEvent(t, "click", "btn"))
    t += 10_000
    keys = []
    for d in zig(gap, spread_g, 40):
        t += d
        ev.append(UIEvent(t, "type", "field"))
        keys.append(t)
    return ev, keys


def mid_burst_interruptions(cfg: PolicyConfig, keys: list[int]) -> int:
    pol = QuietPolicy(cfg)
    prop = BASE.propose(facts("We will pay soon."))
    state = TrackerState(INVOICE, Phase.AT_DECISION, case_id="X", last_event_ms=0)
    n = 0
    for a, b in zip(keys, keys[1:]):
        for tau in range(a + 50, b, 50):  # every 50 ms between two keystrokes of the same burst
            act = Activity(tau, tau - a, None, False)
            if pol.decide(state, act, prop).mode is not Mode.SILENT:
                n += 1
    return n


def test_g_user_2_fast_and_slow_users_get_different_rhythms_and_no_mid_burst_interruptions():
    out = {}
    for who, (step, gap, ss, sg) in {"fast": (500, 250, 200, 100), "slow": (2800, 2200, 800, 600)}.items():
        events, keys = stream(step, gap, ss, sg)
        tr = RhythmTracker()
        for e in events:
            tr.observe(e)
        t = thresholds(tr.rhythm)
        assert t.learned_pace and t.learned_typing
        assert 600 <= t.idle_before_offer_ms <= 3000 and 1500 <= t.typing_quiet_ms <= 6000
        out[who] = (t, mid_burst_interruptions(t.policy_config(), keys), mid_burst_interruptions(PolicyConfig(), keys))
    fast, slow = out["fast"][0], out["slow"][0]
    assert fast.idle_before_offer_ms < slow.idle_before_offer_ms and fast.typing_quiet_ms < slow.typing_quiet_ms
    assert out["fast"][1] == 0 and out["slow"][1] == 0  # learned thresholds: no interruption inside a burst
    assert out["slow"][2] > 0  # paired control: the old constants (2.5 s) do interrupt the slow typist mid-burst


# ---------------------------------------------------------------------------------------------------------------------
# G-user-5: Forget me -> folder gone; the next session behaves like a new person
# ---------------------------------------------------------------------------------------------------------------------
def test_g_user_5_forget_me_leaves_nothing_and_the_next_session_is_a_new_person(store):
    resets = []

    class Ledger:
        def standing(self, u, k):
            return 0

        def reset(self, user_id=None):
            resets.append(user_id)

    before = {c: shape(propose(store, "alex", r, c)) for c, r, *_ in SIX}
    assert store.forget_me("alex", ledger=Ledger())
    assert resets == ["alex"] and not (store.root / "alex").exists() and "alex" not in store.list_users()
    assert (store.root / "sam").exists()
    new = store.create_new_person()
    team = {c: shape(BASE.propose(facts(r, c))) for c, r, *_ in SIX}
    got = {c: shape(new.decider(BASE).propose(facts(r, c))) for c, r, *_ in SIX}
    assert got == team and got != before  # same as the team default, not as Alex was
    assert new.know() == [] and new.habits() == [] and new.rules == [] and new.demos == [] and new.outcomes == []
    assert new.policy_config() == PolicyConfig()  # constants again: no rhythm carried over


def test_g_user_5_every_file_goes(store):
    names = sorted(p.name for p in (store.root / "sam").iterdir())
    assert names == ["demos.json", "outcomes.json", "profile.json", "rhythm.json"]
    store.forget_me("sam")
    assert not list(store.root.glob("sam*"))


# ---------------------------------------------------------------------------------------------------------------------
# Seeds stay synthetic and marble-demo does not dirty tracked files
# ---------------------------------------------------------------------------------------------------------------------
def test_seeded_profiles_are_synthetic_and_fictional():
    blob = " ".join((PROFILES_DIR / u / f).read_text() for u in ("alex", "sam") for f in ("demos.json", "profile.json"))
    for real in ("@", "http", "www.", ".com", "IBAN"):
        assert real not in blob
    assert {d.name for u in (alex(), sam()) for d in u.demos} <= {"Fern Workshop", "Alder Studio", "Birch Studio", "Cedar Works"}


def test_demo_works_on_a_scratch_copy_so_tracked_profiles_stay_clean(tmp_path):
    tracked = {p: p.read_bytes() for u in ("alex", "sam") for p in (PROFILES_DIR / u).iterdir()}
    scratch = scratch_profiles(tmp_path)
    assert scratch.root != PROFILES_DIR and scratch.list_users() == ["alex", "sam"]
    a = scratch.load("alex")
    a.rhythm.between_steps_ms.append(5)
    scratch.save(a)
    scratch.forget_me("sam")  # Forget me in the demo
    assert not (scratch.root / "sam").exists()
    assert {p: p.read_bytes() for p in tracked} == tracked  # tracked files byte-identical
    assert scratch_profiles(tmp_path).list_users() == ["alex", "sam"]  # next start: fresh copy, Sam is back


def test_legacy_kinds_are_still_registered_as_the_oracle():
    assert {"learned", "vague_week_monday", "no_exact_date_reminder"} <= set(KINDS)


def test_real_trust_ledger_is_keyed_per_user_and_forget_me_resets_it(store, tmp_path):
    from marble_cognition.trust import TrustLedger
    ledger = TrustLedger(tmp_path / "trust.json")
    pa = propose(store, "alex", SIX[0][1])
    key = pa.rule_id
    for i in range(3):
        ledger.record("alex", key, "accept", case_id=f"INV-{i}")
    assert ledger.standing("alex", key).rung != ledger.standing("sam", key).rung  # Alex's streak gives Sam nothing
    store.forget_me("alex", ledger=ledger)
    assert ledger.standing("alex", key).rung == ledger.standing("sam", key).rung
