"""Rule evaluator (docs/LEARN_THE_RULE.md 5.3). Pure and deterministic: no I/O, no clock, no randomness, no LLM.

``evaluate(ruleset, features) -> Proposal``

Each condition is three-valued: true, false, or *undetermined* when its feature is ``Unknown`` (or has the wrong type).
A rule matches only if every condition is true; it is out if any is false; otherwise it is *undetermined*. While any
rule is undetermined the evaluator will not route: it abstains (silently when the missing facts are only a click away,
with a question when they are unreadable). Never guess.

With the facts known:
- no rule matches        -> abstain with a question naming the uncovered situation (default ``ask``);
- ``precedence`` removes every matched rule that a matched winner outranks;
- one action left        -> the rule with the most supporting demos; confidence from evidence
                            (<=1 demo 0.70, 2 demos 0.82, 3+ 0.90) times the classifier probability of any text feature
                            the rule used;
- different actions left -> confidence 0.55 plus a question (the existing conflict behaviour, so the policy asks).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from ..models import Action, Proposal
from .features import Scored, Unknown, required_facts
from .rules import Condition, Rule, RuleSet

CONF_BY_SUPPORT = {0: 0.70, 1: 0.70, 2: 0.82}  # 3+ -> 0.90
CONF_MANY = 0.90
CONF_CONFLICT = 0.55
CONF_UNCOVERED = 0.25
CONF_UNREADABLE = 0.25
WAITING = "Waiting:"  # same prefix as decider.WAITING; Proposal.waiting is what the policy reads


def support_confidence(n_sources: int) -> float:
    return CONF_BY_SUPPORT.get(n_sources, CONF_MANY)


# ------------------------------------------------------------------------------------------------ conditions

def _unwrap(v: Any) -> Any:
    return v.value if isinstance(v, Scored) else v


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _same_kind(a: Any, b: Any) -> bool:
    return (_num(a) and _num(b)) or (isinstance(a, bool) and isinstance(b, bool)) or (isinstance(a, str) and isinstance(b, str))


def _holds(c: Condition, raw: Any) -> bool | None:
    """True / False, or None when it cannot be decided (unknown feature, or a value of the wrong type)."""
    v = _unwrap(raw)
    if v is None or isinstance(v, Unknown):
        return None
    if c.op == "is_true":
        return v if isinstance(v, bool) else None
    if c.op == "is_false":
        return (not v) if isinstance(v, bool) else None
    if c.op in ("eq", "ne"):
        eq = _same_kind(v, c.value) and v == c.value
        return eq if c.op == "eq" else not eq
    if c.op == "in":
        return any(_same_kind(v, x) and v == x for x in c.value)  # type: ignore[union-attr]
    if not _num(v):
        return None
    return {"lt": v < c.value, "le": v <= c.value, "gt": v > c.value, "ge": v >= c.value}[c.op]  # type: ignore[operator]


@dataclass(frozen=True)
class Match:
    matched: tuple[Rule, ...]  # every condition true, in rule-list order
    undetermined: tuple[Rule, ...]  # nothing false, something unknown
    unknown: tuple[tuple[str, Unknown], ...]  # (feature, why) behind the undetermined rules, in feature order


def match(ruleset: RuleSet, feats: Mapping[str, Any]) -> Match:
    matched: list[Rule] = []
    undetermined: list[Rule] = []
    blamed: dict[str, Unknown] = {}
    for r in ruleset.rules:
        verdicts = [_holds(c, feats.get(c.feature, _MISSING)) for c in r.when]
        if False in verdicts:
            continue
        if None in verdicts:
            undetermined.append(r)
            for c, v in zip(r.when, verdicts):
                if v is None:
                    blamed.setdefault(c.feature, _as_unknown(c.feature, feats.get(c.feature, _MISSING)))
        else:
            matched.append(r)
    order = {name: i for i, name in enumerate(feats)}
    unknown = tuple(sorted(blamed.items(), key=lambda kv: order.get(kv[0], len(order))))
    return Match(tuple(matched), tuple(undetermined), unknown)


_MISSING = Unknown("a feature this rule needs")


def _as_unknown(name: str, raw: Any) -> Unknown:
    if raw is _MISSING:
        return Unknown(f"'{name}'")
    v = _unwrap(raw)
    if isinstance(v, Unknown):
        return v
    return Unknown(f"'{name}' ({v!r} doesn't fit the rule)")


# ------------------------------------------------------------------------------------------------ wording

def _show(v: Any) -> str:
    v = _unwrap(v)
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:,.0f}" if v.is_integer() else f"{v:,.2f}"
    return str(v)


def _say(rule: Rule, feats: Mapping[str, Any]) -> str:
    def fill(m: re.Match) -> str:
        v = _unwrap(feats.get(m.group(1), _MISSING))
        return m.group(0) if v is _MISSING or isinstance(v, Unknown) else _show(v)

    return re.sub(r"\{([a-z][a-z0-9_]*)\}", fill, rule.say)


def _action(rule: Rule, case: str) -> Action:
    a = rule.action
    if a.label:
        label = a.label.replace("{case_id}", case)
    elif a.kind == "route":
        label = f"Route {case} to {a.params.get('queue', 'the next queue')}"
    elif a.kind == "draft_reminder":
        label = "Draft a reminder"
    elif a.kind == "schedule_follow_up":
        label = "Schedule a follow-up"
    else:
        label = f"Open {a.params.get('case_id', case)}"
    return Action(a.kind, dict(a.params), label)


def _action_key(rule: Rule) -> tuple[str, tuple[tuple[str, str], ...]]:
    return rule.action.kind, tuple(sorted(rule.action.params.items()))


def _abstain(conf: float, rationale: str, question: str | None, evidence: tuple[str, ...] = (), waiting: bool = False) -> Proposal:
    return Proposal(None, conf, rationale, evidence, question=question, waiting=waiting)


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _dedupe(xs) -> list:
    return list(dict.fromkeys(xs))


# ------------------------------------------------------------------------------------------------ evaluate

def evaluate(ruleset: RuleSet, feats: Mapping[str, Any], *, case_id: str | None = None,
             feedback: Mapping[str, str] | None = None) -> Proposal:
    """Decide for one case. ``feedback`` maps demo id -> the operator's quote, cited in the evidence."""
    case = case_id or "this case"
    fb = feedback or {}
    m = match(ruleset, feats)

    if not any(r.pinned for r in m.matched) and (gap := _missing_required(ruleset.workflow_id, feats, case, m.matched)):
        return gap  # fail closed: no learned rule is consulted while a required fact is missing
    if m.undetermined:
        return _abstain_unknown(m, case)
    if not m.matched:
        return _abstain_uncovered(ruleset, feats, case)

    matched = list(m.matched)
    ids = {r.id for r in matched}
    outranked: dict[str, list[tuple[str, str]]] = {}  # loser -> [(winner, why)]
    for p in ruleset.precedence:
        if p.winner in ids and p.loser in ids:
            outranked.setdefault(p.loser, []).append((p.winner, p.why))
    left = [r for r in matched if r.id not in outranked] or matched  # RuleSet rejects precedence cycles

    best = max(left, key=lambda r: (len(r.source), -left.index(r)))
    conflict = len({_action_key(r) for r in left}) > 1

    used = {c.feature for r in matched for c in r.when}
    fact_ev = tuple(f"{n}={_show(feats[n])}" for n in sorted(feats) if n in used and not isinstance(_unwrap(feats[n]), Unknown))
    demo_ev = tuple(f'{d}: "{fb[d]}"' if d in fb else d for r in matched for d in r.source)
    evidence = tuple(_dedupe(fact_ev + tuple(f"rule {r.id}" for r in matched) + demo_ev))

    rationale = _say(best, feats)
    question = None
    if conflict:
        conf = CONF_CONFLICT
        others = [r for r in left if _action_key(r) != _action_key(best)]
        labels = _dedupe([_action(best, case).label] + [_action(r, case).label for r in others])
        rationale += f" Also {_join([r.id.replace('_', ' ') for r in others])} applied, pointing to a different action."
        question = f"{case} fits rules that point to different actions. Which should apply: {' or '.join(labels)}?"
    else:
        conf = support_confidence(len(best.source))
        probs = [x.prob for c in best.when if isinstance(x := feats.get(c.feature), Scored)]
        if probs:
            conf *= min(probs)
    for loser, wins in outranked.items():
        why = next((w_why for w, w_why in wins if w == best.id), None)
        if why:
            rationale += f" ({loser.replace('_', ' ')} also applied; {why.rstrip('.')}.)"
            break

    return Proposal(action=_action(best, case), confidence=round(conf, 2), rationale=rationale, evidence=evidence,
                    question=question, rule_id=best.id)


