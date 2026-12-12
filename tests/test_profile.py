"""Profiles lite: store, personal rules (Alex vs Sam), learned per-person timing, forget, no leaks."""
from __future__ import annotations

import json

import pytest

from marble_cognition.decider import RuleDecider
from marble_cognition.models import INVOICE, CaseFacts, UIEvent
from marble_cognition.policy import HINT_IDLE_MS, IDLE_BEFORE_OFFER_MS, TYPING_QUIET_MS, QuietPolicy
from marble_cognition.profile import (MIN_SAMPLES, ProfileNotFound, ProfileStore, Rhythm, RhythmTracker, UserProfile,
                                      thresholds)
from marble_cognition.profile.seed import alex, sam, seed

TODAY = "2026-12-07"  # Monday


def facts(reply: str, case="INV-305") -> CaseFacts:
    return CaseFacts(INVOICE, case, {"id": case, "name": "Birch Studio", "reply": reply}, TODAY)


@pytest.fixture
def store(tmp_path):
    s = ProfileStore(tmp_path)
    seed(s)
    return s


def propose(store, user, reply):
    return store.load(user).decider(RuleDecider()).propose(facts(reply))


# --- personal rules: same case, different proposals, each citing its own rule --------------------------------------
@pytest.mark.parametrize("reply", ["We will pay by the end of next week.", "Payment will go out next week."])
def test_vague_week_alex_follow_up_sam_reminder(store, reply):
    a, s = propose(store, "alex", reply), propose(store, "sam", reply)
    assert a.action.kind == "schedule_follow_up" and a.action.params["date"] == "2026-12-21"  # Monday after next week
    assert a.rule_id == "personal:vague_week_monday" and "INV-311" in a.rationale and "not the team default" in a.rationale
    assert s.action.kind == "draft_reminder"
    assert s.rule_id == "personal:no_exact_date_reminder" and "INV-322" in s.rationale
    assert a.action != s.action


def test_exact_date_is_team_default_for_both(store):
    """No personal rule fires on an exact date: the action kind is the team's. Only a habit may fill the date (Sam)."""
    reply = "We will pay this Friday, 11 December."
    base = RuleDecider().propose(facts(reply))
    assert propose(store, "alex", reply) == base  # Alex has no follow-up habit
    s = propose(store, "sam", reply)
    assert s.action.kind == base.action.kind == "schedule_follow_up" and s.rule_id == base.rule_id is None
    assert s.action.params["date"] == "2026-12-15" and base.action.params["date"] == "2026-12-14"  # Sam: +1 business day
    assert "habit" in s.rationale


def test_new_person_gets_team_default(store):
    p = store.create_new_person()
    reply = "We will pay by the end of next week."
    assert p.decider(RuleDecider()).propose(facts(reply)) == RuleDecider().propose(facts(reply))


@pytest.mark.parametrize("reply", [
    "Please pay to our new bank details next week.",
    "We dispute this invoice, will talk next week.",
    "We already paid this last week.",
])
def test_pinned_stops_are_never_overridden(store, reply):
    base = RuleDecider().propose(facts(reply))
    assert base.action is None
    for user in ("alex", "sam"):
        assert propose(store, user, reply) == base


# --- per-person timing: learned from samples, differs, stays within clamps -----------------------------------------
def test_seeded_rhythms_differ_and_are_learned():
    ta, ts = thresholds(alex().rhythm), thresholds(sam().rhythm)
    assert ta.learned_pace and ts.learned_pace
    assert ta.idle_before_offer_ms == 600 and ts.idle_before_offer_ms == 3000
    assert ta.idle_before_offer_ms < ts.idle_before_offer_ms and ta.typing_quiet_ms < ts.typing_quiet_ms
    assert ta.walked_off_ms < ts.walked_off_ms
    for t in (ta, ts):
        assert 600 <= t.idle_before_offer_ms <= 3000 and 1500 <= t.typing_quiet_ms <= 6000
        assert 2500 <= t.hint_idle_ms <= 10000 and 10_000 <= t.walked_off_ms <= 120_000


