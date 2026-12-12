"""Learner (docs/LEARN_THE_RULE.md 5.4, 5.9): demonstrations in, up to 3 candidate ``RuleSet``s out. The LLM writes rules;
it never decides at runtime. Candidates are only proposals: ``learn/verify.py`` accepts or rejects them.

Learner interface (one, for every backend)
------------------------------------------
    class Learner(Protocol):
        name: str
        def learn(self, demos: Sequence[Demonstration], workflow_id: str,
                  current: RuleSet | None = None) -> list[RuleSet]: ...

``make_learner()`` picks the backend from ``MARBLE_LEARNER``:

- ``openai``  ``OpenAILearner``: OpenAI structured outputs, temperature 0, model from ``OPENAI_LEARNER_MODEL``
              (then ``OPENAI_MODEL``). Injectable client. ``MARBLE_LEARNER_RECORD=1`` also writes every response into
              the replay cache (``RecordingLearner``).
- ``replay``  ``ReplayLearner``: recorded responses from the on-disk cache, keyed by a hash of the prompt. No network.
              Cache dir: ``MARBLE_LEARNER_CACHE``, default ``data/learner_cache/``. Teach mode uses
              ``ReplayWithSimpleFallback``: a miss is answered by ``simple``, with a warning on stderr.
- ``simple``  deterministic learner in ``learn/simple.py`` (E1): must expose ``SimpleLearner`` with the same ``learn``.
- default     ``openai`` when ``OPENAI_API_KEY`` is set and ``openai`` is importable, else ``replay``.

More backends plug in with ``register_learner(name, factory)``. Failures raise ``LearnerError`` (a ``ReplayMiss`` for a
cache miss); ``verify.learn_and_verify`` turns any exception into "keep the last good rule set and ask".
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..llm import model_override, openai_client
from ..privacy import redact
from . import features as F
from .demos import Demonstration, action_json
from .rules import Condition, Precedence, RuleSet, dumps

MAX_CANDIDATES = 3
DEFAULT_MODEL = "gpt-4.1-mini"  # same fallback as decider.LLMDecider; confirm the venue's model ids (PROBLEM.md 7)
PROMPT_VERSION = 1  # bump when the prompt changes meaning, so stale replay entries miss instead of misleading
REPO = Path(__file__).resolve().parents[3]
DEFAULT_CACHE = REPO / "data" / "learner_cache"


class LearnerError(RuntimeError):
    pass


class ReplayMiss(LearnerError):
    pass


class Learner(Protocol):
    name: str

    def learn(self, demos: Sequence[Demonstration], workflow_id: str, current: RuleSet | None = None) -> list[RuleSet]: ...


# ------------------------------------------------------------------------------------------------ prompt

SYSTEM = """You write decision rules for a desk assistant. You never make the decision yourself; you write rules that a
deterministic evaluator will run later, over typed features of a case. Reply only with the structured output.

Rule language:
- A rule set has rules. A rule has: id (lower_snake_case), when (a list of conditions, ALL must hold; there is no OR, no
  arithmetic), action {kind, params}, say (one sentence the person reads; {feature_name} placeholders are filled in),
  source (ids of the demonstrations that support it), pinned (always false: pinned rules are written by hand).
- A condition is {feature, op, value}. Ops: eq, ne, in (value is a list), lt, le, gt, ge (numbers), is_true, is_false (no
  value, bool features only). Use only the features and enum values listed below.
- action.kind and params must come from the allowed actions listed below. Never invent an action, queue or param.
- precedence is a list of {winner, loser, why}: when two rules with different actions both match, the winner applies.
- A case no rule covers is asked about, never guessed, so do not write catch-all rules.

