"""Lychee's LLM token ladder. Lychee is built to run connected to a model through Leash (docs/NORTH_STAR.md).

Pipeline: Notice (the local learner decides WHEN) -> Leash (picks the model per task, ``auto``) -> a light GPT model
writes the autocompletion -> a pull request -> the person merges.

Tier 0 (always): the local learner (routines.py, handoff.py). Repeated work costs 0 tokens, and it stays the brain:
what to do, when, and how much to trust it.
Tier 1: a light model through Leash, only where the learner can't know:
- ``name``     new routine -> title, question and a risky opinion (one cached call per new routine); a new branch
               -> the question to ask. Risky is merged with ``merge_risky``: the model can only turn it ON.
- ``handoff``  a chat message that doesn't parse cleanly -> issue fields, each grounded in the message (redacted).
- ``locate``   the learned element isn't exactly one match any more -> pick one of the visible candidates (role and
               name only, redacted). It must still resolve to exactly one element; same verify, Undo, origin checks.
- ``next``     Option+L and nothing learned fits -> propose one click from the page outline. Always a pull request.
Tier 2: Leash ``auto`` may pick a larger model. Lychee only passes ``MARBLE_LLM_MODEL=auto`` through.

ON by default. Connected = ``OPENAI_BASE_URL`` is a Leash gateway on this machine (any loopback host, e.g.
``http://127.0.0.1:4141/app/marble/v1``) + ``OPENAI_API_KEY`` + the ``openai`` package. Not connected: Lychee runs on
tier 0 and SAYS so ("Not connected to Leash", at startup and in the window); it never calls any other host.
- ``LYCHEE_LLM``      unset = every tier; a comma list narrows it (``name,handoff``); ``0``/``off`` = none.
- ``MARBLE_LLM_OFF=1`` kill switch (tests, emergencies): no ladder at all, the window looks as it did before.
Everything else (allow-list, redaction, cache, budget, call cap) is ``llm_assist``'s.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable
from urllib.parse import urlsplit

TIERS = ("name", "handoff", "locate", "next")
_ALL = frozenset(TIERS)
LEASH_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
LEASH_URL = "http://127.0.0.1:4141/app/marble/v1"
LEARNED = "0 tokens"
NOT_CONNECTED = "Not connected to Leash"
_ON = {"1", "on", "true", "yes"}
_OFF = {"0", "off", "false", "no", "none"}


def killed(env: Any = None) -> bool:
    env = os.environ if env is None else env
    return str(env.get("MARBLE_LLM_OFF", "")).strip().lower() in _ON


def tiers_from_env(env: Any = None) -> frozenset[str]:
    env = os.environ if env is None else env
    if killed(env):
        return frozenset()
    raw = str(env.get("LYCHEE_LLM", "")).strip().lower()
    if not raw or raw in _ON or raw == "all":
        return _ALL
    if raw in _OFF:
        return frozenset()
    return frozenset(t for t in re.split(r"[,\s]+", raw) if t in _ALL)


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


def _usd(v: float) -> str:
    sign, v = ("-", -v) if v < 0 else ("", v)
    return f"{sign}${v:.4f}" if v >= 0.00005 or v == 0 else f"{sign}${v:.6f}"


def label(usage: Any) -> str:
    """What the window says a step cost, read from the response (never made up):
    learned (nothing asked) -> "0 tokens";
    a call -> "Leash · model: gpt-5.4-mini (simple request) · 1,100 tokens · saved $0.0004", where the model is Leash's
    ``x-leash-model`` header (else ``response.model``), the reason ``x-leash-reason`` and the saving
    ``x-leash-saved-usd``; the reason and the saving appear only when Leash sent them;
    a cache hit -> "Leash · model: <model> · 0 tokens · cached"."""
    if usage is None or not getattr(usage, "tokens", 0) and not getattr(usage, "cached", False):
        return LEARNED
    model = str(getattr(usage, "model", "") or "unknown")
    if usage.cached and not usage.tokens:
        return f"Leash · model: {model} · 0 tokens · cached"
    reason = str(getattr(usage, "reason", "") or "").strip()
    saved = getattr(usage, "saved_usd", None)
    line = f"Leash · model: {model}{f' ({reason})' if reason else ''} · {usage.tokens:,} tokens"
    return line + (f" · saved {_usd(saved)}" if isinstance(saved, (int, float)) else "")


class Ladder:
    """The tier switches in front of ``llm_assist``. ``active`` (any tier on) is what makes the window show tokens.
    Each helper -> (result or None, Usage or None); None means "the learner's answer stands"."""

    def __init__(self, tiers: frozenset[str] = frozenset(), assist: Any = None, log: Callable[[str], None] = print):
        self.tiers = frozenset(tiers)
        self.log = log
        self._assist = assist
        self._refused: set[str] = set()
        self._status: tuple[bool, str] | None = None

    @property
    def active(self) -> bool:
        """Not killed: the window shows tokens and the Leash connection."""
        return bool(self.tiers)

    def status(self) -> tuple[bool, str]:
        """(connected, why not). Read once: the environment doesn't change while Lychee runs."""
        if self._status is None:
            problem = leash_problem()
            if not problem and not self.assist.enabled():
                problem = "OPENAI_API_KEY is not set, or the openai package is missing (uv run --extra llm)"
            self._status = (not problem, problem)
        return self._status

    @property
    def connected(self) -> bool:
        return self.active and self.status()[0]

    def meter(self, usage: Any) -> str | None:
        """The window's cost line: None when killed, "Not connected to Leash" when not connected, else ``label``."""
        if not self.active:
            return None
        return label(usage) if self.connected or usage is not None else NOT_CONNECTED

    @property
    def assist(self) -> Any:
        if self._assist is None:
            from .llm_assist import LLMAssist  # only once a tier is on: off, nothing LLM-side is imported

            self._assist = LLMAssist()
        return self._assist

    def allows(self, tier: str) -> bool:
        if tier not in self.tiers or killed():
            return False
        problem = self.status()[1]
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


def startup_line(ladder: Ladder) -> str:
    """What `marble` prints at start, so the connection is never silent."""
    if not ladder.active:
        return "Lychee: LLM off (MARBLE_LLM_OFF / LYCHEE_LLM). Running on what it learned locally."
    ok, why = ladder.status()
    if ok:
        model = os.environ.get("MARBLE_LLM_MODEL", "").strip() or "default"
        return (f"Lychee: connected to Leash at {os.environ.get('OPENAI_BASE_URL', '').strip()} "
                f"(model {model}; tiers {', '.join(t for t in TIERS if t in ladder.tiers)}).")
    return f"Lychee: NOT connected to Leash: {why}. Running on what it learned locally (0 tokens)."


__all__ = ["Ladder", "from_env", "tiers_from_env", "leash_problem", "label", "startup_line", "LEARNED",
           "NOT_CONNECTED", "OFF", "TIERS", "killed"]