def test_too_few_samples_use_the_policy_constants():
    t = thresholds(Rhythm(between_steps_ms=[500] * (MIN_SAMPLES - 1), typing_burst_gap_ms=[100]))
    assert (t.typing_quiet_ms, t.idle_before_offer_ms, t.hint_idle_ms) == (TYPING_QUIET_MS, IDLE_BEFORE_OFFER_MS, HINT_IDLE_MS)
    assert not t.learned_pace and not t.learned_typing


def test_rhythm_is_learned_from_events():
    tr, t = RhythmTracker(), 0
    for _ in range(MIN_SAMPLES + 5):
        t += 4000
        tr.observe(UIEvent(t, "click", "x"))
    t = thresholds(tr.rhythm)
    assert t.learned_pace and t.idle_before_offer_ms == 3000 and tr.rhythm.between_steps_ms[0] == 4000


def test_breaks_and_unrelated_events_are_not_pace_samples():
    tr = RhythmTracker()
    tr.observe(UIEvent(0, "click", "a"))
    assert not tr.observe(UIEvent(60_000, "click", "b"))  # a break, not a working pace
    assert not tr.observe(UIEvent(60_100, "focus", "c"))
    assert tr.rhythm.between_steps_ms == []


def test_policy_config_differs_and_offer_timing_follows():
    from marble_cognition.models import Activity, Mode, Phase, TrackerState
    pa, ps = (QuietPolicy(p.policy_config()) for p in (alex(), sam()))
    state = TrackerState(INVOICE, Phase.AT_DECISION, case_id="INV-305")
    prop = RuleDecider().propose(facts("We will pay soon."))
    act = Activity(100_000, None, 1500, False)  # idle 1.5 s
    assert pa.decide(state, act, prop).mode is Mode.OFFER
    assert ps.decide(state, act, prop).mode is Mode.SILENT


# --- store: atomic, isolated, forget ------------------------------------------------------------------------------
def test_roundtrip_and_isolation(store):
    a = store.load("alex")
    a.rhythm.between_steps_ms.append(123)
    store.save(a)
    assert store.load("alex").rhythm.between_steps_ms[-1] == 123
    assert 123 not in store.load("sam").rhythm.between_steps_ms
    assert store.load("alex").rules != store.load("sam").rules
    assert not list((store.root / "alex").glob(".*tmp"))  # atomic write left no temp files


def test_forget_one_rule_and_rhythm(store):
    p = store.load("alex")
    assert p.forget("rule", "vague_week_monday") and not p.rules
    assert p.forget("rhythm") and not thresholds(p.rhythm).learned_pace
    assert p.forget("habit", "reminder_signoff") and p.habits() == []
    assert not p.forget("rule", "nope")
    store.save(p)
    q = store.load("alex")
    assert q.rules == [] and q.know() == []


def test_forget_me_wipes_the_folder_and_only_that_one(store):
    assert store.forget_me("alex")
    assert not (store.root / "alex").exists() and (store.root / "sam").exists()
    assert store.list_users() == ["sam"]
    with pytest.raises(ProfileNotFound):
        store.load("alex")
    assert not store.forget_me("alex")


@pytest.mark.parametrize("bad", ["../x", "a/b", "", "Alex", "a" * 40, ".hidden"])
def test_bad_ids_are_refused(store, bad):
    with pytest.raises(ValueError):
        store.path(bad)


def test_new_person_ids_do_not_collide(store):
    ids = {store.create_new_person().user_id for _ in range(3)}
    assert ids == {"person-1", "person-2", "person-3"}
    assert store.load("person-1").know() == []


def test_know_lists_rules_and_rhythm(store):
    rows = store.load("alex").know()
    assert [r["kind"] for r in rows] == ["rule", "habit", "rhythm"]
    assert "INV-311" in rows[0]["text"] and "Best, Alex" in rows[1]["text"] and "0.6 s" in rows[2]["text"]


def test_tracked_seed_files_match_the_seed_code(tmp_path):
    """data/profiles/alex and sam are generated by profile/seed.py: keep them in sync."""
    from marble_cognition.profile import PROFILES_DIR
    seed(ProfileStore(tmp_path))
    for u in ("alex", "sam"):
        for f in ("profile.json", "rhythm.json", "demos.json", "outcomes.json"):
            assert json.loads((PROFILES_DIR / u / f).read_text()) == json.loads((tmp_path / u / f).read_text())
