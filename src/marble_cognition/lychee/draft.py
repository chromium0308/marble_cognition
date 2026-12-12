"""Lychee's one LLM step: draft the Jira summary and description (the "Steps to reproduce" box) from the Slack bug message.

Opt-in and offline by default. ``--llm-draft`` or ``LYCHEE_LLM=1`` calls the model (through Leash Local, app path
``/app/lychee``) and records the answer; ``LYCHEE_LLM=replay`` serves the recorded answers with no key and no network.
Anything else, no key, an error or a timeout: ``Drafter.draft`` returns ``None`` and Lychee files the deterministic
fields exactly as before. The draft is only ever a proposal: it shows in the preview and nothing is written until the
person confirms. Labels, component and priority stay with the learned recipe.

The Leash readout (tokens, cost, baseline, saved) is copied from Leash's own ``GET /api/stats`` after the call. Fields
Leash does not report are left out; nothing is computed or estimated here.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable
from urllib import request as urlrequest
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from .. import llm

DEFAULT_BASE_URL = "http://127.0.0.1:4141/app/lychee/v1"
DEFAULT_MODEL = "auto"  # Leash routes it; no temperature is sent (gpt-5.x rejects temperature=0)
CACHE_DIR = Path(__file__).resolve().parents[3] / "data" / "lychee_llm_cache"
TIMEOUT_S = 8.0
APP = "lychee"
MAX_SUMMARY, MAX_DESCRIPTION = 100, 1200

SYSTEM = (
    "You file Jira bug tickets from a Slack bug report. Write a SUMMARY (one line, at most 90 characters, no trailing "
    "period) and a DESCRIPTION (plain text; numbered steps to reproduce if the message gives them, then one line on what "
    "happens versus what was expected). Use only facts in the message; do not invent versions, browsers or causes. "
    "Do not mention labels, priority or components."
)


class WireDraft(BaseModel):
    summary: str = Field(description="One-line Jira summary, at most 90 characters")
    description: str = Field(description="Plain-text description with steps to reproduce when given")


def mode_from(env: dict[str, str] | None = None, flag: bool = False) -> str:
    """off | live | replay. ``--llm-draft`` means live; ``LYCHEE_LLM`` = 1/true/on/live (live) or replay."""
    v = ((env if env is not None else os.environ).get("LYCHEE_LLM", "") or "").strip().lower()
    if v == "replay":
        return "replay"
    if flag or v in ("1", "true", "on", "yes", "live", "record"):
        return "live"
    return "off"


def user_message(text: str) -> str:
    return f"Slack message:\n{text.strip()}"


REPLAY_MODELS: tuple[str, ...] = ("auto", "gpt-4.1-mini", "gpt-4.1")


def cache_key(model: str, text: str) -> str:
    """Hash of the model plus the whole prompt (system + user message)."""
    return hashlib.sha256(f"{model}\n{SYSTEM}\n{user_message(text)}".encode()).hexdigest()[:32]


# --- Leash readout --------------------------------------------------------------------------------------------------
_ALIASES = {
    "tokens": ("tokens", "totalTokens", "total_tokens"),
    "input": ("input", "inputTokens", "input_tokens"),
    "output": ("output", "outputTokens", "output_tokens"),
    "cost": ("cost", "costUsd", "cost_usd"),
    "baseline": ("baseline", "baselineUsd", "baseline_usd"),
    "saved": ("saved", "savedUsd", "saved_usd"),
}
_NUMERIC = tuple(_ALIASES)


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def pick_fields(entry: dict[str, Any]) -> dict[str, Any]:
    """The numbers Leash reported on one stats entry, under our names. Absent stays absent."""
    out: dict[str, Any] = {}
    for name, keys in _ALIASES.items():
        for k in keys:
            if _num(entry.get(k)):
                out[name] = entry[k]
                break
    if isinstance(entry.get("model"), str) and entry["model"]:
        out["model"] = entry["model"]
    return out


def _is_app(entry: Any) -> bool:
    return isinstance(entry, dict) and APP in (entry.get("app"), entry.get("name"), entry.get("id"), entry.get("slug"))


def leash_readout(before: dict | None, after: dict | None) -> dict[str, Any]:
    """Leash's own record of the call: the newest ``lychee`` log entry that was not in ``before``. {} when none."""
    if not isinstance(after, dict):
        return {}
    seen = {str(e.get("id")) for e in (before or {}).get("log", []) if isinstance(e, dict)}
    fresh = [e for e in after.get("log", []) if _is_app(e) and str(e.get("id")) not in seen]
    if not fresh:
        return {}
    newest = max(fresh, key=lambda e: (e.get("ts") if _num(e.get("ts")) else 0, str(e.get("id"))))
    out = pick_fields(newest)
    out["leash_entry"] = str(newest.get("id"))
    apps = after.get("apps")
    mine = next((a for a in (apps if isinstance(apps, list) else []) if _is_app(a)), None)
    if mine:
        out["app_totals"] = {k: v for k, v in pick_fields(mine).items() if k != "model"}
    return out


def _money(v: float | int) -> str:
    return f"${v:.4f}" if abs(v) < 1 else f"${v:.2f}"


def readout_line(leash: dict[str, Any], *, recorded: bool) -> str:
    """"Drafted via Leash · 412 tokens · $0.0003 · saved $0.0002 (Leash)". Only fields Leash reported appear."""
    parts = ["Drafted via Leash" if leash else "Drafted by AI"]
    if "tokens" in leash:
        parts.append(f"{leash['tokens']:,} tokens")
    elif "input" in leash or "output" in leash:
        both = " · ".join(f"{n} {leash[k]:,}" for k, n in (("input", "in"), ("output", "out")) if k in leash)
        parts.append(f"{both} tokens")
    if "cost" in leash:
        parts.append(_money(leash["cost"]))
    if "baseline" in leash:
        parts.append(f"baseline {_money(leash['baseline'])}")
    if "saved" in leash:
        parts.append(f"saved {_money(leash['saved'])}")
    line = " · ".join(parts)
    if any(k in leash for k in _NUMERIC):
        line += " (Leash)"
    return line + (" · recorded" if recorded else "")


