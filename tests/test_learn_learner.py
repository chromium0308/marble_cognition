"""Learner (brief 5.4), replay cache (5.9) and the MARBLE_LEARNER selector. Fake client only: no OpenAI call, no network.
G-learn-6 (offline replay) is the last section."""
import json
import socket
import sys
import types

import pytest
from learn_fakes import NO_WHY, SWITCH_RULE, WITH_WHY_ALT, WITH_WHY_BEST, FakeOpenAI
from make_fake_learner_cache import seed

from marble_cognition.learn import learner as L
from marble_cognition.learn import verify as V
from marble_cognition.learn.demos import purchase_demos
from marble_cognition.models import PURCHASE

DEMOS = purchase_demos()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("MARBLE_LEARNER", "MARBLE_LEARNER_CACHE", "MARBLE_LEARNER_RECORD", "OPENAI_LEARNER_MODEL", "OPENAI_MODEL",
              "OPENAI_API_KEY", "MARBLE_LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)


# ------------------------------------------------------------------------------------------------ OpenAILearner

def test_openai_learner_uses_structured_outputs_at_temperature_zero():
    client = FakeOpenAI([WITH_WHY_BEST, WITH_WHY_ALT])
    out = L.OpenAILearner(client=client).learn(DEMOS, PURCHASE)
    assert out == [WITH_WHY_BEST, WITH_WHY_ALT]
    (call,) = client.calls
    assert call["temperature"] == 0 and call["text_format"] is L.WireCandidates
    assert [m["role"] for m in call["input"]] == ["system", "user"]


def test_model_comes_from_the_env_var_then_openai_model_then_a_default(monkeypatch):
    def model():
        client = FakeOpenAI([WITH_WHY_BEST])
        L.OpenAILearner(client=client).learn(DEMOS, PURCHASE)
        return client.calls[0]["model"]

    assert model() == L.DEFAULT_MODEL
    monkeypatch.setenv("OPENAI_MODEL", "decider-model")
    assert model() == "decider-model"
    monkeypatch.setenv("OPENAI_LEARNER_MODEL", "learner-model")
    assert model() == "learner-model"
    client = FakeOpenAI([WITH_WHY_BEST])
    L.OpenAILearner(client=client, model="explicit").learn(DEMOS, PURCHASE)
    assert client.calls[0]["model"] == "explicit"


def test_at_most_three_distinct_candidates():
    variants = [WITH_WHY_BEST.model_copy(update={"rules": WITH_WHY_BEST.rules[:i]}) for i in (3, 2, 1)]
    five = [WITH_WHY_BEST, WITH_WHY_BEST, *variants, WITH_WHY_ALT, NO_WHY]
    out = L.OpenAILearner(client=FakeOpenAI(five)).learn(DEMOS, PURCHASE)
    assert len(out) == 3 == L.MAX_CANDIDATES
    assert out[0] == WITH_WHY_BEST and out[1] != out[0] and len({L.dumps(r) for r in out}) == 3  # duplicates dropped


def test_version_follows_the_current_rule_set_and_workflow_id_is_the_tasks():
    client = FakeOpenAI(lambda kw: [WITH_WHY_BEST.model_copy(update={"workflow_id": "whatever", "version": 9})])
    out = L.OpenAILearner(client=client).learn(DEMOS, PURCHASE, current=WITH_WHY_BEST.model_copy(update={"version": 4}))
    assert out[0].version == 5 and out[0].workflow_id == PURCHASE
    assert L.OpenAILearner(client=FakeOpenAI([WITH_WHY_BEST])).learn(DEMOS, PURCHASE)[0].version == 1


def test_a_malformed_candidate_is_dropped_and_all_malformed_is_an_error():
    dup_ids = L.to_wire(WITH_WHY_BEST).model_copy(update={"rules": L.to_wire(WITH_WHY_BEST).rules * 2})
    client = FakeOpenAI(lambda kw: None)
    client.responses.parse = lambda **kw: types.SimpleNamespace(output_parsed=L.WireCandidates(
        candidates=[dup_ids, L.to_wire(WITH_WHY_BEST)]))
    assert L.OpenAILearner(client=client).learn(DEMOS, PURCHASE) == [WITH_WHY_BEST]
    client.responses.parse = lambda **kw: types.SimpleNamespace(output_parsed=L.WireCandidates(candidates=[dup_ids]))
    with pytest.raises(L.LearnerError):
        L.OpenAILearner(client=client).learn(DEMOS, PURCHASE)
    client.responses.parse = lambda **kw: types.SimpleNamespace(output_parsed=None)
    with pytest.raises(L.LearnerError, match="no parsed"):
        L.OpenAILearner(client=client).learn(DEMOS, PURCHASE)


def test_wire_format_round_trips_and_is_strict_output_friendly():
    for rs in (WITH_WHY_BEST, WITH_WHY_ALT, NO_WHY, SWITCH_RULE):
        assert L.to_ruleset(L.to_wire(rs), rs.workflow_id, rs.version) == rs

    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                yield node
            for v in node.values():
                yield from objects(v)
        elif isinstance(node, list):
            for v in node:
                yield from objects(v)

    schema = L.WireCandidates.model_json_schema()
    assert all(o.get("additionalProperties") is False for o in objects(schema)), \
        "every object must be closed: OpenAI strict mode rejects free-form dicts (RuleAction.params)"


def test_an_injected_client_is_used_as_is():
    learner = L.OpenAILearner(client=FakeOpenAI([WITH_WHY_BEST]))
    learner.learn(DEMOS, PURCHASE)
    assert isinstance(learner._client, FakeOpenAI)


# ------------------------------------------------------------------------------------------------ prompt

def test_prompt_carries_the_demos_features_actions_and_the_why():
    p = L.build_prompt(DEMOS, PURCHASE)
    u = json.loads(p.user)
    assert [d["id"] for d in u["demonstrations"]] == ["P-101", "P-102", "P-103", "P-104"]
    d102 = u["demonstrations"][1]
    assert d102["chosen_action"] == {"kind": "route", "params": {"queue": "Vendor review"}}
    assert d102["why"].startswith("The preferred vendor is inactive")
    assert d102["features"]["preferred_status"] == "inactive" and d102["features"]["has_active_alternate"] is True
    assert {f["name"] for f in u["features"]} >= {"over_budget", "preferred_status", "has_active_alternate"}
    assert u["allowed_actions"] == {"route": {"queue": ["Purchasing", "Vendor review", "Budget review"]}}
    assert u["workflow"]["id"] == PURCHASE and u["current_rule_set"] is None
    assert "at most 3" in p.system or "up to 3" in p.system


def test_prompt_hash_is_stable_sensitive_and_model_independent(monkeypatch):
    a = L.build_prompt(DEMOS, PURCHASE).hash
    assert a == L.build_prompt(purchase_demos(), PURCHASE).hash
    assert a != L.build_prompt(purchase_demos(with_why=False), PURCHASE).hash
    assert a != L.build_prompt(DEMOS, PURCHASE, current=WITH_WHY_BEST).hash
    assert a != L.build_prompt(DEMOS[:3], PURCHASE).hash
    monkeypatch.setenv("OPENAI_LEARNER_MODEL", "other")
    assert a == L.build_prompt(DEMOS, PURCHASE).hash


# ------------------------------------------------------------------------------------------------ replay cache

def test_replay_hits_for_the_same_prompt_and_misses_for_any_other(tmp_path):
    rec = L.RecordingLearner(L.OpenAILearner(client=FakeOpenAI([WITH_WHY_BEST, WITH_WHY_ALT]), model="m"), tmp_path)
    live = rec.learn(DEMOS, PURCHASE)
    (f,) = tmp_path.glob("*.json")
    doc = json.loads(f.read_text())
    assert doc["prompt_hash"] == L.build_prompt(DEMOS, PURCHASE).hash == f.stem and doc["model"] == "m"
    replay = L.ReplayLearner(tmp_path)
    assert replay.learn(DEMOS, PURCHASE) == live
    with pytest.raises(L.ReplayMiss):
        replay.learn(DEMOS[:2], PURCHASE)
    with pytest.raises(L.ReplayMiss):
        replay.learn(DEMOS, PURCHASE, current=WITH_WHY_BEST)
    assert issubclass(L.ReplayMiss, L.LearnerError)


def test_replay_never_calls_a_client(tmp_path):
    client = FakeOpenAI([WITH_WHY_BEST])
    L.RecordingLearner(L.OpenAILearner(client=client), tmp_path).learn(DEMOS, PURCHASE)
    n = len(client.calls)
    L.ReplayLearner(tmp_path).learn(DEMOS, PURCHASE)
    assert len(client.calls) == n


# ------------------------------------------------------------------------------------------------ the seeded cache

def test_committed_seed_entries_are_fake_client_outputs_and_match_the_current_prompt(tmp_path):
    for with_why in (True, False):
        path = L.DEFAULT_CACHE / f"{L.build_prompt(purchase_demos(with_why=with_why), PURCHASE).hash}.json"
        assert path.is_file(), "prompt changed? re-run: uv run python tests/make_fake_learner_cache.py"
        doc = json.loads(path.read_text())
        assert doc["origin"] == "fake-client" and doc["model"] == "fake-client" and "FAKE-CLIENT" in doc["note"]
    # live recordings (D3, scripts/live_learn.py) sit next to the fake seeds; everything else must be regenerable
    live = {p.name for p in L.DEFAULT_CACHE.glob("*.json") if json.loads(p.read_text()).get("origin") == "recorded-openai"}
    assert sorted(p.name for p in L.DEFAULT_CACHE.glob("*.json") if p.name not in live) == \
        sorted(p.name for p in seed(tmp_path)), "the seed directory has files nothing regenerates"
    for p in tmp_path.glob("*.json"):
        assert p.read_text() == (L.DEFAULT_CACHE / p.name).read_text(), "seed is stale: re-run make_fake_learner_cache.py"


# ------------------------------------------------------------------------------------------------ selector

def test_selector_default_is_replay_without_a_key(monkeypatch):
    assert L.default_kind() == "replay" and isinstance(L.make_learner(), L.ReplayLearner)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.setattr(L.importlib.util, "find_spec", lambda name: object())  # pretend importable; never called
    assert L.default_kind() == "openai"


def test_selector_reads_marble_learner(monkeypatch, tmp_path):
    monkeypatch.setenv("MARBLE_LEARNER", "replay")
    monkeypatch.setenv("MARBLE_LEARNER_CACHE", str(tmp_path))
    r = L.make_learner()
    assert isinstance(r, L.ReplayLearner) and r.cache.dir == tmp_path
    monkeypatch.setenv("MARBLE_LEARNER", "OpenAI")
    client = FakeOpenAI([WITH_WHY_BEST])
    o = L.make_learner(client=client)
    assert isinstance(o, L.OpenAILearner) and o.learn(DEMOS, PURCHASE) and client.calls
    monkeypatch.setenv("MARBLE_LEARNER_RECORD", "1")
    rec = L.make_learner(client=client, cache_dir=tmp_path)
    assert isinstance(rec, L.RecordingLearner)
    rec.learn(DEMOS, PURCHASE)
    assert len(list(tmp_path.glob("*.json"))) == 1
    with pytest.raises(ValueError, match="unknown MARBLE_LEARNER"):
        L.make_learner("nope")


def test_simple_plugs_in_behind_the_same_interface(monkeypatch):
    class SimpleLearner:
        name = "simple"

        def learn(self, demos, workflow_id, current=None):
            return [WITH_WHY_BEST]

    fake = types.ModuleType("marble_cognition.learn.simple")
    fake.SimpleBackend = SimpleLearner
    monkeypatch.setitem(sys.modules, "marble_cognition.learn.simple", fake)
    monkeypatch.setenv("MARBLE_LEARNER", "simple")
    out = V.learn_and_verify(L.make_learner(), DEMOS, PURCHASE)
    assert out.learned and out.ruleset == WITH_WHY_BEST


def test_simple_missing_is_a_learner_error_not_a_crash(monkeypatch):
    monkeypatch.setitem(sys.modules, "marble_cognition.learn.simple", None)  # import raises ImportError
    with pytest.raises(L.LearnerError, match="E1"):
        L.make_learner("simple")


def test_register_learner_adds_a_backend():
    class Mine:
        name = "mine"

        def learn(self, demos, workflow_id, current=None):
            return [NO_WHY]

    L.register_learner("mine", lambda **_: Mine())
    try:
        assert L.make_learner("mine").name == "mine" and "mine" in L.learner_names()
    finally:
        L._FACTORIES.pop("mine")


# ------------------------------------------------------------------------------------------------ G-learn-6

def test_g_learn_6_replay_runs_the_learn_and_verify_loop_with_the_network_off(monkeypatch):
    """The whole learn -> verify path from the seeded cache, with every socket call forbidden."""
    def no_network(*a, **k):
        raise AssertionError("network used while MARBLE_LEARNER=replay")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    monkeypatch.setenv("MARBLE_LEARNER", "replay")
    for with_why in (True, False):
        out = V.learn_and_verify(L.make_learner(), purchase_demos(with_why=with_why), PURCHASE)
        assert out.learned and out.error is None and out.ruleset is not None
        assert V.score(out.ruleset, [(d.facts, d.action) for d in purchase_demos()]).right == 4


def test_g_learn_6_a_cache_miss_degrades_to_ask_and_keeps_the_last_good_rules(monkeypatch, tmp_path):
    monkeypatch.setenv("MARBLE_LEARNER", "replay")
    monkeypatch.setenv("MARBLE_LEARNER_CACHE", str(tmp_path))  # empty cache
    out = V.learn_and_verify(L.make_learner(), DEMOS, PURCHASE, current=WITH_WHY_BEST)
    assert not out.learned and out.ruleset == WITH_WHY_BEST and out.question and "ReplayMiss" in out.error


def test_seeded_replay_with_why_offers_the_ambiguity_the_fake_model_wrote(monkeypatch):
    monkeypatch.setenv("MARBLE_LEARNER", "replay")
    f = V.CaseFacts(PURCHASE, "X-9", {"id": "X-9", "total": 100, "budget": 500, "preferred": "Acme",
                                      "vendors": [{"name": "Acme", "status": "Inactive"}]}, "2026-12-07")
    out = V.learn_and_verify(L.make_learner(), DEMOS, PURCHASE, current_facts=f)
    assert out.learned and out.question and "preferred_status is inactive" in out.question


def test_teach_replay_falls_back_to_simple_on_a_miss_and_says_so(tmp_path, capsys):
    demos = purchase_demos(with_why=True)
    strict, soft = L.ReplayLearner(tmp_path), L.ReplayWithSimpleFallback(tmp_path)
    with pytest.raises(L.ReplayMiss):
        strict.learn(demos, PURCHASE)
    out = soft.learn(demos, PURCHASE)
    assert out and soft.fell_back
    assert "replay miss" in capsys.readouterr().err
