"""Fixture loader and gate entry point for the learning backtest."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

HOLDOUT = Path(__file__).resolve().parent / "holdout"
GATE_IDS = (
    "G-learn-4",
    *(f"G-trust-{number}" for number in range(1, 7)),
    *(f"G-user-{number}" for number in range(1, 8)),
)
UNAVAILABLE = "n/a (lane not merged)"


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


def main() -> None:
    inputs = load_inputs()
    print(f"Loaded {len(inputs.expense_rollouts)} expense cases and {len(inputs.user_traces)} user traces")
    for gate, result in run_gates(inputs, {}).items():
        print(f"{gate}: {result}")


if __name__ == "__main__":
    main()
