"""Shared test setup. Lychee's LLM ladder is ON by default in the product (docs/NORTH_STAR.md); tests run with the
kill switch MARBLE_LLM_OFF=1 so nothing ever reaches for a model or a network. Ladder tests opt back in explicitly
(tests/test_personal_llm_ladder.py) with fake clients only."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _llm_kill_switch(monkeypatch):
    monkeypatch.setenv("MARBLE_LLM_OFF", "1")
