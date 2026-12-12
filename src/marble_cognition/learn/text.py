"""Learned reply classifier (brief 5.1b): reads a customer's reply into typed invoice features.

Order, for every label:
1. The trained classifier (TF-IDF + logistic regression, ``models/reply_classifier.joblib``). If its top probability is
   at least the label's threshold (the bundle's ``thresholds``, set on held-out data; ``THRESHOLD`` = 0.7 if the
   bundle has none), that value is the answer.
2. Otherwise the LLM extractor (structured output, cached on disk by reply hash, injectable client). If it gives the
   same value as the classifier's top choice, that value is the answer.
3. If the two disagree, or the extractor is unsure, or it's offline with no cache hit, or there is no trained model:
   the label is ``UNKNOWN`` and the evaluator asks. Never guess.

Labels (one head each):
- ``reply_issue``: none | dispute | already_paid | bank_details | not_received | copy | wrong_amount | partial |
  contact_change | cant_pay. When a reply raises several, the first in ``ISSUE_PRIORITY`` is the label.
- ``promise``: none | vague | dated | negated
- ``promise_hedged``: bool ("hope to", "should", "probably")
- ``promise_conditional``: bool ("once approved", "if", "pending")

Bool labels are stored and predicted as the strings "true" / "false"; ``ReplyReading.value`` turns them back into bool.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from ..llm import model_override, openai_client

UNKNOWN = "UNKNOWN"
THRESHOLD = 0.7

# Priority order when a reply raises several issues (same order as the old regex decider: the costliest miss first).
ISSUE_PRIORITY: tuple[str, ...] = ("bank_details", "already_paid", "not_received", "copy", "wrong_amount", "dispute",
                                   "partial", "contact_change", "cant_pay")
REPLY_ISSUES: tuple[str, ...] = ("none",) + ISSUE_PRIORITY
PROMISES: tuple[str, ...] = ("none", "vague", "dated", "negated")
BOOL_VALUES: tuple[str, ...] = ("false", "true")

LABELS: dict[str, tuple[str, ...]] = {
    "reply_issue": REPLY_ISSUES,
    "promise": PROMISES,
    "promise_hedged": BOOL_VALUES,
    "promise_conditional": BOOL_VALUES,
}
BOOL_LABELS = frozenset({"promise_hedged", "promise_conditional"})

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MODEL_PATH = ROOT / "models" / "reply_classifier.joblib"
DEFAULT_CACHE_DIR = ROOT / "data" / "reply_cache"

ReplyIssue = Literal["none", "bank_details", "already_paid", "not_received", "copy", "wrong_amount", "dispute",
                     "partial", "contact_change", "cant_pay"]
Promise = Literal["none", "vague", "dated", "negated"]

LABEL_GUIDE = """Label definitions:
- reply_issue: something a person must handle before any reminder or follow-up.
  none = no issue; dispute = disagrees with the invoice, complains, wants a refund or credit note, refuses to pay;
  already_paid = says payment was already sent or made (past tense, e.g. "paid last Friday");
  bank_details = mentions bank or account details, IBAN, sort code, or asks to pay a new account;
  not_received = never got the invoice or can't find it; copy = asks for a copy or the PDF again;
  wrong_amount = says the amount or total is wrong, overcharged, charged twice;
  partial = offers to pay part now, instalments, a payment plan; contact_change = points to a different person,
  address or email, or the contact has left / is away; cant_pay = can't pay at all right now, cash-flow trouble.
  If several issues appear, pick the FIRST in this order: bank_details, already_paid, not_received, copy,
  wrong_amount, dispute, partial, contact_change, cant_pay.