def _missing_required(workflow_id: str, feats: Mapping[str, Any], case: str, matched: tuple[Rule, ...]) -> Proposal | None:
    """An abstain naming the required facts that are absent, Unknown or unusable; ``None`` when all are established.

    Unknowns that only wait on a click keep the silent "Waiting:" abstain; everything else gets a question. A known but
    ``unusable`` value (an unlisted vendor) is only established when a matching rule has a condition on that very
    feature, i.e. someone taught what to do about it; a rule about something else (over budget) never covers it."""
    unknown: list[tuple[str, Unknown]] = []
    unusable: list[str] = []
    for req in required_facts(workflow_id):
        raw = feats.get(req.feature, _MISSING)
        v = _unwrap(raw)
        if raw is _MISSING or v is None:
            unknown.append((req.feature, Unknown(req.what)))
        elif isinstance(v, Unknown):
            unknown.append((req.feature, v))
        elif any(_same_kind(v, x) and v == x for x in req.unusable) and \
                not any(c.feature == req.feature for r in matched for c in r.when):
            unusable.append(f"{req.what} ({req.why_unusable or 'not established'})")
    if unusable or any(not u.waiting for _, u in unknown):
        what = _join(unusable + _dedupe(u.why for _, u in unknown if not u.waiting))
        question = next((u.question for _, u in unknown if not u.waiting and u.question), None) or \
            f"I can't establish {what} for {case}. Which queue or action should it be?"
        return _abstain(CONF_UNREADABLE, f"Required fact missing ({what}), so no rule is applied.", question,
                        (f"missing: {what}",))
    if unknown:
        return _abstain_unknown(Match((), (), tuple(unknown)), case)
    return None


