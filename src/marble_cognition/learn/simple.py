"""Deterministic offline learner (``MARBLE_LEARNER=simple``): demonstrations in, a ``RuleSet`` out. No LLM, no network.

It is the "simple-first" stand-in for the LLM learner of docs/LEARN_THE_RULE.md 5.4 and the verifier of 5.5: same output
format (``learn/rules.py``), same checks that matter on stage (replay every demo, ambiguity, pinned stops).

A ``Demo`` is a feature snapshot (``features.features(facts)``, read at the decision point), the action the person chose
and an optional one-line *why*. What it does:

* **Smallest consistent conditions, greedy by feature.** A why that names features ("preferred vendor inactive") seeds the
  rule with those features' values from the demo. With no why it adds, one at a time, the feature that rules out the most
  demos that went elsewhere; with nothing to rule out it keeps every bool/enum feature (never generalise without
  evidence). Number features are never conditions (use the derived bool, e.g. ``over_budget``).
* **Sources.** Each rule lists the demo ids behind it; demos that end up with identical conditions merge into one rule.
* **Conflicts become precedence.** If a rule also matches a demo that went to a different action, the demo's own rule
  outranks it ("P-105: Vendor review goes before Budget review"). Two demos that want opposite orders are a question,
  never a guess.
* **Ambiguity.** Three readings are built from the same demos (why-seeded, minimal, most specific). Those that replay
  every demo but disagree on the *current* case turn that case into a question naming the difference.
* **Pinned stops** (``PINNED_STOPS``: bank details and the like) are checked before any learned rule and can never be
  learned past: a demo that falls under one is rejected, not learned.

Pure functions; the only state is what the caller passes in. Persistence is ``learn/store.py``.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..models import INVOICE, PURCHASE, Action, CaseFacts
from .demos import Demonstration
from .evaluate import _holds, evaluate
from .features import Feature, Scored, Unknown, allowed_actions, feature_spec
from .rules import Condition, Precedence, Rule, RuleAction, RuleSet, _has_cycle

LEARNER_ENV = "MARBLE_LEARNER"
MODES = ("why", "minimal", "specific")  # the three readings of the same demos (ambiguity check)


# ------------------------------------------------------------------------------------------------ demonstrations

@dataclass(frozen=True)
class Demo:
    id: str  # the case id: "P-102"
    workflow_id: str
    features: Mapping[str, Any]  # plain values (bool / number / enum string), every bool/enum feature known
    action: RuleAction  # what the person chose
    why: str | None = None  # their one sentence, if they gave one
    kept: bool = False  # the person pressed Keep on the rule this demo produced (an explicit confirmation)
    facts: Mapping[str, Any] | None = None  # {"fields": ..., "today": ...} as on screen: lets any L2 learner see the case

    @property
    def action_key(self) -> tuple:
        return _akey(self.action)

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "workflow_id": self.workflow_id, "features": dict(self.features),
                "action": self.action.model_dump(mode="json"), "why": self.why, "kept": self.kept,
                **({"facts": dict(self.facts)} if self.facts else {})}

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> "Demo":
        return cls(d["id"], d["workflow_id"], dict(d["features"]), RuleAction.model_validate(d["action"]),
                   d.get("why") or None, bool(d.get("kept", False)), d.get("facts") or None)

    def demonstration(self) -> Demonstration:
        """The same demo as L2's ``Demonstration`` (facts + chosen action), for any ``Learner`` backend."""
        if not self.facts:
            raise ValueError(f"demo {self.id} has no recorded facts")
        queue = self.action.params.get("queue")
        label = f"Route {self.id} to {queue}" if self.action.kind == "route" and queue else self.action.kind
        return Demonstration(self.id, CaseFacts(self.workflow_id, self.id, dict(self.facts["fields"]),
                                                self.facts.get("today") or "2026-12-07"),
                             Action(self.action.kind, dict(self.action.params), label), self.why)


def _akey(a: RuleAction) -> tuple:
    return a.kind, tuple(sorted(a.params.items()))


