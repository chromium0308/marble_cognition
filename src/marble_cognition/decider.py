"""Decider: at a branch point, propose the next action (with its details) or abstain with one focused question.

Public API
----------
- ``RuleDecider().propose(facts, state) -> Proposal``  what the demo and CI run: the learned team rule sets
  (``data/learned/team/``) through the evaluator, then ``guardrails.apply``. See ``learn/decide.py``.
- ``LLMDecider(...)``  optional second opinion (``openai`` + ``OPENAI_API_KEY``). It can only make the answer stricter
  (turn an action into an ask); any error falls back to the rules.
- ``make_decider()``  best available decider. ``MARBLE_DECIDER=rules`` forces the rules.

What stays here is perception: reading money, vendor statuses and which desk facts are not on screen yet
(``parse_money``, ``parse_purchase``, ``not_revealed``, ``waiting_proposal``). Nothing here decides a branch; the old
hand-written rules are the test oracle in ``tests/oracle/old_decider.py``.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any, Callable

from .learn.decide import LearnedDecider
from .llm import model_override, openai_client
from .learn.params import reminder_body  # noqa: F401  (re-exported: the neutral reminder text)
from .models import PURCHASE, CaseFacts, Proposal, TrackerState

# --------------------------------------------------------------------------------------------------------------------
# Purchase
# --------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PurchaseFacts:
    id: str
    item: str
    total: float | None
    budget: float | None
    preferred: str | None
    preferred_status: str  # "active" | "inactive" | "missing" (not in the vendor list) | "unknown"
    alternates: tuple[str, ...]  # other vendors that are active
    problems: tuple[str, ...]  # facts we couldn't read


def _parse_money(v: Any) -> float | None:
    """Parse a money amount, refusing anything whose decimal separator is ambiguous.

    Unambiguous: "1200", "1,200.50" / "1,234,567" (comma thousands), "1.200,50" / "1.234.567" (dot thousands),
    "12.5" / "12,50" (1-2 decimals), and "1,200" / "€1,200": with no "." anywhere, a comma before exactly three
    digits is a thousands separator (a decimal comma has one or two digits, like "12,5"). "1.200" is refused: it could
    be 1.2 or 1200.
    """
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        x = float(v)
        return x if x == x and abs(x) != float("inf") and x >= 0 else None
    if not isinstance(v, str):
        return None
    s = re.sub(r"£|\$|€|\b(?:GBP|USD|EUR)\b|\s", "", v, flags=re.I)
    if re.fullmatch(r"\d+", s):
        return float(s)
    if re.fullmatch(r"\d+[.,]\d{1,2}", s):
        return float(s.replace(",", "."))
    if re.fullmatch(r"\d{1,3},\d{3}", s):  # "1,200" with no "." anywhere: thousands
        return float(s.replace(",", ""))
    if re.fullmatch(r"\d{1,3}\.\d{3}", s):  # "1.200": 1.2 or 1200? refuse
        return None
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", s):
        return float(s.replace(",", ""))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", s):
        return float(s.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d+\.\d+", s):
        return float(s)
    return None


parse_money = _parse_money  # public name: the desk reader uses the same rules


def _status(s: Any) -> str:
    """Exactly "active" / "inactive" (case-insensitive, trimmed); anything else ("Active - contract expired") is unknown."""
    s = " ".join(str(s or "").split()).lower()
    return s if s in ("active", "inactive") else "unknown"


def _unreadable_money(what: str, fields: dict[str, Any], key: str) -> str:
    """'the budget (blank)' / "the total ('1.200' could be 1.2 or 1200)": what we saw, never a bare None."""
    if key not in fields:
        return f"{what} (not on screen)"
    raw = fields[key]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return f"{what} (blank)"
    if isinstance(raw, str) and re.fullmatch(r"\D*\d{1,3}\.\d{3}\D*", raw.strip()):
        n = re.sub(r"[^\d.]", "", raw)
        return f"{what} ('{raw.strip()}' could be {float(n):g} or {n.replace('.', '')})"
    return f"{what} ('{raw}' isn't a clear amount)"


# Facts the purchase desk reveals only after a click. Absent from CaseFacts = not revealed yet (not unreadable).
REVEALED_BY: dict[str, tuple[str, str]] = {
    "budget": ("the budget", "Check budget"),
    "vendors": ("the vendor list", "Inspect vendors"),
}
WAITING = "Waiting:"  # rationale prefix shown to the person; policy.is_waiting reads Proposal.waiting, not this text


def not_revealed(facts: CaseFacts) -> list[str]:
    """Keys of REVEALED_BY that aren't on screen yet for a purchase case (empty for other workflows)."""
    if facts.workflow_id != PURCHASE:
        return []
    return [k for k in REVEALED_BY if k not in (facts.fields or {})]


def waiting_proposal(facts: CaseFacts, keys: list[str]) -> Proposal:
    """Abstain with no question: the next obvious click reveals what we need, so asking would be noise."""
    whats = [REVEALED_BY[k][0] for k in keys]
    verb = "isn't" if len(whats) == 1 else "aren't"
    clicks = " and ".join(f"'{REVEALED_BY[k][1]}'" for k in keys)
    return Proposal(None, 0.0, f"{WAITING} {' and '.join(whats)} {verb} on screen yet",
                    (f"not revealed yet: {clicks}",), question=None, waiting=True)


