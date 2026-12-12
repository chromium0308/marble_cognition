"""Replay the bundled demonstrations against the rules and interruption policy."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from statistics import mean

from .decider import RuleDecider
from .models import INVOICE, PURCHASE, Action, Activity, CaseFacts, Mode, Phase, TrackerState
from .policy import TYPING_QUIET_MS, PolicyConfig, QuietPolicy
from .traces import REPO, Rollout, Workflow, invoice_cases, load_all, purchase_cases
from .tracker import WorkflowTracker, case_id_for

TICK_MS = 250
EDITORS = {"Reminder draft", "Follow-up date"}
SAMPLES = {"demo-01", "demo-02", "P-101", "P-102", "P-103", "P-104"}


@dataclass
class Replay:
    rollout: str
    branch_match: bool = False
    param_match: bool = False
    interrupt_while_typing: int = 0
    noise_on_obvious_steps: int = 0
    asked: bool = False
    time_to_first_offer_ms: int | None = None


def replay(workflow: Workflow, rollout: Rollout, cases: dict, policy: QuietPolicy) -> Replay:
    tracker = WorkflowTracker(workflow)
    decider = RuleDecider()
    result = Replay(rollout.id)
    invoice = workflow.id == INVOICE
    case_id = next(
        (case for event in rollout.events if (case := case_id_for(workflow.id, event))),
        rollout.id,
    )
    case = cases[case_id]
    fields = {"name": case["name"]} if invoice else {
        key: case[key] for key in ("item", "total", "preferred")
    }
    tracker.reset(None if invoice else case_id)
    keyboard = pointer = decision_ms = None
    editing = False
    for index, event in enumerate(rollout.events):
        if event.type in {"type", "select"}:
            keyboard = event.t_ms
        if event.type == "select" and event.target in EDITORS:
            editing = True
        if event.type == "click":
            pointer = event.t_ms
            editing = event.target in EDITORS
        if event.target == "Read latest reply":
            fields["reply"] = case["reply"]
        elif event.target == "Check budget":
            fields["budget"] = case["budget"]
        elif event.target == "Inspect vendors":
            fields["vendors"] = case["vendors"]

        state = tracker.observe(event)
        proposal = None
        if state.case_id and state.phase in {Phase.IN_TASK, Phase.AT_DECISION, Phase.ACTING}:
            proposal = decider.propose(CaseFacts(workflow.id, case_id, fields), state)
        if state.phase == Phase.AT_DECISION:
            if decision_ms is None:
                decision_ms = event.t_ms
                action = proposal.action if proposal else None
                branch = rollout.branch_taken(workflow)
                if action and invoice:
                    expected = {"c": "draft_reminder", "d": "schedule_follow_up"}.get(branch)
                    result.branch_match = action.kind == expected
                    if result.branch_match and branch == "c":
                        result.param_match = case_id in action.params.get("body", "")
                    elif result.branch_match and branch == "d":
                        value = action.params.get("date", "")
                        try:
                            parsed = date.fromisoformat(value)
                        except ValueError:
                            pass
                        else:
                            result.param_match = (
                                parsed.isoformat() == value and parsed >= date(2026, 12, 11)
                            )
                elif action and action.kind == "route":
                    queue = action.params.get("queue")
                    result.param_match = bool(queue) and rollout.expected_receipt == f"{case_id} → {queue}"
                    result.branch_match = branch == "route" and result.param_match

        end = rollout.events[index + 1].t_ms if index + 1 < len(rollout.events) else event.t_ms
        for now in range(event.t_ms, max(event.t_ms + 1, end), TICK_MS):
            activity = Activity(
                now,
                None if keyboard is None else now - keyboard,
                None if pointer is None else now - pointer,
                editing,
            )
            mode = policy.decide(state, activity, proposal).mode
            if mode != Mode.SILENT:
                if editing or (keyboard is not None and now - keyboard < TYPING_QUIET_MS):
                    result.interrupt_while_typing += 1
                if state.phase == Phase.IN_TASK:
                    result.noise_on_obvious_steps += 1
            if state.phase == Phase.AT_DECISION:
                result.asked |= mode == Mode.ASK
                if mode == Mode.OFFER and result.time_to_first_offer_ms is None:
                    result.time_to_first_offer_ms = now - decision_ms
    return result


def summarize(rows: list[Replay]) -> dict:
    offers = [row.time_to_first_offer_ms for row in rows if row.time_to_first_offer_ms is not None]
    return {
        "rollouts": len(rows),
        "branch_acc": mean(row.branch_match for row in rows),
        "param_match": mean(row.param_match for row in rows),
        "interrupt_while_typing": sum(row.interrupt_while_typing for row in rows),
        "noise_on_obvious_steps": sum(row.noise_on_obvious_steps for row in rows),
        "ask_rate_at_decision": mean(row.asked for row in rows),
        "time_to_first_offer_ms": mean(offers) if offers else None,
    }


def run(config: PolicyConfig) -> dict:
    cases = {case["id"]: case for case in invoice_cases() + purchase_cases()}
    by_workflow = {
        workflow.id: [replay(workflow, trace, cases, QuietPolicy(config)) for trace in traces]
        for workflow, traces in load_all().values()
    }
    rows = [row for group in by_workflow.values() for row in group]
    if len(rows) != len(SAMPLES) or {row.rollout for row in rows} != SAMPLES:
        raise ValueError("The replay suite must contain each of the six bundled samples exactly once")
    return {
        "overall": summarize(rows),
        "workflows": {key: summarize(group) for key, group in by_workflow.items()},
        "rollouts": [asdict(row) for row in rows],
    }


def holdout_match(case_id: str, action: Action | None, expected: dict) -> bool:
    if action is None:
        return expected["kind"] == "ask"
    if action.kind != expected["kind"]:
        return False

    params = expected["params"]
    if action.kind == "draft_reminder" and case_id not in action.params.get("body", ""):
        return False
    if action.kind == "schedule_follow_up":
        value = action.params.get("date", "")
        try:
            actual = date.fromisoformat(value)
        except ValueError:
            return False
        if actual.isoformat() != value or actual < date.fromisoformat(params["date"]):
            return False
        params = {key: val for key, val in params.items() if key != "date"}
    return all(action.params.get(key) == value for key, value in params.items())


def score_holdout(folder: Path) -> dict:
    groups = {}
    decider, policy = RuleDecider(), QuietPolicy()
    for workflow, filename in ((INVOICE, "invoice.json"), (PURCHASE, "purchase.json")):
        fixtures = json.loads((folder / filename).read_text(encoding="utf-8"))
        if not fixtures or len({fixture["id"] for fixture in fixtures}) != len(fixtures):
            raise ValueError(f"{filename} must contain distinct cases")
        rows = []
        for fixture in fixtures:
            facts = CaseFacts(
                workflow, fixture["id"], fixture["fields"],
                today=fixture.get("today", "2026-12-07"),
            )
            state = TrackerState(workflow, phase=Phase.AT_DECISION, case_id=facts.case_id)
            proposal = decider.propose(facts, state)
            # Holdout fixtures start at a decision with all available facts and no recent input.
            nudge = policy.decide(state, Activity(0, None, None, False), proposal)
            expected = fixture["expected"]
            expect_ask = expected["kind"] == "ask"
            rows.append({
                "match": (
                    nudge.mode == Mode.ASK if expect_ask else
                    nudge.mode == Mode.OFFER and holdout_match(facts.case_id, proposal.action, expected)
                ),
                "raw_match": holdout_match(facts.case_id, proposal.action, expected),
                "always_ask_match": expect_ask,
            })
        groups[workflow] = {
            "cases": len(rows),
            "holdout_acc": mean(row["match"] for row in rows),
            "raw_decider_acc": mean(row["raw_match"] for row in rows),
            "always_ask_acc": mean(row["always_ask_match"] for row in rows),
        }
    total = sum(group["cases"] for group in groups.values())
    return {
        "cases": total,
        "holdout_acc": sum(group["holdout_acc"] * group["cases"] for group in groups.values()) / total,
        "raw_decider_acc": sum(group["raw_decider_acc"] * group["cases"] for group in groups.values()) / total,
        "always_ask_acc": sum(group["always_ask_acc"] * group["cases"] for group in groups.values()) / total,
        "workflows": groups,
    }


def main() -> int:
    result = run(PolicyConfig())
    result["control_no_pause"] = run(PolicyConfig(idle_before_offer_ms=0))
    holdout = REPO / "evals" / "holdout"
    if holdout.is_dir():
        result["holdout"] = score_holdout(holdout)
        print(json.dumps(result["holdout"], indent=2))
    output = Path(REPO, "out", "backtest.json")
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    metrics = result["overall"]
    print(json.dumps(metrics, indent=2))
    print(output)
    return int(metrics["branch_acc"] != 1.0 or metrics["interrupt_while_typing"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
