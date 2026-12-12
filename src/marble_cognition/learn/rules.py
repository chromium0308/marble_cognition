"""The rule language (docs/LEARN_THE_RULE.md 5.2). Hand-written on purpose (2b item 4): it is the format the learner
must write in and the verifier checks, so it has to be small, closed and boring.

A ``RuleSet`` is pure data (pydantic v2, so the same classes give validation and the JSON Schema handed to structured
outputs). ``when`` conditions are ANDed; there is no OR, no arithmetic, no code. ``default`` is always ``ask``: a case no
rule covers is a teaching moment, never a guess.

``lint`` is the static check of a rule set against a workflow's feature vocabulary and allowed actions
(``learn/features.py``). The learner/verifier (L2) call it; it never executes anything.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Op = Literal["eq", "ne", "in", "lt", "le", "gt", "ge", "is_true", "is_false"]
OPS: tuple[str, ...] = ("eq", "ne", "in", "lt", "le", "gt", "ge", "is_true", "is_false")
ActionKind = Literal["draft_reminder", "schedule_follow_up", "route", "open_case"]  # = models.Action.kind
ORDERING_OPS = ("lt", "le", "gt", "ge")
_IDENT = re.compile(r"^[a-z][a-z0-9_]*$")

Scalar = bool | int | float | str


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Condition(_Strict):
    feature: str
    op: Op
    value: Scalar | list[Scalar] | None = None  # list for ``in``; absent for ``is_true`` / ``is_false``

    @model_validator(mode="after")
    def _shape(self) -> "Condition":
        v = self.value
        if self.op in ("is_true", "is_false"):
            if v is not None:
                raise ValueError(f"{self.op} takes no value")
        elif self.op == "in":
            if not isinstance(v, list) or not v:
                raise ValueError("in needs a non-empty list value")
            if any(isinstance(x, list) or x is None for x in v):
                raise ValueError("in needs a flat list of scalars")
        elif self.op in ORDERING_OPS:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError(f"{self.op} needs a number")
        else:  # eq / ne
            if v is None or isinstance(v, list):
                raise ValueError(f"{self.op} needs one scalar value")
        return self


class RuleAction(_Strict):
    kind: ActionKind
    params: dict[str, str] = Field(default_factory=dict)
    label: str | None = None  # optional human label; "{case_id}" is filled in. Default: derived from the kind


class Rule(_Strict):
    id: str
    when: list[Condition] = Field(min_length=1)
    action: RuleAction
    say: str  # the sentence the person reads; "{feature}" placeholders are filled from the feature values
    source: list[str] = Field(default_factory=list)  # demonstration ids that support the rule
    pinned: bool = False  # safety rules a learned/personal rule may never outrank or contradict (verifier, L2)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _IDENT.match(v):
            raise ValueError("rule id must be lower_snake_case")
        return v


class Precedence(_Strict):
    """``winner`` outranks ``loser`` when both match. ``why`` is shown to the person."""

    winner: str
    loser: str
    why: str

    @model_validator(mode="before")
    @classmethod
    def _from_triple(cls, data: Any) -> Any:  # the brief writes it as ["winner", "loser", "why"]
        if isinstance(data, (list, tuple)):
            if len(data) != 3:
                raise ValueError("precedence is [winner, loser, why]")
            return {"winner": data[0], "loser": data[1], "why": data[2]}
        return data


class RuleSet(_Strict):
    workflow_id: str
    version: int = Field(default=1, ge=1)
    rules: list[Rule] = Field(default_factory=list)
    precedence: list[Precedence] = Field(default_factory=list)
    default: Literal["ask"] = "ask"

    @model_validator(mode="after")
    def _consistent(self) -> "RuleSet":
        ids = [r.id for r in self.rules]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"duplicate rule ids: {', '.join(dup)}")
        known = set(ids)
        for p in self.precedence:
            for rid in (p.winner, p.loser):
                if rid not in known:
                    raise ValueError(f"precedence names unknown rule '{rid}'")
            if p.winner == p.loser:
                raise ValueError(f"precedence puts '{p.winner}' over itself")
        if _has_cycle([(p.winner, p.loser) for p in self.precedence]):
            raise ValueError("precedence contains a cycle (a over b over ... over a)")
        return self

    def rule(self, rule_id: str) -> Rule:
        return next(r for r in self.rules if r.id == rule_id)


def _has_cycle(edges: list[tuple[str, str]]) -> bool:
    out: dict[str, list[str]] = {}
    for a, b in edges:
        out.setdefault(a, []).append(b)
    state: dict[str, int] = {}  # 1 = on the stack, 2 = done

    def visit(n: str) -> bool:
        if state.get(n) == 1:
            return True
        if state.get(n) == 2:
            return False
        state[n] = 1
        if any(visit(m) for m in out.get(n, [])):
            return True
        state[n] = 2
        return False

    return any(visit(n) for n in list(out))


# ------------------------------------------------------------------------------------------------ JSON in / out

def ruleset_json_schema() -> dict[str, Any]:
    """JSON Schema for ``RuleSet`` (what the learner hands to structured outputs)."""
    return RuleSet.model_json_schema()


def dumps(rs: RuleSet) -> str:
    """Canonical JSON: stable key order, so equal rule sets give identical bytes."""
    return json.dumps(rs.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"


def loads(text: str) -> RuleSet:
    return RuleSet.model_validate_json(text)


def save(rs: RuleSet, path: str | Path) -> None:
    Path(path).write_text(dumps(rs), encoding="utf-8")


def load(path: str | Path) -> RuleSet:
    return loads(Path(path).read_text(encoding="utf-8"))


def features_used(rs: RuleSet) -> set[str]:
    return {c.feature for r in rs.rules for c in r.when}


# ------------------------------------------------------------------------------------------------ static check

def lint(rs: RuleSet, spec: Any, allowed_actions: dict[str, dict[str, tuple[str, ...] | None]] | None = None) -> list[str]:
    """Problems with ``rs`` against a workflow vocabulary; empty list = well-formed.

    ``spec`` maps feature name -> ``features.Feature`` (``features.feature_spec(workflow_id)`` returns one).
    ``allowed_actions`` maps action kind -> {param name: allowed values, or None = filled in at runtime}; a kind that
    is absent is not allowed for the workflow, a param that is absent is not allowed for the kind.
    """
    out: list[str] = []
    for r in rs.rules:
        for c in r.when:
            f = spec.get(c.feature)
            if f is None:
                out.append(f"{r.id}: unknown feature '{c.feature}'")
                continue
            out.extend(f"{r.id}: {m}" for m in _check_condition(c, f))
        if allowed_actions is not None:
            params = allowed_actions.get(r.action.kind)
            if params is None:
                out.append(f"{r.id}: action '{r.action.kind}' is not allowed for {rs.workflow_id}")
                continue
            for k, v in r.action.params.items():
                if k not in params:
                    out.append(f"{r.id}: param '{k}' is not allowed for {r.action.kind}")
                elif params[k] is not None and v not in params[k]:
                    out.append(f"{r.id}: {k}='{v}' is not one of {list(params[k])}")
    return out


def _check_condition(c: Condition, f: Any) -> list[str]:
    msgs: list[str] = []
    if f.kind == "bool":
        if c.op not in ("is_true", "is_false", "eq", "ne") or (c.op in ("eq", "ne") and not isinstance(c.value, bool)):
            msgs.append(f"'{c.feature}' is a bool: use is_true / is_false (or eq/ne with true/false), not {c.op} {c.value!r}")
    elif f.kind == "number":
        vals = c.value if c.op == "in" else [c.value]
        if c.op in ("is_true", "is_false") or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in vals):
            msgs.append(f"'{c.feature}' is a number: {c.op} {c.value!r} doesn't fit")
    else:  # enum
        if c.op in ORDERING_OPS or c.op in ("is_true", "is_false"):
            msgs.append(f"'{c.feature}' is an enum: {c.op} doesn't apply")
        else:
            vals = c.value if c.op == "in" else [c.value]
            bad = [x for x in vals if x not in f.values]
            if bad:
                msgs.append(f"'{c.feature}' has no value {bad!r}; choose from {list(f.values)}")
    return msgs