How to learn:
- Write the smallest rule set that reproduces the chosen action of EVERY demonstration.
- Prefer the operator's stated reason (why) over coincidences in the data. One rule per stated reason.
- Cite the demonstration ids that support each rule in source. Only cite demonstrations the rule actually matches.
- If a current rule set is given, keep what still fits and change only what the demonstrations require.
- Return up to {n} candidate rule sets that all fit every demonstration but differ in how they explain it (for example
  which feature carries a reason). Put your best explanation first. Fewer is fine if there is only one sensible reading."""


@dataclass(frozen=True)
class Prompt:
    system: str
    user: str  # canonical JSON

    @property
    def hash(self) -> str:
        return hashlib.sha256(json.dumps({"v": PROMPT_VERSION, "system": self.system, "user": self.user},
                                         sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _jsonable(v: Any) -> Any:
    if isinstance(v, F.Scored):
        return _jsonable(v.value)
    if isinstance(v, F.Unknown):
        return "UNKNOWN"
    return v


def _workflow_info(workflow_id: str) -> dict[str, Any]:
    try:
        from ..traces import load_all

        wf, _ = load_all()[workflow_id]
        return {"id": workflow_id, "title": wf.title, "open_question": wf.open_question}
    except Exception:  # upstream data absent (deployed build): the prompt is still valid, just less specific
        return {"id": workflow_id}


def build_prompt(demos: Sequence[Demonstration], workflow_id: str, current: RuleSet | None = None,
                 max_candidates: int = MAX_CANDIDATES) -> Prompt:
    allowed = {k: {p: (list(v) if v is not None else "free (filled in at run time)") for p, v in params.items()}
               for k, params in F.allowed_actions(workflow_id).items()}
    user = {
        "workflow": _workflow_info(workflow_id),
        "features": F.describe(workflow_id),
        "allowed_actions": allowed,
        "demonstrations": [
            {"id": d.id, "features": {k: _jsonable(v) for k, v in F.features(d.facts).items()},
             "chosen_action": action_json(d.action), "why": d.why} for d in demos],
        "current_rule_set": json.loads(dumps(current)) if current else None,
    }
    return Prompt(SYSTEM.replace("{n}", str(max_candidates)),
                  json.dumps(user, sort_keys=True, indent=1, ensure_ascii=False, default=str))


# ------------------------------------------------------------------------------------------------ wire format
# OpenAI strict structured outputs reject free-form objects, and ``RuleAction.params`` is a dict. The wire model is
# RuleSet with ``params`` as a list of {key, value} pairs and the batch of candidates wrapped in one object; everything
# else is the RuleSet's own classes, so validation is the same. ``to_ruleset`` / ``to_wire`` convert.

class WireParam(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    value: str


class WireAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    params: list[WireParam] = Field(default_factory=list)
    label: str | None = None


class WireRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    when: list[Condition]
    action: WireAction
    say: str
    source: list[str] = Field(default_factory=list)
    pinned: bool = False


class WireRuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workflow_id: str
    rules: list[WireRule]
    precedence: list[Precedence] = Field(default_factory=list)


class WireCandidates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidates: list[WireRuleSet]  # the prompt asks for at most 3; ``_finish`` enforces it


def to_wire(rs: RuleSet) -> WireRuleSet:
    return WireRuleSet(
        workflow_id=rs.workflow_id, precedence=list(rs.precedence),
        rules=[WireRule(id=r.id, when=list(r.when), say=r.say, source=list(r.source), pinned=r.pinned,
                        action=WireAction(kind=r.action.kind, label=r.action.label,
                                          params=[WireParam(key=k, value=v) for k, v in r.action.params.items()]))
               for r in rs.rules])


def to_ruleset(w: WireRuleSet, workflow_id: str, version: int) -> RuleSet:
    """Validates through ``RuleSet``; the task's workflow id and the next version win over whatever the model wrote."""
    return RuleSet.model_validate({
        "workflow_id": workflow_id, "version": version, "default": "ask",
        "precedence": [p.model_dump() for p in w.precedence],
        "rules": [{"id": r.id, "when": [c.model_dump() for c in r.when], "say": r.say, "source": r.source,
                   "pinned": r.pinned,
                   "action": {"kind": r.action.kind, "label": r.action.label,
                              "params": {p.key: p.value for p in r.action.params}}} for r in w.rules]})