- promise: what the reply promises about paying in the future.
  none = no promise either way; vague = will pay but no concrete date ("soon", "next week", "looking into it");
  dated = names a concrete calendar day to pay by ("this Friday, 11 December", "on the 15th");
  negated = explicitly says they will NOT pay by a date or won't pay ("we won't be paying Friday").
  A date that payment was already made is not a promise (that's already_paid with promise none).
- promise_hedged: true if the promise is softened ("hope to", "should", "probably", "aim to", "try to").
- promise_conditional: true if the promise depends on something ("once approved", "if", "pending", "after").
Sarcasm counts by its meaning, not its words."""


class ReplyLabels(BaseModel):
    """One reply's labels: the structured-output schema for data generation and labelling."""

    reply_issue: ReplyIssue
    promise: Promise
    promise_hedged: bool
    promise_conditional: bool

    def as_strings(self) -> dict[str, str]:
        return {
            "reply_issue": self.reply_issue,
            "promise": self.promise,
            "promise_hedged": "true" if self.promise_hedged else "false",
            "promise_conditional": "true" if self.promise_conditional else "false",
        }


class ExtractedLabels(BaseModel):
    """The runtime extractor's schema: every label may also be "unknown" (the model is unsure)."""

    reply_issue: Literal[ReplyIssue, "unknown"]  # type: ignore[valid-type]
    promise: Literal[Promise, "unknown"]  # type: ignore[valid-type]
    promise_hedged: Literal["true", "false", "unknown"]
    promise_conditional: Literal["true", "false", "unknown"]


def normalize(reply: str) -> str:
    return " ".join(str(reply).split())


def reply_hash(reply: str) -> str:
    return hashlib.sha256(normalize(reply).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LabelResult:
    value: str  # one of LABELS[label], or UNKNOWN
    source: str  # "classifier" | "classifier+llm" | "unknown"
    prob: float  # classifier's top probability (0 if no model)
    classifier_top: str | None = None
    llm_value: str | None = None
    why: str = ""


@dataclass(frozen=True)
class ReplyReading:
    reply: str
    labels: dict[str, LabelResult] = field(default_factory=dict)

    def value(self, label: str) -> str | bool:
        """The label's value; bool labels come back as bool. UNKNOWN stays the string ``UNKNOWN``."""
        v = self.labels[label].value
        if v != UNKNOWN and label in BOOL_LABELS:
            return v == "true"
        return v

    @property
    def unknown(self) -> tuple[str, ...]:
        return tuple(k for k, r in self.labels.items() if r.value == UNKNOWN)


# --------------------------------------------------------------------------------------------------------------------
# LLM extractor (fallback for low-confidence labels)
# --------------------------------------------------------------------------------------------------------------------

EXTRACT_SYSTEM = ("You label short customer replies to an overdue-invoice reminder. Reply with the labels only. "
                  "Use \"unknown\" for any label you are not sure about; never guess.\n\n" + LABEL_GUIDE)


class LLMExtractor:
    """Structured-output labeller, cached on disk by reply hash.

    ``client`` is an OpenAI-compatible client (``client.chat.completions.parse``); ``None`` means offline: only the
    cache is consulted. Any API error also counts as offline for that reply (returns ``None``)."""

    def __init__(self, client: Any = None, model: str | None = None, cache_dir: str | Path | None = None):
        self.client = client
        self.model = (model or model_override() or os.environ.get("OPENAI_MODEL")
                      or os.environ.get("OPENAI_DATA_MODEL"))
        self.cache_dir = Path(cache_dir or os.environ.get("MARBLE_REPLY_CACHE") or DEFAULT_CACHE_DIR)
        self.calls = 0

    @classmethod
    def from_env(cls, cache_dir: str | Path | None = None) -> "LLMExtractor":
        """A live client only if a key is set, the ``openai`` package is installed and ``MARBLE_OFFLINE`` isn't 1."""
        client = None
        if os.environ.get("OPENAI_API_KEY") and os.environ.get("MARBLE_OFFLINE") != "1":
            try:
                client = openai_client()  # optional extra `uv sync --extra llm`; honours OPENAI_BASE_URL
            except Exception:  # noqa: BLE001 - missing package or bad config: stay offline
                client = None
        return cls(client=client, cache_dir=cache_dir)

    def _cache_path(self, reply: str) -> Path:
        return self.cache_dir / f"{reply_hash(reply)}.json"

    def cached(self, reply: str) -> dict[str, str] | None:
        p = self._cache_path(reply)
        if not p.exists():
            return None
        try:
            return dict(json.loads(p.read_text(encoding="utf-8"))["labels"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def extract(self, reply: str) -> dict[str, str] | None:
        """Labels as strings ("unknown" allowed), or ``None`` when offline with no cache hit or on any error."""
        hit = self.cached(reply)
        if hit is not None:
            return hit
        if self.client is None or not self.model:
            return None
        try:
            self.calls += 1
            resp = self.client.chat.completions.parse(
                model=self.model,
                messages=[{"role": "system", "content": EXTRACT_SYSTEM},
                          {"role": "user", "content": normalize(reply)}],
                response_format=ExtractedLabels,
            )
            parsed = resp.choices[0].message.parsed
            if parsed is None:
                return None
            labels = {k: str(v) for k, v in parsed.model_dump().items()}
        except Exception:  # noqa: BLE001 - network, refusal, schema: treat as offline, never guess
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._cache_path(reply).write_text(
            json.dumps({"reply": normalize(reply), "model": self.model, "labels": labels}, indent=1), encoding="utf-8")
        return labels


# --------------------------------------------------------------------------------------------------------------------
# Classifier + combination
# --------------------------------------------------------------------------------------------------------------------

def load_bundle(path: str | Path = DEFAULT_MODEL_PATH) -> dict | None:
    """The trained bundle saved by ``scripts/train_reply_model.py``, or ``None`` if it isn't there yet."""
    p = Path(path)
    if not p.exists():
        return None
    import joblib  # local import: keeps importing this module cheap

    return joblib.load(p)


class ReplyClassifier:
    def __init__(self, bundle: dict | None = None, extractor: LLMExtractor | None = None,
                 threshold: float | None = None):
        self.bundle = bundle
        self.extractor = extractor
        self.threshold = threshold  # None: the bundle's per-label thresholds, else THRESHOLD

    def threshold_for(self, label: str) -> float:
        if self.threshold is not None:
            return self.threshold
        return float((self.bundle or {}).get("thresholds", {}).get(label, THRESHOLD))

    @classmethod
    def load(cls, path: str | Path = DEFAULT_MODEL_PATH, extractor: LLMExtractor | None = None) -> "ReplyClassifier":
        return cls(load_bundle(path), extractor if extractor is not None else LLMExtractor.from_env())

    def probabilities(self, reply: str) -> dict[str, dict[str, float]]:
        """Per label: {value: probability}. Empty when there's no trained model."""
        if not self.bundle:
            return {}
        text = normalize(reply)
        out: dict[str, dict[str, float]] = {}
        for label, head in self.bundle["heads"].items():
            probs = head.predict_proba([text])[0]
            out[label] = {str(c): float(p) for c, p in zip(head.classes_, probs)}
        return out

    def read(self, reply: str) -> ReplyReading:
        probs = self.probabilities(reply)
        llm: dict[str, str] | None = None
        llm_tried = False
        results: dict[str, LabelResult] = {}
        for label in LABELS:
            dist = probs.get(label)
            if not dist:
                results[label] = LabelResult(UNKNOWN, "unknown", 0.0, why="no trained classifier")
                continue
            top, p = max(dist.items(), key=lambda kv: kv[1])
            if p >= self.threshold_for(label):
                results[label] = LabelResult(top, "classifier", round(p, 3), top)
                continue
            if not llm_tried:  # one extractor call per reply, shared by every unsure label
                llm_tried = True
                llm = self.extractor.extract(reply) if self.extractor is not None else None
            if llm is None:
                results[label] = LabelResult(UNKNOWN, "unknown", round(p, 3), top,
                                             why=f"classifier unsure ({p:.2f}) and no LLM answer (offline, no cache)")
                continue
            lv = llm.get(label, "unknown")
            if lv == top:
                results[label] = LabelResult(top, "classifier+llm", round(p, 3), top, lv,
                                             why=f"classifier unsure ({p:.2f}); LLM agrees")
            else:
                reason = "LLM unsure" if lv == "unknown" else f"LLM says {lv}, classifier says {top}"
                results[label] = LabelResult(UNKNOWN, "unknown", round(p, 3), top, lv,
                                             why=f"classifier unsure ({p:.2f}); {reason}")
        return ReplyReading(normalize(reply), results)


_DEFAULT: ReplyClassifier | None = None


def read_reply(reply: str) -> ReplyReading:
    """Read a reply with the committed model and the env-configured extractor (loaded once)."""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = ReplyClassifier.load()
    return _DEFAULT.read(reply)
