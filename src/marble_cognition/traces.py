"""Load Marble's workflow maps and demonstrations (rollouts) into typed objects."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .models import UIEvent

REPO = Path(__file__).resolve().parents[2]
UPSTREAM = REPO / "upstream" / "make-it-hackathon"
DATA = UPSTREAM / "data"
LOCAL_DATA = REPO / "data"  # our own workflows, same layout (the submodule is read-only)
EXPENSE = "expense-claims"


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    condition: str | None
    unknown: bool = False  # True when the map says "condition": null, i.e. the rule is what we must learn


@dataclass(frozen=True)
class Workflow:
    id: str
    title: str
    nodes: dict[str, str]  # id -> label
    edges: tuple[Edge, ...]
    open_question: str

    def successors(self, node_id: str) -> list[str]:
        return [e.dst for e in self.edges if e.src == node_id]

    def decision_nodes(self) -> set[str]:
        """Nodes after which the next step is not obvious: an outgoing edge has an unknown (null) condition."""
        return {e.src for e in self.edges if e.unknown}

    def entry(self) -> str:
        targets = {e.dst for e in self.edges}
        return next(n for n in self.nodes if n not in targets)


@dataclass(frozen=True)
class Rollout:
    workflow_id: str
    id: str
    events: tuple[UIEvent, ...]
    viewport: tuple[int, int]
    recording: Path | None
    operator_feedback: str | None = None
    expected_receipt: str | None = None
    raw: dict = field(default_factory=dict, compare=False, repr=False)

    def branch_taken(self, wf: Workflow) -> str | None:
        """Node id of the first node visited after a decision node (ground truth for evals)."""
        decision = wf.decision_nodes()
        seen = [e.node_id for e in self.events]
        for prev, nxt in zip(seen, seen[1:]):
            if prev in decision and nxt != prev:
                return nxt
        return None


def load_workflow(folder: Path) -> Workflow:
    g = json.loads((folder / "workflow.json").read_text(encoding="utf-8"))
    return Workflow(
        id=g["workflow_id"],
        title=g["title"],
        nodes={n["id"]: n["label"] for n in g["nodes"]},
        edges=tuple(Edge(e["from"], e["to"], e.get("condition"), "condition" in e and e["condition"] is None) for e in g["edges"]),
        open_question=g["open_question"],
    )


def _event(e: dict) -> UIEvent:
    return UIEvent(
        t_ms=e["t_ms"], type=e["type"], target=e["target"], x=e.get("x"), y=e.get("y"),
        value=e.get("value"), node_id=e.get("node_id"),
    )


def load_rollouts(folder: Path) -> list[Rollout]:
    out = []
    for p in sorted((folder / "rollouts").glob("*.json")):
        t = json.loads(p.read_text(encoding="utf-8"))
        out.append(Rollout(
            workflow_id=t["workflow_id"], id=t["rollout_id"], events=tuple(_event(e) for e in t["events"]),
            viewport=(t["viewport"]["width"], t["viewport"]["height"]),
            recording=(folder / t["recording"]) if t.get("recording") else None,
            operator_feedback=t.get("operator_feedback"), expected_receipt=t.get("expected_receipt"), raw=t,
        ))
    return out


def load_all(data_root: Path = DATA) -> dict[str, tuple[Workflow, list[Rollout]]]:
    """{workflow_id: (workflow, rollouts)} for every folder with a workflow.json."""
    result = {}
    for wf_file in sorted(data_root.glob("*/workflow.json")):
        wf = load_workflow(wf_file.parent)
        result[wf.id] = (wf, load_rollouts(wf_file.parent))
    return result


def load_by_id(workflow_id: str) -> tuple[Workflow, list[Rollout]]:
    """One workflow and its rollouts, wherever it lives: Marble's data or ours. KeyError if neither has it."""
    for root in (DATA, LOCAL_DATA):
        if (folder := root / workflow_id).joinpath("workflow.json").is_file():
            return load_workflow(folder), load_rollouts(folder)
    raise KeyError(workflow_id)


def expense_cases() -> list[dict]:
    return json.loads((REPO / "desks" / "expense" / "cases.json").read_text(encoding="utf-8"))


def invoice_cases() -> list[dict]:
    return json.loads((REPO / "data" / "cases" / "invoice.json").read_text(encoding="utf-8"))


def purchase_cases() -> list[dict]:
    return json.loads((UPSTREAM / "app" / "purchase" / "cases.json").read_text(encoding="utf-8"))
