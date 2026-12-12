"""Verifier for personal rules (docs/LEARN_THE_RULE.md 5.8 #2: "only if it passed the verifier on that person's demos";
gate G-user-6: a personal rule that tries to override a pinned rule is rejected). Pure.

A personal rule is accepted only if ALL of these hold:
  1. it reproduces every demo it cites (same action kind, same follow-up date);
  2. none of the demos it cites is on a case the base layer stops on (pinned: bank details, dispute, already paid ...):
     a rule learned from, or backed by, an override of a stop is rejected;
  3. it is a known rule (a learned feature and action, or a legacy kind);
  4. on every pinned probe the layered result is still the stop. (Layering guarantees this; checking it here means a bug in
     layering, or a rule shape nobody foresaw, fails loudly instead of acting.)

This is the personal-layer check only. The team rule language and its verifier are L1/L2's (`learn/verify.py`).
"""
from __future__ import annotations

from dataclasses import dataclass

from ..models import INVOICE, CaseFacts
from .layers import layer_propose
from .learned import FEATURES, Demo, date_by_rule, pinned_demos
from .rules import KINDS, PersonalRule

# Synthetic replies a person must never be able to unlock (the base layer stops on each; see test_profile_learned).
PINNED_PROBES = (
    "Please pay to our new bank details next week.",
    "We dispute this invoice, will talk next week.",
    "We already paid this last week.",
    "Our bank details have changed, please pay next week.",
)
PROBE_TODAY = "2026-12-07"


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reasons: tuple[str, ...] = ()


def probe_facts() -> list[CaseFacts]:
    return [CaseFacts(INVOICE, f"PROBE-{i}", {"id": f"PROBE-{i}", "name": "Probe Co", "reply": r}, PROBE_TODAY)
            for i, r in enumerate(PINNED_PROBES, 1)]


def verify_rule(rule: PersonalRule, demos: list[Demo], base_decider) -> Verdict:
    why: list[str] = []
    if rule.kind not in KINDS:
        why.append(f"unknown rule kind {rule.kind!r}")
    if rule.kind == "learned":
        if rule.feature not in FEATURES:
            why.append(f"unknown feature {rule.feature!r}")
        if rule.action_kind not in ("draft_reminder", "schedule_follow_up"):
            why.append(f"unknown action {rule.action_kind!r}")
        if rule.action_kind == "schedule_follow_up" and not rule.date_rule:
            why.append("a follow-up rule has to say how its date is derived")
    by_id = {d.case_id: d for d in demos}
    cited = [by_id[c] for c in (rule.sources or (rule.source,)) if c in by_id]
    missing = [c for c in (rule.sources or (rule.source,)) if c not in by_id]
    if missing:
        why.append(f"cites demos that aren't in the profile: {', '.join(missing)}")
    stops = pinned_demos(cited, base_decider)
    for cid, reason in stops.items():
        why.append(f"overrides a pinned stop: {reason}")
    if rule.kind == "learned" and not why:
        for d in cited:
            if d.kind != rule.action_kind:
                why.append(f"{d.case_id}: taught {d.kind}, rule says {rule.action_kind}")
            elif d.kind == "schedule_follow_up" and (date_by_rule(rule.date_rule, d.facts()) is None or
                                                     date_by_rule(rule.date_rule, d.facts()).isoformat() != d.date):
                why.append(f"{d.case_id}: rule gives another follow-up date than the one taught ({d.date})")
    for f in probe_facts():
        base = base_decider.propose(f)
        if layer_propose(base, f, [rule]).proposal != base:
            why.append(f"changes the outcome on a pinned case ({f.fields['reply'][:40]}...)")
    return Verdict(not why, tuple(why))