# --- the drafter ----------------------------------------------------------------------------------------------------
class Draft(dict):
    """{summary, description, model, usage, leash, source: live | replay}."""


def stats_url(base_url: str) -> str:
    override = os.environ.get("LYCHEE_LEASH_STATS_URL", "").strip()
    if override:
        return override
    u = urlsplit(base_url)
    return f"{u.scheme}://{u.netloc}/api/stats"


def fetch_stats(base_url: str, api_key: str, timeout: float = 3.0) -> dict | None:
    """Leash Local's ``GET /api/stats`` (Bearer auth). None if it cannot be read."""
    try:
        req = urlrequest.Request(stats_url(base_url), headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
        with urlrequest.urlopen(req, timeout=timeout) as r:  # noqa: S310 (a gateway URL from the environment)
            data = json.loads(r.read().decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


class Drafter:
    def __init__(self, mode: str = "off", *, client: Any = None, stats: Callable[[], dict | None] | None = None,
                 cache_dir: Path | str | None = None, model: str | None = None, base_url: str | None = None,
                 timeout: float = TIMEOUT_S, log: Callable[[str], None] = lambda _t: None):
        self.mode = mode
        self.base_url = base_url or os.environ.get("LYCHEE_LLM_BASE_URL", "").strip() or DEFAULT_BASE_URL
        self.model = model or os.environ.get("LYCHEE_LLM_MODEL", "").strip() or DEFAULT_MODEL
        self.cache_dir = Path(cache_dir or os.environ.get("LYCHEE_LLM_CACHE", "") or CACHE_DIR)
        self.timeout, self.log = timeout, log
        self._client = client
        self._stats = stats
        self.calls = 0  # live model calls made

    @classmethod
    def from_env(cls, flag: bool = False, **kw: Any) -> "Drafter | None":
        m = mode_from(flag=flag)
        return cls(m, **kw) if m != "off" else None

    @property
    def enabled(self) -> bool:
        return self.mode in ("live", "replay")

    # cache
    def path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    @staticmethod
    def _valid(d: Any) -> bool:
        return (isinstance(d, dict) and isinstance(d.get("summary"), str) and bool(d["summary"].strip())
                and isinstance(d.get("description"), str) and bool(d["description"].strip()))

    def _read(self, key: str) -> Draft | None:
        try:
            d = json.loads(self.path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return Draft(d) if self._valid(d) else None

    def _write(self, key: str, d: Draft) -> None:
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.path(key).with_suffix(".tmp")
            tmp.write_text(json.dumps({**d, "key": key}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(self.path(key))
        except OSError as e:
            self.log(f"[llm] could not write the cache: {e}")

    # live
    def _stats_now(self) -> dict | None:
        if self._stats is not None:
            return self._stats()
        return fetch_stats(self.base_url, os.environ.get("OPENAI_API_KEY", ""))

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = llm.openai_client(base_url=self.base_url, timeout=self.timeout)
        return self._client

    def _live(self, text: str) -> Draft | None:
        if self._client is None and not os.environ.get("OPENAI_API_KEY", "").strip():
            self.log("[llm] no key set: using the deterministic fields")
            return None
        before = self._stats_now()
        self.calls += 1
        resp = self._get_client().responses.parse(
            model=self.model, text_format=WireDraft,
            input=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_message(text)}])
        wire = getattr(resp, "output_parsed", None)
        if wire is None:
            raise ValueError("the model returned no parsed draft (refusal or empty output)")
        summary = " ".join(str(wire.summary).split())[:MAX_SUMMARY].rstrip(" .")
        description = str(wire.description).strip()[:MAX_DESCRIPTION]
        if not summary or not description:
            raise ValueError("the draft is empty")
        u = getattr(resp, "usage", None)
        usage = {k: getattr(u, k) for k in ("input_tokens", "output_tokens", "total_tokens") if isinstance(getattr(u, k, None), int)}
        leash = leash_readout(before, self._stats_now())
        return Draft(summary=summary, description=description, model=self.model, usage=usage, leash=leash,
                     source="live", recorded_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    def draft(self, text: str) -> Draft | None:
        """A draft for this message, or None (off, miss, no key, error, timeout): the caller then keeps its own fields."""
        if not self.enabled or not str(text or "").strip():
            return None
        key = cache_key(self.model, text)
        if self.mode == "replay":
            # the recorded run may have used another model than this drafter's (e.g. auto was refused by Leash and
            # the recording fell back to gpt-4.1-mini): try this model first, then the models we record with
            d = None
            for m in dict.fromkeys((self.model, *REPLAY_MODELS)):
                d = self._read(cache_key(m, text))
                if d is not None:
                    break
            if d is None:
                self.log("[llm] replay: no recorded draft for this message; using the deterministic fields")
                return None
            return Draft({**d, "source": "replay"})
        try:
            d = self._live(text)
        except Exception as e:  # a timeout, a refusal, a bad key: never block the ticket
            first = (str(e).splitlines() or [""])[0][:100]
            self.log(f"[llm] draft failed ({type(e).__name__}: {first}); using the deterministic fields")
            return None
        if d is not None:
            self._write(key, d)
        return d

    def line(self, d: Draft) -> str:
        return readout_line(d.get("leash") or {}, recorded=d.get("source") == "replay")
