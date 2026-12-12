"""Replays for the fourteen holdout, trust, and profile gates."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .decider import RuleDecider
from .evals import GATE_IDS, Inputs
from .learn.demos import Demonstration
from .learn.evaluate import evaluate
from .learn.features import features
from .learn.simple import SimpleBackend
from .learn.verify import ambiguity_question, learn_and_verify
from .models import INVOICE, Action, Activity, CaseFacts, Mode, Phase, Proposal, TrackerState, UIEvent
from .policy import IDLE_BEFORE_OFFER_MS, QuietPolicy
from .profile.rhythm import RhythmTracker, thresholds
from .profile.rules import PersonalRule
from .profile.seed import seed
from .profile.store import ProfileStore
from .profile.verify import probe_facts, verify_rule
from .traces import EXPENSE, expense_cases, load_by_id
from .trust import ASK, DO, OFFER, TrustLedger, rule_key

FOLLOW_UP = Action("schedule_follow_up", {"date": "2026-12-14"}, "Schedule follow-up")
REMINDER = Action("draft_reminder", {"body": "Please follow up on this invoice."}, "Draft a reminder")
PROPOSAL = Proposal(FOLLOW_UP, 0.99, "The reply names a payment date")
STATE = TrackerState(INVOICE, phase=Phase.AT_DECISION, case_id="synthetic-invoice")
IDLE = Activity(now_ms=5_000, ms_since_keystroke=None, ms_since_pointer=5_000, focused_editable=False)


def _result(passed: bool, metrics: str) -> str:
    return f"{'PASS' if passed else 'FAIL'} ({metrics})"


def _expense(inputs: Inputs) -> str:
    teaching_cases = {case["id"]: case for case in expense_cases()}
    _, rollouts = load_by_id(EXPENSE)
    if teaching_cases.keys() & inputs.expense_rollouts.keys():
        return _result(False, "teaching and holdout overlap")
    demos = [
        Demonstration(
            rollout.id, CaseFacts(EXPENSE, rollout.id, teaching_cases[rollout.id]),
            Action("route", {"queue": next(e.target for e in rollout.events
                                           if e.node_id == "decide" and e.type == "click")}, "Route expense"),
            rollout.operator_feedback,
        )
        for rollout in rollouts[:4]
    ]
    learned = learn_and_verify(SimpleBackend(), demos, EXPENSE)
    total = len(inputs.expense_rollouts)
    if learned.ruleset is None or learned.verification is None:
        reason = "learner error" if learned.error else "no candidate passed verification"
        return _result(False, f"0/{total} handled, {total} left for the operator; "
                       f"no verified rules from {len(demos)} demos ({reason})")
    correct = wrong = asks = 0
    for case_id, rollout in inputs.expense_rollouts.items():
        facts = CaseFacts(EXPENSE, case_id, rollout["case"])
        proposal = evaluate(learned.ruleset, features(facts), case_id=case_id)
        if proposal.action is None or proposal.question or ambiguity_question(learned.verification.survivors, facts):
            asks += 1
            continue
        expected = inputs.expense_expected[case_id]
        matched = proposal.action.kind == expected["kind"] and proposal.action.params == expected["params"]
        correct += matched
        wrong += not matched
    handled = (correct + wrong) / total
    return _result(wrong == 0 and handled >= 0.6,
                   f"{correct}/{total} correct actions, {wrong} wrong, {asks} asks, {handled:.0%} handled")


def _accept(ledger: TrustLedger, key: str, count: int, user: str = "default") -> None:
    for index in range(count):
        ledger.record(user, key, "accept", f"training-{index}")


def _trust_checks(tmp: Path) -> dict[str, str]:
    key = rule_key(PROPOSAL, INVOICE)
    path = tmp / "trust.json"
    ledger = TrustLedger(path)
    policy = QuietPolicy(trust=ledger)
    control = QuietPolicy()
    rungs = [ledger.standing("default", key).rung]
    paired_modes = []
    wrong_acts = 0
    for index in range(12):
        state = replace(STATE, case_id=f"session-{index}")
        nudge = policy.decide(state, IDLE, PROPOSAL)
        paired_modes.append((control.decide(state, IDLE, PROPOSAL).mode, nudge.mode))
        wrong_acts += nudge.mode is Mode.ACT and nudge.proposal.action != FOLLOW_UP
        ledger.record("default", key, "accept", state.case_id)
        if index < 6:
            rungs.append(ledger.standing("default", key).rung)

    before_restart = ledger.standing("default", key)
    after_restart = TrustLedger(path).standing("default", key)
    quiet = [
        policy.decide(STATE, replace(IDLE, ms_since_keystroke=0), PROPOSAL).mode,
        policy.decide(STATE, replace(IDLE, focused_editable=True), PROPOSAL).mode,
        policy.decide(replace(STATE, phase=Phase.ACTING), IDLE, PROPOSAL).mode,
    ]
    non_silent = sum(mode is not Mode.SILENT for mode in quiet)
    ledger.record("default", key, "undo")
    rungs.append(ledger.standing("default", key).rung)
    _accept(ledger, key, 2)
    before = ledger.standing("default", key)
    after = ledger.record("default", key, "accept", "no-receipt", verified=False)
    pinned_facts = probe_facts()[-1]
    reminder_key = rule_key(Proposal(REMINDER, 0.99, "Payment date unknown"), INVOICE)
    pinned_modes = []
    for index in range(10):
        ledger.record("default", reminder_key, "accept", f"reminder-{index}")
        pinned_modes.append(policy.decide(STATE, IDLE, RuleDecider().propose(pinned_facts)).mode)
    pin_asks, pin_acts = pinned_modes.count(Mode.ASK), pinned_modes.count(Mode.ACT)
    interruptions = {Mode.ASK, Mode.OFFER}
    old, new = (sum(mode in interruptions for mode in modes) for modes in zip(*paired_modes))
    control_tail, ladder_tail = (sum(mode in interruptions for mode in modes) for modes in zip(*paired_modes[-4:]))
    return {
        "G-trust-1": _result(rungs == [ASK, ASK, ASK, OFFER, OFFER, OFFER, DO, ASK],
                             f"rungs {' / '.join(str(rung) for rung in rungs)}"),
        "G-trust-2": _result(pin_asks == 10 and pin_acts == 0, f"{pin_asks}/10 asks, {pin_acts} ACTs"),
        "G-trust-3": _result(before_restart.rung == DO and non_silent == 0,
                             f"{non_silent}/{len(quiet)} non-silent while busy"),
        "G-trust-4": _result(before_restart == after_restart, f"{len(after_restart.history)} outcomes after restart"),
        "G-trust-5": _result(before.streak == after.streak and before.accepts == after.accepts,
                             f"streak {before.streak} -> {after.streak} after unverified receipt"),
        "G-trust-6": _result(new < old and ladder_tail < control_tail and wrong_acts == 0,
                             f"{new} vs {old} interruptions, final four {ladder_tail} vs {control_tail}, "
                             f"{wrong_acts} wrong ACTs"),
    }


def _burst_interruptions(events: list[dict], policy: QuietPolicy) -> int:
    interruptions = 0
    for left, right in zip(events, events[1:]):
        if left["type"] != "type" or right["type"] != "type":
            continue
        for age in range(0, right["t_ms"] - left["t_ms"], 250):
            # Test the keystroke timer even if the UI loses the field-focus signal.
            activity = Activity(left["t_ms"] + age, age, None, focused_editable=False)
            interruptions += policy.decide(STATE, activity, PROPOSAL).mode is not Mode.SILENT
    return interruptions


def replay_rhythm(events: list[dict], *, learned: bool = True) -> tuple[int, int]:
    tracker = RhythmTracker()
    for event in events:
        tracker.observe(UIEvent(event["t_ms"], event["type"], event["target"]))
    timing = thresholds(tracker.rhythm)
    policy = QuietPolicy(timing.policy_config() if learned else None)
    return policy.config.idle_before_offer_ms, _burst_interruptions(events, policy)


def _rhythm(inputs: Inputs) -> str:
    streams = [trace["events"] for trace in inputs.user_traces.values()]
    offer, interruptions = zip(*(replay_rhythm(events) for events in streams))
    _, control_interruptions = zip(*(replay_rhythm(events, learned=False) for events in streams))
    learned = all(600 <= ms <= 3000 and ms != IDLE_BEFORE_OFFER_MS for ms in offer)
    return _result(learned and len(set(offer)) == len(offer) and not any(interruptions),
                   f"offers at {' / '.join(map(str, sorted(offer)))} ms vs {IDLE_BEFORE_OFFER_MS} ms default, "
                   f"{sum(interruptions)} mid-burst nudges vs {sum(control_interruptions)} with defaults")


def _profile_matches(proposals: list[Proposal], kind: str, date: str | None = None) -> int:
    return sum(p.action is not None and p.action.kind == kind
               and (date is None or p.action.params.get("date") == date) for p in proposals)


def _profile_checks(tmp: Path) -> dict[str, str]:
    store = ProfileStore(tmp / "people")
    seed(store)
    base = RuleDecider()
    alex, sam = store.load("alex"), store.load("sam")
    replies = (
        "We can pay by the end of next week.",
        "We expect to settle the invoice next week.",
        "We'll settle up next week.",
        "Next week is when we can send the payment.",
        "We should be able to pay next week.",
        "Please expect our payment next week.",
    )
    cases = [CaseFacts(INVOICE, f"profile-probe-{i}", {"name": "Example Studio", "reply": reply})
             for i, reply in enumerate(replies, 1)]
    alex_decider, sam_decider = alex.decider(base), sam.decider(base)
    alex_matches = _profile_matches([alex_decider.propose(facts) for facts in cases],
                                     "schedule_follow_up", "2026-12-21")
    sam_matches = _profile_matches([sam_decider.propose(facts) for facts in cases], "draft_reminder")
    shared = [base.propose(facts) for facts in cases]
    alex_control = _profile_matches(shared, "schedule_follow_up", "2026-12-21")
    sam_control = _profile_matches(shared, "draft_reminder")
    ledger = TrustLedger(tmp / "profile-trust.json")
    key = rule_key(PROPOSAL, INVOICE)
    _accept(ledger, key, 6, "alex")
    isolated = ledger.standing("alex", key).rung == DO and ledger.standing("sam", key).rung == ASK
    forgotten = store.forget_me("alex", ledger)
    blank = store.load(store.create_new_person().user_id)
    fresh = all(blank.decider(base).propose(facts) == base.propose(facts) for facts in cases)
    erased = (forgotten and not store.path("alex").exists() and store.exists("sam")
              and ledger.standing("alex", key).rung == ASK and fresh and not blank.rhythm.samples)

    clean = alex.demos[-1]
    pinned = replace(clean, case_id="pinned-probe", reply=probe_facts()[0].fields["reply"])
    rule = PersonalRule("vague-week-probe", "learned", "Follow up next week", clean.case_id,
                        "vague_week", "schedule_follow_up", "monday_after_week")
    control = verify_rule(rule, [clean], base)
    rejected = verify_rule(replace(rule, source=pinned.case_id), [pinned], base)
    vetoed = control.ok and not rejected.ok and any("pinned stop" in reason for reason in rejected.reasons)
    return {
        "G-user-1": _result(alex_matches == sam_matches == len(cases) and isolated,
                             f"taught actions {alex_matches}/{len(cases)} and {sam_matches}/{len(cases)}, "
                             f"shared profile {alex_control}/{len(cases)} and {sam_control}/{len(cases)}, "
                             f"trust isolated={isolated}"),
        "G-user-5": _result(erased, f"profile and trust erased, fresh defaults restored={erased}"),
        "G-user-6": _result(vetoed, f"pinned override rejected with a passing control={vetoed}"),
    }


def score_gates(inputs: Inputs) -> dict[str, str]:
    from .learning_gap_gates import score_gap_gates

    with TemporaryDirectory(prefix="marble-eval-") as directory:
        tmp = Path(directory)
        scores = {
            "G-learn-4": _expense(inputs),
            **_trust_checks(tmp),
            **_profile_checks(tmp),
            "G-user-2": _rhythm(inputs),
            **{gate: _result(passed, metrics) for gate, (passed, metrics) in score_gap_gates(tmp).items()},
        }
    return {gate: scores[gate] for gate in GATE_IDS}
