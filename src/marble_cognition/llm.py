"""Where LLM calls go and which model they name. Every OpenAI client in the repo is built here.

- ``OPENAI_BASE_URL``  unset or blank: OpenAI directly. Set it to Leash Local (``http://127.0.0.1:4141/app/marble/v1``)
  to send every call through the gateway. Leash routes only Chat Completions whose model is empty or missing,
  ``auto``, ``leash``, ``leash-auto``, ``gpt-5.4`` or ``gpt-5.4-20*`` (``routable()`` in Leash's ``local/server.mjs``);
  every other model and endpoint (Responses API included) passes through to OpenAI unchanged.
- ``MARBLE_LLM_MODEL``  unset or blank: each caller keeps its own model. Set it (``auto`` with Leash) to override them.
"""
from __future__ import annotations

import os
from typing import Any

OPENAI_URL = "https://api.openai.com/v1"


def model_override() -> str | None:
    return os.environ.get("MARBLE_LLM_MODEL", "").strip() or None


def openai_client(**kwargs: Any) -> Any:
    """``openai.OpenAI(**kwargs)`` pointed at ``OPENAI_BASE_URL``. ``openai`` is imported lazily (the ``llm`` extra)."""
    import openai

    raw = os.environ.get("OPENAI_BASE_URL")
    if raw is not None:
        kwargs["base_url"] = raw.strip() or OPENAI_URL  # the SDK would take a blank value literally
    return openai.OpenAI(**kwargs)
