"""The team rule sets (docs/LEARN_THE_RULE.md 2b, L10): what the runtime decides with. Data, not code.

``data/learned/team/<workflow_id>.json`` holds one ``RuleSet`` per workflow. They were produced OFFLINE, with no model
call: ``seed_rulesets()`` below writes the candidate rules from the sample demonstrations (P-101..P-104 with the
operators' feedback, demo-01/demo-02), ``build()`` runs the verifier over them (replay every demo, evidence honest, safety
against the pinned guardrail rule, leave-one-out) and refuses to write anything that fails. Every rule cites the demos it
matches. Regenerate with ``uv run python -m marble_cognition.learn.team``; a test fails if the committed files drift.

Honest limits, so nobody has to find them:
- the candidates are written here by us, not proposed by the LLM learner (that needs a paid run; the owner decides);
- demos teach the *branch* (reminder vs follow-up, which queue). The extra conditions on the invoice follow-up rule
  (no hedge, no condition, one clear date, within 90 days) are cautious: they hold a case back, never push one through.
  A case they hold back is simply uncovered, so the agent asks. They are what the old regex decider did by lowering its
  confidence, written down as conditions so the evaluator can show them.
- one demo per rule means 0.70 confidence (below the 0.8 offer bar), so the agent asks first; only the vendor-review rule
  (P-102 and P-104) reaches 0.82.
"""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

from ..models import INVOICE, PURCHASE
from . import features as F
from .demos import Demonstration, demo_label_provider, invoice_demos, purchase_demos
from .rules import Condition, Rule, RuleAction, RuleSet, dumps, lint, load
from .verify import Verdict, verify_candidate

REPO = Path(__file__).resolve().parents[3]
TEAM_DIR = REPO / "data" / "learned" / "team"


def team_dir() -> Path:
    return Path(os.environ.get("MARBLE_TEAM_RULES") or TEAM_DIR)


def canonical_sha256(path: Path) -> str:
    """SHA-256 of the file with CRLF turned into LF, so a Windows checkout (autocrlf) hashes the same as a Linux one."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _c(feature: str, op: str, value=None) -> Condition:
    return Condition(feature=feature, op=op, value=value)


def _route(queue: str) -> RuleAction:
    return RuleAction(kind="route", params={"queue": queue})


# ------------------------------------------------------------------------------------------------ the rule sets

def purchase_ruleset() -> RuleSet:
    # P-101 "Within budget and the preferred supplier is active. Use Purchasing."
    # P-102 "The preferred vendor is inactive. Route for vendor review before substituting."
    # P-103 "The request exceeds available budget. Request budget review."
    # P-104 "An active alternative is not approval to switch vendors. Ask vendor review."
    # No precedence pair: over budget AND an inactive vendor was never demonstrated (P-105 in the brief), so that
    # conflict asks (confidence 0.55 + a question), exactly as the hand-written rules did.
    return RuleSet(workflow_id=PURCHASE, version=1, rules=[
        Rule(id="preferred_inactive", when=[_c("preferred_status", "eq", "inactive")], action=_route("Vendor review"),
             say="The preferred vendor is inactive, so it goes to vendor review. An active alternate is not approval to switch.",
             source=["P-102", "P-104"]),
        Rule(id="over_budget", when=[_c("over_budget", "is_true")], action=_route("Budget review"),
             say="The total {total} exceeds the remaining budget {budget}, so it goes to budget review.",
             source=["P-103"]),
        Rule(id="clear", when=[_c("over_budget", "is_false"), _c("preferred_status", "eq", "active")],
             action=_route("Purchasing"),
             say="The total {total} is within the budget {budget} and the preferred vendor is active, so it goes to Purchasing.",
             source=["P-101"]),
    ])


def invoice_ruleset() -> RuleSet:
    open_clean = [_c("case_status", "eq", "open"), _c("reply_issue", "eq", "none")]
    return RuleSet(workflow_id=INVOICE, version=1, rules=[
        # demo-01 (INV-118, "expect to pay soon"): a promise with no date gets a reminder that asks for one
        Rule(id="vague_reminder", when=[*open_clean, _c("promise", "eq", "vague")],
             action=RuleAction(kind="draft_reminder"),
             say="The reply promises payment without a date, so a reminder asks for one.", source=["demo-01"]),
        # demo-02 (INV-204, "this Friday, 11 December"): a clear, firm, unconditional date gets a follow-up after it
        Rule(id="dated_follow_up",
             when=[*open_clean, _c("promise", "eq", "dated"), _c("promise_in_past", "is_false"),
                   _c("promise_hedged", "is_false"), _c("promise_conditional", "is_false"),
                   _c("date_issue", "is_false"), _c("future_dates", "le", 1), _c("days_until_promise", "le", 90)],
             action=RuleAction(kind="schedule_follow_up"),
             say="The reply promises payment on a clear date, so follow up the next business day after it.",
             source=["demo-02"]),
    ])


def seed_rulesets() -> dict[str, RuleSet]:
    return {PURCHASE: purchase_ruleset(), INVOICE: invoice_ruleset()}


# ------------------------------------------------------------------------------------------------ verify + write

def demos_for(workflow_id: str) -> list[Demonstration]:
    return purchase_demos() if workflow_id == PURCHASE else invoice_demos()


def verify_ruleset(rs: RuleSet) -> Verdict:
    """The L2 verifier over the sample demos. Invoice replies are read with the two hand labels (``demos.py``)."""
    previous = F.get_text_provider()
    F.set_text_provider(demo_label_provider if rs.workflow_id == INVOICE else previous)
    try:
        return verify_candidate(rs, demos_for(rs.workflow_id))
    finally:
        F.set_text_provider(previous)


def build(directory: Path | None = None) -> dict[str, Path]:
    """Verify each seed rule set and write it (plus a manifest). Raises, writing nothing for that set, if it fails."""
    out = Path(directory) if directory else TEAM_DIR
    out.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    manifest: dict[str, dict] = {}
    for wid, rs in seed_rulesets().items():
        v = verify_ruleset(rs)
        if not v.accepted:
            raise ValueError(f"{wid}: the verifier rejected the seed rules: {list(v.problems)}")
        path = out / f"{wid}.json"
        path.write_bytes(dumps(rs).encode("utf-8"))  # LF on every platform
        paths[wid] = path
        manifest[wid] = {
            "file": path.name, "version": rs.version, "rules": [r.id for r in rs.rules],
            "demos": [d.id for d in demos_for(wid)], "replay": dict(v.replay), "leave_one_out": dict(v.loo),
            "sha256": canonical_sha256(path),
            "origin": "seed rules written by hand from the sample demos, verified by learn/verify.py; no model call",
        }
    (out / "manifest.json").write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return paths


# ------------------------------------------------------------------------------------------------ the runtime's door

@lru_cache(maxsize=8)
def _load(workflow_id: str, directory: str) -> RuleSet | None:
    path = Path(directory) / f"{workflow_id}.json"
    try:
        rs = load(path)
    except (OSError, ValueError):
        return None  # missing or malformed: the decider asks instead of guessing
    if rs.workflow_id != workflow_id or lint(rs, F.feature_spec(workflow_id), F.allowed_actions(workflow_id)):
        return None
    return rs


def team_ruleset(workflow_id: str) -> RuleSet | None:
    """The committed team rule set for the workflow, or None (unknown workflow, missing or invalid file)."""
    return _load(workflow_id, str(team_dir()))


if __name__ == "__main__":
    for wid, path in build().items():
        print("wrote", path.relative_to(REPO), f"({wid})")
