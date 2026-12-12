"""SHA-5: one place decides where LLM calls go (Leash or OpenAI) and which model. Fakes only: no network, no spend."""
import sys
import types

import pytest

from marble_cognition import llm
from marble_cognition.decider import LLMDecider
from marble_cognition.learn.learner import DEFAULT_MODEL, OpenAILearner

LEASH = "http://127.0.0.1:4141/app/marble/v1"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("OPENAI_BASE_URL", "MARBLE_LLM_MODEL", "OPENAI_MODEL", "OPENAI_LEARNER_MODEL"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def built(monkeypatch):
    """Stand in for the ``openai`` package and keep the kwargs each client was built with."""
    calls = []
    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=lambda **kw: calls.append(kw) or kw))
    return calls


def clients():
    LLMDecider(timeout=3)._get_client()
    OpenAILearner(timeout=4)._get_client()


def test_unset_base_url_goes_to_openai(built):
    clients()
    assert built == [{"timeout": 3}, {"timeout": 4}]


def test_base_url_routes_every_client(built, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", LEASH)
    clients()
    assert [c["base_url"] for c in built] == [LEASH, LEASH]


def test_blank_base_url_means_openai(built, monkeypatch):
    # An empty line copied from .env.example must not reach the SDK as base_url "".
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    clients()
    assert [c["base_url"] for c in built] == [llm.OPENAI_URL] * 2


def test_models_unchanged_by_default(monkeypatch):
    monkeypatch.setenv("MARBLE_LLM_MODEL", "")
    assert LLMDecider().model == "gpt-4.1-mini"
    assert OpenAILearner().model == DEFAULT_MODEL
    monkeypatch.setenv("OPENAI_MODEL", "role-model")
    assert LLMDecider().model == OpenAILearner().model == "role-model"


def test_marble_llm_model_overrides_env_defaults_but_not_explicit(monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "role-model")
    monkeypatch.setenv("OPENAI_LEARNER_MODEL", "learner-model")
    monkeypatch.setenv("MARBLE_LLM_MODEL", "auto")
    assert LLMDecider().model == OpenAILearner().model == "auto"
    assert LLMDecider(model="x").model == OpenAILearner(model="x").model == "x"