def parse_purchase(fields: dict[str, Any], case_id: str) -> PurchaseFacts:
    problems: list[str] = []
    total, budget = _parse_money(fields.get("total")), _parse_money(fields.get("budget"))
    if total is None:
        problems.append(_unreadable_money("the total", fields, "total"))
    if budget is None:
        problems.append(_unreadable_money("the budget", fields, "budget"))
    preferred = fields.get("preferred")
    preferred = str(preferred).strip() if preferred else None
    vendors = fields.get("vendors")
    if not isinstance(vendors, list):
        problems.append("vendor list")
        vendors = []
    pstatus, alts, seen = "missing", [], []
    for v in vendors:
        if not isinstance(v, dict) or not v.get("name"):
            continue
        st = _status(v.get("status"))
        if preferred and " ".join(str(v["name"]).split()).lower() == " ".join(preferred.split()).lower():
            seen.append(st)
        elif st == "active":
            alts.append(str(v["name"]))
    if seen:
        pstatus = seen[0] if len(set(seen)) == 1 else "unknown"
        if len(set(seen)) > 1:
            problems.append(f"{preferred} (listed {len(seen)} times with different statuses)")
    if preferred is None:
        pstatus = "unknown"
        problems.append("preferred vendor")
    elif pstatus == "unknown" and len(set(seen)) <= 1:
        problems.append(f"status of {preferred}")
    if not vendors and "vendor list" not in problems:
        problems.append("vendor list (empty)")
        pstatus = "unknown" if preferred is None else pstatus
    return PurchaseFacts(str(fields.get("id") or case_id), str(fields.get("item") or ""), total, budget, preferred,
                         pstatus, tuple(alts), tuple(problems))


@lru_cache(maxsize=1)
def demo_feedback() -> dict[str, str]:
    """{demo id: operator_feedback} from the purchase demonstrations; empty if the data isn't available."""
    try:
        from .traces import load_all
        _, rollouts = load_all()[PURCHASE]
        return {r.id: r.operator_feedback for r in rollouts if r.operator_feedback}
    except Exception:  # data missing in a deployed build: rules still work, evidence just cites ids
        return {}


# --------------------------------------------------------------------------------------------------------------------
# Deciders
# --------------------------------------------------------------------------------------------------------------------

class RuleDecider(LearnedDecider):
    """The deterministic decider: learned team rule sets -> evaluator -> guardrails (``learn/decide.py``).

    Never raises: anything unexpected becomes an abstain with a question. The old hand-written rules live on only as the
    test oracle in ``tests/oracle/old_decider.py``."""


LLM_SYSTEM = (
    "You review a proposed next step for a back-office workflow. You may only AGREE, or ABSTAIN if a careful human "
    "should be asked first (dispute, ambiguity, missing facts, anything the proposal overlooks). Reply with JSON: "
    '{"decision": "agree" | "abstain", "question": "<one short question for the person, if abstaining>", '
    '"reason": "<one sentence>"}'
)


def llm_available() -> bool:
    if not os.environ.get("OPENAI_API_KEY"):
        return False
    try:
        import openai  # noqa: F401
    except Exception:
        return False
    return True


class LLMDecider:
    """Rules first, then an LLM second opinion that can only make the answer stricter (action -> ask).

    ``client`` may be injected (tests use a fake); otherwise an ``openai.OpenAI`` client is created lazily.
    """

    def __init__(self, rules: RuleDecider | None = None, client: Any = None, model: str | None = None,
                 timeout: float = 10.0):
        self.rules = rules or RuleDecider()
        self._client = client
        self.model = model or model_override() or os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
        self.timeout = timeout

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = openai_client(timeout=self.timeout)
        return self._client

    def _review(self, facts: CaseFacts, base: Proposal) -> dict:
        assert base.action is not None
        user = json.dumps({
            "workflow": facts.workflow_id, "today": facts.today, "facts": facts.fields,
            "proposal": {"kind": base.action.kind, "params": base.action.params, "rationale": base.rationale},
        }, default=str)
        resp = self._get_client().chat.completions.create(
            model=self.model, temperature=0, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": LLM_SYSTEM}, {"role": "user", "content": user}])
        return json.loads(resp.choices[0].message.content)

    def propose(self, facts: CaseFacts, state: TrackerState | None = None) -> Proposal:
        base = self.rules.propose(facts, state)
        if base.action is None:
            return base  # already the strictest answer
        try:
            verdict = self._review(facts, base)
        except Exception:
            return base
        return merge_stricter(base, verdict)


def merge_stricter(base: Proposal, verdict: Any) -> Proposal:
    """Apply an LLM verdict to a rules proposal. Only 'abstain' changes anything; it never adds or swaps an action."""
    if not isinstance(verdict, dict) or str(verdict.get("decision", "")).lower() != "abstain" or base.action is None:
        return base
    q = str(verdict.get("question") or "").strip() or base.question or f"Should I {base.action.label.lower()}?"
    reason = str(verdict.get("reason") or "").strip()
    return Proposal(
        action=None, confidence=round(min(base.confidence, 0.4), 2),
        rationale=f"Rules suggested '{base.action.label}', but a second review flagged it" + (f": {reason}" if reason else "."),
        evidence=base.evidence + ("llm review: abstain",), question=q[:300])


def make_decider() -> RuleDecider | LLMDecider:
    """LLMDecider when ``openai`` is importable and OPENAI_API_KEY is set (and MARBLE_DECIDER != 'rules')."""
    if os.environ.get("MARBLE_DECIDER", "").lower() != "rules" and llm_available():
        return LLMDecider()
    return RuleDecider()
