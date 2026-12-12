"""Gate G-conv-5 (CI check): no decision logic outside learn/, guardrails.py and dates.py (docs/LEARN_THE_RULE.md 2b).

A grep over ``src/`` for the shapes the old hand-written decider had: the rule tables and keyword lists, queue names used
as choices, comparisons of the purchase facts, and building a routing / reminder / follow-up action. Anything that matches
outside the three places fails the build. The allowlist below is short and each entry says why it is not a decision.
"""
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "marble_cognition"
ALLOWED_PLACES = ("learn/", "guardrails.py", "dates.py")

PATTERNS = {
    "old rule tables / branch functions": r"\bPURCHASE_RULES\b|\bRoutingRule\b|\b_decide_(?:invoice|purchase)\b|\bISSUES\b|\bVAGUE\b|\bHEDGE\b|\bCONDITIONAL\b",
    "comparing a vendor's status": r"preferred_status\s*(?:==|!=|in\b|not in\b)",
    "comparing total with budget": r"\btotal\s*[<>]=?\s*\w*\.?budget|\bbudget\s*[<>]=?\s*\w*\.?total",
    "queue name as a choice": r"[\"'](?:Vendor review|Budget review|Purchasing)[\"']",
    "building a decision action": r"Action\(\s*[\"'](?:route|draft_reminder|schedule_follow_up)[\"']",
}

# file -> (patterns it may match, why that is not the agent deciding)
ALLOWED = {
    "browser/answers.py": ("queue name as a choice", "building a decision action",
                           "turns the PERSON's typed answer into the action they named; the person decides, not the agent"),
    "learning_gates.py": ("queue name as a choice", "building a decision action",
                          "offline gate harness (#59): spells out the EXPECTED answers it scores against"),
    "learning_gap_gates.py": ("queue name as a choice", "building a decision action",
                              "offline gate harness (#59): expected answers, never shown to the agent"),
    "profile/learned.py": ("queue name as a choice", "building a decision action",
                           "L8 personal rules: applies what was learned from the person's own demos (data/profiles)"),
    "profile/rules.py": ("queue name as a choice", "building a decision action",
                         "E2's hand-written personal rules, kept only as the oracle for the learned ones; no profile stores them"),
    "browser/app.py": ("queue name as a choice", None, "the smoke script's expected receipt for P-104, a test harness value"),
}


def sources():
    for p in sorted(SRC.rglob("*.py")):
        rel = p.relative_to(SRC).as_posix()
        if not rel.startswith(ALLOWED_PLACES[0]) and rel not in ALLOWED_PLACES:
            yield rel, p.read_text(encoding="utf-8")


def hits():
    out = []
    for rel, text in sources():
        for name, pat in PATTERNS.items():
            if rel in ALLOWED and name in ALLOWED[rel]:
                continue
            for m in re.finditer(pat, text):
                out.append(f"{rel}:{text[:m.start()].count(chr(10)) + 1}: {name}: {m.group(0)!r}")
    return out


def test_no_decision_logic_outside_learn_guardrails_and_dates():
    assert hits() == [], "decision logic belongs in learn/ (learned), guardrails.py (stop only) or dates.py (perception)"


def test_the_check_would_catch_the_old_code(tmp_path):
    old = Path(__file__).parent / "oracle" / "old_decider.py"
    text = old.read_text(encoding="utf-8")
    found = {name for name, pat in PATTERNS.items() if re.search(pat, text)}
    assert {"old rule tables / branch functions", "queue name as a choice", "building a decision action"} <= found


def test_allowlist_entries_name_a_reason():
    for rel, entry in ALLOWED.items():
        assert (SRC / rel).exists() and entry[-1] and len(entry[-1]) > 20


@pytest.mark.parametrize("rel", ["decider.py", "policy.py", "tracker.py", "models.py"])
def test_the_runtime_files_are_scanned(rel):
    assert rel in {r for r, _ in sources()}