def _finish(batch: Sequence[RuleSet], limit: int = MAX_CANDIDATES) -> list[RuleSet]:
    """Drop duplicates (same rules, ignoring version), keep at most ``limit``, learner order."""
    out: list[RuleSet] = []
    seen: set[str] = set()
    for rs in batch:
        key = dumps(rs.model_copy(update={"version": 1}))
        if key not in seen:
            seen.add(key)
            out.append(rs)
    return out[:limit]


def next_version(current: RuleSet | None) -> int:
    return current.version + 1 if current else 1


# ------------------------------------------------------------------------------------------------ OpenAI

class OpenAILearner:
    """OpenAI structured outputs (``client.responses.parse``) at temperature 0. ``client`` is injectable; tests use a fake
    with the same ``responses.parse`` shape, and CI never touches the network."""

    name = "openai"

    def __init__(self, client: Any = None, model: str | None = None, timeout: float = 60.0,
                 max_candidates: int = MAX_CANDIDATES):
        self._client = client
        self._model = model
        self.timeout = timeout
        self.max_candidates = max_candidates

    @property
    def model(self) -> str:
        return self._model or model_override() or os.environ.get("OPENAI_LEARNER_MODEL") or os.environ.get("OPENAI_MODEL") or DEFAULT_MODEL

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = openai_client(timeout=self.timeout)
        return self._client

    def learn(self, demos: Sequence[Demonstration], workflow_id: str, current: RuleSet | None = None) -> list[RuleSet]:
        prompt = build_prompt(demos, workflow_id, current, self.max_candidates)
        try:
            resp = self._get_client().responses.parse(
                model=self.model, temperature=0, text_format=WireCandidates,
                input=[{"role": "system", "content": prompt.system}, {"role": "user", "content": redact(prompt.user)}])
        except ValidationError as e:
            raise LearnerError(f"the model's output isn't a valid rule set: {e.error_count()} problem(s)") from e
        parsed = getattr(resp, "output_parsed", None)
        if parsed is None:
            raise LearnerError("the model returned no parsed rule sets (refusal or empty output)")
        version = next_version(current)
        batch: list[RuleSet] = []
        for w in parsed.candidates:
            try:
                batch.append(to_ruleset(w, workflow_id, version))
            except ValidationError:
                continue  # a malformed candidate is dropped; the others still count
        out = _finish(batch, self.max_candidates)
        if not out:
            raise LearnerError("none of the model's candidates is a valid rule set")
        return out


# ------------------------------------------------------------------------------------------------ replay cache

class ReplayCache:
    """``<dir>/<prompt hash>.json``. ``origin`` says where the entry came from: ``recorded-openai`` for a real response,
    ``fake-client`` for the offline test seeds (never a claim about what a model would say)."""

    def __init__(self, directory: str | Path | None = None):
        self.dir = Path(directory or os.environ.get("MARBLE_LEARNER_CACHE") or DEFAULT_CACHE)

    def path(self, prompt_hash: str) -> Path:
        return self.dir / f"{prompt_hash}.json"

    def get(self, prompt_hash: str) -> list[RuleSet] | None:
        p = self.path(prompt_hash)
        if not p.is_file():
            return None
        doc = json.loads(p.read_text(encoding="utf-8"))
        return [RuleSet.model_validate(c) for c in doc["candidates"]]

    def put(self, prompt: Prompt, candidates: Sequence[RuleSet], *, origin: str, model: str | None = None,
            note: str = "") -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        doc = {"format": 1, "prompt_hash": prompt.hash, "origin": origin, "model": model, "note": note,
               "candidates": [json.loads(dumps(c)) for c in candidates]}
        path = self.path(prompt.hash)
        path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return path


class ReplayLearner:
    """``MARBLE_LEARNER=replay``: recorded candidates for this exact prompt, no network. A miss raises ``ReplayMiss``."""

    name = "replay"

    def __init__(self, cache: ReplayCache | str | Path | None = None):
        self.cache = cache if isinstance(cache, ReplayCache) else ReplayCache(cache)

    def learn(self, demos: Sequence[Demonstration], workflow_id: str, current: RuleSet | None = None) -> list[RuleSet]:
        prompt = build_prompt(demos, workflow_id, current)
        hit = self.cache.get(prompt.hash)
        if hit is None:
            raise ReplayMiss(f"no recorded learner response for prompt {prompt.hash[:12]} in {self.cache.dir}")
        return _finish(hit)


