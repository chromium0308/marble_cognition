"""learn/text.py: classifier first, LLM fallback below 0.7, UNKNOWN when unsure / disagreeing / offline. Never guess."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from marble_cognition.learn.text import (LABELS, UNKNOWN, ExtractedLabels, LLMExtractor, ReplyClassifier,
                                         reply_hash)


class StubHead:
    """A classifier head with fixed probabilities."""

    def __init__(self, dist: dict[str, float]):
        self.classes_ = list(dist)
        self._p = list(dist.values())

    def predict_proba(self, X):
        return [self._p for _ in X]


def bundle(**overrides):
    dists = {
        "reply_issue": {"none": 0.9, "dispute": 0.1},
        "promise": {"dated": 0.95, "vague": 0.05},
        "promise_hedged": {"false": 0.8, "true": 0.2},
        "promise_conditional": {"false": 0.85, "true": 0.15},
    }
    dists.update(overrides)
    return {"version": 1, "heads": {k: StubHead(v) for k, v in dists.items()}}


class FakeCompletions:
    def __init__(self, labels: dict[str, str] | None = None, fail: bool = False):
        self.labels = labels or {}
        self.fail = fail
        self.calls = 0

    def parse(self, *, model, messages, response_format):
        self.calls += 1
        if self.fail:
            raise ConnectionError("network down")
        assert response_format is ExtractedLabels
        base = {"reply_issue": "unknown", "promise": "unknown", "promise_hedged": "unknown",
                "promise_conditional": "unknown", **self.labels}
        parsed = ExtractedLabels(**base)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))])


def extractor(tmp_path, **kw):
    comp = FakeCompletions(**kw)
    ex = LLMExtractor(client=SimpleNamespace(chat=SimpleNamespace(completions=comp)), model="fake-model",
                      cache_dir=tmp_path / "cache")
    return ex, comp


REPLY = "We will pay this Friday, 11 December."


def test_confident_classifier_never_calls_llm(tmp_path):
    ex, comp = extractor(tmp_path)
    r = ReplyClassifier(bundle(), ex).read(REPLY)
    assert r.value("promise") == "dated" and r.value("reply_issue") == "none"
    assert r.value("promise_hedged") is False and r.value("promise_conditional") is False
    assert all(x.source == "classifier" for x in r.labels.values())
    assert comp.calls == 0 and r.unknown == ()


def test_threshold_is_inclusive_at_0_7(tmp_path):
    ex, comp = extractor(tmp_path)
    r = ReplyClassifier(bundle(promise={"dated": 0.7, "vague": 0.3}), ex).read(REPLY)
    assert r.value("promise") == "dated" and comp.calls == 0


def test_unsure_classifier_and_agreeing_llm(tmp_path):
    ex, comp = extractor(tmp_path, labels={"promise": "dated"})
    r = ReplyClassifier(bundle(promise={"dated": 0.6, "vague": 0.4}), ex).read(REPLY)
    assert r.value("promise") == "dated" and r.labels["promise"].source == "classifier+llm"
    assert comp.calls == 1


def test_disagreement_is_unknown(tmp_path):
    ex, _ = extractor(tmp_path, labels={"promise": "vague"})
    r = ReplyClassifier(bundle(promise={"dated": 0.6, "vague": 0.4}), ex).read(REPLY)
    assert r.value("promise") == UNKNOWN and r.unknown == ("promise",)
    assert "LLM says vague" in r.labels["promise"].why


def test_both_unsure_is_unknown(tmp_path):
    ex, _ = extractor(tmp_path)  # LLM says "unknown" for everything
    r = ReplyClassifier(bundle(reply_issue={"none": 0.5, "dispute": 0.5}), ex).read(REPLY)
    assert r.value("reply_issue") == UNKNOWN and "LLM unsure" in r.labels["reply_issue"].why


def test_offline_without_cache_is_unknown(tmp_path):
    ex = LLMExtractor(client=None, model="fake-model", cache_dir=tmp_path / "cache")
    r = ReplyClassifier(bundle(promise={"dated": 0.55, "vague": 0.45}), ex).read(REPLY)
    assert r.value("promise") == UNKNOWN and "offline" in r.labels["promise"].why
    assert r.value("reply_issue") == "none"  # confident labels still answer


def test_no_extractor_is_unknown():
    r = ReplyClassifier(bundle(promise={"dated": 0.55, "vague": 0.45}), extractor=None).read(REPLY)
    assert r.value("promise") == UNKNOWN


def test_api_error_is_unknown_and_not_cached(tmp_path):
    ex, comp = extractor(tmp_path, fail=True)
    r = ReplyClassifier(bundle(promise={"dated": 0.55, "vague": 0.45}), ex).read(REPLY)
    assert r.value("promise") == UNKNOWN and comp.calls == 1
    assert not (tmp_path / "cache").exists()


def test_one_llm_call_per_reply_for_several_unsure_labels(tmp_path):
    ex, comp = extractor(tmp_path, labels={"promise": "dated", "promise_hedged": "true"})
    b = bundle(promise={"dated": 0.6, "vague": 0.4}, promise_hedged={"true": 0.55, "false": 0.45})
    r = ReplyClassifier(b, ex).read(REPLY)
    assert comp.calls == 1 and r.value("promise") == "dated" and r.value("promise_hedged") is True


def test_cache_by_reply_hash_serves_offline(tmp_path):
    ex, comp = extractor(tmp_path, labels={"promise": "dated"})
    b = bundle(promise={"dated": 0.6, "vague": 0.4})
    ReplyClassifier(b, ex).read(REPLY)
    cached = tmp_path / "cache" / f"{reply_hash(REPLY)}.json"
    assert cached.exists() and json.loads(cached.read_text(encoding="utf-8"))["labels"]["promise"] == "dated"
    # whitespace differences hit the same cache entry; offline extractor answers from the cache
    offline = LLMExtractor(client=None, model=None, cache_dir=tmp_path / "cache")
    r = ReplyClassifier(b, offline).read("  We will pay   this Friday, 11 December. ")
    assert r.value("promise") == "dated" and r.labels["promise"].source == "classifier+llm"
    # a second live read uses the cache, no new call
    ReplyClassifier(b, ex).read(REPLY)
    assert comp.calls == 1


def test_corrupt_cache_counts_as_miss(tmp_path):
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / f"{reply_hash(REPLY)}.json").write_text("{not json", encoding="utf-8")
    ex = LLMExtractor(client=None, cache_dir=tmp_path / "cache")
    assert ex.extract(REPLY) is None


def test_no_trained_model_means_unknown_everywhere(tmp_path):
    ex, comp = extractor(tmp_path, labels={"promise": "dated"})
    r = ReplyClassifier(None, ex).read(REPLY)
    assert set(r.unknown) == set(LABELS) and comp.calls == 0


def test_from_env_offline_without_key(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert LLMExtractor.from_env(cache_dir=tmp_path).client is None
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder-not-a-key")
    monkeypatch.setenv("MARBLE_OFFLINE", "1")
    assert LLMExtractor.from_env(cache_dir=tmp_path).client is None


def test_load_missing_model_path(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    rc = ReplyClassifier.load(tmp_path / "missing.joblib")
    assert rc.bundle is None and rc.read("anything").unknown == tuple(LABELS)


@pytest.mark.parametrize("label", list(LABELS))
def test_extracted_schema_allows_unknown(label):
    vals = {"reply_issue": "none", "promise": "none", "promise_hedged": "false", "promise_conditional": "false"}
    vals[label] = "unknown"
    assert ExtractedLabels(**vals)
