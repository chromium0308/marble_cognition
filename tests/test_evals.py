import shutil
import subprocess
import sys
from pathlib import Path

from marble_cognition.evals import GATE_IDS, MISSING_GATES, load_inputs, run_gates
from marble_cognition.learning_gates import replay_rhythm
from marble_cognition.models import UIEvent
from marble_cognition.policy import IDLE_BEFORE_OFFER_MS
from marble_cognition.profile.rhythm import MIN_SAMPLES, RhythmTracker


def test_learning_backtest_loads_fixtures_and_runs_registered_checks():
    inputs = load_inputs()
    assert len(inputs.expense_rollouts) == len(inputs.expense_expected) == 6
    assert set(inputs.user_traces) == {"alex", "sam"}

    def rhythm_check(data):
        assert data is inputs
        return "example check result"

    gates = run_gates(inputs, {"G-user-2": rhythm_check})
    assert tuple(gates) == (
        "G-learn-4",
        *(f"G-trust-{number}" for number in range(1, 7)),
        *(f"G-user-{number}" for number in range(1, 8)),
    )
    assert gates.pop("G-user-2") == "example check result"
    assert set(gates.values()) == {"n/a (lane not merged)"}


def test_rhythm_streams_pair_the_same_cases_and_actions_with_different_timing():
    inputs = load_inputs()
    alex = inputs.user_traces["alex"]["events"]
    sam = inputs.user_traces["sam"]["events"]
    action_keys = ("case_id", "type", "target", "marker", "focused_editable")
    assert [tuple(event.get(key) for key in action_keys) for event in alex] == [
        tuple(event.get(key) for key in action_keys) for event in sam
    ]

    for events, pause_range, typing_range in (
        (alex, range(550, 651), range(1, 150)),
        (sam, range(2800, 3201), range(150, 701)),
    ):
        times = [event["t_ms"] for event in events]
        assert times == sorted(set(times))
        opens = [event for event in events if event.get("marker") == "case_open"]
        closes = [event for event in events if event.get("marker") == "case_done"]
        assert len(opens) == len(closes)
        assert len(opens) == len({event["case_id"] for event in opens})
        for previous, following in zip(closes, opens[1:]):
            assert following["t_ms"] - previous["t_ms"] in pause_range
        for case in opens:
            keys = [
                event["t_ms"]
                for event in events
                if event["case_id"] == case["case_id"] and event["type"] == "type"
            ]
            assert len(keys) == 4
            assert all(right - left in typing_range for left, right in zip(keys, keys[1:]))


def test_rhythm_tracks_enough_samples_to_learn_distinct_thresholds():
    streams = [trace["events"] for trace in load_inputs().user_traces.values()]
    learned_thresholds = []
    for stream in streams:
        tracker = RhythmTracker()
        for event in stream:
            tracker.observe(UIEvent(event["t_ms"], event["type"], event["target"]))
        assert len(tracker.rhythm.between_steps_ms) >= MIN_SAMPLES
        assert len(tracker.rhythm.typing_burst_gap_ms) >= MIN_SAMPLES
        learned, interruptions = replay_rhythm(stream)
        assert 600 <= learned <= 3000
        assert learned != IDLE_BEFORE_OFFER_MS
        assert replay_rhythm(stream, learned=False)[0] == IDLE_BEFORE_OFFER_MS
        assert interruptions == 0
        learned_thresholds.append(learned)
    assert len(set(learned_thresholds)) == 2


def test_installed_learning_cli_scores_the_merged_gates(tmp_path):
    command = shutil.which("marble-eval", path=str(Path(sys.executable).parent))
    assert command is not None
    result = subprocess.run([command], cwd=tmp_path, capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr
    gates = dict(line.split(": ", 1) for line in result.stdout.splitlines() if line.startswith("G-"))
    assert gates.keys() == set(GATE_IDS) | MISSING_GATES.keys()
    assert all(gates[gate].startswith(("PASS (", "FAIL (")) for gate in GATE_IDS)
    assert "correct actions" in gates["G-learn-4"]
    assert gates["G-user-2"].startswith("PASS (")
    assert all(gates[gate] == f"n/a ({reason})" for gate, reason in MISSING_GATES.items())