class ReplayWithSimpleFallback(ReplayLearner):
    """Teach mode's replay backend (gate G-learn-6: the whole demo runs offline). The person can teach anything, so most
    prompts were never recorded: on a miss the deterministic ``simple`` learner answers instead, and says so. Candidates
    still go through ``verify.learn_and_verify``. ``fell_back`` is true when the last answer came from ``simple``."""

    def __init__(self, cache: ReplayCache | str | Path | None = None):
        super().__init__(cache)
        self.fell_back = False
        self.last: Any = None  # the simple learner's own questions, for the card (None after a cache hit)

    def learn(self, demos: Sequence[Demonstration], workflow_id: str, current: RuleSet | None = None) -> list[RuleSet]:
        self.fell_back, self.last = False, None
        try:
            return super().learn(demos, workflow_id, current)
        except ReplayMiss as e:
            simple = _simple()
            out = simple.learn(demos, workflow_id, current)
            self.fell_back, self.last = True, simple.last  # type: ignore[attr-defined]
            print(f"[teach] replay miss, used the offline simple learner instead (NOT a recorded model response): {e}",
                  file=sys.stderr)
            return out


class RecordingLearner:
    """Wraps a real learner and writes every response into the replay cache (record the night before the demo)."""

    def __init__(self, inner: OpenAILearner, cache: ReplayCache | str | Path | None = None):
        self.inner = inner
        self.cache = cache if isinstance(cache, ReplayCache) else ReplayCache(cache)
        self.name = f"recording({inner.name})"

    def learn(self, demos: Sequence[Demonstration], workflow_id: str, current: RuleSet | None = None) -> list[RuleSet]:
        out = self.inner.learn(demos, workflow_id, current)
        self.cache.put(build_prompt(demos, workflow_id, current, self.inner.max_candidates), out,
                       origin="recorded-openai", model=self.inner.model,
                       note="recorded from a real learner call; synthetic demonstrations only")
        return out


# ------------------------------------------------------------------------------------------------ selector

def _simple(**_: Any) -> Learner:
    try:
        from .simple import SimpleBackend  # E1 (#55) behind this interface (L3)
    except ImportError as e:
        raise LearnerError("MARBLE_LEARNER=simple needs learn/simple.py (E1, #55), which isn't in this build") from e
    return SimpleBackend()


def _replay(cache_dir: str | Path | None = None, **_: Any) -> Learner:
    return ReplayLearner(cache_dir)


def _openai(client: Any = None, cache_dir: str | Path | None = None, **_: Any) -> Learner:
    inner = OpenAILearner(client=client)
    if os.environ.get("MARBLE_LEARNER_RECORD", "").lower() in ("1", "true", "yes"):
        return RecordingLearner(inner, cache_dir)  # type: ignore[return-value]
    return inner


_FACTORIES: dict[str, Callable[..., Learner]] = {"simple": _simple, "replay": _replay, "openai": _openai}


def register_learner(name: str, factory: Callable[..., Learner]) -> None:
    """Plug in another backend: ``factory(client=..., cache_dir=...)`` returns a ``Learner``."""
    _FACTORIES[name] = factory


def learner_names() -> tuple[str, ...]:
    return tuple(_FACTORIES)


def default_kind() -> str:
    if os.environ.get("OPENAI_API_KEY") and importlib.util.find_spec("openai") is not None:
        return "openai"
    return "replay"


def make_learner(kind: str | None = None, *, client: Any = None, cache_dir: str | Path | None = None) -> Learner:
    """The learner named by ``kind``, else ``MARBLE_LEARNER``, else ``default_kind()``."""
    kind = (kind or os.environ.get("MARBLE_LEARNER") or default_kind()).strip().lower()
    factory = _FACTORIES.get(kind)
    if factory is None:
        raise ValueError(f"unknown MARBLE_LEARNER '{kind}'; choose one of {', '.join(_FACTORIES)}")
    return factory(client=client, cache_dir=cache_dir)