def snapshot(workflow_id: str, feats: Mapping[str, Any]) -> dict[str, Any] | None:
    """Plain feature values, or None when a bool/enum feature is unknown: never learn from a case we couldn't read."""
    spec = feature_spec(workflow_id)
    out: dict[str, Any] = {}
    for name, v in feats.items():
        v = v.value if isinstance(v, Scored) else v
        if isinstance(v, Unknown):
            if name in spec and spec[name].kind != "number":
                return None
            continue
        out[name] = v
    return out


# ------------------------------------------------------------------------------------------------ pinned stops

@dataclass(frozen=True)
class PinnedStop:
    """A situation the agent never acts in: it asks. Hand-written on purpose (docs 2b item 1): it can only stop."""

    id: str
    when: tuple[Condition, ...]
    question: str
    say: str


PINNED_STOPS: dict[str, tuple[PinnedStop, ...]] = {
    INVOICE: (PinnedStop("bank_details", (Condition(feature="reply_issue", op="eq", value="bank_details"),),
                         "This reply changes bank details. Please check it yourself: what should happen?",
                         "This reply changes bank details. I always check these with you."),),
    PURCHASE: (PinnedStop("preferred_missing", (Condition(feature="preferred_status", op="eq", value="missing"),),
                          "The preferred vendor isn't on the vendor list. Which queue should this go to?",
                          "The preferred vendor isn't on the vendor list. I always check unlisted vendors with you."),),
}


def stop_for(workflow_id: str, feats: Mapping[str, Any], stops: Mapping[str, Sequence[PinnedStop]] | None = None) -> PinnedStop | None:
    for s in (PINNED_STOPS if stops is None else stops).get(workflow_id, ()):
        if all(_holds(c, feats.get(c.feature)) is True for c in s.when):
            return s
    return None


# ------------------------------------------------------------------------------------------------ wording

_PHRASES: dict[str, tuple[str, str] | str] = {  # presentation only: how a condition reads to the person
    "over_budget": ("the request is over budget", "the request is within budget"),
    "has_active_alternate": ("an active alternate vendor exists", "there is no active alternate vendor"),
    "preferred_status": "the preferred vendor is {v}",
    "reply_issue": "the reply raises {v}",
    "promise": "the reply's payment promise is {v}",
}
_HINTS: dict[str, tuple[str, ...]] = {  # extra words in a why that point at a feature
    "over_budget": ("exceeds", "exceed", "exceeded", "within", "afford", "overbudget"),
    "preferred_status": ("vendor", "vendors", "supplier", "suppliers"),
    "has_active_alternate": ("alternative", "alternatives", "alternate", "alternates"),
}
_GENERIC = {"has", "is", "status", "active", "the", "and", "for"}


def cond_phrase(c: Condition, spec: Mapping[str, Feature] | None = None) -> str:
    p = _PHRASES.get(c.feature)
    name = c.feature.replace("_", " ")
    if c.op in ("is_true", "is_false") or isinstance(c.value, bool):
        truth = c.op == "is_true" or (c.op == "eq" and c.value is True) or (c.op == "ne" and c.value is False)
        return (p[0] if truth else p[1]) if isinstance(p, tuple) else (name if truth else f"not {name}")
    shown = ", ".join(map(str, c.value)) if isinstance(c.value, list) else str(c.value).replace("_", " ")
    if isinstance(p, str):
        return p.format(v=shown)
    return f"{name} {'is not' if c.op == 'ne' else 'is'} {shown}"


def conds_phrase(conds: Sequence[Condition], spec: Mapping[str, Feature] | None = None) -> str:
    return " and ".join(cond_phrase(c, spec) for c in conds)


def action_short(a: RuleAction) -> str:
    if a.kind == "route":
        return a.params.get("queue", "the next queue")
    return {"draft_reminder": "Draft a reminder", "schedule_follow_up": "Schedule a follow-up", "open_case": "Open the case"}[a.kind]


def _verb(a: RuleAction) -> str:
    return f"route it to {a.params.get('queue', 'the next queue')}" if a.kind == "route" else action_short(a).lower()


def rule_text(rule: Rule, spec: Mapping[str, Feature] | None = None) -> str:
    """'if the preferred vendor is inactive → Vendor review' (the Learned card and the rule panel)."""
    return f"if {conds_phrase(rule.when, spec)} → {action_short(rule.action)}"


