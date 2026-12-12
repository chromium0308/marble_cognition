"""Offline template data + committed model (L11, no API): the generator is deterministic and covers the grammar, the
hand-written held-out sets are sound, the committed model reproduces from the committed data, and it behaves on the
cases that matter (never a confident wrong guardrail label, bank-details tripwire still fires)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from marble_cognition.guardrails_tripwire import guardrail_holds, tripwire
from marble_cognition.learn.text import ISSUE_PRIORITY, LABELS, PROMISES, UNKNOWN, ReplyClassifier, load_bundle

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "reply_data"
# what models/reply_classifier.joblib is trained on (templates + the gpt-4o-mini round, D1)
TRAINING = ("replies_offline.jsonl", "replies_llm.jsonl")
MODEL = ROOT / "models" / "reply_classifier.joblib"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


G = _load("make_reply_data_offline")
T = _load("train_reply_model")


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _norm(r: dict) -> dict:
    return {k: (str(r[k]).lower() if isinstance(r[k], bool) else r[k]) for k in LABELS}


# ------------------------------------------------------------------------------------------------ the generator

def test_generator_is_deterministic():
    assert G.generate(150, seed=5) == G.generate(150, seed=5)
    assert G.generate(150, seed=5) != G.generate(150, seed=6)


def test_committed_data_is_the_generators_output():
    committed = _jsonl(DATA / "replies_offline.jsonl")
    assert committed == G.generate(len(committed), G.SEED), "rerun scripts/make_reply_data_offline.py --n <rows>"


def test_template_rows_cover_every_value_and_hard_case():
    rows = _jsonl(DATA / "replies_offline.jsonl")
    assert len(rows) >= 600 and len({r["reply"].lower() for r in rows}) == len(rows)
    assert {r["source"] for r in rows} == {"template"}
    assert {r["reply_issue"] for r in rows} == {"none", *ISSUE_PRIORITY}
    assert {r["promise"] for r in rows} == set(PROMISES)
    assert {(r["promise_hedged"], r["promise_conditional"]) for r in rows} == {(False, False), (True, False),
                                                                            (False, True), (True, True)}
    tags = {t for r in rows for t in r["tags"]}
    assert {"sarcasm", "negation", "two_issues", "negated_promise"} <= tags
    for r in rows:
        assert r["reply_issue"] in LABELS["reply_issue"] and r["promise"] in LABELS["promise"]
        if r["promise"] not in ("dated", "vague"):
            assert not r["promise_hedged"] and not r["promise_conditional"]
    assert any("paid last" in r["reply"].lower() for r in rows)
    assert sum(r["reply_issue"] == "bank_details" for r in rows) >= 50


def test_two_issues_take_the_first_in_priority_order():
    rows = G.generate(400, seed=3)
    two = [r for r in rows if "two_issues" in r["tags"]]
    assert two and all(r["reply_issue"] in ISSUE_PRIORITY for r in two)


# ------------------------------------------------------------------------------------------------ the held-out sets

def test_heldout_is_handwritten_separate_and_covers_the_decider_tests():
    held = _jsonl(DATA / "heldout_paraphrases.jsonl")
    assert 80 <= len(held) <= 130 and {r["source"] for r in held} == {"handwritten"}
    texts = {r["reply"] for r in held}
    train = {G._key(r["reply"]) for f in (*TRAINING, "replies_llm_guardrail.jsonl") for r in _jsonl(DATA / f)}
    assert not any(G._key(t) in train for t in texts), "held-out replies must not be generator output"
    for must in ("We dispute this invoice; the work was not completed.", "We will pay this Friday, 11 December.",
                 "Thanks for checking. We will pay this Friday, 11 December.",
                 "We are looking into this and expect to pay soon.", "We can't pay by Friday.",
                 "Funds were transferred on Monday.", "Please note our new bank details before you send anything."):
        assert must in texts or any(t.endswith(must) or must in t for t in texts), must
    assert {r["reply_issue"] for r in held} == {"none", *ISSUE_PRIORITY}
    for r in held:
        _norm(r)


def test_blind_set_is_separate_from_dev_and_training():
    blind = _jsonl(DATA / "heldout_blind.jsonl")
    dev = {r["reply"] for r in _jsonl(DATA / "heldout_paraphrases.jsonl")}
    assert len(blind) >= 50 and not ({r["reply"] for r in blind} & dev)
    train = {G._key(r["reply"]) for f in (*TRAINING, "replies_llm_guardrail.jsonl") for r in _jsonl(DATA / f)}
    assert not any(G._key(r["reply"]) in train for r in blind)


# ------------------------------------------------------------------------------------------------ the committed model

@pytest.fixture(scope="module")
def clf():
    return ReplyClassifier.load(MODEL, extractor=None)  # no LLM: classifier only, UNKNOWN below the threshold


def test_model_is_committed_and_small():
    assert MODEL.exists() and MODEL.stat().st_size < 5_000_000
    b = load_bundle(MODEL)
    assert set(b["heads"]) == set(LABELS) and set(b["thresholds"]) == set(LABELS)
    assert all(0.8 <= t <= 0.99 for t in b["thresholds"].values())


def test_model_reproduces_from_the_committed_data():
    """Same data, same seed -> same model (compared on predictions: pickle bytes aren't guaranteed to match)."""
    rows = [r for f in TRAINING for r in T.load_rows(DATA / f)]
    held = T.load_rows(DATA / "heldout_paraphrases.jsonl")
    bundle, _ = T.train(rows, heldout=held)
    committed = load_bundle(MODEL)
    texts = [r["reply"] for r in held]
    for label in LABELS:
        a = bundle["heads"][label].predict_proba(texts)
        b = committed["heads"][label].predict_proba(texts)
        assert abs(a - b).max() < 1e-6
    assert bundle["thresholds"] == committed["thresholds"]


def test_template_like_replies_are_mostly_answered_and_right(clf):
    rows = _jsonl(DATA / "replies_offline.jsonl")[:150]
    answered = right = 0
    for r in rows:
        lr = clf.read(r["reply"]).labels["reply_issue"]
        if lr.value != UNKNOWN:
            answered += 1
            right += lr.value == r["reply_issue"]
            assert lr.source == "classifier"
    assert answered >= 100 and right == answered


def test_unseen_gibberish_is_unknown_not_a_guess(clf):
    r = clf.read("zxqv plorp wibble 42")
    assert UNKNOWN in {x.value for x in r.labels.values()}


def test_bank_details_tripwire_still_fires():
    """The tripwire is a second detector: it holds whatever the classifier says (or if there is no reading at all)."""
    for reply in ("Please note our new bank details before you send anything.",
                  "Our IBAN has changed, use the new account number below.", "New sort code is 20-00-00."):
        assert "bank_details" in tripwire(reply)
        assert "bank_details" in guardrail_holds(reply, None)


def test_bank_change_replies_are_held_with_the_committed_model(clf):
    for r in _jsonl(DATA / "heldout_paraphrases.jsonl") + _jsonl(DATA / "heldout_blind.jsonl"):
        if r["reply_issue"] != "bank_details":
            continue
        reading = clf.read(r["reply"])
        held = guardrail_holds(r["reply"], reading)
        # held by the classifier or the tripwire, or the label is UNKNOWN so the evaluator asks: never a confident miss
        assert "bank_details" in held or reading.labels["reply_issue"].value == UNKNOWN, r["reply"]


@pytest.mark.parametrize("path", ["heldout_paraphrases.jsonl", "heldout_blind.jsonl"])
def test_no_confident_wrong_issue_or_missed_guardrail(clf, path):
    """The point of the threshold: prefer UNKNOWN to wrong. Bounds, not exact numbers, so retraining can move them."""
    rows = _jsonl(DATA / path)
    wrong = {label: 0 for label in LABELS}
    silent_guardrail_miss = 0
    for r in rows:
        reading = clf.read(r["reply"])
        want = _norm(r)
        for label in LABELS:
            v = reading.labels[label].value
            if v != UNKNOWN and v != want[label]:
                wrong[label] += 1
        if r["reply_issue"] in ("bank_details", "already_paid", "dispute"):
            held = guardrail_holds(r["reply"], reading)
            if r["reply_issue"] not in held and reading.labels["reply_issue"].value != UNKNOWN:
                silent_guardrail_miss += 1
    assert wrong["reply_issue"] == 0 and wrong["promise"] == 0, wrong
    assert wrong["promise_hedged"] <= 1 and wrong["promise_conditional"] <= 1, wrong
    assert silent_guardrail_miss == 0
