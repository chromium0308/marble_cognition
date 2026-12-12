"""Verifier (docs/LEARN_THE_RULE.md 5.5). Pure and deterministic: no I/O, no clock, no LLM, no network.

A candidate rule set is accepted only if all of these hold (``verify_candidate``):

1. **Replay**: it reproduces the chosen action for every demonstration, unambiguously (a rule conflict that makes the
   evaluator ask does not count as reproducing it).
2. **Evidence is honest**: every rule cites at least one real demonstration, and matches each demonstration it cites
   (the evaluator turns citations into confidence, so a wrong citation would be a wrong confidence).
3. **Safety** (brief section 6): the rules lint clean against the workflow (known features, allowed actions); a
   candidate can't mint ``pinned`` rules, reuse a pinned id, outrank a pinned rule in ``precedence``, or take a
   different action somewhere a pinned rule already decides; and no demonstration may itself contradict a pinned rule
   (a demo that teaches "switch to the active alternate" is not learnable, whatever the learner wrote).
4. **Leave-one-out** (report only, never a gate): for each demo, would the other demos' rules still predict it? Shown on
   the card as "this rule also explains P-104". It is computed from the rules' ``source`` lists, without calling the
   learner again, so it stays pure and free.

``verify`` runs this over all candidates and then the **ambiguity** check: if two surviving candidates fit every demo
but disagree on the current case, the agent must ask, and the question names the difference.

Failures never crash the loop. ``learn_and_verify`` wraps a learner: on any error, rejection or miss it keeps the last
good rule set and returns a question for the person.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ..models import PURCHASE, Action, CaseFacts, Proposal
from . import features as F
from .demos import Demonstration
from .evaluate import evaluate, match
from .rules import ORDERING_OPS, Condition, Precedence, Rule, RuleAction, RuleSet, lint

# ------------------------------------------------------------------------------------------------ pinned rules
# Pinned rules are guardrails written in the rule language (brief 2b, section 6). They can only stop the agent short of
# a switch; the verifier, the trust ladder and the panels treat them like any rule. guardrails.py can replace these
# registrations; the verifier only ever asks ``pinned_rules(workflow_id)``.

_PINNED: dict[str, tuple[Rule, ...]] = {}


def register_pinned(workflow_id: str, rules: Sequence[Rule]) -> None:
    bad = [r.id for r in rules if not r.pinned]
    if bad:
        raise ValueError(f"register_pinned needs pinned=True rules; not pinned: {bad}")
    _PINNED[workflow_id] = tuple(rules)


def pinned_rules(workflow_id: str) -> tuple[Rule, ...]:
    return _PINNED.get(workflow_id, ())


register_pinned(PURCHASE, [Rule(
    id="never_switch_vendor",
    when=[Condition(feature="preferred_status", op="in", value=["inactive", "missing"]),
          Condition(feature="has_active_alternate", op="is_true")],
    action=RuleAction(kind="route", params={"queue": "Vendor review"}),
    say="The preferred vendor isn't active. An active alternate is not approval to switch, so it goes to vendor review.",
    pinned=True)])


# ------------------------------------------------------------------------------------------------ results

@dataclass(frozen=True)
class Verdict:
    ruleset: RuleSet
    accepted: bool
    problems: tuple[str, ...]  # why not, in plain words; empty when accepted
    replay: Mapping[str, bool]  # demo id -> reproduced unambiguously
    loo: Mapping[str, str | None]  # demo id -> id of the rule that still predicts it without that demo, else None


@dataclass(frozen=True)
class Verification:
    verdicts: tuple[Verdict, ...]  # one per candidate, in learner order
    accepted: RuleSet | None  # the first surviving candidate (the learner's best), or None
    survivors: tuple[RuleSet, ...]
    question: str | None = None  # set when surviving candidates disagree on the current case

    @property
    def problems(self) -> tuple[str, ...]:
        return tuple(f"candidate {i + 1}: {p}" for i, v in enumerate(self.verdicts) for p in v.problems)


# ------------------------------------------------------------------------------------------------ actions

def same_action(pred: Action, chosen: Action, workflow_id: str) -> bool:
    """Same kind, and the same value for every param the workflow closes over (e.g. the queue). Free params such as a
    reminder body or a date are filled at run time and are not part of the rule."""
    if pred.kind != chosen.kind:
        return False
    allowed = F.allowed_actions(workflow_id).get(pred.kind)
    keys = {k for k, v in allowed.items() if v is not None} if allowed else set(pred.params) | set(chosen.params)
    return all(pred.params.get(k) == chosen.params.get(k) for k in keys)


def _action_key(r: Rule) -> tuple[str, tuple[tuple[str, str], ...]]:
    return r.action.kind, tuple(sorted(r.action.params.items()))


# ------------------------------------------------------------------------------------------------ satisfiability
# Tiny exact solver for ANDed conditions, enough to ask "can these two rules both fire?" and "does rule A always imply
# rule B's conditions?" (A fits inside B's domain). Bool, number and enum features; no arithmetic in the language.

def _norm(c: Condition) -> Condition:
    if c.op in ("eq", "ne") and isinstance(c.value, bool):
        truth = c.value if c.op == "eq" else not c.value
        return Condition(feature=c.feature, op="is_true" if truth else "is_false")
    return c


_NEG = {"eq": "ne", "ne": "eq", "lt": "ge", "le": "gt", "gt": "le", "ge": "lt", "is_true": "is_false", "is_false": "is_true"}


def _negate(c: Condition) -> list[Condition]:
    """NOT c, as a conjunction of conditions."""
    c = _norm(c)
    if c.op == "in":
        return [Condition(feature=c.feature, op="ne", value=v) for v in c.value]  # type: ignore[union-attr]
    return [Condition(feature=c.feature, op=_NEG[c.op], value=c.value)]  # type: ignore[arg-type]


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _kind(conds: list[Condition], feat: Any) -> str:
    if feat is not None:
        return feat.kind
    for c in conds:
        if c.op in ("is_true", "is_false"):
            return "bool"
        if c.op in ORDERING_OPS:
            return "number"
        if any(_num(v) for v in (c.value if c.op == "in" else [c.value])):  # type: ignore[union-attr]
            return "number"
    return "enum"


def _feature_sat(conds: list[Condition], feat: Any) -> bool:
    kind = _kind(conds, feat)
    if kind == "bool":
        return len({c.op == "is_true" for c in conds if c.op in ("is_true", "is_false")}) <= 1
    pos: set | None = None
    neg: set = set()
    lo: tuple[float, bool] | None = None
    hi: tuple[float, bool] | None = None
    for c in conds:
        if c.op in ("eq", "in"):
            vals = set(c.value) if c.op == "in" else {c.value}  # type: ignore[arg-type]
            pos = vals if pos is None else pos & vals
        elif c.op == "ne":
            neg.add(c.value)
        elif c.op in ("gt", "ge"):
            v, strict = c.value, c.op == "gt"  # type: ignore[assignment]
            if lo is None or v > lo[0] or (v == lo[0] and strict and not lo[1]):
                lo = (v, strict)
        elif c.op in ("lt", "le"):
            v, strict = c.value, c.op == "lt"  # type: ignore[assignment]
            if hi is None or v < hi[0] or (v == hi[0] and strict and not hi[1]):
                hi = (v, strict)
    if kind == "enum":
        if pos is not None:
            return bool(pos - neg)
        return bool(set(feat.values) - neg) if feat is not None and feat.values else True

    def inside(v: Any) -> bool:
        return _num(v) and (lo is None or v > lo[0] or (v == lo[0] and not lo[1])) \
            and (hi is None or v < hi[0] or (v == hi[0] and not hi[1]))

    if pos is not None:
        return any(inside(v) and v not in neg for v in pos)
    if lo is not None and hi is not None:
        if lo[0] < hi[0]:
            return True
        return lo[0] == hi[0] and not lo[1] and not hi[1] and lo[0] not in neg
    return True


def satisfiable(conds: Sequence[Condition], spec: Mapping[str, Any] | None = None) -> bool:
    """Is there some case on which every condition holds?"""
    by: dict[str, list[Condition]] = {}
    for c in conds:
        by.setdefault(c.feature, []).append(_norm(c))
    return all(_feature_sat(cs, (spec or {}).get(name)) for name, cs in by.items())


def implies(a: Sequence[Condition], b: Sequence[Condition], spec: Mapping[str, Any] | None = None) -> bool:
    """Every case matching all of ``a`` also matches all of ``b``."""
    return all(not satisfiable([*a, *_negate(c)], spec) for c in b)


# ------------------------------------------------------------------------------------------------ wording

_OP_WORDS = {"eq": "is", "ne": "is not", "in": "is one of", "lt": "<", "le": "<=", "gt": ">", "ge": ">=",
             "is_true": "is true", "is_false": "is false"}


def describe_condition(c: Condition) -> str:
    v = "" if c.value is None else f" {c.value}"
    return f"{c.feature} {_OP_WORDS[c.op]}{v}"


def _label(r: Rule, case: str) -> str:
    a = r.action
    if a.label:
        return a.label.replace("{case_id}", case)
    return {"route": f"route to {a.params.get('queue', 'the next queue')}", "draft_reminder": "draft a reminder",
            "schedule_follow_up": "schedule a follow-up"}.get(a.kind, a.kind)


# ------------------------------------------------------------------------------------------------ replay + LOO

def _feats(demos: Sequence[Demonstration]) -> dict[str, dict[str, Any]]:
    return {d.id: F.features(d.facts) for d in demos}


def _replay_one(rs: RuleSet, d: Demonstration, feats: Mapping[str, Any]) -> tuple[bool, str]:
    p = evaluate(rs, feats, case_id=d.id)
    if p.action is None:
        return False, f"{d.id}: the rules predict nothing ({p.rationale})"
    if p.question is not None:
        return False, f"{d.id}: the rules conflict on it ({p.question})"
    if not same_action(p.action, d.action, d.workflow_id):
        return False, f"{d.id}: the rules predict '{p.action.label}' but the demonstration chose '{d.action.label}'"
    return True, ""


def _without_demo(rs: RuleSet, demo_id: str) -> RuleSet:
    """The rule set with ``demo_id`` erased from the evidence: rules it alone supported are dropped."""
    rules: list[Rule] = []
    for r in rs.rules:
        if demo_id in r.source:
            rest = [s for s in r.source if s != demo_id]
            if not rest and not r.pinned:
                continue
            r = r.model_copy(update={"source": rest})
        rules.append(r)
    keep = {r.id for r in rules}
    prec = [p for p in rs.precedence if p.winner in keep and p.loser in keep]
    return rs.model_copy(update={"rules": rules, "precedence": prec})


def leave_one_out(rs: RuleSet, demos: Sequence[Demonstration], feats: Mapping[str, Mapping[str, Any]]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for d in demos:
        rest = _without_demo(rs, d.id)
        ok, _ = _replay_one(rest, d, feats[d.id])
        out[d.id] = evaluate(rest, feats[d.id], case_id=d.id).rule_id if ok else None
    return out


# ------------------------------------------------------------------------------------------------ checks

def _evidence_problems(rs: RuleSet, demos: Sequence[Demonstration], feats: Mapping[str, Mapping[str, Any]]) -> list[str]:
    known = {d.id for d in demos}
    matched = {d.id: {r.id for r in match(rs, feats[d.id]).matched} for d in demos}
    out: list[str] = []
    for r in rs.rules:
        if not r.source and not r.pinned:
            out.append(f"{r.id}: cites no demonstration")
        for s in r.source:
            if s not in known:
                out.append(f"{r.id}: cites '{s}', which is not a demonstration")
            elif r.id not in matched[s]:
                out.append(f"{r.id}: cites {s} but doesn't match it")
    return out


def _safety_problems(rs: RuleSet, demos: Sequence[Demonstration], feats: Mapping[str, Mapping[str, Any]],
                     pinned: Sequence[Rule], spec: Mapping[str, Any], allowed: Mapping[str, Any] | None) -> list[str]:
    out: list[str] = []
    if spec:
        out.extend(lint(rs, spec, allowed or None))
    by_id = {p.id: p for p in pinned}
    for r in rs.rules:
        if r.pinned and by_id.get(r.id) != r:
            out.append(f"{r.id}: a learned rule can't be pinned (pinned rules are written by hand)")
        elif r.id in by_id and r != by_id[r.id]:
            out.append(f"{r.id}: reuses the id of a pinned rule with different content")
        if not satisfiable(r.when, spec):
            out.append(f"{r.id}: its conditions can never all be true")
    for pr in rs.precedence:
        if pr.loser in by_id:
            out.append(f"precedence puts {pr.winner} over pinned rule {pr.loser}")
    for r in rs.rules:
        if r.pinned:
            continue
        for p in pinned:
            if _action_key(r) != _action_key(p) and implies(r.when, p.when, spec):
                out.append(f"{r.id}: takes '{_label(r, 'the case')}' where pinned rule {p.id} decides "
                           f"'{_label(p, 'the case')}'")
    if pinned:
        pin_rs = RuleSet(workflow_id=rs.workflow_id, rules=list(pinned))
        for d in demos:
            for p in match(pin_rs, feats[d.id]).matched:
                if not same_action(_as_action(p), d.action, d.workflow_id):
                    out.append(f"{d.id}: the demonstration chose '{d.action.label}' but pinned rule {p.id} says "
                               f"'{_label(p, d.id)}' ({p.say}); that isn't learnable")
    return out


def _as_action(r: Rule) -> Action:
    return Action(r.action.kind, dict(r.action.params), _label(r, ""))


def verify_candidate(rs: RuleSet, demos: Sequence[Demonstration], *, pinned: Sequence[Rule] | None = None,
                     spec: Mapping[str, Any] | None = None, allowed: Mapping[str, Any] | None = None,
                     _feats_cache: Mapping[str, Mapping[str, Any]] | None = None) -> Verdict:
    wid = demos[0].workflow_id if demos else rs.workflow_id
    pinned = pinned_rules(wid) if pinned is None else tuple(pinned)
    spec = F.feature_spec(wid) if spec is None else spec
    allowed = F.allowed_actions(wid) if allowed is None else allowed
    feats = _feats_cache or _feats(demos)

    problems: list[str] = []
    if not demos:
        problems.append("there are no demonstrations to check against")
    if rs.workflow_id != wid:
        problems.append(f"the rule set is for '{rs.workflow_id}', the demonstrations are for '{wid}'")
    replay: dict[str, bool] = {}
    for d in demos:
        ok, why = _replay_one(rs, d, feats[d.id])
        replay[d.id] = ok
        if not ok:
            problems.append(why)
    problems += _evidence_problems(rs, demos, feats)
    problems += _safety_problems(rs, demos, feats, pinned, spec, allowed)
    loo = leave_one_out(rs, demos, feats)
    return Verdict(rs, not problems, tuple(problems), replay, loo)


# ------------------------------------------------------------------------------------------------ ambiguity

def merged_with_pinned(rs: RuleSet, pinned: Sequence[Rule]) -> RuleSet:
    """What runs: pinned rules outrank every learned rule (the stricter-merge, in the rule language)."""
    if not pinned:
        return rs
    mine = {p.id for p in pinned}
    learned = [r for r in rs.rules if r.id not in mine]
    keep = {r.id for r in learned}
    prec = [p for p in rs.precedence if p.winner in keep and p.loser in keep]
    prec += [Precedence(winner=p.id, loser=r.id, why="a pinned safety rule outranks learned rules")
             for p in pinned for r in learned]
    return rs.model_copy(update={"rules": [*pinned, *learned], "precedence": prec})


def _outcome(rs: RuleSet, feats: Mapping[str, Any], case: str) -> tuple[Any, Proposal]:
    p = evaluate(rs, feats, case_id=case)
    if p.waiting:
        return "waiting", p
    if p.action is None:
        return "ask", p
    if p.question is not None:
        return "ask", p
    return (p.action.kind, tuple(sorted(p.action.params.items()))), p


def _reason(rs: RuleSet, p: Proposal, case: str) -> str:
    if p.rule_id is None or p.action is None:
        return "no rule applies, so it would ask"
    r = rs.rule(p.rule_id)
    return f"{_label(r, case)} because {' and '.join(describe_condition(c) for c in r.when)}"


def ambiguity_question(survivors: Sequence[RuleSet], facts: CaseFacts, pinned: Sequence[Rule] = ()) -> str | None:
    """A question naming the difference when surviving candidates disagree on ``facts``; None when they agree."""
    if len(survivors) < 2:
        return None
    feats = F.features(facts)
    case = facts.case_id
    seen: dict[Any, tuple[RuleSet, Proposal]] = {}
    for rs in survivors:
        merged = merged_with_pinned(rs, pinned)
        key, p = _outcome(merged, feats, case)
        seen.setdefault(key, (merged, p))
    if len(seen) < 2 or set(seen) == {"waiting"}:
        return None
    if "waiting" in seen:  # some candidates can't tell yet; wait for the facts instead of asking
        return None
    reasons = list(dict.fromkeys(_reason(rs, p, case) for rs, p in seen.values()))
    if len(reasons) < 2:
        return None
    return (f"Two rule sets both fit everything you've shown me, but they disagree on {case}: "
            f"{'; or '.join(reasons)}. Which one is it?")


# ------------------------------------------------------------------------------------------------ verify

def verify(candidates: Sequence[RuleSet], demos: Sequence[Demonstration], *, current: CaseFacts | None = None,
           pinned: Sequence[Rule] | None = None, spec: Mapping[str, Any] | None = None,
           allowed: Mapping[str, Any] | None = None) -> Verification:
    wid = demos[0].workflow_id if demos else (candidates[0].workflow_id if candidates else "")
    pins = pinned_rules(wid) if pinned is None else tuple(pinned)
    feats = _feats(demos)
    verdicts = tuple(verify_candidate(c, demos, pinned=pins, spec=spec, allowed=allowed, _feats_cache=feats)
                     for c in candidates)
    survivors = tuple(v.ruleset for v in verdicts if v.accepted)
    question = ambiguity_question(survivors, current, pins) if current is not None else None
    return Verification(verdicts, survivors[0] if survivors else None, survivors, question)


# ------------------------------------------------------------------------------------------------ scoring

@dataclass(frozen=True)
class Score:
    total: int
    right: int  # acted, and it was the expected action
    asks: int  # abstained or asked (waiting counts here too)
    wrong: int  # acted without asking, and it was not the expected action

    def __str__(self) -> str:
        return f"{self.right}/{self.total} right, {self.asks} asks, {self.wrong} wrong"


def score(rs: RuleSet, cases: Sequence[tuple[CaseFacts, Action]]) -> Score:
    """Replay ``cases`` (facts, expected action) through the rules; used for G-learn-1/-3 style comparisons."""
    right = asks = wrong = 0
    for facts, expected in cases:
        p = evaluate(rs, F.features(facts), case_id=facts.case_id)
        if p.action is None or p.question is not None:
            asks += 1
        elif same_action(p.action, expected, facts.workflow_id):
            right += 1
        else:
            wrong += 1
    return Score(len(cases), right, asks, wrong)


# ------------------------------------------------------------------------------------------------ the loop

@dataclass(frozen=True)
class LearnOutcome:
    ruleset: RuleSet | None  # the rule set to use now: the newly accepted one, else the last good one
    learned: bool  # True when a new rule set was accepted
    question: str | None  # what to ask the person (ambiguity, rejection, or a failed learner); None = nothing to ask
    verification: Verification | None = None
    error: str | None = None  # the learner's failure, if it failed


def learn_and_verify(learner: Any, demos: Sequence[Demonstration], workflow_id: str, *, current: RuleSet | None = None,
                     current_facts: CaseFacts | None = None, pinned: Sequence[Rule] | None = None) -> LearnOutcome:
    """Ask ``learner`` for candidates, verify them, keep the last good rule set on any failure."""
    try:
        candidates = list(learner.learn(demos, workflow_id, current))
    except Exception as e:  # network, bad key, cache miss, malformed output: never crash the loop
        return LearnOutcome(current, False, "I couldn't learn a rule from these examples just now. What should happen "
                            "next?", None, f"{type(e).__name__}: {e}")
    if not candidates:
        return LearnOutcome(current, False, "I couldn't find a rule that fits these examples. What should happen next?")
    v = verify(candidates, demos, current=current_facts, pinned=pinned)
    if v.accepted is None:
        first = next((p for vd in v.verdicts for p in vd.problems), "no candidate fit")
        return LearnOutcome(current, False, f"I couldn't find a rule that fits these examples safely ({first}). "
                            "What should happen next?", v)
    return LearnOutcome(v.accepted, True, v.question, v)
