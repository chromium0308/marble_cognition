"""Offline learning backtest. Run with `uv run marble-eval` from the checkout.

Subcommand `uv run marble-eval replay-samples`: replay the six bundled sample rollouts (sample_replay.py).
"""

import json
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .traces import REPO

HOLDOUT = REPO / "evals" / "holdout"
GATE_IDS = (
    "G-learn-4",
    *(f"G-trust-{number}" for number in range(1, 7)),
    *(f"G-user-{number}" for number in range(1, 8)),
)
UNAVAILABLE = "n/a (lane not merged)"
MISSING_GATES = {
    "G-learn-2": "L10 learned purchase conversion and paired holdout are pending (#45)",
    "G-conv-1": "L10 learned purchase conversion is pending (#45)",
    "G-conv-2": "L11 held-out reply classifier is pending (#46)",
    "G-conv-3": "L10 learned invoice conversion and L11 classifier are pending (#45, #46)",
    "G-conv-5": "L10 decision-logic conversion is pending (#45)",
}


@dataclass(frozen=True)
class Inputs:
    expense_rollouts: dict[str, dict]
    expense_expected: dict[str, dict]
    user_traces: dict[str, dict]


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_index(folder: Path, id_field: str) -> dict[str, dict]:
    records = {}
    for path in sorted(folder.glob("*.json")):
        record = _read_json(path)
        if record[id_field] != path.stem:
            raise ValueError(f"{path}: {id_field} must match the filename")
        records[path.stem] = record
    if not records:
        raise ValueError(f"{folder}: no fixtures")
    return records


def load_inputs(root: Path = HOLDOUT) -> Inputs:
    expense = root / "expense"
    rollouts = _load_index(expense / "rollouts", "rollout_id")
    expected = _read_json(expense / "expected.json")
    if rollouts.keys() != expected.keys():
        raise ValueError("Expense rollout IDs and frozen label IDs differ")
    if any(rollout["case"]["id"] != case_id for case_id, rollout in rollouts.items()):
        raise ValueError("Expense rollout ID and case ID differ")
    return Inputs(rollouts, expected, _load_index(root / "users", "user_id"))


def run_gates(
    inputs: Inputs, checks: Mapping[str, Callable[[Inputs], str]]
) -> dict[str, str]:
    unknown = checks.keys() - set(GATE_IDS)
    if unknown:
        raise ValueError(f"Unknown learning backtest gates: {', '.join(sorted(unknown))}")
    return {
        gate: checks[gate](inputs) if gate in checks else UNAVAILABLE
        for gate in GATE_IDS
    }


def main(argv: list[str] | None = None) -> int | None:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["replay-samples"]:
        from .sample_replay import main as replay_samples

        return replay_samples()

    from .learning_gates import score_gates

    inputs = load_inputs()
    print(f"Loaded {len(inputs.expense_rollouts)} expense cases and {len(inputs.user_traces)} user traces")
    for gate, result in score_gates(inputs).items():
        print(f"{gate}: {result}")
    for gate, reason in MISSING_GATES.items():
        print(f"{gate}: n/a ({reason})")


if __name__ == "__main__":
    raise SystemExit(main())
