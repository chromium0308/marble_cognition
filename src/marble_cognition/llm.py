"""Where LLM calls go and which model they name. Every OpenAI client in the repo is built here.

- ``OPENAI_BASE_URL``  unset or blank: OpenAI directly. Set it to Leash Local (``http://127.0.0.1:4141/app/marble/v1``)
  to route every call through the gateway; requests pass through unchanged.
- ``MARBLE_LLM_MODEL``  unset or blank: each caller keeps its own model. Set it (``auto`` with Leash) to override them.
"""
from __future__ import annotations

import os
from typing import Any

OPENAI_URL = "https://api.openai.com/v1"


def model_override() -> str | None:
    return os.environ.get("MARBLE_LLM_MODEL", "").strip() or None


def openai_client(*, base_url: str | None = None, **kwargs: Any) -> Any:
    """``openai.OpenAI(**kwargs)`` pointed at ``OPENAI_BASE_URL``. ``openai`` is imported lazily (the ``llm`` extra).

    An explicit ``base_url`` (an app with its own Leash path, e.g. Lychee) wins over ``OPENAI_BASE_URL``; callers that
    don't pass one behave exactly as before.
    """
    import openai

    raw = os.environ.get("OPENAI_BASE_URL")
    if base_url is not None:
        kwargs["base_url"] = base_url.strip() or OPENAI_URL
    elif raw is not None:
        kwargs["base_url"] = raw.strip() or OPENAI_URL  # the SDK would take a blank value literally
    return openai.OpenAI(**kwargs)
