"""Learned rules on disk (``data/learned/<workflow_id>.json`` + ``.demos.json``) and the decider that uses them.

``RuleStore`` holds the active ``RuleSet`` and the demonstrations behind it. Nothing becomes active until ``commit``
(the person pressed Keep). ``LearnedDecider`` is a ``models.Decider`` over the active rule set: features -> pinned stops
-> evaluator, then three things the evaluator alone doesn't do: a friendlier "nothing covers this" question, a
precedence question when two rules disagree, and the ambiguity check from ``learn/simple.py``.

Synthetic data only: the demos are the practice desk's own cases.
"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

from ..models import CaseFacts, Proposal, TrackerState
from ..traces import REPO
from .evaluate import evaluate, match, support_confidence
from .features import Unknown, feature_spec, features
from .rules import Rule, RuleSet, load, save
from .features import allowed_actions
from .rules import Condition
from .simple import (Demo, LearnResult, SimpleLearner, action_short, ambiguity, cond_phrase, conds_phrase, rule_text,
                     stop_for)

DATA_LEARNED = REPO / "data" / "learned"


class RuleStore:
    def __init__(self, workflow_id: str, root: Path = DATA_LEARNED, learner: SimpleLearner | None = None):
        self.workflow_id, self.root = workflow_id, Path(root)
        self.learner = learner or SimpleLearner()
        self.demos: list[Demo] = []
        self.ruleset = RuleSet(workflow_id=workflow_id)
        self._version = 0
        self._result: LearnResult | None = None
        self.load()

    # --- files ---------------------------------------------------------------------------------------------------
    @property
    def rules_path(self) -> Path:
        return self.root / f"{self.workflow_id}.json"

    @property
    def demos_path(self) -> Path:
        return self.root / f"{self.workflow_id}.demos.json"

    def load(self) -> None:
        self.demos, self._result = [], None
        if self.rules_path.exists():
            self.ruleset = load(self.rules_path)
            self._version = self.ruleset.version
        if self.demos_path.exists():
            raw = json.loads(self.demos_path.read_text(encoding="utf-8"))
            self.demos = [Demo.from_json(d) for d in raw.get("demos", [])]

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        save(self.ruleset, self.rules_path)
        body = {"workflow_id": self.workflow_id, "demos": [d.to_json() for d in self.demos]}
        self.demos_path.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def clear(self) -> None:
        """Forget everything (demo reset)."""
        for p in (self.rules_path, self.demos_path):
            p.unlink(missing_ok=True)
        self.demos, self.ruleset, self._version, self._result = [], RuleSet(workflow_id=self.workflow_id), 0, None

    # --- learning ------------------------------------------------------------------------------------------------
    def preview(self, demo: Demo) -> LearnResult:
        """What learning would give with ``demo`` added (replacing an earlier demo of the same case). Changes nothing."""
        demos = [d for d in self.demos if d.id != demo.id] + [demo]
        return self.learner.learn(demos, version=self._version + 1)

    def commit(self, result: LearnResult, kept: str | None = None) -> None:
        """Activate a previewed result. ``kept`` is the id of the demo whose rule the person just pressed Keep on."""
        if not result.ok or result.ruleset is None:
            raise ValueError("only a clean result can be kept")
        self.demos = [replace(d, kept=True) if d.id == kept else d for d in result.used]
        self.ruleset, self._version, self._result = result.ruleset, result.ruleset.version, None
        self._save()

    def forget_rule(self, rule_id: str) -> bool:
        """Forget a rule: drop the demos it came from and relearn from the rest."""
        rule = next((r for r in self.ruleset.rules if r.id == rule_id), None)
        if rule is None:
            return False
        self.demos = [d for d in self.demos if d.id not in set(rule.source)]
        result = self.learner.learn(self.demos, version=self._version + 1) if self.demos else None
        self.ruleset = result.ruleset if result and result.ruleset else RuleSet(workflow_id=self.workflow_id)
        self._version = max(self._version + 1, self.ruleset.version)
        self.ruleset = self.ruleset.model_copy(update={"version": self._version})
        self._result = None
        self._save()
        return True

    @property
    def result(self) -> LearnResult:
        """The learner's readings of the stored demos (for the ambiguity check)."""
        if self._result is None:
            self._result = self.learner.learn(self.demos, version=self._version) if self.demos else LearnResult(None)
        return self._result

    # --- what the decider reads ----------------------------------------------------------------------------------
    def feedback(self) -> dict[str, str]:
        return {d.id: d.why for d in self.demos if d.why}

    def endorsed(self, rule: Rule) -> bool:
        """The person demonstrated this rule, said why, and pressed Keep: one more vote than the bare demo."""
        by_id = {d.id: d for d in self.demos}
        return any((d := by_id.get(s)) is not None and d.kept and bool(d.why) for s in rule.source)

    def stats(self) -> list[dict[str, Any]]:
        spec = feature_spec(self.workflow_id)
        return [{"id": r.id, "text": rule_line(r, spec), "support": len(r.source), "source": list(r.source),
                 "endorsed": self.endorsed(r)} for r in self.ruleset.rules]