def _abstain_unknown(m: Match, case: str) -> Proposal:
    waiting = [u for _, u in m.unknown if u.waiting]
    unreadable = [u for _, u in m.unknown if not u.waiting]
    if not unreadable:
        whats = _dedupe(u.why for u in waiting)
        clicks = _dedupe(f"'{u.click}'" for u in waiting if u.click)
        verb = "isn't" if len(whats) == 1 else "aren't"
        return _abstain(0.0, f"{WAITING} {_join(whats)} {verb} on screen yet",
                        None, (f"not revealed yet: {_join(clicks)}",) if clicks else (), waiting=True)
    what = _join(_dedupe(u.why for u in unreadable))
    question = next((u.question for u in unreadable if u.question), None) or \
        f"I couldn't read {what} for {case}. What should happen next?"
    return _abstain(CONF_UNREADABLE, f"Couldn't read {what} cleanly, so no rule is applied.", question,
                    (f"unreadable: {what}",))


def _abstain_uncovered(ruleset: RuleSet, feats: Mapping[str, Any], case: str) -> Proposal:
    used = {c.feature for r in ruleset.rules for c in r.when} or set(feats)
    facts = [f"{n}={_show(v)}" for n, v in sorted(feats.items()) if n in used and not isinstance(_unwrap(v), Unknown)]
    situation = ", ".join(facts) or "these facts"
    return _abstain(CONF_UNCOVERED, "No rule covers this situation yet, so there is nothing to propose.",
                    f"No rule covers {case} ({situation}). What should happen?", tuple(facts))
