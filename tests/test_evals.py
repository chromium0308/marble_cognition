import runpy
from pathlib import Path


BACKTEST = runpy.run_path(str(Path(__file__).resolve().parents[1] / "evals" / "learning_backtest.py"))


def test_learning_backtest_loads_fixtures_and_runs_registered_checks():
    inputs = BACKTEST["load_inputs"]()
    assert len(inputs.expense_rollouts) == len(inputs.expense_expected) == 6
    assert set(inputs.user_traces) == {"alex", "sam"}

    def rhythm_check(data):
        assert data is inputs
        return "example check result"

    gates = BACKTEST["run_gates"](inputs, {"G-user-2": rhythm_check})
    assert tuple(gates) == (
        "G-learn-4",
        *(f"G-trust-{number}" for number in range(1, 7)),
        *(f"G-user-{number}" for number in range(1, 8)),
    )
    assert gates.pop("G-user-2") == "example check result"
    assert set(gates.values()) == {"n/a (lane not merged)"}


def test_rhythm_streams_pair_the_same_cases_and_actions_with_different_timing():
    inputs = BACKTEST["load_inputs"]()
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
        assert len(opens) == len(closes) == 3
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
