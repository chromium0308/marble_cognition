"""The runtime decider (docs/LEARN_THE_RULE.md 2b, L10): learned team rules -> evaluator -> guardrails.

    features(facts)  ->  evaluate(team rule set)  ->  fill open params (cold-start defaults)  ->  guardrails.apply

Nothing here chooses a branch: the rule set does, the guardrails can only turn the answer into a question. Never raises:
anything unexpected becomes an abstain with a question.

The reply text seam (``make_text_provider``): the learned reply classifier (L11, ``learn/text.py``) is not part of this
build and no trained model is committed, so by default every text feature is ``Unknown`` and an invoice case that needs
the reply text is asked about, never acted on. When ``learn/text.py`` and ``models/reply_classifier.joblib`` both exist,
the same seam reads replies with them (and the evaluator multiplies the classifier's probability into the confidence).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from ..models import PURCHASE, CaseFacts, Proposal, TrackerState
from . import features as F
from .evaluate import evaluate
from .params import fill
from .team import team_ruleset

NO_MODEL = "the customer's reply (no trained reply model yet)"
MODEL_PATH = Path(__file__).resolve().parents[3] / "models" / "reply_classifier.joblib"


def _unknown_provider(reply: str) -> Mapping[str, Any]:
    u = F.Unknown(NO_MODEL)
    return {name: u for name in F.TEXT_FEATURES}


def _from_reading(reading: Any) -> dict[str, Any]:
    """L11's ``ReplyReading`` (duck-typed: ``.labels[l].value/.prob/.why``, ``.value(l)``) -> features."""
    out: dict[str, Any] = {}
    for name in F.TEXT_FEATURES:
        r = reading.labels.get(name)
        if r is None or r.value == "UNKNOWN":
            why = getattr(r, "why", "") or "the reply model is unsure"
            out[name] = F.Unknown(f"{name.replace('_', ' ')} ({why})")
        else:
            out[name] = F.Scored(reading.value(name), float(r.prob))
    return out


def make_text_provider(read_reply: Callable[[str], Any] | None = None, *, model_path: Path | None = None) -> F.TextProvider:
    """A text provider for ``features.set_text_provider``. With no ``read_reply`` it looks for L11's classifier; with none
    present, or no trained model on disk, every text feature is Unknown (so the case is asked about)."""
    if read_reply is None:
        if not Path(model_path or MODEL_PATH).exists():
            return _unknown_provider
        try:
            from .text import read_reply  # type: ignore[no-redef]  # L11; absent in this build
        except ImportError:
            return _unknown_provider

    def provider(reply: str) -> Mapping[str, Any]:
        try:
            return _from_reading(read_reply(reply))  # type: ignore[misc]
        except Exception:  # a broken model must never become a guess
            return _unknown_provider(reply)

    return provider


def ensure_text_provider() -> None:
    """Install the default seam unless someone (a test, L11's startup) already set a provider."""
    if F.get_text_provider() is None:
        F.set_text_provider(make_text_provider())


def _feedback(workflow_id: str) -> Mapping[str, str]:
    from ..decider import demo_feedback

    return demo_feedback() if workflow_id == PURCHASE else {}


def _abstain(rationale: str, question: str, conf: float = 0.1) -> Proposal:
    return Proposal(None, conf, rationale, (), question=question)


class LearnedDecider:
    """Deterministic decider over the committed team rule sets."""

    def propose(self, facts: CaseFacts, state: TrackerState | None = None) -> Proposal:
        try:
            return self._propose(facts)
        except Exception as e:  # pragma: no cover - defensive
            return _abstain(f"Couldn't read the case ({type(e).__name__}).",
                            f"I couldn't read {facts.case_id}. What should happen next?")

    def _propose(self, facts: CaseFacts) -> Proposal:
        from .. import guardrails

        rs = team_ruleset(facts.workflow_id)
        if rs is None:
            return _abstain(f"No learned rules for '{facts.workflow_id}' yet.", "What should happen next here?")
        ensure_text_provider()
        feats = F.features(facts)
        p = evaluate(rs, feats, case_id=facts.case_id, feedback=_feedback(facts.workflow_id))
        return guardrails.apply(facts, feats, fill(p, facts))
