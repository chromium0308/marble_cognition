"""Learned label map: what each control on a desk means to the workflow, counted from its rollouts.

Every rollout event carries ``target`` (the control's label) and ``node_id`` (ground truth), so nothing here is
written per workflow. ``learn`` derives:

- label -> node: by counting. A label seen on two nodes is ambiguous and never guessed.
- terminal labels: the last event of each rollout that reaches a terminal node of workflow.json. If that event only
  reads the result back (``observe``), the click before it ended the case too.
- forms: a click followed, on the same node, by typing or selecting opens a form; the later labels are inside it.
- the case-open pattern: from the first events' labels ("INV-118 · Alder Studio"), else from case-like rollout ids
  ("P-101"), for desks that open on a case without a click.

A label never seen in a rollout falls back to the node labels in workflow.json, else it is unknown (None), and the
tracker stays on its current node.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import groupby
from pathlib import Path
from typing import Iterable, Sequence

from ..models import UIEvent
from ..traces import DATA, REPO, Rollout, Workflow, load_all

# Where workflow folders live: Marble's samples, then our own.
DATA_ROOTS: tuple[Path, ...] = (DATA, REPO / "data")

# Separators a desk may put between a case id and its name ("INV-118 · Alder Studio").
_SEP = r"\s*[·•|:—–-]\s*"
_CASE_BUTTON = re.compile(rf"^([A-Za-z]+)-\d+{_SEP}\S.*$")
_CASE_ID = re.compile(r"^([A-Z]+)-\d+$")  # upper case, so a recording name like "demo-01" is not a case id
_FIELD_EVENTS = ("type", "select")


def norm(label: str) -> str:
    return " ".join(label.split()).casefold()


def _pattern(prefixes: Iterable[str]) -> re.Pattern[str] | None:
    alternatives = "|".join(sorted({p.upper() for p in prefixes}))
    if not alternatives:
        return None
    return re.compile(rf"^((?:{alternatives})-\d+){_SEP}\S.*$", re.IGNORECASE)


def learn_case_pattern(labels: Iterable[str]) -> re.Pattern[str] | None:
    """Regex for the buttons that open a case, from example labels; group 1 is the case id. None if none look like it.

    ``INV-118 · Alder Studio``, ``INV-204 · Fern Workshop`` -> ``^((?:INV)-\\d+)<separator>\\S.*$``
    """
    matches = (_CASE_BUTTON.match(" ".join(label.split())) for label in labels)
    return _pattern(m.group(1) for m in matches if m)


@dataclass(frozen=True)
class LabelMap:
    """One workflow's learned labels. All label keys are normalised (see ``norm``)."""

    nodes: dict[str, str] = field(default_factory=dict)  # label -> node, seen on exactly one node
    ambiguous: frozenset[str] = frozenset()  # labels seen on two or more nodes
    node_labels: dict[str, str] = field(default_factory=dict)  # fallback: workflow.json's own node labels
    terminal: frozenset[str] = frozenset()  # click/observe on these ends the case
    case_pattern: re.Pattern[str] | None = None  # group 1 = case id
    case_node: str | None = None  # node a case-open click lands on (None: opening a case is not a workflow node)
    toggles: frozenset[str] = frozenset()  # labels that open/close a form
    form_of: dict[str, str] = field(default_factory=dict)  # label inside a form -> its toggle

    def case_id(self, event: UIEvent) -> str | None:
        """Case id if this event opens a case, else None."""
        if self.case_pattern is None or event.type not in ("click", "select"):
            return None
        m = self.case_pattern.match(" ".join(event.target.split()))
        return m.group(1).upper() if m else None

    def node_for(self, event: UIEvent) -> str | None:
        """Workflow node of this event, from its label and type only (never ``event.node_id``). None if unknown."""
        if self.case_id(event) is not None:
            return self.case_node
        key = norm(event.target)
        if key in self.ambiguous:
            return None
        return self.nodes.get(key) or self.node_labels.get(key)

    def is_terminal(self, event: UIEvent) -> bool:
        return event.type in ("click", "observe") and norm(event.target) in self.terminal


def _unique(pairs: Iterable[tuple[str, str]]) -> tuple[dict[str, str], frozenset[str]]:
    """(key -> the one value it was seen with, keys seen with several values)."""
    seen: dict[str, set[str]] = {}
    for key, value in pairs:
        seen.setdefault(key, set()).add(value)
    return ({k: next(iter(v)) for k, v in seen.items() if len(v) == 1},
            frozenset(k for k, v in seen.items() if len(v) > 1))


def learn(workflow: Workflow, rollouts: Sequence[Rollout]) -> LabelMap:
    """Learn a workflow's label map. With no rollouts it still knows the node labels of workflow.json."""
    firsts = [r.events[0] for r in rollouts if r.events]
    case_pattern = learn_case_pattern(e.target for e in firsts if e.type in ("click", "select"))
    case_node = None
    if case_pattern is not None:
        opened = Counter(e.node_id for e in firsts if case_pattern.match(" ".join(e.target.split())))
        case_node = opened.most_common(1)[0][0]
    else:
        case_pattern = _pattern(m.group(1) for m in (_CASE_ID.match(r.id) for r in rollouts) if m)

    def is_case_button(e: UIEvent) -> bool:
        return case_pattern is not None and bool(case_pattern.match(" ".join(e.target.split())))

    events = [e for r in rollouts for e in r.events if not is_case_button(e)]
    nodes, ambiguous = _unique((norm(e.target), e.node_id) for e in events if e.node_id in workflow.nodes)
    node_labels, shared = _unique((norm(label), node) for node, label in workflow.nodes.items())

    ends = {n for n in workflow.nodes if not workflow.successors(n)}
    terminal: set[str] = set()
    for r in rollouts:
        if not r.events or r.events[-1].node_id not in ends:
            continue  # stopped half way: teaches nothing about how a case ends
        last = r.events[-1]
        terminal.add(norm(last.target))
        if last.type == "observe":  # only reading the result back: the click before it did the work
            click = next((e for e in reversed(r.events) if e.type == "click"), None)
            if click is not None and not is_case_button(click):
                terminal.add(norm(click.target))

    fields = {norm(e.target) for e in events if e.type in _FIELD_EVENTS}
    inside: list[tuple[str, str]] = []
    toggles: set[str] = set()
    for r in rollouts:
        for _, run in groupby(r.events, key=lambda e: e.node_id):
            opener, *rest = run
            key = norm(opener.target)
            if opener.type != "click" or is_case_button(opener) or key in fields:
                continue
            if any(e.type in _FIELD_EVENTS for e in rest):
                toggles.add(key)
                inside += [(norm(e.target), key) for e in rest if norm(e.target) != key]
    form_of, _ = _unique(inside)

    return LabelMap(
        nodes=nodes, ambiguous=ambiguous | (shared - nodes.keys()), node_labels=node_labels,
        terminal=frozenset(terminal), case_pattern=case_pattern, case_node=case_node,
        toggles=frozenset(toggles), form_of=form_of,
    )


@lru_cache(maxsize=None)
def _load(roots: tuple[Path, ...]) -> dict[str, LabelMap]:
    return {wid: learn(wf, rollouts) for root in roots for wid, (wf, rollouts) in load_all(root).items()}


def labels_for(workflow_id: str) -> LabelMap | None:
    """The map learned from the rollouts on disk (cached), or None if there is no such workflow folder."""
    return _load(DATA_ROOTS).get(workflow_id)