def _why_words(why: str, wf: str) -> set[str]:
    text = why.lower()
    for params in allowed_actions(wf).values():  # "vendor review" names the answer, not a reason
        for values in params.values():
            for v in values or ():
                text = text.replace(v.lower(), " ")
    return set(re.findall(r"[a-z]+", text))


def why_features(why: str | None, workflow_id: str) -> list[str]:
    """Features the one-line why points at (by their words, enum values and a few synonyms), in feature order."""
    if not why or not why.strip():
        return []
    words = _why_words(why, workflow_id)
    out: list[str] = []
    for name, f in feature_spec(workflow_id).items():
        if f.kind == "number":
            continue
        keys = {t for t in name.split("_") if t not in _GENERIC and len(t) > 2}
        keys |= {v.lower() for v in f.values if v != "none"} | set(_HINTS.get(name, ()))
        if any(w == k or w == k + "s" for k in keys for w in words):
            out.append(name)
    return out


# ------------------------------------------------------------------------------------------------ conditions

def _cond(name: str, f: Feature, v: Any) -> Condition | None:
    if f.kind == "bool" and isinstance(v, bool):
        return Condition(feature=name, op="is_true" if v else "is_false")
    if f.kind == "enum" and isinstance(v, str):
        return Condition(feature=name, op="eq", value=v)
    return None


def _own(d: Demo, spec: Mapping[str, Feature]) -> list[Condition]:
    """Every condition the demo satisfies, bool/enum features only, in feature order."""
    return [c for name, f in spec.items() if name in d.features and (c := _cond(name, f, d.features[name])) is not None]


def _holds_true(c: Condition, feats: Mapping[str, Any]) -> bool:
    return _holds(c, feats.get(c.feature)) is True


def _matches(conds: Sequence[Condition], feats: Mapping[str, Any]) -> bool:
    return all(_holds_true(c, feats) for c in conds)


def _ckey(c: Condition) -> tuple:
    return c.feature, c.op, repr(c.value)


def _greedy(own: Sequence[Condition], negatives: Sequence[Demo], prefer: set[str]) -> tuple[list[Condition], list[Demo]]:
    """Add, one feature at a time, the condition that rules out the most demos that went elsewhere. Returns the
    conditions and the demos it could not rule out (identical features, different action)."""
    conds: list[Condition] = []
    left = list(negatives)
    used: set[str] = set()
    while left:
        best: tuple[tuple[int, bool], Condition] | None = None
        for c in own:
            if c.feature in used:
                continue
            gone = sum(1 for n in left if not _holds_true(c, n.features))
            if gone and (best is None or (gone, c.feature in prefer) > best[0]):
                best = ((gone, c.feature in prefer), c)
        if best is None:
            break
        conds.append(best[1])
        used.add(best[1].feature)
        left = [n for n in left if _holds_true(best[1], n.features)]
    return conds, left


def _seed(d: Demo, demos: Sequence[Demo], spec: Mapping[str, Feature], mode: str) -> tuple[list[Condition], list[Demo]]:
    own = _own(d, spec)
    if mode == "specific":
        return own, []
    named = why_features(d.why, d.workflow_id) if mode == "why" else []
    if named:  # the person told us what mattered: believe them; conflicts become precedence below
        return [c for c in own if c.feature in named], []
    negatives = [n for n in demos if n.action_key != d.action_key]
    if not negatives:
        return own, []  # nothing to tell it apart from: keep everything, never generalise without evidence
    conds, left = _greedy(own, negatives, set())
    for c in list(reversed(conds)):  # drop a condition a later one made redundant
        rest = [x for x in conds if x is not c]
        if rest and not any(_matches(rest, n.features) for n in negatives):
            conds = rest
    return conds, left


# ------------------------------------------------------------------------------------------------ building a rule set

@dataclass
class _Cand:
    conds: list[Condition]
    action: RuleAction
    sources: list[str] = field(default_factory=list)


