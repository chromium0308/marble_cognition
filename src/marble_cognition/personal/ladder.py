"""Lychee's LLM token ladder: when, if ever, a model is asked. Off unless the owner turns it on.

Tier 0 (always): the local learner (routines.py, handoff.py). Repeated work costs 0 tokens, and it stays the brain:
what to do, when, and how much to trust it.
Tier 1 (opt-in): a small model through Leash, only where the learner can't know:
- ``name``     new routine -> title, question and a risky opinion (one call per new routine, cached); a new branch
               -> the question to ask. Risky is merged with ``merge_risky``: the model can only turn it ON.
- ``locate``   the learned element isn't exactly one match any more -> pick one of the visible candidates (role and
               name only, redacted). It must still resolve to exactly one element; same verify, Undo, origin checks.
- ``next``     Option+L and nothing learned fits -> propose one click from the page outline. Always an Offer.
- ``handoff``  a chat message that doesn't parse cleanly -> issue fields. Message text leaves the machine here, so it
               has its OWN flag, ``LYCHEE_LLM_HANDOFF=1``, separate from ``LYCHEE_LLM``.
Tier 2: Leash ``auto`` may pick a larger model. Lychee only passes ``MARBLE_LLM_MODEL=auto`` through.

Flags (all off by default; off = the app behaves exactly as before, and no window state carries ``tokens``):
- ``LYCHEE_LLM``          ``1``/``on`` = ``name``; ``all`` = ``name,locate,next``; or a comma list of those.
- ``LYCHEE_LLM_HANDOFF``  ``1`` = the ``handoff`` tier.
- ``MARBLE_LLM_OFF=1``    beats everything.

Leash only: with any tier on, a call is made only when ``OPENAI_BASE_URL`` is a Leash gateway on this machine
(``http://127.0.0.1:4141/app/marble/v1``; any loopback host). Otherwise nothing is called and the reason is logged once.
Everything else (allow-list, redaction, cache, budget, call cap) is ``llm_assist``'s.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable
from urllib.parse import urlsplit

TIERS = ("name", "locate", "next", "handoff")
_ALL = frozenset({"name", "locate", "next"})  # "all" never includes handoff: message text needs its own yes
LEASH_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
LEASH_URL = "http://127.0.0.1:4141/app/marble/v1"
LEARNED = "0 tokens"
CACHED = "0 tokens · cached"
_ON = {"1", "on", "true", "yes"}


def tiers_from_env(env: Any = None) -> frozenset[str]:
    env = os.environ if env is None else env
    raw = str(env.get("LYCHEE_LLM", "")).strip().lower()
    tiers: set[str] = set()
    if raw in _ON:
        tiers.add("name")
    elif raw == "all":
        tiers |= _ALL
    elif raw:
        tiers |= {t for t in re.split(r"[,\s]+", raw) if t in _ALL}
    if str(env.get("LYCHEE_LLM_HANDOFF", "")).strip().lower() in _ON:
        tiers.add("handoff")
    if str(env.get("MARBLE_LLM_OFF", "")).strip().lower() in _ON:
        return frozenset()
    return frozenset(tiers)


def leash_problem(env: Any = None) -> str:
    """'' when ``OPENAI_BASE_URL`` is a Leash gateway on this machine, else why Lychee won't call."""
    env = os.environ if env is None else env
    raw = str(env.get("OPENAI_BASE_URL", "")).strip()
    if not raw:
        return f"OPENAI_BASE_URL is not set (Lychee only calls a model through Leash, e.g. {LEASH_URL})"
    u = urlsplit(raw)
    if u.scheme not in ("http", "https") or (u.hostname or "") not in LEASH_HOSTS:
        return (f"OPENAI_BASE_URL points at {u.hostname or raw!r}, not a Leash gateway on this machine "
                f"(e.g. {LEASH_URL})")
    return ""


def label(usage: Any) -> str:
    """What the window says a step cost. ``usage`` None: nothing was asked (learned) -> "0 tokens"."""
    if usage is None or not getattr(usage, "tokens", 0) and not getattr(usage, "cached", False):
        return LEARNED
    if usage.cached and not usage.tokens:
        return CACHED
    model = str(getattr(usage, "model", "") or "small model")
    return f"~{usage.tokens:,} tokens · {model} via Leash"


class Ladder:
    """The tier switches in front of ``llm_assist``. ``active`` (any tier on) is what makes the window show tokens.
    Each helper -> (result or None, Usage or None); None means "the learner's answer stands"."""

    def __init__(self, tiers: frozenset[str] = frozenset(), assist: Any = None, log: Callable[[str], None] = print):
        self.tiers = frozenset(tiers)
        self.log = log
        self._assist = assist
        self._refused: set[str] = set()

    @property
    def active(self) -> bool:
        return bool(self.tiers)

    @property
    def assist(self) -> Any:
        if self._assist is None:
            from .llm_assist import LLMAssist  # only once a tier is on: off, nothing LLM-side is imported

            self._assist = LLMAssist()
        return self._assist

    def allows(self, tier: str) -> bool:
        if tier not in self.tiers:
            return False
        if str(os.environ.get("MARBLE_LLM_OFF", "")).strip().lower() in _ON:
            return False
        problem = leash_problem()
        if problem:
            if problem not in self._refused:
                self._refused.add(problem)
                self.log(f"[llm] Lychee's LLM ladder is on, but {problem}. Not calling any model.")
            return False
        return True

    def _ask(self, tier: str, helper: str, *args: Any) -> tuple[Any, Any]:
        if not self.allows(tier):
            return None, None
        try:
            return getattr(self.assist, helper)(*args)
        except Exception as e:  # noqa: BLE001 - the ladder must never break the learner's path
            self.log(f"[llm] {helper}: {type(e).__name__}: {e}")
            return None, None

    # tier 1a
    def describe(self, routine: Any) -> tuple[Any, Any]:
        return self._ask("name", "describe_routine", routine)

    def explain(self, branch: Any) -> tuple[Any, Any]:
        """A learner Branch -> the question to ask (sends its trigger and endings, never whole episodes)."""
        return self._ask("name", "explain_branch", branch.trigger, branch.options)

    # tier 1b
    def extract(self, text: str) -> tuple[Any, Any]:
        return self._ask("handoff", "extract_message", text)

    # tier 1c
    def pick(self, target: Any, candidates: list) -> tuple[Any, Any]:
        return self._ask("locate", "pick_candidate", target, candidates)

    # tier 1d
    def next_step(self, outline: list, recent: list) -> tuple[Any, Any]:
        return self._ask("next", "next_step", outline, recent)


OFF = Ladder()


def from_env(log: Callable[[str], None] = print) -> Ladder:
    tiers = tiers_from_env()
    return Ladder(tiers, log=log) if tiers else OFF


__all__ = ["Ladder", "from_env", "tiers_from_env", "leash_problem", "label", "LEARNED", "CACHED", "OFF", "TIERS"]