def rule_line(rule: Rule, spec=None) -> str:
    return rule_text(rule, spec)


# ------------------------------------------------------------------------------------------------ the decider

def _situation(feats: Mapping[str, Any], spec) -> str:
    parts = []
    for name, f in spec.items():
        v = feats.get(name)
        if v is None or isinstance(v, Unknown) or f.kind == "number":
            continue
        c = (Condition(feature=name, op="is_true" if v else "is_false") if f.kind == "bool"
             else Condition(feature=name, op="eq", value=v))
        parts.append(cond_phrase(c, spec))
    return ", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else "".join(parts)


class LearnedDecider:
    """``models.Decider`` over a ``RuleStore``. Deterministic; never raises (a failure becomes a question)."""

    def __init__(self, store: RuleStore, fallback=None):
        self.store, self.fallback = store, fallback

    def propose(self, facts: CaseFacts, state: TrackerState | None = None) -> Proposal:
        try:
            return self._propose(facts)
        except Exception as e:  # pragma: no cover - defensive
            return Proposal(None, 0.1, f"Couldn't read the case ({type(e).__name__}).",
                            question=f"I couldn't read {facts.case_id}. What should happen next?")

    def _propose(self, facts: CaseFacts) -> Proposal:
        if facts.workflow_id != self.store.workflow_id:
            if self.fallback is not None:
                return self.fallback.propose(facts, None)
            return Proposal(None, 0.1, f"No learned rules for {facts.workflow_id}.", question="What should happen next?")
        store, case = self.store, facts.case_id
        spec = feature_spec(facts.workflow_id)
        feats = features(facts)
        unknown = [(n, v) for n, v in feats.items() if isinstance(v, Unknown) and n in spec and spec[n].kind != "number"]
        waiting = [v for _, v in unknown if v.waiting]
        if waiting:
            whats = list(dict.fromkeys(u.why for u in waiting))
            return Proposal(None, 0.0, "Waiting: " + " and ".join(whats) + (" isn't" if len(whats) == 1 else " aren't")
                            + " on screen yet", evidence=tuple(f"not revealed yet: '{u.click}'" for u in waiting if u.click),
                            waiting=True)
        if unknown:
            what = " and ".join(dict.fromkeys(v.why for _, v in unknown))
            return Proposal(None, 0.25, f"Couldn't read {what} cleanly, so no rule is applied.",
                            question=f"I couldn't read {what} for {case}. What should happen?", evidence=(f"unreadable: {what}",))
        if (stop := stop_for(facts.workflow_id, feats)) is not None:  # pinned: above every learned rule
            return Proposal(None, 0.0, stop.say, (f"pinned stop {stop.id}",), question=stop.question)

        p = evaluate(store.ruleset, feats, case_id=case, feedback=store.feedback())
        if p.action is None:
            return self._uncovered(p, facts, feats, spec)
        rules = {r.id: r for r in store.ruleset.rules}
        if p.question:  # two rules disagree and no precedence settles it: ask which goes first
            return self._conflict(p, facts, feats, spec)
        rule = rules[p.rule_id]
        conf = p.confidence
        if store.endorsed(rule):
            conf = max(conf, support_confidence(len(rule.source) + 1))
        srcs = ", ".join(rule.source)
        p = replace(p, confidence=round(conf, 2), rationale=f"{p.rationale} Learned from {srcs}.",
                    action=replace(p.action, label=f"{p.action.label} (from {srcs})") if srcs else p.action)
        if (q := ambiguity(store.result, feats, case)) is not None:
            return Proposal(None, 0.55, "Two readings of your demos disagree on this case.", p.evidence, question=q)
        return p

    def _uncovered(self, p: Proposal, facts: CaseFacts, feats, spec) -> Proposal:
        ask = "Which queue should it go to?" if self._routes_only(facts.workflow_id) else "What should happen?"
        q = f"No rule covers this yet: {_situation(feats, spec)}. {ask}"
        return replace(p, question=q)

    @staticmethod
    def _routes_only(workflow_id: str) -> bool:
        return set(allowed_actions(workflow_id)) == {"route"}

    def _conflict(self, p: Proposal, facts: CaseFacts, feats, spec) -> Proposal:
        m = match(self.store.ruleset, feats)
        seen: dict[str, Rule] = {}
        for r in m.matched:
            seen.setdefault(action_short(r.action), r)
        parts = [f"{conds_phrase(r.when, spec)} ({label})" for label, r in seen.items()]
        q = (f"{facts.case_id} fits rules that disagree: {' and '.join(parts)}. Which goes first?"
             if len(parts) > 1 else p.question)
        return replace(p, question=q)