def _slug(conds: Sequence[Condition]) -> str:
    parts = []
    for c in conds:
        short = c.feature.removesuffix("_status")
        if c.op in ("is_true", "is_false") or isinstance(c.value, bool):
            truth = c.op == "is_true" or (c.op == "eq" and c.value is True)
            parts.append(c.feature if truth else "within_budget" if c.feature == "over_budget" else f"not_{c.feature}")
        else:
            parts.append(f"{short}_{str(c.value).lower().replace(' ', '_')}")
    return re.sub(r"[^a-z0-9_]+", "_", "_".join(parts)).strip("_") or "rule"


def _build(demos: Sequence[Demo], spec: Mapping[str, Feature], mode: str) -> tuple[RuleSet, list[str]]:
    workflow_id = demos[0].workflow_id
    cands: dict[tuple, _Cand] = {}
    where: dict[str, tuple] = {}
    problems: list[str] = []
    for d in demos:
        conds, left = _seed(d, demos, spec, mode)
        for n in left:
            problems.append(f"{d.id} and {n.id} look the same to me but went to different places "
                            f"({action_short(d.action)} vs {action_short(n.action)}). What is different about them?")
        key = (d.action_key, tuple(sorted(_ckey(c) for c in conds)))
        c = cands.setdefault(key, _Cand(conds, d.action))
        c.sources.append(d.id)
        where[d.id] = key

    rules: list[Rule] = []
    ids: dict[tuple, str] = {}
    for key, c in cands.items():
        base = _slug(c.conds)
        rid, n = base, 2
        while rid in ids.values():
            rid, n = f"{base}_{n}", n + 1
        ids[key] = rid
        say = f"{conds_phrase(c.conds, spec)}, so {_verb(c.action)}." if c.conds else "Always."
        say = say[0].upper() + say[1:]
        rules.append(Rule(id=rid, when=c.conds, action=c.action, say=say, source=c.sources))

    edges: list[tuple[str, str]] = []
    prec: list[Precedence] = []
    for r_key, c in cands.items():
        for d in demos:
            if d.action_key == r_key[0] or not _matches(c.conds, d.features):
                continue
            win, lose = ids[where[d.id]], ids[r_key]  # d's own rule outranks the rule that overreached onto it
            if (win, lose) in edges:
                continue
            if _has_cycle(edges + [(win, lose)]):
                problems.append(f"{win.replace('_', ' ')} and {lose.replace('_', ' ')} each need to come first "
                                f"(from {d.id}). Which goes first?")
                continue
            edges.append((win, lose))
            prec.append(Precedence(winner=win, loser=lose,
                                   why=f"{d.id}: {action_short(d.action)} goes before {action_short(c.action)} when both apply"))
    return RuleSet(workflow_id=workflow_id, rules=rules, precedence=prec), problems


def _replays(rs: RuleSet, demos: Sequence[Demo]) -> list[str]:
    bad = []
    for d in demos:
        p = evaluate(rs, d.features, case_id=d.id)
        if p.action is None or p.question is not None or (p.action.kind, tuple(sorted(p.action.params.items()))) != d.action_key:
            bad.append(d.id)
    return bad


# ------------------------------------------------------------------------------------------------ the learner

@dataclass(frozen=True)
class LearnResult:
    ruleset: RuleSet | None  # None when nothing usable came out; the caller keeps the last good rule set
    used: tuple[Demo, ...] = ()
    rejected: tuple[tuple[Demo, str], ...] = ()  # demos we refuse to learn from, with the reason
    questions: tuple[str, ...] = ()  # what we need the person to settle
    candidates: tuple[RuleSet, ...] = ()  # every reading that replays all demos (the ambiguity check)

    @property
    def ok(self) -> bool:
        return self.ruleset is not None and not self.questions


