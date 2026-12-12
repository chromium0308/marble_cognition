"""Load and evaluate the offline purchase team rules from L10."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from ..decider import demo_feedback, not_revealed, waiting_proposal
from ..models import PURCHASE, CaseFacts, Proposal
from .evaluate import evaluate
from .features import allowed_actions, feature_spec, features
from .rules import RuleSet, lint, loads

TEAM_DIR = Path(__file__).resolve().parents[3] / "data" / "learned" / "team"


@lru_cache(maxsize=1)
def _load_purchase(directory: Path) -> RuleSet | None:
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        digest = manifest[PURCHASE]["sha256"]
        encoded = (directory / f"{PURCHASE}.json").read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(encoded).hexdigest() != digest:
            return None
        ruleset = loads(encoded.decode("utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if ruleset.workflow_id != PURCHASE or lint(ruleset, feature_spec(PURCHASE), allowed_actions(PURCHASE)):
        return None
    return ruleset


def propose_purchase(facts: CaseFacts) -> Proposal:
    """Use only the committed rules and ask if no usable artifact is available."""
    hidden = not_revealed(facts)
    if hidden:
        return waiting_proposal(facts, hidden)
    ruleset = _load_purchase(TEAM_DIR)
    if ruleset is None:
        return Proposal(None, 0.1, "The team purchase rules are unavailable.",
                        question=f"How should I route {facts.case_id}?")
    return evaluate(ruleset, features(facts), case_id=facts.case_id, feedback=demo_feedback())