class SimpleLearner:
    name = "simple"

    def __init__(self, stops: Mapping[str, Sequence[PinnedStop]] | None = None):
        self.stops = PINNED_STOPS if stops is None else stops

    def learn(self, demos: Sequence[Demo], version: int = 1) -> LearnResult:
        if not demos:
            return LearnResult(None)
        wf = demos[0].workflow_id
        spec = feature_spec(wf)
        used: list[Demo] = []
        rejected: list[tuple[Demo, str]] = []
        for d in demos:
            stop = stop_for(wf, d.features, self.stops)
            if stop is not None:
                rejected.append((d, f"{d.id} falls under a pinned stop ({stop.id}): {stop.say} "
                                    "I won't learn an action there."))
            else:
                used.append(d)
        if not used:
            return LearnResult(None, (), tuple(rejected))
        fits: list[RuleSet] = []
        primary: RuleSet | None = None
        questions: list[str] = []
        for mode in MODES:
            rs, problems = _build(used, spec, mode)
            if mode == "why":
                primary, questions = rs, list(problems)
            bad = _replays(rs, used)
            if not bad and not problems and all(rs.rules != f.rules or rs.precedence != f.precedence for f in fits):
                fits.append(rs)
        assert primary is not None
        bad = _replays(primary, used)
        if bad and not questions:
            questions.append(f"I couldn't find one set of rules that explains {', '.join(bad)} together. "
                             "Which of them was the exception?")
        primary = primary.model_copy(update={"version": version})
        return LearnResult(primary, tuple(used), tuple(rejected), tuple(dict.fromkeys(questions)),
                           tuple(r.model_copy(update={"version": version}) for r in fits))


class SimpleBackend:
    """``SimpleLearner`` behind L2's ``Learner`` interface (``learn(demos, workflow_id, current) -> candidates``), so
    ``MARBLE_LEARNER=simple`` goes through ``verify.learn_and_verify`` like every other backend. ``last`` keeps the
    learner's own words (questions, rejected demos) for the card."""

    name = "simple"

    def __init__(self, inner: SimpleLearner | None = None):
        self.inner = inner or SimpleLearner()
        self.last: LearnResult | None = None

    def learn(self, demos: Sequence[Demonstration], workflow_id: str, current: RuleSet | None = None) -> list[RuleSet]:
        from .features import features

        mine = []
        for d in demos:
            snap = snapshot(workflow_id, features(d.facts))
            if snap is None:
                continue  # never learn from a case we couldn't read
            mine.append(Demo(d.id, workflow_id, snap, RuleAction(kind=d.action.kind, params=dict(d.action.params)), d.why))
        res = self.last = self.inner.learn(mine, version=(current.version if current else 0) + 1)
        if res.ruleset is None or res.questions:
            return []
        return [res.ruleset, *[c for c in res.candidates if c.rules != res.ruleset.rules or c.precedence != res.ruleset.precedence]]


def make_learner(name: str | None = None) -> SimpleLearner:
    """``MARBLE_LEARNER=simple`` (the default here). The LLM and replay learners come with L2 (#39)."""
    name = (name or os.environ.get(LEARNER_ENV) or "simple").lower()
    if name != "simple":
        raise RuntimeError(f"{LEARNER_ENV}={name} isn't available in offline teach mode yet (L2, #39); use 'simple'")
    return SimpleLearner()


# ------------------------------------------------------------------------------------------------ ambiguity

def _fired(rs: RuleSet, feats: Mapping[str, Any], case_id: str):
    p = evaluate(rs, feats, case_id=case_id)
    outcome = ("ask",) if p.action is None or p.question is not None else (p.action.kind, tuple(sorted(p.action.params.items())))
    rule = next((r for r in rs.rules if r.id == p.rule_id), None)
    return outcome, rule, p


def ambiguity(result: LearnResult, feats: Mapping[str, Any], case_id: str) -> str | None:
    """A question if two readings that both replay every demo send the current case to different places, else None."""
    if len(result.candidates) < 2:
        return None
    seen: dict[tuple, tuple[Rule | None, Any]] = {}
    for rs in result.candidates:
        outcome, rule, p = _fired(rs, feats, case_id)
        seen.setdefault(outcome, (rule, p))
    if len(seen) < 2:
        return None
    spec = feature_spec(result.used[0].workflow_id)
    parts = []
    for outcome, (rule, p) in seen.items():
        if outcome == ("ask",) or rule is None:
            parts.append("something I haven't been shown")
        else:
            parts.append(f"{conds_phrase(rule.when, spec)} ({action_short(rule.action)})")
    return f"{case_id} could go two ways, depending on what mattered in your demos: is it because " + ", or because ".join(parts) + "?"
